from __future__ import annotations

"""Research Hub Phase 2 纯标准库公共工具。"""

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class StrategyRunError(RuntimeError):
    """策略子进程非零退出或超时。"""

    def __init__(self, message: str, *, stdout: str = "", stderr: str = "", exit_code: int | None = None):
        super().__init__(message)
        self.stdout = stdout
        self.stderr = stderr
        self.exit_code = exit_code


def plugin_root() -> Path:
    # src/quantify/research_hub/common.py -> 仓库/插件根目录
    return Path(__file__).resolve().parents[3]


def workspace_init_script(name: str) -> Path:
    return plugin_root() / "src" / "workspace-init" / name


def now_shanghai() -> datetime:
    return datetime.now(SHANGHAI_TZ)


def today_shanghai() -> date:
    return now_shanghai().date()


def shanghai_iso() -> str:
    return now_shanghai().isoformat(timespec="seconds")


def read_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def atomic_write_json(path: str | Path, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_script(
    script_name: str,
    args: list[str],
    *,
    cwd: str | Path,
    timeout: float = 120.0,
    token: str | None = None,
) -> subprocess.CompletedProcess:
    """执行随包策略真源；token 只注入环境变量，不写日志/快照。"""
    script = workspace_init_script(script_name)
    if not script.is_file():
        raise StrategyRunError(f"策略脚本不存在：{script}")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    if token:
        env["TUSHARE_TOKEN"] = token
    try:
        proc = subprocess.run(
            [sys.executable, str(script), *[str(arg) for arg in args]],
            cwd=str(cwd),
            env=env,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise StrategyRunError(
            f"{script_name} 子进程超时（>{timeout:.0f}s）",
            stdout=str(exc.stdout or ""),
            stderr=str(exc.stderr or ""),
        ) from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if len(detail) > 900:
            detail = detail[-900:]
        raise StrategyRunError(
            f"{script_name} 退出码 {proc.returncode}：{detail}",
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
            exit_code=proc.returncode,
        )
    return proc


def deepcopy(value: Any) -> Any:
    return copy.deepcopy(value)
