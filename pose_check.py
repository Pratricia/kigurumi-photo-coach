# -*- coding: utf-8 -*-
"""姿态几何与姿态对比（MediaPipe Tasks PoseLandmarker）。
- 优先用 mediapipe 1.5+ 的 tasks API（models/pose_landmarker_lite.task；没有会自动从 Google Storage 下载）
- 返回的是几何量与相对差距，不评美丑。
"""
from __future__ import annotations

import math
import urllib.request
from pathlib import Path

import numpy as np

from tech_check import _imread_unicode

BASE = Path(__file__).resolve().parent
MODEL_PATH = BASE / "models" / "pose_landmarker_lite.task"
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"

# landmark indexes (MediaPipe Pose 33 keypoints)
_IDX = {
    "nose": 0, "l_eye": 2, "r_eye": 5, "l_ear": 7, "r_ear": 8,
    "l_shoulder": 11, "r_shoulder": 12, "l_elbow": 13, "r_elbow": 14,
    "l_wrist": 15, "r_wrist": 16, "l_hip": 23, "r_hip": 24,
    "l_knee": 25, "r_knee": 26, "l_ankle": 27, "r_ankle": 28,
}
_PARTS = {
    "头部朝向": ["nose"],
    "肩线": ["l_shoulder", "r_shoulder"],
    "手臂": ["l_elbow", "r_elbow", "l_wrist", "r_wrist"],
    "躯干": ["l_shoulder", "r_shoulder", "l_hip", "r_hip"],
    "腿": ["l_knee", "r_knee", "l_ankle", "r_ankle"],
}


def _ascii_model_path() -> Path:
    """MediaPipe 的 C++ 层打不开含中文的路径；把模型放到纯 ASCII 的临时目录再用。"""
    import shutil
    import tempfile

    tdir = Path(tempfile.gettempdir()) / "kigu_mediapipe"
    tdir.mkdir(parents=True, exist_ok=True)
    tpath = tdir / "pose_landmarker_lite.task"
    if not (tpath.exists() and tpath.stat().st_size > 10000) and MODEL_PATH.exists() and MODEL_PATH.stat().st_size > 10000:
        shutil.copyfile(MODEL_PATH, tpath)
    return tpath


def _ensure_model() -> Path:
    tpath = _ascii_model_path()
    if tpath.exists() and tpath.stat().st_size > 10000:
        return tpath
    tpath.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(MODEL_URL, str(tpath))
    return tpath


def _detect(path: str | Path, min_conf: float = 0.25) -> dict:
    """返回 {ok, points:{name:{x,y,v}}, all:[33个点], width,height, error}；坐标为像素坐标。"""
    try:
        import mediapipe as mp
    except Exception as e:
        return {"ok": False, "error": f"未安装 mediapipe：{e}"}
    try:
        model = _ensure_model()
    except Exception as e:
        return {"ok": False, "error": f"姿态模型下载失败：{e}"}

    img = _imread_unicode(path)
    h, w = img.shape[:2]
    rgb = np.ascontiguousarray(img[:, :, ::-1])
    try:
        BaseOptions = mp.tasks.BaseOptions
        PoseLandmarker = mp.tasks.vision.PoseLandmarker
        PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions
        VisionRunningMode = mp.tasks.vision.RunningMode
        options = PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model)),
            running_mode=VisionRunningMode.IMAGE,
            num_poses=1,
            min_pose_detection_confidence=min_conf,
            min_pose_presence_confidence=min_conf,
        )
        with PoseLandmarker.create_from_options(options) as lm:
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            res = lm.detect(mp_img)
    except Exception as e:
        return {"ok": False, "error": f"姿态检测失败：{e}"}

    if not getattr(res, "pose_landmarks", None):
        return {"ok": False, "error": "没有检测到人体关键点"}
    lms = res.pose_landmarks[0]
    pts = {}
    for name, idx in _IDX.items():
        p = lms[idx]
        pts[name] = {"x": float(p.x) * w, "y": float(p.y) * h, "v": float(getattr(p, "visibility", 1.0) or 1.0)}
    allp = [{"x": float(p.x) * w, "y": float(p.y) * h, "v": float(getattr(p, "visibility", 1.0) or 1.0)} for p in lms]
    return {"ok": True, "points": pts, "all": allp, "width": w, "height": h}


# OpenPose 18 关键点骨架（给 Qwen-Image-Edit-2509 等多图编辑模型当姿势参考；官方说明支持 ControlNet keypoint maps）
def _openpose18(allp: list[dict]) -> list[tuple[float, float, float]]:
    def g(i):
        p = allp[i] if i < len(allp) else {"x": 0, "y": 0, "v": 0}
        return p["x"], p["y"], p["v"]
    def mid(a, b):
        ax, ay, av = g(a); bx, by, bv = g(b)
        return (ax + bx) / 2, (ay + by) / 2, min(av, bv)
    neck = mid(11, 12)
    return [
        g(0), neck, g(12), g(14), g(16), g(11), g(13), g(15),
        g(24), g(26), g(28), g(23), g(25), g(27),
        g(5), g(2), g(8), g(7),
    ]


_OPENPOSE_LIMBS = [
    (1, 2, (255, 0, 0)), (1, 5, (255, 85, 0)), (2, 3, (255, 170, 0)), (3, 4, (255, 255, 0)),
    (5, 6, (170, 255, 0)), (6, 7, (85, 255, 0)), (1, 8, (0, 255, 0)), (8, 9, (0, 255, 85)),
    (9, 10, (0, 255, 170)), (1, 11, (0, 255, 255)), (11, 12, (0, 170, 255)), (12, 13, (0, 85, 255)),
    (1, 0, (0, 0, 255)), (0, 14, (85, 0, 255)), (14, 16, (170, 0, 255)), (0, 15, (255, 0, 255)), (15, 17, (255, 0, 170)),
]


_RTM_BODY = None


def _rtm_keypoints(depth_path: str | Path) -> list[tuple[float, float, float]] | None:
    """用 RTMPose（rtmlib，COCO-17）检测深度图上的姿势；比 MediaPipe 更能识别抱膝/抬腿等非常规姿势。"""
    global _RTM_BODY
    try:
        from rtmlib import Body
        if _RTM_BODY is None:
            # performance = RTMPose-L（更准，跪姿/抱膝等非常规姿势比 balanced 稳；模型缓存到 ~/.cache/rtmlib）
            _RTM_BODY = Body(mode="performance", backend="onnxruntime", device="cpu")
        img = _imread_unicode(depth_path)
        kps, scores = _RTM_BODY(img)
        if kps is None or len(kps) == 0:
            return None
        kp, sc = kps[0], scores[0]
        def p(i):
            return float(kp[i][0]), float(kp[i][1]), float(sc[i])
        def mid(a, b):
            ax, ay, av = p(a); bx, by, bv = p(b)
            return (ax + bx) / 2, (ay + by) / 2, min(av, bv)
        # COCO-17: 0鼻 1左眼 2右眼 3左耳 4右耳 5左肩 6右肩 7左肘 8右肘 9左腕 10右腕 11左髋 12右髋 13左膝 14右膝 15左踝 16右踝
        # → OpenPose-18: 鼻, 颈, 右肩, 右肘, 右腕, 左肩, 左肘, 左腕, 右髋, 右膝, 右踝, 左髋, 左膝, 左踝, 右眼, 左眼, 右耳, 左耳
        return [p(0), mid(5, 6), p(6), p(8), p(10), p(5), p(7), p(9), p(12), p(14), p(16), p(11), p(13), p(15), p(2), p(1), p(4), p(3)]
    except Exception:  # noqa: BLE001
        return None


def render_openpose_from_depth(depth_path: str | Path) -> bytes | None:
    """对深度图做姿态检测，画成 OpenPose 彩色骨架图（黑底）；检测不到返回 None。
    优先 RTMPose（rtmlib），不可用或没检出时退回 MediaPipe（低阈值 0.1）。"""
    import io
    from PIL import Image, ImageDraw

    kp = _rtm_keypoints(depth_path)
    if kp is None:
        d = _detect(depth_path, min_conf=0.1)
        if not d.get("ok") or not d.get("all"):
            return None
        kp = _openpose18(d["all"])
        w, h = d["width"], d["height"]
    else:
        im = _imread_unicode(depth_path)
        h, w = im.shape[:2]
    # 校验骨架和深度图前景轮廓是否对得上（双人/非常规姿势可能被单人检测器误检成乱骨架 → 丢弃，退回线稿语义参考）
    try:
        g = im.astype(np.float32).mean(axis=2) if getattr(im, "ndim", 2) == 3 else im.astype(np.float32)
        # 深度图里人物比背景亮：用中位数当阈值判断关键点是否落在人体轮廓附近
        thr = float(np.median(g))
        mask = g > thr
        rad = max(6, int(w * 0.03))
        ok = tot = 0
        for (x, y, v) in kp:
            if v <= 0.25:
                continue
            tot += 1
            xi, yi = int(x), int(y)
            if 0 <= xi < w and 0 <= yi < h:
                y0, y1 = max(0, yi - rad), min(h, yi + rad + 1)
                x0, x1 = max(0, xi - rad), min(w, xi + rad + 1)
                if mask[y0:y1, x0:x1].any():
                    ok += 1
        if tot >= 6 and ok / tot < 0.72:
            return None
    except Exception:  # noqa: BLE001
        pass
    img = Image.new("RGB", (w, h), (0, 0, 0))
    dr = ImageDraw.Draw(img)
    lw = max(4, int(w * 0.012))
    r = max(5, int(w * 0.014))
    for a, b, col in _OPENPOSE_LIMBS:
        xa, ya, va = kp[a]; xb, yb, vb = kp[b]
        if va > 0.15 and vb > 0.15:
            dr.line([(xa, ya), (xb, yb)], fill=col, width=lw)
            for (x, y) in ((xa, ya), (xb, yb)):
                dr.ellipse([x - r, y - r, x + r, y + r], fill=col, outline=(255, 255, 255), width=max(1, lw // 4))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _angles(pts: dict) -> dict:
    out = {}
    def mid(a, b):
        return np.array([(pts[a]["x"] + pts[b]["x"]) / 2, (pts[a]["y"] + pts[b]["y"]) / 2])

    def ang(p, q):
        return abs(math.degrees(math.atan2(q[1] - p[1], q[0] - p[0])))

    if all(pts[k]["v"] > 0.2 for k in ("l_shoulder", "r_shoulder")):
        out["shoulder_tilt_deg"] = round(ang(np.array([pts["l_shoulder"]["x"], pts["l_shoulder"]["y"]]), np.array([pts["r_shoulder"]["x"], pts["r_shoulder"]["y"]])), 1)
    if all(pts[k]["v"] > 0.2 for k in ("l_hip", "r_hip")):
        out["hip_tilt_deg"] = round(ang(np.array([pts["l_hip"]["x"], pts["l_hip"]["y"]]), np.array([pts["r_hip"]["x"], pts["r_hip"]["y"]])), 1)
        out["_hip_mid"] = mid("l_hip", "r_hip")
    if all(pts[k]["v"] > 0.2 for k in ("l_shoulder", "r_shoulder")):
        out["_shoulder_mid"] = mid("l_shoulder", "r_shoulder")
    if "_shoulder_mid" in out and "_hip_mid" in out:
        sm, hm = out["_shoulder_mid"], out["_hip_mid"]
        out["torso_tilt_deg"] = round(abs(math.degrees(math.atan2(hm[0] - sm[0], hm[1] - sm[1]))), 1)
        out["_torso_len"] = float(np.linalg.norm(sm - hm))
    return out


def analyze_pose(path: str | Path) -> dict:
    """单张图姿态几何量（给 UI 展示用）。"""
    d = _detect(path)
    if not d["ok"]:
        return {"available": True, "detected": False, "hint": d["error"]}
    pts = d["points"]
    a = _angles(pts)
    out = {"available": True, "detected": True, "image_wh": [d["width"], d["height"]]}
    for k in ("shoulder_tilt_deg", "hip_tilt_deg", "torso_tilt_deg"):
        if k in a:
            out[k] = a[k]
    if "_torso_len" in a:
        out["torso_len_px"] = round(a["_torso_len"], 1)
    # 人在画面里的相对位置/大小（构图）
    xs = [p["x"] / d["width"] for n, p in pts.items() if p["v"] > 0.3]
    ys = [p["y"] / d["height"] for n, p in pts.items() if p["v"] > 0.3]
    if xs and ys:
        out["subject_bbox_rel"] = [round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3)]
        out["subject_center_rel"] = [round((min(xs) + max(xs)) / 2, 3), round((min(ys) + max(ys)) / 2, 3)]
        out["subject_height_rel"] = round(max(ys) - min(ys), 3)
    return out


def compare_pose(ref_path: str | Path, real_path: str | Path) -> dict:
    """对比参考图与实拍图的姿态/构图/角度。返回 0-100 分与差距说明（人话）。"""
    dr = _detect(ref_path)
    dt = _detect(real_path)
    if not dr["ok"] or not dt["ok"]:
        return {"ok": False, "error": "姿态对比不可用：" + "；".join(x["error"] for x in (dr, dt) if not x["ok"])}

    def norm(pts, w, h, a):
        valid = [p for p in pts.values() if p["v"] > 0.2]
        if len(valid) < 4:
            return None
        sm = a.get("_shoulder_mid")
        hm = a.get("_hip_mid")
        if sm is None or hm is None:
            return None
        torso = max(1.0, a.get("_torso_len", 1.0))
        origin = hm
        outp = {}
        for n, p in pts.items():
            if p["v"] <= 0.2:
                continue
            outp[n] = np.array([(p["x"] - origin[0]) / torso, (p["y"] - origin[1]) / torso])
        # 人体框相对画面中心/高度
        xs = [p["x"] / w for p in valid]; ys = [p["y"] / h for p in valid]
        box = np.array([min(xs), min(ys), max(xs), max(ys)])
        return outp, box

    ar, at = _angles(dr["points"]), _angles(dt["points"])
    nr = norm(dr["points"], dr["width"], dr["height"], ar)
    nt = norm(dt["points"], dt["width"], dt["height"], at)
    if nr is None or nt is None:
        return {"ok": False, "error": "至少一张图的身体关键点不完整（可能被裁切/遮挡/姿势太侧），换个更完整的角度再试"}

    pr, br = nr; pt, bt = nt
    common = [n for n in pr if n in pt]
    if len(common) < 4:
        return {"ok": False, "error": "两张图可对比的关键点太少"}
    dists = {n: float(np.linalg.norm(pr[n] - pt[n])) for n in common}
    mean_d = float(np.mean(list(dists.values())))
    pose_sim = float(np.clip(100.0 * math.exp(-0.85 * mean_d), 0, 100))

    part_gap = {}
    for part, names in _PARTS.items():
        ds = [dists[n] for n in names if n in dists]
        if ds:
            part_gap[part] = round(float(np.mean(ds)), 3)
    worst = sorted(part_gap.items(), key=lambda kv: -kv[1])

    # 构图对比（人体框中心/高度差，按画面比例）
    center_diff = float(np.linalg.norm(((br[0] + br[2]) / 2 - (bt[0] + bt[2]) / 2, (br[1] + br[3]) / 2 - (bt[1] + bt[3]) / 2)))
    height_diff = float(abs((br[3] - br[1]) - (bt[3] - bt[1])))
    comp_sim = float(np.clip(100.0 * math.exp(-6.0 * center_diff - 4.0 * height_diff), 0, 100))

    notes = []
    if worst:
        p0, v0 = worst[0]
        if v0 > 0.22:
            notes.append(f"差别最大的是「{p0}」：{p0}的角度/位置和参考图不太一样")
        for p, v in worst[1:]:
            if v > 0.32:
                notes.append(f"「{p}」也有偏差")
    if "shoulder_tilt_deg" in ar and "shoulder_tilt_deg" in at:
        d = at["shoulder_tilt_deg"] - ar["shoulder_tilt_deg"]
        if abs(d) > 6:
            notes.append(f"肩线比参考图{'更斜' if d > 0 else '更平'}了约 {abs(round(d))}°")
    if "torso_tilt_deg" in ar and "torso_tilt_deg" in at:
        d = at["torso_tilt_deg"] - ar["torso_tilt_deg"]
        if abs(d) > 6:
            notes.append(f"身体中轴比参考图{'更歪' if d > 0 else '更正'}了约 {abs(round(d))}°")
    if center_diff > 0.06:
        dx = ((bt[0] + bt[2]) - (br[0] + br[2])) / 2
        dy = ((bt[1] + bt[3]) - (br[1] + br[3])) / 2
        parts = []
        if abs(dx) > 0.04: parts.append("人再往右一点" if dx < 0 else "人再往左一点")
        if abs(dy) > 0.04: parts.append("整体再往下一点" if dy < 0 else "整体再往上一点")
        if parts: notes.append("构图位置：" + "，".join(parts))
    if height_diff > 0.07:
        notes.append("人物在画面里比参考图" + ("偏大（离镜头太近/拍太满）" if (bt[3] - bt[1]) > (br[3] - br[1]) else "偏小（离镜头太远/拍太远）"))
    if not notes:
        notes.append("姿态和构图跟参考图已经比较接近了")

    return {
        "ok": True,
        "pose_similarity": round(pose_sim, 1),
        "composition_similarity": round(comp_sim, 1),
        "part_gap": part_gap,
        "mean_joint_gap": round(mean_d, 3),
        "center_diff": round(center_diff, 3),
        "height_diff": round(height_diff, 3),
        "ref_metrics": {k: v for k, v in ar.items() if not k.startswith("_")},
        "real_metrics": {k: v for k, v in at.items() if not k.startswith("_")},
        "notes": notes,
    }
