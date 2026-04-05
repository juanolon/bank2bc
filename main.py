#!/usr/bin/env python

import os
import io
import re
import subprocess
from argparse import ArgumentParser as ArgParser
import pdfplumber
from pdfplumber import page as ppage
from pdfplumber import display as pdisplay
from IPython.display import display
from dataclasses import dataclass, field
from typing import Any
from datetime import date, datetime
from decimal import Decimal

from beancount.core.data import Transaction, Posting, new_metadata
from beancount.core.amount import Amount
from beancount.parser import printer

BANK_ACCOUNT = "Assets:AT:Raika:Checking"
DEFAULT_EXPENSE_ACCOUNT = "Expenses:Unknown"
CURRENCY = "EUR"


@dataclass
class Column:
    name: str
    left: float
    right: float


@dataclass
class TextLine:
    bottom: float
    # We use field(default_factory=list) so every new line gets an empty list by default
    words: list[dict[str, Any]] = field(default_factory=list)

@dataclass
class StatementSummary:
    gutschriften: Decimal
    lastschriften: Decimal
    year: int

@dataclass
class DataRow:
    # The main columns of the transaction (e.g., [Booking Date, Description, Value Date, Amount])
    line: list[str]

    txn_date: date
    description: str
    amount: Decimal

    # All other lines of one transaction are here
    meta: list[str] = field(default_factory=list)


# 2026-03-01 * "SEPA Lastschrift" ""
#   raw_meta: "Mandatsref 1234 | Creditor ID ABC"
#   Assets:AT:Raika:Checking       -30.90 EUR
#   Expenses:Unknown                30.90 EUR


class BankExtractor:
    def extract(self) -> list[DataRow]:
        raise NotImplementedError()

    def validate(self) -> bool:
        raise NotImplementedError()


class BeanCountWriter:
    def __init__(self, extractor: BankExtractor, debug: bool = False):
        self.extractor = extractor

    def write(self, output_path: str):
        entries = []
        rows = self.extractor.extract()

        for i, row in enumerate(rows):
            txn = self.row_to_txn(row, i)
            entries.append(txn)

        with open(output_path, "w") as f:
            printer.print_entries(entries, file=f)

    def row_to_txn(self, row: DataRow, lineno: int) -> Transaction:
        meta = new_metadata(lineno=lineno, filename=self.extractor.pdf_path)
        for i, m in enumerate(row.meta):
            meta[f"raw_meta_{i}"] = m

        # Posting(account, amount, cost, price, flag, meta)
        bank_posting = Posting(
            BANK_ACCOUNT, Amount(-row.amount, CURRENCY), None, None, None, None
        )
        counter_posting = Posting(
            DEFAULT_EXPENSE_ACCOUNT,
            None,
            None,
            None,
            None,
            None,
        )

        print(f"meta: {meta}\n bank: {bank_posting}\n, counter: {counter_posting}")

        return Transaction(
            meta=meta,
            date=row.txn_date,
            flag="!",
            payee=row.description,
            narration="",
            tags=set(),
            links=set(),
            postings=[bank_posting, counter_posting],
        )


class RaikaExtractor(BankExtractor):
    def __init__(self, pdf_path: str, debug: bool = False):
        self.pdf_path = pdf_path
        self.debug = debug

    def get_summary(self, page: ppage.Page) -> StatementSummary:
        bottom_rect = min(page.rects, key=lambda r: r["width"])
        bottom_left = page.crop(
            (
                0,
                bottom_rect["top"] + 1,
                bottom_rect["x0"] + 1,
                page.height,
            )
        )

        gutschriften = None
        lastschriften = None
        year = None

        bottom_lines = bottom_left.extract_text_simple()
        if self.debug:
            print(f"Extracted bottom text: {bottom_lines}")

        for line in bottom_lines.splitlines():
            line = line.strip()

            if line.startswith("Gutschriften"):
                value_str = line.replace("Gutschriften", "").strip()
                gutschriften = Decimal(value_str.replace(".", "").replace(",", "."))

            if line.startswith("Lastschriften"):
                value_str = line.replace("Lastschriften", "").strip()
                lastschriften = Decimal(value_str.replace(".", "").replace(",", "."))

            if line.startswith("Auszug"):
                # parse the year from the bottom text "Auszug ... vom datum"
                match = re.search(r"vom\s+(\d{2}\.\d{2}\.\d{4})", line)
                if match:
                    date_str = match.group(1)
                    year = datetime.strptime(date_str, "%d.%m.%Y").year

        if self.debug:
            print(f"Parsed summary line: {line}, gutschriften: {gutschriften}, lastschriften: {lastschriften}, year: {year}")

        if gutschriften is None or lastschriften is None or year is None:
            raise ValueError("Failed to parse summary block")

        return StatementSummary(
            gutschriften=gutschriften,
            lastschriften=lastschriften,
            year=year,
        )

    def extract(self) -> list[DataRow]:
        rows: list[DataRow] = []

        with pdfplumber.open(self.pdf_path) as pdf:
            self.pdf = pdf

            summary = self.get_summary(pdf.pages[-1])

            print(f"Extracting data from PDF with {len(self.pdf.pages)} pages...")
            for i, page in enumerate(self.pdf.pages):
                page = RaikaPage(page, summary.year, debug=self.debug)
                page.extract(rows, skip=i == 0)

            if not self.validate(rows, summary):
                raise ValueError("Validation failed: extracted data does not match summary")

        return rows

    def validate(self, rows: list[DataRow], summary: StatementSummary) -> bool:
        total_gutschriften = sum((row.amount for row in rows if row.amount > 0), Decimal(0))

        total_lastschriften = sum((row.amount for row in rows if row.amount < 0), Decimal(0))

        gutschritten_ok = total_gutschriften == summary.gutschriften
        lastschriften_ok = total_lastschriften == summary.lastschriften

        if not gutschritten_ok:
            print(f"Gutschriften mismatch: {total_gutschriften} != {summary.gutschriften}")

        if not lastschriften_ok:
            print(f"Lastschriften mismatch: {total_lastschriften} != {summary.lastschriften}")

        return gutschritten_ok and lastschriften_ok

class RaikaPage:
    # for date detection
    DATE_RE = re.compile(r"\d{2}\.\d{2}")

    # line detection toleration
    ROW_TOL = 1.5  # pixels

    def __init__(self, page: ppage.Page, year: str = '', debug: bool = False):
        self.page = page
        self.year = year

        self.debug = debug
        image = page.to_image(resolution=150, antialias=True)
        self._display_image(image, "Full page")

        self.header = None
        self.bottom = None
        self.table = None

        self.header_words = []

        self.columns = []
        self.table_area = None
        self.words = []
        self.grouped_rows = []

        self._get_boxes()

    def _get_boxes(self):
        # pdf contains two boxes. one is the header of the table, the other is at the bottom of the table
        header_rect = max(self.page.rects, key=lambda r: r["width"])
        bottom_rect = min(self.page.rects, key=lambda r: r["width"])

        self.bottom = self.page.crop(
            (
                bottom_rect["x0"] + 1,
                bottom_rect["top"] + 1,
                bottom_rect["x1"],
                bottom_rect["bottom"],
            )
        )
        # x0, top, x1, bottom = bbox
        self.header = self.page.crop(
            (
                header_rect["x0"] + 1,
                header_rect["top"] + 1,
                header_rect["x1"],
                header_rect["bottom"],
            )
        )
        # crop are top-based coordinates
        self.table = self.page.crop(
            (
                header_rect["x0"],  # left aligned with header
                header_rect["bottom"],  # start just below header
                header_rect["x1"],  # same width
                bottom_rect["top"],
            )
        )

        header_words = self.header.extract_words()
        self.header_words = sorted(header_words, key=lambda w: w["x0"])

        if self.debug:
            print("Extracted table:")
            self._display_image(
                self.table.to_image(resolution=150, antialias=True), "Table"
            )

            print(f"Found header with text {self.header.extract_text()}")
            header_img = self.header.to_image(resolution=150, antialias=True)
            columns = self.get_columns()
            for column in columns:
                header_img.draw_vline(column.left, stroke="red", stroke_width=1)
                header_img.draw_vline(column.right, stroke="blue", stroke_width=1)

            self._display_image(header_img, f"Header with {self.header_words}")

            self._display_image(
                self.bottom.to_image(resolution=150, antialias=True),
                f"Bottom with {self.bottom.extract_text()}",
            )

    def get_columns(self) -> list[Column]:
        columns: list[Column] = []
        for i, w in enumerate(self.header_words):
            left = w["x0"]

            if i < len(self.header_words) - 1:
                right = self.header_words[i + 1]["x0"] - 2
            else:
                right = w["x1"]

            columns.append(Column(name=w["text"], left=left, right=right))

        return columns

    def get_lines(self) -> list[TextLine]:
        lines = []

        words = self.table.extract_words(use_text_flow=True)
        words = sorted(words, key=lambda w: w["bottom"])

        for w in words:
            placed = False
            for row in lines:
                if abs(row.bottom - w["bottom"]) < self.ROW_TOL:
                    row.words.append(w)
                    placed = True
                    break

            if not placed:
                lines.append(TextLine(bottom=w["bottom"], words=[w]))

        return lines

    def extract(self, rows: list[DataRow], skip: bool = False) -> list[DataRow]:
        lines = self.get_lines()
        columns = self.get_columns()

        # skip first line: Alter Kontostand...
        if skip:
            lines = lines[1:]

        for line in lines:
            row = [""] * len(columns)

            for word in line.words:
                col = self.assign_column(word, columns)

                if col is not None:
                    row[col] += " " + word["text"]

            row = [c.strip() for c in row]

            # is a new entry. aka, the first column is a date
            if self._looks_like_date(row[0]) and row[3].strip():
                entry = DataRow(
                    line=row,
                    description=row[1],
                    amount=Decimal(row[3].replace(".", "").replace(",", ".")),
                    txn_date=datetime.strptime(row[0], "%d.%m")
                    .date()
                    .replace(year=self.year),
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
                    last_row.meta.append(" ".join(row).strip())

        return rows

    def assign_column(self, word, columns: list[Column]) -> int | None:
        x = word["x0"]
        for i, col in enumerate(columns):
            if col.left <= x < col.right:
                return i
        # out of bounds?
        return None

    def _looks_like_date(self, text):
        return bool(self.DATE_RE.match(text.strip()))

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


def main():
    cli = ArgParser()
    cli.add_argument("--debug", action="store_true", help="Activate debug")
    cli.add_argument("--path", required=True, help="Path to the PDF file to extract")
    cli.add_argument("--output", required=True, help="Path to the output beancount file")

    args = cli.parse_args()

    extractor = RaikaExtractor(args.path, debug=args.debug)

    writer = BeanCountWriter(extractor)
    writer.write(args.output)


if __name__ == "__main__":
    main()
