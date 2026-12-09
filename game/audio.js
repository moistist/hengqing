/* ============================================================
   程序化环境音 —— 纯 Web Audio 合成，无外部音频文件
   风 / 鸟 / 雨 / 水 / 脚步 / 铃 / UI 提示
   ============================================================ */
export function createAudio(){
  let ctx = null, master = null, windGain = null, rainGain = null, waterGain = null;
  let enabled = true, started = false, rainOn = false, nightOn = false;
  const nodes = [];

  function noiseBuffer(sec = 2){
    const n = Math.floor(ctx.sampleRate*sec), b = ctx.createBuffer(1,n,ctx.sampleRate), d = b.getChannelData(0);
    let last = 0;
    for (let i=0;i<n;i++){ const w = Math.random()*2-1; last = (last + .03*w)/1.03; d[i] = last*3.2; }
    return b;
  }
  function loopNoise(gainNode, filterType, freq, q, vol){
    const src = ctx.createBufferSource(); src.buffer = noiseBuffer(3); src.loop = true;
    const f = ctx.createBiquadFilter(); f.type = filterType; f.frequency.value = freq; f.Q.value = q;
    const g = ctx.createGain(); g.gain.value = vol;
    src.connect(f); f.connect(g); g.connect(gainNode); src.start();
    nodes.push(src); return { f, g };
  }

  function start(){
    if (started) return;
    try {
      ctx = new (window.AudioContext || window.webkitAudioContext)();
      master = ctx.createGain(); master.gain.value = enabled ? .34 : 0; master.connect(ctx.destination);
      windGain = ctx.createGain(); windGain.gain.value = .18; windGain.connect(master);
      rainGain = ctx.createGain(); rainGain.gain.value = 0;    rainGain.connect(master);
      waterGain= ctx.createGain(); waterGain.gain.value = .02;  waterGain.connect(master);
      // 风：低频带通噪声，带缓慢起伏
      const w = loopNoise(windGain,'bandpass', 460, .55, .55);
      const lfo = ctx.createOscillator(), lg = ctx.createGain();
      lfo.frequency.value = .085; lg.gain.value = .19; lfo.connect(lg); lg.connect(w.g.gain); lfo.start(); nodes.push(lfo);
      // 雨：高频噪声
      loopNoise(rainGain,'highpass', 1900, .7, .30);
      // 水：极低通的河流底噪
      loopNoise(waterGain,'lowpass', 210, .4, .22);
      started = true;
    } catch(e){ /* 音频不可用时静默降级，不影响游戏 */ }
  }
  function resume(){ if (ctx && ctx.state === 'suspended') ctx.resume(); }

  function tone(freq, dur, type='sine', vol=.10, slide=0, delay=0){
    if (!started || !enabled) return;
    const o = ctx.createOscillator(), g = ctx.createGain(), t0 = ctx.currentTime+delay;
    o.type = type; o.frequency.setValueAtTime(freq,t0);
    if (slide) o.frequency.exponentialRampToValueAtTime(Math.max(40,freq+slide), t0+dur);
    g.gain.setValueAtTime(0,t0);
    g.gain.linearRampToValueAtTime(vol,t0+Math.min(.02,dur*.2));
    g.gain.exponentialRampToValueAtTime(.0001,t0+dur);
    o.connect(g); g.connect(master); o.start(t0); o.stop(t0+dur+.02);
  }
  const sfx = {
    step(){ if (!enabled||!started) return;
      const b = ctx.createBufferSource(); b.buffer = noiseBuffer(.12);
      const f = ctx.createBiquadFilter(); f.type='lowpass'; f.frequency.value=260;
      const g = ctx.createGain(); const t0=ctx.currentTime;
      g.gain.setValueAtTime(.16,t0); g.gain.exponentialRampToValueAtTime(.0001,t0+.11);
      b.connect(f); f.connect(g); g.connect(master); b.start(t0); b.stop(t0+.13);
    },
    bird(){ tone(1750,.09,'sine',.055,650); tone(2050,.10,'sine',.045,-500,.13); tone(1600,.08,'sine',.04,400,.26); },
    bell(){ tone(523,.9,'sine',.09,-40); tone(784,.85,'sine',.05,-30,.02); tone(1046,.7,'sine',.028,-20,.04); },
    wind(){ tone(320,.6,'sine',.025,120); },
    water(){ tone(680,.22,'sine',.035,-260); tone(520,.26,'sine',.028,-180,.1); },
    chime(){ [880,1108,1318].forEach((f,i)=>tone(f,.42,'sine',.045,0,i*.09)); },
    ui(){ tone(880,.07,'sine',.05,220); },
    choice(){ tone(660,.09,'triangle',.06,180); },
    arrive(){ [523,659,784,1046].forEach((f,i)=>tone(f,.5,'sine',.055,0,i*.11)); },
    end(){ [392,523,659,784,1046].forEach((f,i)=>tone(f,.85,'sine',.05,0,i*.16)); },
    achieve(){ tone(1046,.16,'sine',.07,0); tone(1568,.34,'sine',.055,0,.13); }
  };

  return {
    start, resume, sfx,
    setEnabled(v){ enabled=v; if (master) master.gain.setTargetAtTime(v?.34:0, ctx.currentTime, .1); },
    get enabled(){ return enabled; },
    setRain(v){ rainOn=v; if (rainGain) rainGain.gain.setTargetAtTime(v?.42:0, ctx.currentTime, .6); },
    setNight(v){ nightOn=v; if (waterGain) waterGain.gain.setTargetAtTime(v?.055:.02, ctx.currentTime, .8); },
    setWind(v){ if (windGain) windGain.gain.setTargetAtTime(v?.18:.05, ctx.currentTime, .5); },
    get started(){ return started; }
  };
}
