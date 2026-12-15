"""Auto-categorization.

Order of precedence (first match wins):
  1. A category the user set by hand on that transaction (never overwritten)
  2. User rules: text (contains / starts with / exact / regex), optionally limited to an
     account, money in or out, and an amount range. A rule can set a category, tag the
     transaction to one of your businesses, or both. Higher priority first, then the most
     specific rule.
  3. Built-in keyword rules (common merchants)
  4. Plaid's own personal_finance_category
  5. "Income" for money in, "Other" for money out
"""
import re

CATEGORIES = [
    "Income", "Paycheck", "Transfer", "Credit Card Payment", "Housing", "Utilities",
    "Groceries", "Restaurants", "Coffee", "Gas & Fuel", "Auto & Transport", "Shopping",
    "Entertainment", "Subscriptions", "Travel", "Health & Fitness", "Insurance",
    "Personal Care", "Education", "Kids", "Pets", "Gifts & Donations", "Fees & Charges",
    "Taxes", "Loan Payment", "Investments", "Business", "Advertising", "Office Supplies",
    "Software & Services", "Professional Fees", "Equipment", "Other",
]

# Categories that move money between your own accounts. They are left out of
# income/spending so a card payment is not counted twice.
NON_CASHFLOW = {"Transfer", "Credit Card Payment", "Investments"}
INCOME_CATEGORIES = {"Income", "Paycheck"}
# Filled in by app/categories.py from your own categories: built-ins you renamed or removed
# (old -> new), and the group each of your categories sits under. The two sets above also
# gain your own income and transfer categories. They are changed in place so every module
# that imported them sees the change.
ALIASES: dict[str, str] = {}
PARENTS: dict[str, str] = {}


def resolve(category: str | None) -> str | None:
    """A built-in you renamed or removed becomes the category you chose instead."""
    for _ in range(8):
        if category not in ALIASES:
            break
        category = ALIASES[category]
    return category

KEYWORDS: list[tuple[str, str]] = [
    (r"payroll|direct dep|salary|paycheck", "Paycheck"),
    (r"interest paid|dividend", "Income"),
    (r"(auto|car|student|personal) loan|loan payment|sallie mae|nelnet", "Loan Payment"),
    (r"kroger|publix|aldi|whole foods|trader joe|safeway|heb\b|wegmans|costco|sam'?s club|food lion", "Groceries"),
    (r"starbucks|dunkin|peet'?s|dutch bros|coffee", "Coffee"),
    (r"mcdonald|chick-fil-a|chipotle|taco bell|wendy|burger|pizza|doordash|uber eats|grubhub|restaurant|grill|cafe", "Restaurants"),
    (r"shell|exxon|chevron|bp\b|marathon|speedway|sunoco|wawa|racetrac|quiktrip|circle k", "Gas & Fuel"),
    (r"uber|lyft|parking|toll|jiffy lube|autozone|dmv", "Auto & Transport"),
    (r"netflix|spotify|hulu|disney\+|youtube premium|apple\.com/bill|icloud|amazon prime|max\.com|paramount", "Subscriptions"),
    (r"amazon|amzn|target|walmart|best buy|home depot|lowe'?s|ebay|etsy", "Shopping"),
    (r"amc|regal|steam|playstation|xbox|ticketmaster|fandango", "Entertainment"),
    (r"delta|united air|american air|southwest|airbnb|marriott|hilton|hotel|expedia", "Travel"),
    (r"cvs|walgreens|pharmacy|dental|doctor|clinic|hospital|planet fitness|gym", "Health & Fitness"),
    (r"geico|state farm|progressive|allstate|insurance", "Insurance"),
    (r"electric|power|water|gas co|comcast|xfinity|at&t|verizon|t-mobile|spectrum|internet", "Utilities"),
    (r"mortgage|rent\b|apartments|hoa", "Housing"),
    (r"irs|tax", "Taxes"),
    (r"petsmart|petco|chewy|vet\b", "Pets"),
    (r"church|donation|charity|gofundme", "Gifts & Donations"),
    (r"overdraft|atm fee|service charge|late fee", "Fees & Charges"),
    (r"vanguard|fidelity|schwab|robinhood|e\*trade", "Investments"),
    (r"(credit card|card) payment|payment thank you|autopay", "Credit Card Payment"),
    (r"transfer|zelle|venmo", "Transfer"),
]
_KEYWORDS = [(re.compile(p, re.I), c) for p, c in KEYWORDS]

PLAID_DETAILED = {
    "INCOME_WAGES": "Paycheck",
    "FOOD_AND_DRINK_GROCERIES": "Groceries",
    "FOOD_AND_DRINK_COFFEE": "Coffee",
    "TRANSPORTATION_GAS": "Gas & Fuel",
    "RENT_AND_UTILITIES_RENT": "Housing",
    "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT": "Credit Card Payment",
    "TRANSFER_IN_INVESTMENT_AND_RETIREMENT_FUNDS": "Investments",
    "TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS": "Investments",
    "GENERAL_SERVICES_INSURANCE": "Insurance",
    "GENERAL_SERVICES_EDUCATION": "Education",
    "GENERAL_MERCHANDISE_PET_SUPPLIES": "Pets",
    "GOVERNMENT_AND_NON_PROFIT_TAX_PAYMENT": "Taxes",
    "GOVERNMENT_AND_NON_PROFIT_DONATIONS": "Gifts & Donations",
    "ENTERTAINMENT_TV_AND_MOVIES": "Subscriptions",
    "ENTERTAINMENT_MUSIC_AND_AUDIO": "Subscriptions",
}
PLAID_PRIMARY = {
    "INCOME": "Income",
    "TRANSFER_IN": "Transfer",
    "TRANSFER_OUT": "Transfer",
    "LOAN_PAYMENTS": "Loan Payment",
    "BANK_FEES": "Fees & Charges",
    "ENTERTAINMENT": "Entertainment",
    "FOOD_AND_DRINK": "Restaurants",
    "GENERAL_MERCHANDISE": "Shopping",
    "HOME_IMPROVEMENT": "Shopping",
    "MEDICAL": "Health & Fitness",
    "PERSONAL_CARE": "Personal Care",
    "GENERAL_SERVICES": "Other",
    "GOVERNMENT_AND_NON_PROFIT": "Taxes",
    "TRANSPORTATION": "Auto & Transport",
    "TRAVEL": "Travel",
    "RENT_AND_UTILITIES": "Utilities",
}


MATCH_TYPES = ("contains", "starts", "exact", "regex")
RULE_COLUMNS = "id, pattern, match_type, account_id, direction, amount_min, amount_max, category, business_id, priority, enabled"


def load_rules(conn) -> list[dict]:
    """Enabled rules in the order they are tried: priority, then the most specific first."""
    rules = [dict(r) for r in conn.execute(f"SELECT {RULE_COLUMNS} FROM rules WHERE COALESCE(enabled, 1)=1")]
    for r in rules:
        r["_rx"] = None
        if (r.get("match_type") or "contains") == "regex" and r.get("pattern"):
            try:
                r["_rx"] = re.compile(r["pattern"], re.I)
            except re.error:
                r["enabled"] = 0
    def specificity(r):
        conds = sum(bool(r.get(k)) for k in ("account_id", "amount_min", "amount_max")) + (r.get("direction") not in (None, "", "any"))
        return (-(r.get("priority") or 0), -conds, -len(r.get("pattern") or ""))
    return sorted((r for r in rules if r.get("enabled", 1)), key=specificity)


def rule_matches(r: dict, name: str, merchant: str | None, amount: float, account_id: str | None = None) -> bool:
    p = (r.get("pattern") or "").strip().lower()
    if p:
        mt = r.get("match_type") or "contains"
        shown = (merchant or name or "").strip().lower()
        if mt == "contains" and p not in f"{merchant or ''} {name or ''}".lower():
            return False
        if mt == "starts" and not (shown.startswith(p) or (name or "").lower().startswith(p)):
            return False
        if mt == "exact" and p not in (shown, (name or "").strip().lower()):
            return False
        if mt == "regex":
            rx = r.get("_rx") or re.compile(r["pattern"], re.I)
            if not rx.search(f"{merchant or ''} {name or ''}"):
                return False
    if r.get("account_id") and r["account_id"] != account_id:
        return False
    d = r.get("direction") or "any"
    if (d == "in" and amount <= 0) or (d == "out" and amount >= 0):
        return False
    size = abs(amount or 0)
    if r.get("amount_min") is not None and size < r["amount_min"] - 0.005:
        return False
    if r.get("amount_max") is not None and size > r["amount_max"] + 0.005:
        return False
    return True


def business_for(name: str, merchant: str | None, amount: float, rules: list[dict], account_id: str | None = None) -> int | None:
    for r in rules:
        if r.get("business_id") and rule_matches(r, name, merchant, amount, account_id):
            return r["business_id"]
    return None


def merchant_pattern(name: str) -> str:
    """'STARBUCKS STORE 2231' -> 'starbucks store'. Drops trailing store numbers and ids."""
    words = [w for w in name.replace("*", " ").replace("#", " ").split() if not any(ch.isdigit() for ch in w)]
    return " ".join(words[:3]) or name


def save_simple_rule(conn, pattern: str, category: str) -> None:
    """'Anything containing X is category Y', replacing an existing plain rule for the same text."""
    pattern = pattern.strip().lower()
    row = conn.execute("""SELECT id FROM rules WHERE pattern=? AND COALESCE(match_type,'contains')='contains'
                          AND account_id IS NULL AND COALESCE(direction,'any')='any' AND amount_min IS NULL
                          AND amount_max IS NULL AND business_id IS NULL""", (pattern,)).fetchone()
    if row:
        conn.execute("UPDATE rules SET category=? WHERE id=?", (category, row["id"]))
    else:
        conn.execute("INSERT INTO rules (pattern, category) VALUES (?,?)", (pattern, category))


def categorize(name: str, merchant: str | None, amount: float, plaid_detailed: str | None,
               rules: list[dict], account_id: str | None = None) -> tuple[str, str]:
    """Returns (category, source)."""
    cat, src = _categorize(name, merchant, amount, plaid_detailed, rules, account_id)
    return resolve(cat), src


def _categorize(name, merchant, amount, plaid_detailed, rules, account_id):
    text = f"{merchant or ''} {name or ''}".lower()
    for r in rules:
        if r.get("category") and rule_matches(r, name, merchant, amount, account_id):
            return r["category"], "rule"
    for rx, cat in _KEYWORDS:
        if rx.search(text):
            return cat, "keyword"
    if plaid_detailed:
        if plaid_detailed in PLAID_DETAILED:
            return PLAID_DETAILED[plaid_detailed], "plaid"
        for primary, cat in PLAID_PRIMARY.items():
            if plaid_detailed.startswith(primary):
                return cat, "plaid"
    return ("Income" if amount > 0 else "Other"), "default"


def recategorize_all(conn) -> int:
    """Re-run the rules on every transaction the user hasn't set by hand: its category, and
    which business it belongs to."""
    rules = load_rules(conn)
    changed = 0
    for t in conn.execute("SELECT * FROM transactions").fetchall():
        sets = {}
        if t["category_source"] not in ("user", "transfer"):  # transfer = matched pair (ledger.py)
            cat, src = categorize(t["name"], t["merchant"], t["amount"], t["plaid_category"], rules, t["account_id"])
            if cat != t["category"] or src != t["category_source"]:
                sets.update(category=cat, category_source=src)
        if t["business_source"] != "user":
            biz = business_for(t["name"], t["merchant"], t["amount"], rules, t["account_id"])
            if biz != t["business_id"] or (biz and t["business_source"] != "rule"):
                sets.update(business_id=biz, business_source="rule" if biz else None)
        if sets:
            conn.execute(f"UPDATE transactions SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), t["id"]))
            changed += 1
    return changed
