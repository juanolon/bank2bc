from decimal import Decimal
import re
from dataclasses import dataclass
from typing import Protocol

from .schema import (
    DEFAULT_EXPENSE_ACCOUNT,
    DataRow,
)


class ClassificationRule(Protocol):
    def match(self, row: "DataRow") -> str | None: ...


@dataclass
class DescRule:
    pattern: re.Pattern
    account: str

    def match(self, row: DataRow) -> str | None:
        if row.description and self.pattern.search(row.description):
            return self.account
        return None


@dataclass
class MetaFieldRule:
    key: str
    pattern: re.Pattern
    account: str

    def match(self, row: DataRow) -> str | None:
        value = row.meta.get(self.key, "")
        if value and self.pattern.search(value):
            return self.account
        return None


@dataclass
class MetaAndRule:
    conditions: list[tuple[str, re.Pattern]]
    account: str

    def match(self, row: DataRow) -> str | None:
        for key, pattern in self.conditions:
            value = row.meta.get(key, "")
            if not (value and pattern.search(value)):
                return None
        return self.account


@dataclass
class MetaOrRule:
    conditions: list[tuple[str, re.Pattern]]
    account: str

    def match(self, row: DataRow) -> str | None:
        for key, pattern in self.conditions:
            value = row.meta.get(key, "")
            if value and pattern.search(value):
                return self.account
        return None


@dataclass
class DescAmountRule:
    desc_pattern: re.Pattern
    amount: Decimal
    account: str

    def match(self, row: DataRow) -> str | None:
        if (
            row.description
            and self.desc_pattern.search(row.description)
            and row.amount == self.amount
        ):
            return self.account
        return None


class RulesEngine:
    def __init__(self, rules: list[ClassificationRule]):
        self.rules = rules

    def classify(self, row: DataRow) -> str:
        for rule in self.rules:
            result = rule.match(row)
            if result is not None:
                return result
        return DEFAULT_EXPENSE_ACCOUNT
