import { emblem, icons, landscape } from './art.js';
import { monthsChart } from './charts.js';
import { icon } from './icon.js';
import { count, euros, h, monthName, shift } from './lib.js';
import { pile } from './pile.js';
import { app, big, draw, facts, fold, glyph, head, row } from './ui.js';

function forecast(sum) {
  const pace = sum.spent - sum.usualByNow;
  const before = sum.current ? `by the same day in the 3 months before (${euros(sum.usualByNow)} on average)`
    : `the average of the 3 months before (${euros(sum.usualByNow)})`;
  const you = sum.current ? 'So far you spent' : 'You spent';
  const than = !sum.usualByNow ? '' : Math.abs(pace) < 25 ? `${you} about as much as ${before}.`
    : `${you} ${euros(Math.abs(pace))} ${pace > 0 ? 'more' : 'less'} than ${before}.`;
  const changes = than ? sum.changes || [] : [];
  const part = (title, list) => list.length > 0 && h('div', null, h('dt', null, title), h('dd', null, list.map((c) => h('a', {
    href: `/bookings?month=${sum.month}&category=${encodeURIComponent(c.id)}`,
  }, glyph(emblem(c.id)), c.name, ' ', h('b', null, `${c.by > 0 ? '+' : '-'}${euros(Math.abs(c.by))}`)))));
  return [
    h('p', { class: 'pace quiet' }, than,
      sum.toComeCount > 0 && [' ', h('a', { href: '/plan' }, `${count(sum.toComeCount, 'fixed cost')}`), ` still to come (${euros(sum.toCome)}).`],
      sum.expected > sum.spent + 25 && ` Expected total this month: ${euros(sum.expected)}.`),
    changes.length > 0 && h('dl', { class: 'changes' },
      part('More spent on', changes.filter((c) => c.by > 0)), part('Less spent on', changes.filter((c) => c.by < 0))),
  ];
}

function spending(sum) {
  const top = Math.max(...sum.categories.map((c) => Math.max(c.amount, c.usual, c.limit || 0)), 1);
  const items = sum.categories.map((c) => h('li', null, h('a', {
    href: `/bookings?month=${sum.month}&category=${encodeURIComponent(c.id)}`,
  },
  icon(c.name, null, '', emblem(c.id)), h('span', null, c.name), h('span', { class: 'amount' }, c.limit && h('span', { class: `small ${c.amount > c.limit ? 'alarm' : 'quiet'}` }, `limit ${euros(c.limit)} `), euros(c.amount)),
  h('span', { class: 'track' }, c.amount > 0 && h('b', { class: c.limit && c.amount > c.limit ? 'over' : null, '--w': `${(c.amount / top) * 100}%` }), c.usual > 0 && h('u', { '--u': `${(c.usual / top) * 100}%`, title: `Usually ${euros(c.usual)}` })))));
  return h('section', { class: 'at-spending' },
    head('Spending by category', sum.uncategorised > 0 && h('a', { class: 'more', href: `/bookings?month=${sum.month}&open=1` }, `Categorize ${count(sum.uncategorised, 'transaction')}`)),
    h('div', { class: 'key' }, h('span', null, h('i', { '--c': 'var(--out)' }), 'This month'), h('span', null, h('i', { class: 'tick' }), 'Average of the 3 months before')),
    items.length ? h('div', { class: 'spend' }, fold(items, 9, ['smaller one', 'smaller ones'])) : h('p', { class: 'empty' }, 'No spending yet.'));
}

export function monthView({ summary: sum, months, recent, own }) {
  const bare = !recent.length && !own && !months.some((m) => m.spent || m.income); // nothing in the ledger yet
  const over = sum.left < 0;
  const month = (by) => { const target = shift(sum.month, by); return target === sum.today.slice(0, 7) ? '/' : `/?month=${target}`; };
  const latest = sum.month >= sum.today.slice(0, 7);
  const list = (what, scope = 'own') => `/bookings?month=${sum.month}&scope=${scope}&${what}`;
  const chart = h('div', { class: 'draw' });
  const view = h('div', { class: 'pair' },
    h('div', null,
      h('div', { class: 'at-note' },
        h('section', { class: `fifty${over ? ' over' : ''}` },
          h('div', { class: 'land', art: landscape }),
          h('div', { class: 'month' },
            h('button', { class: 'icon', 'aria-label': 'Previous month', art: icons.back, onclick: () => app.go(month(-1)) }),
            h('h1', null, monthName(sum.month)),
            h('button', { class: 'icon', 'aria-label': 'Next month', art: icons.next, disabled: latest, onclick: () => app.go(month(1)) })),
          h('p', { class: 'left' },
            big(sum.left),
            h('span', null, `${over ? { set: 'You spent more than your budget of', usual: 'You spent more than your usual income of', income: 'You spent more than this month’s income' }[sum.allowanceSource]
              : { set: 'left of your budget of', usual: 'left of your usual income of', income: 'left of this month’s income' }[sum.allowanceSource]}${
              sum.allowanceSource === 'income' ? '' : ` ${euros(sum.allowance)}`}`),
            !over && h('span', { class: 'fuffies' }, count(Math.round(sum.left / sum.note), 'fuffi', 'fuffies'))),
          h('div', { class: 'days', role: 'img', 'aria-label': `Day ${sum.day} of ${sum.days}` },
            Array.from({ length: sum.days }, (_, index) => h('i', { class: index < sum.day ? 'past' : null })))),
        facts([['Income', sum.income, list('kind=earned')], ['Spent', sum.spent, list('kind=spent')], ['Invested', sum.invested, list('kind=invest')]]),
        bare ? h('p', { class: 'pace' }, 'No transactions yet. ', h('a', { href: '/sources' }, 'Connect a bank or upload a statement'), ' to get started.') : forecast(sum)),
      h('section', { class: 'at-latest' },
        head('Recent transactions', h('a', { class: 'more', href: `/bookings?month=${sum.month}` }, 'View all')),
        recent.length ? recent.map((b) => row(b, true)) : h('p', { class: 'empty' }, 'No transactions this month.'))),
    h('div', null,
      spending(sum),
      sum.shared && h('section', { class: 'shared at-shared' },
        h('h2', null, 'Shared account'),
        h('p', { class: 'big wide' }, euros(sum.shared.balance)),
        facts([['Spent', sum.shared.spent, list('kind=spent', 'shared')], ['You paid in', sum.shared.youPaidIn, list('kind=shared')], ['Others paid in', sum.shared.othersPaidIn, list('kind=earned', 'shared')]]),
        h('a', { class: 'more', href: `/bookings?month=${sum.month}&scope=shared` }, 'View transactions')),
      own >= sum.note && h('section', { class: 'at-pile' }, head('Your net worth in fuffies', h('a', { class: 'more', href: '/wealth' }, euros(own))), pile(own, sum.note)),
      h('section', { class: 'at-year' }, head('Last 12 months'), chart)));
  return { view: [view], draw: () => draw(chart, (width) => monthsChart(width, months, sum.month, (m) => { app.go(`/?month=${m}`); scrollTo(0, 0); })) };
}
