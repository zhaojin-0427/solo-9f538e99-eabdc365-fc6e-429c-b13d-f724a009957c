"""换色交接：配色表解析、配对、跨中间变量的引用与错误诊断。"""

import pytest

from app.handoff import (
    HandoffError,
    NotAdoptedError,
    build_handoff,
    parse_palette,
)


def adopted_state():
    """模拟服务端已采用的状态：两枚共享色号换了值。"""
    return {
        "version": 1,
        "adopted_at": "2026-12-01 10:00:00 +0000",
        "slots": [
            {"id": "s1", "code": "标题墨蓝", "current": "#16233d", "alternatives": []},
            {"id": "s3", "code": "共用铜色", "current": "#6e4a1f", "alternatives": []},
            {"id": "s5", "code": "展厅暖底", "current": "#efe7d4", "alternatives": []},
        ],
        "history": [],
    }


def build(css, pairs=(), state=None):
    return build_handoff(css, list(pairs), state or adopted_state())


def test_parse_classifies_hex_short_hex_var_and_other():
    palette = parse_palette(
        """
        :root {
          --ink: #20304F;
          --paper: #ABC;
          --muted: var(--ink);
          --radius: 14px;
          --font-sans: "PingFang SC", system-ui, sans-serif;
        }
        """
    )
    assert palette.order == ["--ink", "--paper", "--muted", "--radius", "--font-sans"]
    assert palette.variables["--ink"].kind == "color"
    assert palette.variables["--ink"].color == "#20304f"
    assert palette.variables["--paper"].color == "#aabbcc"
    assert palette.variables["--muted"].kind == "alias"
    assert palette.variables["--muted"].target == "--ink"
    assert palette.variables["--radius"].kind == "other"
    assert palette.issues == []


def test_pairs_are_pinned_to_adopted_colors_and_others_keep_original():
    css = """:root{--ink:#20304f;--paper:#f4efe4;--radius:14px;}"""
    result = build(
        css,
        [{"variable": "--ink", "slot_id": "s1"}],
    )
    assert result["draft"] == (
        ":root {\n"
        "  --ink: #16233d;\n"
        "  --paper:#f4efe4;\n"
        "  --radius:14px;\n"
        "}\n"
    )
    assert [c["variable"] for c in result["changes"]] == ["--ink"]
    assert result["changes"][0]["from"] == "#20304f"
    assert result["changes"][0]["to"] == "#16233d"
    assert result["kept_count"] == 2


def test_unpaired_alias_keeps_following_unpaired_variable():
    # --muted 跟随 --ink-soft；--ink-soft 未配对、是色值 → 整段保持原样
    css = """:root{--ink-soft:#46506a;--muted:var(--ink-soft);--line:var(--muted);}"""
    result = build(css)
    assert result["changes"] == []
    assert "--ink-soft:#46506a;" in result["draft"]
    assert "--muted:var(--ink-soft);" in result["draft"]
    assert "--line:var(--muted);" in result["draft"]
    assert result["kept_count"] == 3


def test_alias_crosses_paired_intermediate_to_keep_tracking_unpaired_variable():
    # --line → --muted → --ink-soft → --accent(已配对)
    # --accent 被固定为新色，但 --line 原本应跟随 --muted 的“原色关系”，
    # 而链上最后仍有一个未配对变量 --ink-soft，因此改为直接跟随它，
    # 换色后 --line 仍随 --ink-soft 变化，而不是被钉死在某个字面值。
    css = """:root{--accent:#a07e52;--ink-soft:var(--accent);--muted:var(--ink-soft);--line:var(--muted);}"""
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    draft = result["draft"]
    assert "--accent: #6e4a1f;" in draft      # 配对变量固定为采用色
    assert "--ink-soft: #a07e52;" in draft    # 链上其余变量都配对 → 固定原色
    assert "--muted:var(--ink-soft);" in draft
    assert "--line:var(--muted);" in draft

    actions = {c["variable"]: c for c in result["changes"]}
    assert actions["--ink-soft"]["action"] == "pin"
    assert actions["--ink-soft"]["to"] == "#a07e52"
    assert "--muted" not in actions and "--line" not in actions


def test_unpaired_alias_of_paired_alias_rewrites_to_follow_unpaired_head():
    # --b → --z(已配对) → --q(未配对)
    # 原关系里 --b 跟随 --z；换色后 --z 被钉死，但 --z 原本跟随 --q，
    # 所以 --b 改写为 var(--q)，继续跟随未配对变量 --q。
    css = """:root{--q:#abcdef;--z:var(--q);--b:var(--z);}"""
    result = build(css, [{"variable": "--z", "slot_id": "s3"}])
    assert "--z: #6e4a1f;" in result["draft"]
    assert "--b: var(--q);" in result["draft"]
    actions = {c["variable"]: c for c in result["changes"]}
    assert actions["--b"]["action"] == "alias"
    assert actions["--b"]["from"] == "var(--z)"
    assert actions["--b"]["to"] == "var(--q)"


def test_alias_pins_original_when_entire_chain_is_paired():
    css = """:root{--q:#abcdef;--z:var(--q);--b:var(--z);}"""
    result = build(
        css,
        [{"variable": "--z", "slot_id": "s3"}, {"variable": "--q", "slot_id": "s1"}],
    )
    # 两个上游变量都改了；--b 没有配对，必须仍解析为原色 #abcdef
    assert "--b: #abcdef;" in result["draft"]
    actions = {c["variable"]: c for c in result["changes"]}
    assert actions["--b"]["action"] == "pin"
    assert actions["--q"]["to"] == "#16233d"
    assert actions["--z"]["to"] == "#6e4a1f"


def test_pairing_alias_variable_pins_it_to_adopted_color():
    css = """:root{--accent:var(--brand);--brand:#a07e52;}"""
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    assert "--accent: #6e4a1f;" in result["draft"]
    # 未配对的 --brand 保持原色，不因为 --accent 的配对而改变
    assert "--brand:#a07e52;" in result["draft"]


def test_unrelated_declarations_and_multiple_root_blocks_kept():
    css = """
    :root {
      --paper: #f4efe4;
      --shadow: 0 10px 30px rgba(34, 48, 74, 0.08);
      --radius: 14px;
    }
    :root {
      --accent: #ABC;
      --line: var(--paper);
    }
    """
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    draft = result["draft"]
    assert "--shadow: 0 10px 30px rgba(34, 48, 74, 0.08);" in draft
    assert "--radius: 14px;" in draft
    assert "--accent: #6e4a1f;" in draft
    assert "--line: var(--paper);" in draft
    assert result["kept_count"] == 4


def test_nested_root_inside_media_is_rejected_to_preserve_scope():
    css = "@media (prefers-color-scheme: dark) { :root { --ink: #ffffff; } }"
    with pytest.raises(HandoffError) as excinfo:
        build(css, [])
    assert excinfo.value.issues[0]["code"] == "nested_root"


def test_qualified_root_selectors_are_not_mistaken_for_root_palette():
    # :root.dark / :root[data-theme] 是条件覆盖，不能当成默认配色表
    for css in (":root.dark { --ink: #ffffff; }", ":root[data-theme=dark] { --ink: #ffffff; }"):
        with pytest.raises(HandoffError) as excinfo:
            build(css, [])
        assert excinfo.value.issues[0]["code"] == "no_root"


def test_important_on_variable_that_needs_rewriting_is_rejected():
    with pytest.raises(HandoffError) as excinfo:
        build(":root{--accent:#a07e52 !important;}", [{"variable": "--accent", "slot_id": "s3"}])
    assert excinfo.value.issues[0]["code"] == "important"
    assert excinfo.value.issues[0]["variables"] == ["--accent"]


def test_important_on_unrelated_declaration_is_kept_verbatim():
    css = ":root{--radius:14px !important;--accent:#a07e52;}"
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    assert "--radius:14px !important;" in result["draft"]
    assert "--accent: #6e4a1f;" in result["draft"]


def test_important_kept_when_no_rewrite_is_needed():
    css = ":root{--radius:14px !important;--accent:#6e4a1f !important;}"
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    assert "--radius:14px !important;" in result["draft"]
    assert "--accent:#6e4a1f !important;" in result["draft"]
    assert result["changes"] == []


def test_comments_are_ignored_for_parsing():
    css = """:root {
      /* 主色 */
      --ink: #20304f; /* 墨蓝 */
      --radius: 14px;
    }"""
    result = build(css, [{"variable": "--ink", "slot_id": "s1"}])
    assert result["changes"][0]["to"] == "#16233d"
    assert "--radius: 14px;" in result["draft"]


@pytest.mark.parametrize(
    "css, code, variables",
    [
        (":root{--a:#111;--a:#222;}", "duplicate", ["--a"]),
        (":root{--a:var(--nope);}", "missing_reference", ["--a", "--nope"]),
        (":root{--a:var(--b);--b:var(--c);--c:var(--a);}", "cycle", ["--a", "--b", "--c"]),
        (":root{--a:var(--a);}", "cycle", ["--a"]),
        (":root{--a:rgb(1,2,3);}", "unsupported_color", ["--a"]),
        (":root{--a:var(--b, #fff);}", "bad_var", ["--a"]),
        (":root{--a:#12;}", "bad_color", ["--a"]),
    ],
)
def test_palette_problems_report_variables_and_no_draft(css, code, variables):
    with pytest.raises(HandoffError) as excinfo:
        build(css, [])
    exc = excinfo.value
    assert exc.status == 422
    codes = {item["code"]: item for item in exc.issues}
    assert code in codes
    assert codes[code]["variables"] == variables
    # 错误类型里不携带替换稿
    assert not hasattr(exc, "draft")


def test_not_adopted_state_is_rejected_before_parsing():
    state = {"adopted_at": None, "slots": [{"id": "s1", "code": "x", "current": "#000000"}]}
    with pytest.raises(NotAdoptedError) as excinfo:
        build_handoff(":root{--a:#111;}", [], state)
    assert excinfo.value.status == 409
    assert excinfo.value.code == "not_adopted"


def test_unknown_variable_and_slot_pair_errors():
    css = """:root{--a:#111;--b:#222;}"""
    with pytest.raises(HandoffError) as excinfo:
        build(
            css,
            [
                {"variable": "--missing", "slot_id": "s1"},
                {"variable": "--b", "slot_id": "ghost"},
                {"variable": "--a", "slot_id": "s1"},
                {"variable": "--a", "slot_id": "s3"},
            ],
        )
    codes = {item["code"] for item in excinfo.value.issues}
    assert {"unknown_variable", "unknown_slot", "duplicate_pair"} <= codes
    by_code = {item["code"]: item for item in excinfo.value.issues}
    assert by_code["unknown_variable"]["variables"] == ["--missing"]
    assert by_code["unknown_slot"]["variables"] == ["--b"]
    assert by_code["duplicate_pair"]["variables"] == ["--a"]


def test_pairing_non_color_variable_is_rejected():
    with pytest.raises(HandoffError) as excinfo:
        build(":root{--radius:14px;}", [{"variable": "--radius", "slot_id": "s1"}])
    assert excinfo.value.issues[0]["code"] == "unpairable_variable"
    assert excinfo.value.issues[0]["variables"] == ["--radius"]


def test_empty_or_missing_root_raises():
    with pytest.raises(HandoffError) as excinfo:
        build("", [])
    assert excinfo.value.issues[0]["code"] == "empty"
    with pytest.raises(HandoffError) as excinfo:
        build("body { color: red; }", [])
    assert excinfo.value.issues[0]["code"] == "no_root"


def test_short_hex_pair_uses_normalized_adopted_color():
    result = build(":root{--accent:#ABC;}", [{"variable": "--accent", "slot_id": "s3"}])
    assert result["draft"] == ":root {\n  --accent: #6e4a1f;\n}\n"
    # 改动清单保留原文写法，便于对照粘贴片段
    assert result["changes"][0]["from"] == "#ABC"
    assert result["changes"][0]["to"] == "#6e4a1f"


def test_pair_already_matching_adopted_color_is_kept_verbatim():
    css = """:root{--accent: #6e4a1f;}"""
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    assert result["draft"] == ":root {\n  --accent: #6e4a1f;\n}\n"
    assert result["changes"] == []
    assert result["pairs"][0]["variable"] == "--accent"


# ---------------- 语义复测：逐变量解析原稿 vs 替换稿 ----------------


def resolve_all(css):
    """把一段 :root 中每个变量的最终色值解出来（无法解析时为 None）。"""
    from app.handoff import describe_palette

    described = describe_palette(parse_palette(css))
    return {v["name"]: v["resolved_color"] for v in described["variables"]}


def test_every_unpaired_variable_still_resolves_to_original_color():
    css = """:root{
      --paper:#f4efe4;
      --ink:#20304f;
      --accent:#a07e52;
      --accent-soft:var(--accent);
      --ink-soft:#46506a;
      --muted:var(--ink-soft);
      --line:var(--muted);
      --radius:14px;
    }"""
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    before = resolve_all(css)
    after = resolve_all(result["draft"])
    paired = {"--accent"}
    for name, value in before.items():
        if name in paired or value is None:
            continue
        assert after[name] == value, f"{name} 未配对却改变了颜色"
    assert after["--accent"] == "#6e4a1f"


def test_following_unpaired_variable_survives_color_change_after_handoff():
    # --line 原链：--line → --muted → --ink-soft；其间 --muted 未配对。
    # 换色后把 --ink-soft 改成别的颜色，--line 必须仍然跟着变。
    css = """:root{
      --ink-soft:#46506a;
      --muted:var(--ink-soft);
      --line:var(--muted);
      --accent:#a07e52;
    }"""
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    draft = result["draft"]

    def bump(source):
        return source.replace("--ink-soft:#46506a", "--ink-soft:#112233").replace(
            "--ink-soft: #46506a", "--ink-soft: #112233"
        )

    assert resolve_all(bump(css))["--line"] == "#112233"
    assert resolve_all(bump(draft))["--line"] == "#112233"
    assert resolve_all(draft)["--line"] == "#46506a"


def test_cross_paired_intermediate_keeps_tracking_the_unpaired_head():
    # --b → --z(配对) → --q(未配对)。替换稿把 --b 改写成 var(--q)；
    # 改动 --q 后，原稿与替换稿中的 --b 都应跟着变成新颜色。
    css = ":root{--q:#abcdef;--z:var(--q);--b:var(--z);}"
    result = build(css, [{"variable": "--z", "slot_id": "s3"}])
    draft = result["draft"]

    def bump(source):
        return source.replace("#abcdef", "#001122")

    assert resolve_all(css)["--b"] == "#abcdef"
    assert resolve_all(draft)["--b"] == "#abcdef"
    assert resolve_all(bump(css))["--b"] == "#001122"
    assert resolve_all(bump(draft))["--b"] == "#001122"


def test_chain_through_paired_variable_is_pinned_so_unpaired_color_is_stable():
    # --soft → --accent(配对)。若保留 var(--accent)，--soft 会跟着变成采用色；
    # 规则要求未配对的 --soft 仍解析原色，所以必须固定为原色字面值。
    css = ":root{--accent:#a07e52;--soft:var(--accent);}"
    result = build(css, [{"variable": "--accent", "slot_id": "s3"}])
    assert resolve_all(css)["--soft"] == "#a07e52"
    assert resolve_all(result["draft"])["--soft"] == "#a07e52"
