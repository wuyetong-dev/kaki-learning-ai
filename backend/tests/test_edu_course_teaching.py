"""自选课程从取材、课堂到作答的纯函数契约。"""
import json
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException

from edu import course_teaching as teaching, lesson, llm

TARGET = {"id": "private-course", "course": "古代汉语", "major": "汉语言文学",
          "title": "《师说》", "goal": "读懂从师的必要性", "level": "本科"}
TEXT = "人非生而知之者，孰能无惑？惑而不从师，其为惑也，终不解矣。"
SOURCE = {"kind": "阅读材料", "text": "唐 韩愈\n" + TEXT, "title": "师说", "source": "原文"}
QUESTION = {
    "prompt": "一位同学认为只要勤奋就不必请教老师。请用自己的话分析这一判断并说明依据。",
    "hint": "想想长期有疑问又不请教会怎样。",
    "guide": "既然人人有惑，不从师则疑惑可能一直无法解决，应讨论勤奋能否独力解惑。",
    "rubric": {"前提": "说明人人可能有疑问", "推理": "指出不请教的后果", "结论": "评价勤奋是否足够"},
}
OUTLINE = {
    "goal": "用自己的话解释从师的必要性", "excerpt": TEXT, "author": "韩愈", "dynasty": "唐",
    "segments": [
        {"label": "从生活出发", "narration": "你是否有过苦想很久却仍然想不通的问题？", "lines": ["先想一处难题", "回想如何解开"]},
        {"label": "找到前提", "narration": "想一想，为什么要从「孰能无惑」这句问话说起呢？", "lines": ["反问", "人人有惑"]},
        {"label": "连接推理", "narration": "大家都会有疑问，还要想想一直不请教的结果。", "lines": ["有惑", "何以解惑"]},
    ],
    "practice": QUESTION,
}


class CourseTeachingTest(TestCase):
    def setUp(self):
        self.chat = self.enterContext(patch.object(llm, "_chat", return_value=deepcopy(OUTLINE)))

    def test_plan_uses_course_learning_and_feedback_without_private_ids_or_answer(self):
        memory = {"id": "private-note", "kind": "difficulty", "text": "论证关系容易混淆", "edited": True}
        previous = {"practice": {"prompt": "为什么有疑问？"}, "feedback": "还要补充论证依据。"}
        video = {"kind": "教学视频", "text": "页面标题", "title": "视频"}
        plan = teaching.prepare({**TARGET, "minutes": 25}, [video, SOURCE], [memory], "举例在先", previous)
        context = self.chat.call_args.args[1]
        self.assertEqual(context["学习记忆"][0]["text"], memory["text"])
        self.assertTrue(context["学习记忆"][0]["edited"])
        self.assertEqual(context["学习目标"]["level"], "本科")
        self.assertEqual(context["学习目标"]["minutes"], 25)
        self.assertEqual(context["上次练习"]["反馈"], previous["feedback"])
        self.assertNotIn("private-", json.dumps(context))
        self.assertEqual([s["text"] for s in context["可用材料"]], [SOURCE["text"]])
        self.assertEqual((plan["author"], plan["dynasty"]), ("韩愈", "唐"))
        self.assertNotIn(QUESTION["guide"], json.dumps(plan["segments"], ensure_ascii=False))
        self.assertEqual(plan["practice"]["options"], [])
        self.assertTrue(plan["practice"]["id"].startswith("course-"))
        self.assertIn(QUESTION["prompt"], plan["segments"][-1]["narration"])

    def test_semester_checks_corrections_before_using_lesson(self):
        target = {**TARGET, "semesterOutline": {"相邻目录": ["师说", "劝学"]}}
        revised = deepcopy(OUTLINE["segments"])
        revised[0]["narration"] = "假设你已经查过好几本书，还拿不准自己的推断，你会怎么做？"
        self.chat.side_effect = [OUTLINE, {"ok": False, "goal": "校对意见", "segments": revised, "excerpt": "无依据的文字"}]
        plan = teaching.prepare(target, [SOURCE], [], "")
        self.assertEqual(plan["goal"], OUTLINE["goal"])
        self.assertEqual(plan["segments"][0]["narration"], revised[0]["narration"])
        self.assertEqual(plan["excerpt"], TEXT)
        self.assertIn("学期安排", self.chat.call_args_list[0].args[1])
        self.chat.side_effect = [OUTLINE, {"ok": False}]
        with self.assertRaises(HTTPException) as error:
            teaching.prepare(target, [SOURCE], [], "")
        self.assertEqual(error.exception.status_code, 503)

    def test_daily_requirements_survive_review_replacement_and_transfer(self):
        task = {"objective": "分析设问和推理之间的联系", "successCriteria": "能依据具体语句解释推论",
                "deadline": "2027-01-12", "minutes": 30}
        replacement = {**QUESTION, "prompt": "假设同学说有困惑就该靠自己解决，你会怎样回应？请说明理由。"}
        self.chat.side_effect = [OUTLINE, {"ok": True}, replacement, QUESTION]
        plan = teaching.prepare({**TARGET, **task, "semesterOutline": {"课型": "review"}},
                                [SOURCE], [], "", {"practice": QUESTION})
        teaching.follow_up(plan, {"criteria": []}, "transfer")
        initial, *checks = self.chat.call_args_list
        self.assertIn("segments 共5项", initial.args[2])
        for context in [initial.args[1]["学习目标"], *(call.args[1]["课时要求"] for call in checks)]:
            for key, value in task.items():
                self.assertEqual(context[key], value)
        self.assertEqual(plan["practice"]["prompt"], replacement["prompt"])

    def test_long_upload_prioritizes_requested_page_and_does_not_send_entire_file(self):
        upload = {"kind": "文件", "title": "我的课本", "source": "学生上传 · 文字识别",
                  "text": "序言" * 5000 + "\n第 26 页\n" + TEXT + "\n" + "附录" * 5000}
        target = {**TARGET, "title": "我的课本", "goal": "读第 26–27 页"}
        plan = teaching.prepare(target, [SOURCE, upload], [], "")
        materials = self.chat.call_args.args[1]["可用材料"]
        self.assertEqual(len(materials), 1)
        self.assertIn(TEXT, materials[0]["text"])
        self.assertLess(len(materials[0]["text"]), 7000)
        self.assertEqual(plan["excerpt"], TEXT)
        self.assertEqual(plan["reading"], materials[0]["text"])
        self.assertEqual(plan["author"], "")

    def test_a_video_and_an_encyclopedia_summary_do_not_substitute_for_a_requested_essay(self):
        target = {**TARGET, "title": "山雨送春", "is_work": True}
        sources = [{**SOURCE, "source": "维基百科"}, {"kind": "教学视频", "title": "山雨送春"}]
        with self.assertRaises(HTTPException) as missing:
            teaching.prepare(target, sources, [], "")
        self.assertEqual(missing.exception.status_code, 422)
        self.chat.assert_not_called()
        self.chat.return_value["work"] = True
        with self.assertRaises(HTTPException) as inferred:
            teaching.prepare({**target, "is_work": False}, sources, [], "")
        self.assertEqual(inferred.exception.status_code, 422)

    def test_no_text_concept_is_labelled_and_unknown_work_requests_text(self):
        self.chat.return_value.update(excerpt="", author="", dynasty="")
        self.chat.return_value["segments"][1]["narration"] = "先看一句反问，再琢磨这句话是否真的期待回答。"
        plan = teaching.prepare({**TARGET, "title": "反问"}, [], [], "")
        self.assertIn("模型通识", plan["segments"][0]["narration"])
        with self.assertRaises(HTTPException) as unknown:
            teaching.prepare({**TARGET, "title": "《陌生篇目》"}, [], [], "")
        self.assertEqual(unknown.exception.status_code, 422)

    def test_rejects_invented_or_unusable_teaching_material(self):
        quoted = deepcopy(OUTLINE)
        quoted["segments"][1]["narration"] = "开头引用了「一段其实并不存在的原文」，请你比较。"
        link = {**OUTLINE, "practice": {**QUESTION, "hint": "看 https://invalid.invalid 提示"}}
        for raw, status in [(None, 503), ({"needText": True}, 422), ({**OUTLINE, "excerpt": "凭空编造"}, 422),
                            (quoted, 422), (link, 503), ({**OUTLINE, "segments": []}, 503)]:
            with self.subTest(status=status), self.assertRaises(HTTPException) as caught:
                self.chat.return_value = raw
                teaching.prepare(TARGET, [SOURCE], [], "")
            self.assertEqual(caught.exception.status_code, status)

    def test_editorial_variants_do_not_interrupt_a_quote(self):
        source = {**SOURCE, "source": "维基文库", "text": "向之所欣，俯〈俛〉仰之间已〈以〉为陈迹。"}
        plain = "向之所欣，俯仰之间已为陈迹。"
        self.assertEqual(teaching._materials([source], TARGET)[0]["text"], plain)
        upload = {**source, "source": "学生上传"}
        self.assertEqual(teaching._materials([upload], TARGET)[0]["text"], source["text"])

    def test_modern_gloss_is_not_misattributed_and_practice_includes_its_subject(self):
        self.chat.return_value["segments"][1]["narration"] = "比如「我的书」里面的词，不能直接译成「他的」。"
        self.chat.return_value["practice"]["prompt"] = "你会如何理解这句话？请指出你的依据。"
        plan = teaching.prepare(TARGET, [SOURCE], [], "")
        self.assertEqual(plan["segments"][1]["narration"], "比如我的书里面的词，不能直接译成他的。")
        self.assertEqual(plan["practice"]["verse"]["text"], TEXT)

    def test_comparison_requires_the_target_word_in_both_examples(self):
        prompt = "请分析下面两句中「之」的用法是否相同，并说明理由：一、惑而不从师，其为惑也终不解矣；二、道之所存，师之所存也。"
        self.assertTrue(teaching._missing_word(prompt))
        self.assertFalse(teaching._missing_word(prompt.replace("惑而不从师，其为惑也终不解矣", "人非生而知之者")))

    def test_repeat_question_is_replaced_when_reviewing(self):
        replacement = {**QUESTION, "prompt": "假设你做一道题时连续三天都想不明白。你会怎么处理？请解释你的依据。"}
        self.chat.side_effect = [deepcopy(OUTLINE), replacement]
        previous = {"practice": QUESTION, "feedback": "换个例子再检验。"}
        plan = teaching.prepare(TARGET, [SOURCE], [], "", previous)
        self.assertEqual(plan["practice"]["prompt"], replacement["prompt"])
        self.assertIn(replacement["prompt"], plan["segments"][-1]["narration"])

    def test_abbreviated_quote_must_keep_the_source_order(self):
        question = self.chat.return_value["practice"]
        question["prompt"] = "原文「人非生而知之者……终不解矣」包含什么推理？"
        plan = teaching.prepare(TARGET, [SOURCE], [], "")
        self.assertEqual(plan["practice"]["prompt"], question["prompt"])
        question["prompt"] = "原文「终不解矣……人非生而知之者」包含什么推理？"
        with self.assertRaises(HTTPException) as invalid:
            teaching.prepare(TARGET, [SOURCE], [], "")
        self.assertEqual(invalid.exception.status_code, 422)

    def test_punctuation_is_restored_from_the_actual_edition(self):
        self.chat.return_value["excerpt"] = TEXT.replace("也，终", "也终")
        self.chat.return_value["practice"]["prompt"] = "请解释原文「惑而不从师，其为惑也终不解矣」的意思。"
        plan = teaching.prepare(TARGET, [SOURCE], [], "")
        self.assertIn("其为惑也，终不解矣", plan["practice"]["prompt"])
        self.assertIn(plan["excerpt"], SOURCE["text"])

    def test_script_survives_json_and_each_board_leaves_room_for_questions(self):
        plan = json.loads(json.dumps(teaching.prepare(TARGET, [SOURCE], [], "")))
        plan["segments"][-1]["lines"] = ["问" * 100, "写" * 42]
        script = teaching.script(plan)
        tracks = {s["id"]: ("audio", 10000 + i * 300) for i, s in enumerate(script)}
        data = lesson.build_lesson(tracks, script=script)
        self.assertEqual(len(data["segments"]), 4)
        self.assertEqual(data["goal"], plan["goal"])
        first_board = data["segments"][0]["boardAfter"]
        self.assertEqual(first_board[2]["render"]["text"].replace("\n", ""), TEXT)
        board = {}
        for index, seg in enumerate(data["segments"]):
            self.assertTrue(seg["scriptKey"])
            self.assertEqual(seg["audioMs"], tracks[seg["id"]][1])
            for op in seg["ops"]:
                if op["kind"] == "clear":
                    board.clear()
                elif op["kind"] == "remove":
                    board.pop(op["id"], None)
                elif op["kind"] == "add":
                    board[op["element"]["id"]] = op["element"]
                elif op["kind"] == "pointer":
                    self.assertIn(op["target_element_id"], board)
            self.assertEqual(board, {el["id"]: el for el in seg["boardAfter"]})
            if index in (1, 2):
                self.assertNotIn("clear", [op["kind"] for op in seg["ops"]])
                self.assertEqual(board["course-reading"], first_board[2])
            if index == 3:
                self.assertNotIn("course-focus", board)
                self.assertEqual(board["course-reading"]["render"]["text"].replace("\n", ""), "问" * 100)
            for element in seg["boardAfter"]:
                box = element["bbox"]
                right, bottom = box["x"] + box["w"], box["y"] + box["h"]
                self.assertLessEqual(right, lesson.BOARD["w"])
                self.assertLessEqual(bottom, lesson.BOARD["h"])
                self.assertTrue(bottom <= 444 or right <= lesson.CMP_X)

    def test_reading_points_at_the_spoken_words_in_the_matching_edition(self):
        self.chat.return_value["segments"][1]["focus"] = "孰能无惑"
        self.chat.return_value["practice"]["prompt"] = "这句话用了什么论证方式？请指出依据。"
        source = {**SOURCE, "text": "第 24 页\n" + TEXT, "source": "学生上传"}
        plan = teaching.prepare(TARGET, [source], [], "")
        script = teaching.script(plan)
        marks = [{"text": "孰能", "startMs": 2700, "endMs": 3300},
                 {"text": "无惑", "startMs": 3300, "endMs": 3900}]
        audio = {s["id"]: ("", 8000) for s in script}
        rows = lesson.build_lesson(audio, {"s2": marks}, script)["segments"]
        self.assertIn("第24页", rows[0]["boardAfter"][0]["render"]["text"])
        self.assertIn(OUTLINE["segments"][0]["lines"][0], [e["render"].get("text") for e in rows[0]["boardAfter"]])
        reading = rows[0]["boardAfter"][2]["render"]
        row = reading["text"].splitlines().index("孰能无惑？")
        pointer = next(op for op in rows[1]["ops"] if op["kind"] == "pointer")
        self.assertEqual((pointer["at"], pointer["target_element_id"]), (2700, "course-reading"))
        self.assertAlmostEqual(pointer["bbox"]["y"], reading["y"] + row * reading["size"] * 1.34)
        self.assertEqual(pointer["bbox"]["w"], 4 * reading["size"])
        self.assertEqual(rows[-1]["boardAfter"][2], rows[0]["boardAfter"][2])
        self.assertFalse(any(op["kind"] == "clear" for op in rows[-1]["ops"]))

    def test_concept_and_legacy_script_handle_missing_and_short_clips(self):
        self.chat.return_value.update(excerpt="", author="", dynasty="")
        self.chat.return_value["segments"][1].update(narration="请看这个反问，听听说话人是否真的需要回答。", focus="反问")
        plan = teaching.prepare({**TARGET, "title": "反问"}, [], [], "")
        for section in plan["segments"]:
            section.pop("focus", None)
        script = teaching.script(plan)
        for duration in (0, 1, 180, 8500):
            audio = {s["id"]: ("", duration) for s in script}
            segments = lesson.build_lesson(audio, script=script)["segments"]
            self.assertIn("本课目标", segments[0]["boardAfter"][0]["render"]["text"])
            for segment in segments:
                times = [op["at"] for op in segment["ops"]]
                self.assertEqual(times, sorted(times))
                self.assertTrue(all(0 <= op["at"] <= op["at"] + op.get("ms", 0) <= duration
                                    for op in segment["ops"]))
            pointers = [op for op in segments[1]["ops"] if op["kind"] == "pointer"]
            self.assertEqual(len(pointers), int(duration > 0))

    def test_partial_revision_reuses_original_rubric_and_requires_answer_evidence(self):
        partial = {
            "criteria": [{"met": True, "evidence": "人人都有疑惑", "comment": "你找到了前提。"},
                         {"met": False, "evidence": "", "comment": "试着想一想后果。"},
                         {"met": False, "evidence": "", "comment": "再判断主张是否成立。"}],
            "explain": "请继续说说有疑问时怎么做。",
        }
        self.chat.return_value = partial
        response = teaching.evaluate({**QUESTION, "reading": TEXT}, "我觉得人人都有疑惑。")
        self.assertEqual(self.chat.call_args.args[1]["备课原文"], TEXT)
        self.chat.return_value = {"prompt": "如果一直没解决疑惑，你会如何看待原来的主张？", "hint": "先推演后果。"}
        follow = teaching.follow_up(OUTLINE, response, "reinforce")
        self.assertEqual(self.chat.call_args.args[1]["需要补充"], ["推理", "结论"])
        self.assertEqual(follow["originalPrompt"], QUESTION["prompt"])
        self.assertEqual(follow["rubric"], QUESTION["rubric"])
        self.chat.return_value = partial
        with self.assertRaises(HTTPException) as invented:
            teaching.evaluate(follow, "我不知道。")
        self.assertEqual(invented.exception.status_code, 503)
        self.assertEqual(self.chat.call_args.args[1]["补充前的原题"], QUESTION["prompt"])

    def test_malformed_or_ungrounded_grade_gets_one_independent_recheck(self):
        answer = "人人都有疑惑，若无人指点就难免困住，勤奋还不够。"
        grade = {
            "criteria": [{"met": True, "evidence": word, "comment": "你说明了这一点。"}
                         for word in ("人人都有疑惑", "若无人指点就难免困住", "勤奋还不够")],
            "explain": "你把前提和结论联系起来了。",
        }
        for defect in ("", "学生没有说过的证据", None):
            with self.subTest(defect=defect):
                invalid = deepcopy(grade)
                invalid["criteria"][2]["evidence"] = defect
                self.chat.reset_mock()
                self.chat.side_effect = [invalid, grade]
                result = teaching.evaluate({**QUESTION, "reading": TEXT}, answer)
                self.assertEqual(self.chat.call_count, 2)
                first, retry = self.chat.call_args_list
                self.assertEqual(first.args[1], retry.args[1])
                self.assertNotEqual(first.args[0], retry.args[0])
                self.assertEqual(result["answer"], answer)
                self.assertEqual([item["evidence"] for item in result["criteria"]],
                                 [item["evidence"] for item in grade["criteria"]])

    def test_model_unavailable_or_unsafe_comment_is_not_retried(self):
        for raw in (None, {"criteria": [{"met": False, "evidence": "", "comment": "参考答案是某项。"}] * 3,
                           "explain": "重新试试。"}):
            self.chat.reset_mock()
            self.chat.return_value = raw
            with self.assertRaises(HTTPException) as err:
                teaching.evaluate(QUESTION, "我还没想好。")
            self.assertEqual(err.exception.status_code, 503)
            self.chat.assert_called_once()

    def test_full_retry_and_transfer_are_independent_questions(self):
        for kind in ("reinforce", "transfer"):
            self.chat.return_value = {**QUESTION, "prompt": "有人主张“不懂就问，不能害怕丢脸”。你怎样理解？"}
            response = {"criteria": [{"label": label, "met": kind == "transfer"} for label in QUESTION["rubric"]]}
            follow = teaching.follow_up(OUTLINE, response, kind)
            self.assertNotIn("originalPrompt", follow)
            self.assertIn("不懂就问", follow["prompt"])
            self.assertNotEqual(follow["prompt"], QUESTION["prompt"])

    def test_transfer_may_quote_material_but_cannot_mistake_narration_for_source(self):
        plan = {**OUTLINE, "title": TARGET["title"], "reading": TEXT, "task": {"successCriteria": "引用原句说明论证关系"}}
        self.chat.return_value = {**QUESTION, "prompt": "「孰能无惑」怎样为后面的推论作铺垫？"}
        follow = teaching.follow_up(plan, {"criteria": []}, "transfer")
        self.assertIn("「孰能无惑」", follow["prompt"])
        self.assertEqual(follow["verse"]["text"], TEXT)
        self.chat.return_value["prompt"] = "原文「你是否有过苦想很久」是什么句式，为什么？"
        with self.assertRaises(HTTPException) as invented:
            teaching.follow_up(plan, {"criteria": []}, "transfer")
        self.assertEqual(invented.exception.status_code, 503)
