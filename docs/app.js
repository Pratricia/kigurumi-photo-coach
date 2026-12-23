/* 娃照工坊 · 前端逻辑 */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
  const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  const FL_KEY = ""; // 本机 API Key 请勿提交到公开仓库；需要时在页面「模型设置」里临时填写
  const FL_BASE = "";
  const DEFAULT_SETTINGS = {
    img_provider: "gemini", img_base_url: "https://generativelanguage.googleapis.com", img_api_key: "", img_model: "gemini-2.5-flash-image",
    img_vision_model: "", img_t2i_model: "auto",
    cf_model: "flux-2-klein-9b", cf_account_id: "", cf_api_token: "",
    comfy_url: "http://127.0.0.1:8188", comfy_workflow: "", comfy_preset: "qwen2509", comfy_megapixels: 0.8, comfy_timeout: 1500,
    comfy_lora: "4steps", comfy_pose_mode: "keypoints", comfy_skin: "single_doll",
    vlm_base_url: "https://generativelanguage.googleapis.com/v1beta/openai/", vlm_api_key: "", vlm_model: "gemini-2.5-flash", vlm_timeout: 120,
  };
  const SETTINGS_LS_KEY = "kigu_settings8";
  function loadSettings() {
    try { return Object.assign({}, DEFAULT_SETTINGS, JSON.parse(localStorage.getItem(SETTINGS_LS_KEY) || "{}")); }
    catch { return Object.assign({}, DEFAULT_SETTINGS); }
  }

  const state = {
    catalog: { poses: [], costumes: [] },
    posesById: {}, costumesById: {},
    shells: [],
    head: null,            // {id?, name, dataUrl}
    pose: null, costume: null,
    show18: false,
    poseF: { system: "全身单人・标准系", category: "全部", angle: "全部", q: "", limit: 48 },
    costumeF: { category: "全部", q: "", limit: 48 },
    ref: null,             // {type:'collage'|'ai', name, data_url, prompt}
    real: null,            // {name, dataUrl}
    compare: null,
    settings: loadSettings(),
    headScale: (() => { const v = parseFloat(localStorage.getItem("kigu_head_scale") || "2.00"); return isFinite(v) ? Math.min(2.0, Math.max(0.85, v)) : 2.0; })(),
    bodyType: (localStorage.getItem("kigu_body_type") || "mature"),
    busy: false,
  };

  /* ---------- 头肩比滑块 ---------- */
  function headScaleDesc(r) {
    if (r <= 0.95) return "头比肩窄（偏写实比例，头偏小）";
    if (r <= 1.08) return "头与肩差不多宽（自然比例）";
    if (r <= 1.22) return "头比肩略宽（偏动漫比例）";
    if (r <= 1.36) return "头明显比肩宽（动漫大头比例）";
    if (r <= 1.52) return "头比肩宽很多（明显的大头动漫比例）";
    if (r <= 1.70) return "头比肩宽非常多（夸张大头，接近 Q 版）";
    if (r <= 1.90) return "头巨大（宽度接近肩宽两倍）";
    return "头极大（宽度约为肩宽两倍，极夸张大头）";
  }
  function updateHeadScaleUI() {
    const el = $("#headScale"); if (!el) return;
    el.value = state.headScale;
    $("#headScaleVal").textContent = Number(state.headScale).toFixed(2);
    $("#headScaleHint").textContent = headScaleDesc(state.headScale);
    const bt = $("#bodyType"); if (bt) bt.value = state.bodyType || "mature";
  }

  /* ---------- toast ---------- */
  function toast(msg, type = "") {
    const el = document.createElement("div");
    el.className = "toast " + type; el.textContent = msg;
    $("#toastWrap").appendChild(el);
    setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity .25s"; setTimeout(() => el.remove(), 260); }, 2800);
  }

  /* ---------- markdown ---------- */
  function inlineMd(s) {
    return esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  }
  function renderMarkdown(md) {
    const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
    const out = []; let i = 0;
    const isSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(l);
    const row = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(x => x.trim());
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      const h = line.match(/^(#{1,4})\s+(.*)$/);
      if (h) { out.push(`<h${h[1].length}>${inlineMd(h[2])}</h${h[1].length}>`); i++; continue; }
      if (line.trim().startsWith("|") && i + 1 < lines.length && isSep(lines[i + 1])) {
        const head = row(line); i += 2; const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) { rows.push(row(lines[i])); i++; }
        out.push("<table><thead><tr>" + head.map(c => `<th>${inlineMd(c)}</th>`).join("") + "</tr></thead><tbody>" + rows.map(r => "<tr>" + r.map(c => `<td>${inlineMd(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table>");
        continue;
      }
      if (/^\s*>\s?/.test(line)) { const b = []; while (i < lines.length && /^\s*>\s?/.test(lines[i])) { b.push(lines[i].replace(/^\s*>\s?/, "")); i++; } out.push(`<blockquote>${inlineMd(b.join(" "))}</blockquote>`); continue; }
      if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
        const ord = /^\s*\d+[.)]\s+/.test(line); const items = [];
        while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*([-*+]|\d+[.)])\s+/, "")); i++; }
        out.push(`<${ord ? "ol" : "ul"}>` + items.map(x => `<li>${inlineMd(x)}</li>`).join("") + `</${ord ? "ol" : "ul"}>`); continue;
      }
      const buf = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,4})\s+/.test(lines[i]) && !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i]) && !lines[i].trim().startsWith("|") && !/^\s*>\s?/.test(lines[i])) { buf.push(lines[i]); i++; }
      out.push(`<p>${inlineMd(buf.join(" "))}</p>`);
    }
    return out.join("\n");
  }

  /* ---------- 图片压缩 ---------- */
  function fileToDataUrl(file, maxSide = 1280, quality = 0.9) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        try {
          const scale = Math.min(1, maxSide / Math.max(img.naturalWidth, img.naturalHeight));
          const w = Math.max(1, Math.round(img.naturalWidth * scale)), h = Math.max(1, Math.round(img.naturalHeight * scale));
          const c = document.createElement("canvas"); c.width = w; c.height = h;
          const ctx = c.getContext("2d"); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, w, h); ctx.drawImage(img, 0, 0, w, h);
          URL.revokeObjectURL(url);
          resolve(c.toDataURL("image/jpeg", quality));
        } catch (e) { URL.revokeObjectURL(url); reject(e); }
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("无法读取图片")); };
      img.src = url;
    });
  }

  /* ---------- 头壳 ---------- */
  function loadShells() {
    try { state.shells = JSON.parse(localStorage.getItem("kigu_shells") || "[]"); } catch { state.shells = []; }
  }
  function persistShells() {
    try { localStorage.setItem("kigu_shells", JSON.stringify(state.shells)); return true; }
    catch { toast("头壳库本地保存失败（浏览器空间不足），本次仍可使用", "err"); return false; }
  }
  function setHead(item, save = true) {
    state.head = item;
    if (save && item) {
      // 存进头壳库（最多 6 个，压缩到 768）
      fileToDataUrlFromUrl(item.dataUrl, 768, 0.86).then(small => {
        const exists = state.shells.find(s => s.dataUrl === small);
        if (!exists) {
          state.shells.unshift({ id: "sh_" + Date.now(), name: item.name || "我的头壳", dataUrl: small });
          state.shells = state.shells.slice(0, 6);
          persistShells();
        }
        renderShellSaved();
      }).catch(() => {});
    }
    clearDownstream();
    renderShell();
    renderShellSaved();
  }
  function fileToDataUrlFromUrl(url, maxSide, quality) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        const scale = Math.min(1, maxSide / Math.max(img.naturalWidth, img.naturalHeight));
        const w = Math.max(1, Math.round(img.naturalWidth * scale)), h = Math.max(1, Math.round(img.naturalHeight * scale));
        const c = document.createElement("canvas"); c.width = w; c.height = h;
        const ctx = c.getContext("2d"); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, w, h); ctx.drawImage(img, 0, 0, w, h);
        resolve(c.toDataURL("image/jpeg", quality));
      };
      img.onerror = () => reject(new Error("bad image"));
      img.src = url;
    });
  }
  async function addShellFile(file) {
    if (!file || !file.type.startsWith("image/")) { toast("请选图片文件", "err"); return; }
    try {
      const dataUrl = await fileToDataUrl(file, 1280, 0.9);
      setHead({ name: file.name || "粘贴的头壳", dataUrl });
      toast("头壳已添加", "ok");
    } catch (e) { toast("读取头壳图片失败：" + e.message, "err"); }
  }
  function renderShell() {
    const has = !!state.head;
    $("#shellEmpty").classList.toggle("hidden", has);
    $("#shellPreview").classList.toggle("hidden", !has);
    if (has) $("#shellImg").src = state.head.dataUrl;
  }
  function renderShellSaved() {
    const wrap = $("#shellSaved");
    if (!state.shells.length) { wrap.innerHTML = `<div class="empty-mini">还没有保存的头壳，传一张就会出现在这里</div>`; return; }
    wrap.innerHTML = "";
    state.shells.forEach((sh, i) => {
      const el = document.createElement("div");
      el.className = "saved-shell" + (state.head && state.head.dataUrl === sh.dataUrl ? " active" : "");
      el.innerHTML = `<img src="${sh.dataUrl}" alt=""/><div class="sn">${esc(sh.name || "头壳")}</div><button class="sx" title="删除">✕</button>`;
      el.addEventListener("click", (e) => {
        if (e.target.classList.contains("sx")) return;
        setHead({ name: sh.name, dataUrl: sh.dataUrl }, false);
        toast("已切换到保存的头壳");
      });
      el.querySelector(".sx").addEventListener("click", (e) => {
        e.stopPropagation();
        state.shells.splice(i, 1); persistShells(); renderShellSaved();
        if (state.head && state.head.dataUrl === sh.dataUrl) { state.head = null; clearDownstream(); renderShell(); }
      });
      wrap.appendChild(el);
    });
  }

  /* ---------- 清空下游 ---------- */
  function clearDownstream() {
    state.ref = null; state.compare = null;
    $("#refStage").classList.add("hidden"); $("#genError").classList.add("hidden");
    $("#compareResult").classList.add("hidden");
  }

  /* ---------- 目录加载 ---------- */
  async function loadCatalog() {
    try {
      const r = await fetch("/api/catalog");
      const d = await r.json();
      state.catalog.poses = d.poses || []; state.catalog.costumes = d.costumes || [];
      state.posesById = {}; state.catalog.poses.forEach(p => state.posesById[p.id] = p);
      state.costumesById = {}; state.catalog.costumes.forEach(c => state.costumesById[c.id] = c);
      initFilters();
    } catch (e) { toast("姿势/服装库加载失败：" + e.message, "err"); }
  }
  function uniq(arr) { return [...new Set(arr)]; }
  const SYSTEM_ORDER = ["全身单人・标准系", "全身单人・性感系", "上半身单人", "双人缠绵"];
  function initFilters() {
    const systems = SYSTEM_ORDER.filter(s => state.catalog.poses.some(p => p.system === s));
    state.systems = systems;
    renderPoseSystemChips();
    renderCostumeCategoryChips();
    renderPoseGrid(); renderCostumeGrid();
  }
  function renderPoseSystemChips() {
    const wrap = $("#poseSystemChips"); wrap.innerHTML = "";
    let systems = state.systems.filter(s => state.show18 || s !== "双人缠绵");
    if (!systems.includes(state.poseF.system)) { state.poseF.system = systems[0]; state.poseF.category = "全部"; renderPoseCategoryChips(); }
    systems.forEach(s => {
      const b = document.createElement("button");
      b.className = "chip" + (state.poseF.system === s ? " on" : ""); b.type = "button";
      b.textContent = s + (s === "双人缠绵" ? "（18+）" : "");
      b.addEventListener("click", () => { state.poseF.system = s; state.poseF.category = "全部"; state.poseF.limit = 48; renderPoseSystemChips(); renderPoseCategoryChips(); renderPoseGrid(); });
      wrap.appendChild(b);
    });
  }
  function renderPoseCategoryChips() {
    const wrap = $("#poseCategoryChips"); wrap.innerHTML = "";
    const cats = uniq(state.catalog.poses.filter(p => p.system === state.poseF.system).map(p => p.category));
    ["全部", ...cats].forEach(c => {
      const b = document.createElement("button");
      b.className = "chip" + (state.poseF.category === c ? " on" : ""); b.type = "button"; b.textContent = c;
      b.addEventListener("click", () => { state.poseF.category = c; state.poseF.limit = 48; renderPoseCategoryChips(); renderPoseGrid(); });
      wrap.appendChild(b);
    });
    const aWrap = $("#poseAngleChips"); aWrap.innerHTML = "";
    const angles = ["全部", ...uniq(state.catalog.poses.map(p => p.angle))];
    angles.forEach(a => {
      const b = document.createElement("button");
      b.className = "chip" + (state.poseF.angle === a ? " on" : ""); b.type = "button"; b.textContent = a;
      b.addEventListener("click", () => { state.poseF.angle = a; state.poseF.limit = 48; renderPoseCategoryChips(); renderPoseGrid(); });
      aWrap.appendChild(b);
    });
  }
  function filteredPoses() {
    const f = state.poseF; const q = f.q.trim().toLowerCase();
    return state.catalog.poses.filter(p => {
      if (p.system !== f.system) return false;
      if (f.category !== "全部" && p.category !== f.category) return false;
      if (f.angle !== "全部" && p.angle !== f.angle) return false;
      if (q && !(String(p.name).toLowerCase().includes(q) || String(p.category).toLowerCase().includes(q) || String(p.id).toLowerCase().includes(q))) return false;
      return true;
    });
  }
  function pickCardHTML(item, type) {
    if (type === "pose") {
      const sel = state.pose && state.pose.id === item.id;
      return `<div class="pick-card${sel ? " on" : ""}" data-id="${esc(item.id)}">
        <img loading="lazy" src="${esc(item.thumb)}" alt="" onerror="this.closest('.pick-card').classList.add('err');this.dataset.err=1"/>
        <div class="pick-angle">${esc(item.angle)}</div><div class="pick-check">✓</div>
        <div class="pick-name">${esc(item.name)}</div></div>`;
    }
    const sel = state.costume && state.costume.id === item.id;
    return `<div class="pick-card${sel ? " on" : ""}" data-id="${esc(item.id)}">
      <img loading="lazy" src="${esc(item.thumb)}" alt="" onerror="this.closest('.pick-card').classList.add('err');this.dataset.err=1"/>
      <div class="pick-check">✓</div>
      <div class="pick-name">${esc(item.name)}</div></div>`;
  }
  function renderPoseGrid() {
    const all = filteredPoses(); const shown = all.slice(0, state.poseF.limit);
    const grid = $("#poseGrid"); grid.innerHTML = shown.map(p => pickCardHTML(p, "pose")).join("");
    $$(".pick-card", grid).forEach(el => el.addEventListener("click", () => selectPose(el.dataset.id)));
    $("#poseCount").textContent = `显示 ${shown.length} / ${all.length} 条`;
    $("#poseMoreBtn").classList.toggle("hidden", shown.length >= all.length);
  }
  function renderCostumeCategoryChips() {
    const wrap = $("#costumeCategoryChips"); wrap.innerHTML = "";
    const order = ["春季穿搭", "夏季穿搭", "秋季穿搭", "冬季穿搭", "内衣・睡衣", "性感穿搭", "泳装・度假", "派对・礼服"];
    const cats = uniq(state.catalog.costumes.map(c => c.category));
    const list = ["全部", ...order.filter(c => cats.includes(c)), ...cats.filter(c => !order.includes(c))];
    list.forEach(c => {
      const b = document.createElement("button");
      b.className = "chip" + (state.costumeF.category === c ? " on" : ""); b.type = "button"; b.textContent = c;
      b.addEventListener("click", () => { state.costumeF.category = c; state.costumeF.limit = 48; renderCostumeCategoryChips(); renderCostumeGrid(); });
      wrap.appendChild(b);
    });
  }
  function filteredCostumes() {
    const f = state.costumeF; const q = f.q.trim().toLowerCase();
    return state.catalog.costumes.filter(c => {
      if (f.category !== "全部" && c.category !== f.category) return false;
      if (q) {
        const hay = (c.name + " " + (c.tags || []).join(" ") + " " + c.id).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }
  function renderCostumeGrid() {
    const all = filteredCostumes(); const shown = all.slice(0, state.costumeF.limit);
    const grid = $("#costumeGrid"); grid.innerHTML = shown.map(c => pickCardHTML(c, "costume")).join("");
    $$(".pick-card", grid).forEach(el => el.addEventListener("click", () => selectCostume(el.dataset.id)));
    $("#costumeCount").textContent = `显示 ${shown.length} / ${all.length} 套`;
    $("#costumeMoreBtn").classList.toggle("hidden", shown.length >= all.length);
  }
  function selectPose(id) {
    state.pose = state.posesById[id] || null;
    $("#poseSelBadge").textContent = state.pose ? `${state.pose.name.slice(0, 10)}${state.pose.name.length > 10 ? "…" : ""} · ${state.pose.angle}` : "未选";
    updatePicked(); renderPoseGrid(); clearDownstream();
  }
  function selectCostume(id) {
    state.costume = state.costumesById[id] || null;
    $("#costumeSelBadge").textContent = state.costume ? (state.costume.name.length > 12 ? state.costume.name.slice(0, 12) + "…" : state.costume.name) : "未选";
    updatePicked(); renderCostumeGrid(); clearDownstream();
  }
  function updatePicked() {
    const pp = $("#pickedPose"), pc = $("#pickedCostume");
    pp.innerHTML = `<span class="picked-k">姿势</span><span class="picked-v${state.pose ? "" : " empty"}">${state.pose ? esc(`${state.pose.name}（${state.pose.angle}）`) : "还没选"}</span>`;
    pc.innerHTML = `<span class="picked-k">服装</span><span class="picked-v${state.costume ? "" : " empty"}">${state.costume ? esc(state.costume.name) : "还没选"}</span>`;
  }

  /* ---------- 参考图 ---------- */
  function requireSlots(needHead = true) {
    if (needHead && !state.head) { toast("先在 ① 上传你的头壳", "err"); return false; }
    if (!state.pose) { toast("先在 ② 选一个姿势", "err"); return false; }
    if (!state.costume) { toast("先在 ② 选一套服装", "err"); return false; }
    return true;
  }
  const BODY_EXT_LABEL = {
    mature: "成熟成女（肩胯舒展、胸较丰满、腰臀曲线明显）",
    curvy: "丰满曲线（胸大臀宽腰细、沙漏曲线）",
    standard: "标准匀称成年女性（肩宽适中、腰臀自然）",
    youthful: "偏瘦少女感（肩窄腰细、胸偏小、四肢纤细）",
    petite: "娇小纤细（个子小、骨架小、肩窄）",
    tall: "高挑模特（个子高、腿长、骨架纤细）",
  };
  function extPromptText() {
    const pose = state.pose || {}, costume = state.costume || {};
    const bt = BODY_EXT_LABEL[state.bodyType] || BODY_EXT_LABEL.mature;
    const ratio = Number(state.headScale || 2.0).toFixed(2);
    return [
      "请参考我上传的这张三联拼图，生成一张真实照片（只输出一张完整的图，不要拼图分栏、不要文字水印）：",
      "1. 左边是我的头壳：完整保留这个硬质动漫面具头壳——平面二次元画法的眼睛和嘴、哑光面具脸、黑色假发、头饰全部不变；不要画成真人脸、不要改五官、不要加腮红/眼线/油光；只取头壳、假发、头饰，不要左边的衣服和背景。",
      `2. 中间是服装：给角色穿上这套服装和全部配饰（${costume.name || ""}），穿在身体外面，保留款式、颜色和细节。`,
      `3. 右边是姿势和机位：让角色照着这个姿势和拍摄角度来（${pose.name || ""}，${pose.angle || ""}视角），只取动作、构图和机位。`,
      `4. 皮肤与体型：脖子以下露出来的皮肤是冷白带微粉、哑光平光的假人肤质（像细腻哑光软胶/入替肌一样光滑、均匀、干净，颜色统一、明暗浅淡）；体型${bt}；头壳宽度约为肩宽的 ${ratio} 倍（动漫大头比例，宁大勿小）。`,
      "5. 写实质感、柔和自然光、干净背景，画面里只有一个人（一个头、两只手、两条腿）。",
    ].join("\n");
  }
  function updateExtUI() { const box = $("#extPrompt"); if (box) box.textContent = extPromptText(); }
  function renderRef() {
    if (!state.ref) { $("#refStage").classList.add("hidden"); return; }
    $("#refStage").classList.remove("hidden");
    $("#refImg").src = state.ref.data_url;
    $("#refTag").textContent = state.ref.external ? "外部工具生成的参考图（拿来对比实拍）" : (state.ref.type === "ai" ? "AI 生成参考图（你的头壳 + 这套衣服 + 这个姿势）" : "三合一参考板（头壳 | 服装 | 姿势）");
    $("#refInfo").innerHTML = `姿势：<b>${esc(state.pose?.name || "")}</b>（${esc(state.pose?.angle || "")}）<br/>服装：${esc(state.costume?.name || "")}` + (state.ref.external ? `<br/>来源：${esc(state.ref.name || "外部生成")}` : "");
    $("#refPrompt").textContent = state.ref.prompt || "";
    updateExtUI();
  }
  async function downloadImageUrl(url, filename) {
    try {
      const r = await fetch(url); if (!r.ok) throw new Error("HTTP " + r.status);
      const b = await r.blob(); const u = URL.createObjectURL(b);
      const a = document.createElement("a"); a.href = u; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(u), 5000);
    } catch (e) { window.open(url, "_blank"); toast("已在新窗口打开图片，长按/右键保存即可", "ok"); }
  }
  function extSavePart(kind) {
    if (kind === "head") { if (state.head) downloadImageUrl(state.head.dataUrl, "头壳图.jpg"); return; }
    const item = kind === "costume" ? state.costume : state.pose; if (!item) return;
    const url = item.img || item.thumb; if (!url) { toast("没有可下载的图片地址", "err"); return; }
    downloadImageUrl(url, (kind === "costume" ? "服装_" : "姿势_") + String(item.name || item.id).slice(0, 10) + ".jpg");
  }
  async function compose() {
    if (state.busy) return;
    if (!requireSlots()) return;
    state.busy = true; const btn = $("#composeBtn"); const old = btn.innerHTML;
    btn.disabled = true; btn.innerHTML = `<span>合成中…</span><small>拼 头壳 | 服装 | 姿势</small>`;
    $("#genError").classList.add("hidden");
    try {
      const r = await fetch("/api/compose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ head: state.head.dataUrl, pose_id: state.pose.id, costume_id: state.costume.id }) });
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || "合成失败");
      state.ref = { type: "collage", name: d.name, data_url: d.data_url, prompt: d.prompt };
      renderRef(); toast("参考板合成好了", "ok");
    } catch (e) { toast(e.message, "err"); }
    finally { state.busy = false; btn.disabled = false; btn.innerHTML = old; }
  }
  async function generate() {
    if (state.busy) return;
    if (!requireSlots()) return;
    const st = state.settings;
    if ((st.img_provider || "none") === "none") { toast("先在右上角「模型设置」选图像生成模型；只想先看看的话点「合成参考板」", "err"); return; }
    state.busy = true; const btn = $("#generateBtn"); const old = btn.innerHTML;
    const comfyMode = st.img_provider === "comfyui";
    const hint = comfyMode ? "本地 ComfyUI 正在生成… 约 3–9 分钟，请稍候" : "云端约 10–40 秒；若自动改用本机 ComfyUI 需 3–9 分钟";
    btn.disabled = true; btn.innerHTML = `<span>AI 正在生成…</span><small>${hint}</small>`;
    $("#genError").classList.add("hidden");
    try {
      const stWithRatio = Object.assign({}, st, { comfy_head_scale: state.headScale, comfy_body_type: state.bodyType || "mature" });
      const r = await fetch("/api/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ head: state.head.dataUrl, pose_id: state.pose.id, costume_id: state.costume.id, settings: stWithRatio }) });
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || "生成失败");
      if (d.collage) { state.ref = { type: "collage", name: d.collage.name, data_url: d.collage.data_url, prompt: d.prompt }; renderRef(); }
      if (d.ok) {
        state.ref = { type: "ai", name: d.name, data_url: d.data_url, prompt: d.prompt, collage: d.collage, note: d.note || "" };
        renderRef();
        if (d.note) $("#refInfo").innerHTML = `姿势：<b>${esc(state.pose?.name || "")}</b>（${esc(state.pose?.angle || "")}）<br/>服装：${esc(state.costume?.name || "")}<br/>生成方式：${esc(d.note)}`;
        toast("AI 参考图生成好了", "ok");
      } else {
        $("#genError").textContent = d.error || "生成失败"; $("#genError").classList.remove("hidden");
        toast("AI 生成没成功，先展示参考板", "err");
      }
    } catch (e) { $("#genError").textContent = e.message; $("#genError").classList.remove("hidden"); toast(e.message, "err"); }
    finally { state.busy = false; btn.disabled = false; btn.innerHTML = old; }
  }
  function downloadRef() {
    if (!state.ref) return;
    const a = document.createElement("a"); a.href = state.ref.data_url;
    a.download = `娃照参考_${state.pose?.angle || ""}_${Date.now()}.jpg`; document.body.appendChild(a); a.click(); a.remove();
  }

  /* ---------- 实拍 & 对比 ---------- */
  async function addRealFile(file) {
    if (!file || !file.type.startsWith("image/")) { toast("请选图片文件", "err"); return; }
    try {
      const dataUrl = await fileToDataUrl(file, 2048, 0.92);
      state.real = { name: file.name || "实拍", dataUrl };
      state.compare = null; $("#compareResult").classList.add("hidden");
      $("#realEmpty").classList.add("hidden"); $("#realPreview").classList.remove("hidden");
      $("#realImg").src = dataUrl;
      toast("实拍已添加", "ok");
    } catch (e) { toast("读取实拍图片失败：" + e.message, "err"); }
  }
  function scoreColor(v) { return v >= 80 ? "var(--ok)" : v >= 62 ? "var(--warn)" : "var(--bad)"; }
  async function compare() {
    if (state.busy) return;
    if (!state.real) { toast("先在 ④ 上传你的实拍照片", "err"); return; }
    state.busy = true; const btn = $("#compareBtn"); const old = btn.innerHTML;
    btn.disabled = true; btn.innerHTML = `<span>对比中…</span><small>姿势/构图/画质${state.settings.vlm_api_key ? " + 点评模型" : ""}</small>`;
    try {
      const r = await fetch("/api/compare", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ref: state.ref ? state.ref.data_url : null, real: state.real.dataUrl, pose_id: state.pose ? state.pose.id : null, settings: state.settings }),
      });
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || "对比失败");
      state.compare = d; renderCompare(); refreshReports();
      toast("对比完成", "ok");
      $("#compareResult").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) { toast("对比失败：" + e.message, "err"); }
    finally { state.busy = false; btn.disabled = false; btn.innerHTML = old; }
  }
  function renderCompare() {
    const d = state.compare; if (!d) return;
    const box = $("#compareResult"); box.classList.remove("hidden");
    const pc = d.pose_compare || {}; const tech = d.tech || {};
    const overall = d.overall;
    const ring = $("#overallRing");
    if (overall != null) { ring.style.setProperty("--val", overall); ring.style.setProperty("--col", scoreColor(overall)); $("#overallVal").textContent = Math.round(overall); }
    else { ring.style.setProperty("--val", 0); $("#overallVal").textContent = "–"; }
    $("#overallSub").textContent = overall != null ? "参考图对比 · 姿势55% + 构图20% + 画质25%" : "姿态对比不可用，仅显示画质";

    const subs = [];
    if (pc.ok) {
      subs.push(["姿势", pc.pose_similarity]);
      subs.push(["构图与角度", pc.composition_similarity]);
    }
    subs.push(["画质", tech.scores ? tech.scores.technical_total : 0]);
    $("#subScores").innerHTML = subs.map(([k, v]) => `<div class="sub-score"><div class="k"><span>${k}</span><b>${v == null ? "–" : Math.round(v)}</b></div><div class="bar-track"><div class="bar-fill" style="width:${Math.max(0, Math.min(100, v || 0))}%"></div></div></div>`).join("");

    const refSrc = state.ref ? state.ref.data_url : (state.pose ? state.pose.thumb : "");
    $("#cmpRef").src = refSrc || "";
    $("#cmpReal").src = state.real.dataUrl;

    const notes = [];
    if (pc.ok && pc.notes) pc.notes.forEach(n => notes.push(`<div class="gap-note">${esc(n)}</div>`));
    else if (pc.error) notes.push(`<div class="gap-note">姿态对比不可用：${esc(pc.error)}</div>`);
    if (!state.settings.vlm_api_key) notes.push(`<div class="gap-note" style="background:rgba(167,139,250,.08);border-color:rgba(167,139,250,.25);color:var(--muted)">想看更具体的“下次怎么改”：右上角模型设置里填一个点评模型（可选）。现在也可以看上面的程序和画质提示。</div>`);
    $("#gapNotes").innerHTML = notes.join("");
    $("#techFlags").innerHTML = (tech.flags || []).map(f => `<div class="gap-note">${esc(f)}</div>`).join("");

    if (d.vlm_answer) { $("#vlmBox").classList.remove("hidden"); $("#vlmAnswer").innerHTML = renderMarkdown(d.vlm_answer); $("#vlmError").classList.add("hidden"); }
    else { $("#vlmBox").classList.add("hidden"); if (d.vlm_error) { $("#vlmError").textContent = d.vlm_error; $("#vlmError").classList.remove("hidden"); } else $("#vlmError").classList.add("hidden"); }
  }

  /* ---------- 设置 ---------- */
  function providerNeeds() {
    const p = $("#setImgProvider").value;
    $$("[data-prov]").forEach(el => { el.classList.toggle("hidden", !el.dataset.prov.split(" ").includes(p)); });
    const ph = {
      auto: ["http://127.0.0.1:3001/v1", "gpt-image-1"],
      cloudflare: ["http://127.0.0.1:3001/v1", "gpt-image-1"],
      openai: ["https://api.openai.com/v1", "gpt-image-1"],
      gemini: ["https://api.openai.com/v1", "gemini-2.5-flash-image"],
      freellmapi: ["http://127.0.0.1:3001/v1", ""],
      none: ["", ""],
    }[p];
    if (ph) { $("#setImgBase").placeholder = ph[0] || "https://api.openai.com/v1"; $("#setImgModel").placeholder = ph[1] || "模型名"; }
  }
  function applySettingsUI() {
    const st = state.settings;
    const imgOn = (st.img_provider === "comfyui") || (st.img_provider === "auto") || (st.img_provider === "cloudflare") || (st.img_provider && st.img_provider !== "none" && st.img_api_key);
    const vlmOn = !!(st.vlm_api_key && st.vlm_api_key.trim());
    $("#modelDot").classList.toggle("on", !!(imgOn || vlmOn));
    const parts = [];
    const imgName = st.img_provider === "comfyui" ? ("本地 ComfyUI" + ((st.comfy_preset || "qwen2509") === "custom" ? "（自定义）" : " · Qwen三图")) : st.img_provider === "auto" ? "自动适配" : st.img_provider === "cloudflare" ? ("Cloudflare " + (st.cf_model || "flux-2-klein-9b")) : st.img_provider === "freellmapi" ? ("freellmapi/" + (st.img_t2i_model || "auto")) : (st.img_model || st.img_provider);
    if (imgOn) parts.push("生成:" + imgName);
    if (vlmOn) parts.push("点评:" + (st.vlm_model || "自动选模型"));
    $("#modelLabel").textContent = parts.length ? parts.join(" · ") : "模型未配置";
    $("#genSub").textContent = imgOn ? "调用 " + imgName + " 生成" : "需要先在右上角配置图像模型";
  }
  function comfyPresetToggle() {
    const wrap = $("#comfyCustomWrap");
    if (wrap) wrap.classList.toggle("hidden", ($("#setComfyPreset").value || "qwen2509") !== "custom");
  }
  function openSettings() {
    const s = state.settings;
    $("#setImgProvider").value = s.img_provider || "none";
    $("#setImgBase").value = s.img_base_url || ""; $("#setImgKey").value = s.img_api_key || ""; $("#setImgModel").value = s.img_model || "";
    $("#setVisionModel").value = s.img_vision_model || ""; $("#setT2IModel").value = s.img_t2i_model || "";
    $("#setCfModel").value = s.cf_model || "flux-2-klein-9b"; $("#setCfAccount").value = s.cf_account_id || ""; $("#setCfToken").value = s.cf_api_token || "";
    $("#setComfyUrl").value = s.comfy_url || "http://127.0.0.1:8188"; $("#setComfyWorkflow").value = s.comfy_workflow || "";
    $("#setComfyPreset").value = s.comfy_preset || "qwen2509"; $("#setComfyMp").value = s.comfy_megapixels || 0.8;
    $("#setComfyLora").value = s.comfy_lora || "4steps";
    if ($("#setComfySkin")) $("#setComfySkin").value = s.comfy_skin || "single_doll";
    $("#setVlmBase").value = s.vlm_base_url || ""; $("#setVlmKey").value = s.vlm_api_key || ""; $("#setVlmModel").value = s.vlm_model || "";
    $("#probeResult").textContent = "";
    providerNeeds(); comfyPresetToggle();
    $("#settingsModal").classList.remove("hidden");
  }
  async function probeModels() {
    const box = $("#probeResult");
    const btn = $("#probeModels");
    const base = $("#setImgBase").value.trim();
    const key = $("#setImgKey").value.trim();
    const provider = $("#setImgProvider").value;
    box.textContent = "正在检测接口…";
    btn.disabled = true;
    try {
      if (provider === "comfyui") {
        const rr = await fetch("/api/comfy/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ comfy_url: $("#setComfyUrl").value.trim() }) });
        const dd = await rr.json();
        if (!rr.ok) throw new Error(dd.detail || "连不上 ComfyUI");
        box.innerHTML = `ComfyUI 已连接：版本 ${esc(dd.version)}<br>显卡：${esc(dd.gpu)}<br>队列：运行中 ${dd.running} · 等待 ${dd.pending}`;
        return;
      }
      const r = await fetch("/api/models", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        base_url: base, api_key: key, model: $("#setVisionModel").value.trim(), provider,
        cf_account_id: $("#setCfAccount").value.trim(), cf_api_token: $("#setCfToken").value.trim(), cf_model: $("#setCfModel").value,
      }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "检测失败");
      const cf = d.cloudflare;
      const cfLine = cf ? `<br>多图参考直出：${cf.available ? "可用（" + esc(cf.source) + " · " + esc(cf.model) + "）" : "不可用（" + esc(cf.source) + "）"}${cf.cooling ? "<br>⚠ " + esc(cf.cooling_note || "Cloudflare 额度暂时用完") : ""}` : "";
      if (d.note) { box.innerHTML = esc(d.note) + cfLine; return; }
      const vis = (d.vision || []).slice(0, 5).map(esc).join("、") || "无";
      const img = (d.image || []).map(esc).join("、") || "无";
      box.innerHTML = `接口正常：共 ${d.count} 个模型<br>视觉优先顺序：${vis}<br>生图优先顺序：${img}` + cfLine;
    } catch (e) {
      box.textContent = "检测失败：" + e.message + (provider === "comfyui" ? "" : "（请检查 Base URL / API Key，或确认服务已启动）");
    } finally { btn.disabled = false; }
  }
  function saveSettings() {
    const prov = $("#setImgProvider").value;
    state.settings = {
      img_provider: prov, img_base_url: $("#setImgBase").value.trim() || ((prov === "freellmapi" || prov === "auto" || prov === "cloudflare") ? FL_BASE : "https://api.openai.com/v1"),
      img_api_key: $("#setImgKey").value.trim(), img_model: $("#setImgModel").value.trim(),
      img_vision_model: $("#setVisionModel").value.trim(), img_t2i_model: $("#setT2IModel").value.trim() || "auto",
      cf_model: $("#setCfModel").value || "flux-2-klein-9b", cf_account_id: $("#setCfAccount").value.trim(), cf_api_token: $("#setCfToken").value.trim(),
      comfy_url: $("#setComfyUrl").value.trim() || "http://127.0.0.1:8188", comfy_workflow: $("#setComfyWorkflow").value,
      comfy_preset: $("#setComfyPreset").value || "qwen2509", comfy_megapixels: parseFloat($("#setComfyMp").value) || 0.8, comfy_timeout: 1500,
      comfy_lora: $("#setComfyLora").value || "4steps", comfy_pose_mode: "keypoints",
      comfy_skin: ($("#setComfySkin") && $("#setComfySkin").value) || "single_doll",
      vlm_base_url: $("#setVlmBase").value.trim() || FL_BASE, vlm_api_key: $("#setVlmKey").value.trim(),
      vlm_model: $("#setVlmModel").value.trim(), vlm_timeout: 120,
    };
    localStorage.setItem(SETTINGS_LS_KEY, JSON.stringify(state.settings));
    applySettingsUI(); $("#settingsModal").classList.add("hidden"); toast("设置已保存", "ok");
  }

  /* ---------- 侧栏 ---------- */
  async function loadRefs() {
    try {
      const d = await (await fetch("/api/refs")).json();
      $("#refList").innerHTML = d.galleries.map(g => `<a class="ref-item" href="${esc(g.url)}" target="_blank" rel="noopener"><b>${esc(g.title)}</b><span>${esc(g.desc)}</span></a>`).join("");
    } catch { /* ignore */ }
  }
  async function refreshReports() {
    try {
      const d = await (await fetch("/api/reports")).json();
      const list = $("#historyList");
      if (!d.reports.length) { list.innerHTML = `<div class="empty-mini">还没有记录</div>`; return; }
      list.innerHTML = "";
      d.reports.forEach(rep => {
        const b = document.createElement("button"); b.className = "history-item";
        b.innerHTML = `<em style="font-style:normal;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(rep.name)}</em><span>${esc(rep.mtime)}</span>`;
        b.addEventListener("click", async () => {
          try {
            const rr = await fetch("/api/report?name=" + encodeURIComponent(rep.name)); const dd = await rr.json();
            if (!rr.ok) throw new Error(dd.detail || "读取失败");
            $("#reportModalTitle").textContent = rep.name; $("#reportModalBody").innerHTML = renderMarkdown(dd.content);
            $("#reportModal").classList.remove("hidden");
          } catch (e) { toast("读取失败：" + e.message, "err"); }
        });
        list.appendChild(b);
      });
    } catch { /* ignore */ }
  }

  /* ---------- 其他 ---------- */
  function openLightbox(src) { if (!src) return; $("#lightboxImg").src = src; $("#lightbox").classList.remove("hidden"); }
  function closeModal(id) { $("#" + id).classList.add("hidden"); }
  async function copyText(text, okMsg) {
    try { await navigator.clipboard.writeText(text); toast(okMsg || "已复制", "ok"); }
    catch { const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove(); toast(okMsg || "已复制", "ok"); }
  }

  function bind() {
    // 头壳
    const shellDrop = $("#shellDrop");
    shellDrop.addEventListener("click", (e) => { if (e.target.id === "shellChangeBtn" || !e.target.closest(".shell-preview-meta")) $("#shellInput").click(); });
    $("#shellInput").addEventListener("change", (e) => { if (e.target.files[0]) addShellFile(e.target.files[0]); e.target.value = ""; });
    ["dragenter", "dragover"].forEach(ev => shellDrop.addEventListener(ev, (e) => { e.preventDefault(); shellDrop.classList.add("drag"); }));
    ["dragleave", "drop"].forEach(ev => shellDrop.addEventListener(ev, (e) => { e.preventDefault(); shellDrop.classList.remove("drag"); }));
    shellDrop.addEventListener("drop", (e) => { const f = e.dataTransfer?.files?.[0]; if (f) addShellFile(f); });

    // 实拍
    const realDrop = $("#realDrop");
    realDrop.addEventListener("click", (e) => { if (e.target.id === "realChangeBtn" || !e.target.closest(".real-preview .mini-btn")) $("#realInput").click(); });
    $("#realInput").addEventListener("change", (e) => { if (e.target.files[0]) addRealFile(e.target.files[0]); e.target.value = ""; });
    ["dragenter", "dragover"].forEach(ev => realDrop.addEventListener(ev, (e) => { e.preventDefault(); realDrop.classList.add("drag"); }));
    ["dragleave", "drop"].forEach(ev => realDrop.addEventListener(ev, (e) => { e.preventDefault(); realDrop.classList.remove("drag"); }));
    realDrop.addEventListener("drop", (e) => { const f = e.dataTransfer?.files?.[0]; if (f) addRealFile(f); });

    document.addEventListener("dragover", (e) => e.preventDefault());
    document.addEventListener("drop", (e) => e.preventDefault());
    document.addEventListener("paste", (e) => {
      const items = e.clipboardData?.items || []; let f = null;
      for (const it of items) if (it.kind === "file" && it.type.startsWith("image/")) { f = it.getAsFile(); break; }
      if (!f) return; e.preventDefault();
      if (!state.head) { addShellFile(f); toast("已作为头壳添加；要换头壳点头壳区域", "ok"); }
      else { addRealFile(f); toast("已作为实拍照片添加", "ok"); }
    });

    // picker tabs
    $$(".ptab").forEach(t => t.addEventListener("click", () => {
      $$(".ptab").forEach(x => x.classList.toggle("active", x === t));
      $("#panePose").classList.toggle("hidden", t.dataset.tab !== "pose");
      $("#paneCostume").classList.toggle("hidden", t.dataset.tab !== "costume");
    }));
    $("#show18").addEventListener("change", (e) => { state.show18 = e.target.checked; renderPoseSystemChips(); renderPoseCategoryChips(); renderPoseGrid(); });
    $("#poseSearch").addEventListener("input", (e) => { state.poseF.q = e.target.value; state.poseF.limit = 48; renderPoseGrid(); });
    $("#costumeSearch").addEventListener("input", (e) => { state.costumeF.q = e.target.value; state.costumeF.limit = 48; renderCostumeGrid(); });
    $("#poseMoreBtn").addEventListener("click", () => { state.poseF.limit += 60; renderPoseGrid(); });
    $("#costumeMoreBtn").addEventListener("click", () => { state.costumeF.limit += 60; renderCostumeGrid(); });

    // 参考图
    $("#composeBtn").addEventListener("click", compose);
    $("#generateBtn").addEventListener("click", generate);
    $("#headScale").addEventListener("input", (e) => {
      state.headScale = parseFloat(e.target.value) || 1.15;
      localStorage.setItem("kigu_head_scale", String(state.headScale));
      updateHeadScaleUI(); updateExtUI();
    });
    $("#bodyType").addEventListener("change", (e) => {
      state.bodyType = e.target.value || "mature";
      localStorage.setItem("kigu_body_type", state.bodyType);
      updateExtUI();
      toast("体型已切换：" + (e.target.selectedOptions[0]?.textContent || "").split("（")[0], "ok");
    });
    $("#refDownloadBtn").addEventListener("click", downloadRef);
    $("#refCompareBtn").addEventListener("click", () => $("#compareCard").scrollIntoView({ behavior: "smooth", block: "start" }));
    $("#refImg").addEventListener("click", () => openLightbox(state.ref?.data_url));
    // 零门槛：不接 API，拿参考板去豆包/即梦/通义/Gemini 生成
    if ($("#extCopyBtn")) $("#extCopyBtn").addEventListener("click", () => copyText(extPromptText(), "提示词已复制，去豆包/即梦/通义/Gemini 粘贴吧"));
    if ($("#extResultBtn")) $("#extResultBtn").addEventListener("click", () => $("#extResultInput").click());
    if ($("#extResultInput")) $("#extResultInput").addEventListener("change", async (e) => {
      const f = e.target.files && e.target.files[0]; e.target.value = "";
      if (!f) return;
      if (!f.type.startsWith("image/")) { toast("请选图片文件", "err"); return; }
      try {
        const dataUrl = await fileToDataUrl(f, 2048, 0.92);
        state.ref = { type: "ai", external: true, name: "外部生成_" + (f.name || "结果图"), data_url: dataUrl, prompt: extPromptText() };
        state.compare = null; $("#compareResult").classList.add("hidden");
        renderRef(); toast("已把外部生成图设为参考图，去 ④ 上传实拍对比吧", "ok");
        $("#compareCard").scrollIntoView({ behavior: "smooth", block: "start" });
      } catch (err) { toast("读取图片失败：" + err.message, "err"); }
    });
    if ($("#extDlHead")) $("#extDlHead").addEventListener("click", () => extSavePart("head"));
    if ($("#extDlCostume")) $("#extDlCostume").addEventListener("click", () => extSavePart("costume"));
    if ($("#extDlPose")) $("#extDlPose").addEventListener("click", () => extSavePart("pose"));

    // 对比
    $("#compareBtn").addEventListener("click", compare);
    $("#cmpRef").addEventListener("click", () => openLightbox($("#cmpRef").src));
    $("#cmpReal").addEventListener("click", () => openLightbox($("#cmpReal").src));
    $("#copyVlmBtn").addEventListener("click", () => copyText(state.compare?.vlm_answer || "", "点评已复制"));

    // 设置
    $("#openSettings").addEventListener("click", openSettings);
    $("#setImgProvider").addEventListener("change", () => { providerNeeds(); comfyPresetToggle(); });
    $("#setComfyPreset").addEventListener("change", comfyPresetToggle);
    $("#probeModels").addEventListener("click", probeModels);
    $("#saveSettings").addEventListener("click", saveSettings);
    $("#clearSettings").addEventListener("click", () => {
      state.settings = Object.assign({}, DEFAULT_SETTINGS);
      localStorage.setItem(SETTINGS_LS_KEY, JSON.stringify(state.settings));
      applySettingsUI(); $("#settingsModal").classList.add("hidden"); toast("已重置为默认配置", "ok");
    });
    $("#refreshReports").addEventListener("click", refreshReports);

    $$("[data-close]").forEach(el => el.addEventListener("click", () => closeModal(el.dataset.close)));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") ["settingsModal", "reportModal", "lightbox"].forEach(closeModal); });
  }

  /* ---------- 启动 ---------- */
  bind();
  applySettingsUI();
  updateHeadScaleUI();
  loadShells();
  if (state.shells.length) { state.head = { name: state.shells[0].name, dataUrl: state.shells[0].dataUrl }; }
  renderShell(); renderShellSaved();
  loadCatalog();
  loadRefs();
  refreshReports();
})();
