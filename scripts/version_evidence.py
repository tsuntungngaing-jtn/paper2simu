"""Read a saved connection receipt offline. Never launch, authorize or gate."""
import json
import re
from pathlib import Path


def compare(receipt):
    if receipt.get("connection") != "READBACK_AND_EXIT":
        return "UNKNOWN"
    expected = receipt.get("version")
    actual = receipt.get("observed_version") or ""
    if not expected or not actual:
        return "UNKNOWN"
    missing = False
    if receipt.get("api"):
        if not receipt.get("observed_api"):
            missing = True
        elif receipt["api"] != receipt["observed_api"]:
            return "MISMATCH"
    version = re.search(r"(?<![0-9.])([0-9]+(?:[.][0-9]+)+)(?![0-9.])", actual)
    if version:
        if version[1] != expected and not (expected == "24.2" and version[1] == "24.2.0"):
            return "MISMATCH"
    elif not (expected == "24.2" and "2024 R2" in actual):
        missing = True
    if "build" in receipt:
        build = re.search(r"(?i)build(?: id)?[ :]+([0-9]+)", actual)
        if not build:
            missing = True
        elif build[1] != str(receipt["build"]):
            return "MISMATCH"
    return "UNKNOWN" if missing else "MATCH"


if __name__ == "__main__":
    import sys
    print(compare(json.loads(Path(sys.argv[1]).read_bytes())))
