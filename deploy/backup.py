#!/usr/bin/env python3
"""Hourly SQLite backup with 14-day retention.

Runs inside the dedicated compose service. Uses the online backup API, so the
live database (WAL mode) is copied consistently without stopping the app.
"""
import gzip
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

DB = Path("/data/twitch_aggregator.db")
OUT = Path("/data/backups")
RETENTION_DAYS = 14


def main() -> None:
    if not DB.exists():
        print("db missing, skip"); return
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M")
    dst = OUT / f"db-{stamp}.sqlite.gz"
    src = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    tmp = dst.with_suffix("")
    with src:
        dst_raw = sqlite3.connect(str(tmp))
        with dst_raw:
            src.backup(dst_raw)
    dst_raw.close(); src.close()
    with open(tmp, "rb") as fin, gzip.open(dst, "wb", compresslevel=6) as fout:
        fout.write(fin.read())
    tmp.unlink(missing_ok=True)
    print(f"backup ok: {dst} ({dst.stat().st_size // 1024} KB)")

    cutoff = time.time() - RETENTION_DAYS * 86400
    for old in OUT.glob("db-*.sqlite.gz"):
        if old.stat().st_mtime < cutoff:
            old.unlink()
            print("pruned", old.name)


if __name__ == "__main__":
    main()
