/* 娃照工坊 · GitHub Pages 静态版适配层
 * 把原后端 /api/* 接口在浏览器本地模拟：图库目录 / 三合一参考板合成 / AI 生图(用户自带 Key) / 画质评分 / 本地报告。
 * 不依赖任何服务器；AI 生图默认走 Google Gemini（浏览器可直连），也支持 OpenAI 兼容接口（CORS 允许的网关或自建 Cloudflare Worker 代理）。
 */
(() => {
  'use strict';
  const realFetch = window.fetch.bind(window);
  const CDN = 'https://gh-proxy.com/https://raw.githubusercontent.com/anhao/ai-pose-gallery-zh/main/';
  const LS_REPORTS = 'kigu_reports_v1';
  const $id = (id) => document.getElementById(id);

  const jsonResp = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { 'Content-Type': 'application/json' } });
  const errMsg = (e) => String((e && e.message) || e || '未知错误');
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  /* ---------- 目录 ---------- */
  let catalogCache = null;
  async function getCatalog() {
    if (!catalogCache) {
      const r = await realFetch('data/catalog.json', { cache: 'force-cache' });
      if (!r.ok) throw new Error('图库数据加载失败：' + r.status);
      catalogCache = await r.json();
      catalogCache._poses = {}; (catalogCache.poses || []).forEach((p) => { catalogCache._poses[p.id] = p; });
      catalogCache._costumes = {}; (catalogCache.costumes || []).forEach((c) => { catalogCache._costumes[c.id] = c; });
    }
    return catalogCache;
  }

  /* ---------- 图片加载（CORS 安全） ---------- */
  function loadImg(src) {
    return new Promise((resolve, reject) => {
      const im = new Image();
      im.crossOrigin = 'anonymous';
      im.onload = () => resolve(im);
      im.onerror = () => reject(new Error('图片加载失败（可能是网络/CDN 问题）'));
      im.src = src;
    });
  }
  async function loadItemImg(item) {
    const urls = [];
    if (item.img) urls.push(item.img);
    if (item.thumb) urls.push(item.thumb);
    for (const u of urls) {
      try { return await loadImg(u); } catch (e) { /* 试下一个 */ }
    }
    throw new Error('服装/姿势图片加载失败（请检查网络，GitHub 图库 CDN 可能被墙）');
  }
  function dataUrlToBlob(dataUrl) {
    const [head, b64] = dataUrl.split(',');
    const mime = (head.match(/data:([^;]+)/) || [])[1] || 'image/jpeg';
    const bin = atob(b64); const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    return new Blob([arr], { type: mime });
  }
  function b64OfDataUrl(dataUrl) { return dataUrl.split(',')[1] || ''; }

  /* ---------- 三合一参考板（1800×1200，与原后端一致：头壳 | 服装 | 姿势） ---------- */
  function coverDraw(ctx, img, x, y, w, h) {
    const sw = img.naturalWidth || img.width, sh = img.naturalHeight || img.height;
    const scale = Math.max(w / sw, h / sh);
    const cw = w / scale, ch = h / scale;
    const sx = (sw - cw) / 2, sy = (sh - ch) / 2;
    ctx.drawImage(img, sx, sy, cw, ch, x, y, w, h);
  }
  function fitText(ctx, text, maxW) {
    let t = String(text || '');
    while (t.length > 2 && ctx.measureText(t).width > maxW) t = t.slice(0, -2);
    return t === String(text || '') ? t : t + '…';
  }
  function buildPrompt(pose, costume) {
    return '把参考拼图中的三部分合成为一张真实的 kigurumi（着ぐるみ）娃照：'
      + '左边是用户自己的头壳，必须保持头壳的外观、假发/发型、配色、眼睛形状与细节完全一致，把它作为角色的头部；'
      + '中间是服装参考（' + (costume.name || '') + '），保留服装的款式、颜色与搭配；'
      + '右边是姿势与机位参考（' + (pose.name || '') + '，' + (pose.angle || '') + '视角），保持身体姿势、构图和拍摄角度。'
      + '输出：同一位 kigurumi 角色戴着这个头壳、穿着这套服装、按参考姿势与机位实拍的照片，写实质感，自然光线，画面完整。'
      + '不要改变头壳的外观特征，不要出现真人脸。';
  }
  async function composeCollage(headDataUrl, pose, costume) {
    const [headImg, costumeImg, poseImg] = await Promise.all([loadImg(headDataUrl), loadItemImg(costume), loadItemImg(pose)]);
    const W = 1800, H = 1200, pad = 16, gap = 12;
    const colW = Math.floor((W - pad * 2 - gap * 2) / 3), panelH = H - pad * 2;
    const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const ctx = cv.getContext('2d');
    ctx.fillStyle = '#141118'; ctx.fillRect(0, 0, W, H);
    const items = [
      [headImg, '我的头壳', 24],
      [costumeImg, '服装：' + (costume.name || ''), 24],
      [poseImg, '姿势：' + (pose.name || '') + '（' + (pose.angle || '') + '）', 24],
    ];
    const nums = ['①', '②', '③'];
    items.forEach(([img, label, fs], i) => {
      const x = pad + i * (colW + gap), y = pad;
      coverDraw(ctx, img, x, y, colW, panelH);
      const gh = 150;
      const grad = ctx.createLinearGradient(0, y + panelH - gh, 0, y + panelH);
      grad.addColorStop(0, 'rgba(10,8,14,0)'); grad.addColorStop(1, 'rgba(10,8,14,0.85)');
      ctx.fillStyle = grad; ctx.fillRect(x, y + panelH - gh, colW, gh);
      ctx.font = 'bold 32px "Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif';
      ctx.lineWidth = 4; ctx.strokeStyle = 'rgba(0,0,0,0.85)'; ctx.fillStyle = '#fff';
      ctx.strokeText(nums[i], x + 18, y + 44); ctx.fillText(nums[i], x + 18, y + 44);
      ctx.font = fs + 'px "Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif';
      const txt = fitText(ctx, label, colW - 28);
      ctx.strokeText(txt, x + 14, y + panelH - 26); ctx.fillText(txt, x + 14, y + panelH - 26);
    });
    const dataUrl = cv.toDataURL('image/jpeg', 0.9);
    return { dataUrl, blob: dataUrlToBlob(dataUrl), prompt: buildPrompt(pose, costume), w: W, h: H };
  }

  /* ---------- AI 生图（用户自带 Key，浏览器直连） ---------- */
  async function genGemini(st, collage) {
    const key = (st.img_api_key || '').trim();
    if (!key) throw new Error('还没填 Gemini API Key：到「模型设置」填 Google AI Studio 的免费 Key（aistudio.google.com/apikey）');
    const model = (st.img_model || '').trim() || 'gemini-2.5-flash-image';
    const base = ((st.img_base_url || '').trim() || 'https://generativelanguage.googleapis.com').replace(/\/+$/, '');
    const url = `${base}/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(key)}`;
    const body = {
      contents: [{ parts: [
        { text: collage.prompt + '\n（参考图是一张 1800×1200 的三联拼图：左=我的头壳特写；中=服装参考；右=姿势与机位参考。请合成一张单人实拍照片，不要保留拼图分栏和文字。）' },
        { inline_data: { mime_type: 'image/jpeg', data: b64OfDataUrl(collage.dataUrl) } },
      ] }],
      generationConfig: { responseModalities: ['TEXT', 'IMAGE'] },
    };
    const r = await realFetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) {
      const m = (j.error && j.error.message) || ('HTTP ' + r.status);
      if (r.status === 400 && /API key/i.test(m)) throw new Error('Gemini API Key 无效：' + m);
      if (r.status === 429) throw new Error('Gemini 限流/免费额度用完了，稍等几分钟再试');
      throw new Error('Gemini 接口错误：' + m);
    }
    for (const c of (j.candidates || [])) {
      for (const p of ((c.content || {}).parts || [])) {
        const inl = p.inlineData || p.inline_data;
        if (inl && inl.data) {
          const mime = inl.mimeType || inl.mime_type || 'image/png';
          return { dataUrl: `data:${mime};base64,${inl.data}`, note: 'GitHub Pages 静态版 · Gemini · ' + model };
        }
      }
    }
    throw new Error('Gemini 没有返回图片（可能被安全策略拒了，换张衣服/姿势或稍后再试）');
  }
  async function genOpenAICompat(st, collage) {
    const base = ((st.img_base_url || '').trim() || 'https://api.openai.com/v1').replace(/\/+$/, '');
    const key = (st.img_api_key || '').trim();
    if (!key) throw new Error('还没填 API Key');
    const model = (st.img_model || '').trim() || 'gpt-image-1';
    const fd = new FormData();
    fd.append('image', collage.blob, 'reference.jpg');
    fd.append('model', model); fd.append('prompt', collage.prompt); fd.append('n', '1'); fd.append('size', '1024x1536');
    const r = await realFetch(base + '/images/edits', { method: 'POST', headers: { Authorization: 'Bearer ' + key }, body: fd });
    const txt = await r.text();
    if (!r.ok) {
      if (/Failed to fetch|NetworkError|CORS/i.test(txt)) throw new Error('浏览器直连接口失败（CORS 跨域被拦）');
      throw new Error(`图像接口错误 ${r.status}：${txt.slice(0, 200)}（浏览器直连如被 CORS 拦住，请改用 Gemini，或自建 Cloudflare Worker 代理后把 Base URL 填代理地址）`);
    }
    const j = JSON.parse(txt); const item = (j.data || [{}])[0];
    if (item.b64_json) {
      const m = String(item.b64_json).startsWith('data:') ? item.b64_json : 'data:image/png;base64,' + item.b64_json;
      return { dataUrl: m, note: 'GitHub Pages 静态版 · ' + model };
    }
    if (item.url) return { dataUrl: item.url, note: 'GitHub Pages 静态版 · ' + model };
    throw new Error('接口没返回图片');
  }
  async function genCloudflare(st, pose, costume, headDataUrl, prompt) {
    const acct = (st.cf_account_id || '').trim(), tok = (st.cf_api_token || '').trim();
    if (!acct || !tok) throw new Error('还没填 Cloudflare Account ID / API Token');
    const model = (st.cf_model || '').trim() || '@cf/black-forest-labs/flux-2-klein-9b';
    const mid = model.startsWith('@cf/') ? model : '@cf/black-forest-labs/flux-2-klein-' + model.replace(/^flux-2-/, '');
    const fd = new FormData();
    fd.append('prompt', prompt + ' One photorealistic full-body photo of one kigurumi character (no collage, no text, no watermark).');
    fd.append('input_image_0', dataUrlToBlob(headDataUrl), 'head.jpg');
    try { const r = await realFetch(costume.img || costume.thumb); fd.append('input_image_1', await r.blob(), 'costume.jpg'); } catch (e) {}
    try { const r = await realFetch(pose.img || pose.thumb); fd.append('input_image_2', await r.blob(), 'pose.jpg'); } catch (e) {}
    const r = await realFetch(`https://api.cloudflare.com/client/v4/accounts/${encodeURIComponent(acct)}/ai/run/${mid}`, { method: 'POST', headers: { Authorization: 'Bearer ' + tok }, body: fd });
    const ct = (r.headers.get('content-type') || '').toLowerCase();
    if (r.ok && !ct.includes('json')) {
      const b = await r.blob();
      return { dataUrl: await new Promise((res) => { const fr = new FileReader(); fr.onload = () => res(fr.result); fr.readAsDataURL(b); }), note: 'GitHub Pages 静态版 · Cloudflare ' + mid.split('/').pop() };
    }
    const j = await r.json().catch(() => ({}));
    if (j.result && j.result.image) return { dataUrl: 'data:image/png;base64,' + j.result.image, note: 'GitHub Pages 静态版 · Cloudflare ' + mid.split('/').pop() };
    const msg = ((j.errors || []).map((e) => e.message).join('；')) || txtOr(j) || ('HTTP ' + r.status);
    if (/neurons|daily free allocation/i.test(msg)) throw new Error('Cloudflare 今日免费额度（10,000 神经元/天）用完了，明天北京时间 08:00 重置，或改用 Gemini');
    throw new Error('Cloudflare 生图失败：' + msg + '（如被浏览器 CORS 拦截，请改用 Gemini 或自建 Worker 代理）');
  }
  function txtOr(j) { try { return JSON.stringify(j).slice(0, 200); } catch (e) { return ''; } }

  async function handleGenerate(body) {
    const cat = await getCatalog();
    const pose = cat._poses[body.pose_id], costume = cat._costumes[body.costume_id];
    if (!pose || !costume) return jsonResp({ ok: false, error: '没找到所选姿势/服装（图库数据可能没加载好）' }, 200);
    let collage;
    try { collage = await composeCollage(body.head, pose, costume); }
    catch (e) { return jsonResp({ ok: false, error: errMsg(e) }, 200); }
    const pub = { name: '三合一参考板.jpg', data_url: collage.dataUrl };
    const st = body.settings || {};
    const provider = String(st.img_provider || 'none').toLowerCase();
    if (provider === 'none' || !provider) {
      return jsonResp({ ok: false, error: '还没选生图提供方。到右上角「模型设置」选 Gemini 并填免费 API Key；或先用「合成参考板」下载三联图，拿去豆包/即梦/通义万相生成', collage: pub, prompt: collage.prompt }, 200);
    }
    try {
      let r;
      if (provider === 'gemini') r = await genGemini(st, collage);
      else if (provider === 'cloudflare') r = await genCloudflare(st, pose, costume, body.head, collage.prompt);
      else if (provider === 'auto') {
        if (/gemini/i.test(st.img_model || '') || /googleapis/i.test(st.img_base_url || '') || !(st.img_base_url || '').trim()) r = await genGemini(st, collage);
        else r = await genOpenAICompat(st, collage);
      }
      else if (provider === 'openai' || provider === 'freellmapi') r = await genOpenAICompat(st, collage);
      else if (provider === 'comfyui') throw new Error('网页静态版不能直连本机 ComfyUI —— 请下载「本地一键版」使用 ComfyUI，或改选 Gemini');
      else throw new Error('静态版不支持这个提供方：' + provider + '（可选 Gemini / Cloudflare / OpenAI兼容；推荐 Gemini）');
      return jsonResp({ ok: true, name: 'AI参考图.png', data_url: r.dataUrl, prompt: collage.prompt, note: r.note, collage: pub }, 200);
    } catch (e) {
      let m = errMsg(e);
      if (/Failed to fetch|NetworkError|load failed/i.test(m)) m = '浏览器请求被拦截（常见原因：接口不支持跨域 CORS 或网络不通、Key/账号不对）。推荐改用 Gemini（浏览器可直连）；其它接口需自建 Cloudflare Worker 代理，详见 README。';
      return jsonResp({ ok: false, error: m, collage: pub, prompt: collage.prompt }, 200);
    }
  }

  /* ---------- 实拍画质评分（轻量本地） ---------- */
  async function analyze(dataUrl) {
    const img = await loadImg(dataUrl);
    const maxS = 900; const sc = Math.min(1, maxS / Math.max(img.width, img.height));
    const w = Math.max(1, Math.round(img.width * sc)), h = Math.max(1, Math.round(img.height * sc));
    const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
    const ctx = cv.getContext('2d', { willReadFrequently: true }); ctx.drawImage(img, 0, 0, w, h);
    const d = ctx.getImageData(0, 0, w, h).data; let sum = 0, hi = 0, rs = 0, gs = 0, bs = 0; const n = w * h;
    const lum = new Float32Array(n);
    for (let i = 0, p = 0; i < n; i++, p += 4) {
      const r = d[p], g = d[p + 1], b = d[p + 2]; const l = 0.299 * r + 0.587 * g + 0.114 * b;
      lum[i] = l; sum += l; if (Math.min(r, g, b) >= 248) hi++; rs += r; gs += g; bs += b;
    }
    const mean = sum / n; let lap = 0, lapN = 0;
    for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
      const i = y * w + x; const v = 4 * lum[i] - lum[i - 1] - lum[i + 1] - lum[i - w] - lum[i + w];
      lap += v * v; lapN++;
    }
    const sharp = lap / Math.max(1, lapN);
    const mr = rs / n, mg = gs / n, mb = bs / n; const cast = Math.max(mr, mg, mb) - Math.min(mr, mg, mb);
    const hiRatio = hi / n;
    const sBright = Math.max(0, 100 - Math.abs(mean - 135) * 0.55);
    const sSharp = Math.min(100, Math.sqrt(sharp) * 1.9);
    const sWb = Math.max(0, 100 - cast * 2.2);
    const total = Math.round((sBright * 0.35 + sSharp * 0.45 + sWb * 0.20));
    const flags = [];
    if (mean < 85) flags.push('实拍偏暗：换个亮一点的地方或让光正对这面拍');
    if (mean > 195) flags.push('实拍偏亮/过曝：避开正对窗户或强光');
    if (sSharp < 40) flags.push('画面偏糊：拿稳手机、对焦在头壳/脸上再拍');
    if (hiRatio > 0.06) flags.push('高光溢出偏多：浅色假发/衣服容易一片白，侧一点角度或降一点曝光');
    if (cast > 18) flags.push('画面颜色偏色明显：灯光太黄/太蓝时注意白平衡或换自然光');
    return { scores: { technical_total: total }, flags, mean_luminance: Math.round(mean), highlight_ratio: +hiRatio.toFixed(3), sharpness_label: sSharp >= 60 ? '清晰' : sSharp >= 40 ? '一般' : '偏糊', wb_label: cast <= 12 ? '正常' : (mr > mb + 12 ? '偏暖' : (mb > mr + 12 ? '偏冷' : '轻微偏色')) };
  }
  function getReports() { try { return JSON.parse(localStorage.getItem(LS_REPORTS) || '[]'); } catch (e) { return []; } }
  function putReports(list) { try { localStorage.setItem(LS_REPORTS, JSON.stringify(list.slice(0, 60))); } catch (e) {} }
  function nowStr() { const d = new Date(), p = (x) => String(x).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`; }
  async function geminiVision(st, prompt, images) {
    const key = (st.img_api_key || st.vlm_api_key || '').trim();
    if (!key) throw new Error('没填 Gemini Key');
    const model = (st.vlm_model || '').trim() || 'gemini-2.5-flash';
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(key)}`;
    const parts = [{ text: prompt }].concat(images.map((im) => ({ inline_data: { mime_type: im.mime, data: im.b64 } })));
    const r = await realFetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ contents: [{ parts }] }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j.error && j.error.message) || ('HTTP ' + r.status));
    const txt = ((j.candidates || [])[0] || {}).content ? ((j.candidates[0].content.parts) || []).map((p) => p.text || '').join('\n').trim() : '';
    if (!txt) throw new Error('模型没有返回文字');
    return txt;
  }
  async function urlToB64(url) {
    const r = await realFetch(url); if (!r.ok) throw new Error('读取参考图失败'); const b = await r.blob();
    return await new Promise((res, rej) => { const fr = new FileReader(); fr.onload = () => res({ mime: b.type || 'image/jpeg', b64: String(fr.result).split(',')[1] || '' }); fr.onerror = rej; fr.readAsDataURL(b); });
  }
  async function handleCompare(body) {
    const realD = body.real; if (!realD) return jsonResp({ detail: '缺少实拍图片' }, 400);
    let tech;
    try { tech = await analyze(realD); } catch (e) { tech = { scores: { technical_total: 0 }, flags: ['画质分析失败：' + errMsg(e)] }; }
    const st = body.settings || {};
    const refD = body.ref || null;
    let advice = null, adviceErr = null, source = 'local', usedModel = null;
    // 可选 AI 点评：生图用 Gemini 的话复用同一个免费 Key（浏览器直连）
    try {
      const gemKey = (st.img_provider === 'gemini' || st.vlm_api_key) ? (st.img_api_key || st.vlm_api_key || '').trim() : '';
      if (gemKey && (refD || body.pose_id)) {
        const realIm = await urlToB64(realD);
        const imgs = [];
        if (refD) imgs.push(await urlToB64(refD)); else {
          const cat = await getCatalog(); const p = cat._poses[body.pose_id];
          if (p) imgs.push(await urlToB64(p.thumb));
        }
        imgs.push(realIm);
        const prompt = '图1 是参考图（希望拍成的样子，可能是 AI 生成示意图或拼图），图2 是我的实拍照片。\n'
          + `程序算的画质：综合 ${tech.scores.technical_total}/100，亮度 ${tech.mean_luminance}，清晰度 ${tech.sharpness_label}，颜色 ${tech.wb_label}，高光溢出 ${(tech.highlight_ratio * 100).toFixed(1)}%。`
          + (tech.flags && tech.flags.length ? ' 画质提示：' + tech.flags.join('；') : '') + '\n'
          + '请用中文 Markdown 输出，用大白话帮娃主看：\n### 像度总分\n（0-100）\n### 分项\n- 姿势：一句话\n- 构图与角度：一句话\n- 服装造型：一句话\n- 画质：一句话\n### 哪里最像\n（1-2 条）\n### 差距 Top 3\n（每条带一句怎么改）\n### 下次拍怎么改\n（3-5 条能直接照做的：人往哪边、手高一点低一点、镜头高低、光从哪边来）\n只评画面/姿势/构图/服装/画质，不评头壳本身美丑、不评拍摄者、不说教。';
        advice = await geminiVision(st, prompt, imgs);
        source = 'vlm'; usedModel = 'gemini';
      }
    } catch (e) { adviceErr = 'AI 点评暂时不可用（' + errMsg(e) + '），下面是本地画质检查'; }
    const localMd = ['## 本地画质检查', `- 综合画质分：${tech.scores.technical_total}/100`, `- 亮度：${tech.mean_luminance}，清晰度：${tech.sharpness_label}，颜色：${tech.wb_label}，高光溢出：${(tech.highlight_ratio * 100).toFixed(1)}%`, '']
      .concat((tech.flags || []).map((f) => '- ' + f)).join('\n');
    const bodyMd = advice ? (localMd + '\n\n## AI 点评与改进\n' + advice) : (localMd + '\n\n> 没填 Gemini Key 时静态版只做本地画质检查；到「模型设置」选 Gemini 并填免费 Key 后，可自动附带 AI 点评（和生图复用同一个 Key）。');
    const md = ['# 娃照实拍对比报告（静态版 · ' + nowStr() + '）', '', bodyMd].join('\n');
    const name = 'compare_' + Date.now() + '.md'; const list = getReports();
    list.unshift({ name, mtime: nowStr(), content: md }); putReports(list);
    return jsonResp({ ok: true, overall: null, tech, pose_compare: { ok: false, error: '静态版暂不含姿态骨架对比（本地一键版有）', notes: [] }, vlm_answer: advice || localMd, advice_source: source, advice_model: usedModel, vlm_error: adviceErr, saved: name }, 200);
  }

  /* ---------- 路由 ---------- */
  async function handleApi(url, opts) {
    const method = ((opts && opts.method) || 'GET').toUpperCase();
    const path = url.split('?')[0];
    let body = {};
    if (opts && typeof opts.body === 'string' && opts.body) { try { body = JSON.parse(opts.body); } catch (e) {} }
    if (path === '/api/catalog' && method === 'GET') {
      const cat = await getCatalog();
      return jsonResp({ poses: cat.poses, costumes: cat.costumes });
    }
    if (path === '/api/compose' && method === 'POST') {
      const cat = await getCatalog(); const pose = cat._poses[body.pose_id], costume = cat._costumes[body.costume_id];
      if (!pose || !costume) return jsonResp({ detail: '没找到所选姿势/服装' }, 400);
      try { const c = await composeCollage(body.head, pose, costume); return jsonResp({ ok: true, name: '三合一参考板.jpg', data_url: c.dataUrl, prompt: c.prompt }); }
      catch (e) { return jsonResp({ detail: errMsg(e) }, 400); }
    }
    if (path === '/api/generate' && method === 'POST') return handleGenerate(body);
    if (path === '/api/compare' && method === 'POST') return handleCompare(body);
    if (path === '/api/save' && method === 'POST') {
      const list = getReports(); const name = String(body.filename || ('report_' + Date.now() + '.md')).replace(/[\\/:*?"<>|]/g, '_');
      list.unshift({ name, mtime: nowStr(), content: String(body.markdown || '') }); putReports(list);
      return jsonResp({ saved: name });
    }
    if (path === '/api/reports' && method === 'GET') {
      return jsonResp({ reports: getReports().map((r) => ({ name: r.name, mtime: r.mtime, size: (r.content || '').length })) });
    }
    if (path === '/api/report' && method === 'GET') {
      const q = new URLSearchParams(url.split('?')[1] || ''); const name = q.get('name') || ''; const rep = getReports().find((r) => r.name === name);
      if (!rep) return jsonResp({ detail: '报告不存在' }, 404);
      return jsonResp({ name: rep.name, content: rep.content });
    }
    if (path === '/api/refs' && method === 'GET') {
      return jsonResp({ galleries: [
        { title: 'ai-pose-gallery-zh 原图库（姿势/服装/人像）', url: 'https://ai-pose-gallery.anhao.app/', desc: '本页只内置公开 SFW 姿势/服装子集；更多内容可到原项目查看' },
        { title: 'ai-pose-gallery-zh GitHub 仓库', url: 'https://github.com/anhao/ai-pose-gallery-zh', desc: '图库来源（MIT / 个人学习用）' },
        { title: 'Google AI Studio（免费申请 Gemini API Key）', url: 'https://aistudio.google.com/apikey', desc: '静态版生图推荐：浏览器可直连，有免费额度' },
      ] });
    }
    if (path === '/api/models' && method === 'POST') {
      return jsonResp({ ok: true, count: 0, note: '静态版说明：不需要点“检测模型”。生图请在下面选「Google Gemini 图像」并填 Google AI Studio 的免费 API Key（aistudio.google.com/apikey）；Cloudflare / OpenAI 兼容接口需支持浏览器跨域（CORS）或用自建 Worker 代理，详见 README。', vision: [], image: [] });
    }
    if (path === '/api/comfy/check') {
      return jsonResp({ detail: 'GitHub Pages 静态版不能直连本机 ComfyUI；想用免费的本地模型请下载「本地一键版」（见仓库 Releases），或改选云端 Gemini' }, 400);
    }
    return jsonResp({ detail: '静态版未实现的接口：' + path }, 404);
  }

  window.fetch = function (input, opts) {
    let url = typeof input === 'string' ? input : (input && input.url) || '';
    if (url.startsWith('/api/')) {
      return handleApi(url, opts).catch((e) => jsonResp({ detail: '静态版内部错误：' + errMsg(e) }, 500));
    }
    return realFetch(input, opts);
  };
})();
