#!/usr/bin/env python3
"""Vendor satellite UI manifests into satellites/manifests/ (docs/SATELLITES.md §8).

A satellite repository owns its manifest(s) in ``manifest/<id>.v<n>.json`` and
the generic ``manifest/schema.json``. This tool copies them into the car repo
after validating each one against the schema (jsonschema) and against the car
(every referenced command exists in api/commands.py, references between
sections hold; satellite_manifests.validate_manifest).

    tools/sync_satellite_manifests.py --from ../prius-airmate-satellite
    tools/sync_satellite_manifests.py --from ../prius-airmate-satellite@e4d136d
    tools/sync_satellite_manifests.py --from https://github.com/PiotrTopa/prius-airmate-satellite.git@main
    tools/sync_satellite_manifests.py --from ../prius-airmate-satellite --check   # exit 1 if out of date

``<path>`` reads the working tree; ``<path>@<ref>`` and ``<git URL>[@<ref>]``
read a commit (a URL is cloned shallowly to a temporary directory). Existing
manifests of other satellites are left alone; older versions of the same
manifest are kept (satellites on older firmware still announce them).
``satellites/manifests/SOURCES.json`` records where each file came from.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from cyberpunk_computer.satellite_manifests import FILE_RE, validate_manifest  # noqa: E402

DEST = REPO / "satellites" / "manifests"
SCHEMA = "schema.json"
SOURCES = "SOURCES.json"


def _git(args: List[str], cwd: Optional[Path] = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def _split_ref(spec: str) -> Tuple[str, Optional[str]]:
    # "<path or url>@<ref>"; an scp-style "git@host:..." keeps its user part.
    m = re.match(r"^(.*[^@/:])@([A-Za-z0-9._/-]+)$", spec)
    if m and not m.group(2).count(":"):
        return m.group(1), m.group(2)
    return spec, None


def read_source(spec: str, tmp: Path) -> Tuple[Dict[str, bytes], str]:
    """Files under ``manifest/`` of the source, and a provenance string."""
    base, ref = _split_ref(spec)
    local = Path(base).expanduser()
    if local.is_dir() and ref is None:
        mdir = local / "manifest"
        if not mdir.is_dir():
            raise SystemExit(f"{mdir}: no manifest/ directory")
        files = {f.name: f.read_bytes() for f in sorted(mdir.iterdir()) if f.is_file()}
        try:
            head = _git(["rev-parse", "--short", "HEAD"], cwd=local).strip()
            dirty = _git(["status", "--porcelain", "--", "manifest"], cwd=local).strip()
            prov = f"{local.resolve().name}@{head}{' (dirty)' if dirty else ''}"
        except (subprocess.CalledProcessError, FileNotFoundError):
            prov = str(local.resolve())
        return files, prov
    if local.is_dir():
        repo = local
    else:
        repo = tmp / "src"
        clone = ["clone", "--quiet", "--depth", "1"]
        if ref:
            clone += ["--branch", ref]
        try:
            _git(clone + [base, str(repo)])
        except subprocess.CalledProcessError:
            # ref may be a commit (not clonable by --branch): full clone + checkout
            _git(["clone", "--quiet", base, str(repo)])
        ref = ref or "HEAD"
    commit = _git(["rev-parse", "--short", f"{ref}^{{commit}}"], cwd=repo).strip()
    try:
        names = _git(["ls-tree", "--name-only", f"{commit}:manifest"], cwd=repo).split()
    except subprocess.CalledProcessError:
        raise SystemExit(f"{spec}: no manifest/ directory at {commit}")
    files = {}
    for name in names:
        files[name] = subprocess.run(["git", "show", f"{commit}:manifest/{name}"], cwd=repo,
                                     check=True, capture_output=True).stdout
    label = local.resolve().name if local.is_dir() else base
    return files, f"{label}@{commit}"


def validate(files: Dict[str, bytes]) -> Tuple[Dict[str, dict], List[str]]:
    """Parsed manifests by file name, and every problem found."""
    problems: List[str] = []
    if SCHEMA not in files:
        return {}, ["manifest/schema.json missing in the source"]
    schema = json.loads(files[SCHEMA])
    try:
        import jsonschema
    except ImportError:
        jsonschema = None
        problems.append("python package 'jsonschema' missing: cannot check the schema "
                        "(pip install jsonschema)")
    if jsonschema is not None:
        jsonschema.Draft202012Validator.check_schema(schema)
        validator = jsonschema.Draft202012Validator(schema)
    from cyberpunk_computer.api.commands import COMMANDS

    out: Dict[str, dict] = {}
    for name, raw in files.items():
        m = FILE_RE.match(name)
        if not m:
            continue
        try:
            data = json.loads(raw)
        except ValueError as exc:
            problems.append(f"{name}: not JSON: {exc}")
            continue
        if jsonschema is not None:
            for err in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
                path = "/".join(str(p) for p in err.path) or "(top)"
                problems.append(f"{name}: schema: {path}: {err.message}")
        for err in validate_manifest(data, COMMANDS):
            problems.append(f"{name}: {err}")
        if isinstance(data, dict) and (data.get("id") != m.group(1)
                                       or data.get("version") != int(m.group(2))):
            problems.append(f"{name}: file name does not match id/version")
        out[name] = data
    if not out:
        problems.append("no <id>.v<n>.json manifests in the source")
    return out, problems


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="src", required=True,
                    help="satellite repo path, path@ref or git URL[@ref]")
    ap.add_argument("--dest", default=str(DEST), help="vendor directory (default %(default)s)")
    ap.add_argument("--check", action="store_true",
                    help="only compare; exit 1 when the vendored copy differs")
    args = ap.parse_args(argv)
    dest = Path(args.dest)

    with tempfile.TemporaryDirectory(prefix="satmanifest-") as tmp:
        files, prov = read_source(args.src, Path(tmp))
    manifests, problems = validate(files)
    if problems:
        for p in problems:
            print("ERROR", p, file=sys.stderr)
        return 2

    wanted = {name: files[name] for name in manifests}
    wanted[SCHEMA] = files[SCHEMA]
    changed = [n for n, raw in wanted.items()
               if not (dest / n).is_file() or (dest / n).read_bytes() != raw]
    if args.check:
        for n in changed:
            print(f"out of date: {n}")
        print("up to date" if not changed else f"{len(changed)} file(s) differ from {prov}")
        return 1 if changed else 0

    dest.mkdir(parents=True, exist_ok=True)
    sources_path = dest / SOURCES
    try:
        sources = json.loads(sources_path.read_text())
    except (OSError, ValueError):
        sources = {}
    for name, raw in wanted.items():
        (dest / name).write_bytes(raw)
        sources[name] = {"source": prov, "sha256": hashlib.sha256(raw).hexdigest()}
        print(("updated " if name in changed else "same    ") + name)
    sources_path.write_text(json.dumps(dict(sorted(sources.items())), indent=2) + "\n")
    print(f"vendored from {prov} into {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
