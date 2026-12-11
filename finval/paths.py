"""Filesystem locations used by finval."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
COMPANY_DIR = CONFIG_DIR / "companies"
SCENARIO_DIR = CONFIG_DIR / "scenarios"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
CATALOG_DIR = DATA_DIR / "catalog"
EXTRACTED_DIR = DATA_DIR / "extracted"
RESEARCH_DIR = DATA_DIR / "research"
OUTPUT_DIR = ROOT / "output"


def company_config_path(code: str) -> Path:
    return COMPANY_DIR / f"{code}.yaml"


def raw_dir(code: str) -> Path:
    return RAW_DIR / code


def extracted_dir(code: str) -> Path:
    return EXTRACTED_DIR / code


def catalog_path(code: str) -> Path:
    return CATALOG_DIR / f"{code}_filings.json"


def research_dir(code: str) -> Path:
    return RESEARCH_DIR / code


def output_dir(code: str, run_id: str) -> Path:
    return OUTPUT_DIR / code / run_id
