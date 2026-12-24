<!--
(c) 2026 Jose AI (https://www.linhut.cn)
https://github.com/linhut/gongwen-skill
Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
-->

<div align="center">

# Gongwen Skill · Chinese Official-Document Toolkit

[简体中文](./README.md) · **English**

<img src="./logo/2026-08-19_11-17-43.png" alt="Gongwen Skill" width="760">

An all-in-one **generation + optimization** toolkit for Chinese official documents (`.docx`), built on the national standard **GB/T 9704《Format for Official Documents of Party and Government Organs》**. 33 sub-commands cover **generation** (templates / Markdown-to-document / one-shot drafts), **optimization** (format check & auto-fix / native Word revisions & comment-based polishing / style learning / fact-checking / anti-fabrication checks / writing-style fingerprint), and **layout injection** (masthead / record / page numbers). Fully self-contained — clone and run, with native support for **DeepSeek Harness (DSH)** and agents such as Claude Code / Cursor / Codex. Also listed in the **WorkBuddy Skill Marketplace** (search "公文全流程处理专家").

By [linhut](https://github.com/linhut) · PolyForm Noncommercial License · Derived from the open-source desktop project [AI 公文智能优化助手](https://github.com/linhut/document-ai-assistant).

If this project solves a real problem for you, please give it a [Star](https://github.com/linhut/gongwen-skill).

<a href="https://qm.qq.com/cgi-bin/qm/qr?k=1105684117"><img src="https://img.shields.io/badge/QQ%20Group-1105684117-12B7F5" alt="QQ Group 1105684117"></a>
[![CI](https://img.shields.io/badge/CI-Passing-brightgreen)](https://github.com/linhut/gongwen-skill/actions)
[![PyPI](https://img.shields.io/pypi/v/gongwen-skill)](https://pypi.org/project/gongwen-skill/)
[![License: PolyForm NC](https://img.shields.io/badge/License-PolyForm%20NC-orange.svg)](./LICENSE)

</div>

> **Confidentiality note**: Never input classified information into any networked AI tool. Format checking and repair in this tool are performed **locally by a pure Python program** that processes local files and does not upload document bodies; content polishing and fact-checking require AI to read the document, so the text passes through the AI model service you use. Declassify sensitive material before processing; official issuance must still go through your organization's review process (outputs are drafts only).

---

## What it is

Gongwen Skill turns the tedious, error-prone work of formatting and reviewing Chinese official documents into repeatable commands. Point it at a `.docx` and it will check and repair formatting against GB/T 9704, polish wording with native Word tracked changes and comments, learn a house style from sample documents, and inject masthead/footer/page numbers — without a database, web framework, or desktop client.

It ships as an agent-callable Skill and works with DeepSeek Harness (DSH), WorkBuddy, Claude Code, Cursor, Codex and other agent platforms.

## Highlights

- **GB/T 9704 compliance**: format check and auto-fix for fonts, sizes, line spacing, indentation, headings and more.
- **Native Word revisions**: wording-polish output uses real tracked changes + comments + change notes, reviewable in Word.
- **27 document types**: notices, requests, reports, letters, meeting minutes, speeches and more.
- **Style learning**: extract a house style from a standard document and generate a reusable template.
- **Anti-fabrication & fact checks**: machine checks that flag invented or unverifiable content.
- **Layout injection**: masthead (版头), record (版记) and page numbers in one pass.
- **Fully local**: no network egress for document bodies; optional font subsetting/rendering.

## Quick start

```bash
pip install gongwen-skill              # Python CLI
# or
npm i -g gongwen-skill                 # DSH plugin

python -m gongwen --help               # list all commands
python -m gongwen --version
```

See the [Chinese README](./README.md) for the full capability map, per-command manuals and FAQ.

## License

**PolyForm Noncommercial License 1.0.0** · **(c) 2026 Jose AI** · https://www.linhut.cn

The source is public. **Personal, study, educational, research and other noncommercial uses are free** under the license. **Commercial use requires a prior commercial license**, including commercial integration, paid services, SaaS, internal business processes, or commercial redistribution.

Government institutions, educational institutions, charitable organizations, public research organizations, public-safety/health and environmental-protection organizations are noncommercial parties under the license definition and may use the software free of charge.

For commercial licensing, please contact us via [Issues](https://github.com/linhut/gongwen-skill/issues) or email root@linhut.cn.

> Versioning note: Starting from this release the project moves from the MIT License to PolyForm Noncommercial 1.0.0. Previously released versions (v2.36.0 and earlier) remain licensed under the original MIT License and are unaffected.

Full license text: [LICENSE](./LICENSE). This Skill is derived from the open-source project [AI 公文智能优化助手](https://github.com/linhut/document-ai-assistant); the format engine and rule YAMLs remain under their original license.

## Links

- GitHub: https://github.com/linhut/gongwen-skill
- GitCode: https://gitcode.com/linhut/gongwen-skill
- AtomGit: https://atomgit.com/linhut/gongwen-skill
- Email: [root@linhut.cn](mailto:root@linhut.cn)
