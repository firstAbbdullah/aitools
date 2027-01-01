import io

import curriculum_planner
import planner_exporters


def test_lessons_go_on_the_teaching_days_only():
    grid, overflow = curriculum_planner.distribute(["أ", "ب", "ج"], 2, 1, [0, 2])
    assert grid == [["أ", "", "ب", "", ""], ["ج", "", "", "", ""]] and overflow == 0
    grid, _ = curriculum_planner.distribute(["أ", "ب"], 2, 5, "1,3")
    assert grid == [["", "أ", "", "أ", ""], ["", "ب", "", "ب", ""]]


def test_lessons_spread_over_the_whole_term_with_a_review_after_each_unit():
    titles = [f"درس {i}" for i in range(13)]
    units = ["الوحدة الأولى: أ"] * 3 + ["الوحدة الثانية: ب"] * 3 + ["الوحدة الثالثة"] * 2 + ["الوحدة الرابعة: د"] * 5
    grid, overflow = curriculum_planner.distribute(titles, 10, 0, None, units, review=True)
    cells = [c for row in grid for c in row]
    assert overflow == 0 and all(cells) and len(cells) == 50  # every class of the term is used
    assert cells.count("مراجعة الوحدة الأولى") == 1 and cells.count("مراجعة الوحدة الرابعة") == 1
    assert cells.index("مراجعة الوحدة الأولى") == cells.index("درس 3") - 1  # right after the unit's last lesson
    assert cells[-1] == "مراجعة الوحدة الرابعة"
    assert all(3 <= cells.count(t) <= 4 for t in titles)
    grid, _ = curriculum_planner.distribute(titles, 2, 0, None, units, review=True)  # no room: no reviews
    assert not any(c.startswith("مراجعة") for row in grid for c in row)
    grid, _ = curriculum_planner.distribute(["أ", "ب"], 2, 5, "1,3")  # «أسبوع كامل» = every teaching day of a week
    assert grid == [["", "أ", "", "أ", ""], ["", "ب", "", "ب", ""]]
    assert curriculum_planner.parse_days("x,9") == [0, 1, 2, 3, 4]
    assert curriculum_planner.parse_days([4, "1", 1]) == [1, 4]


def test_exports_show_only_the_teaching_days():
    from openpyxl import load_workbook
    payload = {"header": {"subject": "العلوم", "start_date": "2026-08-23", "weeks": 16, "calendar": "gregorian", "days": [0, 2]},
               "grid": [[f"درس {w}-{d}" for d in range(5)] for w in range(16)]}
    plan = curriculum_planner.sanitize_plan(payload)
    assert plan["days"] == [0, 2]
    ws = load_workbook(io.BytesIO(planner_exporters.to_excel(plan))).active
    assert ws.max_column == 3
    texts = {str(c.value) for row in ws.iter_rows() for c in row if c.value}
    assert "درس 0-0" in texts and "درس 0-2" in texts and "درس 0-1" not in texts
    assert any(t.startswith("إجازة الخريف") for t in texts)  # the skipped holiday week shows as one band
    assert planner_exporters.to_pdf(plan).startswith(b"%PDF")
    assert curriculum_planner.sanitize_plan({**payload, "header": {**payload["header"], "days": None}})["days"] == [0, 1, 2, 3, 4]
