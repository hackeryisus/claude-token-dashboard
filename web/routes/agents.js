import { api, fmt } from '/web/app.js';
import { donutChart, barChart } from '/web/charts.js';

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
  const base = (location.hash.replace(/^#/, '').split('?')[0]) || '/agents';
  location.hash = '#' + base + '?range=' + encodeURIComponent(key);
}

function sinceIso(range) {
  if (!range.days) return null;
  return new Date(Date.now() - range.days * 86400 * 1000).toISOString();
}

export default async function (root) {
  const range = readRange();
  const since = sinceIso(range);
  const url = '/api/agents' + (since ? '?since=' + encodeURIComponent(since) : '');
  const { split, instances, types } = await api(url);

  const totalBillable = split.main.billable_tokens + split.subagent.billable_tokens;
  const subPct = totalBillable ? (split.subagent.billable_tokens / totalBillable) : 0;

  const rangeTabs = `
    <div class="range-tabs" role="tablist">
      ${RANGES.map(r => `<button data-range="${r.key}" class="${r.key === range.key ? 'active' : ''}">${r.label}</button>`).join('')}
    </div>`;

  root.innerHTML = `
    <div class="flex" style="margin-bottom:14px">
      <h2 style="margin:0;font-size:16px;letter-spacing:-0.01em">Agents</h2>
      <span class="muted" style="font-size:12px">${range.days ? `last ${range.days} days` : 'all time'}</span>
      <div class="spacer"></div>
      ${rangeTabs}
    </div>

    <div class="card">
      <p class="muted" style="margin:0 0 8px;font-size:12px">How much you spend on <b>subagents</b> (the <code>Agent</code> tool spawns sidechains that run their own turns). This spend never shows up in Prompts or Sessions — here it's exact, split from your main thread.</p>
    </div>

    <div class="row cols-3" style="margin-top:16px">
      <div class="card kpi"><div class="label">Main-thread cost</div><div class="value">${fmt.usd(split.main.cost_usd)}</div><div class="sub">${fmt.compact(split.main.billable_tokens)} billable · ${fmt.int(split.main.turns)} turns</div></div>
      <div class="card kpi cost"><div class="label">Subagent cost</div><div class="value">${fmt.usd(split.subagent.cost_usd)}</div><div class="sub">${fmt.compact(split.subagent.billable_tokens)} billable · ${fmt.int(split.subagent.turns)} turns</div></div>
      <div class="card kpi"><div class="label">Subagent share</div><div class="value">${fmt.pct(subPct)}</div><div class="sub">of billable tokens</div></div>
    </div>

    <div class="row cols-2" style="margin-top:16px">
      <div class="card">
        <h3>Main vs subagent (billable tokens)</h3>
        <div id="ch-agent-split" style="height:280px"></div>
      </div>
      <div class="card">
        <h3>Subagent types spawned</h3>
        <p class="muted" style="margin:-4px 0 10px;font-size:12px">By spawn count. (Token cost can't be attributed per type — the type isn't recorded on the subagent's own turns — so this is the "what am I delegating" view.)</p>
        <div id="ch-agent-types" class="blur-sensitive" style="height:240px"></div>
      </div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3>Top subagent instances (by cost)</h3>
      <p class="muted" style="margin:-4px 0 14px;font-size:12px">Each spawned subagent run, exact token attribution. <code>agent_id</code> is an opaque per-spawn id.</p>
      <table>
        <thead><tr>
          <th>agent</th>
          <th class="num">turns</th>
          <th class="num">billable tokens</th>
          <th class="num">cache reads</th>
          <th class="num">est. cost</th>
          <th>when</th>
        </tr></thead>
        <tbody>
          ${instances.slice(0, 30).map(a => `
            <tr>
              <td class="mono">${fmt.htmlSafe((a.agent_id || '').slice(0, 10))}…</td>
              <td class="num">${fmt.int(a.turns)}</td>
              <td class="num">${fmt.int(a.billable_tokens)}</td>
              <td class="num">${fmt.int(a.cache_read_tokens)}</td>
              <td class="num">${fmt.usd4(a.cost_usd)}</td>
              <td class="mono">${fmt.ts(a.started)}</td>
            </tr>`).join('') || '<tr><td colspan="6" class="muted">no subagent runs in this range</td></tr>'}
        </tbody>
      </table>
    </div>
  `;

  root.querySelectorAll('.range-tabs button').forEach(btn => {
    btn.addEventListener('click', () => writeRange(btn.dataset.range));
  });

  donutChart(document.getElementById('ch-agent-split'),
    [
      { name: 'main thread', value: split.main.billable_tokens },
      { name: 'subagents',   value: split.subagent.billable_tokens },
    ].filter(d => d.value > 0),
  );

  const topTypes = types.slice(0, 12);
  barChart(document.getElementById('ch-agent-types'), {
    categories: topTypes.map(t => t.subagent_type.length > 22 ? t.subagent_type.slice(0, 21) + '…' : t.subagent_type),
    values: topTypes.map(t => t.spawns),
    color: '#8b5cf6',
  });
}
