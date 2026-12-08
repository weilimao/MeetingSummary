"""Unit tests for Silero VAD chime filtering, transcript sanitization, and language presets."""

from __future__ import annotations

from pathlib import Path
import wave
import numpy as np

from src.core.speech_gate import (
    SileroSpeechGate,
    is_meaningful_transcript,
    is_non_speech_event,
)
from src.shared.languages import (
    contains_disallowed_script,
    extract_lang_code,
    get_language_preset,
    list_language_presets,
)


def test_language_presets_and_script_guards() -> None:
    """Verify mixed/single language presets and disallowed script detection."""
    presets = {item["code"]: item for item in list_language_presets()}
    assert {"zh_en", "ja_en", "zh_ja", "yue_zh_en", "zh", "en", "ja", "ko", "yue", "auto"} <= set(presets)

    zh_en = get_language_preset("zh_en")
    assert zh_en.mode == "mixed"
    assert zh_en.sherpa_lang == "auto"
    assert zh_en.allowed_langs == ("zh", "en")
    assert zh_en.primary_fallback == "zh"

    ja_en = get_language_preset("ja_en")
    assert ja_en.allowed_langs == ("ja", "en")
    assert ja_en.primary_fallback == "ja"

    assert extract_lang_code("<|zh|>") == "zh"
    assert contains_disallowed_script("비아찬수.", ("zh", "en")) is True
    assert contains_disallowed_script("こんにちは", ("zh", "en")) is True
    assert contains_disallowed_script("Hello 世界 123", ("zh", "en")) is False
    assert contains_disallowed_script("会議でAPIを確認します", ("ja", "en")) is False
    assert contains_disallowed_script("中文测试", ("en",)) is True


def test_punctuation_and_non_speech_event_filters() -> None:
    """Verify punctuation-only noise outputs and SenseVoice non-speech tags are rejected."""
    for junk in ("", ".", "。", "...", " ?! ", "——"):
        assert is_meaningful_transcript(junk) is False
    for valid in ("好的", "OK", "9点开会", "A1"):
        assert is_meaningful_transcript(valid) is True

    assert is_non_speech_event("<|BGM|>") is True
    assert is_non_speech_event("<|Laughter|>") is True
    assert is_non_speech_event("<|NOSPEECH|>") is True
    assert is_non_speech_event("<|Speech|>") is False
    assert is_non_speech_event("") is False


def test_silero_speech_gate_blocks_chimes_and_passes_speech() -> None:
    """Verify Silero VAD rejects synthetic chimes/noise and preserves real human speech."""
    vad_model = Path("models/silero_vad.onnx")
    zh_wav = Path("models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/test_wavs/zh.wav")
    if not vad_model.is_file() or not zh_wav.is_file():
        return

    gate = SileroSpeechGate(vad_model, threshold=0.35, enabled=True)

    # Pure 880Hz beep and two-tone ding-dong notification chime must be rejected
    t = np.linspace(0, 0.8, 12800, endpoint=False, dtype=np.float32)
    beep = (0.3 * np.sin(2 * np.pi * 880 * t)).astype(np.float32)
    assert gate.filter_speech(beep, 16000) is None

    t1 = np.linspace(0, 0.25, 4000, endpoint=False, dtype=np.float32)
    chime = np.concatenate(
        [0.3 * np.sin(2 * np.pi * 1046 * t1), 0.3 * np.sin(2 * np.pi * 1318 * t1)]
    ).astype(np.float32)
    assert gate.filter_speech(chime, 16000) is None

    rng = np.random.default_rng(42)
    noise = (0.04 * rng.standard_normal(12800)).astype(np.float32)
    assert gate.filter_speech(noise, 16000) is None

    with wave.open(str(zh_wav), "rb") as wf:
        sr = wf.getframerate()
        pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    # Quiet laptop mic speech (RMS=0.002) must retain full utterance onset & content
    orig_rms = float(np.sqrt(np.mean(pcm**2)))
    quiet_pcm = pcm * (0.002 / orig_rms)
    filtered = gate.filter_speech(quiet_pcm, sr)
    assert filtered is not None
    assert filtered.size >= int(pcm.size * 0.85)

    # Pure speech extraction for voiceprints must strip added leading/trailing silence
    padded_pcm = np.concatenate([np.zeros(16000, dtype=np.float32), pcm, np.zeros(16000, dtype=np.float32)])
    pure = gate.extract_pure_speech(padded_pcm, sr)
    assert pure is not None
    assert 16000 < pure.size < pcm.size
