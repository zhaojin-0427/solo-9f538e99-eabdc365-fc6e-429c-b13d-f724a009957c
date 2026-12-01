"""HTTP 路由：页面、状态读取、试配、采用、重置。"""

from __future__ import annotations

import datetime as _dt
from typing import Any

from flask import Blueprint, jsonify, render_template, request

from . import store
from .config import ConfigError, config_fingerprint, parse_config
from .solver import solve_config
from .trials import trials

bp = Blueprint("main", __name__)


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


@bp.get("/")
def index():
    return render_template("index.html")


@bp.get("/api/health")
def health():
    return jsonify({"ok": True, "service": "museum-color-trial", "wcag": "2.2"})


@bp.get("/api/state")
def get_state():
    state = store.load_state()
    return jsonify(
        {
            "ok": True,
            "slots": state["slots"],
            "texts": state["texts"],
            "adopted_at": state.get("adopted_at"),
            "history": state.get("history", [])[-10:],
        }
    )


@bp.post("/api/solve")
def post_solve():
    raw = request.get_json(silent=True)
    try:
        config = parse_config(raw)
    except ConfigError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    result = solve_config(config)
    fingerprint = config_fingerprint(config)
    response: dict[str, Any] = {
        "ok": True,
        "fingerprint": fingerprint,
        "config": config,
        **result,
    }
    if result["feasible"]:
        # 只有可行试配才签发可采用的一次性 token；无解时不产生采用凭证
        response["token"] = trials.create(config, result, fingerprint)
    else:
        response["token"] = None
    return jsonify(response)


@bp.post("/api/adopt")
def post_adopt():
    raw = request.get_json(silent=True) or {}
    token = raw.get("token")
    record = trials.pop(token) if isinstance(token, str) else None
    if record is None:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "试配凭证不存在、已采用或已过期；请在修改后重新点击「开始试配」。",
                }
            ),
            409,
        )

    config = record["config"]
    # 采用前在服务端对同一份配置重新求解并复核，防止凭证与结果不一致
    result = solve_config(config)
    if not result["feasible"]:
        return (
            jsonify({"ok": False, "error": "该试配当前已无可行解，未能采用；当前用色保持不变。"}),
            409,
        )

    assignment = result["assignment"]
    new_slots = []
    for slot in config["slots"]:
        new_slot = dict(slot)
        new_slot["current"] = assignment[slot["id"]]
        new_slots.append(new_slot)

    state = store.load_state()
    changes = result["changed"]
    entry = {
        "at": _now_iso(),
        "min_changes": result["min_changes"],
        "changes": changes,
    }
    history = list(state.get("history", []))
    history.append(entry)
    state.update(
        {
            "slots": new_slots,
            "texts": config["texts"],
            "adopted_at": entry["at"],
            "history": history[-50:],
        }
    )
    store.save_state(state)

    return jsonify(
        {
            "ok": True,
            "adopted_at": entry["at"],
            "min_changes": result["min_changes"],
            "changes": changes,
            "state": {
                "slots": state["slots"],
                "texts": state["texts"],
                "adopted_at": state["adopted_at"],
                "history": state["history"][-10:],
            },
        }
    )


@bp.post("/api/reset")
def post_reset():
    trials.clear()
    state = store.reset_state()
    return jsonify(
        {
            "ok": True,
            "slots": state["slots"],
            "texts": state["texts"],
            "adopted_at": None,
            "history": [],
        }
    )
