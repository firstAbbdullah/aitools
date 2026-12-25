// صفوفي › الألعاب: the sounds and celebrations shared by every game.
// The sounds are made in the browser (Web Audio), so there are no sound files; a button on each game turns them off.
(() => {
  const KEY = 'cg-mute';
  let ac = null, muted = localStorage.getItem(KEY) === '1';
  const audio = () => {
    if (!ac) { const A = window.AudioContext || window.webkitAudioContext; if (!A) return null; ac = new A(); }
    if (ac.state === 'suspended') ac.resume();
    return ac;
  };
  function tone(f, at, dur, {type = 'sine', vol = 0.18, to = null, attack = 0.008} = {}) {
    const a = audio(); if (!a) return;
    const t = a.currentTime + at, o = a.createOscillator(), g = a.createGain();
    o.type = type; o.frequency.setValueAtTime(f, t);
    if (to) o.frequency.exponentialRampToValueAtTime(to, t + dur);
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(vol, t + attack); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g).connect(a.destination); o.start(t); o.stop(t + dur + 0.02);
  }
  function noise(at, dur, {vol = 0.12, freq = 2000, to = null, q = 1} = {}) {
    const a = audio(); if (!a) return;
    const t = a.currentTime + at, n = Math.floor(a.sampleRate * dur), buf = a.createBuffer(1, n, a.sampleRate), d = buf.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = Math.random() * 2 - 1;
    const s = a.createBufferSource(), f = a.createBiquadFilter(), g = a.createGain();
    s.buffer = buf; f.type = 'bandpass'; f.Q.value = q; f.frequency.setValueAtTime(freq, t);
    if (to) f.frequency.exponentialRampToValueAtTime(to, t + dur);
    g.gain.setValueAtTime(vol, t); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    s.connect(f).connect(g).connect(a.destination); s.start(t); s.stop(t + dur);
  }
  const SOUNDS = {
    right() { [523, 659, 784, 1047].forEach((f, i) => tone(f, i * 0.075, 0.22, {type: 'triangle', vol: 0.16})); tone(2093, 0.3, 0.3, {vol: 0.05}); },
    wrong() { tone(233, 0, 0.2, {type: 'sawtooth', vol: 0.09, to: 160}); tone(165, 0.2, 0.34, {type: 'sawtooth', vol: 0.09, to: 98}); },
    pop() { tone(720, 0, 0.09, {vol: 0.22, to: 1500}); noise(0, 0.07, {vol: 0.12, freq: 3200}); },
    tick() { tone(1700, 0, 0.025, {type: 'square', vol: 0.035}); },
    key() { tone(880, 0, 0.05, {type: 'triangle', vol: 0.08}); },
    flip() { noise(0, 0.11, {vol: 0.1, freq: 1200, to: 3000, q: 0.7}); },
    count() { tone(523, 0, 0.2, {type: 'square', vol: 0.07}); },
    go() { tone(1047, 0, 0.5, {type: 'square', vol: 0.08}); tone(1568, 0, 0.5, {type: 'triangle', vol: 0.06}); },
    whoosh() { noise(0, 0.55, {vol: 0.16, freq: 400, to: 2600, q: 0.8}); },
    engine() { tone(70, 0, 1.1, {type: 'sawtooth', vol: 0.07, to: 260}); tone(105, 0, 1.1, {type: 'square', vol: 0.03, to: 390}); noise(0, 0.9, {vol: 0.08, freq: 300, to: 1600}); },
    hit() { tone(190, 0, 0.12, {type: 'square', vol: 0.12, to: 60}); noise(0, 0.08, {vol: 0.2, freq: 900}); },
    splash() { noise(0, 0.45, {vol: 0.18, freq: 1500, to: 400, q: 0.6}); tone(400, 0.02, 0.15, {vol: 0.06, to: 900}); },
    step() { tone(330, 0, 0.08, {type: 'triangle', vol: 0.1}); tone(440, 0.09, 0.1, {type: 'triangle', vol: 0.1}); tone(587, 0.19, 0.14, {type: 'triangle', vol: 0.1}); },
    pull() { noise(0, 0.35, {vol: 0.12, freq: 260, to: 120, q: 2}); tone(140, 0, 0.3, {type: 'sawtooth', vol: 0.05, to: 90}); },
    suspense() { [0, 0.35, 0.7, 1.05].forEach(t => tone(196, t, 0.25, {type: 'triangle', vol: 0.08})); tone(98, 0, 1.3, {vol: 0.06}); },
    win() {
      [[523, 0, 0.16], [659, 0.15, 0.16], [784, 0.3, 0.16], [1047, 0.45, 0.42], [784, 0.9, 0.14], [1047, 1.05, 0.7]].forEach(([f, t, d]) => { tone(f, t, d, {type: 'square', vol: 0.06}); tone(f, t, d, {type: 'triangle', vol: 0.12}); });
      [0.45, 1.05].forEach(t => noise(t, 0.4, {vol: 0.06, freq: 6000}));
    },
  };
  const play = name => { if (muted || !SOUNDS[name]) return; try { SOUNDS[name](); } catch (e) { /* no sound on this device */ } };

  const label = () => muted ? '🔇 الصوت مغلق' : '🔊 الصوت';
  const muteBtn = () => `<button type="button" class="btn ghost sm gx-mute" data-mute aria-pressed="${muted}">${label()}</button>`;
  function bindMute(root) {
    (root || document).querySelectorAll('[data-mute]').forEach(b => {
      b.onclick = () => {
        muted = !muted; localStorage.setItem(KEY, muted ? '1' : '0');
        document.querySelectorAll('[data-mute]').forEach(x => { x.textContent = label(); x.setAttribute('aria-pressed', String(muted)); });
        if (!muted) play('key');
      };
    });
  }

  // ---------------------------------------------------------------- confetti on a canvas over the stage
  const COLORS = ['#FF4D6D', '#FFB703', '#06D6A0', '#4D96FF', '#B15CFF', '#FF8A3D', '#ffffff'];
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  function confetti(host, {x = 0.5, y = 0.45, n = 90, power = 1, rain = false} = {}) {
    if (!host || still()) return;
    const r = host.getBoundingClientRect();
    if (!r.width) return;
    const cv = document.createElement('canvas');
    cv.className = 'gx-confetti';
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = r.width * dpr; cv.height = r.height * dpr;
    host.appendChild(cv);
    const g = cv.getContext('2d'); g.scale(dpr, dpr);
    const W = r.width, H = r.height;
    const ps = Array.from({length: n}, () => {
      const a = rain ? Math.PI / 2 + (Math.random() - 0.5) * 0.6 : Math.random() * Math.PI * 2, s = (rain ? 2 : 5 + Math.random() * 9) * power;
      return {x: rain ? Math.random() * W : x * W, y: rain ? -20 - Math.random() * H * 0.6 : y * H, vx: Math.cos(a) * s, vy: rain ? 2 + Math.random() * 3 : Math.sin(a) * s - 5 * power,
        w: 7 + Math.random() * 8, h: 10 + Math.random() * 10, rot: Math.random() * 6, vr: (Math.random() - 0.5) * 0.35, c: COLORS[Math.floor(Math.random() * COLORS.length)], round: Math.random() < 0.3};
    });
    const t0 = performance.now(), life = rain ? 4200 : 2600;
    const step = now => {
      const k = (now - t0) / life;
      g.clearRect(0, 0, W, H);
      ps.forEach(p => {
        p.vy += 0.28; p.vx *= 0.985; p.vy *= 0.985; p.x += p.vx; p.y += p.vy; p.rot += p.vr;
        g.save(); g.globalAlpha = Math.max(0, Math.min(1, (1 - k) * 2)); g.translate(p.x, p.y); g.rotate(p.rot); g.fillStyle = p.c;
        if (p.round) { g.beginPath(); g.arc(0, 0, p.w / 2, 0, 7); g.fill(); } else g.fillRect(-p.w / 2, -p.h / 2, p.w, p.h * Math.abs(Math.cos(p.rot * 2)) + 2);
        g.restore();
      });
      if (k < 1 && cv.isConnected) requestAnimationFrame(step); else cv.remove();
    };
    requestAnimationFrame(step);
  }
  // confetti from an element (the touched answer)
  function burst(el, opts = {}) {
    if (!el) return;
    const host = el.closest('.ct-stage') || document.body, h = host.getBoundingClientRect(), r = el.getBoundingClientRect();
    confetti(host, {x: (r.left + r.width / 2 - h.left) / h.width, y: (r.top + r.height / 2 - h.top) / h.height, n: 46, power: 0.7, ...opts});
  }
  const trophy = () => `<div class="gx-trophy" aria-hidden="true"><svg viewBox="0 0 120 130" width="130" height="140">
    <defs><linearGradient id="gx-gold" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFE58A"/><stop offset=".45" stop-color="#FFC21A"/><stop offset="1" stop-color="#D98A00"/></linearGradient>
    <linearGradient id="gx-base" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7a4bd8"/><stop offset="1" stop-color="#4b2a99"/></linearGradient></defs>
    <path d="M30 18h60v22a30 30 0 0 1-60 0z" fill="url(#gx-gold)"/>
    <path d="M30 24H16a4 4 0 0 0-4 4c0 14 9 24 22 26M90 24h14a4 4 0 0 1 4 4c0 14-9 24-22 26" stroke="#FFC21A" stroke-width="7" fill="none" stroke-linecap="round"/>
    <path d="M52 68h16l3 18H49z" fill="#E7A100"/><rect x="38" y="86" width="44" height="10" rx="3" fill="url(#gx-gold)"/>
    <rect x="30" y="96" width="60" height="22" rx="5" fill="url(#gx-base)"/><rect x="44" y="102" width="32" height="10" rx="2" fill="#FFE58A" opacity=".85"/>
    <path d="M42 24c0 18 4 28 12 34" stroke="#fff" stroke-width="5" opacity=".55" fill="none" stroke-linecap="round"/>
    <path d="M60 28l4 8 9 1-7 6 2 9-8-5-8 5 2-9-7-6 9-1z" fill="#fff" opacity=".9"/></svg>
    <i></i><i></i><i></i><i></i><i></i></div>`;
  function celebrate(host) {
    play('win');
    confetti(host, {n: 160, power: 1.2, y: 0.35});
    setTimeout(() => confetti(host, {rain: true, n: 140}), 500);
  }
  const shake = el => { if (!el) return; el.classList.remove('gx-shake'); void el.offsetWidth; el.classList.add('gx-shake'); };
  // a vivid set of colours for the games (the wheel, the confetti)
  const PALETTE = ['#FF4D6D', '#FFB703', '#06D6A0', '#4D96FF', '#B15CFF', '#FF8A3D', '#12C2E9', '#8AC926'];
  window.GameFX = {play, muteBtn, bindMute, confetti, burst, trophy, celebrate, shake, PALETTE, get muted() { return muted; }};
})();
