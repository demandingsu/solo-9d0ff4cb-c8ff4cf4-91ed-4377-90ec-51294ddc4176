"""网页样例数据。

字母图（两片共用）：
  行1 A, 行2 B, 行3 C, 行4 A, 行5 B, 行6 C
示例进度（左袖 4 行 / 右袖 5 行，第 3 行起两袖线色冲突）：
  左袖: 红 黑 米 红
  右袖: 红 黑 蓝 红 黑
可用色 5 种（红、黑、米、蓝、灰），字母只有 3 个，必有方案。
"""
from .db import get_db, init_db

CHART = [
    (1, "A"), (2, "B"), (3, "C"),
    (4, "A"), (5, "B"), (6, "C"),
]

PIECES = [("左袖片",), ("右袖片",)]

PALETTE = ["红", "黑", "米", "蓝", "灰"]

# (袖片序号 0=左 1=右, 行号, 颜色)
PROGRESS = [
    (0, 1, "红"), (0, 2, "黑"), (0, 3, "米"), (0, 4, "红"),
    (1, 1, "红"), (1, 2, "黑"), (1, 3, "蓝"), (1, 4, "红"), (1, 5, "黑"),
]


def seed_db(db):
    """向已确认清空/为空的库写入样例数据。"""
    db.executemany("INSERT INTO chart(row_no, letter) VALUES (?, ?)", CHART)
    db.executemany("INSERT INTO pieces(name) VALUES (?)", PIECES)
    db.executemany("INSERT INTO palette(color) VALUES (?)",
                   [(c,) for c in PALETTE])
    piece_ids = [r["id"] for r in db.execute(
        "SELECT id FROM pieces ORDER BY id").fetchall()]
    db.executemany(
        "INSERT INTO rows(piece_id, row_no, color) VALUES (?, ?, ?)",
        [(piece_ids[p], n, c) for p, n, c in PROGRESS],
    )


def seed_if_empty(app):
    """库为空时写入样例；已有数据（如拆掉的历史记录）则不动。"""
    init_db(app)
    with app.app_context():
        db = get_db()
        if db.execute("SELECT COUNT(*) AS c FROM chart").fetchone()["c"]:
            return False
        seed_db(db)
        db.commit()
        return True
