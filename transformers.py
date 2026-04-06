from decimal import Decimal
from typing import Protocol
from schema import DataRow


class RowTransformer(Protocol):
    def transform(self, row: DataRow) -> list[DataRow]:
        ...
        # return []        → drop the row
        # return [row]     → pass through unchanged
        # return [a, b, c] → split into multiple rows


def apply_transformers(
    rows: list[DataRow], transformers: list[RowTransformer]
) -> list[DataRow]:
    for transformer in transformers:
        rows = [out for row in rows for out in transformer.transform(row)]
    return rows


class MetaParserTransformer:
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
