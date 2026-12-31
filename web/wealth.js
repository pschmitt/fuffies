import { wealthChart } from './charts.js';
import { cents, count, dayFull, dayShort, euros, h, number, shift, signed } from './lib.js';
import { icon } from './icon.js';
import { propertyPart } from './loans.js';
import { app, big, draw, head } from './ui.js';

export const RANGES = [['1', 'One year', 12], ['2', 'Two years', 24], ['5', 'Five years', 60], ['all', 'All', 1200]];
export const firstMonth = (range) => {
  const months = (RANGES.find(([id]) => id === range) || RANGES[1])[2];
  const now = new Date();
  return months > 1000 ? '1970-01' : shift(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`, -months);
};

const holding = (x) => h('span', { class: 'small quiet' }, `${number(x.units)} ${x.currency}`,
  x.price === null ? ', at what you paid' : ` at ${cents(x.price)} (${dayShort(x.priceDay)})`,
  x.price !== null && x.cost ? [', ', h('span', { class: x.value >= x.cost ? 'plus' : 'alarm' }, signed(x.value - x.cost))] : null);

export function wealthView(accounts, series, range, loans) {
  if (!accounts.length && !loans?.loans.length) {
    return { view: [h('h1', { class: 'hidden' }, 'Wealth'), h('p', { class: 'empty' }, 'No accounts yet. ', h('a', { href: '/sources' }, 'Connect a bank or add a statement'), ' to begin.')], draw: () => {} };
  }
  const open = accounts.filter((a) => !a.closed && Math.abs(a.balance) >= 0.005);
  const own = open.filter((a) => !a.shared); const shared = open.filter((a) => a.shared);
  const old = accounts.filter((a) => !open.includes(a));
  const sum = (list) => list.reduce((all, a) => all + a.balance, 0);
  const list = (items) => h('ul', { class: 'lines' }, [...items].sort((a, b) => b.balance - a.balance).map((a) => h('li', null, h('a', { href: `/bookings?account=${encodeURIComponent(a.id)}` },
    icon(a.title, a.icon), h('span', { class: 'who' }, a.title), h('span', { class: 'sum' }, cents(a.balance)),
    a.holdings.length ? h('span', { class: 'stack' }, a.holdings.map(holding))
      : h('span', { class: 'small quiet' }, `Last booking ${dayFull(a.last)}`, a.pending ? `, ${signed(a.pending)} not final yet` : null)))));
  const group = (title, items, note) => items.length > 0 && h('section', null, head(title, h('span', { class: 'quiet' }, note || euros(sum(items)))), list(items));
  const first = series[0]; const change = first && Math.round(sum(own) - first.cash - first.invested);
  const chart = h('div', { class: 'draw' });
  const view = [
    h('h1', { class: 'hidden' }, 'Wealth'),
    h('section', null,
      h('p', { class: 'left' }, big(sum(own) + (loans?.counted ? loans.equity : 0)),
        loans?.counted && loans.loans.length > 0 && h('span', null, `with ${euros(loans.equity)} of property minus loans`),
        first && h('span', null, `${signed(change).replace(/[.,]00/, '')}${loans?.counted ? ' in cash and investments' : ''} since ${first.month === '1970-01' ? 'the start' : dayFull(`${first.month}-01`).replace(/^\d+ /, '')}`)),
      h('div', { class: 'chips' }, RANGES.map(([id, name]) => h('button', { class: 'chip', 'aria-pressed': String(id === range), onclick: () => app.go(id === '2' ? '/wealth' : `/wealth?range=${id}`, true) }, name))),
      chart),
    h('div', { class: 'pair' },
      h('div', null, group('Cash', own.filter((a) => !a.invested)), group('Investments', own.filter((a) => a.invested)), propertyPart(loans)),
      h('div', null, group('Shared accounts', shared, `${euros(sum(shared))}, not counted above`),
        old.length > 0 && h('details', null, h('summary', null, count(old.length, 'empty or closed account')), list(old)),
        h('div', null, h('a', { class: 'more', href: '/contacts?show=accounts' }, 'Change names and icons')))),
  ];
  return { view, draw: () => series.length > 1 && draw(chart, (width) => wealthChart(width, series)) };
}
