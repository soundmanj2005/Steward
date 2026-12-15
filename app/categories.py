"""Your own categories, on top of the built-in list.

- Add a category, say whether it is spending, income or a transfer between your own
  accounts, and optionally put it under a group (a subcategory). It shows up everywhere a
  category can be picked: transactions, splits, rules, budgets and bills.
- Rename any category. Every transaction, split, rule, budget and bill that used it moves to
  the new name. Renaming to a name that already exists merges the two.
- Remove a category: everything that used it moves to the category you pick.

A built-in you rename or remove is remembered as an alias (old -> new), so the built-in
merchant guesses and Plaid's categories land on your choice from then on.

A few built-ins carry meaning elsewhere in the app (income, transfers, taxes, the fallback
"Other") and can't be renamed or removed.
"""
from . import categorize, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS custom_categories (
    name TEXT PRIMARY KEY COLLATE NOCASE,
    kind TEXT DEFAULT 'spending',     -- spending | income | transfer
    parent TEXT,                      -- group it sits under (optional)
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS category_aliases (
    old TEXT PRIMARY KEY,             -- a built-in you renamed or removed
    new TEXT NOT NULL
);
"""
KINDS = {"spending": "Spending", "income": "Income", "transfer": "Transfer (not counted)"}
LOCKED = {"Income", "Paycheck", "Transfer", "Credit Card Payment", "Investments", "Taxes", "Other"}
BASE_INCOME = frozenset(categorize.INCOME_CATEGORIES)
BASE_NON_CASHFLOW = frozenset(categorize.NON_CASHFLOW)
MAX_LEN = 40


class CategoryError(ValueError):
    pass


def init(c) -> None:
    c.executescript(SCHEMA)
    refresh(c)


def refresh(c=None) -> None:
    """Load your categories into the shared sets and maps the reports read."""
    if c is None:
        with db.connect() as conn:
            return refresh(conn)
    custom = [dict(r) for r in c.execute("SELECT name, kind, parent FROM custom_categories")]
    aliases = {r["old"]: r["new"] for r in c.execute("SELECT old, new FROM category_aliases")}
    categorize.INCOME_CATEGORIES.clear()
    categorize.INCOME_CATEGORIES.update(BASE_INCOME, (r["name"] for r in custom if r["kind"] == "income"))
    categorize.NON_CASHFLOW.clear()
    categorize.NON_CASHFLOW.update(BASE_NON_CASHFLOW, (r["name"] for r in custom if r["kind"] == "transfer"))
    categorize.ALIASES.clear()
    categorize.ALIASES.update(aliases)
    categorize.PARENTS.clear()
    categorize.PARENTS.update({r["name"]: r["parent"] for r in custom if r["parent"]})


def _kind_of(name: str) -> str:
    if name in categorize.INCOME_CATEGORIES:
        return "income"
    if name in categorize.NON_CASHFLOW:
        return "transfer"
    return "spending"


def _builtin_visible() -> list[str]:
    return [n for n in categorize.CATEGORIES if n not in categorize.ALIASES]


def names() -> list[str]:
    """Every category you can pick, groups first with their subcategories right after."""
    used = {r["category"] for r in db.rows("SELECT DISTINCT category FROM tx_lines")}
    used |= {r["category"] for r in db.rows("SELECT category FROM rules")}
    custom = {r["name"] for r in db.rows("SELECT name FROM custom_categories")}
    every = (set(_builtin_visible()) | custom | used) - {None, ""}
    return _ordered(every)


def _ordered(every: set[str]) -> list[str]:
    parents = {k: v for k, v in categorize.PARENTS.items() if k in every and v in every}
    top = sorted((n for n in every if n not in parents), key=str.lower)
    out = []
    for n in top:
        out.append(n)
        out += sorted((k for k, v in parents.items() if v == n), key=str.lower)
    return out


def details() -> list[dict]:
    counts = {r["category"]: r["n"] for r in db.rows("SELECT category, COUNT(*) n FROM tx_lines GROUP BY category")}
    custom = {r["name"]: r for r in db.rows("SELECT name, kind, parent FROM custom_categories")}
    builtin = set(categorize.CATEGORIES)
    renamed_from = {}
    for old, new in categorize.ALIASES.items():
        renamed_from.setdefault(new, []).append(old)
    out = []
    for n in names():
        out.append({
            "name": n,
            "kind": _kind_of(n),
            "parent": categorize.PARENTS.get(n),
            "custom": n in custom,
            "builtin": n in builtin,
            "locked": n in LOCKED,
            "replaces": sorted(renamed_from.get(n, [])),
            "transactions": counts.get(n, 0),
        })
    return out


def _clean(name) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise CategoryError("Type a name for the category")
    if len(name) > MAX_LEN:
        raise CategoryError(f"Keep the name under {MAX_LEN} characters")
    return name


def _find(name: str) -> str | None:
    """The existing category with this name, ignoring upper/lower case."""
    low = name.lower()
    return next((n for n in names() if n.lower() == low), None)


def _check_parent(c, name: str, parent) -> str | None:
    if not parent:
        return None
    parent = _find(_clean(parent))
    if not parent:
        raise CategoryError("That group doesn't exist")
    if parent.lower() == name.lower():
        raise CategoryError("A category can't sit under itself")
    if parent in categorize.PARENTS:
        raise CategoryError(f"{parent} is already a subcategory. Pick a top-level group.")
    if c.execute("SELECT 1 FROM custom_categories WHERE parent=? COLLATE NOCASE", (name,)).fetchone():
        raise CategoryError(f"{name} has subcategories of its own, so it can't go under another group")
    return parent


def add(name, kind: str = "spending", parent=None) -> dict:
    name = _clean(name)
    kind = kind if kind in KINDS else "spending"
    existing = _find(name)
    if existing:
        raise CategoryError(f"{existing} already exists")
    with db.connect() as c:
        parent = _check_parent(c, name, parent)
        # A built-in you removed earlier comes back when you add it again.
        c.execute("DELETE FROM category_aliases WHERE old=?", (name,))
        if name not in categorize.CATEGORIES:
            c.execute("INSERT INTO custom_categories (name, kind, parent) VALUES (?,?,?)", (name, kind, parent))
        refresh(c)
    return {"name": name, "kind": kind, "parent": parent}


def update(name, new_name=None, kind=None, parent=...) -> dict:
    """Rename (or merge into an existing name), change the kind, or move under a group."""
    old = _find(_clean(name))
    if not old:
        raise CategoryError("That category doesn't exist")
    new = _clean(new_name) if new_name not in (None, "") else old
    renaming = new != old
    if renaming and old in LOCKED:
        raise CategoryError(f"{old} is used by income, transfers or taxes, so it keeps its name")
    target = _find(new)
    merging = renaming and target is not None and target != old
    with db.connect() as c:
        if renaming:
            _move(c, old, target or new, merging)
            refresh(c)
            name_now = target or new
        else:
            name_now = old
        if not merging and (kind is not None or parent is not ...):
            if name_now in LOCKED and kind is not None and kind != _kind_of(name_now):
                raise CategoryError(f"{name_now} is a built-in that keeps its kind")
            row = c.execute("SELECT kind, parent FROM custom_categories WHERE name=?", (name_now,)).fetchone()
            new_kind = kind if kind in KINDS else (row["kind"] if row else _kind_of(name_now))
            new_parent = (row["parent"] if row else None) if parent is ... else _check_parent(c, name_now, parent)
            if row:
                c.execute("UPDATE custom_categories SET kind=?, parent=? WHERE name=?", (new_kind, new_parent, name_now))
            elif new_kind != _kind_of(name_now) or new_parent:
                if name_now in categorize.CATEGORIES and new_kind != _kind_of(name_now):
                    raise CategoryError(f"{name_now} is a built-in that keeps its kind. Add your own category instead.")
                c.execute("INSERT INTO custom_categories (name, kind, parent) VALUES (?,?,?)", (name_now, new_kind, new_parent))
        refresh(c)
    return {"name": name_now, "merged": merging}


def remove(name, move_to="Other") -> dict:
    old = _find(_clean(name))
    if not old:
        raise CategoryError("That category doesn't exist")
    if old in LOCKED:
        raise CategoryError(f"{old} is used by income, transfers or taxes, so it can't be removed")
    target = _find(_clean(move_to or "Other"))
    if not target or target == old:
        raise CategoryError("Pick another category to move its transactions to")
    with db.connect() as c:
        moved = _move(c, old, target, True, keep_children=False)
        refresh(c)
    return {"removed": old, "moved_to": target, "transactions": moved}


def _move(c, old: str, new: str, merging: bool, keep_children: bool = True) -> int:
    """Point everything that used `old` at `new`. Its subcategories follow it, or become
    top-level when it is being removed."""
    from .ledger import unlocked
    with unlocked(c):  # relabel closed months too, so nothing points at a category that's gone
        moved = c.execute("UPDATE transactions SET category=? WHERE category=?", (new, old)).rowcount
        moved += c.execute("UPDATE transaction_splits SET category=? WHERE category=?", (new, old)).rowcount
    c.execute("UPDATE rules SET category=? WHERE category=?", (new, old))
    c.execute("UPDATE bills SET category=? WHERE category=?", (new, old))
    c.execute("UPDATE event_rules SET category=? WHERE category=?", (new, old))
    c.execute("UPDATE funds SET category=? WHERE category=?", (new, old))
    # Budgets: merging adds the two monthly amounts together.
    b_old = c.execute("SELECT amount FROM budgets WHERE category=?", (old,)).fetchone()
    if b_old:
        b_new = c.execute("SELECT amount FROM budgets WHERE category=?", (new,)).fetchone()
        if b_new:
            c.execute("UPDATE budgets SET amount=? WHERE category=?", ((b_new["amount"] or 0) + (b_old["amount"] or 0), new))
        else:
            c.execute("INSERT INTO budgets (category, amount) VALUES (?,?)", (new, b_old["amount"]))
        c.execute("DELETE FROM budgets WHERE category=?", (old,))
    row = c.execute("SELECT kind, parent FROM custom_categories WHERE name=?", (old,)).fetchone()
    if merging:
        c.execute("DELETE FROM custom_categories WHERE name=?", (old,))
    elif row:
        c.execute("UPDATE custom_categories SET name=? WHERE name=?", (new, old))
    elif new not in categorize.CATEGORIES:
        # Renaming a built-in: the new name is yours, with the built-in's kind.
        c.execute("INSERT INTO custom_categories (name, kind) VALUES (?,?)", (new, _kind_of(old)))
    # Subcategories follow their group; aliases that pointed at the old name follow too.
    # Groups are one level deep, so if `new` is itself a subcategory they join its group.
    up = c.execute("SELECT parent FROM custom_categories WHERE name=?", (new,)).fetchone()
    c.execute("UPDATE custom_categories SET parent=? WHERE parent=?",
              ((up["parent"] if up and up["parent"] else new) if keep_children else None, old))
    c.execute("UPDATE custom_categories SET parent=NULL WHERE name=parent")
    c.execute("UPDATE category_aliases SET new=? WHERE new=?", (new, old))
    if old in categorize.CATEGORIES:
        c.execute("INSERT INTO category_aliases (old, new) VALUES (?,?) ON CONFLICT(old) DO UPDATE SET new=excluded.new", (old, new))
    c.execute("DELETE FROM category_aliases WHERE old=new")
    return moved
