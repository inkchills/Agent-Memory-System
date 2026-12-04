"""Secret scanning and the read-only allowlist for fact verification commands."""
from __future__ import annotations

import math
import os
import re
import shlex
import socket
import subprocess
from collections import Counter
from pathlib import Path

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(?<![A-Za-z])(password|passwd|pwd|secret|token|api[_-]?key|key)(?![A-Za-z])\s*[:=]\s*['\"]?[^\s'\"`]{4,}"),
)
TOKEN_RE = re.compile(r"[A-Za-z0-9+=_\-]{32,}")
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
FORBIDDEN = set("|&;<>`$\r\n")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
VERSION_ARGS = ("--version", "-v", "version")
DENIED_TOOLS = {"format", "shutdown", "del", "erase", "rm", "rmdir", "rd", "diskpart", "reg", "sc", "taskkill", "cipher", "bcdedit"}
TIMEOUT_SECONDS = 5.0
WINDOWS = os.name == "nt"
WINDOWS_EXTS = (".exe", ".cmd", ".bat")
SYSTEM32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
TEST_PATH_WINDOWS_RE = re.compile(r"^(~[\\/]|[A-Za-z]:[\\/])")
TEST_PATH_POSIX_RE = re.compile(r"^(~/|/)")
TEST_PATH_FORBIDDEN = set("?*%")


class VerifyRejected(Exception):
    """The command is not on the read-only allowlist."""


class VerifyFailed(Exception):
    """The command is allowed but did not produce a usable output."""


class VerifyUnavailable(VerifyFailed):
    """The command's executable cannot be found, so it will not succeed on retry."""


def _entropy(text: str) -> float:
    counts = Counter(text)
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def _looks_random(token: str) -> bool:
    classes = sum((any(c.islower() for c in token), any(c.isupper() for c in token), any(c.isdigit() for c in token)))
    return classes == 3 and _entropy(token) > 3.5


def _mask(text: str) -> str:
    return text[:4] + "…"


def scan_secrets(text: str) -> list[str]:
    hits = [_mask(m.group(0)) for pattern in SECRET_PATTERNS for m in pattern.finditer(text)]
    cleaned = UUID_RE.sub(" ", text)
    for match in TOKEN_RE.finditer(cleaned):
        start, end = match.span()
        before = cleaned[start - 1] if start else ""
        after = cleaned[end] if end < len(cleaned) else ""
        if before in ("\\", "/") or after in ("\\", "/"):
            continue
        if _looks_random(match.group(0)):
            hits.append(_mask(match.group(0)))
    return list(dict.fromkeys(hits))


def _safe_test_path(arg: str) -> bool:
    if any(ch in TEST_PATH_FORBIDDEN for ch in arg):
        return False
    return bool((TEST_PATH_WINDOWS_RE if WINDOWS else TEST_PATH_POSIX_RE).match(arg))


def parse_verify(cmd: str) -> list[str]:
    if any(ch in FORBIDDEN for ch in cmd):
        raise VerifyRejected("verify command may not contain shell operators")
    try:
        argv = [part.strip("\"'") for part in shlex.split(cmd, posix=False)]
    except ValueError as exc:
        raise VerifyRejected(f"verify command could not be parsed: {cmd}") from exc
    if len(argv) == 2 and argv[1] in VERSION_ARGS and NAME_RE.match(argv[0]) and Path(argv[0]).stem.lower() not in DENIED_TOOLS:
        return argv
    if len(argv) == 2 and argv[0] in ("where", "which") and NAME_RE.match(argv[1]):
        return argv
    if len(argv) == 4 and argv[:3] == ["git", "config", "--get"] and NAME_RE.match(argv[3]):
        return argv
    if len(argv) == 2 and argv[0] == "Test-Path" and _safe_test_path(argv[1]):
        return argv
    if len(argv) == 2 and argv[0] == "port" and argv[1].isascii() and argv[1].isdecimal() and 0 < int(argv[1]) < 65536:
        return argv
    raise VerifyRejected(f"verify command is not on the allowlist: {cmd}")


def _resolve_executable(name: str) -> str | None:
    """Search absolute PATH entries only; the current directory is never consulted."""
    if WINDOWS:
        names = [name] if Path(name).suffix.lower() in WINDOWS_EXTS else [name + ext for ext in WINDOWS_EXTS]
    else:
        names = [name]
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip('"')
        if not entry or not os.path.isabs(entry):
            continue
        for candidate_name in names:
            candidate = Path(entry) / candidate_name
            if candidate.is_file() and (WINDOWS or os.access(candidate, os.X_OK)):
                return str(candidate)
    return None


def _under_windows_dir(executable: str) -> bool:
    target = Path(str(Path(executable).resolve()).lower())
    for value in {os.environ.get("SystemRoot"), os.environ.get("WINDIR")}:
        if value and target.is_relative_to(Path(str(Path(value).resolve()).lower())):
            return True
    return False


def _kill_tree(proc: subprocess.Popen) -> None:
    if WINDOWS:
        subprocess.run([str(SYSTEM32 / "taskkill.exe"), "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def run_verify(cmd: str, timeout: float = TIMEOUT_SECONDS) -> str:
    argv = parse_verify(cmd)
    if argv[0] == "Test-Path":
        return "True" if Path(os.path.expanduser(argv[1])).exists() else "False"
    if argv[0] == "port":
        with socket.socket() as sock:
            sock.settimeout(1.0)
            return "open" if sock.connect_ex(("127.0.0.1", int(argv[1]))) == 0 else "closed"
    executable = _resolve_executable(argv[0])
    if not executable:
        raise VerifyUnavailable(f"command not found: {argv[0]}")
    if Path(executable).name.lower() != "where.exe" and _under_windows_dir(executable):
        raise VerifyRejected(f"verify may not run programs from the Windows directory: {executable}")
    full = [executable, *argv[1:]]
    if executable.lower().endswith((".cmd", ".bat")):
        full = [str(SYSTEM32 / "cmd.exe"), "/c", *full]
    returncode, output = _run_once(full, argv[0], timeout)
    if not output and returncode == 0:
        # Process spawns on Windows occasionally exit 0 with no captured output.
        returncode, output = _run_once(full, argv[0], timeout)
    if not output:
        raise VerifyFailed(f"no output (exit {returncode})")
    return output.splitlines()[0].strip()


def _run_once(full: list[str], name: str, timeout: float) -> tuple[int, str]:
    try:
        proc = subprocess.Popen(
            full,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(Path.home()),
        )
    except OSError as exc:
        raise VerifyFailed(f"could not start {name}: {exc}") from exc
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_tree(proc)
        try:
            proc.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        raise VerifyFailed(f"timed out after {timeout}s") from exc
    return proc.returncode, stdout.strip() or stderr.strip()
