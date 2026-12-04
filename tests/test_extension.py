"""字母图加长功能的端到端自测。

覆盖交付要求中的三条主线：
1) 两段互不重叠花带的组合凑行（唯一解与多解确定性）；
2) 凑不齐（上限不足 / 整除缺口）时说明原因且保留原图；
3) 加长与登记交错：改图按生效时实织进度校验插入点；旧登记页的下一行
   号/字母已变时提示刷新再登记，实织进度照旧。
另含：重叠/越界/插入点过早拒绝、无快照旧提交兼容、重置清加长记录。
"""
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from app.db import get_db
from app.extension import BandSpec, parse_extension_form, plan_extension
from app.repository import (latest_extension, list_extensions,
                           load_active_rows, load_chart)
from app.seed import seed_db


SEED_CHART = ["A", "B", "C", "A", "B", "C"]


class ExtensionBaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test_ext.db")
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

    def extend(self, **data):
        return self.client.post("/chart/extend", data=data,
                                follow_redirects=True)

    def get_index(self):
        return self.client.get("/", follow_redirects=True).get_data(as_text=True)

    def chart_letters(self):
        return [letter for _, letter in load_chart(self.db)]

    def extension_count(self):
        return self.db.execute(
            "SELECT COUNT(*) c FROM chart_extensions").fetchone()["c"]

    def active_count(self, piece_id):
        return self.db.execute(
            "SELECT COUNT(*) c FROM rows WHERE piece_id=? AND ripped=0",
            (piece_id,)).fetchone()["c"]

    def row_form_snapshot(self, html, piece_id):
        """从首页 HTML 中提取指定袖片登记表单里的下一行快照。"""
        for block in re.findall(r'<form[^>]*action="/rows"[^>]*>(.*?)</form>',
                                html, re.S):
            if f'name="piece_id" value="{piece_id}"' in block:
                def val(name):
                    m = re.search(r'name="%s"\s+value="([^"]*)"' % name, block)
                    return m.group(1) if m else None
                return val("snapshot_next_no"), val("snapshot_next_letter")
        raise AssertionError(f"未找到袖片 {piece_id} 的登记表单")

    def register(self, piece_id, color, snapshot=None):
        data = {"piece_id": piece_id, "color": color}
        if snapshot is not None:
            no, letter = snapshot
            data["snapshot_next_no"] = no
            data["snapshot_next_letter"] = letter or ""
        return self.client.post("/rows", data=data, follow_redirects=True)


class TestPlannerUnit(unittest.TestCase):
    def test_two_band_unique_combo(self):
        # 花带①[4,5]=A B（长2，上限1），花带②[6,6]=C（长1，上限1），
        # 目标 9 -> 需净增 3：2*r1 + 1*r2 = 3，上限内唯一解 (1,1)。
        plan = plan_extension(
            SEED_CHART,
            [BandSpec(1, 4, 5, 1), BandSpec(2, 6, 6, 1)],
            9, progress_max=5)
        self.assertTrue(plan["ok"], plan.get("reason"))
        self.assertEqual("".join(r["letter"] for r in plan["rows"]),
                         "ABCABABCC")
        self.assertEqual([b["repeats"] for b in plan["bands"]], [1, 1])
        self.assertEqual([b["added"] for b in plan["bands"]], [2, 1])
        # 前 5 行与原图完全一致（插入点在两片已织行之后）。
        self.assertEqual([r["letter"] for r in plan["rows"][:5]],
                         SEED_CHART[:5])
        tags = [(r["band"], r["copy"]) for r in plan["rows"]]
        self.assertEqual(tags, [
            (None, 0), (None, 0), (None, 0),
            (1, 0), (1, 0), (1, 1), (1, 1),
            (2, 0), (2, 1)])

    def test_two_single_row_bands_full_combo(self):
        # [5,5]=B 与 [6,6]=C 各长 1、上限 2，目标 10 -> 净增 4 -> (2,2) 唯一。
        plan = plan_extension(
            SEED_CHART,
            [BandSpec(2, 6, 6, 2), BandSpec(1, 5, 5, 2)],
            10, progress_max=5)  # 故意乱序传入，内部按行号排序
        self.assertTrue(plan["ok"], plan.get("reason"))
        self.assertEqual("".join(r["letter"] for r in plan["rows"]),
                         "ABCABBBCCC")
        self.assertEqual([(b["slot"], b["repeats"]) for b in plan["bands"]],
                         [(1, 2), (2, 2)])

    def test_lexicographic_min_when_multiple_solutions(self):
        # need=3，L1=2 cap2、L2=1 cap3：解有 (0,3) 与 (1,1)，
        # 确定性规则取字典序最小 (0,3)。
        plan = plan_extension(
            SEED_CHART,
            [BandSpec(1, 4, 5, 2), BandSpec(2, 6, 6, 3)],
            9, progress_max=5)
        self.assertTrue(plan["ok"])
        self.assertEqual([b["repeats"] for b in plan["bands"]], [0, 3])
        self.assertEqual(plan["new_length"], 9)

    def test_cannot_make_when_cap_too_small(self):
        # 单段 [5,6] 长 2、上限 1，最多新增 2；目标 10 需新增 4。
        plan = plan_extension(
            SEED_CHART, [BandSpec(1, 5, 6, 1)], 10, progress_max=5)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["code"], "cannot_make")
        self.assertIn("凑不齐", plan["reason"])
        self.assertIn("仍差 2 行", plan["reason"])
        self.assertIn("原图保持不变", plan["reason"])

    def test_cannot_make_modulo_gap(self):
        # 单段长 2，需新增 3：不是 2 的整数倍。
        plan = plan_extension(
            SEED_CHART, [BandSpec(1, 5, 6, 5)], 9, progress_max=5)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["code"], "cannot_make")
        self.assertIn("整除", plan["reason"])

    def test_insertion_before_knitted_progress_rejected(self):
        # 样例两片最大已织到第 5 行；花带 [1,2] 末端 2 < 5。
        plan = plan_extension(
            SEED_CHART, [BandSpec(1, 1, 2, 3)], 10, progress_max=5)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["code"], "insertion_too_early")
        self.assertIn("第 5 行", plan["reason"])
        self.assertIn("插入点", plan["reason"])

    def test_band_end_equal_progress_is_allowed(self):
        # 花带末端正好等于最大已织行号：重复块从下一行开始，前缀不错位。
        plan = plan_extension(
            SEED_CHART, [BandSpec(1, 5, 5, 2)], 8, progress_max=5)
        self.assertTrue(plan["ok"], plan.get("reason"))
        self.assertEqual("".join(r["letter"] for r in plan["rows"]),
                         "ABCABBBC")

    def test_overlap_rejected(self):
        plan = plan_extension(
            SEED_CHART,
            [BandSpec(1, 4, 5, 2), BandSpec(2, 5, 6, 2)],
            12, progress_max=5)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["code"], "overlap")

    def test_bad_range_and_non_growth_target(self):
        self.assertEqual(
            plan_extension(SEED_CHART, [BandSpec(1, 5, 8, 1)], 10, 5)["code"],
            "band_range")
        self.assertEqual(
            plan_extension(SEED_CHART, [BandSpec(1, 6, 5, 1)], 10, 5)["code"],
            "band_range")
        self.assertEqual(
            plan_extension(SEED_CHART, [BandSpec(1, 5, 6, 2)], 6, 5)["code"],
            "target_not_growth")
        self.assertEqual(
            plan_extension(SEED_CHART, [BandSpec(1, 5, 6, 2)], 0, 5)["code"],
            "bad_target")

    def test_parse_form_optional_second_slot_and_aliases(self):
        target, bands = parse_extension_form({
            "target_rows": "9",
            "band1_start": "4", "band1_end": "5", "band1_max": "1",
            "band2_start": "", "band2_end": "", "band2_max": "",
        })
        self.assertEqual(target, 9)
        self.assertEqual(len(bands), 1)
        self.assertEqual((bands[0].start, bands[0].end, bands[0].cap),
                         (4, 5, 1))
        # 别名 b1_* 也能识别。
        target2, bands2 = parse_extension_form({
            "target_total": "10",
            "b1_start": "5", "b1_end": "6", "b1_max": "2",
        })
        self.assertEqual((target2, bands2[0].start), (10, 5))

    def test_parse_form_ignores_default_cap_of_unused_second_slot(self):
        # 真实网页表单会把花带②的默认遍数 2 一并提交，但起止行为空：
        # 第二段必须被视为未使用，而不是报“请填写起始行”。
        target, bands = parse_extension_form({
            "target_total": "8",
            "band1_start": "5", "band1_end": "5", "band1_max": "2",
            "band2_start": "", "band2_end": "", "band2_max": "2",
        })
        self.assertEqual(target, 8)
        self.assertEqual(len(bands), 1)
        self.assertEqual(bands[0].slot, 1)

    def test_parse_form_partial_second_slot_still_errors(self):
        from app.extension import ExtensionFormError
        with self.assertRaises(ExtensionFormError):
            parse_extension_form({
                "target_total": "9",
                "band1_start": "4", "band1_end": "5", "band1_max": "1",
                "band2_start": "6", "band2_end": "", "band2_max": "2",
            })

    def test_parse_form_requires_band_and_integer(self):
        from app.extension import ExtensionFormError
        with self.assertRaises(ExtensionFormError):
            parse_extension_form({"target_total": "9"})
        with self.assertRaises(ExtensionFormError):
            parse_extension_form({
                "target_total": "abc",
                "band1_start": "1", "band1_end": "2", "band1_max": "1"})


class TestExtensionHttpFlow(ExtensionBaseCase):
    COMBO = {
        "target_total": "9",
        "band1_start": "4", "band1_end": "5", "band1_max": "1",
        "band2_start": "6", "band2_end": "6", "band2_max": "1",
    }

    def test_homepage_has_extension_entry(self):
        html = self.get_index()
        self.assertIn("字母图加长入口", html)
        self.assertIn('action="/chart/extend"', html)
        self.assertIn("目标总行数", html)
        self.assertIn("最多多织几遍", html)

    def test_alternative_extend_path_alias(self):
        resp = self.client.post(
            "/extend",
            data={"target_total": "8",
                  "band1_start": "5", "band1_end": "5", "band1_max": "2"},
            follow_redirects=True)
        self.assertIn("已凑足目标 8 行", resp.get_data(as_text=True))
        self.assertEqual(self.chart_letters()[-3:], ["B", "B", "C"])

    def test_two_band_combo_updates_shared_chart_and_marks(self):
        resp = self.extend(**self.COMBO)
        text = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("已凑足目标 9 行", text)
        self.assertIn("花带①", text)
        self.assertIn("加织 1 遍", text)

        self.assertEqual(self.chart_letters(),
                         ["A", "B", "C", "A", "B", "A", "B", "C", "C"])
        self.assertEqual(self.extension_count(), 1)
        ext = latest_extension(self.db)
        self.assertEqual(ext["target_total"], 9)
        self.assertEqual(ext["base_length"], 6)
        self.assertEqual(ext["new_length"], 9)
        self.assertEqual([b["repeats"] for b in ext["detail"]["bands"]],
                         [1, 1])

        # 首页表格出现逐行标注与着色类名。
        html = self.get_index()
        self.assertIn("带①原", html)
        self.assertIn("带①+1", html)
        self.assertIn("带②原", html)
        self.assertIn("带②+1", html)
        self.assertIn("ext-seg1-repeat", html)
        self.assertIn("ext-seg2-repeat", html)
        self.assertIn("实际加织", html)

        # 已登记行按新图 JOIN 后字母保持原样（前缀稳定）。
        active = load_active_rows(self.db)
        self.assertEqual([r["letter"] for r in active[self.left_id]],
                         ["A", "B", "C", "A"])
        self.assertEqual([r["letter"] for r in active[self.right_id]],
                         ["A", "B", "C", "A", "B"])

        # 加长记录列表在页面上可见。
        self.assertEqual(len(list_extensions(self.db)), 1)

    def test_impossible_target_explains_and_keeps_original_chart(self):
        resp = self.extend(target_total="10",
                          band1_start="5", band1_end="6", band1_max="1")
        text = resp.get_data(as_text=True)
        self.assertIn("凑不齐", text)
        self.assertIn("原图保持不变", text)
        self.assertEqual(self.chart_letters(), SEED_CHART)
        self.assertEqual(self.extension_count(), 0)
        # 首页仍渲染原 6 行图，且没有任何实际重复标注（图例里的“带①+n”不算）。
        html = self.get_index()
        self.assertNotIn("带①+1", html)
        self.assertNotIn("带②+1", html)
        self.assertNotIn("mark-cell \">None<", html)
        self.assertIn("暂无加长记录", html)

    def test_overlapping_bands_rejected(self):
        resp = self.extend(target_total="12",
                          band1_start="4", band1_end="5", band1_max="2",
                          band2_start="5", band2_end="6", band2_max="2")
        self.assertIn("互不重叠", resp.get_data(as_text=True))
        self.assertEqual(self.chart_letters(), SEED_CHART)
        self.assertEqual(self.extension_count(), 0)

    def test_insertion_point_enforced_with_effect_time_progress(self):
        # 页面初始进度 P=5 时，花带[5,5]末端=5 本合规；
        # 但提交前右袖补登记第 6 行，生效时 P=6，该插入点已落在已织行之前。
        self.register(self.right_id, "C")  # 旧版无快照提交，登记第 6 行
        self.assertEqual(self.active_count(self.right_id), 6)
        resp = self.extend(target_total="8",
                           band1_start="5", band1_end="5", band1_max="2")
        text = resp.get_data(as_text=True)
        self.assertIn("插入点", text)
        self.assertIn("第 6 行", text)
        self.assertEqual(self.chart_letters(), SEED_CHART)
        self.assertEqual(self.extension_count(), 0)
        # 实织进度照旧（右袖仍 6 行）。
        self.assertEqual(self.active_count(self.right_id), 6)

    def test_stale_old_page_prompts_refresh_and_keeps_progress(self):
        old_html = self.get_index()
        old_no, old_letter = self.row_form_snapshot(old_html, self.right_id)
        self.assertEqual((old_no, old_letter), ("6", "C"))

        # 两段组合加长后，新图第 6 行是花带①的复制首行 A（旧页显示 C）。
        self.extend(**self.COMBO)
        self.assertEqual(self.chart_letters()[5], "A")

        before = self.active_count(self.right_id)
        resp = self.register(
            self.right_id, "红", snapshot=(old_no, old_letter))
        text = resp.get_data(as_text=True)
        self.assertIn("请刷新页面后再登记", text)
        self.assertIn("实织进度照旧", text)
        self.assertEqual(self.active_count(self.right_id), before)

        # 刷新后拿到新快照（第 6 行·字母 A），再登记成功。
        fresh_html = self.get_index()
        new_no, new_letter = self.row_form_snapshot(fresh_html, self.right_id)
        self.assertEqual((new_no, new_letter), ("6", "A"))
        ok = self.register(self.right_id, "红", snapshot=(new_no, new_letter))
        self.assertIn("已登记", ok.get_data(as_text=True))
        self.assertEqual(self.active_count(self.right_id), before + 1)
        active = load_active_rows(self.db)[self.right_id]
        self.assertEqual((active[-1]["row_no"], active[-1]["letter"],
                          active[-1]["color"]), (6, "A", "红"))

    def test_stale_next_number_after_other_registration(self):
        old_html = self.get_index()
        old_no, old_letter = self.row_form_snapshot(old_html, self.left_id)
        self.assertEqual((old_no, old_letter), ("5", "B"))

        # 另一个页面/流程先给左袖登记第 5 行（无快照的旧客户端行为）。
        self.register(self.left_id, "黑")
        self.assertEqual(self.active_count(self.left_id), 5)

        before = self.active_count(self.left_id)
        resp = self.register(
            self.left_id, "红", snapshot=(old_no, old_letter))
        text = resp.get_data(as_text=True)
        self.assertIn("下一行已变化", text)
        self.assertIn("当前应为第 6 行", text)
        self.assertEqual(self.active_count(self.left_id), before)

        # 刷新后快照变为第 6 行（字母 C），登记可成功。
        fresh = self.get_index()
        new_no, new_letter = self.row_form_snapshot(fresh, self.left_id)
        self.assertEqual((new_no, new_letter), ("6", "C"))
        resp = self.register(self.left_id, "红", snapshot=(new_no, new_letter))
        self.assertIn("已登记", resp.get_data(as_text=True))

    def test_registration_without_snapshot_remains_compatible(self):
        resp = self.register(self.left_id, "红")
        self.assertIn("第 5 行（字母 B）已登记：红",
                      resp.get_data(as_text=True))
        self.assertEqual(self.active_count(self.left_id), 5)

    def test_one_band_full_web_payload_with_unused_second_slot(self):
        # 模拟浏览器提交整张表单：花带②留空，但默认 max=2 仍随表单发送。
        resp = self.extend(
            target_total="8",
            band1_start="5", band1_end="5", band1_max="2",
            band2_start="", band2_end="", band2_max="2")
        text = resp.get_data(as_text=True)
        self.assertIn("已凑足目标 8 行", text)
        self.assertNotIn("请填写花带②起始行", text)
        self.assertEqual(self.chart_letters(),
                         ["A", "B", "C", "A", "B", "B", "B", "C"])
        ext = latest_extension(self.db)
        self.assertEqual(len(ext["detail"]["bands"]), 1)
        self.assertEqual(ext["detail"]["bands"][0]["repeats"], 2)

    def test_invalid_form_inputs_do_not_change_chart(self):
        resp = self.extend(target_total="notanumber",
                           band1_start="4", band1_end="5", band1_max="1")
        self.assertIn("目标总行数必须是整数", resp.get_data(as_text=True))
        self.assertEqual(self.chart_letters(), SEED_CHART)

        resp = self.extend(target_total="9",
                           band1_start="", band1_end="", band1_max="")
        self.assertIn("至少选择一段花带", resp.get_data(as_text=True))
        self.assertEqual(self.chart_letters(), SEED_CHART)

    def test_reset_clears_extension_records_and_restores_chart(self):
        self.extend(**self.COMBO)
        self.assertEqual(self.extension_count(), 1)
        resp = self.client.post("/reset", follow_redirects=True)
        self.assertIn("已重置为网页样例数据", resp.get_data(as_text=True))
        self.assertEqual(self.chart_letters(), SEED_CHART)
        self.assertEqual(self.extension_count(), 0)
        html = self.get_index()
        self.assertIn("暂无加长记录", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
