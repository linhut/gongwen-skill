"""新生成文档的可选长署名分行；不对既有文档做内容拆改。"""

import re


def split_long_signature(text: str) -> list[str]:
    """只在明确边界处断行；无把握时返回原文一行。"""
    original = (text or "").strip()
    if not original:
        return []
    lines = [x.strip() for x in original.splitlines() if x.strip()]
    if len(lines) > 1:
        return lines  # 用户已明确指定换行
    if len(original) <= 20:
        return [original]
    # 活动全称 + 办事机构后缀是可确认边界；其它机构名称不能仅按字符数裁切。
    match = re.fullmatch(r"(.+?运动会)(筹委会办公室|筹备委员会办公室)", original)
    if match:
        return [match.group(1), match.group(2)]
    return [original]
