"""Prepare a fresh backend without packaging the developer's active backend."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SKIP = {"__pycache__", "tests", ".pytest_cache", ".git", "logs", ".lingjing", "output", ".mypy_cache"}
FILES = ("start_server.py", "alembic.ini", "requirements.txt", "requirements-desktop-constraints.txt")


def exclude(directory, names):
    omitted = []
    for name in names:
        path = Path(directory) / name
        if (
            name.lower() in SKIP
            or name.startswith(".")
            or path.is_symlink()
            or getattr(path, "is_junction", lambda: False)()
            or path.suffix.lower() in {".log", ".pyc", ".sqlite", ".sqlite3", ".db", ".key", ".pem", ".pfx", ".bak"}
        ):
            omitted.append(name)
    return omitted


def prepare(root, dest):
    manifest = json.loads((root / "desktop_runtime/runtime.json").read_text(encoding="utf-8"))
    for field, name in zip(("requirements_sha256", "constraints_sha256"), FILES[2:]):
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != manifest.get(field):
            raise ValueError(f"Desktop dependency manifest mismatch: {name}")
    backend = dest / "backend"
    for folder in ("app", "plugins", "config", "alembic"):
        source = root / folder
        if source.resolve() != source:
            raise ValueError("Unexpected backend directory link")
        shutil.copytree(source, backend / folder, ignore=exclude)
    for name in FILES:
        shutil.copy2(root / name, backend / name)
    shutil.copy2(root.parents[1] / "VERSION", backend / "VERSION")
    return backend


PROBE = """
import sys, tempfile
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from app.cam_validation.solid_comparison import Comparison,compare_programs
import cadquery as cq
with tempfile.TemporaryDirectory() as folder:
    file=Path(folder)/'probe.step'
    cq.exporters.export(cq.Workplane('XY').box(20,20,10).faces('>Z').workplane().hole(8),str(file))
    cfg=Comparison(start=(0,0,15),programs=[dict(name='probe',diameter=8,text='S1000 M3\\nG0 X10 Y10 Z15\\nG1 Z0 F100\\nG0 Z15\\nM30')],physics=dict(material='45steel',teeth=2,available_kw=10))
    result=compare_programs(file.read_bytes(),cfg)['results'][0]
    if not result.get('pareto') or not result['physics']['max_kw']>0:
        raise RuntimeError('STEP physics probe failed')
print('STEP physics probe passed')
"""


def stage(root):
    root = root.resolve()
    target = root / "desktop_staging"
    if target.resolve() != target:
        raise ValueError("Unexpected staging link")
    if target.exists() and not (target / ".generated").is_file():
        raise ValueError("Unmanaged staging directory")
    exe = root / "desktop_runtime/runtime" / ("python.exe" if sys.platform == "win32" else "bin/python3")
    with tempfile.TemporaryDirectory(dir=root, prefix="stage-") as work:
        scratch = Path(work)
        fresh = scratch / "fresh"
        backend = prepare(root, fresh)
        subprocess.run([str(exe), "-I", "-B", "-c", PROBE, str(backend)], cwd=scratch, check=True, timeout=180)
        (fresh / ".generated").write_text("Desktop staging only", encoding="utf-8")
        old = scratch / "previous"
        if target.exists():
            target.rename(old)
        try:
            fresh.rename(target)
        except OSError:
            if old.exists():
                old.rename(target)
            raise


if __name__ == "__main__":
    stage(ROOT)
