from dataclasses import dataclass, field
from typing import Any, Protocol
from decimal import Decimal
from datetime import date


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

    # All other lines of one transaction are here
    raw_meta: list[str] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)


class BankExtractor:
    pdf_path: str

    def extract(self) -> tuple[list[DataRow], StatementSummary]:
        raise NotImplementedError()

    def validate(self, rows: list[DataRow], summary: StatementSummary) -> bool:
        raise NotImplementedError()

