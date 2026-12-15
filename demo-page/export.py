"""Exports a fresh demo dataset for the interactive demo page.

Usage: STEWARD_DATA_DIR=/tmp/some-empty-dir python3 demo-page/export.py out.json
then:  python3 demo-page/build.py out.json
"""
import base64
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import (alerts, budgets, business, credit, db, debts, demo, digest, documents, forecast,  # noqa: E402
                 independence, insights, mileage, receipts, settings, subscriptions, taxes)

db.init()
demo.load()
budgets.fill_from_history()
R = db.rows
today = dt.date.today().isoformat()
out = {
    "today": today,
    "accounts": R("SELECT id,name,mask,type,subtype,balance,hidden,manual,annual_change,acquired,address,value_source,value_date,base_value FROM accounts"),
    "tx": [[t["id"], t["account_id"], t["date"], t["name"], t["amount"], t["category"], t["category_source"], t["business_id"], t["business_source"]]
           for t in R("SELECT * FROM transactions ORDER BY date DESC, id DESC")],
    "snaps": {}, "securities": R("SELECT * FROM securities"), "holdings": R("SELECT * FROM holdings"),
    "rules": R("SELECT * FROM rules"), "budgets": R("SELECT * FROM budgets"), "bills": R("SELECT * FROM bills"),
    "receipts": [],
    "settings": settings.public(),
    "alerts": alerts.listing()["items"],
    "subscriptions": subscriptions.report(),
    "health": insights.health(),
    "milestones": insights.milestones(),
    "goals": R("SELECT * FROM goals"),
    "goal_deposits": R("SELECT * FROM goal_deposits"),
    "businesses": business.listing(),
    "splits": R("SELECT * FROM transaction_splits"),
    "forecast": {f"{d}-{s}": forecast.forecast(d, s) for d in (30, 60, 90) for s in ("checking", "all")},
    "forecast_items": R("SELECT * FROM forecast_items"),
    "debts": debts.debts(),
    "credit": credit.report(),
}
years = business.report(dt.date.today().year, None)["years"]
out["business_reports"] = {f"{y}-{b}": business.report(y, b or None) for y in years for b in [0] + [x["id"] for x in out["businesses"]]}
out["taxes"] = {y: taxes.estimate(y) for y in years}
for r in R("SELECT * FROM receipts"):
    data = receipts.path_of(r).read_bytes()
    out["receipts"].append({k: r[k] for k in ("id", "original_name", "content_type", "merchant", "date", "total", "transaction_id", "matched_by", "note")}
                           | {"uploaded": today, "file_url": f"data:{r['content_type']};base64," + base64.b64encode(data).decode()})
out["settings"]["assistant_ready"] = True  # the demo answers with a canned note instead of calling Claude
out["mileage"] = {f"{y}-{b}": mileage.report(y, b or None) for y in years for b in [0] + [x["id"] for x in out["businesses"]]}
out["independence"] = independence.report()
docs = documents.listing()
for d in docs["documents"]:
    raw = documents.path_of(d).read_bytes()
    d["file_url"] = f"data:{d['content_type']};base64," + base64.b64encode(raw).decode()
out["documents"] = docs
out["digest"] = digest.html(digest.build())
for s in R("SELECT date, account_id, balance FROM snapshots ORDER BY date"):
    out["snaps"].setdefault(s["account_id"], []).append([s["date"], s["balance"]])
out["snaps"] = {a: {"start": r[0][0], "v": [x[1] for x in r]} for a, r in out["snaps"].items()}
Path(sys.argv[1]).write_text(json.dumps(out, separators=(",", ":")))
print("exported", len(out["tx"]), "transactions")
