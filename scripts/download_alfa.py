"""Fetch CMU ALFA processed.zip (272 MB, figshare, MD5-checked) and extract the
nine CSV topics scripts/run_alfa.py reads into data/alfa/ (~60 MB).

    python scripts/download_alfa.py                     # download
    python scripts/download_alfa.py --zip path/to/processed.zip   # local copy
"""
import argparse
from pathlib import Path

from dronedispatch.alfa import CITATION, download

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", default=None)
    ap.add_argument("--dest", default=ROOT / "data" / "alfa")
    a = ap.parse_args()
    d = download(a.dest, a.zip)
    print(f"ALFA topics in {d}\nCite: {CITATION}")
