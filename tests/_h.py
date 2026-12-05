"""Pembantu uji sederhana (gaya yang sama dengan uji lain: check + hitung)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
n_ok = 0


def check(name: str, cond: bool) -> None:
    global n_ok
    assert cond, f"GAGAL: {name}"
    n_ok += 1
    print(f"ok   {name}")


def done() -> None:
    print(f"\nSEMUA {n_ok} UJI LULUS")
