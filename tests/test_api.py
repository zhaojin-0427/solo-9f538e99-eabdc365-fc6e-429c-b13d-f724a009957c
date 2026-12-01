"""Flask 路由与 HTTP 全流程测试。"""

import json

import pytest

from app import create_app
from app.seed import seed_state


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    app.testing = True
    with app.test_client() as c:
        yield c


def seed_payload():
    state = seed_state()
    return {"slots": state["slots"], "texts": state["texts"]}


def test_index_page_renders(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "展馆配色试配台" in body
    assert "/static/app.js" in body


def test_health_and_initial_state(client):
    assert client.get("/api/health").get_json()["ok"] is True
    data = client.get("/api/state").get_json()
    assert data["ok"] is True
    assert len(data["slots"]) == 8
    assert len(data["texts"]) == 12
    assert data["adopted_at"] is None


def test_static_assets_served(client):
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/favicon.svg").status_code == 200


def test_solve_seed_returns_feasible_token_and_min_changes(client):
    resp = client.post("/api/solve", json=seed_payload())
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert data["feasible"] is True
    assert data["min_changes"] == 2
    assert isinstance(data["token"], str) and len(data["token"]) > 10
    assert len(data["items"]) == 12
    assert all(it["pass"] for it in data["items"])
    assert data["fingerprint"] and len(data["fingerprint"]) == 64


def test_full_adopt_loop_then_resolve_has_zero_changes(client):
    solve_resp = client.post("/api/solve", json=seed_payload())
    trial = solve_resp.get_json()

    adopt_resp = client.post("/api/adopt", json={"token": trial["token"]})
    assert adopt_resp.status_code == 200
    adopted = adopt_resp.get_json()
    assert adopted["ok"] is True
    assert adopted["min_changes"] == 2
    adopted_map = {c["slot_id"]: c["to"] for c in adopted["changes"]}

    state = client.get("/api/state").get_json()
    for slot in state["slots"]:
        expected = adopted_map.get(slot["id"], slot["current"])
        assert slot["current"] == expected
    assert state["adopted_at"]
    assert len(state["history"]) == 1

    # 以采用后的当前用色再次试配：所有条件已满足，最少改动应为 0
    again = client.post(
        "/api/solve",
        json={"slots": state["slots"], "texts": state["texts"]},
    ).get_json()
    assert again["feasible"] is True
    assert again["min_changes"] == 0
    assert again["changed"] == []
    assert all(it["pass"] for it in again["items"])


def test_adopt_token_is_single_use_and_unknown_rejected(client):
    token = client.post("/api/solve", json=seed_payload()).get_json()["token"]
    assert client.post("/api/adopt", json={"token": token}).status_code == 200
    # 同一凭证第二次使用 → 409
    second = client.post("/api/adopt", json={"token": token})
    assert second.status_code == 409
    assert second.get_json()["ok"] is False
    # 伪造凭证
    bogus = client.post("/api/adopt", json={"token": "does-not-exist"})
    assert bogus.status_code == 409


def test_no_solution_issues_no_token_and_keeps_state(client):
    before = client.get("/api/state").get_json()
    payload = seed_payload()
    # 20 在允许范围（1–21）内，但 t1 涉及的墨蓝/暖底候选最多约 15:1，不可能达到
    payload["texts"][0]["min_ratio"] = 20.0
    resp = client.post("/api/solve", json=payload)
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["feasible"] is False
    assert data["token"] is None
    assert data["diagnostics"]["hard_impossible"]
    assert data["diagnostics"]["hard_impossible"][0]["max_ratio"] < 20.0
    # 无解后状态文件未被触碰
    after = client.get("/api/state").get_json()
    assert after["adopted_at"] == before["adopted_at"] is None
    assert after["slots"] == before["slots"]
    assert after["texts"] == before["texts"]
    # 拿不到 token，尝试采用必然失败
    adopt = client.post("/api/adopt", json={"token": None})
    assert adopt.status_code == 409


@pytest.mark.parametrize(
    "mutate, expected_fragment",
    [
        (lambda p: p["slots"].append(dict(p["slots"][0], id="s9")), "最多 8"),
        (lambda p: p["slots"][0].__setitem__(
            "alternatives",
            p["slots"][0]["alternatives"] + ["#111111", "#222222", "#333333", "#444444"],
        ), "最多 3"),
        (lambda p: p["texts"].extend([dict(p["texts"][0], id=f"extra{i}") for i in range(2)]), "最多 12"),
        (lambda p: p["slots"][0].update(current="not-a-color"), "无法识别"),
        (lambda p: p["texts"][0].update(text_slot="ghost"), "不存在"),
        (lambda p: p["texts"][0].update(opacity=1.5), "0 到 1"),
        (lambda p: p["texts"][0].update(min_ratio=99), "最低对比度须在"),
        (lambda p: p.update(slots=[]), "至少需要 1"),
    ],
)
def test_solve_validation_rejects_bad_config(client, mutate, expected_fragment):
    payload = seed_payload()
    mutate(payload)
    resp = client.post("/api/solve", json=payload)
    assert resp.status_code == 400
    assert expected_fragment in resp.get_json()["error"]


def test_solve_rejects_non_json(client):
    resp = client.post("/api/solve", data="not json", content_type="text/plain")
    assert resp.status_code == 400


def test_reset_restores_seed_and_clears_trials(client):
    token = client.post("/api/solve", json=seed_payload()).get_json()["token"]
    client.post("/api/adopt", json={"token": token})
    resp = client.post("/api/reset")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert data["adopted_at"] is None
    assert data["slots"] == seed_state()["slots"]
    # 旧 token 已随试配存储清空而失效
    assert client.post("/api/adopt", json={"token": token}).status_code == 409
    state = client.get("/api/state").get_json()
    assert state["adopted_at"] is None
