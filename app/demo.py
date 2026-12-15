"""Generates ~13 months of realistic fake data so the app can be explored before any bank is linked."""
import datetime as dt
import random

from . import categorize, db

DEMO_ITEM = "demo-item"
ACCOUNTS = [
    # id, name, type, subtype, starting balance (as banks report it: owed amount is positive for credit/loan)
    ("demo-chk", "Everyday Checking", "depository", "checking", 4800.0),
    ("demo-sav", "High-Yield Savings", "depository", "savings", 14500.0),
    ("demo-cc", "Rewards Visa", "credit", "credit card", 0.0),
    ("demo-brk", "Brokerage", "investment", "brokerage", 36000.0),
    ("demo-401k", "401(k)", "investment", "401k", 81000.0),
    ("demo-disc", "Discover It Card", "credit", "credit card", 4650.0),
    ("demo-auto", "Auto Loan", "loan", "auto", 17500.0),
    ("demo-stu", "Student Loan", "loan", "student", 11900.0),
    ("demo-mtg", "Mortgage", "loan", "mortgage", 268000.0),
    ("demo-home", "Home", "property", "real estate", 371000.0),
    ("demo-truck", "Pickup Truck", "property", "vehicle", 41500.0),
]


def load(days: int = 400, seed: int = 7) -> None:
    rnd = random.Random(seed)
    clear()
    bal = {a[0]: a[4] for a in ACCOUNTS}
    acct_type = {a[0]: a[2] for a in ACCOUNTS}
    txs: list[tuple] = []
    snaps: list[tuple] = []
    n = 0

    def tx(day, acct, name, amount):
        nonlocal n
        n += 1
        txs.append((f"demo-tx-{n}", acct, day.isoformat(), name, None, round(amount, 2)))
        if acct_type[acct] in ("credit", "loan"):
            bal[acct] -= amount
        else:
            bal[acct] += amount

    start = dt.date.today() - dt.timedelta(days=days)
    for i in range(days + 1):
        d = start + dt.timedelta(days=i)
        dom, dow = d.day, d.weekday()
        if dom in (1, 15):
            tx(d, "demo-chk", "EMPLOYER PAYROLL DIRECT DEP", 2950.00)
            bal["demo-401k"] += 610
        if dom == 10 and d.month != 3:  # one quiet month a year between contracts
            tx(d, "demo-chk", "NORTHWIND CONSULTING CLIENT DEPOSIT", rnd.choice([1850, 2400, 3100, 3650]))
        if (d.month, dom) in ((1, 15), (4, 15), (6, 15), (9, 15)):
            tx(d, "demo-chk", "IRS USATAXPYMT 1040ES", -2400.00)  # quarterly estimated tax for the side business
        # The consulting business's own costs, on the rewards card
        if dom == 6:
            tx(d, "demo-cc", "ADOBE *CREATIVE CLOUD", -59.99)
            tx(d, "demo-cc", "MICROSOFT 365 BUSINESS", -12.50)
        if dom == 9:
            tx(d, "demo-cc", "AWS AMAZON WEB SERVICES", -rnd.uniform(18, 42))
            tx(d, "demo-cc", "ZOOM.US 888-799-9666", -15.99)
        if dom == 14 and d.month % 2 == 0:
            tx(d, "demo-cc", "STAPLES 00231", -rnd.uniform(25, 90))
        if dom == 19 and d.month in (3, 9):
            tx(d, "demo-cc", "LINKEDIN PREMIUM BUSINESS", -59.99)
        # A Discover card with a balance being paid down, and a student loan
        if dom == 18:
            tx(d, "demo-chk", "DISCOVER E-PAYMENT", -175.00)
            tx(d, "demo-disc", "INTERNET PAYMENT - THANK YOU", 175.00)
        if dom == 25 and bal["demo-disc"] > 0:
            tx(d, "demo-disc", "INTEREST CHARGE ON PURCHASES", -round(bal["demo-disc"] * 0.2724 / 12, 2))
        if dom == 20:
            tx(d, "demo-chk", "NELNET STUDENT LOAN PMT", -215.00)
            bal["demo-stu"] -= 215.00 * 0.73
        if dow == 6 and rnd.random() < 0.35:
            tx(d, "demo-chk", "ZELLE FROM LAKESIDE EVENTS - PHOTO SESSION", rnd.choice([75, 110, 150, 220]))
            # Category is Transfer by keyword; a user rule turns it into Income (see below)
        if dom == 1:
            tx(d, "demo-chk", "ROCKET MORTGAGE PAYMENT", -1875.00)
            bal["demo-mtg"] -= 1875.00 * 0.27  # principal share of the payment
        if dom == 3:
            tx(d, "demo-chk", "DUKE ENERGY ELECTRIC", -rnd.uniform(95, 210))
            tx(d, "demo-chk", "XFINITY INTERNET", -79.99)
            tx(d, "demo-chk", "VERIZON WIRELESS", -96.40)
        if dom == 5:
            tx(d, "demo-chk", "AUTO LOAN PAYMENT ALLY", -435.00)
            bal["demo-auto"] -= 435.00 * 0.88  # the rest is interest
        if dom == 8:
            tx(d, "demo-chk", "GEICO AUTO INSURANCE", -138.50)
        if dom == 16:
            tx(d, "demo-chk", "ONLINE TRANSFER TO SAVINGS", -1700)
            tx(d, "demo-sav", "ONLINE TRANSFER FROM CHECKING", 1700)
            tx(d, "demo-chk", "VANGUARD BROKERAGE BUY", -500)
            bal["demo-brk"] += 500
        if dom == 28:
            tx(d, "demo-sav", "INTEREST PAID", bal["demo-sav"] * 0.042 / 12)
        if dom == 22 and bal["demo-cc"] > 0:
            pay = round(bal["demo-cc"], 2)
            tx(d, "demo-chk", "CHASE CREDIT CARD AUTOPAY", -pay)
            tx(d, "demo-cc", "PAYMENT THANK YOU", pay)
        # Card spending
        if dom == 12:
            # Netflix raised its price two months ago
            tx(d, "demo-cc", "NETFLIX.COM", -15.49 if (dt.date.today() - d).days > 50 else -17.99)
            if (dt.date.today() - d).days > 100:  # a streaming service cancelled three months ago
                tx(d, "demo-cc", "HULU 877-8244858", -18.99)
            tx(d, "demo-cc", "SPOTIFY USA", -11.99)
            tx(d, "demo-cc", "PLANET FITNESS", -24.99)
        if dow in (2, 6):
            tx(d, "demo-cc", rnd.choice(["KROGER #412", "PUBLIX SUPER MARKET", "COSTCO WHSE", "ALDI 77"]), -rnd.uniform(55, 210))
        if rnd.random() < 0.35:
            tx(d, "demo-cc", rnd.choice(["CHICK-FIL-A", "CHIPOTLE ONLINE", "OLIVE GARDEN RESTAURANT", "DOORDASH*TACOS", "MOD PIZZA"]), -rnd.uniform(11, 68))
        if dow < 5 and rnd.random() < 0.4:
            tx(d, "demo-cc", "STARBUCKS STORE 2231", -rnd.uniform(4.5, 9.5))
        if dow == 4 or (dow == 1 and rnd.random() < 0.5):
            tx(d, "demo-cc", rnd.choice(["SHELL OIL 5741", "EXXONMOBIL 9921", "QUIKTRIP 118"]), -rnd.uniform(38, 66))
        if rnd.random() < 0.18:
            tx(d, "demo-cc", rnd.choice(["AMAZON.COM*2K4", "TARGET 00123", "HOME DEPOT 6611", "BEST BUY 412"]), -rnd.uniform(15, 180))
        if rnd.random() < 0.04:
            tx(d, "demo-cc", rnd.choice(["CVS/PHARMACY", "WALGREENS #8812"]), -rnd.uniform(8, 60))
        if rnd.random() < 0.03:
            tx(d, "demo-cc", rnd.choice(["AMC THEATRES", "TICKETMASTER", "STEAM GAMES"]), -rnd.uniform(18, 120))
        if rnd.random() < 0.006:
            tx(d, "demo-cc", rnd.choice(["DELTA AIR LINES", "MARRIOTT HOTELS", "AIRBNB"]), -rnd.uniform(250, 900))
        # A house gains ~3.5% a year and a truck loses ~14%
        bal["demo-home"] *= 1.035 ** (1 / 365) * (1 + rnd.gauss(0, 0.0004))
        bal["demo-truck"] *= 0.86 ** (1 / 365)
        # Markets
        bal["demo-brk"] *= 1 + rnd.gauss(0.00035, 0.009)
        bal["demo-401k"] *= 1 + rnd.gauss(0.0003, 0.0075)
        for aid, t in acct_type.items():
            b = bal[aid]
            snaps.append((d.isoformat(), aid, round(-b if t in ("credit", "loan") else b, 2)))

    with db.connect() as c:
        c.execute("INSERT INTO items (id, institution, status, is_demo, last_synced) VALUES (?, 'Demo Bank', 'ok', 1, ?)",
                  (DEMO_ITEM, dt.datetime.now().isoformat(timespec="seconds")))
        for aid, name, typ, sub, _ in ACCOUNTS:
            c.execute("INSERT INTO accounts (id, item_id, name, mask, type, subtype, balance) VALUES (?,?,?,?,?,?,?)",
                      (aid, DEMO_ITEM, name, str(rnd.randint(1000, 9999)), typ, sub, round(bal[aid], 2)))
        c.executemany("""INSERT INTO transactions (id, account_id, date, name, merchant, amount, category, category_source)
                         VALUES (?,?,?,?,?,?, 'Other', 'default')""", txs)
        c.executemany("INSERT OR REPLACE INTO snapshots (date, account_id, balance) VALUES (?,?,?)", snaps)
        categorize.save_simple_rule(c, "lakeside events", "Income")
        _demo_holdings(c, rnd, bal)
        categorize.recategorize_all(c)
    _demo_bills()
    _demo_receipts(rnd)
    _demo_goals()
    _demo_business()
    _demo_planning()
    _demo_credit()
    _demo_mileage()
    _demo_documents()
    from . import alerts
    with db.connect() as c:
        c.execute("DELETE FROM alerts")
    alerts.check(notify=False)


HOLDINGS = {
    # account: [(ticker, name, type, share of account, price, gain %)]
    "demo-brk": [("VTI", "Vanguard Total Stock Market ETF", "etf", 0.42, 305.12, 0.31),
                 ("VXUS", "Vanguard Total International Stock ETF", "etf", 0.16, 68.40, 0.12),
                 ("AAPL", "Apple Inc.", "equity", 0.10, 248.30, 0.55),
                 ("MSFT", "Microsoft Corp.", "equity", 0.09, 512.75, 0.38),
                 ("BND", "Vanguard Total Bond Market ETF", "etf", 0.15, 73.10, -0.02),
                 ("BTC-USD", "Bitcoin", "cryptocurrency", 0.05, 108250.00, 0.62),
                 ("CUR:USD", "Cash", "cash", 0.03, 1.00, 0.0)],
    "demo-401k": [("FXAIX", "Fidelity 500 Index Fund", "mutual fund", 0.55, 228.40, 0.44),
                  ("VTTSX", "Vanguard Target Retirement 2060", "mutual fund", 0.35, 52.85, 0.27),
                  ("FXNAX", "Fidelity U.S. Bond Index Fund", "mutual fund", 0.10, 10.62, -0.04)],
}


def _demo_holdings(c, rnd, bal) -> None:
    for aid, rows in HOLDINGS.items():
        for ticker, name, typ, share, price, gain in rows:
            sid = f"demo:{ticker}"
            value = round(bal[aid] * share, 2)
            c.execute("INSERT OR REPLACE INTO securities (id, name, ticker, type, price, price_as_of) VALUES (?,?,?,?,?,?)",
                      (sid, name, None if typ == "cash" else ticker, typ, price, dt.date.today().isoformat()))
            c.execute("INSERT OR REPLACE INTO holdings VALUES (?,?,?,?,?,?)",
                      (aid, sid, round(value / price, 4), price, value, round(value / (1 + gain), 2)))


def _demo_bills() -> None:
    from . import bills
    today = dt.date.today()

    def nxt(day: int) -> str:  # next time this day of the month comes round
        d = today.replace(day=day)
        return (d if d > today else (d.replace(day=1) + dt.timedelta(days=32)).replace(day=day)).isoformat()

    checking, card = "demo-chk", "demo-cc"
    for b in [
        dict(name="Rocket Mortgage", category="Housing", amount=1875, due_date=nxt(1), pay_url="https://www.rocketmortgage.com", account_id=checking, match="rocket mortgage", autopay=True),
        dict(name="Duke Energy electric", category="Utilities", amount=None, due_date=nxt(3), pay_url="https://www.duke-energy.com/my-account/sign-in", account_id=checking, match="duke energy"),
        dict(name="Xfinity internet", category="Utilities", amount=79.99, due_date=nxt(3), pay_url="https://www.xfinity.com/pay", account_id=checking, match="xfinity"),
        dict(name="Verizon Wireless", category="Utilities", amount=96.40, due_date=nxt(3), pay_url="https://www.verizon.com/signin", account_id=checking, match="verizon"),
        dict(name="Discover card", category="Credit Card Payment", amount=175, due_date=nxt(18), pay_url="https://www.discover.com", account_id=checking, match="discover e-payment", autopay=True, notes="Paying it down: 27.24% APR"),
        dict(name="Nelnet student loan", category="Loan Payment", amount=215, due_date=nxt(20), pay_url="https://www.nelnet.com", account_id=checking, match="nelnet", autopay=True),
        dict(name="Ally auto loan", category="Loan Payment", amount=435, due_date=nxt(5), pay_url="https://www.ally.com", account_id=checking, match="auto loan payment", autopay=True),
        dict(name="GEICO auto insurance", category="Insurance", amount=138.50, due_date=nxt(8), pay_url="https://www.geico.com", account_id=checking, match="geico"),
        dict(name="Chase Visa", category="Credit Card Payment", amount=None, due_date=nxt(22), pay_url="https://www.chase.com", account_id=checking, match="chase credit card", autopay=True, notes="Pays the full statement balance"),
        dict(name="Netflix", category="Subscriptions", amount=15.49, due_date=nxt(12), pay_url="https://www.netflix.com/account", account_id=card, match="netflix"),
        dict(name="Waste Management", category="Utilities", amount=42.00, frequency="quarterly",
             due_date=(today - dt.timedelta(days=3)).isoformat(), pay_url="https://www.wm.com/us/en/mywm", match="waste management"),
    ]:
        bills.add(b)


ITEMS = {
    "grocery": ["BANANAS", "2% MILK GAL", "EGGS LG 18CT", "CHICKEN BREAST", "BREAD WHEAT", "COFFEE BEANS", "SPINACH", "CHEDDAR BLOCK", "OLIVE OIL", "RICE 5LB"],
    "restaurant": ["SOUP SALAD BRDSTX", "CHKN ALFREDO", "TOUR OF ITALY", "ICED TEA", "LEMONADE"],
    "hardware": ["DECK SCREWS 5LB", "WOOD STAIN QT", "PAINT BRUSH SET", "LED BULB 4PK", "CAULK WHT", "SANDPAPER 220"],
}


def receipt_image(store: str, address: str, day: dt.date, kind: str, total: float, rnd, extra: list[str] = ()) -> bytes:
    """A receipt-looking JPEG, so the demo has something real to read and match."""
    import io
    from PIL import Image, ImageDraw, ImageFont
    subtotal = round(total / 1.07, 2)
    tax = round(total - subtotal, 2)
    names = rnd.sample(ITEMS[kind], k=min(5, len(ITEMS[kind])))
    weights = [rnd.uniform(0.5, 1.5) for _ in names]
    prices = [round(subtotal * w / sum(weights), 2) for w in weights]
    prices[-1] = round(subtotal - sum(prices[:-1]), 2)
    lines = [store.upper(), address, "", f"{day.strftime('%m/%d/%Y')}   {rnd.randint(8, 20):02d}:{rnd.randint(0, 59):02d}", ""]
    lines += [f"{n:<22}{p:>8.2f}" for n, p in zip(names, prices)]
    lines += ["", f"{'SUBTOTAL':<22}{subtotal:>8.2f}", f"{'TAX 7.0%':<22}{tax:>8.2f}", f"{'TOTAL':<22}{total:>8.2f}", "",
              *extra, "", "THANK YOU"]
    try:
        font = ImageFont.truetype("DejaVuSansMono.ttf", 22)
    except OSError:
        font = ImageFont.load_default(size=22)
    img = Image.new("RGB", (520, 60 + 30 * len(lines)), "white")
    d = ImageDraw.Draw(img)
    for i, l in enumerate(lines):
        w = d.textlength(l, font=font)
        x = (520 - w) / 2 if i < 2 or l == "THANK YOU" else 40
        d.text((x, 30 + 30 * i), l, fill="black", font=font)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    return out.getvalue()


def _demo_receipts(rnd) -> None:
    from . import receipts

    def latest(pattern: str):
        r = db.rows("SELECT * FROM transactions WHERE name LIKE ? AND date <= ? ORDER BY date DESC LIMIT 1",
                    (pattern, (dt.date.today() - dt.timedelta(days=2)).isoformat()))
        return r[0] if r else None

    shown = []
    g = latest("KROGER%") or latest("PUBLIX%")
    if g:  # exact amount: matched automatically
        shown.append(("demo-receipt-grocery.jpg", receipt_image("Kroger", "4120 N MAIN ST", dt.date.fromisoformat(g["date"]),
                                                               "grocery", -g["amount"], rnd, ["VISA ************4471"])))
    r = latest("OLIVE GARDEN%")
    if r:  # the card charge includes a tip, so it is offered as a suggestion instead
        before_tip = round(-r["amount"] / 1.2, 2)
        shown.append(("demo-receipt-dinner.jpg", receipt_image("Olive Garden", "ITALIAN KITCHEN #1182", dt.date.fromisoformat(r["date"]),
                                                              "restaurant", before_tip, rnd, ["SERVER: MARIA  TABLE 12"])))
    h = dt.date.today() - dt.timedelta(days=6)  # paid cash: no transaction to match
    shown.append(("demo-receipt-hardware.jpg", receipt_image("Ace Hardware", "88 OAK RIDGE RD", h, "hardware", 47.18, rnd, ["CASH      50.00", "CHANGE     2.82"])))
    for name, data in shown:
        receipts.add(data, name)


def _demo_goals() -> None:
    from . import goals
    today = dt.date.today()
    goals.add({"name": "Emergency fund", "target": 30000, "account_id": "demo-sav",
               "target_date": today.replace(year=today.year + 1, day=1).isoformat(), "notes": "Six months of core spending"})
    gid = goals.add({"name": "Family vacation", "target": 6000, "target_date": (today + dt.timedelta(days=240)).isoformat()})
    for i, amt in enumerate([500, 500, 400, 600]):
        goals.deposit(gid, {"amount": amt, "date": (today - dt.timedelta(days=30 * (4 - i))).isoformat()})
    goals.add({"name": "New camera lens", "target": 450, "starting_amount": 450, "notes": "Portrait lens and a spare battery"})


def _demo_business() -> None:
    """A consulting LLC and photography as two businesses, with rules that tag their money, and two
    split purchases."""
    from . import business, splits, taxes
    flex = business.add({"name": "Northwind Consulting LLC", "kind": "llc"})
    ref = business.add({"name": "Photography", "kind": "side_gig"})
    with db.connect() as c:
        c.execute("UPDATE rules SET business_id=? WHERE pattern='lakeside events'", (ref,))
        for pattern, cat, biz in [("northwind", None, flex), ("adobe", "Software & Services", flex), ("microsoft 365", "Software & Services", flex),
                                  ("aws amazon web services", "Software & Services", flex), ("zoom.us", "Software & Services", flex),
                                  ("staples", "Office Supplies", flex), ("linkedin premium", "Advertising", flex)]:
            c.execute("INSERT INTO rules (pattern, category, business_id) VALUES (?,?,?)", (pattern, cat, biz))
        c.execute("INSERT INTO rules (pattern, match_type, direction, amount_min, category, priority) VALUES ('costco', 'contains', 'out', 250, 'Shopping', 5)")
        categorize.recategorize_all(c)
    # A Costco run that was partly household stuff, and a Best Buy laptop for the consulting business
    for name, parts in (("COSTCO WHSE", [("Groceries", 0.7, None), ("Shopping", 0.3, None)]),
                        ("BEST BUY 412", [("Equipment", 0.8, flex), ("Shopping", 0.2, None)])):
        t = db.rows("SELECT id, amount FROM transactions WHERE name=? AND amount < -60 ORDER BY date DESC LIMIT 1", (name,))
        if t:
            total = -t[0]["amount"]
            first = round(total * parts[0][1], 2)
            splits.save(t[0]["id"], [{"category": parts[0][0], "amount": first, "business_id": parts[0][2]},
                                     {"category": parts[1][0], "amount": round(total - first, 2), "business_id": parts[1][2]}])
    taxes.set_profile({"filing_status": "single", "w2_wages": 96000, "state_rate": 0})


def _demo_planning() -> None:
    from . import debts, forecast, settings
    today = dt.date.today()
    if settings.get("forecast_floor") == settings.DEFAULTS["forecast_floor"]:
        settings.update({"forecast_floor": 3000})
    forecast.add_item({"name": "Wedding shoot balance due", "amount": 450, "date": (today + dt.timedelta(days=17)).isoformat()})
    forecast.add_item({"name": "New truck tires", "amount": -780, "date": (today + dt.timedelta(days=33)).isoformat()})
    forecast.add_item({"name": "County property taxes", "amount": -4150, "date": (today + dt.timedelta(days=26)).isoformat()})
    for aid, terms in {"demo-cc": {"apr": 24.99, "credit_limit": 15000, "include": False},
                       "demo-disc": {"apr": 27.24, "min_payment": 120, "credit_limit": 8000},
                       "demo-auto": {"apr": 6.9, "min_payment": 435}, "demo-stu": {"apr": 5.8, "min_payment": 215},
                       "demo-mtg": {"apr": 6.25, "min_payment": 1369, "include": False}}.items():
        debts.save_terms(aid, terms)


def _demo_credit() -> None:
    from . import credit
    today = dt.date.today()
    rnd = random.Random(11)
    fico = 728
    for i in range(13, -1, -1):
        d = (today.replace(day=1) - dt.timedelta(days=30 * i)).replace(day=min(today.day, 28))
        fico += rnd.choice([2, 3, 4, 1, 5]) - (14 if i == 3 else 0)  # a dip after a new card application
        credit.add_score({"date": d.isoformat(), "score": fico, "bureau": "Experian", "model": "FICO 8"}, "import")
        if i % 3 == 0:
            credit.add_score({"date": d.isoformat(), "score": fico + rnd.randint(-12, 6), "bureau": "TransUnion", "model": "VantageScore 3.0"}, "import")
            credit.add_score({"date": d.isoformat(), "score": fico + rnd.randint(-15, 4), "bureau": "Equifax", "model": "VantageScore 3.0"}, "import")
    for it in [
        {"kind": "account", "bureau": "All three", "name": "Ally Financial (auto loan)", "date": (today - dt.timedelta(days=700)).isoformat(), "status": "known"},
        {"kind": "account", "bureau": "All three", "name": "Discover Bank", "date": (today - dt.timedelta(days=1400)).isoformat(), "status": "known"},
        {"kind": "inquiry", "bureau": "Experian", "name": "Capital One", "date": (today - dt.timedelta(days=95)).isoformat(), "detail": "Credit card application", "status": "known"},
        {"kind": "inquiry", "bureau": "TransUnion", "name": "Synchrony Bank", "date": (today - dt.timedelta(days=6)).isoformat(), "detail": "Hard inquiry", "status": "new"},
    ]:
        credit.add_item(it, "import")


VENUES = [("Riverside Event Center", 24.5), ("Memorial Gardens", 38.0), ("North County Fairgrounds", 18.2),
          ("Lakeview High School", 12.7), ("Hillcrest Country Club", 61.4)]


def _demo_mileage() -> None:
    """Weekend photo shoots and monthly client visits this year, and two overnight shoots with per diem."""
    from . import mileage
    biz = {b["name"]: b["id"] for b in db.rows("SELECT id, name FROM businesses")}
    rnd = random.Random(5)
    today = dt.date.today()
    d = dt.date(today.year, 1, 1)
    with db.connect() as c:
        while d <= today:
            if d.weekday() == 5 and rnd.random() < 0.7 and "Photography" in biz:
                place, miles = rnd.choice(VENUES)
                role = rnd.choice(["Event coverage", "Portrait session", "Event coverage", "Team photos"])
                level = rnd.choice(["birthday party", "senior portraits", "corporate event", "youth league", "engagement"])
                c.execute("INSERT INTO trips (date, business_id, purpose, start, destination, miles, round_trip, parking_tolls) VALUES (?,?,?,?,?,?,1,?)",
                          (d.isoformat(), biz["Photography"], f"{role}, {level}", "Home", place, miles, rnd.choice([0, 0, 0, 5, 8])))
            if d.day == 12 and "Northwind Consulting LLC" in biz:
                c.execute("INSERT INTO trips (date, business_id, purpose, start, destination, miles, round_trip, parking_tolls) VALUES (?,?,?,?,?,?,1,?)",
                          (d.isoformat(), biz["Northwind Consulting LLC"], "Client on-site: quarterly systems review", "Home", "Client office, downtown", 27.3, 12))
            d += dt.timedelta(days=1)
    if "Photography" in biz:
        for start, nights, loc in ((dt.date(today.year, 3, 20), 2, "Destination wedding, Springfield"), (dt.date(today.year, 7, 10), 3, "Festival coverage, Riverside")):
            if start < today:
                mileage.add_per_diem({"start_date": start.isoformat(), "end_date": (start + dt.timedelta(days=nights)).isoformat(),
                                      "business_id": biz["Photography"], "location": loc, "mie_rate": 74 if "Festival" in loc else 68})


def _pdf(title: str, lines: list[str]) -> bytes:
    import io
    from PIL import Image, ImageDraw, ImageFont
    try:
        big, font = ImageFont.truetype("DejaVuSans-Bold.ttf", 34), ImageFont.truetype("DejaVuSans.ttf", 24)
    except OSError:
        big, font = ImageFont.load_default(size=34), ImageFont.load_default(size=24)
    img = Image.new("RGB", (850, 1100), "white")
    dr = ImageDraw.Draw(img)
    dr.text((60, 60), title, fill="black", font=big)
    dr.line((60, 115, 790, 115), fill="#999", width=2)
    for i, l in enumerate(lines):
        dr.text((60, 150 + 40 * i), l, fill="black", font=font)
    dr.text((60, 1020), "Sample document generated for the Steward demo", fill="#888", font=font)
    out = io.BytesIO()
    img.save(out, "PDF", resolution=100)
    return out.getvalue()


def _demo_documents() -> None:
    from . import documents
    today = dt.date.today()
    y = today.year - 1
    docs = [
        ("w2", f"{y} W-2", "Employer", y, None, 30, ["Wages, tips, other compensation   $96,000.00", "Federal income tax withheld   $11,240.00",
                                                   "Social Security wages   $96,000.00", "Medicare wages   $96,000.00"]),
        ("1099", f"{y} 1099-NEC Lakeside Events", "Lakeside Events", y, None, 30, ["Nonemployee compensation   $4,180.00"]),
        ("insurance", "Auto insurance policy", "State Farm", None, (today + dt.timedelta(days=20)).isoformat(), 30,
         ["Policy period: 6 months", "Pickup Truck", "Liability 100/300/100"]),
        ("insurance", "Homeowners policy", "Allstate", None, (today + dt.timedelta(days=210)).isoformat(), 45, ["Dwelling coverage $380,000"]),
        ("contract", "Consulting agreement", "Client", None, (today + dt.timedelta(days=45)).isoformat(), 60,
         ["Master services agreement", "Term: 12 months", "Rate: $125/hour, net 30"]),
        ("certification", "Remote pilot certificate (drone)", "FAA", None, dt.date(today.year, 12, 31).isoformat(), 45,
         ["Part 107 small UAS", "Recurrent training due by December 31", "Free online course and quiz"]),
        ("id", "Passport", "U.S. Department of State", None, (today + dt.timedelta(days=150)).isoformat(), 180, ["Renew 6 months before travel"]),
    ]
    for kind, title, issuer, year, expires, remind, lines in docs:
        documents.add(_pdf(title, lines), f"demo-doc-{kind}.pdf",
                      {"title": title, "kind": kind, "year": year, "issuer": issuer, "expires": expires, "remind_days": remind})


def clear() -> None:
    from .sync import remove_item
    remove_item(DEMO_ITEM)
    with db.connect() as c:
        c.execute("DELETE FROM rules WHERE pattern IN ('lakeside events', 'referee assignor')")
        for pattern in ("northwind", "adobe", "microsoft 365", "aws amazon web services", "zoom.us", "staples", "linkedin premium", "costco"):
            c.execute("DELETE FROM rules WHERE pattern=? AND (business_id IS NOT NULL OR priority=5)", (pattern,))
        c.execute("DELETE FROM debt_terms WHERE account_id LIKE 'demo-%'")
        # The rest is only the demo's when you haven't linked a real bank or added your own accounts
        real = c.execute("SELECT 1 FROM items WHERE is_demo=0 UNION SELECT 1 FROM accounts WHERE manual=1 LIMIT 1").fetchone()
        if not real:
            for table in ("businesses", "forecast_items", "credit_scores", "credit_items", "tax_payments", "trips", "per_diem"):
                c.execute(f"DELETE FROM {table}")
            c.execute("DELETE FROM settings WHERE key='tax_profile'")
        c.execute("DELETE FROM securities WHERE id LIKE 'demo:%'")
        c.execute("DELETE FROM bills")
        c.execute("DELETE FROM goals")
        c.execute("DELETE FROM goal_deposits")
        c.execute("DELETE FROM alerts")
        c.execute("DELETE FROM subscription_marks")
    from . import receipts
    for r in db.rows("SELECT id FROM receipts WHERE original_name LIKE 'demo-receipt-%'"):
        receipts.remove(r["id"])
    from . import documents
    for r in db.rows("SELECT id FROM documents WHERE original_name LIKE 'demo-doc-%'"):
        documents.remove(r["id"])
