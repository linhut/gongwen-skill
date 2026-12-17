"""命令（令）签发令号的草稿/正式状态，不推断或编造令号。"""


def command_signing_status(doc_type: str, choice: str = "draft", doc_number: str = "",
                           signer: str = "") -> dict | None:
    if doc_type != "command":
        if choice != "draft" or doc_number:
            raise ValueError("签发令号选择仅适用于命令（令）")
        return None
    if choice == "signed":
        if not doc_number.strip():
            raise ValueError("正式签发必须提供真实令号；也可选择 draft 保留待签发草稿")
        if not signer.strip():
            raise ValueError("正式签发必须提供真实签署机关/负责人；不得自动编造")
        return {"status": "signed", "doc_number": doc_number.strip(), "requires_review": True}
    if doc_number.strip():
        raise ValueError("已提供令号时请选择 signed，或移除令号后保留 draft 草稿")
    return {"status": "draft", "doc_number": None, "requires_review": True,
            "choices": ["补充真实令号后选择 signed", "保留待签发草稿"]}
