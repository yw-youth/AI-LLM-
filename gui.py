# -*- coding: utf-8 -*-
"""图形界面：点图标 → 输一句话 → 生成 → 打开原理图。

为什么用 tkinter：Python 自带，不用 pip install，符合仓库"clone 后直接跑"的约定。
为什么用子进程跑 pipeline.py 而不是 import：主流程已有 argparse 入口、退出码和输出
约定，子进程隔离让界面崩溃与生成逻辑互不拖累，也保证 GUI 和命令行是同一条链路。

线程约定（第一版在这里栽过跟头）：tkinter 不是线程安全的——**任何控件操作只许在
主线程做**。后台线程只负责跑子进程，把结果放进 queue；主线程用 after 每 100ms
轮询一次 queue。第一版直接在后台线程调 self.after，把界面整个卡死，教训。
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext
from tkinter import ttk

ROOT = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(ROOT, "src", "pipeline.py")
KICAD = os.environ.get("KICAD_EXE", r"D:\Kicad\bin\kicad.exe")
OUT_PRO = os.path.join(ROOT, "out", "board.kicad_pro")

SAMPLES = [
    "帮我设计一块 Arduino 最小系统板",
    "帮我设计一块 ESP32 温湿度采集板",
    "设计一个 5V 转 3.3V 稳压电源板",
]

# 子进程默认按系统代码页（GBK）编码输出，父窗口按 UTF-8 解码会得到乱码；
# 强制子进程用 UTF-8 输出，两边才对得上。
CHILD_ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def child_python() -> str:
    """找子进程用的 python.exe：优先跟本窗口同目录的解释器。"""
    cand = os.path.join(os.path.dirname(sys.executable), "python.exe")
    if os.path.exists(cand):
        return cand
    return sys.executable


def run_pipeline(req: str, revise: str = "") -> tuple[str, int]:
    """子进程跑一次流水线，返回 (输出文本, 退出码)。"""
    args = [child_python(), PIPELINE, req]
    if revise:
        args += ["--revise", revise]
    p = subprocess.run(args, cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace",
                       env=CHILD_ENV, timeout=120)
    return (p.stdout or "") + (p.stderr or ""), p.returncode


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("电路板设计 Agent · 一句话生成原理图")
        self.geometry("860x600")
        self.minsize(720, 480)
        self._q: queue.Queue[tuple[str, int]] = queue.Queue()
        self._build()

    # ---- 界面 ----

    def _build(self) -> None:
        pad = {"padx": 10, "pady": 6}

        top = ttk.Frame(self)
        top.pack(fill="x", **pad)

        ttk.Label(top, text="需求（一句话）:").pack(anchor="w")
        self.req_var = tk.StringVar(value=SAMPLES[0])
        req_row = ttk.Frame(top)
        req_row.pack(fill="x", pady=(2, 4))
        ttk.Entry(req_row, textvariable=self.req_var).pack(
            side="left", fill="x", expand=True)

        ttk.Label(top, text="修正指令（可选，例如: 把 C1 换成 100nF）:").pack(anchor="w")
        self.revise_var = tk.StringVar()
        rev_row = ttk.Frame(top)
        rev_row.pack(fill="x", pady=(2, 4))
        ttk.Entry(rev_row, textvariable=self.revise_var).pack(
            side="left", fill="x", expand=True)

        samples = ttk.Frame(top)
        samples.pack(fill="x", pady=(0, 4))
        ttk.Label(samples, text="示例:").pack(side="left")
        for s in SAMPLES:
            ttk.Button(samples, text=s, width=26,
                       command=lambda v=s: self.req_var.set(v)).pack(
                side="left", padx=4)

        buttons = ttk.Frame(top)
        buttons.pack(fill="x", pady=(2, 0))
        self.run_btn = ttk.Button(buttons, text="▶ 生成原理图", command=self.on_run)
        self.run_btn.pack(side="left")
        self.open_btn = ttk.Button(buttons, text="用 KiCad 打开结果",
                                   command=self.on_open, state="disabled")
        self.open_btn.pack(side="left", padx=8)

        ttk.Label(self, text="运行输出:").pack(anchor="w", **pad)
        self.log = scrolledtext.ScrolledText(self, height=18, font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        self.log.insert("end", "点击「生成原理图」开始。无需 API Key（离线规则模式）。\n")
        self.log.configure(state="disabled")

    # ---- 行为（全部只在主线程碰控件） ----

    def _append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    def on_run(self) -> None:
        req = self.req_var.get().strip()
        if not req:
            messagebox.showinfo("提示", "先输入一句话需求，或点一个示例。")
            return
        revise = self.revise_var.get().strip()
        self.run_btn.configure(state="disabled")
        self.open_btn.configure(state="disabled")
        self._append(f"\n=== 开始生成 ===\n需求: {req}\n"
                     + (f"修正: {revise}\n" if revise else "")
                     + "正在生成，通常 1~3 秒，请稍候……\n")
        threading.Thread(
            target=self._worker, args=(req, revise), daemon=True).start()
        self.after(100, self._poll)

    def _worker(self, req: str, revise: str) -> None:
        # 后台线程：只跑子进程、只碰 queue，不碰任何 tkinter 控件
        try:
            out, code = run_pipeline(req, revise)
        except Exception as exc:  # 子进程层任何异常都要落到界面上，不能让线程无声死亡
            out, code = f"生成异常: {exc}", 1
        self._q.put((out, code))

    def _poll(self) -> None:
        # 主线程每 100ms 醒一次，看后台有没有结果
        try:
            out, code = self._q.get_nowait()
        except queue.Empty:
            self.after(100, self._poll)
            return
        self._append(out + "\n")
        if code == 0:
            self._append("=== 完成！点「用 KiCad 打开结果」查看原理图 ===\n")
            self.open_btn.configure(state="normal")
        else:
            self._append("=== 失败：请截图本窗口反馈 ===\n")
            messagebox.showerror("生成失败", "看下方输出最后一行报错，截图发我。")
        self.run_btn.configure(state="normal")

    def on_open(self) -> None:
        if not os.path.exists(OUT_PRO):
            messagebox.showinfo("提示", "还没有生成结果，先点「生成原理图」。")
            return
        try:
            subprocess.Popen([KICAD, OUT_PRO], cwd=ROOT)
        except OSError:
            messagebox.showwarning(
                "找不到 KiCad",
                f"没找到 KiCad（预期位置 {KICAD}）。\n"
                "请手动打开 KiCad，然后 File → Open Project → 选择\n" + OUT_PRO)


if __name__ == "__main__":
    App().mainloop()
