# -*- coding: utf-8 -*-
"""生成 GitHub Pages 静态版到 docs/：
- docs/data/catalog.json：只含公开 SFW 子集（标准系 + 上半身可爱系姿势；排除内衣/睡衣、性感穿搭服装）
- docs/index.html / style.css / app.js / static_shim.js
- 图片不打包进仓库：从上游 CDN（gh-proxy → raw.githubusercontent）读取，仓库只放代码和元数据。
用法：python tools/build_static.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
CDN = "https://gh-proxy.com/https://raw.githubusercontent.com/anhao/ai-pose-gallery-zh/main/"

SFW_POSE_SYSTEMS = ["全身单人・标准系", "上半身单人"]
SFW_POSE_EXCLUDE_CATS = {"性感・大胆系", "挤胸・强调事业线系"}
SFW_COSTUME_EXCLUDE_CATS = {"内衣・睡衣", "性感穿搭"}


def _items(raw):
    return raw if isinstance(raw, list) else (raw.get("items") or list(raw.values())[0])


def build_sfw_raw():
    """从完整图库筛出 SFW 子集（保留原字段名，供本地版 / 静态版使用；公开仓库只提交这份，不提交完整图库）。"""
    poses = _items(json.loads((ROOT / "data" / "pose-zh.json").read_text(encoding="utf-8")))
    costumes = _items(json.loads((ROOT / "data" / "costume-zh.json").read_text(encoding="utf-8")))
    sfw_poses = [p for p in poses if p.get("体系") in SFW_POSE_SYSTEMS and p.get("分类") not in SFW_POSE_EXCLUDE_CATS]
    sfw_costumes = [c for c in costumes if c.get("分类") not in SFW_COSTUME_EXCLUDE_CATS]
    sfw_dir = ROOT / "data_sfw"
    sfw_dir.mkdir(exist_ok=True)
    (sfw_dir / "pose-zh.json").write_text(json.dumps(sfw_poses, ensure_ascii=False), encoding="utf-8")
    (sfw_dir / "costume-zh.json").write_text(json.dumps(sfw_costumes, ensure_ascii=False), encoding="utf-8")
    return sfw_poses, sfw_costumes


def build_catalog():
    poses, costumes = build_sfw_raw()
    out_poses = []
    for p in poses:
        rel_thumb = p.get("缩略图") or ""
        rel_img = p.get("原图") or p.get("预览图") or rel_thumb
        out_poses.append({
            "id": p.get("id"), "system": p.get("体系"), "category": p.get("分类"),
            "name": p.get("姿势名称"), "angle": p.get("角度"),
            "thumb": CDN + rel_thumb, "img": CDN + rel_img,
        })
    out_costumes = []
    for c in costumes:
        rel_thumb = c.get("缩略图") or ""
        rel_img = c.get("原图") or c.get("预览图") or rel_thumb
        out_costumes.append({
            "id": c.get("id"), "category": c.get("分类"), "name": c.get("服装名称"),
            "tags": c.get("标签") or [], "thumb": CDN + rel_thumb, "img": CDN + rel_img,
        })
    return out_poses, out_costumes


def public_defaults(src: str) -> str:
    """公开版默认配置：清空任何本地 Key；默认 Gemini（免费 Key、浏览器/后端都可直连），点评复用同一 Key。"""
    src = re.sub(r'const FL_KEY = "[^"]*";', 'const FL_KEY = "";', src)
    src = re.sub(r'const FL_BASE = "[^"]*";', 'const FL_BASE = "";', src)
    src = src.replace('img_provider: "auto", img_base_url: FL_BASE, img_api_key: FL_KEY, img_model: "",',
                      'img_provider: "gemini", img_base_url: "https://generativelanguage.googleapis.com", img_api_key: "", img_model: "gemini-2.5-flash-image",')
    src = src.replace('vlm_base_url: FL_BASE, vlm_api_key: FL_KEY, vlm_model: "",',
                      'vlm_base_url: "https://generativelanguage.googleapis.com/v1beta/openai/", vlm_api_key: "", vlm_model: "gemini-2.5-flash",')
    return src


def patch_static_app_js(src: str) -> str:
    return public_defaults(src)


def main():
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "data").mkdir(parents=True, exist_ok=True)
    poses, costumes = build_catalog()
    (DOCS / "data" / "catalog.json").write_text(json.dumps({"poses": poses, "costumes": costumes}, ensure_ascii=False), encoding="utf-8")
    # index.html
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    if "static_shim.js" not in html:
        html = html.replace('<script src="app.js"></script>', '<script src="static_shim.js"></script>\n  <script src="app.js"></script>')
    (DOCS / "index.html").write_text(html, encoding="utf-8")
    (DOCS / "style.css").write_bytes((ROOT / "web" / "style.css").read_bytes())
    (DOCS / "app.js").write_text(patch_static_app_js((ROOT / "web" / "app.js").read_text(encoding="utf-8")), encoding="utf-8")
    (DOCS / "static_shim.js").write_bytes((ROOT / "static" / "static_shim.js").read_bytes())
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")
    print(f"docs/ 生成完成：姿势 {len(poses)} 条（SFW 子集），服装 {len(costumes)} 套（SFW 子集）；图片走 CDN 不打包。")


if __name__ == "__main__":
    main()
