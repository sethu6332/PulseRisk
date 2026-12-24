"""Verify Binance spot archives and assemble the partial December month."""

import hashlib
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

root = Path(sys.argv[1])
root.mkdir(exist_ok=True, parents=True)


def get(date):
    period = "monthly" if len(date) == 7 else "daily"
    url = f"https://data.binance.vision/data/spot/{period}/klines/BTCUSDT/1m/BTCUSDT-1m-{date}.zip"
    path = root / f"pr{date[5:]}.zip"

    def fetch(u):
        return subprocess.check_output(["curl", "--retry", "2", "-fsSL", u])

    expected = fetch(url + ".CHECKSUM").split()[0].decode()
    data = path.read_bytes() if path.exists() else fetch(url)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(date)
    path.write_bytes(data)
    print(date, expected, flush=True)
    return path


dates = [f"2026-12-{i:02}" for i in range(1, 22)]
with ThreadPoolExecutor(5) as pool:
    paths = list(pool.map(get, dates))
    if "--all" in sys.argv:
        list(pool.map(get, [f"2026-{i:02}" for i in range(7, 12)]))
with (root / "dec.csv").open("wb") as out:
    for path in paths:
        with zipfile.ZipFile(path) as z:
            out.write(z.read(z.namelist()[0]).rstrip() + b"\n")
