// app.js -- user interface of the GRAPE-DDRF Workbench (drawing and controls only).
//
// No physics here: every number is computed by the Python server (server.py -> workbench.py ->
// physics.py, grape.py, benchmark.py, circuits.py). This file sends the settings of the page,
// receives the results and draws them. Units received from Python: time in µs, angular
// frequency and RF amplitudes (u, v) in rad/µs.
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const TP = 2 * Math.PI;
  const toK = w => w / TP * 1000; // rad/µs → kHz (display only)
  const ISO_KEYS = ['13C', '29Si'];
  const ISO_LABEL = { '13C': '¹³C', '29Si': '²⁹Si' };

  // =====================================================================
  // 1. Talking to the Python server
  // =====================================================================
  async function api(name, body) {
    const r = await fetch('/api/' + name, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const j = await r.json();
    if (!r.ok) throw new Error(j && j.error ? j.error : 'server error');
    return j;
  }
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  // background job (GRAPE, τ scan, circuit optimisation): start, poll its progress, allow stopping
  function startJob(kind, body, onUpdate) {
    const job = { id: null, stopReq: false };
    job.stop = () => { job.stopReq = true; if (job.id) fetch(`/api/job/${job.id}/stop`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); };
    job.done = (async () => {
      const { id } = await api('job_start', { kind, ...body });
      job.id = id; if (job.stopReq) job.stop();
      for (;;) {
        await sleep(150);
        const s = await (await fetch('/api/job/' + id)).json();
        if (onUpdate) onUpdate(s);
        if (s.done) { if (s.error) throw new Error(s.error); return s.result; }
      }
    })();
    return job;
  }
  function serverError(e) {
    console.error(e);
    const el = $('srvStatus'); el.className = 'err';
    el.textContent = 'Python server error: ' + e.message + ' (is server.py running?)';
    if (location.protocol === 'file:' || e instanceof TypeError) showNoServer();
  }
  // Without the Python server nothing can be computed (spins, fidelities, plots): say how to start it.
  function showNoServer() {
    if ($('noServer')) return;
    const div = document.createElement('div');
    div.id = 'noServer';
    div.innerHTML = '<b>The Python server is not running, so the page has no data yet.</b> ' +
      'A browser cannot start Python by itself. Run <code>python3 server.py</code> in the folder ' +
      '<code>6_ddrf-GRAPE</code>: it starts the server and opens ' +
      '<a href="http://localhost:8000">http://localhost:8000</a>. After that, opening this file also takes you there.';
    document.querySelector('.wrap').prepend(div);
  }

  // =====================================================================
  // 2. State
  // =====================================================================
  let S = {};          // settings of the page (sent to Python with every request)
  let W = null;        // last workbench bundle from Python
  let model, ddrf, resD, resZ, resG = null;
  let grape = null;    // {u, v, hist, evalsTot}
  let grapeReady = false;
  let gver = 0;        // version of the GRAPE pulse (for caching)
  let sysTok = 0;      // version of the system/sequence (for caching)
  let running = false, grapeJob = null, scanData = null, blochMode = 'grape';
  let view = { az: -0.9, el: 0.35 };

  // ---------- helpers ----------
  const fmtF = F => F == null ? '—' : (F >= 0.99999 ? F.toFixed(6) : F.toFixed(5));
  const sci = e => { const k = Math.floor(Math.log10(e)); const m = e / Math.pow(10, k); return m.toFixed(1) + '×10⁻' + sup(-k); };
  const fmtInf = F => { const e = Math.max(1 - F, 1e-12); return '1−F = ' + (e < 1e-3 ? sci(e) : e.toFixed(4)); };
  function sup(d) { const m = '⁰¹²³⁴⁵⁶⁷⁸⁹'; return String(d).split('').map(c => m[+c]).join(''); }
  const nines = F => Math.max(0, Math.min(7, -Math.log10(Math.max(1 - F, 1e-7))));
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const grapeObj = () => grape ? { u: grape.u, v: grape.v } : null;
  const targetSplitKHz = () => W ? W.split : 1;
  const sweetTau1 = () => W ? W.sweet1 : 1;

  // =====================================================================
  // 3. Settings <-> inputs
  // =====================================================================
  async function loadPreset(key) {
    if (running && grapeJob) grapeJob.stop();
    const r = await api('preset', { key, prev: { tpi: S.tpi, zeroArea: S.zeroArea, kappa: S.kappa } });
    S = r.S;
    writeInputs();
    renderSpinTable();
    scanData = null;
    await rebuild();
    $('sMin').value = Math.max(2, Math.round(S.tau - 15));
    $('sMax').value = Math.round(S.tau + 15);
    $('presetNote').innerHTML = r.note;
    if (S.spins.length <= 8) runScan(); else { stopScan(); $('scan').disabled = false; $('sprog').style.width = '0'; renderScan(); }
  }
  function writeInputs() {
    $('preset').value = S.preset; $('B').value = S.B; $('ms').value = S.ms; $('N').value = S.N; $('tau').value = S.tau;
    $('theta').value = S.theta; $('resBranch').value = S.resBranch; $('M').value = S.M; $('Omax').value = S.Omax;
    $('lr').value = S.lr; $('iters').value = S.iters; $('dt').value = S.dt; $('tpi').value = S.tpi || 0; $('zeroArea').checked = !!S.zeroArea; $('snap').textContent = S.zeroArea ? 'Find best τ' : 'Snap τ to sweet spot'; $('kappa').value = S.kappa != null ? S.kappa : 1; $('ampPct').value = S.ampPct; $('detK').value = S.detK;
    $('method').value = S.method; $('lam').value = S.lam; syncMethod();
  }
  function readInputs() {
    S.B = +$('B').value || 1; S.ms = $('ms').value;
    let N = Math.round(+$('N').value || 2); if (N % 2) N += 1; N = Math.max(2, Math.min(80, N)); S.N = N; $('N').value = N;
    S.tau = Math.max(0.5, +$('tau').value || 1);
    S.theta = Math.max(1, Math.min(180, +$('theta').value || 90));
    S.resBranch = +$('resBranch').value; S.M = +$('M').value;
    S.dt = Math.max(10, Math.min(200, +$('dt').value || 50));
    S.tpi = Math.max(0, Math.min(5000, +$('tpi').value || 0)); S.zeroArea = $('zeroArea').checked;
  }
  function readGrapeInputs() {
    S.Omax = Math.max(0.1, +$('Omax').value || 1); S.lr = Math.max(0.001, +$('lr').value || 0.02);
    S.iters = Math.max(1, Math.round(+$('iters').value || 100)); S.ampPct = Math.max(0, +$('ampPct').value || 0); S.detK = Math.max(0, +$('detK').value || 0);
    S.method = $('method').value; S.lam = Math.max(0, +$('lam').value || 0); syncMethod();
  }
  function syncMethod() { $('lr').disabled = $('method').value !== 'adam'; }

  function renderSpinTable() {
    const tb = $('spinTbl').querySelector('tbody');
    tb.innerHTML = '';
    S.spins.forEach((s, i) => {
      const tr = document.createElement('tr');
      tr.innerHTML = `<td><input id="sp-n-${i}" value="${s.name}" style="width:44px" aria-label="Spin name"></td>
        <td><select id="sp-i-${i}" aria-label="Isotope">${ISO_KEYS.map(k => `<option value="${k}" ${k === s.iso ? 'selected' : ''}>${ISO_LABEL[k]}</option>`).join('')}</select></td>
        <td><input id="sp-a-${i}" type="number" step="0.1" value="${s.Apar}" aria-label="A parallel kHz"></td>
        <td><input id="sp-p-${i}" type="number" step="0.1" value="${s.Aperp}" aria-label="A perpendicular kHz"></td>
        <td class="r"><input id="sp-t-${i}" type="radio" name="tgt" ${s.role === 'target' ? 'checked' : ''} aria-label="Target"></td>
        <td><button class="x" type="button" id="sp-x-${i}" aria-label="Remove spin" ${S.spins.length <= 1 ? 'disabled' : ''}>×</button></td>`;
      tb.appendChild(tr);
      const upd = () => {
        s.name = $(`sp-n-${i}`).value || ('S' + (i + 1)); s.iso = $(`sp-i-${i}`).value;
        s.Apar = +$(`sp-a-${i}`).value || 0; s.Aperp = +$(`sp-p-${i}`).value || 0;
        onSystemChange();
      };
      ['n', 'i', 'a', 'p'].forEach(k => $(`sp-${k}-${i}`).addEventListener('change', upd));
      $(`sp-t-${i}`).addEventListener('change', () => { S.spins.forEach((x, j) => x.role = j === i ? 'target' : 'bystander'); onSystemChange(); });
      $(`sp-x-${i}`).addEventListener('click', () => {
        const wasT = s.role === 'target'; S.spins.splice(i, 1);
        if (wasT) S.spins[0].role = 'target';
        renderSpinTable(); onSystemChange();
      });
    });
  }

  function onSystemChange() { scanData = null; return rebuild(); }

  // =====================================================================
  // 4. Core: ask Python for the workbench bundle
  // =====================================================================
  async function rebuild() {
    if (running && grapeJob) grapeJob.stop();
    sysTok++; grape = null; grapeReady = false; resG = null; gver++;
    $('gStatus').textContent = 'Starts from the analytic DDRF pulse.';
    $('prog').style.width = '0';
    await refresh();
    const sel = $('trajSpin'); const prev = sel.value;
    sel.innerHTML = S.spins.map((s, i) => `<option value="${i}">${s.name}${s.role === 'target' ? ' (target)' : ''}</option>`).join('');
    sel.value = prev !== '' && +prev < S.spins.length ? prev : String(model.tIdx);
    renderTraj();
  }
  let refreshTok = 0;
  async function refresh() {
    const tok = ++refreshTok;
    let b;
    try { b = await api('workbench', { S, grape: grapeObj() }); } catch (e) { serverError(e); return; }
    if (tok !== refreshTok) return;
    $('srvStatus').className = ''; $('srvStatus').textContent = '';
    W = b; model = b.model; ddrf = b.ddrf; resD = b.resD; resZ = b.resZ; resG = b.resG;
    if (S.zeroArea) { S.tau = +b.tau.toFixed(4); $('tau').value = S.tau; }
    renderAll();
  }

  function renderAll() {
    if (!W) return;
    renderKPI(); renderSeq(); renderXtalk(); renderSpec(); renderTable(); renderTraj(); renderConv(); renderScan(); renderBench();
    circPopulate(); if (!C.busy) circCheck(); renderCircuit();
  }

  function renderKPI() {
    $('kD').textContent = fmtF(resD.F); $('kD2').textContent = fmtInf(resD.F);
    if (resG) { $('kG').textContent = fmtF(resG.F); $('kG2').textContent = fmtInf(resG.F) + ((S.ampPct || S.detK) && grape.hist.length ? ' · ens ' + fmtF(grape.hist[grape.hist.length - 1]) : ''); }
    else { $('kG').textContent = '—'; $('kG2').textContent = 'not run yet'; }
    $('kT').textContent = model.T.toFixed(1) + ' µs'; $('kT2').textContent = `N=${S.N}, 2τ=${(2 * S.tau).toFixed(2)} µs`;
    $('kO').textContent = toK(ddrf.Om).toFixed(3) + ' kHz'; $('kO2').textContent = 'f_rf = ' + toK(model.wrf).toFixed(2) + ' kHz';
    const d = targetSplitKHz(); $('kS').textContent = d.toFixed(2) + ' kHz';
    const n = 2 * model.tauA * d / 1000; $('kS2').textContent = "2τ'·Δf = " + n.toFixed(3);
    const tgt = S.spins.find(s => s.role === 'target');
    $('gateLabel').innerHTML = `CROT on <b>${tgt.name}</b>: |0⟩⟨0|⊗R<sub>x</sub>(+${S.theta}°) + |1⟩⟨1|⊗R<sub>x</sub>(−${S.theta}°) · 𝟙 on ${S.spins.length - 1} bystander${S.spins.length === 2 ? '' : 's'}`;
    const t1 = sweetTau1();
    const tp = (S.tpi || 0) / 1000;
    $('sweetHint').innerHTML = `Sweet spots: τ<sub>n</sub> = n·${(t1 - tp / 2).toFixed(3)} µs${tp ? ' + t<sub>π</sub>/2' : ''} (n = ${n.toFixed(2)} now).` +
      (S.zeroArea ? ` Zero-area timing: τ' = ${model.kPer} × T<sub>rf</sub> = ${model.kPer} × ${(model.Trf * 1000).toFixed(1)} ns, so every slice holds a whole number of RF periods. Use “Find best τ” to pick k.` : '');
  }

  // =====================================================================
  // 5. Plotting (generic line chart on a canvas)
  // =====================================================================
  function niceTicks(a, b, n) {
    const span = b - a; if (!(span > 0)) return [a];
    const raw = span / n, p = Math.pow(10, Math.floor(Math.log10(raw)));
    const st = [1, 2, 2.5, 5, 10].map(m => m * p).find(s => span / s <= n) || 10 * p;
    const out = []; for (let v = Math.ceil(a / st) * st; v <= b + 1e-9 * span; v += st) out.push(+v.toPrecision(12));
    return out;
  }
  function setup(cv, h) {
    const dpr = window.devicePixelRatio || 1; const w = Math.max(200, cv.parentElement.clientWidth);
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); cv.style.height = h + 'px';
    const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); return { ctx, w, h };
  }
  function plot(cv, o, hoverX) {
    cv._o = o;
    const { ctx, w, h } = setup(cv, o.h);
    const pad = { l: 56, r: 14, t: 10 + (o.padTop || 0), b: 34 };
    const X0 = pad.l, X1 = w - pad.r, Y0 = h - pad.b, Y1 = pad.t;
    const ty = y => o.ylog ? Math.log10(Math.max(y, 1e-12)) : y;
    const [xa, xb] = o.xr, ya = ty(o.yr[0]), yb = ty(o.yr[1]);
    const sx = x => X0 + (x - xa) / (xb - xa) * (X1 - X0);
    const sy = y => Y0 - (ty(y) - ya) / (yb - ya) * (Y0 - Y1);
    cv._sc = { sx, sy, X0, X1, Y0, Y1, xa, xb, inv: px => xa + (px - X0) / (X1 - X0) * (xb - xa) };
    const ink2 = css('--ink-2'), muted = css('--muted'), line = css('--line-2'), line1 = css('--line');
    ctx.font = '11px ' + css('--mono').split(',')[0];
    ctx.textBaseline = 'middle';
    let yt;
    if (o.ylog) { yt = []; for (let e = Math.ceil(ya); e <= Math.floor(yb); e++) yt.push(Math.pow(10, e)); }
    else yt = o.yticks || niceTicks(o.yr[0], o.yr[1], o.ny || 4);
    ctx.strokeStyle = line; ctx.lineWidth = 1; ctx.fillStyle = muted; ctx.textAlign = 'right';
    yt.forEach(v => { const y = Math.round(sy(v)) + 0.5; ctx.beginPath(); ctx.moveTo(X0, y); ctx.lineTo(X1, y); ctx.stroke();
      ctx.fillText(o.ylog ? (Math.round(Math.log10(v)) === 0 ? '1' : '10⁻' + sup(-Math.round(Math.log10(v)))) : (o.yfmt ? o.yfmt(v) : String(v)), X0 - 6, y); });
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    niceTicks(xa, xb, Math.max(3, Math.floor((X1 - X0) / 80))).forEach(v => { const x = Math.round(sx(v)) + 0.5;
      ctx.strokeStyle = line; ctx.beginPath(); ctx.moveTo(x, Y1); ctx.lineTo(x, Y0); ctx.stroke(); ctx.fillText(o.xfmt ? o.xfmt(v) : String(v), x, Y0 + 6); });
    ctx.strokeStyle = line1; ctx.beginPath(); ctx.moveTo(X0, Y0 + 0.5); ctx.lineTo(X1, Y0 + 0.5); ctx.stroke();
    ctx.fillStyle = ink2; ctx.font = '11px ' + css('--sans').split(',')[0];
    ctx.textAlign = 'right'; ctx.textBaseline = 'bottom'; if (o.xlabel) ctx.fillText(o.xlabel, X1, h - 2);
    ctx.save(); ctx.translate(12, (Y0 + Y1) / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; if (o.ylabel) ctx.fillText(o.ylabel, 0, 0); ctx.restore();
    ctx.save(); ctx.beginPath(); ctx.rect(X0, Y1 - 2 - (o.padTop || 0), X1 - X0, Y0 - Y1 + 4 + (o.padTop || 0)); ctx.clip();
    if (o.pre) o.pre(ctx, cv._sc);
    (o.vlines || []).forEach(v => { if (v.x < xa || v.x > xb) return; const x = Math.round(sx(v.x)) + 0.5; ctx.strokeStyle = v.color; ctx.lineWidth = v.width || 1; ctx.setLineDash(v.dash || []);
      ctx.beginPath(); ctx.moveTo(x, v.y0 != null ? v.y0 : Y1); ctx.lineTo(x, v.y1 != null ? v.y1 : Y0); ctx.stroke(); ctx.setLineDash([]); });
    (o.series || []).forEach(s => {
      ctx.strokeStyle = s.color; ctx.fillStyle = s.color; ctx.lineWidth = s.width || 2; ctx.setLineDash(s.dash || []); ctx.lineJoin = 'round';
      if (s.dots) { s.pts.forEach(p => { ctx.beginPath(); ctx.arc(sx(p[0]), sy(p[1]), s.r || 2.5, 0, TP); s.hollow ? ctx.stroke() : ctx.fill(); }); }
      else { ctx.beginPath(); s.pts.forEach((p, i) => { const X = sx(p[0]), Y = sy(p[1]); i ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); }); ctx.stroke(); }
      ctx.setLineDash([]);
    });
    if (o.post) o.post(ctx, cv._sc);
    if (hoverX != null && o.series && o.series.length) {
      const xv = cv._sc.inv(hoverX); const x = sx(xv);
      ctx.strokeStyle = muted; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x + .5, Y1); ctx.lineTo(x + .5, Y0); ctx.stroke();
      const rows = [];
      o.series.forEach(s => { if (!s.label || !s.pts.length) return; let best = null, bd = Infinity;
        for (const p of s.pts) { const d = Math.abs(p[0] - xv); if (d < bd) { bd = d; best = p; } }
        if (best) { rows.push([s.color, s.label, s.fmt ? s.fmt(best[1]) : best[1].toPrecision(4)]);
          ctx.fillStyle = css('--surface'); ctx.beginPath(); ctx.arc(sx(best[0]), sy(best[1]), 4.5, 0, TP); ctx.fill(); ctx.fillStyle = s.color; ctx.beginPath(); ctx.arc(sx(best[0]), sy(best[1]), 3, 0, TP); ctx.fill(); } });
      ctx.restore();
      showTip(cv, hoverX, `<div class="t">${o.xname || 'x'} = ${o.xfmt ? o.xfmt(xv) : xv.toFixed(2)}${o.xunit || ''}</div>` + rows.map(r => `<div><i style="background:${r[0]}"></i>${r[1]}: ${r[2]}</div>`).join(''));
    } else ctx.restore();
  }
  function showTip(cv, px, html) {
    let tip = cv.parentElement.querySelector('.tip');
    if (!tip) { tip = document.createElement('div'); tip.className = 'tip'; cv.parentElement.appendChild(tip); }
    tip.innerHTML = html; tip.hidden = false;
    const w = cv.parentElement.clientWidth; const tw = tip.offsetWidth;
    tip.style.left = (px + 14 + tw > w ? px - tw - 14 : px + 14) + 'px'; tip.style.top = '8px';
  }
  function hoverable(cv) {
    cv.addEventListener('pointermove', e => { if (!cv._o) return; const r = cv.getBoundingClientRect(); const px = e.clientX - r.left;
      if (px < cv._sc.X0 || px > cv._sc.X1) return leave(); plot(cv, cv._o, px); });
    const leave = () => { if (cv._o) plot(cv, cv._o); const t = cv.parentElement.querySelector('.tip'); if (t) t.hidden = true; };
    cv.addEventListener('pointerleave', leave);
  }

  // =====================================================================
  // 6. Single-gate panels
  // =====================================================================
  // ---------- pulse sequence ----------
  function slicePts(u, v, key) {
    const pts = []; model.slices.forEach((s, j) => {
      const val = key === 'amp' ? toK(Math.hypot(u[j], v[j])) : Math.atan2(v[j], u[j]);
      if (key === 'amp') { pts.push([s.t0, val], [s.t0 + s.d, val]); } else pts.push([s.t0 + s.d / 2, val]);
    }); return pts;
  }
  function renderSeq() {
    const T = model.T; const base = css('--base'), g = css('--grape');
    const ampD = slicePts(ddrf.u, ddrf.v, 'amp'), ampG = grape ? slicePts(grape.u, grape.v, 'amp') : [];
    const ymax = Math.max(S.Omax, toK(ddrf.Om)) * 1.1;
    const e0 = css('--e0'), e1 = css('--e1'), ink = css('--ink-2');
    plot($('cvAmp'), { h: 190, padTop: 22, xr: [0, T], yr: [0, ymax], ylabel: 'amp (kHz)', xname: 't', xunit: ' µs', xfmt: v => (+v).toFixed(v < 10 ? 1 : 0),
      yfmt: v => v.toFixed(1),
      series: [{ pts: ampD, color: base, dash: [5, 4], width: 1.5, label: 'DDRF', fmt: v => v.toFixed(3) + ' kHz' }].concat(grape ? [{ pts: ampG, color: g, width: 2, label: 'GRAPE', fmt: v => v.toFixed(3) + ' kHz' }] : []),
      pre: (ctx, sc) => {
        const y = sc.Y1 - 20;
        model.wins.forEach(([t0, d], k) => { const e = k & 1; ctx.fillStyle = e ? e1 : e0; ctx.globalAlpha = 0.85;
          ctx.fillRect(sc.sx(t0), y, Math.max(1, sc.sx(t0 + d) - sc.sx(t0)), 8); });
        ctx.globalAlpha = 1; ctx.strokeStyle = ink; ctx.lineWidth = 1;
        model.wins.forEach(([t0], k) => { if (k === 0) return; const x = Math.round(sc.sx(t0)) + 0.5; ctx.beginPath(); ctx.moveTo(x, y - 4); ctx.lineTo(x, y + 12); ctx.stroke(); });
      } });
    const phD = slicePts(ddrf.u, ddrf.v, 'ph'), phG = grape ? slicePts(grape.u, grape.v, 'ph') : [];
    plot($('cvPh'), { h: 150, xr: [0, T], yr: [-Math.PI, Math.PI], yticks: [-Math.PI, -Math.PI / 2, 0, Math.PI / 2, Math.PI], yfmt: v => ({ '-3.14': '−π', '-1.57': '−π/2', '0.00': '0', '1.57': 'π/2', '3.14': 'π' })[v.toFixed(2)],
      ylabel: 'phase', xlabel: 'time (µs)', xname: 't', xunit: ' µs', xfmt: v => (+v).toFixed(v < 10 ? 1 : 0),
      series: [{ pts: phD, color: base, dots: true, hollow: true, r: 3, width: 1.2, label: 'DDRF φ', fmt: v => v.toFixed(3) + ' rad' }].concat(grape ? [{ pts: phG, color: g, dots: true, r: 2.4, label: 'GRAPE φ', fmt: v => v.toFixed(3) + ' rad' }] : []) });
  }

  // ---------- spectrum ----------
  function renderSpec() {
    const frf = toK(model.wrf); const WIN = 150;
    const all = []; model.freqs.forEach((fr, n) => fr.forEach((f, e) => all.push({ f: Math.abs(toK(f.w)), e, n })));
    const lines = all.filter(l => Math.abs(l.f - frf) <= WIN);
    const shown = new Set(lines.map(l => l.n));
    const offN = S.spins.filter((_, n) => !shown.has(n)).map(x => x.name);
    const partN = [...new Set(all.filter(l => Math.abs(l.f - frf) > WIN && shown.has(l.n)).map(l => S.spins[l.n].name))];
    $('specNote').textContent = (offN.length ? ` Off scale (both lines more than ${WIN} kHz from the carrier): ${offN.join(', ')}.` : '') + (partN.length ? ` One line off scale: ${partN.join(', ')}.` : '');
    const sp = W.spec; const grid = sp.grid, pD = sp.pD, pG = grape && sp.pG ? sp.pG : null;
    const pmax = Math.max(...pD, ...(pG || [0]));
    const db = p => Math.max(-60, 10 * Math.log10(p / pmax + 1e-30));
    const e0 = css('--e0'), e1 = css('--e1'), ink = css('--ink'), muted = css('--muted');
    const sorted = lines.slice().sort((a, b) => a.f - b.f);
    plot($('cvSpec'), { h: 290, padTop: 48, xr: [sp.lo, sp.hi], yr: [-60, 0], ny: 4, ylabel: 'RF power (dB)', xlabel: 'frequency (kHz)', xname: 'f', xunit: ' kHz', xfmt: v => (+v).toFixed(0),
      series: [{ pts: grid.map((f, i) => [f, db(pD[i])]), color: css('--base'), dash: [5, 4], width: 1.5, label: 'DDRF', fmt: v => v.toFixed(1) + ' dB' }]
        .concat(pG ? [{ pts: grid.map((f, i) => [f, db(pG[i])]), color: css('--grape'), width: 1.6, label: 'GRAPE', fmt: v => v.toFixed(1) + ' dB' }] : []),
      pre: (ctx, sc) => {
        const lastX = [-1e9, -1e9, -1e9];
        sorted.forEach(l => {
          const x = Math.round(sc.sx(l.f)) + 0.5; const isT = S.spins[l.n].role === 'target';
          ctx.strokeStyle = l.e ? e1 : e0; ctx.lineWidth = isT ? 2.5 : 1.5; ctx.globalAlpha = isT ? 1 : 0.8;
          ctx.beginPath(); ctx.moveTo(x, sc.Y1 - 6); ctx.lineTo(x, sc.Y0); ctx.stroke(); ctx.globalAlpha = 1;
          const row = isT ? 0 : lastX.findIndex(lx => x - lx >= 34);
          if (row < 0) return; lastX[row] = x;
          ctx.fillStyle = isT ? ink : muted; ctx.font = (isT ? '600 ' : '') + '11px ' + css('--sans').split(',')[0]; ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
          ctx.fillText(S.spins[l.n].name + (l.e ? '¹' : '⁰'), x, sc.Y1 - 8 - row * 12);
        });
        const xr = Math.round(sc.sx(frf)) + 0.5; ctx.strokeStyle = muted; ctx.setLineDash([2, 3]); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(xr, sc.Y1); ctx.lineTo(xr, sc.Y0); ctx.stroke(); ctx.setLineDash([]);
      } });
  }

  // ---------- per-spin table ----------
  function renderTable() {
    const bar = (F, cls) => `<span class="nines ${cls}" title="${nines(F).toFixed(1)} nines">${Array.from({ length: 6 }, (_, i) => `<i class="${nines(F) >= i + 1 ? 'on' : ''}"></i>`).join('')}</span>`;
    const frf = toK(model.wrf), T = model.T;
    let h = `<thead><tr><th>Spin</th><th>Role</th><th>f(|0⟩) kHz</th><th>f(|1⟩) kHz</th><th title="Distance of the closest line of this spin to the RF carrier">Δ to f_rf</th><th title="Gate time × Δ: spectral resolving power">T·Δ</th><th title="Skeleton only: π pulses, no RF">RF off F</th><th>DDRF F</th><th>GRAPE F</th></tr></thead><tbody>`;
    const adv = [];
    const best = resG || resD, which = resG ? 'GRAPE' : 'DDRF';
    const dist = m => Math.min(...model.freqs[m].map(f => Math.abs(Math.abs(toK(f.w)) - frf)));
    S.spins.forEach((s, n) => {
      const fr = model.freqs[n]; const isT = s.role === 'target';
      const d = dist(n);
      const td = T * d / 1000; const z = resZ.spinF[n];
      const warnTD = !isT && td < 3, warnZ = !isT && z < 0.999;
      h += `<tr><td class="name">${s.name} <span style="color:var(--muted);font-weight:400">${ISO_LABEL[s.iso]}</span></td><td><span class="pill ${isT ? 't' : ''}">${isT ? 'target · CROT' : 'bystander · 𝟙'}</span></td>
        <td>${toK(fr[0].w).toFixed(2)}</td><td>${toK(fr[1].w).toFixed(2)}</td>
        <td>${isT ? '—' : d.toFixed(2)}</td><td class="${warnTD ? 'warn' : ''}">${isT ? '—' : td.toFixed(1)}</td><td class="${warnZ ? 'warn' : ''}">${isT ? '—' : z.toFixed(4)}</td>
        <td>${resD.spinF[n].toFixed(5)}${bar(resD.spinF[n], 'b')}</td><td>${resG ? resG.spinF[n].toFixed(5) + bar(resG.spinF[n], 'g') : '—'}</td></tr>`;
      const Fn = best.spinF[n];
      if (Fn >= 0.999) return;
      if (isT) {
        const blocked = S.spins.some((q, m) => m !== n && (T * dist(m) / 1000 < 3 || resZ.spinF[m] < 0.999));
        adv.push(blocked
          ? `<b>${s.name}</b> (target, ${which} F = ${Fn.toFixed(4)}): the optimiser trades target error against the bystanders flagged below. Fix those first; the target usually recovers with them.`
          : `<b>${s.name}</b> (target, ${which} F = ${Fn.toFixed(4)}): the rotation itself is off. Give GRAPE more iterations or a higher Ω<sub>max</sub>.`);
        return;
      }
      if (warnZ) adv.push(`<b>${s.name}</b>: the π-pulse spacing alone entangles it with the electron (RF off F = ${z.toFixed(4)}). This is a DD resonance. Move τ away from the orange ticks in the τ landscape; RF shaping can only partly undo it.`);
      else if (warnTD) adv.push(`<b>${s.name}</b>: its closest line is ${d.toFixed(2)} kHz from the carrier and T·Δ = ${td.toFixed(1)}. A pulse this short cannot resolve it; aim for T·Δ ≳ 3 by raising N or moving τ to the next sweet spot.`);
      else adv.push(`<b>${s.name}</b> (${which} F = ${Fn.toFixed(4)}): RF crosstalk that is resolvable in principle (T·Δ = ${td.toFixed(1)}). Run more iterations, add slices per window, raise Ω<sub>max</sub>, or raise bystander priority λ.`);
    });
    if ((S.detK > 0) && adv.length) adv.push(`Detuning robustness ±${S.detK} kHz widens every line by that amount, which directly costs selectivity against close bystanders.`);
    h += `<tr><td class="name">Gate</td><td><span class="pill">all spins + electron</span></td><td></td><td></td><td></td><td></td><td></td><td><b>${resD.F.toFixed(5)}</b>${bar(resD.F, 'b')}</td><td><b>${resG ? resG.F.toFixed(5) : '—'}</b>${resG ? bar(resG.F, 'g') : ''}</td></tr></tbody>`;
    $('resTbl').innerHTML = h;
    const advShow = adv.length > 7 ? adv.slice(0, 6).concat([`…and ${adv.length - 6} more spins below 0.999.`]) : adv;
    $('advice').innerHTML = adv.length ? advShow.map(a => `<li>${a}</li>`).join('') : `<li class="ok">Every spin is above F = 0.999 with the ${which} pulse.</li>`;
  }

  // ---------- trajectory + Bloch sphere ----------
  let trajCache = null, trajKey = null, trajTok = 0;
  async function renderTraj() {
    if (!W) return;
    const n = Math.min(+$('trajSpin').value || 0, S.spins.length - 1);
    const key = [sysTok, gver, n].join('|');
    if (trajKey !== key) {
      const tok = ++trajTok;
      let r; try { r = await api('trajectory', { S, grape: grapeObj(), n }); } catch (e) { serverError(e); return; }
      if (tok !== trajTok) return;
      trajCache = { tD: r.tD, tG: r.tG, n }; trajKey = key;
    }
    const { tD, tG } = trajCache;
    const e0 = css('--e0'), e1 = css('--e1');
    const ser = [
      { pts: tD[0].map(p => [p[0], p[3]]), color: e0, dash: [5, 4], width: 1.4, label: 'DDRF |0⟩', fmt: v => v.toFixed(3) },
      { pts: tD[1].map(p => [p[0], p[3]]), color: e1, dash: [5, 4], width: 1.4, label: 'DDRF |1⟩', fmt: v => v.toFixed(3) }];
    if (tG) ser.push({ pts: tG[0].map(p => [p[0], p[3]]), color: e0, width: 2, label: 'GRAPE |0⟩', fmt: v => v.toFixed(3) },
      { pts: tG[1].map(p => [p[0], p[3]]), color: e1, width: 2, label: 'GRAPE |1⟩', fmt: v => v.toFixed(3) });
    plot($('cvTraj'), { h: 250, xr: [0, model.T], yr: [-1.05, 1.05], yticks: [-1, -0.5, 0, 0.5, 1], ylabel: '⟨σz⟩ of ' + S.spins[n].name, xlabel: 'time (µs)', xname: 't', xunit: ' µs', xfmt: v => (+v).toFixed(0), series: ser });
    $('bD').setAttribute('aria-pressed', String(blochMode === 'ddrf' || !grape)); $('bG').setAttribute('aria-pressed', String(blochMode === 'grape' && !!grape));
    $('bG').disabled = !grape;
    drawBloch();
  }
  function blochFrame(cv, v, size) {
    const dpr = window.devicePixelRatio || 1; cv.width = size * dpr; cv.height = size * dpr; cv.style.height = size + 'px';
    const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const R = size * 0.38, cx = size / 2, cy = size / 2;
    const ca = Math.cos(v.az), sa = Math.sin(v.az), ce = Math.cos(v.el), se = Math.sin(v.el);
    const P = (x, y, z) => { const x1 = x * ca - y * sa, y1 = x * sa + y * ca; return [cx + R * x1, cy - R * (z * ce - y1 * se), y1 * ce + z * se]; };
    return { ctx, P, R, cx, cy };
  }
  function drawSphere(ctx, P, R, cx, cy, poles) {
    const line = css('--line'), muted = css('--muted'), ink2 = css('--ink-2');
    ctx.strokeStyle = line; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(cx, cy, R, 0, TP); ctx.stroke();
    [t => [Math.cos(t), Math.sin(t), 0], t => [Math.cos(t), 0, Math.sin(t)]].forEach(f => {
      for (let i = 0; i < 72; i++) { const a = P(...f(i * TP / 72)), b = P(...f((i + 1) * TP / 72)); ctx.globalAlpha = a[2] > 0 ? 0.35 : 1; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke(); }
    });
    ctx.globalAlpha = 1; ctx.font = '11px ' + css('--mono').split(',')[0]; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    [[1, 0, 0, 'x'], [0, 1, 0, 'y'], [0, 0, 1, poles[0]], [0, 0, -1, poles[1]]].forEach(([x, y, z, l]) => { const o = P(0, 0, 0), a = P(x, y, z), b = P(x * 1.18, y * 1.18, z * 1.18);
      ctx.strokeStyle = muted; ctx.globalAlpha = a[2] > 0 ? 0.4 : 0.9; ctx.beginPath(); ctx.moveTo(o[0], o[1]); ctx.lineTo(a[0], a[1]); ctx.stroke(); ctx.globalAlpha = 1; ctx.fillStyle = ink2; ctx.fillText(l, b[0], b[1]); });
  }
  function drawBloch() {
    const cv = $('cvBloch'); const size = Math.min(260, cv.parentElement.clientWidth || 260);
    const { ctx, P, R, cx, cy } = blochFrame(cv, view, size);
    drawSphere(ctx, P, R, cx, cy, ['↑', '↓']);
    if (!trajCache) return;
    const tr = (blochMode === 'grape' && trajCache.tG) ? trajCache.tG : trajCache.tD;
    [css('--e0'), css('--e1')].forEach((col, b) => {
      const pts = tr[b]; ctx.strokeStyle = col; ctx.lineWidth = 1.6;
      for (let i = 1; i < pts.length; i++) { const a = P(pts[i - 1][1], pts[i - 1][2], pts[i - 1][3]), c = P(pts[i][1], pts[i][2], pts[i][3]);
        ctx.globalAlpha = c[2] > 0 ? 0.3 : 0.95; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(c[0], c[1]); ctx.stroke(); }
      ctx.globalAlpha = 1; const e = pts[pts.length - 1]; const q = P(e[1], e[2], e[3]);
      ctx.fillStyle = css('--surface'); ctx.beginPath(); ctx.arc(q[0], q[1], 6, 0, TP); ctx.fill(); ctx.fillStyle = col; ctx.beginPath(); ctx.arc(q[0], q[1], 4.5, 0, TP); ctx.fill();
    });
  }

  // ---------- GRAPE convergence ----------
  function renderConv() {
    const hist = grape ? grape.hist : [];
    const it = Math.max(S.iters, hist.length, 10);
    const infs = hist.map((F, i) => [i + 1, Math.max(1 - F, 1e-9)]);
    const d0 = Math.max(1 - W.robD, 1e-9); // DDRF start, averaged over the robustness ensemble (Python)
    const all = infs.map(p => p[1]).concat([d0]);
    const lo = Math.pow(10, Math.floor(Math.log10(Math.min(...all)))), hi = Math.pow(10, Math.ceil(Math.log10(Math.max(...all)) + 1e-9));
    plot($('cvConv'), { h: 260, ylog: true, xr: [0, it], yr: [Math.min(lo, 1e-4), Math.min(1, Math.max(hi, lo * 100))], ylabel: '1 − F', xlabel: 'iteration', xname: 'iter', xfmt: v => (+v).toFixed(0),
      pre: (ctx, sc) => { const y = Math.round(sc.sy(d0)) + .5; ctx.strokeStyle = css('--base'); ctx.setLineDash([5, 4]); ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(sc.X0, y); ctx.lineTo(sc.X1, y); ctx.stroke(); ctx.setLineDash([]); },
      series: infs.length ? [{ pts: infs, color: css('--grape'), width: 2, label: 'GRAPE 1−F', fmt: v => v.toExponential(2) }] : [] });
  }

  // ---------- τ scan ----------
  let scanJob = null;
  function stopScan() { if (scanJob) { scanJob.stop(); scanJob = null; } }
  async function runScan() {
    stopScan();
    let a = +$('sMin').value, b = +$('sMax').value; if (!(b > a)) { b = a + 10; $('sMax').value = b; }
    a = Math.max(1, a);
    scanData = { taus: [], gate: [], tgt: [], a, b, aligned: !!S.zeroArea };
    $('scan').disabled = true;
    const job = startJob('scan', { S, a, b }, s => {
      if (scanJob !== job) return;
      if (s.partial) { scanData = s.partial; renderScan(); }
      $('sprog').style.width = (100 * (s.progress || 0)) + '%';
    });
    scanJob = job;
    try { const r = await job.done; if (scanJob === job) { scanData = r; renderScan(); } } catch (e) { serverError(e); }
    if (scanJob === job) { scanJob = null; $('scan').disabled = false; $('sprog').style.width = '0'; }
  }
  function renderScan() {
    const cv = $('cvScan');
    const a = scanData ? scanData.a : +$('sMin').value, b = scanData ? scanData.b : +$('sMax').value;
    const d = targetSplitKHz() / 1000; const byst = model.freqs.filter((_, n) => S.spins[n] && S.spins[n].role !== 'target');
    const tp2 = (S.tpi || 0) / 2000; const sweet = []; for (let n = 1; n / (2 * d) + tp2 <= b; n++) if (n / (2 * d) + tp2 >= a) sweet.push(n / (2 * d) + tp2);
    const ddres = []; byst.forEach(fr => { const fs = (Math.abs(fr[0].w) + Math.abs(fr[1].w)) / TP; for (let k = 1; (2 * k - 1) / (2 * fs) <= b; k++) { const t = (2 * k - 1) / (2 * fs); if (t >= a) ddres.push(t); } });
    const ser = [];
    if (scanData && scanData.taus.length) {
      ser.push({ pts: scanData.taus.map((t, i) => [t, Math.max(1 - scanData.gate[i], 1e-7)]), color: css('--ink'), width: 1.6, label: 'gate 1−F', fmt: v => v.toExponential(2) });
      if (scanData.aligned) ser.push({ pts: ser[0].pts, color: css('--ink'), dots: true, r: 2.5 });
      ser.push({ pts: scanData.taus.map((t, i) => [t, Math.max(1 - scanData.tgt[i], 1e-7)]), color: css('--ink-2'), dash: [4, 3], width: 1.3, label: 'target 1−F', fmt: v => v.toExponential(2) });
    }
    plot(cv, { h: 260, ylog: true, xr: [a, b], yr: [1e-5, 1], ylabel: '1 − F', xlabel: 'τ (µs)', xname: 'τ', xunit: ' µs', xfmt: v => (+v).toFixed(v % 1 ? 1 : 0),
      vlines: sweet.map(x => ({ x, color: css('--muted'), dash: [1, 3] })).concat([{ x: S.tau, color: css('--grape'), width: 3 }]),
      post: (ctx, sc) => { ctx.strokeStyle = css('--e1'); ctx.lineWidth = 1; ddres.forEach(t => { const x = Math.round(sc.sx(t)) + .5; ctx.beginPath(); ctx.moveTo(x, sc.Y0 - 7); ctx.lineTo(x, sc.Y0); ctx.stroke(); });
        ctx.fillStyle = css('--muted'); ctx.font = '10px ' + css('--mono').split(',')[0]; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
        sweet.forEach(x => { const n = Math.round((x - tp2) * 2 * d); ctx.fillText('n=' + n, sc.sx(x), sc.Y1 + 2); }); },
      series: ser });
  }

  // ---------- heat maps ----------
  function hexRgb(h) { h = h.replace('#', ''); if (h.length === 3) h = h.split('').map(c => c + c).join(''); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16)); }
  function divColor(x) {
    const m = hexRgb(css('--div-mid')), e = hexRgb(css(x < 0 ? '--div-neg' : '--div-pos')); const a = Math.min(1, Math.abs(x));
    return `rgb(${m.map((c, i) => Math.round(c + (e[i] - c) * a)).join(',')})`;
  }
  function heat(cv, M, labels, o = {}) {
    const n = M.length; const lab = o.labW != null ? o.labW : (n > 4 ? 22 : 26);
    const w = Math.max(120, cv.parentElement.clientWidth); const cell = (w - lab - 2) / n; const h = lab + cell * n + 2;
    const { ctx } = setup(cv, Math.round(h));
    const vmax = o.vmax || 1; const ink = css('--ink'), muted = css('--muted');
    ctx.font = (n > 4 ? '9px ' : '11px ') + css('--mono').split(',')[0]; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (let i = 0; i < n; i++) {
      ctx.fillStyle = muted;
      ctx.fillText(labels[i], lab + cell * (i + 0.5), lab / 2);
      ctx.textAlign = 'right'; ctx.fillText(labels[i], lab - 3, lab + cell * (i + 0.5)); ctx.textAlign = 'center';
      for (let j = 0; j < n; j++) {
        const v = M[i][j]; const x = lab + cell * j, y = lab + cell * i;
        ctx.fillStyle = divColor(v / vmax); ctx.fillRect(x + 0.5, y + 0.5, cell - 1, cell - 1);
        if (o.values && Math.abs(v) >= 0.005) { ctx.fillStyle = Math.abs(v / vmax) > 0.6 ? '#ffffff' : ink; ctx.fillText(v.toFixed(2), x + cell / 2, y + cell / 2); }
      }
    }
    cv._heat = { M, labels, lab, cell, n, o };
  }
  function heatHover(cv) {
    cv.addEventListener('pointermove', e => { const H = cv._heat; if (!H) return; const r = cv.getBoundingClientRect(); const px = e.clientX - r.left, py = e.clientY - r.top;
      const j = Math.floor((px - H.lab) / H.cell), i = Math.floor((py - H.lab) / H.cell);
      const tip = () => { let t = cv.parentElement.querySelector('.tip'); if (!t) { t = document.createElement('div'); t.className = 'tip'; cv.parentElement.appendChild(t); } return t; };
      if (i < 0 || j < 0 || i >= H.n || j >= H.n) { tip().hidden = true; return; }
      const t = tip(); t.hidden = false; t.innerHTML = `<div class="t">${H.o.name || ''}[${H.labels[i]}, ${H.labels[j]}]</div><div>${H.M[i][j].toFixed(4)}</div>`;
      const Wd = cv.parentElement.clientWidth; t.style.left = Math.min(px + 12, Wd - t.offsetWidth - 2) + 'px'; t.style.top = Math.max(0, py - 44) + 'px'; });
    cv.addEventListener('pointerleave', () => { const t = cv.parentElement.querySelector('.tip'); if (t) t.hidden = true; });
  }

  // ---------- gate benchmark ----------
  let benchPulse = 'grape', benchLast = null, benchCache = null, benchKey = null, benchTok = 0;
  async function renderBench() {
    const sel = $('bSpin'); const prev = sel.value;
    sel.innerHTML = S.spins.map((s, i) => `<option value="${i}">${s.name}${s.role === 'target' ? ' (target)' : ''}</option>`).join('');
    sel.value = prev !== '' && +prev < S.spins.length ? prev : String(model.tIdx);
    const n = +sel.value; const isT = S.spins[n].role === 'target';
    const useG = benchPulse === 'grape' && !!grape;
    $('bbD').setAttribute('aria-pressed', String(!useG)); $('bbG').setAttribute('aria-pressed', String(useG)); $('bbG').disabled = !grape;
    let mode = $('bMode').value; const cnotOK = Math.abs(S.theta - 90) < 1e-9;
    $('bMode').disabled = !isT; $('bMode').querySelector('option[value="cnot"]').disabled = !cnotOK;
    if (!cnotOK && mode === 'cnot') { mode = 'crot'; $('bMode').value = 'crot'; }
    const eff = isT ? mode : 'id';
    const key = [sysTok, gver, n, eff, useG].join('|');
    if (benchKey !== key) {
      const tok = ++benchTok;
      let r; try { r = await api('bench', { S, grape: grapeObj(), n, mode: eff, pulse: useG ? 'grape' : 'ddrf' }); } catch (e) { serverError(e); return; }
      if (tok !== benchTok) return;
      benchCache = r; benchKey = key;
    }
    const pb = benchCache;
    const bl = ['0↑', '0↓', '1↑', '1↓'];
    heat($('mReU'), pb.U.map(r => r.map(z => z[0])), bl, { values: true, name: 'Re U' });
    heat($('mImU'), pb.U.map(r => r.map(z => z[1])), bl, { values: true, name: 'Im U' });
    heat($('mReV'), pb.V.map(r => r.map(z => z[0])), bl, { values: true, name: 'Re V' });
    heat($('mImV'), pb.V.map(r => r.map(z => z[1])), bl, { values: true, name: 'Im V' });
    const vName = eff === 'cnot' ? 'CNOT' : eff === 'crot' ? `CROT(±${S.theta}°)` : 'identity';
    $('vName1').textContent = $('vName2').textContent = vName;
    heat($('mR'), pb.R, pb.labels, { name: 'R' });
    const E = pb.R.map((r, i) => r.map((v, j) => v - pb.Rv[i][j]));
    let emax = 0; E.forEach(r => r.forEach(v => { emax = Math.max(emax, Math.abs(v)); }));
    const esc = Math.max(1e-4, Math.pow(10, Math.ceil(Math.log10(Math.max(emax, 1e-12)) * 2) / 2));
    heat($('mRE'), E, pb.labels, { name: 'ΔR', vmax: esc });
    $('errScale').textContent = `scale ±${esc < 0.01 ? esc.toExponential(0) : esc.toFixed(2)}`;
    $('sbErr').textContent = `· error map: ±${esc < 0.01 ? esc.toExponential(0) : esc.toFixed(2)}`;
    $('bFp').textContent = fmtF(pb.Fpro); $('bFp2').textContent = fmtInf(pb.Fpro);
    $('bFa').textContent = fmtF(pb.Favg);
    $('bC').textContent = Math.abs(pb.c).toFixed(4);
    $('bFull').textContent = fmtF(pb.Ffull); $('bFull2').textContent = `${S.spins.length} nuclei + electron`;
    $('bSub').innerHTML = isT
      ? `Two-qubit view on the electron and ${S.spins[n].name}. The other nuclei start maximally mixed and are traced out, so their errors appear as lost electron coherence.${eff === 'cnot' ? ' CNOT view applies the local frame S<sub>e</sub>†⊗R<sub>x</sub>(−π/2) after the gate; the process fidelity is unchanged by it.' : ''}`
      : `Two-qubit view on the electron and bystander ${S.spins[n].name}. The ideal is the identity. The other nuclei start maximally mixed and are traced out; their own deviations appear as lost electron coherence.`;
    benchLast = { pulse: pb.useG ? 'GRAPE' : 'DDRF', pair: ['electron', S.spins[n].name], compare_to: vName, basis: bl, process_fidelity: pb.Fpro, average_gate_fidelity: pb.Favg, electron_coherence_kept: pb.c, full_register_fidelity: pb.Ffull,
      U: pb.U.map(r => r.map(z => [+z[0].toFixed(6), +z[1].toFixed(6)])), V: pb.V.map(r => r.map(z => [+z[0].toFixed(6), +z[1].toFixed(6)])), pauli_labels: pb.labels,
      PTM: pb.R.map(r => r.map(v => +v.toFixed(6))), PTM_ideal: pb.Rv.map(r => r.map(v => +v.toFixed(6))) };
    const K = 40;
    const pts = a => a.map(([k, F]) => [k, Math.max(1 - F, 1e-9)]);
    const all = pts(pb.aD).concat(pb.aG ? pts(pb.aG) : []).map(p => p[1]);
    const lo = Math.pow(10, Math.floor(Math.log10(Math.min(...all)))), hi = Math.min(1, Math.pow(10, Math.ceil(Math.log10(Math.max(...all)))));
    plot($('cvAmpl'), { h: 230, ylog: true, xr: [1, K], yr: [Math.min(lo, 1e-4), Math.max(hi, lo * 100 > 1 ? 1 : lo * 100)], ylabel: '1 − F(k)', xlabel: 'repetitions k', xname: 'k', xfmt: v => (+v).toFixed(0),
      series: [{ pts: pts(pb.aD), color: css('--base'), dash: [5, 4], width: 1.5, label: 'DDRF', fmt: v => v.toExponential(2) }].concat(pb.aG ? [{ pts: pts(pb.aG), color: css('--grape'), width: 2, label: 'GRAPE', fmt: v => v.toExponential(2) }] : []) });
  }

  // ---------- GRAPE run (Python job) ----------
  async function runGrape() {
    readGrapeInputs();
    if (running) return;
    running = true;
    grapeReady = false;
    $('run').disabled = true; $('stop').disabled = false;
    const start = grapeObj();
    const prevHist = grape ? grape.hist : [];
    const ev0 = grape ? (grape.evalsTot || 0) : 0;
    const tok = sysTok;
    grape = { u: start ? start.u : ddrf.u, v: start ? start.v : ddrf.v, hist: prevHist.slice(), evalsTot: ev0 };
    const job = startJob('grape', { S, grape: start }, s => {
      if (tok !== sysTok || !s.partial) return;
      const p = s.partial;
      grape.hist = prevHist.concat(p.hist); grape.u = p.u; grape.v = p.v; grape.evalsTot = ev0 + p.evals;
      $('prog').style.width = (100 * p.hist.length / S.iters) + '%';
      $('gStatus').textContent = `iter ${grape.hist.length} · ${grape.evalsTot} evaluations · F = ${grape.hist[grape.hist.length - 1].toFixed(6)} · ${p.elapsed.toFixed(1)} s`;
      renderConv();
    });
    grapeJob = job;
    let res = null;
    try { res = await job.done; } catch (e) { serverError(e); }
    running = false; grapeJob = null; $('run').disabled = false; $('stop').disabled = true;
    if (tok !== sysTok || !res) return; // the system changed meanwhile: the pulse no longer applies
    grape.u = res.u; grape.v = res.v; grape.hist = prevHist.concat(res.hist); gver++;
    grapeReady = true;
    blochMode = 'grape'; benchPulse = 'grape';
    await refresh();
    if (!resG) return;
    const last = grape.hist.length ? grape.hist[grape.hist.length - 1] : resG.F;
    $('gStatus').textContent = `${res.stopped ? 'Stopped' : 'Done'} after ${grape.hist.length} iterations · nominal F = ${resG.F.toFixed(6)}${S.ampPct || S.detK ? ` · ensemble F = ${last.toFixed(6)}` : ''}. Run again to continue.`;
    $('prog').style.width = '0';
  }

  // ---------- electron crosstalk from RF area (numbers from benchmark.py) ----------
  function renderXtalk() {
    const d = W.xtalk.d, g = grape ? W.xtalk.g : null;
    const fr = x => x < 1e-9 ? '0' : x < 0.01 ? x.toExponential(1) : x.toFixed(3);
    $('xWin').innerHTML = `${fr(d.maxWin)}<span class="vs"> · ${g ? fr(g.maxWin) : '—'}</span>`;
    $('xNet').innerHTML = `${fr(Math.abs(d.net))}<span class="vs"> · ${g ? fr(Math.abs(g.net)) : '—'}</span>`;
    $('xRun').innerHTML = `${fr(d.maxRun)}<span class="vs"> · ${g ? fr(g.maxRun) : '—'}</span>`;
    $('xState').innerHTML = S.zeroArea ? '<span class="pill ok">zero-area timing on</span>' : '<span class="pill warn">free timing</span>';
    const base = css('--base'), gc = css('--grape');
    const wpts = a => a.map((x, k) => [k, x]);
    const ymax = Math.max(1e-3, d.maxWin, g ? g.maxWin : 0) * 1.15;
    plot($('cvXw'), { h: 200, xr: [-0.5, model.wins.length - 0.5], yr: [-ymax, ymax], ny: 4, ylabel: 'φ_k (rad)', xlabel: 'DD window k', xname: 'window', xfmt: v => (+v).toFixed(0), yfmt: v => (+v).toPrecision(2),
      pre: (ctx, sc) => { const y = Math.round(sc.sy(0)) + .5; ctx.strokeStyle = css('--line'); ctx.beginPath(); ctx.moveTo(sc.X0, y); ctx.lineTo(sc.X1, y); ctx.stroke(); },
      series: [{ pts: wpts(d.A), color: base, dots: true, hollow: true, r: 3.2, width: 1.3, label: 'DDRF', fmt: v => v.toFixed(4) + ' rad' }].concat(g ? [{ pts: wpts(g.A), color: gc, dots: true, r: 2.6, label: 'GRAPE', fmt: v => v.toFixed(4) + ' rad' }] : []) });
    const smax = Math.max(1e-3, ...d.sweep.map(p => Math.abs(p[1])), ...(g ? g.sweep.map(p => Math.abs(p[1])) : [0])) * 1.15;
    plot($('cvXs'), { h: 200, xr: [0, TP], yr: [-smax, smax], ny: 4, ylabel: 'net φ_e (rad)', xlabel: 'global RF phase offset φ₀ (rad)', xname: 'φ₀', xfmt: v => (+v).toFixed(1), yfmt: v => (+v).toPrecision(2),
      pre: (ctx, sc) => { const y = Math.round(sc.sy(0)) + .5; ctx.strokeStyle = css('--line'); ctx.beginPath(); ctx.moveTo(sc.X0, y); ctx.lineTo(sc.X1, y); ctx.stroke(); },
      series: [{ pts: d.sweep, color: base, dash: [5, 4], width: 1.5, label: 'DDRF', fmt: v => v.toFixed(4) + ' rad' }].concat(g ? [{ pts: g.sweep, color: gc, width: 2, label: 'GRAPE', fmt: v => v.toFixed(4) + ' rad' }] : []) });
  }

  // =====================================================================
  // 7. Circuits: two-nucleus entanglement through the electron (circuits.py)
  // =====================================================================
  let C = { key: null, gates: {}, results: {}, ideal: null, lams: {}, busy: false, job: null, show: 'jntG' };
  const RUNS = [['seqD', 'Sequential · DDRF'], ['seqG', 'Sequential · GRAPE'], ['jntD', 'Joint · DDRF'], ['jntG', 'Joint · GRAPE']];
  function circKey() { return JSON.stringify([S.B, S.ms, S.N, S.M, S.tpi, S.zeroArea, S.resBranch, S.dt, S.spins.map(x => [x.name, x.iso, x.Apar, x.Aperp]), $('cN1').value, $('cN2').value, $('cTau').value]); }
  function circTargets() { return [+$('cN1').value, +$('cN2').value]; }
  function circSettings() { const [n1, n2] = circTargets(); return { n1, n2, prep: $('cPrep').value, tau: Math.max(2, +$('cTau').value || 20), iters: Math.max(1, +$('cIters').value || 100), eps: Math.max(0, +$('cEps').value || 0), T2: Math.max(0, +$('cT2').value || 0) }; }
  function circPopulate() {
    const names = S.spins.map(s => s.name); const opts = names.map((n, i) => `<option value="${i}">${n}</option>`).join('');
    const prev = C.userPicked ? (C.names || []) : [];
    const old = [$('cN1').value, $('cN2').value];
    $('cN1').innerHTML = opts; $('cN2').innerHTML = opts;
    const find = (...cands) => { for (const c of cands) { const i = typeof c === 'number' ? c : names.indexOf(c); if (i >= 0 && i < names.length) return i; } return 0; };
    const i1 = find(prev[0], 'Si5', 0);
    let i2 = find(prev[1], 'C1', 1); if (i2 === i1) i2 = names.findIndex((_, k) => k !== i1);
    $('cN1').value = String(i1); $('cN2').value = String(Math.max(0, i2));
    C.names = [names[+$('cN1').value], names[+$('cN2').value]];
    return old[0] !== $('cN1').value || old[1] !== $('cN2').value;
  }
  function circCheck() { // drop gates when anything they depend on changed
    const k = circKey(); if (k !== C.key) { C.key = k; C.gates = {}; C.results = {}; C.lams = {}; circCompute(); }
  }
  async function circRun(which) {
    if (C.busy) return;
    const [n1, n2] = circTargets();
    if (n1 === n2) { $('cStatus').textContent = 'Pick two different nuclei for n₁ and n₂.'; return; }
    circCheck(); C.busy = true; $('cInd').disabled = $('cJoint').disabled = true; $('cStop').disabled = false;
    const key = C.key;
    const job = startJob('circuit', { S, C: circSettings(), gates: C.gates, which }, s => {
      if (s.message) $('cStatus').textContent = s.message;
      $('cProg').style.width = (100 * (s.progress || 0)) + '%';
      if (s.partial && s.partial.gates && key === C.key) { C.gates = s.partial.gates; renderCircuit(); }
    });
    C.job = job;
    try {
      const r = await job.done;
      if (key === C.key) C.gates = r.gates;
      $('cStatus').textContent = r.stopped ? 'Stopped. Results use the pulses reached so far.' : 'Done. Run again to continue optimising from the current pulses.';
    } catch (e) { serverError(e); }
    finally {
      C.busy = false; C.job = null; $('cInd').disabled = $('cJoint').disabled = false; $('cStop').disabled = true; $('cProg').style.width = '0';
      C.show = which === 'joint' ? 'jntG' : 'seqG';
      await circCompute();
    }
  }
  let circTok = 0;
  async function circCompute() {
    const tok = ++circTok;
    let r; try { r = await api('circuit_results', { S, C: circSettings(), gates: C.gates }); } catch (e) { serverError(e); return; }
    if (tok !== circTok) return;
    C.results = r.runs || {}; C.lams = r.lams || {};
    C.ideal = r.psiI ? { psi: r.psiI, Ri: r.Ri, pauliI: r.pauliI } : null;
    renderCircuit();
  }
  function circuitSVG(mode, n1n, n2n, info) {
    const Wd = 900, y = [48, 98, 148], X0 = 70;
    let g = '', x = X0 + 16;
    const box = (cx, yy, w, label, cls = '', h = 28) => `<rect class="cg ${cls}" x="${cx - w / 2}" y="${yy - h / 2}" width="${w}" height="${h}" rx="4"/><text class="ct" x="${cx}" y="${yy + 4}" text-anchor="middle">${label}</text>`;
    const ctrl = (cx, y0, y1) => `<line class="cline" x1="${cx}" y1="${y0}" x2="${cx}" y2="${y1}"/><circle class="cdot" cx="${cx}" cy="${y0}" r="4.5"/>`;
    const sub = (cx, txt) => `<text class="cts" x="${cx}" y="${y[2] + 34}" text-anchor="middle">${txt}</text>`;
    g += box(x + 24, y[0], 54, `(π/2)<tspan font-size="9" dy="3">${$('cPrep').value}</tspan>`); x += 74;
    const ddrfBox = (tgtRows, label, cls, note) => {
      const cx = x + 55;
      if (tgtRows.length === 2) { g += ctrl(cx, y[0], y[1] - 14); g += `<rect class="cg ${cls}" x="${cx - 58}" y="${y[1] - 14}" width="116" height="${y[2] - y[1] + 28}" rx="4"/><text class="ct" x="${cx}" y="${y[1] + 4}" text-anchor="middle">R<tspan font-size="9" dy="3">x</tspan><tspan dy="-3">(±π/2)</tspan></text><text class="ct" x="${cx}" y="${y[2] + 4}" text-anchor="middle">R<tspan font-size="9" dy="3">x</tspan><tspan dy="-3">(±π/2)</tspan></text>`; }
      else { const yy = y[tgtRows[0]]; g += ctrl(cx, y[0], yy - 14); g += box(cx, yy, 104, 'R<tspan font-size="9" dy="3">x</tspan><tspan dy="-3">(±π/2)</tspan>', cls); }
      g += `<text class="cts" x="${cx}" y="${y[0] - 18}" text-anchor="middle">${label}</text>`;
      g += sub(cx, note); x += 120;
    };
    const fmtT = T => T ? (T / 1000).toFixed(2) + ' ms' : '';
    if (mode === 'seq') { ddrfBox([1], `CeROT · ${n1n}`, 'dd', `N=${S.N} π · ${fmtT(info.T1)}`); ddrfBox([2], `CeROT · ${n2n}`, 'dd', `N=${S.N} π · ${fmtT(info.T2)}`); }
    else ddrfBox([1, 2], 'dual-tone DDRF', 'dual', `N=${S.N} π · ${fmtT(info.T12)}`);
    const gx0 = x - 6;
    g += box(x + 36, y[0], 66, 'R<tspan font-size="9" dy="3">y</tspan><tspan dy="-3">(π/2)</tspan>', 'loc'); g += box(x + 36, y[1], 66, 'R<tspan font-size="9" dy="3">z</tspan><tspan dy="-3">(π/2)</tspan>', 'loc'); x += 80;
    const cx = x + 50; g += ctrl(cx, y[0], y[1] - 14); g += box(cx, y[1], 100, 'R<tspan font-size="9" dy="3">x</tspan><tspan dy="-3">(±π/2)</tspan>', 'dd'); g += sub(cx, `N=${S.N} π · ${fmtT(info.T1)}`); x += 112;
    g += box(x + 38, y[0], 72, 'R<tspan font-size="9" dy="3">y</tspan><tspan dy="-3">(−π/2)</tspan>', 'loc'); g += box(x + 38, y[1], 72, 'R<tspan font-size="9" dy="3">z</tspan><tspan dy="-3">(−π/2)</tspan>', 'loc'); x += 84;
    g += `<rect class="grp" x="${gx0}" y="${y[0] - 26}" width="${x - gx0}" height="${y[1] - y[0] + 46}" rx="6"/><text class="cts" x="${(gx0 + x) / 2}" y="${y[0] - 30}" text-anchor="middle">C₁ROTₑ = L† · CeROT₁ · L</text>`;
    x += 18; g += `<rect class="cg" x="${x}" y="${y[0] - 16}" width="46" height="${y[2] - y[0] + 32}" rx="4"/><text class="ct" x="${x + 23}" y="${y[1] + 4}" text-anchor="middle">ρ</text>`;
    const xe = x + 46 + 20;
    const wires = y.map((yy, i) => `<line class="cw" x1="${X0}" y1="${yy}" x2="${x}" y2="${yy}"/><text class="ctl" x="${X0 - 8}" y="${yy + 4}" text-anchor="end">${['e', n1n, n2n][i]}</text><text class="cts" x="${X0 + 4}" y="${yy - 8}">${i ? '|↑⟩' : '|0⟩'}</text>`).join('');
    return `<svg viewBox="0 0 ${Math.max(Wd, xe)} ${y[2] + 44}" role="img" aria-label="${mode === 'seq' ? 'Sequential' : 'Joint'} circuit">${wires}${g}</svg>`;
  }
  function renderCircuit() {
    if (!$('cN1').options.length) circPopulate();
    const [n1, n2] = circTargets(); const nm = i => S.spins[i] ? S.spins[i].name : '?';
    const G = C.gates; const T = k => G[k] ? G[k].T : 0;
    $('circSeq').innerHTML = circuitSVG('seq', nm(n1), nm(n2), { T1: T('G1'), T2: T('G2') });
    $('circJoint').innerHTML = circuitSVG('joint', nm(n1), nm(n2), { T1: T('G1'), T12: T('G12') });
    const tot = (a, b) => a && b ? ` · ${((a + b) / 1000).toFixed(2)} ms` : '';
    $('cSeqBadge').textContent = `${3 * S.N} electron π pulses${tot(2 * T('G1'), T('G2'))}`;
    $('cJointBadge').textContent = `${2 * S.N} electron π pulses${tot(T('G1'), T('G12'))}`;
    let h = '<thead><tr><th>Gate</th><th>Target</th><th><span class="nc">τ′ (µs)</span></th><th><span class="nc">T (µs)</span></th><th><span class="nc">λ</span></th><th>DDRF F</th><th>GRAPE F</th></tr></thead><tbody>';
    [['G1', `CeROT · ${nm(n1)}`, 'also inside C₁ROTₑ'], ['G2', `CeROT · ${nm(n2)}`, 'sequential only'], ['G12', 'dual-tone DDRF', 'joint only']].forEach(([k, name, note]) => {
      const g = G[k]; const lam = C.lams[k];
      h += `<tr><td class="name">${name} <span style="color:var(--muted);font-weight:400;font-size:12px">${note}</span></td><td>${k === 'G12' ? nm(n1) + ' + ' + nm(n2) : nm(k === 'G1' ? n1 : n2)}</td>` +
        (g ? `<td>${g.tauA.toFixed(3)}</td><td>${g.T.toFixed(0)}</td><td>${lam != null ? lam.toFixed(4) : '…'}</td><td>${g.Fd.toFixed(5)}</td><td>${g.Fg != null ? g.Fg.toFixed(5) : '—'}</td>` : '<td colspan="5" style="text-align:center;color:var(--muted);font-family:var(--sans)">not prepared yet</td>') + '</tr>';
    });
    $('cGates').innerHTML = h + '</tbody>';
    const G12 = G.G12;
    if (G12) {
      const tn = G12.tones; const pts = (P, c) => { const o = []; tn[c].slices.forEach((sl, j) => { const a = toK(Math.hypot(P.u[tn[c].off + j], P.v[tn[c].off + j])); o.push([sl[0], a], [sl[0] + sl[1], a]); }); return o; };
      const ser = [];
      [0, 1].forEach(c => ser.push({ pts: pts(G12.d, c), color: css(c ? '--tone2' : '--grape'), dash: [4, 4], width: 1.2, label: 'DDRF ' + nm(tn[c].n), fmt: v => v.toFixed(3) + ' kHz' }));
      if (G12.g) [0, 1].forEach(c => ser.push({ pts: pts(G12.g, c), color: css(c ? '--tone2' : '--grape'), width: 1.8, label: 'GRAPE ' + nm(tn[c].n), fmt: v => v.toFixed(3) + ' kHz' }));
      $('lgT1').textContent = `${nm(tn[0].n)} tone · ${toK(tn[0].wrf).toFixed(1)} kHz`; $('lgT2').textContent = `${nm(tn[1].n)} tone · ${toK(tn[1].wrf).toFixed(1)} kHz`;
      plot($('cvDual'), { h: 200, xr: [0, G12.T], yr: [0, Math.max(S.Omax, ...G12.d.Oms.map(toK)) * 1.1], ylabel: 'amp (kHz)', xlabel: 'time (µs)', xname: 't', xunit: ' µs', xfmt: v => (+v).toFixed(0), yfmt: v => v.toFixed(1), series: ser });
    } else plot($('cvDual'), { h: 200, xr: [0, 1000], yr: [0, S.Omax], ylabel: 'amp (kHz)', xlabel: 'time (µs)', series: [], post: (ctx, sc) => { ctx.fillStyle = css('--muted'); ctx.font = '12px ' + css('--sans').split(',')[0]; ctx.textAlign = 'center'; ctx.fillText('Optimise the dual-drive gate to see its two tones', (sc.X0 + sc.X1) / 2, (sc.Y0 + sc.Y1) / 2); } });
    const R = C.results; const cell = (a, b, d = 4) => `${a.toFixed(d)}<br><span style="color:var(--muted);font-size:11px">${b.toFixed(d)}</span>`;
    let r = '<thead><tr><th>Circuit</th><th><span class="nc">π</span> pulses</th><th>Time <span class="nc">(ms)</span></th><th>State F</th><th>Bell F <span class="nc">n₁n₂</span></th><th>Negativity</th><th>Electron purity</th></tr></thead><tbody>';
    RUNS.forEach(([id, name]) => {
      const x = R[id];
      r += `<tr><td class="name">${name}</td>` + (x ? `<td>${x.nPi}</td><td>${(x.T / 1000).toFixed(2)}</td><td>${cell(x.noisy.F, x.clean.F)}</td><td>${cell(x.noisy.F12, x.clean.F12)}</td><td>${cell(x.noisy.neg, x.clean.neg, 3)}</td><td>${cell(x.noisy.purE, x.clean.purE, 3)}</td>` : '<td colspan="6" style="text-align:center;color:var(--muted);font-family:var(--sans)">run the optimisation above</td>') + '</tr>';
    });
    $('cRes').innerHTML = r + '</tbody>';
    renderTomo(); renderBC();
  }
  function renderTomo() {
    const avail = RUNS.filter(([id]) => C.results[id]);
    if (!C.results[C.show] && avail.length) C.show = avail[avail.length - 1][0];
    $('tSel').innerHTML = RUNS.map(([id, name]) => `<button type="button" data-run="${id}" aria-pressed="${id === C.show}" ${C.results[id] ? '' : 'disabled'}>${name}</button>`).join('');
    const x = C.results[C.show];
    const bl = ['0↑↑', '0↑↓', '0↓↑', '0↓↓', '1↑↑', '1↑↓', '1↓↑', '1↓↓'];
    const zero = Array.from({ length: 8 }, () => Array.from({ length: 8 }, () => [0, 0]));
    const met = x ? ($('tNoise').checked ? x.noisy : x.clean) : null;
    const Ri = C.ideal ? C.ideal.Ri : zero;
    const Rm = met ? met.R : Ri;
    const vals = (Math.max(120, $('tReS').parentElement.clientWidth) - 24) / 8 > 34;
    heat($('tReS'), Rm.map(r => r.map(z => z[0])), bl, { values: vals, vmax: 0.5, name: 'Re ρ', labW: 34 });
    heat($('tImS'), Rm.map(r => r.map(z => z[1])), bl, { values: vals, vmax: 0.5, name: 'Im ρ', labW: 34 });
    heat($('tReI'), Ri.map(r => r.map(z => z[0])), bl, { values: vals, vmax: 0.5, name: 'Re ρ ideal', labW: 34 });
    heat($('tImI'), Ri.map(r => r.map(z => z[1])), bl, { values: vals, vmax: 0.5, name: 'Im ρ ideal', labW: 34 });
    $('tSub').innerHTML = x ? `${RUNS.find(r => r[0] === C.show)[1]}: state F = ${met.F.toFixed(4)}, Bell F(n₁n₂) = ${met.F12.toFixed(4)}, negativity ${met.neg.toFixed(3)} (0.5 for a Bell state), electron purity ${met.purE.toFixed(3)}. Shown after the best virtual-Z frame on each qubit.` : 'Ideal target state shown on both sides until a circuit has been simulated.';
    const pI = C.ideal ? C.ideal.pauliI : [], pS = met ? met.paulis : pI;
    const cv = $('tPauli'); const { ctx, w, h } = setup(cv, 300);
    const X0 = 40, X1 = w - 8, Y0 = h - 30, Y1 = 10, n = pI.length || 15, bw = (X1 - X0) / n;
    const sy = v => Y1 + (1 - v) / 2 * (Y0 - Y1);
    ctx.font = '11px ' + css('--mono').split(',')[0]; ctx.textAlign = 'right'; ctx.textBaseline = 'middle'; ctx.fillStyle = css('--muted');
    [-1, -0.5, 0, 0.5, 1].forEach(v => { const yy = Math.round(sy(v)) + .5; ctx.strokeStyle = v ? css('--line-2') : css('--line'); ctx.beginPath(); ctx.moveTo(X0, yy); ctx.lineTo(X1, yy); ctx.stroke(); ctx.fillText(String(v), X0 - 6, yy); });
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    pI.forEach(([lab, vi], i) => {
      const cx = X0 + bw * (i + 0.5), vs = pS[i] ? pS[i][1] : 0;
      ctx.fillStyle = css('--grape'); const y0 = sy(0), y1 = sy(vs); ctx.fillRect(cx - bw * 0.3, Math.min(y0, y1), bw * 0.6, Math.max(1, Math.abs(y1 - y0)));
      ctx.strokeStyle = css('--ink'); ctx.lineWidth = 1.5; const yi = sy(vi); ctx.strokeRect(cx - bw * 0.38, Math.min(y0, yi), bw * 0.76, Math.max(0.5, Math.abs(yi - y0)));
      ctx.fillStyle = css('--ink-2'); ctx.fillText(lab, cx, Y0 + 6);
    });
  }

  // ---------- circuit Bloch evolution ----------
  const BC = { mode: 'joint', grape: true, idx: -1, playing: false, data: null, sig: null, tok: 0, view: { az: -0.9, el: 0.35 } };
  function bcSig() {
    const keys = BC.mode === 'joint' ? ['G12', 'G1'] : ['G1', 'G2'];
    return [C.key, BC.mode, BC.grape, $('cPrep').value, $('cEps').value, $('cT2').value, ...keys.map(k => C.gates[k] ? C.gates[k].tauA + ':' + (C.gates[k].Fg || 0) : '-')].join('|');
  }
  async function bcEnsure() {
    const sig = bcSig();
    if (BC.sig === sig) return;
    const tok = ++BC.tok;
    let D; try { D = await api('circuit_bloch', { S, C: circSettings(), gates: C.gates, mode: BC.mode, grape: BC.grape }); } catch (e) { serverError(e); return; }
    if (tok !== BC.tok) return;
    BC.data = D; BC.sig = sig;
    if (D) { if (BC.idx < 0 || BC.idx >= D.tlAll.length) BC.idx = D.tlAll.length - 1; $('bcT').max = String(D.tlAll.length - 1); $('bcT').value = String(BC.idx); }
    bcDraw();
  }
  function drawBlochGen(cv, trails, cur, ideal) {
    const size = Math.min(260, cv.parentElement.clientWidth || 260);
    const { ctx, P, R, cx, cy } = blochFrame(cv, BC.view, size);
    drawSphere(ctx, P, R, cx, cy, ['|0⟩', '|1⟩']);
    trails.forEach(tr => { ctx.strokeStyle = tr.color; ctx.lineWidth = tr.width || 1.6; ctx.setLineDash(tr.dash || []);
      for (let i = 1; i < tr.pts.length; i++) { const a = P(...tr.pts[i - 1]), c = P(...tr.pts[i]); ctx.globalAlpha = (tr.alpha || 1) * (c[2] > 0 ? 0.35 : 1); ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(c[0], c[1]); ctx.stroke(); }
      ctx.setLineDash([]); ctx.globalAlpha = 1; });
    if (ideal) { const q = P(...ideal); ctx.strokeStyle = css('--ink'); ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(q[0], q[1], 5.5, 0, TP); ctx.stroke(); }
    if (cur) { const o = P(0, 0, 0), q = P(...cur); ctx.strokeStyle = css('--grape'); ctx.lineWidth = 2.2; ctx.beginPath(); ctx.moveTo(o[0], o[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
      ctx.fillStyle = css('--surface'); ctx.beginPath(); ctx.arc(q[0], q[1], 6, 0, TP); ctx.fill(); ctx.fillStyle = css('--grape'); ctx.beginPath(); ctx.arc(q[0], q[1], 4.5, 0, TP); ctx.fill(); }
  }
  // ----- gate view: conditional nuclear trajectories of the circuit's DDRF gates -----
  const GV = { sel: null, cache: {}, tok: 0 };
  function gvGates() { return BC.mode === 'joint' ? [['G12', 'Dual-tone DDRF'], ['G1', 'CeROT₁ (in C₁ROTₑ)']] : [['G1', 'CeROT · n₁'], ['G2', 'CeROT · n₂']]; }
  async function renderGV() {
    const list = gvGates(); if (!list.some(x => x[0] === GV.sel)) GV.sel = list[0][0];
    const [n1, n2] = circTargets(); const nm = i => S.spins[i] ? S.spins[i].name : '?';
    $('gvSel').innerHTML = list.map(([k, l]) => `<button type="button" data-g="${k}" aria-pressed="${k === GV.sel}" ${C.gates[k] ? '' : 'disabled'}>${l.replace('n₁', nm(n1)).replace('n₂', nm(n2))}</button>`).join('');
    $('gvC1').textContent = 'n₁ · ' + nm(n1); $('gvC2').textContent = 'n₂ · ' + nm(n2); $('gvL1').textContent = nm(n1) + ' (solid)'; $('gvL2').textContent = nm(n2) + ' (dashed)';
    const G = C.gates[GV.sel];
    if (!G) { plot($('cvGv'), { h: 240, xr: [0, 1], yr: [-1.05, 1.05], series: [] }); ['gvB1', 'gvB2'].forEach(id => drawBlochGen($(id), [], null, null)); $('gvR1').textContent = $('gvR2').textContent = 'optimise the gates above first'; return; }
    const useG = BC.grape && !!G.g;
    const key = [C.key, GV.sel, useG, G.tauA, G.Fg || 0].join('|');
    if (!GV.cache[key]) {
      const tok = ++GV.tok;
      let r; try { r = await api('gate_view', { S, C: circSettings(), gates: C.gates, key: GV.sel, grape: useG }); } catch (e) { serverError(e); return; }
      if (tok !== GV.tok || !r) return;
      GV.cache[key] = r;
    }
    gvDraw(GV.cache[key], nm(n1), nm(n2));
  }
  function gvDraw(r, name1, name2) {
    GV.last = [r, name1, name2];
    const T1 = r.T1, T2 = r.T2, e0 = css('--e0'), e1 = css('--e1');
    const ser = [];
    [[T1, [], name1], [T2, [5, 4], name2]].forEach(([T, dash, name]) => [0, 1].forEach(b => ser.push({ pts: T[b].map(p => [p[0], p[3]]), color: b ? e1 : e0, dash, width: dash.length ? 1.4 : 1.9, label: `${name} · e=|${b}⟩`, fmt: v => v.toFixed(3) })));
    plot($('cvGv'), { h: 250, xr: [0, r.T], yr: [-1.05, 1.05], yticks: [-1, -0.5, 0, 0.5, 1], ylabel: '⟨σz⟩', xlabel: 'time in gate (µs)', xname: 't', xunit: ' µs', xfmt: v => (+v).toFixed(0), series: ser });
    [[T1, 'gvB1', 'gvR1'], [T2, 'gvB2', 'gvR2']].forEach(([T, id, rd]) => {
      drawBlochGen($(id), [{ pts: T[0].map(p => p.slice(1)), color: e0, width: 1.5 }, { pts: T[1].map(p => p.slice(1)), color: e1, width: 1.5 }], null, null);
      const z = b => T[b][T[b].length - 1][3]; $(rd).textContent = `end ⟨σz⟩: e=|0⟩ ${z(0).toFixed(3)} · e=|1⟩ ${z(1).toFixed(3)}`;
    });
  }
  function renderBC() {
    $('bcSeq').setAttribute('aria-pressed', String(BC.mode === 'seq')); $('bcJnt').setAttribute('aria-pressed', String(BC.mode === 'joint'));
    $('bcD').setAttribute('aria-pressed', String(!BC.grape)); $('bcG').setAttribute('aria-pressed', String(BC.grape));
    const [n1, n2] = circTargets(); $('bcN1l').textContent = 'n₁ · ' + (S.spins[n1] ? S.spins[n1].name : ''); $('bcN2l').textContent = 'n₂ · ' + (S.spins[n2] ? S.spins[n2].name : '');
    renderGV();
    if (BC.sig !== bcSig()) { BC.data = null; bcDraw(); bcEnsure(); } else bcDraw();
  }
  function bcDraw() {
    const D = BC.data;
    if (!D) {
      ['bcE', 'bcN1', 'bcN2'].forEach(id => drawBlochGen($(id), [], null, null)); ['bcRe', 'bcRn1', 'bcRn2'].forEach(id => $(id).textContent = '');
      $('bcTime').textContent = 'Optimise or prepare the gates above to see the evolution.';
      plot($('cvBcP'), { h: 220, xr: [0, 1], yr: [0.5, 1], series: [] }); plot($('cvBud'), { h: 220, xr: [0, 1], yr: [0, 1], series: [] }); $('bcBudSub').textContent = ''; return;
    }
    const k = Math.max(0, Math.min(D.tlAll.length - 1, BC.idx)); const p = D.tlAll[k];
    const kI = Math.min(D.tlI.length - 1, Math.round(k * (D.tlI.length - 1) / (D.tlAll.length - 1)));
    const trail = (tl, q, upto, col, extra) => ({ pts: tl.slice(0, upto + 1).map(x => x[q]), color: col, ...extra });
    [['bcE', 'e', 'bcRe'], ['bcN1', 'n1', 'bcRn1'], ['bcN2', 'n2', 'bcRn2']].forEach(([id, q, rd]) => {
      drawBlochGen($(id), [
        { pts: D.tlI.map(x => x[q]), color: css('--base'), dash: [4, 3], width: 1.2, alpha: 0.9 },
        { pts: D.tlAll.map(x => x[q]), color: css('--grape'), width: 1.2, alpha: 0.18 },
        trail(D.tlAll, q, k, css('--grape'), { width: 1.8 })], p[q], D.tlI[kI][q]);
      const r = p[q]; $(rd).textContent = `(${r.map(v => v.toFixed(2)).join(', ')}) · |r| = ${Math.hypot(...r).toFixed(3)}`;
    });
    const seg = D.segs.find(sg => p.t <= sg.t1 + 1e-9) || D.segs[D.segs.length - 1];
    const nm = sgl => ({ G1: 'CeROT · ' + S.spins[D.n1].name, G2: 'CeROT · ' + S.spins[D.n2].name, G12: 'dual-tone DDRF', G1c: 'CeROT₁ inside C₁ROTₑ' })[sgl] || sgl;
    $('bcTime').textContent = `t = ${p.t.toFixed(0)} µs · ${nm(seg.label)} · purity ${p.purity.toFixed(4)}${D.grape ? '' : ' · DDRF pulses'}`;
    const Tm = D.tlAll[D.tlAll.length - 1].t;
    const mn = Math.min(...D.tlAll.map(x => x.purity), ...D.tlN.map(x => x.purity), ...D.tlX.map(x => x.purity));
    const lo = Math.max(0, Math.floor((mn - 0.02) * 20) / 20);
    plot($('cvBcP'), { h: 240, padTop: 16, xr: [0, Tm], yr: [lo, 1.0], ny: 4, ylabel: 'purity', xlabel: 'circuit time (µs)', xname: 't', xunit: ' µs', xfmt: v => (+v).toFixed(0), yfmt: v => v.toFixed(2),
      pre: (ctx, sc) => { D.segs.forEach(sg => { const x0 = sc.sx(sg.t0), x1 = sc.sx(sg.t1); if (sg.kind === 'loc') { ctx.fillStyle = css('--line-2'); ctx.fillRect(x0, sc.Y1 - 14, Math.max(1, x1 - x0), sc.Y0 - sc.Y1 + 14); }
          ctx.strokeStyle = css('--line'); ctx.beginPath(); ctx.moveTo(Math.round(x1) + .5, sc.Y1 - 14); ctx.lineTo(Math.round(x1) + .5, sc.Y0); ctx.stroke();
          if (sg.kind === 'gate') { ctx.fillStyle = css('--ink-2'); ctx.font = '10.5px ' + css('--sans').split(',')[0]; ctx.textAlign = 'center'; ctx.textBaseline = 'top'; ctx.fillText(nm(sg.label), (x0 + x1) / 2, sc.Y1 - 13); } });
        const xc = Math.round(sc.sx(p.t)) + .5; ctx.strokeStyle = css('--grape'); ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(xc, sc.Y1); ctx.lineTo(xc, sc.Y0); ctx.stroke(); ctx.lineWidth = 1; },
      series: [{ pts: D.tlN.map(x => [x.t, x.purity]), color: css('--base'), dash: [5, 4], width: 1.4, label: 'electron noise only', fmt: v => v.toFixed(4) },
        { pts: D.tlX.map(x => [x.t, x.purity]), color: css('--tone2'), width: 1.6, label: 'crosstalk only', fmt: v => v.toFixed(4) },
        { pts: D.tlAll.map(x => [x.t, x.purity]), color: css('--ink'), width: 1.8, label: 'all effects', fmt: v => v.toFixed(4) }] });
    const top = D.bud.slice(0, 10), cv = $('cvBud'); const { ctx, w } = setup(cv, 240);
    $('bcBudSub').innerHTML = `No electron noise. Bare system (${S.spins[D.n1].name}, ${S.spins[D.n2].name}, electron): F = ${D.F0.toFixed(5)}; with all ${S.spins.length - 2} bystanders: F = ${D.Fall.toFixed(5)}. Bars: F lost when only that bystander is added.`;
    const X0 = 58, X1 = w - 60, rowH = 21, lg = v => Math.log10(Math.max(v, 1e-7)); const a = -7, b = Math.max(-1, Math.ceil(lg(top.length ? top[0][1] : 1e-3)));
    const sx = v => X0 + (lg(v) - a) / (b - a) * (X1 - X0);
    ctx.font = '11px ' + css('--mono').split(',')[0]; ctx.textBaseline = 'middle';
    for (let e = a; e <= b; e++) { const x = Math.round(X0 + (e - a) / (b - a) * (X1 - X0)) + .5; ctx.strokeStyle = css('--line-2'); ctx.beginPath(); ctx.moveTo(x, 4); ctx.lineTo(x, 4 + rowH * 10); ctx.stroke(); ctx.fillStyle = css('--muted'); ctx.textAlign = 'center'; ctx.fillText('10⁻' + sup(-e), x, 4 + rowH * 10 + 10); }
    top.forEach(([name, v], i) => { const y = 4 + rowH * i; ctx.fillStyle = css('--ink'); ctx.textAlign = 'right'; ctx.fillText(name, X0 - 6, y + rowH / 2);
      const x1 = sx(v); ctx.fillStyle = css('--tone2'); ctx.fillRect(X0, y + 4, Math.max(1, x1 - X0), rowH - 8);
      ctx.fillStyle = css('--ink-2'); ctx.textAlign = 'left'; ctx.fillText(v < 1e-7 ? '<10⁻⁷' : v.toExponential(1), Math.max(x1, X0) + 5, y + rowH / 2); });
  }
  function bcPlay() {
    if (!BC.data) return; BC.playing = !BC.playing; $('bcPlay').textContent = BC.playing ? '❚❚ Pause' : '▶ Play';
    if (BC.playing && BC.idx >= BC.data.tlAll.length - 1) BC.idx = 0;
    let last = performance.now();
    const stepF = now => { if (!BC.playing || !BC.data) return; const n = BC.data.tlAll.length; const adv = Math.max(1, Math.round((now - last) / 1000 * n / 8)); if (now - last > 30) { BC.idx = Math.min(n - 1, BC.idx + adv); last = now; $('bcT').value = String(BC.idx); bcDraw(); }
      if (BC.idx >= n - 1) { BC.playing = false; $('bcPlay').textContent = '▶ Play'; return; } requestAnimationFrame(stepF); };
    requestAnimationFrame(stepF);
  }

  // =====================================================================
  // 8. Events
  // =====================================================================
  function dragSphere(cv, v, redraw) {
    let drag = null;
    cv.addEventListener('pointerdown', e => { drag = [e.clientX, e.clientY, v.az, v.el]; cv.setPointerCapture(e.pointerId); });
    cv.addEventListener('pointermove', e => { if (!drag) return; v.az = drag[2] + (e.clientX - drag[0]) * 0.01; v.el = Math.max(-1.4, Math.min(1.4, drag[3] + (e.clientY - drag[1]) * 0.01)); redraw(); });
    cv.addEventListener('pointerup', () => { drag = null; });
  }
  function setTauKeepScan(tau) { S.tau = tau; $('tau').value = S.tau; const sd = scanData; onSystemChange(); scanData = sd; renderScan(); }
  function bind() {
    $('preset').addEventListener('change', e => loadPreset(e.target.value).catch(serverError));
    ['B', 'ms', 'N', 'theta', 'resBranch', 'M', 'dt'].forEach(id => $(id).addEventListener('change', () => { readInputs(); onSystemChange(); }));
    $('tau').addEventListener('change', () => { readInputs(); setTauKeepScan(S.tau); }); // the τ scan does not depend on τ
    ['Omax', 'lr', 'iters'].forEach(id => $(id).addEventListener('change', () => { readGrapeInputs(); renderConv(); renderSeq(); }));
    ['ampPct', 'detK'].forEach(id => $(id).addEventListener('change', () => { readGrapeInputs(); refresh(); })); // ensemble F of the DDRF start
    $('snap').addEventListener('click', async () => {
      readInputs();
      try { const r = await api('snap', { S }); setTauKeepScan(r.tau); } catch (e) { serverError(e); }
    });
    $('zeroArea').addEventListener('change', () => { readInputs(); scanData = null; onSystemChange(); $('snap').textContent = S.zeroArea ? 'Find best τ' : 'Snap τ to sweet spot'; });
    $('tpi').addEventListener('change', () => { readInputs(); onSystemChange(); });
    $('kappa').addEventListener('change', () => { S.kappa = Math.max(0, +$('kappa').value || 0); refresh(); });
    $('addSpin').addEventListener('click', () => { const iso = S.spins[0].iso; S.spins.push({ name: (iso === '29Si' ? 'Si' : 'C') + (S.spins.length + 1), iso, Apar: 15, Aperp: 10, role: 'bystander' }); renderSpinTable(); onSystemChange(); });
    $('bbD').addEventListener('click', () => { benchPulse = 'ddrf'; renderBench(); });
    $('bbG').addEventListener('click', () => { benchPulse = 'grape'; renderBench(); });
    $('bSpin').addEventListener('change', renderBench);
    $('bMode').addEventListener('change', renderBench);
    ['mReU', 'mImU', 'mReV', 'mImV', 'mR', 'mRE'].forEach(id => heatHover($(id)));
    hoverable($('cvAmpl'));
    $('bCopy').addEventListener('click', () => {
      const txt = JSON.stringify(benchLast, null, 1);
      try { navigator.clipboard.writeText(txt).then(() => { $('bCopyMsg').textContent = 'Copied'; }, () => { $('bCopyMsg').textContent = 'Clipboard blocked'; }); } catch (e) { $('bCopyMsg').textContent = 'Clipboard blocked'; }
    });
    $('method').addEventListener('change', syncMethod);
    ['method', 'lam'].forEach(id => $(id).addEventListener('change', () => { readGrapeInputs(); }));
    $('cInd').addEventListener('click', () => circRun('ind'));
    $('cJoint').addEventListener('click', () => circRun('joint'));
    $('cStop').addEventListener('click', () => { if (C.job) C.job.stop(); });
    ['cN1', 'cN2', 'cTau'].forEach(id => $(id).addEventListener('change', () => { if (C.busy && C.job) C.job.stop(); C.userPicked = true; C.names = [S.spins[+$('cN1').value].name, S.spins[+$('cN2').value].name]; circCheck(); renderCircuit(); circCompute(); }));
    ['cEps', 'cT2'].forEach(id => $(id).addEventListener('change', () => circCompute()));
    $('tNoise').addEventListener('change', renderTomo);
    $('cPrep').addEventListener('change', () => circCompute());
    $('bcSeq').addEventListener('click', () => { BC.mode = 'seq'; BC.idx = -1; renderBC(); });
    $('bcJnt').addEventListener('click', () => { BC.mode = 'joint'; BC.idx = -1; renderBC(); });
    $('bcD').addEventListener('click', () => { BC.grape = false; BC.idx = -1; renderBC(); });
    $('bcG').addEventListener('click', () => { BC.grape = true; BC.idx = -1; renderBC(); });
    $('bcPlay').addEventListener('click', bcPlay);
    $('gvSel').addEventListener('click', e => { const b = e.target.closest('button[data-g]'); if (b && !b.disabled) { GV.sel = b.dataset.g; renderGV(); } });
    ['gvB1', 'gvB2'].forEach(id => dragSphere($(id), BC.view, () => { if (GV.last) gvDraw(...GV.last); }));
    hoverable($('cvGv'));
    $('bcT').addEventListener('input', () => { BC.idx = +$('bcT').value; bcDraw(); });
    $('cvBcP').addEventListener('click', e => { const cv = $('cvBcP'); if (!cv._sc || !BC.data) return; const r = cv.getBoundingClientRect(); const t = cv._sc.inv(e.clientX - r.left); let best = 0; BC.data.tlAll.forEach((p, i) => { if (Math.abs(p.t - t) < Math.abs(BC.data.tlAll[best].t - t)) best = i; }); BC.idx = best; $('bcT').value = String(best); bcDraw(); });
    hoverable($('cvBcP'));
    ['bcE', 'bcN1', 'bcN2'].forEach(id => dragSphere($(id), BC.view, bcDraw));
    $('tSel').addEventListener('click', e => { const b = e.target.closest('button[data-run]'); if (b && !b.disabled) { C.show = b.dataset.run; renderTomo(); } });
    ['tReS', 'tImS', 'tReI', 'tImI'].forEach(id => heatHover($(id)));
    hoverable($('cvDual'));
    $('run').addEventListener('click', runGrape);
    $('stop').addEventListener('click', () => { if (grapeJob) grapeJob.stop(); });
    $('reset').addEventListener('click', () => { if (running && grapeJob) grapeJob.stop(); sysTok++; grape = null; grapeReady = false; resG = null; gver++; $('gStatus').textContent = 'Starts from the analytic DDRF pulse.'; refresh(); });
    $('scan').addEventListener('click', runScan);
    $('trajSpin').addEventListener('change', renderTraj);
    $('bD').addEventListener('click', () => { blochMode = 'ddrf'; renderTraj(); });
    $('bG').addEventListener('click', () => { blochMode = 'grape'; renderTraj(); });
    $('copy').addEventListener('click', () => {
      const txt = W.csv; const fb = $('copyFallback');
      const fallback = () => { fb.hidden = false; fb.value = txt; fb.focus(); fb.select(); $('copyMsg').textContent = 'Clipboard blocked. Text selected below.'; };
      try { navigator.clipboard.writeText(txt).then(() => { $('copyMsg').textContent = (grape ? 'GRAPE' : 'DDRF') + ' pulse copied'; fb.hidden = true; }, fallback); } catch (e) { fallback(); }
    });
    $('exportWave').addEventListener('click', async () => {
      const status = $('waveStatus');
      if (running || !grapeReady || !grape) {
        status.textContent = 'Complete or stop a GRAPE run before exporting.';
        return;
      }
      $('exportWave').disabled = true;
      status.textContent = 'Saving…';
      try {
        const result = await api('export_wave', { S, grape: grapeObj(), filename: $('waveName').value.trim() });
        status.textContent = 'Saved: ' + result.path;
      } catch (e) {
        status.textContent = 'Export failed: ' + e.message;
      } finally {
        $('exportWave').disabled = false;
      }
    });
    $('cvScan').addEventListener('click', e => { const cv = $('cvScan'); if (!cv._sc) return; const r = cv.getBoundingClientRect(); const px = e.clientX - r.left;
      if (px < cv._sc.X0 || px > cv._sc.X1) return; setTauKeepScan(+cv._sc.inv(px).toFixed(3)); });
    ['cvAmp', 'cvPh', 'cvSpec', 'cvConv', 'cvTraj', 'cvScan', 'cvXw', 'cvXs'].forEach(id => hoverable($(id)));
    dragSphere($('cvBloch'), view, drawBloch);
    let rt; const rerender = () => { clearTimeout(rt); rt = setTimeout(() => { renderAll(); }, 120); };
    window.addEventListener('resize', rerender);
    try { matchMedia('(prefers-color-scheme: dark)').addEventListener('change', rerender); } catch (e) { }
  }

  // Opened as a file (double-click on index.html): a browser cannot start Python, but if the
  // server is already running we can jump to it.
  async function findServer() {
    for (let port = 8000; port < 8020; port++) {
      try {
        await fetch(`http://localhost:${port}/index.html`, { mode: 'no-cors', cache: 'no-store' }); // rejects if nothing listens
        return port;
      } catch (e) { /* nothing on this port */ }
    }
    return null;
  }
  async function start() {
    if (location.protocol === 'file:') {
      const port = await findServer();
      if (port) { location.replace(`http://localhost:${port}/`); return; }
      showNoServer(); return;
    }
    bind(); loadPreset('nv').catch(serverError);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
