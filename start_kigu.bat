@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 娃照工坊 本地版

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 没找到 Python。请先安装 Python 3.10 或更高版本（安装时勾选 "Add python.exe to PATH"）：
  echo        https://www.python.org/downloads/
  pause
  exit /b 1
)

echo 正在检查运行依赖（第一次运行会自动安装，需几分钟）...
python -c "import fastapi, uvicorn, pydantic, cv2, numpy, PIL, requests, mediapipe" >nul 2>nul
if errorlevel 1 (
  python -m pip install --upgrade pip
  python -m pip install -r requirements_win.txt
  if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络后重试。
    pause
    exit /b 1
  )
)

echo.
echo 启动中… 浏览器会自动打开 http://127.0.0.1:8791/ （按 Ctrl+C 或关窗口停止）
echo 没有显卡也行：参考板合成 / 姿势对比 / 画质检查 纯 CPU 可用；AI 生图请在网页右上角「模型设置」选 Gemini（免费 Key）或接本地 ComfyUI。
echo.
python webapp.py
pause
