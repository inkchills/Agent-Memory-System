"""Secret scanning and the read-only allowlist for fact verification commands."""
from __future__ import annotations

import math
import re
import shlex
import shutil
import socket
import subprocess
from collections import Counter

from . import cards as C

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\b\s*[:=]\s*['\"]?[^\s'\"`]{4,}"),
)
TOKEN_RE = re.compile(r"[A-Za-z0-9+=_\-]{32,}")
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
FORBIDDEN = set("|&;<>`$\r\n")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
VERSION_ARGS = ("--version", "version")
DENIED_TOOLS = {"format", "shutdown", "del", "erase", "rm", "rmdir", "rd", "diskpart", "reg", "sc", "taskkill", "cipher", "bcdedit"}
TIMEOUT_SECONDS = 5.0


class VerifyRejected(Exception):
    """The command is not on the read-only allowlist."""


class VerifyFailed(Exception):
    """The command is allowed but did not produce a usable output."""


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
    return hits


def parse_verify(cmd: str) -> list[str]:
    if any(ch in FORBIDDEN for ch in cmd):
        raise VerifyRejected("verify command may not contain shell operators")
    argv = [part.strip("\"'") for part in shlex.split(cmd, posix=False)]
    if len(argv) == 2 and argv[1] in VERSION_ARGS and NAME_RE.match(argv[0]) and argv[0].lower() not in DENIED_TOOLS:
        return argv
    if len(argv) == 2 and argv[0] in ("where", "which") and NAME_RE.match(argv[1]):
        return argv
    if len(argv) == 4 and argv[:3] == ["git", "config", "--get"] and NAME_RE.match(argv[3]):
        return argv
    if len(argv) == 2 and argv[0] == "Test-Path":
        return argv
    if len(argv) == 2 and argv[0] == "port" and argv[1].isdigit() and 0 < int(argv[1]) < 65536:
        return argv
    raise VerifyRejected(f"verify command is not on the allowlist: {cmd}")


def run_verify(cmd: str, timeout: float = TIMEOUT_SECONDS) -> str:
    argv = parse_verify(cmd)
    if argv[0] == "Test-Path":
        return "True" if C.expand_path(argv[1]).exists() else "False"
    if argv[0] == "port":
        with socket.socket() as sock:
            sock.settimeout(1.0)
            return "open" if sock.connect_ex(("127.0.0.1", int(argv[1]))) == 0 else "closed"
    executable = shutil.which(argv[0])
    if not executable:
        raise VerifyFailed(f"command not found: {argv[0]}")
    full = [executable, *argv[1:]]
    if executable.lower().endswith((".cmd", ".bat")):
        full = ["cmd", "/c", *full]
    try:
        completed = subprocess.run(full, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise VerifyFailed(f"timed out after {timeout}s") from exc
    output = completed.stdout.strip() or completed.stderr.strip()
    if not output:
        raise VerifyFailed(f"no output (exit {completed.returncode})")
    return output.splitlines()[0].strip()
