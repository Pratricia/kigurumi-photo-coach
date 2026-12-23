# -*- coding: utf-8 -*-
"""打包「本地一键版」zip 到 dist/（用于 GitHub Releases 公开下载）：
- 只打代码 + 公开图库元数据(data/pose-zh.json, costume-zh.json) + 两份参考图 + 姿态模型；不含用户头壳照、缓存、生成图、备份。
- web/app.js 里的本地默认 API Key 会清空（公开包不带任何 Key）。
用法：python tools/build_release.py
"""
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
VERSION = "v1.0"
ZIP_NAME = f"娃照工坊_本地一键版_{VERSION}.zip"


def _sanitize_js(text: str) -> str:
    """公开包默认配置：清空任何本地 Key；默认 Gemini 生图 + Gemini 点评（同一 Key）；也保留 ComfyUI 等选项。"""
    text = re.sub(r'const FL_KEY = "[^"]*";', 'const FL_KEY = "";', text)
    text = re.sub(r'const FL_BASE = "[^"]*";', 'const FL_BASE = "";', text)
    text = text.replace('img_provider: "auto", img_base_url: FL_BASE, img_api_key: FL_KEY, img_model: "",',
                        'img_provider: "gemini", img_base_url: "https://generativelanguage.googleapis.com", img_api_key: "", img_model: "gemini-2.5-flash-image",')
    text = text.replace('vlm_base_url: FL_BASE, vlm_api_key: FL_KEY, vlm_model: "",',
                        'vlm_base_url: "https://generativelanguage.googleapis.com/v1beta/openai/", vlm_api_key: "", vlm_model: "gemini-2.5-flash",')
    return text


def main():
    DIST.mkdir(exist_ok=True)
    out = DIST / ZIP_NAME
    files = [
        "webapp.py", "imagegen.py", "pose_check.py", "tech_check.py", "coach.py", "aesthetic_laion.py",
        "start_kigu.bat", "start_kigu.sh", "requirements_win.txt",
        "data/comfy_qwen2509_3img.api.json",
        "data/ref_latex_skin.jpg", "data/ref_cloth_skin.jpg",
        "models/pose_landmarker_lite.task",
        "prompts/kigurumi_coach.md",
    ]
    # 公开包只带 SFW 子集图库（不含 18+ 分类）；先确保 data_sfw 是最新的
    import subprocess, sys
    subprocess.run([sys.executable, str(ROOT / "tools" / "build_static.py")], cwd=str(ROOT), check=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for rel in files:
            p = ROOT / rel
            if p.exists():
                z.write(p, rel)
            else:
                print("  [跳过缺失]", rel)
        # SFW 图库元数据（在 zip 内仍叫 data/pose-zh.json / costume-zh.json，本地版直接可用）
        for fn in ("pose-zh.json", "costume-zh.json"):
            z.write(ROOT / "data_sfw" / fn, f"data/{fn}")
        # web/
        for f in ("index.html", "style.css"):
            z.write(ROOT / "web" / f, f"web/{f}")
        js = _sanitize_js((ROOT / "web" / "app.js").read_text(encoding="utf-8"))
        z.writestr("web/app.js", js)
        z.write(ROOT / "requirements_win.txt", "requirements.txt")
        # 公开说明 / 协议
        z.write(ROOT / "README_PUBLIC.md", "README.md")
        if (ROOT / "LICENSE").exists():
            z.write(ROOT / "LICENSE", "LICENSE")
        # 静态版构建工具（可选，供开发者重建 docs/）
        z.write(ROOT / "static" / "static_shim.js", "static/static_shim.js")
        z.write(ROOT / "tools" / "build_static.py", "tools/build_static.py")
    mb = out.stat().st_size / 1024 / 1024
    print(f"已生成 {out}（{mb:.1f} MB）")


if __name__ == "__main__":
    main()
