"""规则版「假模型」：没有 API Key 时也能跑通全链路。

存在的意义有三个：
1. 演示兜底——答辩现场断网也能跑完五步。
2. 对照基准——真实模型的输出要跟这里的"标准答案"比，才能算准准确率。
3. 回归测试——改导出代码时，输入输出不变，便于定位是谁坏了。

注意：引脚号按教学常用封装整理，工程上必须对着数据手册复核。
"""

from __future__ import annotations

import copy
import re

# ---------------------------------------------------------------- 封装库

F = {
    "R0603": "Resistor_SMD:R_0603_1608Metric",
    "C0603": "Capacitor_SMD:C_0603_1608Metric",
    "C0805": "Capacitor_SMD:C_0805_2012Metric",
    "LED0603": "LED_SMD:LED_0603_1608Metric",
    "TQFP32": "Package_QFP:TQFP-32_7x7mm_P0.8mm",
    "HC49": "Crystal:Crystal_HC49-U_Vertical",
    "SOT223": "Package_TO_SOT_SMD:SOT-223-3_TabPin2",
    "HDR2": "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
    "HDR4": "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
    "HDR6": "Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical",
    "ESP32": "RF_Module:ESP32-WROOM-32",
    # 曾写成 "Sensor:DHT11"（KiCad 库里没有这个封装，ERC 报 footprint_link_issues）
    "DHT11": "Sensor:Aosong_DHT11_5.5x12.0_P2.54mm",
    # 工程实际升级新增：封装必须真实存在于 KiCad 官方库——ERC 会查封装链接，
    # 编造一个"看起来合理"的名字照样红（DHT11 那次就是这么踩的）
    "FUSE": "Fuse:Fuse_1812_4532Metric",            # 自恢复保险丝（PPTC，1812）
    "BTN": "Button_Switch_SMD:SW_SPST_B3U-1000P",   # 轻触开关（欧姆龙 B3U）
    "DIO": "Diode_SMD:D_SMB",                       # TVS 保护二极管（SMB）
}


def _i(ref, value, footprint, desc, mpn=""):
    """一个 BOM 条目。mpn = 厂商料号（工业 BOM 的标配字段：采购按料号下单，
    没有 MPN 的 BOM 在实际生产里是没法执行的）。"""
    return {"ref": ref, "value": value, "footprint": footprint,
            "description": desc, "qty": 1, "mpn": mpn}


def _p(ref, pin):
    return {"ref": ref, "pin": pin}


def _net(name, pins):
    return {"name": name, "pins": pins}


# ---------------------------------------------------------------- BOM

# 每个物理器件一个唯一位号。qty 恒为 1 —— 原理图里没有"数量"这个概念，
# 只有"多少个不同位号"。把 2 个 22pF 写成 qty=2 是新手最常犯的错。
#
# 工程实际升级（相对最初的教学最小版）：
#   输入端自恢复保险丝、复位按键、ICSP 下载口、电源灯/状态灯分离、
#   每颗料带厂商料号（MPN）。MPN 全部按可采购到的真实型号编写。
_BOM_ARDUINO = {
    "board": {"type": "Arduino 最小系统板", "mcu": "ATmega328P-AU", "supply": "+5V"},
    "items": [
        _i("U1", "ATmega328P-AU", F["TQFP32"], "8 位 AVR 单片机", "ATMEGA328P-AU"),
        _i("Y1", "16MHz", F["HC49"], "无源晶振", "ABLS-16.000MHZ-B4Y-T"),
        _i("C1", "22pF", F["C0603"], "Y1 负载电容（XTAL1 侧）", "GRM1885C1H220JA01D"),
        _i("C2", "22pF", F["C0603"], "Y1 负载电容（XTAL2 侧）", "GRM1885C1H220JA01D"),
        _i("C3", "100nF", F["C0603"], "U1 VCC 去耦", "CL10B104KB8NNNC"),
        _i("C4", "100nF", F["C0603"], "U1 AVCC 去耦", "CL10B104KB8NNNC"),
        _i("C5", "10uF", F["C0805"], "电源入口滤波", "GRM21BR61E106KA73L"),
        _i("F1", "500mA", F["FUSE"], "自恢复保险丝：输入过流保护", "MF-MSMF050-2"),
        _i("R1", "10kΩ", F["R0603"], "RESET 上拉", "RC0603FR-0710KL"),
        _i("R2", "1kΩ", F["R0603"], "状态灯限流（D13/SCK）", "RC0603FR-071KL"),
        _i("R3", "1kΩ", F["R0603"], "电源灯限流", "RC0603FR-071KL"),
        _i("D1", "LED-Green", F["LED0603"], "电源指示", "19-217/GHC-YR1M2VY/4T"),
        _i("D2", "LED-Green", F["LED0603"], "状态指示（SCK，程序心跳灯）", "19-217/GHC-YR1M2VY/4T"),
        _i("SW1", "RESET-BTN", F["BTN"], "手动复位按键", "B3U-1000P"),
        _i("J1", "Conn_01x02", F["HDR2"], "5V 电源输入", "61300211121"),
        _i("J2", "Conn_01x06", F["HDR6"], "ICSP 下载口（MISO/VCC/SCK/MOSI/RESET/GND）", "61300611121"),
    ],
}

_BOM_ESP32 = {
    "board": {"type": "ESP32 温湿度采集板", "mcu": "ESP32-WROOM-32", "supply": "+3V3"},
    "items": [
        _i("U1", "ESP32-WROOM-32", F["ESP32"], "WiFi 主控模组（板载天线）", "ESP32-WROOM-32"),
        _i("U2", "AMS1117-3.3", F["SOT223"], "5V 转 3.3V LDO", "AMS1117-3.3"),
        _i("U3", "DHT11", F["DHT11"], "温湿度传感器", "DHT11"),
        _i("C1", "10uF", F["C0805"], "U2 输入滤波", "CL21A106KAYNNNE"),
        _i("C2", "100nF", F["C0603"], "U2 输出去耦", "CL10B104KB8NNNC"),
        _i("C3", "100nF", F["C0603"], "U1 3V3 就近去耦", "CL10B104KB8NNNC"),
        _i("C4", "10uF", F["C0805"], "U1 3V3 储能", "CL21A106KAYNNNE"),
        _i("C5", "1uF", F["C0603"], "EN 复位延时电容（可靠上电复位）", "CL10A105KB8NNNC"),
        _i("R1", "10kΩ", F["R0603"], "U1 EN 上拉", "RC0603FR-0710KL"),
        _i("R2", "10kΩ", F["R0603"], "U3 DATA 上拉", "RC0603FR-0710KL"),
        _i("R3", "1kΩ", F["R0603"], "D1 限流", "RC0603FR-071KL"),
        _i("R4", "10kΩ", F["R0603"], "IO0 上拉（正常运行模式）", "RC0603FR-0710KL"),
        _i("D1", "LED-Green", F["LED0603"], "电源指示", "19-217/GHC-YR1M2VY/4T"),
        _i("SW1", "RST-BTN", F["BTN"], "手动复位按键（EN-GND）", "B3U-1000P"),
        _i("SW2", "BOOT-BTN", F["BTN"], "固件下载按键（IO0-GND）", "B3U-1000P"),
        _i("J1", "Conn_01x02", F["HDR2"], "5V 电源输入", "61300211121"),
        _i("J2", "Conn_01x04", F["HDR4"], "串口下载口（3V3/TXD0/RXD0/GND）", "61300411121"),
    ],
}

_BOM_POWER = {
    "board": {"type": "5V 转 3.3V 稳压电源板", "mcu": "N/A（纯模拟）", "supply": "+5V"},
    "items": [
        _i("U1", "AMS1117-3.3", F["SOT223"], "3.3V LDO", "AMS1117-3.3"),
        _i("F1", "500mA", F["FUSE"], "自恢复保险丝：输入过流保护", "MF-MSMF050-2"),
        _i("D2", "TVS-SMBJ5.0A", F["DIO"], "输入浪涌保护（TVS，钳位过压）", "SMBJ5.0A"),
        _i("C1", "10uF", F["C0805"], "输入滤波", "CL21A106KAYNNNE"),
        _i("C2", "100nF", F["C0603"], "输入高频去耦", "CL10B104KB8NNNC"),
        _i("C3", "22uF", F["C0805"], "输出储能", "CL21A226MQQNNNE"),
        _i("C4", "100nF", F["C0603"], "输出去耦", "CL10B104KB8NNNC"),
        _i("R1", "1kΩ", F["R0603"], "D1 限流", "RC0603FR-071KL"),
        _i("D1", "LED-Green", F["LED0603"], "电源指示", "19-217/GHC-YR1M2VY/4T"),
        _i("J1", "Conn_01x02", F["HDR2"], "5V 输入", "61300211121"),
        _i("J2", "Conn_01x02", F["HDR2"], "3.3V 输出", "61300211121"),
    ],
}


def mock_bom(requirement: str) -> dict:
    return copy.deepcopy(_BOARDS[match_board(requirement)[0]])


# ---------------------------------------------------------------- 模糊需求推断
# 验收标准（老师原话）：输入"我要做一个用于机器人某某功能控制的板子"这类
# **没指名型号**的模糊指令，也要能出板。做法不是硬关键词三选一，而是给每块板
# 一组"用途关键词"加权打分——口语化描述里出现的场景词就能把板型顶出来；
# 一个词都对不上时兜底到通用单片机最小系统，并在分析卡里写明推断依据。
# 权重的意义：越具体的词权重越高（"稳压"3 > "供电"2），避免"加个电源灯"
# 这种顺带一提把板型带偏——那正是失败案例⑤的教训，这里用权重继续守着。


# ---------------------------------------------------------------- 能力边界

# 报告 1.3「功能边界」和答辩问题"换块复杂的板子还行吗"的答案，就落在这张表上。
# 一个会拒绝的 Agent，比一个什么都答应的 Agent 可信。
UNSUPPORTED = {
    "pcie": "PCIe 属于高速串行总线，需要阻抗控制与多层叠层，超出本 Agent 的建模能力",
    "ddr": "DDR 存储器接口涉及时序等长与阻抗匹配，本 Agent 只做基础连接",
    "hdmi": "HDMI 是高速差分信号，本 Agent 不处理差分对与长度匹配",
    "usb3": "USB 3.x 属超高速差分，超出能力范围",
    "射频": "射频电路依赖版图寄生参数，无法用网表级表示",
    "天线": "天线设计需要电磁仿真，不适用本流程",
    "多层板": "本 Agent 只输出原理图与网表，不做叠层设计",
    "阻抗": "阻抗控制属于 PCB 布局阶段，超出本 Agent 范围",
}


def out_of_scope(requirement: str) -> str | None:
    """返回拒绝理由；能处理则返回 None。

    注意：这是"能力边界"，不是"错误提示"。拒绝时要给出原因和替代方案，
    这才是工程交付该有的样子。

    验收反馈后收敛了拒绝条件：**模糊不等于拒绝**。"机器人控制板""做个
    温度小板"这类没指名型号的需求由 match_board 推断板型、兜底最小系统；
    真正要拒的只剩两条硬边界——空需求，和超出网表级建模能力的高速/射频。
    """
    r = requirement.lower()
    for key, reason in UNSUPPORTED.items():
        if key in r:
            return reason
    if not requirement.strip():
        return "需求为空，无法确定任何设计输入；至少写一句用途"
    return None


# ---------------------------------------------------------------- 网表

# ATmega328P-AU / TQFP-32：VCC=4,6  GND=3,5,21  AVCC=18  AREF=20
# RESET=29  XTAL1=7  XTAL2=8  PB3/4/5=15/16/17(MOSI/MISO/SCK)
# 工程实际：VIN→F1→+5V 两段电源；SW1 手动复位；J2 ICSP；电源灯/状态灯分离
_NET_ARDUINO = {
    "nets": [
        _net("VIN", [_p("J1", "1"), _p("F1", "1")]),
        # C5=10uF 做输入储能，C3=100nF 做 VCC 高频去耦（曾漏接，被自检"引脚悬空"抓到）
        _net("+5V", [
            _p("F1", "2"), _p("U1", "4"), _p("U1", "6"),
            _p("R1", "1"), _p("R3", "1"), _p("C3", "1"), _p("C5", "1"),
            _p("J2", "2"),
        ]),
        _net("GND", [
            _p("J1", "2"), _p("U1", "3"), _p("U1", "5"), _p("U1", "21"),
            _p("C1", "2"), _p("C2", "2"), _p("C3", "2"), _p("C4", "2"),
            _p("C5", "2"), _p("D1", "2"), _p("D2", "2"), _p("SW1", "2"),
            _p("J2", "6"),
        ]),
        _net("AVCC", [_p("U1", "18"), _p("C4", "1")]),
        _net("RESET", [_p("U1", "29"), _p("R1", "2"), _p("SW1", "1"), _p("J2", "5")]),
        _net("XTAL1", [_p("U1", "7"), _p("Y1", "1"), _p("C1", "1")]),
        _net("XTAL2", [_p("U1", "8"), _p("Y1", "2"), _p("C2", "1")]),
        # PB5=SCK：状态灯挂时钟线是 Arduino 的原厂做法（D13 心跳灯），同时引到 ICSP
        _net("SCK", [_p("U1", "17"), _p("R2", "1"), _p("J2", "3")]),
        _net("MOSI", [_p("U1", "15"), _p("J2", "4")]),
        _net("MISO", [_p("U1", "16"), _p("J2", "1")]),
        _net("LED_A", [_p("R3", "2"), _p("D1", "1")]),
        _net("LED_B", [_p("R2", "2"), _p("D2", "1")]),
    ]
}

# ESP32-WROOM-32 引脚号对照官方数据手册 v3.6 复核：
# GND=1,15,38(39=接地焊盘)  3V3=2  EN=3  IO0=25  IO4=26  RXD0=34  TXD0=35
# （旧表整体错位一格，把 IO4 写在 25 脚——数据手册复核抓出来的真 bug）
# DHT11：1=VDD 2=DATA 3=NC 4=GND
# 工程实际：EN 加复位延时电容 + 手动复位键；IO0 加上拉与 BOOT 键（固件下载
# 的启动模式选择）；J2 串口下载口——这三个是 ESP32 模组外围的事实标准
_NET_ESP32 = {
    "nets": [
        _net("+5V", [_p("J1", "1"), _p("U2", "3"), _p("C1", "1")]),
        _net("GND", [
            _p("J1", "2"), _p("U2", "1"), _p("U1", "1"), _p("U1", "15"), _p("U1", "38"),
            _p("U3", "4"), _p("C1", "2"), _p("C2", "2"), _p("C3", "2"),
            _p("C4", "2"), _p("C5", "2"), _p("D1", "2"), _p("SW1", "2"),
            _p("SW2", "2"), _p("J2", "4"),
        ]),
        _net("+3V3", [
            _p("U2", "2"), _p("U1", "2"), _p("C2", "1"), _p("C3", "1"),
            _p("C4", "1"), _p("R1", "1"), _p("R2", "1"), _p("R3", "1"),
            _p("R4", "1"), _p("J2", "1"),
        ]),
        _net("EN", [_p("U1", "3"), _p("R1", "2"), _p("C5", "1"), _p("SW1", "1")]),
        _net("IO0", [_p("U1", "25"), _p("R4", "2"), _p("SW2", "1")]),
        _net("DHT_DATA", [_p("U3", "2"), _p("U1", "26"), _p("R2", "2")]),
        _net("LED_A", [_p("R3", "2"), _p("D1", "1")]),
        _net("TXD0", [_p("U1", "35"), _p("J2", "2")]),
        _net("RXD0", [_p("U1", "34"), _p("J2", "3")]),
    ]
}

# AMS1117-3.3 / SOT-223：1=GND 2=VOUT 3=VIN
# 工程实际：VIN→F1→+5V 两段电源，TVS 在保险丝之后钳位浪涌
_NET_POWER = {
    "nets": [
        _net("VIN", [_p("J1", "1"), _p("F1", "1")]),
        _net("+5V", [
            _p("F1", "2"), _p("U1", "3"), _p("C1", "1"), _p("C2", "1"), _p("D2", "1"),
        ]),
        _net("GND", [
            _p("J1", "2"), _p("U1", "1"), _p("J2", "2"), _p("C1", "2"),
            _p("C2", "2"), _p("C3", "2"), _p("C4", "2"), _p("D1", "2"), _p("D2", "2"),
        ]),
        _net("+3V3", [_p("U1", "2"), _p("C3", "1"), _p("C4", "1"), _p("R1", "1"), _p("J2", "1")]),
        _net("LED_A", [_p("R1", "2"), _p("D1", "1")]),
    ]
}


def mock_netlist(bom: dict, requirement: str = "") -> dict:
    board = bom.get("board", {})
    tag = f"{board.get('type', '')} {board.get('mcu', '')}"
    if "ESP32" in tag:
        return copy.deepcopy(_NET_ESP32)
    if "稳压" in tag or "电源" in tag or "AMS1117" in tag:
        return copy.deepcopy(_NET_POWER)
    return copy.deepcopy(_NET_ARDUINO)


def mock_revise(bom: dict, instruction: str) -> dict:
    """增量修正：只改被点名的器件，其余原样返回。

    真实模型这里最容易"顺手改别的"，所以代码层面对 diff 也要做限制：
    返回后由 pipeline 比对，发现未授权改动就回退。
    """
    new = copy.deepcopy(bom)
    # "换成/改为/改成"与英文 "to"（如 "C1 to 100nF"）都认：.bat 脚本内容必须 ASCII，
    # 双击入口只能传英文修正指令，解析不能只认中文动词。
    m = re.search(r"([RCYULDJQ]\d+)[^0-9]{0,6}(?:换成|改为|改成|to|->)\s*([0-9.]+\s*[a-zA-ZμΩ]+)", instruction)
    if not m:
        return new
    ref, value = m.group(1), m.group(2)
    for item in new["items"]:
        if item["ref"] == ref:
            item["value"] = value.replace("μ", "u").strip()
            item["description"] = f"{item['description']}（按用户要求调整）"
    return new


# ---------------------------------------------------------------- 详细需求单
# GUI「详细模式」与 --spec 的解析层：把自由文本里的器件级要求变成结构化覆写。
# 为什么放在 design.py：mock 与 live 两种模式都要消费同一份覆写结果，
# 分析逻辑与"造 BOM"在同一层，测试才不用区分模式。


_BOARDS = {"arduino": _BOM_ARDUINO, "esp32": _BOM_ESP32, "power": _BOM_POWER}

# 板型兜底：模糊需求一个关键词都对不上时，用通用最小系统——教学场景里
# "不知道做什么板"的答案永远是先把单片机跑起来。
_FALLBACK_KEY = "arduino"

# 用途关键词 → 权重表。选板时逐板累加命中权重，最高者胜出。
# 每个场景词都对应这块板真实具备的能力（ESP32=联网采集、Arduino=通用控制、
# 电源板=电压转换），这是"模糊指令也能选对板"的依据，不是拍脑袋的词表。
_INTENT_TABLE: dict[str, dict[str, int]] = {
    "power": {
        "稳压": 3, "电源板": 3, "电源模块": 3, "ldo": 3, "降压": 3, "升压": 2,
        "电压转换": 3, "转 3.3": 3, "转3.3": 3, "供电板": 2,
    },
    "esp32": {
        "esp32": 4, "esp8266": 3, "wifi": 4, "wi-fi": 4, "物联网": 4, "iot": 4,
        "联网": 3, "无线": 3, "蓝牙": 3, "温湿度": 4, "温度": 3, "湿度": 3,
        "采集": 3, "传感": 3, "监测": 3, "云端": 2, "上云": 2, "上传": 2,
        "机器人": 3, "小车": 3, "遥控": 2, "远程": 2,
    },
    "arduino": {
        "arduino": 4, "atmega": 4, "最小系统": 4, "avr": 3, "单片机": 3,
        "流水灯": 3, "电机": 3, "舵机": 3, "学习板": 2, "入门": 2, "点灯": 2,
        "继电器": 2, "控制板": 2, "控制": 1,
    },
}

# 分析卡里解释"为什么选这块板"，把推断过程亮给用户/答辩老师看
BOARD_REASON = {
    "arduino": "通用单片机控制场景（ATmega328P 最小系统）",
    "esp32": "联网 / 传感采集类场景（ESP32 自带 WiFi）",
    "power": "电压转换类场景（LDO 稳压）",
}


def match_board(requirement: str) -> tuple[str, list[str]]:
    """按用途关键词给三块板打分，返回 (板型 key, 命中的关键词列表)。

    打分平手时偏向 arduino（最通用的教学板）；全零命中走兜底。
    返回命中的词是为了让 analyze 能说清"我是怎么推断的"——
    模糊输入下"给出依据"比"给出结果"更能体现 Agent 的理解能力。
    """
    r = requirement.lower()
    scores: dict[str, tuple[int, list[str]]] = {}
    for key, table in _INTENT_TABLE.items():
        hits = [w for w in table if w in r]
        scores[key] = (sum(table[w] for w in hits), hits)
    best = max(scores, key=lambda k: scores[k][0])
    if scores[best][0] == 0:
        return _FALLBACK_KEY, []
    return best, scores[best][1]


def default_bom(board_key: str) -> dict | None:
    """按板型 key 返回默认 BOM 深拷贝，供 GUI 预填器件参数表。"""
    b = _BOARDS.get(board_key)
    return copy.deepcopy(b) if b else None


BOARD_SENTENCE = {
    "arduino": "帮我设计一块 Arduino 最小系统板",
    "esp32": "帮我设计一块 ESP32 温湿度采集板",
    "power": "设计一个 5V 转 3.3V 稳压电源板",
}

# 网络名的"人话"解释：原理图图例与需求分析里直接引用，不再各自翻译一遍
NET_DESC = {
    "+5V": "5V 电源轨", "+3V3": "3.3V 电源轨", "GND": "公共地",
    "VIN": "电源输入（保险丝前段）",
    "XTAL1": "晶振输入", "XTAL2": "晶振输出", "RESET": "复位（R1 上拉 + SW1 手动复位）",
    "AVCC": "模拟电源", "EN": "ESP32 使能（R1 上拉 + C5 复位延时 + SW1 手动复位）",
    "IO0": "启动模式选择（R4 上拉=正常运行，SW2 按下进固件下载）",
    "DHT_DATA": "温湿度单总线数据", "LED_A": "电源指示灯阳极",
    "LED_B": "状态指示灯阳极（SCK 心跳灯）",
    "SCK": "SPI 时钟（PB5/D13），接状态灯并引出 ICSP",
    "MOSI": "SPI 主出从入（ICSP 下载）", "MISO": "SPI 主入从出（ICSP 下载）",
    "TXD0": "串口发送（固件下载口）", "RXD0": "串口接收（固件下载口）",
}


def parse_overrides(text: str) -> dict[str, str]:
    """从自由文本里抠出器件级要求。

    只认"位号开头"的写法（R2 用 2.2kΩ / C1 换成 100nF / 晶振改 8MHz）：
    泛泛的"电阻用10k"不知道改哪一颗，宁可忽略也不猜——猜错了比不做更糟，
    这是失败案例 ⑤「关键词误判」的同一教训。
    """
    out: dict[str, str] = {}
    # R2 用/换/改/选 2.2kΩ（值允许 k/M/μ/n/p/F/Ω 等单位）
    for m in re.finditer(
        r"([RCYULDJQ]\d+)\s*[:：]?\s*(?:用|选|换成|改为|改成|换为)\s*([0-9.]+\s*[a-zA-ZμΩ]+)",
        text,
    ):
        out[m.group(1)] = m.group(2).replace("μ", "u").strip()
    # 晶振改 8MHz / 8MHz 晶振
    m = re.search(r"晶振[^0-9]{0,6}([0-9.]+)\s*([MH])Hz|([0-9.]+)\s*([MH])Hz\s*晶振", text)
    if m:
        freq = m.group(1) or m.group(3)
        unit = (m.group(2) or m.group(4))
        out["Y1"] = f"{freq}{unit}Hz"
    # LED 用红色 / 电源灯改蓝色
    m = re.search(r"(?:LED|指示灯|电源灯)[^红绿蓝黄]{0,6}(红|绿|蓝|黄)(?:色|灯)", text)
    if m:
        color = {"红": "Red", "绿": "Green", "蓝": "Blue", "黄": "Yellow"}[m.group(1)]
        out.setdefault("D1", f"LED-{color}")
    return out


def apply_overrides(bom: dict, values: dict[str, str]) -> tuple[list[dict], list[str]]:
    """把 {位号: 新值} 应用到 BOM。返回 (已应用列表, 未知位号警告)。

    按用户改过值的器件在 description 上打标记，图例里能看出"这颗是改过的"。
    """
    applied: list[dict] = []
    unknown: list[str] = []
    known = {it["ref"]: it for it in bom["items"]}
    for ref, value in values.items():
        if ref not in known:
            unknown.append(ref)
            continue
        old = known[ref]["value"]
        if old == value:
            continue
        known[ref]["value"] = value
        known[ref]["description"] = known[ref]["description"] + "（按需求调整）"
        applied.append({"ref": ref, "old": old, "new": value})
    return applied, unknown


def analyze(requirement: str, bom: dict, applied: list[dict], unknown: list[str],
            notes: str = "") -> str:
    """"需求分析"文本块：生成之前先回答"我理解的需求是什么"。

    放在流水线第 2 步的输出里，GUI 直接把这段展示成分析卡片——
    用户能看到 AI 听懂了什么、改了什么，而不是黑盒出一张图。
    """
    board = bom["board"]
    key, hits = match_board(requirement)
    lines = [
        f"板型识别 : {board['type']}",
        f"核心器件 : {board['mcu']}（供电 {board['supply']}）",
        f"板型依据 : " + (
            "用途关键词「" + "/".join(hits) + "」→ " + BOARD_REASON[key]
            if hits
            else "需求未指名板型，按默认推荐 " + BOARD_REASON[_FALLBACK_KEY]
                 + "；想换类型请写明用途或型号（如：机器人控制 / 温湿度采集 / 稳压电源）"),
        f"规模     : {len(bom['items'])} 个元器件 / "
        f"{sum(len(n['pins']) for n in _netlist_for(bom)['nets'])} 个连接",
    ]
    if applied:
        lines.append("用户指定 : " + "，".join(
            f"{a['ref']} {a['old']} → {a['new']}" for a in applied))
    else:
        lines.append("用户指定 : 无器件级覆写，采用推荐默认值")
    if unknown:
        lines.append(f"警告     : 位号 {'/'.join(unknown)} 不在本板 BOM 中，已忽略")
    if notes:
        lines.append(f"需求备注 : {notes}")
    return "\n".join("        " + l for l in lines)


def _netlist_for(bom: dict) -> dict:
    return mock_netlist(bom)
