"""在本机转写浏览器录音，不保存学生的原始音频，也不在请求时下载权重。"""
from __future__ import annotations

import hashlib
import io
import logging
import os
from functools import lru_cache
from itertools import chain
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)
router = APIRouter()
_mic = Lock()
_TYPES = {
    "audio/webm", "audio/ogg", "audio/mp4", "audio/wav", "audio/x-wav", "audio/mpeg",
}
_SAMPLE_RATE = 16000

# FunASR / Alibaba Group, SenseVoiceSmall，使用 k2-fsa 2024-07-17 的 INT8 导出。
# https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html
# https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE
_MODEL_DIR = Path(__file__).resolve().parents[2] / ".runtime" / "asr-sensevoice"
_WEIGHTS = {
    "model.int8.onnx": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
    "tokens.txt": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
}
_ASR_ERRORS = (ImportError, RuntimeError, OSError, ValueError)


@lru_cache(maxsize=1)
def _sense_voice():
    if os.getenv("KAKI_ASR_ENGINE") == "whisper":
        return None
    directory = Path(os.getenv("KAKI_SENSEVOICE_DIR") or _MODEL_DIR)
    try:
        # 不完整或不匹配的模型在进入原生识别器之前拒绝加载。
        for name, expected in _WEIGHTS.items():
            path = directory / name
            if not path.is_file():
                logger.warning("SenseVoice 缺少 %s，改用本机 Whisper。", name)
                return None
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            if digest != expected:
                logger.warning("SenseVoice 的 %s 校验失败，改用本机 Whisper。", name)
                return None
        from sherpa_onnx import OfflineRecognizer
        from faster_whisper.vad import get_vad_model

        get_vad_model()
        return OfflineRecognizer.from_sense_voice(
            model=str(directory / "model.int8.onnx"),
            tokens=str(directory / "tokens.txt"),
            language="zh",
            use_itn=True,
            num_threads=min(4, os.cpu_count() or 2),
        )
    except _ASR_ERRORS as exc:
        logger.warning("SenseVoice 加载失败（%s），改用本机 Whisper。", type(exc).__name__)
        return None


def _fast_text(recognizer, samples) -> str:
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    # 使用 Whisper 已随包提供的 Silero VAD，过滤无语音录音，保留句中停顿。
    speech = get_speech_timestamps(samples, VadOptions(min_speech_duration_ms=100))
    if not speech:
        return ""
    stream = recognizer.create_stream()
    stream.accept_waveform(_SAMPLE_RATE, samples)
    recognizer.decode_stream(stream)
    return stream.result.text.strip()


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel

    model = os.getenv("KAKI_WHISPER_MODEL") or os.getenv("WORKSPACE_WHISPER_MODEL")
    cache = Path.home() / ".cache" / "whisper-models"
    if not model:
        model = "large-v3-turbo" if (cache / "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo").is_dir() else "small"
    return WhisperModel(
        model,
        download_root=str(cache) if cache.is_dir() else None,
        device=os.getenv("WORKSPACE_WHISPER_DEVICE", "cpu"),
        compute_type=os.getenv("WORKSPACE_WHISPER_COMPUTE_TYPE", "int8"),
        cpu_threads=min(6, os.cpu_count() or 4),
        local_files_only=True,
    )


def _decode(data: bytes):
    import av
    import numpy as np

    mono = av.AudioResampler(format="flt", layout="mono", rate=_SAMPLE_RATE)
    sound = []
    total = 0
    try:
        with av.open(io.BytesIO(data), metadata_errors="ignore", options={"protocol_whitelist": "pipe"}) as media:
            if not media.streams.audio:
                raise HTTPException(422, "录音里没有声音，请重新录制。")
            for frame in chain(media.decode(audio=0), [None]):
                for part in mono.resample(frame):
                    total += part.samples
                    # MediaRecorder 尾帧略有延迟，容纳约半秒的编码余量。
                    if total > 30.5 * _SAMPLE_RATE:
                        raise HTTPException(413, "请把每次发言控制在 30 秒内。")
                    sound.append(part.to_ndarray().ravel())
    except (av.FFmpegError, ValueError, IndexError) as exc:
        raise HTTPException(422, "这段录音无法读取，请重新录制。") from exc
    if total < 0.2 * _SAMPLE_RATE:
        raise HTTPException(422, "录音太短，请再说一遍。")
    return np.concatenate(sound)


def _text(samples) -> str:
    recognizer = _sense_voice()
    if recognizer is not None:
        try:
            return _fast_text(recognizer, samples)
        except _ASR_ERRORS as exc:
            logger.warning("SenseVoice 解码失败（%s），改用本机 Whisper。", type(exc).__name__)

    segments, _ = _model().transcribe(
        samples, language="zh", beam_size=3, temperature=0,
        condition_on_previous_text=False, vad_filter=True, without_timestamps=True,
        initial_prompt="大学语文，古诗鉴赏，诗词炼字，王安石《泊船瓜洲》，学习计划。",
        hotwords="春风又绿江南岸，绿字，到字，过字，炼字",
        vad_parameters={"min_silence_duration_ms": 450},
    )
    return "".join(s.text.strip() for s in segments if s.no_speech_prob < 0.65)


def _unavailable(exc: Exception) -> HTTPException:
    logger.warning("本机语音识别不可用（%s）。", type(exc).__name__)
    if isinstance(exc, ImportError):
        detail = "本机缺少语音识别依赖。"
    elif isinstance(exc, (OSError, ValueError)):
        detail = "无法读取本机的语音模型或音频组件。"
    else:
        detail = "本机语音识别暂时无法运行。"
    return HTTPException(503, detail + "可以改用文字。")


def recognize(data: bytes) -> str:
    try:
        samples = _decode(data)
        with _mic:
            text = _text(samples)
    except _ASR_ERRORS as exc:
        raise _unavailable(exc) from exc
    if not any(char.isalnum() for char in text):
        raise HTTPException(422, "没有听清，请靠近麦克风再试一次。")
    return text


@router.post("/transcribe/prepare")
def prepare() -> dict:
    """录音时提前加载语言模型、语音检测和音频解码器。"""
    try:
        with _mic:
            import av  # noqa: F401

            if _sense_voice() is None:
                _model()
    except _ASR_ERRORS as exc:
        raise _unavailable(exc) from exc
    return {"ready": True}


@router.post("/transcribe")
async def transcribe(request: Request) -> dict:
    mime = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if mime not in _TYPES:
        raise HTTPException(415, "暂时无法识别这种录音格式，可以改用文字。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 5 * 1024 * 1024:
            raise HTTPException(413, "录音文件过大，请缩短后再试。")
        data.extend(chunk)
    return {"text": await run_in_threadpool(recognize, bytes(data))}
