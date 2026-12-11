r"""PCB 生成层：BOM + 网表 → KiCad .kicad_pcb（真实封装 + 连好网络的焊盘）。

为什么单独用 pcbnew：
  原理图和 BOM/网表都是纯文本、标准库能搞定；但 PCB 要内联每个封装的真实焊盘几何
  （几十个 pad 的坐标/尺寸/层），手写 s-expression 极易出错。pcbnew 是 KiCad 官方
  Python API，加载库封装、分配网络、画板框全都可靠，生成的板子 KiCad 直接能开、能跑 DRC。

运行解释器：必须用 KiCad 自带的 python（D:\Kicad\bin\python.exe），它才带 pcbnew。
  系统 python / GUI 的 D:\python311 都没有 pcbnew——所以这是独立子进程，不走主流程。

答辩口径（对应本项目"模型做语义决策，代码做语法落地"）：
  模型选了什么器件、怎么连（BOM+网表）是语义；封装怎么摆、焊盘怎么连是语法。
  PCB 这一步就是纯语法落地：输入确定，输出确定，不消耗模型额度。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

try:
    import pcbnew
except ImportError:
    sys.stderr.write(
        "需要 KiCad 自带的 python（D:\\Kicad\\bin\\python.exe），它才有 pcbnew 模块。\n"
    )
    raise


def _fp_lib_dir() -> Path:
    """定位系统封装库。优先环境变量，其次 KiCad 默认安装路径。"""
    env = os.environ.get("KICAD9_FOOTPRINT_DIR") or os.environ.get("KICAD_FOOTPRINT_DIR")
    if env and Path(env).is_dir():
        return Path(env)
    candidates = [
        Path("D:/Kicad/share/kicad/footprints"),
        Path("D:/KiCad/share/kicad/footprints"),
        Path("C:/Program Files/KiCad/share/kicad/footprints"),
    ]
    for c in candidates:
        if c.is_dir():
            return c
    raise FileNotFoundError("找不到 KiCad 封装库目录（footprints）")


def _split_fp(footprint: str) -> tuple[str, str]:
    """'Package_QFP:TQFP-32_7x7mm_P0.8mm' → (库目录名, 封装名)。"""
    if ":" in footprint:
        lib, name = footprint.split(":", 1)
        return lib, name
    return "", footprint


def _load_footprint(lib_dir: Path, footprint: str):
    """从系统库加载封装；库名或名字对不上时给出可读错误。"""
    lib, name = _split_fp(footprint)
    if not lib:
        # 没带库前缀时，去常见子目录里找一次（容错手动填的封装名）
        for sub in ("Package_QFP", "Capacitor_SMD", "Resistor_SMD", "Connector_PinHeader_2.54mm"):
            p = lib_dir / (sub + ".pretty")
            if p.is_dir() and (p / (name + ".kicad_mod")).exists():
                return pcbnew.FootprintLoad(str(p), name)
        raise FileNotFoundError(f"封装名缺库前缀且未在常见库找到：{footprint}")
    pretty = lib_dir / (lib + ".pretty")
    if not pretty.is_dir():
        raise FileNotFoundError(f"封装库不存在：{pretty}")
    fp = pcbnew.FootprintLoad(str(pretty), name)
    if fp is None:
        raise FileNotFoundError(f"封装不存在：{lib}:{name}（在 {pretty}）")
    return fp


def _mm(v: float) -> int:
    """毫米 → KiCad 内部单位（nm）。"""
    return pcbnew.FromMM(v)


def _auto_layout(bom: dict) -> dict[str, tuple[float, float]]:
    """简单确定式网格布局：主控居中，其余按 BOM 顺序分行排列。

    这是"能看、能 DRC"的最简布局，不等于生产级自动布局。
    主控（U 开头且脚最多）放中间，IC 类占大格，被动件排成 2 行。
    """
    items = bom["items"]
    # 估算占位宽度（含 courtyard 外框，留足间距避免 DRC courtyards_overlap）。
    # QFP/模块给大格，排针按针数，被动件 0603 也要给够间距。
    def span(it: dict) -> float:
        fp = it["footprint"]
        if "TQFP-32" in fp:
            return 13.0
        if "ESP32-WROOM" in fp:
            return 20.0
        if "LQFP" in fp:
            return 15.0
        if "SOT-223" in fp:
            return 9.0
        if "DHT11" in fp:
            return 15.0
        if "PinHeader_1x06" in fp:
            return 18.0
        if "PinHeader_1x04" in fp:
            return 13.0
        if "PinHeader" in fp:
            return 8.0
        if "Crystal_HC49" in fp:
            return 11.0
        if "SW_SPST" in fp:
            return 7.0
        # 0603/0805/1812/SMB/LED：给 5mm，避免相邻外框碰在一起
        return 5.0

    # 板框 110x75，四周留 16mm 给安装孔，从左上开始蛇形排布
    x0, y0 = 16.0, 30.0
    row_h = 13.0
    max_w = 78.0
    x, y = x0, y0
    pos: dict[str, tuple[float, float]] = {}
    for it in items:
        w = span(it)
        if x + w > x0 + max_w:
            x = x0
            y += row_h
        pos[it["ref"]] = (x + w / 2.0, y)
        x += w + 2.5
    return pos


def _add_board_outline(board, w: float, h: float) -> None:
    """画 Edge.Cuts 矩形板框 + 四角安装孔。"""
    def line(x1, y1, x2, y2):
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
        seg.SetStart(pcbnew.VECTOR2I(_mm(x1), _mm(y1)))
        seg.SetEnd(pcbnew.VECTOR2I(_mm(x2), _mm(y2)))
        seg.SetLayer(pcbnew.Edge_Cuts)
        seg.SetWidth(_mm(0.1))
        board.Add(seg)

    line(5, 5, w - 5, 5)
    line(w - 5, 5, w - 5, h - 5)
    line(w - 5, h - 5, 5, h - 5)
    line(5, h - 5, 5, 5)


def _write_pro(board_path: Path) -> None:
    """生成配套 .kicad_pro，把最小通孔孔径放宽到 0.2mm。

    KiCad 的板级设计规则存在 .kicad_pro（不在 .kicad_pcb 里）。ESP32-WROOM 等
    模块封装自带 0.2mm 散热过孔，默认 0.3mm 会对这些合法过孔误报 drill_out_of_range。
    """
    pro = board_path.with_suffix(".kicad_pro")
    # 原理图导出可能已写过 board.kicad_pro（含 schematic 段），必须合并而非覆盖，
    # 否则用 KiCad 打开工程时丢掉原理图侧的设置。
    data: dict = {}
    if pro.exists():
        try:
            data = json.loads(pro.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    data.setdefault("meta", {"filename": pro.name, "version": 1})
    rules = data.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rules", {})
    rules["min_through_hole_diameter"] = 0.2
    rules["min_via_diameter"] = 0.4
    rules["min_via_drill"] = 0.2
    # 板级间距规则：默认 0.2mm 对 0.8mm 间距的 QFP 太紧（焊盘 0.55 宽，
    # 两侧各留 0.325 已无空间）。0.15mm 是主流板厂（嘉立创等）的常规工艺能力，
    # 写进工程文件，让"布线器守的规矩"和"DRC 判的规矩"是同一套。
    rules["min_clearance"] = 0.15
    ns = data.setdefault("net_settings", {})
    ns.setdefault("meta", {"version": 3})
    classes = ns.setdefault("classes", [])
    if not classes:
        classes.append({})
    d = classes[0]
    d.setdefault("name", "Default")
    d.setdefault("clearance", 0.15)
    d.setdefault("track_width", 0.2)
    d.setdefault("via_diameter", 0.6)
    d.setdefault("via_drill", 0.3)
    d["clearance"] = 0.15
    pro.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def build_pcb(bom: dict, netlist: dict, out_path: Path) -> dict:
    """主入口：生成一块含真实封装、焊盘已按网表连好网络的 PCB。"""
    lib_dir = _fp_lib_dir()
    board = pcbnew.BOARD()

    # 1) 建网络表：net 0 是"No Net"，我们的网络从 1 开始
    net_objs: dict[str, object] = {}
    for net in netlist["nets"]:
        name = net["name"]
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        net_objs[name] = ni

    # 2) ref.pin → 网络名 映射（焊盘分配靠它）
    pin2net: dict[tuple[str, str], str] = {}
    for net in netlist["nets"]:
        for pin in net["pins"]:
            pin2net[(pin["ref"], str(pin["pin"]))] = net["name"]

    # 3) 布局 + 加载封装 + 摆位 + 分网
    pos = _auto_layout(bom)
    loaded, missing = 0, []
    for it in bom["items"]:
        ref = it["ref"]
        try:
            fp = _load_footprint(lib_dir, it["footprint"])
        except FileNotFoundError as e:
            missing.append(str(e))
            continue
        fx, fy = pos.get(ref, (50.0, 50.0))
        fp.SetPosition(pcbnew.VECTOR2I(_mm(fx), _mm(fy)))
        fp.SetReference(ref)
        fp.SetValue(it.get("value", ""))
        board.Add(fp)
        loaded += 1
        # 给每个焊盘分配网络；网表没提到的脚保持 No Net（正常，如 NC 脚）
        for pad in fp.Pads():
            pnum = str(pad.GetNumber())
            net_name = pin2net.get((ref, pnum))
            if net_name and net_name in net_objs:
                pad.SetNet(net_objs[net_name])

    # 4) 板框 + 安装孔（用真实 MountingHole 封装，孔环/阻焊符合设计规则）
    #    板高按实际布局行数算：最后一行器件 y + 底部留白，避免下方空一大片或越界
    max_row_y = max((py for _, py in pos.values()), default=35.0)
    board_w = 110.0
    board_h = max(62.0, max_row_y + 22.0)
    _add_board_outline(board, board_w, board_h)
    # ESP32-WROOM 等无线模块封装自带天线 keepout 区，四角安装孔（尤其左上角）
    # 会落进 keepout 触发 items_not_allowed / courtyard 冲突。这类板跳过安装孔。
    has_keepout = any("ESP32-WROOM" in it["footprint"] for it in bom["items"])
    if not has_keepout:
        hole_pretty = lib_dir / "MountingHole.pretty"
        for idx, (hx, hy) in enumerate(
            [(10, 10), (board_w - 10, 10), (10, board_h - 10), (board_w - 10, board_h - 10)], 1
        ):
            if hole_pretty.is_dir():
                mh = pcbnew.FootprintLoad(str(hole_pretty), "MountingHole_3.2mm_M3")
                if mh is not None:
                    mh.SetPosition(pcbnew.VECTOR2I(_mm(hx), _mm(hy)))
                    mh.SetReference(f"H{idx}")
                    mh.SetValue("MountingHole_3.2mm_M3")
                    board.Add(mh)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    pcbnew.SaveBoard(str(out_path), board)
    _write_pro(out_path)
    stats = {
        "footprints": loaded,
        "nets": len(net_objs),
        "pads_with_net": sum(1 for fp in board.GetFootprints() for p in fp.Pads() if p.GetNetCode() > 0),
        "missing": missing,
    }
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="BOM + 网表 → KiCad PCB")
    ap.add_argument("--bom", required=True, help="bom.json 路径")
    ap.add_argument("--netlist", required=True, help="netlist.json 路径")
    ap.add_argument("--out", default="board.kicad_pcb", help="输出 .kicad_pcb 路径")
    args = ap.parse_args(argv)

    bom = json.loads(Path(args.bom).read_text(encoding="utf-8"))
    netlist = json.loads(Path(args.netlist).read_text(encoding="utf-8"))
    out = Path(args.out)
    stats = build_pcb(bom, netlist, out)
    print(f"PCB 生成完成：{out}")
    print(f"  封装 {stats['footprints']} 个 / 网络 {stats['nets']} 个 / 已连网焊盘 {stats['pads_with_net']} 个")
    if stats["missing"]:
        print(f"  警告：{len(stats['missing'])} 个封装未找到：")
        for m in stats["missing"]:
            print(f"    - {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
