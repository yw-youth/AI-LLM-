"""引脚号 → 引脚名 映射表。

为什么需要这张表：
    网表里只有 (位号, 引脚号)，没有引脚名。原理图如果没有引脚名，读图人看到
    "U1 的 3 号脚接 GND" 得去翻 datasheet 才知道那是地——这不叫原理图。
    真符号库里当然有名字，但我们不引入 KiCad 库依赖（clone 即跑），
    所以把课程用到的几款器件的引脚名写死在这张表里，覆盖不到就退回引脚号。

维护规则：
    新器件只加一行；键用 BOM 里的 value（与 design.py 的型号字符串一致）。
    引脚号用字符串，兼容 TQFP/SOT 这类数字引脚。
"""

from __future__ import annotations

# 引脚名分类用的词表，kicad_sch 排版时据此决定引脚放在符号哪一侧
POWER_PIN_NAMES = {"VCC", "VDD", "VIN", "AVCC", "VOUT", "3V3", "+5V", "+3V3", "VBUS", "5V"}
GROUND_PIN_NAMES = {"GND", "VSS", "AGND", "DGND"}

ATmega328P_AU = {
    "1": "PD3", "2": "PD4", "3": "GND", "4": "VCC",
    "5": "GND", "6": "VCC", "7": "XTAL1", "8": "XTAL2",
    "9": "PD5", "10": "PD6", "11": "PD7", "12": "PB0",
    "13": "PB1", "14": "PB2", "15": "PB3", "16": "PB4",
    "17": "PB5", "18": "AVCC", "19": "ADC6", "20": "AREF",
    "21": "GND", "22": "ADC7", "23": "PC0", "24": "PC1",
    "25": "PC2", "26": "PC3", "27": "PC4", "28": "PC5",
    "29": "RESET", "30": "PD0", "31": "PD1", "32": "PD2",
}

# ESP32-WROOM-32，对照乐鑫官方数据手册 v3.6 Table 2 逐脚复核（2026-11）。
# 复核抓到过一个真 bug：旧表整体错位一格（引脚 N 标成了 N+1 的名字，
# 例如把 1 号 GND 标成 3V3、把 IO4 标在 25 脚——实际 IO4 在 26 脚）。
# 模块是 38 脚 + 1 个接地焊盘（39），其余 1-38 引脚号以手册为准。
ESP32_WROOM_32 = {
    "1": "GND", "2": "3V3", "3": "EN", "4": "SENSOR_VP",
    "5": "SENSOR_VN", "6": "IO34", "7": "IO35", "8": "IO32",
    "9": "IO33", "10": "IO25", "11": "IO26", "12": "IO27",
    "13": "IO14", "14": "IO12", "15": "GND", "16": "IO13",
    "17": "SD2", "18": "SD3", "19": "CMD", "20": "CLK",
    "21": "SD0", "22": "SD1", "23": "IO15", "24": "IO2",
    "25": "IO0", "26": "IO4", "27": "IO16", "28": "IO17",
    "29": "IO5", "30": "IO18", "31": "IO19", "32": "NC",
    "33": "IO21", "34": "RXD0", "35": "TXD0", "36": "IO22",
    "37": "IO23", "38": "GND", "39": "GND",
}

AMS1117_33 = {"1": "GND", "2": "VOUT", "3": "VIN"}

DHT11 = {"1": "VDD", "2": "DATA", "3": "NC", "4": "GND"}

_KNOWN: dict[str, dict[str, str]] = {
    "ATmega328P-AU": ATmega328P_AU,
    "ATMEGA328P-AU": ATmega328P_AU,
    "ESP32-WROOM-32": ESP32_WROOM_32,
    "AMS1117-3.3": AMS1117_33,
    "AMS1117": AMS1117_33,
    "DHT11": DHT11,
}


def pin_names(value: str, numbers: list[str]) -> dict[str, str]:
    """返回 {引脚号: 引脚名}；表里没有的引脚退回 "~"（KiCad 里表示不显示名字）。"""
    table = _KNOWN.get((value or "").strip().upper(), {})
    out: dict[str, str] = {}
    for num in numbers:
        out[num] = table.get(num, "~")
    return out


def has_names(names: dict[str, str]) -> bool:
    return any(v not in ("", "~") for v in names.values())
