// Robot panel: the ABB paint cell panel's layout, for a Fairino cell.
//
// The same tabs in the same order as every other robot panel (layout.js).
// A tab or a feature this robot does not have stays in its place, greyed,
// and says why. The content reuses the console's own components (sander,
// I/O, teach, path recording, programs, faults), so every command keeps the
// gateway's guards: the control lease, confirmations, and a Stop that needs
// no control at all.

import { Api, ApiError, Lease } from '../js/api.js';
import { Events, Stream } from '../js/stream.js';
import { PANELS } from '../js/panels.js';
import { TEACH_PANELS } from '../js/teach.js';
import { sanderCard } from '../js/sander.js';
import { sequenceCard } from '../js/release.js';
import { block, confirmGateway, dialog, esc } from '../js/ui.js';
import { ABB_NAMES, SLOTS, UNAVAILABLE } from './layout.js';

const $ = (id) => document.getElementById(id);
const api = new Api('');
const lease = new Lease(api, { clientId: `panel-${Math.random().toString(36).slice(2, 8)}` });
const stream = new Stream(api.wsOrigin, () => api.apiKey);
const events = new Events(api.wsOrigin, () => api.apiKey);

try { api.apiKey = localStorage.getItem('fws-api-key') || null; } catch { /* private mode */ }

let readOnly = false;
let frame = null;
let robotInfo = null;
const activity = [];

/* ------------------------------------------------------------ feedback */

function toast(msg, kind = '', sticky = false) {
  const host = $('toasts');
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = msg;
  el.onclick = () => el.remove();
  host.append(el);
  while (host.childElementCount > 5) host.firstElementChild.remove();
  if (!sticky) setTimeout(() => el.remove(), 6000);
}

function log(msg, kind = '') {
  activity.unshift({ t: new Date(), msg, kind });
  activity.length = Math.min(activity.length, 200);
  const el = $('log');
  if (!el) return;
  const line = document.createElement('div');
  const t = document.createElement('time');
  t.textContent = new Date().toLocaleTimeString();
  const body = document.createElement('span');
  body.className = kind;
  body.textContent = msg;
  line.append(t, body);
  el.prepend(line);
  while (el.childElementCount > 200) el.lastElementChild.remove();
}

const say = (e) => {
  const d = e && e.body && e.body.detail;
  if (d && typeof d === 'object' && d.message) return d.message;
  return (e && e.message) || String(e);
};

/** Run one command; never let a failure pass silently. */
async function run(label, fn) {
  try {
    const out = await fn();
    log(label, 'ok');
    return out;
  } catch (e) {
    log(`failed: ${label} — ${say(e)}`, e instanceof ApiError && e.isLocked ? 'warn' : 'err');
    toast(`${label} failed: ${say(e)}`, 'err');
    return null;
  }
}

/* ------------------------------------------------------------ controls gate */

// A command button carries data-cmd. Without the lease every command is
// refused, so such buttons are greyed until control is held, and stay greyed
// while a component marks them data-blocked with its reason.
function syncControls() {
  const ready = !readOnly && lease.held;
  for (const b of document.querySelectorAll('[data-cmd]')) {
    b.disabled = !ready || b.dataset.blocked === '1';
  }
  $('rp-stop').disabled = readOnly;
  $('btn-stop-m').disabled = readOnly;
  $('btn-lease').disabled = readOnly;
  $('btn-lease').textContent = lease.held ? 'Release control' : 'Take control';
}
document.addEventListener('fws-sync', syncControls);

lease.onChange = (state, info) => {
  const badge = $('ctl-badge');
  badge.classList.remove('held', 'lost');
  if (state === 'held') {
    $('ctl-title').textContent = 'In control';
    badge.textContent = 'this panel';
    badge.classList.add('held');
  } else if (state === 'lost') {
    $('ctl-title').textContent = 'Control lost';
    badge.textContent = 'lost';
    badge.classList.add('lost');
    const msg = info && info.pageSlept
      ? `This page was not running for ${Math.round(info.silentFor)} s, so control ran out and the gateway stopped the arm. Take control again to continue.`
      : 'Control lease lost. The gateway stops motion when a lease lapses. Take control again to continue.';
    toast(msg, 'err', true);
    log(msg, 'err');
  } else {
    $('ctl-title').textContent = 'Observing';
    badge.textContent = 'no control';
  }
  syncControls();
};

$('btn-lease').onclick = () => (lease.held
  ? run('released control', () => lease.release())
  : run('took control', () => lease.acquire()));

async function doStop() {
  // Program stop first, then motion stop: both are open to everybody and
  // the gateway switches the sander off with every stop.
  await run('stop program', () => api.post('/api/v1/execution/stop', {}));
  await run('stop motion', () => api.stop());
}
$('rp-stop').onclick = doStop;
$('btn-stop-m').onclick = doStop;
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !document.querySelector('dialog[open]')) doStop();
});

$('fault-reset').onclick = () => run('reset faults', () => api.resetErrors());

$('btn-key').onclick = async () => {
  const next = await dialog({
    title: 'API key',
    body: '<p>Sent as <code>X-API-Key</code> on every request, when the gateway '
      + 'asks for one. Stored in this browser only; the FWS console on the same '
      + 'robot uses the same key. Clear the field to remove it.</p>',
    input: { value: api.apiKey || '', placeholder: 'paste key', type: 'password' },
    confirmLabel: 'Save',
  });
  if (next === false) return;
  try {
    if (next) localStorage.setItem('fws-api-key', next);
    else localStorage.removeItem('fws-api-key');
  } catch { /* ignore */ }
  location.reload();
};

$('btn-menu').onclick = () => $('sidebar').classList.toggle('open');

/* ------------------------------------------------------------ live state */

const PROGRAM = { 1: 'stopped', 2: 'running', 3: 'paused' };

function linkState() {
  const s = stream.status;
  const dot = $('link-dot');
  dot.className = `rp-dot ${s === 'live' ? 'ok' : s === 'offline' ? 'bad' : 'warn'}`;
  $('link-text').textContent = {
    live: 'Robot connected',
    stale: 'Telemetry stale',
    'no-robot': 'Robot link down',
    'robot-stale': 'Robot data old',
    offline: 'Gateway offline',
  }[s] || s;
  document.body.dataset.stream = s;
  paintLive();
}
stream.onStatus = linkState;

stream.onFrame = (f) => {
  frame = f;
  document.dispatchEvent(new CustomEvent('fws-frame', { detail: f }));
  const faulted = (f.error_main || 0) !== 0;
  $('fault-banner').hidden = !faulted;
  if (faulted) {
    $('fault-text').innerHTML = `<b>Controller fault.</b> main ${esc(f.error_main)}, sub ${esc(f.error_sub)}. See Robot Engineering for the code.`;
  }
  if (!paintLive.queued) {
    paintLive.queued = true;
    requestAnimationFrame(() => { paintLive.queued = false; paintLive(); });
  }
};

events.onEvent = (e) => {
  if (!e || !e.kind) return;
  if (/watchdog|stop|fault|alarm/i.test(e.kind)) log(`event: ${e.kind}${e.message ? ` — ${e.message}` : ''}`, 'warn');
};

const fmt = (v, d = 1) => (typeof v === 'number' && Number.isFinite(v) ? v.toFixed(d) : '—');

/** Everything that reads the live frame repaints here. Values are shown
 *  only while the data is live; otherwise they read as unknown. */
function paintLive() {
  const live = stream.status === 'live';
  const f = live ? frame : null;
  for (const el of document.querySelectorAll('[data-live]')) {
    const key = el.dataset.live;
    let v = '—';
    let level = '';
    if (key === 'link') { v = live ? 'Connected' : $('link-text').textContent; level = live ? 'ok' : 'bad'; }
    else if (!f) { v = 'unknown'; level = 'warn'; }
    else if (key === 'program') {
      v = PROGRAM[f.program_state] || 'unknown';
      level = v === 'running' ? 'ok' : v === 'paused' ? 'warn' : '';
    } else if (key === 'fault') {
      const bad = (f.error_main || 0) !== 0;
      v = bad ? `${f.error_main} / ${f.error_sub}` : 'none';
      level = bad ? 'bad' : 'ok';
    } else if (key === 'force') {
      const fz = Array.isArray(f.force) ? f.force[2] : null;
      v = fz === null ? '—' : `${fmt(fz)} N`;
    } else if (key === 'tcp') {
      v = Array.isArray(f.tcp) ? f.tcp.slice(0, 3).map((x) => fmt(x)).join(', ') : '—';
    } else if (key === 'age') {
      v = typeof f.age_s === 'number' ? `${Math.round(f.age_s * 1000)} ms` : '—';
    } else if (key === 'control') {
      v = lease.held ? 'This panel' : 'Observing';
      level = lease.held ? 'ok' : '';
    }
    const valueEl = el.querySelector('.v') || el;
    valueEl.textContent = v;
    if (el.classList.contains('rp-tile')) {
      el.classList.remove('ok', 'warn', 'bad');
      if (level) el.classList.add(level);
    }
  }
  const jt = $('mon-joints');
  if (jt) {
    const j = f && Array.isArray(f.joints) ? f.joints : null;
    const lim = f && Array.isArray(f.limits) ? f.limits : null;
    jt.innerHTML = [0, 1, 2, 3, 4, 5].map((i) => `<tr><td>J${i + 1}</td>
      <td>${j ? fmt(j[i], 2) : '—'}°</td>
      <td class="dim">${lim && lim[i] ? `${fmt(lim[i][0], 0)} … ${fmt(lim[i][1], 0)}` : '—'}</td></tr>`).join('');
  }
  const tt = $('mon-tcp');
  if (tt) {
    const p = f && Array.isArray(f.tcp) ? f.tcp : null;
    const fz = f && Array.isArray(f.force) ? f.force : null;
    tt.innerHTML = ['X', 'Y', 'Z', 'RX', 'RY', 'RZ'].map((n, i) => `<tr><td>${n}</td>
      <td>${p ? fmt(p[i], i < 3 ? 1 : 2) : '—'}${i < 3 ? ' mm' : '°'}</td>
      <td>${fz ? fmt(fz[i], 1) : '—'} ${i < 3 ? 'N' : 'Nm'}</td></tr>`).join('');
  }
}

/* ------------------------------------------------------------ helpers */

const tile = (key, label, sub = '') => `<div class="rp-tile" data-live="${key}">
  <div class="k">${esc(label)}</div><div class="v">—</div>${sub ? `<div class="s">${esc(sub)}</div>` : ''}</div>`;

const cardHtml = (title, body, id = '') => `<div class="rp-card"${id ? ` id="${id}"` : ''}>
  <div class="rp-card-title">${esc(title)}</div>${body}</div>`;

/** A feature this robot does not have, shown in place and greyed. */
const greyed = (title, why, sample) => `<div class="rp-card">
  <div class="rp-card-title">${esc(title)} <span class="tag">not on this robot</span></div>
  <div class="rp-greyed-note"><svg viewBox="0 0 24 24"><use href="#rpi-na"/></svg><span>${esc(why)}</span></div>
  <div class="rp-greyed" aria-hidden="true">${sample}</div></div>`;

const titleHtml = (id, label) => `<div class="rp-page-title"><h1>${esc(label)}</h1>${
  ABB_NAMES[id] !== label ? `<span class="rp-same">In the same place as ${esc(ABB_NAMES[id])} on the ABB panel</span>` : ''}</div>`;

function readinessList(r) {
  const items = (r && r.items) || [];
  return `<ul class="rp-list">${items.map((it) => `<li>
    <span class="tag ${it.state === 'ok' || it.state === 'met' ? 'ok' : it.state === 'blocked' ? 'warn' : ''}">${esc(it.state)}</span>
    <span class="grow">${esc(it.title)}<div class="sub">${esc(it.detail || '')}</div></span></li>`).join('')
    || '<li class="sub">Nothing reported.</li>'}</ul>
    <div class="small faint" style="margin-top:8px">${esc((r && r.means) || '')}</div>`;
}

const kv = (rows) => `<dl class="kv">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v ?? '—')}</dd>`).join('')}</dl>`;

/** The sander card hides itself until the gateway says a sander is set up.
 *  In the panel its place stays visible, greyed, so the layout never shifts. */
function sanderWithPlaceholder(host) {
  const card = sanderCard(host, api, log, toast);
  const ph = document.createElement('div');
  ph.innerHTML = greyed('Sander', 'No sander is set up in the gateway on this robot, so it cannot be started from here.',
    '<div class="field-row"><label>Speed</label><select><option>—</option></select><button class="btn">Start</button><button class="btn">Stop</button></div>');
  const placeholder = ph.firstElementChild;
  host.after(placeholder);
  const follow = () => { placeholder.hidden = !host.hidden; };
  new MutationObserver(follow).observe(host, { attributes: true, attributeFilter: ['hidden'] });
  follow();
  return card;
}

/* ------------------------------------------------------------ tabs */

// Each builder fills its tab on first visit and may return a refresh
// function, called on later visits.
const BUILD = {
  async home(root) {
    root.innerHTML += `
      <div class="rp-g1 rp-card"><div class="rp-card-title">Cell status</div>
        <div class="rp-tiles">
          ${tile('link', 'Robot link')}${tile('program', 'Program')}${tile('fault', 'Fault')}
          ${tile('control', 'Control')}${tile('force', 'Force Z')}${tile('age', 'Data age')}
        </div></div>
      <div class="rp-g2">
        ${cardHtml('Sanding readiness', '<div id="home-ready">loading…</div>')}
        ${cardHtml('Robot', '<div id="home-robot">loading…</div>')}
      </div>
      ${cardHtml('How it works', `<div class="rp-steps">
        <div class="rp-step"><b>1. Set up</b><p>Tool, frames, sander and recipe.</p><button class="rp-link" data-go="paint">Go to Sanding Setup →</button></div>
        <div class="rp-step"><b>2. Teach</b><p>Jog or hand-guide the arm and record the path.</p><button class="rp-link" data-go="teach">Go to Jog / Teach →</button></div>
        <div class="rp-step"><b>3. Run</b><p>Start the sander and run or replay the job.</p><button class="rp-link" data-go="operation">Go to Operation →</button></div>
        <div class="rp-step"><b>4. Check</b><p>Watch the arm, faults and the history.</p><button class="rp-link" data-go="status">Go to Monitor →</button></div>
      </div>`)}`;
    const refresh = async () => {
      try { $('home-ready').innerHTML = readinessList(await api.get('/api/v1/sanding/readiness')); }
      catch (e) { $('home-ready').textContent = say(e); }
      const r = robotInfo;
      $('home-robot').innerHTML = r
        ? kv([['Model', r.model], ['Controller software', r.software], ['Axes', r.axes]])
        : 'No controller answer yet.';
    };
    await refresh();
    return refresh;
  },

  async operation(root) {
    root.innerHTML += `
      <div class="rp-g2">
        <div class="panel" id="op-sander"></div>
        ${cardHtml('Program', `
          <div id="op-exec">loading…</div>
          <div class="field-row" style="flex-wrap:wrap">
            <button class="btn btn-primary" id="op-run" data-cmd="1">Run</button>
            <button class="btn" id="op-pause" data-cmd="1">Pause</button>
            <button class="btn" id="op-resume" data-cmd="1">Resume</button>
            <button class="btn btn-danger" id="op-stop">Stop program</button>
          </div>
          <div class="small faint">Run asks the gateway, which asks you to confirm. The controller ignores program starts in manual mode.</div>`)}
      </div>
      ${cardHtml('Record and replay', `<p class="small dim" style="margin:0 0 10px">Hand-guided paths are recorded and replayed in Jog / Teach.</p>
        <button class="btn btn-sm" data-go="teach">Open Jog / Teach</button>`)}`;
    const sander = sanderWithPlaceholder(root.querySelector('#op-sander'));
    const show = async () => {
      try {
        const x = await api.get('/api/v1/execution');
        $('op-exec').innerHTML = kv([['State', x.state ?? 'unknown'], ['Loaded', x.loaded || '—'], ['Line', x.current_line ?? '—']]);
        const s = x.state;
        const known = ['running', 'paused', 'stopped'].includes(s);
        const changed = [
          block($('op-run'), s === 'running' || s === 'paused' ? `A program is already ${s}.`
            : s === 'stopped' && !x.loaded ? 'No program is loaded on the controller.' : ''),
          block($('op-pause'), known && s !== 'running' ? 'No program is running.' : ''),
          block($('op-resume'), known && s !== 'paused' ? 'No program is paused.' : ''),
        ].some(Boolean);
        if (changed) syncControls();
      } catch (e) { $('op-exec').textContent = say(e); }
    };
    const exec = (label, path) => async () => {
      try {
        await api.post(path, {});
        log(label, 'ok');
      } catch (e) {
        if (label === 'run' && e instanceof ApiError && e.status === 400
            && await confirmGateway(e.message, { title: 'Run the loaded program?', confirmLabel: 'Clear — run it' })) {
          await run('run (confirmed)', () => api.post(path, { confirm: true }));
        } else {
          log(`failed: ${label} — ${say(e)}`, 'err');
          toast(`${label}: ${say(e)}`, 'err');
        }
      }
      show();
    };
    $('op-run').onclick = exec('run', '/api/v1/execution/run');
    $('op-pause').onclick = exec('pause', '/api/v1/execution/pause');
    $('op-resume').onclick = exec('resume', '/api/v1/execution/resume');
    $('op-stop').onclick = exec('stop', '/api/v1/execution/stop');
    setInterval(() => { if (!root.hidden && !document.hidden) show(); }, 2000);
    await show();
    return () => { show(); if (sander && sander.refresh) sander.refresh(); };
  },

  async status(root) {
    root.innerHTML += `
      <div class="rp-g1 rp-card"><div class="rp-card-title">Robot status</div>
        <div class="rp-tiles">${tile('link', 'Robot link')}${tile('program', 'Program')}${tile('fault', 'Fault')}${tile('control', 'Control')}${tile('age', 'Data age')}</div></div>
      <div class="rp-g2">
        ${cardHtml('Axis positions', '<table><thead><tr><th>Axis</th><th>Angle</th><th>Limits</th></tr></thead><tbody id="mon-joints"></tbody></table>')}
        ${cardHtml('Position (TCP) and force', '<table><thead><tr><th></th><th>Pose</th><th>Force</th></tr></thead><tbody id="mon-tcp"></tbody></table>')}
      </div>
      <div class="rp-g2">
        ${cardHtml('Gateway health', '<div id="mon-health">loading…</div>')}
        ${cardHtml('Activity log', '<div id="log"></div>')}
      </div>`;
    for (const a of activity.slice().reverse()) {
      const line = document.createElement('div');
      line.innerHTML = `<time>${esc(a.t.toLocaleTimeString())}</time><span class="${esc(a.kind)}">${esc(a.msg)}</span>`;
      $('log').prepend(line);
    }
    const refresh = async () => {
      try {
        const h = await api.health();
        const warns = h.warnings || [];
        $('mon-health').innerHTML = `<div style="margin-bottom:8px"><span class="tag ${warns.length ? 'warn' : 'ok'}">${warns.length ? `${warns.length} warning${warns.length > 1 ? 's' : ''}` : 'no warnings'}</span></div>
          <ul class="rp-list">${warns.map((w) => `<li><span class="grow">${esc(typeof w === 'string' ? w : w.message || JSON.stringify(w))}</span></li>`).join('')}</ul>`;
      } catch (e) { $('mon-health').textContent = say(e); }
    };
    paintLive();
    await refresh();
    return refresh;
  },

  async reports(root) {
    root.innerHTML += `
      <div class="rp-g2">
        ${cardHtml('Alarms, last 30 days', '<div id="rep-alarms">loading…</div>')}
        ${greyed('Production report', 'This robot does not count parts or working time yet, so there are no daily production figures or PDF report as on the ABB cell.',
          '<div class="rp-tiles"><div class="rp-tile"><div class="k">Parts sanded</div><div class="v">0</div></div><div class="rp-tile"><div class="k">Utilization</div><div class="v">0%</div></div><div class="rp-tile"><div class="k">Parts / hour</div><div class="v">0</div></div></div>')}
      </div>
      <div id="rep-audit"></div>`;
    const refresh = async () => {
      try {
        const s = await api.get('/api/v1/alarms/summary');
        const codes = s.codes || [];
        $('rep-alarms').innerHTML = codes.length
          ? `<table><thead><tr><th>Code</th><th>Count</th><th>Standing time</th></tr></thead><tbody>${codes.map((c) => `<tr>
              <td>${esc(c.code ?? c.main ?? '')} ${esc(c.description || '')}</td><td>${esc(c.count)}</td>
              <td>${esc(Math.round((c.total_duration_s || 0) / 60))} min</td></tr>`).join('')}</tbody></table>`
          : `<span class="tag ok">no alarms</span> <span class="small dim">${esc(s.total ?? 0)} in ${esc(s.days ?? 30)} days</span>`;
      } catch (e) { $('rep-alarms').textContent = say(e); }
    };
    await PANELS.audit(root.querySelector('#rep-audit'), api, log, toast);
    await refresh();
    return () => { refresh(); if (PANELS.audit.refresh) PANELS.audit.refresh(); };
  },

  async controls(root) {
    root.innerHTML += `
      <div class="rp-g2">
        ${cardHtml('System state', `
          <div class="field-row"><label>Arm power</label><span class="spacer"></span>
            <button class="btn" id="mc-on" data-cmd="1">Enable</button>
            <button class="btn" id="mc-off" data-cmd="1">Disable</button></div>
          <div class="field-row"><label>Mode</label><b id="mc-mode">—</b><span class="spacer"></span>
            <button class="btn" id="mc-auto" data-cmd="1">Auto</button>
            <button class="btn" id="mc-manual" data-cmd="1">Manual</button></div>
          <div class="field-row"><label>Faults</label><span class="spacer"></span>
            <button class="btn" id="mc-reset" data-cmd="1">Reset faults</button></div>
          <div class="small faint" id="mc-note">The gateway does not report arm power; the pendant shows it.</div>`)}
        <div class="panel" id="mc-sander"></div>
      </div>
      <div id="mc-io"></div>`;
    const loadMode = async () => {
      try {
        const m = await api.mode();
        $('mc-mode').textContent = m.mode ? m.mode : `unknown${m.reported ? ` (status frame says ${m.reported})` : ''}`;
      } catch (e) { $('mc-mode').textContent = say(e); }
    };
    $('mc-on').onclick = () => run('enabled arm', () => api.enable(true)).then(loadMode);
    $('mc-off').onclick = () => run('disabled arm', () => api.enable(false)).then(loadMode);
    $('mc-auto').onclick = () => run('switched to AUTO mode', () => api.setMode('auto')).then(loadMode);
    $('mc-manual').onclick = () => run('switched to MANUAL mode', () => api.setMode('manual')).then(loadMode);
    $('mc-reset').onclick = () => run('reset faults', () => api.resetErrors());
    sanderWithPlaceholder(root.querySelector('#mc-sander'));
    await PANELS.io(root.querySelector('#mc-io'), api, log, toast);
    await loadMode();
    return loadMode;
  },

  async control(root) {
    root.innerHTML += `
      <div class="rp-g2">
        ${cardHtml('Robot global speed', `
          <div id="cc-speed">loading…</div>
          <div class="field-row">
            <label for="cc-speed-in">Set to</label>
            <input id="cc-speed-in" type="number" min="1" max="100" step="1" style="width:90px"> %
            <button class="btn btn-primary" id="cc-speed-set" data-cmd="1">Set</button>
          </div>
          <div class="small faint">Program and replay speeds are a share of this value. The pendant can change it without the gateway seeing it.</div>`)}
        ${cardHtml('Go-to and release rules', '<div id="cc-policy">loading…</div>')}
      </div>
      <div class="rp-g2">
        ${cardHtml('Sanding disc', '<div id="cc-disc">loading…</div>')}
        ${greyed('Corner and keep-wet tuning', 'These are paint process settings of the ABB cell. Sanding has no equivalent here; its values are in Recipe Setup.',
          '<div class="field-row"><label>Corner mode</label><select><option>—</option></select></div><div class="field-row"><label>Keep-wet</label><input value="0"></div>')}
      </div>`;
    const refresh = async () => {
      try {
        const s = await api.get('/api/v1/robot/speed');
        $('cc-speed').innerHTML = kv([['Global speed', s.known ? `${s.percent}%` : 'unknown, set it once from here'],
          ['Set', s.set_at ? new Date(s.set_at * 1000).toLocaleString() : '—']]);
      } catch (e) { $('cc-speed').textContent = say(e); }
      try {
        const p = await api.get('/api/v1/workflow/policy');
        $('cc-policy').innerHTML = kv([['Release mode', p.release_mode], ['Approval needed', p.require_approval ? 'yes' : 'no'],
          ['Go-to', p.goto_enabled ? 'on' : 'off'], ['Go-to speed cap', `${p.goto_max_speed_pct}%`]])
          + '<div class="small faint" style="margin-top:8px">Changed by an engineer in the FWS console.</div>';
      } catch (e) { $('cc-policy').textContent = say(e); }
      try {
        const d = await api.get('/api/v1/sanding/disc');
        $('cc-disc').innerHTML = kv([['Fitted', d.fitted_at ? new Date(d.fitted_at * 1000).toLocaleString() : 'not recorded'],
          ['Grit', d.grit], ['Used', `${fmt(d.used_m, 1)} m in ${d.runs} runs`],
          ['Remaining', d.remaining_m == null ? 'unknown' : `${fmt(d.remaining_m, 1)} m`], ['Change due', d.change_due ? 'yes' : 'no']]);
      } catch (e) { $('cc-disc').textContent = say(e); }
    };
    $('cc-speed-set').onclick = async () => {
      const v = Number($('cc-speed-in').value);
      if (!(v >= 1 && v <= 100)) { toast('Enter a speed from 1 to 100 %', 'warn'); return; }
      await run(`set global speed to ${v}%`, () => api.put('/api/v1/robot/speed', { percent: v }));
      refresh();
    };
    await refresh();
    return refresh;
  },

  async paint(root) {
    root.innerHTML += `
      <div class="rp-g2">
        ${cardHtml('Sanding readiness', '<div id="ss-ready">loading…</div>')}
        ${cardHtml('Sanding hardware', '<div id="ss-hw">loading…</div>')}
      </div>
      <div class="rp-g2">
        ${cardHtml('Force reading', '<div id="ss-force">loading…</div>')}
        ${cardHtml('Tool, frames and payload', `<p class="small dim" style="margin:0 0 10px">Tool point teaching, work frames and payload are set up in the FWS console's Setup page, and every write to the controller is confirmed there.</p>
          <a class="btn btn-sm" href="../#setup">Open Setup in the FWS console</a>`)}
      </div>`;
    const refresh = async () => {
      try { $('ss-ready').innerHTML = readinessList(await api.get('/api/v1/sanding/readiness')); }
      catch (e) { $('ss-ready').textContent = say(e); }
      try {
        const { hardware: h } = await api.get('/api/v1/sanding/hardware');
        $('ss-hw').innerHTML = kv([['Compliance', h.compliance], ['Device', h.device || '—'],
          ['Force range', h.force_max_n ? `${h.force_min_n} … ${h.force_max_n} N` : '—'],
          ['Sander', `${h.sander_kind}, ${h.pad_diameter_mm} mm pad`],
          ['Sander speed', h.speed_max_rpm ? `${h.speed_min_rpm} … ${h.speed_max_rpm} rpm` : '—'],
          ['Sander switched by', h.sander_output != null ? `output ${h.sander_output}` : h.sander_link ? 'network link' : 'not set'],
          ['Dust extraction input', h.extraction_input ?? 'not mapped']]);
      } catch (e) { $('ss-hw').textContent = say(e); }
      try {
        const f = await api.get('/api/v1/sanding/force');
        $('ss-force').innerHTML = kv([['Normal force', `${fmt(f.normal_force_n, 1)} N`], ['Axis', f.axis],
          ['Signal', `${f.signal && f.signal.state}: ${f.signal && f.signal.detail}`], ['Usable', f.usable ? 'yes' : 'no'],
          ['Gravity compensated', f.gravity_compensated ? 'yes' : 'no']]);
      } catch (e) { $('ss-force').textContent = say(e); }
    };
    await refresh();
    return refresh;
  },

  async coats(root) {
    root.innerHTML += `
      <div class="rp-g2">
        ${cardHtml('Sanding recipes', '<div id="rs-list">loading…</div>')}
        ${cardHtml('Recipe', '<div id="rs-one" class="small dim">Pick a recipe to see its values.</div>')}
      </div>`;
    const showOne = async (name) => {
      try {
        const r = await api.get(`/api/v1/sanding/recipes/${encodeURIComponent(name)}`);
        const body = r.recipe || r;
        $('rs-one').innerHTML = kv(Object.entries(body).filter(([, v]) => typeof v !== 'object' || v === null)
          .map(([k, v]) => [k.replace(/_/g, ' '), String(v)]));
      } catch (e) { $('rs-one').textContent = say(e); }
    };
    const refresh = async () => {
      try {
        const r = await api.get('/api/v1/sanding/recipes');
        const list = r.recipes || [];
        $('rs-list').innerHTML = list.length
          ? `<ul class="rp-list">${list.map((x) => {
            const name = typeof x === 'string' ? x : x.name;
            return `<li><span class="grow">${esc(name)}</span><button class="btn btn-sm" data-recipe="${esc(name)}">View</button></li>`;
          }).join('')}</ul>`
          : '<div class="small dim">No recipes saved on this robot yet. Recipes are written with the sanding tools in the FWS gateway.</div>';
        for (const b of root.querySelectorAll('[data-recipe]')) b.onclick = () => showOne(b.dataset.recipe);
      } catch (e) { $('rs-list').textContent = say(e); }
    };
    await refresh();
    return refresh;
  },

  async teach(root) {
    root.innerHTML += `
      ${cardHtml('Jog', `
        <div class="field-row">
          <label>Step</label>
          <select id="jg-step"><option value="0.5">0.5</option><option value="1" selected>1</option><option value="5">5</option><option value="10">10</option></select>
          <span class="small dim">mm or degrees</span>
          <label style="margin-left:14px">Speed</label>
          <select id="jg-vel"><option value="5">5%</option><option value="10" selected>10%</option><option value="20">20%</option></select>
        </div>
        <div class="rp-g2" style="margin:10px 0 0">
          <div><div class="small dim" style="margin-bottom:6px">Joints</div><div class="rp-jog" id="jg-joints"></div></div>
          <div><div class="small dim" style="margin-bottom:6px">Tool position (base frame)</div><div class="rp-jog" id="jg-lin"></div></div>
        </div>
        <div class="small faint" style="margin-top:8px">Each press moves one step. Take control first; the gateway bounds every step.</div>`)}
      <section data-tab="teach" id="tc-host" ></section>`;
    const step = () => Number($('jg-step').value);
    const vel = () => Number($('jg-vel').value);
    const pad = (host, names, fn) => {
      host.innerHTML = names.map((n, i) => `<span class="axis">${n}</span>
        <button class="btn" data-cmd="1" data-jog="${i}" data-dir="0">−</button>
        <button class="btn" data-cmd="1" data-jog="${i}" data-dir="1">+</button>`).join('');
      for (const b of host.querySelectorAll('[data-jog]')) {
        b.onclick = async () => {
          const label = `jog ${names[b.dataset.jog]} ${b.dataset.dir === '1' ? '+' : '−'}${step()}`;
          try {
            await fn(Number(b.dataset.jog) + 1, Number(b.dataset.dir), step(), vel());
            log(label, 'ok');
          } catch (e) {
            // A bare controller refusal usually means arm power is off.
            const hint = /returned error/.test(say(e))
              ? ' Arm power may be off: enable it in Manual Control.' : '';
            log(`failed: ${label} — ${say(e)}`, 'err');
            toast(`${label} failed: ${say(e)}.${hint}`, 'err');
          }
        };
      }
    };
    pad($('jg-joints'), ['J1', 'J2', 'J3', 'J4', 'J5', 'J6'], (a, d, s, v) => api.jog(a, d, s, v));
    pad($('jg-lin'), ['X', 'Y', 'Z', 'RX', 'RY', 'RZ'], (a, d, s, v) => api.jogLinear(a, d, s, v));
    await TEACH_PANELS.teach($('tc-host'), api, log, toast);
    return () => { if (TEACH_PANELS.teach.refresh) TEACH_PANELS.teach.refresh(); };
  },

  async sequences(root) {
    root.innerHTML += '<div class="panel" id="sq-card"></div>';
    const poses = async () => {
      try { const r = await api.get('/api/v1/poses'); return r.poses || []; } catch { return []; }
    };
    const seq = sequenceCard(root.querySelector('#sq-card'), api, log, toast, poses);
    return () => { if (seq && seq.refresh) seq.refresh(); };
  },

  async engineering(root) {
    root.innerHTML += `
      ${cardHtml('Full engineering console', `<p class="small dim" style="margin:0 0 10px">Programs, Lua, files, commands, setup and the controller's system pages are in the FWS console on this robot.</p>
        <a class="btn btn-primary btn-sm" href="../">Open the FWS console</a>`)}
      <div id="en-faults" ></div>
      <div id="en-programs" ></div>
      <div id="en-caps" ></div>`;
    await PANELS.faults(root.querySelector('#en-faults'), api, log, toast);
    await PANELS.programs(root.querySelector('#en-programs'), api, log, toast);
    await PANELS.capabilities(root.querySelector('#en-caps'), api, log, toast);
    return () => {
      for (const p of [PANELS.faults, PANELS.programs, PANELS.capabilities]) if (p.refresh) p.refresh();
    };
  },
};

/* ------------------------------------------------------------ navigation */

const built = new Map();   // slot -> refresh function, once built
let current = null;

function buildNav() {
  const nav = $('nav');
  let group = null;
  for (const [id, icon, label, g] of SLOTS) {
    if (group && g !== group) {
      const d = document.createElement('div');
      d.className = 'rp-divider';
      nav.append(d);
    }
    group = g;
    const na = UNAVAILABLE[id];
    const b = document.createElement('button');
    b.className = `rp-nav-item${na ? ' unavailable' : ''}`;
    b.dataset.tab = id;
    b.title = na ? `Not on this robot: ${na}` : label;
    b.innerHTML = `<svg viewBox="0 0 24 24"><use href="#${icon}"/></svg><span>${esc(label)}</span>${na ? '<span class="rp-na">N/A</span>' : ''}`;
    b.onclick = () => select(id);
    nav.append(b);

    const sec = document.createElement('section');
    sec.className = 'rp-tab';
    sec.id = `tab-${id}`;
    sec.hidden = true;
    sec.innerHTML = titleHtml(id, label);
    $('tabs').append(sec);
  }
}

async function select(id, push = true) {
  const slot = SLOTS.find(([s]) => s === id) || SLOTS[0];
  id = slot[0];
  current = id;
  for (const [s] of SLOTS) {
    $(`tab-${s}`).hidden = s !== id;
    document.querySelector(`.rp-nav-item[data-tab="${s}"]`).classList.toggle('active', s === id);
  }
  $('sidebar').classList.remove('open');
  if (push && location.hash.slice(1) !== id) history.replaceState(null, '', `#${id}`);
  document.title = `${slot[2]} · ${robotInfo ? robotInfo.model : 'Robot panel'}`;
  const root = $(`tab-${id}`);
  if (built.has(id)) {
    const r = built.get(id);
    if (r) r();
    return;
  }
  built.set(id, null);
  if (UNAVAILABLE[id]) {
    root.innerHTML += `<div class="rp-card rp-unavailable">
      <svg viewBox="0 0 24 24"><use href="#${slot[1]}"/></svg>
      <h2>Not on this robot</h2>
      <p>${esc(UNAVAILABLE[id])}</p></div>`;
    return;
  }
  try {
    const refresh = await BUILD[id](root);
    built.set(id, refresh || null);
  } catch (e) {
    log(`${slot[2]}: ${say(e)}`, 'err');
    root.innerHTML += `<div class="banner warn">${esc(say(e))}</div>`;
  }
  for (const b of root.querySelectorAll('[data-go]')) b.onclick = () => select(b.dataset.go);
  syncControls();
  paintLive();
}

window.addEventListener('hashchange', () => {
  const id = location.hash.slice(1);
  if (id && id !== current) select(id, false);
});

/* ------------------------------------------------------------ boot */

async function loadConsoleIcons() {
  // The reused console components draw icons from the console's own set.
  try {
    const html = await (await fetch('../', { cache: 'no-cache' })).text();
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const svg = doc.querySelector('svg');
    if (svg) document.body.prepend(document.importNode(svg, true));
  } catch { /* icons are decoration */ }
}

async function boot() {
  buildNav();
  syncControls();
  await loadConsoleIcons();
  try {
    const d = await api.get('/');
    if (d && d.read_only) {
      readOnly = true;
      toast('Read-only gateway: nothing can be commanded from here, not even stop. The physical E-stop is the only stop.', 'warn', true);
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      toast('This robot asks for an API key. Set it with the API key button in the sidebar.', 'warn', true);
    }
  }
  try {
    robotInfo = await api.robot();
    let name = null;
    try { const c = await api.get('/api/v1/cell'); name = c && c.robot && c.robot.name; } catch { /* optional */ }
    const title = name || `${robotInfo.model ? robotInfo.model.split('-')[0] : 'Fairino'} sanding cell`;
    $('brand-name').textContent = title;
    $('brand-name-m').textContent = title;
    $('brand-sub').textContent = `Fairino ${robotInfo.model || ''} · ${robotInfo.software || ''}`;
  } catch (e) {
    $('brand-sub').textContent = 'no controller answer';
    log(`cannot identify controller: ${say(e)}`, 'err');
  }
  syncControls();
  stream.connect();
  events.connect();
  linkState();
  await select(location.hash.slice(1) || 'home', false);
}

boot();
