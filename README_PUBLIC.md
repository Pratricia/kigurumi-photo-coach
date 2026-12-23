# 娃照工坊（Kigurumi Photo Coach）

本地 / 静态网页版的 **kigurumi（着ぐるみ）娃照参考图 + 实拍对比** 小工具：
上传你的头壳照 → 选姿势 + 选服装 → 生成「头壳＋这套衣服＋这个姿势」的 AI 参考图 / 三合一参考板 → 按参考图去实拍 → 上传实拍做对比评分与改进建议。

- **图库**：姿势 495 条（公开 SFW 子集：全身单人・标准系 + 上半身・可爱系，5 视角）、服装约 1200 套（四季穿搭 / 泳装度假 / 派对礼服等；不含内衣睡衣与性感分类）
- **隐私**：头壳照只在本机 / 你的浏览器里处理；静态网页版不经过任何本站服务器
- **默认皮肤方案（本地版）**：「单次 · 假人皮」——露出的皮肤是冷白微粉、哑光平光的假人肤质（不追求真人写实皮，也不做皮）；体型跟随页面「体型」下拉（mature/curvy/petite/youthful/standard/tall）；头肩比跟随滑块

---

## 用法一：在线静态版（GitHub Pages，零安装）

1. 打开 Pages 地址（仓库 Settings → Pages → Source 选 `main /docs`，或由 Actions 自动部署；地址形如 `https://<你的用户名>.github.io/<仓库名>/`）。
2. 上传头壳照 → 选姿势、服装 → 点 **「合成参考板」**（纯浏览器本地合成 1800×1200 三图拼板，不需要任何 Key）。
3. 想要 AI 直接出参考图：右上角「模型设置」→ 生成提供方选 **Google Gemini 图像**，填自己的免费 API Key：
   - 到 <https://aistudio.google.com/apikey> 免费申请；
   - 默认模型 `gemini-2.5-flash-image`，浏览器直连 Google 接口（不需要服务器）；Key 只存在你自己浏览器的 localStorage。
4. **不想填 Key 也行（零门槛）**：点「合成参考板」后，参考图下方会出现「没接 API？也能零门槛出图」面板 —— ① 点「下载这张图」存好参考板；② 点「📋 复制提示词」（自动按你选的姿势/服装/体型/头肩比写好）；③ 点面板里的直链打开 **豆包 / 即梦 / 通义万相 / Gemini / ChatGPT / 腾讯元宝**，上传参考板图 + 粘贴提示词生成，保存成图；④ 回到本页点「📥 上传外部生成的结果图」把成品传回来当参考图，再去 ④ 传实拍对比。（支持多图上传的站点如 Gemini/ChatGPT 还可以用「头壳图 / 服装图 / 姿势图」三个按钮分开下载分别上传；整套流程无需任何 API Key。）
5. 实拍对比：静态版做**本地画质检查**（亮度/清晰度/偏色/高光溢出）；**填了 Gemini Key 时会自动附带 AI 点评**（生图和点评复用同一个 Key，浏览器直连 Google）；姿态骨架相似度对比目前只在「本地一键版」里有。

> 说明：Cloudflare Workers AI / OpenAI 兼容接口是否能在浏览器直连取决于对方是否允许跨域（CORS），被拦时请改用 Gemini，或自己部署一个 20 行的 Cloudflare Worker 代理后把 Base URL 填代理地址。

## 用法二：本地一键版（Windows / macOS / Linux，推荐）

下载 Releases 里的 `娃照工坊_本地一键版_v1.0.zip` 解压：

1. 装好 Python 3.10+（Windows 安装时勾选 *Add python.exe to PATH*；macOS/Linux 一般自带）。
2. 启动：
   - **Windows**：双击 `start_kigu.bat`；
   - **macOS / Linux**：终端里 `bash start_kigu.sh`（会自动建 `.venv` 虚拟环境）。
   首次会自动装依赖（默认源失败会自动换清华镜像，约 1–3 分钟），然后浏览器自动打开 `http://127.0.0.1:8791/`。
3. **开箱默认 = Gemini**（已预配置好地址和模型，只差填一个免费 Key）：右上角「模型设置」→ 生成提供方「Google Gemini 图像」→ 填 <https://aistudio.google.com/apikey> 申请的 Key → 保存。AI 点评不用另配，自动复用同一个 Key（`gemini-2.5-flash`）。
4. 不需要显卡也能用：三合一参考板合成、画质检查、姿势对比都是 CPU 完成（`mediapipe` 是可选组件，装不上会自动跳过；姿势力检测/姿势对比不可用时其余功能照常）。
5. 其它可选提供方（同一个下拉里）：
   - **本地 ComfyUI**（有 N 卡 8GB+ 显存更佳）：免费不限次、照片不出本机；需自备 ComfyUI + Qwen-Image-Edit-2509 相关模型；
   - **OpenAI 兼容 GPT Image**：任何兼容 `/images/edits` 的网关（硅基流动 / 通义 / 豆包方舟 / OpenRouter / 自建中转等），填 Base URL + Key + 模型名；接口不支持 edits 时会自动降级「视觉描述 + 文生图」；
   - **Cloudflare Workers AI**：填 Account ID + API Token（FLUX.2 多图参考，有免费额度）。
6. 本地版含「皮肤方案」下拉：
   - **单次 · 假人皮（默认）**：冷白微粉、哑光平光假肤（一轮出图，速度快、最稳）；
   - **两段式 · 哑光布皮 / 两段式 · 湿亮乳胶皮**：先出身体底图再换装（带自动质检+重试）；
   - **单次 · 皮肤说法 / 材质说法**：实验选项。

## 图库与 18+ 内容说明

- 本仓库只含**公开 SFW 子集**的姿势/服装元数据；图片不打包进仓库，运行时从上游项目 CDN 读取。
- 原始图库来自开源项目 [`anhao/ai-pose-gallery-zh`](https://github.com/anhao/ai-pose-gallery-zh)（MIT / 个人学习用，版权归原作者）；原图库里另有「性感系 / 双人缠绵 / 内衣睡衣 / 性感穿搭」等成人向内容，**没有**收录在本仓库。
- 18+ 扩展内容请自行从上游获取并在本地使用；请遵守所在地区法律与平台规则（仅限成年人、自愿、自己玩；不要商用、不要换脸、不要倒卖）。

## 安全与隐私（自查结论）

- **没有任何 Key / 私人照片进仓库或 Release**：仓库历史、`docs/`、本地一键版 zip 都已检查，不含 API Key、不含头壳照、不含 18+ 完整图库（只有公开 SFW 子集元数据；图片运行时走 CDN）。
- **API Key 只存在你自己的浏览器里**（localStorage），只由浏览器直接发给你选择的 Google Gemini（或你填的其它接口）；本项目的任何服务器都收不到。公共电脑上用完请在「模型设置 → 重置为默认配置」清掉。
- **静态网页版**（GitHub Pages）没有自己的后端，页面加了 Content-Security-Policy（只允许同源脚本、禁止内嵌对象/外站提交），模型/接口返回的文字都会先转义再显示，Markdown 只放行有限的排版标签，外部链接带 `rel="noopener"`。
- **本地版**只监听 `127.0.0.1`（别人的电脑/外网连不上）；不要把它用隧道/端口映射直接暴露到公网（没有登录鉴权和限流）；生成的缓存/参考图/报告都在本机目录里。
- 建议：不要在仓库 / 网页 / 截图里贴自己的真实 API Key、头壳原图或带个人信息的实拍；18+ 扩展包只放本地自己用，别提交到公开仓库。

## 已知限制

- 皮肤「假人皮」是提示词写法，单次出图成功率较高但非 100%：偶发露肩款鬓发被画成细辫、个别鞋子透视偏大、大衣/包/帽等配件偶尔带不上；不满意重试一次即可。
- 静态版不含姿势对比（MediaPipe 在后端跑）与 AI 点评；仅做本地画质检查。
- 本地 Qwen-Image-Edit-2509（Q4 量化 + Lightning 4 步）在 8GB 显存笔记本上约 4–13 分钟/张，具体看机器。

## 致谢

- 姿势/服装图库：[anhao/ai-pose-gallery-zh](https://github.com/anhao/ai-pose-gallery-zh)
- 本地生图：[ComfyUI](https://github.com/comfyanonymous/ComfyUI)、[Qwen-Image-Edit-2509](https://github.com/QwenLM/Qwen-Image)、GGUF 量化与 Lightning LoRA
- 姿态检测：MediaPipe / RTMLib（RTMPose）
