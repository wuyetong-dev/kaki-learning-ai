"""只在内存中构造课文、课件与扫描页，验证提取顺序和错误反馈。"""

from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

import fitz
from docx import Document
from fastapi import HTTPException
from pptx import Presentation
from pptx.util import Inches

from edu import course_files

SENTENCE = "师者，所以传道受业解惑也。"


class CourseFileTests(TestCase):
    def test_text_encoding_and_corrupt_document(self):
        for encoding in ("utf-8-sig", "gb18030", "utf-16"):
            with self.subTest(encoding=encoding):
                raw = ("课文\r\n" + SENTENCE).encode(encoding)
                self.assertEqual(course_files.extract(raw, "课文.TXT"), "课文\n" + SENTENCE)
        with self.assertRaises(HTTPException) as error:
            course_files.extract(b"invalid", "损坏.docx")
        self.assertEqual(error.exception.status_code, 422)

    def test_word_table_in_context(self):
        doc = Document()
        doc.add_paragraph("例句")
        doc.add_table(1, 1).cell(0, 0).text = SENTENCE
        doc.add_paragraph("练习")
        stream = BytesIO()
        doc.save(stream)
        self.assertEqual(course_files.extract(stream.getvalue(), "讲义.docx"), f"例句\n{SENTENCE}\n练习")

    def test_grouped_slide_text_and_next_slide_table(self):
        deck = Presentation()
        first = deck.slides.add_slide(deck.slide_layouts[6])
        group = first.shapes.add_group_shape()
        group.shapes.add_textbox(0, 0, Inches(5), Inches(1)).text = SENTENCE
        second = deck.slides.add_slide(deck.slide_layouts[6])
        table = second.shapes.add_table(1, 2, 0, 0, Inches(5), Inches(1)).table
        table.cell(0, 0).text = "作者"
        table.cell(0, 1).text = "韩愈"
        stream = BytesIO()
        deck.save(stream)
        actual = course_files.extract(stream.getvalue(), "课件.pptx")
        self.assertEqual(actual, f"第 1 张\n{SENTENCE}\n第 2 张\n作者 韩愈")

    def test_ocr_on_scanned_page_with_selectable_header(self):
        with fitz.open() as pdf:
            first = pdf.new_page(width=700, height=240)
            first.insert_text((25, 80), SENTENCE, fontsize=31, fontname="china-s")
            scan = first.get_pixmap().tobytes("png")
            second = pdf.new_page(width=700, height=320)
            second.insert_text((25, 35), "Lesson handout page 2")
            second.insert_image(fitz.Rect(0, 55, 700, 295), stream=scan)
            data = pdf.tobytes()
        with patch.object(course_files, "_ocr", side_effect=[SENTENCE, "Lesson handout page 2\n" + SENTENCE]) as ocr:
            self.assertEqual(course_files.extract(scan, "扫描.png"), SENTENCE)
            text = course_files.extract(data, "课文.pdf")
            self.assertEqual(ocr.call_count, 2)
        self.assertEqual(text, f"第 1 页\n{SENTENCE}\n第 2 页\nLesson handout page 2\n{SENTENCE}")
