from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

try:
    import tomllib  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - Python 3.9/3.10
    import tomli as tomllib  # type: ignore[no-redef]


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "notification.toml"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def parse_clock(value: str) -> time:
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError as exc:
        raise ValueError(f"时间必须使用 HH:MM 格式：{value}") from exc


@dataclass(frozen=True)
class Settings:
    path: Path
    timezone: ZoneInfo
    sender_email: str
    recipient_email: str
    signin_time: time
    checkpoints: List[time]
    day_end_time: time
    first_escalation_minutes: int
    second_escalation_minutes: int
    serverchan_daily_limit: int
    serverchan_timeout_seconds: int
    catch_up_hours: int
    max_attempts: int
    study_start_date: Optional[date]
    study_plan_path: Path

    @property
    def state_path(self) -> Path:
        return PROJECT_ROOT / "state" / "notification.db"

    @property
    def log_path(self) -> Path:
        return PROJECT_ROOT / "logs" / "notifications.log"


def _require_email(data: Dict[str, Any], key: str) -> str:
    value = str(data.get(key, "")).strip()
    if not EMAIL_RE.match(value) or value.endswith("@example.com"):
        raise ValueError(f"请在配置中填写有效的 {key}")
    return value


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> Settings:
    if not path.exists():
        raise FileNotFoundError(
            f"缺少配置文件：{path}\n"
            "请先运行 `python -m notifications setup`。"
        )
    with path.open("rb") as handle:
        data = tomllib.load(handle)

    escalation = data.get("escalation", {})
    serverchan = data.get("serverchan", {})
    delivery = data.get("delivery", {})
    study = data.get("study", {})
    first = int(escalation.get("first_minutes", 30))
    second = int(escalation.get("second_minutes", 90))
    if first <= 0 or second <= first:
        raise ValueError("升级提醒必须满足 0 < first_minutes < second_minutes")

    start_value = str(study.get("start_date", "")).strip()
    start_date = date.fromisoformat(start_value) if start_value else None
    plan_path = Path(str(study.get("plan_path", "config/study_plan.json")))
    if not plan_path.is_absolute():
        plan_path = PROJECT_ROOT / plan_path

    checkpoints = [parse_clock(str(value)) for value in data.get("checkpoints", [])]
    if not checkpoints:
        raise ValueError("至少需要一个 checkpoints 时间")
    if checkpoints != sorted(set(checkpoints)):
        raise ValueError("checkpoints 必须按时间升序排列且不能重复")

    return Settings(
        path=path,
        timezone=ZoneInfo(str(data.get("timezone", "Asia/Shanghai"))),
        sender_email=_require_email(data, "sender_email"),
        recipient_email=_require_email(data, "recipient_email"),
        signin_time=parse_clock(str(data.get("signin_time", "08:55"))),
        checkpoints=checkpoints,
        day_end_time=parse_clock(str(data.get("day_end_time", "23:30"))),
        first_escalation_minutes=first,
        second_escalation_minutes=second,
        serverchan_daily_limit=max(0, int(serverchan.get("daily_limit", 5))),
        serverchan_timeout_seconds=max(1, int(serverchan.get("timeout_seconds", 10))),
        catch_up_hours=max(1, int(delivery.get("catch_up_hours", 4))),
        max_attempts=max(1, int(delivery.get("max_attempts", 5))),
        study_start_date=start_date,
        study_plan_path=plan_path,
    )


class StudyPlan:
    def __init__(self, path: Path):
        self.days: Dict[int, Dict[str, Any]] = {}
        if path.exists():
            with path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            for item in payload.get("days", []):
                self.days[int(item["day"])] = item

    def for_day(self, day_number: int) -> Dict[str, Any]:
        return self.days.get(
            day_number,
            {
                "day": day_number,
                "title": "Agent 开发学习",
                "goal": "完成今天计划中的学习与交付物。",
                "deliverables": ["代码或学习产物", "测试结果", "当日复盘"],
                "acceptance": ["留下可核验的完成证据"],
            },
        )

