"""换色交接：解析站点 ``:root`` 配色表，按最近采用的共享色号生成可贴回的 CSS。

规则
----
* 粘贴的配色表只处理两种颜色声明值：``#RGB`` / ``#RRGGBB``，以及
  ``var(--名称)``；其他声明（如 ``--radius: 14px``、字体栈）视为“无关声明”
  原样保留。
* 变量重名、``var()`` 引用了配色表里没有的变量、引用成环时，只报告涉及的
  变量，不生成替换稿。
* 配对变量固定为**服务端最近一次采用**的共享色号当前色；服务端尚未采用过
  配色时不生成，提示先采用。
* 未配对变量必须仍解析为原色。若它的原引用链上还有未配对变量，则保留/改写
  为直接跟随该未配对变量（可以跨过已配对的中间变量）；若链上其余变量都被
  配对，则固定为原色字面值。

本模块不依赖 Flask，可单独测试。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .color import ColorError, normalize_hex

STYLE_COLOR = "color"
STYLE_ALIAS = "alias"
STYLE_OTHER = "other"

_CUSTOM_PROP_RE = re.compile(r"^--[^\s:;{}]+$")
_HEX_VALUE_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_VAR_VALUE_RE = re.compile(r"^var\(\s*(--[^\s,()]+)\s*\)$", re.IGNORECASE)
_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_ROOT_RE = re.compile(r":root(?![\w.#:\[-])[^{};]*\{([^{}]*)\}", re.S | re.I)
_IMPORTANT_RE = re.compile(r"\s*!\s*important\s*$", re.I)


def _brace_depth_before(text: str, position: int) -> int:
    """统计 ``position`` 之前的 ``{`` 净深度，跳过字符串内部。"""
    depth = 0
    quote: str | None = None
    i = 0
    while i < position:
        ch = text[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        i += 1
    return depth


class HandoffError(ValueError):
    """配色表或配对参数不合法；``issues`` 逐项指出涉及的变量。"""

    def __init__(
        self,
        message: str,
        *,
        issues: list[dict[str, Any]] | None = None,
        status: int = 400,
        code: str = "invalid",
    ) -> None:
        super().__init__(message)
        self.issues = issues or []
        self.status = status
        self.code = code


class NotAdoptedError(HandoffError):
    """服务端尚未采用过配色，不能生成替换稿。"""

    def __init__(self) -> None:
        super().__init__(
            "服务端尚未采用过配色：请先在试配台完成一次「确认采用」，再生成换色替换稿。",
            issues=[],
            status=409,
            code="not_adopted",
        )


@dataclass
class Declaration:
    """配色表中的一个声明（自定义属性或普通声明）。"""

    prop: str
    value: str
    raw: str
    index: int
    is_custom: bool
    kind: str = STYLE_OTHER
    target: str | None = None
    color: str | None = None
    important: bool = False


@dataclass
class Palette:
    """解析后的 ``:root`` 配色表。"""

    declarations: list[Declaration]
    variables: dict[str, Declaration]
    order: list[str]
    duplicate_counts: dict[str, int]
    issues: list[dict[str, Any]]


def issue(
    code: str,
    message: str,
    variables: list[str] | tuple[str, ...],
    **extra: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "code": code,
        "message": message,
        "variables": list(variables),
    }
    payload.update(extra)
    return payload


def _split_top_level(text: str, separator: str) -> list[str]:
    """按顶层分隔符切分，跳过引号与括号内部。"""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < len(text):
                buf.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == separator and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _split_first_top_level(text: str, separator: str) -> tuple[str, str] | None:
    """在顶层找第一个分隔符，返回左右两段；找不到返回 None。"""
    depth = 0
    quote: str | None = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == separator and depth == 0:
            return text[:i], text[i + 1 :]
        i += 1
    return None


def classify_value(value: str) -> tuple[str, str | None, str | None]:
    """把声明值分类为 ``(kind, var_target, normalized_color)``。"""
    stripped = value.strip()
    if _HEX_VALUE_RE.fullmatch(stripped):
        try:
            return STYLE_COLOR, None, normalize_hex(stripped)
        except ColorError:  # pragma: no cover - 正则已先筛过
            return STYLE_OTHER, None, None
    match = _VAR_VALUE_RE.fullmatch(stripped)
    if match:
        return STYLE_ALIAS, match.group(1), None
    return STYLE_OTHER, None, None


def _tarjan_cycles(adjacency: dict[str, str]) -> list[list[str]]:
    """返回所有引用环中的变量组（每组按出现顺序）。"""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    groups: list[list[str]] = []
    counter = 0

    def visit(node: str) -> None:
        nonlocal counter
        index[node] = low[node] = counter
        counter += 1
        stack.append(node)
        on_stack.add(node)
        nxt = adjacency.get(node)
        if nxt is not None:
            if nxt not in index:
                visit(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], index[nxt])
        if low[node] == index[node]:
            group: list[str] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                group.append(member)
                if member == node:
                    break
            if len(group) > 1 or adjacency.get(node) == node:
                groups.append(group)

    for node in adjacency:
        if node not in index:
            visit(node)
    return groups


def parse_palette(css: str) -> Palette:
    """解析粘贴文本中的所有 ``:root`` 块，返回声明、变量与问题清单。"""
    if not isinstance(css, str) or not css.strip():
        raise HandoffError(
            "请先粘贴站点 :root 配色表。",
            issues=[issue("empty", "没有收到配色表内容。", [])],
        )
    clean = _COMMENT_RE.sub("", css)
    blocks = list(_ROOT_RE.finditer(clean))
    if not blocks:
        raise HandoffError(
            "没有找到 :root { … } 配色表；请粘贴包含 :root 规则的片段。",
            issues=[issue("no_root", "没有找到 :root 选择器块。", [])],
        )

    declarations: list[Declaration] = []
    variables: dict[str, Declaration] = {}
    order: list[str] = []
    duplicate_counts: dict[str, int] = {}
    issues: list[dict[str, Any]] = []

    for block in blocks:
        if _brace_depth_before(clean, block.start()) > 0:
            issues.append(
                issue(
                    "nested_root",
                    "发现嵌套在 @media/@supports 等规则内的 :root 块；拼接会改变条件作用域，"
                    "请只粘贴顶层 :root 配色表。",
                    [],
                )
            )
            continue
        for segment in _split_top_level(block.group(1), ";"):
            raw = segment.strip()
            if not raw:
                continue
            split = _split_first_top_level(raw, ":")
            index = len(declarations)
            if split is None:
                declarations.append(
                    Declaration(
                        prop="",
                        value=raw,
                        raw=raw,
                        index=index,
                        is_custom=False,
                        kind=STYLE_OTHER,
                    )
                )
                continue
            prop, value = split[0].strip(), split[1].strip()
            is_custom = bool(prop and _CUSTOM_PROP_RE.match(prop))
            if is_custom:
                important = bool(_IMPORTANT_RE.search(value))
                core_value = _IMPORTANT_RE.sub("", value).strip()
                kind, target, color = classify_value(core_value)
                decl = Declaration(
                    prop=prop,
                    value=core_value,
                    raw=raw,
                    index=index,
                    is_custom=True,
                    kind=kind,
                    target=target,
                    color=color,
                    important=important,
                )
                duplicate_counts[prop] = duplicate_counts.get(prop, 0) + 1
                if prop not in variables:
                    variables[prop] = decl
                    order.append(prop)
            else:
                decl = Declaration(
                    prop=prop,
                    value=value,
                    raw=raw,
                    index=index,
                    is_custom=False,
                    kind=STYLE_OTHER,
                )
            declarations.append(decl)

    for name in order:
        count = duplicate_counts[name]
        if count > 1:
            issues.append(
                issue(
                    "duplicate",
                    f"变量 {name} 重复声明了 {count} 次，无法确定以哪一条为准。",
                    [name],
                    count=count,
                )
            )

    for name in order:
        decl = variables[name]
        if decl.kind == STYLE_ALIAS and decl.target not in variables:
            issues.append(
                issue(
                    "missing_reference",
                    f"变量 {name} 引用了不存在的变量 {decl.target}。",
                    [name, decl.target],
                    missing=decl.target,
                )
            )

    adjacency = {
        name: variables[name].target
        for name in order
        if variables[name].kind == STYLE_ALIAS
        and variables[name].target in variables
    }
    for group in _tarjan_cycles(adjacency):  # type: ignore[arg-type]
        ordered = sorted(group, key=lambda n: order.index(n))
        chain = " → ".join(ordered + [ordered[0]])
        issues.append(
            issue(
                "cycle",
                f"变量引用成环：{chain}。",
                ordered,
            )
        )

    for name in order:
        decl = variables[name]
        if decl.kind == STYLE_OTHER:
            stripped = decl.value.strip()
            lowered = stripped.lower()
            if stripped.startswith("#"):
                issues.append(
                    issue(
                        "bad_color",
                        f"变量 {name} 的色值 {stripped} 不是 #RGB 或 #RRGGBB。",
                        [name],
                        value=stripped,
                    )
                )
            elif re.match(r"^var\s*\(", stripped, re.I):
                issues.append(
                    issue(
                        "bad_var",
                        f"变量 {name} 的值 {stripped} 不是简单的 var(--名称) 引用。",
                        [name],
                        value=stripped,
                    )
                )
            elif re.match(
                r"^(rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(",
                lowered,
            ):
                issues.append(
                    issue(
                        "unsupported_color",
                        f"变量 {name} 使用了不支持的色值写法 {stripped}；本工具只接受 #RGB、#RRGGBB 或 var(--名称)。",
                        [name],
                        value=stripped,
                    )
                )

    return Palette(
        declarations=declarations,
        variables=variables,
        order=order,
        duplicate_counts=duplicate_counts,
        issues=issues,
    )


def _resolve_original_color(
    name: str,
    variables: dict[str, Declaration],
    seen: set[str] | None = None,
) -> str | None:
    """沿原配色表解析变量的最终色值（不取整、不逃逸循环）。"""
    seen = seen or set()
    if name in seen:
        return None
    seen.add(name)
    decl = variables.get(name)
    if decl is None:
        return None
    if decl.kind == STYLE_COLOR:
        return decl.color
    if decl.kind == STYLE_ALIAS and decl.target:
        return _resolve_original_color(decl.target, variables, seen)
    return None


def _follow_chain(
    target: str,
    variables: dict[str, Declaration],
    paired: dict[str, str],
) -> tuple[str, str | None]:
    """从 ``target`` 沿原引用链走，直到遇到未配对变量或配对变量自己的原色。

    返回 ``("unpaired", 变量名)`` 或 ``("color", 色值)``。
    配色表已通过重复/缺失/成环检查，这里的异常分支仅作防御。
    """
    seen: set[str] = set()
    current: str | None = target
    while current is not None:
        if current in seen:
            raise HandoffError(
                "原引用链出现循环，暂不生成替换稿。",
                issues=[issue("cycle", f"变量引用成环：{current}。", [current])],
                status=422,
            )
        seen.add(current)
        decl = variables.get(current)
        if decl is None:
            raise HandoffError(
                "原引用链指向不存在的变量，暂不生成替换稿。",
                issues=[
                    issue(
                        "missing_reference",
                        f"引用链上的变量 {current} 不存在。",
                        [current],
                    )
                ],
                status=422,
            )
        if current not in paired:
            return "unpaired", current
        if decl.kind == STYLE_COLOR and decl.color:
            return "color", decl.color
        if decl.kind == STYLE_ALIAS:
            current = decl.target
            continue
        # 已配对变量不可能是 OTHER（配对时已拒绝），这里防御性收口
        return "unpaired", current
    raise HandoffError(
        "原引用链无法解析为色值，暂不生成替换稿。",
        issues=[issue("broken_chain", f"变量 {target} 的引用链无法解析。", [target])],
        status=422,
    )


def _validate_pairs(
    pairs: Any,
    palette: Palette,
    slots: dict[str, dict[str, Any]],
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """校验配对并返回 ``{变量名: 采用色hex}`` 与规范化配对清单。"""
    if pairs is None:
        pairs = []
    if not isinstance(pairs, list):
        raise HandoffError(
            "pairs 必须是数组，每项为 {variable, slot_id}。",
            issues=[issue("bad_pairs", "pairs 必须是数组。", [])],
            status=422,
        )

    mapping: dict[str, str] = {}
    normalized: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    seen_vars: set[str] = set()

    for i, raw_pair in enumerate(pairs):
        if not isinstance(raw_pair, dict):
            errors.append(
                issue("bad_pair", f"第 {i + 1} 个配对必须是对象。", [], item=i + 1)
            )
            continue
        variable = raw_pair.get("variable")
        slot_id = raw_pair.get("slot_id")
        var_name = variable.strip() if isinstance(variable, str) else ""
        slot_name = slot_id.strip() if isinstance(slot_id, str) else ""

        if not var_name:
            errors.append(
                issue("bad_pair", f"第 {i + 1} 个配对缺少 variable。", [], item=i + 1)
            )
            continue
        if var_name in seen_vars:
            errors.append(
                issue(
                    "duplicate_pair",
                    f"变量 {var_name} 被重复配对。",
                    [var_name],
                    item=i + 1,
                )
            )
            continue
        seen_vars.add(var_name)

        decl = palette.variables.get(var_name)
        if decl is None:
            errors.append(
                issue(
                    "unknown_variable",
                    f"配色表中没有变量 {var_name}。",
                    [var_name],
                    item=i + 1,
                )
            )
            continue
        if decl.kind not in (STYLE_COLOR, STYLE_ALIAS):
            errors.append(
                issue(
                    "unpairable_variable",
                    f"变量 {var_name} 的值 {decl.value} 不是色值/简单引用，不能与共享色号配对。",
                    [var_name],
                    item=i + 1,
                )
            )
            continue
        if not slot_name:
            errors.append(
                issue(
                    "bad_pair",
                    f"变量 {var_name} 的配对缺少 slot_id。",
                    [var_name],
                    item=i + 1,
                )
            )
            continue
        slot = slots.get(slot_name)
        if slot is None:
            errors.append(
                issue(
                    "unknown_slot",
                    f"已采用的共享色号中没有 {slot_name}（变量 {var_name}）。",
                    [var_name],
                    item=i + 1,
                    slot_id=slot_name,
                )
            )
            continue
        try:
            hex_value = normalize_hex(slot.get("current"))
        except ColorError:
            errors.append(
                issue(
                    "bad_slot_color",
                    f"共享色号 {slot_name} 的采用色不是合法的 sRGB 色值。",
                    [var_name],
                    item=i + 1,
                    slot_id=slot_name,
                )
            )
            continue

        mapping[var_name] = hex_value
        normalized.append(
            {
                "variable": var_name,
                "slot_id": slot_name,
                "slot_code": slot.get("code") or slot_name,
                "from": _resolve_original_color(var_name, palette.variables),
                "to": hex_value,
            }
        )

    if errors:
        raise HandoffError(
            "配对存在问题，暂不生成替换稿。",
            issues=errors,
            status=422,
        )
    return mapping, normalized


def _row_for_variable(
    decl: Declaration,
    paired: dict[str, str],
    variables: dict[str, Declaration],
) -> tuple[str, str]:
    """返回某自定义属性在替换稿中的 ``(value, action)``。

    action: ``keep`` / ``pair`` / ``alias`` / ``pin``
    """
    if decl.prop in paired:
        new_hex = paired[decl.prop]
        if decl.kind == STYLE_COLOR and decl.color == new_hex:
            return decl.value, "keep"  # 已经是采用色，保留原写法即可
        return new_hex, "pair"

    if decl.kind == STYLE_COLOR:
        return decl.value, "keep"  # 未配对色值：仍解析为原色

    if decl.kind == STYLE_ALIAS and decl.target:
        target_decl = variables.get(decl.target)
        if target_decl is not None and decl.target not in paired:
            # 直接跟随一个未配对变量：原样保留即可，目标自己会保持原色
            return decl.value, "keep"
        result_type, result = _follow_chain(decl.target, variables, paired)
        if result_type == "unpaired":
            if result == decl.target:
                return decl.value, "keep"
            return f"var({result})", "alias"
        # 整条链上的变量都已配对：固定为原色字面值
        assert result is not None
        return result, "pin"

    return decl.value, "keep"


def describe_palette(palette: Palette) -> dict[str, Any]:
    """把解析结果整理成前端可渲染的 JSON 结构。"""
    kind_labels = {STYLE_COLOR: "color", STYLE_ALIAS: "alias", STYLE_OTHER: "other"}
    variables = []
    for name in palette.order:
        decl = palette.variables[name]
        variables.append(
            {
                "name": name,
                "value": decl.value,
                "kind": kind_labels.get(decl.kind, "other"),
                "target": decl.target,
                "color": decl.color,
                "resolved_color": _resolve_original_color(name, palette.variables),
                "duplicate_count": palette.duplicate_counts.get(name, 1),
            }
        )
    return {
        "variables": variables,
        "issues": palette.issues,
        "declaration_count": len(palette.declarations),
        "variable_count": len(palette.order),
    }


def build_handoff(
    css: str,
    pairs: Any,
    state: dict[str, Any],
) -> dict[str, Any]:
    """生成替换稿。

    ``state`` 是服务端当前状态（``store.load_state()``）；只有已采用过配色
    （``adopted_at`` 非空）才允许生成。返回值中的 ``draft`` 即完整 ``:root``
    片段；存在任何问题时抛 :class:`HandoffError`，且不包含 ``draft``。
    """
    if not state.get("adopted_at"):
        raise NotAdoptedError()

    palette = parse_palette(css)
    if palette.issues:
        raise HandoffError(
            "配色表存在重复、引用缺失或循环等问题，暂不生成替换稿。",
            issues=palette.issues,
            status=422,
        )

    slots = {
        slot.get("id"): slot
        for slot in state.get("slots", [])
        if isinstance(slot, dict) and isinstance(slot.get("id"), str)
    }
    paired, normalized_pairs = _validate_pairs(pairs, palette, slots)
    pair_by_var = {p["variable"]: p for p in normalized_pairs}

    lines: list[str] = []
    changes: list[dict[str, Any]] = []
    kept_count = 0
    important_vars: list[str] = []
    for decl in palette.declarations:
        if not decl.is_custom:
            kept_count += 1
            lines.append(f"  {decl.raw};")
            continue
        new_value, action = _row_for_variable(decl, paired, palette.variables)
        if action == "keep":
            # 无关声明与未改动的变量原样照留（保留原有空白/大小写写法）
            lines.append(f"  {decl.raw};")
            kept_count += 1
            continue
        if decl.important:
            # 重写会丢掉 !important 而改变优先级；宁可拒绝也不含糊
            important_vars.append(decl.prop)
            continue
        lines.append(f"  {decl.prop}: {new_value};")
        change: dict[str, Any] = {
            "variable": decl.prop,
            "action": action,
            "from": decl.value,
            "to": new_value,
        }
        if action == "pair":
            pair = pair_by_var[decl.prop]
            change.update(
                {
                    "slot_id": pair["slot_id"],
                    "slot_code": pair["slot_code"],
                    "reason": f"与共享色号「{pair['slot_code']}」配对，固定为采用色",
                }
            )
        elif action == "alias":
            change["reason"] = (
                "原引用链经过已配对变量，改为继续跟随未配对变量"
                f" {new_value[4:-1]}"
            )
        else:  # pin
            change["reason"] = "原引用链上的变量均已配对，固定为原色"
        changes.append(change)

    if important_vars:
        raise HandoffError(
            "以下变量需要改写，但原声明带 !important；替换稿不会丢掉优先级，暂不生成。",
            issues=[
                issue(
                    "important",
                    f"变量 {name} 需要改写但带 !important；请先移除 !important 或手动合并。",
                    [name],
                )
                for name in important_vars
            ],
            status=422,
        )

    draft = ":root {\n" + "\n".join(lines) + "\n}\n"
    return {
        "draft": draft,
        "changes": changes,
        "pairs": normalized_pairs,
        "kept_count": kept_count,
        "declaration_count": len(palette.declarations),
        "variable_count": len(palette.order),
    }
