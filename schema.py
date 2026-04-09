from dataclasses import dataclass, field
from typing import Any, Protocol
from decimal import Decimal
from datetime import date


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
    words: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class StatementSummary:
    balance: Decimal
    credits: Decimal
    debits: Decimal
    stm_date: date


@dataclass
class DataRow:
    txn_date: date
    description: str
    amount: Decimal

    payee: str = ""
    narration: str = ""

    # All other lines of one transaction are here
    raw_meta: list[str] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)


class BankPdfParser:
    def __init__(self, debug: bool = False):
            self.debug = debug
    def extract(self, pdf_path: str) -> tuple[list[DataRow], StatementSummary]:
        raise NotImplementedError()

    def validate(self, rows: list[DataRow], summary: StatementSummary) -> bool:
        raise NotImplementedError()


class RowTransformer(Protocol):
    def transform(self, row: DataRow) -> list[DataRow]:
        ...
        # return []        → drop the row
        # return [row]     → pass through unchanged
        # return [a, b, c] → split into multiple rows
