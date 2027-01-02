// Two charts, drawn as SVG in the width they get.
import { icons } from './art.js';
import { cents, compact, count, dayFull, dayNear, euros, h, monthName, monthShort, monthYear, s, written } from './lib.js';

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

/** What a line says at one point, above the chart where no finger covers it. It stays there until another point is chosen:
    a tap or a finger along the chart, the mouse over it, or the arrows, one point at a time. A line marks it, or `chose(n)` does.
    `xs`: where the points are; `dots(n)`: [y, color]; `tell(n)`: when, how much, and more. */
export function reader({ width, height, base, xs, start = xs.length - 1, dots = () => [], chose, tell, unit }) {
  let chosen = start; let now; let down = null;
  const when = h('span', { class: 'small quiet' }); const value = h('b'); const more = h('div', { class: 'key' });
  const arrow = (name, art, by) => h('button', { class: 'icon', type: 'button', 'aria-label': `${name} ${unit}`, art, onclick: () => { chosen = now + by; set(chosen); } });
  const back = arrow('Previous', icons.back, -1); const next = arrow('Next', icons.next, 1);
  const line = s('line', { class: 'cursor', y1: 4, y2: base });
  const marks = dots(start).map(([, color]) => s('circle', { class: 'dot', r: 4.5, fill: color }));
  function set(n) {
    if (n === now) return;
    now = n;
    line.setAttribute('x1', xs[n]); line.setAttribute('x2', xs[n]);
    dots(n).forEach(([y], i) => { marks[i].setAttribute('cx', xs[n]); marks[i].setAttribute('cy', y); });
    chose?.(n);
    const [first, second, ...rest] = tell(n);
    when.textContent = first; value.textContent = second; more.replaceChildren(...rest);
    back.disabled = n === 0; next.disabled = n === xs.length - 1;
  }
  const at = (event) => {
    const area = event.currentTarget.getBoundingClientRect(); const x = ((event.clientX - area.left) / area.width) * width;
    return xs.reduce((best, one, n) => (Math.abs(one - x) < Math.abs(xs[best] - x) ? n : best), 0);
  };
  const move = (event) => {
    if (event.pointerType === 'mouse') { set(at(event)); return; }
    // A finger that goes up or down scrolls the page and chooses nothing.
    if (!down || (!down.along && Math.abs(event.clientX - down.x) <= Math.abs(event.clientY - down.y))) return;
    down.along = true; chosen = at(event); set(chosen);
  };
  set(start);
  return {
    told: h('div', { class: 'reader' }, back, h('div', { class: 'told', 'aria-live': 'polite' }, when, value), next, more.firstChild && more),
    marks: [!chose && line, marks, s('rect', {
      x: 0, y: 0, width, height, fill: 'transparent', onpointermove: move, onpointerdown: (event) => { down = { x: event.clientX, y: event.clientY }; },
      onclick: (event) => { chosen = at(event); set(chosen); }, onpointerleave: () => { down = null; set(chosen); },
    })],
  };
}

/** Money in and out per month; a tap opens the month. */
export function monthsChart(width, months, current, open, { only, stack, height = 210 } = {}) {
  const left = 40; const all = stack || { income: ['In', 'Money in', 'var(--in)'], spent: ['Out', 'Money out', 'var(--out)'] };
  const shown = stack ? Object.keys(stack).filter((k) => months.some((m) => m[k] > 0)) : only ? [only] : ['income', 'spent']; const base = height - 24;
  const ticks = steps(Math.max(...months.flatMap((m) => (stack ? shown.reduce((sum, k) => sum + Math.max(m[k], 0), 0) : shown.map((k) => m[k]))), 1)); const wide = only || stack;
  const y = (value) => base - (Math.max(value, 0) / ticks.at(-1)) * (base - 10);
  const slot = (width - left) / months.length;
  const bar = Math.min(wide ? 24 : 14, slot * (wide ? 0.6 : 0.32));
  const column = (x, value, color, index) => {
    const top = Math.min(y(value), base - 1); const r = Math.min(4, base - top, bar / 2);
    return s('path', { class: 'column', '--i': index, fill: color, d: `M${x} ${base}V${top + r}q0 ${-r} ${r} ${-r}h${bar - 2 * r}q${r} 0 ${r} ${r}V${base}Z` });
  };
  /** One on top of the other, with a gap between them; the top one has the round corners. */
  const pile = (x, m, index) => {
    const parts = shown.filter((k) => m[k] > 0); let low = 0;
    return parts.map((k, n) => {
      const from = low; low += m[k];
      if (n === parts.length - 1 && !from) return column(x, m[k], all[k][2], index);
      const top = y(low); const foot = y(from) - (from ? 2 : 0);
      return s('rect', { class: 'column', '--i': index, fill: all[k][2], x, y: top, width: bar, height: Math.max(foot - top, 1), rx: n === parts.length - 1 ? 3 : 0 });
    });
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
      const show = () => label.show(middle, [h('b', null, monthName(m.month)), ...shown.map((k) => h('div', null, shown.length < 2 ? euros(m[k]) : `${all[k][0]} ${euros(m[k])}`)), stack && shown.length > 1 && h('div', null, `Total ${euros(shown.reduce((sum, k) => sum + m[k], 0))}`)].filter(Boolean));
      return [
        stack ? pile(middle - bar / 2, m, index) : shown.map((k, n) => m[k] > 0 && column(only ? middle - bar / 2 : middle + (n ? 1 : -bar - 1), m[k], all[k][2], index)),
        (slot > 30 || index % 2 === months.length % 2 - 1 + (months.length % 2 ? 0 : 2)) && s('text', { x: middle, y: height - 6, 'text-anchor': 'middle', class: m.month === current ? 'now' : '' }, monthShort(m.month)),
        s('rect', {
          class: 'hit', x, y: 0, width: slot, height, rx: 8, tabindex: 0, role: 'link',
          'aria-label': `${monthName(m.month)}: ${shown.map((k) => `${all[k][0].toLowerCase()} ${euros(m[k])}`).join(', ')}`,
          onclick: () => open(m.month), onkeydown: (event) => event.key === 'Enter' && open(m.month),
          onpointerenter: show, onfocus: show, onpointerleave: label.hide, onblur: label.hide,
        }),
      ];
    })));
  return h('figure', null, shown.length > 1 && key(shown.map((k) => all[k].slice(1))), box,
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
  const part = (name, color, value) => h('span', null, h('i', { '--c': color }), `${name} `, h('b', null, euros(value)));
  const { told, marks } = reader({
    width, height, base, unit: 'month', xs: series.map((_, n) => x(n)),
    dots: (n) => [[y(cash(series[n])), 'var(--out)'], [y(all(series[n])), 'var(--kept)']],
    tell: (n) => [monthName(series[n].month), euros(all(series[n])), part('Cash', 'var(--out)', series[n].cash), part('Invested', 'var(--kept)', series[n].invested)],
  });
  box.append(s('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': `Cash and investments, now ${euros(all(series.at(-1)))}` },
    ticks.map((value) => [
      s('line', { class: 'grid', x1: left, x2: width, y1: y(value), y2: y(value) }),
      s('text', { x: left - 8, y: y(value) + 4, 'text-anchor': 'end' }, compact(value)),
    ]),
    s('g', { class: 'areas' },
      s('path', { d: area(() => 0, cash), fill: 'var(--out)' }),
      s('path', { d: area(cash, all), fill: 'var(--kept)', stroke: 'var(--ground)', 'stroke-width': 2 })),
    series.map((p, index) => index % Math.ceil(series.length / (width / 115)) === 0 && s('text', { x: x(index), y: height - 6, 'text-anchor': !index ? 'start' : x(index) > width - 36 ? 'end' : 'middle' }, monthYear(p.month))),
    marks));
  return h('figure', null, told, box,
    table(count(series.length, 'month'), ['Month', 'Cash', 'Invested'], [...series].reverse().map((p) => [monthYear(p.month), euros(p.cash), euros(p.invested)])));
}

/** What a regular payment cost each time. The newest that fit; `id` is the one to start with. */
export function paymentsChart(width, all, { id, color, name }) {
  const height = 170; const base = height - 24; const left = 44;
  const room = Math.floor((width - left) / 6); const at = all.findIndex((p) => p.id === id);
  const from = Math.max(0, Math.min(all.length - room, at)); const shown = all.slice(from, from + room);
  const ticks = steps(Math.max(...shown.map((p) => p.amount), 0.01)); const top = ticks.at(-1);
  const y = (value) => base - (Math.max(value, 0) / top) * (base - 10);
  const slot = Math.min((width - left) / shown.length, 64); const bar = Math.min(24, slot * 0.66); const xs = shown.map((_, n) => left + slot * (n + 0.5));
  const bars = shown.map((p, n) => {
    const head = Math.min(y(p.amount), base - 1); const r = Math.min(4, base - head, bar / 2);
    return s('path', { class: 'pay', '--c': color, d: `M${xs[n] - bar / 2} ${base}V${head + r}q0 ${-r} ${r} ${-r}h${bar - 2 * r}q${r} 0 ${r} ${r}V${base}Z` });
  });
  const { told, marks } = reader({
    width, height, base, unit: 'payment', xs, start: at - from,
    chose: (n) => bars.forEach((node, i) => node.classList.toggle('on', i === n)), tell: (n) => [dayFull(shown[n].date), cents(shown[n].amount)],
  });
  // A mark below the bars, where there is room for its words.
  const gap = Math.ceil(76 / slot); const dated = (n) => n % gap === 0 && (n === 0 || xs[n] < width - 30);
  const box = h('div', { class: 'chart' }, s('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': `${count(shown.length, 'payment')} ${name}, the last ${cents(shown.at(-1).amount)}` },
    ticks.map((value) => [
      s('line', { class: 'grid', x1: left, x2: width, y1: y(value), y2: y(value) }),
      s('text', { x: left - 8, y: y(value) + 4, 'text-anchor': 'end' }, compact(value)),
    ]), bars,
    shown.map((p, n) => dated(n) && s('text', { x: n ? xs[n] : xs[n] - bar / 2, y: height - 6, 'text-anchor': n ? 'middle' : 'start' }, monthYear(p.date))),
    marks));
  return h('figure', null, told, box, shown.length < all.length && h('p', { class: 'small quiet' }, `The chart shows ${shown.length} of ${all.length} payments.`),
    table(`Payments ${name}`, ['Date', 'Amount'], [...all].reverse().map((p) => [dayFull(p.date), cents(p.amount)])));
}

/** Round marks between two values, for a line that need not start at zero. */
export function between(low, high, about = 3) {
  const raw = (high - low) / about || high / 10 || 1; const size = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * size).find((n) => n >= raw * 0.999);
  const out = []; const start = Math.ceil(low / step - 1e-9);
  for (let n = start; n * step <= high + step * 1e-9; n += 1) out.push(n * step);
  return { ticks: out, step };
}

const days = (iso) => Date.parse(`${iso}T12:00:00Z`) / 86400000;

/** What one coin or share cost, day by day. `paid`: the average price it was bought at. */
export function priceChart(width, prices, { paid, name }) {
  const height = 210; const base = height - 24; const values = prices.map((p) => p[1]);
  let low = Math.min(...values); let high = Math.max(...values); const own = high - low || high / 10;
  // The purchase price belongs in, unless the line would become flat.
  const near = paid > 0 && Math.max(high, paid) - Math.min(low, paid) <= own * 3;
  if (near) { low = Math.min(low, paid); high = Math.max(high, paid); }
  const air = (high - low || high / 10) * 0.06; low = Math.max(low - air, 0); high += air;
  const { ticks, step } = between(low, high);
  const digits = Math.max(0, Math.min(6, -Math.floor(Math.log10(step) + 1e-9) + (/^25/.test(String(step).replace(/[0.]/g, '')) ? 1 : 0)));
  const mark = written({ style: 'currency', currency: 'EUR', minimumFractionDigits: digits, maximumFractionDigits: digits });
  const left = Math.max(...ticks.map((n) => mark(n).length)) * 7 + 10; const right = width - 6;
  const first = days(prices[0][0]); const span = days(prices.at(-1)[0]) - first || 1;
  const x = (day) => left + ((right - left) * (days(day) - first)) / span;
  const y = (value) => base - ((value - low) / (high - low)) * (base - 10);
  const line = prices.map(([day, value]) => `${x(day).toFixed(1)} ${y(value).toFixed(1)}`).join('L');
  const box = h('div', { class: 'chart' });
  const { told, marks } = reader({
    width, height, base, unit: 'day', xs: prices.map(([day]) => x(day)), dots: (n) => [[y(prices[n][1]), 'var(--kept)']],
    tell: (n) => [dayFull(prices[n][0]), priced(prices[n][1])],
  });
  const parts = Math.max(2, Math.min(4, Math.floor(width / 120))); const long = span > 300;
  const dates = Array.from({ length: parts }, (_, n) => new Date((first + (span * n) / (parts - 1)) * 86400000).toISOString().slice(0, 10));
  box.append(s('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': `Price of ${name} from ${dayNear(prices[0][0])}, ${priced(values[0])}, to ${dayNear(prices.at(-1)[0])}, ${priced(values.at(-1))}` },
    ticks.map((value) => [
      s('line', { class: 'grid', x1: left, x2: right, y1: y(value), y2: y(value) }),
      s('text', { x: left - 8, y: y(value) + 4, 'text-anchor': 'end' }, mark(value)),
    ]),
    near && s('line', { class: 'paid', x1: left, x2: right, y1: y(paid), y2: y(paid) }),
    s('g', { class: 'areas' },
      s('path', { class: 'under', d: `M${line}L${right} ${base}L${left} ${base}Z` }),
      s('path', { class: 'line', d: `M${line}` })),
    [...new Set(dates)].map((day, n, all) => s('text', { x: x(day), y: height - 6, 'text-anchor': !n ? 'start' : n === all.length - 1 ? 'end' : 'middle' }, long ? monthYear(day) : dayNear(day))),
    marks));
  const months = [...new Map(prices.map(([day, value]) => [day.slice(0, 7), value]))].reverse();
  return h('figure', null, told, near && key([['Price', 'var(--kept)', 'stroke'], ['Average purchase price', 'var(--quiet)', 'dashes']]), box,
    table(`Price of ${name}`, ['Month', 'Last price'], months.map(([month, value]) => [monthYear(month), priced(value)])));
}

const few = written({ style: 'currency', currency: 'EUR', maximumSignificantDigits: 4 });
/** €47,230.00, but €0.07312 for a coin worth cents. */
export const priced = (value) => (Math.abs(value) < 1 ? few(value) : cents(value));
