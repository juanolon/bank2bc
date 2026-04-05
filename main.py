#!/usr/bin/env python

from argparse import ArgumentParser as ArgParser

from beancount.core.amount import Amount
from beancount.core.data import Posting, Transaction, new_metadata
from beancount.parser import printer

from raika import RaikaExtractor
from schema import (
    BANK_ACCOUNT,
    CURRENCY,
    DEFAULT_EXPENSE_ACCOUNT,
    BankExtractor,
    DataRow,
)

# 2026-03-01 * "SEPA Lastschrift" ""
#   raw_meta: "Mandatsref 1234 | Creditor ID ABC"
#   Assets:AT:Raika:Checking       -30.90 EUR
#   Expenses:Unknown                30.90 EUR


class BeanCountWriter:
    def __init__(self, extractor: BankExtractor, debug: bool = False):
        self.extractor = extractor

    def write(self, output_path: str):
        entries = []
        rows = self.extractor.extract()

        for i, row in enumerate(rows):
            txn = self.row_to_txn(row, i)
            entries.append(txn)

        with open(output_path, "w") as f:
            printer.print_entries(entries, file=f)

    def row_to_txn(self, row: DataRow, lineno: int) -> Transaction:
        meta = new_metadata(lineno=lineno, filename=self.extractor.pdf_path)
        for i, m in enumerate(row.meta):
            meta[f"raw_meta_{i}"] = m

        # Posting(account, amount, cost, price, flag, meta)
        bank_posting = Posting(
            BANK_ACCOUNT, Amount(-row.amount, CURRENCY), None, None, None, None
        )
        counter_posting = Posting(
            DEFAULT_EXPENSE_ACCOUNT,
            None,
            None,
            None,
            None,
            None,
        )

        print(f"meta: {meta}\n bank: {bank_posting}\n, counter: {counter_posting}")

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

    writer = BeanCountWriter(extractor)
    writer.write(args.output)


if __name__ == "__main__":
    main()
