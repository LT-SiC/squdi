/* Browser-profile identity labels, not logins or access control. */
'use strict';
(() => {
  const REGISTRY = 'spin-studio-identity-map-v1';
  const ACTIVE = 'spin-studio-active-username-v1';
  const LEGACY_CLIENT = 'sic-circuit-studio-client-id-v1';
  let mapping = {};
  try { mapping = JSON.parse(localStorage.getItem(REGISTRY) || '{}') || {}; } catch { mapping = {}; }
  let username = 'guest';
  try { username = localStorage.getItem(ACTIVE) || 'guest'; } catch {}
  const valid = value => /^[a-zA-Z0-9][a-zA-Z0-9._-]{1,39}$/.test(value);
  if (!valid(username)) username = 'guest';
  username = username.toLowerCase();
  if (!mapping[username]) {
    let previous = '';
    try { previous = localStorage.getItem(LEGACY_CLIENT) || ''; } catch {}
    mapping[username] = username === 'guest' && /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(previous)
      ? previous : crypto.randomUUID();
  }
  const persist = () => {
    try { localStorage.setItem(REGISTRY, JSON.stringify(mapping)); localStorage.setItem(ACTIVE, username); }
    catch (e) { console.warn('Browser storage unavailable', e); }
  };
  persist();
  const api = {
    id: () => mapping[username],
    username: () => username,
    draftKey: () => 'sic-circuit-studio-v2:client:' + mapping[username],
    payload: () => ({client_id: mapping[username], username}),
    switchUser: name => {
      name = name.trim().toLowerCase();
      if (!valid(name)) throw new Error('Use 2–40 letters, digits, dots, underscores or hyphens.');
      if (!mapping[name]) mapping[name] = crypto.randomUUID();
      username = name;
      persist();
      location.reload();
    },
    refreshJobs: async () => {
      const target = document.getElementById('studio-jobs');
      if (!target) return;
      try {
        const res = await fetch('/api/jobs?client_id=' + encodeURIComponent(api.id()));
        if (!res.ok) throw new Error('Job API not available');
        const payload = await res.json();
        const items = (payload.jobs || []).slice(0, 20);
        target.replaceChildren();
        if (!items.length) { target.textContent = 'No compiled jobs yet.'; return; }
        for (const job of items) {
          const el = document.createElement('div'); el.className = 'studio-job';
          const left = document.createElement('div');
          const title = document.createElement('strong'); title.textContent = job.job_id.slice(0, 18) + '…';
          const file = document.createElement('small'); file.textContent = job.setup_file;
          left.append(title, file);
          const state = document.createElement('span');
          state.textContent = job.status === 'compiled_not_queued' ? 'Compiled · not queued' : job.status;
          el.append(left, state); target.append(el);
        }
      } catch { target.textContent = 'Job history unavailable until the Qudi integration is active.'; }
    }
  };
  window.SpinStudioIdentity = api;
  document.addEventListener('DOMContentLoaded', () => {
    const field = document.getElementById('studio-username');
    const submit = document.getElementById('studio-switch-user');
    const badge = document.getElementById('studio-id-badge');
    if (field) field.value = username;
    if (badge) { badge.textContent = 'Client ' + api.id().slice(0, 8); badge.title = api.id() + ' · browser-profile identifier, not authentication'; }
    function act() {
      try { api.switchUser(field.value); }
      catch (error) { window.alert(error.message); field.focus(); }
    }
    if (submit) submit.addEventListener('click', act);
    if (field) field.addEventListener('keydown', e => { if (e.key === 'Enter') {e.preventDefault(); act();} });
    /* UX: remember a valid typed username on blur and window close. */
    if (field) {
      field.addEventListener('change', () => {
        const candidate = field.value.trim().toLowerCase();
        if (candidate !== username && valid(candidate)) api.switchUser(candidate);
      });
    }
    window.addEventListener('pagehide', () => {
      if (!field) return;
      const candidate = field.value.trim().toLowerCase();
      if (candidate === username || !valid(candidate)) return;
      if (!mapping[candidate]) mapping[candidate] = crypto.randomUUID();
      username = candidate;
      persist();
    });
    api.refreshJobs();
  });
})();
