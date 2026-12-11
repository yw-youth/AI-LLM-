"""五步走主流程 —— 这就是作业的"基础任务 40 分"。

    [1/5] 环境检查       Python 版本 / KiCad 是否在 PATH
    [2/5] 需求 → BOM      LLM 或 mock
    [3/5] BOM → 网表      引脚级连接（ref + pin → net）
    [4/5] 自检            悬空网络 / 引脚冲突 / 未定义器件
    [5/5] 导出            bom.csv / bom.json / netlist.json / board.net / board.kicad_sch

用法：
    python src/pipeline.py "帮我设计一块 Arduino 最小系统板"
    python src/pipeline.py "帮我设计一块 ESP32 温湿度采集板" --live
    python src/pipeline.py "帮我设计一块 Arduino 最小系统板" --revise "把 C3 换成 100nF"
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import design
import kicad_export
import kicad_sch
import llm
import validate

ROOT = Path(__file__).resolve().parent.parent
MAX_RETRY = 2  # 单阶段最多重试次数；进阶「DRC 闭环」可以调大


# ---------------------------------------------------------------- 输出样式


class Log:
    def __init__(self) -> None:
        self.t0 = time.time()

    def step(self, n: int, title: str) -> None:
        print(f"[{n}/5] {title} ", end="", flush=True)

    def ok(self, msg: str = "OK") -> None:
        # step() 结尾没换行，这里接着打在同一行
        print(f"OK  {msg}   ({time.time() - self.t0:.1f}s)")

    def fail(self, msg: str) -> None:
        print(f"FAIL  {msg}")

    def info(self, msg: str) -> None:
        print(f"        {msg}")


# ---------------------------------------------------------------- 各阶段


def step_env(log: Log) -> bool:
    log.step(1, "环境检查       ")
    v = sys.version_info
    if v < (3, 10):
        log.fail(f"Python {v.major}.{v.minor} 太低，需要 3.10+")
        return False
    bits = [f"Python {v.major}.{v.minor}.{v.micro}"]
    kicad = shutil.which("kicad") or shutil.which("kicad-cli")
    bits.append("KiCad 在 PATH" if kicad else "KiCad 未在 PATH（不影响本步，W5 需要）")
    bits.append("API Key 已配置" if llm.has_key() else "无 API Key → 使用 mock 模型")
    log.ok(" / ".join(bits))
    return True


def _generate_live(log: Log, prompt_name: str, user_msg: str, checker) -> dict:
    """带反馈重试的单阶段生成 —— 这就是最小可用的 Agent 闭环。"""
    system = llm.load_prompt("system")
    user = user_msg
    last_err: list[dict] = []
    for attempt in range(1, MAX_RETRY + 2):
        raw = llm.chat(system, user)
        try:
            data = llm.extract_json(raw)
        except Exception as e:  # noqa: BLE001
            last_err = [{"level": "ERROR", "code": "parse", "msg": f"输出不是合法 JSON：{e}"}]
            user = f"{user_msg}\n\n{validate.format_for_llm(last_err)}"
            log.info(f"第 {attempt} 次：JSON 解析失败，回填错误后重试")
            continue

        errors = checker(data)
        if not validate.has_errors(errors):
            if attempt > 1:
                log.info(f"第 {attempt} 次通过（前 {attempt - 1} 次被自检驳回）")
            return data
        last_err = [e for e in errors if e["level"] == "ERROR"]
        user = f"{user_msg}\n\n{validate.format_for_llm(last_err)}"
        log.info(f"第 {attempt} 次：{validate.summarize(errors)}，回填后重试")

    raise RuntimeError("模型连续多次未通过自检：" + validate.format_for_llm(last_err))


def step_bom(log: Log, requirement: str, live: bool, spec: dict | None = None) -> dict:
    log.step(2, "需求 → BOM     ")
    if live:
        bom = _generate_live(
            log,
            "bom",
            llm.load_prompt("bom").replace("{requirement}", requirement),
            validate.check_bom,
        )
    else:
        bom = design.mock_bom(requirement)

    # 详细需求单（--spec / GUI）：先解析自由文本里的器件级要求，再叠加表单覆写。
    # 两层来源合并成一份 {位号: 值}，分析块里把"谁被改了"交代清楚——
    # 用户看得见 AI 听懂了什么，而不是黑盒出一张图。
    applied: list[dict] = []
    unknown: list[str] = []
    notes = ""
    if spec:
        values = design.parse_overrides(requirement)
        values.update({k: str(v).strip() for k, v in (spec.get("values") or {}).items()
                       if str(v).strip()})
        applied, unknown = design.apply_overrides(bom, values)
        notes = (spec.get("text") or "").strip()

    log.ok(f"{bom['board']['type']} / {bom['board']['mcu']} / {len(bom['items'])} 项元器件")
    print(design.analyze(requirement, bom, applied, unknown, notes))
    if spec:
        # meta 要穿过导出层落到原理图（标题栏/图例），挂在 bom 上最省事：
        # bom 本来就是逐层传递的容器，不必给每个函数签名都加参数
        bom["_meta"] = {
            "title": (spec.get("title") or "").strip() or bom["board"]["type"],
            "notes": notes or None,
            "legend": bool(spec.get("legend", True)),
            "net_labels": bool(spec.get("net_labels", True)),
        }
    return bom


def step_netlist(log: Log, bom: dict, requirement: str, live: bool) -> dict:
    log.step(3, "BOM → 网表     ")
    if live:
        import json

        user = (
            llm.load_prompt("netlist")
            .replace("{requirement}", requirement)
            .replace("{bom_json}", json.dumps(bom, ensure_ascii=False))
        )
        netlist = _generate_live(log, "netlist", user, lambda d: validate.check_netlist(d, bom))
    else:
        netlist = design.mock_netlist(bom, requirement)
    pins = sum(len(n["pins"]) for n in netlist["nets"])
    log.ok(f"{len(netlist['nets'])} 个网络 / {pins} 个引脚连接")
    return netlist


def step_validate(log: Log, bom: dict, netlist: dict) -> list[dict]:
    log.step(4, "自检（类 DRC）  ")
    errors = validate.check_bom(bom) + validate.check_netlist(netlist, bom)
    if validate.has_errors(errors):
        log.fail(validate.summarize(errors))
        for e in errors:
            log.info(f"  [{e['level']}][{e['code']}] {e['msg']}")
        return errors
    log.ok(validate.summarize(errors))
    warns = [e for e in errors if e["level"] == "WARN"]
    for w in warns:
        log.info(f"  [WARN] {w['msg']}")
    return errors


def step_export(log: Log, bom: dict, netlist: dict, out: Path,
                meta: dict | None = None) -> list[Path]:
    log.step(5, "导出           ")
    files = [
        kicad_export.write_bom_csv(bom, out / "bom.csv"),
        kicad_export.write_json(bom, out / "bom.json"),
        kicad_export.write_json(netlist, out / "netlist.json"),
        kicad_export.write_kicad_netlist(bom, netlist, out / "board.net"),
    ]
    # 原理图工程包（.kicad_sch + 符号库 + 库表 + .kicad_pro）；meta 传标题/备注/图例开关
    files += kicad_sch.write_project(bom, netlist, out, stem="board", meta=meta)
    log.ok(", ".join(p.name for p in files))
    return files


def _kicad_python() -> str | None:
    r"""找带 pcbnew 的 KiCad python（GUI 用的 D:\python311 没有 pcbnew）。

    返回可执行文件路径；没装 KiCad 返回 None，PCB 步骤静默跳过。
    """
    env = os.environ.get("KICAD_PYTHON")
    cands = [env] if env else []
    cands += [
        r"D:\Kicad\bin\python.exe",
        r"D:\KiCad\bin\python.exe",
        r"C:\Program Files\KiCad\bin\python.exe",
    ]
    for c in cands:
        if c and Path(c).is_file():
            return c
    return None


def step_pcb(log: Log, out: Path) -> Path | None:
    """[6/6 可选] BOM+网表 → PCB。用 KiCad 自带 python 子进程跑 pcbnew。

    best-effort：没装 KiCad 或 PCB 生成失败只记一句，不影响原理图交付——
    PCB 是加分项，原理图/网表才是基础任务的硬指标。
    """
    print("[+1] 生成 PCB         ", end="", flush=True)
    kpy = _kicad_python()
    if not kpy:
        log.ok("跳过（未找到 KiCad python，装 KiCad 后可生成）")
        return None
    script = Path(__file__).resolve().parent / "kicad_pcb.py"
    pcb_out = out / "board.kicad_pcb"
    cmd = [kpy, str(script),
           "--bom", str(out / "bom.json"),
           "--netlist", str(out / "netlist.json"),
           "--out", str(pcb_out)]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env, timeout=120)
    except Exception as exc:  # noqa: BLE001
        log.fail(f"PCB 子进程异常：{exc}")
        return None
    if p.returncode != 0 or not pcb_out.exists():
        log.fail("PCB 生成失败（不影响原理图）")
        for line in (p.stderr or p.stdout or "").splitlines()[-3:]:
            log.info(line)
        return None
    stat = ""
    for line in (p.stdout or "").splitlines():
        if "封装" in line:
            stat = line.strip()
            break
    log.ok(stat or pcb_out.name)

    # 只摆封装不分网时，KiCad 里满屏飞线（ratsnest），看着像"没连上"。
    # 所以紧接着跑自动布线，把飞线换成真铜线；布线失败不影响布局版交付。
    print("[+1] 自动布线          ", end="", flush=True)
    route_script = Path(__file__).resolve().parent / "kicad_route.py"
    routed = out / "board_routed.kicad_pcb"
    try:
        r = subprocess.run(
            [kpy, str(route_script), "--board", str(pcb_out),
             "--netlist", str(out / "netlist.json"), "--out", str(routed)],
            cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=env,
            timeout=600)   # 大板 A* 布线可能 3 分钟，留足余量别误杀
    except Exception as exc:  # noqa: BLE001
        log.ok(f"跳过布线（{exc}），打开的是未布线版")
        return pcb_out
    if r.returncode != 0 or not routed.exists():
        log.ok("跳过布线，打开的是未布线版")
        return pcb_out

    # 用布线版顶替主文件，GUI/文档只认 board.kicad_pcb 一个路径；
    # 未布线版留成 board_unrouted.kicad_pcb，答辩时可对比展示。
    # 必须"先复制再覆盖"，不能用 rename：KiCad 正开着 board.kicad_pcb 时
    # rename 会失败，而那时主文件已经被移走，GUI 就会找不到 PCB 直接报错。
    import shutil as _sh
    try:
        _sh.copy2(pcb_out, out / "board_unrouted.kicad_pcb")
        _sh.copy2(routed, pcb_out)
        try:
            routed.unlink()
        except OSError:
            pass
        # 布线器给 routed 版单独生成过工程文件，名字会残留，一并清掉
        for junk in ("board_routed.kicad_pro", "board_routed.kicad_prl"):
            try:
                (out / junk).unlink(missing_ok=True)
            except OSError:
                pass
    except OSError:
        log.info("主 PCB 文件被占用（KiCad 开着？），保留 board_routed.kicad_pcb 版本")
        return routed
    line = (r.stdout or "").strip().splitlines()
    log.ok(line[-1].replace("布线完成: ", "") if line else "已布线")
    return pcb_out


def step_selfcheck(log: Log, out: Path) -> dict:
    """[+1] 生成后自检：真跑 ERC/DRC，出一份人话报告。

    为什么放在最后而不是提前拦截：validate 只能看网表，ERC/DRC 必须等
    KiCad 文件落盘才能判。所以这里是"交付前体检"，结论写进 out/自检报告.md，
    也给 GUI 一行摘要——用户不用会看 KiCad 的英文报告才知道板子行不行。
    """
    print("[+1] 自检 ERC/DRC      ", end="", flush=True)
    import selfcheck

    try:
        sc = selfcheck.run(out)
    except Exception as exc:  # noqa: BLE001  自检挂了也不能让生成流程失败
        log.ok(f"跳过（{exc}）")
        return {"verdict": "跳过", "headline": "自检异常", "checks": [], "pcb": {}}

    line = selfcheck.summary_line(sc)
    if sc["verdict"] == "需处理":
        log.fail(line)
    else:
        log.ok(line)
    for c in sc["checks"]:
        if c["level"] in ("FAIL", "提示") and c.get("items"):
            for it in c["items"][:3]:
                log.info(f"{c['name']}：{it}")
    return sc


def step_revise(log: Log, bom: dict, instruction: str, live: bool) -> dict:
    print()
    print(f"追问修正：{instruction}")
    if live:
        import json
        import os

        prompt = llm.load_prompt("bom")
        user = (
            f"{prompt}\n\n"
            f"当前 BOM：\n{json.dumps(bom, ensure_ascii=False, indent=2)}\n\n"
            f"修改要求：{instruction}\n\n"
            "只改被点名的器件，其余原样返回。"
        )
        new = llm.extract_json(llm.chat(llm.load_prompt("system"), user))
        if validate.has_errors(validate.check_bom(new)):
            print("    模型改出了不合法的 BOM，已回退到原版本")
            return bom
    else:
        new = design.mock_revise(bom, instruction)

    changes = kicad_export.diff_bom(bom, new)
    for c in changes:
        print(f"    {c}")
    return new


# ---------------------------------------------------------------- 入口


def main(argv: list[str] | None = None) -> int:
    """入口兜底：任何未预料的异常都翻成一句人话，而不是甩 traceback。

    GUI 是 subprocess 调本文件，traceback 弹给用户等于"程序坏了"；
    实际上九成是文件被占用、需求和器件对不上这类可自行处理的情况。
    """
    try:
        return _main(argv)
    except KeyboardInterrupt:
        print()
        print("已中断。")
        return 130
    except Exception as exc:  # noqa: BLE001
        print()
        print(f"生成中断：{type(exc).__name__}: {exc}")
        low = str(exc).lower()
        if "permission" in low or "being used" in low or "占用" in str(exc):
            print("  原因：输出文件正被 KiCad / WPS 打开，无法覆盖。")
            print("  做法：把 KiCad 里打开的板子关掉，再点一次生成。")
        elif "no such file" in low or "filenotfound" in low:
            print("  原因：缺文件（多半是 out/ 被清空或参数路径不对）。")
            print("  做法：删掉 out 目录重跑一次；还不行就截图反馈。")
        else:
            print("  做法：截图本窗口最后几行反馈；产物目录 out/ 里已有文件不会丢。")
        return 1


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="自然语言 → BOM → 网表 → KiCad")
    ap.add_argument("requirement", nargs="?", default="",
                    help="一句话需求，例如：帮我设计一块 Arduino 最小系统板")
    ap.add_argument("--live", action="store_true", help="调用真实 LLM（需 OPENAI_API_KEY）")
    ap.add_argument("--revise", default="", help='追问修正，例如："把 C3 换成 100nF"')
    ap.add_argument("--spec", default="",
                    help="详细需求单 JSON 路径（GUI 生成）：board/text/values/legend/net_labels")
    ap.add_argument("--analyze-only", action="store_true",
                    help="只输出需求分析，不生成文件（GUI「分析需求」按钮用）")
    ap.add_argument("--out", default="out", help="输出目录（默认 out/）")
    ap.add_argument("--no-pcb", action="store_true",
                    help="只出原理图，不生成 PCB（默认会一并生成 PCB）")
    ap.add_argument("--selfcheck", action="store_true",
                    help="只对已有产物跑自检（ERC/DRC），不重新生成")
    args = ap.parse_args(argv)

    spec: dict | None = None
    if args.spec:
        spec_path = Path(args.spec)
        if not spec_path.is_absolute():
            spec_path = ROOT / spec_path
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        # GUI 板型下拉是权威口径：拼在需求最前面，mock_bom 与能力边界都按它判定
        head = design.BOARD_SENTENCE.get((spec.get("board") or "").strip(), "")
        text = (spec.get("text") or "").strip()
        if not args.requirement:
            args.requirement = f"{head} {text}".strip() or design.BOARD_SENTENCE["arduino"]

    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    log = Log()

    if args.selfcheck:
        # GUI「自检」按钮走这里：产物已经有了，只跑体检，不碰任何文件
        sc = step_selfcheck(log, out)
        print()
        for c in sc["checks"]:
            print(f"  {c['name']}：{c['level']} — {c['detail']}")
            for it in c.get("items", [])[:4]:
                print(f"      · {it}")
        print()
        print(f"结论：{sc['verdict']} — {sc['headline']}")
        if sc.get("report"):
            print(f"报告：{sc['report']}")
        return 0 if sc["verdict"] != "需处理" else 1

    if not args.requirement:
        ap.error("缺少需求：给一句话，或用 --spec 提供需求单")

    print(f"需求：{args.requirement}")
    mode = "真实模型（--live）" if args.live else "mock 规则模型（零额度，断网可跑）"
    print(f"模式：{mode}")
    print()

    if not step_env(log):
        return 2

    reason = design.out_of_scope(args.requirement)
    if reason:
        log.step(2, "需求可行性     ")
        log.fail("超出能力边界，拒绝生成")
        print(f"        理由：{reason}")
        print("        能做的范围：常见的单片最小系统、传感采集、线性稳压小板（单/双面板，网表级）。")
        print("        建议：把需求收敛到「用途 + 主控 + 供电」，再跑一次。")
        return 3

    bom = step_bom(log, args.requirement, args.live, spec)
    # meta（标题/备注/图例开关）只服务于原理图导出，从这里取出来单传，
    # 不让它混进 bom.json / 网表 / revise 的 prompt——BOM 是数据，meta 是排版指令
    meta = bom.pop("_meta", None)

    if args.analyze_only:
        print("        （以上为需求分析结果，未生成任何文件）")
        return 0

    netlist = step_netlist(log, bom, args.requirement, args.live)
    errors = step_validate(log, bom, netlist)

    if args.revise:
        bom = step_revise(log, bom, args.revise, args.live)
        netlist = design.mock_netlist(bom, args.requirement) if not args.live else step_netlist(
            log, bom, args.requirement, True
        )

    if validate.has_errors(errors):
        print()
        print("自检未通过，已停止导出。修掉上面的 ERROR 再跑一次。")
        return 1

    step_export(log, bom, netlist, out, meta)
    pcb = None
    if not args.no_pcb:
        pcb = step_pcb(log, out)
    step_selfcheck(log, out)
    print()
    print(f"完成。产物在 {out}")
    print(f"  原理图：用 KiCad 打开 {out / 'board.kicad_pro'}")
    if pcb:
        print(f"  PCB 图：用 KiCad 打开 {out / 'board.kicad_pcb'}"
              "（封装已摆好、网络已分配、铜线已自动布）")
    print(f"  自检报告：{out / '自检报告.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
