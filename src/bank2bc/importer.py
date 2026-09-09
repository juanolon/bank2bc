from datetime import timedelta
import os
import re
from typing import Iterable
from beancount.core.amount import Amount
from beancount.core.data import Balance, Posting, Transaction, new_metadata
from beancount.parser import printer

from .schema import (
    CURRENCY,
    BankPdfParser,
    DataRow,
    RowTransformer,
    StatementSummary,
)
from .rules import RulesEngine
from .transformers import apply_transformers


# Valid beancount tag chars: lowercase letters, digits, "-" and "_"
TAG_CHARS_RE = re.compile(r"[^a-z0-9_\-]")


def normalize_tags(raw_tags: Iterable[str]) -> set[str]:
    """Normalize raw tags into beancount tags.

    - whitespace splits into separate tags
    - leading '#' is stripped
    - lowercased, non valid chars become '-'
    """
    result = set()
    for raw in raw_tags:
        for part in raw.split():
            result.add(TAG_CHARS_RE.sub("-", part.lstrip("#").lower()))
    result.discard("")
    return result


class BeanCountImporter:
    def __init__(
        self,
        parser: BankPdfParser,
        transformers: list[RowTransformer],
        engine: RulesEngine,
        bank_account: str,
    ):
        self.parser = parser
        self.transformers = transformers
        self.engine = engine
        self.bank_account = bank_account

    def run(
        self,
        pdf_path: str,
        output_path: str,
        force: bool,
        cli_tags: Iterable[str] = (),
    ) -> None:
        rows, summary = self.parser.extract(pdf_path)
        rows = apply_transformers(rows, self.transformers)

        entries = []
        for i, row in enumerate(rows):
            entries.append(self._row_to_txn(row, i, pdf_path, cli_tags))

        entries.append(self._make_balance(summary, len(entries), pdf_path))

        if os.path.exists(output_path) and not force:
            print(f"Error: {output_path} already exists. Use --force to overwrite.")
            return

        with open(output_path, "w") as f:
            printer.print_entries(entries, file=f)

        print(f"Wrote {len(entries)} entries to {output_path}")

    def _row_to_txn(
        self,
        row: DataRow,
        lineno: int,
        pdf_path: str,
        cli_tags: Iterable[str],
    ) -> Transaction:
        meta = new_metadata(lineno=lineno, filename=pdf_path)
        result = self.engine.classify(row)

        for key, value in row.meta.items():
            if key.startswith("_"):
                continue
            safe_key = _to_beancount_key(key)
            meta[safe_key] = value

        for key, value in result.meta.items():
            if key.startswith("_"):
                continue
            safe_key = _to_beancount_key(key)
            meta[safe_key] = value

        tags = normalize_tags(set(cli_tags) | set(result.tags))

        # Posting(account, amount, cost, price, flag, meta)
        bank_posting = Posting(
            self.bank_account,
            Amount(row.amount, CURRENCY),
            None,
            None,
            None,
            None,
        )
        counter_posting = Posting(
            result.account,
            Amount(-row.amount, CURRENCY),
            None,
            None,
            None,
            None,
        )

        return Transaction(
            meta=meta,
            date=row.txn_date,
            flag="*",
            payee=row.payee if row.payee else row.description,
            narration=row.narration,
            tags=tags,
            links=set(),
            postings=[bank_posting, counter_posting],
        )

    def _make_balance(
        self,
        summary: StatementSummary,
        lineno: int,
        pdf_path: str,
    ) -> Balance:
        meta = new_metadata(lineno=lineno, filename=pdf_path)

        # balance dates need to be the next day of the last day, otherwise it don't take into account the transactions of the last day
        balance_date = summary.stm_date + timedelta(days=1)

        return Balance(
            meta=meta,
            date=balance_date,
            account=self.bank_account,
            amount=Amount(summary.balance, CURRENCY),
            tolerance=None,
            diff_amount=None,
        )


def _to_beancount_key(key: str) -> str:
    return (
        key.lower()
        .replace("ö", "oe")
        .replace("ä", "ae")
        .replace("ü", "ue")
        .replace("ß", "ss")
        .replace("-", "_")
        .replace("/", "_")
        .replace(" ", "_")
    )
