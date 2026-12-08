"""Language presets and script validation helpers for single and mixed-language ASR."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

_HANGUL_RE = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")
_KANA_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


@dataclass(frozen=True, slots=True)
class LanguagePreset:
    """Configuration profile for single-language or code-switching ASR."""

    code: str
    label: str
    mode: str
    sherpa_lang: str
    allowed_langs: tuple[str, ...]
    primary_fallback: str
    openai_lang: Optional[str]
    openai_prompt: str


LANGUAGE_PRESETS: dict[str, LanguagePreset] = {
    "zh_en": LanguagePreset(
        code="zh_en",
        label="中英混搭（推荐）",
        mode="mixed",
        sherpa_lang="auto",
        allowed_langs=("zh", "en"),
        primary_fallback="zh",
        openai_lang=None,
        openai_prompt="以下为中文和英文混合会议对话，请保留中英文原文与标点。",
    ),
    "zh": LanguagePreset(
        code="zh",
        label="纯中文（普通话）",
        mode="single",
        sherpa_lang="zh",
        allowed_langs=("zh",),
        primary_fallback="zh",
        openai_lang="zh",
        openai_prompt="以下为普通话会议对话，请输出简体中文并添加标点。",
    ),
    "en": LanguagePreset(
        code="en",
        label="纯英文（English）",
        mode="single",
        sherpa_lang="en",
        allowed_langs=("en",),
        primary_fallback="en",
        openai_lang="en",
        openai_prompt="Transcribe this English meeting conversation with proper punctuation.",
    ),
    "ja_en": LanguagePreset(
        code="ja_en",
        label="日英混搭（日+英）",
        mode="mixed",
        sherpa_lang="auto",
        allowed_langs=("ja", "en"),
        primary_fallback="ja",
        openai_lang=None,
        openai_prompt="日本語と英語が混在する会議音声です。適切な句読点を付けて文字起こししてください。",
    ),
    "ja": LanguagePreset(
        code="ja",
        label="纯日语（日本語）",
        mode="single",
        sherpa_lang="ja",
        allowed_langs=("ja",),
        primary_fallback="ja",
        openai_lang="ja",
        openai_prompt="日本語の会議音声です。句読点を付けて文字起こししてください。",
    ),
    "zh_ja": LanguagePreset(
        code="zh_ja",
        label="中日混搭（中+日）",
        mode="mixed",
        sherpa_lang="auto",
        allowed_langs=("zh", "ja"),
        primary_fallback="zh",
        openai_lang=None,
        openai_prompt="以下为中文与日语混合会议对话，请分别保留中文与日文原文。",
    ),
    "yue_zh_en": LanguagePreset(
        code="yue_zh_en",
        label="粤中英混搭",
        mode="mixed",
        sherpa_lang="auto",
        allowed_langs=("yue", "zh", "en"),
        primary_fallback="yue",
        openai_lang=None,
        openai_prompt="以下為粵語、普通話及英語混合會議對話。",
    ),
    "yue": LanguagePreset(
        code="yue",
        label="纯粤语（廣東話）",
        mode="single",
        sherpa_lang="yue",
        allowed_langs=("yue",),
        primary_fallback="yue",
        openai_lang="zh",
        openai_prompt="以下為粵語會議對話，請保留粵語用詞。",
    ),
    "ko": LanguagePreset(
        code="ko",
        label="纯韩语（한국어）",
        mode="single",
        sherpa_lang="ko",
        allowed_langs=("ko",),
        primary_fallback="ko",
        openai_lang="ko",
        openai_prompt="한국어 회의 음성입니다.",
    ),
    "auto": LanguagePreset(
        code="auto",
        label="全语种自动（中/英/日/韩/粤）",
        mode="mixed",
        sherpa_lang="auto",
        allowed_langs=("zh", "en", "ja", "ko", "yue"),
        primary_fallback="",
        openai_lang=None,
        openai_prompt="",
    ),
}


def get_language_preset(code: str) -> LanguagePreset:
    """Resolve preset by code, defaulting safely to zh_en for unknown values."""
    normalized = (code or "").strip().lower()
    return LANGUAGE_PRESETS.get(normalized, LANGUAGE_PRESETS["zh_en"])


def list_language_presets() -> list[dict[str, str]]:
    """Serialize language presets for API / UI selectors."""
    return [
        {"code": p.code, "label": p.label, "mode": p.mode}
        for p in LANGUAGE_PRESETS.values()
    ]


def extract_lang_code(raw_tag: str) -> str:
    """Extract normalized language token from SenseVoice tag such as '<|zh|>'."""
    return (raw_tag or "").strip().strip("<|>").lower()


def contains_disallowed_script(text: str, allowed_langs: tuple[str, ...]) -> bool:
    """Check whether decoded text contains characters from an excluded writing system."""
    allowed = set(allowed_langs)
    if "ko" not in allowed and _HANGUL_RE.search(text):
        return True
    if "ja" not in allowed and _KANA_RE.search(text):
        return True
    if not ({"zh", "ja", "yue"} & allowed) and _CJK_RE.search(text):
        return True
    return False
