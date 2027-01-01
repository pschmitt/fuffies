import { priceChart, priced, wealthChart } from './charts.js';
import { amount, call, cents, count, dayFull, dayNear, euros, h, shift, signed, written } from './lib.js';
import { icon } from './icon.js';
import { propertyPart } from './loans.js';
import { openStatements } from './statements.js';
import { app, big, draw, head, sheet } from './ui.js';

export const RANGES = [['1', '1 year', 12], ['2', '2 years', 24], ['5', '5 years', 60], ['all', 'All', 1200]];
export const firstMonth = (range) => {
  const months = (RANGES.find(([id]) => id === range) || RANGES[1])[2];
  const now = new Date();
  return months > 1000 ? '1970-01' : shift(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`, -months);
};

const DAY = 86400000;
const since = (day) => Date.now() - new Date(day);
const percent = written({ style: 'percent', maximumFractionDigits: 1, signDisplay: 'exceptZero' });

/** What it gained since it was bought, null if the price or the cost is not known. */
const gained = (x) => (x.price === null || !x.cost ? null : x.value - x.cost);
const tone = (value) => (Math.abs(value) < 0.005 ? 'quiet' : value > 0 ? 'plus' : 'alarm');

const SPANS = [['3m', '3 months', 92], ['1y', '1 year', 366], ['all', 'All', Infinity]];
/** The price over time. Its place is kept while it loads, so nothing jumps. */
function priceHistory(x) {
  const box = h('div', { class: 'prices' });
  const show = (all, chosen) => {
    const age = (day) => (new Date(all.at(-1)[0]) - new Date(day)) / DAY;
    const spans = SPANS.filter(([, , days], n) => (!n || age(all[0][0]) > SPANS[n - 1][2]) && (age(all[0][0]) <= days || all.filter(([day]) => age(day) <= days).length > 4));
    const span = spans.find(([id]) => id === chosen) || spans.at(-1);
    const prices = all.filter(([day]) => age(day) <= span[2]); const change = prices.at(-1)[1] / prices[0][1] - 1;
    const chart = h('div', { class: 'draw' });
    box.replaceChildren(
      spans.length < 2 ? '' : h('div', { class: 'chips' }, spans.map((one) => h('button', { class: 'chip', 'aria-pressed': String(one === span), onclick: () => { show(all, one[0]); box.querySelector('[aria-pressed=true]').focus(); } }, one[1]))),
      h('p', { class: `change ${tone(change)}` }, percent(change), h('span', { class: 'quiet' }, ` since ${dayNear(prices[0][0])}`)), chart);
    draw(chart, (width) => priceChart(width, prices, { name: x.name, paid: x.cost && x.units ? x.cost / x.units : 0 }));
  };
  call(`/prices/${encodeURIComponent(x.currency)}`).then(({ prices }) => (prices.length > 1 ? show(prices, '1y') : box.remove()), () => box.remove());
  return box;
}

function openPosition(x) {
  const more = gained(x);
  const line = (name, value) => value && h('li', null, h('span', null, name), h('span', { class: 'sum' }, value));
  sheet(x.name, priceHistory(x), h('ul', { class: 'accounts' },
    line('Value', cents(x.value)),
    more !== null && line('Gain since purchase', h('span', { class: tone(more) }, `${signed(more)} (${percent(more / x.cost)})`)),
    line('Amount', amount(x, true)),
    x.price === null ? line('Current price', 'Unknown') : line(`Price${x.priceDay ? ` on ${dayNear(x.priceDay)}` : ''}`, priced(x.price)),
    x.cost && x.units && line('Average purchase price', priced(x.cost / x.units)),
    x.cost && line('Total paid', cents(x.cost)),
    line('Account', x.account.title)),
  h('a', { class: 'more', href: `/bookings?account=${encodeURIComponent(x.account.id)}` }, 'View transactions'));
}

/** Everything held in all accounts, one row each, the biggest first. */
function positions(accounts) {
  const all = accounts.flatMap((account) => {
    const rest = account.balance - account.holdings.reduce((sum, x) => sum + x.value, 0);
    return [...account.holdings.map((x) => ({ ...x, account })), ...(Math.abs(rest) >= 0.015 ? [{ account, name: account.title, icon: account.icon, value: rest }] : [])];
  }).sort((x, y) => y.value - x.value);
  const row = (x) => {
    const text = [icon(x.name, x.icon), h('span', { class: 'who' }, x.name), h('span', { class: 'sum' }, cents(x.value))];
    if (!x.currency) return h('li', null, h('a', { href: `/bookings?account=${encodeURIComponent(x.account.id)}` }, text, h('span', { class: 'small quiet' }, 'Cash')));
    const more = gained(x); const twice = all.some((y) => y !== x && y.currency === x.currency);
    const old = x.priceDay && since(x.priceDay) > 5 * DAY;
    return h('li', null, h('button', { class: 'position', onclick: () => openPosition(x) }, text,
      h('span', { class: 'small quiet' }, amount(x), twice && `, ${x.account.title}`),
      x.price === null ? h('span', { class: 'small quiet gain' }, 'at purchase price') : old ? h('span', { class: 'small quiet gain' }, `price of ${dayNear(x.priceDay)}`)
        : more !== null && h('span', { class: `small gain ${tone(more)}` }, percent(more / x.cost), h('span', { class: 'hidden' }, ' since purchase'))));
  };
  const small = all.filter((x) => Math.abs(x.value) < 1); const rest = all.filter((x) => !small.includes(x));
  return [h('ul', { class: 'lines' }, rest.map(row)), small.length > 0 && h('details', null, h('summary', null, `${count(small.length, 'position')} under ${euros(1)}`), h('ul', { class: 'lines' }, small.map(row)))];
}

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
    note(a) && h('span', { class: 'small quiet' }, note(a))))));
  // Only what is out of the ordinary: a balance of today needs no second line.
  const note = (a) => [a.pending && `${signed(a.pending)} pending`, a.unlisted && `${signed(a.unlisted)} not listed by the bank yet`, !a.holdings.length && since(a.last) > 45 * DAY && `Last transaction ${dayNear(a.last)}`].filter(Boolean).join(', ');
  const group = (title, items, body, apart) => items.length > 0 && h('section', null, head(title, h('strong', null, euros(sum(items)))),
    apart && h('p', { class: 'small quiet apart' }, 'Not included in the net worth above'), body(items));
  const invested = own.filter((a) => a.invested);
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
      h('div', null, group('Cash', own.filter((a) => !a.invested), list), group('Investments', invested, (items) => [positions(items),
        items.length > 1 && h('details', null, h('summary', null, `By account (${items.length})`), list(items))]), propertyPart(loans)),
      h('div', null, group('Shared accounts', shared, list, true),
        old.length > 0 && h('details', null, h('summary', null, count(old.length, 'empty or closed account')), list(old)),
        h('div', { class: 'sheet-links' }, h('button', { class: 'more', onclick: () => openStatements() }, 'Get statement'), h('a', { class: 'more', href: '/contacts?show=accounts' }, 'Edit names and icons')))),
  ];
  return { view, draw: () => series.length > 1 && draw(chart, (width) => wealthChart(width, series)) };
}
