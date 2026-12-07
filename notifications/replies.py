from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional


@dataclass(frozen=True)
class ReplyCommand:
    kind: str
    value: Optional[datetime] = None


def first_authored_line(body: str) -> str:
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(">"):
            continue
        if re.match(r"^(On .+wrote:|在.+写道[：:]?)$", line, re.IGNORECASE):
            break
        return line
    return ""


def parse_reply(body: str, now: datetime) -> Optional[ReplyCommand]:
    line = first_authored_line(body)
    normalized = line.strip().upper()
    if normalized in {"开始", "START"}:
        return ReplyCommand("start")
    if normalized in {"完成", "DONE"}:
        return ReplyCommand("done")

    match = re.fullmatch(r"(?:延期|DELAY)(?:\s+(\d{1,2}):(\d{2}))?", line, re.IGNORECASE)
    if not match:
        return None
    if match.group(1) is None:
        return ReplyCommand("delay", now + timedelta(minutes=60))
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        return None
    return ReplyCommand("delay", target)

