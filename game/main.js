/* ============================================================
   横琴 · 故事模式 —— 主逻辑
   状态机 / UI / 输入 / 小地图 / 成就存档 / 与沙盘天气联动
   ============================================================ */
import { STORIES, STORY_MAP, PLACE, AMBIENT, ACHIEVEMENTS, WALK } from './data.js';
import * as A from './actor.js';
import { createAudio } from './audio.js';

const B = window.__BRIDGE, THREE = B.THREE;
A.initActor(THREE, B.buildingObjs);
const { scene, camera, controls, renderer, PARAMS, weather, REG, life, flyTo } = B;

const SAVE_KEY = 'hengqin-story-save-v2';
const load = () => { try { return JSON.parse(localStorage.getItem(SAVE_KEY)) ||
  { endings:{}, ach:{}, dist:0, ambient:0, visits:{} }; } catch(e){ return { endings:{}, ach:{}, dist:0, ambient:0, visits:{} }; } };
let save = load();
const persist = () => { try { localStorage.setItem(SAVE_KEY, JSON.stringify(save)); } catch(e){} };

/* ---------------- DOM ---------------- */
const root = document.createElement('div');
root.className = 'gm-root';
root.innerHTML = `
<div id="gm-vignette"></div><div id="gm-grade"></div>

<div id="gm-intro" class="hide">
  <div class="gm-intro-kicker">HENGQIN · INTERACTIVE STORY WORLD</div>
  <h1 class="gm-intro-title">横琴 · 故事</h1>
  <div class="gm-intro-sub">同一个校区，五种不同的日子</div>
  <div class="gm-intro-desc">选一段身份走进去。走路、遇见人、做选择，结局由你决定。</div>
  <div class="gm-cards" id="gm-cards"></div>
  <div class="gm-intro-foot">
    <button class="gm-btn primary" id="gm-random">随缘 · 随机开始一段</button>
    <button class="gm-btn ghost" id="gm-to-sandbox">返回沙盘全景</button>
  </div>
  <div class="gm-intro-tip">WASD 移动 · 鼠标拖拽转视角 · Shift 奔跑 · 空格跳跃 · E 交互 · V 切换视角</div>
</div>

<div id="gm-hud">
  <div class="gm-hud-l">
    <div class="gm-chip"><span class="gm-hud-title" id="gm-sname">—<small id="gm-schap">—</small></span></div>
    <div class="gm-chip" id="gm-wx">—</div>
  </div>
  <div class="gm-hud-r">
    <div class="gm-chip" id="gm-prog">记忆碎片 <b>0</b></div>
    <button class="gm-icon-btn" id="gm-btn-log" title="故事日志">日</button>
    <button class="gm-icon-btn" id="gm-btn-help" title="操作说明">?</button>
    <button class="gm-icon-btn" id="gm-btn-menu" title="返回故事选择">≡</button>
  </div>
</div>

<div id="gm-quest">
  <div class="gm-quest-k">CURRENT OBJECTIVE</div>
  <div class="gm-quest-t" id="gm-qt">—</div>
  <div class="gm-quest-d" id="gm-qd">—</div>
  <div class="gm-quest-prog"><i id="gm-qbar"></i></div>
  <div class="gm-quest-dist" id="gm-qdist">—</div>
</div>

<div id="gm-map">
  <canvas id="gm-mapc" width="388" height="300"></canvas>
  <div class="cap"><span>CAMPUS MAP</span><span id="gm-mapc-cap">北 ↑</span></div>
</div>

<div id="gm-reticle"></div>
<div id="gm-arrow"><div class="tri"></div><div class="dist"></div></div>
<div id="gm-interact"><kbd>E</kbd><span id="gm-itxt">交谈</span></div>

<div id="gm-touch">
  <div id="gm-stick"><div id="gm-stick-knob"></div></div>
  <div class="gm-touch-r">
    <button class="gm-touch-btn" id="gm-t-jump">跳</button>
    <button class="gm-touch-btn" id="gm-t-act">互动</button>
  </div>
</div>

<div id="gm-dialog">
  <div class="gm-dlg-head">
    <div class="gm-avatar" id="gm-av">旁</div>
    <div><span class="gm-dlg-name" id="gm-who">旁白</span><span class="gm-dlg-role" id="gm-role"></span></div>
  </div>
  <div class="gm-dlg-text" id="gm-text"></div>
  <div class="gm-choices" id="gm-choices"></div>
  <div class="gm-dlg-foot">
    <span class="gm-dlg-hint" id="gm-dhint">点击 / 空格 继续</span>
    <button class="gm-btn ghost" id="gm-skip" style="padding:4px 11px;font-size:11px">跳过 ▸</button>
  </div>
</div>

<div id="gm-chapter"><div class="gm-ch-k" id="gm-chk"></div><div class="gm-ch-t" id="gm-cht"></div><div class="gm-ch-s" id="gm-chs"></div></div>
<div id="gm-toast"></div>

<div id="gm-dock">
  <button class="gm-dock-btn" id="gm-d-fp">视角 V</button>
  <button class="gm-dock-btn on" id="gm-d-audio">声音 开</button>
  <button class="gm-dock-btn" id="gm-d-map">地图 M</button>
  <div class="gm-dock-sep"></div>
  <button class="gm-dock-btn" id="gm-d-menu">故事选择</button>
  <button class="gm-dock-btn" id="gm-d-sandbox">沙盘模式</button>
</div>

<div class="gm-modal" id="gm-m-end"><div class="gm-modal-box" id="gm-end-box"></div></div>
<div class="gm-modal" id="gm-m-log"><div class="gm-modal-box" id="gm-log-box"></div></div>
<div class="gm-modal" id="gm-m-help"><div class="gm-modal-box" id="gm-help-box"></div></div>
`;
document.body.appendChild(root);
const $ = id => document.getElementById(id);

/* ---------------- 世界物件 ---------------- */
const boxes = A.buildColliders(PARAMS, REG);
const hero = A.createHero(scene, boxes, PLACE.southGate);
const rig = A.createRig(camera, controls, renderer.domElement, hero);
const beacon = A.createBeacon(scene);
const dust = A.createFootDust(scene);
const audio = createAudio();
hero.onStep = () => { audio.sfx.step(); dust.burst(hero.pos.x, hero.pos.z); };

// 跟随主角的柔和补光：白天几乎不参与，夜间把近景提亮一档
const heroLight = new THREE.PointLight(0xbcd8f0, 0, 34, 2);
scene.add(heroLight);
// 夜间萤火灯：悬浮在主角右肩上方的一盏暖色小灯，过肩机位始终可见、不被身体遮挡，
// 也呼应“萤火”主题；白天与第一人称隐藏
const lantern = new THREE.Group();
const lanternCore = new THREE.Mesh(
  new THREE.IcosahedronGeometry(.11, 0),
  new THREE.MeshBasicMaterial({ color:0xffe6ad }));
const lanternHalo = new THREE.Mesh(
  new THREE.SphereGeometry(.3, 12, 10),
  new THREE.MeshBasicMaterial({ color:0xffd27a, transparent:true, opacity:.28,
    blending:THREE.AdditiveBlending, depthWrite:false }));
lantern.add(lanternHalo, lanternCore);
lantern.position.set(.28, 1.98, -.18); // 右肩上方、略偏相机侧
lantern.visible = false;
hero.obj.add(lantern);
const npcGroup = [];
function clearNPC(){ for (const n of npcGroup) scene.remove(n.obj); npcGroup.length = 0; }

/* ---------------- 状态 ---------------- */
const ST = {
  mode: 'intro',          // intro | chapter | walk | dialog | choice | ending
  story: null, nodeId: null, node: null,
  visited: [], flags: {}, endingId: null,
  lineIdx: 0, typing: false, typed: '', fullText: '', typeT: 0,
  dialogQueue: [], onDialogDone: null,
  chapterT: 0, ambientT: 0, toastT: 0, mapOn: true,
  introWait: 0, dialogWait: 0, time: 0, targeted: false
};
const input = new Set();
const consume = new Set();
const Keys = { has:k=>input.has(k), consume:k=>{ if(consume.has(k)){consume.delete(k);return true;} return false; } };

/* ---------------- 工具 ---------------- */
function toast(msg, dur = 2.8){
  const el = $('gm-toast'); el.textContent = msg; el.classList.add('show'); ST.toastT = dur;
}
function moodGrade(story){
  const g = $('gm-grade');
  const map = { dawn:'linear-gradient(180deg,rgba(255,214,150,.55),rgba(120,170,190,.25))',
                dusk:'linear-gradient(180deg,rgba(240,150,110,.5),rgba(90,110,170,.3))',
                storm:'linear-gradient(180deg,rgba(70,100,150,.6),rgba(40,70,90,.4))',
                night:'linear-gradient(180deg,rgba(30,60,130,.7),rgba(10,25,60,.5))',
                morning:'linear-gradient(180deg,rgba(190,230,210,.45),rgba(180,210,190,.25))' };
  g.style.background = map[story.art] || map.dawn;
}
function hourText(h){ const hh=Math.floor(h), mm=Math.floor((h-hh)*60);
  return String(hh).padStart(2,'0')+':'+String(mm).padStart(2,'0'); }
function dist2D(a,b){ return Math.hypot(a[0]-b[0], a[1]-b[1]); }
// 找目标节点附近一个合法的可行走出生点（不落水、不卡进建筑）
function findSpawn(pos){
  // 相机在主角 +Z 侧（南）看向 -Z（北），主角按 W 往北走向目标，
  // 因此出生点优先落在目标南侧 20~30 m 的开阔处；避开河南岸马路(z>88)。
  const offs = [];
  for (const d of [24,28,20,32,36])
    for (const [ux,uz] of [[0,1],[-.7,.7],[.7,.7],[-1,0],[1,0],[0,-1],[-.7,-.7],[.7,-.7]])
      offs.push([ux*d, uz*d]);
  const scored = [];
  for (const [dx,dz] of offs){
    const x=pos[0]+dx, z=pos[1]+dz;
    if (z > 88) continue;                       // 不落在河南岸/天羽道上
    if (!A.isWalkable(x,z,boxes,.6)) continue;
    let near = 1e5;
    for (const b of boxes){
      const cx=Math.max(b.x0,Math.min(x,b.x1)), cz=Math.max(b.z0,Math.min(z,b.z1));
      near = Math.min(near, Math.hypot(x-cx,z-cz));
    }
    const d = Math.hypot(dx,dz);
    // 开阔度为主，距离贴近 26 m 与「位于目标南侧」为辅
    const score = Math.min(near,22)*1.0 - Math.abs(d-26)*.32 + (dz>0?3:0);
    scored.push({x,z,score});
  }
  scored.sort((a,b)=>b.score-a.score);
  return scored.length ? [scored[0].x, scored[0].z] : [PLACE.southGate[0], PLACE.southGate[1]];
}

/* ---------------- 开场卡片（含程序化插画） ---------------- */
function drawCardArt(cv, story){
  const c = cv.getContext('2d'), w=cv.width=240, h=cv.height=96;
  const pal = {
    dawn:['#f6d9a8','#9fc6d8','#3d6b7a'], dusk:['#e9a878','#7a7fb0','#3a3f66'],
    storm:['#6b86a8','#3f5f7a','#1e3550'], night:['#1a2f5e','#2b4a7a','#0d1a33'],
    morning:['#cfe6d8','#a8ccd0','#4a7a70']
  }[story.art];
  const g=c.createLinearGradient(0,0,0,h); g.addColorStop(0,pal[0]); g.addColorStop(1,pal[1]);
  c.fillStyle=g; c.fillRect(0,0,w,h);
  // 太阳/月
  c.fillStyle='rgba(255,248,222,.75)';
  c.beginPath(); c.arc(story.art==='night'?190:52, story.art==='night'?24:30, story.art==='night'?11:15,0,7); c.fill();
  // 远山
  c.fillStyle=pal[2]+'88'; c.beginPath(); c.moveTo(0,h); c.lineTo(0,64);
  for(let x=0;x<=w;x+=20) c.lineTo(x, 58+Math.sin(x*.045)*9+Math.cos(x*.02)*5);
  c.lineTo(w,h); c.fill();
  // 建筑剪影
  c.fillStyle=pal[2];
  const bs = story.art==='storm'?[[20,44,26,52],[60,34,30,62],[110,50,22,46],[160,38,34,58]]:
             [[24,40,24,56],[62,28,28,68],[116,46,20,50],[158,34,32,62],[200,48,22,48]];
  for(const [x,y,bw,bh] of bs){ c.fillRect(x,y,bw,bh);
    c.fillStyle='rgba(255,235,190,.35)';
    for(let yy=y+6;yy<y+bh-4;yy+=9) for(let xx=x+4;xx<x+bw-4;xx+=8)
      if ((xx+yy)%3) c.fillRect(xx,yy,2,3);
    c.fillStyle=pal[2];
  }
  // 河
  c.fillStyle='rgba(220,240,245,.35)'; c.fillRect(0,h-13,w,13);
  c.strokeStyle='rgba(255,255,255,.4)'; c.lineWidth=1;
  for(let x=4;x<w;x+=18){ c.beginPath(); c.moveTo(x,h-9); c.lineTo(x+11,h-9); c.stroke(); }
}
function renderCards(){
  const box = $('gm-cards'); box.innerHTML='';
  for (const s of STORIES){
    const ends = Object.keys(s.endings).filter(k => save.endings[s.id+':'+k]).length;
    const card = document.createElement('button');
    card.className='gm-card'; card.dataset.id=s.id;
    card.innerHTML = `<div class="art"><span class="num">${s.no}</span>${ends?`<span class="done">${ends}/${Object.keys(s.endings).length} 结局</span>`:''}<canvas></canvas></div>
      <div class="body"><h3>${s.title}</h3><div class="tag">${s.tag}</div>
      <div class="meta"><span>${s.brief.slice(0,13)}…</span><span>${Object.keys(s.nodes).length} 段 / ${Object.keys(s.endings).length} 结局</span></div></div>`;
    drawCardArt(card.querySelector('canvas'), s);
    card.addEventListener('click', () => startStory(s.id));
    box.appendChild(card);
  }
  $('gm-prog').innerHTML = '记忆碎片 <b>'+Object.keys(save.endings).length+'</b>';
}

/* ---------------- 故事流程 ---------------- */
function openIntro(){
  ST.mode='intro';
  window.__GAME_MODE = false;
  document.body.classList.remove('story-mode','gm-fp','gm-dlg-open');
  document.body.classList.add('gm-intro-open');
  controls.enabled = true;
  controls.update();
  flyTo('bird', true);
  clearNPC(); beacon.hide(); hero.obj.visible = false;
  if (B.labelGroup) B.labelGroup.visible = true;
  $('gm-dialog').classList.remove('show');
  $('gm-chapter').classList.remove('show');
  $('gm-intro').classList.remove('hide');
  renderCards();
  // 恢复沙盘默认白天
  weather.cycle=false; weather.hour=10.15; weather.rain=false; weather.wind=true;
  audio.setRain(false); audio.setNight(false);
}
function closeIntro(){ $('gm-intro').classList.add('hide'); document.body.classList.remove('gm-intro-open'); }

function applyMood(s){
  weather.cycle = !!s.cycle;
  weather.hour = s.hour; weather.rain = !!s.rain;
  weather.wind = !s.rain;
  audio.setRain(!!s.rain); audio.setNight(s.hour>=19.5 || s.hour<6);
  audio.setWind(!s.rain);
  if (life.slider) life.slider.value = s.hour.toFixed(2);
  B.applySky(s.hour, !!s.rain);
  moodGrade(s);
}

function startStory(id){
  const s = STORY_MAP[id]; if (!s) return;
  audio.start(); audio.resume();
  ST.story=s; ST.visited=[]; ST.flags={}; ST.endingId=null; ST.targeted=false;
  ST.mode='intro'; ST.dialogQueue=[]; ST.typing=false; ST.lineIdx=0;
  ST.dialogWait=0; ST.chapterT=0;
  ST.ambientT = 9 + Math.random()*7;
  closeIntro();
  document.body.classList.add('story-mode');
  window.__GAME_MODE = true;
  controls.enabled = false;
  applyMood(s);
  hero.obj.visible = true;
  if (B.labelGroup) B.labelGroup.visible = false;
  clearNPC();
  const startNode = s.nodes[s.start];
  const spawn = findSpawn(startNode.pos);
  hero.setPos(spawn[0], spawn[1]);
  hero.yaw = Math.PI; hero.locked = true;
  rig.fp=false; hero.fp=false; document.body.classList.remove('gm-fp');
  rig.yaw = .30; rig.pitch = .26; rig.dist = 8.6;
  // 开场运镜：从鸟瞰俯冲到主角身后
  const from = camera.position.clone(), tgt = controls.target.clone();
  rig.snap();
  rig.cinematic(from, tgt, 2.4);
  $('gm-sname').innerHTML = s.title + '<small id="gm-schap">序章 · ' + s.tag + '</small>';
  $('gm-wx').innerHTML = hourText(s.hour) + ' · <b>' + (s.rain?'雨':'晴') + '</b>';
  $('gm-qt').textContent = s.title;
  $('gm-qd').textContent = '沿着光柱走过去，故事会在你到达时开始。';
  $('gm-qbar').style.width='0%';
  ST.introWait = 4.5;   // 兜底超时；正常情况下由运镜结束解锁
  showChapter('序章', s.title, s.intro.sub, 2.6);
  Goto(s.start, true);
  toast('「' + s.title + '」· ' + s.mood, 3.4);
  save.visits[id] = (save.visits[id]||0)+1; persist();
}

function Goto(nodeId, first=false){
  const s=ST.story, n=s.nodes[nodeId]; if (!n) return;
  ST.nodeId=nodeId; ST.node=n; ST.targeted=false;
  // NPC
  clearNPC();
  if (n.npc && n.npc.name){
    const np = A.createNPC(scene, n.pos, n.npc);
    npcGroup.push(np);
  }
  beacon.set(n.pos);
  const idx = ST.visited.length, total = Object.keys(s.nodes).length;
  $('gm-qt').textContent = n.title.replace(/^第.+章 · /,'');
  $('gm-qd').textContent = n.sub + ' · 走到光柱处触发剧情';
  $('gm-qbar').style.width = Math.round(idx/Math.max(1,total)*100)+'%';
  const schap = $('gm-schap'); if (schap) schap.textContent = n.title.split(' · ')[0] + ' · ' + s.tag;
  if (!first){ hero.locked = false; }
}

function triggerNode(){
  const n=ST.node; if (!n || ST.targeted) return;
  ST.targeted = true;
  ST.visited.push(ST.nodeId);
  hero.locked = true;
  ST.mode='chapter';
  beacon.hide();
  audio.sfx.arrive();
  showChapter(n.title.split(' · ')[0] || '继续', n.title.split(' · ').slice(1).join(' · ') || n.sub, n.sub, 2.1);
  ST.dialogWait = 1.6;
}

function showChapter(k, t, sub, dur){
  $('gm-chk').textContent=k; $('gm-cht').textContent=t; $('gm-chs').textContent=sub||'';
  $('gm-chapter').classList.add('show'); ST.chapterT=dur;
}

function setSpeaker(who, role, color){
  $('gm-who').textContent = who || '旁白';
  $('gm-role').textContent = role ? ' · '+role : '';
  const av=$('gm-av');
  const n = ST.node && ST.node.npc;
  av.textContent = (n && n.initial) ? n.initial : '旁';
  av.style.background = (n && n.color && n.color!=='#000') ? n.color : '#6f93a5';
  av.style.color = '#0a2028';
}

function nextLine(){
  const n=ST.node;
  if (!ST.dialogQueue.length){ finishLines(); return; }
  const L = ST.dialogQueue.shift();
  setSpeaker(L.who, L.who==='旁白' ? '' : (n && n.npc && n.npc.role)||'');
  ST.fullText=L.text; ST.typed=''; ST.typeT=0; ST.typing=true; ST.lineIdx++;
  $('gm-text').innerHTML='<span id="gm-type"></span><span class="cursor"></span>';
  $('gm-choices').innerHTML='';
  $('gm-dialog').classList.add('show');
  $('gm-dhint').textContent='点击 / 空格 继续 · Esc 跳过对白';
}

function finishLines(){
  ST.typing=false;
  const n=ST.node;
  if (n.choices && n.choices.length){
    ST.mode='choice';
    const box=$('gm-choices'); box.innerHTML='';
    n.choices.forEach((c,i)=>{
      const b=document.createElement('button'); b.className='gm-choice';
      b.innerHTML='<span class="idx">'+(i+1)+'</span>'+c.text;
      b.addEventListener('click', ()=>pick(i));
      box.appendChild(b);
    });
    $('gm-dhint').textContent='按 1 / 2 / 3 选择，或点击选项';
    audio.sfx.choice();
  } else if (n.next){
    $('gm-dialog').classList.remove('show');
    ST.mode='walk'; hero.locked=false;
    Goto(n.next);
  } else if (n.goto){
    resolveGoto(n.goto);
  }
}

function pick(i){
  if (!ST.node || !ST.node.choices) return;
  const c = ST.node.choices[i]; if (!c) return;
  audio.sfx.ui();
  if (c.mark) ST.flags[c.mark]=true;
  $('gm-dialog').classList.remove('show');
  resolveGoto(c.goto);
}
function resolveGoto(g){
  if (g.startsWith('end:')){ showEnding(g.slice(4)); return; }
  ST.mode='walk'; hero.locked=false;
  showChapter('继续', ST.story.nodes[g].title.split(' · ').slice(1).join(' · ')||'', ST.story.nodes[g].sub, 1.8);
  Goto(g);
}

function showEnding(eid){
  ST.mode='ending'; hero.locked=true; ST.endingId=eid;
  const s=ST.story, e=s.endings[eid]; if (!e) return;
  beacon.hide(); clearNPC();
  audio.sfx.end();
  const key = s.id+':'+eid;
  const isNew = !save.endings[key];
  save.endings[key] = { title:e.title, at:Date.now() }; persist();
  checkAch(isNew);
  $('gm-end-box').innerHTML = `
    <div class="kicker">STORY ${s.no} / ENDING</div>
    <h2>${e.title}</h2>
    <div class="quote">${e.quote}</div>
    <p>${e.text}</p>
    <div style="margin-top:18px">
      <span class="gm-frag">◆ ${e.fragment}${isNew?' · 新获得':''}</span>
      <span class="gm-frag">◇ ${Object.keys(s.endings).filter(k=>save.endings[s.id+':'+k]).length}/${Object.keys(s.endings).length} 结局</span>
    </div>
    <p style="color:#8fb0bb;font-size:11.5px;margin-top:16px">同一个故事里，不同的选择会走向不同的结局。已解锁的结局会记入「故事日志」。</p>
    <div class="row">
      <button class="gm-btn primary" id="gm-e-again">再走一次这条线</button>
      <button class="gm-btn" id="gm-e-other">换一个故事</button>
      <button class="gm-btn ghost" id="gm-e-log">看看日志</button>
    </div>`;
  $('gm-m-end').classList.add('show');
  $('gm-e-again').onclick=()=>{ $('gm-m-end').classList.remove('show'); startStory(s.id); };
  $('gm-e-other').onclick=()=>{ $('gm-m-end').classList.remove('show'); openIntro(); };
  $('gm-e-log').onclick=()=>{ $('gm-m-end').classList.remove('show'); openLog(); };
  toast(isNew ? '解锁新结局：'+e.title : '再次抵达：'+e.title, 3.6);
}

/* ---------------- 成就 ---------------- */
function checkAch(isNewEnding){
  const got=[];
  const unlock = id => { if (!save.ach[id]){ save.ach[id]=Date.now(); got.push(id); } };
  if (isNewEnding) unlock('first');
  const storiesDone = STORIES.filter(s=>Object.keys(s.endings).some(k=>save.endings[s.id+':'+k])).length;
  if (storiesDone>=5) unlock('all5');
  if (Object.keys(save.endings).length>=6) unlock('ends6');
  if (save.dist>=800) unlock('wanderer');
  if (save.ambient>=5) unlock('watcher');
  persist();
  if (got.length){
    const a = ACHIEVEMENTS.find(x=>x.id===got[0]);
    setTimeout(()=>{ audio.sfx.achieve(); toast('成就解锁 · '+a.name+' — '+a.desc, 4); }, 900);
  }
}

/* ---------------- 日志 / 帮助 ---------------- */
function openLog(){
  const items = Object.entries(save.endings).map(([k,v])=>{
    const [sid]=k.split(':'); const s=STORY_MAP[sid];
    return { s, v, k };
  }).reverse();
  const achHtml = ACHIEVEMENTS.map(a=>`<span class="gm-frag" style="${save.ach[a.id]?'':'opacity:.32;filter:grayscale(1)'}">${save.ach[a.id]?'◆':'◇'} ${a.name}</span>`).join('');
  $('gm-log-box').innerHTML = `
    <div class="kicker">STORY LOG / 故事日志</div>
    <h2>你在这里留下的痕迹</h2>
    <p style="color:#9fbfca;font-size:11.5px">已解锁 <b style="color:#f3c979">${items.length}</b> 个结局 · 累计行走 <b style="color:#6fe3d2">${Math.round(save.dist)}</b> 米 · 触发 <b style="color:#6fe3d2">${save.ambient}</b> 次环境旁白</p>
    <div style="margin:14px 0 18px">${achHtml}</div>
    <div style="max-height:36vh;overflow:auto">
      ${items.length ? items.map(({s,v,k})=>`
        <div class="gm-log-item"><div><div class="t">${v.title}</div>
        <div class="s">${s?s.title:''} · ${new Date(v.at).toLocaleDateString('zh-CN')}</div></div>
        <span class="badge">${s?s.no:''}</span></div>`).join('')
        : '<div class="gm-empty">还没有完成任何故事。选一张卡片走进去，走到光柱那里，故事就会开始。</div>'}
    </div>
    <div class="row">
      <button class="gm-btn primary" id="gm-l-close">继续</button>
      <button class="gm-btn ghost" id="gm-l-reset">清空记录</button>
    </div>`;
  $('gm-l-close').onclick=()=>$('gm-m-log').classList.remove('show');
  $('gm-l-reset').onclick=()=>{ if(confirm('确定清空所有结局与成就记录？')){
    save={endings:{},ach:{},dist:0,ambient:0,visits:{}}; persist(); openLog(); toast('记录已清空'); } };
  $('gm-m-log').classList.add('show');
}
function openHelp(){
  $('gm-help-box').innerHTML=`
    <div class="kicker">CONTROLS / 操作</div><h2>怎么在这个世界里走动</h2>
    <div class="gm-help-grid">
      <div><kbd>W A S D</kbd> 移动 / 方向键同样可用</div>
      <div><kbd>鼠标拖拽</kbd> 转动视角，滚轮拉近拉远</div>
      <div><kbd>Shift</kbd> 奔跑</div>
      <div><kbd>空格</kbd> 跳跃</div>
      <div><kbd>E</kbd> 与面前的人 / 目标交互</div>
      <div><kbd>V</kbd> 第一人称 / 第三人称切换</div>
      <div><kbd>1 2 3</kbd> 选择对话分支</div>
      <div><kbd>M</kbd> 显示 / 隐藏小地图</div>
      <div><kbd>Esc</kbd> 跳过对白 / 关闭弹窗</div>
      <div><kbd>R</kbd> 回到当前目标附近</div>
    </div>
    <p style="margin-top:18px;color:#9fbfca;font-size:11.5px;line-height:2">
      沿着金色光柱走，靠近后剧情自动开始；屏幕边缘的箭头会指出目标方向，小地图上的金色菱形是你要去的地方。<br>
      每条故事有 2–3 个结局，取决于你在分岔口的选择。萤火虫、雨中涟漪、鸟群与路灯会随故事的时段和天气自动变化——这些都是沙盘本来就有的生态层。</p>
    <div class="row"><button class="gm-btn primary" id="gm-h-close">知道了</button></div>`;
  $('gm-h-close').onclick=()=>$('gm-m-help').classList.remove('show');
  $('gm-m-help').classList.add('show');
}

/* ---------------- 小地图 ---------------- */
const mapc = $('gm-mapc'), mctx = mapc.getContext('2d');
const MAP = { x0:-200, x1:230, z0:-180, z1:120 };
const mx = x => (x-MAP.x0)/(MAP.x1-MAP.x0)*mapc.width;
const mz = z => (z-MAP.z0)/(MAP.z1-MAP.z0)*mapc.height;
function drawMap(){
  const w=mapc.width,h=mapc.height;
  mctx.clearRect(0,0,w,h);
  mctx.fillStyle='#122834'; mctx.fillRect(0,0,w,h);
  // 可行走区
  mctx.fillStyle='#1d4050';
  for (const a of WALK) mctx.fillRect(mx(a.x0),mz(a.z0),mx(a.x1)-mx(a.x0),mz(a.z1)-mz(a.z0));
  // 河
  mctx.fillStyle='#2b6b78';
  const R=PARAMS.river;
  mctx.fillRect(mx(R.ew.x0),mz(R.ew.z0),mx(R.ew.x1)-mx(R.ew.x0),mz(R.ew.z1)-mz(R.ew.z0));
  mctx.fillRect(mx(R.wx.x0),mz(R.wx.z0),mx(R.wx.x1)-mx(R.wx.x0),mz(R.wx.z1)-mz(R.wx.z0));
  // 建筑
  mctx.fillStyle='#48707f';
  for (const b of boxes){ mctx.fillRect(mx(b.x0),mz(b.z0),mx(b.x1)-mx(b.x0),mz(b.z1)-mz(b.z0)); }
  // 桥
  mctx.strokeStyle='#c9b98a'; mctx.lineWidth=2;
  for (const br of PARAMS.bridges){
    mctx.beginPath(); mctx.moveTo(mx(br.x),mz(br.d>br.w?br.z-14:br.z));
    mctx.lineTo(mx(br.x),mz(br.d>br.w?br.z+14:br.z)); mctx.stroke();
  }
  // NPC
  for (const n of npcGroup){
    mctx.fillStyle=n.cfg.color; mctx.beginPath(); mctx.arc(mx(n.obj.position.x),mz(n.obj.position.z),3.2,0,7); mctx.fill();
  }
  // 目标
  if (ST.node){
    const x=mx(ST.node.pos[0]), z=mz(ST.node.pos[1]);
    mctx.save(); mctx.translate(x,z); mctx.rotate(Math.PI/4);
    mctx.fillStyle='#f3c979'; mctx.fillRect(-5,-5,10,10); mctx.restore();
    mctx.strokeStyle='rgba(243,201,121,.55)'; mctx.lineWidth=1.4;
    mctx.beginPath(); mctx.arc(x,z,10+Math.sin(ST.time*2.4)*2.5,0,7); mctx.stroke();
  }
  // 主角（朝向三角）
  const hx=mx(hero.pos.x), hz=mz(hero.pos.z);
  mctx.save(); mctx.translate(hx,hz); mctx.rotate(-hero.yaw);
  mctx.fillStyle='#6fe3d2'; mctx.beginPath(); mctx.moveTo(0,-7); mctx.lineTo(5,5); mctx.lineTo(0,2); mctx.lineTo(-5,5); mctx.closePath(); mctx.fill();
  mctx.restore();
  mctx.strokeStyle='rgba(111,227,210,.35)'; mctx.beginPath(); mctx.arc(hx,hz,11,0,7); mctx.stroke();
}

/* ---------------- 屏幕指引箭头 ---------------- */
function updateArrow(){
  const el=$('gm-arrow');
  if (!ST.node || ST.mode==='ending' || ST.mode==='dialog' || ST.mode==='choice'){ el.classList.remove('show'); return; }
  const p = new THREE.Vector3(ST.node.pos[0], 2.5, ST.node.pos[1]).project(camera);
  const onScreen = p.z<1 && Math.abs(p.x)<.94 && Math.abs(p.y)<.94;
  if (onScreen){ el.classList.remove('show'); return; }
  el.classList.add('show');
  const sx=(p.x*.5+.5)*innerWidth, sy=(-p.y*.5+.5)*innerHeight;
  const cx=innerWidth/2, cy=innerHeight/2;
  let dx=sx-cx, dy=sy-cy; if (p.z>1){ dx=-dx; dy=-dy; }
  const ang=Math.atan2(dy,dx);
  const rad=Math.min(innerWidth,innerHeight)*.36;
  const x=cx+Math.cos(ang)*rad, y=cy+Math.sin(ang)*rad;
  el.style.left=x+'px'; el.style.top=y+'px';
  el.querySelector('.tri').style.transform='rotate('+(ang+Math.PI/2)+'rad)';
  el.querySelector('.dist').textContent=Math.round(dist2D([hero.pos.x,hero.pos.z],ST.node.pos))+' m';
}

/* ---------------- 打字机 / 对话交互 ---------------- */
function skipTyping(){
  if (!ST.typing) return;
  ST.typing=false; ST.typed=ST.fullText;
  $('gm-text').innerHTML = ST.typed.replace(/\n/g,'<br>');
}
function advance(){
  if (ST.mode!=='dialog') return;
  if (ST.typing){ skipTyping(); return; }
  if (ST.dialogQueue.length) nextLine(); else finishLines();
}
$('gm-dialog').addEventListener('click', e=>{ if (e.target.closest('button')) return; advance(); });
$('gm-skip').addEventListener('click', ()=>{
  if (ST.mode==='dialog'){ ST.dialogQueue=[]; skipTyping(); finishLines(); }
});

/* ---------------- 输入 ---------------- */
addEventListener('keydown', e=>{
  if (!window.__GAME_MODE) return;
  const k=e.code;
  if (['Space','ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Tab'].includes(k)) e.preventDefault();
  input.add(k); consume.add(k);
  if (ST.mode==='dialog'){
    if (k==='Space'||k==='Enter') advance();
    if (k==='Escape'){ ST.dialogQueue=[]; skipTyping(); finishLines(); }
    return;
  }
  if (ST.mode==='choice'){
    const n=parseInt(k.replace('Digit','').replace('Numpad',''));
    if (n>=1 && n<=9) pick(n-1);
    return;
  }
  if (k==='KeyV') toggleFP();
  if (k==='KeyM') toggleMap();
  if (k==='KeyE') manualInteract();
  if (k==='KeyR'){ const p=ST.node?ST.node.pos:PLACE.southGate; hero.setPos(p[0]-5,p[1]+7); toast('已回到目标附近'); }
  if (k==='Escape'){
    if ($('gm-m-help').classList.contains('show')) $('gm-m-help').classList.remove('show');
    else if ($('gm-m-log').classList.contains('show')) $('gm-m-log').classList.remove('show');
    else if (confirm('结束当前故事，返回故事选择？')) openIntro();
  }
});
addEventListener('keyup', e=>input.delete(e.code));
addEventListener('blur', ()=>input.clear());

function toggleFP(){
  rig.fp=!rig.fp; hero.fp=rig.fp;
  document.body.classList.toggle('gm-fp', rig.fp);
  $('gm-d-fp').classList.toggle('on', rig.fp);
  $('gm-d-fp').textContent = rig.fp ? '视角 V · 第一人称' : '视角 V';
  toast(rig.fp?'第一人称':'第三人称');
}
function toggleMap(){
  ST.mapOn=!ST.mapOn; ST.mapUserSet=true;
  applyMapVisibility();
  $('gm-d-map').classList.toggle('on',ST.mapOn);
}
function applyMapVisibility(){
  $('gm-map').style.display = ST.mapOn ? '' : 'none';
}
// 窄屏默认收起小地图，把画面让给 3D 场景；用户手动开合后不再自动干预
function autoHidePanels(){
  if (ST.mapUserSet) return;
  const narrow = innerWidth <= 760 || innerHeight <= 480;
  ST.mapOn = !narrow;
  applyMapVisibility();
  $('gm-d-map').classList.toggle('on', ST.mapOn);
}
addEventListener('resize', autoHidePanels);
function manualInteract(){
  if (ST.mode!=='walk' || !ST.node) return;
  const d=dist2D([hero.pos.x,hero.pos.z],ST.node.pos);
  if (d<=ST.node.radius*2.4){ triggerNode(); }
  else toast('再走近一点 · 还有 '+Math.round(d-ST.node.radius)+' m');
}

/* ---------------- UI 绑定 ---------------- */
$('gm-random').onclick = ()=> startStory(STORIES[Math.floor(Math.random()*STORIES.length)].id);
$('gm-to-sandbox').onclick = ()=>{ closeIntro(); toSandbox(); };
$('gm-btn-menu').onclick = $('gm-d-menu').onclick = ()=>openIntro();
$('gm-btn-log').onclick = openLog;
$('gm-btn-help').onclick = openHelp;
$('gm-d-fp').onclick = toggleFP;
$('gm-d-map').onclick = toggleMap;
$('gm-d-audio').onclick = ()=>{
  audio.start(); audio.resume();
  audio.setEnabled(!audio.enabled);
  $('gm-d-audio').classList.toggle('on',audio.enabled);
  $('gm-d-audio').textContent='声音 '+(audio.enabled?'开':'关');
};
$('gm-d-sandbox').onclick = ()=>toSandbox();

/* ---------------- 触控摇杆 / 按钮 ---------------- */
const touchAxis = { x:0, z:0 };
const stickEl = $('gm-stick'), stickKnob = $('gm-stick-knob');
const stickState = { id:null, cx:0, cy:0, r:52 };
function stickStart(e){
  const t = e.changedTouches ? e.changedTouches[0] : e;
  const rect = stickEl.getBoundingClientRect();
  stickState.id = t.identifier ?? 'mouse';
  stickState.cx = rect.left + rect.width/2;
  stickState.cy = rect.top + rect.height/2;
  stickState.r = rect.width * .36;
  stickMove(e);
}
function stickMove(e){
  if (stickState.id===null) return;
  const list = e.changedTouches || [e];
  let t = null;
  for (const c of list){ if ((c.identifier ?? 'mouse')===stickState.id){ t=c; break; } }
  if (!t) return;
  if (e.cancelable) e.preventDefault();
  let dx = t.clientX - stickState.cx, dy = t.clientY - stickState.cy;
  const len = Math.hypot(dx,dy), max = stickState.r;
  if (len > max){ dx = dx/len*max; dy = dy/len*max; }
  stickKnob.style.transform = `translate(${dx.toFixed(1)}px,${dy.toFixed(1)}px)`;
  // 死亡区内归零，避免手指轻微抖动导致角色漂移
  const dead = .14;
  let nx = dx/max, nz = dy/max;
  const m = Math.hypot(nx,nz);
  if (m < dead){ nx = 0; nz = 0; }
  else { const k = Math.min(1, (m-dead)/(0.85-dead)); nx = nx/m*k; nz = nz/m*k; }
  touchAxis.x = nx; touchAxis.z = nz;
}
function stickEnd(e){
  if (stickState.id===null) return;
  if (e.changedTouches){
    let hit = false;
    for (const c of e.changedTouches){ if ((c.identifier ?? 'mouse')===stickState.id) hit = true; }
    if (!hit) return;
  }
  stickState.id = null;
  touchAxis.x = 0; touchAxis.z = 0;
  stickKnob.style.transform = 'translate(0,0)';
}
stickEl.addEventListener('touchstart', stickStart, { passive:false });
addEventListener('touchmove', stickMove, { passive:false });
addEventListener('touchend', stickEnd);
addEventListener('touchcancel', stickEnd);
// 桌面鼠标也能拖摇杆，便于调试
stickEl.addEventListener('pointerdown', e=>{ if (e.pointerType==='touch') return; stickStart(e); });
addEventListener('pointermove', e=>{ if (e.pointerType!=='touch' && stickState.id==='mouse') stickMove(e); });
addEventListener('pointerup', e=>{ if (e.pointerType!=='touch' && stickState.id==='mouse') stickEnd(e); });

$('gm-t-jump').addEventListener('click', ()=>{ if (!window.__GAME_MODE) return; consume.add('Space'); });
$('gm-t-act').addEventListener('click', ()=>{ if (!window.__GAME_MODE) return; manualInteract(); });

// 触屏设备标记：显示摇杆、上移底栏，并把键位提示换成触摸说明
const isTouch = matchMedia('(pointer:coarse)').matches || 'ontouchstart' in window;
if (isTouch){
  document.body.classList.add('gm-touch');
  const tip = document.querySelector('.gm-intro-tip');
  if (tip) tip.textContent = '左下摇杆移动 · 右侧按钮跳跃 / 互动 · 拖动画面转视角 · 双指捏合缩放';
  $('gm-interact').innerHTML = '<kbd>互动</kbd><span id="gm-itxt">交谈</span>';
}
function toSandbox(){
  window.__GAME_MODE=false;
  document.body.classList.remove('story-mode','gm-fp','gm-dlg-open');
  touchAxis.x = 0; touchAxis.z = 0;
  controls.enabled=true;
  $('gm-dialog').classList.remove('show');
  $('gm-chapter').classList.remove('show');
  $('gm-m-end').classList.remove('show');
  closeIntro();
  clearNPC(); beacon.hide(); hero.obj.visible=false;
  if (B.labelGroup) B.labelGroup.visible = true;
  hero.locked=true;
  weather.cycle=false; weather.hour=10.15; weather.rain=false;
  audio.setRain(false);
  flyTo('bird', true);
  toast('已返回沙盘全景', 2.4);
}

/* ---------------- 主循环（挂在沙盘 step 里） ---------------- */
let _lastTick = performance.now();
window.__GAME_TICK = function(dt){
  const now = performance.now();
  const realDt = Math.min(.25, Math.max(dt, (now-_lastTick)/1000));
  _lastTick = now;
  ST.time += realDt;
  const t=ST.time;
  if (!window.__GAME_MODE) return;

  // 输入消费：空格跳跃需要 consume；axis 为触屏摇杆的模拟量
  hero.update(dt, t, {
    has:k=>input.has(k),
    consume:k=>{ if(consume.has(k)){consume.delete(k);return true;} return false; },
    axis: touchAxis,
    run: Math.hypot(touchAxis.x, touchAxis.z) > .82
  }, rig);
  heroLight.position.set(hero.pos.x, hero.pos.y+4.5, hero.pos.z);
  const night = (weather.night||0);
  heroLight.intensity = night * 26;
  lantern.visible = night > .15 && !hero.fp;
  if (lantern.visible){
    lantern.position.y = 1.98 + Math.sin(t*2.2)*.06;
    lanternCore.rotation.y += dt*1.6;
    lanternHalo.material.opacity = .22 + Math.sin(t*3.1)*.08;
  }
  rig.update(realDt, t);
  for (const n of npcGroup) A.animateNPC(n, realDt, t, hero.pos);
  beacon.update(realDt,t);
  dust.update(realDt);

  // 开场运镜结束 → 解锁并进入可自由行走状态（相机与操作严格同步）
  if (ST.story && (ST.mode==='intro'||ST.mode==='chapter') && ST.visited.length===0){
    ST.introWait -= realDt;
    if (!rig.cine || ST.introWait<=0){ ST.mode='walk'; hero.locked=false; ST.introWait=0; }
  }
  // 章节卡结束 → 开始对白
  if (ST.dialogWait>0){
    ST.dialogWait-=realDt;
    if (ST.dialogWait<=0){
      ST.dialogQueue = (ST.node.lines||[]).slice();
      ST.mode='dialog'; nextLine();
    }
  }
  // 章节卡淡出
  if (ST.chapterT>0){ ST.chapterT-=realDt; if (ST.chapterT<=0) $('gm-chapter').classList.remove('show'); }
  if (ST.toastT>0){ ST.toastT-=realDt; if (ST.toastT<=0) $('gm-toast').classList.remove('show'); }

  // 打字机
  if (ST.typing){
    ST.typeT += realDt;
    const n = Math.floor(ST.typeT/0.028);
    if (n >= ST.fullText.length){ skipTyping(); }
    else {
      ST.typed = ST.fullText.slice(0,n);
      const el = $('gm-type'); if (el) el.innerHTML = ST.typed.replace(/\n/g,'<br>');
    }
  }

  // 目标到达检测
  if (ST.mode==='walk' && ST.node && !ST.targeted){
    const d = dist2D([hero.pos.x,hero.pos.z], ST.node.pos);
    $('gm-qdist').textContent = '距目标 ' + Math.round(Math.max(0,d-ST.node.radius)) + ' m · ' + Math.round(save.dist+hero.dist) + ' m 已行走';
    if (d < ST.node.radius) triggerNode();
    // 交互提示
    const near = d < ST.node.radius*1.9;
    $('gm-interact').classList.toggle('show', near);
    if (near) $('gm-itxt').textContent = (ST.node.npc && ST.node.npc.name) ? '与 '+ST.node.npc.name+' 交谈' : '查看';
  } else {
    $('gm-interact').classList.remove('show');
  }

  // 环境旁白（随机、可重复、每次体验不同）
  if (ST.mode==='walk'){
    ST.ambientT -= realDt;
    if (ST.ambientT<=0){
      ST.ambientT = 20 + Math.random()*22;
      const a = AMBIENT[Math.floor(Math.random()*AMBIENT.length)];
      save.ambient++; persist();
      toast(a.t, 5.0);
      if (a.sfx && audio.sfx[a.sfx]) audio.sfx[a.sfx]();
      if (save.ambient>=5) checkAch(false);
    }
  }

  // 成就：桥 / 夜 / 雨
  if (hero.pos.z>64 && hero.pos.z<90 && hero.pos.x>31 && hero.pos.x<46 && !save.ach.bridge){
    save.ach.bridge=Date.now(); persist(); audio.sfx.achieve(); toast('成就解锁 · 过河的人',3.5);
  }
  if ((weather.night||0)>.7 && !save.ach.night){
    save.ach.night=Date.now(); persist(); toast('成就解锁 · 萤火之夜',3.5);
  }
  if (weather.rain && !save.ach.rain){
    save.ach.rain=Date.now(); persist(); toast('成就解锁 · 雨中漫步',3.5);
  }
  if (hero.dist>0 && Math.floor(save.dist+hero.dist)>Math.floor(save.dist)+5){
    save.dist = Math.round(save.dist + hero.dist); hero.dist=0; persist();
    if (save.dist>=800) checkAch(false);
  }

  // 天气：故事内保持恒定（关闭自动昼夜循环）
  if (ST.story && !ST.story.cycle && Math.abs(weather.hour-ST.story.hour)>.01) weather.hour=ST.story.hour;

  updateArrow();
  drawMap();
  $('gm-wx').innerHTML = hourText(weather.hour)+' · <b>'+(weather.rain?'雨':'晴')+'</b>'+
    ((weather.night||0)>.6?' · 🌙':'');

  // 对白 / 选择时收起摇杆与底栏，把屏幕让给文本
  const dlgOpen = ST.mode==='dialog' || ST.mode==='choice';
  if (dlgOpen !== ST._dlgOpen){
    ST._dlgOpen = dlgOpen;
    document.body.classList.toggle('gm-dlg-open', dlgOpen);
  }
};

/* ---------------- 启动 ---------------- */
function boot(){
  renderCards();
  openIntro();
  autoHidePanels();
  // 首次交互解锁音频
  const unlock = ()=>{ audio.start(); audio.resume(); removeEventListener('pointerdown',unlock); removeEventListener('keydown',unlock); };
  addEventListener('pointerdown',unlock); addEventListener('keydown',unlock);
  // 调试 / 自动化接口
  window.__GAME = {
    get state(){ return { mode:ST.mode, story:ST.story&&ST.story.id, node:ST.nodeId,
      targeted:ST.targeted, visited:ST.visited.slice(), flags:{...ST.flags},
      hero:[+hero.pos.x.toFixed(1),+hero.pos.z.toFixed(1)], fp:rig.fp,
      endings:Object.keys(save.endings).length, ambient:save.ambient, dist:save.dist }; },
    start:startStory, intro:openIntro, toSandbox,
    get cine(){ return !!rig.cine; },
    teleport:(x,z)=>hero.setPos(x,z),
    gotoNode:(id)=>Goto(id),
    reach:()=>{ if (ST.node) hero.setPos(ST.node.pos[0],ST.node.pos[1]+1); },
    trigger:()=>triggerNode(),
    advance, pick, skipTyping,
    save:()=>({...save}),
    hero, rig, beacon, audio,
    STORIES
  };
}
if (window.__READY) boot();
else { const iv=setInterval(()=>{ if (window.__READY){ clearInterval(iv); boot(); } },60); }
