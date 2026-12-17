"""学期导入只生成预览，测试路由不启动持久化或调度服务。"""

from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient

from edu import semester_import


class SemesterImportTests(TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(semester_import.router, prefix="/api/edu")
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def preview(self, kind, text="", file=None):
        response = self.client.post(
            "/api/edu/semester/import",
            data={"kind": kind, "text": text},
            files={"file": file} if file else None,
        )
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(set(result), {"slots", "chapters", "warnings", "extracted"})
        return result

    def test_spoken_free_time_does_not_take_busy_hours_or_semester_length(self):
        rows = semester_import.parse_slots(
            "这学期共 16 周，我周一、三、五晚上七点到九点半有空，周二上午九点到十点有课。"
            "星期日下午两点半到四点也能学。"
        )
        self.assertEqual(rows, [
            {"day": 1, "start": "19:00", "end": "21:30"},
            {"day": 3, "start": "19:00", "end": "21:30"},
            {"day": 5, "start": "19:00", "end": "21:30"},
            {"day": 7, "start": "14:30", "end": "16:00"},
        ])
        weekdays = semester_import.parse_slots("周一至周五每天18:00-20:00")
        self.assertEqual([row["day"] for row in weekdays], [1, 2, 3, 4, 5])

    def test_separate_busy_and_free_times_within_one_day(self):
        rows = semester_import.parse_slots("周三19:00-20:00有课，20:15-21:30没有课（1、3、5周）")
        self.assertEqual(rows, [
            {"day": 3, "start": "20:15", "end": "21:30", "fromWeek": n, "toWeek": n}
            for n in (1, 3, 5)
        ])

    def test_identical_days_and_separate_week_ranges(self):
        result = self.preview("busy", "周一 08:00-09:40 第1-8周(单)，10:00-11:40 第9-16周(双)\n"
                                      "周一 08:00-09:40 第1至8周（单）")
        self.assertEqual(result["slots"], [
            {"day": 1, "start": "08:00", "end": "09:40", "fromWeek": 1, "toWeek": 8, "parity": "odd"},
            {"day": 1, "start": "10:00", "end": "11:40", "fromWeek": 9, "toWeek": 16, "parity": "even"},
        ])

    def test_periods_are_not_clock_times(self):
        result = self.preview("busy", "周三 上午 1-2 节，1-16周\n周一19:00-18:00\n周日 09:00-10:00 第2-31周")
        self.assertEqual(result["slots"], [])
        self.assertIn("1-2 节", result["extracted"])
        self.assertIn("节次", "".join(result["warnings"]))
        self.assertIn("30 周", "".join(result["warnings"]))

    def test_csv_grid_retains_empty_cells_and_week_constraints(self):
        table = "时间,星期一,星期二,星期三\n08:00-09:40,语文(1-16周),,数学\n10:10-11:45,,英语(双周),"
        result = self.preview("busy", file=("课表.csv", table.encode("gb18030")))
        self.assertEqual(result["slots"], [
            {"day": 1, "start": "08:00", "end": "09:40", "fromWeek": 1, "toWeek": 16},
            {"day": 3, "start": "08:00", "end": "09:40"},
            {"day": 2, "start": "10:10", "end": "11:45", "parity": "even"},
        ])

    def test_excel_shared_strings_clocks_and_merged_cells(self):
        buf = BytesIO()
        with ZipFile(buf, "w") as book:
            book.writestr("xl/styles.xml", '<styleSheet><cellXfs><xf numFmtId="0"/><xf numFmtId="20"/></cellXfs></styleSheet>')
            book.writestr("xl/sharedStrings.xml", "<sst><si><t>周一</t></si><si><t>周五</t></si></sst>")
            book.writestr("xl/worksheets/sheet1.xml", """
                <worksheet><sheetData>
                <row><c r="C1" t="s"><v>0</v></c><c r="D1" t="s"><v>1</v></c></row>
                <row><c r="A2" s="1"><v>0.375</v></c><c r="B2" s="1"><v>0.4375</v></c>
                     <c r="D2" t="inlineStr"><is><t>文学</t></is></c></row>
                <row><c r="A3" s="1"><v>0.5</v></c><c r="B3" s="1"><v>0.5625</v></c></row>
                </sheetData><mergeCells><mergeCell ref="D2:D3"/></mergeCells></worksheet>""")
        rows = self.preview("busy", file=("周课表.xlsx", buf.getvalue()))["slots"]
        self.assertEqual(rows, [
            {"day": 5, "start": "09:00", "end": "10:30"},
            {"day": 5, "start": "12:00", "end": "13:30"},
        ])

    def test_ocr_positions_retained_without_inventing_missing_classes(self):
        boxes = [
            (250, 60, 30, "周一"), (450, 60, 30, "周二"), (650, 60, 30, "周三"),
            (70, 120, 28, "08:00-09:40"), (650, 124, 30, "古汉语"),
            (70, 210, 28, "10:00-11:40"), (250, 216, 30, "现汉"),
        ]
        text = semester_import._positioned_grid(boxes)
        rows = self.preview("busy", text)["slots"]
        self.assertEqual([row["day"] for row in rows], [3, 1])

    def test_pdf_grid_coordinates(self):
        import fitz

        with fitz.open() as document:
            page = document.new_page(width=560, height=300)
            for column, day in enumerate(("星期一", "星期二", "星期三")):
                page.insert_text((180 + column * 130, 50), day, fontsize=16, fontname="china-s")
            page.insert_text((20, 100), "08:00-09:40", fontsize=16)
            page.insert_text((440, 100), "大学语文", fontsize=16, fontname="china-s")
            page.insert_text((20, 150), "10:10-11:45", fontsize=16)
            page.insert_text((180, 150), "古代汉语", fontsize=16, fontname="china-s")
            data = document.tobytes()
        result = self.preview("busy", file=("学期课表.pdf", data))
        self.assertEqual(result["slots"], [
            {"day": 3, "start": "08:00", "end": "09:40"},
            {"day": 1, "start": "10:10", "end": "11:45"},
        ])

    def test_book_contents_and_separate_second_book(self):
        doc = Document()
        doc.add_paragraph("目录")
        doc.add_paragraph("第一章 《故乡》 鲁迅 …… 1")
        doc.add_paragraph("第二章 《边城》（节选） 沈从文 …… 20")
        doc.add_paragraph("这一行是正文，不属于目录。")
        stream = BytesIO()
        doc.save(stream)
        first = self.preview("chapters", file=("现当代文学.docx", stream.getvalue()))
        self.assertEqual(first["chapters"], ["故乡", "边城"])
        self.assertIn("第一章", first["extracted"])
        second = self.preview("chapters", "第一章 甲骨文\n第二章 金文\n第三章 篆书")
        self.assertEqual(second["chapters"], ["甲骨文", "金文", "篆书"])
        self.assertEqual(second["slots"], [])
        mixed = self.preview("chapters", "第一课 《师说》 / 韩愈……1\n兰亭集序\n2. 记承天寺夜游")
        self.assertEqual(mixed["chapters"], ["师说", "兰亭集序", "记承天寺夜游"])

    def test_timetable_limit_keeps_source_and_100_rows(self):
        text = "\n".join(f"每天 08:00-09:00 第{week}周" for week in range(1, 17))
        result = self.preview("free", text)
        self.assertEqual(len(result["slots"]), 100)
        self.assertIn("100", "".join(result["warnings"]))
        self.assertEqual(result["extracted"], text)

    def test_oversize_outline_returns_warnings_and_original(self):
        titles = ["长" * 71] + [f"标题{i}" for i in range(101)]
        data = self.preview("chapters", "\n".join(titles))
        self.assertEqual(len(data["chapters"]), 100)
        self.assertEqual(len(data["warnings"]), 2)
        self.assertIn("标题100", data["extracted"])
