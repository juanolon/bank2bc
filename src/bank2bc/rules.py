from decimal import Decimal
import re
from dataclasses import dataclass, field
from typing import Protocol

from .schema import (
    DEFAULT_EXPENSE_ACCOUNT,
    DataRow,
)


@dataclass
class ClassificationResult:
    """
    Outcome of a classification rule match.
    """

    account: str
    meta: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)


class ClassificationRule(Protocol):
    def match(self, row: "DataRow") -> ClassificationResult | None: ...


@dataclass
class DescRule:
    pattern: re.Pattern
    account: str
    meta: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def match(self, row: DataRow) -> ClassificationResult | None:
        if row.description and self.pattern.search(row.description):
            return ClassificationResult(self.account, self.meta, self.tags)
        return None


@dataclass
class MetaFieldRule:
    key: str
    pattern: re.Pattern
    account: str
    meta: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def match(self, row: DataRow) -> ClassificationResult | None:
        value = row.meta.get(self.key, "")
        if value and self.pattern.search(value):
            return ClassificationResult(self.account, self.meta, self.tags)
        return None


@dataclass
class MetaAndRule:
    conditions: list[tuple[str, re.Pattern]]
    account: str
    meta: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def match(self, row: DataRow) -> ClassificationResult | None:
        for key, pattern in self.conditions:
            value = row.meta.get(key, "")
            if not (value and pattern.search(value)):
                return None
        return ClassificationResult(self.account, self.meta, self.tags)


@dataclass
class MetaOrRule:
    conditions: list[tuple[str, re.Pattern]]
    account: str
    meta: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def match(self, row: DataRow) -> ClassificationResult | None:
        for key, pattern in self.conditions:
            value = row.meta.get(key, "")
            if value and pattern.search(value):
                return ClassificationResult(self.account, self.meta, self.tags)
        return None


@dataclass
class DescAmountRule:
    desc_pattern: re.Pattern
    amount: Decimal
    account: str
    meta: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def match(self, row: DataRow) -> ClassificationResult | None:
        if (
            row.description
            and self.desc_pattern.search(row.description)
            and row.amount == self.amount
        ):
            return ClassificationResult(self.account, self.meta, self.tags)
        return None


class RulesEngine:
    def __init__(self, rules: list[ClassificationRule]):
        self.rules = rules

    def classify(self, row: DataRow) -> ClassificationResult:
        for rule in self.rules:
            result = rule.match(row)
            if result is not None:
                return result
        return ClassificationResult(DEFAULT_EXPENSE_ACCOUNT)
