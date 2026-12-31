// Chart.js wrappers (Chart is the global from vendor/chart.umd.min.js).
import { h, num, motion, onMotionChange } from './util.js';

const SERIES = '#0057ff', INK = '#111111', MUTE = '#566070', GRID = '#e6ebf2'; // Crouwel blue: 5.6:1 on white
const animation = () => (motion.reduce ? false : { duration: 400 });
if (window.Chart) {
  Chart.defaults.font.size = 14;
  Chart.defaults.font.family = '"Chakra Petch", Archivo, system-ui, sans-serif';
  Chart.defaults.color = INK;
  Chart.defaults.borderColor = GRID;
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.animation = animation();
  onMotionChange(() => { Chart.defaults.animation = animation(); });
}

const charts = {};
// kind: 'line' | 'bar' | 'hbar'. Creates the chart on first call, updates it after.
// live: true for the throughput chart that updates several times a second (no animation); others animate 400 ms.
export function draw(id, kind, labels, values, { label = '', fill = false, xtitle = '', ytitle = '', live = false } = {}) {
  const canvas = document.getElementById(id);
  if (!window.Chart || !canvas) return;
  let c = charts[id];
  if (!c) {
    c = charts[id] = new Chart(canvas, {
      type: kind === 'line' ? 'line' : 'bar',
      data: { labels, datasets: [{ label, data: values, borderColor: SERIES, backgroundColor: kind === 'line' ? SERIES + '22' : SERIES, fill, tension: 0, pointRadius: 0, borderWidth: 2 }] },
      options: {
        indexAxis: kind === 'hbar' ? 'y' : 'x',
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: MUTE, maxTicksLimit: 8 }, title: { display: !!xtitle, text: xtitle, color: MUTE } },
          y: { beginAtZero: true, ticks: { color: MUTE, autoSkip: kind !== 'hbar' }, title: { display: !!ytitle, text: ytitle, color: MUTE } },
        },
      },
    });
  } else {
    c.data.labels = labels;
    c.data.datasets[0].data = values;
    c.update(live ? 'none' : undefined);
  }
  canvas.setAttribute('aria-label', `${label}: ${labels.length} points, listed in the table that follows`);
  dataTable(canvas, label, xtitle || 'Name', labels, values);
}

// The same numbers as a visually hidden table, for screen readers.
function dataTable(canvas, label, head, labels, values) {
  let box = canvas.parentElement.querySelector('.sr-only');
  if (!box) canvas.after(box = h('div', { class: 'sr-only' }));
  box.replaceChildren(h('table', {}, h('caption', { text: label }),
    h('thead', {}, h('tr', {}, h('th', { scope: 'col', text: head }), h('th', { scope: 'col', text: 'Value' }))),
    h('tbody', {}, ...labels.map((l, i) => h('tr', {}, h('th', { scope: 'row', text: String(l) }), h('td', { text: num(values[i]) }))))));
}
