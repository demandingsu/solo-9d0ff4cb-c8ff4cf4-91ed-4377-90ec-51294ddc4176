"""字母图加长：花带整段重复（纯逻辑，可独立测试）。

业务规则（对应加长需求）：

- 以当前共用字母图 ``chart_letters``（按行号升序，下标 0 对应第 1 行）
  作为本次加长的“原图”。
- 最多选择两段互不重叠的连续花带；每段用原图行号 ``[start, end]``
  （含端点，从 1 开始）描述，并给出 ``cap`` = 最多能多织几遍（上界）。
- 实际加织遍数 ``r`` 满足 ``0 <= r <= cap``；每加织一遍，就把该段
  按原顺序完整复制一份，紧接在该段原块之后；多遍连续追加。
- 加长后总行数必须恰好等于 ``target_total``：
      target = N + Σ r_i * L_i，  L_i = end_i - start_i + 1。
- 插入点必须在两片袖片已织行之后：``progress_max`` 是两片有效实织行的
  最大行号 P。所选花带的结束行 b 必须满足 b >= P——这样最早出现的
  新增行落在新行号 b+1 >= P+1，原图第 1..P 行的行号与字母完全不变，
  已登记实织行（按行号 JOIN 字母图）不会错位。
- 凑不齐（目标无法由各段长度与遍数上限恰好组成）时返回
  ``ok=False`` 与中文原因，调用方不得改动原图。
"""
from dataclasses import dataclass, field

MAX_REPEAT_CAP = 200
MAX_TARGET_ROWS = 10000
SEGMENT_MARKS = ("①", "②")


class ExtensionFormError(ValueError):
    """表单输入本身无法解析（缺参数、不是整数、越界等）。"""


@dataclass
class BandSpec:
    slot: int          # 1 或 2（表单中的段序号）
    start: int         # 原图起始行号（1-based，含）
    end: int           # 原图结束行号（1-based，含）
    cap: int           # 最多多织几遍


@dataclass
class PlanResult:
    ok: bool
    reason: str = ""
    code: str = ""
    target: int = 0
    base_length: int = 0
    new_length: int = 0
    progress_max: int = 0
    bands: list = field(default_factory=list)
    rows: list = field(default_factory=list)


def _parse_int(raw, label, *, minimum=None, maximum=None):
    text = "" if raw is None else str(raw).strip()
    if text == "":
        raise ExtensionFormError(f"请填写{label}。")
    try:
        value = int(text)
    except (TypeError, ValueError):
        raise ExtensionFormError(f"{label}必须是整数，当前填写为“{text}”。")
    if minimum is not None and value < minimum:
        raise ExtensionFormError(f"{label}不能小于 {minimum}。")
    if maximum is not None and value > maximum:
        raise ExtensionFormError(f"{label}不能大于 {maximum}。")
    return value


def parse_extension_form(form):
    """从加长表单解析 ``(target_total, [BandSpec, ...])``。

    每段是否使用以起止行是否填写为准：某段起止行均留空即视为未使用
    （网页上遍数框可能带默认值并随表单提交）；至少要选一段。
    接受少量字段名别名，方便不同入口/旧测试直接提交。
    """
    def get(*names):
        for name in names:
            value = form.get(name)
            if value is not None and str(value).strip() != "":
                return value
        return ""

    target = _parse_int(
        get("target_total", "target_rows", "target", "total_rows"),
        "目标总行数", minimum=1, maximum=MAX_TARGET_ROWS)

    bands = []
    for slot in (1, 2):
        prefix = f"band{slot}"
        start_raw = get(f"{prefix}_start", f"b{slot}_start", f"seg{slot}_start",
                        f"band_{slot}_start")
        end_raw = get(f"{prefix}_end", f"b{slot}_end", f"seg{slot}_end",
                      f"band_{slot}_end")
        cap_raw = get(f"{prefix}_max", f"{prefix}_times", f"{prefix}_repeat",
                      f"b{slot}_max", f"seg{slot}_max")
        # 一段是否使用以“起止行”为准：网页上遍数框可能带默认值并随表单提交，
        # 不能因为 cap 非空就认为该段已选。
        if start_raw == "" and end_raw == "":
            continue  # 该段未使用
        start = _parse_int(start_raw, f"花带{SEGMENT_MARKS[slot - 1]}起始行",
                           minimum=1)
        end = _parse_int(end_raw, f"花带{SEGMENT_MARKS[slot - 1]}结束行",
                         minimum=1)
        cap = _parse_int(cap_raw if cap_raw != "" else "0",
                         f"花带{SEGMENT_MARKS[slot - 1]}最多多织遍数",
                         minimum=0, maximum=MAX_REPEAT_CAP)
        bands.append(BandSpec(slot=slot, start=start, end=end, cap=cap))

    if not bands:
        raise ExtensionFormError("请至少选择一段花带（填写起始行、结束行和最多多织遍数）。")
    return target, bands


def _failure(code, reason, **extra):
    data = {"ok": False, "code": code, "reason": reason}
    data.update(extra)
    return data


def plan_extension(chart_letters, bands, target_total, progress_max=0):
    """计算加长方案。

    参数
    ----
    chart_letters: list[str]，当前共用字母图按行号升序的字母（原图）。
    bands: list[BandSpec]，1~2 段；可不按 slot 顺序，函数内部按行号排序。
    target_total: int，加长后目标总行数。
    progress_max: int，改图生效时两片有效实织行的最大行号 P。

    返回 dict：
      失败 ``{ok: False, code, reason}``（不产生任何新图数据）；
      成功 ``{ok: True, target, base_length, new_length, progress_max,
             bands: [...每段实际遍数...], rows: [...带标注的新图行...]}``。
    """
    n = len(chart_letters)
    p = max(0, int(progress_max or 0))
    target = int(target_total)

    if target < 1:
        return _failure("bad_target", "目标总行数必须是正整数。",
                        base_length=n, progress_max=p)
    if target <= n:
        return _failure(
            "target_not_growth",
            f"当前字母图已有 {n} 行，加长要求的目标总行数 {target} 不大于原图行数；"
            "请填写比原图更长的目标总行数。",
            base_length=n, progress_max=p)

    # ---- 花带结构校验 -------------------------------------------------
    normalized = []
    for band in bands:
        if not isinstance(band, BandSpec):
            band = BandSpec(**band) if isinstance(band, dict) else band
        if band.start < 1 or band.end > n or band.start > band.end:
            return _failure(
                "band_range",
                f"花带{SEGMENT_MARKS[band.slot - 1] if 1 <= band.slot <= 2 else ''}"
                f"的行范围（第 {band.start}–{band.end} 行）超出原图 1–{n} 行或起止颠倒，"
                "请重新选择。",
                base_length=n, progress_max=p)
        if band.cap < 0 or band.cap > MAX_REPEAT_CAP:
            return _failure(
                "band_cap",
                f"花带{SEGMENT_MARKS[band.slot - 1]}最多多织遍数须在 0–{MAX_REPEAT_CAP} 之间。",
                base_length=n, progress_max=p)
        normalized.append(band)

    ordered = sorted(normalized, key=lambda b: (b.start, b.end))
    for prev, cur in zip(ordered, ordered[1:]):
        if cur.start <= prev.end:
            return _failure(
                "overlap",
                f"两段花带互不重叠：花带{SEGMENT_MARKS[prev.slot - 1]}（第 {prev.start}–{prev.end} 行）"
                f"与花带{SEGMENT_MARKS[cur.slot - 1]}（第 {cur.start}–{cur.end} 行）相交，"
                "请选择互不重叠的两段。",
                base_length=n, progress_max=p)

    # ---- 插入点安全：每段插入边界（该段结束行之后）必须在已织行之后 ----
    for band in ordered:
        if band.end < p:
            return _failure(
                "insertion_too_early",
                f"改图生效时两片袖片最多已织到第 {p} 行；花带"
                f"{SEGMENT_MARKS[band.slot - 1]}为原第 {band.start}–{band.end} 行，"
                f"其重复块的插入点在第 {band.end} 行之后，早于已织进度。"
                "在此插入会使已登记行的行号与字母错位；请改选结束行不早于第 "
                f"{p} 行的花带，或待织过该位置后再加长。原图保持不变。",
                base_length=n, progress_max=p)

    lengths = [b.end - b.start + 1 for b in ordered]
    caps = [b.cap for b in ordered]
    need = target - n

    # ---- 凑方程：need = Σ r_i * L_i, 0 <= r_i <= cap_i ---------------
    repeats = _solve_repeats(lengths, caps, need)
    if repeats is None:
        max_added = sum(L * k for L, k in zip(lengths, caps))
        if max_added < need:
            reason = (
                f"凑不齐目标行数：原图 {n} 行，目标 {target} 行，需新增 {need} 行；"
                + "、".join(
                    f"花带{SEGMENT_MARKS[b.slot - 1]}每遍 {L} 行、上限 {k} 遍"
                    f"（最多加 {L * k} 行）"
                    for b, L, k in zip(ordered, lengths, caps))
                + f"，两段按上限合计最多新增 {max_added} 行，仍差 {need - max_added} 行。"
                "请增大目标或提高某段的最多遍数。原图保持不变。")
        else:
            detail = "、".join(
                f"花带{SEGMENT_MARKS[b.slot - 1]}长 {L} 行、上限 {k} 遍"
                for b, L, k in zip(ordered, lengths, caps))
            reason = (
                f"凑不齐目标行数：需新增 {need} 行，但无法用 {detail} 的整段倍数"
                "在各自上限内恰好凑出（各遍长度的组合有整除/余数缺口）。"
                "请调整目标总行数或某段的最多遍数。原图保持不变。")
        return _failure("cannot_make", reason, base_length=n, progress_max=p)

    # ---- 按“整段原序重复、接在该段后面”构造新图并打标注 ---------------
    rows = []
    pos = 1  # 下一个待输出的原图行号（1-based）
    for band, r in zip(ordered, repeats):
        # 该段之前未被任何花带覆盖的原图行，原样输出。
        for no in range(pos, band.start):
            rows.append({"row_no": len(rows) + 1, "letter": chart_letters[no - 1],
                         "band": None, "copy": 0})
        # 花带原块（第 0 份）。
        for no in range(band.start, band.end + 1):
            rows.append({"row_no": len(rows) + 1, "letter": chart_letters[no - 1],
                         "band": band.slot, "copy": 0})
        # 追加 r 份完整复制。
        for copy in range(1, r + 1):
            for no in range(band.start, band.end + 1):
                rows.append({"row_no": len(rows) + 1, "letter": chart_letters[no - 1],
                             "band": band.slot, "copy": copy})
        pos = band.end + 1
    for no in range(pos, n + 1):
        rows.append({"row_no": len(rows) + 1, "letter": chart_letters[no - 1],
                     "band": None, "copy": 0})

    new_length = len(rows)
    if new_length != target:  # 理论上由方程保证，防御性校验。
        return _failure("internal",
                       f"内部计算行数 {new_length} 与目标 {target} 不一致，已中止，原图不变。",
                       base_length=n, progress_max=p)

    band_views = []
    for band, r, L in zip(ordered, repeats, lengths):
        band_views.append({
            "slot": band.slot,
            "mark": SEGMENT_MARKS[band.slot - 1],
            "start": band.start,
            "end": band.end,
            "letters": [chart_letters[no - 1] for no in range(band.start, band.end + 1)],
            "length": L,
            "cap": band.cap,
            "repeats": r,
            "added": r * L,
        })

    return {
        "ok": True,
        "code": "ok",
        "reason": "",
        "target": target,
        "base_length": n,
        "new_length": new_length,
        "progress_max": p,
        "bands": band_views,
        "rows": rows,
    }


def _solve_repeats(lengths, caps, need):
    """求 r_i ∈ [0, cap_i] 使 Σ r_i*L_i = need。

    确定性规则：按段在图中的先后，r1 从 0 起升序、r2 从 0 起升序，
    返回第一个可行向量（字典序最小）。这样同一输入永远得到同一方案，
    页面标注与自测可复现。
    """
    if len(lengths) == 1:
        L, k = lengths[0], caps[0]
        if need % L != 0:
            return None
        r = need // L
        if 0 <= r <= k:
            return [r]
        return None

    L1, L2 = lengths
    k1, k2 = caps
    for r1 in range(k1 + 1):
        rest = need - r1 * L1
        if rest < 0:
            break
        if rest % L2 == 0:
            r2 = rest // L2
            if 0 <= r2 <= k2:
                return [r1, r2]
    return None


def annotation_label(entry):
    """新图某一行的加长标注短文本（用于表格单元格）。"""
    slot = entry.get("band")
    if slot is None:
        return ""
    mark = SEGMENT_MARKS[slot - 1] if 1 <= slot <= 2 else str(slot)
    copy = entry.get("copy", 0)
    return f"带{mark}原" if copy == 0 else f"带{mark}+{copy}"


def cell_class(entry):
    """新图某一行单元格的 CSS 类，用于按花带/复制遍数着色。"""
    slot = entry.get("band")
    if slot is None:
        return ""
    kind = "origin" if entry.get("copy", 0) == 0 else "repeat"
    return f"ext-seg{slot}-{kind}"
