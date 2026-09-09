from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Protocol, Sequence
from .schema import DataRow, RowTransformer


def apply_transformers(
    rows: list[DataRow], transformers: Sequence[RowTransformer]
) -> list[DataRow]:
    for transformer in transformers:
        rows = [out for row in rows for out in transformer.transform(row)]
    return rows


class RawMetaToDictTransformer:
    """
    BankPdfParser put all transaction lines into raw_meta.
    This transformer parses raw_meta lines into a structured meta dict
    It handles multi-line values
    04.12 DAUERAUFTRAG VOM 04.12 0412 -4,50
        Empfänger: Max Musterman
        Zahlungsreferenz: pizza
                          and more
    """

    def transform(self, row: DataRow) -> list[DataRow]:
        row.meta = self.parse_meta(row.raw_meta)
        return [row]

    def parse_meta(self, raw_lines: list[str]) -> dict[str, str]:
        result: dict[str, str] = {}
        current_key: str | None = None

        for line in raw_lines:
            line = line.strip()
            if not line:
                continue
            kv = _split_key_value(line)
            if kv:
                current_key, value = kv
                if current_key in result:
                    result[current_key] += " " + value
                else:
                    result[current_key] = value
            else:
                if current_key is not None:
                    result[current_key] += " " + line
                else:
                    result.setdefault("_raw", "")
                    result["_raw"] = (result["_raw"] + " " + line).strip()

        return result


class SpkRawMetaToDescTransformer:
    """
    BankPdfParser put all transaction lines into raw_meta.
    This transformer parses raw_meta lines into a structured meta dict
    It handles multi-line values
    04.12 DAUERAUFTRAG VOM 04.12 0412 -4,50
        Empfänger: Max Musterman
        Zahlungsreferenz: pizza
                          and more
    """

    def transform(self, row: DataRow) -> list[DataRow]:
        match row.description:
            case title if title.startswith("Dauerauftrag"):
                desc = "".join(row.raw_meta).strip()
            case title if title.startswith("Überweisung"):
                raw_desc = "".join(row.raw_meta).strip()
                desc, _, _ = raw_desc.partition("DATUM")
            case title if title.startswith("GutschriftÜberweisung") or title.startswith("Lastschrift"):
                raw_desc = "".join(row.raw_meta).strip()
                desc = raw_desc.split("AWV")[0].strip()
            case title if title.startswith("Kartenzahlung"):
                raw_desc = "".join(row.raw_meta).strip()
                desc = raw_desc.split("Debitk")[0].strip()
            case _:
                desc = row.description + "".join(row.raw_meta).strip()

        row.description = desc
        return [row]


class YearEndFeesTransformer:
    """
    Transforms end of year fees into separate entries. Example:
    29.12 Abschluss per 29.12.2023
        Sollzinsen 0101 -1,11
        Anweisungsbearbeitung 0101 -13,60
        Kontoführungsentgelt 0101 -37,69
    """

    def transform(self, row: DataRow) -> list[DataRow]:
        if not row.description.lower().startswith("abschluss per"):
            return [row]

        result = []
        for raw_line in row.raw_meta:
            parts = raw_line.strip().split()
            if len(parts) < 3:
                continue

            betrag_str = parts[-1]
            desc = " ".join(parts[:-2])
            amount = Decimal(betrag_str.replace(".", "").replace(",", "."))

            sub = DataRow(
                txn_date=row.txn_date,
                description=desc,
                amount=amount,
                meta={"_abschluss": "true"},
            )
            result.append(sub)

        return result if result else [row]

class RemoveZeroAmountTransformer:
    """
    Remove rows with zero amount
    """
    def transform(self, row: DataRow) -> list[DataRow]:
        if row.amount == 0:
            return []

        return [row]


class ReplaceEmptyYearTransformer:
    """
    Replace or add year to entry
    """
    def __init__(self, year: int):
        self.year = year

    def transform(self, row: DataRow) -> list[DataRow]:
        if row.txn_date.year == 1900:
            row.txn_date = row.txn_date.replace(year=self.year)

        return [row]

class PayeeMappingRule(Protocol):
    def enrich(self, row: DataRow) -> tuple[str, str] | None:
        ...
        # return (payee, narration) or None to pass


@dataclass
class MetaKeyMappingRule:
    """
    This PayeeMappingRule extracts payee and narration from meta keys. Example:

    - type: meta_key
        payee_key: Empfänger
        narration_key: Zahlungsreferenz

    Will convert
        DAUERAUFTRAG VOM 02.02
            Empfänger: "Max musterman"
            Zahlungsreferenz: "Miete"
    into bencount payee/narration: "Max musterman" "Miete"
    """
    payee_key: str
    narration_key: str

    def enrich(self, row: DataRow) -> tuple[str, str] | None:
        payee = row.meta.get(self.payee_key, "")
        narration = row.meta.get(self.narration_key, "")
        if not payee:
            return None
        return payee, narration

@dataclass
class MetaPatternMappingRule:
    """
    This PayeeMappingRule search a meta value for a pattern. If found, use a named capture
    group as the output string. Important! use the pattern names "payee" and "narration".

    - type: extract
        payee_key: Zahlungsempfänger
        payee_pattern: "(?P<payee>.+)"
        narration_key: Verwendungszweck
        narration_pattern: "^(?P<narration>BOB RECHNUNG)"

    Will convert
        SEPA Lastschrift
            Zahlungsempfänger: A1 Telekom Austria AG
            Verwendungszweck: BOB RECHNUNG 11/25 036341218/3 844321235668 913148

    into bencount payee/narration: "A1 Telekom Austria AG" "BOB RECHNUNG"
    """
    payee_key: str
    payee_pattern: re.Pattern      # matched against meta[payee_key]
    narration_key: str
    narration_pattern: re.Pattern  # matched against meta[narration_key], group("narration")

    def enrich(self, row: DataRow) -> tuple[str, str] | None:
        payee_val = row.meta.get(self.payee_key, "")
        narration_val = row.meta.get(self.narration_key, "")

        payee_match = self.payee_pattern.search(payee_val)
        narration_match = self.narration_pattern.search(narration_val)

        if not payee_match and not narration_match:
            return None

        payee = payee_match.group("payee") if payee_match else payee_val
        narration = narration_match.group("narration") if narration_match else narration_val

        return payee, narration

@dataclass
class DescPatternMappingRule:
    """
    This PayeeMappingRule extracts payee and narration from the description. Example:

    """
    payee_pattern: re.Pattern
    narration_pattern: re.Pattern | None

    def enrich(self, row: DataRow) -> tuple[str, str] | None:
        description = " ".join(row.description.split())
        payee_match = self.payee_pattern.search(description)
        payee = payee_match.group("payee") if payee_match else row.description

        narration = ""
        if self.narration_pattern is not None:
            narration_match = self.narration_pattern.search(row.description)
            narration = narration_match.group("narration") if narration_match else ""

        if not payee_match:
            return None

        return payee, narration

class PayeeNarrationTransformer:
    """
    Add payee and narration to the row based on PayeeMappingRule rules. Example:
    04.12 DAUERAUFTRAG VOM 04.12 0412 -4,50
        Empfänger: Max Musterman
        Zahlungsreferenz: pizza
                          and more
    We want payee = "Max Musterman" and narration = "pizza and more"
    """

    def __init__(self, rules: list[PayeeMappingRule]):
        self.rules = rules

    def transform(self, row: DataRow) -> list[DataRow]:
        for rule in self.rules:
            result = rule.enrich(row)
            if result is not None:
                row.payee, row.narration = result
                break
        if not row.payee:
            row.payee = row.description  # fallback
        return [row]


def _split_key_value(line: str) -> tuple[str, str] | None:
    if ":" not in line:
        return None
    key, value = line.split(":", 1)
    key = key.strip()
    value = value.strip()
    if not key or not value:
        return None
    if not key[0].isalpha():
        return None
    if not all(c.isalpha() or c in (" ", "-", "/") for c in key):
        return None
    return key, value
