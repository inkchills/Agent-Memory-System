import os
import time

import pytest

from memlib import safety


@pytest.mark.parametrize(
    "text",
    [
        "key sk-abcdefghijklmnopqrstuvwx",
        "AKIAABCDEFGHIJKLMNOP",
        "password = hunter22",
        "token: abcd1234",
        "-----BEGIN RSA PRIVATE KEY-----",
        "x Zx8Kq2LmN4pR7sT1vW3yB6dF9hJ0kQ5u y",
        "DB_PASSWORD=hunter22",
        "GITHUB_TOKEN=abcd1234efgh",
        "OPENAI_API_KEY=abcd1234efgh",
        "client_secret: s3cr3tv4lue",
        "aws_secret_access_key = wJalrXUtn",
    ],
)
def test_scan_flags_secret_shapes(text):
    assert safety.scan_secrets(text)


@pytest.mark.parametrize(
    "text",
    [
        "transcript:aca7ef67-5738-4f32-9233-694c1b86da5b#L1",
        r"E:\debug\ThinkSystemSR6507X06CTO1WW_J3010B65_20260921142035_LTDE2_0_0",
        "kind: secret\norigin: user-directed",
        "从上面的路径读取 OPENAI_API_KEY",
        "subject: secret.openai-api-key",
    ],
)
def test_scan_ignores_safe_text(text):
    assert safety.scan_secrets(text) == []


def test_scan_deduplicates_hits():
    hits = safety.scan_secrets("token: abcd1234 and again token: abcd1234")
    assert len(hits) == len(set(hits))


@pytest.mark.parametrize(
    "cmd",
    ["node --version", "node -v", "go version", "where python", "which git", "git config --get user.name", r"Test-Path C:\Windows", "port 8080"],
)
def test_allowlist_accepts(cmd):
    assert safety.parse_verify(cmd)


@pytest.mark.parametrize(
    "cmd",
    [
        "node --version | sh",
        "rm -rf /",
        "python -c print(1)",
        "git config user.name x",
        "format --version",
        r"C:\tools\x.exe --version",
        "node --version; calc",
        "port 99999",
        "Test-Path $(calc)",
        r"Test-Path \\host\share\x",
        "Test-Path //host/share/x",
        r"Test-Path C:\%USERNAME%\x",
        'Test-Path "C:\\x',
        "port ²",
        "format.com --version",
    ],
)
def test_allowlist_rejects(cmd):
    with pytest.raises(safety.VerifyRejected):
        safety.parse_verify(cmd)


def test_run_verify_python_version():
    assert safety.run_verify("python --version").startswith("Python 3")


def test_run_verify_test_path(tmp_path):
    present = tmp_path / "a.txt"
    present.write_text("x", encoding="utf-8")
    assert safety.run_verify(f"Test-Path {present}") == "True"
    assert safety.run_verify(f"Test-Path {tmp_path / 'missing'}") == "False"


def test_run_verify_missing_tool():
    with pytest.raises(safety.VerifyFailed):
        safety.run_verify("definitely-not-a-tool-xyz --version")


def test_run_verify_missing_tool_is_unavailable():
    with pytest.raises(safety.VerifyUnavailable, match="command not found"):
        safety.run_verify("definitely-not-a-tool-xyz --version")


def _fake_popen(monkeypatch, results):
    spawns = []

    class FakePopen:
        def __init__(self, args, **kwargs):
            spawns.append(args)
            self.pid = 0
            self.returncode, self._stdout = results[len(spawns) - 1]

        def communicate(self, timeout=None):
            return self._stdout, ""

    monkeypatch.setattr(safety.subprocess, "Popen", FakePopen)
    return spawns


def test_run_verify_retries_once_on_silent_success(monkeypatch):
    spawns = _fake_popen(monkeypatch, [(0, ""), (0, "Python 3.11.9\n")])
    assert safety.run_verify("python --version") == "Python 3.11.9"
    assert len(spawns) == 2
    assert spawns[0] == spawns[1]


def test_run_verify_fails_after_two_silent_successes(monkeypatch):
    spawns = _fake_popen(monkeypatch, [(0, ""), (0, "")])
    with pytest.raises(safety.VerifyFailed, match="no output"):
        safety.run_verify("python --version")
    assert len(spawns) == 2


def test_run_verify_no_retry_on_nonzero_exit(monkeypatch):
    spawns = _fake_popen(monkeypatch, [(1, ""), (0, "Python 3.11.9")])
    with pytest.raises(safety.VerifyFailed, match="exit 1"):
        safety.run_verify("python --version")
    assert len(spawns) == 1


def _fake_windows_dir(tmp_path, monkeypatch):
    windows = tmp_path / "FakeWin"
    (windows / "System32").mkdir(parents=True)
    monkeypatch.setenv("SystemRoot", str(windows).upper())
    monkeypatch.setenv("WINDIR", str(windows).upper())
    monkeypatch.setattr(safety, "_resolve_executable", lambda name: str(windows / "System32" / f"{name}.exe"))
    return windows


def test_run_verify_rejects_tools_under_windows_dir(tmp_path, monkeypatch):
    _fake_windows_dir(tmp_path, monkeypatch)
    spawns = _fake_popen(monkeypatch, [(0, "x 1.0")])
    with pytest.raises(safety.VerifyRejected, match="Windows directory"):
        safety.run_verify("zzsystool --version")
    assert spawns == []


def test_run_verify_allows_where_under_windows_dir(tmp_path, monkeypatch):
    windows = _fake_windows_dir(tmp_path, monkeypatch)
    spawns = _fake_popen(monkeypatch, [(0, "C:\\Python\\python.exe\n")])
    assert safety.run_verify("where python") == "C:\\Python\\python.exe"
    assert spawns == [[str(windows / "System32" / "where.exe"), "python"]]


def test_run_verify_test_path_expands_home_only():
    assert safety.run_verify("Test-Path ~/") == "True"


@pytest.mark.skipif(os.name != "nt", reason="Windows path forms")
@pytest.mark.parametrize(
    "arg",
    [r"\??\UNC\host\share\x", r"\\?\C:\x", r"\\.\pipe\x", r"\foo", r"relative\path", r"C:\a*b"],
)
def test_test_path_rejects_non_allowlisted_forms(arg):
    with pytest.raises(safety.VerifyRejected):
        safety.parse_verify(f"Test-Path {arg}")


@pytest.mark.skipif(os.name != "nt", reason="Windows path forms")
@pytest.mark.parametrize("arg", [r"C:\Windows", r"~\x", "C:/Windows"])
def test_test_path_accepts_allowlisted_forms(arg):
    assert safety.parse_verify(f"Test-Path {arg}") == ["Test-Path", arg]


def test_run_verify_ignores_cwd(tmp_path, monkeypatch):
    (tmp_path / "zzfaketool.bat").write_text("@echo HIJACKED\r\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(safety.VerifyFailed):
        safety.run_verify("zzfaketool --version")


@pytest.mark.skipif(os.name != "nt", reason="batch files are Windows-only")
def test_run_verify_batch_on_path(tmp_path, monkeypatch):
    (tmp_path / "zzechotool3a.bat").write_text("@echo zzechotool 1.2.3\r\n", encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    assert safety.run_verify("zzechotool3a --version") == "zzechotool 1.2.3"


@pytest.mark.skipif(os.name != "nt", reason="batch files are Windows-only")
def test_run_verify_timeout_kills_tree(tmp_path, monkeypatch):
    script = "@ping -n 6 127.0.0.1 >nul\r\n@echo late\r\n"
    (tmp_path / "zzslowtool3a.bat").write_text(script, encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    started = time.monotonic()
    with pytest.raises(safety.VerifyFailed, match="timed out"):
        safety.run_verify("zzslowtool3a --version", timeout=1.0)
    assert time.monotonic() - started < 4.0
