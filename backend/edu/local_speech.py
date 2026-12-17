"""仅在在线语音失败时使用本机简体中文声音。讲稿和录音只通过进程管道传递。"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import wave
from pathlib import Path


def _pipe(command: list[str], data: bytes, timeout: int) -> bytes:
    return subprocess.run(
        command, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        check=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout


def _boundaries(words: list[dict], audio: bytes) -> list[dict]:
    with wave.open(io.BytesIO(audio), "rb") as track:
        length = round(1000 * track.getnframes() / track.getframerate())
    marks = []
    for index, word in enumerate(words):
        start = word["startMs"]
        # WinRT 的中文语音通常只提供词起点，用下一词起点或原始录音终点界定区间。
        stop = words[index + 1]["startMs"] if index + 1 < len(words) else length
        if not 0 <= start < stop <= length or not word["text"]:
            return []
        if word["durationMs"] > 0:
            stop = min(stop, start + word["durationMs"])
        marks.append({"text": word["text"], "startMs": start, "endMs": stop})
    return marks


def synthesize(text: str, voice: str) -> tuple[bytes, list[dict]] | None:
    if os.name != "nt" or not text.strip() or voice not in {"male", "female"}:
        return None
    ffmpeg = shutil.which("ffmpeg")
    shell = shutil.which("powershell.exe")
    if not shell or not ffmpeg:
        return None
    try:
        payload = json.dumps({"text": text, "voice": voice}).encode()
        # WinRT 语音释放资源需要多线程单元，否则隐藏窗口的 PowerShell 可能卡在退出阶段。
        data = _pipe([
            shell, "-MTA", "-NoProfile", "-NoLogo", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(Path(__file__).with_suffix(".ps1")),
        ], payload, timeout=10)
        result = json.loads(data)
        wav = base64.b64decode(result["audio"], validate=True)
        marks = _boundaries(result["words"], wav)
        if not marks:
            return None
        # 与 tts._duration 共用 48 kbps 恒定码率，去掉非音频头和索引帧。
        audio = _pipe([
            ffmpeg, "-v", "error", "-f", "wav", "-i", "pipe:0", "-ac", "1", "-ar", "24000",
            "-c:a", "libmp3lame", "-b:a", "48k", "-write_xing", "0", "-id3v2_version", "0",
            "-f", "mp3", "pipe:1",
        ], wav, timeout=5)
        return (audio, marks) if len(audio) >= 800 else None
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, wave.Error, EOFError):
        return None
