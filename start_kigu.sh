#!/usr/bin/env bash
# 娃照工坊 本地版 启动脚本（macOS / Linux）
# 用法：在终端里 cd 到本目录，然后 bash start_kigu.sh
set -e
cd "$(dirname "$0")"

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then PY="$c"; break; fi
  fi
done
if [ -z "$PY" ]; then
  echo "[错误] 没找到 Python 3.10+，请先安装 Python 3：https://www.python.org/downloads/ （macOS 可用 brew install python）"
  exit 1
fi

# 优先用项目内虚拟环境，避免污染系统 Python
if [ ! -d ".venv" ]; then
  "$PY" -m venv .venv 2>/dev/null || true
fi
if [ -x ".venv/bin/python" ]; then PY=".venv/bin/python"; fi

echo "正在检查运行依赖（第一次运行会自动安装，需几分钟）..."
if ! "$PY" -c "import fastapi, uvicorn, pydantic, cv2, numpy, PIL, requests" >/dev/null 2>&1; then
  "$PY" -m pip install --upgrade pip >/dev/null 2>&1 || true
  "$PY" -m pip install -r requirements_win.txt || "$PY" -m pip install -r requirements_win.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
fi

# 可选：姿势对比组件（装不上不影响使用）
if ! "$PY" -c "import mediapipe" >/dev/null 2>&1; then
  echo "正在安装可选的姿势对比组件 mediapipe（装不上不影响使用，会自动跳过）..."
  ("$PY" -m pip install mediapipe >/dev/null 2>&1 || "$PY" -m pip install mediapipe -i https://pypi.tuna.tsinghua.edu.cn/simple >/dev/null 2>&1) || true
fi

echo ""
echo "启动中… 浏览器会自动打开 http://127.0.0.1:8791/ （按 Ctrl+C 停止）"
echo "没有显卡也能用：参考板合成 / 画质检查 / 姿势对比 纯 CPU 可用。"
echo "AI 生图：网页右上角「模型设置」选 Gemini 并填免费 Key（aistudio.google.com/apikey）；有本地 ComfyUI 也可选 ComfyUI。"
echo ""
exec "$PY" webapp.py
