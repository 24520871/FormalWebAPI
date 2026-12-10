"""Explicit runtime preparation; dataset execution itself never downloads code."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen

from ..config import ROOT
from ..serialization import parse_json,safe_read


def prepare(lock_path):
    lock=parse_json(safe_read(ROOT,lock_path))
    directory=ROOT/lock["directory"]
    directory.mkdir(parents=True,exist_ok=True)
    for item in lock["packages"]:
        target=directory/item["filename"]
        if target.is_file() and not target.is_symlink() and hashlib.sha256(target.read_bytes()).hexdigest()==item["sha256"]:
            continue
        with urlopen(f"https://pypi.org/pypi/{item['name']}/{item['version']}/json",timeout=30) as response:
            metadata=json.load(response)
        entry=next(e for e in metadata["urls"] if e["filename"]==item["filename"])
        if entry["digests"]["sha256"]!=item["sha256"] or not entry["url"].startswith("https://files.pythonhosted.org/"):
            raise ValueError("package provenance does not match reviewed lock")
        with urlopen(entry["url"],timeout=60) as response:
            raw=response.read(4_194_305)
        if len(raw)>4_194_304 or hashlib.sha256(raw).hexdigest()!=item["sha256"]:
            raise ValueError("downloaded wheel hash/size mismatch")
        fd,name=tempfile.mkstemp(dir=directory,prefix=".wheel-")
        try:
            with os.fdopen(fd,"wb") as stream:
                stream.write(raw)
            os.replace(name,target)
        finally:
            Path(name).unlink(missing_ok=True)
    return {"status":"PREPARED","wheel_count":len(lock["packages"]),"directory":str(directory)}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock",default="sandbox/vampi-wheels.lock.json")
    args=parser.parse_args()
    print(json.dumps(prepare(args.lock),indent=2))
