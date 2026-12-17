"""公开讲稿按版本缓存音频及其词边界，个人答复只在当前账号的短期内存缓存中播放。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import tempfile
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from threading import Condition, Lock
from typing import Literal
from urllib.request import getproxies

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import store
from .lesson import AUDIO_DIR, SEGMENTS

router = APIRouter()
Voice = Literal["male", "female"]


@dataclass(frozen=True)
class VoicePreset:
    name: str
    rate: str
    pitch: str = "+0Hz"


VOICES = {
    "male": VoicePreset("zh-CN-YunyangNeural", rate="-14%", pitch="-6Hz"),
    "female": VoicePreset("zh-CN-XiaoxiaoNeural", rate="-8%"),
}
WELCOME = "初次相见，欢迎来到柿子智学。近来读书，有哪一处让你觉得费力？我们一起看看，再商量怎样学更合适。"
_NO_STORE = {"Cache-Control": "private, no-store"}
_PUBLIC_TEXT = frozenset([WELCOME, *(seg["narration"] for seg in SEGMENTS)])
_PRIVATE_SALT = os.urandom(32)
_log = logging.getLogger(__name__)


def _key(text: str, voice: str) -> str:
    # 默认音高沿用已有缓存。调音时连同词界重新合成，避免口型与板书错位。
    preset = VOICES[voice]
    pitch = "" if preset.pitch == "+0Hz" else f"|{preset.pitch}"
    payload = f"{preset.name}|{preset.rate}{pitch}|{text}".encode()
    if text in _PUBLIC_TEXT:
        return hashlib.sha1(payload).hexdigest()[:16]
    return hashlib.blake2s(payload, key=_PRIVATE_SALT, digest_size=16).hexdigest()


_PUBLIC = {_key(text, voice) for text in _PUBLIC_TEXT for voice in VOICES}


@dataclass
class Clip:
    key: str
    data: bytearray = field(default_factory=bytearray)
    marks: list[dict] = field(default_factory=list)
    changed: Condition = field(default_factory=Condition)
    expires: float = field(default_factory=lambda: time.monotonic() + 600)
    done: bool = False
    # 恢复课堂时播放器可能直接跳到段落中间，需要完整音轨才能处理 Range。
    require_range: bool = False
    local: bool = False

    def metadata(self, stream: bool, *, stream_timeout: float = 5) -> dict:
        # 一轮合成只做一次。新客户端在首批完整 MP3 帧到达后即可起播。
        with self.changed:
            ready = self.changed.wait_for(
                lambda: self.done or (stream and len(self.data) >= 1440),
                timeout=stream_timeout if stream else (24 if self.require_range else 15),
            )
            url = f"/api/edu/speech/{self.key}" if ready and self.data else ""
            return {
                "audioUrl": url,
                "audioMs": _duration(len(self.data)) if self.done else 0,
                "speechMarks": self.marks.copy() if url else [],
                "speechMarksUrl": f"{url}/marks" if url and not self.done else None,
                "localVoice": self.local,
            }

    def chunks(self):
        offset = 0
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.done or len(self.data) > offset)
                part = bytes(self.data[offset:])
                offset += len(part)
                done = self.done
            if part:
                yield part
            if done:
                return


_CLIPS: OrderedDict[tuple[str, str], Clip] = OrderedDict()
_cache_lock = Lock()
_lesson_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="lesson-tts")
_speech_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="dialogue-tts")
_local_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="local-tts")


def _duration(size: int) -> int:
    # Edge 输出 48 kbps 单声道 CBR MP3。词边界单独取自同次合成的 WordBoundary。
    return round(size * 1000 / 6000)


def _public_path(key: str) -> Path:
    legacy = AUDIO_DIR / f"{key}.mp3"
    if legacy.is_file() and legacy.stat().st_size >= 800:
        return legacy
    return store.DATA_DIR / "narration" / f"{key}.mp3"


def _timed_path(key: str) -> Path:
    return store.DATA_DIR / "narration" / f"{key}.timed.json"


def _load_public(key: str) -> Clip | None:
    """只读取一次原子写入的音频与时间戳对，损坏时可重建。"""
    try:
        saved = json.loads(_timed_path(key).read_bytes())
        data = bytearray(base64.b64decode(saved["audio"], validate=True))
        marks = saved["marks"]
        if len(data) >= 800 and isinstance(marks, list) and marks and all(
            isinstance(mark["text"], str) and 0 <= mark["startMs"] < mark["endMs"] for mark in marks
        ):
            return Clip(key, data, marks, done=True)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _save_public(clip: Clip) -> None:
    path = _timed_path(clip.key)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"audio": base64.b64encode(clip.data).decode("ascii"), "marks": clip.marks}
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(json.dumps(payload, ensure_ascii=False).encode())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def forget(owner: str) -> None:
    with _cache_lock:
        for clip in list(_CLIPS):
            if clip[0] == owner:
                del _CLIPS[clip]


def available() -> bool:
    return find_spec("edge_tts") is not None


@asynccontextmanager
async def _connection():
    """仅提前做 DNS、TCP 和 TLS。连接键必须与 edge-tts 实际使用的 SSL 上下文一致。"""
    connector = None
    try:
        import aiohttp
        from edge_tts.communicate import _SSL_CTX
        from edge_tts.constants import WSS_URL
        from yarl import URL

        if "wss" not in getproxies():
            connector = aiohttp.TCPConnector()
            request = aiohttp.ClientRequest("GET", URL(WSS_URL).origin(), ssl=_SSL_CTX)
            timeout = aiohttp.ClientTimeout(connect=1.5, sock_connect=1.5)
            connection = await connector.connect(request, traces=[], timeout=timeout)
            connection.release()
    except Exception as exc:
        # 库版本变化、设置了代理或预连接失败时，由 edge-tts 自己建立连接。
        _log.debug("语音预连接不可用 (%s)", type(exc).__name__)
        if connector:
            await connector.close()
        connector = None
    try:
        yield connector
    finally:
        if connector and not connector.closed:
            await connector.close()


async def _speak_when_ready(pending: Future) -> None:
    async with _connection() as connector:
        job = await asyncio.wrap_future(pending)
        if job is not None:
            await _produce(*job, connector=connector)


@contextmanager
def preconnect(enabled: bool):
    """请求独占工作线程和连接，命中缓存、异常或无需朗读时释放空闲连接。"""
    pending = Future() if enabled else None
    if pending:
        _speech_pool.submit(lambda: asyncio.run(_speak_when_ready(pending)))
    try:
        yield pending
    finally:
        if pending and not pending.done():
            pending.set_result(None)


async def _synth(clip: Clip, text: str, voice: str, connector=None) -> None:
    import aiohttp
    import edge_tts
    from edge_tts.exceptions import EdgeTTSException

    preset = VOICES[voice]
    for attempt in range(2):
        speech = edge_tts.Communicate(
            text, preset.name, rate=preset.rate, pitch=preset.pitch,
            boundary="WordBoundary", connect_timeout=4, receive_timeout=7,
            connector=connector if not attempt else None,
        )
        try:
            async for chunk in speech.stream():
                with clip.changed:
                    if chunk["type"] == "audio":
                        clip.data.extend(chunk["data"])
                        clip.changed.notify_all()
                    elif chunk["type"] == "WordBoundary":
                        start = chunk["offset"]
                        end = start + chunk["duration"]
                        clip.marks.append({
                            "text": chunk["text"],
                            "startMs": round(start / 10000),
                            "endMs": round(end / 10000),
                        })
            return
        except (aiohttp.ClientError, EdgeTTSException, OSError):
            # 首帧送出后不能在同一音轨上重新从头合成。
            if attempt or clip.data:
                raise
            with clip.changed:
                clip.marks.clear()
            await asyncio.sleep(0.2)


async def _produce(clip: Clip, text: str, voice: str, connector=None) -> None:
    from . import usage

    complete = False
    tried_local = False
    try:
        try:
            await asyncio.wait_for(_synth(clip, text, voice, connector), timeout=17 if clip.require_range else 9)
        except Exception as exc:
            _log.warning("在线语音合成失败 (%s)", type(exc).__name__)
            if clip.data:
                return
        # 已送出的流不能拼接另一条声轨。公共录音优先，设备语音只保留在内存。
        if not clip.data and not (text in _PUBLIC_TEXT and _public_path(clip.key).is_file()):
            from . import local_speech
            tried_local = True
            result = await asyncio.get_running_loop().run_in_executor(_local_pool, local_speech.synthesize, text, voice)
            if result:
                audio, marks = result
                with clip.changed:
                    clip.data.extend(audio)
                    clip.marks = marks
                    clip.local = True
        complete = len(clip.data) >= 800
        if complete and not clip.local and text in _PUBLIC_TEXT and clip.marks:
            _save_public(clip)
    except Exception as exc:
        # 上游不可用时仍可读文字。公共缓存写入失败不妨碍本次播放。
        _log.warning("语音合成或缓存写入失败 (%s)", type(exc).__name__)
    finally:
        with clip.changed:
            if not complete:
                clip.data.clear()
                clip.marks.clear()
                clip.expires = time.monotonic()
                if text in _PUBLIC_TEXT:
                    try:
                        legacy = _public_path(clip.key).read_bytes()
                        if len(legacy) >= 800:
                            clip.data.extend(legacy)
                            clip.expires += 30
                    except OSError:
                        pass
            clip.done = True
            clip.changed.notify_all()
        # 缓存命中不产生合成用量。在线失败后回退到本机时分别记账。
        duration = _duration(len(clip.data)) if complete else 0
        usage.speech("Edge TTS", len(text), 0 if tried_local else duration)
        if tried_local:
            usage.speech("Windows", len(text), duration)


def _lookup(owner: str, key: str) -> Clip | None:
    now = time.monotonic()
    for pair in list(_CLIPS):
        if _CLIPS[pair].expires <= now:
            del _CLIPS[pair]
    clip = _CLIPS.get((owner, key))
    if clip is None and not owner:
        clip = _load_public(key)
        if clip:
            _CLIPS[owner, key] = clip
    return clip


def _start(text: str, voice: str, pending: Future | None = None, *, require_range: bool = False) -> Clip:
    owner = "" if text in _PUBLIC_TEXT else store.user_id()
    key = _key(text, voice)
    with _cache_lock:
        clip = _lookup(owner, key)
        if clip is None:
            clip = Clip(key, require_range=require_range and bool(owner))
            _CLIPS[owner, key] = clip
            if pending:
                pending.set_result((clip, text, voice))
            else:
                pool = _lesson_pool if require_range else _speech_pool
                pool.submit(lambda: asyncio.run(_produce(clip, text, voice)))
        while len(_CLIPS) > 64:
            _CLIPS.popitem(last=False)
        return clip


def _resolve(key: str) -> Clip:
    owner = "" if key in _PUBLIC else store.user_id()
    with _cache_lock:
        clip = _lookup(owner, key)
    if clip is not None:
        return clip
    if not owner:
        try:
            data = _public_path(key).read_bytes()
            if len(data) >= 800:
                return Clip(key, bytearray(data), done=True)
        except OSError:
            pass
    elif re.fullmatch(r"[0-9a-f]{32}", key):
        # 只为当前学生仍有效的备课讲稿补录。查库和重新合成都在缓存锁外。
        from .courses import narrations
        from .preparation import current_narrations

        for text in current_narrations() + narrations():
            for voice in VOICES:
                if _key(text, voice) == key:
                    return _start(text, voice, require_range=True)
    raise HTTPException(404, "这段语音已失效，请查看文字。")


def audio_info(text: str, voice: str, pending: Future | None) -> dict:
    return _start(text, voice, pending).metadata(stream=pending is not None)


def preview(segments: list[dict]) -> dict[str, tuple[str, int]]:
    """总览只计算已有录音的时长，不因浏览页面请求媒体服务。"""
    result = {}
    for seg in segments:
        key = _key(seg["narration"], "male")
        with _cache_lock:
            clip = _lookup("", key)
        path = _public_path(key)
        size = path.stat().st_size if path.is_file() else 0
        if clip and clip.done:
            size = len(clip.data)
        result[seg["id"]] = ("", _duration(size))
    return result


def warm(segments: list[dict], voice: str = "male") -> dict[str, dict]:
    """并行补齐讲稿的成对音频和时间戳，离线时保留可用的旧录音。"""
    clips = {seg["id"]: _start(seg["narration"], voice, require_range=True) for seg in segments}
    tracks = {}
    for sid, clip in clips.items():
        info = clip.metadata(stream=False)
        if not info["audioUrl"] and clip.key not in _PUBLIC:
            # 暂时合成失败时保留可重试的地址，时长和词界仍以实际音频为准。
            info["audioUrl"] = f"/api/edu/speech/{clip.key}"
            info["speechMarksUrl"] = f"{info['audioUrl']}/marks"
        tracks[sid] = info
    return tracks


class SpeechBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=600)
    voice: Voice = "male"


@router.post("/speech")
def speak(body: SpeechBody, stream: bool = False) -> Response:
    clip = _start(body.text, body.voice)
    # 首次朗读等待本次合成的 12 秒重试窗口。首批帧一到立即返回。
    info = clip.metadata(stream, stream_timeout=13)
    if not info["audioUrl"]:
        raise HTTPException(503, "暂时无法朗读，请先阅读文字。")
    if stream:
        return JSONResponse(info, headers=_NO_STORE)
    return Response(bytes(clip.data), media_type="audio/mpeg", headers=_NO_STORE)


@router.get("/speech/{key}/marks")
def speech_marks(key: str) -> Response:
    info = _resolve(key).metadata(stream=False)
    if not info["audioUrl"]:
        raise HTTPException(503, "本次语音已中断。")
    return JSONResponse({"speechMarks": info["speechMarks"], "audioMs": info["audioMs"]}, headers=_NO_STORE)


@router.get("/speech/{key}")
def play(key: str, request: Request) -> Response:
    clip = _resolve(key)
    requested = request.headers.get("range")
    if not clip.require_range and not clip.done and requested in (None, "bytes=0-"):
        return StreamingResponse(
            clip.chunks(), media_type="audio/mpeg", headers={**_NO_STORE, "Accept-Ranges": "none"},
        )
    if not clip.done:
        clip.metadata(stream=False)
    if not clip.done or not clip.data:
        raise HTTPException(503, "本次语音已中断。")
    audio = bytes(clip.data)
    headers = {"Accept-Ranges": "bytes", **_NO_STORE}
    if requested is None:
        return Response(audio, media_type="audio/mpeg", headers=headers)

    # 浏览器从中断位置继续播放时会重新请求部分 MP3 数据。
    size = len(audio)
    match = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", requested)
    if not match or not any(match.groups()):
        return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    start, end = match.groups()
    first = int(start) if start else max(0, size - int(end))
    last = min(int(end), size - 1) if start and end else size - 1
    if first > last:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    headers["Content-Range"] = f"bytes {first}-{last}/{size}"
    return Response(audio[first:last+1], status_code=206, media_type="audio/mpeg", headers=headers)
