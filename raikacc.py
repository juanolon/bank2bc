from datetime import date, datetime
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
    RemoveEmptyTransformer,
    ReplaceYearTransformer,
    apply_transformers,
)


class RaikaCCPdfParser(BankPdfParser):
    def __init__(self, debug: bool = False):
        super().__init__(debug)

    def extract(self, pdf_path: str) -> tuple[list[DataRow], StatementSummary]:
        rows: list[DataRow] = []

        with pdfplumber.open(pdf_path) as pdf:
            self.pdf = pdf

            summary = self.get_summary(pdf.pages[0], pdf.pages[-1])

            print(f"Extracting data from PDF with {len(self.pdf.pages)} pages...")
            for i, page in enumerate(self.pdf.pages):
                page = RaikaCCPage(page, debug=self.debug)
                page.extract(rows, skip=i == 0)

            trnsfrmers = [
                ReplaceYearTransformer(summary.stm_date.year),
                RemoveEmptyTransformer(),
            ]
            rows = apply_transformers(rows, trnsfrmers)

            if not self.validate(rows, summary):
                raise ValueError(
                    "Validation failed: extracted data does not match summary"
                )

        return rows, summary

    def validate(self, rows: list[DataRow], summary: StatementSummary) -> bool:
        # last balance + last credits - new debits should equal new balance
        total_spent = sum((row.amount for row in rows), Decimal(0))

        debits_match = total_spent == summary.debits

        if not debits_match:
            print(f"Debits mismatch: {total_spent} != {summary.debits}")

        return debits_match

    def get_summary(
        self, first_page: ppage.Page, last_page: ppage.Page
    ) -> StatementSummary:

        first_table = first_page.extract_table(table_settings={})
        last_table = last_page.extract_table(table_settings={})

        if self._get_cell_text(first_table, 1, 2).lower() != "alter kartensaldo":
            raise ValueError(
                "Failed to parse summary block: 'alter kartensaldo' not found"
            )

        last_balance_raw = self._get_cell_text(first_table, 1, 5)

        if self._get_cell_text(first_table, 2, 2).lower() != "ihre zahlung vormonat":
            raise ValueError(
                "Failed to parse summary block: 'ihre zahlung vormonat' not found"
            )
        last_payment_raw = self._get_cell_text(first_table, 2, 5)

        new_balance_raw = self._get_cell_text(last_table, -1, -1)

        top_left_corner = first_page.crop(
            (
                first_page.width / 2,
                0,
                first_page.width,
                first_page.height / 3,
            )
        )

        stm_date_raw = None
        top_left_text = top_left_corner.extract_text_simple()
        stm_date_match = re.search(r"Datum[:\s]+(\d{2}\.\d{2}\.\d{4})", top_left_text)
        if stm_date_match:
            stm_date_raw = stm_date_match.group(1)

        if self.debug:
            print(
                f"Extracted data: \n* top left text: {top_left_text}\n* last balance raw: {last_balance_raw}\n* last payment raw: {last_payment_raw}\n* new balance raw: {new_balance_raw}\n* stm date raw: {stm_date_raw}"
            )

        last_balance = Decimal(
            last_balance_raw.replace("EUR", "").replace(".", "").replace(",", ".")
        )
        payment = Decimal(
            last_payment_raw.replace("EUR", "").replace(".", "").replace(",", ".")
        )

        balance = Decimal(
            new_balance_raw.replace("EUR", "").replace(".", "").replace(",", ".")
        )
        debits = balance + last_balance + payment
        stm_date = (
            datetime.strptime(stm_date_raw.strip(), "%d.%m.%Y").date()
            if stm_date_raw
            else None
        )

        if self.debug:
            print(
                f"Parsed summary: balance: {balance}, debits: {debits}, date: {stm_date}"
            )

        if balance is None or debits is None or stm_date is None:
            raise ValueError("Failed to parse summary block")

        return StatementSummary(
            credits=Decimal(0),
            debits=debits,
            balance=balance,
            stm_date=stm_date,
        )

    def _get_cell_text(
        self, table: list[list[str | None]] | None, row_idx: int, col_idx: int
    ) -> str:
        if table is None:
            return ""
        try:
            cell = table[row_idx][col_idx]
            return cell.strip() if cell is not None else ""
        except IndexError:
            return ""


class RaikaCCPage:
    # for date detection
    DATE_RE = re.compile(r"^\d{2}\.\d{2}$")
    FULL_DATE_RE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")

    def __init__(self, page: ppage.Page, debug: bool = False):
        self.page = page

        self.debug = debug

        table = page.extract_table(table_settings={})

        if table is not None:
            # remove table header
            self.table = table[1:]

        if self.debug:
            image = page.to_image(resolution=150, antialias=True)
            image.debug_tablefinder(table_settings={})
            self._display_image(image, "Full page")

    def extract(self, rows: list[DataRow], skip: bool = False) -> list[DataRow]:
        # skip first line: Alter Kontostand...
        if skip:
            lines = self.table[2:]
        else:
            lines = self.table[1:]

        for line in lines:
            if line[0] is not None:
                txn_date = self._parse_date(line[0].strip())
                amount = Decimal(0)
                if line[5] is not None and line[5].strip():
                    raw = line[5].replace("EUR", "").replace(".", "").replace(",", ".")
                    amount = Decimal(raw)

                entry = DataRow(
                    description=line[2] if line[2] is not None else "",
                    amount=amount,
                    txn_date=txn_date,
                )
                rows.append(entry)

        return rows

    def _parse_date(self, date_str: str) -> date:
        if self.FULL_DATE_RE.match(date_str.strip()):
            return datetime.strptime(date_str.strip(), "%d.%m.%Y").date()
        elif self.DATE_RE.match(date_str.strip()):
            return datetime.strptime(date_str.strip(), "%d.%m").date()
        else:
            raise ValueError(f"Unrecognized date format: {date_str}")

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
