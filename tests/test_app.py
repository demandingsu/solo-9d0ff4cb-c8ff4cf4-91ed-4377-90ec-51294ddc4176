"""端到端自测：Flask 测试客户端 + 临时 SQLite 库。

覆盖交付要求中的两类重点：
1) 两片线色冲突时的最少拆行求解；
2) 试算之后补记进度，再采用时的核对逻辑（仍最少且不多拆才生效）。
另含：颜色不够无方案、采用核对失败出新方案且原配色照旧、拆线确认软删除。
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from app.db import get_db
from app.repository import latest_scheme, solve_current
from app.seed import seed_db
from app.solver import find_best


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        self.app = create_app({"DATABASE": self.db_path, "TESTING": True,
                               "SECRET_KEY": "test"})
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.db = get_db()
        seed_db(self.db)
        self.db.commit()
        self.left_id = self.db.execute(
            "SELECT id FROM pieces ORDER BY id LIMIT 1 OFFSET 0").fetchone()["id"]
        self.right_id = self.db.execute(
            "SELECT id FROM pieces ORDER BY id LIMIT 1 OFFSET 1").fetchone()["id"]

    def tearDown(self):
        self.ctx.pop()
        self.tmp.cleanup()

    def trial_now(self):
        resp = self.client.post("/trial", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        return latest_scheme(get_db(), "trial")

    def adopt_now(self):
        return self.client.post("/adopt", follow_redirects=True)

    def add_row(self, piece_id, color):
        return self.client.post(
            "/rows", data={"piece_id": piece_id, "color": color},
            follow_redirects=True)

    def active_count(self, piece_id):
        return self.db.execute(
            "SELECT COUNT(*) c FROM rows WHERE piece_id=? AND ripped=0",
            (piece_id,)).fetchone()["c"]


class TestSolverUnit(unittest.TestCase):
    def test_prefix_rip_cost(self):
        # 第 2 行起不匹配：拆掉末尾 2 行。
        result = find_best(
            ["A", "B", "C"],
            {1: ["红", "黑", "米"]},
            ["红", "蓝", "绿"])
        self.assertEqual(result["costs"][1], 2)

    def test_no_solution_when_colors_insufficient(self):
        self.assertIsNone(find_best(["A", "B", "C"], {1: []}, ["红", "黑"]))

    def test_more_than_seven_colors_rejected(self):
        self.assertIsNone(find_best(["A"], {1: []}, list("一二三四五六七八")))


class TestColorConflict(BaseCase):
    """样例本身就是两片冲突：左袖第3行米、右袖第3行蓝，但字母同为 C。"""

    def test_min_total_rip_on_conflict(self):
        result = solve_current(self.db)
        self.assertIsNotNone(result)
        # 最优：A=红、B=黑、C=蓝 -> 左袖拆第3、4行(2行)，右袖全匹配(0行)，合计2
        self.assertEqual(result["mapping"], {"A": "红", "B": "黑", "C": "蓝"})
        self.assertEqual(result["costs"][self.left_id], 2)
        self.assertEqual(result["costs"][self.right_id], 0)
        self.assertEqual(result["total_cost"], 2)

    def test_trial_and_immediate_adopt_succeeds(self):
        self.trial_now()
        resp = self.adopt_now()
        self.assertIn("已采用", resp.get_data(as_text=True))
        adopted = latest_scheme(self.db, "adopted")
        self.assertIsNotNone(adopted)
        self.assertEqual(adopted["total_cost"], 2)

    def test_insufficient_palette_no_solution(self):
        resp = self.client.post(
            "/palette", data={"colors": "红,黑"}, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        resp = self.client.post("/trial", follow_redirects=True)
        self.assertIn("无可行配色方案", resp.get_data(as_text=True))
        self.assertIsNone(latest_scheme(self.db, "trial"))


class TestProgressAfterTrial(BaseCase):
    """试算后补记进度：采用核对必须按当前进度重新判定。"""

    def test_new_knit_keeps_trial_optimal_adopt_ok(self):
        # 样例试算：C=蓝，左2/右0。
        trial = self.trial_now()
        self.assertEqual(trial["total_cost"], 2)
        # 仅给右袖补第6行（字母 C），按试算配色织蓝：右袖仍是全匹配，
        # 两片拆行数都不增加，方案也仍是最少 -> 核对通过并采用。
        self.add_row(self.right_id, "蓝")
        resp = self.adopt_now()
        self.assertIn("核对通过", resp.get_data(as_text=True))
        adopted = latest_scheme(self.db, "adopted")
        self.assertEqual(json.loads(adopted["mapping"]),
                         {"A": "红", "B": "黑", "C": "蓝"})
        self.assertEqual(adopted["cost_left"], 2)
        self.assertEqual(adopted["cost_right"], 0)

    def test_new_knit_makes_trial_worse_rejected_with_new_offer(self):
        # 试算时：C=蓝，左2/右0（C=米的方案总拆3行，更差）。
        self.trial_now()
        # 左袖补记第5行(B=黑)、第6行(C=米)。此后：
        #   C=蓝：左袖第3行起不匹配，拆4行；右袖0行 -> 总4，且左袖比试算时多拆；
        #   C=米：左袖6行全匹配拆0行；右袖第3行起不匹配拆3行 -> 总3（新最优）。
        self.add_row(self.left_id, "黑")
        self.add_row(self.left_id, "米")
        resp = self.adopt_now()
        text = resp.get_data(as_text=True)
        self.assertIn("原配色照旧", text)
        # 未产生采用方案；试算表被替换为新方案（配色翻转到 C=米）。
        self.assertIsNone(latest_scheme(self.db, "adopted"))
        new_trial = latest_scheme(self.db, "trial")
        self.assertEqual(json.loads(new_trial["mapping"])["C"], "米")
        self.assertEqual(new_trial["total_cost"], 3)
        # 核对日志同时记录“不再最少”和“某片多拆”两类原因。
        log = self.db.execute(
            "SELECT * FROM adoption_logs ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(log["result"], "rejected")
        self.assertIn("多拆", log["reason"])
        self.assertIn("不是最少", log["reason"])

    def test_shrink_palette_at_adopt_gives_no_solution_keeps_old(self):
        self.trial_now()
        # 先采用一套，再把可用色缩到 2 种（字母有 3 个）。
        self.adopt_now()
        self.client.post("/palette", data={"colors": "红,黑"},
                         follow_redirects=True)
        resp = self.adopt_now()
        self.assertIn("无可行方案", resp.get_data(as_text=True))
        # 原采用方案照旧。
        adopted = latest_scheme(self.db, "adopted")
        self.assertIsNotNone(adopted)
        self.assertEqual(len(json.loads(adopted["mapping"])), 3)


class TestRipConfirm(BaseCase):
    def test_rip_soft_deletes_tail_and_keeps_history(self):
        self.trial_now()
        self.adopt_now()
        before = self.active_count(self.left_id)
        total_before = self.db.execute(
            "SELECT COUNT(*) c FROM rows WHERE piece_id=?",
            (self.left_id,)).fetchone()["c"]
        resp = self.client.post(
            "/rip/confirm", data={"piece_id": self.left_id},
            follow_redirects=True)
        self.assertIn("已确认拆掉末尾 2 行", resp.get_data(as_text=True))
        self.assertEqual(self.active_count(self.left_id), before - 2)
        # 物理记录一条不少，只是 ripped=1；rip_logs 留痕。
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) c FROM rows WHERE piece_id=?",
                            (self.left_id,)).fetchone()["c"], total_before)
        self.assertEqual(
            self.db.execute(
                "SELECT COUNT(*) c FROM rip_logs WHERE piece_id=?",
                (self.left_id,)).fetchone()["c"], 2)
        # 拆掉后重新求解，左袖剩余两行与方案完全匹配，拆行归零。
        result = solve_current(self.db)
        self.assertEqual(result["costs"][self.left_id], 0)

    def test_rip_requires_adopted_scheme(self):
        resp = self.client.post(
            "/rip/confirm", data={"piece_id": self.left_id},
            follow_redirects=True)
        self.assertIn("还没有采用的配色方案", resp.get_data(as_text=True))

    def test_invalid_piece_param_does_not_crash(self):
        resp = self.client.post(
            "/rows", data={"piece_id": "abc", "color": "红"},
            follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("袖片参数无效", resp.get_data(as_text=True))
        resp = self.client.post(
            "/rip/confirm", data={"piece_id": "999"},
            follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("袖片不存在", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
