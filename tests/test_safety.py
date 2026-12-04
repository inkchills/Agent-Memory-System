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


@pytest.mark.parametrize(
    "cmd",
    ["node --version", "go version", "where python", "which git", "git config --get user.name", r"Test-Path C:\Windows", "port 8080"],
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
