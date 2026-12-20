import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests


CONFIG = Path(__file__).resolve().parents[1] / "配置"
BASE = Path(os.getenv("EDU_WEIGHTS", CONFIG.parent.parent / "权重")) / "base"
REV = (CONFIG / "mt5-small/revision.txt").read_text().strip()
URL = f"https://huggingface.co/google/mt5-small/resolve/{REV}/pytorch_model.bin"
LFS = json.loads((CONFIG / "权重来源.json").read_bytes())["lfs"]
BLOCK = 8 << 20


def fetch(start):
    end = min(start + BLOCK, LFS["size"]) - 1
    path = BASE / "parts" / f"{start:012d}"
    if path.exists() and path.stat().st_size == end - start + 1:
        return path
    for attempt in range(6):
        try:
            with requests.get(URL, headers={"Range": f"bytes={start}-{end}"}, timeout=60) as r:
                r.raise_for_status()
                if r.headers.get("Content-Range") != f"bytes {start}-{end}/{LFS['size']}" or len(r.content) != end-start+1:
                    raise IOError("分段长度错误")
                path.write_bytes(r.content)
                return path
        except (OSError, requests.RequestException) as exc:
            print(start, type(exc).__name__, flush=True)
            time.sleep(2 + attempt)
    raise IOError(start)


def main():
    (BASE / "parts").mkdir(exist_ok=True, parents=True)
    target = BASE / "pytorch_model.bin"
    if target.exists() and target.stat().st_size == LFS["size"]:
        with target.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == LFS["sha256"]:
                print("权重已通过校验")
                return
    with ThreadPoolExecutor(10) as pool:
        jobs = [pool.submit(fetch, i) for i in range(0, LFS["size"], BLOCK)]
        parts = []
        for j, future in enumerate(as_completed(jobs), 1):
            parts.append(future.result())
            print(j, "/", len(jobs), flush=True)
    h = hashlib.sha256()
    with target.with_suffix(".tmp").open("wb") as f:
        for part in sorted(parts):
            data = part.read_bytes()
            h.update(data)
            f.write(data)
    if h.hexdigest() != LFS["sha256"]:
        raise IOError("与官方权重指纹不一致")
    target.with_suffix(".tmp").replace(target)
    print(target, h.hexdigest())


if __name__ == "__main__":
    main()
