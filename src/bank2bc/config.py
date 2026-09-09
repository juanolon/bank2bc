from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import re

import yaml

from .raika import RaikaPdfParser
from .raikacc import RaikaCCPdfParser
from .rules import (
    DescAmountRule,
    DescRule,
    MetaAndRule,
    MetaFieldRule,
    MetaOrRule,
    RulesEngine,
)
from .schema import BankPdfParser
from .spk import SpkPdfParser
from .transformers import (
    DescPatternMappingRule,
    MetaPatternMappingRule,
    MetaKeyMappingRule,
    PayeeMappingRule,
    PayeeNarrationTransformer,
    RowTransformer,
)


EXTRACTOR_REGISTRY: dict[str, type[BankPdfParser]] = {
    "Raika": RaikaPdfParser,
    "RaikaCC": RaikaCCPdfParser,
    "Spk": SpkPdfParser,
}


def build_rules(data: dict) -> tuple[RulesEngine, list[PayeeMappingRule]]:
    classification = []
    for entry in data.get("classification", []):
        t = entry["type"]
        if t == "meta_field":
            classification.append(
                MetaFieldRule(
                    entry["key"],
                    re.compile(entry["pattern"], re.I),
                    account=entry["account"],
                    meta=entry.get("meta", {}),
                    tags=entry.get("tags", []),
                )
            )
        elif t == "desc":
            classification.append(
                DescRule(
                    re.compile(entry["pattern"], re.I),
                    account=entry["account"],
                    meta=entry.get("meta", {}),
                    tags=entry.get("tags", []),
                )
            )
        elif t == "meta_and":
            classification.append(
                MetaAndRule(
                    conditions=[
                        (c["key"], re.compile(c["pattern"], re.I))
                        for c in entry["conditions"]
                    ],
                    account=entry["account"],
                    meta=entry.get("meta", {}),
                    tags=entry.get("tags", []),
                )
            )
        elif t == "meta_or":
            classification.append(
                MetaOrRule(
                    conditions=[
                        (c["key"], re.compile(c["pattern"], re.I))
                        for c in entry["conditions"]
                    ],
                    account=entry["account"],
                    meta=entry.get("meta", {}),
                    tags=entry.get("tags", []),
                )
            )
        elif t == "desc_amount":
            classification.append(
                DescAmountRule(
                    re.compile(entry["pattern"], re.I),
                    amount=Decimal(entry["amount"]),
                    account=entry["account"],
                    meta=entry.get("meta", {}),
                    tags=entry.get("tags", []),
                )
            )

    payee_mapping = []
    for entry in data.get("payee_mapping", []):
        t = entry["type"]
        if t == "meta_pattern":
            payee_mapping.append(
                MetaPatternMappingRule(
                    payee_key=entry["payee_key"],
                    payee_pattern=re.compile(entry["payee_pattern"], re.I),
                    narration_key=entry["narration_key"],
                    narration_pattern=re.compile(entry["narration_pattern"], re.I),
                )
            )
        elif t == "meta_key":
            payee_mapping.append(
                MetaKeyMappingRule(
                    entry["payee_key"],
                    entry["narration_key"],
                )
            )
        elif t == "desc_pattern":
            payee_mapping.append(
                DescPatternMappingRule(
                    payee_pattern=re.compile(entry["payee_pattern"], re.I),
                    narration_pattern=re.compile(entry["narration_pattern"], re.I)
                    if "narration_pattern" in entry
                    else None,
                )
            )

    return RulesEngine(classification), payee_mapping


@dataclass
class ImporterConfig:
    name: str
    extractor_class: type[BankPdfParser]
    transformers: list[RowTransformer]
    bank_account: str
    engine: RulesEngine


def load_importer_config(yaml_path: Path) -> ImporterConfig:
    with open(yaml_path) as f:
        data = yaml.safe_load(f)

    extractor_class = EXTRACTOR_REGISTRY[data["extractor"]]
    engine, payee_mapping = build_rules(data)

    transformers: list[RowTransformer] = []
    if payee_mapping:
        transformers.append(PayeeNarrationTransformer(payee_mapping))

    return ImporterConfig(
        name=yaml_path.stem,
        extractor_class=extractor_class,
        transformers=transformers,
        bank_account=data["bank_account"],
        engine=engine,
    )


def load_all_importers(config_dir: Path) -> dict[str, ImporterConfig]:
    return {p.stem: load_importer_config(p) for p in sorted(config_dir.glob("*.yaml"))}
