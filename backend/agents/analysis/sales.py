"""Day-to-day sales figures for a small shop: totals, days, items, payments.

Uses only the cleaned table and column names. Returns None when the file does
not look like sales, so other kinds of data never get sales wording.
"""

import re
from datetime import date

import pandas as pd

from agents.chart_spec import make_spec
from agents.column_names import is_code_name, is_sale_number_name, name_tokens

_AMOUNT_WORDS = {
    "total", "net", "amount", "amt", "sales", "sale", "revenue", "turnover", "takings", "gross", "paid",
    "price", "charge", "charges", "fee", "value", "mrp", "rate",
    "montant", "betrag", "umsatz", "importe", "ventas", "valor",
}
_UNIT_PRICE_WORDS = {"price", "rate", "mrp", "charge", "charges", "fee", "value"}
_NOT_THE_SALE = {
    "tax", "vat", "gst", "cgst", "sgst", "igst", "discount", "cost", "cogs", "profit", "margin", "subtotal", "tip",
    "tips", "due", "budget", "target", "average", "avg", "commission", "shipping", "delivery", "refund", "refunds",
    "pct", "percent", "percentage", "ratio", "growth", "before",
    "qty", "quantity", "quantities", "units", "items", "count", "number", "no", "bills", "orders", "products",
    "customers", "transactions", "pieces", "pcs", "visits", "weight", "age", "score", "rating", "year", "month",
}
_NOT_A_SHOP = {
    "balance", "debit", "credit", "loan", "emi", "salary", "payroll", "wage", "expense", "expenses", "expenditure",
    "claim", "premium", "policy", "deposit", "withdrawal", "vendor", "principal", "installment", "campaign",
}
_QUANTITY_WORDS = {"qty", "quantity", "quantities", "units", "pcs", "pieces", "menge"}
_PAYMENT_TYPES = {
    "cash", "card", "upi", "online", "wallet", "cheque", "check", "paypal", "esewa", "khalti", "fonepay", "paytm",
    "phonepe", "gpay", "stripe", "qr",
}
_PAYMENT_WORDS = {"payment", "paid", "pay", "tender", "zahlung", "paiement"}
_ITEM_WORDS = (
    {"item", "items", "product", "products", "particulars", "article", "artikel", "produit"},
    {"description", "service", "services", "medicine", "job", "dish", "menu"},
)
_NOT_AN_ITEM = _PAYMENT_WORDS | {
    "customer", "client", "country", "city", "region", "state", "address", "email", "phone", "status", "staff",
    "cashier", "employee", "representative", "branch", "store", "currency", "notes", "note", "remarks", "category",
    "type", "segment", "id", "code", "day", "month", "gender", "channel", "supplier", "brand", "time", "date",
}
_CANCELLED = {"cancelled", "canceled", "void", "voided", "failed", "refunded", "returned"}
_MADE_BY_US = ("_parse_failed", "_range_failed", "_rate_failed", "_reconciliation_failed", "_was_missing")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_ITEMS_SHOWN = 10
_NOT_A_GROUP = {
    "customer", "client", "email", "phone", "mobile", "contact", "address", "notes", "note", "remarks", "currency",
    "id", "code", "time", "date", "day", "month", "year", "unit", "reason",
}
_GROUPS_SHOWN, _GROUP_SIZE = 3, 12


_CURRENCY = re.compile(
    r"(?<![A-Za-z])(NPR|INR|USD|EUR|GBP|AUD|CAD|NZD|JPY|CNY|BDT|PKR|LKR|AED|SAR|QAR|SGD|MYR|CHF|SEK|NOK|DKK|ZAR|KES|NGN|Rs)(?![A-Za-z])"
    r"|([\u20b9\u20ac\u00a3$])")


def currency_of(columns: list[str]) -> str | None:
    """The currency the shop wrote in the amount column's name, such as "Amt (NPR)"; never guessed."""
    found = {match.group() for name in columns for match in _CURRENCY.finditer(str(name))}
    return found.pop() if len(found) == 1 else None


def _is_number(values: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values)


def _amount_rank(tokens: set[str]) -> int:
    """How surely a column is what the customer paid; 0 means it is not."""
    if not tokens & _AMOUNT_WORDS or tokens & (_NOT_THE_SALE - {"no"}):
        return 0
    if "unit" in tokens or "per" in tokens:
        return 1
    if "grand" in tokens:
        return 7
    if "net" in tokens and tokens & {"sales", "revenue"}:
        return 6
    if "total" in tokens:
        return 5
    if "net" in tokens:
        return 4
    if "gross" in tokens:
        return 2
    return 1 if tokens & _UNIT_PRICE_WORDS and not tokens & {"sales", "amount", "paid"} else 3


def _source_columns(frame: pd.DataFrame) -> list[str]:
    """The shop's own columns, without the helper columns added during cleaning."""
    names = set(frame.columns)
    return [c for c in frame.columns if not str(c).startswith("derived_") and not str(c).endswith(_MADE_BY_US)
            and not ("__" in str(c) and str(c).split("__")[0] in names)]


def _date_column(frame: pd.DataFrame, columns: list[str]) -> str | None:
    dates = [c for c in columns if pd.api.types.is_datetime64_any_dtype(frame[c]) and frame[c].notna().any()]
    later_events = {"ship", "shipped", "shipping", "delivery", "delivered", "due", "expiry", "birth", "dob"}
    return min(dates, key=lambda c: bool(name_tokens(c) & later_events), default=None)


def _find_amount(frame: pd.DataFrame, columns: list[str]) -> dict | None:
    """Where the sale amounts come from: {"kind", "columns"}."""
    numbers = [c for c in columns if _is_number(frame[c]) and not is_code_name(c) and frame[c].notna().any()]
    ranks = {c: _amount_rank(name_tokens(c)) for c in numbers}
    best = max(numbers, key=ranks.get, default=None)
    if best and ranks[best] > 1:
        return {"kind": "column", "columns": [best]}
    quantity = next((c for c in numbers if name_tokens(c) & _QUANTITY_WORDS), None)
    if best and ranks[best] == 1 and quantity:
        return {"kind": "product", "columns": [quantity, best]}
    payments = _payment_columns(frame, columns)
    if len(payments) > 1:
        return {"kind": "sum", "columns": payments}
    return {"kind": "column", "columns": [best]} if best and ranks[best] == 1 else None


def _payment_columns(frame: pd.DataFrame, columns: list[str]) -> list[str]:
    return [c for c in columns if name_tokens(c) & _PAYMENT_TYPES and _is_number(frame[c]) and not is_code_name(c)]


def line_amounts(frame: pd.DataFrame, source: dict) -> pd.Series:
    """The money for each line, from the columns `source` names."""
    values = frame[source["columns"]].astype(float)
    if source["kind"] == "product":
        return values.prod(axis=1, skipna=False)
    return values.sum(axis=1, min_count=1)


def _text_columns(frame: pd.DataFrame, columns: list[str]) -> list[str]:
    return [c for c in columns if not _is_number(frame[c]) and not pd.api.types.is_datetime64_any_dtype(frame[c])
            and not pd.api.types.is_bool_dtype(frame[c]) and not is_code_name(c)]


def _item_column(frame: pd.DataFrame, columns: list[str]) -> str | None:
    texts = _text_columns(frame, columns)
    for words in _ITEM_WORDS:
        for column in texts:
            if name_tokens(column) & words and not name_tokens(column) & (_NOT_AN_ITEM - {"day"}):
                return column
    others = [c for c in texts if not name_tokens(c) & _NOT_AN_ITEM and 1 < frame[c].nunique() < frame[c].count()]
    return others[0] if len(others) == 1 else None


def _payment_column(frame: pd.DataFrame, columns: list[str]) -> str | None:
    return next((c for c in _text_columns(frame, columns)
                 if name_tokens(c) & _PAYMENT_WORDS and "status" not in name_tokens(c) and frame[c].nunique() <= 15), None)


def _grouped(names: pd.Series, amounts: pd.Series) -> list[dict]:
    totals = amounts.groupby(names.astype("string").str.strip()).sum().sort_values(ascending=False)
    whole = float(amounts.sum())
    return [{"name": str(name), "total": round(float(total), 2),
             "share_pct": round(float(total) / whole * 100, 1) if whole > 0 else None} for name, total in totals.items()]


def _group_columns(frame: pd.DataFrame, columns: list[str], used: tuple) -> list[str]:
    """Other columns worth a "sales by ..." table, such as category, branch or staff."""
    return [c for c in _text_columns(frame, columns)
            if c not in used and not name_tokens(c) & _NOT_A_GROUP
            and 2 <= frame[c].nunique() <= _GROUP_SIZE and frame[c].nunique() < frame[c].count() / 2][:_GROUPS_SHOWN]


def _frequency(days: pd.Series) -> str:
    gap = days.index.to_series().diff().dt.days.median() if len(days) > 1 else 1
    return "daily" if gap <= 3 else "weekly" if gap <= 10 else "monthly"


def _weekday_averages(days: pd.Series) -> list[dict]:
    if (days.index[-1] - days.index[0]).days < 13:
        return []
    by_weekday = days.groupby(days.index.dayofweek).agg(["mean", "size"])
    return [{"name": _WEEKDAYS[i], "average": round(float(row["mean"]), 2), "days": int(row["size"])}
            for i, row in by_weekday.iterrows()]


def _compare_periods(days: pd.Series) -> dict | None:
    """The last full month against the one before, or the last 7 days against the 7 before."""
    first, last = days.index[0], days.index[-1]
    months = days.groupby(days.index.to_period("M")).sum()
    full = [m for m in months.index if first <= m.start_time + pd.Timedelta(days=2) and last >= m.end_time.normalize()]
    if len(full) >= 2 and full[-1] - 1 == full[-2]:
        current, previous = float(months[full[-1]]), float(months[full[-2]])
        labels = (full[-1].strftime("%B %Y"), full[-2].strftime("%B %Y"))
    elif (last - first).days >= 13 and _frequency(days) == "daily":
        week = pd.Timedelta(days=7)
        current = float(days[days.index > last - week].sum())
        previous = float(days[(days.index > last - 2 * week) & (days.index <= last - week)].sum())
        labels = ("the last 7 days", "the 7 days before")
    else:
        return None
    if previous <= 0:
        return None
    return {"current_label": labels[0], "previous_label": labels[1], "current": round(current, 2),
            "previous": round(previous, 2), "change_pct": round((current - previous) / previous * 100, 1)}


def _count(number: int, word: str) -> str:
    return f"{number:,} {word}" if number == 1 else f"{number:,} {word}s"


def analyze_sales(cleaned: pd.DataFrame, schema_blueprint: dict) -> dict | None:
    """Return the shop's sales figures, or None when the file is not a list of sales."""
    columns = _source_columns(cleaned)
    if schema_blueprint and any(c in schema_blueprint for c in columns):
        columns = [c for c in columns if c in schema_blueprint]
    if any(name_tokens(c) & _NOT_A_SHOP and "card" not in name_tokens(c) for c in columns):
        return None
    date_column = _date_column(cleaned, columns)
    source = _find_amount(cleaned, columns)
    if date_column is None or source is None:
        return None

    frame = cleaned[columns].reset_index(drop=True)
    amounts = line_amounts(frame, source)
    if (amounts < 0).sum() > (amounts > 0).sum():
        return None

    notes = []
    receipt = next((c for c in columns if is_sale_number_name(c) and frame[c].duplicated().any()), None)
    receipt = receipt or next((c for c in columns if is_sale_number_name(c)), None)
    item_column = _item_column(frame, columns)
    once_per_receipt = source["kind"] == "column" and _repeats_receipt_total(frame, receipt, amounts)
    if once_per_receipt:
        keep = ~frame[receipt].duplicated()
        frame, amounts, item_column = frame[keep], amounts[keep], None
        notes.append(f"{source['columns'][0]} shows the whole bill again on every line of a bill, so each bill was counted once.")

    dates = frame[date_column].dt.normalize()
    unreadable, undated = int(amounts.isna().sum()), int((dates.isna() & amounts.notna()).sum())
    if unreadable:
        notes.append(f"{_count(unreadable, 'line')} {'has' if unreadable == 1 else 'have'} no readable amount and "
                     f"{'is' if unreadable == 1 else 'are'} not in the total.")
    if undated:
        notes.append(f"{_count(undated, 'sale')} {'has' if undated == 1 else 'have'} no readable date: "
                     "in the total, but not in the daily figures.")
    notes += _cancelled_notes(frame, columns, amounts)

    counted = amounts.notna()
    days = amounts[counted].groupby(dates[counted]).sum()
    if days.empty:
        return None
    frequency = _frequency(days)
    refunds = amounts[amounts < 0]
    sold = float(amounts[amounts > 0].sum())
    receipts_used = receipt is not None and frame[receipt].notna().all()
    sale_count = int((frame[receipt][amounts > 0]).nunique()) if receipts_used else int((amounts > 0).sum())
    payment_column, payment_columns = _payment_column(frame, columns), _payment_columns(frame, columns)
    if payment_column:
        payments = _grouped(frame[payment_column], amounts)
    elif len(payment_columns) > 1:
        parts = frame[payment_columns].sum().sort_values(ascending=False)
        payments = [{"name": str(n), "total": round(float(v), 2),
                     "share_pct": round(float(v) / float(parts.sum()) * 100, 1) if parts.sum() > 0 else None}
                    for n, v in parts.items()]
    else:
        payments = []
    weekdays = _weekday_averages(days) if frequency == "daily" else []

    return {
        "amount_from": {"product": " × ", "sum": " + "}.get(source["kind"], "").join(source["columns"]),
        "source": {**source, "once_per": receipt if once_per_receipt else None},
        "currency": currency_of(source["columns"]),
        "date_column": date_column,
        "item_column": item_column,
        "total": round(float(amounts.sum()), 2),
        "sold": round(sold, 2),
        "refunds": round(float(refunds.sum()), 2),
        "refund_count": int(len(refunds)),
        "sale_count": sale_count,
        "counted_by_receipt": receipts_used,
        "average_sale": round(sold / sale_count, 2) if sale_count else None,
        "first_day": f"{days.index[0]:%Y-%m-%d}",
        "last_day": f"{days.index[-1]:%Y-%m-%d}",
        "frequency": frequency,
        "average_day": round(float(days.mean()), 2),
        "best_day": {"date": f"{days.idxmax():%Y-%m-%d}", "total": round(float(days.max()), 2)},
        "by_day": [{"date": f"{day:%Y-%m-%d}", "total": round(float(total), 2)} for day, total in days.items()],
        "weekdays": weekdays,
        "best_weekday": max(weekdays, key=lambda w: w["average"], default=None),
        "items": _grouped(frame[item_column], amounts)[:_ITEMS_SHOWN] if item_column else [],
        "payments": payments,
        "groups": [{"column": column, "rows": _grouped(frame[column], amounts)}
                   for column in _group_columns(frame, columns, (item_column, payment_column))],
        "comparison": _compare_periods(days),
        "notes": notes,
    }


def _repeats_receipt_total(frame: pd.DataFrame, receipt: str | None, amounts: pd.Series) -> bool:
    """True when every line of a multi-line bill carries the same amount."""
    if receipt is None:
        return False
    bills = amounts.groupby(frame[receipt]).agg(["size", "nunique"])
    longer = bills[bills["size"] > 1]
    return len(longer) >= 5 and bool((longer["nunique"] == 1).all()) and amounts.nunique() > 1


def _cancelled_notes(frame: pd.DataFrame, columns: list[str], amounts: pd.Series) -> list[str]:
    notes = []
    for column in _text_columns(frame, columns):
        if "status" not in name_tokens(column):
            continue
        for group in _grouped(frame[column], amounts):
            if group["name"].lower() in _CANCELLED and group["total"] > 0:
                notes.append(f"{group['total']:,.2f} is marked {group['name']} in {column}. It is still in the total.")
    return notes


def _day(text: str) -> str:
    day = date.fromisoformat(text)
    return f"{day.day} {day:%B %Y}"


def describe_sales(sales: dict) -> list[str]:
    """The figures as plain sentences, most important first."""
    total = f"Total sales were {sales['total']:,.2f} from {_day(sales['first_day'])} to {_day(sales['last_day'])}"
    if sales["refunds"]:
        total += f", after {-sales['refunds']:,.2f} in refunds"
    lines = [total + "."]
    if sales["average_sale"] is not None:
        lines.append(f"There were {_count(sales['sale_count'], 'sale')}, on average {sales['average_sale']:,.2f} each.")
    change = sales["comparison"]
    if change:
        direction = "up" if change["change_pct"] > 0 else "down"
        moved = f"{direction} {abs(change['change_pct'])}% on" if change["change_pct"] else "the same as"
        lines.append(f"Sales in {change['current_label']} were {change['current']:,.2f}, {moved} {change['previous_label']} "
                     f"({change['previous']:,.2f}).")
    if len(sales["by_day"]) > 1:
        period = {"daily": "day", "weekly": "week", "monthly": "month"}[sales["frequency"]]
        lines.append(f"The best {period} was {_day(sales['best_day']['date'])} with {sales['best_day']['total']:,.2f}.")
    if sales["best_weekday"]:
        best = sales["best_weekday"]
        lines.append(f"{best['name']} is usually the strongest day, averaging {best['average']:,.2f}.")
    if sales["items"]:
        top = sales["items"][0]
        share = f" ({top['share_pct']}% of sales)" if top["share_pct"] is not None else ""
        lines.append(f"The best seller by money was {top['name']} with {top['total']:,.2f}{share}.")
    return lines


def sales_charts(sales: dict) -> list[dict]:
    """Chart specs for sales over time and by weekday."""
    specs = []
    if len(sales["by_day"]) > 2:
        specs.append(make_spec(
            spec_id="sales_by_day", family="sales_by_day", chart_type="line", title="Sales over time",
            why_it_matters="Shows busy and quiet spells, so you can plan stock and staff.",
            descriptive=f"The best was {_day(sales['best_day']['date'])} with {sales['best_day']['total']:,.2f}. "
                        f"The average was {sales['average_day']:,.2f}.",
            data={"x": [d["date"] for d in sales["by_day"]], "y": [d["total"] for d in sales["by_day"]]},
            axis={"y_unit": "currency", "y_label": sales["amount_from"]}, priority=1000,
        ))
    if sales["weekdays"]:
        specs.append(make_spec(
            spec_id="sales_by_weekday", family="sales_by_weekday", chart_type="bar", title="Average sales by weekday",
            why_it_matters="Shows which weekdays are usually strongest.",
            descriptive="Each bar is the average for that weekday, counting only days with sales in the file.",
            data={"labels": [w["name"] for w in sales["weekdays"]], "values": [w["average"] for w in sales["weekdays"]]},
            axis={"y_unit": "currency", "y_label": "Average sales"}, priority=999,
        ))
    for key, title, why in (("items", "Sales by item", "Shows what brings in the money, so you know what to keep in stock."),
                            ("payments", "Sales by payment type", "Shows how your customers pay.")):
        rows = [row for row in sales[key] if row["total"] > 0]
        if len(rows) > 1:
            kind = {"items": "sales_by_item", "payments": "sales_by_payment"}[key]
            specs.append(make_spec(
                spec_id=kind, family=kind, chart_type="barh", title=title, why_it_matters=why,
                descriptive=f"{rows[0]['name']} brought in the most, {rows[0]['total']:,.2f}.",
                data={"labels": [r["name"] for r in rows], "values": [r["total"] for r in rows]},
                axis={"y_unit": "currency", "y_label": "Sales"}, priority=998 - len(specs),
            ))
    return specs


# In a sales report these add something the sales figures above do not already say. The other
# families describe columns (how often a value appears, averages per line), not the shop.
_USEFUL_WITH_SALES = {
    "profit_breakdown", "category_margin_trend",
    "discount_return_rate", "rep_discount_margin", "segment_order_value", "region_shipping_cost",
    "shipping_lead_time",
}


def adds_to_sales(family: str) -> bool:
    return family in _USEFUL_WITH_SALES
