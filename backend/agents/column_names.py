"""What a column's name says about its contents, shared by every agent."""

import re

_COUNT_WORDS = {"count", "counts", "qty", "quantity", "quantities", "units", "items", "pieces", "pcs"}
_CODE_WORDS = {
    "id", "ids", "uuid", "guid", "code", "sku", "barcode", "upc", "ean", "hsn", "isbn", "imei",
    "phone", "mobile", "telephone", "tel", "fax", "whatsapp",
    "zip", "zipcode", "postal", "postcode", "pin", "pincode", "gstin", "ref", "reference",
}
_NUMBER_WORDS = {"no", "nr", "number", "#"}
_SALE_DOCUMENT_WORDS = {
    "invoice", "receipt", "order", "bill", "transaction", "txn", "voucher", "sale", "payment",
    "ticket", "row", "record", "entry", "serial", "sr", "s", "sn",
}
_OTHER_ENTITY_WORDS = {
    "customer", "client", "user", "buyer", "supplier", "vendor", "product", "item", "stock", "sku",
    "staff", "employee", "cashier", "store", "shop", "branch", "table", "category",
}
_MONEY_WORDS = {
    "sales", "revenue", "turnover", "profit", "cost", "cogs", "price", "amount", "amt", "budget", "tax",
    "vat", "gst", "discount", "total", "subtotal", "net", "gross", "paid", "fee", "fees", "tip", "tips",
    "expense", "expenses", "refund", "balance", "mrp", "charge", "charges", "commission", "income",
    "salary", "takings", "earnings", "due", "cash", "value",
}
_PERCENT_WORDS = {"percent", "percentage", "pct", "rate", "margin", "ratio"}


def name_tokens(column_name: str) -> set[str]:
    """Lowercase words of a column name; splits "InvoiceNo" and "invoice_no" alike."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", str(column_name))
    return set(re.findall(r"[a-z0-9]+|#", spaced.lower()))


def is_code_name(column_name: str) -> bool:
    """True for IDs, codes, phone numbers and the like: digits that must never be summed."""
    tokens = name_tokens(column_name)
    if tokens & _COUNT_WORDS or "of" in tokens:
        return False
    if tokens & _CODE_WORDS:
        return True
    if tokens & _NUMBER_WORDS and len(tokens) > 1:
        return True
    return bool(tokens) and tokens <= {"invoice", "receipt", "voucher"}


def is_sale_number_name(column_name: str) -> bool:
    """True for a number that identifies one sale, not a customer or product."""
    tokens = name_tokens(column_name)
    if not is_code_name(column_name) or tokens & _OTHER_ENTITY_WORDS:
        return False
    return bool(tokens & _SALE_DOCUMENT_WORDS) or tokens <= {"id", "uuid", "guid"}


def is_money_name(column_name: str) -> bool:
    """True when the name says the column holds amounts of money."""
    tokens = name_tokens(column_name)
    if is_code_name(column_name) or tokens & _COUNT_WORDS:
        return False
    if tokens == {"rate"}:  # shops use a bare "Rate" for the price of one unit
        return True
    return bool(tokens & _MONEY_WORDS) and not tokens & _PERCENT_WORDS
