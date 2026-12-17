"""离线验证公共材料检索，只使用模拟站点响应与进程内缓存。"""

import json
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from edu import course_sources as sources


class CourseSourceTests(TestCase):
    def setUp(self):
        with sources._CACHE_LOCK:
            sources._CACHE.clear()
        self.addCleanup(sources._CACHE.clear)

    def test_verified_work_direct_video_pdf_and_cache_copy(self):
        def fetch(url, *, pdf=False):
            host = urlsplit(url).hostname
            if host == "zh.wikisource.org":
                if pdf:
                    return b"%PDF-"
                return """
                <h1>兰亭集序</h1><div id="mw-content-text">
                <div class="Kaiti ws-dynlayout-disable">竖排复本</div>
                <div class="Kaiti">永和九年，岁在癸丑，暮春之初。<sup>[1]</sup></div>
                <p>此作品属于公有领域</p></div>
                """.encode()
            if host == "search.bilibili.com":
                return """
                <a href="//www.bilibili.com/video/BV1234567890/"><h3>《兰亭集序》精讲</h3></a>
                <a href="//www.bilibili.com/video/BV1234567890/"><h3>《兰亭集序》精讲</h3></a>
                """.encode()
            if host == "www.bilibili.com":
                return '<h1 title="《兰亭集序》精讲"></h1><meta name="description" content="读序文, 视频播放量 123">'.encode()
            raise TimeoutError

        with patch.object(sources, "_read", side_effect=fetch) as read:
            rows = sources.find_sources("王羲之《兰亭集序》", "课程名称不外发")
            self.assertEqual([r["kind"] for r in rows], ["阅读材料", "教学视频", "文件"])
            self.assertEqual(rows[0]["text"], "永和九年，岁在癸丑，暮春之初。")
            self.assertEqual(rows[1]["text"], "页面简介：读序文")
            self.assertTrue(rows[1]["url"].endswith("/video/BV1234567890/"))
            self.assertTrue(all(set(row) == {"title", "kind", "url", "source", "text"} for row in rows))
            self.assertNotIn("课程名称不外发", unquote(str(read.call_args_list)))
            rows[0]["text"] = "调用方修改副本"
            read.reset_mock()
            self.assertNotEqual(sources.find_sources("兰亭集序", "")[0]["text"], rows[0]["text"])
            read.assert_not_called()

    def test_rejects_unrelated_video_invalid_file_and_editorial_appendix(self):
        def fetch(url, *, pdf=False):
            host = urlsplit(url).hostname
            if host == "zh.wikipedia.org":
                if pdf:
                    return b"<html"
                return '<h1>师说</h1><div id="mw-content-text"><p>《师说》是唐代韩愈的作品。</p></div>'.encode()
            if host == "cn.bing.com":
                return """
                <li class="b_algo"><h2><a href="https://localhost/private">师说</a></h2></li>
                <li class="b_algo"><h2><a href="https://www.gushiwen.cn/GuShiWen_123.aspx">师说</a></h2></li>
                """.encode()
            if host == "www.gushiwen.cn":
                return '<h1>师说</h1><div class="contson"><p>原文 古之学者必有师。师者，所以传道受业解惑也。</p><p>译文 编辑附注</p></div>'.encode()
            if host == "search.cctv.com":
                return json.dumps({"list": [
                    {"all_title": "香港大学导师说", "urllink": "https://tv.cctv.com/2025/01/01/VIDE123.shtml"},
                    {"all_title": "百家讲坛《师说》", "urllink": "https://tv.cctv.com/2025/01/01/VIDE456.shtml"},
                ]}).encode()
            if host == "tv.cctv.com":
                return "<title>无关的节目</title>".encode()
            raise TimeoutError

        with patch.object(sources, "_read", side_effect=fetch) as read:
            rows = sources.find_sources("师说", "大学语文")
            urls = [call.args[0] for call in read.call_args_list]
            self.assertFalse(any("localhost" in url or "VIDE123" in url for url in urls))
            self.assertTrue(any("VIDE456" in url for url in urls))
        self.assertNotIn("编辑附注", str(rows))
        self.assertTrue(any("古之学者" in r["text"] for r in rows))
        self.assertEqual({r["kind"] for r in rows}, {"阅读材料", "检索入口"})

    def test_outage_only_returns_labeled_search_links(self):
        with patch.object(sources, "_read", side_effect=TimeoutError):
            rows = sources.find_sources("", "古代汉语")
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual((row["kind"], row["text"]), ("检索入口", ""))
            self.assertTrue(row["url"].startswith("https://"))

    def test_anthology_uses_one_edition_and_skips_same_name_song(self):
        sample = """
        <h1>诗经/蒹葭</h1><div id="mw-content-text">
        <center><div class="poem">蒹葭苍苍，白露为霜。所谓伊人，在水一方。</div></center>
        <center><div class="poem">另一校本</div></center></div>
        """
        with patch.object(sources, "_read", return_value=sample.encode()):
            row, = sources._wiki("诗经·蒹葭", "维基文库")
        self.assertEqual(unquote(urlsplit(row["url"]).path), "/zh-hans/蒹葭")
        self.assertEqual(row["text"], "蒹葭苍苍，白露为霜。所谓伊人，在水一方。")
        self.assertEqual(sources._video_score("故乡", "歌曲《故乡》吉他弹唱教学"), 0)
        self.assertGreater(sources._video_score("故乡", "细读鲁迅《故乡》"), 1)

    def test_no_private_queries_or_arbitrary_destinations(self):
        with patch.object(sources, "_read") as read:
            for title in ("学号12345678", "test@example.com", "https://example.com", "长" * 100, ""):
                self.assertEqual(sources.find_sources(title, ""), [])
            read.assert_not_called()
        with patch.object(sources, "build_opener") as opener:
            for url in ("http://www.bilibili.com/", "https://tv.cctv.com@127.0.0.1/", "https://127.0.0.1/"):
                with self.assertRaises(ValueError):
                    sources._read(url)
            opener.assert_not_called()
