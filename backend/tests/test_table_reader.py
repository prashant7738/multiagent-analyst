"""Files exported from tills, banks and spreadsheets rarely start at row 1 or end at the last sale."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from agents.agent_1 import _load_dataframe


def load(text: str, encoding: str = "utf-8") -> pd.DataFrame:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sales.csv"
        path.write_bytes(text.encode(encoding))
        return _load_dataframe(str(path))


class TestCsvLayouts(unittest.TestCase):
    def test_title_lines_above_the_header_are_skipped(self):
        df = load("Ram Store\nSales report January\n\nDate,Item,Amount\n2024-01-01,Tea,10\n2024-01-02,Milk,20\n")
        self.assertEqual(list(df.columns), ["Date", "Item", "Amount"])
        self.assertEqual(df["Amount"].sum(), 30)

    def test_total_line_is_not_counted_as_a_sale(self):
        df = load("Date,Item,Amount\n2024-01-01,Tea,10\n2024-01-02,Milk,20\nGrand Total,,30\n")
        self.assertEqual(df["Amount"].sum(), 30)
        self.assertEqual(df.attrs["left_out_rows"], [{"line": 4, "reason": "total line", "text": "Grand Total,,30"}])

    def test_total_line_in_a_two_column_file(self):
        self.assertEqual(load("Item,Sales\nTea,10\nMilk,20\nTotal,30\n")["Sales"].sum(), 30)

    def test_a_product_called_total_is_kept(self):
        self.assertEqual(load("Item,Sales\nTea,10\nTotal,20\nMilk,5\n")["Sales"].sum(), 35)

    def test_repeated_header_lines_are_skipped(self):
        self.assertEqual(load("Item,Sales\nTea,10\nItem,Sales\nMilk,20\n")["Sales"].sum(), 30)

    def test_semicolon_file_with_decimal_commas(self):
        df = load("Date;Item;Amount\n2024-01-01;Tea;1,50\n2024-01-02;Milk, fresh, cold;2,25\n")
        self.assertEqual(df["Amount"].tolist(), ["1,50", "2,25"])

    def test_tab_and_pipe_files(self):
        self.assertEqual(load("Item\tSales\nTea\t10\n")["Sales"].tolist(), [10])
        self.assertEqual(load("Item|Sales\nTea|10\n")["Sales"].tolist(), [10])

    def test_note_with_a_line_break_inside_quotes(self):
        self.assertEqual(load('Item,Note,Sales\nTea,"hot\nsweet",10\nMilk,,20\n')["Sales"].tolist(), [10, 20])

    def test_empty_trailing_columns_are_dropped(self):
        self.assertEqual(list(load("Item,Sales,,\nTea,10,,\nMilk,20,,\n").columns), ["Item", "Sales"])

    def test_utf16_export_from_excel(self):
        self.assertEqual(load("Item\tSales\nचिया\t10\n", "utf-16")["Item"].tolist(), ["चिया"])

    def test_code_with_leading_zeros_keeps_them(self):
        self.assertEqual(load("SKU,Sales\n00123,10\n00045,20\n")["SKU"].tolist(), ["00123", "00045"])

    def test_single_column_file(self):
        self.assertEqual(load("Sales\n10\n20\n")["Sales"].sum(), 30)

    def test_a_line_that_does_not_fit_is_an_error_not_a_guess(self):
        with self.assertRaises(ValueError):
            load("Item,Sales\nTea,1,200,5\nMilk,20\n")


class TestExcelLayouts(unittest.TestCase):
    def test_title_and_total_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sales.xlsx"
            pd.DataFrame([
                ["Ram Store", None, None], [None, None, None], ["Date", "Item", "Amount"],
                ["2024-01-01", "Tea", 10], ["2024-01-02", "Milk", 20.5], ["Total", None, 30.5],
            ]).to_excel(path, header=False, index=False)
            df = _load_dataframe(str(path))
        self.assertEqual(list(df.columns), ["Date", "Item", "Amount"])
        self.assertEqual(df["Amount"].tolist(), [10, 20.5])


if __name__ == "__main__":
    unittest.main()
