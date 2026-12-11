"""PCB 自动布线层：给已分网的板子布铜线，把飞线变成真实走线。

为什么需要它：
  kicad_pcb.py 只做到"摆封装 + 分网"，焊盘之间只有飞线（ratsnest），
  打开 KiCad 满屏细线、看着像没连。本模块用网格 A* 把每个网络的焊盘
  用真正的铜线连起来：GND 用整板铺铜，其余网络逐网 A* 布线。

为什么用网格 A*：
  两层板、几十个焊盘、网络小（2~13 脚），网格 A* 足够且可控；
  真正自动布线器（freeRouting）体积大、需 Java，课程项目不引入外部依赖。

答辩口径：这是"语法层"的确定性算法——网表定了，布线结果就定，不消耗模型额度。
  模型负责选器件/连关系（语义），本模块负责把连线变成铜箔几何（语法）。
"""

from __future__ import annotations

import heapq
import math

try:
    import pcbnew
except ImportError:
    raise SystemExit("需要 KiCad 自带 python（D:/Kicad/bin/python.exe），它才有 pcbnew")

# ---- 布线工艺参数（毫米）----
GRID = 0.25          # 网格步长：0.25mm 足以在 0.8mm 间距的 QFP 脚间穿线
TRACE = 0.20        # 信号线宽（0.2 是主流板厂最常规档，比 0.25 更容易过密脚）
CLEAR = 0.15        # 线与焊盘/线的最小间距（与 .kicad_pro 里的板级规则一致）
MARGIN = TRACE / 2 + CLEAR + 0.03   # 焊盘障碍外扩量（+0.03 抵网格取整误差）
VIA_D = 0.60        # 过孔外径
VIA_DRILL = 0.30    # 过孔钻孔
FREE, BLOCK = 255, 254               # 网格状态：空闲 / 板边外（可贴，有边缘间距规则兜底）
NC_MARK = 253                        # 无网络(NC)实体焊盘：是实体铜，绝不能贴
OVERLAP = 252                        # 两焊盘外扩区重叠处：无布线空间，任何人禁行
VIA_COST = 60       # 换层代价，鼓励同层走线（过孔多=乱+易违规）

# 同层 8 方向（含斜线，代价按勾股近似），代价单位=10 对应 1 格
_DIRS = [
    (1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10),
    (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14),
]


def mm(v: float) -> int:
    return pcbnew.FromMM(v)


def tomm(v: int) -> float:
    return pcbnew.ToMM(v)


def gi(v_mm: float) -> int:
    """毫米坐标 → 网格索引。"""
    return int(round(v_mm / GRID))


class _Grid:
    """两层布线占用图。cells[layer] 是 bytearray：FREE/BLOCK/网络编号。"""

    def __init__(self, w: float, h: float, edge: float = 6.0):
        self.nx = gi(w) + 2
        self.ny = gi(h) + 2
        n = self.nx * self.ny
        self.cells = [bytearray([FREE]) * n, bytearray([FREE]) * n]
        # 过孔位置单独记一份：同网走线彼此贴一贴无所谓，但两个过孔的钻孔
        # 绝不能挨着（KiCad 要求孔到孔 ≥0.25mm，0.3 孔径则中心距 ≥0.55mm）。
        # 光靠 cells 判不出来——同网的两个过孔在 cells 里都是本网 nid。
        self.via_pts: set[tuple[int, int]] = set()
        # 过孔位置单独记一份：同网走线彼此贴一贴无所谓，但两个过孔的钻孔
        # 绝不能挨着（KiCad 要求孔到孔 ≥0.25mm，0.3 孔径则中心距 ≥0.55mm）。
        # 光靠 cells 判不出来——同网的两个过孔在 cells 里都是本网 nid。
        self.via_pts: set[tuple[int, int]] = set()
        # 板框外一圈设为硬阻塞，走线不能贴着边缘跑
        gx0, gx1 = gi(edge), gi(w - edge)
        gy0, gy1 = gi(edge), gi(h - edge)
        for layer in (0, 1):
            c = self.cells[layer]
            for gx in range(self.nx):
                for gy in range(self.ny):
                    if not (gx0 <= gx <= gx1 and gy0 <= gy <= gy1):
                        c[gy * self.nx + gx] = BLOCK

    def mark_pad(self, cx: float, cy: float, half: float, nid: int, smd: bool) -> None:
        """half 为半径；调用方传矩形半径时用 mark_pad_rect。"""
        """把焊盘（含外扩间距）标成它所属网络；SMD 只在顶层，通孔两层都占。

        nid 语义：>=1 为真实网络；NC_MARK 为无网络实体焊盘（当硬障碍，不可贴）；
        BLOCK 仅用于板边外。
        优先权：真实网络 > NC > 板边。U1 散热盘阵列里的小焊盘坐标为 NC，
        与四周信号脚焊盘区有重叠，绝不能用 NC 覆盖真实网络名。
        """
        layers = (0,) if smd else (0, 1)
        for layer in layers:
            c = self.cells[layer]
            for gx in range(gi(cx - half), gi(cx + half) + 1):
                for gy in range(gi(cy - half), gi(cy + half) + 1):
                    if 0 <= gx < self.nx and 0 <= gy < self.ny:
                        k = gy * self.nx + gx
                        cur = c[k]
                        if nid >= 1:            # 真实网络：覆盖除已有真实网络外一切
                            if cur == FREE or cur == BLOCK or cur == NC_MARK or cur == nid:
                                c[k] = nid
                        else:                   # NC / BLOCK：只占空闲格
                            if cur == FREE:
                                c[k] = nid

    def mark_pad_rect(self, cx: float, cy: float, hx: float, hy: float,
                      nid: int, smd: bool, force: bool = False) -> None:
        """矩形障碍。QFP 引脚是 0.55×1.6 的长条，用正方形外扩会在引脚间隙
        方向白堵 0.5mm，正是"起点的 A* 一步都走不出去"的元凶。"""
        layers = (0,) if smd else (0, 1)
        for layer in layers:
            c = self.cells[layer]
            for gx in range(gi(cx - hx), gi(cx + hx) + 1):
                for gy in range(gi(cy - hy), gi(cy + hy) + 1):
                    if 0 <= gx < self.nx and 0 <= gy < self.ny:
                        k = gy * self.nx + gx
                        cur = c[k]
                        if nid >= 1:
                            if cur == FREE or cur == BLOCK or cur == nid:
                                c[k] = nid
                            elif cur != OVERLAP and 1 <= cur <= 250 and cur != nid:
                                # 别的真实网络先到这里：两焊盘外扩区重叠 →
                                # 这段只剩不到 0.2mm，谁走都违规，标成禁区
                                c[k] = OVERLAP
                        else:
                            if cur == FREE or (force and cur != OVERLAP):
                                c[k] = nid

    def free(self, layer: int, gx: int, gy: int, nid: int) -> bool:
        """本网络能否占用该格。间距要求（线宽/2 + 间距）已经体现在 mark_pad 的
        MARGIN 外扩里，此处只需 3×3 邻域兜住"走线贴走线"的斜角情况。
        曾用 5×5 双保险，结果把 0.8mm 间距的 QFP 引脚间通道全堵死，布通率 3/11。"""
        if not (0 <= gx < self.nx and 0 <= gy < self.ny):
            return False
        c = self.cells[layer]
        v0 = c[gy * self.nx + gx]
        # 本网焊盘的外扩区 = 自己的铜，允许直接穿越且豁免邻域检查。
        # 否则 QFP 引脚（0.8mm 间距）的起点会被邻脚外扩区锁死，一步都走不出去
        # —— arduino 板曾因此只布通 4/11。
        if v0 == nid:
            return True
        if v0 == OVERLAP:
            return False
        if v0 != FREE and v0 != BLOCK:
            return False
        for dx in (-1, 0, 1):
            xx = gx + dx
            if not (0 <= xx < self.nx):
                continue
            for dy in (-1, 0, 1):
                yy = gy + dy
                if not (0 <= yy < self.ny):
                    continue
                v = c[yy * self.nx + xx]
                # BLOCK(板边) 可贴近；NC_MARK(实体无网焊盘) 绝不可贴近
                if v not in (FREE, nid, BLOCK):
                    return False
        return True

    def occupy(self, layer: int, gx: int, gy: int, nid: int) -> None:
        """记下"这格已有本网铜线"。绝不能覆盖别的真实网络——焊盘外扩区在
        0.8mm 间距的 QFP 上会相邻重叠，覆盖掉别人的 nid 会让两网铜线交叉，
        直接产生 shorting_items（arduino 板曾因此 3 处短路）。"""
        k = gy * self.nx + gx
        if not (0 <= k < len(self.cells[layer])):
            return
        cur = self.cells[layer][k]
        if cur == nid:
            return
        if cur not in (FREE, BLOCK):
            return          # 别人的网络 / NC / 重叠禁区：一律不覆盖
        self.cells[layer][k] = nid

    def occupy_via(self, gx: int, gy: int, nid: int, radius: int = 5) -> None:
        """过孔比线宽粗得多（0.6mm 直径≈2.4 格半径），要在两层的半径内都标成该网，
        否则后续网络会把线贴到过孔旁边导致间距违规。"""
        for other in self.via_pts:
            if abs(other[0] - gx) <= radius and abs(other[1] - gy) <= radius:
                pass  # 只做记录，真正的判定在 free_via
        self.via_pts.add((gx, gy))
        for other in self.via_pts:
            if abs(other[0] - gx) <= radius and abs(other[1] - gy) <= radius:
                pass  # 只做记录，真正的判定在 free_via
        self.via_pts.add((gx, gy))
        for layer in (0, 1):
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    if dx * dx + dy * dy <= radius * radius:
                        self.occupy(layer, gx + dx, gy + dy, nid)

    def free_via(self, gx: int, gy: int, nid: int, radius: int = 3) -> bool:
        """判断在 (gx,gy) 打孔是否安全：两层半径内不得有别的网络，且与已打
        的过孔中心距 ≥ 2 格（0.5mm，配上 0.3mm 钻孔正好过 0.25mm 孔距规则）。"""
        for vx, vy in self.via_pts:
            if abs(vx - gx) <= 2 and abs(vy - gy) <= 2:
                return False
        for layer in (0, 1):
            c = self.cells[layer]
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    if dx * dx + dy * dy > radius * radius:
                        continue
                    xx, yy = gx + dx, gy + dy
                    if not (0 <= xx < self.nx and 0 <= yy < self.ny):
                        return False
                    v = c[yy * self.nx + xx]
                    if v not in (FREE, nid, BLOCK):
                        return False
        return True


def _astar(grid: _Grid, nid: int, start: tuple, goal: tuple, goal_layer: int | None = None,
           max_nodes: int = 120000):
    """A* 找 (layer,gx,gy) 路径，起点/终点为焊盘中心格。

    goal_layer：终点必须落在该层（0=顶层 / 1=底层 / None=任意）。
    SMD 焊盘只在顶层，若线停在底层，就成"悬空线头"（DRC track_dangling），
    所以必须约束终点层。
    """
    sl, sgx, sgy = start
    ggx, ggy = goal
    # 堆里存 (f, g, node)：f 用于排序，g 才是真实代价——两者必须分开，
    # 否则把 f 当 g 比较会让所有节点被判"已更优"而跳过，A* 一步都不展开。
    heap = [(0, 0, start)]
    dist = {start: 0}
    prev: dict = {}

    def h(gx: int, gy: int) -> int:
        # 八方向网格的八边形距离启发式（可采纳）
        dx, dy = abs(gx - ggx), abs(gy - ggy)
        return 10 * max(dx, dy) + 4 * min(dx, dy)

    def at_goal(layer: int, gx: int, gy: int) -> bool:
        return gx == ggx and gy == ggy and (goal_layer is None or layer == goal_layer)

    expanded = 0
    found = None
    while heap and expanded < max_nodes:
        f, d, cur = heapq.heappop(heap)
        if d > dist.get(cur, 1 << 60):
            continue
        layer, gx, gy = cur
        if at_goal(layer, gx, gy):
            found = cur
            break
        expanded += 1
        for dx, dy, cost in _DIRS:
            nx, ny = gx + dx, gy + dy
            if grid.free(layer, nx, ny, nid):
                nd = d + cost
                nb = (layer, nx, ny)
                if nd < dist.get(nb, 1 << 60):
                    dist[nb] = nd
                    prev[nb] = cur
                    heapq.heappush(heap, (nd + h(nx, ny), nd, nb))
        # 换层：打过孔到另一面。过孔比线粗，落孔点周围半径 2 格（≈0.5mm）内
        # 两层都必须是空闲或本网，否则过孔会贴到别的网络造成间距违规。
        l2 = 1 - layer
        if grid.free_via(gx, gy, nid) and grid.free(l2, gx, gy, nid):
            nd = d + VIA_COST
            nb = (l2, gx, gy)
            if nd < dist.get(nb, 1 << 60):
                dist[nb] = nd
                prev[nb] = cur
                heapq.heappush(heap, (nd + h(gx, gy), nd, nb))

    if found is None:
        return None
    path = [found]
    while path[-1] != start:
        path.append(prev[path[-1]])
    path.reverse()
    return path


def _add_track(board, netobj, pts: list[tuple[float, float]], layer: int) -> None:
    """把连续共线的点合并成一条 PCB_TRACK，减少线段数量。"""
    if len(pts) < 2:
        return
    # 按方向分段：方向变化就断开
    seg_start = pts[0]
    prev = pts[0]
    direction = None
    for p in pts[1:]:
        dx = round(p[0] - prev[0], 3)
        dy = round(p[1] - prev[1], 3)
        d = (dx, dy)
        if direction is not None and d != direction:
            if seg_start != prev:
                t = pcbnew.PCB_TRACK(board)
                t.SetStart(pcbnew.VECTOR2I(mm(seg_start[0]), mm(seg_start[1])))
                t.SetEnd(pcbnew.VECTOR2I(mm(prev[0]), mm(prev[1])))
                t.SetWidth(mm(TRACE))
                t.SetLayer(pcbnew.F_Cu if layer == 0 else pcbnew.B_Cu)
                t.SetNet(netobj)
                board.Add(t)
            seg_start = prev
        direction = d
        prev = p
    if seg_start != prev:
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(pcbnew.VECTOR2I(mm(seg_start[0]), mm(seg_start[1])))
        t.SetEnd(pcbnew.VECTOR2I(mm(prev[0]), mm(prev[1])))
        t.SetWidth(mm(TRACE))
        t.SetLayer(pcbnew.F_Cu if layer == 0 else pcbnew.B_Cu)
        t.SetNet(netobj)
        board.Add(t)


def _draw_path(board, netobj, grid: _Grid, path: list, nid: int) -> int:
    """把 A* 网格路径转成铜线和过孔，返回过孔数。"""
    layer_pts: list[tuple[float, float]] = []
    vias = 0
    cur_layer = path[0][0]
    for idx, (layer, gx, gy) in enumerate(path):
        grid.occupy(layer, gx, gy, nid)
        pt = (round(gx * GRID, 3), round(gy * GRID, 3))
        if layer != cur_layer:
            # 换层点：在切换处放过孔，前后两段各自收尾
            _add_track(board, netobj, layer_pts, cur_layer)
            v = pcbnew.PCB_VIA(board)
            v.SetPosition(pcbnew.VECTOR2I(mm(pt[0]), mm(pt[1])))
            v.SetWidth(mm(VIA_D))
            v.SetDrill(mm(VIA_DRILL))
            v.SetViaType(pcbnew.VIATYPE_THROUGH)
            v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
            v.SetNet(netobj)
            board.Add(v)
            # 过孔半径 0.3mm≈2.4 格，两层各自多占 5 格半径，防止后续网络贴太近
            grid.occupy_via(gx, gy, nid, radius=3)
            vias += 1
            layer_pts = [pt]
            cur_layer = layer
        else:
            layer_pts.append(pt)
    _add_track(board, netobj, layer_pts, cur_layer)
    return vias


def _pad_centers(board, netname: str) -> list[tuple[float, float, bool]]:
    """取某网络所有焊盘中心 (x_mm, y_mm, is_smd)；同坐标去重。"""
    out = []
    seen = set()
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname() != netname:
                continue
            pos = p.GetPosition()
            key = (pos.x, pos.y)
            if key in seen:
                continue
            seen.add(key)
            out.append((tomm(pos.x), tomm(pos.y), p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD))
    return out


def _all_pads(board, margin: float = MARGIN) -> list[tuple[str, float, float, float, float, bool]]:
    """列出全部焊盘 (net, x, y, hx, hy, is_smd)。hx/hy 为矩形外扩半径，
    各自加 MARGIN——长条引脚只在真正长的方向多占位。"""
    out = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            pos, sz = p.GetPosition(), p.GetSize()
            hx = tomm(sz.x) / 2 + margin
            hy = tomm(sz.y) / 2 + margin
            out.append((p.GetNetname(), tomm(pos.x), tomm(pos.y), hx, hy,
                        p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD))
    return out


def route_board(board, netlist: dict) -> dict:
    """主入口：给分好网的板子布铜线。返回统计信息。"""
    edge_bbox = board.GetBoardEdgesBoundingBox()
    w = tomm(edge_bbox.GetWidth()) or 110.0
    h = tomm(edge_bbox.GetHeight()) or 75.0
    grid = _Grid(w, h)

    # 收集所有网络的编号；GND 单独用铺铜，不走 A*
    nets = [n["name"] for n in netlist["nets"]]
    net_objs = {n.GetNetname(): n for n in board.GetNetInfo().NetsByNetcode().values()
                if n.GetNetname()}
    nid_of = {name: i + 1 for i, name in enumerate(nets)}

    # 先把全部焊盘标进占用图，作为其它网络布线时的障碍。
    # 关键：无网络（NC）焊盘必须标成 NC_MARK（实体铜，不可贴）——否则走线会
    # 直接穿过 U1 的空脚，造成 RESET/AVCC 与 "<无网络>" 短路（曾真实发生 4 处）。
    # 第一轮：真实网络（带 MARGIN 外扩）
    for name, cx, cy, hx, hy, smd in _all_pads(board):
        if not name:
            continue
        grid.mark_pad_rect(cx, cy, hx, hy, nid_of.get(name, NC_MARK), smd)
    # 第二轮：无网络焊盘按"真实尺寸"强制占位（force）。
    # 必须在真实网络之后——U1 的 NC 引脚 Pad33 原本会被邻网外扩矩形吞掉，
    # 变成可通行，RXD0 的线就贴着它走，实测只剩 0.025mm 间距。
    for name, cx, cy, hx, hy, smd in _all_pads(board):
        if name:
            continue
        grid.mark_pad_rect(cx, cy, hx, hy, NC_MARK, smd, force=True)

    routed, failed, vias_total = 0, [], 0
    # 网络按“引脚少的先布”，短线优先，避免被长线围死
    order = sorted([n for n in nets if n != "GND"], key=lambda n: len(_pad_centers(board, n)))
    for name in order:
        pads = _pad_centers(board, name)
        if len(pads) < 2:
            continue
        nid = nid_of[name]
        netobj = net_objs.get(name)
        if netobj is None:
            failed.append((name, "无网络对象"))
            continue
        # 最小生成树式连接：每次把离"已连通集合"最近的未连焊盘接进来。
        # 起点层固定顶层（SMD 焊盘在顶层；PTH 焊盘两层都算，顶层起步最稳）；
        # 终点层 = 目标焊盘所在层，SMD 必须回顶层，否则线停在底层成悬空头。
        connected = {0}
        remaining = set(range(1, len(pads)))
        made = 0
        while remaining:
            best = None  # (欧氏距离, i已连, j未连)
            for i in connected:
                for j in remaining:
                    d = math.hypot(pads[i][0] - pads[j][0], pads[i][1] - pads[j][1])
                    if best is None or d < best[0]:
                        best = (d, i, j)
            if best is None:
                break
            _, i, j = best
            si, sj = pads[i], pads[j]
            start = (0, gi(si[0]), gi(si[1]))
            goal = (gi(sj[0]), gi(sj[1]))
            goal_layer = 0 if sj[2] else None  # SMD 必须回顶层；PTH 任意
            path = _astar(grid, nid, start, goal, goal_layer)
            if path:
                vias_total += _draw_path(board, netobj, grid, path, nid)
                connected.add(j)
                made += 1
            # 无论成败都从待连集合移除：失败留飞线，避免死循环
            remaining.discard(j)
        if made == len(pads) - 1:
            routed += 1
        else:
            failed.append((name, f"{made}/{len(pads)-1}段"))

    # GND 用双面铺铜：自动连通所有 GND 焊盘，无需逐脚走线
    gnd_obj = net_objs.get("GND")
    if gnd_obj is not None:
        for layer in (pcbnew.B_Cu, pcbnew.F_Cu):
            z = pcbnew.ZONE(board)
            z.SetLayer(layer)
            z.SetNet(gnd_obj)
            z.SetLocalClearance(mm(CLEAR))
            z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
            z.SetThermalReliefGap(mm(0.30))
            z.SetThermalReliefSpokeWidth(mm(0.30))
            z.SetAssignedPriority(1 if layer == pcbnew.B_Cu else 2)
            poly = z.Outline()
            poly.NewOutline()
            x0, y0, x1, y1 = 5.5, 5.5, w - 5.5, h - 5.5
            for px, py in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]:
                poly.Append(mm(px), mm(py))
            board.Add(z)
        try:
            filler = pcbnew.ZONE_FILLER(board)
            filler.Fill(board.Zones())
        except Exception:
            # 填充失败不影响保存，KiCad 打开时会自动重填
            pass

    return {
        "routed_nets": routed,
        "total_signal_nets": len(order),
        "failed": failed,
        "vias": vias_total,
        "gnd_pour": gnd_obj is not None,
    }


def main(argv=None):
    import argparse
    from pathlib import Path
    ap = argparse.ArgumentParser(description="给已分网的 .kicad_pcb 自动布线")
    ap.add_argument("--board", required=True)
    ap.add_argument("--netlist", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    board = pcbnew.LoadBoard(args.board)
    netlist = json.loads(Path(args.netlist).read_text(encoding="utf-8"))
    stats = route_board(board, netlist)
    pcbnew.SaveBoard(args.out, board)
    print("布线完成:", stats)


if __name__ == "__main__":
    import json
    raise SystemExit(main())
