# -*- coding: utf-8 -*-
"""娃照工坊 · 本地可视化工作台（FastAPI）
启动：python webapp.py  → 自动打开 http://127.0.0.1:8791
流程：上传我的头壳 → 选姿势(含角度)和服装 → 合成参考板 / AI 生成参考图 → 实拍对比评分与改进
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from coach import BASE
from imagegen import (
    GEN_DIR,
    REFS_DIR,
    _fetch_asset,
    _text2img_models,
    chat_vision_auto,
    cloudflare_status,
    compose_collage,
    find_costume,
    find_pose,
    generate_reference,
    list_models,
    load_catalogs,
    normalize_base,
    vision_candidates,
)
from pose_check import compare_pose
from tech_check import analyze

APP_TITLE = "娃照工坊"
WEB_DIR = BASE / "web"
REPORTS_DIR = BASE / "reports"
REPORTS_DIR.mkdir(exist_ok=True)

app = FastAPI(title=APP_TITLE)

CDN_PREFIX = "https://cdn.jsdmirror.com/gh/anhao/ai-pose-gallery-zh@main/"


class ComposeReq(BaseModel):
    head: str
    pose_id: str
    costume_id: str


class GenerateReq(BaseModel):
    head: str
    pose_id: str
    costume_id: str
    settings: dict = {}


class CompareReq(BaseModel):
    ref: str | None = None
    real: str
    pose_id: str | None = None
    settings: dict = {}


class SaveReq(BaseModel):
    markdown: str
    filename: str = ""


class ModelsReq(BaseModel):
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    provider: str = ""
    cf_account_id: str = ""
    cf_api_token: str = ""
    cf_model: str = ""


class ComfyReq(BaseModel):
    comfy_url: str = ""


@app.post("/api/comfy/check")
def api_comfy_check(req: ComfyReq):
    """检测本地 ComfyUI 是否已启动，返回版本 / 显卡 / 队列长度。"""
    base = (req.comfy_url or "http://127.0.0.1:8188").rstrip("/")
    try:
        import requests

        r = requests.get(base + "/system_stats", timeout=4)
        if r.status_code >= 400:
            raise HTTPException(400, f"ComfyUI 返回 HTTP {r.status_code}")
        j = r.json()
        sysd = j.get("system") or {}
        devs = j.get("devices") or []
        gpu = "、".join(f"{d.get('name', '')}（{round((d.get('vram_total') or 0) / 1e9, 1)}GB 显存）" for d in devs) or "未知设备"
        running = pending = 0
        try:
            q = requests.get(base + "/queue", timeout=4).json()
            running, pending = len(q.get("queue_running") or []), len(q.get("queue_pending") or [])
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "version": sysd.get("comfyui_version") or "未知", "gpu": gpu, "running": running, "pending": pending}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        raise HTTPException(400, f"连不上 ComfyUI（{base}）——确认本机 ComfyUI 已经启动；没装的话见 README 的本地 ComfyUI 步骤")


def _data_url_to_temp(data_url: str, name: str, tmpdir: str) -> str:
    m = re.match(r"^data:image/([a-zA-Z0-9.+-]+);base64,(.*)$", data_url, re.S)
    if not m:
        raise HTTPException(400, "不是有效的图片 data URL")
    sub = m.group(1).lower()
    ext = {"jpeg": ".jpg", "jpg": ".jpg", "png": ".png", "webp": ".webp", "bmp": ".bmp"}.get(sub, ".jpg")
    raw = base64.b64decode(m.group(2))
    stem = re.sub(r"[^\w\-]+", "_", Path(name).stem)[:40] or "img"
    p = Path(tmpdir) / f"{stem}{ext}"
    p.write_bytes(raw)
    return str(p)


@app.get("/api/catalog")
def api_catalog():
    poses, costumes = load_catalogs()
    return {
        "poses": [
            {
                "id": p.get("id"), "system": p.get("体系"), "category": p.get("分类"),
                "name": p.get("姿势名称"), "angle": p.get("角度"),
                "thumb": CDN_PREFIX + p.get("缩略图", ""),
            }
            for p in poses
        ],
        "costumes": [
            {
                "id": c.get("id"), "category": c.get("分类"), "name": c.get("服装名称"),
                "tags": c.get("标签", []), "thumb": CDN_PREFIX + c.get("缩略图", ""),
            }
            for c in costumes
        ],
    }


@app.post("/api/models")
def api_models(req: ModelsReq):
    """检测接口：① Cloudflare FLUX.2 多图参考是否可用 ② 任意 OpenAI 兼容接口的模型列表与视觉/生图候选。"""
    cf = cloudflare_status({
        "cf_account_id": req.cf_account_id, "cf_api_token": req.cf_api_token, "cf_model": req.cf_model,
        "img_provider": req.provider, "img_api_key": req.api_key,
    })
    if req.provider == "cloudflare":
        return {"ok": bool(cf["available"]), "count": 0, "vision": [], "image": [], "cloudflare": cf,
                "note": ("多图参考直出可用（" + cf["source"] + "），模型 " + cf["model"]) if cf["available"] else ("多图参考直出不可用：" + cf["source"])}
    base = normalize_base(req.base_url)
    key = (req.api_key or "").strip()
    if not base:
        if cf["available"]:
            return {"ok": True, "count": 0, "vision": [], "image": [], "cloudflare": cf, "note": "多图参考直出可用（" + cf["source"] + "）；OpenAI 兼容接口未填 Base URL"}
        raise HTTPException(400, "请先填写 Base URL")
    models = list_models(base, key)
    if not models:
        # 有些网关只支持推理接口不提供 /models，再直接用 /chat/completions 探一下
        r = None
        try:
            import requests

            r = requests.post(
                base + "/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"model": (req.model or "auto").strip() or "auto", "messages": [{"role": "user", "content": "ping"}], "max_tokens": 5},
                timeout=20,
            )
        except Exception:  # noqa: BLE001
            r = None
        if r is not None and r.status_code < 400:
            return {"ok": True, "count": 0, "cloudflare": cf, "note": "接口可用，但不支持 /models 列表；将直接按你的模型名 / auto 调用", "vision": [req.model.strip() or "auto"], "image": ["auto"]}
        raise HTTPException(400, f"连不上或鉴权失败：{base}（HTTP {getattr(r, 'status_code', '无响应')}）")
    return {
        "ok": True,
        "count": len(models),
        "cloudflare": cf,
        "vision": vision_candidates(base, key, req.model or ""),
        "image": _text2img_models(base, key, ""),
    }


@app.post("/api/compose")
def api_compose(req: ComposeReq):
    try:
        col = compose_collage(req.head, req.pose_id, req.costume_id, save=True)
        return {"ok": True, "name": col["name"], "data_url": col["data_url"], "prompt": col["prompt"]}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"合成失败：{e}")


@app.post("/api/generate")
def api_generate(req: GenerateReq):
    try:
        return generate_reference(req.head, req.pose_id, req.costume_id, req.settings or {})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"生成失败：{e}")


def _compare_prompt(metrics_text: str) -> tuple[str, str]:
    system = (
        "你是 kigurumi（娃）照片对照助理，用大白话帮娃主看：实拍和参考图差在哪、下次怎么改。"
        "只评画面、姿势、构图、拍摄角度、服装造型和画质；不评头壳本身的美丑，不评拍摄者，不说教，不用摄影黑话。"
        "参考图可能是 AI 生成的示意图，手指/衣服小细节不必逐像素一致，重点看姿势、构图、拍摄角度、服装风格和整体感觉。\n"
        "输出格式（中文 Markdown）：\n"
        "### 像度总分\n（0-100，参考图对比）\n"
        "### 分项\n- 姿势：一句话\n- 构图与角度：一句话\n- 服装造型：一句话\n- 画质：一句话\n"
        "### 哪里最像\n（1-2 条）\n"
        "### 差距 Top 3\n（按影响排序，说人话，每条带一句怎么改）\n"
        "### 下次拍怎么改\n（3-5 条，具体能照做：人往哪边、手高一点低一点、身体侧多少、手机放高还是放低、光从哪边来、背景怎么调）"
    )
    user = (
        "图1 是参考图（希望拍成的样子，可能是 AI 生成示意），图2 是我的实拍。\n"
        "下面是程序算出来的姿势/构图对比数据（供参考，可以结合画面修正）：\n" + metrics_text + "\n\n请按格式点评。"
    )
    return system, user


def _local_advice(pc: dict, tech: dict, overall: float | None) -> str:
    """AI 点评线路全部不可用时的兜底：按程序算出的姿势/构图/画质数据给出基础建议。"""
    ok = bool(pc.get("ok"))
    score = f"{overall}/100" if overall is not None else "—"
    md = [
        "### 像度总分",
        f"{score}（AI 点评线路暂时不可用，以下为程序按姿势/构图/画质算出的基础建议）",
    ]
    lines = []
    if ok:
        ps, cs = pc["pose_similarity"], pc["composition_similarity"]
        lines.append(f"- 姿势：{ps}/100" + ("，大方向对了，细节再抠一下。" if ps >= 70 else "，重点对照参考图调手脚位置和身体朝向。"))
        lines.append(f"- 构图与角度：{cs}/100" + ("，人物大小和位置挺接近。" if cs >= 70 else "，注意人在画面里的大小和位置。"))
    tscore = tech["scores"]["technical_total"]
    lines.append(f"- 画质：{tscore}/100（亮度 {tech['mean_luminance']}、清晰度{tech['sharpness_label']}、颜色{tech['wb_label']}）")
    md += ["### 分项", "\n".join(lines)]

    likes = []
    if ok and pc["pose_similarity"] >= 70:
        likes.append("- 姿势整体接近参考图。")
    if ok and pc["composition_similarity"] >= 70:
        likes.append("- 人物在画面里的大小/位置跟参考图比较一致。")
    if tscore >= 65:
        likes.append("- 画面亮度和清晰度基本到位，主体看得清。")
    md += ["### 哪里最像", "\n".join(likes) if likes else "- 参考图和实拍都拍到了完整主体，可以逐项对照着改。"]

    gaps = list(pc.get("notes", [])) if ok else ([f"姿态对比不可用：{pc.get('error')}"] if pc.get("error") else [])
    gaps += list(tech.get("flags", []))
    gap_md = "\n".join(f"{i + 1}. {g}" for i, g in enumerate(gaps[:3])) if gaps else "1. 程序没有发现明显偏差，可以对照参考图微调动作幅度和表情。"
    md += ["### 差距 Top 3", gap_md]

    todo = []
    if ok:
        if pc["pose_similarity"] < 70:
            todo.append("把参考图和实拍并排看，先对齐人在画面里的大小和位置，再按上面的偏差调手脚角度。")
        elif pc["composition_similarity"] < 70:
            todo.append("按参考图重新构图：调整人和镜头的距离，让主体占画面的比例接近参考图。")
    for f in tech.get("flags", [])[:2]:
        todo.append(f"画质：{f}")
    if not todo:
        todo.append("保持现在的拍法，多拍几张挑一张动作最到位的。")
    md += ["### 下次拍怎么改", "\n".join(f"{i + 1}. {t}" for i, t in enumerate(todo[:5]))]
    return "\n\n".join(md)


@app.post("/api/compare")
def api_compare(req: CompareReq):
    tmp = tempfile.mkdtemp(prefix="kigu_cmp_")
    try:
        real_path = _data_url_to_temp(req.real, "real", tmp)
        ref_path = None
        if req.ref:
            ref_path = _data_url_to_temp(req.ref, "reference", tmp)
        elif req.pose_id:
            pose = find_pose(req.pose_id)
            if pose:
                ref_path = str(_fetch_asset(pose["缩略图"]))

        tech = analyze(real_path)
        pc = compare_pose(ref_path, real_path) if ref_path else {"ok": False, "error": "没有参考图（先生成参考图，或选一个姿势）"}

        overall = None
        if pc.get("ok"):
            overall = round(0.55 * pc["pose_similarity"] + 0.20 * pc["composition_similarity"] + 0.25 * tech["scores"]["technical_total"], 1)

        # 可选 VLM 点评
        answer = None
        err = None
        saved = None
        used_model = None
        st = req.settings or {}
        # 省事：没单独填点评模型时，如果生图用的是 Gemini，就复用同一个 Key 做 AI 点评（Gemini 的 OpenAI 兼容接口）
        vlm_key = (st.get("vlm_api_key") or "").strip()
        vlm_base = (st.get("vlm_base_url") or "").strip()
        vlm_model = (st.get("vlm_model") or "").strip()
        if not vlm_key and (st.get("img_provider") or "").lower() == "gemini" and (st.get("img_api_key") or "").strip():
            vlm_key = st.get("img_api_key").strip()
            vlm_base = vlm_base or "https://generativelanguage.googleapis.com/v1beta/openai/"
            vlm_model = vlm_model or "gemini-2.5-flash"
        if vlm_key and ref_path:
            lines = []
            if pc.get("ok"):
                lines.append(f"- 姿势相似度 {pc['pose_similarity']}/100；构图相似度 {pc['composition_similarity']}/100；综合 {overall}/100")
                lines.append(f"- 各部位偏差（越小越像）：{json.dumps(pc['part_gap'], ensure_ascii=False)}")
                lines.append(f"- 参考图角度：{json.dumps(pc['ref_metrics'], ensure_ascii=False)}；实拍角度：{json.dumps(pc['real_metrics'], ensure_ascii=False)}")
                lines.append("- 程序提示：" + "；".join(pc.get("notes", [])))
            else:
                lines.append(f"- 姿态对比不可用：{pc.get('error')}")
            lines.append(f"- 实拍画质：亮度 {tech['mean_luminance']}，清晰度 {tech['sharpness_label']}，颜色 {tech['wb_label']}，高光溢出 {tech['highlight_ratio']*100:.1f}%")
            if tech.get("flags"):
                lines.append("- 画质提示：" + "；".join(tech["flags"]))
            system_text, user_text = _compare_prompt("\n".join(lines))
            try:
                def _mime_of(p: str) -> str:
                    ext = Path(p).suffix.lower()
                    return {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
                parts = [(_mime_of(ref_path), Path(ref_path).read_bytes()), (_mime_of(real_path), Path(real_path).read_bytes())]
                answer, used_model = chat_vision_auto(
                    normalize_base(vlm_base), vlm_key, vlm_model, system_text, user_text, parts,
                    timeout=min(int(st.get("vlm_timeout") or 120), 120), max_tokens=1600,
                )
            except Exception as e:  # noqa: BLE001
                err = f"AI 点评线路暂时不可用（已自动尝试多个视觉模型）：{e}"

        advice_source = "vlm" if answer else None
        if not answer and pc.get("ok"):
            # AI 评论暂时全挂时不让用户空手而归：用本地数据给一份基础建议
            answer = _local_advice(pc, tech, overall)
            advice_source = "local"

        if answer or pc.get("ok"):
            ts = time.strftime("%Y%m%d_%H%M%S")
            md = [f"# 娃照实拍对比报告（{ts}）", ""]
            if overall is not None:
                md += [f"**综合像度：{overall}/100**（姿势 {pc['pose_similarity']} · 构图 {pc['composition_similarity']} · 画质 {tech['scores']['technical_total']}）", ""]
                md += ["## 程序对比", "", "- 姿势/构图提示：" + "；".join(pc.get("notes", [])), ""]
            md += ["## 实拍画质小问题", ""] + [f"- {f}" for f in tech.get("flags", [])] + [""]
            if answer:
                md += ["## 点评与改进", "", answer]
            fp = REPORTS_DIR / f"compare_{ts}.md"
            fp.write_text("\n".join(md), encoding="utf-8")
            saved = fp.name

        return {
            "ok": True,
            "overall": overall,
            "tech": tech,
            "pose_compare": pc,
            "vlm_answer": answer,
            "advice_source": advice_source,
            "advice_model": used_model if advice_source == "vlm" else None,
            "vlm_error": err,
            "saved": saved,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@app.post("/api/save")
def api_save(req: SaveReq):
    ts = time.strftime("%Y%m%d_%H%M%S")
    name = Path(req.filename.strip() or f"report_{ts}.md").name
    if not name.endswith(".md"):
        name += ".md"
    fp = REPORTS_DIR / name
    fp.write_text(req.markdown, encoding="utf-8")
    return {"saved": fp.name}


@app.get("/api/reports")
def api_reports():
    items = []
    files = list(REPORTS_DIR.glob("report_*.md")) + list(REPORTS_DIR.glob("compare_*.md"))
    for p in sorted(files, key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        items.append({"name": p.name, "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)), "size": st.st_size})
    return {"reports": items}


@app.get("/api/report")
def api_report(name: str):
    name = Path(name).name
    fp = REPORTS_DIR / name
    if not fp.exists() or fp.suffix != ".md":
        raise HTTPException(404, "报告不存在")
    return {"name": name, "content": fp.read_text(encoding="utf-8")}


@app.get("/api/refs")
def api_refs():
    return {
        "galleries": [
            {"title": "ai-pose-gallery-zh 在线图库（姿势/服装/人像）", "url": "https://ai-pose-gallery.anhao.app/", "desc": "原项目在线 demo，更多姿势和视角"},
            {"title": "姿势白模库（本页已内置 1,439 条）", "url": "https://ai-pose-gallery.pages.dev/", "desc": "全身标准 / 性感系 / 上半身 / 双人；5 视角"},
            {"title": "服装库（本页已内置 1,407 套）", "url": "https://ai-costume-gallery.pages.dev/", "desc": "四季 / 内衣睡衣 / 性感穿搭 / 泳装 / 礼服"},
            {"title": "深度图库（Depth）", "url": "https://ai-pose-depth-gallery.pages.dev/", "desc": "给 ComfyUI/ControlNet 当参考用"},
            {"title": "PoseMy.Art（自己摆 3D 白模调机位）", "url": "https://posemy.art/", "desc": "找不到想要的姿势时，自己摆一个截图回来"},
            {"title": "shisei / posewear / open-pose-editor", "url": "https://github.com/atuizz/posewear", "desc": "更多白模姿势参考与 AI 画布工具"},
        ]
    }


app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="static")


def _find_free_port(start: int) -> int:
    import socket

    for p in range(start, start + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return start


def main():
    import threading
    import webbrowser

    import uvicorn

    port = _find_free_port(int(os.environ.get("KIGU_PORT", "8791")))
    url = f"http://127.0.0.1:{port}/"
    if not os.environ.get("KIGU_NO_BROWSER"):
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"\n娃照工坊 已启动：{url}\n按 Ctrl+C 停止\n", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
