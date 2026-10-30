# -*- coding: utf-8 -*-
"""中文省级行政区名 -> 英文代码。

用于生成纯 ASCII 的 item_id 与图片目录名，避免中文路径问题。
数据字段 `region` 仍保留中文，便于人读。
"""

REGION_EN = {
    "云南": "YUNNAN",
    "四川": "SICHUAN",
    "山东": "SHANDONG",
    "广东": "GUANGDONG",
    "广西": "GUANGXI",
    "江苏": "JIANGSU",
    "江西": "JIANGXI",
    "河北": "HEBEI",
    "河南": "HENAN",
    "湖北": "HUBEI",
    "湖南": "HUNAN",
    "甘肃": "GANSU",
    "福建": "FUJIAN",
    "辽宁": "LIAONING",
    "黑龙江": "HEILONGJIANG",
    "吉林": "JILIN",
    "内蒙古": "NEIMENGGU",
    "山西": "SHANXI",
    "陕西": "SHAANXI",
    "安徽": "ANHUI",
    "浙江": "ZHEJIANG",
    "北京": "BEIJING",
    "上海": "SHANGHAI",
    "天津": "TIANJIN",
    "重庆": "CHONGQING",
    "贵州": "GUIZHOU",
    "海南": "HAINAN",
    "宁夏": "NINGXIA",
    "青海": "QINGHAI",
    "西藏": "XIZANG",
    "新疆": "XINJIANG",
    "台湾": "TAIWAN",
    "其他": "OTHER",
}


def region_code(name: str) -> str:
    """返回英文代码；未登记的地区直接报错，避免静默生成中文路径。"""
    try:
        return REGION_EN[name]
    except KeyError:
        raise ValueError(f"未登记的地区: {name!r}，请先在 src/regions.py 补充映射")
