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
  const base = (location.hash.replace(/^#/, '').split('?')[0]) || '/context';
  location.hash = '#' + base + '?range=' + encodeURIComponent(key);
}

function sinceIso(range) {
  if (!range.days) return null;
  return new Date(Date.now() - range.days * 86400 * 1000).toISOString();
}

export default async function (root) {
  const range = readRange();
  const since = sinceIso(range);
  const url = '/api/context' + (since ? '?since=' + encodeURIComponent(since) : '');
  const { totals, heavy, by_session } = await api(url);

  const rangeTabs = `
    <div class="range-tabs" role="tablist">
      ${RANGES.map(r => `<button data-range="${r.key}" class="${r.key === range.key ? 'active' : ''}">${r.label}</button>`).join('')}
    </div>`;

  root.innerHTML = `
    <div class="flex" style="margin-bottom:14px">
      <h2 style="margin:0;font-size:16px;letter-spacing:-0.01em">Context bloat</h2>
      <span class="muted" style="font-size:12px">${range.days ? `last ${range.days} days` : 'all time'}</span>
      <div class="spacer"></div>
      ${rangeTabs}
    </div>

    <div class="card">
      <p class="muted" style="margin:0;font-size:12px">Every <b>tool result</b> (a Read's file body, a Bash command's output) gets pasted into the conversation and then re-sent on every later turn until the session ends. Big results are the hidden driver behind expensive cache re-reads. These tokens are counted nowhere else in the dashboard.</p>
    </div>

    <div class="row cols-3" style="margin-top:16px">
      <div class="card kpi"><div class="label">Tool-result tokens</div><div class="value">${fmt.compact(totals.result_tokens)}</div><div class="sub">pasted into context (approx)</div></div>
      <div class="card kpi"><div class="label">Tool results</div><div class="value">${fmt.compact(totals.count)}</div><div class="sub">result blocks</div></div>
      <div class="card kpi"><div class="label">Largest single result</div><div class="value">${fmt.compact(totals.max_tokens)}</div><div class="sub">tokens in one block</div></div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3>Heaviest sessions (by tool-result tokens)</h3>
      <div id="ch-ctx-sessions" class="blur-sensitive" style="height:300px"></div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3>Heaviest single tool results</h3>
      <p class="muted" style="margin:-4px 0 14px;font-size:12px">The biggest individual result blocks. Producing tool is best-effort: shown when the triggering turn made a single tool call, otherwise <code>(multiple)</code> — the invocation rows don't store a tool_use_id to attribute precisely.</p>
      <table>
        <thead><tr>
          <th>tool</th>
          <th class="blur-sensitive">target</th>
          <th class="num">~tokens</th>
          <th class="blur-sensitive">project</th>
          <th>when</th>
        </tr></thead>
        <tbody>
          ${heavy.map(r => `
            <tr>
              <td class="mono">${fmt.htmlSafe(r.tool_name || '—')}${r.is_error ? ' <span class="muted">(err)</span>' : ''}</td>
              <td class="mono blur-sensitive">${fmt.htmlSafe(fmt.short(r.target || '', 60))}</td>
              <td class="num">${fmt.int(r.result_tokens)}</td>
              <td class="blur-sensitive"><a href="#/sessions/${encodeURIComponent(r.session_id)}">${fmt.htmlSafe(r.project_name || r.project_slug)}</a></td>
              <td class="mono">${fmt.ts(r.timestamp)}</td>
            </tr>`).join('') || '<tr><td colspan="5" class="muted">no tool results in this range</td></tr>'}
        </tbody>
      </table>
    </div>
  `;

  root.querySelectorAll('.range-tabs button').forEach(btn => {
    btn.addEventListener('click', () => writeRange(btn.dataset.range));
  });

  const topS = by_session.slice(0, 12);
  barChart(document.getElementById('ch-ctx-sessions'), {
    categories: topS.map(s => (s.project_name || s.project_slug || s.session_id.slice(0, 8))),
    values: topS.map(s => s.result_tokens),
    color: '#d97706',
  });
}
