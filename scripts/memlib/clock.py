"""Wall clock with an override so tests and audits can pin the date."""
from __future__ import annotations

import os
from datetime import date, datetime


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def today() -> date:
    override = os.environ.get("MEMCTL_TODAY")
    return date.fromisoformat(override) if override else now().date()


def now_iso() -> str:
    return now().isoformat()
