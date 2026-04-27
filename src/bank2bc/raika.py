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
    Column,
    DataRow,
    StatementSummary,
    BankPdfParser,
    TextLine,
)
from transformers import (
    RawMetaToDictTransformer,
    RemoveZeroAmountTransformer,
    ReplaceEmptyYearTransformer,
    YearEndFeesTransformer,
    apply_transformers,
)


class RaikaPdfParser(BankPdfParser):
    def __init__(self, debug: bool = False):
        super().__init__(debug)

    def extract(self, pdf_path: str) -> tuple[list[DataRow], StatementSummary]:
        rows: list[DataRow] = []

        with pdfplumber.open(pdf_path) as pdf:
            self.pdf = pdf

            summary = self.get_summary(pdf.pages[-1])

            print(f"Extracting data from PDF with {len(self.pdf.pages)} pages...")
            for i, page in enumerate(self.pdf.pages):
                page = RaikaPage(page, debug=self.debug)
                page.extract(rows, skip=i == 0)

            trnsfrmers = [
                RawMetaToDictTransformer(),
                YearEndFeesTransformer(),
                ReplaceEmptyYearTransformer(summary.stm_date.year),
                RemoveZeroAmountTransformer(),
            ]
            rows = apply_transformers(rows, trnsfrmers)

            if not self.validate(rows, summary):
                raise ValueError(
                    "Validation failed: extracted data does not match summary"
                )

        return rows, summary

    def validate(self, rows: list[DataRow], summary: StatementSummary) -> bool:
        total_credits = sum((row.amount for row in rows if row.amount > 0), Decimal(0))

        total_debits = sum((row.amount for row in rows if row.amount < 0), Decimal(0))

        credits_match = total_credits == summary.credits
        debits_match = total_debits == summary.debits

        if not credits_match:
            print(f"Credits mismatch: {total_credits} != {summary.credits}")

        if not debits_match:
            print(f"Debits mismatch: {total_debits} != {summary.debits}")

        return credits_match and debits_match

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
        bottom_lines = bottom_left.extract_text_simple()

        bottom_right = page.crop(
            (
                bottom_rect["x0"] + 1,
                bottom_rect["top"] + 1,
                bottom_rect["x1"],
                bottom_rect["bottom"],
            )
        )
        bottom_right_lines = bottom_right.extract_text_simple().splitlines()
        if bottom_right_lines[0].strip() != "Neuer Kontostand":
            raise ValueError("Last page should contain the new balance block")

        balance_line = bottom_right_lines[1].strip().split()
        balance = Decimal(balance_line[-1].replace(".", "").replace(",", "."))

        credits = None
        debits = None
        stm_date = None

        if self.debug:
            print(f"Extracted bottom text: {bottom_lines}")

        for line in bottom_lines.splitlines():
            line = line.strip()

            if line.startswith("Gutschriften"):
                value_str = line.replace("Gutschriften", "").strip()
                credits = Decimal(value_str.replace(".", "").replace(",", "."))

            if line.startswith("Lastschriften"):
                value_str = line.replace("Lastschriften", "").strip()
                debits = Decimal(value_str.replace(".", "").replace(",", "."))

            if line.startswith("Auszug"):
                # parse the year from the bottom text "Auszug ... vom datum"
                match = re.search(r"vom\s+(\d{2}\.\d{2}\.\d{4})", line)
                if match:
                    date_str = match.group(1)
                    stm_date = datetime.strptime(date_str, "%d.%m.%Y").date()

        if self.debug:
            print(
                f"Parsed summary: balance: {balance}, credits: {credits}, debits: {debits}, date: {stm_date}"
            )

        if credits is None or debits is None or stm_date is None:
            raise ValueError("Failed to parse summary block")

        return StatementSummary(
            credits=credits, debits=debits, balance=balance, stm_date=stm_date
        )


class RaikaPage:
    # for date detection
    DATE_RE = re.compile(r"^\d{2}\.\d{2}$")
    FULL_DATE_RE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")

    # line detection toleration
    ROW_TOL = 1.5  # pixels

    def __init__(self, page: ppage.Page, debug: bool = False):
        self.page = page

        self.debug = debug

        if self.debug:
            image = page.to_image(resolution=150, antialias=True)
            self._display_image(image, "Full page")

        # header words, used to determine column positions
        self.header_words = []

        # main table words. they will be grouped into lines and assigned to columns based on the header positions
        self.table_words = []

        self._get_boxes()

    def _get_boxes(self):
        # pdf contains two boxes. one is the header of the table, the other is at the bottom of the table
        header_rect = max(self.page.rects, key=lambda r: r["width"])
        bottom_rect = min(self.page.rects, key=lambda r: r["width"])

        # x0, top, x1, bottom = bbox
        header = self.page.crop(
            (
                header_rect["x0"] + 1,
                header_rect["top"] + 1,
                header_rect["x1"],
                header_rect["bottom"],
            )
        )
        # crop are top-based coordinates
        table = self.page.crop(
            (
                header_rect["x0"],  # left aligned with header
                header_rect["bottom"],  # start just below header
                header_rect["x1"],  # same width
                bottom_rect["top"],
            )
        )
        self.table_words = table.extract_words(use_text_flow=True)

        header_words = header.extract_words()
        self.header_words = sorted(header_words, key=lambda w: w["x0"])

        if self.debug:
            print("Extracted table:")
            self._display_image(table.to_image(resolution=150, antialias=True), "Table")

            print(f"Found header with text {header.extract_text()}")
            header_img = header.to_image(resolution=150, antialias=True)
            columns = self.get_columns()
            for column in columns:
                header_img.draw_vline(column.left, stroke="red", stroke_width=1)
                header_img.draw_vline(column.right, stroke="blue", stroke_width=1)

            self._display_image(header_img, f"Header with {self.header_words}")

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

        words = sorted(self.table_words, key=lambda w: w["bottom"])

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
            if re.match(r"\d{2}\.\d{2}", row[0]):
                txn_date = self._parse_date(row[0])
                amount = Decimal(0)
                if row[3]:
                    amount = Decimal(row[3].replace(".", "").replace(",", "."))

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

    def _parse_date(self, date_str: str) -> date:
        if self.FULL_DATE_RE.match(date_str.strip()):
            return datetime.strptime(date_str.strip(), "%d.%m.%Y").date()
        elif self.DATE_RE.match(date_str.strip()):
            return datetime.strptime(date_str.strip(), "%d.%m").date()
        else:
            raise ValueError(f"Unrecognized date format: {date_str}")

    def assign_column(self, word, columns: list[Column]) -> int | None:
        x = word["x0"]
        for i, col in enumerate(columns):
            if col.left <= x < col.right:
                return i
        # out of bounds?
        return None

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
