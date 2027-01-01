// What comes back every month, limits and goals.
import { emblem, icons } from './art.js';
import { monthsChart } from './charts.js';
import { icon } from './icon.js';
import { call, cents, count, dayShort, euros, h, monthYear } from './lib.js';
import { loansPart } from './loans.js';
import { app, attempt, big, draw, field, figureField, fold, head, once, sheet, toast, way } from './ui.js';

const EVERY = { month: 'monthly', quarter: 'quarterly', half: 'every 6 months', year: 'yearly' };

function fixedCosts(fixed) {
  const line = (r) => h('li', null, h('a', { href: r.contact ? `/bookings?contact=${r.contact}` : `/bookings?q=${encodeURIComponent(r.payee)}` },
    icon(r.payee, r.icon), h('span', { class: 'who' }, r.payee), h('span', { class: 'sum' }, cents(r.amount)),
    h('span', { class: 'small quiet' }, r.route ? way(r.route) : r.categoryName || 'To shared account', `, next around ${dayShort(r.next)}`,
      r.before && h('span', { class: r.kind !== 'income' && r.amount > r.before ? 'alarm' : null }, `, previously ${cents(r.before)}`)),
    h('span', { class: 'small quiet right' }, EVERY[r.every])));
  const costs = fixed.items.filter((r) => r.kind !== 'income');
  const income = fixed.items.filter((r) => r.kind === 'income');
  return h('section', null, head('Fixed costs'),
    h('p', { class: 'left' }, big(fixed.perMonth, 'mid'), h('span', null, 'per month, including yearly costs')),
    costs.length ? h('div', { class: 'lines' }, fold(costs.map(line), 10, ['smaller one', 'smaller ones'])) : h('p', { class: 'empty' }, 'No fixed costs found yet. Fuffies needs about three months of transactions.'),
    income.length > 0 && [h('h3', null, 'Regular income'), h('div', { class: 'lines' }, h('ul', null, income.map(line)))]);
}

async function openLimit(c) {
  const amount = figureField({ id: 'limit', min: 1, placeholder: 'No limit', value: c.limit });
  const chart = h('div', { class: 'draw' });
  const save = once(async (limit) => {
    if (await attempt(() => call(`/limits/${encodeURIComponent(c.id)}`, { method: 'PUT', body: { limit } }), limit ? `Limit for ${c.name} set to ${euros(limit)} per month.` : 'Limit removed.')) { dialog.close(); app.route(); }
  });
  const dialog = sheet(c.name,
    h('p', { class: 'quiet' }, `${euros(c.spent)} this month, usually ${euros(c.usual)}.`), chart,
    h('form', { onsubmit: (event) => { event.preventDefault(); save(amount.figure() || null); } },
      field('Monthly limit (€)', amount),
      h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'), c.limit && h('button', { type: 'button', class: 'plain', onclick: () => save(null) }, 'Remove limit'),
        h('a', { class: 'plain', href: `/bookings?category=${encodeURIComponent(c.id)}`, onclick: () => dialog.close() }, 'View transactions'))));
  attempt(async () => {
    const months = await call(`/months?count=12&category=${encodeURIComponent(c.id)}`);
    draw(chart, (width) => monthsChart(width, months, null, (m) => { dialog.close(); app.go(`/bookings?month=${m}&category=${encodeURIComponent(c.id)}`); }, { only: 'spent', height: 150 }));
  });
}

function limits(budgets) {
  const line = (c) => {
    const top = Math.max(c.limit || c.usual, c.spent, 1);
    return h('li', null, h('button', { onclick: () => openLimit(c) },
      icon(c.name, null, '', emblem(c.id)), h('span', null, c.name),
      h('span', { class: 'amount' }, euros(c.spent), h('span', { class: `small ${c.limit && c.spent > c.limit ? 'alarm' : 'quiet'}` }, c.limit ? ` of ${euros(c.limit)}` : ` usually ${euros(c.usual)}`)),
      c.limit && h('span', { class: 'track' }, c.spent > 0 && h('b', { class: c.spent > c.limit ? 'over' : null, '--w': `${(c.spent / top) * 100}%` }), c.spent > c.limit && h('u', { '--u': `${(c.limit / top) * 100}%` }))));
  };
  const set = budgets.filter((c) => c.limit); const free = budgets.filter((c) => !c.limit && (c.usual >= 1 || c.spent > 0));
  return h('section', null, head('Monthly limits'),
    set.length ? h('ul', { class: 'spend' }, set.map(line)) : h('p', { class: 'quiet' }, 'Choose a category to set a monthly limit.'),
    free.length > 0 && (set.length ? h('details', null, h('summary', null, `${count(free.length, 'category', 'categories')} without a limit`), h('ul', { class: 'spend' }, free.map(line)))
      : h('div', { class: 'spend' }, fold(free.map(line), 7, ['more category', 'more categories']))));
}

function openGoal(accounts, goal = {}) {
  const name = h('input', { id: 'goal', required: true, maxlength: 80, placeholder: 'For example a new bicycle', value: goal.name ?? '' });
  const target = figureField({ id: 'target', min: 1, required: true, value: goal.target });
  const due = h('input', { id: 'due', type: 'date', value: goal.due ?? '' });
  const account = h('select', { id: 'from' }, h('option', { value: '' }, 'All cash accounts'),
    accounts.filter((a) => !a.closed && !a.invested && a.balance).map((a) => h('option', { value: a.id, selected: a.id === goal.account }, a.title)));
  const send = once(async (method, path, body, done) => { if (await attempt(() => call(path, { method, body }), done)) { dialog.close(); app.route(); } });
  const { id, saved, perMonth, ...before } = goal;
  const remove = async () => {
    await send('DELETE', `/goals/${id}`);
    toast(`${goal.name} deleted.`, { name: 'Undo', run: () => attempt(() => call('/goals', { method: 'POST', body: before }), 'Restored.').then(app.route) });
  };
  const dialog = sheet(goal.id ? 'Goal' : 'New goal', h('form', {
    onsubmit: (event) => {
      event.preventDefault();
      send(goal.id ? 'PUT' : 'POST', goal.id ? `/goals/${goal.id}` : '/goals', { name: name.value, target: target.figure(), due: due.value || null, account: account.value || null }, 'Saved.');
    },
  }, field('Name', name), field('Target amount (€)', target), field('Target date (optional)', due), field('Savings account', account),
  h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'), goal.id && h('button', { type: 'button', class: 'plain', onclick: remove }, 'Delete'))));
}

function goalList(goals, accounts) {
  return h('section', null, head('Goals', h('button', { class: 'more', onclick: () => openGoal(accounts()) }, 'Add goal')),
    goals.length ? h('ul', { class: 'spend' }, goals.map((g) => h('li', null, h('button', { onclick: () => openGoal(accounts(), g) },
      icon(g.name, null, '', icons.flag), h('span', null, g.name), h('span', { class: 'amount' }, euros(g.saved), h('span', { class: 'small quiet' }, ` of ${euros(g.target)}`)),
      h('span', { class: 'track tall' }, h('b', { class: 'kept', '--w': `${Math.min(Math.max(g.saved / g.target, 0), 1) * 100}%` })),
      h('span', { class: 'small quiet' }, g.saved >= g.target ? 'Goal reached.' : g.perMonth ? `${euros(g.perMonth)} per month until ${monthYear(g.due)}` : `${count(Math.ceil((g.target - g.saved) / 50), 'fuffi', 'fuffies')} to go`)))))
      : h('p', { class: 'quiet' }, 'Set a savings goal to see how much to put aside each month.'));
}

export const planView = (plan, accounts) => [
  h('h1', { class: 'hidden' }, 'Plan'),
  h('div', { class: 'pair' }, h('div', null, fixedCosts(plan.fixed), loansPart()), h('div', null, goalList(plan.goals, accounts), limits(plan.budgets))),
];
