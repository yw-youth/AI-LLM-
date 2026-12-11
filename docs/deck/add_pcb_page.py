# -*- coding: utf-8 -*-
"""给"简洁版答辩 PPT"追加一页 PCB 版图页。

为什么不重跑 build_ppt_simple.py：
  那个脚本会从零新建整个 deck，把用户在 WPS 里已经填好的姓名/学号清空。
  这里只做"打开→插一页→另存"，原有页面一字不动。
另存新文件名：原文件正被 WPS 打开（有 ~$ 锁），直接覆盖会失败。
"""

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

DESKTOP = Path.home() / "Desktop"
SRC = DESKTOP / "答辩PPT-简洁版-含默认值.pptx"
DST = DESKTOP / "答辩PPT-含PCB图.pptx"
IMG = Path(__file__).resolve().parent / "pcb_preview" / "arduino_3d.png"

NAVY = RGBColor(0x0F, 0x33, 0x5E)
MUTE = RGBColor(0x5D, 0x6B, 0x7A)
BLUE = RGBColor(0x1F, 0x6F, 0xB2)
FONT = "微软雅黑"


def txt(slide, l, t, w, h, text, size=16, bold=False, color=None,
        align=PP_ALIGN.LEFT, line=1.35):
    box = slide.shapes.add_textbox(Inches(l), Inches(t), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    for i, s in enumerate(text.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line
        r = p.add_run()
        r.text = s
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.name = FONT
        r.font.color.rgb = color or RGBColor(0x14, 0x1C, 0x28)
    tf.vertical_anchor = MSO_ANCHOR.TOP
    return box


prs = Presentation(str(SRC))
# 删掉上次追加过的 PCB 页，避免重复（重复跑本脚本时）
for idx, sl in enumerate(prs.slides):
    texts = "".join(sh.text_frame.text for sh in sl.shapes if sh.has_text_frame)
    if "PCB 版图" in texts:
        xml = prs.slides._sldIdLst[idx]
        prs.part.drop_rel(xml.rId)
        del prs.slides._sldIdLst[idx]
        break

s = prs.slides.add_slide(prs.slide_layouts[6])
txt(s, 1.1, 0.62, 9.0, 0.5, "PCB 版图：从网表到铜线", size=30, bold=True, color=NAVY)
txt(s, 1.1, 1.16, 11.0, 0.34,
    "封装布局由网表决定 · 铜线由 A* 算法生成 · 不是手画的示意图",
    size=14, color=MUTE)

if IMG.exists():
    s.shapes.add_picture(str(IMG), Inches(0.75), Inches(1.75), width=Inches(7.3))

txt(s, 8.45, 1.85, 4.1, 0.4, "三块示例板", size=17, bold=True, color=BLUE)
txt(s, 8.45, 2.35, 4.2, 1.3,
    "Arduino 控制板 · 5/11 网布通\nESP32 物联网板 · 7/8\n电源板 · 4/4（DRC 全通过）",
    size=14, color=MUTE)

txt(s, 8.45, 3.75, 4.1, 0.4, "怎么做的", size=17, bold=True, color=BLUE)
txt(s, 8.45, 4.25, 4.2, 1.6,
    "① 从 KiCad 系统库取真实封装，按网表落位\n"
    "② 八方向网格 A* 逐网找路，可打过孔换层\n"
    "③ GND 不用走线，整板双面铺铜自动连通",
    size=13.5, color=MUTE)

txt(s, 8.45, 6.05, 4.2, 1.0,
    "DRC：0 短路。密脚 QFP 的 0.8mm 引脚间隙\n小于 0.2mm 规则允许的线宽，余下几根留人工补。",
    size=11.5, color=MUTE)

prs.save(str(DST))
print("已生成:", DST)
print("页数:", len(prs.slides.__iter__.__self__._sldIdLst))
