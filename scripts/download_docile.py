"""Download DocILE and sample a small fixed subset (stdlib only).

Access: DocILE needs a secret token from https://docile.rossum.ai (see the project's README).
Provide it via the DOCILE_TOKEN env var (never as an argument, never committed).
LICENCE: the repo's MIT licence covers the code; the dataset's own terms were NOT confirmed.
Read the terms on docile.rossum.ai before use. Do not commit or redistribute DocILE files.

Usage:
  export DOCILE_TOKEN=...            # or put it in .env and `set -a; source .env`
  python scripts/download_docile.py download --dataset annotated-trainval --dest data/docile/raw
  python scripts/download_docile.py sample --raw data/docile/raw --n 150 --seed 42 \
      --out data/docile/subset --manifest config/docile_subset_ids.json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://docile-dataset-rossum.s3.eu-west-1.amazonaws.com"
MIN_ZIP_BYTES = 100_000_000  # the official script treats smaller files as a wrong token/name


def safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    """Extract while rejecting paths that escape ``dest`` (zip-slip)."""
    root = dest.resolve()
    for member in zf.infolist():
        target = (dest / member.filename).resolve()
        if root != target and root not in target.parents:
            raise ValueError(f"unsafe path in archive: {member.filename!r}")
    zf.extractall(dest)


def download(dataset: str, dest: Path) -> None:
    token = os.environ.get("DOCILE_TOKEN")
    if not token:
        sys.exit("DOCILE_TOKEN is not set. Get a token at https://docile.rossum.ai")
    dest.mkdir(parents=True, exist_ok=True)
    zip_path = dest / f"{dataset}.zip"
    url = f"{BASE}/{token}/{dataset}.zip"
    print(f"downloading dataset '{dataset}' -> {zip_path}")
    try:
        with urllib.request.urlopen(url) as r, open(zip_path, "wb") as f:  # noqa: S310
            shutil.copyfileobj(r, f, length=1 << 20)
    except urllib.error.HTTPError as e:
        zip_path.unlink(missing_ok=True)
        sys.exit(f"HTTP {e.code}: wrong token or dataset name?")  # never echo the URL (has token)
    if zip_path.stat().st_size < MIN_ZIP_BYTES:
        zip_path.unlink()
        sys.exit("downloaded file is suspiciously small: wrong token or dataset name?")
    with zipfile.ZipFile(zip_path) as zf:
        safe_extract(zf, dest)
    zip_path.unlink()
    print(f"extracted to {dest}")


def choose_ids(ids: list[str], n: int, seed: int) -> list[str]:
    """Deterministic sample, independent of input order."""
    return sorted(random.Random(seed).sample(sorted(ids), k=min(n, len(ids))))


def sample(raw: Path, n: int, seed: int, out: Path, manifest: Path) -> None:
    pdfs = sorted(raw.rglob("pdfs/*.pdf"))
    if not pdfs:
        sys.exit(f"no pdfs/*.pdf found under {raw}: layout differs, inspect it and adjust")
    base = pdfs[0].parent.parent  # directory that holds pdfs/, annotations/, ocr/
    ids = choose_ids([p.stem for p in pdfs], n, seed)
    for sub in ("pdfs", "annotations", "ocr"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    missing = 0
    for doc_id in ids:
        for sub, ext in (("pdfs", "pdf"), ("annotations", "json"), ("ocr", "json")):
            src = base / sub / f"{doc_id}.{ext}"
            if src.exists():
                shutil.copy2(src, out / sub / src.name)
            elif sub == "pdfs":
                sys.exit(f"missing {src}")
            else:
                missing += 1
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"seed": seed, "n": len(ids), "ids": ids}, indent=2) + "\n")
    print(
        f"sampled {len(ids)} docs -> {out} (manifest {manifest}); "
        f"{missing} annotation/ocr files absent"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download")
    d.add_argument("--dataset", default="annotated-trainval")
    d.add_argument("--dest", type=Path, default=Path("data/docile/raw"))
    s = sub.add_parser("sample")
    s.add_argument("--raw", type=Path, default=Path("data/docile/raw"))
    s.add_argument("--n", type=int, default=150)
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--out", type=Path, default=Path("data/docile/subset"))
    s.add_argument("--manifest", type=Path, default=Path("config/docile_subset_ids.json"))
    a = ap.parse_args()
    if a.cmd == "download":
        download(a.dataset, a.dest)
    else:
        sample(a.raw, a.n, a.seed, a.out, a.manifest)


if __name__ == "__main__":
    main()
