#!/usr/bin/env python

from argparse import ArgumentParser as ArgParser
import re

from beancount.core.amount import Amount
from beancount.core.data import Balance, Posting, Transaction, new_metadata
from beancount.parser import printer

from raika import RaikaExtractor
from rules import ClassificationRule, MetaFieldRule, RulesEngine
from schema import (
    BANK_ACCOUNT,
    CURRENCY,
    BankExtractor,
    DataRow,
)

# 2026-03-01 * "SEPA Lastschrift" ""
#   raw_meta: "Mandatsref 1234 | Creditor ID ABC"
#   Assets:AT:Raika:Checking       -30.90 EUR
#   Expenses:Unknown                30.90 EUR


def get_rules() -> list[ClassificationRule]:
    return [
        MetaFieldRule(
            key="Zahlungsempfänger",
            pattern=re.compile(r"A1 Telekom", re.I),
            account="Expenses:Telecom",
        ),
        MetaFieldRule(
            key="Verwendungszweck",
            pattern=re.compile(r"Miete|Betriebskosten|WBV", re.I),
            account="Expenses:Housing:Rent",
        ),
    ]


class BeanCountWriter:
    def __init__(
        self, extractor: BankExtractor, engine: RulesEngine, debug: bool = False
    ):
        self.extractor = extractor
        self.engine = engine

    def write(self, output_path: str):
        entries = []
        rows, summary = self.extractor.extract()

        for i, row in enumerate(rows):
            account = self.engine.classify(row)
            txn = self.row_to_txn(row, i, account)
            entries.append(txn)

        balance = Balance(
            meta=new_metadata(
                lineno=len(entries) + 1, filename=self.extractor.pdf_path
            ),
            date=summary.stm_date,
            account=BANK_ACCOUNT,
            amount=Amount(summary.balance, CURRENCY),
            tolerance=None,
            diff_amount=None,
        )
        entries.append(balance)

        with open(output_path, "w") as f:
            printer.print_entries(entries, file=f)

    def row_to_txn(self, row: DataRow, lineno: int, account: str) -> Transaction:
        meta = new_metadata(lineno=lineno, filename=self.extractor.pdf_path)
        for key, value in row.meta.items():
            safe_key = (
                key.lower()
                .replace("ö", "oe")
                .replace("ä", "ae")
                .replace("ü", "ue")
                .replace("ß", "ss")
                .replace("-", "_")
                .replace("/", "_")
                .replace(" ", "_")
            )
            safe_key = re.sub(r"[^a-z0-9_]", "_", safe_key)
            meta[f"{safe_key}"] = value

        # Posting(account, amount, cost, price, flag, meta)
        bank_posting = Posting(
            BANK_ACCOUNT, Amount(-row.amount, CURRENCY), None, None, None, None
        )
        counter_posting = Posting(
            account,
            Amount(row.amount, CURRENCY),
            None,
            None,
            None,
            None,
        )

        return Transaction(
            meta=meta,
            date=row.txn_date,
            flag="!",
            payee=row.description,
            narration="",
            tags=set(),
            links=set(),
            postings=[bank_posting, counter_posting],
        )


def main():
    cli = ArgParser()
    cli.add_argument("--debug", action="store_true", help="Activate debug")
    cli.add_argument("--path", required=True, help="Path to the PDF file to extract")
    cli.add_argument(
        "--output", required=True, help="Path to the output beancount file"
    )

    args = cli.parse_args()

    extractor = RaikaExtractor(args.path, debug=args.debug)
    engine = RulesEngine(get_rules())

    writer = BeanCountWriter(extractor, engine)
    writer.write(args.output)


if __name__ == "__main__":
    main()
