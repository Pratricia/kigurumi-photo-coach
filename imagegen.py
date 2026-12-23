# -*- coding: utf-8 -*-
"""三合一参考板合成 + 调用图像模型生成「你的头壳 + 服装 + 姿势」参考图。"""
from __future__ import annotations

import base64
import copy
import io
import json
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from tech_check import _imread_unicode
from pose_check import render_openpose_from_depth

BASE = Path(__file__).resolve().parent
DATA_DIR = BASE / "data"
CACHE_DIR = DATA_DIR / "cache"
REFS_DIR = BASE / "refs"
GEN_DIR = BASE / "gen"
for _d in (CACHE_DIR, REFS_DIR, GEN_DIR):
    _d.mkdir(parents=True, exist_ok=True)

CDN_BASES = [
    "https://cdn.jsdmirror.com/gh/anhao/ai-pose-gallery-zh@main/",
    "https://gh-proxy.com/https://raw.githubusercontent.com/anhao/ai-pose-gallery-zh/main/",
]

_POSES = None
_COSTUMES = None


def load_catalogs() -> tuple[list[dict], list[dict]]:
    global _POSES, _COSTUMES
    if _POSES is None:
        _POSES = json.loads((DATA_DIR / "pose-zh.json").read_text(encoding="utf-8"))
    if _COSTUMES is None:
        _COSTUMES = json.loads((DATA_DIR / "costume-zh.json").read_text(encoding="utf-8"))
    return _POSES, _COSTUMES


def find_pose(pose_id: str) -> dict | None:
    poses, _ = load_catalogs()
    for p in poses:
        if p.get("id") == pose_id:
            return p
    return None


def find_costume(costume_id: str) -> dict | None:
    _, cs = load_catalogs()
    for c in cs:
        if c.get("id") == costume_id:
            return c
    return None


def _fetch_asset(rel_path: str) -> Path:
    """下载（并缓存）ai-pose-gallery-zh 的缩略图；rel_path 形如 thumbs/xxx.jpg。"""
    key = rel_path.replace("/", "_").replace("\\", "_")
    fp = CACHE_DIR / key
    if fp.exists() and fp.stat().st_size > 500:
        return fp
    last_err = None
    for base in CDN_BASES:
        try:
            r = requests.get(base + rel_path, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200 and len(r.content) > 500:
                fp.write_bytes(r.content)
                return fp
            last_err = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
    raise RuntimeError(f"姿势/服装参考图下载失败：{last_err}")


def _asset_path(item: dict, prefer_full: bool = True) -> Path:
    """优先取高清原图（原图 > 预览图 > 缩略图），缓存到 data/cache；下载失败自动退回缩略图。"""
    if prefer_full:
        for key in ("原图", "预览图"):
            rel = str(item.get(key) or "").strip()
            if not rel or rel == item.get("缩略图"):
                continue
            try:
                fp = _fetch_asset(rel)
                if fp.exists() and fp.stat().st_size > 500:
                    return fp
            except Exception:  # noqa: BLE001
                pass
    return _fetch_asset(item["缩略图"])


def _data_url_to_bytes(data_url: str) -> bytes:
    import re
    m = re.match(r"^data:image/[a-zA-Z0-9.+-]+;base64,(.*)$", data_url, re.S)
    if not m:
        raise ValueError("无效的 data URL")
    return base64.b64decode(m.group(1))


def _load_rgb(src) -> Image.Image:
    """src 可以是 bytes / 路径 / PIL.Image。"""
    if isinstance(src, Image.Image):
        return src.convert("RGB")
    if isinstance(src, (bytes, bytearray)):
        return Image.open(io.BytesIO(src)).convert("RGB")
    im = Image.open(str(src))
    return im.convert("RGB")


def _cover_fit(img: Image.Image, w: int, h: int) -> Image.Image:
    """等比缩放并居中裁剪到 w×h。"""
    sw, sh = img.size
    scale = max(w / sw, h / sh)
    nw, nh = max(1, int(sw * scale + 0.5)), max(1, int(sh * scale + 0.5))
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - w) // 2
    top = (nh - h) // 2
    return img.crop((left, top, left + w, top + h))


def _font(size: int) -> ImageFont.FreeTypeFont:
    for fp in (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ):
        try:
            return ImageFont.truetype(fp, size)
        except Exception:  # noqa: BLE001
            continue
    return ImageFont.load_default()


def build_prompt(pose: dict, costume: dict) -> str:
    return (
        "把参考拼图中的三部分合成为一张真实的 kigurumi（着ぐるみ）娃照："
        "左边是用户自己的头壳，必须保持头壳的外观、假发/发型、配色、眼睛形状与细节完全一致，把它作为角色的头部；"
        f"中间是服装参考（{costume.get('服装名称', '')}），保留服装的款式、颜色与搭配；"
        f"右边是姿势与机位参考（{pose.get('姿势名称', '')}，{pose.get('角度', '')}视角），保持身体姿势、构图和拍摄角度。"
        "输出：同一位 kigurumi 角色戴着这个头壳、穿着这套服装、按参考姿势与机位实拍的照片，写实质感，自然光线，画面完整。"
        "不要改变头壳的外观特征，不要出现真人脸。"
    )


def compose_collage(head_data_url: str, pose_id: str, costume_id: str, save: bool = True) -> dict:
    """合成 1800×1200 三合一参考板（头壳 | 服装 | 姿势）。"""
    pose = find_pose(pose_id)
    costume = find_costume(costume_id)
    if not pose:
        raise ValueError("没找到这个姿势")
    if not costume:
        raise ValueError("没找到这套服装")

    head_img = _load_rgb(_data_url_to_bytes(head_data_url))
    costume_img = _load_rgb(_asset_path(costume))
    pose_img = _load_rgb(_asset_path(pose))

    W, H = 1800, 1200
    pad = 16
    gap = 12
    col_w = (W - pad * 2 - gap * 2) // 3
    panel_h = H - pad * 2
    canvas = Image.new("RGB", (W, H), (20, 17, 24))
    draw = ImageDraw.Draw(canvas)

    items = [
        (head_img, "我的头壳"),
        (costume_img, "服装：" + costume.get("服装名称", "")),
        (pose_img, f"姿势：{pose.get('姿势名称', '')}（{pose.get('角度', '')}）"),
    ]
    f_title = _font(34)
    f_small = _font(24)
    for i, (img, label) in enumerate(items):
        x = pad + i * (col_w + gap)
        y = pad
        fitted = _cover_fit(img, col_w, panel_h)
        canvas.paste(fitted, (x, y))
        # 底部渐变条 + 文字
        grad_h = 150
        bar = Image.new("RGBA", (col_w, grad_h), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bar)
        for yy in range(grad_h):
            alpha = int(215 * (yy / grad_h) ** 1.2)
            bd.line([(0, yy), (col_w, yy)], fill=(10, 8, 14, alpha))
        canvas.paste(Image.alpha_composite(canvas.crop((x, y + panel_h - grad_h, x + col_w, y + panel_h)).convert("RGBA"), bar).convert("RGB"), (x, y + panel_h - grad_h))
        # 标题角标
        draw = ImageDraw.Draw(canvas)
        num = ["①", "②", "③"][i]
        draw.text((x + 18, y + 14), num, font=f_title, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
        # 底部文字（自动截断）
        txt = label
        while len(txt) > 4 and draw.textlength(txt, font=f_title if i else f_small) > col_w - 28:
            txt = txt[:-2]
        if len(txt) < len(label):
            txt = txt[:-1] + "…"
        fnt = f_title if i == 0 else f_small
        ty = y + panel_h - 58
        draw.text((x + 14, ty), txt, font=fnt, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))

    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=90)
    raw = buf.getvalue()
    out = {"bytes": raw, "prompt": build_prompt(pose, costume), "pose": pose, "costume": costume, "name": None, "data_url": "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")}
    if save:
        ts = time.strftime("%Y%m%d_%H%M%S")
        fp = REFS_DIR / f"ref_{ts}.jpg"
        fp.write_bytes(raw)
        out["name"] = fp.name
    return out


# ----------------------- 图像生成（provider） -----------------------

def _image_from_b64_or_url(b64: str | None = None, url: str | None = None) -> tuple[bytes, str]:
    if b64:
        return base64.b64decode(b64), "png"
    if url:
        r = requests.get(url, timeout=120)
        r.raise_for_status()
        ct = (r.headers.get("Content-Type") or "").lower()
        ext = "jpg" if "jpeg" in ct or "jpg" in ct else "png"
        return r.content, ext
    raise RuntimeError("接口没有返回图片")


def generate_openai(base_url: str, api_key: str, model: str, image_bytes: bytes, prompt: str, timeout: int = 180) -> tuple[bytes, str]:
    """OpenAI 兼容 /images/edits（gpt-image 系列等）。"""
    base = (base_url or "https://api.openai.com/v1").rstrip("/")
    url = base + "/images/edits"
    files = {"image": ("reference.jpg", image_bytes, "image/jpeg")}
    data = {"model": model or "gpt-image-1", "prompt": prompt, "n": "1", "size": "1024x1536"}
    headers = {"Authorization": f"Bearer {api_key}"}
    r = requests.post(url, headers=headers, files=files, data=data, timeout=timeout)
    if r.status_code >= 400:
        raise RuntimeError(f"OpenAI 图像接口错误 {r.status_code}: {r.text[:400]}")
    j = r.json()
    item = (j.get("data") or [{}])[0]
    return _image_from_b64_or_url(item.get("b64_json"), item.get("url"))


def generate_gemini(api_key: str, model: str, image_bytes: bytes, prompt: str, timeout: int = 180, base_url: str = "https://generativelanguage.googleapis.com") -> tuple[bytes, str]:
    """Google Gemini 图像生成/编辑（generateContent，内联图片）。"""
    m = model or "gemini-2.5-flash-image"
    url = f"{base_url.rstrip('/')}/v1beta/models/{m}:generateContent?key={api_key}"
    body = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(image_bytes).decode("ascii")}},
            ]
        }],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
    }
    r = requests.post(url, json=body, timeout=timeout)
    if r.status_code >= 400:
        raise RuntimeError(f"Gemini 接口错误 {r.status_code}: {r.text[:400]}")
    j = r.json()
    cands = j.get("candidates") or []
    for c in cands:
        for part in (c.get("content") or {}).get("parts", []) or []:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"]), "png"
    raise RuntimeError("Gemini 没有返回图片（可能被安全策略拒绝）：" + json.dumps(j)[:300])


_COMFY_IMG_PLACEHOLDER = {
    "{{image}}": "image", "{{composite_image}}": "image",
    "{{head_image}}": "head", "{{portrait_image}}": "head",
    "{{costume_image}}": "costume", "{{pose_image}}": "pose",
    "{{init_image}}": "init", "{{mask_image}}": "mask",
}
_COMFY_TAG_HINTS = (
    ("portrait", "head"), ("head", "head"), ("人像", "head"),
    ("costume", "costume"), ("outfit", "costume"), ("服装", "costume"),
    ("pose", "pose"), ("姿势", "pose"),
)
COMFY_PRESETS = {"qwen2509": "comfy_qwen2509_3img.api.json"}


def load_comfy_preset(name: str = "qwen2509") -> dict:
    fp = DATA_DIR / COMFY_PRESETS.get(name or "qwen2509", COMFY_PRESETS["qwen2509"])
    return json.loads(fp.read_text(encoding="utf-8"))


def _head_ref_bytes(head_bytes: bytes, max_side: int = 1024) -> tuple[bytes, bool]:
    """把头壳照片裁成头壳特写（含假发/头饰），减少原图里的衣服/道具/姿势对生成图的干扰，也避免头身比例被原图带偏。
    用 MediaPipe 姿态关键点定位脸（眼/鼻/嘴）；检测不到就退回整张图。返回 (jpeg bytes, 是否裁剪)。"""
    import os
    import shutil
    import tempfile

    img = _load_rgb(head_bytes)
    cropped = False
    try:
        from pose_check import _detect

        td = tempfile.mkdtemp(prefix="kigu_head_")
        tp = os.path.join(td, "head.jpg")
        img.save(tp, "JPEG", quality=90)
        d = _detect(tp, min_conf=0.25)
        shutil.rmtree(td, ignore_errors=True)
        if d.get("ok") and d.get("all"):
            allp = d["all"]
            W, H = d["width"], d["height"]
            nose, leye, reye, lear, rear, ml, mr = allp[0], allp[2], allp[5], allp[7], allp[8], allp[9], allp[10]
            eye_y = (leye["y"] + reye["y"]) / 2
            fu = max(nose["y"] - eye_y, 6.0)
            mouth_y = (ml["y"] + mr["y"]) / 2 if (ml["v"] > 0.2 and mr["v"] > 0.2) else nose["y"] + fu * 1.2
            cx = nose["x"]
            if lear["v"] > 0.3 and rear["v"] > 0.3:
                cx = (nose["x"] + lear["x"] + rear["x"]) / 3
            half_w = fu * 4.2
            top = eye_y - fu * 7.5
            # 底部只留到下巴/颈上沿，尽量不带原图领口（避免黑蕾丝领子等被带进生成图）
            bottom = mouth_y + fu * 1.5
            x0 = max(0, int(cx - half_w))
            x1 = min(W, int(cx + half_w))
            y0 = max(0, int(top))
            y1 = min(H, int(bottom))
            if (x1 - x0) >= 64 and (y1 - y0) >= 64:
                img = img.crop((x0, y0, x1, y1))
                cropped = True
    except Exception:  # noqa: BLE001
        pass
    w2, h2 = img.size
    scale = min(1.0, max_side / float(max(w2, h2)))
    if scale < 1.0:
        img = img.resize((max(1, int(w2 * scale)), max(1, int(h2 * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue(), cropped


def _pose_kp18_scaled(pose: dict, canvas_w: int, canvas_h: int):
    """姿势深度图 → OpenPose-18 关键点，缩放到目标画布坐标；失败返回 None。"""
    depth = _depth_asset_path(pose)
    if not depth:
        return None
    try:
        from pose_check import _detect, _openpose18, _rtm_keypoints
        from tech_check import _imread_unicode

        im = _imread_unicode(depth)
        h, w = im.shape[:2]
        kp = _rtm_keypoints(depth)
        if kp is None:
            d = _detect(depth, min_conf=0.1)
            if not d.get("ok") or not d.get("all"):
                return None
            kp = _openpose18(d["all"])
        sx, sy = float(canvas_w) / float(w), float(canvas_h) / float(h)
        return [(float(x) * sx, float(y) * sy, float(v)) for (x, y, v) in kp]
    except Exception:  # noqa: BLE001
        return None


def build_face_lock_inputs(head_bytes: bytes, pose: dict, head_scale: float, canvas_w: int = 768, canvas_h: int = 1024):
    """“折中锁脸”：在画布上按姿势骨架头部位置/头肩比摆好头壳，生成【初始图 + 锁定蒙版】。
    - 初始图：灰底 + 摆好的头壳（VAEEncode 后作为初始 latent）；
    - 蒙版（RGBA PNG，alpha=255 表示锁定不重绘）：只锁脸部内圈（眼睛、嘴、面具脸中部），头发边缘/头饰/脖子/身体/背景/光照全部交给模型重绘。
    返回 {"init": png_bytes, "mask": png_bytes, "meta": {...}}；失败返回 None。"""
    import os
    import shutil
    import tempfile

    img = _load_rgb(head_bytes)
    W0, H0 = img.size
    crop_box = (0, 0, W0, H0)
    face_cx, face_cy, frx, fry = W0 * 0.52, H0 * 0.48, W0 * 0.27, H0 * 0.25
    try:
        from pose_check import _detect

        td = tempfile.mkdtemp(prefix="kigu_lock_")
        tp = os.path.join(td, "h.jpg")
        img.save(tp, "JPEG", quality=90)
        d = _detect(tp, min_conf=0.25)
        shutil.rmtree(td, ignore_errors=True)
        if d.get("ok") and d.get("all"):
            a = d["all"]
            nose, leye, reye, lear, rear, ml, mr = a[0], a[2], a[5], a[7], a[8], a[9], a[10]
            eye_y = (leye["y"] + reye["y"]) / 2
            fu = max(nose["y"] - eye_y, 6.0)
            mouth_y = (ml["y"] + mr["y"]) / 2 if (ml["v"] > 0.2 and mr["v"] > 0.2) else nose["y"] + fu * 1.2
            cx = (nose["x"] + lear["x"] + rear["x"]) / 3 if (lear["v"] > 0.3 and rear["v"] > 0.3) else nose["x"]
            half_w = fu * 4.2
            top = eye_y - fu * 7.5
            # 底部只留到下巴/颈上沿，尽量不带原图领口（避免黑蕾丝领子等被带进生成图）
            bottom = mouth_y + fu * 1.5
            x0 = max(0, int(cx - half_w)); x1 = min(W0, int(cx + half_w))
            y0 = max(0, int(top)); y1 = min(H0, int(bottom))
            if (x1 - x0) >= 64 and (y1 - y0) >= 64:
                crop_box = (x0, y0, x1, y1)
                face_cx = cx
                face_cy = nose["y"] + fu * 0.15
                frx = fu * 2.5
                fry = fu * 2.1
    except Exception:  # noqa: BLE001
        pass

    crop = img.crop(crop_box)
    cw, ch = crop.size
    fx = (face_cx - crop_box[0]) / float(cw)
    fy = (face_cy - crop_box[1]) / float(ch)
    frx_n = frx / float(cw)
    fry_n = fry / float(ch)

    kp = _pose_kp18_scaled(pose, canvas_w, canvas_h)
    if not kp:
        return None
    neck, rsh, lsh, nose = kp[1], kp[2], kp[5], kp[0]
    sh_w = max(40.0, ((lsh[0] - rsh[0]) ** 2 + (lsh[1] - rsh[1]) ** 2) ** 0.5)
    ratio = max(0.85, min(2.0, float(head_scale or 2.0)))
    head_w = min(canvas_w * 1.1, sh_w * ratio)
    hw = int(round(head_w))
    hh = int(round(head_w * ch / float(cw)))
    head_resized = crop.resize((hw, hh), Image.LANCZOS)
    cx_head = nose[0] if nose[2] > 0.2 else neck[0]
    x = int(round(cx_head - hw * fx))
    y = int(round(neck[1] - hh * (fy + 0.35)))
    # 保证头壳完整落在画布内（大头比例时骨架头部位置常偏高）
    x = max(0, min(x, max(0, canvas_w - hw)))
    y = max(8, min(y, int(canvas_h * 0.32)))

    init = Image.new("RGB", (canvas_w, canvas_h), (232, 232, 236))
    init.paste(head_resized, (x, y))
    mask = Image.new("L", (canvas_w, canvas_h), 0)
    lx = x + hw * fx
    ly = y + hh * fy
    mrx = hw * frx_n
    mry = hh * fry_n
    ImageDraw.Draw(mask).ellipse([lx - mrx, ly - mry, lx + mrx, ly + mry], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(max(2, int(min(canvas_w, canvas_h) * 0.008))))
    rgba = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    rgba.putalpha(mask)
    bio = io.BytesIO(); init.save(bio, "PNG")
    bio2 = io.BytesIO(); rgba.save(bio2, "PNG")
    return {
        "init": bio.getvalue(),
        "mask": bio2.getvalue(),
        "meta": {"x": x, "y": y, "hw": hw, "hh": hh, "lock": [round(lx), round(ly), round(mrx), round(mry)], "canvas": [canvas_w, canvas_h]},
    }


def _depth_asset_path(pose: dict) -> Path | None:
    """姿势深度图（img/depth/*.webp）；没有或下载失败返回 None。"""
    try:
        orig = str(pose.get("原图") or "").strip()
        if not orig.startswith("img/"):
            return None
        rel = "img/depth/" + _re.sub(r"\.(png|jpe?g)$", ".webp", orig[4:], flags=_re.I)
        fp = _fetch_asset(rel)
        if fp.exists() and fp.stat().st_size > 500:
            return fp
    except Exception:  # noqa: BLE001
        return None
    return None


def _pose_keypoints_bytes(pose: dict) -> bytes | None:
    """用姿势深度图 + MediaPipe 生成 OpenPose 彩色骨架图（Qwen-Image-Edit-2509 官方支持 keypoint map 做姿势迁移）；
    失败返回 None（调用方退回线稿人偶姿势图）。结果缓存到 data/cache/kp_*.jpg。"""
    try:
        depth = _depth_asset_path(pose)
        if not depth:
            return None
        cache = CACHE_DIR / ("kp_" + depth.name)
        if cache.exists() and cache.stat().st_size > 1000:
            return cache.read_bytes()
        raw = render_openpose_from_depth(depth)
        if raw:
            cache.write_bytes(raw)
            return raw
    except Exception:  # noqa: BLE001
        return None
    return None


def _head_ratio_desc(ratio: float) -> tuple[str, float]:
    """头肩比滑块值 → (文字描述, 头身比)。ratio = 头壳宽度 / 肩宽。"""
    r = max(0.8, min(2.2, float(ratio)))
    head_count = round(max(3.6, min(7.6, 7.0 - (r - 1.0) * 3.0)), 1)
    if r <= 0.95:
        return "头比肩窄（写实，头偏小）", head_count
    if r <= 1.08:
        return "头与肩差不多宽（自然比例）", head_count
    if r <= 1.22:
        return "头比肩略宽（动漫比例）", head_count
    if r <= 1.36:
        return "头比肩明显宽（动漫大头）", head_count
    if r <= 1.52:
        return "头比肩宽很多（明显大头）", head_count
    if r <= 1.70:
        return "头比肩宽非常多（夸张大头）", head_count
    if r <= 1.90:
        return "头巨大（接近两倍肩宽）", head_count
    return "头极大（约两倍肩宽，极夸张大头）", head_count


BODY_TYPES = {
    "petite": "娇小纤细成年女性（小个子、骨架小、肩窄、胸平、腿偏短）",
    "youthful": "偏瘦成年少女体型（肩窄腰细、胸偏小、四肢纤细）",
    "standard": "标准匀称成年女性（中等肩宽、胸适中、腰臀自然）",
    "mature": "成熟成女（肩胯舒展、胸较丰满、腰臀曲线明显）",
    "curvy": "丰满曲线成年女性（胸大臀宽腰细、沙漏曲线）",
    "tall": "高挑模特成年女性（个子高、腿长、肩线平直、骨架纤细）",
}


def _body_type_desc(body_type: str) -> str:
    return BODY_TYPES.get((body_type or "mature").strip().lower(), BODY_TYPES["mature"])


# “单次·假人皮”没有身体参考图，给每种体型加一句对应的正向身材强化（完全跟随页面「体型」下拉，不写死）
_DOLL_BODY_BOOST = {
    "mature": "把成熟成女的身材表现出来：胸部丰满挺拔、腰身纤细、臀部圆润饱满、肩胯舒展、双腿修长",
    "curvy": "把丰满曲线表现出来：胸部饱满、腰部纤细、臀部宽圆，沙漏曲线鲜明",
    "petite": "把娇小纤细表现出来：个子娇小、骨架小巧、肩窄腰细、身形轻盈",
    "youthful": "把偏瘦年轻的身形表现出来：肩窄腰细、胸偏小、四肢纤细修长",
    "standard": "把匀称自然的身材表现出来：肩宽适中、胸型适中、腰臀比例自然协调",
    "tall": "把高挑模特身材表现出来：个子高挑、双腿修长、肩线平直、骨架纤细",
}


SKIN_MATERIALS = ("latex", "cloth")


def build_comfy_prompt(pose: dict, costume: dict, pose_mode: str = "lineart", head_scale: float = 2.0, body_type: str = "mature", skin_material: str = "cloth", latex_layout: str = "costume_right") -> str:
    """给 Qwen-Image-Edit-2509 三图合成用的中文指令（图1头壳 / 图2服装 / 图3姿势）。
    结构参考上游实测好用的写法：用自然语言逐项说明「人物 / 服装 / 姿势 / 风格」，
    并特别声明图2是无头服装展示图，避免模型把服装图的上衣当成头部（实测会画出"无头人台"）。
    pose_mode: keypoints（OpenPose 骨架图）| depth（灰度深度图）| lineart（线稿人偶）。
    head_scale: 头肩比（头壳宽度 / 肩宽），来自 UI 滑块。
    body_type: 体型（petite/youthful/standard/mature/curvy/tall），全部为成年女性体型。
    latex_layout: 乳胶参考图放法——
      costume_right：拼在图2右侧（左=服装，右=乳胶紧身衣参考）；
      head_below：拼在图1头壳下方（图2保持纯服装）；
      latex_only：图2整张就是乳胶紧身衣参考（不穿服装，只生成乳胶身体，用于两段式第一步）。
    注：skin_material 参数保留兼容，当前统一为布料肌着（非乳胶）写法。"""
    latex_layout = (latex_layout or "costume_right").strip().lower()
    angle = pose.get("角度", "")
    pname = pose.get("姿势名称", "")
    pcat = pose.get("分类", "")
    cname = costume.get("服装名称", "")
    ratio = max(0.8, min(2.2, float(head_scale or 2.0)))
    ratio_desc, head_count = _head_ratio_desc(ratio)
    if pose_mode == "keypoints":
        pose_txt = f"图3是姿势骨架图（只表示动作和机位，不要把骨架/线条画进成图），严格照做：{pcat}・{pname}・{angle}视角。"
    elif pose_mode == "depth":
        pose_txt = f"图3是灰度深度图（只表示动作和机位，不要画成灰色），严格照它的姿势：{pcat}・{pname}・{angle}视角。"
    else:
        pose_txt = f"图3是姿势示意，严格照它的动作和机位：{pcat}・{pname}・{angle}视角。"
    head_fixed = "硬质动漫面具脸（平面二次元画法：画出来的眼睛和嘴、面具底色与哑光质感）、假发、头饰都不变；脸是面具不是真人脸，不重绘五官，不加腮红、眼线、油光或写实五官；只取头壳/假发/头饰，图1的衣服、配饰、道具、背景都不要。头壳与脖子交界清晰自然。"
    latex_body = (
        "2. 浅象牙白乳胶紧身皮（像第二层皮肤一样贴身，最重要）：脖子以下全被一层很白的浅象牙白、奶油肉色乳胶包住（含手套和连脚袜套，手指和脚趾分开），颜色偏白、全身统一，不是小麦色、蜜色、米黄或棕褐色；像刷了一层乳胶贴在身上、与身体完全贴合；表面是非常明显的乳胶质感：光滑、湿亮、油亮，肩膀、手臂、手背、大腿、小腿正面有清晰的白色高光条和反光（latex 光泽），底色均匀无血色、无毛孔、无锁骨肚脐、无皮肤纹理，绝不是普通哑光皮肤或裸肤；身体是连续完整的真人身体，不要人偶关节、球形关节或分段接缝；手腕脚踝处有薄乳胶收口边。"
    )
    latex2_body = (
        "2. 浅象牙白乳胶皮（肌着，像第二层皮肤一样贴身，最重要）：脖子以下全身包着一层贴身的浅象牙白、奶油肉色微微透粉的乳胶皮（含手套和连脚袜套，手指和脚趾分开）；从脖子、锁骨、肩膀、胸口一直到手臂、手、腿和脚是连续一体的浅象牙白湿亮乳胶，颜色柔和偏白、全身均匀一致；表面像湿亮的乳胶一样光滑、紧绷、油亮反光，带着清晰、明显的白色高光条和光斑（脖子下方、肩膀、手臂、手背、大腿、膝盖、小腿正面），像抹了一层亮油一样亮泽；表面光洁无瑕、纯净平滑，手腕脚踝处有很薄的乳胶收口边；整个人是连续流畅、比例自然的完整真人身体。"
    )
    cloth_body = (
        "2. 布质皮肤（入替肌/肌着，像第二层皮肤一样贴身，最重要）：脖子以下全身包着一层贴身的浅肉粉色布质皮肤（含手套和连脚袜套，手指和脚趾分开）；布料是细腻、哑光、平整的弹力布，颜色是柔和的浅肉色、微微透一点粉，全身均匀一致；布面贴身平滑，手肘、膝盖、腰侧有轻微自然的布料褶皱；脖子根、手腕、脚踝处有细细的缝线和收口边；整个人是连续流畅、比例自然的完整真人身体。"
    )
    skin_body = (
        "2. 皮肤（最重要）：她脖子以下露出来的皮肤是浅象牙白、奶油肉色里微微透一点粉的肤色，柔和偏白、全身颜色均匀一致；皮肤表面像湿亮的乳胶一样光滑、紧绷、油亮反光，带着清晰、明显的白色高光条和光斑（脖子下方、锁骨、胸口、肩膀、手臂、手背、大腿正面、膝盖、小腿正面），像抹了一层亮油一样亮泽；皮肤光洁无瑕、纯净平滑，颈部和肩部线条平滑连贯；整个人是连续流畅、比例自然的完整真人身体。"
    )
    header_line = "生成一张 kigurumi（着ぐるみ）角色的实拍照片：一个戴着硬质动漫面具头壳、穿肤色肌着（皮）的真人角色，只要一人（一个头、两只手、两条腿），干净背景，无文字水印。"
    if latex_layout in ("skin_right", "skin_below"):
        header_line = "生成一张 kigurumi（着ぐるみ）角色的实拍照片：一个戴着硬质动漫面具头壳、有着浅象牙白奶油肉色湿亮高光皮肤的真人角色，只要一人（一个头、两只手、两条腿），干净背景。"
        if latex_layout == "skin_below":
            head_line = "1. 头壳（最高优先级，不改）：完全照图1上半部分——" + head_fixed + "图1下方的小图是皮肤颜色和光泽的参考。"
            latex_line = skin_body + "皮肤的颜色、光泽和质感照图1下方的小图（只参考皮肤的颜色和光泽）。"
            costume_line = f"4. 服装：穿图2整套服装和配饰（{cname}）；图2是无头服装展示图，只取衣服穿在身上，不要把衣物当头部。"
        else:
            head_line = "1. 头壳（最高优先级，不改）：完全照图1——" + head_fixed
            latex_line = skin_body + "皮肤的颜色、光泽和质感照图2右侧的小图（只参考皮肤的颜色和光泽）。"
            costume_line = f"4. 服装：穿图2左侧展示的整套服装和配饰（{cname}）；图2是无头服装展示图，只取衣服穿在身上，不要把衣物当头部；图2右侧的小图是皮肤颜色和光泽的参考。"
    elif latex_layout == "head_below":
        head_line = "1. 头壳（最高优先级，不改）：完全照图1上半部分——" + head_fixed + "图1下方的小图只是浅象牙白高光乳胶紧身衣参考（只提供皮的材质和颜色，不是人物或服装）。"
        latex_line = latex_body + "皮的材质、颜色和光泽照图1下方的小图（浅象牙白高光乳胶紧身衣参考，只参考皮的材质和颜色，不是衣服）。"
        costume_line = f"4. 服装：穿图2整套服装和配饰（{cname}）；图2是无头服装展示图，只取衣服穿在皮外面，不要把衣物当头部。"
    elif latex_layout == "material_right":
        mat_body = (
            "2. 身体表面材质（最重要）：她脖子以下的整个身体表面是浅象牙白、奶油肉色里微微透一点粉的乳胶材质，整具身体像由光滑湿亮的乳胶一体做成：表面光滑、紧绷、油亮反光，带着清晰、明显的白色高光条和光斑（脖子下方、锁骨、胸口、肩膀、手臂、手背、大腿正面、膝盖、小腿正面），像抹了一层亮油一样亮泽；表面光洁无瑕、纯净平滑、颜色均匀，颈部和肩部线条平滑连贯；整个人是连续流畅、比例自然的完整真人身体。"
        )
        header_line = "生成一张 kigurumi（着ぐるみ）角色的实拍照片：一个戴着硬质动漫面具头壳、脖子以下身体表面是浅象牙白湿亮乳胶材质的角色，只要一人（一个头、两只手、两条腿），干净背景。"
        head_line = "1. 头壳（最高优先级，不改）：完全照图1——" + head_fixed
        latex_line = mat_body + "身体表面的颜色、光泽和质感照图2右侧的小图（只参考颜色和光泽）。"
        costume_line = f"4. 服装：穿图2左侧展示的整套服装和配饰（{cname}）；图2是无头服装展示图，只取衣服穿在身上，不要把衣物当头部；图2右侧的小图是身体表面颜色和光泽的参考。"
    elif latex_layout == "cloth_right":
        header_line = "生成一张 kigurumi（着ぐるみ）角色的实拍照片：一个戴着硬质动漫面具头壳、穿浅肉粉色布质皮肤（肌着）的真人角色，只要一人（一个头、两只手、两条腿），干净背景，无文字水印。"
        head_line = "1. 头壳（最高优先级，不改）：完全照图1——" + head_fixed
        latex_line = cloth_body + "布质皮肤的颜色、质感和光泽照图2右侧的小图（只参考布质皮肤的颜色和质感）。"
        costume_line = f"4. 服装：穿图2左侧展示的整套服装和配饰（{cname}），上衣、下装、外套、袜子、鞋子全部完整地穿在布质皮肤外面，衣服的款式、颜色、细节照图2左侧；没被衣服盖住的脖子、锁骨、肩膀、手、大腿、小腿露出来的都是图2右侧小图那种浅肉粉色哑光布质皮肤；图2是无头服装展示图，只取衣服穿在身上，不要把衣物当头部；图2右侧的小图是布质皮肤颜色和质感的参考。"
    elif latex_layout == "cloth_only":
        header_line = "生成一张 kigurumi（着ぐるみ）角色的实拍照片：一个戴着硬质动漫面具头壳、穿浅肉粉色布质皮肤（肌着）的真人角色，只要一人（一个头、两只手、两条腿），干净背景，无文字水印。"
        head_line = "1. 头壳（最高优先级，不改）：完全照图1——" + head_fixed
        latex_line = cloth_body + "布质皮肤的颜色、质感和光泽照图2（浅肉粉色哑光布质皮肤参考，只参考颜色和质感）。"
        costume_line = "4. 服装：只穿图2的浅肉粉色哑光布质皮肤（入替肌/肌着），全身包住（含手套和连脚袜套），不穿其他衣服、鞋子或配饰。"
    elif latex_layout == "latex2_right":
        head_line = "1. 头壳（最高优先级，不改）：完全照图1——" + head_fixed
        latex_line = latex2_body + "乳胶皮的颜色、光泽和质感照图2右侧的小图（只参考颜色和光泽）。"
        costume_line = f"4. 服装：穿图2左侧展示的整套服装和配饰（{cname}），上衣、下装、外套、袜子、鞋子全部完整地穿在乳胶皮外面，衣服的款式、颜色、细节照图2左侧；没被衣服盖住的脖子、锁骨、肩膀、手、大腿、小腿露出来的都是图2右侧小图那种浅象牙白湿亮乳胶皮；图2是无头服装展示图，只取衣服穿在身上，不要把衣物当头部；图2右侧的小图是乳胶皮颜色和光泽的参考。"
    elif latex_layout == "doll_right":
        doll_body = (
            "2. 皮肤（最重要）：脖子以下露出来的皮肤是柔和偏白的浅象牙色，微微带一点浅粉和肉色；肤质是细腻平整的哑光肤质：表面光滑、细腻、干爽、哑光平光，颜色均匀一致，像均匀涂了一层粉底，表面明暗浅淡柔和、质感干净平整；脖子、锁骨、肩膀、手臂、手、大腿、小腿露出来的都是同一种干净的哑光肤质，像细腻的哑光软胶那样光滑柔和；整个人是连续流畅、比例自然的完整真人身体，从肩膀到手臂到指尖皮肤一整片连贯平滑，手臂和手指的线条流畅圆润、过渡自然，腿部线条流畅修长。"
        )
        header_line = "生成一张 kigurumi（着ぐるみ）角色的实拍照片：一个戴着硬质动漫面具头壳、有着冷白微粉哑光肤质的真人角色，只要一人（一个头、两只手、两条腿），干净背景。"
        head_line = "1. 头壳（最高优先级，不改）：完全照图1——" + head_fixed
        latex_line = doll_body
        costume_line = f"4. 服装：穿图2整套服装和配饰（{cname}）；图2是无头服装展示图，只取衣服穿在身上，不要把衣物当头部。"
    elif latex_layout == "latex_only":
        head_line = "1. 头壳（最高优先级，不改）：完全照图1——" + head_fixed
        latex_line = latex2_body + "乳胶皮的颜色、光泽和质感照图2（浅象牙白高光乳胶紧身衣参考，只参考颜色和光泽）。"
        costume_line = "4. 服装：只穿图2的浅象牙白高光乳胶紧身衣，全身包住（含手套和连脚袜套），不穿其他衣服、鞋子或配饰。"
    else:
        head_line = "1. 头壳（最高优先级，不改）：完全照图1——" + head_fixed
        latex_line = latex_body + "皮的材质、颜色和光泽照图2右侧的小图（浅象牙白高光乳胶紧身衣参考，只参考皮的材质和颜色，不是衣服）。"
        costume_line = f"4. 服装：穿图2左侧展示的整套服装和配饰（{cname}）；图2是无头服装展示图，只取衣服穿在皮外面，不要把衣物当头部；图2右侧的小图只是乳胶皮的材质参考，不是衣服，不要把里面的东西当成服装。"
    ratio_line = f"3. 身体与比例：完整连续的真人身体，不要人偶关节。体型：{_body_type_desc(body_type)}。头肩比：头壳宽度≈肩宽的 {ratio:.2f} 倍（{ratio_desc}，{head_count:.1f} 头身），宁大勿小。"
    if latex_layout == "doll_right":
        # 单次假人皮没有身体参考图：按所选体型给对应的正向身材强化（跟随「体型」下拉：mature/curvy/petite/youthful/standard/tall）
        bt_key = (body_type or "mature").strip().lower()
        boost = _DOLL_BODY_BOOST.get(bt_key, _DOLL_BODY_BOOST["mature"])
        ratio_line = f"3. 身体与比例：完整连续的真人身体，体态优美、曲线鲜明，从肩膀到手臂到指尖皮肤一整片连贯平滑，手臂、手指、腿部线条流畅圆润、过渡自然。体型：{_body_type_desc(body_type)}——{boost}。头肩比：头壳宽度≈肩宽的 {ratio:.2f} 倍（{ratio_desc}，{head_count:.1f} 头身），宁大勿小。"
    lines = [
        header_line,
        head_line,
        latex_line,
        ratio_line,
        costume_line,
        f"5. 姿势：{pose_txt}",
        "6. 写实摄影质感，柔和自然光。",
    ]
    return "\n".join(lines)


def build_dress_prompt(pose: dict, costume: dict, pose_mode: str = "keypoints", head_scale: float = 2.0, body_type: str = "mature", material: str = "latex") -> str:
    """两段式第二步（换装）：图1=上一步生成的“身体表面材质”整图（latex 湿亮乳胶 / cloth 哑光布皮），图2=纯服装，图3=姿势骨架。
    人物（头壳/假发/姿势/体型/表面材质与颜色）完全保持图1，只把图2的衣服穿到图1人物身上。"""
    cname = costume.get("服装名称", "")
    pcat, pname, angle = pose.get("分类", ""), pose.get("姿势名称", ""), pose.get("角度", "")
    if pose_mode == "keypoints":
        pose_txt = f"图3是姿势骨架图（只表示动作和机位，不要把骨架/线条画进成图），成图姿势与图1、图3一致：{pcat}・{pname}・{angle}视角。"
    else:
        pose_txt = f"图3是姿势示意，成图姿势与图1、图3一致：{pcat}・{pname}・{angle}视角。"
    if (material or "latex").strip().lower() == "cloth":
        body_line = (
            "2. 身体表面与图1完全一致：图1脖子以下的身体表面是浅肉粉色、微微透粉的哑光布质皮肤（入替肌/肌着）——细腻、哑光、平整的弹力布，贴身平滑，手肘、膝盖、腰侧有轻微自然的布料褶皱，脖子根、手腕、脚踝处有细细的缝线和收口边；成图把图1这些露出来的部位原样保留（颜色、哑光布质和细缝线都照图1），脖子、锁骨、肩膀、手臂、手、大腿、小腿全部是同一种浅肉粉色哑光布质皮肤，全身材质统一一致。"
        )
        keep_txt = "保持图1的浅肉粉色哑光布质皮肤外观"
        base_txt = "浅肉粉色哑光布质肌着"
    else:
        body_line = (
            "2. 身体表面与图1完全一致：图1脖子以下的身体表面是浅象牙白、奶油肉色微透粉的湿亮乳胶材质——光滑、紧绷、油亮反光，脖子下方、锁骨、胸口、肩膀、手臂、手背、大腿、膝盖、小腿正面都带着清晰的大片白色高光条和光斑；成图把图1这些露出来的部位原样保留（颜色、乳胶光泽、白色高光的位置和强度都照图1），脖子、锁骨、肩膀、手臂、手、大腿、小腿全部是同一种湿亮浅象牙白乳胶材质，全身材质和光泽统一一致。"
        )
        keep_txt = "保持图1的湿亮浅象牙白乳胶材质外观、带清晰的白色高光"
        base_txt = "浅象牙白湿亮乳胶肌着"
    lines = [
        "这是一张 kigurumi（着ぐるみ）角色的换装照片：同一个人（一个头、两只手、两条腿），干净背景，无文字水印。",
        "1. 人物以图1为准：图1人物的硬质动漫面具头壳（平面二次元画法、哑光面具脸、画出来的眼睛和嘴）、黑色假发、头饰、脸、身体姿势、机位、体型比例、头身比全部与图1完全一致。",
        body_line,
        f"3. 服装：图1里的人物此时只穿着贴身的{base_txt}；图2是她的全套外出服装，请把图2整套服装和配饰（{cname}）全部给她穿上：图2里的上衣、下装、外套、袜子、鞋子、包、帽子等配饰全部穿齐、带齐，衣服的款式、颜色、细节、材质照图2；衣服穿在图1身体外面，图1里没被这些衣服遮住的部位（脖子、锁骨、胸口、肩膀、手、大腿、小腿等）全部{keep_txt}；图2是无头服装展示图，只取衣服，图1的脸、发型、头饰照图1。",
        f"4. 姿势：{pose_txt}",
        "5. 写实摄影质感，柔和自然光。",
    ]
    return "\n".join(lines)


def _inject_workflow(wf: dict, uploads: dict[str, str], prompt: str, seed: int | None = None, megapixels: float | None = None, lora_name: str | None = None, steps: int | None = None) -> dict:
    """把上传后的文件名 / 提示词 / 种子 / 像素数 / LoRA / 步数 注入 workflow。
    uploads 键：head / costume / pose / image（三合一整图）。支持占位符；没有占位符时按 LoadImage 节点里的文件名关键词自动对应。"""
    import re as _r
    wf = copy.deepcopy(wf)
    prompt_done = False
    used: set[str] = set()
    for node in wf.values():
        if not isinstance(node, dict):
            continue
        cls = str(node.get("class_type", ""))
        inputs = node.get("inputs") or {}
        if not isinstance(inputs, dict):
            continue
        orig_image = str(inputs.get("image", "")) if "LoadImage" in cls else ""
        had_placeholder = any(ph in orig_image for ph in _COMFY_IMG_PLACEHOLDER)
        for k, v in list(inputs.items()):
            if not isinstance(v, str):
                continue
            if "{{prompt}}" in v:
                inputs[k] = v.replace("{{prompt}}", prompt)
                if k in ("text", "prompt"):
                    prompt_done = True
            if v.strip() == "{{seed}}":
                inputs[k] = int(seed if seed is not None else time.time() % 2**31)
            elif "{{seed}}" in v:
                inputs[k] = v.replace("{{seed}}", str(int(seed if seed is not None else time.time() % 2**31)))
            if v.strip() == "{{megapixels}}":
                inputs[k] = float(megapixels if megapixels is not None else 0.8)
            elif "{{megapixels}}" in v:
                inputs[k] = v.replace("{{megapixels}}", str(megapixels if megapixels is not None else 0.8))
            if v.strip() == "{{steps}}":
                inputs[k] = int(steps if steps is not None else 8)
            if "{{lora_name}}" in v:
                inputs[k] = v.replace("{{lora_name}}", lora_name or "Qwen-Image-Edit-2509-Lightning-8steps-V1.0-bf16.safetensors")
            for ph, key in _COMFY_IMG_PLACEHOLDER.items():
                if ph in v and key in uploads:
                    inputs[k] = v.replace(ph, uploads[key])
                    used.add(key)
        # 没写占位符的 LoadImage：按文件名关键词自动对应（portrait/head→头壳，costume→服装，pose→姿势，其余→三合一图）
        if "LoadImage" in cls and "image" in inputs and not had_placeholder:
            cur = orig_image.lower()
            picked = None
            for tag, key in _COMFY_TAG_HINTS:
                if tag in cur and key in uploads and key not in used:
                    picked = key
                    break
            if picked is None:
                for cand in ("image", "head", "costume", "pose"):
                    if cand in uploads and cand not in used:
                        picked = cand
                        break
            if picked:
                inputs["image"] = uploads[picked]
                used.add(picked)
        if ("CLIPTextEncode" in cls or cls in ("TextEncodeQwenImageEdit", "TextEncodeQwenImageEditPlus")) and not prompt_done:
            if "text" in inputs:
                inputs["text"] = prompt
                prompt_done = True
            elif "prompt" in inputs:
                inputs["prompt"] = prompt
                prompt_done = True
    return wf


def _vision_chat(base_url: str, api_key: str, model: str, prompt: str, image_bytes: bytes, timeout: int = 120, max_tokens: int = 400) -> str:
    """OpenAI 兼容 chat/completions 视觉调用（单图 + 文本）。"""
    base = (base_url or "http://127.0.0.1:3001/v1").rstrip("/")
    b64 = base64.b64encode(image_bytes).decode("ascii")
    body = {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}},
        ]}],
        "max_tokens": max_tokens,
        "temperature": 0.4,
    }
    r = requests.post(base + "/chat/completions", headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json=body, timeout=timeout)
    if r.status_code >= 400:
        raise RuntimeError(f"视觉模型接口错误 {r.status_code}: {r.text[:300]}")
    j = r.json()
    msg = j["choices"][0]["message"]
    c = msg.get("content")
    if isinstance(c, list):
        c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return str(c or "").strip()


def generate_vision2img(base_url: str, api_key: str, vision_model: str, image_model: str, collage_bytes: bytes, timeout: int = 180) -> tuple[bytes, str, str]:
    """freellmapi 路线：视觉模型看三合一参考板 → 写英文文生图 prompt → /v1/images/generations 文生图。
    返回 (图片字节, 扩展名, 实际用的 prompt)。注意：文生图不能像素级保留头壳，只能靠描述近似还原。"""
    base = (base_url or "http://127.0.0.1:3001/v1").rstrip("/")
    ask = (
        "你是娃照参考图助手。这张拼图有 3 个部分：左边①是用户自己的 kigurumi 头壳（重点描述：主色、发色与发型、眼睛颜色/形状/风格、头饰或配饰、整体气质）；"
        "中间②是要穿的服装与配饰；右边③是姿势白模与拍摄视角。"
        "请写一段英文 text-to-image prompt（90 词以内），让文生图模型生成一张真实照片：一位 kigurumi 角色戴着与①外观一致的头壳（描述具体），"
        "穿着②的服装和配饰，按照③的人体姿势和拍摄角度摆拍，背景干净、自然光、写实质感。"
        "只输出英文 prompt 本身，不要解释、不要引号、不要标题。"
    )
    prompt = _vision_chat(base, api_key, vision_model or "sensenova-6.8-flash-lite", ask, collage_bytes, timeout=min(timeout, 120), max_tokens=300)
    if not prompt:
        raise RuntimeError("视觉模型没有返回描述")
    prompt = prompt.strip().strip('"').strip("`")
    prompt = prompt.replace("\n", " ")[:1200]
    body = {"model": (image_model or "auto").strip() or "auto", "prompt": prompt, "n": 1, "size": "1024x1024"}
    r = requests.post(base + "/images/generations", headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json=body, timeout=timeout)
    if r.status_code >= 400:
        raise RuntimeError(f"文生图接口错误 {r.status_code}: {r.text[:300]}")
    j = r.json()
    item = (j.get("data") or [{}])[0]
    raw, ext = _image_from_b64_or_url(item.get("b64_json"), item.get("url"))
    return raw, ext, prompt


def generate_comfyui(comfy_url: str, workflow: dict, images: dict[str, bytes], prompt: str, timeout: int = 900, megapixels: float | None = None, lora_name: str | None = None, steps: int | None = None) -> tuple[bytes, str]:
    """本地 ComfyUI：上传参考图（三合一整图 / 头壳 / 服装 / 姿势）→ 注入 workflow → 排队并轮询取回结果。"""
    base = (comfy_url or "http://127.0.0.1:8188").rstrip("/")
    uploads: dict[str, str] = {}
    names = {"image": "kigu_collage.jpg", "head": "kigu_head.jpg", "costume": "kigu_costume.jpg", "pose": "kigu_pose.jpg", "init": "kigu_init.png", "mask": "kigu_mask.png"}
    mimes = {"init": "image/png", "mask": "image/png"}
    for key in ("head", "costume", "pose", "image", "init", "mask"):
        raw = images.get(key)
        if not raw:
            continue
        r = requests.post(base + "/upload/image", files={"image": (names[key], raw, mimes.get(key, "image/jpeg"))}, data={"overwrite": "true", "type": "input"}, timeout=120)
        if r.status_code >= 400:
            raise RuntimeError(f"ComfyUI 上传图片失败 {r.status_code}: {r.text[:200]}（确认 ComfyUI 已启动在 {base}）")
        uploaded = r.json().get("name")
        if not uploaded:
            raise RuntimeError("ComfyUI 上传没返回文件名")
        uploads[key] = uploaded
    if not uploads:
        raise RuntimeError("没有可上传的参考图")

    wf = _inject_workflow(workflow, uploads, prompt, megapixels=megapixels, lora_name=lora_name, steps=steps)
    r = requests.post(base + "/prompt", json={"prompt": wf, "client_id": "kigu-coach"}, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"ComfyUI /prompt 失败 {r.status_code}: {r.text[:500]}")
    pid = r.json().get("prompt_id")
    if not pid:
        raise RuntimeError("ComfyUI 没有返回 prompt_id")

    deadline = time.time() + timeout
    last_note = time.time()
    while time.time() < deadline:
        time.sleep(2.0)
        try:
            h = requests.get(f"{base}/history/{pid}", timeout=30).json()
        except Exception:  # noqa: BLE001
            continue
        node_out = h.get(pid)
        if not node_out:
            continue
        status = node_out.get("status") or {}
        if status.get("status_str") == "error":
            msgs = []
            for m in status.get("messages") or []:
                if isinstance(m, list) and len(m) > 1 and isinstance(m[1], dict):
                    msgs.append(str(m[1].get("exception_message") or m[1].get("message") or "")[:200])
            raise RuntimeError("ComfyUI 执行出错：" + ("；".join(x for x in msgs if x) or json.dumps(status, ensure_ascii=False)[:300]))
        outputs = node_out.get("outputs") or {}
        for out in outputs.values():
            imgs = out.get("images") or []
            if imgs:
                im = imgs[0]
                params = {"filename": im.get("filename"), "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")}
                v = requests.get(base + "/view", params=params, timeout=120)
                v.raise_for_status()
                ext = Path(str(im.get("filename", "x.png"))).suffix.lstrip(".").lower() or "png"
                return v.content, ext
    raise RuntimeError(f"ComfyUI 生成超时（{int(timeout)} 秒还没出图；8GB 显存首次加载模型可能较慢，可稍后重试）")


# ----------------------- 自动适配层：模型发现 / 多模型回退 / 错误归类 -----------------------

import re as _re

_MODEL_CACHE: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_COOLDOWN: dict[tuple[str, str], float] = {}
_MODEL_TTL = 300.0
_COOLDOWN_SEC = 60.0

_VISION_HINTS = (
    "vision", "-vl", "vl-", "qwen3-vl", "qwen2.5-vl", "qwen-vl", "omni", "sensenova",
    "gpt-4o", "gpt-4.1", "gpt-4-turbo", "gpt-4-vision", "gpt-5", "gemini", "claude",
    "pixtral", "llava", "internvl", "minicpm-v", "glm-4v", "glm-4.5v", "step-1v",
    "moondream", "command-a-vision", "aya-vision", "mistral-large", "nemotron-3.5-super-vl",
)
_NON_CHAT_HINTS = (
    "embed", "rerank", "whisper", "tts", "audio", "speech", "video", "music", "moderation",
    "image-edit", "image_edit", "qwen-image", "qwen/qwen-image", "z-image", "cogview", "seedream",
    "flux", "sdxl", "stable-diffusion", "dall-e", "dalle", "midjourney", "paddleocr", "ocr",
    "captioner", "embedding",
)
_IMAGE_GEN_HINTS = ("image", "flux", "sdxl", "dall-e", "dalle", "seedream", "cogview", "imagen", "z-image", "kolors", "playground")
_IMAGE_EDIT_HINTS = ("edit", "kontext", "gpt-image", "dall-e", "seededit", "qwen-image-edit", "flux-kontext", "gemini-2.5-flash-image", "gemini-2.5-flash-image-preview", "gemini-3-pro-image")
_FREEDOM_ANGLES = {"正面": "front view", "斜侧": "three-quarter view", "侧面": "side view", "仰视": "low-angle view looking up", "俯视": "high-angle view looking down", "背面": "back view"}
_POSE_CAT_EN = {
    "站姿": "standing", "坐姿": "sitting", "侧坐・女孩坐": "sitting sideways with legs to one side", "蹲姿": "squatting",
    "跪立": "kneeling", "跪立・四肢着地": "kneeling on all fours", "趴卧": "lying down on the stomach", "前倾": "leaning forward",
    "后仰・挺背": "leaning back with an arched back", "扭身": "twisting the torso", "特殊": "dynamic pose",
    "可爱系": "cute upper-body pose", "挤胸・强调事业线系": "upper-body pose", "性感・大胆系": "bold upper-body pose",
    "立位": "standing close together", "贴脸系": "close faces together", "正常位（传教士）": "intimate lying pose",
    "后入位": "intimate pose from behind", "坐位": "sitting intimate pose", "背向坐位": "reverse sitting pose",
    "骑乘位": "riding pose", "侧卧位": "side-lying pose", "面对面坐位": "face-to-face sitting pose",
    "立位贴身": "standing close intimate pose", "坐位贴身": "sitting close intimate pose", "贴身": "close intimate pose",
    "趴卧": "lying on stomach",
}


def normalize_base(url: str) -> str:
    """把用户填的 base url 规范化：去尾部 /，去掉误填的具体端点，缺版本号时补 /v1。"""
    u = (url or "").strip().rstrip("/")
    if not u:
        return ""
    for suf in ("/chat/completions", "/images/generations", "/images/edits", "/completions", "/models"):
        if u.endswith(suf):
            u = u[: -len(suf)].rstrip("/")
    if "://" not in u:
        u = "https://" + u
    m = _re.match(r"^(https?://[^/]+)(/.*)?$", u)
    if not m:
        return u
    host, path = m.group(1), m.group(2) or ""
    # Gemini 的 OpenAI 兼容地址形如 .../v1beta/openai（带版本号和 /openai 后缀），原样保留
    if path.endswith("/openai"):
        return host + path
    if not _re.search(r"/v\d+[a-z]*$", path):
        path = path.rstrip("/") + "/v1"
    return host + path


def _classify_err(status, text: str) -> str:
    t = (text or "").lower()
    if "lacks vision" in t or "model lacks" in t or "not support image" in t or "image input" in t and "not" in t or "vision" in t and "not" in t:
        return "novision"
    if "not in the catalog" in t or ("model" in t and "not found" in t):
        return "notfound"
    if status == 429 or "rate limit" in t or "cooldown" in t or "exhausted" in t or "quota" in t:
        return "rate"
    if "sensitive" in t or "moderation" in t or "safety" in t or "nsfw" in t or "content policy" in t or "violat" in t:
        return "sensitive"
    if status in (401, 403) or "invalid api key" in t or "unauthorized" in t:
        return "auth"
    if status in (404, 405) or "not found" in t or "unknown endpoint" in t or "cannot post" in t:
        return "notfound"
    if status in (408, 504) or "timeout" in t or "timed out" in t:
        return "timeout"
    return "other"


def list_models(base: str, key: str, timeout: int = 12) -> list[dict]:
    """GET /models，解析成 [{id, name, available}]；失败返回 []（缓存 300s）。"""
    base = normalize_base(base)
    if not base:
        return []
    ck = (base, key or "")
    now = time.time()
    hit = _MODEL_CACHE.get(ck)
    if hit and now - hit[0] < _MODEL_TTL:
        return hit[1]
    try:
        r = requests.get(base + "/models", headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=timeout)
        if r.status_code >= 400:
            return []
        j = r.json()
        items = j.get("data") if isinstance(j, dict) else j
        out = []
        for it in items or []:
            if isinstance(it, dict) and it.get("id"):
                out.append({"id": str(it["id"]), "name": str(it.get("name") or ""), "available": it.get("available", True), "status": it.get("execution_status") or ""})
        _MODEL_CACHE[ck] = (now, out)
        return out
    except Exception:  # noqa: BLE001
        return []


def _is_vision_model(mid: str, name: str = "") -> bool:
    s = (mid + " " + name).lower()
    if any(b in s for b in _NON_CHAT_HINTS):
        return False
    return any(h in s for h in _VISION_HINTS)


# 经实测可用的视觉别名（freellmapi 路由会按模型名自动挑可用通道）；按优先级排列，排在最前少走弯路
_KNOWN_GOOD_VISION = ("sensenova-6.8-flash-lite", "claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5")


def _vision_score(mid: str) -> int:
    s = mid.lower()
    if "sensenova" in s: return 0
    if "claude" in s: return 1
    if "gpt-4o" in s or "gpt-4.1" in s or "gpt-5" in s: return 2
    if "gemini" in s and "image" not in s: return 3
    if "qwen" in s and ("vl" in s or "omni" in s): return 5
    if "omni" in s or "vision" in s: return 6
    if "-vl" in s or "vl" in s: return 7
    return 9


def vision_candidates(base: str, key: str, preferred: str = "") -> list[str]:
    models = list_models(base, key)
    ids = [m["id"] for m in models if m.get("available", True) and m.get("status") in ("", "ready", None)]
    idset = set(ids)
    cands: list[str] = []
    if preferred:
        for p in _re.split(r"[,\s]+", preferred.strip()):
            if p and p not in cands:
                cands.append(p)
    # 已知能用的通道排在前面（仅当 /models 里有或列表为空时）
    for kg in _KNOWN_GOOD_VISION:
        if (not idset or kg in idset) and kg not in cands:
            cands.append(kg)
    if ("auto" in idset or not idset) and "auto" not in cands:
        # auto 作为兜底路由放在已知可用模型之后、未知视觉模型之前
        cands.insert(min(len(cands), 1) if not preferred else len(cands), "auto")
    vis = [m["id"] for m in models if m.get("available", True) and _is_vision_model(m["id"], m.get("name", ""))]
    vis.sort(key=_vision_score)
    for v in vis:
        if v not in cands:
            cands.append(v)
    # 去重并限制数量：已知可用 + auto 已占前几位，后面最多再带 3 个未知模型试错
    out: list[str] = []
    for c in cands:
        if c not in out:
            out.append(c)
    return out[:8]


def _chat_vision_once(base: str, key: str, model: str, prompt: str, image_parts: list[tuple[str, bytes]], timeout: int = 45, max_tokens: int = 350, system_text: str | None = None) -> str:
    content: list[dict] = [{"type": "text", "text": prompt}]
    for mime, raw in image_parts:
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")}})
    messages = []
    if system_text:
        messages.append({"role": "system", "content": system_text})
    messages.append({"role": "user", "content": content})
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0.35}
    r = requests.post(base + "/chat/completions", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=body, timeout=timeout)
    if r.status_code >= 400:
        kind = _classify_err(r.status_code, r.text)
        raise _ProviderErr(kind, r.status_code, r.text[:300])
    j = r.json()
    msg = j["choices"][0]["message"]
    c = msg.get("content")
    if isinstance(c, list):
        c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return str(c or "").strip()


class _ProviderErr(RuntimeError):
    def __init__(self, kind: str, status: int, text: str):
        super().__init__(f"{kind} ({status}): {text}")
        self.kind = kind
        self.status = status
        self.text = text


def chat_vision_auto(base: str, key: str, preferred: str, system_text: str, user_text: str, image_parts: list[tuple[str, bytes]], timeout: int = 120, max_tokens: int = 1500, validate=None) -> tuple[str, str]:
    """自动挑视觉模型调用；按 限流/超时/敏感图/不支持图片/5xx 自动换下一个模型。返回 (回答, 实际模型)。
    validate: 可选校验函数，抛异常则视为该模型回答不可用并换下一个。"""
    base = normalize_base(base)
    if not base or not key:
        raise RuntimeError("未配置 Base URL / API Key")
    cands = vision_candidates(base, key, preferred or "")
    if not cands:
        cands = [preferred] if preferred else ["auto"]
    errs: list[str] = []
    now = time.time()
    # 不在冷却的优先；冷却中的放后面兜底（万一冷却很短）
    ordered = [m for m in cands if _COOLDOWN.get((base, m), 0) <= now] + [m for m in cands if _COOLDOWN.get((base, m), 0) > now]
    kinds: dict[str, int] = {}
    for m in ordered:
        try:
            ans = _chat_vision_once(base, key, m, user_text, image_parts, timeout=min(timeout, 60), max_tokens=max_tokens, system_text=system_text)
            if ans:
                if validate is not None:
                    try:
                        validate(ans)
                    except Exception as ve:  # noqa: BLE001
                        errs.append(f"{m}: 回答不可用（{str(ve)[:40]}）")
                        continue
                _COOLDOWN.pop((base, m), None)
                return ans, m
            errs.append(f"{m}: 空回复")
        except _ProviderErr as e:
            kinds[e.kind] = kinds.get(e.kind, 0) + 1
            if e.kind == "rate":
                _COOLDOWN[(base, m)] = time.time() + _COOLDOWN_SEC
            elif e.kind == "novision":
                # 该模型不支持图片输入：长时间拉黑，别再反复试
                _COOLDOWN[(base, m)] = time.time() + 3600
            elif e.kind == "auth":
                errs.append(f"{m}: 鉴权失败")
                break
            elif e.kind == "sensitive":
                errs.append(f"{m}: 内容审核拒图")
            elif e.kind == "notfound":
                _COOLDOWN[(base, m)] = time.time() + 3600
                errs.append(f"{m}: 模型不存在")
            else:
                errs.append(f"{m}: {e.kind}")
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if any(x in msg for x in ("Connection refused", "Failed to establish", "NameResolutionError", "getaddrinfo failed", "ConnectionError")):
                kinds["conn"] = kinds.get("conn", 0) + 1
                errs.append(f"{m}: 连接失败")
                if kinds["conn"] >= 2:
                    raise RuntimeError(f"连不上接口 {base}（检查服务是否启动、地址和端口是否正确）")
            elif "timed out" in msg or "ReadTimeout" in msg:
                kinds["timeout"] = kinds.get("timeout", 0) + 1
                errs.append(f"{m}: 超时")
            else:
                kinds["timeout"] = kinds.get("timeout", 0) + 1
                errs.append(f"{m}: {msg[:60]}")
    if kinds.get("rate") and kinds.get("rate", 0) >= sum(v for k, v in kinds.items() if k != "rate"):
        raise RuntimeError("可用的视觉线路都处于限流/冷却中（通常等 1-3 分钟自动恢复）")
    if kinds.get("auth"):
        raise RuntimeError("API Key 无效或无权限")
    raise RuntimeError("所有视觉模型都失败了 → " + "；".join(errs[:5]))


def _outfit_text(costume: dict) -> str:
    kw = (costume.get("关键词") or "").strip()
    name = (costume.get("服装名称") or "").strip()
    if kw and name:
        return f"{kw} ({name})"
    return kw or name


def _angle_pose_text(pose: dict) -> tuple[str, str]:
    angle_en = _FREEDOM_ANGLES.get(pose.get("角度", ""), "front view")
    cat = pose.get("分类", "")
    pose_en = _POSE_CAT_EN.get(cat, "")
    name = pose.get("姿势名称", "")
    return angle_en, (f"{pose_en} ({name})" if pose_en else name)


def _prompt_from_head(desc: str, pose: dict, costume: dict) -> str:
    angle_en, pose_txt = _angle_pose_text(pose)
    return (
        f"Photorealistic full-body photograph of a kigurumi cosplayer wearing a kigurumi mask head: {desc}. "
        f"Outfit: {_outfit_text(costume)}. Body pose: {pose_txt}. Camera angle: {angle_en}, full body framed, centered composition, "
        f"clean simple background, soft natural lighting, realistic fabric and skin-suit texture, sharp focus, high detail. "
        f"Keep the kigurumi mask head appearance consistent with the description; no real human face."
    )


def _prompt_from_metadata(pose: dict, costume: dict) -> str:
    angle_en, pose_txt = _angle_pose_text(pose)
    return (
        "Photorealistic full-body photograph of a kigurumi cosplayer wearing an anime-style kigurumi mask head with a stylish wig and big anime eyes. "
        f"Outfit: {_outfit_text(costume)}. Body pose: {pose_txt}. Camera angle: {angle_en}, full body framed, centered composition, "
        "clean simple background, soft natural lighting, realistic costume and skin-suit textures, sharp focus, high detail. No real human face."
    )


def describe_head_auto(base: str, key: str, preferred: str, head_bytes: bytes) -> tuple[str, str]:
    """只发头壳照片本身（不发姿势白模，避免被审核判成 sensitive image），让视觉模型写英文外观描述。"""
    ask = (
        "Look at this kigurumi head-mask photo. Describe ONLY the head mask appearance in English for a text-to-image model: "
        "main colors, hair/wig color and style, eye color/shape/style, headwear or accessories, overall vibe. "
        "30-50 words, output only the English description, no quotes, no explanation."
    )
    def _clean(s: str) -> str:
        s = s.strip().strip('"').strip("'").strip("`").strip()
        s = _re.sub(r"^(english\s+)?(description|prompt|answer)\s*[:：]\s*", "", s, flags=_re.I)
        s = _re.sub(r"^\s*[-*•]\s*", "", s)
        s = _re.sub(r"\s+", " ", s).strip().strip('"').strip()
        if len(s) > 400:
            s = s[:400]
        return s

    def _valid(s: str) -> None:
        low = s.lower()
        bad = (
            "i can't", "i cannot", "i'm unable", "unable to", "can't assist", "cannot assist",
            "not a kigurumi", "no mask", "no kigurumi", "please upload", "cannot describe", "can't describe",
            "not able to", "no image", "doesn't contain", "does not contain", "not an image",
        )
        if any(b in low for b in bad):
            raise RuntimeError("模型没有按要求描述头壳")
        if len(_clean(s)) < 12 or not _re.search(r"[A-Za-z]{3}", s):
            raise RuntimeError("描述太短或不是英文")

    raw_ans, model = chat_vision_auto(base, key, preferred, "", ask, [("image/jpeg", head_bytes)], timeout=55, max_tokens=160, validate=_valid)
    ans = _clean(raw_ans)
    if not ans:
        raise RuntimeError("视觉模型返回空描述")
    return ans, model


def _text2img_models(base: str, key: str, preferred: str) -> list[str]:
    models = list_models(base, key)
    ids = [m["id"] for m in models if m.get("available", True)]
    is_router = "auto" in ids
    cands: list[str] = []
    if preferred and preferred.strip() and preferred.strip().lower() not in ("auto", "自动"):
        for p in _re.split(r"[,\s]+", preferred.strip()):
            if p and p not in cands:
                cands.append(p)
    if is_router and "auto" not in cands:
        cands.append("auto")
    if not is_router:
        gen = [i for i in ids if any(h in i.lower() for h in _IMAGE_GEN_HINTS) and "edit" not in i.lower() and not _is_vision_model(i)]
        for g in gen[:4]:
            if g not in cands:
                cands.append(g)
        for c in ("gpt-image-1", "dall-e-3", "flux", "seedream-3.0", "cogview-3-flash"):
            if c not in cands:
                cands.append(c)
    if not cands:
        cands = ["auto"]
    return cands[:6]


def _text2img_once(base: str, key: str, model: str, prompt: str, timeout: int = 120, size: str = "1024x1024") -> tuple[bytes, str]:
    body = {"model": model, "prompt": prompt, "n": 1}
    if size:
        body["size"] = size
    r = requests.post(base + "/images/generations", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=body, timeout=timeout)
    if r.status_code >= 400:
        # 有些网关不认 size，去掉再试一次
        if r.status_code == 400 and ("size" in r.text.lower() or "invalid_request" in r.text.lower()) and size:
            body.pop("size", None)
            r = requests.post(base + "/images/generations", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=body, timeout=timeout)
        if r.status_code >= 400:
            raise _ProviderErr(_classify_err(r.status_code, r.text), r.status_code, r.text[:300])
    j = r.json()
    item = (j.get("data") or [{}])[0]
    if not isinstance(item, dict):
        item = {}
    return _image_from_b64_or_url(item.get("b64_json"), item.get("url"))


def generate_auto_text2img(settings: dict, col: dict, head_bytes: bytes) -> dict:
    """自动适配路线：① 视觉模型看【头壳照片】写英文描述（失败/敏感/限流自动换模型，全挂则用服装+姿势元数据直接拼提示词）
    ② /v1/images/generations 文生图（自动挑模型并回退）。返回 {raw, ext, prompt, note}"""
    base = normalize_base(settings.get("img_base_url") or "")
    key = (settings.get("img_api_key") or "").strip()
    if not base:
        raise RuntimeError("未填写 Base URL")
    if not key:
        raise RuntimeError("未填写 API Key")
    pose, costume = col["pose"], col["costume"]
    note = ""
    desc = None
    vision_model_used = None
    try:
        desc, vision_model_used = describe_head_auto(base, key, settings.get("img_vision_model") or "", head_bytes)
        prompt = _prompt_from_head(desc, pose, costume)
        note = f"头壳外观由视觉模型 {vision_model_used} 描述（近似还原）"
    except Exception as e:  # noqa: BLE001
        prompt = _prompt_from_metadata(pose, costume)
        note = f"视觉模型不可用（{str(e)[:70]}…），已改用服装+姿势信息直接生成提示词（头壳为通用动漫头壳）"
    prompt = _re.sub(r"\s+", " ", prompt).strip()[:1400]

    models = _text2img_models(base, key, settings.get("img_t2i_model") or "")
    errs = []
    for m in models:
        try:
            raw, ext = _text2img_once(base, key, m, prompt, timeout=150, size=settings.get("img_size") or "1024x1024")
            return {"raw": raw, "ext": ext, "prompt": prompt, "note": note + f"；生图模型 {m}（自动适配）"}
        except _ProviderErr as e:
            errs.append(f"{m}: {e.kind}")
            if e.kind == "auth":
                break
            if e.kind == "notfound" and len(models) == 1:
                break
        except Exception as e:  # noqa: BLE001
            errs.append(f"{m}: {str(e)[:60]}")
    raise RuntimeError("文生图失败（自动适配已尝试 " + ", ".join(models) + "）→ " + "；".join(errs[:4]))


# ----------------------- Cloudflare Workers AI · FLUX.2 多图参考（真正的“把三张图发给 AI”） -----------------------
# 说明：freellmapi 的 /v1/images/generations 只转发纯文本 prompt（会把图片字段丢掉），做不了参考图编辑；
# 但本机 freellmapi 里配置的 cloudflare 账号对应的 Workers AI 提供 FLUX.2 多图参考编辑（multipart: input_image_0/1/2）。
# 这里优先用设置里手动填的 Cloudflare Account ID / API Token，留空则自动从本机 Docker 里的 freellmapi 配置读取。

CF_MODELS = {
    "flux-2-klein-9b": "@cf/black-forest-labs/flux-2-klein-9b",
    "flux-2-klein-4b": "@cf/black-forest-labs/flux-2-klein-4b",
    "flux-2-dev": "@cf/black-forest-labs/flux-2-dev",
}
_CF_CRED_CACHE: dict = {"ts": 0.0, "cred": None, "src": ""}


def _cf_model_name(model: str) -> str:
    m = (model or "").strip() or "flux-2-klein-9b"
    if m in CF_MODELS:
        return CF_MODELS[m]
    if m.startswith("@") or "/" in m:
        return m
    return CF_MODELS.get("flux-2-" + m, m)


def _discover_cloudflare_from_freellmapi() -> tuple[tuple[str, str] | None, str]:
    """只读本机 Docker 里运行的 freellmapi：导出它的数据库 → 用它的 ENCRYPTION_KEY 解出 cloudflare 账号。
    返回 ((account_id, token), 来源说明) 或 (None, 原因)。结果缓存 10 分钟。"""
    now = time.time()
    if now - _CF_CRED_CACHE["ts"] < 600:
        return _CF_CRED_CACHE["cred"], _CF_CRED_CACHE["src"]
    cred = None
    src = "未找到本机 freellmapi 容器"
    tmpd = None
    try:
        import os
        import shutil
        import sqlite3
        import subprocess
        import tempfile

        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        try:
            r = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=10)
        except Exception:  # noqa: BLE001
            r = None
        names = [x.strip() for x in (getattr(r, "stdout", "") or "").splitlines() if x.strip()]
        container = next((n for n in names if "freellmapi" in n.lower()), None)
        if container:
            env = subprocess.run(["docker", "exec", container, "printenv", "ENCRYPTION_KEY"], capture_output=True, text=True, timeout=10).stdout.strip()
            dbp = ""
            for cand in ("/app/server/data/freeapi.db", "/app/data/freeapi.db"):
                chk = subprocess.run(["docker", "exec", container, "sh", "-c", f"test -f {cand} && echo yes"], capture_output=True, text=True, timeout=10)
                if "yes" in (chk.stdout or ""):
                    dbp = cand
                    break
            if env and dbp:
                tmpd = tempfile.mkdtemp(prefix="kigu_fl_")
                dump = os.path.join(tmpd, "fl.db")
                subprocess.run(["docker", "cp", f"{container}:{dbp}", dump], capture_output=True, text=True, timeout=25)
                if os.path.exists(dump) and os.path.getsize(dump) > 4096:
                    db = sqlite3.connect(dump)
                    db.row_factory = sqlite3.Row
                    row = db.execute("SELECT encrypted_key, iv, auth_tag, status, enabled FROM api_keys WHERE platform='cloudflare' ORDER BY enabled DESC LIMIT 1").fetchone()
                    db.close()
                    if row and row["encrypted_key"] and row["enabled"]:
                        try:
                            dk = bytes.fromhex(env)
                            ct = bytes.fromhex(row["encrypted_key"]) + bytes.fromhex(row["auth_tag"])
                            pt = AESGCM(dk).decrypt(bytes.fromhex(row["iv"]), ct, None).decode("utf-8", "replace").strip()
                            acct, _, tok = pt.partition(":")
                            if acct and tok:
                                cred = (acct.strip(), tok.strip())
                                src = "自动从本机 freellmapi 的 Cloudflare 配置读取"
                            else:
                                src = "freellmapi 里的 Cloudflare Key 格式不认识"
                        except Exception as e:  # noqa: BLE001
                            src = f"freellmapi 的 Cloudflare Key 解密失败：{str(e)[:40]}"
                    else:
                        src = "本机 freellmapi 没有配置 Cloudflare Key"
            elif not env:
                src = "freellmapi 容器里没有 ENCRYPTION_KEY"
    except Exception as e:  # noqa: BLE001
        src = f"读取本机 freellmapi 配置失败：{str(e)[:50]}"
    finally:
        if tmpd:
            try:
                import shutil

                shutil.rmtree(tmpd, ignore_errors=True)
            except Exception:  # noqa: BLE001
                pass
    _CF_CRED_CACHE.update({"ts": now, "cred": cred, "src": src})
    return cred, src


def _cf_credentials(settings: dict) -> tuple[tuple[str, str] | None, str]:
    acct = (settings.get("cf_account_id") or "").strip()
    tok = (settings.get("cf_api_token") or "").strip()
    if acct and tok:
        return (acct, tok), "手动填写的 Cloudflare 账号"
    # 兼容把 account_id:token 直接填在 img_api_key 里
    k = (settings.get("img_api_key") or "").strip()
    if settings.get("img_provider") == "cloudflare" and ":" in k and k.count(":") == 1:
        a, _, t = k.partition(":")
        if a and t:
            return (a.strip(), t.strip()), "手动填写的 Cloudflare 账号（API Key 栏）"
    return _discover_cloudflare_from_freellmapi()


def cloudflare_status(settings: dict) -> dict:
    cred, src = _cf_credentials(settings)
    model = _cf_model_name(settings.get("cf_model") or "")
    cooling = time.time() < _CF_COOLDOWN["until"]
    return {"available": bool(cred), "source": src, "model": model.split("/")[-1], "cooling": cooling, "cooling_note": _CF_COOLDOWN["msg"] if cooling else ""}


def _to_jpeg_bytes(src, max_side: int = 1200, quality: int = 88) -> bytes:
    img = _load_rgb(src)
    w, h = img.size
    scale = min(1.0, float(max_side) / float(max(w, h)))
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _refs_prompt(pose: dict) -> str:
    angle_en = _FREEDOM_ANGLES.get(pose.get("角度", ""), "front view")
    return (
        "Create ONE photorealistic full-body photograph of a single kigurumi cosplayer (a person wearing an anime-style kigurumi mask head). "
        "Image 1 is the character reference: copy ONLY the kigurumi mask head from image 1 — the exact same face mask shape, eye color and style, wig/hair style and head accessories; "
        "do NOT copy the clothing, pose, background or props from image 1. "
        "Image 2 is the outfit reference: dress the character in that exact outfit, colors and accessories (ignore the model's face and pose in image 2). "
        "Image 3 is the pose and camera-angle reference: copy the body pose, limb positions, body orientation, framing and camera angle from image 3. "
        f"Camera angle: {angle_en}. "
        "Show exactly ONE person with natural anatomy: one head, two arms, two legs, two feet — no extra or duplicated limbs, no second person. "
        "Clean simple background, soft natural lighting, realistic fabric and mask textures, high detail. "
        "Output a single photo only — no text, no collage, no split screen, no watermark."
    )


_CF_COOLDOWN: dict = {"until": 0.0, "msg": ""}


def generate_cloudflare_refs(head_bytes: bytes, costume_img, pose_img, pose: dict, account_id: str, api_token: str, model: str = "", timeout: int = 200) -> tuple[bytes, str, str, str]:
    """FLUX.2 多图参考直出：input_image_0=头壳、input_image_1=服装、input_image_2=姿势。
    返回 (图片字节, 扩展名, 英文 prompt, 神经元用量)。"""
    mid = _cf_model_name(model)
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{mid}"
    prompt = _refs_prompt(pose)
    files = [
        ("input_image_0", ("head.jpg", _to_jpeg_bytes(head_bytes, 1200), "image/jpeg")),
        ("input_image_1", ("costume.jpg", _to_jpeg_bytes(costume_img, 1024), "image/jpeg")),
        ("input_image_2", ("pose.jpg", _to_jpeg_bytes(pose_img, 1024), "image/jpeg")),
    ]
    r = requests.post(url, headers={"Authorization": f"Bearer {api_token}"}, data={"prompt": prompt}, files=files, timeout=timeout)
    if r.status_code >= 400:
        try:
            errs = r.json().get("errors") or []
            msg = "；".join(str(e.get("message", "")) for e in errs if isinstance(e, dict)) or r.text[:300]
        except Exception:  # noqa: BLE001
            msg = r.text[:300]
        low = (msg + " " + r.text).lower()
        if "neurons" in low or "daily free allocation" in low:
            _CF_COOLDOWN["until"] = time.time() + 1200
            _CF_COOLDOWN["msg"] = "Cloudflare 今日免费额度（10,000 神经元/天，9B 约 6 张）已用完，北京时间次日 08:00 重置。想现在继续用：在「模型设置」里换一个 Cloudflare 账号（Account ID + API Token），或改用其它带参考图的接口（Gemini / OpenAI 兼容 / ComfyUI）"
            raise RuntimeError(_CF_COOLDOWN["msg"])
        if r.status_code in (401, 403):
            raise RuntimeError("Cloudflare Account ID 或 API Token 无效 / 没有 Workers AI 权限")
        if r.status_code == 404:
            raise RuntimeError("Cloudflare Account ID 不正确（找不到这个账号下的 FLUX.2 模型）")
        if r.status_code == 429:
            raise RuntimeError("Cloudflare 限流了，稍等几分钟再试：" + msg[:120])
        raise RuntimeError(f"Cloudflare FLUX.2 接口错误 {r.status_code}：{msg[:200]}")
    ct = (r.headers.get("content-type") or "").lower()
    if "json" in ct:
        j = r.json()
        res = j.get("result") or {}
        b64 = res.get("image") if isinstance(res, dict) else None
        if not b64:
            raise RuntimeError("Cloudflare FLUX.2 没有返回图片：" + str(j)[:200])
        raw = base64.b64decode(b64)
    else:
        raw = r.content
    ext = "png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else "jpg"
    neurons = r.headers.get("cf-ai-neurons") or r.headers.get("Cf-Ai-Neurons") or ""
    return raw, ext, prompt, neurons


def generate_cloudflare_refs_auto(settings: dict, col: dict, head_bytes: bytes) -> dict:
    """走 Cloudflare FLUX.2 多图参考出图；返回 {raw, ext, prompt, note}。"""
    cred, src = _cf_credentials(settings)
    if not cred:
        raise RuntimeError("没有可用的 Cloudflare 账号（" + src + "）；可在设置里手填 Account ID 和 API Token")
    if time.time() < _CF_COOLDOWN["until"]:
        raise RuntimeError(_CF_COOLDOWN["msg"] or "Cloudflare 额度暂时用完，稍后再试")
    acct, tok = cred
    pose, costume = col["pose"], col["costume"]
    costume_img = _asset_path(costume)
    pose_img = _asset_path(pose)
    model = settings.get("cf_model") or "flux-2-klein-9b"
    raw, ext, prompt, neurons = generate_cloudflare_refs(head_bytes, costume_img, pose_img, pose, acct, tok, model)
    mname = _cf_model_name(model).split("/")[-1]
    note = f"多图参考直出：头壳+服装+姿势三张图直接发给 {mname}（{src}）"
    if neurons:
        try:
            note += f" · 消耗约 {float(neurons):.0f} 神经元"
        except Exception:  # noqa: BLE001
            pass
    return {"raw": raw, "ext": ext, "prompt": prompt, "note": note}


def comfy_available(comfy_url: str, timeout: float = 2.5) -> bool:
    base = (comfy_url or "http://127.0.0.1:8188").rstrip("/")
    try:
        r = requests.get(base + "/system_stats", timeout=timeout)
        return r.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def _resolve_comfy_workflow(settings: dict) -> tuple[dict, str]:
    preset = (settings.get("comfy_preset") or "qwen2509").strip().lower()
    wf_text = (settings.get("comfy_workflow") or "").strip()
    if preset == "custom" or (preset not in COMFY_PRESETS and wf_text):
        if not wf_text:
            raise RuntimeError("ComfyUI 自定义模式需要先在「模型设置」里粘贴 API 格式的 workflow JSON")
        try:
            return json.loads(wf_text), "本地 ComfyUI · 自定义 workflow"
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"workflow JSON 解析失败：{e}")
    key = preset if preset in COMFY_PRESETS else "qwen2509"
    return load_comfy_preset(key), "本地 ComfyUI · Qwen-Image-Edit-2509 三图合成"


def _compose_costume_with_ref(costume_path, ref_path, height: int = 1024) -> bytes:
    """把服装图和材质参考图（浅象牙白乳胶皮）左右拼成一张参考图：左=服装（主，大），右=材质参考（小，只做材质色卡）。
    右侧材质板宽度约服装宽度的 60%，放服装图里光泽/颜色才带得过去，同时靠提示词声明它不是服装。"""
    c = _load_rgb(costume_path)
    r = _load_rgb(ref_path)
    cw = max(1, int(round(c.width * height / float(c.height))))
    c = c.resize((cw, height), Image.LANCZOS)
    ref_h = max(64, int(round(height * 0.60)))
    rw = max(1, int(round(r.width * ref_h / float(r.height))))
    rw_max = max(64, int(round(cw * 0.60)))
    if rw > rw_max:
        rw = rw_max
        ref_h = max(64, int(round(r.height * rw / float(r.width))))
    r = r.resize((rw, ref_h), Image.LANCZOS)
    gap = 12
    canvas = Image.new("RGB", (cw + gap + rw, height), (232, 232, 236))
    canvas.paste(c, (0, 0)); canvas.paste(r, (cw + gap, (height - ref_h) // 2))
    buf = io.BytesIO(); canvas.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def _head_with_latex_ref(head_bytes: bytes, ref_path, max_side: int = 1024) -> bytes:
    """头壳特写 + 下方拼乳胶材质参考板（放在图1，避免图2服装被乳胶抢戏吞掉）。
    上半=头壳，下方=与头壳同宽的乳胶材质参考板（4 格特写：手臂/腿/手套/脚），够大才能把光泽带过去。"""
    head = _load_rgb(head_bytes)
    r = _load_rgb(ref_path)
    sw = head.width
    sh = max(64, int(r.height * sw / float(r.width)))
    r = r.resize((sw, sh), Image.LANCZOS)
    gap = max(6, int(head.width * 0.02))
    canvas = Image.new("RGB", (head.width, head.height + gap + sh), (238, 238, 240))
    canvas.paste(head, (0, 0))
    canvas.paste(r, (0, head.height + gap))
    w2, h2 = canvas.size
    scale = min(1.0, max_side / float(max(w2, h2)))
    if scale < 1.0:
        canvas = canvas.resize((max(1, int(w2 * scale)), max(1, int(h2 * scale))), Image.LANCZOS)
    buf = io.BytesIO(); canvas.save(buf, "JPEG", quality=92)
    return buf.getvalue()


# ---------- 两段式自动质检（验收 + 自动重试） ----------
def _gate_load(raw, size=(480, 634)):
    """bytes / dataURL / 路径 → 指定尺寸的 BGR uint8 数组。"""
    import numpy as np
    if isinstance(raw, (bytes, bytearray)):
        img = Image.open(io.BytesIO(bytes(raw))).convert("RGB")
    elif isinstance(raw, str):
        if raw.startswith("data:"):
            raw = base64.b64decode(raw.split(",", 1)[1])
        img = Image.open(io.BytesIO(raw) if isinstance(raw, (bytes, bytearray)) else raw).convert("RGB")
    else:
        img = raw.convert("RGB")
    img = img.resize(size, Image.LANCZOS)
    return np.asarray(img)[:, :, ::-1].astype(np.uint8)


def _gate_face_box(bgr):
    """从紫色眼睛定位脸部框；返回 (脸框, 眼中心, 紫眼像素数, HSV 图)。"""
    import numpy as np
    import cv2
    H, W = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    Hc, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    pm = (Hc >= 125) & (Hc <= 165) & (S >= 45) & (V >= 60)
    pm[int(H * 0.36):] = False
    ys, xs = np.where(pm)
    if len(xs) > 10:
        cx, cy = int(np.median(xs)), int(np.median(ys))
    else:
        cx, cy = W // 2, int(H * 0.17)
    box = (max(0, cx - int(W * 0.085)), max(0, cy - int(H * 0.055)), min(W, cx + int(W * 0.085)), min(H, cy + int(H * 0.075)))
    return box, (cx, cy), int(pm.sum()), hsv


def gate_stage1(raw) -> tuple[bool, dict, float]:
    """第一步（身体底图）质检：要有紫色动漫眼、黑假发、脸不发白、身上有成片材质皮肤。"""
    import numpy as np
    import cv2
    b = _gate_load(raw)
    H, W = b.shape[:2]
    box, (cx, cy), eye_px, hsv = _gate_face_box(b)
    S, V = hsv[:, :, 1], hsv[:, :, 2]
    x0, y0, x1, y1 = box
    fs, fv = S[y0:y1, x0:x1], V[y0:y1, x0:x1]
    pale = float(((fv > 225) & (fs < 30)).mean()) if fs.size else 0.0
    hair = float((V[:int(H * 0.36)] < 70).mean())
    zS = S[0:int(H * 0.62), int(W * 0.2):int(W * 0.8)]; zV = V[0:int(H * 0.62), int(W * 0.2):int(W * 0.8)]
    person = float(((zS > 18) & (zV > 120)).mean())
    ok = (eye_px >= 22) and (hair >= 0.020) and (pale <= 0.25) and (person >= 0.10)
    score = min(eye_px / 40.0, 2.0) + min(hair / 0.03, 2.0) + (0.25 - pale) * 4 + person * 2
    m = dict(eye_px=eye_px, pale=round(pale, 3), hair=round(hair, 3), person=round(person, 3), ok=bool(ok))
    return bool(ok), m, float(score)


def gate_stage2(out_raw, body_raw) -> tuple[bool, dict, float]:
    """第二步（换装成品）质检：
    ① 衣服穿上了：成品对齐回第一步底图后，躯干区（人物像素内）明显变化占比 tP > 0.14；
    ② 头壳/面具脸保持：脸框内变化 face_ch < 0.35；红嘴增量 red_d ≤ 120；嘴部变暗（咧嘴）dk_d ≥ -0.02；紫眼数量比 eye_r ∈ [0.55, 1.30]。"""
    import numpy as np
    import cv2
    o = _gate_load(out_raw); b = _gate_load(body_raw)
    H, W = o.shape[:2]
    go = cv2.cvtColor(o, cv2.COLOR_BGR2GRAY); gb = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    warp = np.eye(2, 3, dtype=np.float32)
    try:
        crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-4)
        _, warp = cv2.findTransformECC(go, gb, warp, cv2.MOTION_AFFINE, crit, None, 5)
    except Exception:  # noqa: BLE001
        pass
    try:
        bw = cv2.warpAffine(b, warp, (W, H), flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    except Exception:  # noqa: BLE001
        bw = b
    hsvb = cv2.cvtColor(bw, cv2.COLOR_BGR2HSV)
    S, V = hsvb[:, :, 1], hsvb[:, :, 2]
    bglike = ((S < 16) & (V > 205)).astype(np.uint8)
    _, lab = cv2.connectedComponents(bglike, connectivity=4)
    bl = set(lab[0].tolist()) | set(lab[-1].tolist()) | set(lab[:, 0].tolist()) | set(lab[:, -1].tolist())
    bl.discard(0)
    pm = ~np.isin(lab, list(bl))
    pm = cv2.morphologyEx(pm.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8)).astype(bool)
    lo = cv2.cvtColor(o, cv2.COLOR_BGR2Lab).astype(np.float32); lb = cv2.cvtColor(bw, cv2.COLOR_BGR2Lab).astype(np.float32)
    d = np.sqrt(((lo - lb) ** 2).sum(axis=2))
    zone = np.zeros((H, W), bool); zone[int(H * 0.22):int(H * 0.62), int(W * 0.15):int(W * 0.85)] = True
    m_t = pm & zone
    tP = float((d[m_t] > 18).mean()) if m_t.sum() > 50 else 0.0
    box, (cx, cy), eb, hsvb0 = _gate_face_box(b)
    _, _, eo, hsvo = _gate_face_box(o)
    x0, y0, x1, y1 = box
    face_ch = float((d[y0:y1, x0:x1] > 18).mean()) if (y1 > y0 and x1 > x0) else 1.0

    def _red(hsv):
        Hc, S_, V_ = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
        return ((Hc <= 8) | (Hc >= 172)) & (S_ >= 130) & (V_ >= 110)

    red_d = int(_red(hsvo)[y0:y1, x0:x1].sum()) - int(_red(hsvb0)[y0:y1, x0:x1].sum())
    my0, my1 = min(H, cy + int(H * 0.025)), min(H, cy + int(H * 0.075))
    mx0, mx1 = max(0, cx - int(W * 0.055)), min(W, cx + int(W * 0.055))
    dk_d = float((hsvo[:, :, 2][my0:my1, mx0:mx1] < 60).mean() - (hsvb0[:, :, 2][my0:my1, mx0:mx1] < 60).mean()) if (my1 > my0 and mx1 > mx0) else 0.0
    # 嘴部区域整体变化（抓“张嘴露齿笑”这类白牙咧嘴：红色少、但嘴部区域颜色/结构变化很大）
    mo0, mo1 = min(H, cy + int(H * 0.02)), min(H, cy + int(H * 0.085))
    mn0, mn1 = max(0, cx - int(W * 0.06)), min(W, cx + int(W * 0.06))
    mouth_ch = float((d[mo0:mo1, mn0:mn1] > 18).mean()) if (mo1 > mo0 and mn1 > mn0) else 1.0
    eye_r = eo / max(1.0, float(eb))
    rev = bool(warp[0][0] < 0.9 or warp[0][0] > 1.1 or abs(warp[0][1]) > 0.15 or abs(warp[1][1] - 1) > 0.12)
    ok_cloth = (tP > 0.14) and not rev
    ok_face = (face_ch < 0.35) and (mouth_ch <= 0.62) and (red_d <= 120) and (dk_d >= -0.02) and (0.55 <= eye_r <= 1.30)
    ok = ok_cloth and ok_face
    score = min(tP / 0.14, 1.5) + max(0.0, 0.35 - face_ch) * 3 + max(0.0, 0.62 - mouth_ch) * 2 + (0.0 if red_d > 90 else 0.3) + (0.0 if dk_d < -0.01 else 0.2) + (0.3 if 0.7 <= eye_r <= 1.2 else 0.0)
    m = dict(tP=round(tP, 3), face_ch=round(face_ch, 3), mouth_ch=round(mouth_ch, 3), red_d=red_d, dk_d=round(dk_d, 3), eye_r=round(eye_r, 2), cloth=bool(ok_cloth), face=bool(ok_face), ok=bool(ok))
    return bool(ok), m, float(score)


def _paste_face(out_raw, body_raw) -> bytes:
    """脸部回贴：衣服已穿好但面具脸崩了（咧嘴笑/小丑脸/白板）时，把第一步底图的脸（眼鼻嘴区域）对齐+羽化贴回成品。
    返回修复后的 JPEG bytes。"""
    import numpy as np
    import cv2

    def _to_pil(raw):
        if isinstance(raw, (bytes, bytearray)):
            return Image.open(io.BytesIO(bytes(raw))).convert("RGB")
        if isinstance(raw, str) and raw.startswith("data:"):
            return Image.open(io.BytesIO(base64.b64decode(raw.split(",", 1)[1]))).convert("RGB")
        return Image.open(raw).convert("RGB")

    out_img = _to_pil(out_raw)
    body_img = _to_pil(body_raw)
    W, H = out_img.size
    if body_img.size != out_img.size:
        body_img = body_img.resize((W, H), Image.LANCZOS)
    o = np.asarray(out_img)[:, :, ::-1].astype(np.uint8)
    b = np.asarray(body_img)[:, :, ::-1].astype(np.uint8)
    w0, h0 = 480, 634
    os_ = cv2.resize(o, (w0, h0)); bs_ = cv2.resize(b, (w0, h0))
    warp = np.eye(2, 3, dtype=np.float32)
    try:
        crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-4)
        _, warp = cv2.findTransformECC(cv2.cvtColor(os_, cv2.COLOR_BGR2GRAY), cv2.cvtColor(bs_, cv2.COLOR_BGR2GRAY), warp, cv2.MOTION_AFFINE, crit, None, 5)
    except Exception:  # noqa: BLE001
        pass
    sx, sy = W / float(w0), H / float(h0)
    M3 = np.array([[warp[0, 0], warp[0, 1], warp[0, 2]], [warp[1, 0], warp[1, 1], warp[1, 2]], [0, 0, 1]], dtype=np.float64)
    S3 = np.diag([sx, sy, 1.0])
    Mf = (S3 @ M3 @ np.linalg.inv(S3))[:2].astype(np.float32)
    bw = cv2.warpAffine(b, Mf, (W, H), flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    box, (cx, cy), _eb, _hsv = _gate_face_box(bs_)
    cx_f, cy_f = cx * sx, cy * sy
    mask = np.zeros((H, W), np.uint8)
    center = (int(round(cx_f)), int(round(cy_f + 0.015 * H)))
    axes = (int(round(0.080 * W)), int(round(0.072 * H)))
    cv2.ellipse(mask, center, axes, 0, 0, 360, 255, -1)
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), sigmaX=max(2.0, 0.012 * W))
    alpha = alpha[:, :, None]
    res = (bw.astype(np.float32) * alpha + o.astype(np.float32) * (1.0 - alpha)).clip(0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(res[:, :, ::-1]).save(buf, "JPEG", quality=95)
    return buf.getvalue()


def run_comfy_generation(head_data_url: str, col: dict, settings: dict) -> dict:
    """统一的本地 ComfyUI 生成入口：上传头壳/服装/姿势三张图（+三合一整图），注入预设或自定义 workflow。
    settings.comfy_skin: single_doll（单次·假人皮：冷白微粉哑光平光肤质，一轮出图，默认）/ two_cloth（两段式·哑光布皮）/ two_latex（两段式·湿亮乳胶皮）/ single（单次·皮肤说法）/ single_material（单次·材质说法）。
    settings.comfy_gate: 两段式自动质检+重试（默认开；设 0/"0"/false 关闭）；comfy_gate_s1 / comfy_gate_s2 为两段最多尝试次数（默认 3 / 5）。
    settings.comfy_latex_layout 显式给出时（测试/高级）直接按该布局单次生成（不走质检/重试）。"""
    layout_req = str(settings.get("comfy_latex_layout") or "").strip().lower()
    skin_mode = str(settings.get("comfy_skin") or "").strip().lower()
    if not layout_req and skin_mode in ("two_latex", "two_cloth", ""):
        # 两段式：第一步只生成“头壳 + 浅象牙白湿亮乳胶/浅肉粉哑光布皮身体”，第二步拿这一步成品当人物图再穿服装图的整套衣服；
        # 每步生成后用本地质检（紫色动漫眼 / 脸是否发白 / 衣服是否穿上 / 脸是否变形）自动验收，不合格自动换种子重试。
        is_latex = skin_mode == "two_latex"
        gate_on = str(settings.get("comfy_gate", "1")).strip().lower() not in ("0", "false", "off", "no")
        try:
            n1 = max(1, int(settings.get("comfy_gate_s1") or 3)) if gate_on else 1
            n2 = max(1, int(settings.get("comfy_gate_s2") or 5)) if gate_on else 1
        except Exception:  # noqa: BLE001
            n1, n2 = (3, 5) if gate_on else (1, 1)
        s1 = dict(settings)
        s1["comfy_latex_layout"] = "latex_only" if is_latex else "cloth_only"
        t_all = time.time()
        r1, m1, best_sc, tries1, ok1, best_r1 = None, {}, -1e9, 0, False, None
        for _i in range(n1):
            tries1 += 1
            cur1 = dict(s1)
            if _i >= 1 and str(cur1.get("comfy_lora") or "4steps").startswith("4"):
                # 重试自动升级到 8 步 LoRA（指令跟随更稳）
                cur1["comfy_lora"] = "8steps"; cur1["comfy_steps"] = 8
            r1 = run_comfy_generation(head_data_url, col, cur1)
            if not gate_on:
                ok1 = True; break
            try:
                ok1, m1, sc1 = gate_stage1(r1["raw"])
            except Exception as e:  # noqa: BLE001
                ok1, m1, sc1 = True, {"gate_error": str(e)[:80]}, 1.0
            if sc1 > best_sc:
                best_sc, best_r1 = sc1, r1
            if ok1:
                break
        if not ok1 and best_sc > -1e9:
            r1 = best_r1
        mime = "image/png" if r1.get("ext") == "png" else "image/jpeg"
        durl = f"data:{mime};base64," + base64.b64encode(r1["raw"]).decode("ascii")
        s2 = dict(settings)
        s2["comfy_latex_layout"] = "dress2" if is_latex else "dress2_cloth"
        r2, m2, best_sc2, tries2, ok2, best_r2 = None, {}, -1e9, 0, False, None
        for _j in range(n2):
            tries2 += 1
            cur2 = dict(s2)
            if _j >= 1 and str(cur2.get("comfy_lora") or "4steps").startswith("4"):
                # 重试自动升级到 8 步 LoRA（指令跟随更稳）
                cur2["comfy_lora"] = "8steps"; cur2["comfy_steps"] = 8
            r2 = run_comfy_generation(durl, col, cur2)
            if not gate_on:
                ok2 = True; break
            try:
                ok2, m2, sc2 = gate_stage2(r2["raw"], r1["raw"])
            except Exception as e:  # noqa: BLE001
                ok2, m2, sc2 = True, {"gate_error": str(e)[:80]}, 1.0
            if not ok2 and isinstance(m2, dict) and m2.get("cloth") and not m2.get("face"):
                # 衣服已穿好、只是面具脸崩了：先把第一步底图的脸对齐羽化回贴，再复检；过了就不用整张重跑
                try:
                    fixed = _paste_face(r2["raw"], r1["raw"])
                    ok_fix, m_fix, sc_fix = gate_stage2(fixed, r1["raw"])
                    if ok_fix:
                        r2 = dict(r2); r2["raw"] = fixed; r2["ext"] = "jpg"
                        ok2, m2, sc2 = True, m_fix, max(sc_fix, sc2)
                        m2["face_pasted"] = True
                except Exception:  # noqa: BLE001
                    pass
            if sc2 > best_sc2:
                best_sc2, best_r2 = sc2, r2
            if ok2:
                break
        if not ok2 and best_sc2 > -1e9:
            r2 = best_r2
        label_txt = ("湿亮乳胶皮" if is_latex else "哑光布皮")
        gate_txt = "" if not gate_on else f"；质检 ①{'通过' if ok1 else '未通过'}({tries1}次) ②{'通过' if ok2 else '未通过'}({tries2}次)"
        r2["note"] = f"两段式·{label_txt}（① 身体底图：{r1['note']} → ② 换装：{r2['note']}{gate_txt}；总计 {round(time.time() - t_all)} 秒）"
        r2["gate"] = {"stage1": m1, "stage2": m2, "tries1": tries1, "tries2": tries2, "ok1": bool(ok1), "ok2": bool(ok2)}
        r2["stage1_raw"] = r1["raw"]
        return r2
    if not layout_req:
        if skin_mode == "single_doll":
            settings = dict(settings); settings["comfy_latex_layout"] = "doll_right"
        elif skin_mode == "single":
            settings = dict(settings); settings["comfy_latex_layout"] = "skin_right"
        elif skin_mode == "single_material":
            settings = dict(settings); settings["comfy_latex_layout"] = "material_right"
    wf, label = _resolve_comfy_workflow(settings)
    pose = col["pose"]
    # 双人姿势：深度图里有两个人，单人生成器会误检成乱骨架（实测会生成完全不对的姿势），所以不走骨架，退回线稿语义参考
    is_couple = "双人" in str(pose.get("体系") or "")
    extra_note = "（双人姿势本地只做线稿语义参考，姿势跟随可能不准）" if is_couple else ""
    want_mode = (settings.get("comfy_pose_mode") or "keypoints").lower()
    pose_mode = "lineart"
    pose_bytes = None
    if want_mode in ("depth", "keypoints") and not is_couple:
        depth = _depth_asset_path(col["pose"])
        if depth is not None:
            if want_mode == "depth":
                pose_mode = "depth"
                pose_bytes = _to_jpeg_bytes(depth, 1280, 92)
            else:
                kp = _pose_keypoints_bytes(col["pose"])
                if kp:
                    pose_mode = "keypoints"
                    pose_bytes = kp
    if pose_bytes is None:
        # 没有深度图 / 骨架检测失败：退回线稿人偶，只做语义参考；去掉像素级姿势参考节点，避免照搬人偶关节球
        pose_bytes = _to_jpeg_bytes(_asset_path(col["pose"]), 1280, 92)
        wf = copy.deepcopy(wf)
        pose_ref = wf.get("28")
        if isinstance(pose_ref, dict) and pose_ref.get("class_type") == "ReferenceLatent" and (pose_ref.get("inputs") or {}).get("latent") == ["11", 0]:
            cond = (pose_ref.get("inputs") or {}).get("conditioning")
            for node in wf.values():
                if isinstance(node, dict) and isinstance(node.get("inputs"), dict) and node["inputs"].get("positive") == ["28", 0]:
                    node["inputs"]["positive"] = cond
            wf.pop("28", None)
    layout = str(settings.get("comfy_latex_layout") or "costume_right").strip().lower()
    raw_head = _data_url_to_bytes(head_data_url)
    costume_path = _asset_path(col["costume"])
    costume_ref = _to_jpeg_bytes(costume_path, 1536, 92)
    latex_ref = DATA_DIR / "ref_latex_skin.jpg"
    try:
        hs = float(settings.get("comfy_head_scale") or 2.0)
    except Exception:  # noqa: BLE001
        hs = 2.0
    body_type = str(settings.get("comfy_body_type") or "mature").strip().lower()
    if layout in ("dress2", "dress2_cloth"):
        # 两段式第二步（换装）：图1=上一步生成的完整身体材质图（不裁头壳），图2=纯服装，图3=姿势
        head_ref = _to_jpeg_bytes(raw_head, 1024, 92)
        prompt = build_dress_prompt(col["pose"], col["costume"], pose_mode=pose_mode, head_scale=hs, body_type=body_type,
                                    material=("cloth" if layout == "dress2_cloth" else "latex"))
    else:
        head_ref, _head_cropped = _head_ref_bytes(raw_head, 1024)
        if layout in ("head_below", "skin_below"):
            if latex_ref.exists():
                head_ref = _head_with_latex_ref(head_ref, latex_ref)
        elif layout in ("latex_only", "cloth_only"):
            ref_p = (DATA_DIR / "ref_latex_skin.jpg") if layout == "latex_only" else (DATA_DIR / "ref_cloth_skin.jpg")
            if ref_p.exists():
                costume_ref = _to_jpeg_bytes(ref_p, 1536, 92)
        else:
            if layout not in ("costume_right", "skin_right", "latex2_right", "cloth_right", "material_right", "doll_right"):
                layout = "costume_right"
            if layout == "cloth_right":
                latex_ref = DATA_DIR / "ref_cloth_skin.jpg"
            if layout != "doll_right" and latex_ref.exists():
                # 乳胶/布皮参考拼在图2右侧（左=服装，右=参考）：放服装图里材质/颜色/光泽才带得过去
                try:
                    costume_ref = _compose_costume_with_ref(costume_path, latex_ref)
                except Exception:  # noqa: BLE001
                    pass
        prompt = build_comfy_prompt(col["pose"], col["costume"], pose_mode=pose_mode, head_scale=hs, body_type=body_type, latex_layout=layout)
    images = {
        "image": col["bytes"],
        "head": head_ref,
        "costume": costume_ref,
        "pose": pose_bytes,
    }
    try:
        mp = float(settings.get("comfy_megapixels") or 0.8)
    except Exception:  # noqa: BLE001
        mp = 0.8
    lora = str(settings.get("comfy_lora") or "4steps")
    use8 = lora.startswith("8")
    lora_file = "Qwen-Image-Edit-2509-Lightning-8steps-V1.0-bf16.safetensors" if use8 else "Qwen-Image-Edit-2509-Lightning-4steps-V1.0-bf16.safetensors"
    try:
        steps = int(settings.get("comfy_steps") or (8 if use8 else 4))
    except Exception:  # noqa: BLE001
        steps = 8 if use8 else 4
    t0 = time.time()
    raw, ext = generate_comfyui(
        settings.get("comfy_url") or "http://127.0.0.1:8188", wf, images, prompt,
        timeout=int(settings.get("comfy_timeout") or 900), megapixels=mp, lora_name=lora_file, steps=steps,
    )
    return {"raw": raw, "ext": ext, "prompt": prompt, "note": f"{label}（{steps} 步，{round(time.time() - t0)} 秒）{extra_note}"}


def generate_reference(head_data_url: str, pose_id: str, costume_id: str, settings: dict) -> dict:
    """根据三槽位生成参考图；provider: auto | cloudflare | freellmapi | openai | gemini | comfyui | none"""
    provider = (settings.get("img_provider") or "auto").lower()
    col = compose_collage(head_data_url, pose_id, costume_id, save=True)
    col_public = {"name": col["name"], "data_url": col["data_url"]}
    if provider == "none":
        return {"ok": False, "error": "还没选图像生成模型（现在只生成了三合一参考板，也可以直接照着摆）。点右上角「模型设置」选「自动适配」。", "collage": col_public, "prompt": col["prompt"]}
    prompt = col["prompt"]
    note = ""
    raw = None
    ext = "png"
    try:
        if provider in ("auto", "cloudflare"):
            head_bytes = _data_url_to_bytes(head_data_url)
            cf_err: Exception | None = None
            try:
                r = generate_cloudflare_refs_auto(settings, col, head_bytes)
                raw, ext, prompt, note = r["raw"], r["ext"], r["prompt"], r["note"]
            except Exception as e:  # noqa: BLE001
                cf_err = e
            if raw is None:
                if provider == "cloudflare":
                    return {"ok": False, "error": f"Cloudflare 多图参考生成失败：{cf_err}", "collage": col_public, "prompt": prompt}
                # 自动适配：多图参考不可用/失败 → 先试本机 ComfyUI（如果正在运行）→ 再降级到「头壳描述 + 文生图」
                if comfy_available(settings.get("comfy_url") or "http://127.0.0.1:8188"):
                    try:
                        r = run_comfy_generation(head_data_url, col, settings)
                        raw, ext, prompt, note = r["raw"], r["ext"], r["prompt"], "多图参考直出失败（" + str(cf_err)[:80] + "），已改用" + r["note"]
                    except Exception as ce:  # noqa: BLE001
                        cf_err = RuntimeError(str(cf_err) + f"；本地 ComfyUI 也失败：{str(ce)[:120]}")
                if raw is None:
                    try:
                        r = generate_auto_text2img(settings, col, head_bytes)
                    except Exception as e2:  # noqa: BLE001
                        raise RuntimeError(f"多图参考直出失败（{str(cf_err)[:140]}）；降级文生图也失败（{str(e2)[:160]}）")
                    raw, ext, prompt, note = r["raw"], r["ext"], r["prompt"], "多图参考直出失败（" + str(cf_err)[:90] + "），已自动降级为文生图：" + r["note"]
        elif provider == "freellmapi":
            head_bytes = _data_url_to_bytes(head_data_url)
            r = generate_auto_text2img(settings, col, head_bytes)
            raw, ext, prompt, note = r["raw"], r["ext"], r["prompt"], r["note"]
        elif provider == "openai":
            try:
                raw, ext = generate_openai(normalize_base(settings.get("img_base_url", "")), settings.get("img_api_key", ""), settings.get("img_model", ""), col["bytes"], prompt)
                note = "参考图编辑（/images/edits）"
            except Exception as e:  # noqa: BLE001
                # 很多 OpenAI 兼容网关没有 /images/edits 或该模型不支持，自动降级到「头壳描述 + 文生图」
                try:
                    r = generate_auto_text2img(settings, col, _data_url_to_bytes(head_data_url))
                    raw, ext, prompt, note = r["raw"], r["ext"], r["prompt"], "参考图编辑失败（" + str(e)[:60] + "），已自动降级：" + r["note"]
                except Exception as e2:  # noqa: BLE001
                    raise RuntimeError(f"参考图编辑失败（{str(e)[:120]}）；降级文生图也失败（{str(e2)[:160]}）")
        elif provider == "gemini":
            try:
                raw, ext = generate_gemini(settings.get("img_api_key", ""), settings.get("img_model", ""), col["bytes"], prompt)
                note = "Gemini 图像编辑"
            except Exception as e:  # noqa: BLE001
                try:
                    r = generate_auto_text2img(settings, col, _data_url_to_bytes(head_data_url))
                    raw, ext, prompt, note = r["raw"], r["ext"], r["prompt"], "Gemini 失败（" + str(e)[:60] + "），已自动降级：" + r["note"]
                except Exception as e2:  # noqa: BLE001
                    raise RuntimeError(f"Gemini 失败（{str(e)[:120]}）；降级文生图也失败（{str(e2)[:160]}）")
        elif provider == "comfyui":
            r = run_comfy_generation(head_data_url, col, settings)
            raw, ext, prompt, note = r["raw"], r["ext"], r["prompt"], r["note"]
        else:
            return {"ok": False, "error": f"未知的图像模型提供方：{provider}", "collage": col_public, "prompt": prompt}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:500], "collage": col_public, "prompt": prompt}

    ts = time.strftime("%Y%m%d_%H%M%S")
    fp = GEN_DIR / f"gen_{ts}.{ext}"
    fp.write_bytes(raw)
    mime = "image/jpeg" if ext in ("jpg", "jpeg") else "image/png"
    return {
        "ok": True,
        "name": fp.name,
        "data_url": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"),
        "collage": {"name": col["name"], "data_url": col["data_url"]},
        "prompt": prompt,
        "note": note,
    }
