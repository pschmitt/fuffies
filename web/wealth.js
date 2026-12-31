import { wealthChart } from './charts.js';
import { cents, count, dayFull, dayNear, dayShort, euros, h, number, shift, signed } from './lib.js';
import { icon } from './icon.js';
import { propertyPart } from './loans.js';
import { app, big, draw, head } from './ui.js';

export const RANGES = [['1', '1 year', 12], ['2', '2 years', 24], ['5', '5 years', 60], ['all', 'All', 1200]];
export const firstMonth = (range) => {
  const months = (RANGES.find(([id]) => id === range) || RANGES[1])[2];
  const now = new Date();
  return months > 1000 ? '1970-01' : shift(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`, -months);
};

const DAY = 86400000;
/** How many, and what one costs. A price is from today unless it says otherwise. */
const pieces = (x) => {
  const old = x.priceDay && Date.now() - new Date(x.priceDay) > 5 * DAY ? ` on ${dayShort(x.priceDay)}` : '';
  const unit = /^[A-Z]{2}[A-Z0-9]{9}\d$/.test(x.currency) ? (x.units === 1 ? 'share' : 'shares') : x.currency; // an ISIN says nothing
  return h('span', { class: 'small quiet' }, `${number(x.units)} ${unit}${x.price === null ? ', at purchase price' : ` × ${cents(x.price)}${old}`}`);
};
const gain = (x) => {
  const more = x.price === null || !x.cost ? 0 : x.value - x.cost;
  return Math.abs(more) >= 0.005 && h('span', { class: `small gain ${more > 0 ? 'plus' : 'alarm'}` },
    signed(more), h('span', { class: 'hidden' }, ' since purchase'));
};
const holding = (x) => h('li', null, icon(x.name, x.icon), h('span', { class: 'who' }, x.name), h('span', { class: 'sum' }, cents(x.value)), pieces(x), gain(x));

export function wealthView(accounts, series, range, loans) {
  if (!accounts.length && !loans?.loans.length) {
    return { view: [h('h1', { class: 'hidden' }, 'Wealth'), h('p', { class: 'empty' }, 'No accounts yet. ', h('a', { href: '/sources' }, 'Connect a bank or upload a statement'), ' to get started.')], draw: () => {} };
  }
  const open = accounts.filter((a) => !a.closed && Math.abs(a.balance) >= 0.005);
  const own = open.filter((a) => !a.shared); const shared = open.filter((a) => a.shared);
  const old = accounts.filter((a) => !open.includes(a));
  const sum = (list) => list.reduce((all, a) => all + a.balance, 0);
  const list = (items) => h('ul', { class: 'lines' }, [...items].sort((a, b) => b.balance - a.balance).map((a) => h('li', null, h('a', { href: `/bookings?account=${encodeURIComponent(a.id)}` },
    icon(a.title, a.icon), h('span', { class: 'who' }, a.title), h('span', { class: 'sum' }, cents(a.balance)),
    a.holdings.length === 1 ? [pieces(a.holdings[0]), gain(a.holdings[0])]
      : h('span', { class: 'small quiet' }, a.holdings.length ? `${a.holdings.length} positions` : `Last transaction ${dayNear(a.last)}`, a.pending ? `, ${signed(a.pending)} pending` : null)),
  a.holdings.length > 1 && h('ul', { class: 'holdings' }, [...a.holdings].sort((x, y) => y.value - x.value).map(holding)))));
  const group = (title, items, note) => items.length > 0 && h('section', null, head(title, h('span', { class: 'quiet' }, note || euros(sum(items)))), list(items));
  const first = series[0]; const change = first && Math.round(sum(own) - first.cash - first.invested);
  const chart = h('div', { class: 'draw' });
  const view = [
    h('h1', { class: 'hidden' }, 'Wealth'),
    h('section', null,
      h('p', { class: 'left' }, big(sum(own) + (loans?.counted ? loans.equity : 0)),
        loans?.counted && loans.loans.length > 0 && h('span', null, `including ${euros(loans.equity)} equity in property`),
        first && h('span', null, `${signed(change).replace(/[.,]00/, '')}${loans?.counted ? ' in cash and investments' : ''} since ${first.month === '1970-01' ? 'the start' : dayFull(`${first.month}-01`).replace(/^\d+ /, '')}`)),
      h('div', { class: 'chips' }, RANGES.map(([id, name]) => h('button', { class: 'chip', 'aria-pressed': String(id === range), onclick: () => app.go(id === '2' ? '/wealth' : `/wealth?range=${id}`, true) }, name))),
      chart),
    h('div', { class: 'pair' },
      h('div', null, group('Cash', own.filter((a) => !a.invested)), group('Investments', own.filter((a) => a.invested)), propertyPart(loans)),
      h('div', null, group('Shared accounts', shared, `${euros(sum(shared))}, not included above`),
        old.length > 0 && h('details', null, h('summary', null, count(old.length, 'empty or closed account')), list(old)),
        h('div', null, h('a', { class: 'more', href: '/contacts?show=accounts' }, 'Edit names and icons')))),
  ];
  return { view, draw: () => series.length > 1 && draw(chart, (width) => wealthChart(width, series)) };
}
