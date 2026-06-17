// charts.js — themed ECharts wrappers

// Multi-color chart palette: teal leads, then purple/green/blue/yellow/cyan/pink/orange.
const PALETTE = ['#19C3B2', '#8b5cf6', '#25d366', '#4285f4', '#facc15', '#06b6d4', '#e879f9', '#d97706'];

const BASE = {
  textStyle: { color: '#e8edf2', fontFamily: 'Inter' },
  color: PALETTE,
  grid: { left: 36, right: 12, top: 24, bottom: 24, containLabel: true },
};

const AXIS_LINE = 'rgba(255,255,255,0.10)';
const AXIS_TEXT = '#7a8fa6';

const X_AXIS = {
  axisLine:  { lineStyle: { color: AXIS_LINE } },
  axisLabel: { color: AXIS_TEXT },
  axisTick:  { show: false },
};

const Y_AXIS = {
  axisLine:  { show: false },
  axisTick:  { show: false },
  splitLine: { lineStyle: { color: AXIS_LINE } },
  axisLabel: { color: AXIS_TEXT },
};

const TOOLTIP = {
  trigger: 'axis',
  backgroundColor: '#021e33',
  borderColor: 'rgba(25,195,178,0.3)',
  borderWidth: 1,
  textStyle: { color: '#e8edf2', fontFamily: 'Inter', fontSize: 12 },
  padding: [8, 12],
};

function mount(el) {
  const c = echarts.init(el, null, { renderer: 'svg' });
  window.addEventListener('resize', () => c.resize());
  return c;
}

// --- privacy: mask category names (not the bars) when privacy mode is on ---
let privacyOn = false;
const _registry = new Set();

function maskLabel(v) {
  if (!privacyOn) return v;
  const s = String(v ?? '');
  if (!s) return s;
  return s[0] + '•'.repeat(Math.min(Math.max(s.length - 1, 1), 6));
}

// Re-evaluate axis-label formatters on every live name-bearing chart.
export function setChartsPrivacy(on) {
  privacyOn = !!on;
  for (const c of [...registryLive()]) c.resize();
}

function* registryLive() {
  for (const c of [..._registry]) {
    if ((c.isDisposed && c.isDisposed()) || !c.getDom() || !c.getDom().isConnected) {
      _registry.delete(c);
      continue;
    }
    yield c;
  }
}

function maskTooltip(base) {
  return {
    ...base,
    formatter: params => {
      const p = Array.isArray(params) ? params[0] : params;
      const name = maskLabel(p.axisValue ?? p.name);
      return `${name}<br/><b>${Number(p.value).toLocaleString()}</b>`;
    },
  };
}

export function lineChart(el, { x, series }) {
  const c = mount(el);
  c.setOption({
    ...BASE,
    tooltip: TOOLTIP,
    legend: { textStyle: { color: '#7a8fa6' }, top: 0, right: 0, icon: 'roundRect', itemWidth: 8, itemHeight: 8 },
    xAxis: { ...X_AXIS, type: 'category', data: x, boundaryGap: false },
    yAxis: { ...Y_AXIS, type: 'value' },
    series: series.map(s => ({
      ...s, type: 'line', smooth: true, showSymbol: false,
      areaStyle: { opacity: 0.12 }, lineStyle: { width: 2 },
    })),
  });
  return c;
}

export function barChart(el, { categories, values, color }) {
  const c = mount(el);
  _registry.add(c);
  c.setOption({
    ...BASE,
    tooltip: maskTooltip({ ...TOOLTIP, axisPointer: { type: 'shadow' } }),
    xAxis: { ...X_AXIS, type: 'category', data: categories, axisLabel: { ...X_AXIS.axisLabel, interval: 0, rotate: categories.length > 5 ? 25 : 0, formatter: maskLabel } },
    yAxis: { ...Y_AXIS, type: 'value' },
    series: [{
      type: 'bar', data: values,
      itemStyle: { color: color || PALETTE[0], borderRadius: [4, 4, 0, 0] },
      barMaxWidth: 32,
    }],
  });
  return c;
}

export function stackedBarChart(el, { categories, series, formatter }) {
  const c = mount(el);
  c.setOption({
    ...BASE,
    tooltip: {
      ...TOOLTIP,
      axisPointer: { type: 'shadow' },
      valueFormatter: formatter || (v => Number(v).toLocaleString()),
    },
    legend: {
      textStyle: { color: '#7a8fa6' },
      top: 0, right: 0, icon: 'roundRect',
      itemWidth: 8, itemHeight: 8,
    },
    xAxis: {
      ...X_AXIS, type: 'category', data: categories,
      axisLabel: { ...X_AXIS.axisLabel, interval: categories.length > 20 ? 'auto' : 0, rotate: categories.length > 12 ? 45 : 0 },
    },
    yAxis: { ...Y_AXIS, type: 'value' },
    series: series.map((s, i) => ({
      name: s.name,
      type: 'bar',
      stack: 'total',
      data: s.values,
      itemStyle: { color: s.color || PALETTE[i % PALETTE.length] },
      barMaxWidth: 24,
      emphasis: { focus: 'series' },
    })),
  });
  return c;
}

export function groupedBarChart(el, { categories, series, formatter }) {
  const c = mount(el);
  _registry.add(c);
  c.setOption({
    ...BASE,
    tooltip: {
      ...TOOLTIP,
      axisPointer: { type: 'shadow' },
      valueFormatter: formatter || (v => Number(v).toLocaleString()),
    },
    legend: {
      textStyle: { color: '#7a8fa6' },
      top: 0, right: 0, icon: 'roundRect',
      itemWidth: 8, itemHeight: 8,
    },
    xAxis: {
      ...X_AXIS, type: 'category', data: categories,
      axisLabel: { ...X_AXIS.axisLabel, interval: 0, rotate: categories.length > 5 ? 25 : 0, formatter: maskLabel },
    },
    yAxis: { ...Y_AXIS, type: 'value' },
    series: series.map((s, i) => ({
      name: s.name,
      type: 'bar',
      data: s.values,
      itemStyle: { color: s.color || PALETTE[i % PALETTE.length], borderRadius: [4, 4, 0, 0] },
      barMaxWidth: 24,
      emphasis: { focus: 'series' },
    })),
  });
  return c;
}

export function donutChart(el, data) {
  const c = mount(el);
  c.setOption({
    color: PALETTE,
    tooltip: {
      trigger: 'item',
      backgroundColor: '#021e33', borderColor: 'rgba(25,195,178,0.3)', borderWidth: 1,
      textStyle: { color: '#e8edf2', fontFamily: 'Inter' },
      formatter: p => `${p.name}<br/><b>${Number(p.value).toLocaleString()}</b> tokens (${p.percent.toFixed(1)}%)`,
    },
    legend: {
      textStyle: { color: '#7a8fa6' },
      bottom: 10, icon: 'roundRect', itemWidth: 8, itemHeight: 8,
      type: 'scroll',
    },
    series: [{
      type: 'pie',
      center: ['50%', '44%'],
      radius: ['48%', '68%'],
      avoidLabelOverlap: true,
      padAngle: 2,
      itemStyle: { borderColor: '#021e33', borderWidth: 2, borderRadius: 4 },
      label: {
        show: true,
        position: 'inside',
        color: '#fff',
        fontSize: 12,
        fontWeight: 600,
        formatter: ({ percent }) => percent >= 6 ? percent.toFixed(0) + '%' : '',
      },
      labelLine: { show: false },
      data,
    }],
  });
  return c;
}
