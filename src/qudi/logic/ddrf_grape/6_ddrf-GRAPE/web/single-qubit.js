(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const ids = ['B', 'D', 'ms', 'branch', 'conditionState', 'theta', 'M', 'duration', 'Omax',
    'focus', 'fidelityTarget', 'minDuration', 'maxDuration', 'durationSteps', 'method', 'lam',
    'iters', 'lr', 'dt', 'ampPct', 'detK'];
  const electronPairs = {
    nv: [['0,-1', '0 / −1'], ['0,1', '0 / +1']],
    nvc: [['0,-1', '0 / −1'], ['0,1', '0 / +1']],
    v2: [['0.5,-0.5', '+½ / −½'], ['-0.5,-1.5', '−½ / −³⁄₂'], ['1.5,0.5', '+³⁄₂ / +½']],
    kuna: [['0.5,-0.5', '+½ / −½'], ['-0.5,-1.5', '−½ / −³⁄₂'], ['1.5,0.5', '+³⁄₂ / +½']]
  };
  let spins = [], result = null, resultSettings = null, job = null, version = 0, presetToken = 0;
  const number = id => {
    const text = $(id).value;
    const value = text === '' ? NaN : Number(text);
    if (!Number.isFinite(value)) throw new Error('Enter a finite value for ' + id + '.');
    return value;
  };
  async function api(name, body) {
    const response = await fetch('/api/' + name, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Server request failed.');
    return data;
  }
  function option(select, value, text) {
    const el = document.createElement('option');
    el.value = String(value); el.textContent = text; select.appendChild(el);
  }
  function fill(select, choices, previous) {
    select.replaceChildren();
    choices.forEach(([value, text]) => option(select, value, text));
    if (choices.some(([value]) => String(value) === String(previous))) select.value = String(previous);
  }
  function invalidate() {
    version++;
    result = null;
    resultSettings = null;
    $('copy').disabled = true;
    $('exportWave').disabled = true;
    $('waveStatus').textContent = '';
    $('csv').hidden = true;
    ['plainF', 'grapeF', 'time', 'rabi', 'carrier'].forEach(id => { $(id).textContent = '—'; });
    $('plainEns').textContent = ''; $('grapeEns').textContent = '';
    $('status').textContent = job ? 'Settings changed; stopping previous calculation.' : 'Settings changed. Evaluate or run GRAPE.';
    if (job) stop();
    drawAll();
  }
  function selectSpins() {
    const target = $('target').value || 'electron';
    const condition = $('condition').value || 'none';
    const included = spins.map((s, i) => [s, i]).filter(([s]) => s.include);
    fill($('target'), [['electron', 'Electron'], ...included.map(([s, i]) => [i, s.name])], target);
    const allowed = included.filter(([, i]) => String(i) !== $('target').value);
    fill($('condition'), [['none', 'None'], ...allowed.map(([s, i]) => [i, s.name])], condition);
    $('branch').disabled = $('target').value === 'electron';
    $('conditionState').disabled = $('condition').value === 'none';
    const dim = ($('preset').value === 'nv' || $('preset').value === 'nvc' ? 3 : 4) * Math.pow(2, included.length);
    const omitted = spins.length - included.length;
    $('spinWarning').textContent = `Included: ${included.length}; omitted: ${omitted}; Hilbert dimension: ${dim} (maximum 32).` +
      (omitted ? ' Omitted spins and their transitions are not simulated.' : '') +
      (dim > 32 ? ' Deselect spins before calculating.' : '');
  }
  function renderSpins() {
    const tbody = $('spinTbl').querySelector('tbody');
    tbody.replaceChildren();
    spins.forEach((s, i) => {
      const tr = document.createElement('tr');
      function cell(el) { const td = document.createElement('td'); td.appendChild(el); tr.appendChild(td); }
      const include = document.createElement('input');
      include.type = 'checkbox'; include.checked = s.include; include.setAttribute('aria-label', 'Include ' + s.name);
      include.addEventListener('change', () => { s.include = include.checked; selectSpins(); invalidate(); });
      cell(include);
      const name = document.createElement('input');
      name.value = s.name; name.setAttribute('aria-label', 'Spin name');
      name.addEventListener('change', () => { s.name = name.value.trim() || 'Spin ' + (i + 1); selectSpins(); invalidate(); });
      cell(name);
      const iso = document.createElement('select');
      fill(iso, [['13C', '¹³C'], ['29Si', '²⁹Si']], s.iso);
      iso.setAttribute('aria-label', 'Isotope');
      iso.addEventListener('change', () => { s.iso = iso.value; invalidate(); });
      cell(iso);
      ['Apar', 'Aperp'].forEach(key => {
        const el = document.createElement('input'); el.type = 'number'; el.step = '0.1'; el.value = s[key];
        el.setAttribute('aria-label', key);
        el.addEventListener('change', () => { s[key] = el.valueAsNumber; invalidate(); });
        cell(el);
      });
      const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '×';
      remove.setAttribute('aria-label', 'Remove ' + s.name);
      remove.addEventListener('click', () => { spins.splice(i, 1); renderSpins(); invalidate(); });
      cell(remove); tbody.appendChild(tr);
    });
    selectSpins();
  }
  async function loadPreset() {
    invalidate();
    const token = ++presetToken;
    try {
      const p = await api('single_preset', { key: $('preset').value });
      if (token !== presetToken) return;
      $('B').value = p.B;
      $('D').value = p.preset === 'nv' || p.preset === 'nvc' ? 2870 : 35;
      fill($('ms'), electronPairs[p.preset], p.ms);
      $('theta').value = p.theta;
      $('M').value = p.M;
      $('Omax').value = p.Omax;
      $('branch').value = p.resBranch;
      $('ampPct').value = Math.max(3, p.ampPct);
      $('detK').value = Math.max(1, p.detK);
      $('method').value = p.method;
      $('lr').value = p.lr;
      $('lam').value = p.lam;
      $('iters').value = p.iters;
      $('minDuration').value = p.preset === 'kuna' ? 40 : 100;
      $('maxDuration').value = p.preset === 'kuna' ? 100 : 400;
      $('duration').value = 100;
      let chosen = p.spins.findIndex(s => s.role === 'target');
      if (chosen < 0) chosen = 0;
      let other = p.spins.findIndex((s, i) => i !== chosen && s.name === 'Si1');
      if (other < 0) other = p.spins.findIndex((s, i) => i !== chosen);
      spins = p.spins.map((s, i) => ({ ...s, include: i === chosen || i === other }));
      $('target').replaceChildren(); option($('target'), chosen, 'Target');
      $('condition').replaceChildren(); option($('condition'), 'none', 'None');
      renderSpins();
      $('status').textContent = 'Choose the included register and evaluate the reference pulse.';
    } catch (e) { $('status').textContent = e.message; }
  }
  function settings() {
    const included = spins.map((s, i) => [s, i]).filter(([s]) => s.include);
    const compact = original => included.findIndex(([, i]) => String(i) === original);
    const target = $('target').value;
    const condition = $('condition').value;
    const S = { preset: $('preset').value, ms: $('ms').value,
      target: target === 'electron' ? target : compact(target),
      condition: condition === 'none' ? condition : compact(condition),
      zeroArea: $('zeroArea').checked,
      spins: included.map(([s]) => ({ name: s.name, iso: s.iso, Apar: s.Apar, Aperp: s.Aperp })) };
    ids.filter(id => !['ms', 'focus', 'method'].includes(id)).forEach(id => { S[id] = number(id); });
    S.focus = $('focus').value; S.method = $('method').value;
    return S;
  }
  const fmt = n => Number(n).toFixed(6);
  function show(data) {
    result = data;
    $('plainF').textContent = fmt(data.plain.nominal);
    $('plainEns').textContent = 'mean ' + fmt(data.plain.ensemble) + ' · min ' + fmt(data.plain.worst);
    if (data.optimized) {
      $('grapeF').textContent = fmt(data.optimized.nominal);
      $('grapeEns').textContent = 'mean ' + fmt(data.optimized.ensemble) + ' · min ' + fmt(data.optimized.worst);
    } else { $('grapeF').textContent = '—'; $('grapeEns').textContent = ''; }
    const pulse = data.optimized || data.plain;
    $('time').textContent = pulse.duration.toPrecision(5) + ' µs';
    $('rabi').textContent = pulse.peak_khz.toPrecision(5) + ' kHz';
    $('carrier').textContent = data.carrier_khz.toPrecision(7) + ' kHz';
    $('copy').disabled = !data.optimized;
    $('exportWave').disabled = !data.optimized;
    drawAll();
  }
  function plot(canvas, curves, label) {
    const width = Math.max(220, canvas.parentElement.clientWidth), height = 190, dpr = window.devicePixelRatio || 1;
    canvas.width = width * dpr; canvas.height = height * dpr; canvas.style.height = height + 'px';
    const ctx = canvas.getContext('2d'); ctx.scale(dpr, dpr);
    const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    const values = curves.flatMap(c => c.points.map(p => p[1]));
    if (!values.length) return;
    let lo = Math.min(...values), hi = Math.max(...values);
    if (hi - lo < 1e-12) { lo -= 1; hi += 1; }
    const maxX = Math.max(...curves.flatMap(c => c.points.map(p => p[0])), 1e-12);
    const x = t => 55 + t / maxX * (width - 65), y = v => 12 + (hi - v) / (hi - lo) * (height - 43);
    ctx.strokeStyle = css('--line'); ctx.beginPath(); ctx.moveTo(55, 10); ctx.lineTo(55, height - 31); ctx.lineTo(width - 10, height - 31); ctx.stroke();
    ctx.fillStyle = css('--muted'); ctx.font = '11px sans-serif';
    ctx.fillText(hi.toPrecision(3), 2, 20); ctx.fillText(lo.toPrecision(3), 2, height - 31);
    ctx.fillText('0', 55, height - 12); ctx.fillText(maxX.toPrecision(4) + ' ' + label, width - 95, height - 12);
    curves.forEach(c => {
      ctx.strokeStyle = css(c.color); ctx.lineWidth = 2; ctx.setLineDash(c.dash ? [5, 4] : []);
      ctx.beginPath(); c.points.forEach((p, i) => { if (!i) ctx.moveTo(x(p[0]), y(p[1])); else ctx.lineTo(x(p[0]), y(p[1])); });
      ctx.stroke(); ctx.setLineDash([]);
    });
  }
  function pulsePoints(pulse, kind) {
    const dt = pulse.duration / pulse.u.length, points = [];
    pulse.u.forEach((u, i) => {
      const v = pulse.v[i];
      const val = kind === 'amplitude' ? Math.hypot(u, v) / (2 * Math.PI) * 1000 :
        kind === 'phase' ? Math.atan2(v, u) : 0;
      points.push([i * dt, val], [(i + 1) * dt, val]);
    });
    return points;
  }
  function drawAll() {
    ['amplitude', 'phase', 'detuning'].forEach(kind => {
      const curves = [];
      if (result) {
        curves.push({ points: pulsePoints(result.plain, kind), color: '--base', dash: true });
        if (result.optimized) curves.push({ points: pulsePoints(result.optimized, kind), color: '--grape' });
      }
      plot($(kind), curves, 'µs');
    });
    const hist = result && result.history || [];
    plot($('history'), hist.length ? [{ points: hist.map((v, i) => [i + 1, v]), color: '--grape' }] : [], 'iteration');
  }
  async function preview() {
    try {
      const S = settings(), token = version;
      $('status').textContent = 'Evaluating reference pulse…';
      const data = await api('single_preview', { S });
      if (token !== version) return;
      show(data); $('status').textContent = `Reference evaluated; Hilbert dimension ${data.dimension}.`;
    } catch (e) { $('status').textContent = e.message; }
  }
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  async function run() {
    let S;
    try { S = settings(); } catch (e) { $('status').textContent = e.message; return; }
    const token = version;
    job = { id: null, stopRequested: false };
    const current = job;
    $('run').disabled = true; $('preview').disabled = true; $('stop').disabled = false;
    $('copy').disabled = true; $('exportWave').disabled = true; $('waveStatus').textContent = '';
    $('progress').style.width = '0%'; $('status').textContent = 'Starting GRAPE…';
    try {
      const started = await api('job_start', { kind: 'single_qubit', S });
      current.id = started.id;
      if (current.stopRequested) await stop();
      for (;;) {
        await sleep(250);
        const response = await fetch('/api/job/' + current.id);
        const state = await response.json();
        if (!response.ok) throw new Error(state.error || 'Job request failed.');
        $('progress').style.width = Math.min(100, 100 * state.progress) + '%';
        $('status').textContent = state.message || 'Calculating…';
        if (state.done) {
          if (state.error) throw new Error(state.error);
          if (token === version) {
            if (state.result.cancelled) {
              $('status').textContent = 'Optimization stopped; in-progress results were discarded.';
              break;
            }
            resultSettings = S;
            show(state.result);
            $('status').textContent = (state.result.stopped ? 'Stopped. ' : 'Finished. ') +
              (state.result.target_met ? 'Fidelity target met. ' : 'Fidelity target not met. ') +
              `Tested ${state.result.tested} duration(s); dimension ${state.result.dimension}.`;
          }
          break;
        }
      }
    } catch (e) { if (token === version) $('status').textContent = e.message; }
    finally { job = null; $('run').disabled = false; $('preview').disabled = false; $('stop').disabled = true; }
  }
  async function stop() {
    if (!job) return;
    job.stopRequested = true;
    if (job.id) {
      try { await api('job/' + job.id + '/stop', {}); }
      catch (e) { $('status').textContent = 'Could not stop job: ' + e.message; }
    }
  }
  $('preset').addEventListener('change', loadPreset);
  $('target').addEventListener('change', () => { selectSpins(); invalidate(); });
  $('condition').addEventListener('change', () => { selectSpins(); invalidate(); });
  [...ids, 'zeroArea'].forEach(id => $(id).addEventListener('change', invalidate));
  $('addSpin').addEventListener('click', () => {
    spins.push({ name: 'Spin ' + (spins.length + 1), iso: '29Si', Apar: 0, Aperp: 0, include: false });
    renderSpins(); invalidate();
  });
  $('preview').addEventListener('click', preview);
  $('run').addEventListener('click', run);
  $('stop').addEventListener('click', stop);
  $('copy').addEventListener('click', async () => {
    const p = result.optimized;
    const rows = ['duration_us,rabi_kHz,phase_rad,detuning_kHz'];
    p.u.forEach((u, i) => rows.push([p.duration / p.u.length, Math.hypot(u, p.v[i]) / (2 * Math.PI) * 1000, Math.atan2(p.v[i], u), 0].join(',')));
    $('csv').value = rows.join('\n');
    try { await navigator.clipboard.writeText($('csv').value); $('status').textContent = 'Pulse CSV copied. The carrier and hardware calibration must be supplied separately.'; }
    catch (e) { $('csv').hidden = false; $('csv').select(); $('status').textContent = 'Clipboard unavailable; copy the displayed CSV.'; }
  });
  $('exportWave').addEventListener('click', async () => {
    if (job || !result || !result.optimized || !resultSettings) {
      $('waveStatus').textContent = 'Complete a GRAPE run before exporting.';
      return;
    }
    const token = version;
    $('exportWave').disabled = true;
    $('waveStatus').textContent = 'Saving…';
    try {
      if (JSON.stringify(settings()) !== JSON.stringify(resultSettings)) {
        invalidate();
        throw new Error('Settings changed; rerun GRAPE before exporting.');
      }
      const saved = await api('single_export_wave', {
        S: resultSettings, grape: result.optimized, filename: $('waveName').value.trim()
      });
      if (token === version) $('waveStatus').textContent = 'Saved: ' + saved.path;
    } catch (e) {
      if (token === version || !result) $('waveStatus').textContent = 'Export failed: ' + e.message;
    } finally {
      $('exportWave').disabled = !!job || !result || !result.optimized;
    }
  });
  window.addEventListener('resize', drawAll);
  loadPreset();
}());
