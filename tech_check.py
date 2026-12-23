# -*- coding: utf-8 -*-
"""技术质检模块：只评画面技术指标（模糊/曝光/白平衡/高光/噪点感/饱和度），不评头壳美丑、不评身份。"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np


def _imread_unicode(path: str | Path) -> np.ndarray:
    """支持中文路径的读图。"""
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"无法读取图片: {path}")
    return img


def _resize_max(img: np.ndarray, max_side: int = 1280) -> np.ndarray:
    h, w = img.shape[:2]
    m = max(h, w)
    if m <= max_side:
        return img
    s = max_side / m
    return cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)


def _sharpness(gray: np.ndarray) -> float:
    # 统一缩到 1024 内再算，方便不同分辨率横向比较
    g = gray
    h, w = g.shape[:2]
    m = max(h, w)
    if m > 1024:
        s = 1024 / m
        g = cv2.resize(g, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


def _noise_estimate(gray: np.ndarray) -> float:
    """用中值滤波残差的标准差粗估噪点强度（0-~15）。"""
    g = gray.astype(np.float32)
    med = cv2.medianBlur(gray, 5).astype(np.float32)
    diff = g - med
    return float(np.std(diff))


def _score_sharpness(v: float) -> tuple[float, str]:
    if v < 15:
        return 3.0, "非常模糊"
    if v < 40:
        return 6.5, "偏软/轻微手抖"
    if v < 90:
        return 8.0, "正常"
    if v < 450:
        return 9.0, "清晰"
    return 8.5, "很锐（注意别过度锐化）"


def analyze(path: str | Path) -> dict:
    path = Path(path)
    img = _imread_unicode(path)
    h0, w0 = img.shape[:2]
    img_s = _resize_max(img, 1280)
    h, w = img_s.shape[:2]

    gray = cv2.cvtColor(img_s, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img_s, cv2.COLOR_BGR2HSV)
    lab = cv2.cvtColor(img_s, cv2.COLOR_BGR2LAB)

    L = lab[:, :, 0].astype(np.float32) * (100.0 / 255.0)
    mean_l = float(np.mean(L))
    p1, p99 = [float(x) for x in np.percentile(L, [1, 99])]
    contrast = float(np.std(L))

    hl_ratio = float(np.mean(gray >= 250))          # 高光溢出（>250/255）
    bright_ratio = float(np.mean(gray >= 235))      # 亮部面积
    shadow_ratio = float(np.mean(gray <= 8))        # 死黑

    sharp = _sharpness(gray)
    sharp_score, sharp_label = _score_sharpness(sharp)
    noise = _noise_estimate(gray)

    sat = float(np.mean(hsv[:, :, 1].astype(np.float32)) / 255.0)
    over_sat = float(np.mean(hsv[:, :, 1] >= 245))

    # 灰世界白平衡粗估
    b, g, r = [float(x) for x in cv2.mean(img_s)[:3]]
    total = (r + g + b) / 3.0 + 1e-6
    r_ratio, g_ratio, b_ratio = r / total, g / total, b / total
    if r_ratio > 1.06 and b_ratio < 0.95:
        wb_label = "偏暖"
    elif b_ratio > 1.06 and r_ratio < 0.95:
        wb_label = "偏冷"
    elif g_ratio > 1.06:
        wb_label = "偏绿"
    elif (r_ratio + b_ratio) / 2 > 1.06 and g_ratio < 0.95:
        wb_label = "偏品红"
    else:
        wb_label = "基本中性"

    # 曝光/对比度得分（0-10）
    # 亮度：0.42-0.62 最佳；偏暗/偏亮递减
    exp_score = 10.0 - min(10.0, abs(mean_l - 52.0) * 0.32)
    if hl_ratio > 0.03:
        exp_score -= min(4.0, (hl_ratio - 0.03) * 60)
    if shadow_ratio > 0.03:
        exp_score -= min(3.0, (shadow_ratio - 0.03) * 50)
    exp_score = max(0.0, min(10.0, exp_score))

    # 对比度得分
    if contrast < 12:
        con_score, con_label = 5.0, "对比偏低/灰"
    elif contrast < 18:
        con_score, con_label = 7.0, "对比略低"
    elif contrast <= 42:
        con_score, con_label = 9.0, "对比适中"
    else:
        con_score, con_label = 7.0, "对比偏硬"

    # 白平衡得分
    wb_dev = max(abs(r_ratio - 1.0), abs(g_ratio - 1.0), abs(b_ratio - 1.0))
    wb_score = max(4.0, 10.0 - wb_dev * 40.0)

    # 噪点感得分
    noise_score = max(3.0, 10.0 - noise * 0.8)

    # 饱和度得分
    if sat < 0.12:
        sat_score, sat_label = 6.0, "偏淡"
    elif sat <= 0.42:
        sat_score, sat_label = 9.0, "适中"
    else:
        sat_score, sat_label = 6.5, "偏艳"

    tech_score = (
        sharp_score * 0.30
        + exp_score * 0.30
        + wb_score * 0.15
        + con_score * 0.10
        + noise_score * 0.075
        + sat_score * 0.075
    ) * 10.0

    flags: list[str] = []
    if sharp_score < 7:
        flags.append("有点糊：手抖或没对上焦，拿稳一点/多拍几张挑一张")
    if mean_l < 38:
        flags.append("整体偏暗：靠近窗边或开盏灯，光线亮一点再拍")
    if mean_l > 68:
        flags.append("整体偏亮：别正对强光，稍微压暗一点，注意浅色头壳/皮别过曝")
    if hl_ratio > 0.02:
        flags.append(f"亮成一片的地方约 {hl_ratio*100:.1f}%：灯别直直对着娃打，把头壳/眼睛转到不反光的角度")
    if shadow_ratio > 0.02:
        flags.append(f"太黑看不清的地方约 {shadow_ratio*100:.1f}%：暗处补一点光，或者拉上窗帘柔化光线")
    if wb_label != "基本中性":
        flags.append(f"颜色{wb_label}：后期把色温调回来，或者在相机里换一个灯光模式")
    if sat > 0.48 or over_sat > 0.05:
        flags.append("颜色太艳：后期降一点鲜艳度，别把皮和发丝修糊了")
    if noise > 6:
        flags.append("画面有点噪点/发脏：光线太暗了，先补光")

    return {
        "file": str(path),
        "width": w0,
        "height": h0,
        "aspect": round(w0 / max(1, h0), 3),
        "size_kb": round(path.stat().st_size / 1024, 1),
        "mean_luminance": round(mean_l, 2),
        "luminance_p1_p99": [round(p1, 1), round(p99, 1)],
        "contrast_std": round(contrast, 2),
        "contrast_label": con_label,
        "sharpness_laplacian_var": round(sharp, 1),
        "sharpness_label": sharp_label,
        "noise_estimate": round(noise, 2),
        "highlight_ratio": round(hl_ratio, 4),
        "bright_ratio": round(bright_ratio, 4),
        "shadow_ratio": round(shadow_ratio, 4),
        "mean_saturation": round(sat, 3),
        "oversat_ratio": round(over_sat, 4),
        "wb_label": wb_label,
        "wb_rgb_ratio": {"r": round(r_ratio, 3), "g": round(g_ratio, 3), "b": round(b_ratio, 3)},
        "scores": {
            "technical_total": round(tech_score, 1),
            "sharpness": round(sharp_score * 10, 1),
            "exposure": round(exp_score * 10, 1),
            "white_balance": round(wb_score * 10, 1),
            "contrast": round(con_score * 10, 1),
            "noise": round(noise_score * 10, 1),
            "saturation": round(sat_score * 10, 1),
        },
        "flags": flags,
    }
