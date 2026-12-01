"""当前用色与配置的 JSON 文件持久化（原子写 + 进程内锁）。"""

from __future__ import annotations

import json
import os
import threading
from typing import Any

from .seed import seed_state

_LOCK = threading.RLock()


def data_dir() -> str:
    return os.environ.get("DATA_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"
    )


def state_path() -> str:
    return os.path.join(data_dir(), "state.json")


def ensure_data_dir() -> None:
    os.makedirs(data_dir(), exist_ok=True)


def load_state() -> dict[str, Any]:
    """读取当前状态；文件缺失或损坏时重建为内置展馆示例。"""
    with _LOCK:
        path = state_path()
        if not os.path.exists(path):
            state = seed_state()
            save_state(state)
            return state
        try:
            with open(path, "r", encoding="utf-8") as fh:
                state = json.load(fh)
        except (json.JSONDecodeError, OSError):
            state = seed_state()
            save_state(state)
            return state
        if not isinstance(state, dict) or not isinstance(state.get("slots"), list):
            state = seed_state()
            save_state(state)
        return state


def save_state(state: dict[str, Any]) -> None:
    """原子写入 state.json（先写 .tmp 再 replace）。"""
    with _LOCK:
        ensure_data_dir()
        path = state_path()
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_path, path)


def reset_state() -> dict[str, Any]:
    state = seed_state()
    save_state(state)
    return state
