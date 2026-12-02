import json
from pathlib import Path


def iso_countries():
    path = Path(__file__).resolve().parents[1] / "data" / "iso3166_1_alpha2.json"
    return json.loads(path.read_text(encoding="utf-8"))
