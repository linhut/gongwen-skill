"""匿名版头实样参数；机关、文号、签发人始终由用户输入或本机设置提供。"""

OFFICIAL_SAMPLE_HEADER = {
    "size": 50,
    "color": "FF0000",
    "font": "方正小标宋简体",
    "char_scale": 35,
    "letter_spacing_pt": 0.7,
    "line_spacing_pt": 80,
    "doc_number_line_spacing_pt": 20,
    "blank_lines": 0,
    "border_color": "FF0000",
    "border_to_body_mm": 20,
    "single_line_org": True,
}


def header_preset(name: str) -> dict:
    """返回参数副本。默认/空预设完全不改变既有版头行为。"""
    if name in (None, "", "standard"):
        return {}
    if name == "official-sample":
        return dict(OFFICIAL_SAMPLE_HEADER)
    raise ValueError("不支持的版头预设: %s" % name)
