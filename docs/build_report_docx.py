#!/usr/bin/env python
"""把 docs/设计报告.md 转成可直接提交的 .docx。

为什么要自己写而不是用 pandoc：评审机器上不一定有 pandoc，但一定有 Python；
本文件只用 python-docx，支持报告实际用到的语法子集（标题/表格/代码块/
无序列表/引用/加粗/分隔线）。改报告只改 .md，再跑一次本脚本即可。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Cm

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "设计报告.md"
DST = ROOT / "docs" / "设计报告.docx"

CJK_BODY = "宋体"
CJK_HEAD = "黑体"
MONO = "Consolas"


def set_cjk(run, font_cjk: str, font_ascii: str | None = None) -> None:
    """python-docx 不设 eastAsia 时，中文会退回主题字体，标题会变成等线。"""
    run.font.name = font_ascii or font_cjk
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), font_cjk)
    rfonts.set(qn("w:ascii"), font_ascii or font_cjk)
    rfonts.set(qn("w:hAnsi"), font_ascii or font_cjk)


def add_inline(par, text: str, size: float = 10.5, cjk: str = CJK_BODY) -> None:
    """处理 **加粗** 与 `代码`，其余按普通文本。"""
    for piece in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if not piece:
            continue
        if piece.startswith("**") and piece.endswith("**"):
            r = par.add_run(piece[2:-2])
            r.bold = True
        elif piece.startswith("`") and piece.endswith("`"):
            r = par.add_run(piece[1:-1])
            r.font.name = MONO
            r.font.size = Pt(size - 1)
            r.font.color.rgb = RGBColor(0xB0, 0x30, 0x30)
            continue
        else:
            r = par.add_run(piece)
        r.font.size = Pt(size)
        set_cjk(r, cjk)


def flush_table(doc: Document, rows: list[str]) -> None:
    grid = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    grid = [r for r in grid if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in r)]
    if not grid:
        return
    head, body = grid[0], grid[1:]
    t = doc.add_table(rows=1, cols=len(head))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, cell in enumerate(head):
        p = t.rows[0].cells[i].paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        add_inline(p, cell, size=9.5)
        for r in p.runs:
            r.bold = True
    for row in body:
        cells = t.add_row().cells
        for i, val in enumerate(row[: len(head)]):
            add_inline(cells[i].paragraphs[0], val, size=9)
    doc.add_paragraph()


def build() -> Path:
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Cm(2.6)
    sec.top_margin = sec.bottom_margin = Cm(2.4)
    style = doc.styles["Normal"]
    style.font.size = Pt(10.5)
    style.font.name = CJK_BODY
    style.element.rPr.rFonts.set(qn("w:eastAsia"), CJK_BODY)

    lines = SRC.read_text(encoding="utf-8").splitlines()
    i, n = 0, len(lines)
    table_buf: list[str] = []
    code_buf: list[str] = []
    in_code = False

    while i < n:
        line = lines[i]

        if line.startswith("```"):
            if in_code:
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(0.6)
                p.paragraph_format.space_before = Pt(4)
                p.paragraph_format.space_after = Pt(4)
                r = p.add_run("\n".join(code_buf))
                r.font.name = MONO
                r.font.size = Pt(8.5)
                code_buf = []
                in_code = False
            else:
                in_code = True
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        if line.strip().startswith("|"):
            table_buf.append(line)
            i += 1
            continue
        if table_buf:
            flush_table(doc, table_buf)
            table_buf = []

        s = line.rstrip()
        if not s.strip():
            i += 1
            continue
        if re.fullmatch(r"-{3,}", s.strip()):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            add_inline(p, "─" * 46, size=9)
            i += 1
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            level, text = len(m.group(1)), m.group(2)
            if level == 1:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                r = p.add_run(text)
                r.bold = True
                r.font.size = Pt(20)
                set_cjk(r, CJK_HEAD)
                p.paragraph_format.space_after = Pt(6)
            else:
                p = doc.add_paragraph()
                r = p.add_run(text)
                r.bold = True
                r.font.size = Pt({2: 15, 3: 12.5, 4: 11}[level])
                set_cjk(r, CJK_HEAD)
                p.paragraph_format.space_before = Pt(12 if level == 2 else 8)
                p.paragraph_format.space_after = Pt(6 if level == 2 else 4)
            i += 1
            continue

        if s.strip().startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.8)
            add_inline(p, s.strip().lstrip("> ").strip(), size=10)
            i += 1
            continue

        m = re.match(r"^(\s*)[-*]\s+(.*)$", s)
        if m:
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.left_indent = Cm(0.75)
            add_inline(p, m.group(2))
            i += 1
            continue

        m = re.match(r"^(\d+)\.\s+(.*)$", s)
        if m:
            p = doc.add_paragraph(style="List Number")
            p.paragraph_format.left_indent = Cm(0.75)
            add_inline(p, m.group(2))
            i += 1
            continue

        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0.74)
        p.paragraph_format.line_spacing = 1.25
        p.paragraph_format.space_after = Pt(4)
        add_inline(p, s.strip())
        i += 1

    if table_buf:
        flush_table(doc, table_buf)
    doc.save(DST)
    return DST


if __name__ == "__main__":
    out = build()
    print(f"已生成：{out}")
    sys.exit(0)
