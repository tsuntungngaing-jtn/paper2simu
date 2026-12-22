"""Build the same byte-verified manifest that is present in a released checkout."""
import hashlib
import json
from pathlib import Path
import tempfile
from zipfile import ZipFile
from release import ROOT, build


def main():
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "offline.zip"
        build(archive)
        with ZipFile(archive) as z:
            raw = z.read("paper2simu/RELEASE_MANIFEST.json")
            for row in json.loads(raw)["files"]:
                data = (ROOT / row["path"]).read_bytes()
                if hashlib.sha256(data).hexdigest() != row["sha256"]:
                    raise ValueError("manifest mismatch: " + row["path"])
        target = ROOT / "RELEASE_MANIFEST.json"
        if target.exists() and target.read_bytes() != raw:
            raise ValueError("different manifest already installed")
        if not target.exists():
            with target.open("xb") as stream:
                stream.write(raw)


if __name__ == "__main__":
    main()
