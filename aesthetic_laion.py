# -*- coding: utf-8 -*-
"""可选：LAION improved-aesthetic-predictor（CLIP ViT-L/14 + MLP）给照片打美学分。
注意：这是通用美学分（偏向 LAION/摄影平均口味），只适合给同一组照片做相对排序，
不代表 kigurumi 专门审美，也不评头壳。权重来自：
https://github.com/christophschuhmann/improved-aesthetic-predictor
（文件 sac+logos+ava1-l14-linearMSE.pth，放到本目录 weights/ 下即可）
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

from tech_check import _imread_unicode


def _make_mlp():
    import torch.nn as nn

    class MLP(nn.Module):
        def __init__(self):
            super().__init__()
            self.layers = nn.Sequential(
                nn.Linear(768, 1024), nn.Dropout(0.2), nn.ReLU(),
                nn.Linear(1024, 128), nn.Dropout(0.2), nn.ReLU(),
                nn.Linear(128, 64), nn.Dropout(0.1), nn.ReLU(),
                nn.Linear(64, 16), nn.ReLU(),
                nn.Linear(16, 1),
            )

        def forward(self, x):
            return self.layers(x)

    return MLP()


def score_images(paths: list[str], weights: str, model_name: str = "openai/clip-vit-large-patch14") -> list[tuple[str, float]]:
    import torch

    wpath = Path(weights)
    if not wpath.exists():
        raise FileNotFoundError(
            f"找不到权重文件 {wpath}。去 https://github.com/christophschuhmann/improved-aesthetic-predictor "
            "下载 sac+logos+ava1-l14-linearMSE.pth 放到 weights/ 下。"
        )
    from transformers import CLIPModel, CLIPProcessor
    from PIL import Image

    device = "cuda" if torch.cuda.is_available() else "cpu"
    MLP = _make_mlp
    processor = CLIPProcessor.from_pretrained(model_name)
    clip = CLIPModel.from_pretrained(model_name).to(device).eval()
    mlp = MLP().to(device).eval()
    state = torch.load(str(wpath), map_location=device)
    if isinstance(state, dict) and "state_dict" in state:
        state = state["state_dict"]
    mlp.load_state_dict(state)

    out = []
    with torch.no_grad():
        for p in paths:
            img = Image.fromarray(_imread_unicode(p)[:, :, ::-1]).convert("RGB")
            inputs = processor(images=img, return_tensors="pt").to(device)
            feat = clip.get_image_features(**inputs)
            feat = feat / feat.norm(dim=-1, keepdim=True)
            s = float(mlp(feat).item())
            out.append((p, round(s, 3)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--weights", default=str(Path(__file__).parent / "weights" / "sac+logos+ava1-l14-linearMSE.pth"))
    ap.add_argument("--model", default="openai/clip-vit-large-patch14")
    args = ap.parse_args()
    try:
        res = score_images(args.images, args.weights, args.model)
    except Exception as e:
        print(f"[跳过] {e}")
        return
    for p, s in sorted(res, key=lambda x: -x[1]):
        print(f"{s:6.3f}  {p}")
    print("说明：通用美学分，只做同组照片相对排序；不评头壳，不代表 kigurumi 专门审美。")


if __name__ == "__main__":
    main()
