import { api, fmt, sortableTable } from '/web/app.js';

const SORTS = [
  { key: 'tokens', label: 'Most tokens' },
  { key: 'recent', label: 'Most recent' },
];

function readSort() {
  const q = (location.hash.split('?')[1] || '');
  const m = /(?:^|&)sort=([^&]+)/.exec(q);
  const k = m && decodeURIComponent(m[1]);
  return SORTS.find(s => s.key === k) || SORTS[0];
}

function writeSort(key) {
  const base = (location.hash.replace(/^#/, '').split('?')[0]) || '/prompts';
  location.hash = '#' + base + '?sort=' + encodeURIComponent(key);
}

export default async function (root) {
  const sort = readSort();
  const rows = await api('/api/prompts?limit=100&sort=' + encodeURIComponent(sort.key));

  const sortTabs = `
    <div class="range-tabs" role="tablist">
      ${SORTS.map(s => `<button data-sort="${s.key}" class="${s.key === sort.key ? 'active' : ''}">${s.label}</button>`).join('')}
    </div>`;

  root.innerHTML = `
    <div class="flex" style="margin-bottom:14px">
      <h2 style="margin:0;font-size:16px;letter-spacing:-0.01em">Prompts</h2>
      <div class="spacer"></div>
      ${sortTabs}
    </div>

    <div class="card">
      <p class="muted" style="margin:0 0 14px">The latest 100 prompts (toggle loads top-by-tokens or most-recent). Click any column header to re-sort; click a row to see the full prompt.</p>
      <table id="prompts">
        <thead><tr>
          <th data-key="timestamp" data-type="str">when</th>
          <th>prompt</th>
          <th data-key="model" data-type="str">model</th>
          <th class="num" data-key="billable_tokens">tokens</th>
          <th class="num" data-key="cache_read_tokens">cache rd</th>
          <th class="num" data-key="estimated_cost_usd">est. cost</th>
          <th>session</th>
        </tr></thead>
        <tbody></tbody>
      </table>
    </div>
    <div id="drawer"></div>
  `;

  root.querySelectorAll('.range-tabs button').forEach(btn => {
    btn.addEventListener('click', () => writeSort(btn.dataset.sort));
  });

  rows.forEach((r, i) => { r._i = i; });

  const renderRow = r => `
    <tr data-i="${r._i}" style="cursor:pointer">
      <td class="mono">${fmt.ts(r.timestamp)}</td>
      <td class="blur-sensitive">${fmt.htmlSafe(fmt.short(r.prompt_text, 110))}</td>
      <td><span class="badge ${fmt.modelClass(r.model)}">${fmt.htmlSafe(fmt.modelShort(r.model))}</span></td>
      <td class="num">${fmt.int(r.billable_tokens)}</td>
      <td class="num">${fmt.int(r.cache_read_tokens)}</td>
      <td class="num mono">${fmt.usd4(r.estimated_cost_usd)}</td>
      <td><a href="#/sessions/${encodeURIComponent(r.session_id)}" class="mono" onclick="event.stopPropagation()">${fmt.htmlSafe(r.session_id.slice(0,8))}…</a></td>
    </tr>`;

  const table = root.querySelector('#prompts');
  const drawer = document.getElementById('drawer');

  function openDetail(r) {
    drawer.innerHTML = `
      <div class="card">
        <h3 style="display:flex;align-items:center">
          <span>Prompt detail</span>
          <span class="spacer"></span>
          <span class="badge ${fmt.modelClass(r.model)}">${fmt.htmlSafe(fmt.modelShort(r.model))}</span>
        </h3>
        <pre class="blur-sensitive">${fmt.htmlSafe(r.prompt_text || '')}</pre>
        <div class="flex" style="margin-top:12px;flex-wrap:wrap;gap:14px">
          <span class="muted">${fmt.ts(r.timestamp)}</span>
          <span class="muted">${fmt.int(r.billable_tokens)} billable · ${fmt.int(r.cache_read_tokens)} cache rd · ~${fmt.usd4(r.estimated_cost_usd)} est. cost</span>
          <span class="spacer"></span>
          <a href="#/sessions/${encodeURIComponent(r.session_id)}">Open session →</a>
        </div>
      </div>`;
    drawer.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  sortableTable(table, rows, renderRow, {
    initialKey: sort.key === 'recent' ? 'timestamp' : 'billable_tokens',
    initialDir: 'desc',
    empty: 'no prompts yet',
    afterRender: () => {
      table.querySelectorAll('tbody tr').forEach(tr => {
        tr.addEventListener('click', () => openDetail(rows[Number(tr.dataset.i)]));
      });
    },
  });
}
