/* Минимальная библиотека SVG-графиков без внешних зависимостей. */
const TR = (() => {
  const COLORS = ['#2f5bea', '#e8833a', '#12805c', '#9b51e0'];
  const SOURCE_NAMES = {github: 'GitHub', stackoverflow: 'Stack Overflow', hackernews: 'Hacker News'};
  const NS = 'http://www.w3.org/2000/svg';

  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }

  function loadSeries(slug, weeks) {
    return fetch(`/api/technologies/${encodeURIComponent(slug)}/series?weeks=${weeks}`).then(r => r.json());
  }

  function sourceSeries(d) {
    return Object.keys(d.sources).map(k => ({name: SOURCE_NAMES[k] || k, values: d.sources[k]}));
  }

  function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
    return 10 * p;
  }

  function lineChart(box, labels, series, opts = {}) {
    box.innerHTML = '';
    const W = 860, H = 340, L = 56, R = 16, T = 14, B = 34;
    const svg = el('svg', {viewBox: `0 0 ${W} ${H}`, role: 'img'}, box);
    const all = series.flatMap(s => s.values);
    const log = !!opts.log;
    const tf = v => log ? Math.log10(Math.max(v, 1)) : v;
    const max = log ? Math.ceil(tf(Math.max(...all, 10))) : niceMax(Math.max(...all));
    const x = i => L + (W - L - R) * (labels.length === 1 ? 0.5 : i / (labels.length - 1));
    const y = v => T + (H - T - B) * (1 - tf(v) / max);
    const ticks = log ? Array.from({length: max + 1}, (_, i) => Math.pow(10, i)) : [0, .25, .5, .75, 1].map(f => f * max);
    ticks.forEach(t => {
      el('line', {x1: L, x2: W - R, y1: y(t), y2: y(t), stroke: '#e4e7ec'}, svg);
      el('text', {x: L - 8, y: y(t) + 4, 'text-anchor': 'end', 'font-size': 11, fill: '#6b7280'}, svg).textContent =
        t >= 1000 ? (t / 1000) + 'k' : Math.round(t);
    });
    const step = Math.ceil(labels.length / 8);
    labels.forEach((lb, i) => {
      if (i % step && i !== labels.length - 1) return;
      el('text', {x: x(i), y: H - 12, 'text-anchor': 'middle', 'font-size': 11, fill: '#6b7280'}, svg).textContent =
        lb.slice(8, 10) + '.' + lb.slice(5, 7);
    });
    series.forEach((s, k) => {
      const d = s.values.map((v, i) => v == null ? '' :
        `${i && s.values[i - 1] != null ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
      el('path', {d, fill: 'none', stroke: COLORS[k % 4], 'stroke-width': 2.2, 'stroke-linejoin': 'round'}, svg);
      s.values.forEach((v, i) => {
        if (v != null && (s.values[i - 1] == null || s.values[i + 1] == null)) {
          el('circle', {cx: x(i), cy: y(v), r: 3.5, fill: COLORS[k % 4]}, svg);
        }
      });
    });
    // подсказка при наведении
    const guide = el('line', {y1: T, y2: H - B, stroke: '#9aa3b2', 'stroke-dasharray': '3 3', visibility: 'hidden'}, svg);
    const tip = document.createElement('div');
    tip.style.cssText = 'position:absolute;pointer-events:none;background:#121722;color:#fff;font-size:12px;padding:6px 9px;border-radius:6px;display:none';
    box.style.position = 'relative'; box.appendChild(tip);
    svg.addEventListener('mousemove', e => {
      const rect = svg.getBoundingClientRect();
      const px = (e.clientX - rect.left) * W / rect.width;
      const i = Math.max(0, Math.min(labels.length - 1, Math.round((px - L) / (W - L - R) * (labels.length - 1))));
      guide.setAttribute('x1', x(i)); guide.setAttribute('x2', x(i)); guide.setAttribute('visibility', 'visible');
      const title = document.createElement('b');
      title.textContent = `неделя с ${labels[i]}`;
      tip.replaceChildren(title);
      series.forEach((s, k) => {
        const dot = document.createElement('span');
        dot.style.color = COLORS[k % 4];
        dot.textContent = '●';
        tip.append(document.createElement('br'), dot, ` ${s.name}: ${s.values[i] ?? "нет данных"}`);
      });
      tip.style.display = 'block';
      tip.style.left = Math.min(rect.width - 170, (x(i) / W) * rect.width + 12) + 'px'; tip.style.top = '10px';
    });
    svg.addEventListener('mouseleave', () => { tip.style.display = 'none'; guide.setAttribute('visibility', 'hidden'); });
    const legend = document.createElement('div'); legend.className = 'legend';
    series.forEach((s, k) => {
      const item = document.createElement('span');
      const dot = document.createElement('i');
      dot.style.background = COLORS[k % 4];
      item.append(dot, s.name);
      legend.append(item);
    });
    if (log) {
      const item = document.createElement('span');
      item.className = 'muted';
      item.textContent = 'логарифмическая шкала';
      legend.append(item);
    }
    box.appendChild(legend);
  }

  return {loadSeries, sourceSeries, lineChart};
})();
