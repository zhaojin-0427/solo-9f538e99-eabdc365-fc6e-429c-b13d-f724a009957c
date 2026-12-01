"""试配记录存储：把一次成功试配的服务端配置与结果绑定到不透明 token。

采用单进程 + 多线程部署（Docker Compose 中 gunicorn 以 1 worker、
多线程运行），token 保存在进程内存中；采用（adopt）时一次性消费。
"""

from __future__ import annotations

import secrets
import threading
import time
from typing import Any


class TrialStore:
    def __init__(self, max_records: int = 64, ttl_seconds: float = 3600.0) -> None:
        self._records: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._max_records = max_records
        self._ttl = ttl_seconds

    def _purge_locked(self, now: float) -> None:
        expired = [
            token
            for token, rec in self._records.items()
            if now - rec["created_at"] > self._ttl
        ]
        for token in expired:
            self._records.pop(token, None)
        if len(self._records) > self._max_records:
            # 淘汰最旧的记录
            for token in sorted(self._records, key=lambda t: self._records[t]["created_at"])[
                : len(self._records) - self._max_records
            ]:
                self._records.pop(token, None)

    def create(self, config: dict[str, Any], result: dict[str, Any], fingerprint: str) -> str:
        token = secrets.token_urlsafe(24)
        now = time.time()
        with self._lock:
            self._purge_locked(now)
            self._records[token] = {
                "token": token,
                "config": config,
                "result": result,
                "fingerprint": fingerprint,
                "created_at": now,
            }
        return token

    def pop(self, token: str) -> dict[str, Any] | None:
        if not isinstance(token, str) or not token:
            return None
        with self._lock:
            record = self._records.pop(token, None)
            if record is not None and time.time() - record["created_at"] > self._ttl:
                return None
            return record

    def clear(self) -> None:
        with self._lock:
            self._records.clear()


trials = TrialStore()
