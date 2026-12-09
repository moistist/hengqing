/* ============================================================
   角色 / 相机 / 世界物件
   全部程序化几何，无外部模型与贴图
   ============================================================ */
import { WALK } from './data.js';

let T, B_BUILDINGS = null;
export function initActor(THREE, buildingObjs){ T = THREE; B_BUILDINGS = buildingObjs || null; }

const V = (x,y,z) => new T.Vector3(x,y,z);
const clamp = (v,a,b) => Math.max(a, Math.min(b,v));
const damp = (a,b,l,dt) => a + (b-a) * (1 - Math.exp(-l*dt));

/* ---------------- 人形角色（主角 / NPC 共用） ---------------- */
export function makeHuman(opt = {}){
  const o = Object.assign({
    coat: 0x2f6f8f, pants: 0x22303c, skin: 0xe8c6a4, hair: 0x2a2622,
    bag: false, scale: 1, accent: 0xf3c979, npc: false
  }, opt);
  const g = new T.Group();
  const mat = c => new T.MeshStandardMaterial({ color:c, roughness:.78, metalness:.04 });
  const M = { coat:mat(o.coat), pants:mat(o.pants), skin:mat(o.skin), hair:mat(o.hair),
              accent:mat(o.accent), dark:mat(0x1a2530), shoe:mat(0x161c22) };
  const add = (parent, geo, m, x,y,z, ry=0) => {
    const me = new T.Mesh(geo, m); me.position.set(x,y,z); me.rotation.y = ry;
    me.castShadow = !o.npc; parent.add(me); return me;
  };
  const C = (rt,rb,h,seg=10) => new T.CylinderGeometry(rt,rb,h,seg);

  // 躯干（微微收腰的胶囊感）
  const torso = new T.Group(); torso.position.y = 1.12; g.add(torso);
  add(torso, C(.235,.275,.72,12), M.coat, 0,0,0);
  add(torso, new T.SphereGeometry(.25,12,9), M.coat, 0,.34,0).scale.set(1,.55,.82);
  // 领口 / 围巾
  add(torso, C(.155,.19,.09,12), M.accent, 0,.41,0);
  // 头
  const head = new T.Group(); head.position.y = .62; torso.add(head);
  add(head, new T.SphereGeometry(.205,16,12), M.skin, 0,0,0);
  add(head, new T.SphereGeometry(.211,16,10,0,Math.PI*2,0,Math.PI*.56), M.hair, 0,.025,-.005);
  // 面部朝 +Z：两点眼睛 + 一点鼻影
  add(head, new T.SphereGeometry(.022,8,6), M.dark, -.074,.012,.186);
  add(head, new T.SphereGeometry(.022,8,6), M.dark,  .074,.012,.186);
  add(head, new T.SphereGeometry(.018,8,6), M.skin, 0,-.045,.203);
  // 手臂（肩关节 → 上臂 → 前臂 → 手）
  const arms = [];
  for (const s of [-1,1]){
    const sh = new T.Group(); sh.position.set(s*.275,.27,0); torso.add(sh);
    add(sh, C(.079,.072,.42,9), M.coat, 0,-.21,0);
    const el = new T.Group(); el.position.y = -.42; sh.add(el);
    add(el, C(.066,.058,.38,9), M.coat, 0,-.19,0);
    add(el, new T.SphereGeometry(.061,10,8), M.skin, 0,-.4,0);
    arms.push(sh);
  }
  // 腿（髋关节 → 大腿 → 小腿 → 鞋）
  const legs = [];
  for (const s of [-1,1]){
    const hip = new T.Group(); hip.position.set(s*.125,.76,0); g.add(hip);
    add(hip, C(.105,.088,.46,9), M.pants, 0,-.23,0);
    const kn = new T.Group(); kn.position.y = -.46; hip.add(kn);
    add(kn, C(.082,.068,.42,9), M.pants, 0,-.21,0);
    const shoe = add(kn, new T.BoxGeometry(.155,.10,.27), M.shoe, 0,-.45,.055);
    shoe.castShadow = !o.npc;
    legs.push(hip);
  }
  // 背包
  if (o.bag){
    add(torso, new T.BoxGeometry(.34,.42,.16), M.dark, 0,.02,-.25);
    add(torso, new T.BoxGeometry(.30,.05,.17), M.accent, 0,.16,-.25);
  }
  // 贴地假阴影（真实阴影之外补一层接触感）
  const shadow = new T.Mesh(new T.CircleGeometry(.34,20),
    new T.MeshBasicMaterial({ color:0x0a1a12, transparent:true, opacity:.26, depthWrite:false }));
  shadow.rotation.x = -Math.PI/2; shadow.position.y = .015; g.add(shadow);

  g.scale.setScalar(o.scale);
  g.userData = { torso, head, arms, legs, shadow, phase: Math.random()*6.28, M };
  return g;
}

/* 走路动画：摆臂 / 摆腿 / 身体起伏 / 头部微摆 */
export function animateHuman(g, speed, dt, t, moving){
  const u = g.userData;
  const amp = moving ? clamp(speed/3.4, .25, 1) : 0;
  u.phase += dt * (2.2 + speed*1.85);
  const sw = Math.sin(u.phase) * .62 * amp;
  u.arms[0].rotation.x =  sw;  u.arms[1].rotation.x = -sw;
  u.legs[0].rotation.x = -sw*.85; u.legs[1].rotation.x = sw*.85;
  u.torso.position.y = 1.12 + Math.abs(Math.sin(u.phase)) * .045 * amp;
  u.torso.rotation.z = Math.sin(u.phase)*.025*amp;
  u.head.rotation.y = Math.sin(t*.7 + u.phase*.1) * .10;
  u.shadow.material.opacity = .26 - Math.abs(Math.sin(u.phase))*.05*amp;
  if (!moving){
    u.arms[0].rotation.x = damp(u.arms[0].rotation.x, 0, 7, dt);
    u.arms[1].rotation.x = damp(u.arms[1].rotation.x, 0, 7, dt);
    u.legs[0].rotation.x = damp(u.legs[0].rotation.x, 0, 7, dt);
    u.legs[1].rotation.x = damp(u.legs[1].rotation.x, 0, 7, dt);
    u.torso.position.y = damp(u.torso.position.y, 1.12 + Math.sin(t*1.5)*.006, 4, dt);
  }
}

/* ---------------- 碰撞 ---------------- */
export function buildColliders(PARAMS, REG){
  const boxes = [];
  const all = [...PARAMS.towers, ...PARAMS.lows, PARAMS.smallTower, PARAMS.courtyard];
  for (const b of all){
    let w = b.w || 20, d = b.d || 20;
    // 旋转 90° 时长宽互换（8# 等 L 形用外接盒近似，略保守但安全）
    if (Math.abs(Math.sin(b.rotY || 0)) > .5){ const t=w; w=d; d=t; }
    boxes.push({ x0: b.x - w/2 - .8, x1: b.x + w/2 + .8,
                 z0: b.z - d/2 - .8, z1: b.z + d/2 + .8, id:b.id });
  }
  return boxes;
}

export function isWalkable(x, z, boxes, pad = .55){
  let inArea = false;
  for (const a of WALK){
    if (x >= a.x0+pad && x <= a.x1-pad && z >= a.z0+pad && z <= a.z1-pad){ inArea = true; break; }
  }
  if (!inArea) return false;
  for (const b of boxes){
    if (x > b.x0-pad && x < b.x1+pad && z > b.z0-pad && z < b.z1+pad) return false;
  }
  return true;
}

/* 地面高度：桥面略高，河南岸草地略低 */
export function groundY(x, z){
  if (z > 63 && z < 91 && x > 31 && x < 46) return 1.15;  // 中轴桥
  if (z >= 88 && x > 8 && x < 74) return -.25;             // 南岸草地
  return .06;
}

/* ---------------- 主角控制器 ---------------- */
export function createHero(scene, boxes, startPos){
  const g = makeHuman({ coat:0x2f6f8f, pants:0x27333f, bag:true, accent:0xf3c979 });
  scene.add(g);
  const hero = {
    obj: g, pos: V(startPos[0], groundY(...startPos), startPos[1]),
    yaw: Math.PI, speed: 0, moving: false, dist: 0, jumping: 0, vy: 0,
    fp: false, locked: false
  };
  g.position.copy(hero.pos); g.rotation.y = hero.yaw;

  hero.setPos = (x,z) => {
    hero.pos.set(x, groundY(x,z), z); g.position.copy(hero.pos);
  };
  hero.update = (dt, t, input, rig) => {
    if (hero.locked){
      // 锁定期间清掉待消费的跳跃输入，避免解锁瞬间误跳
      if (input.consume) input.consume('Space');
      animateHuman(g, 0, dt, t, false); return;
    }
    let ix = 0, iz = 0;
    if (input.axis && Math.hypot(input.axis.x || 0, input.axis.z || 0) > .01){
      // 虚拟摇杆：模拟量输入（-1..1），x 向右为正，z 向下为正
      ix = input.axis.x || 0; iz = input.axis.z || 0;
    } else {
      if (input.has('KeyW') || input.has('ArrowUp'))    iz -= 1;
      if (input.has('KeyS') || input.has('ArrowDown'))  iz += 1;
      if (input.has('KeyA') || input.has('ArrowLeft'))  ix -= 1;
      if (input.has('KeyD') || input.has('ArrowRight')) ix += 1;
    }
    let len = Math.hypot(ix,iz);
    if (len > 1){ ix /= len; iz /= len; len = 1; }
    const run = !!input.run || input.has('ShiftLeft') || input.has('ShiftRight');
    const maxS = run ? 8.2 : 4.3;
    hero.moving = len > 0.001;
    if (len > 0.001){
      const mag = Math.min(1, len);
      ix/=len; iz/=len;
      // 以相机 yaw 为基准：W = 朝屏幕里（相机看向角色的水平方向）
      const s = Math.sin(rig.yaw), c = Math.cos(rig.yaw);
      // 前进 f=-iz（W=-1 → +1），右移 r=ix；forward=(-sin,-cos)，right=(cos,-sin)
      let dx = (ix*c + iz*s), dz = (-ix*s + iz*c);
      hero.speed = damp(hero.speed, maxS*mag, 9, dt);
      const nx = hero.pos.x + dx*hero.speed*dt, nz = hero.pos.z + dz*hero.speed*dt;
      // 分轴滑动碰撞，撞墙可沿墙走
      const r = .55;
      let okx = true, okz = true;
      if (isWalkable(nx+r, hero.pos.z, boxes) && isWalkable(nx-r, hero.pos.z, boxes) &&
          isWalkable(nx, hero.pos.z+r, boxes) && isWalkable(nx, hero.pos.z-r, boxes)) okx = true; else okx = false;
      if (isWalkable(hero.pos.x, nz+r, boxes) && isWalkable(hero.pos.x, nz-r, boxes) &&
          isWalkable(hero.pos.x+r, nz, boxes) && isWalkable(hero.pos.x-r, nz, boxes)) okz = true; else okz = false;
      if (okx){ hero.pos.x = nx; } 
      if (okz){ hero.pos.z = nz; }
      if (okx || okz) hero.dist += hero.speed*dt;
      const face = Math.atan2(dx, dz);
      let diff = ((face - hero.yaw + Math.PI*3) % (Math.PI*2)) - Math.PI;
      hero.yaw += diff * Math.min(1, dt*11);
      // 落地脚步声
      if (!hero._lastStep || t - hero._lastStep > (run ? .27 : .40)){
        hero._lastStep = t; if (hero.onStep) hero.onStep();
      }
    } else {
      hero.speed = damp(hero.speed, 0, 11, dt);
    }
    // 跳跃
    if (input.consume('Space') && hero.jumping <= 0){ hero.vy = 5.2; hero.jumping = 1; }
    if (hero.jumping > 0){
      hero.vy -= 13.5*dt; hero.jumping += hero.vy*dt;
      if (hero.jumping <= 0){ hero.jumping = 0; hero.vy = 0; }
    }
    hero.pos.y = groundY(hero.pos.x, hero.pos.z) + hero.jumping;
    g.position.copy(hero.pos);
    g.rotation.y = hero.yaw;
    g.visible = !hero.fp;
    animateHuman(g, hero.speed, dt, t, hero.moving);
  };
  return hero;
}

/* ---------------- 第三人称 / 第一人称相机 ---------------- */
export function createRig(camera, controls, dom, hero){
  const rig = {
    yaw: 0, pitch: .30, dist: 8.2, fp: false,
    target: V(0,1.5,0), cine: null, _down:false, _lx:0, _ly:0, _pid:null
  };
  const applyPointer = e => {
    if (!rig._down) return;
    // 多点触控时只跟随发起转视角的那根手指，避免摇杆手指带偏相机
    if (rig._pid !== null && e.pointerId !== undefined && e.pointerId !== rig._pid) return;
    const dx = e.clientX - rig._lx, dy = e.clientY - rig._ly;
    rig._lx = e.clientX; rig._ly = e.clientY;
    rig.yaw -= dx * .0042;
    rig.pitch = clamp(rig.pitch + dy * .0032, -.30, 1.15);
  };
  dom.addEventListener('pointerdown', e => {
    if (!window.__GAME_MODE || e.button !== 0 || rig._down) return;
    rig._down = true; rig._pid = e.pointerId; rig._lx = e.clientX; rig._ly = e.clientY;
  });
  addEventListener('pointermove', applyPointer);
  const endPointer = e => {
    if (rig._pid !== null && e && e.pointerId !== undefined && e.pointerId !== rig._pid) return;
    rig._down = false; rig._pid = null;
  };
  addEventListener('pointerup', endPointer);
  addEventListener('pointercancel', endPointer);
  dom.addEventListener('wheel', e => {
    if (!window.__GAME_MODE) return;
    e.preventDefault();
    rig.dist = clamp(rig.dist + Math.sign(e.deltaY)*1.05, 3.0, 22);
  }, { passive:false });

  // 移动端双指捏合缩放（单指拖拽由 pointer 事件负责转向）
  let pinchStart = 0, pinchDist = 0;
  dom.addEventListener('touchstart', e => {
    if (!window.__GAME_MODE || e.touches.length !== 2) return;
    pinchStart = Math.hypot(
      e.touches[0].clientX - e.touches[1].clientX,
      e.touches[0].clientY - e.touches[1].clientY);
    pinchDist = rig.dist;
    rig._down = false;
  }, { passive:true });
  dom.addEventListener('touchmove', e => {
    if (!window.__GAME_MODE || e.touches.length !== 2 || !pinchStart) return;
    const d = Math.hypot(
      e.touches[0].clientX - e.touches[1].clientX,
      e.touches[0].clientY - e.touches[1].clientY);
    rig.dist = clamp(pinchDist * (pinchStart / Math.max(1, d)), 3.0, 22);
  }, { passive:true });
  dom.addEventListener('touchend', e => {
    if (e.touches.length < 2) pinchStart = 0;
  }, { passive:true });

  // 开场运镜：从鸟瞰俯冲到主角身后
  rig.cinematic = (fromPos, fromTgt, dur = 2.4) => {
    rig.cine = { t:0, dur, fromPos:fromPos.clone(), fromTgt:fromTgt.clone() };
  };

  rig.update = (dt, t) => {
    const headY = hero.pos.y + (rig.fp ? 1.62 : 1.45);
    const want = V(hero.pos.x, headY, hero.pos.z);
    if (rig.fp){
      rig.target.lerp(want, Math.min(1, dt*16));
      const dir = V(-Math.sin(rig.yaw)*Math.cos(rig.pitch*.5), Math.sin(rig.pitch*.5), -Math.cos(rig.yaw)*Math.cos(rig.pitch*.5));
      camera.position.copy(rig.target);
      camera.lookAt(rig.target.clone().add(dir));
      return;
    }
    rig.target.lerp(want, Math.min(1, dt*9));
    const cp = Math.cos(rig.pitch), sp = Math.sin(rig.pitch);
    // 越肩偏移：相机沿右向量偏出，主角落在画面左侧，前方视野更开阔
    const sh = rig.fp ? 0 : 1.05;
    const desired = V(
      rig.target.x + Math.sin(rig.yaw)*cp*rig.dist + Math.cos(rig.yaw)*sh,
      rig.target.y + sp*rig.dist + .5,
      rig.target.z + Math.cos(rig.yaw)*cp*rig.dist - Math.sin(rig.yaw)*sh
    );
    if (rig.cine){
      const c = rig.cine; c.t += dt;
      const k = clamp(c.t/c.dur, 0, 1);
      const e = k<.5 ? 4*k*k*k : 1-Math.pow(-2*k+2,3)/2;
      camera.position.lerpVectors(c.fromPos, desired, e);
      const look = new T.Vector3().lerpVectors(c.fromTgt, rig.target, e);
      camera.lookAt(look);
      if (k >= 1) rig.cine = null;
      return;
    }
    // 相机避障：撞到建筑时把机位拉到命中点之前，避免贴脸 / 穿墙
    if (!rig._ray) rig._ray = new T.Raycaster();
    const dir = desired.clone().sub(rig.target);
    const len = dir.length(); dir.normalize();
    rig._ray.set(rig.target, dir); rig._ray.far = len;
    const hits = B_BUILDINGS ? rig._ray.intersectObjects(B_BUILDINGS, true) : [];
    if (hits.length && hits[0].distance < len)
      desired.copy(rig.target).addScaledVector(dir, Math.max(2.1, hits[0].distance - 1.2));
    camera.position.lerp(desired, Math.min(1, dt*11));
    const aim = rig.target.clone().add(V(-Math.sin(rig.yaw)*1.6, .15, -Math.cos(rig.yaw)*1.6));
    camera.lookAt(aim);
  };
  rig.snap = () => {
    const cp=Math.cos(rig.pitch), sp=Math.sin(rig.pitch);
    rig.target.set(hero.pos.x, hero.pos.y+1.45, hero.pos.z);
    camera.position.set(
      rig.target.x + Math.sin(rig.yaw)*cp*rig.dist,
      rig.target.y + sp*rig.dist + .5,
      rig.target.z + Math.cos(rig.yaw)*cp*rig.dist);
    camera.lookAt(rig.target);
  };
  return rig;
}

/* ---------------- NPC + 头顶标记 ---------------- */
export function createNPC(scene, pos, cfg){
  const g = makeHuman({ coat:cfg.color, pants:0x2b3540, npc:true, accent:0xe9eef0,
                        hair:0x2a2622, scale:1.0 });
  g.position.set(pos[0], groundY(...pos), pos[1]);
  g.rotation.y = Math.PI + (Math.random()-.5)*.7;
  // 头顶菱形 + 光环
  const mark = new T.Group(); mark.position.y = 2.32; g.add(mark);
  const dia = new T.Mesh(new T.OctahedronGeometry(.17,0),
    new T.MeshBasicMaterial({ color:0xf3c979, transparent:true, opacity:.95 }));
  mark.add(dia);
  const ring = new T.Mesh(new T.TorusGeometry(.34,.022,6,28),
    new T.MeshBasicMaterial({ color:0x6fe3d2, transparent:true, opacity:.55 }));
  ring.rotation.x = Math.PI/2; ring.position.y = -.42; g.add(ring);
  scene.add(g);
  return { obj:g, mark, ring, dia, baseY: g.position.y, cfg };
}
export function animateNPC(n, dt, t, heroPos){
  animateHuman(n.obj, 0, dt, t, false);
  n.mark.position.y = 2.32 + Math.sin(t*2.1 + n.baseY)*.11;
  n.dia.rotation.y += dt*1.3; n.dia.rotation.x += dt*.5;
  n.ring.rotation.z += dt*.55;
  n.ring.material.opacity = .38 + Math.sin(t*2.4)*.16;
  // 缓慢转向主角
  const dx = heroPos.x - n.obj.position.x, dz = heroPos.z - n.obj.position.z;
  if (Math.hypot(dx,dz) < 26){
    const face = Math.atan2(dx,dz);
    let diff = ((face - n.obj.rotation.y + Math.PI*3)%(Math.PI*2))-Math.PI;
    n.obj.rotation.y += diff*Math.min(1,dt*2.2);
  }
}

/* ---------------- 目标光柱 ---------------- */
export function createBeacon(scene){
  const g = new T.Group();
  // 纤细的竖直光束（additive），远看是引导光柱，近看不会“挡住”建筑
  const glowMat = new T.MeshBasicMaterial({ color:0xf3c979, transparent:true, opacity:.10,
    blending:T.AdditiveBlending, depthWrite:false, side:T.DoubleSide });
  const col = new T.Mesh(new T.CylinderGeometry(.18,.55,12,18,1,true), glowMat);
  col.position.y = 6.0; g.add(col);
  // 内层更亮的中心芯
  const coreMat = new T.MeshBasicMaterial({ color:0xffe9b0, transparent:true, opacity:.22,
    blending:T.AdditiveBlending, depthWrite:false, side:T.DoubleSide });
  const core = new T.Mesh(new T.CylinderGeometry(.06,.18,11,12,1,true), coreMat);
  core.position.y = 5.6; g.add(core);
  const disc = new T.Mesh(new T.RingGeometry(1.1,1.9,36),
    new T.MeshBasicMaterial({ color:0xf3c979, transparent:true, opacity:.45, side:T.DoubleSide, depthWrite:false }));
  disc.rotation.x = -Math.PI/2; disc.position.y = .10; g.add(disc);
  const disc2 = new T.Mesh(new T.RingGeometry(.35,.55,28),
    new T.MeshBasicMaterial({ color:0x6fe3d2, transparent:true, opacity:.7, side:T.DoubleSide, depthWrite:false }));
  disc2.rotation.x = -Math.PI/2; disc2.position.y = .12; g.add(disc2);
  const orb = new T.Mesh(new T.OctahedronGeometry(.30,0),
    new T.MeshBasicMaterial({ color:0xffe6ab })); orb.position.y = 2.4; g.add(orb);
  g.visible = false; scene.add(g);
  return {
    obj:g,
    set(pos){ g.position.set(pos[0], groundY(...pos), pos[1]); g.visible = true; },
    hide(){ g.visible = false; },
    update(dt,t){
      disc.rotation.z += dt*.35; disc2.rotation.z -= dt*.6;
      orb.position.y = 2.4 + Math.sin(t*1.8)*.30; orb.rotation.y += dt*1.1;
      glowMat.opacity = .08 + Math.sin(t*1.6)*.035;
      coreMat.opacity = .18 + Math.sin(t*1.6)*.06;
      disc.material.opacity = .36 + Math.sin(t*2.2)*.12;
    }
  };
}

/* ---------------- 脚步涟漪 / 落叶粒子 ---------------- */
export function createFootDust(scene){
  const N = 26, idx = { i:0 };
  const geo = new T.PlaneGeometry(.34,.34);
  const mat = new T.MeshBasicMaterial({ color:0xd8e6cf, transparent:true, opacity:0,
    depthWrite:false, side:T.DoubleSide });
  const im = new T.InstancedMesh(geo, mat, N);
  im.frustumCulled = false; im.instanceMatrix.setUsage(T.DynamicDrawUsage);
  const dummy = new T.Object3D(), life = new Float32Array(N), px=new Float32Array(N), pz=new Float32Array(N);
  dummy.rotation.x = -Math.PI/2;
  for (let i=0;i<N;i++){ dummy.position.set(0,-99,0); dummy.updateMatrix(); im.setMatrixAt(i,dummy.matrix); }
  scene.add(im);
  return {
    burst(x,z){
      const i = idx.i = (idx.i+1)%N;
      px[i]=x+(Math.random()-.5)*.4; pz[i]=z+(Math.random()-.5)*.4; life[i]=1;
    },
    update(dt){
      let any=false;
      for (let i=0;i<N;i++){
        if (life[i] <= 0){ continue; }
        any=true; life[i]-=dt*1.7;
        const k = Math.max(0,life[i]);
        dummy.position.set(px[i], .10+k*.28, pz[i]);
        dummy.scale.setScalar(.4+(1-k)*1.5);
        dummy.rotation.z += dt;
        dummy.updateMatrix(); im.setMatrixAt(i,dummy.matrix);
        if (life[i]<=0){ dummy.position.set(0,-99,0); dummy.updateMatrix(); im.setMatrixAt(i,dummy.matrix); }
      }
      mat.opacity = any ? .34 : 0;
      if (any) im.instanceMatrix.needsUpdate = true;
    }
  };
}
