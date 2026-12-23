# Kigurumi 照片教练（现成工具拼装版）

用现成项目拼出来的「娃照/烧照」拍摄助手：**技术质检 + 姿势/服装参考 + VLM 摄影教练点评 + 下次拍摄处方**。
不做个性化评分模型、不训练、不收集数据集；头壳（脸）只粗筛，不评美丑。

## 它由哪几块拼成

| 模块 | 现成项目/工具 | 本目录文件 |
|---|---|---|
| 技术质检（清晰度/曝光/白平衡/高光/噪点/饱和） | OpenCV 规则 | `tech_check.py` |
| 姿态几何（肩线/胯线/躯干倾斜/肩胯比/躯干腿比） | MediaPipe Pose（可选安装） | `pose_check.py` |
| 通用美学排序（辅助，可不用） | LAION improved-aesthetic-predictor | `aesthetic_laion.py` |
| 拍摄点评 + 下次拍摄处方 | 任意 OpenAI 兼容的视觉大模型（GPT-4o / Claude / Gemini / Qwen-VL…） | `coach.py` + `prompts/kigurumi_coach.md` |
| 姿势/服装/人像参考 | **anhao/ai-pose-gallery-zh**（10.8k★，1,439 姿势 + 3,224 服装 + 1,499 人像，含 18+ 性感系/内衣类，白模+深度图，在线 Studio） | `coach.py refs` |
| 备选姿势/机位工具 | PoseMy.Art、shisei、posewear、open-pose-editor、posemuse | `coach.py refs` |

## 娃照工坊（可视化界面，推荐）

```powershell
cd D:\项目集\34\kigurumi-photo-coach
python webapp.py
```

自动打开 `http://127.0.0.1:8791/`（端口被占用自动往后找）。思路：把 ai-pose-gallery-zh 的「人像 + 服装 + 姿势」三合一里的**人像槽换成"我的头壳"**，不用写提示词。

1. **① 我的头壳**：上传你的头壳照片（自动保存在本机浏览器"头壳库"，可存多个切换）
2. **② 选姿势和衣服**：内置 1,439 条姿势（全身标准/性感系/上半身/双人 18+；5 视角＝拍摄角度；可按类型/分类/角度/关键词筛）+ 1,407 套服装（四季/内衣睡衣/性感穿搭/泳装/礼服，可搜"黑丝/女仆/JK/睡衣…"）。缩略图走 jsdmirror CDN。
3. **③ 参考图**：
   - 「合成参考板」：服务端拼 1800×1200 三合一参考板（① 头壳 | ② 服装 | ③ 姿势），不用任何模型，离线可用
   - 「AI 生成参考图」：右上角「模型设置」选提供方：
     - **自动适配（默认，推荐）**：逐级尝试 ① **Cloudflare Workers AI · FLUX.2 多图参考直出** → ② **本机 ComfyUI（如果正在运行）** → ③ **freellmapi 视觉描述 + 文生图**（兜底）。
       - ① Cloudflare FLUX.2：把【头壳照片】【服装图】【姿势图】三张图作为 `input_image_0/1/2` 直接发给 FLUX.2（`@cf/black-forest-labs/flux-2-klein-9b`）。freellmapi 自己的 `/v1/images/generations` 只转发文字 prompt（图片字段会被丢掉），所以这里直接调用本机 freellmapi 里同一个 Cloudflare 账号的 FLUX.2 多图接口：Account ID / API Token 留空时自动从本机 Docker 的 freellmapi 配置读取（只读），也可手填或换账号。免费额度 10,000 神经元/天：9B 约 1460/张，4B 约 116/张（头壳容易走样），dev 约 9560/张（极贵）。额度用完会冷却 20 分钟并自动降到 ②。
     - **本地 ComfyUI（免费不限次 · 已在本机装好）**：`D:\ComfyUI`，ComfyUI 0.49.0 + Python 3.13 venv（torch 2.11.0+cu128）+ ComfyUI-GGUF 节点。启动：双击 `D:\ComfyUI\run_comfyui.bat`（端口 8188，带 `--cache-none --disable-pinned-memory`，适合 16GB 内存）。模型（都在 `D:\ComfyUI\ComfyUI\models`）：`unet/Qwen-Image-Edit-2509-Q4_K_M.gguf`（13.07GB，默认，质量好）+ `Q3_K_M.gguf`（9.76GB，备用）、`text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors`、`vae/qwen_image_vae.safetensors`、`loras/Qwen-Image-Edit-2509-Lightning-4steps|8steps-V1.0-bf16.safetensors`。内置预设 `data/comfy_qwen2509_3img.api.json`（上游同款三图工作流 + 改进）：头壳、服装作为像素级参考；**姿势**先用 RTMPose（`rtmlib`，深度图检测，失败退回 MediaPipe）生成 OpenPose 彩色骨架图，再作为第三路像素参考喂给模型（实测直接给线稿人偶只做语义参考时模型基本无视姿势；给线稿像素参考又会照搬关节球；给彩色骨架像素参考姿势能跟上且没有线条残留）。`rtmlib`/`onnxruntime` 用系统 Python 装在用户目录（`pip install rtmlib onnxruntime`）。生成速度（RTX 4070 Laptop 8GB + 16GB 内存）：4 步约 3–5 分钟/张，8 步约 6–9 分钟/张（默认 8 步，可在设置改 4 步；像素默认 0.8MP）。**参考图预处理**：头壳照片会先用 MediaPipe 五官关键点自动裁成「头壳特写」（只留头壳+假发+头饰），去掉原图里的衣服/道具/姿势，避免灯笼等道具残留和头身比例被原图带偏；提示词里另加了「头壳绝对不要改（无鼻孔/无呼吸孔/不重绘五官/底色明暗哑光质感与图1一致、不加腮红油光）」「脖子以下全是肤色薄弹力布料打底衣（带拼缝线：脖子两侧、上臂/小臂内侧、手腕与手侧边、大腿/腿内侧、脚踝）」「完整连续的真人身体，不要人偶关节/球形关节/木偶质感」「头肩比按滑块值」等约束。**头肩比滑块**在页面第③步上方（0.85–1.45，头壳宽度÷肩宽，默认 1.15），拖动后数值会写进提示词（如 1.30 → “头明显比肩宽，动漫大头比例” + 对应头身比），并记在 localStorage `kigu_head_scale`。**体型下拉框**也在第③步上方（localStorage `kigu_body_type`，默认 `mature` 成女・成熟）：`mature` 成女成熟 / `curvy` 丰满曲线 / `standard` 标准匀称 / `youthful` 少女感（偏瘦成年女性）/ `petite` 娇小纤细（成年小个子）/ `tall` 高挑模特；全部为成年女性体型，会改写提示词里的肩宽、胸围、腰胯、腿长描述（实测 mature 胸大曲线明显，youthful 胸平肩窄偏瘦）。**实测结论**：头壳（假发/瞳色/头饰/无鼻孔面具脸）和服装还原很稳；坐姿等大幅姿势能跟上（测试「后仰坐・单膝立起」很准），但部分复杂姿势（如「单腿站立抱膝」）模型会按服装自然垂坠处理、没完全照骨架，遇到这种情况可换姿势/换种子/调步数；皮肤目前更偏「光滑娃娃感」，薄布料的织纹/褶皱质感还不明显。**2026-12-21 更新**：① 头肩比滑块范围扩到 **0.85–2.00**、默认 **2.00**（实测 1.0→1.5 头会变大，1.5 以上纯提示词推不动；2.0 配强描述 + 8 步可出“头极大/约两倍肩宽”，但同提示词换种子仍会飘，需要重试）；② 提示词从 ~1500 字压到 **~460 字、6 条编号短句**（头壳 → 身体/体型/头肩比 → 打底衣缝合线 → 服装 → 姿势 → 风格），身体/服装/姿势/头大小更稳，但本地 Q4 量化 + 8 步蒸馏模型仍会把头壳脸“写实化”（厚唇/眼线等），纯提示词无法根治；③ 试过“蒙版锁脸 + 外圈重绘”（锁内圈椭圆、模型补全其余），因模型不会把锁定补丁当成头、会另画一个头而失败，该方案未启用（代码里保留 `build_face_lock_inputs` 函数，预设已移除）；④ 结论：本地软限制路线 + 尽量精简单条约束 + 8 步 + 不满意就重试 1–2 次；要脸完全稳定需云端原版模型/更强模型，或蒙版锁死（限正面角度）。
自定义 workflow 支持占位符 `{{prompt}} {{head_image}} {{costume_image}} {{pose_image}} {{image}} {{seed}} {{megapixels}} {{lora_name}} {{steps}}`，没写占位符时按 LoadImage 文件名/顺序自动对应。

     **2026-12-23 更新：皮肤方案 = 两段式（湿亮乳胶皮 / 哑光布皮）**。实测单次生成里，把露肤“当皮肤写”会画成真人白皮；把参考图“当乳胶皮/布皮（肌着）写”又会让模型拿它顶替服装图里的衣服（尤其白色/浅色衣服）。所以本地 ComfyUI 改成**两段式**（模型设置 → 本地 ComfyUI → 「皮肤方案」下拉，默认「两段式 · 哑光布皮」（按 08 方案））：
     - **两段式 · 湿亮乳胶皮（`comfy_skin=two_latex`，默认）**：① 身体底图：图1=头壳、图2=`data/ref_latex_skin.jpg`（FLUX 生成的浅象牙白高光乳胶紧身衣参考）、图3=姿势骨架 → 只生成“头壳+脖子以下浅象牙白湿亮乳胶身体”（带手套/连脚袜套/腕踝收口）；② 换装：图1=第一步成品、图2=纯服装图、图3=同一姿势骨架 → 把图2整套衣服穿在乳胶身体外面，没被衣服盖住的脖子/锁骨/肩膀/手/大腿/小腿保持图1的湿亮乳胶质感（提示词不再出现“皮肤”二字，改为“身体表面材质”）。
     - **两段式 · 哑光布皮（`comfy_skin=two_cloth`）**：流程同上，参考图换 `data/ref_cloth_skin.jpg`（从入替肌全身展示图裁出的脖子以下全身，浅肉粉哑光布质），提示词用“浅肉粉色哑光布质皮肤（入替肌/肌着）”。
     - 单张要跑 **2 轮 ComfyUI**（约 10–20 分钟/轮，共 20–40 分钟）；第二步有随机性（偶发衣服没穿上、面具脸变笑嘴或白板），不满意重试即可。
     - 其他选项：`单次 · 皮肤说法`（`single`→`skin_right`：图2=服装+乳胶参考拼图，衣服稳但露肤更像光滑白皮）；`单次 · 材质说法`（`single_material`→`material_right`：实验，容易吞衣服）。
     - 调试：`settings.comfy_latex_layout` 可直接指定 `latex_only / cloth_only / dress2 / dress2_cloth / costume_right / skin_right / latex2_right / material_right / cloth_right / head_below`（测试脚本用，传了它就不走 `comfy_skin` 两段式包装）。原始头壳测试图：`data/head_src.jpg`（2448×3264 原图，自动裁出 782×1024 头壳特写）。成图样例与说明见 `gen/最终方案10套/`。
     - **降级路线（freellmapi · 视觉描述 + 文生图）**：只把【头壳照片】发给视觉模型写英文外观描述 → 拼上服装+姿势信息 → 调 `/v1/images/generations` 文生图。**头壳只是近似还原，质量一般，仅作兜底**。
     - **OpenAI 兼容 GPT Image**（`/images/edits`，能带参考图）、**Google Gemini 图像**（能带参考图）。
     - 「模型设置」里的「检测接口和可用模型」按钮：一键确认 Base URL/Key 与 Cloudflare 多图参考是否可用，并列出自动挑出的视觉模型 / 生图模型优先顺序。Base URL 可只填到域名（自动补 `/v1`），也可直接粘贴完整端点。
4. **④ 实拍对比**：上传实拍 → 服务端用 MediaPipe PoseLandmarker 对比参考图与实拍的姿势（肩/手臂/躯干/腿）、构图位置与人物大小，给综合像度（姿势 55% + 构图 20% + 画质 25%）、分项条、人话提示；再调用 OpenAI 兼容 VLM（模型设置第二栏，默认同上 freellmapi）输出"像度总分 / 哪里最像 / 差距 Top3 / 下次拍怎么改"。模型名留空会自动探测并按「限流 / 拒图 / 不支持图片 / 超时 / 连不上」自动换下一个模型；**AI 线路全挂时自动降级为程序按姿势/构图/画质生成的基础建议**，不会白屏。对比记录自动存进 `reports/compare_*.md`，右侧历史可回看。

> freellmapi 说明：`/v1/chat/completions` 与 `/v1/images/generations` 可用；`/v1/images/edits` 不支持。实测可用的视觉模型别名：`sensenova-6.8-flash-lite`、`claude-opus-4-5`、`claude-sonnet-4-5`、`claude-haiku-4-5`、`auto`（freellmapi 侧会限流/冷却，应用已自动轮换）。文生图用 `auto` 即可。

依赖：`opencv-python numpy pillow requests fastapi uvicorn`，姿态对比另需 `mediapipe`（已 `--user` 安装 1.5.0；模型 `models/pose_landmarker_lite.task` 已下载，首次会复制到临时 ASCII 路径避免中文路径问题）。
参考库数据：`data/pose-zh.json`、`data/costume-zh.json`（来自 anhao/ai-pose-gallery-zh，MIT/个人学习用）；缩略图缓存 `data/cache/`，参考板在 `refs/`，AI 生成图在 `gen/`。

### 旧的命令行 / 技术质检版仍保留
`python coach.py check img --mode normal|sexy`、`coach.py refs`、`aesthetic_laion.py`、`prompts/kigurumi_coach.md` 仍可用，见下。

## 安装

```powershell
cd D:\项目集\34\kigurumi-photo-coach
pip install -r requirements.txt
# 可视化界面（本机已装可跳过）：
pip install fastapi uvicorn
# 可选（姿态几何）：
pip install mediapipe
```

## 命令行用法

### 1) 看参考图库与筛选建议

```powershell
python coach.py refs --mode sexy     # 烧照：性感系 399 / 双人 275 / 内衣睡衣 199 / 性感穿搭 140
python coach.py refs --mode normal   # 正常照：全身标准 365 / 上半身 400 / 日常四季
```

在线直接逛：<https://ai-pose-gallery.anhao.app/>（默认 SFW 安全模式；18+ 分类需成年后自己解锁）。
想生成「人像+服装+姿势」三合一参考拼图：用它的 Studio（可接 Gemini / GPT Image / 通义万相 / 豆包 / 本地 ComfyUI）。
想在本机/Agent 里检索姿势库：

```bash
git clone --depth 1 https://github.com/anhao/ai-pose-gallery-zh.git ~/ai-pose-gallery-zh
# 按它的 README 把 skills/*-reference* 软链到 Agent 的 skills 目录（如 ~/.claude/skills/）
```

### 2) 分析照片（技术质检 + 可选姿态 + 可选美学分）

```powershell
python coach.py check .\photo1.jpg --mode normal --info "身高172 肩宽42 肤色中性 想走日常少女风"
python coach.py check .\a.jpg .\b.jpg .\c.jpg --mode sexy --pose
```

- 不加 `--vlm`：只做技术质检 + 导出 `reports/prompt_*.md`（把 System/User 两段和照片一起发给任意能看图的模型即可）。
- 加 `--vlm` 并设置环境变量：自动调用视觉模型输出完整点评。

### 3) 接 VLM（OpenAI 兼容接口）

```powershell
$env:VLM_API_KEY="sk-..."
$env:VLM_BASE_URL="https://api.openai.com/v1"   # 可换成通义/硅基流动/OpenRouter/本地 vLLM 等兼容地址
$env:VLM_MODEL="gpt-4o"
python coach.py check .\a.jpg .\b.jpg --mode sexy --vlm --info "烧照，想走黑丝御姐，室内窗边"
```

没配 key 也能用：`check` 会生成 `reports/prompt_*.md`，复制给任意 VLM + 照片即可。

### 4) 可选：LAION 通用美学分（只做同组排序）

1. 去 <https://github.com/christophschuhmann/improved-aesthetic-predictor> 下载 `sac+logos+ava1-l14-linearMSE.pth`，放到 `weights/` 下。
2. `python coach.py check .\a.jpg .\b.jpg --aes`（第一次会下载 CLIP ViT-L/14，约 1.7GB）。

注意：这是通用美学分，对 kigurumi 不可靠，只用来给同一组照片做相对排序，不评头壳。

## 输出

- 控制台摘要：技术分、问题提示、LAION 排序、VLM 点评。
- `reports/report_<mode>_<时间>.md`：完整报告（技术质检 + 姿态几何 + VLM 点评 + 下次拍摄处方）。
- `reports/report_<mode>_<时间>.json`：所有原始指标，方便以后批量统计。
- 未调用 VLM 时：`reports/prompt_<mode>_<时间>.md`（可直接粘贴）。

## 口径（重要）

- **头壳不评美丑**：只粗筛比例、佩戴、假发发际线、脏污/划伤、反光；不进总分。头壳会换、会迭代，评分只落在不过时的方面。
- 评分维度（满分 100）：姿态与体态 25 / 服装与造型 20 / 光线与反光 20 / 构图与机位 15 / 场景与氛围 10 / 色调与后期 10。
- 不评拍摄者身份/心理，不说教。
- **18+ 内容**：仅限成年人、自愿、自己玩；敏感照片建议用本地 VLM（如 Qwen-VL / InternVL 本地部署）或裁脸/打码后再上传云端；TF 图库/参考图不要商用、不要换脸、不要倒卖。

## 下一步可接的现成项目

- ComfyUI + ControlNet（OpenPose / Depth）：把 ai-pose-gallery-zh 的白模/深度图当条件，生成“参考预览图”；或直接看 `open-pose-editor`。
- `PoseMy.Art`：免费网页 3D 白模，调姿势、机位高度、焦段、体型，截图当参考卡。
- `Bricks-Don/posemuse`：手机/摄像头实时叠姿势参考，对齐后自动拍（新项目，0★ 但方向对）。
