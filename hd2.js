/* ==========================================================================
   HD2 —— 高清质感升级层（v2.0）
   目标：把「程序化沙盘」推到接近实景渲染的观感。
   策略：不改基础代码，场景建好后在本层做三件事——
     ① 重做程序化 PBR 贴图（高分辨率、世界米制 UV、法线/粗糙度齐全）
     ② 重建四塔与低层建筑的立面细节（真实进深、檐口、木构、门窗套）
     ③ 重做植被、街道家具、地面与天空/光照/后期
   所有随机走固定种子，刷新一致。
   ========================================================================== */
import { mergeGeometries } from 'three/addons/BufferGeometryUtils.js';

export async function init(B){
  const T = B.THREE;
  const ctx = { T, B, mergeGeometries };
  ctx.textures = buildTextures();
  patchSky(ctx);
  patchMaterials(ctx);
  rebuildTowers(ctx);
  patchWorld(ctx);
  // v1.67 已有完整街道家具，不重复叠加 v2.0 的一套。
  if (!B.preserveBaseWorld) patchStreet(ctx);
  patchWater(ctx);
  patchPost(ctx);
  driveNight(ctx);
  markReady();
  window.__HD2 = ctx;
  return ctx;
}
function driveNight(ctx){
  const B = ctx.B;
  const tick = () => {
    const night = (B.weather && (B.weather.night != null ? B.weather.night : 0)) || 0;
    for (const m of ctx.towerGlass || []) m.emissiveIntensity = night * 0.55;
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
function markReady(){ try { window.__HD2_READY = true; } catch(e){} }

/* ======================= 1. 程序化 PBR 贴图 ======================= */
function cvs(w, h){ const c = document.createElement('canvas'); c.width = w; c.height = h || w; return c; }
function rng(seed){ let s = seed >>> 0; return () => { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; return (s >>> 0) / 4294967296; }; }

function valueNoise(seed){
  const perm = new Uint8Array(512), p = new Uint8Array(256);
  const r = rng(seed);
  for (let i = 0; i < 256; i++) p[i] = i;
  for (let i = 255; i > 0; i--){ const j = (r() * (i + 1)) | 0; const t = p[i]; p[i] = p[j]; p[j] = t; }
  for (let i = 0; i < 512; i++) perm[i] = p[i & 255];
  const fade = t => t * t * (3 - 2 * t);
  const grad = (h, x, y, z) => {
    const u = (h & 15) < 8 ? x : y, v = (h & 15) < 4 ? y : (h & 15) === 12 || (h & 15) === 14 ? x : z;
    return ((h & 1) ? -u : u) + ((h & 2) ? -v : v);
  };
  return function(x, y, z = 0.5){
    const X = Math.floor(x) & 255, Y = Math.floor(y) & 255, Z = Math.floor(z) & 255;
    const xf = x - Math.floor(x), yf = y - Math.floor(y), zf = z - Math.floor(z);
    const u = fade(xf), v = fade(yf), w = fade(zf);
    const A = perm[X] + Y, AA = perm[A] + Z, AB = perm[A + 1] + Z;
    const Bn = perm[X + 1] + Y, BA = perm[Bn] + Z, BB = perm[Bn + 1] + Z;
    const l = (a, b, t) => a + (b - a) * t;
    return l(l(l(grad(perm[AA], xf, yf, zf), grad(perm[BA], xf - 1, yf, zf), u),
             l(grad(perm[AB], xf, yf - 1, zf), grad(perm[BB], xf - 1, yf - 1, zf), u), v),
           l(l(grad(perm[AA + 1], xf, yf, zf - 1), grad(perm[BA + 1], xf - 1, yf, zf - 1), u),
             l(grad(perm[AB + 1], xf, yf - 1, zf - 1), grad(perm[BB + 1], xf - 1, yf - 1, zf - 1), u), v), w);
  };
}
// 可平铺 fbm（坐标按整数频率，wrap 后无缝）
function fbmTile(nz, seed, oct = 4, base = 4){
  return (x, y) => {   // x,y ∈ [0,1)
    let sum = 0, amp = 0.5, f = base, norm = 0;
    for (let i = 0; i < oct; i++){
      sum += nz(x * f, y * f) * amp; norm += amp; amp *= 0.5; f *= 2;
    }
    return sum / norm;
  };
}

function normalFromHeight(canvas, strength){
  const S = canvas.width, src = canvas.getContext('2d').getImageData(0, 0, S, S).data;
  const out = cvs(S), octx = out.getContext('2d'), img = octx.createImageData(S, S);
  const H = (x, y) => src[((((y % S) + S) % S) * S + (((x % S) + S) % S)) * 4] / 255;
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++){
    const dx = (H(x + 1, y) - H(x - 1, y)) * strength;
    const dy = (H(x, y + 1) - H(x, y - 1)) * strength;
    const nx = -dx, ny = -dy, len = Math.sqrt(nx * nx + ny * ny + 1), i = (y * S + x) * 4;
    img.data[i] = ((nx / len * 0.5 + 0.5) * 255) | 0;
    img.data[i + 1] = ((ny / len * 0.5 + 0.5) * 255) | 0;
    img.data[i + 2] = ((1 / len * 0.5 + 0.5) * 255) | 0;
    img.data[i + 3] = 255;
  }
  octx.putImageData(img, 0, 0);
  return out;
}
function canvasTex(c, srgb = true, rx = 1, ry = 1){
  const t = new (window.__BRIDGE.THREE.CanvasTexture)(c);
  t.wrapS = t.wrapT = window.__BRIDGE.THREE.RepeatWrapping;
  t.repeat.set(rx, ry);
  t.anisotropy = 8;
  if (srgb) t.colorSpace = window.__BRIDGE.THREE.SRGBColorSpace;
  return t;
}

/* —— 各类材质的高分辨率贴图（全部按“世界米制”设定格距） —— */
function buildTextures(){
  const THREE = window.__BRIDGE.THREE;
  const sets = {};

  const mk = (S, tile, draw, ns = 0.4) => {
    const c = cvs(S), h = cvs(S), r = cvs(S);
    draw(c.getContext('2d'), h.getContext('2d'), r.getContext('2d'), S);
    return { map: canvasTex(c), normalMap: canvasTex(normalFromHeight(h, ns), false), roughnessMap: canvasTex(r, false), tile, normalScale: 0.32 };
  };
  const px = (g, W, H, fn) => {
    const img = g.createImageData(W, H);
    fn(img.data, W, H);
    g.putImageData(img, 0, 0);
  };

  /* 1) 白抹灰（校区低层主力墙体）：几乎纯色 + 极细颗粒，只在掠射角透出一点表面感 */
  sets.plaster = mk(512, 2.6, (g, hg, rg, S) => {
    const rr = rng(101);
    px(g, S, S, (d, w, h) => {
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++){
        const i = (y * w + x) * 4, k = 1 + (rr() - 0.5) * 0.012;
        d[i] = Math.min(255, 247 * k) | 0; d[i + 1] = Math.min(255, 245 * k) | 0; d[i + 2] = Math.min(255, 241 * k) | 0; d[i + 3] = 255;
      }
    });
    px(hg, S, S, (d, w, h) => {
      for (let i = 0; i < w * h * 4; i += 4){ const v = 128 + (rr() - 0.5) * 26; d[i] = d[i + 1] = d[i + 2] = v | 0; d[i + 3] = 255; }
    });
    px(rg, S, S, (d, w, h) => {
      for (let i = 0; i < w * h * 4; i += 4){ const v = 230 + (rr() - 0.5) * 8; d[i] = d[i + 1] = d[i + 2] = v | 0; d[i + 3] = 255; }
    });
  }, 0.10);

  /* 2) 陶瓦屋面：一排排筒瓦 + 每片瓦的明暗与窑变（红/橙/酒红/绿） */
  const roof = (seed, base, light, dark, rows) => mk(512, 2.6, (g, hg, rg, S) => {
    const rr = rng(seed), rowH = S / rows, tw = rowH * 1.05;
    g.fillStyle = dark; g.fillRect(0, 0, S, S);
    hg.fillStyle = '#2a2a2a'; hg.fillRect(0, 0, S, S);
    rg.fillStyle = '#c8c8c8'; rg.fillRect(0, 0, S, S);
    for (let r = 0; r < rows; r++){
      const y = r * rowH, off = (r % 2) * tw * 0.5;
      for (let x = -tw * 2; x < S + tw; x += tw){
        const p = x + off, k = 0.84 + rr() * 0.30;
        const col = mixCol(base, light, (rr() - 0.35) * 0.8);
        const grd = g.createLinearGradient(p, 0, p + tw, 0);
        grd.addColorStop(0, shade(col, 0.60 * k)); grd.addColorStop(0.16, shade(col, 0.92 * k));
        grd.addColorStop(0.48, shade(col, 1.10 * k)); grd.addColorStop(0.74, shade(col, 0.98 * k));
        grd.addColorStop(1, shade(col, 0.56 * k));
        g.fillStyle = grd;
        g.beginPath(); g.moveTo(p, y + rowH); g.quadraticCurveTo(p + tw * 0.5, y + rowH * 0.62, p + tw, y + rowH);
        g.lineTo(p + tw, y); g.lineTo(p, y); g.closePath(); g.fill();
        // 叠压阴影
        g.fillStyle = 'rgba(24,12,8,0.34)'; g.fillRect(p, y + rowH - 2.5, tw, 2.5);
        // 瓦脊高光
        const grd2 = hg.createLinearGradient(p, 0, p + tw, 0);
        grd2.addColorStop(0, '#111'); grd2.addColorStop(0.5, '#f2f2f2'); grd2.addColorStop(1, '#111');
        hg.fillStyle = grd2; hg.fillRect(p + 1, y + 2, tw - 2, rowH - 3);
      }
      hg.fillStyle = 'rgba(0,0,0,0.55)'; hg.fillRect(0, y + rowH - 3, S, 3);
    }
  }, 0.5);
  sets.roofOrange = roof(21, '#bf5330', '#dc8a5c', '#8a3a24', 8);
  sets.roofWine   = roof(22, '#8c332c', '#b05a4b', '#4a1613', 9);
  sets.roofGreen  = roof(23, '#486e40', '#74a061', '#24381f', 9);
  sets.roofCyan   = roof(24, '#557787', '#8aa9b7', '#263842', 9);

  /* 3) 石板瓦（蓝灰/深灰）：矩形板岩错缝 */
  const slate = (seed, base, light, rows) => mk(512, 1.3, (g, hg, rg, S) => {
    const rr = rng(seed), rowH = S / rows, tw = rowH * 1.35;
    g.fillStyle = '#20262a'; g.fillRect(0, 0, S, S);
    hg.fillStyle = '#333'; hg.fillRect(0, 0, S, S);
    rg.fillStyle = '#b8b8b8'; rg.fillRect(0, 0, S, S);
    for (let r = 0; r < rows; r++){
      const y = r * rowH, off = (r % 2) * tw * 0.5;
      for (let x = -tw; x < S + tw; x += tw){
        const p = x + off, k = 0.82 + rr() * 0.34;
        const col = mixCol(base, light, rr() * 0.7);
        g.fillStyle = shade(col, k);
        g.fillRect(p + 1.5, y + 1, tw - 3, rowH - 2);
        g.fillStyle = 'rgba(255,255,255,0.06)'; g.fillRect(p + 1.5, y + 1, tw - 3, 2);
        g.fillStyle = 'rgba(0,0,0,0.32)'; g.fillRect(p + 1.5, y + rowH - 3, tw - 3, 2.5);
        hg.fillStyle = '#dcdcdc'; hg.fillRect(p + 2, y + 2, tw - 4, rowH - 4);
        hg.fillStyle = '#333'; hg.fillRect(p, y, 2, rowH);
      }
    }
  }, 0.6);
  sets.slateBlue = slate(31, '#4e5f6b', '#6f8390', 14);
  sets.slateDark = slate(32, '#30383e', '#4d585f', 14);

  /* 4) 石材铺装：大板 + 深缝 + 轻微色差 */
  sets.paving = mk(1024, 3.2, (g, hg, rg, S) => {
    const rr = rng(41), N = 3, cell = S / N;
    const nz = valueNoise(42), f = fbmTile(nz, 42, 4, 6);
    g.fillStyle = '#8f8878'; g.fillRect(0, 0, S, S);
    hg.fillStyle = '#9a9a9a'; hg.fillRect(0, 0, S, S);
    rg.fillStyle = '#d0d0d0'; rg.fillRect(0, 0, S, S);
    for (let y = 0; y < N; y++) for (let x = 0; x < N; x++){
      const k = 0.94 + rr() * 0.14, base = mixCol('#cfc8b8', '#e2dccb', rr());
      g.fillStyle = shade(base, k);
      g.fillRect(x * cell + 2, y * cell + 2, cell - 4, cell - 4);
      // 板面颗粒 + 斑驳
      for (let i = 0; i < 220; i++){
        const d = rr() * (cell - 10);
        g.fillStyle = `rgba(${rr() > 0.5 ? 255 : 70},${rr() > 0.5 ? 252 : 70},${rr() > 0.5 ? 240 : 64},${0.02 + rr() * 0.05})`;
        g.fillRect(x * cell + 5 + d, y * cell + 5 + rr() * (cell - 10), 1 + rr() * 3, 1 + rr() * 2);
      }
      hg.fillStyle = '#c8c8c8'; hg.fillRect(x * cell + 3, y * cell + 3, cell - 6, cell - 6);
    }
    // 缝
    g.strokeStyle = 'rgba(70,66,58,0.65)'; g.lineWidth = 2;
    for (let i = 0; i <= N; i++){
      g.beginPath(); g.moveTo(i * cell, 0); g.lineTo(i * cell, S); g.stroke();
      g.beginPath(); g.moveTo(0, i * cell); g.lineTo(S, i * cell); g.stroke();
    }
  }, 0.55);

  /* 5) 沥青：细骨料 + 轻微修补 + 轮胎磨亮带 */
  sets.asphalt = mk(1024, 7.0, (g, hg, rg, S) => {
    const rr = rng(51), nz = valueNoise(52), f = fbmTile(nz, 52, 4, 5);
    px(g, S, S, (d, w, h) => {
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++){
        const t = f(x / w, y / h), g0 = 0.9 + t * 0.25 + (rr() - 0.5) * 0.25;
        const i = (y * w + x) * 4;
        d[i] = Math.min(255, 72 * g0) | 0; d[i + 1] = Math.min(255, 74 * g0) | 0; d[i + 2] = Math.min(255, 78 * g0) | 0; d[i + 3] = 255;
        if (rr() < 0.06){ d[i] += 25; d[i + 1] += 25; d[i + 2] += 25; }
      }
    });
    px(rg, S, S, (d, w, h) => {
      for (let i = 0; i < w * h * 4; i += 4){ const v = 205 + (rr() - 0.5) * 40; d[i] = d[i + 1] = d[i + 2] = v | 0; d[i + 3] = 255; }
    });
    g.strokeStyle = 'rgba(20,20,20,0.5)'; g.lineWidth = 1.5;
    for (let i = 0; i < 5; i++){
      g.beginPath(); let x = rr() * S, y = 0;
      g.moveTo(x, y);
      while (y < S){ y += 20 + rr() * 30; x += (rr() - 0.5) * 14; g.lineTo(x, y); }
      g.stroke();
    }
  }, 0.25);

  /* 6) 砖（勒脚、围墙） */
  sets.brick = mk(512, 1.6, (g, hg, rg, S) => {
    const rr = rng(61), bh = 26, bw = 56;
    g.fillStyle = '#b7ae9d'; g.fillRect(0, 0, S, S);
    hg.fillStyle = '#555'; hg.fillRect(0, 0, S, S);
    rg.fillStyle = '#dedede'; rg.fillRect(0, 0, S, S);
    for (let r = 0; r < S / bh; r++){
      const off = (r % 2) * bw * 0.5;
      for (let x = -bw; x < S + bw; x += bw){
        const k = 0.8 + rr() * 0.36;
        g.fillStyle = `rgb(${(124 * k) | 0},${(70 * k) | 0},${(56 * k) | 0})`;
        g.fillRect(x + off + 2, r * bh + 2, bw - 4, bh - 4);
        g.fillStyle = 'rgba(255,255,255,0.10)'; g.fillRect(x + off + 2, r * bh + 2, bw - 4, 2);
        g.fillStyle = 'rgba(0,0,0,0.18)'; g.fillRect(x + off + 2, r * bh + bh - 4, bw - 4, 2);
        hg.fillStyle = '#d8d8d8'; hg.fillRect(x + off + 3, r * bh + 3, bw - 6, bh - 6);
      }
    }
  }, 0.6);

  /* 7) 木材（半木构架 / 木质栏板 / 栈道） */
  sets.wood = mk(512, 1.8, (g, hg, rg, S) => {
    const rr = rng(71), rows = 6, hh = S / rows;
    g.fillStyle = '#4d3524'; g.fillRect(0, 0, S, S);
    hg.fillStyle = '#9a9a9a'; hg.fillRect(0, 0, S, S);
    for (let r = 0; r < rows; r++){
      const y = r * hh, base = mixCol('#6b4a30', '#8a6242', rr());
      g.fillStyle = shade(base, 0.9 + rr() * 0.2);
      g.fillRect(0, y + 1, S, hh - 2);
      for (let i = 0; i < 60; i++){
        g.strokeStyle = `rgba(${rr() > 0.5 ? 40 : 190},${rr() > 0.5 ? 26 : 150},${rr() > 0.5 ? 18 : 110},${0.05 + rr() * 0.12})`;
        g.lineWidth = 0.6 + rr() * 1.4;
        g.beginPath();
        const sx = rr() * S, sy = y + 2 + rr() * (hh - 4);
        g.moveTo(sx, sy);
        g.bezierCurveTo(sx + S * 0.3, sy + (rr() - 0.5) * 5, sx + S * 0.6, sy + (rr() - 0.5) * 5, S, sy + (rr() - 0.5) * 3);
        g.stroke();
      }
      hg.fillStyle = '#303030'; hg.fillRect(0, y, S, 2);
    }
  }, 0.4);

  /* 8) 草地（近景局部用，避免大面积网格感） */
  sets.grass = mk(512, 3.2, (g, hg, rg, S) => {
    const rr = rng(81), nz = valueNoise(82), f = fbmTile(nz, 82, 4, 5);
    px(g, S, S, (d, w, h) => {
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++){
        const t = f(x / w, y / h), k = 0.78 + t * 0.5;
        const i = (y * w + x) * 4;
        d[i] = (86 * k) | 0; d[i + 1] = (118 * k) | 0; d[i + 2] = (62 * k) | 0; d[i + 3] = 255;
      }
    });
    // 草叶笔触
    for (let i = 0; i < 2600; i++){
      const x = rr() * S, y = rr() * S, l = 4 + rr() * 10, a = (rr() - 0.5) * 0.6;
      g.strokeStyle = `rgba(${(60 + rr() * 60) | 0},${(102 + rr() * 60) | 0},${(44 + rr() * 40) | 0},${0.25 + rr() * 0.4})`;
      g.lineWidth = 0.8 + rr();
      g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.sin(a) * l, y - Math.cos(a) * l); g.stroke();
    }
    px(rg, S, S, (d, w, h) => {
      for (let i = 0; i < w * h * 4; i += 4){ const v = 220 + (rr() - 0.5) * 50; d[i] = d[i + 1] = d[i + 2] = v | 0; d[i + 3] = 255; }
    });
  }, 0.3);

  return sets;
}

function mixCol(a, b, t){
  const A = parseInt(a.slice(1), 16), B = parseInt(b.slice(1), 16);
  const r = ((A >> 16) & 255) * (1 - t) + ((B >> 16) & 255) * t;
  const g = ((A >> 8) & 255) * (1 - t) + ((B >> 8) & 255) * t;
  const bl = (A & 255) * (1 - t) + (B & 255) * t;
  return `rgb(${r | 0},${g | 0},${bl | 0})`;
}
function shade(hex, k){
  if (hex.startsWith('rgb')) return hex;
  const n = parseInt(hex.slice(1), 16);
  return `rgb(${Math.min(255, ((n >> 16) & 255) * k) | 0},${Math.min(255, ((n >> 8) & 255) * k) | 0},${Math.min(255, (n & 255) * k) | 0})`;
}

/* ======================= 2. 天空 ======================= */
function patchSky(ctx){
  const { T, B } = ctx;
  const scene = B.scene;
  let skyMesh = null;
  scene.traverse(o => { if (o.isMesh && o.material && o.material.uniforms && o.material.uniforms.topCol) skyMesh = o; });
  if (!skyMesh) return;
  const mat = skyMesh.material;
  mat.uniforms.uCloud = { value: 1.0 };
  mat.uniforms.uTime = { value: 0 };
  mat.fragmentShader = `
    varying vec3 vDir;
    uniform vec3 topCol; uniform vec3 bottomCol; uniform vec3 sunDir; uniform vec3 sunCol;
    uniform float uGlow; uniform float uEnv; uniform float uCloud; uniform float uTime;
    float hash(vec3 p){ return fract(sin(dot(p, vec3(127.1,311.7,74.7))) * 43758.5453); }
    float noise(vec3 p){
      vec3 i = floor(p), f = fract(p);
      f = f*f*(3.0-2.0*f);
      float n000 = hash(i), n100 = hash(i+vec3(1,0,0)), n010 = hash(i+vec3(0,1,0)), n110 = hash(i+vec3(1,1,0));
      float n001 = hash(i+vec3(0,0,1)), n101 = hash(i+vec3(1,0,1)), n011 = hash(i+vec3(0,1,1)), n111 = hash(i+vec3(1,1,1));
      return mix(mix(mix(n000,n100,f.x),mix(n010,n110,f.x),f.y),
                 mix(mix(n001,n101,f.x),mix(n011,n111,f.x),f.y), f.z);
    }
    float fbm3(vec3 p){
      float s = 0.0, a = 0.5;
      for(int i=0;i<5;i++){ s += noise(p)*a; p *= 2.03; a *= 0.5; }
      return s;
    }
    void main(){
      vec3 d = normalize(vDir);
      float h = clamp(d.y * 0.5 + 0.5, 0.0, 1.0);
      vec3 col = mix(bottomCol, topCol, pow(h, 0.62));
      // 地平线雾霭带
      float hz = pow(1.0 - clamp(abs(d.y), 0.0, 1.0), 5.0);
      col = mix(col, bottomCol, hz * 0.62);
      // 太阳 mie 光晕
      float mu = max(dot(d, normalize(sunDir)), 0.0);
      float mie = pow(mu, 6.0) * 0.13 + pow(mu, 48.0) * 0.45
                + pow(mu, 300.0) * 1.5 + pow(mu, 3000.0) * 7.0;
      col += sunCol * mie * uGlow;
      // —— 云层：以视线方向投到高空平面（y=0.28），fbm 得到积云边缘 ——
      if (d.y > 0.005){
        vec2 cp = d.xz / max(d.y, 0.02) * 0.34 + vec2(uTime * 0.004, uTime * 0.002);
        float c1 = fbm3(vec3(cp * 1.0, 2.0));
        float c2 = fbm3(vec3(cp * 3.2 + 9.1, 7.0));
        float cloud = smoothstep(0.60, 0.86, c1 * 0.82 + c2 * 0.22);
        // 越靠地平线越薄（透视压扁）
        cloud *= smoothstep(0.03, 0.30, d.y) * (1.0 - uEnv * 0.85);
        // 云的受光：朝太阳方向一侧更亮，背光偏灰蓝
        float lit = 0.55 + 0.45 * pow(mu, 2.0);
        vec3 cc = mix(bottomCol * 1.25 + vec3(0.15), vec3(1.02,1.00,0.97), lit);
        cc = mix(cc, cc * (0.75 + 0.25 * topCol), 0.35);
        // 云底阴影
        cc *= 0.92 + 0.12 * c2;
        col = mix(col, cc, cloud * 0.72 * uCloud);
      }
      if (d.y < 0.0){
        float t = clamp(-d.y * 5.0, 0.0, 1.0);
        vec3 low = mix(bottomCol * 0.6, vec3(0.055, 0.062, 0.068), uEnv);
        col = mix(col, low, smoothstep(0.0, 1.0, t));
      }
      col = mix(col, min(col, vec3(6.0)), uEnv);
      gl_FragColor = vec4(max(col, vec3(0.0)), 1.0);
    }`;
  mat.needsUpdate = true;

  // 每帧推进云层
  const clock = { t: 0 };
  const loop = () => { clock.t += 0.016; mat.uniforms.uTime.value = clock.t; requestAnimationFrame(loop); };
  requestAnimationFrame(loop);

  ctx.skyMesh = skyMesh;
  ctx.skyMat = mat;
}

/* ======================= 3. 贴图与材质重铺 ======================= */
function worldUV(mesh, tile){
  const g = mesh.geometry;
  if (!g || !g.attributes || !g.attributes.position) return;
  const pos = g.attributes.position, nor = g.attributes.normal;
  if (!nor) g.computeVertexNormals();
  const n = pos.count, uv = new Float32Array(n * 2);
  const N = g.attributes.normal;
  for (let i = 0; i < n; i++){
    const nx = Math.abs(N.getX(i)), ny = Math.abs(N.getY(i)), nz = Math.abs(N.getZ(i));
    let u, v;
    if (ny > nx && ny > nz){ u = pos.getX(i); v = pos.getZ(i); }
    else if (nx >= nz){ u = pos.getZ(i); v = pos.getY(i); }
    else { u = pos.getX(i); v = pos.getY(i); }
    uv[i * 2] = u / tile; uv[i * 2 + 1] = v / tile;
  }
  g.setAttribute('uv', new T_UVBuffer(uv, 2));
}
function T_UVBuffer(arr, n){ return new (window.__BRIDGE.THREE.BufferAttribute)(arr, n); }

function patchMaterials(ctx){
  const { B } = ctx;
  const T = B.THREE, MAT = B.MAT, tex = ctx.textures;

  const setMat = (mat, set, opts = {}) => {
    if (!mat || !set) return;
    mat.map = set.map;
    if (set.normalMap){ mat.normalMap = set.normalMap; mat.normalScale = new T.Vector2(set.normalScale || 0.4, set.normalScale || 0.4); }
    if (set.roughnessMap) mat.roughnessMap = set.roughnessMap;
    mat.needsUpdate = true;
    mat.userData.hdTile = set.tile;
    if (opts.rough != null) mat.roughness = opts.rough;
    if (opts.color != null) mat.color = new T.Color(opts.color);
  };

  // 墙体：白抹灰为主
  for (const k of ['wallWhite','wallBlue','wallPurple','wallOrange','wallGreen','wallGray','wallGrayD','plaster','cornice','white','concrete','lintel']){
    setMat(MAT[k], tex.plaster, { rough: 0.86 });
  }
  MAT.wallWhite.color.set(0xfffaf2);
  MAT.wallPurple.color.set(0xfffaf2);
  MAT.wallGreen.color.set(0xfffaf2);
  MAT.plaster.color.set(0xfff8ee);

  // 屋面
  setMat(MAT.roofOrange, tex.roofOrange, { rough: 0.78 });
  setMat(MAT.roofPurple, tex.roofWine, { rough: 0.78 });
  setMat(MAT.roofWine, tex.roofWine, { rough: 0.78 });
  setMat(MAT.roofGreen, tex.roofOrange, { rough: 0.8, color: 0x5d7a44 });
  setMat(MAT.roofGray, tex.slateBlue, { rough: 0.72 });
  setMat(MAT.roofGrayD, tex.slateDark, { rough: 0.72 });
  setMat(MAT.roofSlate, tex.slateDark, { rough: 0.72 });
  setMat(MAT.roofSlateB, tex.slateBlue, { rough: 0.7 });
  setMat(MAT.roofSlateD, tex.slateDark, { rough: 0.7 });
  setMat(MAT.roofBlue, tex.roofCyan, { rough: 0.72 });
  setMat(MAT.roofDark, tex.slateDark, { rough: 0.7 });
  setMat(MAT.roofTop, tex.plaster, { rough: 0.8 });
  setMat(MAT.brick, tex.brick, { rough: 0.92 });
  setMat(MAT.timber, tex.wood, { rough: 0.8 });
  setMat(MAT.deckWood, tex.wood, { rough: 0.82 });
  setMat(MAT.quay, tex.paving, { rough: 0.9 });
  setMat(MAT.paving, tex.paving, { rough: 0.88 });
  setMat(MAT.plaza, tex.paving, { rough: 0.86 });
  setMat(MAT.road, tex.asphalt, { rough: 0.92 });
  MAT.plaza.color.set(0xb0a99a);
  MAT.paving.color.set(0xb6b0a2);
  MAT.road.color.set(0xffffff);

  // 给所有建筑几何铺世界米制 UV（按材质 tile 决定密度）
  const affected = new Set([
    MAT.wallWhite, MAT.wallBlue, MAT.wallPurple, MAT.wallOrange, MAT.wallGreen, MAT.wallGray, MAT.wallGrayD,
    MAT.plaster, MAT.roofOrange, MAT.roofPurple, MAT.roofWine, MAT.roofGreen, MAT.roofGray, MAT.roofGrayD,
    MAT.roofSlate, MAT.roofSlateB, MAT.roofSlateD, MAT.roofBlue, MAT.roofDark, MAT.brick, MAT.timber,
    MAT.deckWood, MAT.quay, MAT.concrete, MAT.cornice, MAT.white
  ]);
  const uvDone = new WeakSet();
  const geos = [];
  B.root.traverse(o => {
    if (!o.isMesh || o.isInstancedMesh) return;
    if (!affected.has(o.material)) return;
    if (uvDone.has(o.geometry)) return;
    uvDone.add(o.geometry);
    const tile = (o.material.userData && o.material.userData.hdTile) || 2;
    geos.push([o, tile]);
  });
  for (const [o, tile] of geos) worldUV(o, tile);
  console.log('[HD2] world-uv rebuilt for', geos.length, 'meshes');

  // 地面 & 广场：换成更高密度的铺装
  if (B.MAT.paving.map) B.MAT.paving.map.repeat.set(1, 1);
  ctx.matPatched = true;
}

/* ======================= 4. 四塔重建立面 ======================= */
function makeTowerRing(w, d, corner, bow, segs, sagK, h){
  const ax = w / 2 - corner, az = d / 2 - corner;
  const faces = [
    { x0:  w/2, z0: -az, x1:  w/2, z1:  az, nx: 1,  nz: 0,      bow: (d - 2*corner) * bow, main: true  },
    { x0:  w/2, z0:  az, x1:  ax,  z1:  d/2, nx: .7071, nz: .7071, bow: 0, main: false },
    { x0:  ax,  z0:  d/2,x1: -ax,  z1:  d/2, nx: 0,  nz: 1,      bow: (w - 2*corner) * bow, main: true  },
    { x0: -ax,  z0:  d/2,x1: -w/2,z1:  az,   nx: -.7071, nz: .7071, bow: 0, main: false },
    { x0: -w/2,z0:  az, x1: -w/2,z1: -az,    nx: -1, nz: 0,      bow: (d - 2*corner) * bow, main: true  },
    { x0: -w/2,z0: -az, x1: -ax, z1: -d/2,   nx: -.7071, nz: -.7071, bow: 0, main: false },
    { x0: -ax, z0: -d/2,x1:  ax, z1: -d/2,   nx: 0,  nz: -1,     bow: (w - 2*corner) * bow, main: true  },
    { x0:  ax, z0: -d/2,x1:  w/2,z1: -az,    nx: .7071, nz: -.7071, bow: 0, main: false }
  ];
  const nodes = [];
  faces.forEach(f => {
    const nSeg = f.main ? segs : 1;
    const dx = f.x1 - f.x0, dz = f.z1 - f.z0, L = Math.hypot(dx, dz);
    for (let i = 0; i < nSeg; i++){
      const u = i / nSeg, u2 = (i + 1) / nSeg;
      const bx = 4 * u * (1 - u), bx2 = 4 * u2 * (1 - u2);
      const p0 = { x: f.x0 + dx * u + f.nx * f.bow * bx, z: f.z0 + dz * u + f.nz * f.bow * bx,
                   ty: f.main ? h - sagK * Math.sin(Math.PI * u) : h, nx: f.nx, nz: f.nz, main: f.main };
      const p1 = { x: f.x0 + dx * u2 + f.nx * f.bow * bx2, z: f.z0 + dz * u2 + f.nz * f.bow * bx2,
                   ty: f.main ? h - sagK * Math.sin(Math.PI * u2) : h, nx: f.nx, nz: f.nz, main: f.main };
      nodes.push({ a: p0, b: p1, len: Math.hypot(p1.x - p0.x, p1.z - p0.z),
        ang: Math.atan2(p1.x - p0.x, p1.z - p0.z), nx: f.nx, nz: f.nz, main: f.main });
    }
  });
  return nodes;
}

function buildTowerHD(ctx, t){
  const THREE = ctx.T, merge = ctx.mergeGeometries, B = ctx.B;
  const H = t.h, w = t.w, d = t.d;
  const pal = {
    '6#': { fin: 0xc05018, fin2: 0xe08b3c, glass: 0x33403f, glassR: 0.10, metal: 0.55, accent: 0xd2701f },
    '3#': { fin: 0x1b1c1f, fin2: 0xddb04c, glass: 0x15171a, glassR: 0.11, metal: 0.55, accent: 0xc9a04a },
    '1#': { fin: 0x2f9cc0, fin2: 0x86d6e8, glass: 0x1c6a86, glassR: 0.10, metal: 0.55, accent: 0x54badb },
    '7#': { fin: 0x8c2426, fin2: 0xc04a44, glass: 0x35181b, glassR: 0.10, metal: 0.55, accent: 0x9e2e30 }
  }[t.id] || { fin: 0xb25a2d, fin2: 0xd9864d, glass: 0x8ea6b4, glassR: 0.07, metal: 0.85, accent: 0xc9753f };

  const CORNER = 2.6, BOW = 0.05, SAGK = H * 0.055 * 0 + Math.max(w, d) * 0.035, INSET = 0.44, SEGS = 12;
  const nodes = makeTowerRing(w, d, CORNER, BOW, SEGS, SAGK, H);
  const g = new THREE.Group();

  /* 玻璃壳体 */
  const gp = [], gn = [], guv = [];
  let acc = 0;
  const perim = nodes.reduce((a, n) => a + n.len, 0);
  for (const n of nodes){
    if (n.len < 0.05) continue;
    const a = n.a, b = n.b;
    const ax = a.x - a.nx * INSET, az = a.z - a.nz * INSET;
    const bx = b.x - b.nx * INSET, bz = b.z - b.nz * INSET;
    const A = [ax, 0, az], Bv = [bx, 0, bz], C = [bx, b.ty, bz], D = [ax, a.ty, az];
    const u0 = acc / perim, u1 = (acc + n.len) / perim;
    const tri = (p, q, r) => { gp.push(...p, ...q, ...r); };
    tri(A, Bv, C); tri(A, C, D);
    guv.push(u0, 0, u1, 0, u1, 1, u0, 0, u1, 1, u0, 1);
    for (let k = 0; k < 6; k++) gn.push(n.nx, 0, n.nz);
    acc += n.len;
  }
  const glassGeo = new THREE.BufferGeometry();
  glassGeo.setAttribute('position', new THREE.Float32BufferAttribute(gp, 3));
  glassGeo.setAttribute('uv', new THREE.Float32BufferAttribute(guv, 2));
  glassGeo.computeVertexNormals();
  const glassMat = new THREE.MeshPhysicalMaterial({
    color: pal.glass, metalness: pal.metal, roughness: pal.glassR,
    envMap: B.scene.environment || null, envMapIntensity: 1.15, clearcoat: 0.8, clearcoatRoughness: 0.03,
    reflectivity: 1.0,
    emissive: 0xffbe78, emissiveIntensity: 0, side: THREE.DoubleSide
  });
  ctx.towerGlass = ctx.towerGlass || [];
  ctx.towerGlass.push(glassMat);
  const glass = new THREE.Mesh(glassGeo, glassMat);
  g.add(glass);

  const FLOOR = 4.1, nFloor = Math.max(10, Math.round(H / FLOOR));
  const finGeo = [], fin2Geo = [], bandGeo = [];
  const STEP = 7.4;
  let sPos = 0, lastBay = -1e9;
  const bayPts = [];
  for (const n of nodes){
    sPos += n.len;
    if (sPos - lastBay >= STEP || sPos === n.len){
      bayPts.push(n.a); lastBay = sPos;
    }
  }
  for (const p of bayPts){
    const box = new THREE.BoxGeometry(0.44, H + 0.6, 0.40);
    const M = new THREE.Matrix4().makeRotationY(Math.atan2(p.nx, p.nz));
    M.setPosition(p.x + p.nx * 0.10, H / 2, p.z + p.nz * 0.10);
    finGeo.push(box.applyMatrix4(M));
  }
  for (let i = 0; i < bayPts.length; i++){
    const a = bayPts[i], b = bayPts[(i + 1) % bayPts.length];
    const mx = (a.x + b.x) * 0.5, mz = (a.z + b.z) * 0.5;
    const ang = Math.atan2(b.x - a.x, b.z - a.z);
    const box = new THREE.BoxGeometry(0.14, H + 0.2, 0.28);
    const M = new THREE.Matrix4().makeRotationY(ang);
    M.setPosition(mx + a.nx * 0.02, H / 2, mz + a.nz * 0.02);
    fin2Geo.push(box.applyMatrix4(M));
  }
  // 横向楼层带
  for (let f = 1; f <= nFloor; f++){
    const y = (H / nFloor) * f;
    for (const n of nodes){
      if (n.len < 0.4) continue;
      const a = n.a, b = n.b;
      const box = new THREE.BoxGeometry(0.34, 0.40, n.len + 0.03);
      const M = new THREE.Matrix4().makeRotationY(n.ang);
      M.setPosition((a.x + b.x) / 2 + n.nx * 0.11, y, (a.z + b.z) / 2 + n.nz * 0.11);
      bandGeo.push(box.applyMatrix4(M));
    }
  }
  const finMesh = new THREE.Mesh(merge(finGeo), new THREE.MeshStandardMaterial({ color: pal.fin, roughness: 0.44, metalness: 0.30 }));
  const fin2Mesh = new THREE.Mesh(merge(fin2Geo), new THREE.MeshStandardMaterial({ color: pal.fin2, roughness: 0.46, metalness: 0.25 }));
  const bandMesh = new THREE.Mesh(merge(bandGeo), new THREE.MeshStandardMaterial({ color: pal.fin, roughness: 0.42, metalness: 0.32 }));
  [finMesh, fin2Mesh, bandMesh].forEach(m => { m.castShadow = true; m.receiveShadow = true; g.add(m); });

  if (t.id === '3#'){
    const gold = [], rnd = rng(303);
    for (let i = 0; i < bayPts.length; i++){
      const p = bayPts[i];
      if (rnd() < 0.42){
        const y = ((rnd() * (nFloor - 1)) | 0 + 1) * FLOOR + 1.2;
        const box = new THREE.BoxGeometry(0.30, FLOOR * 1.3, 0.32);
        const M = new THREE.Matrix4().makeRotationY(Math.atan2(p.nx, p.nz) + Math.PI / 2);
        M.setPosition(p.x + p.nx * 0.17, y, p.z + p.nz * 0.17);
        gold.push(box.applyMatrix4(M));
      }
    }
    g.add(new THREE.Mesh(merge(gold), new THREE.MeshStandardMaterial({ color: 0xc9a04a, roughness: 0.3, metalness: 0.7, envMapIntensity: 1.2 })));
  }

  // 女儿墙
  const par = [];
  for (const n of nodes){
    if (n.len < 0.3) continue;
    const a = n.a, b = n.b;
    const box = new THREE.BoxGeometry(0.9, 1.3, n.len + 0.05);
    const M = new THREE.Matrix4().makeRotationY(n.ang);
    M.setPosition((a.x + b.x) / 2 + n.nx * 0.18, (a.ty + b.ty) / 2 + 0.55, (a.z + b.z) / 2 + n.nz * 0.18);
    par.push(box.applyMatrix4(M));
  }
  const parMesh = new THREE.Mesh(merge(par), new THREE.MeshStandardMaterial({ color: 0xefede4, roughness: 0.62 }));
  parMesh.castShadow = true; g.add(parMesh);

  // 屋顶
  const roofY = H - SAGK - 0.2;
  const roofSlab = new THREE.Mesh(new THREE.BoxGeometry(w - 3, 0.4, d - 3),
    new THREE.MeshStandardMaterial({ color: 0x8fa07e, roughness: 0.9 }));
  roofSlab.position.y = roofY; g.add(roofSlab);
  const rnd2 = rng(307), shrub = [];
  for (let i = 0; i < 22; i++){
    const s = 0.9 + rnd2() * 1.5;
    const geo = new THREE.IcosahedronGeometry(s, 1);
    geo.scale(1, 0.6, 1);
    geo.translate((rnd2() - 0.5) * (w - 6), roofY + 1.0, (rnd2() - 0.5) * (d - 6));
    shrub.push(geo);
  }
  g.add(new THREE.Mesh(merge(shrub), new THREE.MeshStandardMaterial({ color: 0x5c7a44, roughness: 0.92 })));

  // 裙房
  const PW = w + 7, PD = d + 7, PH = 9.6;
  const podium = new THREE.Group();
  const base = new THREE.Mesh(new THREE.BoxGeometry(PW, PH, PD),
    new THREE.MeshStandardMaterial({ map: ctx.textures.plaster.map, normalMap: ctx.textures.plaster.normalMap,
      normalScale: new THREE.Vector2(0.35, 0.35), color: 0xf2ebdf, roughness: 0.8 }));
  base.position.y = PH / 2; podium.add(base);
  const shop = new THREE.Mesh(new THREE.BoxGeometry(PW - 1.6, 5.4, PD - 1.6),
    new THREE.MeshPhysicalMaterial({ color: 0x2b3a41, metalness: 0.8, roughness: 0.12, envMapIntensity: 1.2 }));
  shop.position.y = 3.0; podium.add(shop);
  const pil = [];
  for (let x = -PW / 2 + 1.8; x <= PW / 2 - 1.8; x += 5.6){
    pil.push(new THREE.BoxGeometry(0.5, 3.2, PD + 0.3).translate(x, 7.2, 0));
  }
  for (let z = -PD / 2 + 1.8; z <= PD / 2 - 1.8; z += 5.6){
    pil.push(new THREE.BoxGeometry(PW + 0.3, 3.2, 0.5).translate(0, 7.2, z));
  }
  podium.add(new THREE.Mesh(merge(pil), new THREE.MeshStandardMaterial({ color: 0xe8e0d0, roughness: 0.72 })));
  const canop = new THREE.Mesh(new THREE.BoxGeometry(PW + 1.6, 0.3, PD + 1.6),
    new THREE.MeshStandardMaterial({ color: 0xdcd6c8, roughness: 0.7 }));
  canop.position.y = 5.7; podium.add(canop);
  g.add(podium);

  g.userData.pal = pal;
  return g;
}

function rebuildTowers(ctx){
  const { B } = ctx;
  for (const t of B.PARAMS.towers){
    const rec = B.REG.get(t.id);
    if (!rec) continue;
    const grp = rec.obj;
    const old = grp.children.splice(0, grp.children.length);
    old.forEach(c => c.traverse(o => { if (o.isMesh && o.geometry) o.geometry.dispose(); }));
    const inner = buildTowerHD(ctx, t);
    while (inner.children.length) grp.add(inner.children[0]);
    grp.traverse(o => { if (o.isMesh){ o.castShadow = true; o.receiveShadow = true; } });
    grp.userData.hdTower = inner.userData;
  }
}

/* ======================= 5. 世界层：树 / 周边 / 远山 / 地面 ======================= */
function patchWorld(ctx){
  const THREE = ctx.T, B = ctx.B;
  const GREENS = [0x4d7a3c, 0x416b34, 0x5a8646, 0x36592c, 0x648e4c, 0x2f4f27, 0x527f42];

  /* --- 树冠几何：5 团叶球 + 收顶，打破圆球轮廓 --- */
  const leafGeo = mergeGeometries([
    new THREE.IcosahedronGeometry(1, 1).scale(1.02, 0.80, 1.02),
    new THREE.IcosahedronGeometry(0.66, 0).translate(0.55, 0.30, 0.22),
    new THREE.IcosahedronGeometry(0.60, 0).translate(-0.52, 0.24, -0.26),
    new THREE.IcosahedronGeometry(0.52, 0).translate(0.08, 0.52, -0.12),
    new THREE.IcosahedronGeometry(0.46, 0).translate(-0.18, -0.34, 0.48)
  ]);

  const treeGrp = B.root.getObjectByName('treeCanopy');
  if (treeGrp){
    const olds = treeGrp.children.filter(c => c.isInstancedMesh);
    const mats = [];
    for (const o of olds){
      const n = o.count;
      for (let i = 0; i < n; i++){
        const m = new THREE.Matrix4();
        o.getMatrixAt(i, m);
        mats.push({ m, shadow: o.castShadow });
      }
      treeGrp.remove(o);
      o.geometry.dispose();
    }
    const leafMat = new THREE.MeshLambertMaterial({});
    const trunkMat = new THREE.MeshLambertMaterial({ color: 0x6b5540 });
    const make = (list, mat, shadow) => {
      if (!list.length) return null;
      const im = new THREE.InstancedMesh(leafGeo, mat, list.length);
      const tm = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.5, 0.7, 1, 5), trunkMat, list.length);
      const col = new THREE.Color(), p = new THREE.Vector3(), q = new THREE.Quaternion(), sc = new THREE.Vector3();
      const r = rng(4242);
      list.forEach((it, i) => {
        im.setMatrixAt(i, it.m);
        im.setColorAt(i, col.setHex(GREENS[(r() * GREENS.length) | 0]));
        it.m.decompose(p, q, sc);
        const crownY = p.y, gy = -1.35;
        const th = Math.max(2.2, p.y - gy - sc.y * 0.55);
        const tr = Math.max(0.10, sc.x * 0.055);
        const m2 = new THREE.Matrix4().compose(
          new THREE.Vector3(p.x, gy + th / 2, p.z), new THREE.Quaternion(),
          new THREE.Vector3(tr, th, tr));
        tm.setMatrixAt(i, m2);
      });
      im.instanceMatrix.needsUpdate = true; if (im.instanceColor) im.instanceColor.needsUpdate = true;
      tm.instanceMatrix.needsUpdate = true;
      im.castShadow = shadow; im.receiveShadow = true; tm.castShadow = shadow;
      im.frustumCulled = false; tm.frustumCulled = false;
      treeGrp.add(im, tm);
      return im;
    };
    make(mats.filter(x => x.shadow), leafMat, true);
    make(mats.filter(x => !x.shadow), leafMat, false);
  }

  /* --- 中轴/广场的 32 棵精确树：换冠形与配色 --- */
  if (B.weather && B.weather.trees && B.weather.trees.crown){
    const cr = B.weather.trees.crown;
    cr.geometry.dispose();
    cr.geometry = leafGeo;
    const col = new THREE.Color(), r = rng(777);
    for (let i = 0; i < cr.count; i++) cr.setColorAt(i, col.setHex(GREENS[(r() * GREENS.length) | 0]));
    if (cr.instanceColor) cr.instanceColor.needsUpdate = true;
    // 树干加粗，接近实景里 3~8 m 高的行道树
    if (B.weather.trees.trunk){
      const tr = B.weather.trees.trunk;
      tr.geometry.dispose();
      tr.geometry = new THREE.CylinderGeometry(0.5, 0.78, 1, 6);
    }
  }

  /* --- 周边城市肌理：v1.67 保留原生城市，v2.0 底座使用 HD2 低层园区 --- */
  const fab = B.root.getObjectByName('cityFabric');
  if (fab && !B.preserveBaseWorld){
    const olds = fab.children.filter(c => c.isInstancedMesh);
    olds.forEach(o => { fab.remove(o); o.geometry.dispose && o.geometry.dispose(); });
    fab.children.forEach(c => {
      if (c.isMesh && c.material && c.material.color) c.material.color.set(0x5a5f66);
    });
    // 低层校园建筑群（白墙 + 红/灰瓦），只在 380~900 m 环带里，远离主场地
    const blocks = [], roofs = [];
    const r = rng(9091);
    for (let i = 0; i < 150; i++){
      const a = r() * Math.PI * 2, rad = 380 + r() * 520;
      const x = Math.cos(a) * rad, z = Math.sin(a) * rad;
      if (Math.abs(x) < 300 && Math.abs(z) < 300) continue;
      const w = 26 + r() * 46, d = 20 + r() * 34, h = 9 + r() * 13;
      blocks.push({ x, z, w, d, h, ry: r() * 6.28 });
    }
    const wallMat = new THREE.MeshLambertMaterial({ color: 0xf2ede2 });
    const roofMatA = new THREE.MeshLambertMaterial({ color: 0xa9503a });
    const roofMatB = new THREE.MeshLambertMaterial({ color: 0x6b7784 });
    const bodyIM = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), wallMat, blocks.length);
    const roofIMa = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), roofMatA, blocks.length);
    const roofIMb = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), roofMatB, blocks.length);
    let ia = 0, ib = 0;
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), sc = new THREE.Vector3(), p = new THREE.Vector3();
    blocks.forEach((b, i) => {
      p.set(b.x, -1.35 + b.h / 2, b.z); e.set(0, b.ry, 0); q.setFromEuler(e); sc.set(b.w, b.h, b.d);
      m.compose(p, q, sc); bodyIM.setMatrixAt(i, m);
      p.y = -1.35 + b.h + 0.9; sc.set(b.w * 1.06, 2.0, b.d * 1.06);
      m.compose(p, q, sc);
      if (r() < 0.55) roofIMa.setMatrixAt(ia++, m); else roofIMb.setMatrixAt(ib++, m);
    });
    roofIMa.count = ia; roofIMb.count = ib;
    [bodyIM, roofIMa, roofIMb].forEach(o => {
      o.instanceMatrix.needsUpdate = true; o.castShadow = false; o.receiveShadow = true; o.frustumCulled = false; fab.add(o);
    });
  }

  /* --- 远山：v1.67 保留原生纸雕山峦，其他底座补一圈绿色山脊 --- */
  if (!B.preserveBaseWorld) {
    const SEG = 160, R0 = 1750, R1 = 2450;
    const pos = [], idx = [];
    const r = rng(5150);
    const H = [];
    for (let i = 0; i < SEG; i++) H.push(48 + 120 * Math.pow(r(), 1.6) + 40 * Math.sin(i * 0.23));
    for (let i = 0; i <= SEG; i++){
      const a = (i / SEG) * Math.PI * 2, h = H[i % SEG];
      const x0 = Math.cos(a) * R0, z0 = Math.sin(a) * R0;
      const x1 = Math.cos(a) * R1, z1 = Math.sin(a) * R1;
      pos.push(x0, -6, z0, x1, h, z1);
    }
    for (let i = 0; i < SEG; i++){
      const a = i * 2, b = a + 1, c = a + 2, d = a + 3;
      idx.push(a, c, b, b, c, d);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setIndex(idx);
    g.computeVertexNormals();
    const mat = new THREE.MeshLambertMaterial({ color: 0x6f8a63, side: THREE.DoubleSide });
    const hills = new THREE.Mesh(g, mat);
    hills.name = 'hd_hills';
    B.root.add(hills);
  }

  /* --- 地面：把 159 m 一格的草地贴图收细，压低重复感的斑块 --- */
  const gnd = B.ground;
  if (gnd && gnd.material && gnd.material.map){
    gnd.material.map.repeat.set(340, 340);
    gnd.material.map.anisotropy = 16;
    gnd.material.map.needsUpdate = true;
    gnd.material.color.set(0x9fb27a);
  }
  // 地面叠加层（groundTone）降低对比，避免“迷彩斑”
  const gt = B.root.children.find(o => o.material && o.material.map && o.geometry && o.geometry.parameters && o.geometry.parameters.width === 2600);
  if (gt) gt.material.opacity = 0.55;
}

/* ======================= 6. 后期参数 ======================= */
function patchPost(ctx){
  const post = window.__post;
  if (!post || !post.uniforms) return;
  const u = post.uniforms;
  if (u.vig) u.vig.value = 0.16;
  if (u.grain) u.grain.value = 0.006;
  if (u.satur) u.satur.value = 1.04;
  if (u.contrast) u.contrast.value = 1.03;
  if (u.dof) u.dof.value = 0.0016;
  if (u.focus) u.focus.value = 0.5;
  if (u.band) u.band.value = 0.34;
  if (u.aoAmt) u.aoAmt.value = 0.9;
  console.log('[HD2] post tuned');
}

/* ======================= 7. 街道家具 / 水 ======================= */
function patchStreet(ctx){
  const THREE = ctx.T, B = ctx.B, P = B.PARAMS;
  const G = new THREE.Group(); G.name = 'hd_street'; B.root.add(G);
  const A = P.axis, PL = P.plaza, R = P.river.ew;

  const metal = new THREE.MeshStandardMaterial({ color: 0x2c3136, roughness: 0.52, metalness: 0.55 });
  const wood  = new THREE.MeshStandardMaterial({ color: 0x8a6a45, roughness: 0.78 });
  const canvasMat = new THREE.MeshStandardMaterial({ color: 0xeee7d8, roughness: 0.86 });
  const green = new THREE.MeshStandardMaterial({ color: 0x4d6f3c, roughness: 0.92 });
  const stone = new THREE.MeshStandardMaterial({ color: 0xd6cfc0, roughness: 0.85 });
  const lampGlass = new THREE.MeshStandardMaterial({ color: 0xfff0cf, emissive: 0xffd9a0, emissiveIntensity: 0.05, roughness: 0.4 });
  ctx.lampGlass = lampGlass;

  /* —— 路灯 —— */
  {
    const pole = new THREE.CylinderGeometry(0.075, 0.115, 4.3, 8).translate(0, 2.15, 0);
    const arm = new THREE.BoxGeometry(0.10, 0.10, 0.95).translate(0, 4.22, 0.42);
    const headG = new THREE.BoxGeometry(0.34, 0.20, 0.52).translate(0, 4.14, 0.86);
    const baseG = new THREE.CylinderGeometry(0.19, 0.24, 0.24, 10).translate(0, 0.12, 0);
    const geo = mergeGeometries([pole, arm, baseG]);
    const g2 = mergeGeometries([headG]);
    const pos = [];
    for (let z = A.z0 + 5; z <= A.z1 - 3; z += 14){
      pos.push([A.x - A.w / 2 - 2.6, z, 0], [A.x + A.w / 2 + 2.6, z, Math.PI]);
    }
    const rows = 2;
    for (let x = PL.x - PL.w / 2 + 4; x <= PL.x + PL.w / 2 - 4; x += 16){
      pos.push([x, PL.z - PL.d / 2 - 2.4, 0], [x, PL.z + PL.d / 2 + 2.4, Math.PI]);
    }
    const im = new THREE.InstancedMesh(geo, metal, pos.length);
    const im2 = new THREE.InstancedMesh(g2, lampGlass, pos.length);
    const m = new THREE.Matrix4();
    pos.forEach((p, i) => {
      m.makeRotationY(p[2]); m.setPosition(p[0], 0.06, p[1]);
      im.setMatrixAt(i, m); im2.setMatrixAt(i, m);
    });
    [im, im2].forEach(o => { o.instanceMatrix.needsUpdate = true; o.castShadow = true; o.receiveShadow = true; o.frustumCulled = false; G.add(o); });
  }

  /* —— 长椅 —— */
  {
    const seat = mergeGeometries([
      new THREE.BoxGeometry(1.85, 0.09, 0.52).translate(0, 0.45, 0),
      new THREE.BoxGeometry(1.85, 0.44, 0.07).translate(0, 0.70, -0.24),
      new THREE.BoxGeometry(0.08, 0.45, 0.48).translate(-0.78, 0.22, 0),
      new THREE.BoxGeometry(0.08, 0.45, 0.48).translate( 0.78, 0.22, 0)
    ]);
    const pos = [];
    for (let z = A.z0 + 10; z <= A.z1 - 6; z += 19){
      pos.push([A.x - A.w / 2 - 4.4, z, Math.PI / 2], [A.x + A.w / 2 + 4.4, z, -Math.PI / 2]);
    }
    for (let x = PL.x - PL.w / 2 + 8; x <= PL.x + PL.w / 2 - 8; x += 13){
      pos.push([x, PL.z + PL.d / 2 + 4.2, Math.PI]);
    }
    const im = new THREE.InstancedMesh(seat, wood, pos.length);
    const m = new THREE.Matrix4();
    pos.forEach((p, i) => { m.makeRotationY(p[2]); m.setPosition(p[0], 0.06, p[1]); im.setMatrixAt(i, m); });
    im.instanceMatrix.needsUpdate = true; im.castShadow = true; im.receiveShadow = true; im.frustumCulled = false;
    G.add(im);
  }

  /* —— 花箱 + 灌木 —— */
  {
    const pot = mergeGeometries([
      new THREE.BoxGeometry(1.5, 0.62, 0.9).translate(0, 0.31, 0),
      new THREE.BoxGeometry(1.56, 0.08, 0.96).translate(0, 0.62, 0)
    ]);
    const bush = mergeGeometries([
      new THREE.IcosahedronGeometry(0.42, 1).translate(-0.36, 0.86, 0).scale(1, .8, 1),
      new THREE.IcosahedronGeometry(0.46, 1).translate(0.30, 0.92, 0.04).scale(1, .85, 1),
      new THREE.IcosahedronGeometry(0.38, 1).translate(0.02, 1.02, -0.14)
    ]);
    const pos = [];
    for (let z = A.z0 + 6; z <= A.z1 - 3; z += 9){
      if (Math.abs(z - (A.z0 + A.z1) / 2) < 6) continue;
      pos.push([A.x - A.w / 2 - 3.2, z, 0], [A.x + A.w / 2 + 3.2, z, 0]);
    }
    const im = new THREE.InstancedMesh(pot, stone, pos.length);
    const im2 = new THREE.InstancedMesh(bush, green, pos.length);
    const m = new THREE.Matrix4();
    pos.forEach((p, i) => { m.makeRotationY(p[2]); m.setPosition(p[0], 0.06, p[1]); im.setMatrixAt(i, m); im2.setMatrixAt(i, m); });
    [im, im2].forEach(o => { o.instanceMatrix.needsUpdate = true; o.castShadow = true; o.receiveShadow = true; o.frustumCulled = false; G.add(o); });
  }

  /* —— 咖啡伞 + 桌 —— */
  {
    const pole = new THREE.CylinderGeometry(0.035, 0.035, 2.5, 6).translate(0, 1.25, 0);
    const canopy = new THREE.ConeGeometry(1.55, 0.5, 10).translate(0, 2.55, 0);
    const table = mergeGeometries([
      new THREE.CylinderGeometry(0.42, 0.42, 0.05, 12).translate(0, 0.74, 0),
      new THREE.CylinderGeometry(0.05, 0.07, 0.72, 8).translate(0, 0.37, 0)
    ]);
    const pos = [];
    for (let x = PL.x - PL.w / 2 + 7; x <= PL.x + PL.w / 2 - 6; x += 8.5){
      for (const z of [PL.z - PL.d / 2 + 5.5, PL.z + PL.d / 2 - 5.5]) pos.push([x, z, 0]);
    }
    const p1 = new THREE.InstancedMesh(mergeGeometries([pole]), canvasMat, pos.length);
    const p2 = new THREE.InstancedMesh(canopy, canvasMat, pos.length);
    const p3 = new THREE.InstancedMesh(table, wood, pos.length);
    const m = new THREE.Matrix4();
    pos.forEach((p, i) => { m.makeRotationY(p[2]); m.setPosition(p[0], 0.06, p[1]); p1.setMatrixAt(i, m); p2.setMatrixAt(i, m); p3.setMatrixAt(i, m); });
    [p1, p2, p3].forEach(o => { o.instanceMatrix.needsUpdate = true; o.castShadow = true; o.receiveShadow = true; o.frustumCulled = false; G.add(o); });
  }

  /* —— 河岸栏杆（驳岸压顶内侧） —— */
  {
    const post = new THREE.CylinderGeometry(0.045, 0.05, 1.05, 6).translate(0, 0.52, 0);
    const rail = new THREE.BoxGeometry(3.0, 0.06, 0.06).translate(1.5, 1.02, 0);
    const rail2 = new THREE.BoxGeometry(3.0, 0.05, 0.05).translate(1.5, 0.62, 0);
    const geo = mergeGeometries([post, rail, rail2]);
    const zr = R.z0 - 0.9, xs = [];
    for (let x = Math.max(-60, R.x0); x < Math.min(70, R.x1) - 3; x += 3) xs.push(x);
    const im = new THREE.InstancedMesh(geo, metal, xs.length);
    const m = new THREE.Matrix4();
    xs.forEach((x, i) => { m.makeRotationY(Math.PI / 2); m.setPosition(x, -0.9, zr); im.setMatrixAt(i, m); });
    im.instanceMatrix.needsUpdate = true; im.castShadow = true; im.receiveShadow = true; im.frustumCulled = false;
    G.add(im);
  }

  /* —— 自行车（入口附近，简化剪影） —— */
  {
    const wheel = new THREE.TorusGeometry(0.34, 0.035, 6, 14);
    const w1 = wheel.clone().translate(-0.45, 0.36, 0);
    const w2 = wheel.clone().translate(0.45, 0.36, 0);
    const frame = mergeGeometries([
      new THREE.BoxGeometry(0.90, 0.05, 0.05).rotateZ(0.16).translate(0, 0.50, 0),
      new THREE.BoxGeometry(0.05, 0.42, 0.05).translate(-0.32, 0.58, 0),
      new THREE.BoxGeometry(0.05, 0.30, 0.05).translate(0.40, 0.60, 0),
      new THREE.BoxGeometry(0.30, 0.04, 0.06).translate(0.34, 0.80, 0),
      new THREE.BoxGeometry(0.06, 0.04, 0.30).translate(0, 0.78, 0)
    ]);
    const geo = mergeGeometries([w1, w2, frame]);
    const pos = [];
    for (let i = 0; i < 10; i++){
      pos.push([A.x - A.w / 2 - 6.5 + (i % 5) * 1.1, A.z0 + 3 + Math.floor(i / 5) * 1.0, 0.3]);
    }
    const im = new THREE.InstancedMesh(geo, metal, pos.length);
    const m = new THREE.Matrix4();
    pos.forEach((p, i) => { m.makeRotationY(p[2]); m.setPosition(p[0], 0.06, p[1]); im.setMatrixAt(i, m); });
    im.instanceMatrix.needsUpdate = true; im.castShadow = true; im.frustumCulled = false;
    G.add(im);
  }
}

/* 水面：颜色、粗糙度、法线强度对齐实景里的深青绿水 */
function patchWater(ctx){
  const B = ctx.B;
  const WM = B.WATER_MATS;
  if (!WM) return;
  const each = (m) => {
    if (!m) return;
    if (m.color) m.color.set(0x2f5d5c);
    if ('roughness' in m) m.roughness = Math.min(0.14, m.roughness || 0.14);
    if ('metalness' in m) m.metalness = Math.max(0.35, m.metalness || 0.35);
    if ('envMapIntensity' in m) m.envMapIntensity = 1.2;
    if (m.normalScale) m.normalScale.set(0.22, 0.22);
    m.needsUpdate = true;
  };
  if (Array.isArray(WM)) WM.forEach(each); else Object.values(WM).forEach(each);
}
