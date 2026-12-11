"""Audio file byte decoding and normalization to 16kHz mono float32."""

from __future__ import annotations

import io
from math import gcd
from pathlib import Path
import wave
import numpy as np
from scipy.signal import resample_poly

MAX_IMPORT_AUDIO_BYTES = 20 * 1024 * 1024  # 20 MB raw limit
MAX_IMPORT_AUDIO_SECONDS = 60


def _decode_with_wave(data: bytes) -> tuple[np.ndarray, int]:
    """Decode uncompressed PCM WAV bytes using Python's built-in wave module."""
    with wave.open(io.BytesIO(data), "rb") as wf:
        channels = max(1, wf.getnchannels())
        sample_width = wf.getsampwidth()
        sample_rate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if sample_width == 1:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sample_width == 2:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sample_width == 4:
        arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"不支持的 WAV 采样位深 ({sample_width * 8}-bit)，请转换为 16-bit WAV。")

    usable = (arr.size // channels) * channels
    if usable == 0:
        return np.empty(0, dtype=np.float32), sample_rate
    return arr[:usable].reshape(-1, channels), sample_rate


def _decode_raw_audio(data: bytes, filename: str) -> tuple[np.ndarray, int]:
    """Decode audio bytes using soundfile when available, falling back to wave for WAV files."""
    ext = Path(filename).suffix.lower()
    try:
        import soundfile as sf
    except ImportError:
        sf = None

    if sf is not None:
        try:
            audio, sample_rate = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
            return np.asarray(audio, dtype=np.float32), int(sample_rate)
        except Exception as exc:
            if ext != ".wav":
                raise ValueError(
                    f"无法解析音频文件「{filename}」：当前环境支持 WAV / MP3 / FLAC / OGG，请确认文件未损坏或转码后重试。"
                ) from exc

    if ext == ".wav" or data[:4] == b"RIFF":
        try:
            return _decode_with_wave(data)
        except Exception as exc:
            raise ValueError(f"WAV 文件解析失败：{exc}") from exc

    raise ValueError(
        f"当前运行环境暂不支持直接解析「{ext or '未知'}」格式，请先转为 WAV / MP3 / FLAC / OGG 或通过界面上传。"
    )


def decode_audio_bytes(
    data: bytes,
    filename: str,
    target_sample_rate: int = 16000,
    max_seconds: int = MAX_IMPORT_AUDIO_SECONDS,
) -> np.ndarray:
    """Decode uploaded audio bytes into clipped 16kHz mono float32 samples in [-1.0, 1.0]."""
    if not data:
        raise ValueError("音频文件为空，请选择包含人声的有效音频文件。")
    if len(data) > MAX_IMPORT_AUDIO_BYTES:
        raise ValueError("音频文件过大（最大支持 20 MB），请截取 1 分钟以内片段后导入。")

    audio_2d, src_rate = _decode_raw_audio(data, filename)
    if audio_2d.size == 0 or src_rate <= 0:
        raise ValueError("音频文件不包含有效采样数据。")

    mono = audio_2d.mean(axis=1).astype(np.float32) if audio_2d.shape[1] > 1 else audio_2d[:, 0].astype(np.float32)

    max_src_samples = int(max(1, max_seconds) * src_rate)
    if mono.size > max_src_samples:
        mono = mono[:max_src_samples]

    if src_rate != target_sample_rate and mono.size > 0:
        divisor = gcd(src_rate, target_sample_rate)
        up = target_sample_rate // divisor
        down = src_rate // divisor
        mono = resample_poly(mono, up, down).astype(np.float32)

    return np.clip(mono, -1.0, 1.0).astype(np.float32)
