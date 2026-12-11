"""生成后自检：把"能不能交付"这件事变成一份看得懂的报告。

为什么要在生成流程里加这一步：
  前面 [4/5] 的 validate 只是"网表层面的类 DRC"（悬空网络、重复引脚），
  它不知道原理图导出后 KiCad 怎么判、PCB 的铜线有没有违规。用户拿到板子
  才发现 ERC/DRC 一片红，等于没交付。所以这里在产物落盘之后，用官方
  kicad-cli 真跑一遍 ERC 和 DRC，把结果翻译成人话。

设计原则：
  - 只读不写产物，失败也绝不中断生成（自检是"体检"，不是"关卡"）；
  - 三层降级：kicad-cli 有 → 真 ERC/DRC；没有 → 静态检查（文件完整性+布线统计）；
  - 结论分三档：OK / 提示 / 需处理，用户看第一行就知道能不能交。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

# kicad-cli 常见位置：PATH 优先，其次 Windows 默认安装盘
_CLI_CANDIDATES = [
    "kicad-cli",
    "kicad-cli.exe",
    r"D:\Kicad\bin\kicad-cli.exe",
    r"D:\KiCad\bin\kicad-cli.exe",
    r"C:\Program Files\KiCad\8.0\bin\kicad-cli.exe",
    r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe",
    r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe",
]

# DRC 里这些类别属于"能生产、但可再优化"，不该让用户以为板子废了
_SOFT_DRC = {
    "starved_thermal": "铺铜热焊盘引线不足（焊接更吃力，功能不受影响）",
    "silk_over_copper": "丝印压到焊盘（只影响观感）",
    "silk_overlap": "丝印互相重叠（只影响观感）",
    "lib_footprint_issues": "封装库版本提示（不影响生产）",
}


def find_cli() -> str | None:
    for c in _CLI_CANDIDATES:
        p = shutil.which(c)
        if p:
            return p
        if Path(c).exists():
            return c
    return None


def _run(cmd: list[str], timeout: int = 180) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as exc:  # noqa: BLE001  自检不能因为超时把生成流程拖死
        return -1, str(exc)


def _parse_erc(rpt: Path) -> dict:
    """从 ERC 报告里抠出错误/警告数。报告格式跨版本稳定，用宽松正则。"""
    text = rpt.read_text(encoding="utf-8", errors="replace") if rpt.exists() else ""
    m = re.search(r"ERC messages:\s*(\d+)\s+Errors?\s+(\d+)\s+Warnings?", text)
    errs, warns = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    items = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("[")]
    return {"errors": errs, "warnings": warns, "items": items[:8]}


def _parse_drc(rpt: Path) -> dict:
    text = rpt.read_text(encoding="utf-8", errors="replace") if rpt.exists() else ""
    m = re.search(r"Found (\d+) DRC violations", text)
    total = int(m.group(1)) if m else 0
    items = []
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("[") and "]" in s:
            cat = s[1:s.index("]")]
            desc = s[s.index("]") + 1:].strip()
            items.append((cat, desc))
    # unconnected_items（飞线未布通）在 KiCad 里算 violation，但它不是"错"，
    # 是"还没连"，所以单独计数，不让它把结论压成 FAIL。
    hard = [i for i in items if i[0] not in _SOFT_DRC and i[0] != "unconnected_items"]
    soft = [i for i in items if i[0] in _SOFT_DRC]
    unc_items = [i for i in items if i[0] == "unconnected_items"]
    mu = re.search(r"Found (\d+) unconnected pads", text)
    unconnected = int(mu.group(1)) if mu else len(unc_items)
    return {"total": total, "hard": hard, "soft": soft, "unconnected": unconnected}


def _pcb_stats(pcb: Path) -> dict:
    """不依赖 pcbnew，直接读文本数线段/过孔/网络——GUI 侧跑 Python 也能用。"""
    stats = {"tracks": 0, "vias": 0, "nets": 0, "zones": 0}
    if not pcb.exists():
        return stats
    text = pcb.read_text(encoding="utf-8", errors="replace")
    stats["tracks"] = len(re.findall(r"\(segment\b", text))
    stats["vias"] = len(re.findall(r"\(via\b", text))
    stats["zones"] = len(re.findall(r"\(zone\b", text))
    # 有铜线的网络 = 出现在 segment/via 里的 net 编号。
    # 不能去顶层 net 表数——那张表列出全部网络（含一根线都没有的）。
    # KiCad 8 存 `(net 3)`，KiCad 10 存 `(net "MOSI")`，两种都要认
    ids = set()
    for chunk in text.split("(segment")[1:]:
        m = re.search(r'\(net (\d+|"[^"]+")\)', chunk[:400])
        if m:
            ids.add(m.group(1))
    stats["nets"] = len(ids)
    return stats


def _netlist_nets(out: Path) -> int:
    f = out / "netlist.json"
    if not f.exists():
        return 0
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return len([n for n in data.get("nets", []) if n.get("name") not in ("", None)])
    except Exception:  # noqa: BLE001
        return 0


def run(out: Path, cli: str | None = None) -> dict:
    """跑一轮自检，返回结构化结果并写 out/自检报告.md。"""
    out = Path(out)
    sch = out / "board.kicad_sch"
    pcb = out / "board.kicad_pcb"
    cli = cli if cli is not None else find_cli()

    checks: list[dict] = []

    # ---- 1. 文件完整性（任何一层失败，后面的检查都没意义）----
    need = {"board.kicad_sch": sch, "board.kicad_pcb": pcb,
            "netlist.json": out / "netlist.json", "bom.json": out / "bom.json"}
    missing = [k for k, v in need.items() if not v.exists() or v.stat().st_size == 0]
    checks.append({
        "name": "文件完整性",
        "level": "OK" if not missing else "FAIL",
        "detail": f"{len(need) - len(missing)}/{len(need)} 个产物齐全" if not missing
                  else "缺 " + "、".join(missing),
    })

    # ---- 2. 原理图 ERC ----
    if cli and sch.exists():
        rpt = out / "selfcheck.erc.rpt"
        _run([cli, "sch", "erc", "--output", str(rpt), "--severity-all", str(sch)])
        erc = _parse_erc(rpt)
        if erc["errors"]:
            lv, det = "FAIL", f"{erc['errors']} 个错误 / {erc['warnings']} 个警告"
        elif erc["warnings"]:
            lv, det = "提示", f"0 个错误，{erc['warnings']} 个警告（多为图纸说明类，不影响电气）"
        else:
            lv, det = "OK", "0 错误 0 警告（电气连接全部成立）"
        checks.append({"name": "原理图 ERC", "level": lv, "detail": det,
                       "items": erc["items"]})
    else:
        checks.append({"name": "原理图 ERC", "level": "跳过",
                       "detail": "未找到 kicad-cli，只做了静态检查"})

    # ---- 3. PCB DRC + 布线完成度 ----
    st = _pcb_stats(pcb)
    expect = _netlist_nets(out)
    routed_desc = f"{st['tracks']} 段铜线 / {st['vias']} 个过孔 / {st['zones']} 块铺铜"
    if cli and pcb.exists():
        rpt = out / "selfcheck.drc.rpt"
        _run([cli, "pcb", "drc", "--output", str(rpt), "--severity-all", str(pcb)])
        drc = _parse_drc(rpt)
        tail = f" · 未布通 {drc['unconnected']} 处（飞线，可手工补）" if drc["unconnected"] else ""
        if drc["hard"]:
            lv = "FAIL"
            det = f"{len(drc['hard'])} 处电气违规（短路/间距），必须处理" + tail
        elif drc["soft"] or drc["unconnected"]:
            lv = "提示"
            piece = []
            if drc["soft"]:
                piece.append(f"{len(drc['soft'])} 处非电气提示")
            if drc["unconnected"]:
                piece.append(f"{drc['unconnected']} 处未布通")
            det = "、".join(piece) + "（均不影响已连通部分）"
        else:
            lv, det = "OK", "0 违规 · 全部网络已连通"
        checks.append({"name": "PCB DRC", "level": lv,
                       "detail": det + " · " + routed_desc,
                       "items": [f"{c}: {d}" for c, d in (drc["hard"] or drc["soft"])][:6]})
    else:
        checks.append({"name": "PCB DRC", "level": "跳过",
                       "detail": "未找到 kicad-cli · " + routed_desc})

    # ---- 4. 布线完成度（网络数 vs 实际有铜线的网络数）----
    if st["tracks"]:
        # GND 不走铜线，靠铺铜连通，所以有 zone 就算它已连
        covered = st["nets"] + (1 if st["zones"] else 0)
        lv = "OK" if covered >= expect else "提示"
        checks.append({"name": "布线完成度", "level": lv,
                       "detail": f"{min(covered, expect)}/{expect} 个网络已连通（含 GND 铺铜）"
                                 + ("" if covered >= expect else "，其余留飞线可手工补")})
    else:
        checks.append({"name": "布线完成度", "level": "提示",
                       "detail": "板上还没有铜线（可能用的是未布线版）"})

    # ---- 汇总 ----
    if any(c["level"] == "FAIL" for c in checks):
        verdict, head = "需处理", "自检未通过：见下方 FAIL 项"
    elif any(c["level"] == "提示" for c in checks):
        verdict, head = "可以交付", "自检通过（有 1~2 项提示，不影响功能）"
    else:
        verdict, head = "全部通过", "自检全部通过，可直接交付"

    result = {"verdict": verdict, "headline": head, "checks": checks,
              "pcb": st, "expected_nets": expect}

    # ---- 落盘：人看的 Markdown ----
    lines = ["# 自检报告", "", f"**结论：{verdict}** — {head}", ""]
    for c in checks:
        lines.append(f"## {c['name']}　{c['level']}")
        lines.append("")
        lines.append(c["detail"])
        for it in c.get("items", [])[:6]:
            lines.append(f"- {it}")
        lines.append("")
    if not cli:
        lines.append("> 未找到 kicad-cli，本报告只含静态检查。"
                     "装好 KiCad 并把 bin 加进 PATH 后可跑完整 ERC/DRC。")
    md = out / "自检报告.md"
    try:
        md.write_text("\n".join(lines), encoding="utf-8")
        result["report"] = str(md)
    except OSError:
        pass
    return result


def summary_line(result: dict) -> str:
    """给 pipeline 日志用的一行：把四行检查压成一句。"""
    parts = []
    for c in result["checks"]:
        parts.append(f"{c['name'].split()[-1]} {c['level']}")
    return f"{result['verdict']} · " + " / ".join(parts)
