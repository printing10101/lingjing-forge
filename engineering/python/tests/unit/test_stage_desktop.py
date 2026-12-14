import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/stage_desktop.py"
spec = importlib.util.spec_from_file_location("stage_desktop", SCRIPT)
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


@pytest.fixture
def project(tmp_path):
    tmp_path = tmp_path / "engineering" / "python"
    tmp_path.mkdir(parents=True)
    (tmp_path.parents[1] / "VERSION").write_text("0.1.0")
    for folder in ("app", "plugins", "config", "alembic", "desktop_runtime/backend"):
        (tmp_path / folder).mkdir(parents=True)
    for name in bundle.FILES:
        (tmp_path / name).write_bytes(b"test")
    digest = hashlib.sha256(b"test").hexdigest()
    (tmp_path / "desktop_runtime/runtime.json").write_text(
        json.dumps(dict(requirements_sha256=digest, constraints_sha256=digest))
    )
    for name in ("app/new.py", "app/.env", "app/journal.db", "app/session.log", "desktop_runtime/backend/old.py"):
        (tmp_path / name).write_text("test")
    return tmp_path


def test_fresh_bundle_and_failure_preserves_previous(project, monkeypatch):
    calls = []
    monkeypatch.setattr(bundle.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    bundle.stage(project)
    target = project / "desktop_staging/backend"
    assert (target / "VERSION").read_text() == "0.1.0"
    assert (target / "app/new.py").read_text() == "test"
    assert not (target / "old.py").exists()
    assert len(list((target / "app").iterdir())) == 1
    assert "-I" in calls[0]
    (project / "app/new.py").write_text("changed")
    bundle.stage(project)
    assert (target / "app/new.py").read_text() == "changed"

    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "probe")

    monkeypatch.setattr(bundle.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        bundle.stage(project)
    assert (target / "app/new.py").read_text() == "changed"
    assert (project / "desktop_runtime/backend/old.py").exists()


def test_stale_manifest_and_unmanaged_folder(project):
    (project / "requirements.txt").write_text("changed")
    with pytest.raises(ValueError, match="mismatch"):
        bundle.stage(project)
    (project / "desktop_staging").mkdir()
    with pytest.raises(ValueError, match="Unmanaged"):
        bundle.stage(project)


def test_tauri_excludes_live_state():
    cfg = json.loads((SCRIPT.parents[2] / "src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
    resources = cfg["bundle"]["resources"]
    assert resources["../python/desktop_staging/backend"] == "desktop_runtime/backend"
    assert "../python/desktop_runtime" not in resources
    assert "runtime:stage" in cfg["build"]["beforeBuildCommand"]
