// app.js — router, state, fetch helpers

export const $  = (sel, root=document) => root.querySelector(sel);
export const $$ = (sel, root=document) => Array.from(root.querySelectorAll(sel));

const COMPACT = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 });
export const fmt = {
  int:   n => (n ?? 0).toLocaleString(),
  compact: n => COMPACT.format(n ?? 0),
  usd:   n => n == null ? '—' : '$' + Number(n).toFixed(2),
  usd4:  n => n == null ? '—' : '$' + Number(n).toFixed(4),
  pct:   n => n == null ? '—' : (n * 100).toFixed(0) + '%',
  short: (s, n=80) => s == null ? '' : (s.length > n ? s.slice(0, n - 1) + '…' : s),
  htmlSafe: s => (s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
  modelClass: m => {
    const s = (m || '').toLowerCase();
    if (s.includes('opus'))   return 'opus';
    if (s.includes('sonnet')) return 'sonnet';
    if (s.includes('haiku'))  return 'haiku';
    return '';
  },
  modelShort: m => (m || '').replace('claude-', ''),
  ts: t => (t || '').slice(0, 16).replace('T', ' '),
};

export async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error(`${path} → ${r.status}`);
  return r.json();
}

// Click-to-sort a table whose <th> carry data-key (and optional data-type="str").
// Sorts the in-memory `rows` array, re-renders <tbody> via renderRow(row), and
// calls afterRender() so callers can re-bind row handlers. Numeric desc default.
export function sortableTable(tableEl, rows, renderRow, opts = {}) {
  let key = opts.initialKey || null;
  let dir = opts.initialDir || 'desc';
  const ths = Array.from(tableEl.querySelectorAll('th[data-key]'));
  const tbody = tableEl.querySelector('tbody');

  function draw() {
    let view = rows;
    if (key) {
      const th = ths.find(t => t.dataset.key === key);
      const isStr = th && th.dataset.type === 'str';
      view = [...rows].sort((a, b) => {
        let av = a[key], bv = b[key];
        if (isStr) {
          av = (av ?? '').toString(); bv = (bv ?? '').toString();
          return dir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av);
        }
        av = av == null ? -Infinity : av; bv = bv == null ? -Infinity : bv;
        return dir === 'asc' ? av - bv : bv - av;
      });
    }
    tbody.innerHTML = view.map(renderRow).join('') ||
      `<tr><td colspan="${ths.length || 1}" class="muted">${opts.empty || 'no rows'}</td></tr>`;
    ths.forEach(t => {
      const active = t.dataset.key === key;
      t.classList.toggle('sorted', active);
      let ind = t.querySelector('.sort-ind');
      if (!ind) { ind = document.createElement('span'); ind.className = 'sort-ind'; t.appendChild(ind); }
      ind.textContent = active ? (dir === 'asc' ? ' ▲' : ' ▼') : '';
    });
    if (opts.afterRender) opts.afterRender(view);
  }

  ths.forEach(t => {
    t.style.cursor = 'pointer';
    t.addEventListener('click', () => {
      if (t.dataset.key === key) dir = dir === 'asc' ? 'desc' : 'asc';
      else { key = t.dataset.key; dir = t.dataset.type === 'str' ? 'asc' : 'desc'; }
      draw();
    });
  });
  draw();
}

export const state = { plan: 'api', pricing: null };

const ROUTES = {
  '/overview': () => import('/web/routes/overview.js'),
  '/prompts':  () => import('/web/routes/prompts.js'),
  '/sessions': () => import('/web/routes/sessions.js'),
  '/projects': () => import('/web/routes/projects.js'),
  '/folders':  () => import('/web/routes/folders.js'),
  '/skills':   () => import('/web/routes/skills.js'),
  '/agents':   () => import('/web/routes/agents.js'),
  '/context':  () => import('/web/routes/context.js'),
  '/tips':     () => import('/web/routes/tips.js'),
  '/settings': () => import('/web/routes/settings.js'),
};

function buildTopbar() {
  const wrap = document.createElement('header');
  wrap.className = 'topbar';
  wrap.innerHTML = `
    <div class="brand">Token Dashboard</div>
    <nav>
      ${Object.keys(ROUTES).map(p => `<a href="#${p}" data-route="${p}">${p.slice(1)}</a>`).join('')}
    </nav>
    <div class="spacer"></div>
    <span class="pill" id="plan-pill">api</span>
    <span class="pill muted" title="Cmd/Ctrl+B blurs sensitive text">⌘B blur</span>
  `;
  document.body.prepend(wrap);
}

function setActiveTab(routeKey) {
  $$('header.topbar nav a').forEach(a => a.classList.toggle('active', a.dataset.route === routeKey));
}

async function render() {
  const hash = location.hash.replace(/^#/, '') || '/overview';
  const path = hash.split('?')[0];
  let key = path;
  if (path.startsWith('/sessions/')) key = '/sessions';
  setActiveTab(key);
  const loader = ROUTES[key] || ROUTES['/overview'];
  const mod = await loader();
  $('#app').innerHTML = '';
  try {
    await mod.default($('#app'));
  } catch (e) {
    $('#app').innerHTML = `<div class="card"><h2>Error</h2><pre>${fmt.htmlSafe(String(e.stack || e))}</pre></div>`;
  }
}

async function firstRun() {
  if (localStorage.getItem('td.plan-set')) return;
  const plans = Object.entries(state.pricing.plans);
  const overlay = document.createElement('div');
  overlay.className = 'modal-overlay';
  overlay.innerHTML = `
    <div class="modal">
      <h2>Welcome — pick your plan</h2>
      <p>This sets how costs are displayed. Change it later in Settings.</p>
      <select id="firstplan" style="width:100%">
        ${plans.map(([k,v]) => `<option value="${k}">${v.label}${v.monthly ? ` — $${v.monthly}/mo` : ''}</option>`).join('')}
      </select>
      <div class="actions">
        <div class="spacer"></div>
        <button class="primary" id="firstsave">Continue</button>
      </div>
    </div>`;
  document.body.appendChild(overlay);
  await new Promise(res => $('#firstsave', overlay).addEventListener('click', async () => {
    const plan = $('#firstplan', overlay).value;
    await fetch('/api/plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ plan }) });
    localStorage.setItem('td.plan-set', '1');
    overlay.remove();
    res();
  }));
  state.plan = (await api('/api/plan')).plan;
}

async function boot() {
  buildTopbar();
  const planResp = await api('/api/plan');
  state.plan = planResp.plan;
  state.pricing = planResp.pricing;
  $('#plan-pill').textContent = state.plan;

  await firstRun();

  window.addEventListener('hashchange', render);
  await render();

  // Privacy mode (Cmd+B / Ctrl+B): blur text names, anonymize chart labels.
  window.addEventListener('keydown', async e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'b') {
      e.preventDefault();
      const on = document.body.classList.toggle('privacy-on');
      const { setChartsPrivacy } = await import('/web/charts.js');
      setChartsPrivacy(on);
    }
  });

  // SSE diff stream
  try {
    const es = new EventSource('/api/stream');
    es.onmessage = ev => {
      try {
        const evt = JSON.parse(ev.data);
        if (evt.type === 'scan') render();
      } catch {}
    };
  } catch {}
}

boot();
