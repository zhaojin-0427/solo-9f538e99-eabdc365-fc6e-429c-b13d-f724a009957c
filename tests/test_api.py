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


# ---------------- 换色交接入口 ----------------


HANDOFF_CSS = """
:root {
  --ink: #20304f;
  --ink-soft: #46506a;
  --muted: var(--ink-soft);
  --accent: #a07e52;
  --accent-soft: var(--accent);
  --line: var(--accent-soft);
  --radius: 14px;
  --shadow: 0 10px 30px rgba(34, 48, 74, 0.08);
}
"""


def adopt_seed(client):
    """走真实试配→采用，让服务端拥有 adopted_at。"""
    solved = client.post("/api/solve", json=seed_payload()).get_json()
    adopted = client.post("/api/adopt", json={"token": solved["token"]}).get_json()
    assert adopted["ok"] is True
    return adopted


def test_handoff_page_renders(client):
    resp = client.get("/handoff")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "换色交接入口" in body
    assert "/static/handoff.js" in body


def test_handoff_state_not_adopted_then_adopted(client):
    initial = client.get("/api/handoff/state").get_json()
    assert initial["ok"] is True
    assert initial["adopted"] is False
    assert initial["adopted_at"] is None
    assert len(initial["slots"]) == 8

    # 未采用时 build 必须拒绝，且指出先采用
    resp = client.post("/api/handoff/build", json={"css": HANDOFF_CSS, "pairs": []})
    assert resp.status_code == 409
    data = resp.get_json()
    assert data["ok"] is False
    assert data["code"] == "not_adopted"
    assert "采用" in data["error"]
    assert "draft" not in data

    adopted = adopt_seed(client)
    after = client.get("/api/handoff/state").get_json()
    assert after["adopted"] is True
    assert after["adopted_at"] == adopted["adopted_at"]
    s3 = next(s for s in after["slots"] if s["id"] == "s3")
    assert s3["current"] == "#6e4a1f"  # 采用后的共用铜色


def test_handoff_parse_returns_variables_and_chain(client):
    resp = client.post("/api/handoff/parse", json={"css": HANDOFF_CSS})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert data["issues"] == []
    assert data["variable_count"] == 8
    by_name = {v["name"]: v for v in data["variables"]}
    assert by_name["--accent"]["kind"] == "color"
    assert by_name["--accent-soft"]["kind"] == "alias"
    assert by_name["--accent-soft"]["target"] == "--accent"
    assert by_name["--accent-soft"]["resolved_color"] == "#a07e52"
    assert by_name["--radius"]["kind"] == "other"


def test_handoff_build_uses_adopted_colors_and_keeps_unpaired_variables(client):
    adopt_seed(client)
    pairs = [{"variable": "--accent", "slot_id": "s3"}]
    resp = client.post("/api/handoff/build", json={"css": HANDOFF_CSS, "pairs": pairs})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    draft = data["draft"]
    assert "--accent: #6e4a1f;" in draft          # 来自服务端最近采用色
    assert "--ink: #20304f;" in draft             # 未配对（写法保留）
    assert "--accent-soft: #a07e52;" in draft     # 链上其余都配对 → 固定原色
    assert "--line: var(--accent-soft);" in draft  # 继续跟随未配对变量
    assert "--radius: 14px;" in draft
    assert "--shadow: 0 10px 30px rgba(34, 48, 74, 0.08);" in draft
    actions = {c["variable"]: c["action"] for c in data["changes"]}
    assert actions == {"--accent": "pair", "--accent-soft": "pin"}


def test_handoff_build_rewrites_reference_across_paired_intermediate(client):
    adopt_seed(client)
    css = ":root{--q:#abcdef;--z:var(--q);--b:var(--z);}"
    resp = client.post(
        "/api/handoff/build",
        json={"css": css, "pairs": [{"variable": "--z", "slot_id": "s3"}]},
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert "--z: #6e4a1f;" in data["draft"]
    assert "--b: var(--q);" in data["draft"]
    by_var = {c["variable"]: c for c in data["changes"]}
    assert by_var["--b"]["action"] == "alias"


def test_handoff_build_pins_original_when_all_upstream_paired(client):
    adopt_seed(client)
    css = ":root{--q:#abcdef;--z:var(--q);--b:var(--z);}"
    resp = client.post(
        "/api/handoff/build",
        json={
            "css": css,
            "pairs": [
                {"variable": "--q", "slot_id": "s1"},
                {"variable": "--z", "slot_id": "s3"},
            ],
        },
    )
    data = resp.get_json()
    assert "--b: #abcdef;" in data["draft"]
    by_var = {c["variable"]: c for c in data["changes"]}
    assert by_var["--b"]["action"] == "pin"
    assert by_var["--b"]["to"] == "#abcdef"


@pytest.mark.parametrize(
    "css, bad_variables",
    [
        (":root{--a:#111;--a:#222;}", ["--a"]),
        (":root{--a:var(--nope);}", ["--a", "--nope"]),
        (":root{--a:var(--b);--b:var(--a);}", ["--a", "--b"]),
    ],
)
def test_handoff_build_reports_problems_without_draft(client, css, bad_variables):
    adopt_seed(client)
    resp = client.post("/api/handoff/build", json={"css": css, "pairs": []})
    assert resp.status_code == 422
    data = resp.get_json()
    assert data["ok"] is False
    assert "draft" not in data
    assert any(
        set(bad_variables) <= set(item["variables"]) for item in data["issues"]
    )


def test_handoff_endpoints_reject_non_json(client):
    for url in ("/api/handoff/parse", "/api/handoff/build"):
        resp = client.post(url, data="nope", content_type="text/plain")
        assert resp.status_code == 400
        assert resp.get_json()["ok"] is False
