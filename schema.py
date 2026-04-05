from dataclasses import dataclass, field
from typing import Any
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


class BankExtractor:
    def extract(self) -> list[DataRow]:
        raise NotImplementedError()

    def validate(self, rows: list[DataRow], summary: StatementSummary) -> bool:
        raise NotImplementedError()
