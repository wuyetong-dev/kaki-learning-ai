"""按公开的课名或篇名检索，网页正文与视频简介均从实际页面摘取。"""
from __future__ import annotations

import gzip
import json
import re
import time
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait
from http.client import HTTPException
from threading import Lock
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from lxml import etree, html

Source = dict[str, str]

# 课程页仅作可验证的起点，课程概述随查随取。其余课名也走动态检索。
_COURSE_PAGES = {
    "大学语文": "NWU-1001756009",
    "古代汉语": "detail.htm?cid=1002922024",
    "现代汉语": "ZJU-1207409809",
    "语言学概论": "whu-23005",
    "中国古代文学史": "detail.htm?cid=1452084201",
}
_MOOC = "https://www.icourse163.org/course/"
_WIKIS = {"维基文库": "zh.wikisource.org", "维基百科": "zh.wikipedia.org"}
_HOSTS = {
    *_WIKIS.values(), "cn.bing.com", "www.icourse163.org", "zdic.net",
    "search.bilibili.com", "www.bilibili.com", "search.cctv.com", "tv.cctv.com",
    "www.gushiwen.cn", "www.guwendao.net",
}
_MAX_BYTES = 2_500_000
_DEADLINE = 8.0
_POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix="course-source")
_CACHE: OrderedDict[str, tuple[float, list[Source]]] = OrderedDict()
_CACHE_LOCK = Lock()
_FETCH_ERRORS = (OSError, HTTPException, ValueError, EOFError, etree.LxmlError, zlib.error)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read(url: str, *, pdf: bool = False) -> bytes:
    # 搜索结果只能提供公开页面的编号。任何跳转都必须重新验证，故不自动跟随。
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in _HOSTS:
        raise ValueError("untrusted source")
    agent = "KakiStudy/1.0 (educational source lookup; Python urllib)"
    if parts.netloc not in _WIKIS.values():
        agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/134.0.0.0 Safari/537.36"
    request = Request(url, headers={"User-Agent": agent, "Accept-Language": "zh-CN,zh;q=0.9"})
    with build_opener(_NoRedirect()).open(request, timeout=4) as response:
        if pdf:
            if response.headers.get_content_type() != "application/pdf":
                return b""
            return response.read(5)
        stream = gzip.GzipFile(fileobj=response) if response.headers.get("Content-Encoding") == "gzip" else response
        data = stream.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            raise ValueError("page too large")
        return data


def _page(url: str) -> html.HtmlElement:
    tree = html.fromstring(_read(url).decode("utf-8", errors="replace"))
    for element in tree.xpath("//script|//style|//noscript|//sup|//span[@class='variant-tooltip']"):
        element.drop_tree()
    return tree


def _clean(text: str) -> str:
    return " ".join(text.replace("\u200b", "").split())


def _excerpt(text: str, limit: int = 320) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    end = text.rfind("。", limit // 2, limit)
    return text[:end + 1] if end > 0 else text[:limit] + "…"


def _entry(title: str, kind: str, url: str, source: str, text: str) -> Source:
    return {"title": title, "kind": kind, "url": url, "source": source, "text": text}


def _matches(topic: str, text: str) -> bool:
    return re.sub(r"\s+", "", topic).casefold() in re.sub(r"\s+", "", text).casefold()


def _wiki(topic: str, source: str) -> list[Source]:
    original = source == "维基文库"
    prefix = "/zh-hans/" if original else "/zh-cn/"
    # 《诗经》用篇名跳转到“诗经/篇名”，同名词条可能仅解释植物。
    chapter = original and topic.startswith("诗经·")
    lookup = topic.rsplit("·", 1)[-1] if chapter else topic
    url = "https://" + _WIKIS[source] + prefix + quote(lookup, safe="")
    page = _page(url)
    heading = _clean(page.xpath("string(//h1)"))
    if chapter and heading != "诗经/" + lookup:
        return []
    if not _matches(lookup, heading) or page.xpath('//*[@id="disambigbox"]'):
        return []
    article = page.xpath('//*[@id="mw-content-text"]')
    if not article:
        return []
    body = article[0]
    public_domain = original and "公有领域" in body.text_content()
    for node in body.xpath('.//table|.//aside|.//figure|.//div[contains(@class,"navbox")]'):
        node.drop_tree()
    # 有些作品以楷体块排版，且竖排、横排各收录一遍。只取一个版本。
    blocks = body.xpath('.//div[@class="Kaiti" or @class="poem"]') if original else []
    if original and heading.startswith("诗经/"):
        # 后面的居中块可能是简本或另一校本，避免把多个版本拼成一首。
        blocks = body.xpath("(.//center)[1]") or blocks
    paragraphs = []
    for paragraph in blocks or body.xpath(".//p"):
        text = _clean(paragraph.text_content())
        if text and not re.search(r"公有领域|本页面最后修订|消歧义|维基文库中|Public domain", text):
            paragraphs.append(text)
        if not original and len(paragraphs) == 3:
            break
    text = "\n".join(paragraphs)
    if len(text) < 10 or not re.search(r"[\u3400-\u9fff]", text):
        return []
    if original and ("可以指" in text[:45] or "可能指" in text[:45]):
        return []
    title = heading + (" · 原文" if original else " · 词条")
    return [_entry(title, "阅读材料", url, source, _excerpt(text, 4000 if public_domain else 360))]


def _dictionary(topic: str) -> list[Source]:
    url = "https://zdic.net/hans/" + quote(topic, safe="")
    page = _page(url)
    if topic + "的意思" not in page.xpath("string(//title)"):
        return []
    definitions = page.xpath('//*[@class="gy-sense__def"]')
    if not definitions:
        return []
    text = _clean(definitions[0].text_content())
    return [_entry(topic + " · 词义", "阅读材料", url, "汉典", _excerpt(text, 120))] if len(text) >= 18 else []


def _external_page(topic: str, url: str) -> list[Source]:
    # 仅匹配正文页的固定路径。抛弃搜索页、推广跳转、第三方域名和追踪参数。
    if re.fullmatch(r"https://www\.icourse163\.org/course/(?:[\w-]+-\d+|detail\.htm\?cid=\d+)", url):
        page = _page(url)
        title = _clean(page.xpath("string(//title)")).split("_中国大学MOOC")[0]
        if not _matches(topic, title):
            return []
        content = _clean(page.xpath('string(//meta[@name="description"]/@content)'))
        if "spContent=" in content:
            content = content.split("spContent=", 1)[1]
        else:
            content = _clean(page.xpath("string((//p[string-length(.)>40])[1])"))
        if len(content) >= 30 and not re.search("登录|ICP备|举报", content):
            return [_entry(title.replace("_", " · ") + " · 课程概述", "阅读材料", url,
                           "中国大学MOOC", _excerpt(content, 180))]
    if re.fullmatch(r"https://www\.(?:gushiwen\.cn|guwendao\.net)/(?:shiwenv|gushiwen)_\w+\.aspx", url, re.I):
        page = _page(url)
        heading = _clean(page.xpath("string(//h1)"))
        # 旧版混排正文、译文、注释，截在第一个现代编辑栏目之前。
        content = _clean(page.xpath('string((//div[@class="contson"])[1])'))
        content = re.split(r"译文|注释|翻译|白话译文|赏析|通假字|创作背景", content, maxsplit=1)[0]
        content = re.sub(r"^.{0,12}?原文\s*", "", content).strip()
        if _matches(topic, heading) and len(content) >= 10:
            label = "古诗文网" if "gushiwen.cn" in url else "古文岛"
            return [_entry(heading + " · 原文", "阅读材料", url, label, _excerpt(content, 1000))]
    return []


def _reading(topic: str) -> list[Source]:
    if topic in _COURSE_PAGES:
        return _external_page(topic, _MOOC + _COURSE_PAGES[topic])
    if topic.startswith("诗经·"):
        topic = topic.rsplit("·", 1)[-1]
    query = quote('"' + topic + '"')
    results = _page("https://cn.bing.com/search?q=" + query)
    for item in results.xpath('//li[contains(@class,"b_algo")]//h2/a[@href]')[:10]:
        if not _matches(topic, item.text_content()):
            continue
        url = item.get("href").split("#")[0]
        if not url.startswith(_MOOC + "detail.htm?cid="):
            url = url.split("?")[0]
        try:
            material = _external_page(topic, url)
        except _FETCH_ERRORS:
            continue
        if material:
            return material
    return []


def _pdf(row: Source) -> list[Source]:
    # 此链接由对应的条目导出。只检查响应类型和文件头，避免下载整份文件。
    host = _WIKIS[row["source"]]
    url = "https://" + host + "/api/rest_v1/page/pdf/" + row["url"].rsplit("/", 1)[1]
    if _read(url, pdf=True) != b"%PDF-":
        return []
    return [_entry(row["title"] + "（PDF）", "文件", url, row["source"], _excerpt(row["text"], 180))]


def _video_score(topic: str, title: str) -> int:
    if not _matches(topic, title):
        return 0
    if re.search(r"吉他|弹唱|伴奏|翻唱|舞蹈|主题曲|电影《|钢琴谱", title.replace(topic, "")):
        return 0
    if re.search(r"MV\b|电影版|歌曲|招聘|带货|限时免费|领取资料|网盘|主题乐园|财经|边缘化|新闻|甲骨文公司|考前突击|备考经验|自考", title, re.I):
        return 0
    if len(topic) <= 2 and f"《{topic}》" not in title and not re.search(
        r"(?:^|[^\u3400-\u9fff])" + re.escape(topic), title
    ):
        return 0
    signals = re.findall(r"教授|公开课|精品课|百家讲坛|纪录片|科教|讲解|精讲|导读|赏析|解读|细读|教学|文言|语文|文学|散文|汉字|起源|通论|课堂|鉴赏|诵读|课程|学堂", title)
    university = re.search(r"[\u3400-\u9fff]{2,8}大学|北大", title.replace(topic, ""))
    return 1 + len(signals) * 2 + (3 if f"《{topic}》" in title else 0) + (5 if university else 0)


def _playback(topic: str, candidate_urls: dict[str, int], source: str) -> list[Source]:
    for url in sorted(candidate_urls, key=candidate_urls.get, reverse=True)[:2]:
        try:
            page = _page(url)
        except _FETCH_ERRORS:
            continue
        title = _clean(page.xpath("string(//h1/@title)") or page.xpath("string(//title)"))
        title = re.split(r"_哔哩哔哩|_CCTV节目官网", title)[0]
        if not _video_score(topic, title) or re.search(r"视频不见了|不存在|已删除|失效", title):
            continue
        intro = _clean(page.xpath('string(//meta[@name="description"]/@content)'))
        intro = re.split(r"视频播放量|视频作者|相关视频|作者简介|关注我|[Vv][Xx]|加群|https?://|微信|QQ|\d{7}", intro)[0].strip("- ,，")
        detail = "页面简介：" + _excerpt(intro, 150) if intro else "视频标题：" + title
        return [_entry(title[:120], "教学视频", url, source, detail)]
    return []


def _bilibili(topic: str) -> list[Source]:
    suffix = " 公开课" if topic in _COURSE_PAGES else " 讲解"
    if len(topic) <= 2:
        suffix = " 语文 讲解"
    search = "https://search.bilibili.com/all?keyword=" + quote(topic + suffix, safe="")
    page = _page(search)
    candidates = {}
    for link in page.xpath('//a[contains(@href,"/video/BV")][.//h3 or @title]'):
        match = re.fullmatch(r"(?:https:)?//www\.bilibili\.com/video/(BV[a-zA-Z0-9]{10})/?", link.get("href"))
        score = _video_score(topic, _clean(link.text_content()))
        if match and score > 1:
            candidates["https://www.bilibili.com/video/" + match[1] + "/"] = score
    return _playback(topic, candidates, "哔哩哔哩")


def _cctv(topic: str) -> list[Source]:
    search = "https://search.cctv.com/ifsearch.php?page=1&qtext=" + quote(topic, safe="")
    payload = json.loads(_read(search + "&sort=relevance&pageSize=10&type=video"))
    if not isinstance(payload, dict) or not isinstance(payload.get("list"), list):
        return []
    candidates = {}
    for item in payload["list"]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("urllink", ""))
        title = str(item.get("all_title", ""))
        score = _video_score(topic, title)
        educational = re.search("百家讲坛|跟着书本|讲坛|纪录片|中国诗词|国宝|读书|语文课|讲堂|经典咏流传|文化大观", title)
        if educational and score > 1 and re.fullmatch(r"https://tv\.cctv\.com/\d{4}/\d{2}/\d{2}/VIDE\w+\.shtml", url):
            candidates[url] = score
    return _playback(topic, candidates, "央视网")


def _collect(topic: str) -> list[Source]:
    end = time.monotonic() + _DEADLINE
    jobs = [
        _POOL.submit(_wiki, topic, "维基文库"),
        _POOL.submit(_wiki, topic, "维基百科"),
        _POOL.submit(_reading, topic),
        _POOL.submit(_dictionary, topic),
        _POOL.submit(_cctv, topic),
        _POOL.submit(_bilibili, topic),
    ]
    wait(jobs[:2], timeout=max(0, end - time.monotonic()))
    for task in jobs[:2]:
        if task.done() and not task.exception() and task.result():
            jobs.append(_POOL.submit(_pdf, task.result()[0]))
            break
    done, pending = wait(jobs, timeout=max(0, end - time.monotonic()))
    for task in pending:
        task.cancel()
    results = []
    seen = set()
    for task in jobs:
        if task not in done:
            continue
        try:
            rows = task.result()
        except _FETCH_ERRORS:
            continue
        for row in rows:
            if row["url"] in seen:
                continue
            if row["title"].endswith(" · 原文") and any(r["title"].endswith(" · 原文") for r in results):
                continue
            seen.add(row["url"])
            results.append(row)
    if not any(row["kind"] == "阅读材料" for row in results):
        results.append(_entry("查找高校资料 · " + topic, "检索入口",
                              "https://cn.bing.com/search?q=" + quote(topic + " site:edu.cn", safe=""), "必应", ""))
    if not any(row["kind"] == "教学视频" for row in results):
        results.append(_entry("搜索相关视频 · " + topic, "检索入口",
                              "https://search.bilibili.com/all?keyword=" + quote(topic, safe=""), "哔哩哔哩", ""))
    return results


def find_sources(title: str, course: str) -> list[Source]:
    """只接受简短篇名或课名。不得传入学生对话、个人资料或文件正文。"""
    subject = title.strip() or course.strip()
    work = re.search(r"《([^《》]+)》", subject)
    topic = _clean(work[1] if work else subject)
    if not re.fullmatch(r"[\w·•—（()） +\-，、：？！]{1,48}", topic) or not re.search(r"[\u3400-\u9fffa-zA-Z]", topic):
        return []
    if re.search(r"\d{6}|https?|手机号|身份证|联系方式|我叫|学校是|学号|密码|地址|微信|邮箱", topic, re.I):
        return []
    with _CACHE_LOCK:
        cached = _CACHE.get(topic)
        if cached and cached[0] > time.monotonic():
            _CACHE.move_to_end(topic)
            return [row.copy() for row in cached[1]]
    results = _collect(topic)
    kinds = {row["kind"] for row in results}
    ttl = 1800 if {"阅读材料", "教学视频"} <= kinds else 45
    with _CACHE_LOCK:
        _CACHE[topic] = time.monotonic() + ttl, results
        _CACHE.move_to_end(topic)
        while len(_CACHE) > 128:
            _CACHE.popitem(last=False)
    return [row.copy() for row in results]
