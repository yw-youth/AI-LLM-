# -*- coding: utf-8 -*-
"""图形界面：点图标 → 输一句话 → 生成 → 打开原理图。

为什么用 tkinter：Python 自带，不用 pip install，符合仓库"clone 后直接跑"的约定。
为什么用子进程跑 pipeline.py 而不是 import：主流程已有 argparse 入口、退出码和输出
约定，子进程隔离让界面崩溃与生成逻辑互不拖累，也保证 GUI 和命令行是同一条链路。
"""
from __future__ import annotations

import os
import subprocess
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


def run_cmd(args: list[str]) -> tuple[str, int]:
    """子进程跑一条命令，返回 (输出文本, 退出码)。"""
    p = subprocess.run(args, cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return (p.stdout or "") + (p.stderr or ""), p.returncode


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("电路板设计 Agent · 一句话生成原理图")
        self.geometry("860x600")
        self.minsize(720, 480)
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
        self.req_entry = ttk.Entry(req_row, textvariable=self.req_var)
        self.req_entry.pack(side="left", fill="x", expand=True)

        # 修正指令（可选）：填了就按"原需求 + 修正"重跑，演示交互修正环节
        ttk.Label(top, text="修正指令（可选，例如: 把 C1 换成 100nF）:").pack(anchor="w")
        self.revise_var = tk.StringVar()
        rev_row = ttk.Frame(top)
        rev_row.pack(fill="x", pady=(2, 4))
        self.rev_entry = ttk.Entry(rev_row, textvariable=self.revise_var)
        self.rev_entry.pack(side="left", fill="x", expand=True)

        samples = ttk.Frame(top)
        samples.pack(fill="x", pady=(0, 4))
        ttk.Label(samples, text="示例:").pack(side="left")
        for s in SAMPLES:
            ttk.Button(samples, text=s, width=26,
                       command=lambda v=s: self.req_var.set(v)).pack(side="left", padx=4)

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

    # ---- 行为 ----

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
                     + (f"修正: {revise}\n" if revise else "") + "\n")
        # 子线程跑子进程，窗口不卡死；tkinter 的控件操作必须回主线程，
        # 所以用 self.after 调度而不是在子线程里直接碰控件。
        threading.Thread(
            target=self._worker, args=(req, revise), daemon=True).start()

    def _worker(self, req: str, revise: str) -> None:
        args = [os.path.join(os.path.dirname(sys.executable), "python.exe"),
                PIPELINE, req]
        py = os.path.join(os.path.dirname(sys.executable), "python.exe")
        if not os.path.exists(py):
            py = sys.executable  # pythonw 启动时用同解释器兜底
        args[0] = py
        if revise:
            args += ["--revise", revise]
        out, code = run_cmd(args)
        self.after(0, lambda: self._done(out, code))

    def _done(self, out: str, code: int) -> None:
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
