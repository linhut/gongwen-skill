"""朗读件可选题头：发言人信息与日期完全由调用者提供。"""

import re


def speech_heading_lines(speaker: str = "", date: str = "") -> list[str]:
    """仅返回用户明确提供的行；不推断姓名、职务或日期。"""
    rows = []
    for item in (speaker, date):
        val = (item or "").strip()
        if val:
            if "\n" in val or "\r" in val:
                raise ValueError("发言人信息与题头日期须分别为单行")
            rows.append(val)
    return rows


_SPEECH_DATE_RE = re.compile(r"^（(?:\d{4}|[〇一二三四五六七八九]{4})年.+日）$")


def is_speech_date(text: str) -> bool:
    return bool(_SPEECH_DATE_RE.fullmatch((text or "").strip()))
