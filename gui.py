# -*- coding: utf-8 -*-
"""图形界面 v2：详细需求单 → 需求分析 → 生成 → 打开原理图。

v1 是"一句话输入"，用户反馈太简略：想选板型、改某颗电阻的值、写清楚线路
要求，并且生成前想先看到"AI 听懂了什么"。v2 因此改成两段式：

  1. 左侧需求单：板型下拉 + 器件参数逐项可改 + 自由文本备注 + 说明开关；
  2. 「分析需求」按钮只跑解析不生成（--analyze-only），把理解结果回显给
     用户确认；「生成原理图」才真正出文件。

为什么用 tkinter：Python 自带，不用 pip install，符合仓库"clone 后直接跑"的约定。
为什么用子进程跑 pipeline.py 而不是 import：主流程已有 argparse 入口、退出码和输出
约定，子进程隔离让界面崩溃与生成逻辑互不拖累，也保证 GUI 和命令行是同一条链路。

线程约定（v1 在这里栽过跟头）：tkinter 不是线程安全的——**任何控件操作只许在
主线程做**。后台线程只负责跑子进程，把结果放进 queue；主线程用 after 每 100ms
轮询一次 queue。
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext
from tkinter import ttk

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src")
PIPELINE = os.path.join(SRC, "pipeline.py")
KICAD = os.environ.get("KICAD_EXE", r"D:\Kicad\bin\kicad.exe")
OUT_DIR = os.path.join(ROOT, "out")
OUT_PRO = os.path.join(OUT_DIR, "board.kicad_pro")
OUT_PCB = os.path.join(OUT_DIR, "board.kicad_pcb")
SPEC_PATH = os.path.join(OUT_DIR, "gui_spec.json")

sys.path.insert(0, SRC)
import design  # noqa: E402  只用它的 default_bom / BOARD_SENTENCE 预填表单，不做生成

BOARD_LABELS = {
    # auto 放第一位做默认：老师验收要求"模糊需求也能出板"——用户不选板型时
    # 由 pipeline 的 match_board 按需求文字推断（分析卡里会给出推断依据）
    "auto": "🔍 自动推断（按需求文字判断板型）",
    "arduino": "Arduino 最小系统板（ATmega328P，5V）",
    "esp32": "ESP32 温湿度采集板（ESP32-WROOM，3.3V）",
    "power": "5V 转 3.3V 稳压电源板（AMS1117）",
}
BOARD_KEYS = list(BOARD_LABELS)

# 子进程默认按系统代码页（GBK）编码输出，父窗口按 UTF-8 解码会得到乱码；
# 强制子进程用 UTF-8 输出，两边才对得上。
CHILD_ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def child_python() -> str:
    """找子进程用的 python.exe：优先跟本窗口同目录的解释器。"""
    cand = os.path.join(os.path.dirname(sys.executable), "python.exe")
    if os.path.exists(cand):
        return cand
    return sys.executable


def run_pipeline(args: list[str]) -> tuple[str, int]:
    """子进程跑一次流水线，返回 (输出文本, 退出码)。

    超时给 15 分钟：arduino 板（QFP 密脚）的 A* 布线单块就要 30 秒~3 分钟，
    原来的 180 秒会把它直接杀掉，GUI 上表现成"某些需求一生成就报错"。
    """
    cmd = [child_python(), PIPELINE] + args
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           env=CHILD_ENV, timeout=900)
    except subprocess.TimeoutExpired:
        return ("生成超时（>15 分钟）。多半卡在 PCB 自动布线——\n"
                "可以先只出原理图（pipeline 加 --no-pcb），PCB 单独再跑。"), 1
    return (p.stdout or "") + (p.stderr or ""), p.returncode


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("电路板设计 Agent · 详细需求单")
        self.geometry("1020x680")
        self.minsize(880, 560)
        self._q: queue.Queue[tuple[str, str, int]] = queue.Queue()
        self._defaults: dict[str, dict[str, str]] = {}  # board_key -> {ref: 默认值}
        self._value_vars: dict[str, tk.StringVar] = {}  # ref -> 输入框变量
        self._mode = "run"  # analyze / run，_dispatch 里设置
        self._build()
        self.on_board_change()
        self._append("① 板型默认「自动推断」——直接用大白话写需求就行（如\n"
                     "   「做一个机器人控制板，能联网采集数据」），想精确控制\n"
                     "   再手动选定板型并逐项改参数\n"
                     "② 点「分析需求」先看 AI 理解结果（含板型推断依据），\n"
                     "   确认没问题再生成\n"
                     "③ 点「生成原理图+PCB」，一次出原理图和 PCB\n"
                     "④ 用「打开原理图」「打开PCB图」分别查看\n"
                     "无需 API Key（离线规则模式，断网可用）。\n")

    # ---- 界面 ----

    def _build(self) -> None:
        main = ttk.Frame(self)
        main.pack(fill="both", expand=True)
        left = ttk.LabelFrame(main, text=" 详细需求单 ")
        left.pack(side="left", fill="both", expand=True, padx=(10, 5), pady=8)
        right = ttk.Frame(main)
        right.pack(side="left", fill="both", expand=True, padx=(5, 10), pady=8)

        # -- 板型 --
        ttk.Label(left, text="板型:").grid(row=0, column=0, sticky="w", padx=8, pady=(8, 2))
        self.board_var = tk.StringVar(value=BOARD_KEYS[0])
        cb = ttk.Combobox(left, textvariable=self.board_var, width=42,
                          values=list(BOARD_LABELS.values()), state="readonly")
        cb.grid(row=0, column=1, sticky="we", padx=(4, 8), pady=(8, 2))
        cb.bind("<<ComboboxSelected>>", lambda _e: self.on_board_change())

        # -- 板子名称（打到原理图标题栏） --
        ttk.Label(left, text="板子名称:").grid(row=1, column=0, sticky="w", padx=8, pady=2)
        self.title_var = tk.StringVar()
        ttk.Entry(left, textvariable=self.title_var).grid(
            row=1, column=1, sticky="we", padx=(4, 8), pady=2)

        # -- 器件参数表 --
        ttk.Label(left, text="器件参数（已填好默认值，想改哪颗直接在「你的值」里改）:").grid(
            row=2, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2))
        self.vals_frame = ttk.Frame(left)
        self.vals_frame.grid(row=3, column=0, columnspan=2, sticky="nsew", padx=8)
        left.columnconfigure(1, weight=1)
        left.rowconfigure(3, weight=1)

        # -- 自由文本备注 --
        ttk.Label(left, text="需求备注（自由描述：线路怎么连、特殊要求等，"
                             "也支持「R2 用 2.2kΩ」这类写法）:").grid(
            row=4, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2))
        self.notes = tk.Text(left, height=4, font=("Microsoft YaHei UI", 9))
        self.notes.grid(row=5, column=0, columnspan=2, sticky="we", padx=8, pady=(0, 4))

        # -- 说明开关 --
        sw = ttk.Frame(left)
        sw.grid(row=6, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        self.legend_var = tk.BooleanVar(value=True)
        self.netlabel_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(sw, text="图上附器件/网络说明（图例区）",
                        variable=self.legend_var).pack(side="left")
        ttk.Checkbutton(sw, text="导线上标注网络名",
                        variable=self.netlabel_var).pack(side="left", padx=(16, 0))

        # -- 按钮 --
        btns = ttk.Frame(left)
        btns.grid(row=7, column=0, columnspan=2, sticky="w", padx=8, pady=(2, 8))
        self.analyze_btn = ttk.Button(btns, text="🔍 分析需求", command=self.on_analyze)
        self.analyze_btn.pack(side="left")
        self.run_btn = ttk.Button(btns, text="▶ 生成原理图+PCB", command=self.on_run)
        self.run_btn.pack(side="left", padx=(8, 8))
        self.open_btn = ttk.Button(btns, text="打开原理图",
                                   command=self.on_open, state="disabled")
        self.open_btn.pack(side="left")
        self.open_pcb_btn = ttk.Button(btns, text="打开PCB图",
                                       command=self.on_open_pcb, state="disabled")
        self.open_pcb_btn.pack(side="left", padx=(8, 0))
        # 自检不重新生成，只对已有产物跑 ERC/DRC——演示时想临时查一遍很方便
        self.check_btn = ttk.Button(btns, text="✔ 自检",
                                    command=self.on_selfcheck, state="disabled")
        self.check_btn.pack(side="left", padx=(8, 0))

        # -- 右侧输出 --
        ttk.Label(right, text="需求分析 / 运行输出:").pack(anchor="w")
        self.log = scrolledtext.ScrolledText(right, font=("Consolas", 9), width=46)
        self.log.pack(fill="both", expand=True, pady=(2, 0))
        self.log.configure(state="disabled")

    def _append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    # ---- 器件参数表：随板型重建 ----

    def on_board_change(self) -> None:
        key = self._board_key()
        for w in self.vals_frame.winfo_children():
            w.destroy()
        self._value_vars.clear()
        if key == "auto":
            # 自动推断时板子还没定，器件参数无从谈起：只放提示，等分析/生成时
            # 由 pipeline 决定板型。选定具体板型后这个表会重新出现。
            ttk.Label(self.vals_frame, text="（板型由需求文字自动推断——\n"
                                            "在下方写清用途即可，如「机器人控制板，能联网」。\n"
                                            "想逐项改器件参数，请先在上面选定具体板型）",
                      foreground="#666666", justify="left").grid(
                row=0, column=0, sticky="w", padx=4, pady=6)
            return
        if key not in self._defaults:
            bom = design.default_bom(key)
            self._defaults[key] = {it["ref"]: it.get("value", "") for it in bom["items"]}
        ttk.Label(self.vals_frame, text="位号").grid(row=0, column=0, padx=(0, 6))
        ttk.Label(self.vals_frame, text="默认值").grid(row=0, column=1, padx=(0, 6))
        ttk.Label(self.vals_frame, text="作用").grid(row=0, column=2, padx=(0, 8))
        ttk.Label(self.vals_frame, text="你的值").grid(row=0, column=3)
        bom = design.default_bom(key)
        for i, it in enumerate(bom["items"], start=1):
            ref = it["ref"]
            ttk.Label(self.vals_frame, text=ref).grid(row=i, column=0, sticky="w", pady=1)
            ttk.Label(self.vals_frame, text=it.get("value", ""),
                      foreground="#666666").grid(row=i, column=1, sticky="w", padx=(0, 6))
            ttk.Label(self.vals_frame, text=(it.get("description") or "")[:14]).grid(
                row=i, column=2, sticky="w", padx=(0, 8))
            var = tk.StringVar(value=it.get("value", ""))
            self._value_vars[ref] = var
            ttk.Entry(self.vals_frame, textvariable=var, width=12).grid(row=i, column=3)

    def _board_key(self) -> str:
        label = self.board_var.get()
        for k, v in BOARD_LABELS.items():
            if v == label:
                return k
        return BOARD_KEYS[0]

    # ---- 组装 spec 并派发 ----

    def _collect_spec(self) -> dict:
        key = self._board_key()
        if key == "auto":
            # 器件参数覆写交给需求文字里的「R2 用 2.2kΩ」写法（parse_overrides），
            # spec 里只带文字与开关，board 留空让 pipeline 自行推断
            return {
                "board": "",
                "title": self.title_var.get().strip(),
                "text": self.notes.get("1.0", "end").strip(),
                "values": {},
                "legend": self.legend_var.get(),
                "net_labels": self.netlabel_var.get(),
            }
        defaults = self._defaults[key]
        # 只收集"真的改了"的器件：与默认值相同的行不上报，
        # 分析块里就不会出现一大串没意义的"X → X"
        values = {ref: v.get().strip() for ref, v in self._value_vars.items()
                  if v.get().strip() and v.get().strip() != defaults.get(ref, "")}
        return {
            "board": key,
            "title": self.title_var.get().strip(),
            "text": self.notes.get("1.0", "end").strip(),
            "values": values,
            "legend": self.legend_var.get(),
            "net_labels": self.netlabel_var.get(),
        }

    def _dispatch(self, mode: str, header: str) -> None:
        os.makedirs(OUT_DIR, exist_ok=True)
        spec = self._collect_spec()
        with open(SPEC_PATH, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=1)
        self._mode = mode
        self.analyze_btn.configure(state="disabled")
        self.run_btn.configure(state="disabled")
        self.open_btn.configure(state="disabled")
        self.open_pcb_btn.configure(state="disabled")
        self.check_btn.configure(state="disabled")
        self._append(header)
        threading.Thread(target=self._worker, daemon=True).start()
        self.after(100, self._poll)

    def on_analyze(self) -> None:
        self._dispatch("analyze", "\n=== 需求分析（只解读，不生成文件） ===\n")

    def on_selfcheck(self) -> None:
        if not os.path.exists(OUT_PCB):
            messagebox.showinfo("提示", "还没有 PCB 可自检：先点「生成原理图+PCB」。")
            return
        self._mode = "selfcheck"
        self.analyze_btn.configure(state="disabled")
        self.run_btn.configure(state="disabled")
        self.check_btn.configure(state="disabled")
        self._append("\n=== 自检（ERC + DRC） ===\n")
        threading.Thread(target=self._worker, daemon=True).start()
        self.after(100, self._poll)

    def on_run(self) -> None:
        self._dispatch("run", "\n=== 开始生成 ===\n正在生成原理图+PCB，通常 3~5 秒，请稍候……\n")

    # ---- 后台与轮询（控件操作只在主线程） ----

    def _worker(self) -> None:
        try:
            if self._mode == "selfcheck":
                out, code = run_pipeline(["--selfcheck", "--out", OUT_DIR])
            else:
                out, code = run_pipeline(["--spec", SPEC_PATH]
                                         + (["--analyze-only"] if self._mode == "analyze" else []))
        except Exception as exc:
            out, code = f"异常: {exc}", 1
        self._q.put((self._mode, out, code))

    def _poll(self) -> None:
        try:
            mode, out, code = self._q.get_nowait()
        except queue.Empty:
            self.after(100, self._poll)
            return
        self._append(out + "\n")
        self.analyze_btn.configure(state="normal")
        self.run_btn.configure(state="normal")
        self.check_btn.configure(state="normal" if os.path.exists(OUT_PCB) else "disabled")
        if mode == "selfcheck":
            self._append("=== 自检结束，详情见 out/自检报告.md ===\n")
        elif mode == "analyze":
            self._append("=== 分析完成：确认无误后点「生成原理图+PCB」 ===\n")
        elif code == 0:
            self._append("=== 完成！可点「打开原理图」或「打开PCB图」查看 ===\n")
            self.open_btn.configure(state="normal")
            if os.path.exists(OUT_PCB):
                self.open_pcb_btn.configure(state="normal")
            self.check_btn.configure(state="normal" if os.path.exists(OUT_PCB) else "disabled")
        else:
            self._append("=== 未通过：按上面提示处理后重试 ===\n")
            messagebox.showwarning("未完成",
                                   "看右侧最后几行：\n"
                                   "· 写着「被占用」→ 先关掉 KiCad 里打开的文件\n"
                                   "· 写着「需求超出范围」→ 换个更具体的需求\n"
                                   "· 其他 → 截图这段反馈")

    def on_open(self) -> None:
        if not os.path.exists(OUT_PRO):
            messagebox.showinfo("提示", "还没有生成结果，先点「生成原理图+PCB」。")
            return
        self._open_kicad(OUT_PRO)

    def on_open_pcb(self) -> None:
        if not os.path.exists(OUT_PCB):
            messagebox.showinfo("提示", "还没有 PCB：先点「生成原理图+PCB」，且需本机装了 KiCad。")
            return
        self._open_kicad(OUT_PCB)

    def _open_kicad(self, target: str) -> None:
        try:
            subprocess.Popen([KICAD, target], cwd=ROOT)
        except OSError:
            messagebox.showwarning(
                "找不到 KiCad",
                f"没找到 KiCad（预期位置 {KICAD}）。\n"
                "请手动打开 KiCad，然后 File → Open → 选择\n" + target)


if __name__ == "__main__":
    App().mainloop()
