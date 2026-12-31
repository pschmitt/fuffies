import { icons, landscape } from './art.js';
import { monthsChart } from './charts.js';
import { count, euros, h, monthName, shift } from './lib.js';
import { pile } from './pile.js';
import { app, big, draw, facts, fold, head, row } from './ui.js';

let thrown = false; // the notes fly once per visit

function wall(sum) {
  const total = Math.max(Math.round(sum.allowance / sum.note), 1);
  const used = Math.round(sum.spent / sum.note);
  const owner = [];
  sum.categories.forEach((category, index) => {
    for (let n = Math.max(Math.round(category.amount / sum.note), category.amount > 0 ? 1 : 0); n > 0; n -= 1) owner.push(index);
  });
  const moving = !thrown && used > 0;
  thrown = true;
  const node = h('div', { class: `wall${moving ? ' fresh' : ''}`, role: 'img', 'aria-label': `${count(total, 'fifty', 'fifties')} for the month, ${used} spent` });
  for (let index = 0; index < Math.max(total, used); index += 1) {
    const gone = index < Math.min(used, total);
    const props = { class: index >= total ? 'extra' : gone ? 'gone' : null };
    if (gone && moving) {
      props['--when'] = `${120 + index * 9}ms`;
      props['--dx'] = `${((index * 37) % 90) - 45}px`;
      props['--turn'] = `${((index * 53) % 140) - 70}deg`;
    }
    node.append(h('i', props));
  }
  return {
    node,
    light(index) {
      node.classList.toggle('showing', index !== null);
      [...node.children].forEach((note, n) => note.classList.toggle('lit', index !== null && owner[n] === index));
    },
  };
}

function forecast(sum) {
  const pace = sum.spent - sum.usualByNow;
  const than = Math.abs(pace) < 25 ? `You spent about as much as usual${sum.current ? ' by now' : ''}.`
    : `${euros(Math.abs(pace))} ${pace > 0 ? 'more' : 'less'} than usual${sum.current ? ' by this day of the month' : ''}.`;
  return h('p', { class: 'pace quiet' }, than,
    sum.toComeCount > 0 && [' ', h('a', { href: '/plan' }, `${count(sum.toComeCount, 'fixed cost')} of ${euros(sum.toCome)}`), ' still to come.'],
    sum.expected > sum.spent + 25 && ` The month will probably end at ${euros(sum.expected)} spent.`);
}

function spending(sum, notes) {
  const top = Math.max(...sum.categories.map((c) => Math.max(c.amount, c.usual, c.limit || 0)), 1);
  const items = sum.categories.map((c, index) => h('li', null, h('a', {
    href: `/bookings?month=${sum.month}&category=${encodeURIComponent(c.id)}`,
    onpointerenter: (event) => event.pointerType === 'mouse' && notes.light(index), onfocus: () => notes.light(index), onblur: () => notes.light(null),
  },
  h('span', null, c.name), h('span', { class: 'amount' }, c.limit && h('span', { class: `small ${c.amount > c.limit ? 'alarm' : 'quiet'}` }, `limit ${euros(c.limit)} `), euros(c.amount)),
  h('span', { class: 'track' }, c.amount > 0 && h('b', { class: c.limit && c.amount > c.limit ? 'over' : null, '--w': `${(c.amount / top) * 100}%` }), c.usual > 0 && h('u', { '--u': `${(c.usual / top) * 100}%`, title: `Usually ${euros(c.usual)}` })))));
  return h('section', { class: 'at-spending' },
    head('Where it went', sum.uncategorised > 0 && h('a', { class: 'more', href: `/bookings?month=${sum.month}&open=1` }, `Sort ${count(sum.uncategorised, 'booking')}`)),
    h('div', { class: 'key' }, h('span', null, h('i', { '--c': 'var(--out)' }), 'This month'), h('span', null, h('i', { class: 'tick' }), 'Three months before, on average')),
    items.length ? h('div', { class: 'spend', onpointerleave: () => notes.light(null) }, fold(items, 9, ['smaller one', 'smaller ones'])) : h('p', { class: 'empty' }, 'Nothing spent yet.'));
}

export function monthView({ summary: sum, months, recent, own }) {
  const bare = !recent.length && !own && !months.some((m) => m.spent || m.income); // nothing in the ledger yet
  const over = sum.left < 0;
  const notes = wall(sum);
  const month = (by) => { const target = shift(sum.month, by); return target === sum.today.slice(0, 7) ? '/' : `/?month=${target}`; };
  const latest = sum.month >= sum.today.slice(0, 7);
  const chart = h('div', { class: 'draw' });
  const view = h('div', { class: 'pair' },
    h('div', null,
      h('div', { class: 'at-note' },
        h('section', { class: `fifty${over ? ' over' : ''}` },
          h('div', { class: 'land', art: landscape }),
          h('div', { class: 'month' },
            h('button', { class: 'icon', 'aria-label': 'Month before', art: icons.back, onclick: () => app.go(month(-1)) }),
            h('h1', null, monthName(sum.month)),
            h('button', { class: 'icon', 'aria-label': 'Month after', art: icons.next, disabled: latest, onclick: () => app.go(month(1)) })),
          h('p', { class: 'left' },
            big(Math.abs(sum.left)),
            h('span', null, over
              ? `over ${sum.allowanceSource === 'set' ? 'your monthly amount' : 'a usual month’s income'}`
              : `left, that’s ${count(Math.round(sum.left / sum.note), 'fuffi', 'fuffies')}`)),
          h('div', { class: 'days', role: 'img', 'aria-label': `Day ${sum.day} of ${sum.days}` },
            Array.from({ length: sum.days }, (_, index) => h('i', { class: index < sum.day ? 'past' : null })))),
        notes.node,
        facts([['Came in', sum.income], ['Spent', sum.spent], ['Invested', sum.invested]]),
        bare ? h('p', { class: 'pace' }, 'No bookings yet. ', h('a', { href: '/sources' }, 'Connect a bank or add a statement'), ' to begin.') : forecast(sum)),
      h('section', { class: 'at-latest' },
        head('Latest bookings', h('a', { class: 'more', href: `/bookings?month=${sum.month}` }, 'All of this month')),
        recent.length ? recent.map((b) => row(b, true)) : h('p', { class: 'empty' }, 'No bookings this month.'))),
    h('div', null,
      spending(sum, notes),
      sum.shared && h('section', { class: 'shared at-shared' },
        h('h2', null, 'Shared account'),
        h('p', { class: 'big wide' }, euros(sum.shared.balance)),
        facts([['Spent together', sum.shared.spent], ['You paid in', sum.shared.youPaidIn], ['Others paid in', sum.shared.othersPaidIn]]),
        h('a', { class: 'more', href: `/bookings?month=${sum.month}&scope=shared` }, 'See its bookings')),
      own >= sum.note && h('section', { class: 'at-pile' }, head('All you own, in fuffies', h('a', { class: 'more', href: '/wealth' }, euros(own))), pile(own, sum.note)),
      h('section', { class: 'at-year' }, head('Twelve months'), chart)));
  return { view: [view], draw: () => draw(chart, (width) => monthsChart(width, months, sum.month, (m) => { app.go(`/?month=${m}`); scrollTo(0, 0); })) };
}
