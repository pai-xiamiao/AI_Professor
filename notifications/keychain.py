from __future__ import annotations

import subprocess
from typing import Optional


SERVICE = "ai-professor.notifications"


class KeychainError(RuntimeError):
    pass


def get_secret(account: str) -> Optional[str]:
    result = subprocess.run(
        ["security", "find-generic-password", "-s", SERVICE, "-a", account, "-w"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 44:
        return None
    if result.returncode != 0:
        raise KeychainError(result.stderr.strip() or "无法读取 macOS 钥匙串")
    return result.stdout.rstrip("\n")


def set_secret(account: str, value: str) -> None:
    if not value:
        raise ValueError("不能保存空凭据")
    result = subprocess.run(
        [
            "security",
            "add-generic-password",
            "-U",
            "-s",
            SERVICE,
            "-a",
            account,
            "-w",
            value,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise KeychainError(result.stderr.strip() or "无法写入 macOS 钥匙串")


def delete_secret(account: str) -> None:
    subprocess.run(
        ["security", "delete-generic-password", "-s", SERVICE, "-a", account],
        capture_output=True,
        text=True,
        check=False,
    )

