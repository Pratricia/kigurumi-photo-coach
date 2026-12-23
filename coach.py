# -*- coding: utf-8 -*-
"""Kigurumi 照片教练 CLI：现成工具拼装版
- 技术质检：tech_check（OpenCV 规则，0 训练）
- 姿态几何：pose_check（可选，mediapipe）
- 通用美学排序：aesthetic_laion（可选，LAION improved-aesthetic-predictor）
- 拍摄点评与处方：VLM + prompts/kigurumi_coach.md（OpenAI 兼容接口；没配 key 就导出 prompt 手动贴）
- 姿势/服装参考：ai-pose-gallery-zh 等（见 refs 命令）
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import time
from pathlib import Path

from tech_check import analyze

BASE = Path(__file__).resolve().parent
PROMPT_FILE = BASE / "prompts" / "kigurumi_coach.md"


def _mime(p: str) -> str:
    ext = Path(p).suffix.lower()
    return {".png": "image/png", ".webp": "image/webp", ".bmp": "image/bmp"}.get(ext, "image/jpeg")


def _b64(p: str) -> str:
    return base64.b64encode(Path(p).read_bytes()).decode("ascii")


def _load_prompt() -> str:
    txt = PROMPT_FILE.read_text(encoding="utf-8")
    # 取 "## System Prompt" 到下一个 "---" 之间
    start = txt.find("## System Prompt")
    if start >= 0:
        end = txt.find("\n---", start + 10)
        if end > start:
            return txt[start:end]
    return txt


def build_user_text(mode: str, info: str, techs: list[dict], poses: list[dict | None], aes: list[tuple[str, float]] | None) -> str:
    lines = []
    lines.append(f"拍摄模式：{'烧照/私房（sexy）' if mode == 'sexy' else '正常照（normal）'}")
    if info:
        lines.append(f"拍摄者提供的信息：{info}")
    lines.append("")
    lines.append("以下是我用 OpenCV 规则算出的技术质检（只是参考数字，不是审美判断，你可以结合画面自行修正）：")
    for i, t in enumerate(techs, 1):
        s = t["scores"]
        lines.append(
            f"- 图{i}（{Path(t['file']).name}）：分辨率 {t['width']}x{t['height']}，技术总分 {s['technical_total']}/100；"
            f"清晰度 {t['sharpness_label']}（Laplacian {t['sharpness_laplacian_var']}），亮度均值 {t['mean_luminance']}，"
            f"对比 {t['contrast_label']}，白平衡 {t['wb_label']}，高光溢出 {t['highlight_ratio']*100:.1f}%，"
            f"死黑 {t['shadow_ratio']*100:.1f}%，饱和度 {t['mean_saturation']}，噪点估计 {t['noise_estimate']}。"
        )
        if t["flags"]:
            lines.append("  规则提示：" + "；".join(t["flags"]))
    for i, p in enumerate(poses, 1):
        if not p:
            continue
        if p.get("available") and p.get("detected"):
            lines.append(
                f"- 图{i} 姿态几何：肩线倾斜 {p.get('shoulder_tilt_deg')}°，胯线倾斜 {p.get('hip_tilt_deg')}°，"
                f"躯干中轴倾斜 {p.get('torso_tilt_deg')}°，肩胯宽度比 {p.get('shoulder_hip_width_ratio')}，"
                f"躯干/腿长比 {p.get('torso_to_leg_ratio')}。"
            )
            if p.get("notes"):
                lines.append("  几何提示：" + "；".join(p["notes"]))
        elif p.get("available") and not p.get("detected"):
            lines.append(f"- 图{i} 姿态几何：{p.get('hint', '未检测到人体关键点')}")
    if aes:
        lines.append("")
        lines.append("LAION 通用美学分（仅作同组相对参考）：" + "，".join(f"图{i+1} {s:.2f}" for i, (_, s) in enumerate(aes)))
    lines.append("")
    lines.append("请严格按 System Prompt 的输出格式点评；如果有多张图，请做排序选片（第 5 节）。")
    return "\n".join(lines)


def call_vlm(system_text: str, user_text: str, images: list[str], base_url: str, api_key: str, model: str, timeout: int) -> str:
    import requests

    content: list[dict] = [{"type": "text", "text": user_text}]
    for i, p in enumerate(images, 1):
        content.append({"type": "text", "text": f"图{i}："})
        content.append({"type": "image_url", "image_url": {"url": f"data:{_mime(p)};base64,{_b64(p)}"}})
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_text},
            {"role": "user", "content": content},
        ],
        "temperature": 0.4,
    }
    url = base_url.rstrip("/") + "/chat/completions"
    r = requests.post(url, headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json=payload, timeout=timeout)
    if r.status_code >= 400:
        raise RuntimeError(f"VLM 接口错误 {r.status_code}: {r.text[:500]}")
    data = r.json()
    return data["choices"][0]["message"]["content"]


def cmd_refs(args):
    mode = args.mode
    print("== 姿势/服装参考库（ai-pose-gallery-zh，10.8k★，免费在线） ==")
    print("在线 demo：https://ai-pose-gallery.anhao.app/")
    print("  - 原始姿势库：https://ai-pose-gallery.pages.dev/")
    print("  - 深度图库：  https://ai-pose-depth-gallery.pages.dev/")
    print("  - 服装库：    https://ai-costume-gallery.pages.dev/")
    print("  - 人像库：    https://ai-portrait-gallery.pages.dev/")
    print("  - 合成台 Studio：人像+服装+姿势 → 1800x1200 参考拼图，可接 Gemini/GPT Image/Qwen/豆包/本地 ComfyUI")
    print("默认开启 SFW 安全模式，18+ 姿势/内衣类要成年后自己解锁；个人学习/创作参考用，不能换脸。")
    print()
    if mode == "sexy":
        print("烧照模式推荐筛选：姿势库 → 全身单人性感系（399）/ 双人缠绵（275）；服装库 → 内衣睡衣（199）/ 性感穿搭（140）")
    else:
        print("正常照模式推荐筛选：姿势库 → 全身标准系（365）/ 上半身（400）；服装库 → 春夏秋冬日常/派对礼服/泳装度假")
    print()
    print("== 本地克隆 + Agent skills（Claude Code / 支持 SKILL.md 的 Agent） ==")
    print("git clone --depth 1 https://github.com/anhao/ai-pose-gallery-zh.git ~/ai-pose-gallery-zh")
    print("# 参考其 README：把 skills/*-reference* 软链到 ~/.claude/skills/（需保留整个仓库）")
    print()
    print("== 其他现成姿势/机位工具 ==")
    print("- PoseMy.Art（网页 3D 白模调姿势/机位/焦段/体型）：https://posemy.art/")
    print("- wquguru/shisei（CC0 白模 250+ 姿势 x 5 角度）：https://github.com/wquguru/shisei")
    print("- atuizz/posewear（12 个参考图库 5700+ 素材 + AI 画布）：https://github.com/atuizz/posewear")
    print("- ZhUyU1997/open-pose-editor（3D OpenPose 编辑器）：https://github.com/ZhUyU1997/open-pose-editor")
    print("- Bricks-Don/posemuse（屏幕叠姿势参考、对齐后自动拍）：https://github.com/Bricks-Don/posemuse")


def cmd_check(args):
    images = [str(Path(p)) for p in args.images]
    for p in images:
        if not Path(p).exists():
            raise SystemExit(f"图片不存在: {p}")

    techs = [analyze(p) for p in images]

    poses: list[dict | None] = [None] * len(images)
    if args.pose:
        try:
            from pose_check import analyze_pose
            poses = [analyze_pose(p) for p in images]
        except Exception as e:
            print(f"[pose] 跳过：{e}")

    aes = None
    if args.aes:
        try:
            from aesthetic_laion import score_images
            weights = args.aes_weights
            aes = score_images(images, weights)
        except Exception as e:
            print(f"[aesthetic] 跳过：{e}")

    system_text = _load_prompt()
    user_text = build_user_text(args.mode, args.info or "", techs, poses, aes)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    report_path = out_dir / f"report_{args.mode}_{ts}.md"
    json_path = out_dir / f"report_{args.mode}_{ts}.json"

    api_key = os.environ.get("VLM_API_KEY", "").strip()
    base_url = os.environ.get("VLM_BASE_URL", "https://api.openai.com/v1").strip()
    model = os.environ.get("VLM_MODEL", "gpt-4o").strip()

    vlm_answer = None
    if args.vlm and api_key:
        try:
            print(f"调用 VLM：{base_url} / {model} ...")
            vlm_answer = call_vlm(system_text, user_text, images, base_url, api_key, model, args.timeout)
        except Exception as e:
            print(f"[VLM] 调用失败：{e}")
    elif args.vlm and not api_key:
        print("[VLM] 未设置 VLM_API_KEY，改为导出 prompt 手动粘贴。")

    # 写报告
    parts = [f"# Kigurumi 照片点评报告（{args.mode}，{ts}）\n"]
    parts.append("## 照片\n" + "\n".join(f"- 图{i+1}: `{p}`" for i, p in enumerate(images)) + "\n")
    parts.append("## 技术质检（规则，不是审美）\n")
    for i, t in enumerate(techs, 1):
        s = t["scores"]
        parts.append(f"### 图{i}：{Path(t['file']).name}")
        parts.append(f"- 分辨率 {t['width']}x{t['height']}（{t['aspect']}），{t['size_kb']} KB")
        parts.append(f"- 技术总分 **{s['technical_total']}/100**（清晰 {s['sharpness']} / 曝光 {s['exposure']} / 白平衡 {s['white_balance']} / 对比 {s['contrast']} / 噪点 {s['noise']} / 饱和 {s['saturation']}）")
        parts.append(f"- 亮度均值 {t['mean_luminance']}，对比度 {t['contrast_label']}，清晰度 {t['sharpness_label']}（Laplacian {t['sharpness_laplacian_var']}），白平衡 {t['wb_label']}，高光溢出 {t['highlight_ratio']*100:.1f}%，死黑 {t['shadow_ratio']*100:.1f}%，饱和度 {t['mean_saturation']}，噪点估计 {t['noise_estimate']}")
        if t["flags"]:
            parts.append("- 提示：" + "；".join(t["flags"]))
        p = poses[i-1]
        if p and p.get("available") and p.get("detected"):
            parts.append(f"- 姿态几何：肩线 {p.get('shoulder_tilt_deg')}° / 胯线 {p.get('hip_tilt_deg')}° / 躯干中轴 {p.get('torso_tilt_deg')}° / 肩胯比 {p.get('shoulder_hip_width_ratio')} / 躯干腿比 {p.get('torso_to_leg_ratio')}")
            if p.get("notes"):
                parts.append("- 几何提示：" + "；".join(p["notes"]))
        parts.append("")
    if aes:
        parts.append("## LAION 通用美学分（只做同组相对参考）\n")
        for i, (p, sc) in enumerate(aes, 1):
            parts.append(f"- 图{i}: {sc:.3f}")
        parts.append("")
    parts.append("## VLM 摄影教练点评\n")
    if vlm_answer:
        parts.append(vlm_answer + "\n")
    else:
        parts.append("未调用 VLM（加 `--vlm` 并设置环境变量 `VLM_API_KEY` / `VLM_BASE_URL` / `VLM_MODEL`）。\n")
        prompt_path = out_dir / f"prompt_{args.mode}_{ts}.md"
        prompt_path.write_text(
            "# 复制下面两段给任意能看图的模型，并附上照片\n\n## System Prompt\n\n" + system_text + "\n\n## User\n\n" + user_text + "\n",
            encoding="utf-8",
        )
        parts.append(f"已导出可手动粘贴的 prompt：`{prompt_path}`\n")
        print(f"未配置 VLM，已导出 prompt：{prompt_path}")

    report_path.write_text("\n".join(parts), encoding="utf-8")
    json_path.write_text(json.dumps({"mode": args.mode, "images": images, "tech": techs, "pose": poses, "aesthetic": aes, "vlm": vlm_answer}, ensure_ascii=False, indent=2), encoding="utf-8")

    # 控制台摘要
    print("\n=== 技术质检摘要 ===")
    for i, t in enumerate(techs, 1):
        s = t["scores"]
        print(f"图{i} {Path(t['file']).name}: 技术分 {s['technical_total']}/100 | {t['sharpness_label']} | 亮度 {t['mean_luminance']} | {t['wb_label']} | 高光 {t['highlight_ratio']*100:.1f}% | 死黑 {t['shadow_ratio']*100:.1f}%")
        for f in t["flags"]:
            print("   -", f)
    if aes:
        print("\n=== LAION 美学分（相对） ===")
        for i, (p, sc) in enumerate(sorted(aes, key=lambda x: -x[1]), 1):
            print(f"{i}. {sc:6.3f}  {Path(p).name}")
    print(f"\n报告已保存：{report_path}\nJSON：{json_path}")
    if vlm_answer:
        print("\n=== VLM 点评 ===\n" + vlm_answer)


def main():
    ap = argparse.ArgumentParser(description="Kigurumi 照片教练（现成工具拼装版）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="技术质检 + 可选姿态/美学分 + VLM 点评")
    c.add_argument("images", nargs="+", help="一张或多张照片（多张会做选片排序）")
    c.add_argument("--mode", choices=["normal", "sexy"], default="normal")
    c.add_argument("--info", default="", help='基础信息，如 "身高172 肩宽42 肤色冷暖中性 想走日常少女风"')
    c.add_argument("--vlm", action="store_true", help="调用 OpenAI 兼容的视觉模型（需 VLM_API_KEY 等环境变量）")
    c.add_argument("--pose", action="store_true", help="启用 mediapipe 姿态几何（可选）")
    c.add_argument("--aes", action="store_true", help="启用 LAION 通用美学分（可选，需要 weights 文件）")
    c.add_argument("--aes-weights", default=str(BASE / "weights" / "sac+logos+ava1-l14-linearMSE.pth"))
    c.add_argument("--out", default=str(BASE / "reports"))
    c.add_argument("--timeout", type=int, default=180)
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("refs", help="打印姿势/服装参考库链接与筛选建议")
    r.add_argument("--mode", choices=["normal", "sexy"], default="normal")
    r.set_defaults(func=cmd_refs)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
