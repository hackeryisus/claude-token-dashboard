import { api, fmt } from '/web/app.js';
import { barChart } from '/web/charts.js';

const RANGES = [
  { key: '7d',  label: '7d',  days: 7 },
  { key: '30d', label: '30d', days: 30 },
  { key: '90d', label: '90d', days: 90 },
  { key: 'all', label: 'All', days: null },
];

function readRange() {
  const q = (location.hash.split('?')[1] || '');
  const m = /(?:^|&)range=([^&]+)/.exec(q);
  const k = m && decodeURIComponent(m[1]);
  return RANGES.find(r => r.key === k) || RANGES[1];
}

function writeRange(key) {
  const base = (location.hash.replace(/^#/, '').split('?')[0]) || '/folders';
  location.hash = '#' + base + '?range=' + encodeURIComponent(key);
}

function sinceIso(range) {
  if (!range.days) return null;
  return new Date(Date.now() - range.days * 86400 * 1000).toISOString();
}

export default async function (root) {
  const range = readRange();
  const since = sinceIso(range);
  const url = '/api/folders' + (since ? '?since=' + encodeURIComponent(since) : '');
  const rows = await api(url);

  const totalBillable = rows.reduce((s, r) => s + r.billable_tokens, 0);
  const totalCost = rows.reduce((s, r) => s + (r.cost_usd || 0), 0);

  const rangeTabs = `
    <div class="range-tabs" role="tablist">
      ${RANGES.map(r => `<button data-range="${r.key}" class="${r.key === range.key ? 'active' : ''}">${r.label}</button>`).join('')}
    </div>`;

  root.innerHTML = `
    <div class="flex" style="margin-bottom:14px">
      <h2 style="margin:0;font-size:16px;letter-spacing:-0.01em">Folders</h2>
      <span class="muted" style="font-size:12px">${range.days ? `last ${range.days} days` : 'all time'}</span>
      <div class="spacer"></div>
      ${rangeTabs}
    </div>

    <div class="card">
      <p class="muted" style="margin:0 0 8px;font-size:12px">Which folders your token spend <b>lands in</b>. Each assistant turn's tokens are attributed to the directory(ies) it wrote to (<code>Write</code>/<code>Edit</code>), bucketed by the last two path components and split evenly when a turn touches several. Useful for seeing which areas of your codebase cost the most.</p>
    </div>

    <div class="row cols-2" style="margin-top:16px">
      <div class="card kpi"><div class="label">Billable tokens (attributed)</div><div class="value">${fmt.compact(totalBillable)}</div></div>
      <div class="card kpi cost"><div class="label">Est. cost (attributed)</div><div class="value">${fmt.usd(totalCost)}</div></div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3>Tokens by destination folder</h3>
      <div id="ch-folders" style="height:340px"></div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3>All folders</h3>
      <table>
        <thead><tr>
          <th>folder</th>
          <th class="num">billable tokens</th>
          <th class="num">cache reads</th>
          <th class="num">turns</th>
          <th class="num">est. cost</th>
        </tr></thead>
        <tbody>
          ${rows.map(r => `
            <tr>
              <td><span class="badge blur-sensitive">${fmt.htmlSafe(r.bucket)}</span></td>
              <td class="num">${fmt.int(r.billable_tokens)}</td>
              <td class="num">${fmt.int(r.cache_read_tokens)}</td>
              <td class="num">${fmt.int(Math.round(r.turns))}</td>
              <td class="num">${fmt.usd(r.cost_usd)}</td>
            </tr>`).join('') || '<tr><td colspan="5" class="muted">no Write/Edit activity in this range</td></tr>'}
        </tbody>
      </table>
    </div>
  `;

  root.querySelectorAll('.range-tabs button').forEach(btn => {
    btn.addEventListener('click', () => writeRange(btn.dataset.range));
  });

  const top = rows.slice(0, 14);
  barChart(document.getElementById('ch-folders'), {
    categories: top.map(t => t.bucket.length > 28 ? t.bucket.slice(0, 27) + '…' : t.bucket),
    values: top.map(t => t.billable_tokens),
    color: '#19C3B2',
  });
}
