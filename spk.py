from datetime import datetime
import io
import os
import re
import subprocess
from decimal import Decimal

import pdfplumber
from IPython.display import display
from pdfplumber import display as pdisplay
from pdfplumber import page as ppage

from schema import (
    DataRow,
    StatementSummary,
    BankPdfParser,
)
from transformers import (
    RemoveZeroAmountTransformer,
    SpkRawMetaToDescTransformer,
    apply_transformers,
)


class SpkPdfParser(BankPdfParser):
    def __init__(self, debug: bool = False):
        super().__init__(debug)

    def extract(self, pdf_path: str) -> tuple[list[DataRow], StatementSummary]:
        rows: list[DataRow] = []

        with pdfplumber.open(pdf_path) as pdf:
            self.pdf = pdf

            print(f"Extracting data from PDF with {len(self.pdf.pages)} pages...")
            for i, page in enumerate(self.pdf.pages):
                page = SpkPage(page, debug=self.debug)
                page.extract(rows, skip=i == 0)

            summary = self.get_summary(pdf.pages[0], rows)


            trnsfrmers = [
                SpkRawMetaToDescTransformer(),
                RemoveZeroAmountTransformer(),
            ]
            rows = apply_transformers(rows, trnsfrmers)

            if self.debug:
                for row in rows:
                    print(f"+ {row}")

            if not self.validate(rows, summary):
                raise ValueError(
                    "Validation failed: extracted data does not match summary"
                )

        return rows, summary

    def validate(self, rows: list[DataRow], summary: StatementSummary) -> bool:
        total_spent = sum((row.amount for row in rows), Decimal(0))
        # debits = last_balance
        soll_balance = summary.debits + total_spent

        balance_match = soll_balance == summary.balance

        if not balance_match:
            print(f"Balance mismatch: {soll_balance} != {summary.balance}")

        return balance_match

    def get_summary(self, page: ppage.Page, rows: list[DataRow]) -> StatementSummary:

        settings = {
            "horizontal_strategy": "text",
            "intersection_tolerance": 5,
            "snap_tolerance": 5,
            "join_tolerance": 3,
        }

        table = page.extract_table(settings)
        if table is None or (table is not None and len(table) < 2):
            raise ValueError("First page should contain the last balance block")

        # first row: header
        # second row: kontostand
        last_balance_line = table[1]

        if len(last_balance_line) < 3 or last_balance_line[2] is None:
            raise ValueError("Last balance line should contain at least 2 columns")
        last_balance = Decimal(last_balance_line[2].replace(".", "").replace(",", "."))

        last_row = rows[-1]
        new_balance = last_row.raw_meta.pop()

        date_match = re.search(r"(\d{2}\.\d{2}\.\d{4})", new_balance)
        date = date_match.group(1) if date_match else None

        if date is None:
            raise ValueError("Failed to extract date from last transaction meta")
        stm_date = datetime.strptime(date, "%d.%m.%Y").date()

        amount_match = re.search(r"(\d[\d\.]*,\d{2})$", new_balance)
        amount = amount_match.group(1) if amount_match else None

        if amount is None:
            raise ValueError("Failed to extract amount from last transaction meta")
        balance = Decimal(amount.replace(".", "").replace(",", "."))

        if self.debug:
            print(f"Extracted new balance from last transaction meta: {new_balance}")
            print(f"Extracted date: {date}, amount: {amount}")

        # credits = 0
        # debits = last_balance
        # balance = new balance

        return StatementSummary(
            credits=Decimal(0), debits=last_balance, balance=balance, stm_date=stm_date
        )


class SpkPage:
    def __init__(self, page: ppage.Page, debug: bool = False):
        self.page = page

        self.debug = debug

        settings = {
            "horizontal_strategy": "text",
            "vertical_strategy": "lines",
            "intersection_tolerance": 5,
            "snap_tolerance": 5,
            "join_tolerance": 8,
        }

        table = page.extract_table(settings)

        if table is not None:
            # remove table header
            self.table = table[1:]
        else:
            self.table = None

        if self.debug:
            image = page.to_image(resolution=150, antialias=True)
            image.debug_tablefinder(settings)
            self._display_image(image, "Full page")

    def extract(self, rows: list[DataRow], skip: bool = False) -> list[DataRow]:
        if self.table is None:
            return []

        lines = self.table if not skip else self.table[1:]

        for line in lines:
            if line is not None:
                row = [c.strip() if c is not None else "" for c in line]

                # is a new entry. aka, the first column is a date
                raw_date = row[0].replace(" ", "")
                if re.match(r"\d{2}\.\d{2}\.\d{4}", raw_date):
                    txn_date = datetime.strptime(raw_date, "%d.%m.%Y").date()
                    amount = Decimal(0)
                    if row[2]:
                        amount = Decimal(row[2].replace(" ", "").replace(".", "").replace(",", "."))

                    entry = DataRow(
                        description=row[1],
                        amount=amount,
                        txn_date=txn_date,
                    )
                    rows.append(entry)
                else:
                    if not rows:
                        print(
                            f"Warning: found continuation line without a previous row: {row}"
                        )
                        continue

                    last_row = rows[-1]
                    if any(row):
                        last_row.raw_meta.append(" ".join(row).strip())

        return rows

    def _is_notebook(self) -> bool:
        try:
            shell = get_ipython().__class__.__name__
            if shell == "ZMQInteractiveShell":
                return True
            return False
        except NameError:
            return False

    def _is_kitty(self) -> bool:
        return (
            "KITTY_WINDOW_ID" in os.environ or os.environ.get("TERM") == "xterm-kitty"
        )

    def _display_image(self, img: pdisplay.PageImage, title: str):
        print(title)

        if self._is_notebook():
            display(img)
        elif self._is_kitty():
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            subprocess.run(
                ["kitty", "+kitten", "icat"], input=buf.getvalue(), check=True
            )
