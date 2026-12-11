# -*- coding: utf-8 -*-
"""简洁版答辩 PPT（8 页，大字少字，只讲清板子功能）。

与旧版的关系：旧版是数据驱动的详细版，评委想抠细节时用；
本版是答辩口播用的极简版——一页一个意思，每页不超过三行字。
"""

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
OUT = Path(r"C:\Users\YW\Desktop\答辩PPT-简洁版.pptx")

NAVY = RGBColor(0x0F, 0x33, 0x5E)
BLUE = RGBColor(0x1F, 0x6F, 0xB2)
MUTE = RGBColor(0x5D, 0x6B, 0x7A)
LINE = RGBColor(0xD5, 0xDD, 0xE5)
PANEL = RGBColor(0xF3, 0xF6, 0xF9)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
FONT = "微软雅黑"

W, H = 13.333, 7.5
ML = 1.1
MR = W - ML

prs = Presentation()
prs.slide_width = Inches(W)
prs.slide_height = Inches(H)
BLANK = prs.slide_layouts[6]


def txt(slide, l, t, w, h, text, size=16, bold=False, color=None,
        align=PP_ALIGN.LEFT, line=1.3, font=FONT, anchor=MSO_ANCHOR.TOP):
    color = color or RGBColor(0x14, 0x1C, 0x28)
    box = slide.shapes.add_textbox(Inches(l), Inches(t), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for i, ln in enumerate(text.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line
        r = p.add_run()
        r.text = ln
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
        r.font.name = font
    return box


def rect(slide, l, t, w, h, fill=None, line_color=None, shape=MSO_SHAPE.RECTANGLE):
    s = slide.shapes.add_shape(shape, Inches(l), Inches(t), Inches(w), Inches(h))
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line_color is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line_color
        s.line.width = Pt(1.0)
    s.shadow.inherit = False
    return s


def shape_text(s, text, size=14, bold=False, color=None):
    color = color or NAVY
    tf = s.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    for i, ln in enumerate(text.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.CENTER
        p.line_spacing = 1.2
        r = p.add_run()
        r.text = ln
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
        r.font.name = FONT


def arrow(slide, l, t, w=0.5, h=0.22):
    s = rect(slide, l, t, w, h, fill=BLUE, shape=MSO_SHAPE.RIGHT_ARROW)
    return s


def table(slide, l, t, widths, rows, header_h=0.5, row_h=0.55,
          head_size=13, body_size=12):
    """简洁三列表格：首行深蓝表头，正文隔行浅底。"""
    total_w = sum(widths)
    total_h = header_h + row_h * (len(rows) - 1)
    shp = slide.shapes.add_table(len(rows), len(widths), Inches(l), Inches(t),
                                 Inches(total_w), Inches(total_h))
    tb = shp.table
    for c, wd in enumerate(widths):
        tb.columns[c].width = Inches(wd)
    tb.rows[0].height = Inches(header_h)
    for r in range(1, len(rows)):
        tb.rows[r].height = Inches(row_h)
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            cell = tb.cell(r, c)
            cell.text = ""
            cell.margin_left = Inches(0.14)
            cell.margin_right = Inches(0.06)
            cell.margin_top = cell.margin_bottom = Inches(0.02)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY if r == 0 else (WHITE if r % 2 else PANEL)
            p = cell.text_frame.paragraphs[0]
            run = p.add_run()
            run.text = val
            run.font.size = Pt(head_size if r == 0 else body_size)
            run.font.bold = (r == 0)
            run.font.name = FONT
            run.font.color.rgb = WHITE if r == 0 else RGBColor(0x33, 0x3D, 0x49)
    return shp


def page_head(slide, title, page):
    """每页只有一行标题 + 页码，没有花边。"""
    txt(slide, ML, 0.62, 11.0, 0.7, title, size=30, bold=True, color=NAVY)
    txt(slide, MR - 0.9, 6.98, 0.9, 0.26, str(page), size=11, color=MUTE,
        align=PP_ALIGN.RIGHT)


# ================================================================ P1 封面
s = prs.slides.add_slide(BLANK)
rect(s, 0, 0, 0.3, H, fill=NAVY)
txt(s, 1.6, 2.5, 11.0, 1.0, "一句话需求，自动生成电路原理图", size=44, bold=True, color=NAVY)
txt(s, 1.6, 3.75, 11.0, 0.5, "PCB 设计 Agent · 人工智能大作业", size=20, color=BLUE)
txt(s, 1.6, 5.6, 11.0, 0.4, "汇报人：＿＿＿＿＿    学号：＿＿＿＿＿", size=15)

# ================================================================ P2 它是做什么的
s = prs.slides.add_slide(BLANK)
page_head(s, "它是做什么的", 2)

txt(s, ML, 2.0, 11.0, 0.5, "你输入一句话，它输出一个可以直接打开的 KiCad 原理图工程。",
    size=20, color=NAVY)

steps = ["你说需求", "AI 生成电路方案", "自动检查纠错", "导出 KiCad 工程"]
bw, gap = 2.55, 0.45
x = ML
for i, st in enumerate(steps):
    card = rect(s, x, 3.1, bw, 1.5, fill=PANEL, line_color=LINE,
                shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    shape_text(card, st, size=17, bold=True)
    if i < 3:
        arrow(s, x + bw + 0.06, 3.74, gap - 0.12)
    x += bw + gap

txt(s, ML, 5.3, 11.0, 0.5, "例如输入：「做一个 Arduino 最小系统板」", size=17, color=MUTE)
txt(s, ML, 5.85, 11.0, 0.5, "几十秒后，得到一张 16 个器件、12 个网络、检查全部通过的原理图。",
    size=17, color=MUTE)

# ================================================================ P3 板子有什么功能
s = prs.slides.add_slide(BLANK)
page_head(s, "生成的板子有哪些功能", 3)

boards = [
    ("Arduino 最小系统板", ["USB 供电 + 电源保护", "晶振时钟 · 复位按键", "串口 / 下载接口", "传感器扩展接口"]),
    ("ESP32 联网采集板", ["Wi-Fi 联网", "温湿度传感器采集", "数据上传云端", "预留扩展接口"]),
    ("电源板", ["多路电压输出", "过流保护（保险丝）", "防反接（TVS）", "状态指示灯"]),
]
bw = 3.7
x = ML
for name, feats in boards:
    rect(s, x, 2.0, bw, 4.3, fill=WHITE, line_color=LINE)
    rect(s, x, 2.0, bw, 0.08, fill=BLUE)
    txt(s, x + 0.3, 2.3, bw - 0.5, 0.4, name, size=18, bold=True, color=NAVY)
    y = 3.05
    for f in feats:
        txt(s, x + 0.3, y, bw - 0.5, 0.35, "· " + f, size=14, color=RGBColor(0x33, 0x3D, 0x49))
        y += 0.62
    x += bw + 0.35

txt(s, ML, 6.6, 11.0, 0.4, "具体做什么板由需求自动判断；也可以在界面里手动指定。",
    size=14, color=MUTE)

# ================================================================ P4 默认值
s = prs.slides.add_slide(BLANK)
page_head(s, "器件默认值怎么定的", 4)

txt(s, ML, 1.6, 11.1, 0.5,
    "模糊需求不会指定每颗电阻电容的值，所以预置一套经过验证的推荐值，想改哪颗改哪颗。",
    size=16, color=NAVY)

rows = [
    ["器件", "默认值", "为什么这么定"],
    ["晶振 Y1", "16 MHz", "ATmega328P 标准频率，教科书典型值"],
    ["负载电容 C1 / C2", "22 pF", "配合 16MHz 晶振起振"],
    ["去耦电容 C3 / C4", "100 nF", "每个电源脚就近放，滤掉高频噪声"],
    ["复位上拉 R1", "10 kΩ", "复位脚不悬空，按键又能拉低"],
    ["LED 限流 R2 / R3", "1 kΩ", "电流约 3mA，够亮又不烧灯"],
    ["保险丝 F1", "500 mA", "USB 供电上限，过流先断它"],
]
table(s, ML, 2.25, [2.6, 1.8, 6.7], rows)

txt(s, ML, 6.55, 11.1, 0.4,
    "取值都来自数据手册和工程惯例，且全部通过 ERC 检查；界面里只上报你改过的那颗。",
    size=13, color=MUTE)

# ================================================================ P5 真实产出
s = prs.slides.add_slide(BLANK)
page_head(s, "真实产出（软件自动生成，非手画）", 5)

img = ASSETS / "board_arduino.png"
if img.exists():
    s.shapes.add_picture(str(img), Inches(ML), Inches(1.8), width=Inches(8.6))

feats = [
    "① 一句话需求生成",
    "② 16 器件 · 12 网络",
    "③ 检查 0 错误 0 警告",
    "④ KiCad 可直接打开修改",
]
y = 2.2
for f in feats:
    rect(s, 10.0, y, 2.3, 0.75, fill=PANEL, line_color=LINE)
    shape_text(s.shapes[-1], f, size=13, bold=True)
    y += 1.0

# ================================================================ P6 检查怎么保证不出错
s = prs.slides.add_slide(BLANK)
page_head(s, "怎么保证不出错", 6)

txt(s, ML, 2.0, 11.0, 0.5, "AI 生成的每一步都会被程序自动检查，有问题自动修复重试。",
    size=20, color=NAVY)

items = [
    ("生成前", "需求超范围 → 拒绝并给替代建议"),
    ("生成中", "格式或引脚错了 → 把错误告诉 AI 重新生成"),
    ("生成后", "KiCad 官方工具检查 → 0 错误 0 警告"),
]
y = 3.1
for t, d in items:
    tag = rect(s, ML, y, 1.7, 0.7, fill=BLUE, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    shape_text(tag, t, size=15, bold=True, color=WHITE)
    txt(s, ML + 2.1, y + 0.12, 9.0, 0.5, d, size=17)
    y += 1.15

txt(s, ML, 6.5, 11.0, 0.4, "全部 11 项自动化测试通过，结果可一键复现。",
    size=15, color=MUTE)

# ================================================================ P7 现场演示
s = prs.slides.add_slide(BLANK)
page_head(s, "现场演示", 7)

txt(s, ML, 2.4, 11.0, 0.6, "双击打开软件 → 输入一句话 → 点「生成」→ 打开原理图",
    size=24, bold=True, color=NAVY)
txt(s, ML, 3.6, 11.0, 0.5, "全程录屏，不切画面，不提前准备结果。", size=17, color=MUTE)

rect(s, ML, 4.7, 11.1, 0.015, fill=LINE)
txt(s, ML, 5.0, 11.0, 0.4, "演示命令（仓库可复现）", size=12, bold=True, color=BLUE)
txt(s, ML, 5.4, 11.0, 0.4, 'python src/pipeline.py "帮我设计一块 Arduino 最小系统板"',
    size=15, font="Consolas")

# ================================================================ P8 结尾
s = prs.slides.add_slide(BLANK)
rect(s, 0, 0, 0.3, H, fill=NAVY)
txt(s, 1.6, 2.7, 10.0, 0.9, "谢谢，请提问", size=40, bold=True, color=NAVY)
txt(s, 1.6, 4.0, 10.0, 0.4, "github.com/yw-youth/AI-LLM-", size=15, font="Consolas", color=MUTE)

# 桌面文件可能正被 WPS/PowerPoint 打开而锁定；先写到临时文件，
# 能替换就替换，替换不了就留一个新文件，保证这次生成不白做。
TMP = ROOT / "答辩PPT-简洁版-新.pptx"
prs.save(TMP)
try:
    import os
    os.replace(TMP, OUT)
    target = OUT
except PermissionError:
    target = TMP
print("saved", target, target.stat().st_size, "bytes")
