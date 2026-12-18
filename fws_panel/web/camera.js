// The Camera tab: the cell's network PTZ camera, laid out like the ABB
// panel's Camera tab (one column per camera: a header strip, then stacked
// cards with small green uppercase titles), with pan/tilt/zoom as one more
// card in the same style.
//
// Everything goes through the panel (/api/camera/...), which keeps the
// camera's login on the robot's computer. The picture is pulled one JPEG
// at a time, so it stays close to live on a slow link; a move lasts only
// while its button is held, renewed every RENEW_MS.

const RENEW_MS = 300;
const LEVEL = { viewer: 0, operator: 1, admin: 2, engineer: 3 };

const PAD = [
  ['up-left', '↖', 'Up and left'], ['up', '↑', 'Up'], ['up-right', '↗', 'Up and right'],
  ['left', '←', 'Left'], ['home', '⌂', 'Home view'], ['right', '→', 'Right'],
  ['down-left', '↙', 'Down and left'], ['down', '↓', 'Down'], ['down-right', '↘', 'Down and right'],
];
const KEYS = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right', '+': 'zoom-in', '=': 'zoom-in', '-': 'zoom-out' };

const CSS = `
.cam-cols { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; align-items: start; }
@media (max-width: 1100px) { .cam-cols { grid-template-columns: minmax(0, 1fr); } }
.cam-col { background: var(--cam-col, #f3f5f4); border: 1px solid var(--cam-line, #e3e8e5); border-left: 3px solid #2e9e4f; border-radius: 12px; overflow: hidden; }
.cam-col-head { display: flex; align-items: center; gap: 10px; padding: 12px 16px; background: #fff; border-bottom: 1px solid var(--cam-line, #e3e8e5); }
.cam-col-head b { font-size: 13px; letter-spacing: .06em; text-transform: uppercase; }
.cam-col-head .cam-sub { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 11px; color: #8a948f; }
.cam-dot { width: 9px; height: 9px; border-radius: 50%; background: #c9cfcc; flex: none; }
.cam-dot.ok { background: #2e9e4f; } .cam-dot.bad { background: #e5484d; }
.cam-cards { padding: 12px; display: flex; flex-direction: column; gap: 12px; }
.cam-card { background: #fff; border: 1px solid var(--cam-line, #e3e8e5); border-radius: 14px; padding: 18px 22px; }
.cam-card-title { display: flex; align-items: center; gap: 8px; padding-bottom: 12px; margin-bottom: 14px; border-bottom: 1px solid #eef1ef;
  font-size: 12px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: #217a3c; }
.cam-card-title::before { content: ''; width: 7px; height: 7px; border-radius: 50%; background: #2e9e4f; }
.cam-card-title.warn::before { background: #f2a53a; }
.cam-card-title .cam-right { margin-left: auto; font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 11px; font-weight: 400; letter-spacing: 0; text-transform: none; color: #217a3c; }
.cam-video { position: relative; aspect-ratio: 16 / 9; background: #000; border: 2px solid #1d2420; border-radius: 8px; overflow: hidden; outline-offset: 2px; }
.cam-video:focus-visible { outline: 2px solid #2e9e4f; }
.cam-video img { width: 100%; height: 100%; object-fit: contain; display: block; }
.cam-video:fullscreen { border: 0; border-radius: 0; }
.cam-chips { position: absolute; left: 10px; bottom: 10px; display: flex; gap: 6px; }
.cam-chip { font: 600 11px/1 ui-monospace, Menlo, Consolas, monospace; padding: 5px 10px; border-radius: 999px; border: 1px solid #555; background: rgba(40,40,40,.85); color: #ddd; cursor: pointer; }
.cam-chip.on { background: #1f5a33; border-color: #2e9e4f; color: #b9f0c9; }
.cam-chip:disabled { opacity: .45; cursor: not-allowed; }
.cam-live { position: absolute; right: 10px; bottom: 10px; font: 11px ui-monospace, Menlo, Consolas, monospace; color: #ddd; letter-spacing: .08em; background: rgba(0,0,0,.6); padding: 4px 8px; border-radius: 4px; }
.cam-live.off { color: #e5484d; }
.cam-busy { position: absolute; left: 50%; top: 10px; transform: translateX(-50%); padding: 4px 12px; border-radius: 999px; font-size: 12px; font-weight: 600; color: #fff; background: rgba(46,158,79,.9); pointer-events: none; }
.cam-msg { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: #ddd; font-size: 13px; text-align: center; padding: 20px; }
.cam-ptz { display: flex; gap: 22px; flex-wrap: wrap; align-items: flex-start; }
.cam-pad { display: grid; grid-template-columns: repeat(3, 52px); gap: 6px; }
.cam-pad button, .cam-zoom button { height: 52px; border-radius: 10px; border: 1px solid #d5ddd8; background: #fff; font-size: 20px; cursor: pointer; touch-action: none; user-select: none; }
.cam-pad button:active, .cam-zoom button:active { background: #e6f4ea; border-color: #2e9e4f; }
.cam-pad button.cam-home { font-size: 18px; color: #217a3c; }
.cam-pad button:disabled { opacity: .4; cursor: not-allowed; }
.cam-side { display: flex; flex-direction: column; gap: 12px; min-width: 180px; flex: 1; }
.cam-zoom { display: grid; grid-template-columns: repeat(2, 52px); gap: 6px; }
.cam-side label { font-size: 12px; font-weight: 600; color: #4b5650; display: flex; flex-direction: column; gap: 4px; }
.cam-pill { font-size: 12px; font-weight: 600; padding: 7px 14px; border-radius: 999px; border: 1px solid #d5ddd8; background: #fff; cursor: pointer; }
.cam-pill.primary { background: #e6f4ea; border-color: #8fd0a2; color: #217a3c; }
.cam-note { font-size: 12px; font-style: italic; color: #8a948f; margin: 10px 0 0; }
.cam-mono { font: 12px ui-monospace, Menlo, Consolas, monospace; color: #4b5650; }
.cam-capture { display: grid; grid-template-columns: 160px 1fr; gap: 12px; align-items: start; }
.cam-thumb { width: 160px; aspect-ratio: 16 / 9; background: #a7adaa; border-radius: 4px; object-fit: cover; display: block; }
.cam-btn { display: block; width: 100%; text-align: left; font-size: 13px; font-weight: 600; padding: 9px 14px; border-radius: 6px; border: 1px solid #d5ddd8; background: #fff; cursor: pointer; margin-bottom: 8px; }
.cam-kv { display: grid; grid-template-columns: max-content 1fr; gap: 6px 16px; font-size: 13px; }
.cam-kv dt { color: #8a948f; } .cam-kv dd { margin: 0; }
.cam-err { color: #c4272c; font-size: 12px; margin-top: 8px; }
`;

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function card(title, body, { right = '', warn = false } = {}) {
  return `<div class="cam-card"><div class="cam-card-title${warn ? ' warn' : ''}">${esc(title)}${right ? `<span class="cam-right">${right}</span>` : ''}</div>${body}</div>`;
}

/**
 * Fills the Camera tab. `api` is the panel's Api (its sign-in token is
 * api.apiKey). Returns a function the tab calls on later visits.
 */
export async function cameraTab(root, api) {
  if (!document.getElementById('cam-css')) {
    const st = document.createElement('style');
    st.id = 'cam-css';
    st.textContent = CSS;
    document.head.append(st);
  }
  const info = await api.get('/api/camera');
  if (!info || !info.configured) {
    root.insertAdjacentHTML('beforeend', `<div class="cam-cols"><div class="cam-col"><div class="cam-cards">
      ${card('Camera', '<p class="cam-note" style="margin:0">No camera is set up for this panel yet. An engineer sets it with <code>fws-panel serve --camera-file</code>.</p>', { warn: true })}
      </div></div></div>`);
    return null;
  }
  let role = 'viewer';
  try { role = (await api.get('/api/me')).role; } catch { /* treat as viewer */ }
  const canMove = (LEVEL[role] ?? 0) >= LEVEL.operator;
  const canSetHome = (LEVEL[role] ?? 0) >= LEVEL.admin;

  const wrap = document.createElement('div');
  wrap.className = 'cam-cols';
  wrap.innerHTML = `<div class="cam-col">
    <div class="cam-col-head"><span class="cam-dot" data-r="dot"></span><b>${esc(info.name)}</b><span class="cam-sub">PTZ · network camera</span></div>
    <div class="cam-cards">
      ${card('Live stream', `
        <div class="cam-video" data-r="video" tabindex="${canMove ? 0 : -1}" aria-label="${esc(info.name)}${canMove ? ': arrow keys pan and tilt, + and − zoom' : ''}">
          <img data-r="img" alt="Live picture from ${esc(info.name)}">
          <div class="cam-msg" data-r="msg">Connecting…</div>
          <span class="cam-busy" data-r="busy" hidden></span>
          <div class="cam-chips">
            <button class="cam-chip on" data-q="sd" title="640×360 from the camera, light on the network">SD</button>
            <button class="cam-chip" data-q="hd" ${info.hd ? '' : 'disabled'} title="${info.hd ? '1280×720 from the camera\'s video stream' : 'HD needs ffmpeg on the robot\'s computer'}">HD</button>
            ${document.fullscreenEnabled ? '<button class="cam-chip" data-r="full" title="Full screen">⛶</button>' : ''}
          </div>
          <span class="cam-live" data-r="live">LIVE</span>
        </div>`, { right: '<span data-r="fps">— fps</span>' })}
      ${card('Pan · Tilt · Zoom', canMove ? `
        <div class="cam-ptz">
          <div class="cam-pad" role="group" aria-label="Pan and tilt">
            ${PAD.map(([m, l, t]) => `<button data-m="${m}" title="${t}" aria-label="${t}" class="${m === 'home' ? 'cam-home' : ''}" ${m === 'home' && !info.home ? 'disabled' : ''}>${l}</button>`).join('')}
          </div>
          <div class="cam-side">
            <div class="cam-zoom" role="group" aria-label="Zoom">
              <button data-m="zoom-in" title="Zoom in" aria-label="Zoom in">＋</button>
              <button data-m="zoom-out" title="Zoom out" aria-label="Zoom out">－</button>
            </div>
            <label>Speed <span data-r="speedv">4</span><input type="range" min="1" max="9" value="4" data-r="speed"></label>
            <div class="cam-mono" data-r="pos">Pan —° · Tilt —°</div>
            ${canSetHome ? '<div><button class="cam-pill primary" data-r="sethome">Make this view Home</button></div>' : ''}
          </div>
        </div>
        <p class="cam-note">Hold a button to move; it stops when you let go. Arrow keys work too after clicking the picture.${info.home ? '' : ' No Home view yet.'}</p>`
        : `<div class="cam-mono" data-r="pos">Pan —° · Tilt —°</div><p class="cam-note">Your role can watch this camera but not move it.</p>`)}
      ${card('Capture', `
        <div class="cam-capture">
          <img class="cam-thumb" data-r="thumb" alt="Last snapshot" hidden><div class="cam-thumb" data-r="thumb0"></div>
          <div><button class="cam-btn" data-r="snap">Snapshot — current picture</button>
          <p class="cam-note" style="margin-top:0">Saves the picture on screen as a JPEG on this device.</p></div>
        </div>`)}
      ${card('Service', `
        <dl class="cam-kv">
          <dt>Link</dt><dd data-r="link">connecting…</dd>
          <dt>Picture</dt><dd data-r="src">SD, camera snapshots</dd>
          <dt>Home</dt><dd data-r="home">${info.home ? 'set' : 'not set'}</dd>
        </dl>
        <div class="cam-err" data-r="err" hidden></div>`, { warn: true })}
    </div></div>`;
  root.append(wrap);
  const $ = (r) => wrap.querySelector(`[data-r="${r}"]`);
  const fail = (m) => { const e = $('err'); e.textContent = m; e.hidden = !m; };

  const headers = () => (api.apiKey ? { 'X-API-Key': api.apiKey } : {});
  let quality = 'sd';
  let active = true;     // the tab is showing
  let lastUrl = null;
  let lastBlob = null;
  let seq = 0;
  const times = [];
  let loopId = 0;

  const setLink = (ok, text) => {
    $('dot').className = `cam-dot ${ok ? 'ok' : 'bad'}`;
    $('link').textContent = text;
    $('live').classList.toggle('off', !ok);
    $('live').textContent = ok ? 'LIVE' : 'NO SIGNAL';
  };

  // One frame at a time while the tab shows: each request waits for the last.
  async function loop(id) {
    let failures = 0;
    while (active && id === loopId) {
      if (document.hidden) { await new Promise((r) => setTimeout(r, 500)); continue; }
      try {
        const q = quality === 'hd' ? `quality=hd&after=${seq}` : 'quality=sd';
        const res = await fetch(`/api/camera/frame?${q}`, { headers: headers(), cache: 'no-store' });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || `HTTP ${res.status}`);
        }
        seq = Number(res.headers.get('x-frame-seq')) || seq;
        const blob = await res.blob();
        if (id !== loopId) return;
        const url = URL.createObjectURL(blob);
        $('img').src = url;
        if (lastUrl) URL.revokeObjectURL(lastUrl);
        lastUrl = url;
        lastBlob = blob;
        $('msg').hidden = true;
        failures = 0;
        setLink(true, 'picture coming through');
        const now = performance.now();
        times.push(now);
        while (times.length && now - times[0] > 3000) times.shift();
        $('fps').textContent = times.length > 1 ? `${((times.length - 1) / ((now - times[0]) / 1000)).toFixed(1)} fps` : '— fps';
        if (quality === 'sd') await new Promise((r) => setTimeout(r, 150));
      } catch (e) {
        failures++;
        setLink(false, e.message);
        $('msg').hidden = false;
        $('msg').textContent = `No picture: ${e.message}`;
        await new Promise((r) => setTimeout(r, Math.min(5000, 500 * failures)));
      }
    }
  }
  const restart = () => { loopId++; times.length = 0; seq = 0; void loop(loopId); };

  for (const b of wrap.querySelectorAll('[data-q]')) {
    b.onclick = () => {
      quality = b.dataset.q;
      for (const x of wrap.querySelectorAll('[data-q]')) x.classList.toggle('on', x === b);
      $('src').textContent = quality === 'hd' ? 'HD, the camera\'s video stream' : 'SD, camera snapshots';
      restart();
    };
  }
  if ($('full')) $('full').onclick = () => void $('video').requestFullscreen?.();

  // ---------------------------------------------------------- position
  const showPos = async () => {
    try {
      const p = await api.get('/api/camera/position');
      $('pos').textContent = `Pan ${p.pan.toFixed(0)}° · Tilt ${p.tilt.toFixed(0)}°`;
    } catch { /* the link line shows camera trouble */ }
  };
  const posTimer = setInterval(() => { if (active && !document.hidden) void showPos(); }, 3000);
  void showPos();

  // ---------------------------------------------------------- moving
  if (canMove) {
    let timer = null;
    let current = null;
    let hold = '';
    const speed = () => Number($('speed').value);
    $('speed').oninput = () => { $('speedv').textContent = $('speed').value; };
    const send = (body) => api.post('/api/camera/ptz', body);
    const busy = (t) => { $('busy').textContent = t || ''; $('busy').hidden = !t; };
    const start = (m) => {
      if (current === m) return;
      stop();
      current = m;
      hold = Math.random().toString(36).slice(2, 12);
      const h = hold;
      busy('Moving…');
      fail('');
      const tick = () => send({ action: 'move', direction: m, speed: speed(), hold: h }).catch((e) => { fail(e.message); stop(); });
      tick();
      timer = setInterval(tick, RENEW_MS);
    };
    const stop = () => {
      if (!current) return;
      clearInterval(timer);
      timer = null;
      current = null;
      busy('');
      send({ action: 'stop', hold }).catch((e) => fail(e.message));
      setTimeout(showPos, 600);
    };
    for (const b of wrap.querySelectorAll('[data-m]')) {
      const m = b.dataset.m;
      if (m === 'home') {
        b.onclick = async () => {
          fail('');
          busy('Going Home…');
          try { await send({ action: 'home' }); } catch (e) { fail(e.message); }
          setTimeout(() => { busy(''); void showPos(); }, 2500);
        };
        continue;
      }
      b.onpointerdown = (e) => { b.setPointerCapture(e.pointerId); start(m); };
      b.onpointerup = stop;
      b.onpointercancel = stop;
      b.onlostpointercapture = stop;
      b.oncontextmenu = (e) => e.preventDefault();
    }
    $('video').onkeydown = (e) => { const m = KEYS[e.key]; if (m) { e.preventDefault(); start(m); } };
    $('video').onkeyup = (e) => { if (KEYS[e.key]) stop(); };
    $('video').onblur = stop;
    window.addEventListener('blur', stop);
    if ($('sethome')) {
      $('sethome').onclick = async () => {
        fail('');
        try {
          const r = await send({ action: 'set-home' });
          $('home').textContent = `pan ${r.home.pan}°, tilt ${r.home.tilt}°`;
          const hb = wrap.querySelector('[data-m="home"]');
          if (hb) hb.disabled = false;
        } catch (e) { fail(e.message); }
      };
    }
  }

  // ---------------------------------------------------------- capture
  $('snap').onclick = () => {
    if (!lastBlob) return fail('No picture yet to save.');
    const url = URL.createObjectURL(lastBlob);
    $('thumb').src = url;
    $('thumb').hidden = false;
    $('thumb0').hidden = true;
    const a = document.createElement('a');
    const t = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
    a.href = url;
    a.download = `${info.name.replace(/[^\w-]+/g, '-').toLowerCase()}-${t}.jpg`;
    a.click();
  };

  // Stop pulling pictures while another tab is shown, start again on return.
  const section = root.closest('section') || root;
  new MutationObserver(() => {
    const showing = !section.hidden;
    if (showing && !active) { active = true; restart(); void showPos(); }
    if (!showing) active = false;
  }).observe(section, { attributes: true, attributeFilter: ['hidden'] });
  window.addEventListener('pagehide', () => { active = false; clearInterval(posTimer); });

  restart();
  return () => { if (!active) { active = true; restart(); } };
}
