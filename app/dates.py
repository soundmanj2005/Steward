"""Date formatting that works on Windows too: strftime's "%-d" (day without a leading zero)
is a Linux/Mac extension and raises an error on Windows."""
import datetime as dt


def fmt_date(d: dt.date, pattern: str) -> str:
    return d.strftime(pattern.replace("%-d", str(d.day)))
