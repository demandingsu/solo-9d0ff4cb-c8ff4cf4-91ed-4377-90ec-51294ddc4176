"""配色求解。

约束：
- 每个字母固定一种颜色，不同字母必须用不同颜色（双射的一部分）；
- 只允许使用工人给出的可用色（最多 7 种）；
- 颜色种类少于字母种类 -> 无方案。

拆行模型：
方案给每个字母规定颜色。对某只袖片，从第 1 行起逐行核对实织颜色，
一旦某行不符，其后的行无论如何都要拆掉，因此该袖片拆行数 =
有效行数 - 最长连续匹配前缀长度，即“从末尾拆掉几行”。
"""
from itertools import permutations

MAX_COLORS = 7


def find_best(chart_letters, progress, palette):
    """枚举所有合法配色，返回总拆行最少的方案。

    参数
    ----
    chart_letters: list[str]，按行号升序的字母图。
    progress: dict[int, list[str]]，piece_id -> 各有效行实织颜色（行号升序）。
    palette: list[str]，可用颜色。

    返回
    ----
    dict 或 None：
      {mapping, palette, costs: {piece_id: 拆行数}, total_cost}
      颜色不够或无字母时返回 None。
    """
    letters = sorted(set(chart_letters))
    colors = sorted(dict.fromkeys(palette))  # 去重并保序，再排序保证确定性
    if not letters or len(colors) < len(letters) or len(colors) > MAX_COLORS:
        return None

    best = None
    # 颜色与字母都已排序，permutations 按字典序产出，平局结果稳定。
    for chosen in permutations(colors, len(letters)):
        mapping = dict(zip(letters, chosen))
        costs = {
            piece_id: _rip_cost(chart_letters, knitted, mapping)
            for piece_id, knitted in progress.items()
        }
        total = sum(costs.values())
        key = (total, chosen)
        if best is None or key < best[0]:
            best = (key, {
                "mapping": mapping,
                "palette": colors,
                "costs": costs,
                "total_cost": total,
            })
    return best[1]


def _rip_cost(chart_letters, knitted, mapping):
    """返回该袖片在给定配色下需从末尾拆掉的行数。"""
    matched = 0
    for letter, color in zip(chart_letters, knitted):
        if mapping.get(letter) == color:
            matched += 1
        else:
            break
    return len(knitted) - matched
