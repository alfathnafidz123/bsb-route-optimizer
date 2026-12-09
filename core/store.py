"""Simpan / muat hasil run optimasi (JSON) di folder results/."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from .data import ROOT

RESULTS = ROOT / "results"


def save_result(res: dict) -> Path:
    RESULTS.mkdir(exist_ok=True)
    p = res["params"]
    res["dibuat"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    path = RESULTS / f"hasil_{p['tahun']}-{p['bulan']:02d}.json"
    path.write_text(json.dumps(res, default=str))
    return path


def list_results() -> list[Path]:
    return sorted(RESULTS.glob("hasil_*.json"), reverse=True)


def load_result(path: Path) -> dict:
    res = json.loads(Path(path).read_text())
    res["stops_df"] = pd.DataFrame(res["stops"])
    res["requests_df"] = pd.DataFrame(res["requests"])
    if "rute_ulang" in res:
        res["rute_ulang"]["stops_df"] = pd.DataFrame(res["rute_ulang"]["stops"])
    return res
