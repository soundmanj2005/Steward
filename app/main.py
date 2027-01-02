import asyncio
import base64
import csv
import datetime as dt
import hashlib
import io
import secrets
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import (alerts, assets, assistant, backup, bills, budgets, business, categories, categorize, config, credit, db, debts, demo, digest,
               documents, duplicates, forecast, goals, imports, independence, insights, investments, mileage, plaid, receipts, reports, secure,
               settings, splits, subscriptions, sync, taxes, users)
from . import events, funds, trends
from . import ledger
from . import w2
from . import peers, states
from . import licensing
from . import mfa
from . import recovery


async def _daily_loop():
    """Syncs every bank once a day at STEWARD_SYNC_HOUR and records the day's balances."""
    while True:
        now = dt.datetime.now()
        nxt = now.replace(hour=config.SYNC_HOUR, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += dt.timedelta(days=1)
        await asyncio.sleep((nxt - now).total_seconds())
        try:
            await asyncio.to_thread(sync.sync_all)  # also checks alerts
            if settings.on("assets"):
                await asyncio.to_thread(assets.refresh_home_estimates)
            if settings.on("investments"):
                await asyncio.to_thread(investments.refresh_manual_prices)
            if settings.on("credit") and credit.provider():
                await asyncio.to_thread(credit.refresh)
        except Exception as e:  # keep the loop alive no matter what
            print("daily sync failed:", e)
        try:
            r = await asyncio.to_thread(backup.run_scheduled)
            if r:
                print("backup written:", r["file"])
        except Exception as e:
            print("scheduled backup failed:", e)
        try:
            r = await asyncio.to_thread(digest.run_scheduled)
            if r:
                print("monthly digest sent to", r["to"])
        except Exception as e:
            print("monthly digest failed:", e)


_DAILY: dict = {}


def _restart_daily_loop():
    """(Re)start the daily loop; called again when the time zone changes so 6am means the new 6am."""
    if _DAILY.get("task"):
        _DAILY["task"].cancel()
    _DAILY["task"] = asyncio.get_running_loop().create_task(_daily_loop())


@asynccontextmanager
async def lifespan(_app):
    db.init()
    settings.apply_timezone()
    plaid.adopt_env()  # Plaid keys from .env / Docker settings are saved so the app shows them
    if config.EXPOSED and len(config.PASSWORD) < 12 and not users.any_users() and not users.shared_pw_hash():
        raise SystemExit("STEWARD_PASSWORD must be set (12+ characters) when Steward is reachable from the network, "
                         "until you add sign-ins on Settings > People and sign-in.")
    with db.connect() as c:  # make sure today has a snapshot even if the 6am sync was missed
        sync.snapshot(c)
    _restart_daily_loop()
    if settings.on("assets"):
        asyncio.create_task(asyncio.to_thread(assets.refresh_home_estimates))  # catch up if the app was off
    yield
    _DAILY["task"].cancel()


app = FastAPI(title="Steward", lifespan=lifespan)


def _cors(resp: Response, request: Request) -> Response:
    origin = request.headers.get("origin")
    if origin and origin in config.CORS_ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Headers"] = "Authorization"
        resp.headers["Access-Control-Allow-Methods"] = "GET"
        resp.headers["Vary"] = "Origin"
    return resp


# Paths anyone may load: the sign-in page and the files a browser needs to install the app.
# None of them hold your data.
PUBLIC_EXACT = {"/login", "/manifest.webmanifest", "/sw.js", "/api/auth/login", "/api/auth/totp", "/api/auth/code/email", "/api/auth/me",
                "/api/auth/reset/options", "/api/auth/reset/email", "/api/auth/reset/verify", "/api/auth/reset/finish"}
PUBLIC_PREFIX = ("/static/",)


# What Steward's own pages may load. Scripts only from Steward itself (and Plaid's bank sign-in), so
# a name or note that somehow slips through as HTML can't run as code.
CSP = ("default-src 'self'; script-src 'self' https://cdn.plaid.com; frame-src https://cdn.plaid.com; "
       "connect-src 'self' https://*.plaid.com; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def _is_public(path: str) -> bool:
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIX)


def _same_origin(request: Request) -> bool:
    """Blocks other websites from submitting changes with your sign-in cookie."""
    origin = request.headers.get("origin")
    if not origin:
        return True
    from urllib.parse import urlparse
    return urlparse(origin).netloc == request.headers.get("host", "")


def auth_mode() -> str:
    return "users" if users.any_users() else "password" if users.shared_password_set() else "open"


@app.middleware("http")
async def auth(request: Request, call_next):
    path = request.url.path
    if path == "/healthz":
        # The phone app checks this before opening Steward, from its own page, so let any page read it
        return Response("ok", headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"})
    if path.startswith("/api/v1/"):
        # The read-only API for other apps: its own bearer token, never the UI password
        if request.method == "OPTIONS":
            return _cors(Response(status_code=204), request)
        h = request.headers.get("authorization", "")
        if not (h.startswith("Bearer ") and secrets.compare_digest(h[7:].strip(), secure.api_token())):
            return _cors(JSONResponse(status_code=401, content={"error": "missing or wrong API token"}), request)
        if request.method != "GET":
            return _cors(JSONResponse(status_code=405, content={"error": "read-only"}), request)
        resp = await call_next(request)
        resp.headers["Cache-Control"] = "no-store"
        return _cors(resp, request)
    request.state.user = None
    mode = auth_mode()
    public = _is_public(path)
    if mode == "users":
        u = users.session_user(request.cookies.get(users.COOKIE))
        if u:
            request.state.user = u
            if path.startswith("/api/") and not users.allowed(u["role"], request.method, path):
                return JSONResponse(status_code=403, content={"message": "Your sign-in can't change this. Ask the owner." if u["role"] == "readonly"
                                                              else "Only the owner can do that."})
            if request.method not in ("GET", "HEAD", "OPTIONS") and not _same_origin(request):
                return JSONResponse(status_code=403, content={"message": "Blocked a request from another website"})
        elif not public:
            if path.startswith("/api/"):
                return JSONResponse(status_code=401, content={"error": "signin", "message": "Please sign in again"})
            return RedirectResponse("/login", status_code=303)
    elif mode == "password":
        ok = users.shared_session_ok(request.cookies.get(users.COOKIE), users.current_shared_secret())
        h = request.headers.get("authorization", "")
        if not ok and h.startswith("Basic ") and not public and mfa.enabled("install"):
            # With two-step sign-in on, the password alone isn't enough, so scripts can't use it
            return JSONResponse(status_code=401, content={"error": "signin", "message": "Two-step sign-in is on: sign in on the sign-in page"})
        if not ok and h.startswith("Basic ") and not public:
            # Scripts can still send the password with HTTP Basic auth; browsers use the sign-in page
            ip = request.client.host if request.client else "?"
            wait = users._locked(f"shared|{ip}")
            if wait:
                return Response(f"Too many wrong passwords. Wait {wait // 60 + 1} minutes and try again.", status_code=429,
                                headers={"Retry-After": str(wait)})
            try:
                name, pw = base64.b64decode(h[6:]).decode().split(":", 1)
                ok = users.shared_ok(name, pw)
            except Exception:
                ok = False
            if not ok:
                users._fail(f"shared|{ip}")
        request.state.shared = ok
        if not ok and not public:
            if path.startswith("/api/"):
                return JSONResponse(status_code=401, content={"error": "signin", "message": "Please sign in again"})
            return RedirectResponse("/login", status_code=303)
        # Browsers resend the cookie to any site that posts here, so check where it came from
        if ok and request.method not in ("GET", "HEAD", "OPTIONS") and not _same_origin(request):
            return JSONResponse(status_code=403, content={"message": "Blocked a request from another website"})
    resp = await call_next(request)
    if not path.startswith(("/static/vendor/", "/static/icons/")):
        resp.headers["Cache-Control"] = "no-store"
    if resp.headers.get("content-type", "").startswith("text/html") and "content-security-policy" not in resp.headers:
        resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


def _user(request: Request) -> dict | None:
    return getattr(request.state, "user", None)


def _cookie(resp: Response, request: Request, token: str | None) -> Response:
    secure_ = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    if token:
        resp.set_cookie(users.COOKIE, token, max_age=users.SESSION_DAYS * 86400, httponly=True, samesite="strict", secure=secure_, path="/")
    else:
        resp.delete_cookie(users.COOKIE, path="/")
    return resp


@app.exception_handler(plaid.PlaidError)
async def plaid_error(_req, e: plaid.PlaidError):
    return JSONResponse(status_code=400, content={"error": e.code, "message": str(e)})


# ---------- status ----------
@app.get("/api/status")
def status():
    items = db.rows("SELECT id, institution, status, last_synced, is_demo FROM items ORDER BY institution")
    return {"plaid_configured": plaid.configured(), "plaid_env": plaid.env(),
            "items": items, "has_demo": any(i["is_demo"] for i in items),
            "sync_hour": config.SYNC_HOUR, "rentcast_configured": bool(config.RENTCAST_API_KEY), "today": dt.date.today().isoformat()}


# ---------- dashboard ----------
@app.get("/api/summary")
def summary():
    return reports.summary()


@app.get("/api/networth")
def networth(days: int = 365):
    return reports.net_worth_history(min(max(days, 7), 1825))


@app.get("/api/cashflow")
def cashflow(range: str = "1y", start: str = "", end: str = "", group: str = ""):
    """range: today | 7d | 30d | 90d | 1y | 2y | 5y | all | custom (uses start/end, YYYY-MM-DD)."""
    today = dt.date.today()
    spans = {"today": 0, "7d": 6, "30d": 29, "90d": 89, "1y": 364, "2y": 729, "5y": 1825}
    try:
        if range == "custom":
            s = dt.date.fromisoformat(start)
            e = dt.date.fromisoformat(end) if end else today
        elif range == "all":
            s, e = reports.first_transaction_date(), today
        elif range == "mtd":
            s, e = today.replace(day=1), today
        elif range in ("1y", "2y", "5y"):
            # Whole calendar months, counting this one, so the first bar isn't a sliver of a month
            months = {"1y": 12, "2y": 24, "5y": 60}[range]
            y, m = divmod(today.year * 12 + today.month - 1 - (months - 1), 12)
            s, e = dt.date(y, m + 1, 1), today
        else:
            s, e = today - dt.timedelta(days=spans.get(range, 29)), today
        if range != "custom":
            s = max(s, min(reports.first_transaction_date(), e))  # don't pad with years of empty bars
    except ValueError:
        raise HTTPException(400, "Dates must look like 2026-01-31")
    if s > e:
        s, e = e, s
    if (e - s).days > 366 * 30:
        raise HTTPException(400, "That range is too long")
    return reports.cashflow(s, e, group or None)


@app.get("/api/spending")
def spending(month: str | None = None):
    month = month or dt.date.today().strftime("%Y-%m")
    return {"month": month, "categories": reports.spending_by_category(month)}


@app.get("/api/allocation")
def allocation(days: int = 90, include_property: bool = False):
    return reports.allocation(min(max(days, 7), 1825), include_property)


# ---------- accounts ----------
@app.get("/api/accounts")
def accounts():
    return db.rows("""SELECT a.id, a.name, a.official_name, a.mask, a.type, a.subtype, a.balance, a.hidden,
                             a.manual, a.annual_change, a.acquired, a.address, a.value_source, a.value_date,
                             i.institution, i.id item_id, i.status, i.last_synced, i.is_demo
                      FROM accounts a JOIN items i ON i.id=a.item_id ORDER BY i.institution, a.type, a.name""")


@app.patch("/api/accounts/{account_id}")
def update_account(account_id: str, body: dict = Body(...)):
    with db.connect() as c:
        if "hidden" in body:
            c.execute("UPDATE accounts SET hidden=? WHERE id=?", (int(bool(body["hidden"])), account_id))
        if body.get("name"):
            c.execute("UPDATE accounts SET name=? WHERE id=?", (str(body["name"])[:80], account_id))
    return {"ok": True}


# ---------- house, car and other things you own ----------
@app.post("/api/assets")
def add_asset(body: dict = Body(...)):
    value = body.get("value")
    estimate = None
    try:
        if value in (None, "") and body.get("kind") == "home" and body.get("address"):
            estimate = assets.rentcast_estimate(body["address"])
            value = estimate["price"]
        if value in (None, ""):
            raise HTTPException(400, "Enter a value")
        aid = assets.add(body.get("kind", "other"), body.get("name") or "Asset", float(value),
                         body.get("acquired") or None, body.get("annual_change"), body.get("address"))
    except (ValueError, assets.EstimateError) as e:
        raise HTTPException(400, str(e))
    if estimate:
        with db.connect() as c:
            c.execute("UPDATE accounts SET value_source='rentcast' WHERE id=?", (aid,))
    with db.connect() as c:
        sync.snapshot(c)
    return {"id": aid, "estimate": estimate}


@app.patch("/api/assets/{account_id}")
def update_asset(account_id: str, body: dict = Body(...)):
    try:
        assets.update(account_id, body)
    except KeyError:
        raise HTTPException(404)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/assets/{account_id}/estimate")
def estimate_asset(account_id: str):
    try:
        return assets.estimate_home(account_id)
    except assets.EstimateError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/assets/{account_id}")
def delete_asset(account_id: str):
    assets.remove(account_id)
    return {"ok": True}


# ---------- budgets ----------
@app.get("/api/budgets")
def get_budgets(month: str = ""):
    month = month or dt.date.today().strftime("%Y-%m")
    try:
        return budgets.report(month)
    except ValueError:
        raise HTTPException(400, "month must look like 2026-10")


@app.put("/api/budgets/{category}")
def put_budget(category: str, body: dict = Body(...)):
    amount = body.get("amount")
    try:
        amount = float(str(amount).replace("$", "").replace(",", "")) if amount not in (None, "") else None
    except ValueError:
        raise HTTPException(400, "Enter the budget as a number, like 400")
    budgets.set_budget(category, amount)
    return {"ok": True}


@app.post("/api/budgets/fill")
def fill_budgets(body: dict = Body(default={})):
    n = budgets.fill_from_history(int(body.get("months", 3)), bool(body.get("overwrite")))
    return {"ok": True, "created": n}


# ---------- bills ----------
@app.get("/api/bills")
def get_bills():
    return bills.report()


@app.get("/api/bills/suggestions")
def bill_suggestions():
    return bills.suggestions()


@app.post("/api/bills")
def add_bill(body: dict = Body(...)):
    try:
        return {"id": bills.add(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/bills/{bill_id}")
def update_bill(bill_id: int, body: dict = Body(...)):
    try:
        bills.update(bill_id, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.delete("/api/bills/{bill_id}")
def delete_bill(bill_id: int):
    bills.remove(bill_id)
    return {"ok": True}


@app.get("/api/bills/{bill_id}/candidates")
def bill_candidates(bill_id: int, due: str, q: str = ""):
    try:
        return bills.candidates(bill_id, due, q)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/bills/{bill_id}/payments")
def mark_bill_paid(bill_id: int, body: dict = Body(...)):
    try:
        return {"id": bills.mark_paid(bill_id, body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/bills/{bill_id}/payments/{payment_id}")
def unmark_bill_paid(bill_id: int, payment_id: int):
    bills.unmark(bill_id, payment_id)
    return {"ok": True}


# ---------- settings ----------
@app.get("/api/settings")
def get_settings(request: Request):
    return {**settings.public(), "disclaimer": settings.disclaimer_state(_disclaimer_who(request))}


def _disclaimer_who(request: Request) -> str:
    u = _user(request)
    return f"user:{u['id']}" if u else "install"


@app.post("/api/me/disclaimer")
def me_disclaimer(request: Request, body: dict = Body(...)):
    """Under /api/me so every sign-in, read-only included, can record its own agreement."""
    return settings.disclaimer_agree(_disclaimer_who(request), bool(body.get("hide")))


@app.patch("/api/settings")
async def patch_settings(request: Request, body: dict = Body(...)):
    try:
        out = await asyncio.to_thread(settings.update, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if "timezone" in body or "browser_timezone" in body:
        _restart_daily_loop()
    return {**out, "disclaimer": settings.disclaimer_state(_disclaimer_who(request))}


# ---------- license key (free, noncommercial use only) ----------
@app.get("/api/license")
async def license_status():
    return await asyncio.to_thread(licensing.status)  # may renew online, about once a day


@app.post("/api/license/activate")
async def license_activate(body: dict = Body(...)):
    try:
        return await asyncio.to_thread(licensing.activate, str(body.get("license_key", "")))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/license/request")
async def license_request(body: dict = Body(...)):
    try:
        return await asyncio.to_thread(licensing.request_key, str(body.get("name", "")),
                                       str(body.get("email", "")), bool(body.get("agree")))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/license/request/check")
async def license_request_check():
    try:
        return await asyncio.to_thread(licensing.check_request)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/license/request")
async def license_request_cancel():
    return await asyncio.to_thread(licensing.cancel_request)


@app.post("/api/license/deactivate")
async def license_deactivate():
    return await asyncio.to_thread(licensing.deactivate)


# ---------- alerts ----------
@app.get("/api/alerts")
def get_alerts():
    return alerts.listing()


@app.post("/api/alerts/check")
def check_alerts():
    return {"new": alerts.check()}


@app.post("/api/alerts/read")
def read_alerts(body: dict = Body(default={})):
    alerts.mark_read([int(i) for i in body.get("ids") or []] or None)
    return {"ok": True}


@app.post("/api/alerts/test")
def test_alerts():
    return alerts.test()


# ---------- goals ----------
@app.get("/api/goals")
def get_goals():
    return goals.report()


@app.post("/api/goals")
def add_goal(body: dict = Body(...)):
    try:
        return {"id": goals.add(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/goals/{goal_id}")
def update_goal(goal_id: int, body: dict = Body(...)):
    try:
        goals.update(goal_id, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.delete("/api/goals/{goal_id}")
def delete_goal(goal_id: int):
    goals.remove(goal_id)
    return {"ok": True}


@app.post("/api/goals/{goal_id}/deposits")
def goal_deposit(goal_id: int, body: dict = Body(...)):
    try:
        return {"id": goals.deposit(goal_id, body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/goals/{goal_id}/deposits/{deposit_id}")
def goal_deposit_delete(goal_id: int, deposit_id: int):
    goals.remove_deposit(goal_id, deposit_id)
    return {"ok": True}


# ---------- event budgets (Christmas, trips, birthdays) ----------
def _ev(fn, *a):
    try:
        return fn(*a)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except KeyError:
        raise HTTPException(404, "Not found")


# ---------- sinking funds (Budgets > Sinking funds) ----------
@app.get("/api/funds")
def get_funds():
    return funds.report()


@app.post("/api/funds")
def add_fund(body: dict):
    return {"id": _ev(funds.add, body)}


@app.post("/api/funds/contribute")
def contribute_funds():
    return funds.contribute_all()


@app.post("/api/funds/tags")
def fund_tags(body: dict):
    return funds.tags_for([str(x) for x in (body.get("ids") or [])][:500])


@app.patch("/api/funds/{fund_id}")
def update_fund(fund_id: int, body: dict):
    _ev(funds.update, fund_id, body)
    return {"ok": True}


@app.delete("/api/funds/{fund_id}")
def delete_fund(fund_id: int):
    funds.remove(fund_id)
    return {"ok": True}


@app.get("/api/funds/{fund_id}/candidates")
def fund_candidates(fund_id: int, q: str = ""):
    return _ev(funds.candidates, fund_id, q)


@app.post("/api/funds/{fund_id}/entries")
def add_fund_entry(fund_id: int, body: dict):
    return {"id": _ev(funds.add_entry, fund_id, body)}


@app.delete("/api/funds/{fund_id}/entries/{entry_id}")
def delete_fund_entry(fund_id: int, entry_id: int):
    funds.remove_entry(fund_id, entry_id)
    return {"ok": True}


@app.get("/api/events")
def get_events():
    return events.overview()


@app.post("/api/events")
def add_event(body: dict = Body(...)):
    return {"id": _ev(events.add, body)}


@app.get("/api/events/history")
def event_history(start: str, end: str):
    return _ev(events.history, start, end)


@app.post("/api/events/tags")
def event_tags(body: dict = Body(...)):
    return events.tags_for([str(x) for x in (body.get("ids") or [])][:500])


@app.get("/api/events/{event_id}")
def get_event(event_id: int):
    return _ev(events.report, event_id)


@app.patch("/api/events/{event_id}")
def update_event(event_id: int, body: dict = Body(...)):
    _ev(events.update, event_id, body)
    return {"ok": True}


@app.delete("/api/events/{event_id}")
def delete_event(event_id: int):
    events.remove(event_id)
    return {"ok": True}


@app.post("/api/events/{event_id}/copy")
def copy_event(event_id: int):
    return {"id": _ev(events.copy_to_next_year, event_id)}


@app.get("/api/events/{event_id}/suggestions")
def event_suggestions(event_id: int):
    return _ev(events.suggestions, event_id)


@app.post("/api/events/{event_id}/people")
def add_event_person(event_id: int, body: dict = Body(...)):
    return {"id": _ev(events.add_person, event_id, body)}


@app.patch("/api/events/{event_id}/people/{person_id}")
def update_event_person(event_id: int, person_id: int, body: dict = Body(...)):
    _ev(events.update_person, event_id, person_id, body)
    return {"ok": True}


@app.delete("/api/events/{event_id}/people/{person_id}")
def delete_event_person(event_id: int, person_id: int):
    events.remove_person(event_id, person_id)
    return {"ok": True}


@app.post("/api/events/{event_id}/gifts")
def add_event_gift(event_id: int, body: dict = Body(...)):
    return {"id": _ev(events.add_gift, event_id, body)}


@app.patch("/api/events/{event_id}/gifts/{gift_id}")
def update_event_gift(event_id: int, gift_id: int, body: dict = Body(...)):
    _ev(events.update_gift, event_id, gift_id, body)
    return {"ok": True}


@app.delete("/api/events/{event_id}/gifts/{gift_id}")
def delete_event_gift(event_id: int, gift_id: int):
    events.remove_gift(event_id, gift_id)
    return {"ok": True}


@app.post("/api/events/{event_id}/rules")
def add_event_rule(event_id: int, body: dict = Body(...)):
    rid = _ev(events.add_rule, event_id, body)
    return {"id": rid, "tagged": events.apply_rules(event_id)}


@app.delete("/api/events/{event_id}/rules/{rule_id}")
def delete_event_rule(event_id: int, rule_id: int):
    events.remove_rule(event_id, rule_id)
    return {"ok": True}


@app.put("/api/events/{event_id}/transactions/{tx_id}")
def tag_event_tx(event_id: int, tx_id: str, body: dict = Body(default={})):
    _ev(events.tag, event_id, tx_id, body)
    return {"ok": True}


@app.delete("/api/events/{event_id}/transactions/{tx_id}")
def untag_event_tx(event_id: int, tx_id: str):
    events.untag(event_id, tx_id)
    return {"ok": True}


@app.post("/api/events/{event_id}/cash")
def add_event_cash(event_id: int, body: dict = Body(...)):
    return {"id": _ev(events.add_cash, event_id, body)}


@app.delete("/api/events/{event_id}/cash/{cash_id}")
def delete_event_cash(event_id: int, cash_id: int):
    events.remove_cash(event_id, cash_id)
    return {"ok": True}


# ---------- subscriptions ----------
@app.get("/api/subscriptions")
def get_subscriptions():
    return subscriptions.report()


@app.post("/api/subscriptions/mark")
def mark_subscription(body: dict = Body(...)):
    try:
        subscriptions.mark(str(body.get("key") or ""), str(body.get("status") or ""), body.get("note"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


# ---------- insights ----------
@app.get("/api/health")
def get_health():
    return insights.health()


@app.get("/api/milestones")
def get_milestones():
    return insights.milestones()


# ---------- receipts ----------
@app.get("/api/receipts")
def get_receipts(status: str = "all"):
    return receipts.listing(status)


@app.post("/api/receipts")
async def upload_receipts(files: list[UploadFile] = File(...), transaction_id: str = Form("")):
    if len(files) > 20:
        raise HTTPException(400, "Up to 20 receipts at a time")
    added, errors = [], []
    for f in files:
        data = await f.read(receipts.MAX_BYTES + 1)
        try:
            added.append(await asyncio.to_thread(receipts.add, data, f.filename or "receipt", transaction_id or None))
        except ValueError as e:
            errors.append(str(e))
    return {"added": added, "errors": errors}


@app.get("/api/receipts/{receipt_id}")
def receipt_detail(receipt_id: int):
    try:
        return receipts.detail(receipt_id)
    except (ValueError, IndexError):
        raise HTTPException(404, "Not found")


@app.get("/api/receipts/{receipt_id}/file")
def receipt_file(receipt_id: int):
    try:
        r = receipts.get(receipt_id)
        path = receipts.path_of(r)
    except ValueError:
        raise HTTPException(404, "Not found")
    if not path.exists():
        raise HTTPException(404, "The file is missing")
    resp = FileResponse(path, media_type=r["content_type"], content_disposition_type="inline",
                        filename=r["original_name"] or path.name)
    resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    return resp


@app.get("/api/receipts/{receipt_id}/candidates")
def receipt_candidates(receipt_id: int, q: str = ""):
    try:
        return receipts.candidates(receipts.get(receipt_id), q)
    except ValueError:
        raise HTTPException(404, "Not found")


@app.patch("/api/receipts/{receipt_id}")
def update_receipt(receipt_id: int, body: dict = Body(...)):
    try:
        return receipts.update(receipt_id, body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/receipts/{receipt_id}")
def delete_receipt(receipt_id: int):
    try:
        receipts.remove(receipt_id)
    except ValueError:
        raise HTTPException(404, "Not found")
    return {"ok": True}


# ---------- investments ----------
@app.get("/api/investments")
def get_investments(days: int = 365):
    return investments.summary(min(max(days, 7), 1825))


@app.post("/api/investments/accounts")
def add_investment_account(body: dict = Body(...)):
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Give the account a name")
    return {"id": investments.add_manual_account(name)}


@app.put("/api/investments/holdings")
def put_holding(body: dict = Body(...)):
    def num(k):
        v = body.get(k)
        return None if v in (None, "") else float(v)
    try:
        investments.set_manual_holding(body["account_id"], str(body.get("ticker", "")), num("quantity") or 0,
                                       num("cost_basis"), num("price"), body.get("name") or None, body.get("type") or None)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/investments/refresh-prices")
def refresh_prices():
    return investments.refresh_manual_prices()


# ---------- read-only API for other apps (bearer token) ----------
@app.get("/api/token")
def get_token():
    return {"token": secure.api_token()}


@app.post("/api/token/regenerate")
def regenerate_token():
    return {"token": secure.api_token(regenerate=True)}


@app.get("/api/v1/positions")
def api_positions(group: str = "account"):
    """Everything you hold. group=account (one row per account per security) or
    group=ticker (one row per security, summed across accounts)."""
    return investments.positions(group)


@app.get("/api/v1/positions.csv")
def api_positions_csv(group: str = "account"):
    p = investments.positions(group)
    cols = ["ticker", "name", "type", "quantity", "price", "value", "cost_basis", "gain", "gain_pct", "weight", "account", "institution"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in p["positions"]:
        w.writerow([r.get(c) for c in cols])
    return Response(buf.getvalue(), media_type="text/csv")


@app.get("/api/v1/accounts")
def api_accounts():
    return db.rows("""SELECT a.id, a.name, a.type, a.subtype, a.balance, i.institution
                      FROM accounts a JOIN items i ON i.id=a.item_id WHERE a.hidden=0 ORDER BY a.type, a.name""")


# ---------- transactions ----------
@app.get("/api/categories")
def category_list():
    return categories.names()


@app.get("/api/categories/details")
def category_details():
    return {"categories": categories.details(), "kinds": categories.KINDS}


@app.post("/api/categories")
def category_add(body: dict = Body(...)):
    try:
        return categories.add(body.get("name"), body.get("kind") or "spending", body.get("parent"))
    except categories.CategoryError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/categories")
def category_update(body: dict = Body(...)):
    try:
        return categories.update(body.get("name"), body.get("new_name"), body.get("kind"),
                                 body["parent"] if "parent" in body else ...)
    except categories.CategoryError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/categories")
def category_remove(name: str, move_to: str = "Other"):
    try:
        return categories.remove(name, move_to)
    except categories.CategoryError as e:
        raise HTTPException(400, str(e))


def _tx_where(q: str = "", category: str = "", account: str = "", month: str = "", business: str = "",
              start: str = "", end: str = "", min_amount: str = "", max_amount: str = "", direction: str = "",
              status: str = "") -> tuple[str, list]:
    """The WHERE clause for the Transactions filters, shared by the list and the CSV export.
    category and account take one value or several separated by "|"."""
    where, params = ["1=1"], []
    if q:
        where.append("(t.name LIKE ? OR t.merchant LIKE ? OR t.note LIKE ?)"); params += [f"%{q}%"] * 3
    picked = [c for c in category.split("|") if c]
    if picked:
        # A group also matches the subcategories filed under it, and a built-in you renamed
        # matches transactions still stored under its old name
        cats = set(picked) | {k for k, v in categorize.PARENTS.items() if v in picked}
        cats |= {old for old, new in categorize.ALIASES.items() if new in cats}
        cats = sorted(cats)
        marks = ",".join("?" * len(cats))
        where.append(f"(t.category IN ({marks}) OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND s.category IN ({marks})))")
        params += cats + cats
    if business == "personal":
        where.append("t.business_id IS NULL AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND s.business_id IS NOT NULL)")
    elif business == "any":
        where.append("(t.business_id IS NOT NULL OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND s.business_id IS NOT NULL))")
    elif business.isdigit():
        where.append("(t.business_id = ? OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND s.business_id=?))")
        params += [int(business), int(business)]
    accts = [a for a in account.split("|") if a]
    if accts:
        where.append(f"t.account_id IN ({','.join('?' * len(accts))})"); params += accts
    if month:
        where.append("substr(t.date,1,7) = ?"); params.append(month)
    if start:
        where.append("t.date >= ?"); params.append(start[:10])
    if end:
        where.append("t.date <= ?"); params.append(end[:10])
    # Amounts are compared as sizes, so "$50 to $200" finds both charges and deposits of that size
    for raw, op in ((min_amount, ">="), (max_amount, "<=")):
        try:
            v = abs(float(str(raw).replace("$", "").replace(",", "")))
        except ValueError:
            continue
        where.append(f"ABS(t.amount) {op} ?"); params.append(v)
    if direction == "out":
        where.append("t.amount < 0")
    elif direction == "in":
        where.append("t.amount > 0")
    for s in (x for x in status.split("|") if x):
        where.append({
            "uncategorized": "(t.category IS NULL OR t.category = '' OR t.category = 'Other' OR t.category_source = 'default')",
            "pending": "t.pending = 1",
            "posted": "COALESCE(t.pending, 0) = 0",
            "cleared": "(t.cleared = 1 OR t.reconciled_in IS NOT NULL)",
            "uncleared": "(COALESCE(t.cleared, 0) = 0 AND t.reconciled_in IS NULL)",
            "reconciled": "t.reconciled_in IS NOT NULL",
            "receipt": "EXISTS (SELECT 1 FROM receipts r WHERE r.transaction_id=t.id)",
            "no_receipt": "NOT EXISTS (SELECT 1 FROM receipts r WHERE r.transaction_id=t.id)",
            "split": "EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id)",
            "note": "(t.note IS NOT NULL AND t.note != '')",
            "flagged": "t.flagged_at IS NOT NULL",
            "set_by_me": "t.category_source = 'user'",
        }.get(s, "1=1"))
    return " AND ".join(where), params


@app.get("/api/transactions")
def transactions(q: str = "", category: str = "", account: str = "", month: str = "", business: str = "",
                 start: str = "", end: str = "", min_amount: str = "", max_amount: str = "", direction: str = "",
                 status: str = "", limit: int = 100, offset: int = 0):
    w, params = _tx_where(q, category, account, month, business, start, end, min_amount, max_amount, direction, status)
    agg = db.rows(f"""SELECT COUNT(*) n, COALESCE(SUM(CASE WHEN t.amount > 0 THEN t.amount END), 0) money_in,
                             COALESCE(-SUM(CASE WHEN t.amount < 0 THEN t.amount END), 0) money_out
                      FROM transactions t WHERE {w}""", params)[0]
    total = agg["n"]
    items = db.rows(f"""SELECT t.*, a.name account_name, a.mask account_mask, a.type account_type, i.institution, b.name business,
                               (SELECT group_concat(r.id) FROM receipts r WHERE r.transaction_id=t.id) receipt_ids
                        FROM transactions t JOIN accounts a ON a.id=t.account_id LEFT JOIN items i ON i.id=a.item_id
                        LEFT JOIN businesses b ON b.id=t.business_id
                        WHERE {w} ORDER BY t.date DESC, t.id DESC LIMIT ? OFFSET ?""",
                    params + [min(limit, 500), offset])
    pieces = splits.for_transactions([t["id"] for t in items])
    closed = ledger.closed_set()
    for t in items:
        t["locked"] = t["date"][:7] in closed
        t["receipt_ids"] = [int(x) for x in (t["receipt_ids"] or "").split(",") if x]
        t["splits"] = pieces.get(t["id"], [])
    flagged = db.rows("SELECT COUNT(*) n FROM transactions WHERE flagged_at IS NOT NULL")[0]["n"]
    return {"total": total, "items": items, "flagged": flagged,
            "money_in": round(agg["money_in"], 2), "money_out": round(agg["money_out"], 2)}


@app.patch("/api/transactions/{tx_id}")
def update_transaction(tx_id: str, body: dict = Body(...)):
    with db.connect() as c:
        t = c.execute("SELECT * FROM transactions WHERE id=?", (tx_id,)).fetchone()
        if not t:
            raise HTTPException(404)
        if ledger.is_locked(t["date"]) and (body.get("category") or "business_id" in body):
            raise HTTPException(409, ledger.locked_message(t["date"]))
        if "note" in body:
            c.execute("UPDATE transactions SET note=? WHERE id=?", (str(body["note"])[:500], tx_id))
        if "flagged" in body:
            # Flagging works in closed months too: it's a reminder, not a change to the books
            c.execute("UPDATE transactions SET flagged_at=? WHERE id=?",
                      (dt.datetime.now().isoformat(timespec="seconds") if body["flagged"] else None, tx_id))
        cat = body.get("category")
        changed = 0
        if cat:
            c.execute("UPDATE transactions SET category=?, category_source='user' WHERE id=?", (cat, tx_id))
            if body.get("apply_to_merchant"):
                categorize.save_simple_rule(c, (t["merchant"] or categorize.merchant_pattern(t["name"])), cat)
                changed = categorize.recategorize_all(c)
    if "business_id" in body:
        try:
            changed += business.tag(tx_id, int(body["business_id"]) if body["business_id"] not in (None, "", 0, "0") else None,
                                    bool(body.get("apply_to_merchant_business")))
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"ok": True, "recategorized": changed}


@app.put("/api/transactions/{tx_id}/splits")
def put_splits(tx_id: str, body: dict = Body(...)):
    d = db.rows("SELECT date FROM transactions WHERE id=?", (tx_id,))
    if d and ledger.is_locked(d[0]["date"]):
        raise HTTPException(409, ledger.locked_message(d[0]["date"]))
    try:
        return {"splits": splits.save(tx_id, body.get("splits") or [])}
    except KeyError:
        raise HTTPException(404, "Not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- rules ----------
def _rule_values(body: dict) -> dict:
    v = {"pattern": str(body.get("pattern") or "").strip().lower()[:120] or None,
         "match_type": body.get("match_type") if body.get("match_type") in categorize.MATCH_TYPES else "contains",
         "account_id": body.get("account_id") or None,
         "direction": body.get("direction") if body.get("direction") in ("in", "out") else "any",
         "category": str(body.get("category") or "").strip()[:60] or None,
         "business_id": int(body["business_id"]) if str(body.get("business_id") or "").isdigit() and int(body["business_id"]) else None,
         "priority": int(body.get("priority") or 0), "enabled": int(body.get("enabled", True) not in (False, 0, "0"))}
    for k in ("amount_min", "amount_max"):
        x = body.get(k)
        try:
            v[k] = round(abs(float(str(x).replace("$", "").replace(",", ""))), 2) if x not in (None, "") else None
        except ValueError:
            raise HTTPException(400, "Amounts should be numbers")
    if v["match_type"] == "regex" and v["pattern"]:
        import re
        try:
            re.compile(v["pattern"])
        except re.error as e:
            raise HTTPException(400, f"That pattern isn't a valid regular expression: {e}")
    if not v["category"] and not v["business_id"]:
        raise HTTPException(400, "Pick what the rule does: a category, a business, or both")
    if not (v["pattern"] or v["account_id"] or v["amount_min"] is not None or v["amount_max"] is not None or v["direction"] != "any"):
        raise HTTPException(400, "Give the rule at least one condition, such as text to match")
    if v["amount_min"] is not None and v["amount_max"] is not None and v["amount_min"] > v["amount_max"]:
        v["amount_min"], v["amount_max"] = v["amount_max"], v["amount_min"]
    return v


@app.get("/api/rules")
def rules():
    return db.rows("""SELECT r.*, a.name account_name, b.name business FROM rules r LEFT JOIN accounts a ON a.id=r.account_id
                      LEFT JOIN businesses b ON b.id=r.business_id ORDER BY r.priority DESC, r.pattern""")


@app.post("/api/rules/preview")
def preview_rule(body: dict = Body(...)):
    """How many transactions a rule would touch, with a few examples, before saving it."""
    v = _rule_values(body)
    hits = [t for t in db.rows("SELECT id, date, name, merchant, amount, account_id, category, category_source FROM transactions ORDER BY date DESC")
            if categorize.rule_matches(v, t["name"], t["merchant"], t["amount"], t["account_id"])]
    return {"count": len(hits), "by_hand": sum(1 for t in hits if t["category_source"] == "user"),
            "examples": [{"date": t["date"], "name": t["merchant"] or t["name"], "amount": t["amount"], "category": t["category"]} for t in hits[:6]]}


@app.post("/api/rules")
def add_rule(body: dict = Body(...)):
    v = _rule_values(body)
    with db.connect() as c:
        c.execute(f"INSERT INTO rules ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values()))
        n = categorize.recategorize_all(c)
    return {"ok": True, "recategorized": n}


@app.put("/api/rules/{rule_id}")
def update_rule(rule_id: int, body: dict = Body(...)):
    v = _rule_values(body)
    with db.connect() as c:
        c.execute(f"UPDATE rules SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), rule_id))
        n = categorize.recategorize_all(c)
    return {"ok": True, "recategorized": n}


@app.delete("/api/rules/{rule_id}")
def delete_rule(rule_id: int):
    with db.connect() as c:
        c.execute("DELETE FROM rules WHERE id=?", (rule_id,))
        n = categorize.recategorize_all(c)
    return {"ok": True, "recategorized": n}


# ---------- cash flow forecast ----------
@app.get("/api/forecast")
def get_forecast(days: int = 60, scope: str = "checking"):
    return forecast.forecast(days, "all" if scope == "all" else "checking")


@app.post("/api/forecast/items")
def add_forecast_item(body: dict = Body(...)):
    try:
        return {"id": forecast.add_item(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/forecast/items/{item_id}")
def delete_forecast_item(item_id: int):
    forecast.remove_item(item_id)
    return {"ok": True}


# ---------- debt payoff ----------
@app.get("/api/debts")
def get_debts(extra: float = 0):
    return debts.plan(extra)


@app.get("/api/debts/history")
def get_debt_history(days: int = 365):
    return {**debts.history(days), "interest_paid_12m": debts.interest_paid(365)}


# ---------- trends ----------
@app.get("/api/trends")
def get_trends(months: int = 12):
    return trends.report(months)


@app.put("/api/debts/{account_id}")
def put_debt_terms(account_id: str, body: dict = Body(...)):
    try:
        debts.save_terms(account_id, body)
    except KeyError:
        raise HTTPException(404, "Not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


# ---------- business vs personal ----------
@app.get("/api/businesses")
def get_businesses():
    return business.listing()


@app.post("/api/businesses")
def add_business(body: dict = Body(...)):
    try:
        return {"id": business.add(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/businesses/{bid}")
def update_business(bid: int, body: dict = Body(...)):
    try:
        business.update(bid, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.delete("/api/businesses/{bid}")
def delete_business(bid: int):
    business.remove(bid)
    return {"ok": True}


@app.get("/api/business")
def business_report(year: int = 0, business_id: int = 0):
    return business.report(year or dt.date.today().year, business_id or None)


@app.get("/api/business/export.csv")
def business_csv(year: int = 0, business_id: int = 0):
    year = year or dt.date.today().year
    return Response(business.csv_export(year, business_id or None), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=steward-business-{year}.csv"})


# ---------- taxes ----------
@app.get("/api/taxes")
def get_taxes(year: int = 0):
    return taxes.estimate(year or None)


@app.patch("/api/taxes/profile")
def patch_tax_profile(body: dict = Body(...)):
    try:
        return taxes.set_profile(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/taxes/payments")
def add_tax_payment(body: dict = Body(...)):
    try:
        return {"id": taxes.record_payment(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/taxes/payments/{pid}")
def delete_tax_payment(pid: int):
    taxes.remove_payment(pid)
    return {"ok": True}


@app.get("/api/taxes/export")
def tax_export(year: int = 0):
    year = year or dt.date.today().year
    return Response(taxes.year_end_package(year), media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename=steward-taxes-{year}.zip"})


# ---------- credit ----------
@app.get("/api/credit")
def get_credit():
    return credit.report()


@app.post("/api/credit/scores")
def add_credit_score(body: dict = Body(...)):
    try:
        return {"id": credit.add_score(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/credit/scores/{sid}")
def delete_credit_score(sid: int):
    credit.remove_score(sid)
    return {"ok": True}


@app.post("/api/credit/items")
def add_credit_item(body: dict = Body(...)):
    try:
        return {"id": credit.add_item(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/credit/items/{iid}")
def update_credit_item(iid: int, body: dict = Body(...)):
    try:
        credit.update_item(iid, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.delete("/api/credit/items/{iid}")
def delete_credit_item(iid: int):
    credit.remove_item(iid)
    return {"ok": True}


@app.post("/api/credit/import")
def import_credit(body: dict = Body(...)):
    try:
        r = credit.import_csv(str(body.get("csv") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    alerts.check()
    return r


# ---------- mileage and per diem ----------
@app.get("/api/mileage")
def get_mileage(year: int = 0, business_id: int = 0):
    return mileage.report(year or None, business_id or None)


@app.post("/api/mileage/trips")
def add_trip(body: dict = Body(...)):
    try:
        return {"id": mileage.add_trip(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/mileage/trips/{tid}")
def update_trip(tid: int, body: dict = Body(...)):
    try:
        mileage.update_trip(tid, body)
    except KeyError:
        raise HTTPException(404, "Not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.delete("/api/mileage/trips/{tid}")
def delete_trip(tid: int):
    mileage.remove_trip(tid)
    return {"ok": True}


@app.post("/api/mileage/perdiem")
def add_per_diem(body: dict = Body(...)):
    try:
        return {"id": mileage.add_per_diem(body)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/mileage/perdiem/{pid}")
def delete_per_diem(pid: int):
    mileage.remove_per_diem(pid)
    return {"ok": True}


@app.patch("/api/mileage/prefs")
def patch_mileage_prefs(body: dict = Body(...)):
    try:
        return mileage.set_prefs(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/mileage/export.csv")
def mileage_csv(year: int = 0):
    year = year or dt.date.today().year
    return Response(mileage.csv_export(year), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=steward-mileage-{year}.csv"})


# ---------- go independent ----------
@app.get("/api/independence")
def get_independence():
    return independence.report()


@app.patch("/api/independence")
def patch_independence(body: dict = Body(...)):
    try:
        independence.set_profile(body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return independence.report()


# ---------- W-2s ----------
@app.get("/api/w2")
def get_w2():
    return w2.overview()


@app.post("/api/w2/read")
async def read_w2(file: UploadFile = File(...)):
    """Reads an uploaded W-2 and returns the boxes for you to check. Nothing is saved."""
    data = await file.read(w2.MAX_BYTES + 1)
    try:
        return await asyncio.to_thread(w2.read_upload, data, file.filename or "W-2")
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        del data


@app.post("/api/w2")
def add_w2(body: dict = Body(...)):
    try:
        return w2.add(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.put("/api/w2/{wid}")
def put_w2(wid: int, body: dict = Body(...)):
    try:
        return w2.update(wid, body)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/w2/{wid}")
def delete_w2(wid: int):
    w2.remove(wid)
    return {"ok": True}


@app.post("/api/w2/apply")
def apply_w2(body: dict = Body(...)):
    try:
        return w2.apply(int(body.get("year") or 0), list(body.get("keys") or []))
    except (TypeError, ValueError) as e:
        raise HTTPException(400, str(e))


# ---------- document vault ----------
@app.get("/api/documents")
def get_documents(kind: str = "", q: str = "", year: int = 0):
    return documents.listing(kind, q, year)


@app.post("/api/documents")
async def upload_documents(files: list[UploadFile] = File(default=[]), title: str = Form(""), kind: str = Form("other"),
                           year: str = Form(""), issuer: str = Form(""), expires: str = Form(""), remind_days: str = Form("30"),
                           notes: str = Form(""), business_id: str = Form("")):
    if len(files) > 20:
        raise HTTPException(400, "Up to 20 files at a time")
    meta = {"title": title if len(files) <= 1 else "", "kind": kind, "year": year, "issuer": issuer, "expires": expires,
            "remind_days": remind_days, "notes": notes, "business_id": business_id}
    added, errors = [], []
    if not files:
        try:
            added.append(documents.add(None, "", meta))  # a record with no file yet (a policy number and its renewal date)
        except ValueError as e:
            raise HTTPException(400, str(e))
    for f in files:
        data = await f.read(documents.MAX_BYTES + 1)
        try:
            added.append(await asyncio.to_thread(documents.add, data, f.filename or "document", meta))
        except ValueError as e:
            errors.append(str(e))
    if added:
        alerts.check()
    return {"added": added, "errors": errors}


@app.patch("/api/documents/{did}")
def update_document(did: int, body: dict = Body(...)):
    try:
        d = documents.update(did, body)
    except KeyError:
        raise HTTPException(404, "Not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
    alerts.check()
    return d


@app.post("/api/documents/{did}/file")
async def replace_document_file(did: int, file: UploadFile = File(...)):
    data = await file.read(documents.MAX_BYTES + 1)
    try:
        return await asyncio.to_thread(documents.replace_file, did, data, file.filename or "document")
    except KeyError:
        raise HTTPException(404, "Not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/documents/{did}")
def delete_document(did: int):
    try:
        documents.remove(did)
    except KeyError:
        raise HTTPException(404, "Not found")
    return {"ok": True}


@app.get("/api/documents/{did}/file")
def document_file(did: int, download: bool = False):
    try:
        d = documents.get(did)
        path = documents.path_of(d)
    except (KeyError, ValueError):
        raise HTTPException(404, "Not found")
    if not path.exists():
        raise HTTPException(404, "The file is missing")
    resp = FileResponse(path, media_type=d["content_type"], content_disposition_type="inline" if d["inline"] and not download else "attachment",
                        filename=d["original_name"] or path.name)
    resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    return resp


# ---------- statement import ----------
@app.get("/api/imports")
def import_history():
    return {"history": imports.history(), "accounts": imports._accounts(), "pdf": bool(__import__("shutil").which("pdftotext"))}


@app.post("/api/imports")
async def upload_statement(file: UploadFile = File(...)):
    data = await file.read(imports.MAX_BYTES + 1)
    try:
        return await asyncio.to_thread(imports.upload, data, file.filename or "statement")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/imports/{bid}")
def import_preview(bid: int, account_id: str = "", flip: str = ""):
    try:
        return imports.preview(bid, account_id, None if flip == "" else flip == "true")
    except KeyError:
        raise HTTPException(404, "Not found")


@app.post("/api/imports/{bid}/commit")
def import_commit(bid: int, body: dict = Body(...)):
    try:
        r = imports.commit(bid, body)
        ledger.find_transfers()
        return r
    except KeyError:
        raise HTTPException(404, "Not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/imports/{bid}/undo")
def import_undo(bid: int):
    try:
        return imports.undo(bid)
    except KeyError:
        raise HTTPException(404, "Not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- monthly digest ----------
@app.get("/api/digest")
def digest_status():
    return digest.status()


@app.get("/api/digest/preview")
def digest_preview(month: str = ""):
    try:
        d = digest.build(month or None)
    except ValueError:
        raise HTTPException(400, "Months look like 2026-10")
    resp = Response(digest.html(d), media_type="text/html")
    resp.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return resp


@app.post("/api/digest/send")
def digest_send(body: dict = Body(default={})):
    try:
        return digest.send(body.get("month") or None)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- Ask Steward ----------
@app.get("/api/assistant")
def assistant_status():
    return assistant.status()


@app.put("/api/assistant/key")
def assistant_key(body: dict = Body(...)):
    try:
        return assistant.set_key(body.get("key"))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/assistant/ask")
def assistant_ask(body: dict = Body(...)):
    if not settings.on("assistant"):
        raise HTTPException(400, "Ask Steward is turned off in Settings")
    try:
        return assistant.ask(body.get("messages") or [])
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- sign-in, people and 2FA ----------
@app.get("/api/auth/me")
def auth_me(request: Request):
    me = users.me(_user(request), auth_mode())
    # Lets the sign-in page skip itself when this device is still signed in (the phone app opens
    # Steward from its own page, and a strict cookie isn't sent on that first visit)
    me["signed_in"] = me["mode"] == "open" or bool(me["user"]) or bool(getattr(request.state, "shared", False))
    if me["mode"] == "password":
        me["username_required"] = bool(config.USERNAME)  # the sign-in page shows the username box only when it's checked
    return me


@app.post("/api/auth/login")
def auth_login(request: Request, body: dict = Body(...)):
    ip = request.client.host if request.client else "?"
    mode = auth_mode()
    if mode == "open":
        return {"ok": True}
    try:
        if mode == "password":
            r = users.login_shared(str(body.get("username") or ""), str(body.get("password") or ""), ip,
                                   request.headers.get("user-agent", ""))
            if "token" in r:
                return _cookie(JSONResponse({"ok": True}), request, r["token"])
        else:
            r = users.login(str(body.get("username") or ""), str(body.get("password") or ""), ip)
    except users.SignInError as e:
        raise HTTPException(429 if str(e).startswith("Too many") else 401, str(e))
    if "ticket" in r:
        return {"need_code": True, **r}
    token = users.start_session(r["user"]["id"], request.headers.get("user-agent", ""))
    return _cookie(JSONResponse({"ok": True}), request, token)


@app.post("/api/auth/totp")
def auth_totp(request: Request, body: dict = Body(...)):
    """Step 2 of signing in: a code from the authenticator app or email, or a recovery code."""
    ip = request.client.host if request.client else "?"
    try:
        key = mfa.finish(str(body.get("ticket") or ""), str(body.get("code") or ""), ip)
    except users.SignInError as e:
        raise HTTPException(429 if str(e).startswith("Too many") else 401, str(e))
    if key == "install":
        if auth_mode() != "password":
            raise HTTPException(401, "That took too long. Sign in again.")
        return _cookie(JSONResponse({"ok": True}), request, users.new_shared_session(request.headers.get("user-agent", "")))
    u = users.get(int(key.split(":", 1)[1]))
    if not u or u["disabled"]:
        raise HTTPException(401, "That sign-in is turned off. Ask the owner.")
    token = users.start_session(u["id"], request.headers.get("user-agent", ""))
    return _cookie(JSONResponse({"ok": True}), request, token)


@app.post("/api/auth/code/email")
def auth_code_email(request: Request, body: dict = Body(...)):
    """Step 2: email a sign-in code (when email codes are on for this sign-in)."""
    try:
        mfa.email_for_ticket(str(body.get("ticket") or ""), request.client.host if request.client else "?")
    except users.SignInError as e:
        raise HTTPException(429 if str(e).startswith(("Too many", "A few")) else 400, str(e))
    return {"ok": True}


@app.get("/api/me/devices")
def me_devices(request: Request):
    """Signed-in devices (phones, the Steward app, browsers): each has its own sign-in you can end."""
    if auth_mode() == "open":
        return []
    return users.devices(_user(request), request.cookies.get(users.COOKIE))


@app.delete("/api/me/devices/{device_id}")
def me_device_end(device_id: str, request: Request):
    if auth_mode() == "open" or not users.end_device(_user(request), device_id):
        raise HTTPException(404, "That device is already signed out")
    return {"ok": True}


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    users.end_session(request.cookies.get(users.COOKIE))
    users.end_shared_session(request.cookies.get(users.COOKIE), users.current_shared_secret())
    return _cookie(JSONResponse({"ok": True}), request, None)


def _me_or_401(request: Request) -> dict:
    u = _user(request)
    if not u:
        raise HTTPException(400, "Add an owner sign-in first (Settings > People and sign-in)")
    return users.get(u["id"])


@app.post("/api/me/password")
def me_password(request: Request, body: dict = Body(...)):
    if auth_mode() == "password":
        # The shared password: setting one here replaces STEWARD_PASSWORD and signs everyone else out
        if not users.shared_ok(config.USERNAME, str(body.get("current") or "")):
            raise HTTPException(400, "Your current password isn't right")
        try:
            users.set_shared_password(str(body.get("new") or ""))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return _cookie(JSONResponse({"ok": True}), request, users.new_shared_session(request.headers.get("user-agent", "")))
    try:
        users.change_password(_me_or_401(request), body.get("current"), body.get("new"), request.cookies.get(users.COOKIE))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


# ------------------------------- forgotten passwords -------------------------------
def _reset_err(e: Exception):
    msg = str(e)
    return HTTPException(429 if msg.startswith("Too many") or msg.startswith("A few codes") else 400, msg)


@app.post("/api/auth/reset/options")
def reset_options(body: dict = Body(...)):
    mode = auth_mode()
    if mode == "open":
        raise HTTPException(400, "Steward has no password to reset")
    acct = recovery.account(str(body.get("username") or ""))
    return {"mode": mode, "methods": recovery.methods(acct)}


@app.post("/api/auth/reset/email")
def reset_email(request: Request, body: dict = Body(...)):
    try:
        recovery.send_code(recovery.account(str(body.get("username") or "")), request.client.host if request.client else "?")
    except recovery.ResetError as e:
        raise _reset_err(e)
    return {"ok": True}


@app.post("/api/auth/reset/verify")
def reset_verify(request: Request, body: dict = Body(...)):
    acct = recovery.account(str(body.get("username") or ""))
    try:
        return {"ticket": recovery.verify(acct, str(body.get("method") or ""), body, request.client.host if request.client else "?")}
    except recovery.ResetError as e:
        raise _reset_err(e)


@app.post("/api/auth/reset/finish")
def reset_finish(request: Request, body: dict = Body(...)):
    try:
        recovery.finish(str(body.get("ticket") or ""), str(body.get("password") or ""))
    except (recovery.ResetError, ValueError) as e:
        raise _reset_err(e)
    # Signed out everywhere, this browser too: sign in again with the new password (and 2FA, if on)
    return _cookie(JSONResponse({"ok": True}), request, None)


def _my_reset_key(request: Request) -> str:
    u = _user(request)
    if u:
        return f"user:{u['id']}"
    if auth_mode() == "password":
        return "install"
    raise HTTPException(400, "Steward has no password yet, so there's nothing to recover")


def _check_my_password(request: Request, pw: str) -> None:
    u = _user(request)
    ok = users.check_password(pw or "", users.get(u["id"])["pw_hash"]) if u else users.shared_ok(config.USERNAME, pw)
    if not ok:
        raise HTTPException(400, "Your current password isn't right")


@app.get("/api/me/recovery")
def my_recovery(request: Request):
    """What the Profile page shows under Password and recovery."""
    mode = auth_mode()
    if mode == "open":
        return {"mode": mode}
    key = _my_reset_key(request)
    u = _user(request)
    email = users.get(u["id"])["email"] if u else settings.get("profile_email")
    return {"mode": mode, "username": u["username"] if u else config.USERNAME or None, "questions": recovery.questions(key),
            "choices": recovery.QUESTIONS, "how_many": recovery.HOW_MANY, "email": email or None, "smtp": bool(config.SMTP_HOST),
            "totp": mfa.has_totp(key), "mfa": mfa.status(key), "app_password": mode == "password" and bool(users.shared_pw_hash())}


@app.put("/api/me/recovery/questions")
def my_questions(request: Request, body: dict = Body(...)):
    key = _my_reset_key(request)
    _check_my_password(request, str(body.get("password") or ""))
    try:
        recovery.set_questions(key, body.get("items") or [])
    except ValueError as e:
        raise HTTPException(400, str(e))
    return my_recovery(request)


# Two-step sign-in, for a personal sign-in or the shared password (app/mfa.py).
# Turning a way on or off needs the current password; turning one on signs out other devices.
def _mfa_err(e: Exception):
    msg = str(e)
    return HTTPException(429 if msg.startswith("A few") else 400, msg)


def _mfa_on(request: Request, key: str, codes: list[str] | None) -> JSONResponse:
    """After a way is turned on: other devices must sign in again with the code; this one stays in."""
    token = request.cookies.get(users.COOKIE)
    if key == "install":
        with db.connect() as c:
            c.execute("DELETE FROM shared_sessions")
        token = users.new_shared_session(request.headers.get("user-agent", ""))
    else:
        keep = hashlib.sha256(token.encode()).hexdigest() if token else ""
        with db.connect() as c:
            c.execute("DELETE FROM sessions WHERE user_id=? AND token_hash != ?", (int(key.split(":", 1)[1]), keep))
        token = None
    resp = JSONResponse({"recovery_codes": codes, "mfa": mfa.status(key)})
    return _cookie(resp, request, token) if token else resp


@app.post("/api/me/2fa/setup")
def me_2fa_setup(request: Request, body: dict = Body(default={})):
    key = _my_reset_key(request)
    _check_my_password(request, str(body.get("password") or ""))
    try:
        return mfa.totp_setup(key)
    except mfa.MfaError as e:
        raise _mfa_err(e)


@app.post("/api/me/2fa/enable")
def me_2fa_enable(request: Request, body: dict = Body(...)):
    key = _my_reset_key(request)
    try:
        return _mfa_on(request, key, mfa.totp_enable(key, str(body.get("code") or "")))
    except mfa.MfaError as e:
        raise _mfa_err(e)


@app.post("/api/me/2fa/disable")
def me_2fa_disable(request: Request, body: dict = Body(...)):
    key = _my_reset_key(request)
    _check_my_password(request, str(body.get("password") or ""))
    mfa.totp_disable(key)
    return {"ok": True, "mfa": mfa.status(key)}


@app.post("/api/me/2fa/email/send")
def me_2fa_email_send(request: Request, body: dict = Body(...)):
    """Sends a code to the profile email, to prove the mail works before turning email codes on."""
    key = _my_reset_key(request)
    _check_my_password(request, str(body.get("password") or ""))
    try:
        mfa.send_email_code(key, "setup")
    except mfa.MfaError as e:
        raise _mfa_err(e)
    return {"ok": True}


@app.post("/api/me/2fa/email/enable")
def me_2fa_email_enable(request: Request, body: dict = Body(...)):
    key = _my_reset_key(request)
    try:
        return _mfa_on(request, key, mfa.email_enable(key, str(body.get("code") or "")))
    except mfa.MfaError as e:
        raise _mfa_err(e)


@app.post("/api/me/2fa/email/disable")
def me_2fa_email_disable(request: Request, body: dict = Body(...)):
    key = _my_reset_key(request)
    _check_my_password(request, str(body.get("password") or ""))
    mfa.email_disable(key)
    return {"ok": True, "mfa": mfa.status(key)}


@app.post("/api/me/2fa/codes")
def me_2fa_codes(request: Request, body: dict = Body(...)):
    """New recovery codes (the old ones stop working)."""
    key = _my_reset_key(request)
    _check_my_password(request, str(body.get("password") or ""))
    if not mfa.enabled(key):
        raise HTTPException(400, "Turn on two-step sign-in first")
    return {"recovery_codes": mfa.regenerate_codes(key), "mfa": mfa.status(key)}


@app.post("/api/me/email/test")
def me_email_test(request: Request):
    """Profile > Send test email: checks the mail settings with the email on your profile, which
    is where sign-in codes and password reset codes go."""
    u = _user(request)
    to = users.get(u["id"])["email"] if u else settings.get("profile_email")
    if not config.SMTP_HOST:
        raise HTTPException(400, "Steward can't send email yet: add STEWARD_SMTP_HOST, STEWARD_SMTP_USER and "
                                 "STEWARD_SMTP_PASSWORD to .env (or the Unraid template) and restart.")
    if not to:
        raise HTTPException(400, "Add your email to your profile and Save first.")
    ip = request.client.host if request.client else "?"
    wait = users._locked(f"testmail|{ip}")
    if wait:
        raise HTTPException(429, f"A few test emails were already sent. Wait {wait // 60 + 1} minutes and try again.")
    users._fail(f"testmail|{ip}")  # counts sends, not mistakes: 5 every 15 minutes
    try:
        alerts.email("Steward test email",
                     "This is a test from Steward (Profile > Send test email).\n\n"
                     "It arrived, so two-step sign-in codes and password reset codes can reach you at this address.", to=to)
    except Exception as e:  # noqa: BLE001 - SMTP raises many kinds
        detail = str(e).strip()[:200]
        raise HTTPException(400, f"Steward couldn't send it ({e.__class__.__name__}{': ' + detail if detail else ''}). "
                                 "Check STEWARD_SMTP_HOST, STEWARD_SMTP_PORT, STEWARD_SMTP_USER and STEWARD_SMTP_PASSWORD. "
                                 "Gmail needs an app password, not your normal one.")
    return {"ok": True, "to": to}


@app.get("/api/me/profile")
def me_profile(request: Request):
    u = _user(request)
    if u:
        u = users.get(u["id"])
        return {"mode": auth_mode(), "display_name": u["display_name"] or u["username"], "username": u["username"],
                "email": u["email"], "photo": u["photo"],
                "birth_year": u["birth_year"], "zip": u["zip"], "state": states.from_zip(u["zip"])}
    s = settings.get_all()
    return {"mode": auth_mode(), "display_name": s["profile_name"] or None, "username": None,
            "email": s["profile_email"] or None, "photo": s["profile_photo"] or None,
            "birth_year": s["birth_year"], "zip": s["zip"], "state": states.from_zip(s["zip"])}


# Profile fields when Steward runs without personal sign-ins, and the settings keys they're kept under
_SHARED_PROFILE = {"display_name": "profile_name", "email": "profile_email", "photo": "profile_photo",
                   "birth_year": "birth_year", "zip": "zip"}


@app.patch("/api/me/profile")
def me_profile_update(request: Request, body: dict = Body(...)):
    u = _user(request)
    try:
        if u:
            users.update_profile(u["id"], body)
        else:
            settings.update({key: body[k] for k, key in _SHARED_PROFILE.items() if k in body})
    except ValueError as e:
        raise HTTPException(400, str(e))
    return me_profile(request)


@app.get("/api/peers")
def get_peers(request: Request):
    if not settings.on("peers"):
        raise HTTPException(404, "Compare with people your age is turned off in Settings")
    year, zip_code = peers.profile_for(_user(request))
    return peers.compare(year, zip_code=zip_code)


@app.get("/api/users")
def get_users():
    return users.listing()


@app.post("/api/users")
def add_user(request: Request, body: dict = Body(...)):
    first = not users.any_users()
    try:
        uid = users.add(body, first=first)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if first:  # the person who just made the owner sign-in stays signed in as it
        token = users.start_session(uid, request.headers.get("user-agent", ""))
        return _cookie(JSONResponse({"id": uid, "first": True}), request, token)
    return {"id": uid}


@app.patch("/api/users/{uid}")
def update_user(request: Request, uid: int, body: dict = Body(...)):
    try:
        users.update(uid, body, _user(request))
    except KeyError:
        raise HTTPException(404, "Not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.delete("/api/users/{uid}")
def delete_user(request: Request, uid: int):
    try:
        users.remove(uid, _user(request))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


# ---------- encrypted backups ----------
@app.get("/api/backup/status")
def backup_status():
    return backup.status()


@app.post("/api/backup")
def make_backup(body: dict = Body(...)):
    try:
        blob = backup.create(str(body.get("passphrase") or ""))
    except backup.BackupError as e:
        raise HTTPException(400, str(e))
    name = f"steward-{dt.datetime.now():%Y-%m-%d-%H%M}.stwbak"
    return Response(blob, media_type="application/octet-stream", headers={"Content-Disposition": f"attachment; filename={name}"})


@app.post("/api/backup/run")
def run_backup_now():
    if not backup.scheduled_passphrase():
        raise HTTPException(400, "Set STEWARD_BACKUP_PASSPHRASE in .env to turn on nightly backups")
    return backup.run_scheduled()


# ---------- Plaid ----------
@app.get("/api/plaid/keys")
def plaid_keys():
    return plaid.key_status()


@app.put("/api/plaid/keys")
def plaid_save_keys(body: dict = Body(...)):
    try:
        return plaid.save_keys(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/plaid/keys/test")
def plaid_test_keys():
    try:
        return plaid.test_keys()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/plaid/keys")
def plaid_remove_keys():
    return plaid.remove_keys()


@app.post("/api/plaid/link-token")
def link_token(body: dict = Body(default={})):
    token = None
    if body.get("item_id"):
        item = db.rows("SELECT access_token_enc FROM items WHERE id=?", (body["item_id"],))
        if item and item[0]["access_token_enc"]:
            token = secure.decrypt(item[0]["access_token_enc"])
    return {"link_token": plaid.link_token(token)}


@app.post("/api/plaid/exchange")
def exchange(body: dict = Body(...)):
    return sync.link_item(body["public_token"])


@app.post("/api/plaid/sandbox-link")
def sandbox_link():
    if plaid.env() != "sandbox":
        raise HTTPException(400, "Only available in sandbox")
    return sync.link_item(plaid.sandbox_public_token())


@app.get("/api/duplicates")
def list_duplicates():
    return duplicates.find()


@app.post("/api/duplicates/merge")
def merge_duplicates():
    return duplicates.merge_all()


@app.post("/api/sync")
def sync_now():
    return sync.sync_all()


@app.delete("/api/items/{item_id}")
def remove_item(item_id: str):
    sync.remove_item(item_id)
    return {"ok": True}


# ---------- demo ----------
@app.post("/api/demo")
def load_demo():
    demo.load()
    ledger.find_transfers()
    return {"ok": True}


@app.delete("/api/demo")
def clear_demo():
    demo.clear()
    return {"ok": True}


# ---------- export ----------
@app.get("/api/export.csv")
def export_csv(q: str = "", category: str = "", account: str = "", month: str = "", business: str = "",
               start: str = "", end: str = "", min_amount: str = "", max_amount: str = "", direction: str = "",
               status: str = ""):
    """Every transaction, or only the ones the Transactions filters show when any are passed."""
    where, params = _tx_where(q, category, account, month, business, start, end, min_amount, max_amount, direction, status)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "account", "name", "merchant", "amount", "category", "business", "split", "note"])
    for t in db.rows("""SELECT t.date, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account, t.name, t.merchant, t.amount, t.category, b.name business,
                               CASE WHEN t.is_split THEN 'yes' ELSE '' END split, t.note
                        FROM tx_lines t JOIN accounts a ON a.id=t.account_id LEFT JOIN businesses b ON b.id=t.business_id
                        WHERE t.tx_id IN (SELECT t.id FROM transactions t WHERE {where})
                        ORDER BY t.date DESC""".format(where=where), params):
        w.writerow(t.values())
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=steward-transactions.csv"})


# ---------- bookkeeping: reconcile, transfers, statements, month-end close ----------
def _ledger(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except KeyError:
        raise HTTPException(404, "Not found")
    except ledger.LedgerError as e:
        raise HTTPException(400, str(e))


@app.get("/api/ledger/income")
def ledger_income(month: str = "", scope: str = "all"):
    return _ledger(ledger.income_statement, month or dt.date.today().strftime("%Y-%m"), scope)


@app.get("/api/ledger/balance")
def ledger_balance(month: str = ""):
    return _ledger(ledger.balance_sheet, month or dt.date.today().strftime("%Y-%m"))


@app.get("/api/ledger/year/income")
def ledger_year_income(end: str = "", scope: str = "all"):
    """The 12 months ending on `end` (default today) beside the 12 months before."""
    return _ledger(ledger.income_statement_year, end or dt.date.today().isoformat(), scope)


@app.get("/api/ledger/year/balance")
def ledger_year_balance(end: str = ""):
    return _ledger(ledger.balance_sheet_year, end or dt.date.today().isoformat())


@app.get("/api/ledger/months")
def ledger_months():
    return {"months": ledger.close_status(), "current": dt.date.today().strftime("%Y-%m")}


@app.post("/api/ledger/close/{month}")
def ledger_close(month: str, request: Request):
    u = _user(request)
    return _ledger(ledger.close_month, month, (u.get("display_name") or u.get("username")) if u else None)


@app.delete("/api/ledger/close/{month}")
def ledger_reopen(month: str):
    return _ledger(ledger.reopen_month, month)


@app.get("/api/reconcile")
def reconcile_overview():
    return {"accounts": ledger.reconcile_overview()}


@app.get("/api/reconcile/{account_id}")
def reconcile_get(account_id: str):
    return _ledger(ledger.reconcile_state, account_id)


@app.post("/api/reconcile/{account_id}")
def reconcile_start(account_id: str, body: dict = Body(...)):
    return _ledger(ledger.start_reconcile, account_id, body)


@app.delete("/api/reconcile/{account_id}")
def reconcile_cancel(account_id: str):
    return _ledger(ledger.cancel_reconcile, account_id)


@app.post("/api/reconcile/{account_id}/clear-all")
def reconcile_clear_all(account_id: str, body: dict = Body(default={})):
    return _ledger(ledger.clear_through, account_id, body.get("cleared", True) not in (False, 0, "0"))


@app.post("/api/reconcile/{account_id}/finish")
def reconcile_finish(account_id: str, body: dict = Body(default={})):
    return _ledger(ledger.finish_reconcile, account_id, bool(body.get("force")))


@app.post("/api/reconcile/{account_id}/undo")
def reconcile_undo(account_id: str):
    return _ledger(ledger.undo_reconcile, account_id)


@app.put("/api/transactions/{tx_id}/cleared")
def tx_cleared(tx_id: str, body: dict = Body(...)):
    return _ledger(ledger.set_cleared, tx_id, bool(body.get("cleared")))


@app.get("/api/transfers")
def transfers():
    return ledger.find_transfers()


@app.post("/api/transfers")
def transfer_decide(body: dict = Body(...)):
    return _ledger(ledger.decide_transfer, str(body.get("out_id") or ""), str(body.get("in_id") or ""), bool(body.get("confirm")))


@app.delete("/api/transfers/{tx_id}")
def transfer_unmatch(tx_id: str):
    return _ledger(ledger.unmatch_transfer, tx_id)


app.mount("/static", StaticFiles(directory=config.ROOT / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(config.ROOT / "static" / "index.html")


@app.get("/login")
def login_page(request: Request):
    mode = auth_mode()
    if mode == "open" or _user(request) or getattr(request.state, "shared", False):
        return RedirectResponse("/", status_code=303)  # nothing to sign in to, or already signed in
    return FileResponse(config.ROOT / "static" / "login.html")


# Installable app (PWA): the manifest and the service worker must be served from the root
@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(config.ROOT / "static" / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(config.ROOT / "static" / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})
