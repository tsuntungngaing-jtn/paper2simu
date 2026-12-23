"""Offline, non-executing COMSOL history evidence. No solver or scoring authority."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from typing import Iterable
from xml.parsers import expat
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib


MAX_ARCHIVE = 128 << 20
MAX_XML = 16 << 20
MAX_ACTIONS = 50_000
MAX_EVENTS = 512
HEADER = re.compile(r'^t\(s\("([^"]{1,512})"\)\)\s+m\(s\("(\w{1,64})"\)\)(?:\s+(.*))?$', re.S)


def _read(path):
    if path.suffix.lower() != ".mph" or path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular MPH file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_ARCHIVE + 1)
    if len(raw) > MAX_ARCHIVE:
        raise ValueError("MPH size limit")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            matches = [i for i in archive.infolist() if i.orig_filename == "dmodel.xml"]
            if len(matches) != 1:
                raise ValueError("expected one root dmodel.xml")
            entry = matches[0]
            if (entry.file_size > MAX_XML or entry.flag_bits & 1
                    or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
                raise ValueError("unsupported dmodel.xml member")
            with archive.open(entry) as source:
                data = source.read(MAX_XML + 1)
            if len(data) != entry.file_size:
                raise ValueError("dmodel.xml size mismatch")
    except (BadZipFile, RuntimeError, EOFError, zlib.error) as exc:
        raise ValueError("invalid MPH archive") from exc
    return sha256(raw).hexdigest(), data


def _actions(data):
    parser = expat.ParserCreate()
    actions, parts = [], []
    line = depth = nodes = 0

    def reject(*args):
        raise ValueError("DTD and entities are forbidden")

    def start(name, attrs):
        nonlocal depth, nodes, line
        depth += 1
        nodes += 1
        if depth > 128 or nodes > 250_000 or line:
            raise ValueError("unsupported XML structure")
        if name == "actions":
            line = parser.CurrentLineNumber

    def content(text):
        if line:
            parts.append(text)

    def end(name):
        nonlocal depth, line
        depth -= 1
        if name == "actions":
            action = "".join(parts).strip()
            if len(actions) >= MAX_ACTIONS or len(action) > 65536:
                raise ValueError("action size limit")
            actions.append((line, action))
            parts.clear()
            line = 0

    parser.StartDoctypeDeclHandler = parser.ExternalEntityRefHandler = reject
    parser.StartElementHandler, parser.CharacterDataHandler, parser.EndElementHandler = start, content, end
    try:
        parser.Parse(data, True)
    except (expat.ExpatError, LookupError) as exc:
        raise ValueError("invalid history XML") from exc
    return actions


def _event(path, method):
    if method in ("setResult", "appendResult", "getReal", "computeResult"):
        return "evaluation"
    if method in ("run", "runAll", "runFromTo", "compute"):
        if path.startswith(("/batch/", "/study/", "/sol/")):
            return "compute"
        if "/export/" in path:
            return "export"
    return None


def inspect_history(paths: Iterable[Path | str]) -> dict:
    """Store prefix-addressed event snapshots and exact ordered actions, never results."""
    sources, snapshots, warnings = [], {}, []
    total = references = 0
    for index, path in enumerate(paths):
        if index >= 8:
            raise ValueError("at most eight MPH sources")
        digest, xml = _read(Path(path))
        total += len(xml)
        if total > 32 << 20:
            raise ValueError("aggregate XML limit")
        timeline = []
        source = dict(sha256=digest, xml_sha256=sha256(xml).hexdigest(), actions=timeline)
        sources.append(source)
        prefix = sha256()
        unknown = events = 0
        for line, text in _actions(xml):
            encoded = text.encode()
            prefix.update(len(encoded).to_bytes(4, "big") + encoded)
            match = HEADER.fullmatch(text)
            if not match:
                unknown += 1
                timeline.append(dict(line=line, opaque=text))
                continue
            target, method, args = match.groups()
            timeline.append(dict(line=line, target=target, method=method, args=args or ""))
            event = _event(target, method)
            if event:
                events += 1
                references += 1
                if references > MAX_EVENTS:
                    raise ValueError("event limit")
                key = prefix.hexdigest()
                snapshot = snapshots.setdefault(key, dict(kind=event, through=len(timeline), origins=[]))
                snapshot["origins"].append(dict(source=index, line=line))
        if unknown:
            warnings.append(dict(source=index, opaque_actions=unknown))
        if not events:
            warnings.append(dict(source=index, missing="recognized compute/evaluation/export actions"))
    if not sources:
        raise ValueError("at least one MPH source required")
    return dict(scope="DIAGNOSTIC_ONLY", sources=sources, snapshots=snapshots, warnings=warnings)
