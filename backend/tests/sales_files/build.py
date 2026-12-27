"""Rebuilds the sales test files and answers.json.

    python build.py "Online Retail.xlsx" ct_weekly.csv

Every answer is added up here from the exact records, before they are written
in a shop's layout, and never with the app's own code. The sources, licences
and what is real or made up are listed in README.md.
"""

import csv
import io
import json
import random
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
CENT = Decimal("0.01")
ANSWERS: list[dict] = []

REAL = "real"
RESTYLED = "real numbers, layout changed"
MADE_UP = "made up"


def plain(value: Decimal) -> str:
    return f"{value:.2f}"


def comma(value: Decimal) -> str:
    return f"{value:,.2f}"


def european(value: Decimal, thousands: str = ".") -> str:
    return f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", thousands)


def indian(value: Decimal) -> str:
    whole, cents = f"{abs(value):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ("-" if value < 0 else "") + ",".join(groups + [tail]) + "." + cents


def write(name: str, rows: list[list], delimiter: str = ",", encoding: str = "utf-8") -> None:
    text = io.StringIO()
    csv.writer(text, delimiter=delimiter, lineterminator="\n").writerows(rows)
    (HERE / name).write_bytes(text.getvalue().encode(encoding))


def record(name: str, about: str, kind: str, sales: list[dict], columns: dict[str, Decimal],
           date_column: str | None, **extra) -> None:
    """`sales` holds one dict per counted line: day, amount and, if known, item and payment."""
    by_day: dict[str, Decimal] = defaultdict(Decimal)
    groups: dict[str, dict[str, Decimal]] = {"item": defaultdict(Decimal), "payment": defaultdict(Decimal)}
    for sale in sales:
        by_day[sale["day"].isoformat()] += sale["amount"]
        for key, totals in groups.items():
            if sale.get(key):
                totals[sale[key]] += sale["amount"]
    ANSWERS.append({
        "file": name, "about": about, "kind": kind,
        "column_totals": {column: float(total) for column, total in columns.items()},
        "date_column": date_column,
        "sales_total": float(sum((s["amount"] for s in sales), Decimal(0))),
        "refund_total": float(sum((s["amount"] for s in sales if s["amount"] < 0), Decimal(0))),
        "by_day": {day: float(total) for day, total in sorted(by_day.items())},
        "top_item": max(groups["item"], key=groups["item"].get) if groups["item"] else None,
        "by_payment": {k: float(v) for k, v in groups["payment"].items()} or None,
        **extra,
    })


# ---------------------------------------------------------------- real files

def gift_shop(source: str) -> pd.DataFrame:
    frame = pd.read_excel(source, dtype={"InvoiceNo": str, "StockCode": str})
    frame["amount"] = [q * Decimal(str(p)) for q, p in zip(frame.Quantity, frame.UnitPrice)]
    return frame


def gift_sales(part: pd.DataFrame) -> list[dict]:
    return [{"day": r.InvoiceDate.date(), "amount": r.amount,
             "item": r.Description if isinstance(r.Description, str) else None}
            for r in part.itertuples()]


def text(value) -> str:
    if pd.isna(value):
        return ""
    return str(int(value)) if isinstance(value, float) else str(value)


def gift_file(name: str, about: str, part: pd.DataFrame) -> None:
    rows = [["InvoiceNo", "StockCode", "Description", "Quantity", "InvoiceDate", "UnitPrice", "CustomerID", "Country"]]
    rows += [[r.InvoiceNo, r.StockCode, text(r.Description), r.Quantity, r.InvoiceDate.strftime("%Y-%m-%d %H:%M:%S"),
              str(r.UnitPrice), text(r.CustomerID), r.Country] for r in part.itertuples()]
    write(name, rows)
    record(name, about, REAL, gift_sales(part),
           {"Quantity": Decimal(int(part.Quantity.sum()))}, "InvoiceDate")


def real_files(shop: pd.DataFrame, connecticut: str) -> None:
    day = shop.InvoiceDate.dt.date
    gift_file("real_gift_shop_sunday.csv", "One quiet Sunday, no refunds", shop[day == date(2011, 2, 6)])
    gift_file("real_gift_shop_december_day.csv", "One day with refunds", shop[day == date(2010, 12, 22)])
    gift_file("real_gift_shop_iceland.csv", "A year of orders from Iceland", shop[shop.Country == "Iceland"])
    gift_file("real_gift_shop_usa.csv", "A year of orders from the USA, many refunds", shop[shop.Country == "USA"])
    gift_file("real_gift_shop_singapore.csv", "Orders from Singapore with large manual corrections",
              shop[shop.Country == "Singapore"])
    gift_file("real_gift_shop_canada.csv", "Orders from Canada", shop[shop.Country == "Canada"])

    weekly = pd.read_csv(connecticut, dtype=str)
    names = {"unnamed_column": "Week Ending", "adult_use": "Adult Use", "medical": "Medical", "total": "Total"}
    weekly = weekly[list(names)].rename(columns=names)
    weekly["Week Ending"] = weekly["Week Ending"].str[:10]
    write("real_connecticut_weekly.csv", [list(weekly.columns), *weekly.values.tolist()])
    record("real_connecticut_weekly.csv", "Weekly takings: two parts and their total", REAL,
           [{"day": date.fromisoformat(d), "amount": Decimal(t)} for d, t in zip(weekly["Week Ending"], weekly["Total"])],
           {c: sum(map(Decimal, weekly[c]), Decimal(0)) for c in ("Adult Use", "Medical", "Total")}, "Week Ending")

    # The same shop's numbers, typed the way other shops export them.
    daily = shop.groupby(day).agg(amount=("amount", "sum"), orders=("InvoiceNo", "nunique"))
    sales = [{"day": d, "amount": a.quantize(CENT)} for d, a in daily.amount.items()]
    write("restyled_daily_totals_day_first.csv", [["Date", "Bills", "Total Sales"]] + [
        [s["day"].strftime("%d/%m/%Y"), n, comma(s["amount"])] for s, n in zip(sales, daily.orders)])
    record("restyled_daily_totals_day_first.csv", "A year of daily totals, day first", RESTYLED, sales,
           {"Total Sales": sum(s["amount"] for s in sales), "Bills": Decimal(int(daily.orders.sum()))}, "Date")

    france = shop[(shop.Country == "France") & (shop.InvoiceDate < "2011-03-01")]
    sales = gift_sales(france)
    write("restyled_german_export.csv", [["Datum", "Artikel", "Menge", "Betrag"]] + [
        [s["day"].strftime("%d.%m.%Y"), s["item"], r.Quantity, european(s["amount"]) + " €"]
        for s, r in zip(sales, france.itertuples())], delimiter=";", encoding="cp1252")
    record("restyled_german_export.csv", "German export: semicolons, decimal commas", RESTYLED,
           [{**s, "amount": s["amount"].quantize(CENT)} for s in sales],
           {"Betrag": sum(s["amount"].quantize(CENT) for s in sales)}, "Datum")

    week = shop[(shop.Country == "EIRE") & (day >= date(2011, 3, 1)) & (day <= date(2011, 3, 12))]
    sales = [{**s, "amount": s["amount"].quantize(CENT)} for s in gift_sales(week)]
    total = sum(s["amount"] for s in sales)
    write("restyled_till_report.csv", [["Sales Report"], ["Period: 1 March 2011 to 12 March 2011"], [],
          ["Date", "Invoice", "Item", "Amount"]] + [
        [s["day"].strftime("%m/%d/%Y"), r.InvoiceNo, s["item"], f"£{comma(s['amount'])}".replace("£-", "-£")]
        for s, r in zip(sales, week.itertuples())] + [["Grand Total", "", "", "£" + comma(total)]])
    record("restyled_till_report.csv", "Title lines above, grand total below, month first", RESTYLED, sales,
           {"Amount": total}, "Date")


# ------------------------------------------------------------- made-up files

def made_up_sales(seed: int, days: int, per_day: tuple[int, int], items: dict[str, str],
                  start: date = date(2024, 1, 1), payments: tuple[str, ...] = ("Cash", "Card")) -> list[dict]:
    rng = random.Random(seed)
    sales = []
    for offset in range(days):
        for _ in range(rng.randint(*per_day)):
            item = rng.choice(list(items))
            quantity = rng.randint(1, 5)
            price = Decimal(items[item])
            sales.append({"day": start + timedelta(days=offset), "item": item, "quantity": quantity,
                          "price": price, "amount": quantity * price, "payment": rng.choice(payments)})
    return sales


def without_payment(sales: list[dict]) -> list[dict]:
    """For files that have no payment column, so no payment answer can be expected."""
    return [{k: v for k, v in s.items() if k != "payment"} for s in sales]


def total_of(sales: list[dict], key: str = "amount") -> Decimal:
    return sum((s[key] for s in sales), Decimal(0))


def made_up_files() -> None:
    sales = made_up_sales(1, 60, (2, 5), {"Rice 25kg": "1450.00", "Mustard Oil 5L": "925.50", "Sugar": "44.75",
                                          "Tea 500g": "260.00", "Ghee Tin": "112500.00"}, payments=("Cash", "UPI", "Card"))
    write("madeup_grocery_india.csv", [["Bill Date", "Particulars", "Qty", "Rate", "Amount", "Payment Mode"]] + [
        [s["day"].strftime("%d-%m-%Y"), s["item"], s["quantity"], indian(s["price"]), "Rs. " + indian(s["amount"]), s["payment"]]
        for s in sales])
    record("madeup_grocery_india.csv", "Lakh commas, Rs., day first", MADE_UP, sales, {"Amount": total_of(sales)}, "Bill Date")

    sales = made_up_sales(2, 25, (2, 4), {"Notebook": "85", "Pen": "20", "Geometry Box": "310", "School Bag": "1850"},
                          start=date(2024, 3, 1))
    write("madeup_stationery_nepal.csv", [["S.N.", "Date", "Item Name", "Qty", "Amt (NPR)", "Paid By"]] + [
        [n, s["day"].strftime("%d/%m/%y"), s["item"], s["quantity"], f"{s['amount']:,}/-", s["payment"]]
        for n, s in enumerate(sales, 1)])
    record("madeup_stationery_nepal.csv", "Amounts like 1,850/-, two-digit years", MADE_UP, sales,
           {"Amt (NPR)": total_of(sales)}, "Date")

    rng = random.Random(3)
    rows, sales, parts = [], [], {"Cash": Decimal(0), "Card": Decimal(0), "UPI": Decimal(0)}
    for offset in range(45):
        amounts = {k: Decimal(rng.randint(80000, 900000)) / 100 for k in parts}
        when = date(2024, 1, 1) + timedelta(days=offset)
        for key, value in amounts.items():
            parts[key] += value
        total = sum(amounts.values())
        sales.append({"day": when, "amount": total})
        rows.append([when.strftime("%d %b %Y"), *map(comma, amounts.values()), comma(total)])
    write("madeup_daily_closing.csv", [["Date", "Cash", "Card", "UPI", "Total"], *rows])
    record("madeup_daily_closing.csv", "One line per day, a column per payment type", MADE_UP, sales,
           {**parts, "Total": total_of(sales)}, "Date")
    ANSWERS[-1]["by_payment"] = {k: float(v) for k, v in parts.items()}

    sales = made_up_sales(4, 14, (6, 10), {"Latte": "4.50", "Espresso": "3.00", "Croissant": "3.75", "Sandwich": "8.95"})
    rows, bills = [], []
    for n, s in enumerate(sales, 1001):
        tax = (s["amount"] * Decimal("0.08")).quantize(CENT)
        bills.append({**s, "subtotal": s["amount"], "tax": tax, "amount": s["amount"] + tax})
        rows.append([f"R-{n}", datetime(s["day"].year, s["day"].month, s["day"].day, 8 + n % 11, n % 60).strftime("%m/%d/%Y %I:%M %p"),
                     s["item"], s["quantity"], "$" + plain(s["amount"]), "$" + plain(tax), "$" + plain(s["amount"] + tax), s["payment"]])
    write("madeup_cafe_us_till.csv", [["Receipt No", "Date/Time", "Item", "Qty", "Subtotal", "Tax", "Total", "Tender"], *rows])
    record("madeup_cafe_us_till.csv", "US café till with subtotal, tax and total", MADE_UP, bills,
           {"Subtotal": total_of(bills, "subtotal"), "Tax": total_of(bills, "tax"), "Total": total_of(bills)}, "Date/Time")

    sales = made_up_sales(5, 30, (2, 4), {"Dress": "79.00", "Scarf": "18.50", "Coat": "1240.00"})
    for s in sales[7::11]:
        s["amount"] = -s["amount"]
    write("madeup_boutique_refunds.csv", [["Date", "Product", "Net Amount", "Payment Method"]] + [
        [s["day"].isoformat(), s["item"], f"({comma(-s['amount'])})" if s["amount"] < 0 else comma(s["amount"]), s["payment"]]
        for s in sales])
    record("madeup_boutique_refunds.csv", "Refunds in brackets", MADE_UP, sales, {"Net Amount": total_of(sales)}, "Date")

    sales = without_payment(made_up_sales(6, 20, (4, 8), {"Bread": "40", "Milk": "30"}))
    write("madeup_bakery_same_sale_twice.csv", [["date", "item", "amount"]] + [
        [s["day"].isoformat(), s["item"], s["amount"]] for s in sales])
    record("madeup_bakery_same_sale_twice.csv", "Identical small sales that are all real", MADE_UP, sales,
           {"amount": total_of(sales)}, "date")

    sales = without_payment(made_up_sales(7, 20, (2, 4), {"Haircut": "25.00", "Colour": "80.00", "Shave": "12.00"}))
    lines = [[f"INV{n:04d}", s["day"].isoformat(), s["item"], plain(s["amount"])] for n, s in enumerate(sales, 1)]
    write("madeup_salon_exported_twice.csv", [["Invoice Number", "Date", "Service", "Total"], *lines, *lines[-9:]])
    record("madeup_salon_exported_twice.csv", "The last 9 receipts were exported twice", MADE_UP, sales,
           {"Total": total_of(sales)}, "Date")

    sales = without_payment(made_up_sales(8, 40, (1, 3), {"Bougie": "24.90", "Vase": "1349.00", "Cadre": "39.95"}))
    write("madeup_shop_france.csv", [["Date", "Produit", "Montant"]] + [
        [s["day"].strftime("%d/%m/%Y"), s["item"], european(s["amount"], "\u00a0") + " €"] for s in sales], delimiter=";")
    record("madeup_shop_france.csv", "French spacing: 1 349,00 €", MADE_UP, sales, {"Montant": total_of(sales)}, "Date")

    sales = made_up_sales(9, 30, (2, 3), {"Hammer": "19.99", "Drill": "129.00", "Nails": "4.25"})
    unread = sales[5::17]
    write("madeup_hardware_gaps.csv", [["Date", "Item", "Amount", "Paid By"]] + [
        [s["day"].isoformat(), s["item"], ("" if i % 2 else "pending") if s in unread else plain(s["amount"]), s["payment"]]
        for i, s in enumerate(sales)])
    known = [s for i, s in enumerate(sales) if s not in unread]
    record("madeup_hardware_gaps.csv", "Some amounts blank or 'pending'", MADE_UP, known, {"Amount": total_of(known)}, "Date")

    sales = without_payment(made_up_sales(10, 5, (1, 2), {"Honey": "12.00", "Jam": "6.50"}))
    write("madeup_market_stall_tiny.csv", [["Day", "What", "Price"]] + [
        [s["day"].isoformat(), s["item"], plain(s["amount"])] for s in sales])
    record("madeup_market_stall_tiny.csv", "Only a handful of lines", MADE_UP, sales, {"Price": total_of(sales)}, "Day")

    sales = without_payment(made_up_sales(11, 12, (3, 6), {"Paracetamol": "35.00", "Vitamin C": "120.00", "Syrup": "95.50"}, start=date(2024, 5, 1)))
    write("madeup_pharmacy_early_days.csv", [["Date", "Medicine", "Qty", "MRP", "Bill Amount"]] + [
        [s["day"].strftime("%d/%m/%Y"), s["item"], s["quantity"], plain(s["price"]), plain(s["amount"])] for s in sales])
    record("madeup_pharmacy_early_days.csv", "1 to 12 May: day and month cannot be told apart", MADE_UP, sales,
           {"Bill Amount": total_of(sales)}, "Date", dates_ambiguous=True)

    rng = random.Random(12)
    sales, rows = [], []
    for s in without_payment(made_up_sales(12, 30, (1, 3), {"Phone Case": "15.00", "Charger": "22.00", "Headphones": "89.00"})):
        discount = (s["amount"] * rng.choice([0, 0, 5, 10]) / 100).quantize(CENT)
        rows.append([s["day"].isoformat(), s["item"], s["quantity"], plain(s["price"]), plain(discount), plain(s["amount"] - discount)])
        sales.append({**s, "discount": discount, "amount": s["amount"] - discount})
    write("madeup_phone_shop_discounts.csv", [["order_date", "product", "units", "unit_price", "discount", "net_sales"], *rows], delimiter="\t")
    record("madeup_phone_shop_discounts.csv", "Tab separated, with a discount column", MADE_UP, sales,
           {"discount": total_of(sales, "discount"), "net_sales": total_of(sales)}, "order_date")

    sales = without_payment(made_up_sales(13, 21, (2, 4), {"Roses": "30.00", "Tulips": "18.00", "Wreath": "65.00"}, start=date(2024, 2, 5)))
    rows, week = [], []
    for i, s in enumerate(sales):
        week.append(s)
        rows.append([s["day"].isoformat(), s["item"], plain(s["amount"])])
        if i + 1 == len(sales) or sales[i + 1]["day"].isocalendar().week != s["day"].isocalendar().week:
            rows.append(["Total", "", plain(total_of(week))])
            week = []
    write("madeup_florist_weekly_totals.csv", [["Date", "Flowers", "Amount"], *rows])
    record("madeup_florist_weekly_totals.csv", "A total line after every week", MADE_UP, sales, {"Amount": total_of(sales)}, "Date")

    sales = made_up_sales(14, 18, (2, 4), {"Tyre": "95.00", "Oil Change": "49.90", "Wash": "15.00"})
    sheet = pd.DataFrame([["Garage takings"], [None], ["Date", "Job", "Charge", "Paid With"]] + [
        [datetime.combine(s["day"], datetime.min.time()), s["item"], float(s["amount"]), s["payment"]] for s in sales]
        + [["Total", None, float(total_of(sales)), None]])
    sheet.to_excel(HERE / "madeup_garage.xlsx", header=False, index=False)
    record("madeup_garage.xlsx", "Excel sheet with a title and a total line", MADE_UP, sales, {"Charge": total_of(sales)}, "Date")


if __name__ == "__main__":
    real_files(gift_shop(sys.argv[1]), sys.argv[2])
    made_up_files()
    lines = ",\n".join(json.dumps(answer, ensure_ascii=False) for answer in ANSWERS)
    (HERE / "answers.json").write_text(f"[\n{lines}\n]\n", encoding="utf-8")
    print(len(ANSWERS), "files")
