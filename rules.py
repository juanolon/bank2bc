import re
from dataclasses import dataclass
from typing import Protocol

from schema import (
    DEFAULT_EXPENSE_ACCOUNT,
    DataRow,
)


class ClassificationRule(Protocol):
    def match(self, row: "DataRow") -> str | None: ...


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


class RulesEngine:
    def __init__(self, rules: list[ClassificationRule]):
        self.rules = rules

    def classify(self, row: DataRow) -> str:
        for rule in self.rules:
            result = rule.match(row)
            if result is not None:
                return result
        return DEFAULT_EXPENSE_ACCOUNT
