#!/usr/bin/env python

from argparse import ArgumentParser as ArgParser
from pathlib import Path


from .config import load_all_importers
from .importer import BeanCountImporter


def main():
    cli = ArgParser()
    cli.add_argument("--force", action="store_true", help="Force rewrite output")
    cli.add_argument("--debug", action="store_true", help="Activate debug")
    cli.add_argument("--path", required=True, help="Path to the PDF file to extract")
    cli.add_argument(
        "--output", required=True, help="Path to the output beancount file"
    )
    cli.add_argument(
        "--config-dir", required=True, help="Path to importers config directory"
    )
    cli.add_argument("--importer", required=True)
    cli.add_argument(
        "--tags",
        nargs="+",
        default=[],
        help="Tags to add to all imported entries in this run",
    )

    args = cli.parse_args()

    importers = load_all_importers(Path(args.config_dir))
    config = importers[args.importer]
    parser = config.extractor_class(args.debug)
    importer = BeanCountImporter(
        parser=parser,
        transformers=config.transformers,
        engine=config.engine,
        bank_account=config.bank_account,
    )
    importer.run(args.path, args.output, args.force, args.tags)


if __name__ == "__main__":
    main()
