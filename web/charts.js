// Two charts, drawn as SVG in the width they get.
import { compact, count, euros, h, monthName, monthShort, monthYear, s } from './lib.js';

export function steps(top) {
  const raw = top / 3;
  const size = 10 ** Math.floor(Math.log10(raw || 1));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * size).find((n) => n >= raw);
  const out = [];
  for (let value = 0; value < top + step * 0.999; value += step) out.push(value);
  return out;
}

export function tip(box) {
  const node = h('div', { class: 'tip', hidden: true });
  box.append(node);
  return {
    show(x, lines) {
      node.replaceChildren(...lines);
      node.hidden = false;
      const left = Math.min(Math.max(x - node.offsetWidth / 2, 0), box.clientWidth - node.offsetWidth);
      node.style.transform = `translate(${left}px, -${node.offsetHeight + 6}px)`;
    },
    hide() { node.hidden = true; },
  };
}

export const key = (items) => h('div', { class: 'key' }, items.map(([name, color, kind]) => h('span', null, h('i', { class: kind, '--c': color }), name)));

export const table = (caption, head, rows) => h('details', null,
  h('summary', { class: 'small quiet' }, 'Show as a table'),
  h('table', { class: 'plain-table' }, h('caption', { class: 'hidden' }, caption),
    h('thead', null, h('tr', null, head.map((name) => h('th', { scope: 'col' }, name)))),
    h('tbody', null, rows.map(([first, ...rest]) => h('tr', null, h('th', { scope: 'row' }, first), rest.map((cell) => h('td', null, cell)))))));

/** Money in and out per month; a tap opens the month. */
export function monthsChart(width, months, current, open, { only, height = 210 } = {}) {
  const left = 40; const all = { income: ['In', 'Money in', 'var(--in)'], spent: ['Out', 'Money out', 'var(--out)'] };
  const shown = only ? [only] : ['income', 'spent']; const base = height - 24;
  const ticks = steps(Math.max(...months.flatMap((m) => shown.map((k) => m[k])), 1));
  const y = (value) => base - (Math.max(value, 0) / ticks.at(-1)) * (base - 10);
  const slot = (width - left) / months.length;
  const bar = Math.min(only ? 24 : 14, slot * (only ? 0.6 : 0.32));
  const column = (x, value, color, index) => {
    const top = Math.min(y(value), base - 1); const r = Math.min(4, base - top, bar / 2);
    return s('path', { class: 'column', '--i': index, fill: color, d: `M${x} ${base}V${top + r}q0 ${-r} ${r} ${-r}h${bar - 2 * r}q${r} 0 ${r} ${r}V${base}Z` });
  };
  const box = h('div', { class: 'chart' });
  const label = tip(box);
  box.append(s('svg', { viewBox: `0 0 ${width} ${height}`, role: 'group', 'aria-label': 'Money in and out per month' },
    ticks.map((value) => [
      s('line', { class: 'grid', x1: left, x2: width, y1: y(value), y2: y(value) }),
      s('text', { x: left - 8, y: y(value) + 4, 'text-anchor': 'end' }, compact(value)),
    ]),
    months.map((m, index) => {
      const x = left + slot * index; const middle = x + slot / 2;
      const show = () => label.show(middle, [h('b', null, monthName(m.month)), ...shown.map((k) => h('div', null, only ? euros(m[k]) : `${all[k][0]} ${euros(m[k])}`))]);
      return [
        shown.map((k, n) => m[k] > 0 && column(only ? middle - bar / 2 : middle + (n ? 1 : -bar - 1), m[k], all[k][2], index)),
        (slot > 30 || index % 2 === months.length % 2 - 1 + (months.length % 2 ? 0 : 2)) && s('text', { x: middle, y: height - 6, 'text-anchor': 'middle', class: m.month === current ? 'now' : '' }, monthShort(m.month)),
        s('rect', {
          class: 'hit', x, y: 0, width: slot, height, rx: 8, tabindex: 0, role: 'link',
          'aria-label': `${monthName(m.month)}: ${shown.map((k) => `${all[k][0].toLowerCase()} ${euros(m[k])}`).join(', ')}`,
          onclick: () => open(m.month), onkeydown: (event) => event.key === 'Enter' && open(m.month),
          onpointerenter: show, onfocus: show, onpointerleave: label.hide, onblur: label.hide,
        }),
      ];
    })));
  return h('figure', null, !only && key(shown.map((k) => all[k].slice(1))), box,
    table('Money per month', ['Month', ...shown.map((k) => all[k][0])], months.map((m) => [monthYear(m.month), ...shown.map((k) => euros(m[k]))])));
}

/** Cash with investments on top, month by month. */
export function wealthChart(width, series) {
  const height = 260; const left = 44; const base = height - 24;
  const ticks = steps(Math.max(...series.map((p) => p.cash + p.invested), 1));
  const y = (value) => base - (Math.max(value, 0) / ticks.at(-1)) * (base - 10);
  const x = (index) => left + ((width - left - 8) * index) / Math.max(series.length - 1, 1);
  const area = (low, high) => `M${series.map((p, i) => `${x(i)} ${y(high(p))}`).join('L')}L${series.map((p, i) => `${x(i)} ${y(low(p))}`).reverse().join('L')}Z`;
  const cash = (p) => p.cash; const all = (p) => p.cash + p.invested;
  const box = h('div', { class: 'chart' });
  const label = tip(box);
  const cursor = s('line', { stroke: 'var(--ink)', 'stroke-width': 1.5, y1: 4, y2: base, visibility: 'hidden' });
  const move = (event) => {
    const area_ = event.currentTarget.getBoundingClientRect();
    const index = Math.min(Math.max(Math.round(((event.clientX - area_.left) / area_.width) * (series.length - 1)), 0), series.length - 1);
    const p = series[index];
    cursor.setAttribute('x1', x(index)); cursor.setAttribute('x2', x(index)); cursor.setAttribute('visibility', 'visible');
    label.show(x(index), [h('b', null, `${monthName(p.month)}: ${euros(all(p))}`), h('div', null, `Cash ${euros(p.cash)}`), h('div', null, `Invested ${euros(p.invested)}`)]);
  };
  box.append(s('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': `Cash and investments, now ${euros(all(series.at(-1)))}` },
    ticks.map((value) => [
      s('line', { class: 'grid', x1: left, x2: width, y1: y(value), y2: y(value) }),
      s('text', { x: left - 8, y: y(value) + 4, 'text-anchor': 'end' }, compact(value)),
    ]),
    s('g', { class: 'areas' },
      s('path', { d: area(() => 0, cash), fill: 'var(--out)' }),
      s('path', { d: area(cash, all), fill: 'var(--kept)', stroke: 'var(--ground)', 'stroke-width': 2 })),
    series.map((p, index) => index % Math.ceil(series.length / (width / 90)) === 0 && s('text', { x: x(index), y: height - 6, 'text-anchor': !index ? 'start' : x(index) > width - 36 ? 'end' : 'middle' }, monthYear(p.month))),
    cursor,
    s('rect', { x: left, y: 0, width: width - left - 8, height: base, fill: 'transparent', onpointermove: move, onpointerdown: move, onpointerleave: () => { label.hide(); cursor.setAttribute('visibility', 'hidden'); } })));
  return h('figure', null, key([['Cash', 'var(--out)'], ['Invested', 'var(--kept)']]), box,
    table(count(series.length, 'month'), ['Month', 'Cash', 'Invested'], [...series].reverse().map((p) => [monthYear(p.month), euros(p.cash), euros(p.invested)])));
}
