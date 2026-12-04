"""页面与求解器之间的数据装配。"""
import json

from .solver import find_best


def load_chart(db):
    return [(r["row_no"], r["letter"])
            for r in db.execute("SELECT row_no, letter FROM chart ORDER BY row_no")]


def load_pieces(db):
    return db.execute("SELECT id, name FROM pieces ORDER BY id").fetchall()


def load_palette(db):
    return [r["color"] for r in db.execute("SELECT color FROM palette ORDER BY id")]


def load_active_rows(db):
    """返回 {piece_id: [{row_no, letter, color}...]}，只含未拆行。"""
    rows = db.execute(
        """
        SELECT r.piece_id AS piece_id, r.row_no AS row_no, r.color AS color,
               c.letter AS letter
          FROM rows r
          JOIN chart c ON c.row_no = r.row_no
         WHERE r.ripped = 0
         ORDER BY r.piece_id, r.row_no
        """
    ).fetchall()
    out = {}
    for row in rows:
        out.setdefault(row["piece_id"], []).append(dict(row))
    return out


def latest_scheme(db, kind):
    return db.execute(
        "SELECT * FROM schemes WHERE kind=? AND status='active' "
        "ORDER BY id DESC LIMIT 1", (kind,)).fetchone()


def solve_current(db, palette=None):
    """按当前有效进度与（可选自定义）可用色试算。"""
    if palette is None:
        palette = load_palette(db)
    chart = load_chart(db)
    chart_letters = [letter for _, letter in chart]
    active = load_active_rows(db)
    progress = {
        piece["id"]: [r["color"] for r in active.get(piece["id"], [])]
        for piece in load_pieces(db)
    }
    result = find_best(chart_letters, progress, palette)
    if result is None:
        return None
    result["piece_names"] = {
        piece["id"]: piece["name"] for piece in load_pieces(db)
    }
    return result


def insert_scheme(db, kind, result):
    pieces = load_pieces(db)
    left_id = pieces[0]["id"]
    right_id = pieces[1]["id"]
    db.execute(
        "UPDATE schemes SET status='superseded' WHERE kind=? AND status='active'",
        (kind,))
    cur = db.execute(
        """INSERT INTO schemes(kind, status, mapping, palette,
                               cost_left, cost_right, total_cost)
           VALUES (?, 'active', ?, ?, ?, ?, ?)""",
        (kind, json.dumps(result["mapping"], ensure_ascii=False),
         json.dumps(result["palette"], ensure_ascii=False),
         result["costs"].get(left_id, 0), result["costs"].get(right_id, 0),
         result["total_cost"]),
    )
    return cur.lastrowid


def insert_extension(db, plan):
    """写入一条加长记录，返回新记录 id。plan 为 extension.plan_extension 成功结果。"""
    cur = db.execute(
        """INSERT INTO chart_extensions
               (target_total, base_length, new_length, progress_max, detail)
           VALUES (?, ?, ?, ?, ?)""",
        (plan["target"], plan["base_length"], plan["new_length"],
         plan.get("progress_max", 0),
         json.dumps({
             "target": plan["target"],
             "base_length": plan["base_length"],
             "new_length": plan["new_length"],
             "progress_max": plan.get("progress_max", 0),
             "bands": plan["bands"],
             "rows": plan["rows"],
         }, ensure_ascii=False)),
    )
    return cur.lastrowid


def _parse_extension_row(row):
    if row is None:
        return None
    data = dict(row)
    data["detail"] = json.loads(row["detail"])
    return data


def latest_extension(db):
    return _parse_extension_row(db.execute(
        "SELECT * FROM chart_extensions ORDER BY id DESC LIMIT 1").fetchone())


def list_extensions(db, limit=8):
    return [_parse_extension_row(r) for r in db.execute(
        "SELECT * FROM chart_extensions ORDER BY id DESC LIMIT ?", (limit,))]
