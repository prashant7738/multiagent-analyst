import pytest

from agents.column_names import is_code_name, is_money_name, is_sale_number_name


@pytest.mark.parametrize("name", [
    "InvoiceNo", "Invoice No.", "invoice_id", "StockCode", "SKU", "Phone", "Bill No", "CustomerID", "Receipt",
])
def test_codes_are_not_amounts(name):
    assert is_code_name(name) and not is_money_name(name)


@pytest.mark.parametrize("name", [
    "Amount", "UnitPrice", "Grand Total", "Net", "Paid", "Invoice Total", "Bill Amount", "Rate", "SalesAmount",
])
def test_amounts_are_not_codes(name):
    assert is_money_name(name) and not is_code_name(name)


@pytest.mark.parametrize("name", ["No of Items", "Number of Units", "Qty", "Total Quantity", "Tax Rate", "Profit Margin %"])
def test_counts_and_percentages_are_neither(name):
    assert not is_money_name(name) and not is_code_name(name)


def test_only_a_sale_number_identifies_a_sale():
    assert all(map(is_sale_number_name, ["Receipt No", "transaction_id", "ID", "record_id", "OrderID"]))
    assert not any(map(is_sale_number_name, ["Customer ID", "StockCode", "Item Code", "Phone", "Amount"]))
