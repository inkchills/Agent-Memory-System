import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


@pytest.fixture
def env(tmp_path, monkeypatch):
    from memlib import store

    personal = tmp_path / "home" / ".cursor" / "memory"
    project = tmp_path / "proj"
    monkeypatch.setenv("MEMORY_HOME", str(personal))
    monkeypatch.setenv("MEMCTL_TODAY", "2026-12-04")
    store.init_layer(personal, git=False)
    store.init_layer(project / ".cursor" / "memory", git=False)
    monkeypatch.chdir(project)
    return SimpleNamespace(tmp=tmp_path, personal=personal, project=project)
