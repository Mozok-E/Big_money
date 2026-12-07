"""Завантаження ігрових даних з папки data/."""
import csv
import json
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

ASSET_FILES = {
    "small_business": "small_business.csv",
    "big_business": "big_business.csv",
    "real_estate": "real_estate.csv",
    "car": "cars.csv",
    "fast_deal": "fast_deals.csv",
}
INT_FIELDS = {"price", "income", "expense", "amount", "cash", "salary"}


def _read_csv(name: str) -> list[dict]:
    with open(DATA_DIR / name, encoding="utf-8", newline="") as f:
        rows = []
        for row in csv.DictReader(f, skipinitialspace=True):
            row = {k.strip(): (v or "").strip() for k, v in row.items()}
            for k in INT_FIELDS & row.keys():
                row[k] = int(float(row[k]))
            rows.append(row)
        return rows


@dataclass
class GameData:
    professions: list[dict]
    dreams: list[dict]
    assets: dict[str, list[dict]]
    stocks: list[dict]
    lucky: list[dict]
    expenses: list[dict]
    market: list[dict]
    disasters: list[dict]
    phrases: dict[str, list[str]]


def load_data() -> GameData:
    stocks = _read_csv("stocks.csv")
    for s in stocks:
        s["price"] = int(s["price"])
    market = _read_csv("market.csv")
    for m in market:
        m["value"] = float(m["value"])
    disasters = _read_csv("disasters.csv")
    for d in disasters:
        d["value"] = float(d["value"])
    with open(DATA_DIR / "phrases.json", encoding="utf-8") as f:
        phrases = json.load(f)
    return GameData(
        professions=_read_csv("professions.csv"),
        dreams=_read_csv("dreams.csv"),
        assets={kind: _read_csv(fname) for kind, fname in ASSET_FILES.items()},
        stocks=stocks,
        lucky=_read_csv("lucky.csv"),
        expenses=_read_csv("expenses.csv"),
        market=market,
        disasters=disasters,
        phrases=phrases,
    )
