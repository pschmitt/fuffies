// Loans: the part on the Plan page, a page for each loan, and what a change would bring.
import { key, steps, tip } from './charts.js';
import { asTyped, Away, call, cents, compact, count, dayFull, dayShort, euros, h, load, monthName, monthYear, rateOf, s } from './lib.js';
import { Schedule, whatIf } from './loan.js';
import { app, attempt, big, draw, field, figureField, head, problem, sheet } from './ui.js';

const percent = (value) => `${value.toLocaleString(undefined, { maximumFractionDigits: 6 })} %`;
const share = (value) => `${Math.floor(value * 100)} %`;
const EFFECT = { shorter: 'Be done sooner, same instalment', lower: 'Pay less each month, same end' };
const KEEP = { end: 'Same end, another instalment', payment: 'Same instalment, another end' };
const EVERY = { once: 'Once', month: 'Every month', year: 'Every year' };

// --- small parts of a form --------------------------------------------------

let serial = 0;
const input = (props) => { serial += 1; return h('input', { id: `loan-${serial}`, ...props }); };
const money = (value, props) => { serial += 1; return figureField({ id: `loan-${serial}`, value, ...props }); };
const rateField = (value, props) => money(value, { read: rateOf, max: 50, ...props });
const day = (value, props) => input({ type: 'date', value: value ?? '', ...props });
const choice = (options, chosen, props) => {
  serial += 1;
  return h('select', { id: `loan-${serial}`, ...props }, Object.entries(options).map(([value, name]) => h('option', { value, selected: value === String(chosen) }, name)));
};
/** What a field says, null as long as that is nothing or no possible figure. */
const amount = (node) => (node.validity.customError ? null : node.figure());

/** The charge for repaying early: none, the French maximum, or an amount. */
function chargeField(chosen, change) {
  const own = typeof chosen === 'number' && chosen > 0;
  const euro = money(own ? chosen : null, { oninput: change, 'aria-label': 'Charge in euros', placeholder: 'Euros', hidden: !own });
  const kind = choice({ none: 'None', france: 'The most French law allows', own: 'An amount' }, own ? 'own' : chosen || 'none', { onchange: () => { euro.hidden = kind.value !== 'own'; change?.(); } });
  return { node: [field('Charge for repaying early', kind), euro], get: () => (kind.value === 'own' ? amount(euro) : kind.value === 'none' ? null : kind.value) };
}

// --- on the Plan page -------------------------------------------------------

/** Fills itself, so the Plan page does not have to know about loans. */
export function loansPart() {
  const part = h('section', null);
  const show = (data) => part.replaceChildren(...[
    head('Loans', h('button', { class: 'more', onclick: () => openTerms() }, 'Add a loan')),
    data.loans.length ? h('ul', { class: 'spend' }, data.loans.map((l) => h('li', null, h('a', { href: `/loans/${l.id}` },
      h('span', null, l.terms.name), h('span', { class: 'amount' }, euros(l.debt), h('span', { class: 'small quiet' }, ' left')),
      h('span', { class: 'track tall', role: 'img', 'aria-label': `${share(l.share)} paid back` }, h('b', { class: 'kept', '--w': `${l.share * 100}%` })),
      h('span', { class: 'small quiet' }, l.next ? `Next ${cents(l.next.payment)} on ${dayFull(l.next.date)}` : 'Paid back'),
      h('span', { class: 'small quiet right' }, l.next && `until ${monthYear(l.end)}`)))))
      : !data.suggestions.length && h('p', { class: 'quiet' }, 'Add your mortgage to see what is left of it and what an extra repayment would save.'),
    ...data.suggestions.map((one) => h('div', { class: 'ask' },
      h('p', null, h('strong', null, `${cents(one.amount)} every month`), ` in ${one.categoryName}${one.payee ? `, to ${one.payee}` : ''}, ${count(one.count, 'time')} since ${monthYear(one.since)}.`),
      h('p', { class: 'small quiet' }, 'If this is a loan, add its terms from the contract. The payments are linked to it.'),
      h('button', { class: 'go', onclick: () => openTerms({ match: { category: one.category, account: one.account } }) }, 'Add this loan')))].filter(Boolean));
  load('/loans', show).catch((error) => { if (!(error instanceof Away)) problem(error); });
  return part;
}

// --- on the Wealth page -----------------------------------------------------

export function propertyPart(data) {
  if (!data?.loans.length) return null;
  const line = (name, value, small) => h('li', null, h('span', null, name), h('span', { class: 'sum' }, cents(value)), small && h('span', { class: 'small quiet' }, small));
  const change = (event) => attempt(async () => {
    await call('/settings', { method: 'PATCH', body: { countProperty: event.target.checked } }); await app.route();
  }).then((done) => { if (!done) event.target.checked = data.counted; });
  return h('section', null, head('Property and loans', h('span', { class: 'quiet' }, data.counted ? euros(data.equity) : `${euros(data.equity)}, not counted above`)),
    h('ul', { class: 'accounts' },
      data.loans.filter((l) => l.property !== null).map((l) => line('Property', l.property, `${l.terms.name}, your value of ${dayFull(l.terms.property.filter((v) => v.day <= l.today).map((v) => v.day).sort().at(-1))}`)),
      data.loans.map((l) => line(h('a', { href: `/loans/${l.id}` }, l.terms.name), -l.debt, `Remaining debt, ${share(l.share)} paid back`)),
      line(h('strong', null, 'Yours'), data.equity, 'Property minus loans')),
    h('label', { class: 'switch' }, h('input', { type: 'checkbox', checked: data.counted, onchange: change }), 'Count this in what you own'));
}

// --- charts -----------------------------------------------------------------

function yearsOf(schedule) {
  const years = new Map();
  const of = (date) => { const y = date.slice(0, 4); if (!years.has(y)) years.set(y, { year: y, interest: 0, principal: 0, extra: 0, rows: [], events: [] }); return years.get(y); };
  for (const r of schedule.table()) { const y = of(r.date); y.interest += r.interest; y.principal += r.principal; y.rows.push(r); }
  for (const e of schedule.happened()) { const y = of(e.date); if (e.kind === 'extra') y.extra += e.amount; y.events.push(e); }
  const list = [...years.values()].sort((a, b) => a.year - b.year);
  for (const y of list) y.debt = Number(schedule.debtOn(`${y.year}-12-31`)) / 100;
  return list;
}

function debtChart(width, schedule, loan) {
  const height = 220; const left = 44; const base = height - 24;
  const points = schedule.steps.map(([date, debt]) => ({ date, at: Date.parse(date), debt: Number(debt) / 100 }));
  const from = points[0].at; const to = Math.max(points.at(-1).at, from + 1);
  const ticks = steps(Math.max(...points.map((p) => p.debt), 1));
  const y = (value) => base - (value / ticks.at(-1)) * (base - 10);
  const x = (at) => left + ((width - left - 8) * (at - from)) / (to - from);
  const line = points.map((p) => `${x(p.at).toFixed(1)} ${y(p.debt).toFixed(1)}`).join('L');
  const box = h('div', { class: 'chart' }); const label = tip(box);
  const cursor = s('line', { stroke: 'var(--ink)', 'stroke-width': 1.5, y1: 4, y2: base, visibility: 'hidden' });
  const move = (event) => {
    const area = event.currentTarget.getBoundingClientRect(); const at = from + ((event.clientX - area.left) / area.width) * (to - from);
    const p = points.findLast((one) => one.at <= at) || points[0];
    cursor.setAttribute('x1', x(p.at)); cursor.setAttribute('x2', x(p.at)); cursor.setAttribute('visibility', 'visible');
    label.show(x(p.at), [h('b', null, `${euros(p.debt)} left`), h('div', null, dayFull(p.date))]);
  };
  const mark = (date, name) => {
    const at = x(Date.parse(date)); if (at < left || at > width) return null;
    const end = at > width - 110;
    return [s('line', { x1: at, x2: at, y1: 4, y2: base, stroke: 'var(--quiet)', 'stroke-width': 1.5, 'stroke-dasharray': '3 4' }),
      s('text', { x: at + (end ? -6 : 6), y: 14, 'text-anchor': end ? 'end' : 'start' }, name)];
  };
  const first = Number(points[0].date.slice(0, 4)); const last = Number(points.at(-1).date.slice(0, 4));
  const every = [1, 2, 5, 10, 20].find((n) => (last - first) / n <= (width - left) / 56) || 20;
  const marks = []; for (let n = Math.ceil((first + 0.01) / every) * every; n <= last; n += every) marks.push(n);
  box.append(s('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': `Remaining debt, ${euros(loan.debt)} today, paid back in ${monthName(loan.end)}` },
    ticks.map((value) => [s('line', { class: 'grid', x1: left, x2: width, y1: y(value), y2: y(value) }), s('text', { x: left - 8, y: y(value) + 4, 'text-anchor': 'end' }, compact(value))]),
    s('g', { class: 'areas' },
      s('path', { d: `M${x(from)} ${base}L${line}L${x(points.at(-1).at)} ${base}Z`, fill: 'var(--gone)' }),
      s('path', { d: `M${line}`, fill: 'none', stroke: 'var(--ink)', 'stroke-width': 2, 'stroke-linejoin': 'round' })),
    marks.map((n) => s('text', { x: Math.min(x(Date.parse(`${n}-01-01`)), width - 16), y: height - 6, 'text-anchor': 'middle' }, String(n))),
    loan.next && mark(loan.today, 'Today'), loan.fixedUntil && mark(loan.fixedUntil, 'New rate'), cursor,
    s('rect', { x: left, y: 0, width: width - left - 8, height: base, fill: 'transparent', onpointermove: move, onpointerdown: move, onpointerleave: () => { label.hide(); cursor.setAttribute('visibility', 'hidden'); } })));
  return h('figure', null, box);
}

function yearsChart(width, years, now, open) {
  const height = 200; const left = 44; const base = height - 24;
  const ticks = steps(Math.max(...years.map((y) => y.interest + y.principal + y.extra), 1));
  const y = (value) => base - (value / ticks.at(-1)) * (base - 10);
  const slot = (width - left) / years.length; const bar = Math.min(28, slot * 0.72); const every = Math.ceil(44 / slot);
  const box = h('div', { class: 'chart' }); const label = tip(box);
  box.append(s('svg', { viewBox: `0 0 ${width} ${height}`, role: 'group', 'aria-label': 'Interest and repayment per year' },
    ticks.map((value) => [s('line', { class: 'grid', x1: left, x2: width, y1: y(value), y2: y(value) }), s('text', { x: left - 8, y: y(value) + 4, 'text-anchor': 'end' }, compact(value))]),
    years.map((one, index) => {
      const middle = left + slot * (index + 0.5); const paid = one.principal + one.extra;
      const show = () => label.show(middle, [h('b', null, one.year), h('div', null, `Interest ${euros(one.interest)}`), h('div', null, `Paid back ${euros(paid)}`)]);
      return [
        s('g', { class: 'column', '--i': index },
          s('rect', { x: middle - bar / 2, width: bar, y: y(one.interest), height: Math.max(base - y(one.interest), 0), fill: 'var(--out)' }),
          s('rect', { x: middle - bar / 2, width: bar, y: y(one.interest + paid), height: Math.max(y(one.interest) - y(one.interest + paid) - 1.5, 0), fill: 'var(--kept)', rx: Math.min(3, bar / 3) })),
        (years.length - 1 - index) % every === 0 && s('text', { x: middle, y: height - 6, 'text-anchor': 'middle', class: one.year === now ? 'now' : '' }, slot * every > 40 ? one.year : `’${one.year.slice(2)}`),
        s('rect', { class: 'hit', x: middle - slot / 2, y: 0, width: slot, height, rx: 6, tabindex: 0, role: 'button', 'aria-label': `${one.year}: interest ${euros(one.interest)}, paid back ${euros(paid)}. Show its months`,
          onclick: () => open(one.year), onkeydown: (event) => event.key === 'Enter' && open(one.year), onpointerenter: show, onfocus: show, onpointerleave: label.hide, onblur: label.hide }),
      ];
    })));
  return h('figure', null, key([['Interest', 'var(--out)'], ['Paid back', 'var(--kept)']]), box);
}

// --- the page of one loan ---------------------------------------------------

function yearList(years, now) {
  const months = (one) => {
    const rows = [...one.rows.map((r) => [r.date, 0, r]), ...one.events.map((e) => [e.date, 1, e])].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1]));
    return h('table', { class: 'plain-table' }, h('thead', null, h('tr', null, ['Day', 'Instalment', 'Interest', 'Paid back', 'Debt'].map((name) => h('th', { scope: 'col' }, name)))),
      h('tbody', null, rows.map(([date, kind, r]) => (kind
        ? h('tr', { class: 'event' }, h('th', { scope: 'row' }, dayShort(date)), h('td', { colspan: 4 }, r.kind === 'extra' ? `Extra repayment ${cents(r.amount)}${r.charge ? `, charge ${cents(r.charge)}` : ''}` : `The bank says ${cents(r.amount)}`))
        : h('tr', null, h('th', { scope: 'row' }, dayShort(date)), [r.payment, r.interest, r.principal, r.debt].map((value) => h('td', null, exact(value))))))));
  };
  const item = (one) => {
    const body = h('div', { class: 'scroll' });
    const node = h('details', { 'data-year': one.year, ontoggle: () => { if (node.open && !body.firstChild) body.append(months(one)); } },
      h('summary', { class: one.year === now ? 'now' : null }, h('span', null, one.year), h('span', null, euros(one.interest)), h('span', null, euros(one.principal + one.extra)), h('span', null, euros(one.debt))), body);
    return node;
  };
  const past = years.filter((y) => y.year < now); const rest = years.filter((y) => y.year >= now);
  return h('div', { class: 'years' },
    h('p', { class: 'small quiet head' }, h('span', null, 'Year'), h('span', null, 'Interest'), h('span', null, 'Paid back'), h('span', null, 'Debt then')),
    past.length > 0 && rest.length > 0 ? h('details', { class: 'past' }, h('summary', null, count(past.length, 'earlier year')), past.map(item)) : past.map(item), rest.map(item));
}
const exact = (value) => value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function checkPart(loan) {
  const c = loan.check;
  if (!c) return h('section', null, head('Paid so far'), h('p', { class: 'quiet' }, 'Not linked to your bookings yet. ', h('button', { class: 'more', onclick: () => openTerms(loan.terms, loan.id) }, 'Say how to find the instalments')));
  if (!c.found) return h('section', null, head('Paid so far'), h('p', { class: 'warn' }, 'No booking fits what you entered.'), h('button', { class: 'more', onclick: () => openTerms(loan.terms, loan.id) }, 'Change how to find them'));
  const open = (id) => () => app.openBooking(id);
  const odd = [
    ...c.missing.map((m) => [m.date, h('li', null, h('span', { class: 'warn' }, 'No payment found'), h('span', { class: 'sum' }, cents(m.planned)), h('span', { class: 'small quiet' }, `Instalment ${m.n}, ${dayFull(m.date)}`))]),
    ...c.different.map((d) => [d.date, h('li', null, h('button', { class: 'more', onclick: open(d.bookings[0]) }, `${cents(d.paid)} paid`), h('span', { class: 'sum' }, `${d.paid > d.planned ? '+' : '−'}${cents(Math.abs(d.paid - d.planned))}`), h('span', { class: 'small quiet' }, `Planned ${cents(d.planned)}, ${dayFull(d.date)}`))]),
    ...c.other.map((o) => [o.date, h('li', null, h('button', { class: 'more', onclick: open(o.id) }, `${cents(o.paid)} paid`), h('span', { class: 'sum' }, ''), h('span', { class: 'small quiet' }, `${dayFull(o.date)}, near no instalment`))]),
  ].sort((a, b) => (a[0] < b[0] ? 1 : -1)).map(([, node]) => node);
  const all = c.fits + c.different.length + c.missing.length;
  return h('section', null, head('Paid so far', h('span', { class: 'quiet' }, cents(c.paid))),
    h('p', null, odd.length ? `${c.fits} of ${count(all, 'instalment')} since ${monthYear(c.since)} are as planned.` : `${all === 1 ? 'The instalment' : `All ${all} instalments`} since ${monthYear(c.since)} ${all === 1 ? 'is' : 'are'} as planned, to the cent.`),
    odd.length > 0 && h('div', null, h('ul', { class: 'accounts' }, odd.slice(0, 6)), odd.length > 6 && h('details', null, h('summary', null, `${odd.length - 6} more`), h('ul', { class: 'accounts' }, odd.slice(6)))));
}

const put = (loan, terms, done) => attempt(async () => { await call(`/loans/${loan.id}`, { method: 'PUT', body: terms }); await app.route(); }, done);

/** One entry of a list in the terms: extra repayments, rates, the bank's figures and so on. */
function openEntry(loan, name, title, parts, read, index) {
  const list = loan.terms[name];
  const save = async (next, done) => { if (await put(loan, { ...loan.terms, [name]: next }, done)) dialog.close(); };
  const dialog = sheet(title, h('form', { onsubmit: (event) => { event.preventDefault(); save([...list.filter((_, n) => n !== index), read()], 'Saved.'); } }, parts,
    h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'), index !== undefined && h('button', { type: 'button', class: 'plain', onclick: () => save(list.filter((_, n) => n !== index), 'Removed.') }, 'Remove'))));
}

function openExtra(loan, index) {
  const old = loan.terms.extras[index] || { day: loan.next?.date, every: 'once', effect: 'shorter' };
  const euro = money(old.amount, { required: true, min: 0.01 }); const when = day(old.day, { required: true }); const until = day(old.until);
  const every = choice(EVERY, old.every, { onchange: () => { last.hidden = every.value === 'once'; } }); const effect = choice(EFFECT, old.effect); const charge = chargeField(old.charge);
  const last = h('div', { hidden: old.every === 'once' }, field('Last day', until, 'Empty means until the loan is paid back.'));
  openEntry(loan, 'extras', 'Extra repayment', [field('Amount in euros', euro), field('How often', every), field('On, or from', when), last, field('What it does', effect), charge.node],
    () => ({ amount: amount(euro), every: every.value, day: when.value, until: every.value === 'once' ? null : until.value || null, effect: effect.value, charge: charge.get() }), index);
}

function openRate(loan, index) {
  const old = loan.terms.rates[index] || { keep: 'end', assumed: true };
  const from = day(old.from, { required: true }); const rate = rateField(old.rate, { required: true }); const keep = choice(KEEP, old.keep); const euro = money(old.payment);
  const assumed = h('input', { type: 'checkbox', checked: old.assumed });
  openEntry(loan, 'rates', 'New rate', [field('From', from, 'The day the fixed rate ends.'), field('Rate in % a year', rate), field('What changes', keep), field('Instalment, if you know it', euro, 'Interest and principal, without insurance.'),
    h('label', { class: 'switch' }, assumed, 'This is my guess, not agreed yet')],
  () => ({ from: from.value, rate: amount(rate), keep: keep.value, payment: amount(euro), assumed: assumed.checked }), index);
}

function openKnown(loan, index) {
  const old = loan.terms.known[index] || { day: loan.today };
  const when = day(old.day, { required: true }); const debt = money(old.debt, { required: true });
  openEntry(loan, 'known', 'What the bank says', [h('p', { class: 'quiet' }, 'Take the remaining debt from a statement. The schedule goes on from that figure.'), field('Day', when), field('Remaining debt in euros', debt)], () => ({ day: when.value, debt: amount(debt) }), index);
}

function openValue(loan, index) {
  const old = loan.terms.property[index] || { day: loan.today };
  const when = day(old.day, { required: true }); const value = money(old.value, { required: true });
  openEntry(loan, 'property', 'Value of the property', [h('p', { class: 'quiet' }, 'Your own estimate. The Wealth page shows it next to the loan.'), field('Day', when), field('Value in euros', value)], () => ({ day: when.value, value: amount(value) }), index);
}

function openPremium(loan, index) {
  const old = loan.terms.premiums[index] || {};
  const from = day(old.from, { required: true }); const euro = money(old.amount, { required: true });
  openEntry(loan, 'premiums', 'Insurance from a day on', [field('From', from), field('Euros a month', euro)], () => ({ from: from.value, amount: amount(euro) }), index);
}

function changesPart(loan, schedule) {
  const { terms } = loan; const off = new Map(schedule.events.filter((e) => e.kind === 'known').map((e) => [e.day, Number(e.off) / 100]));
  const line = (open, name, sum, small) => h('li', null, h('button', { class: 'more', onclick: open }, name), h('span', { class: 'sum' }, sum), h('span', { class: 'small quiet full' }, small));
  const lines = [
    ...terms.extras.map((e, n) => [e.day, line(() => openExtra(loan, n), 'Extra repayment', cents(e.amount), `${e.every === 'once' ? dayFull(e.day) : `${EVERY[e.every]} from ${dayFull(e.day)}${e.until ? ` until ${dayFull(e.until)}` : ''}`}. ${EFFECT[e.effect]}.`)]),
    ...terms.rates.map((r, n) => [r.from, line(() => openRate(loan, n), r.assumed ? 'Assumed rate' : 'New rate', percent(r.rate), `From ${dayFull(r.from)}. ${r.payment ? `Instalment ${cents(r.payment)}` : KEEP[r.keep]}.`)]),
    ...terms.known.map((k, n) => { const by = off.get(k.day); return [k.day, line(() => openKnown(loan, n), 'The bank’s figure', cents(k.debt), `${dayFull(k.day)}. ${by === undefined ? 'After the end of this schedule.' : by ? `The calculation was ${cents(Math.abs(by))} too ${by > 0 ? 'high' : 'low'}.` : 'The calculation was right to the cent.'}`)]; }),
    ...terms.property.map((v, n) => [v.day, line(() => openValue(loan, n), 'Value of the property', cents(v.value), dayFull(v.day))]),
    ...terms.premiums.map((p, n) => [p.from, line(() => openPremium(loan, n), 'Insurance', cents(p.amount), `a month from ${dayFull(p.from)}`)]),
  ].sort((a, b) => (a[0] < b[0] ? -1 : 1)).map(([, node]) => node);
  return h('section', null, head('Changes on the way'),
    lines.length ? h('ul', { class: 'accounts' }, lines.length > 8 ? [lines.slice(0, 6), h('li', { class: 'whole' }, h('details', null, h('summary', null, `${lines.length - 6} more`), h('ul', { class: 'accounts' }, lines.slice(6))))] : lines) : h('p', { class: 'quiet' }, 'Nothing yet.'),
    h('div', { class: 'pick' }, [['Extra repayment', openExtra], ['New rate', openRate], ['The bank’s figure', openKnown], ['Property value', openValue], ['Insurance', openPremium]].map(([name, open]) => h('button', { class: 'chip', onclick: () => open(loan) }, name))));
}

// --- what if ----------------------------------------------------------------

function whatIfPart(loan) {
  const { terms } = loan; const later = loan.next.date; const answer = h('div', { class: 'answer', role: 'status' });
  const form = h('div'); const tabs = h('div', { class: 'pick', role: 'group', 'aria-label': 'What to try' });
  let kind = 'extra'; let read;
  const slider = (node, top, step) => {
    const range = h('input', { type: 'range', min: 0, max: top, step, value: amount(node) ?? 0, 'aria-label': 'The same as a slider', oninput: () => { node.value = asTyped(Number(range.value)); node.look(); run(); } });
    node.addEventListener('input', () => { range.value = amount(node) ?? 0; });
    return range;
  };
  const run = () => {
    try {
      const change = read(); if (!change) { answer.replaceChildren(h('p', { class: 'quiet' }, 'Fill in the fields.')); return; }
      const r = whatIf(terms, change); const more = r.saved < 0; const besides = r.saved - r.interestSaved + r.charges; const months = Math.abs(r.monthsSaved);
      answer.replaceChildren(...[
        h('p', null, h('strong', { class: 'wide big' }, euros(Math.abs(r.saved))), more ? ' more in all' : ' saved in all'),
        h('dl', { class: 'facts' }, [
          ['Interest', `${r.interestSaved < 0 ? '+' : '−'}${euros(Math.abs(r.interestSaved))}`], Math.abs(besides) >= 0.5 && ['Insurance and fees', `${besides < 0 ? '+' : '−'}${euros(Math.abs(besides))}`], r.charges > 0 && ['Charges and costs', cents(r.charges)],
          ['Paid back', monthYear(r.end)], ['Instalment', r.payment === null ? 'none' : cents(r.payment)],
        ].filter(Boolean).map(([name, value]) => h('div', null, h('dt', null, name), h('dd', null, value)))),
        h('p', { class: 'small quiet' }, [
          months ? `${count(months, 'month')} ${r.monthsSaved > 0 ? 'sooner' : 'later'} than now.` : 'The end stays the same.',
          r.paymentNow !== null && r.payment !== null && r.payment !== r.paymentNow && ` The instalment is ${cents(r.paymentNow)} without it.`,
          r.charges > 0 && (r.pays ? ` It has paid for itself from ${monthName(r.pays)} on.` : ' It never pays for itself.'),
          kind === 'refinance' && ` The switch is on ${dayFull(r.from)} with ${cents(r.debt)} left. Charges and costs are paid from your own money.`]),
        kind !== 'refinance' && h('button', { class: 'plain', onclick: () => put(loan, kind === 'extra' ? { ...terms, extras: [...terms.extras, change.extra] } : { ...terms, rates: [...terms.rates.filter((one) => one.from < change.rate.from), change.rate] }, 'It is part of the schedule now.') }, 'Take it into the schedule')].filter(Boolean));
    } catch (error) { answer.replaceChildren(h('p', { class: 'warn' }, error.message)); }
  };
  const forms = {
    extra() {
      const top = Math.max(Math.min(Math.ceil(loan.debt / 1000) * 1000, 50000), 1000);
      const euro = money(Math.min(5000, top), { oninput: run }); const every = choice(EVERY, 'once', { onchange: run }); const when = day(later, { min: loan.today, oninput: run });
      const effect = choice(EFFECT, 'shorter', { onchange: run }); const charge = chargeField(null, run);
      read = () => (amount(euro) && when.value ? { kind, extra: { amount: amount(euro), day: when.value, every: every.value, until: null, effect: effect.value, charge: charge.get() } } : null);
      return [field('Repay extra, in euros', euro), slider(euro, top, 50), h('div', { class: 'two' }, field('How often', every), field('On, or from', when)), field('What it does', effect), charge.node];
    },
    rate() {
      const known = [...terms.rates].sort((a, b) => (a.from < b.from ? -1 : 1)).find((r) => r.from > loan.today);
      const rate = rateField(known?.rate ?? terms.rate, { oninput: run }); const from = day(known?.from ?? later, { min: loan.today, oninput: run }); const keep = choice(KEEP, known?.keep ?? 'end', { onchange: run });
      read = () => (amount(rate) !== null && from.value ? { kind, rate: { from: from.value, rate: amount(rate), keep: keep.value, payment: null, assumed: true } } : null);
      return [field('Rate in % a year', rate), slider(rate, 8, 0.05), h('div', { class: 'two' }, field('From', from), field('What changes', keep))];
    },
    refinance() {
      const rate = rateField(terms.rate, { oninput: run }); const when = day(loan.fixedUntil ?? later, { min: loan.today, oninput: run }); const costs = money(0, { oninput: run }); const charge = chargeField(null, run);
      const left = () => new Schedule(terms).rows.filter((r) => r.day > when.value).length || 1;
      const months = money(left(), { min: 1, max: 600, inputmode: 'numeric', oninput: run });
      when.addEventListener('change', () => { months.value = left(); run(); });
      read = () => (amount(rate) !== null && when.value && Number.isInteger(amount(months)) && amount(months) > 0 ? { kind, day: when.value, rate: amount(rate), months: amount(months), payment: null, costs: amount(costs) || 0, charge: charge.get(), insurance: null } : null);
      return [field('New rate in % a year', rate), slider(rate, 8, 0.05), h('div', { class: 'two' }, field('Switch on', when), field('New term in months', months)), field('Costs of the switch, in euros', costs, 'Notary, guarantee, fees of the new bank.'), charge.node];
    },
  };
  const pick = (name) => {
    kind = name;
    tabs.replaceChildren(...[['extra', 'Repay extra'], ['rate', 'Another rate'], ['refinance', 'Another bank']].map(([id, text]) => h('button', { class: 'chip', 'aria-pressed': String(id === kind), onclick: () => pick(id) }, text)));
    form.replaceChildren(...forms[name]().flat().filter(Boolean)); run();
  };
  pick('extra');
  return h('section', { class: 'try' }, head('What if'), tabs, form, answer);
}

export function loanView(loan) {
  const { terms } = loan; const schedule = new Schedule(terms); const years = yearsOf(schedule); const now = loan.today.slice(0, 4);
  const debt = h('div', { class: 'draw' }); const bars = h('div', { class: 'draw' }); const list = yearList(years, now);
  const show = (year) => {
    const node = list.querySelector(`[data-year="${year}"]`); if (!node) return;
    if (node.parentElement.tagName === 'DETAILS') node.parentElement.open = true;
    node.open = true; node.scrollIntoView({ block: 'center' }); node.querySelector('summary').focus();
  };
  const fact = ([name, value, small]) => h('div', null, h('dt', null, name), h('dd', null, value), small && h('span', { class: 'small quiet' }, small));
  const paidBy = terms.insuranceApart ? 'without insurance' : loan.insurance > 0 ? 'with insurance' : null;
  const view = [
    h('div', { class: 'page-top' }, h('div', null, h('a', { class: 'more back', href: '/plan' }, 'Back to the plan'), h('h1', { class: 'title' }, terms.name), h('p', { class: 'quiet' }, [terms.lender, percent(terms.rate)].filter(Boolean).join(', '))),
      h('button', { class: 'more', onclick: () => openTerms(terms, loan.id) }, 'Change the terms')),
    h('section', null,
      h('p', { class: 'left' }, big(loan.debt), h('span', null, loan.next ? `left of ${euros(terms.amount)}, ${share(loan.share)} paid back` : 'left. This loan is paid back.')),
      h('div', { class: 'track tall', role: 'img', 'aria-label': `${share(loan.share)} paid back` }, h('b', { class: 'kept', '--w': `${loan.share * 100}%` })),
      h('dl', { class: 'facts loan' }, [
        loan.next && ['Next instalment', cents(loan.next.payment), [dayFull(loan.next.date), paidBy].filter(Boolean).join(', ')],
        loan.next && ['Paid back in', monthYear(loan.end), count(loan.monthsLeft, 'instalment')],
        ['Interest to come', euros(loan.interestLeft), `of ${euros(loan.interest)} in all`],
        loan.fixedUntil && ['Rate fixed until', monthYear(loan.fixedUntil), `then ${euros(loan.debtThen)} left`],
        loan.property !== null && ['Property', euros(loan.property), `${euros(loan.property - loan.debt)} of it yours`]].filter(Boolean).map(fact))),
    h('div', { class: 'pair' },
      h('div', null, h('section', null, head('Remaining debt'), debt), loan.next && whatIfPart(loan), checkPart(loan), changesPart(loan, schedule)),
      h('div', null, h('section', null, head('Interest and repayment'), bars, list))),
  ];
  return { view, draw: () => { draw(debt, (width) => debtChart(width, schedule, loan)); draw(bars, (width) => yearsChart(width, years, now, show)); } };
}

// --- the terms --------------------------------------------------------------

/** The form for a new loan, or for the terms of one. Lists such as extra repayments stay as they are. */
export async function openTerms(old = {}, id = null) {
  let accounts; let categories;
  try { [accounts, categories] = await Promise.all([call('/accounts'), call('/categories')]); } catch (error) { problem(error); return; }
  const m = old.match || {}; const text = (value, props) => input({ value: value ?? '', maxlength: 80, ...props });
  const name = text(old.name, { required: true, placeholder: 'Flat' }); const lender = text(old.lender);
  const euro = money(old.amount, { required: true, min: 1 }); const rate = rateField(old.rate, { required: true }); const first = day(old.first, { required: true });
  const months = money(old.months, { min: 1, max: 1200, inputmode: 'numeric' }); const payment = money(old.payment, { min: 0.01 });
  const by = choice({ months: 'Term in months', payment: 'Instalment a month' }, old.payment ? 'payment' : 'months', { onchange: () => swap() });
  const byMonths = field('Term in months', months, '20 years are 240 months.'); const byPayment = field('Instalment in euros', payment, 'Interest and principal, without insurance and fees.');
  const swap = () => { byMonths.hidden = by.value !== 'months'; byPayment.hidden = by.value === 'months'; months.required = !byMonths.hidden; payment.required = !byPayment.hidden; };
  swap();
  const paidOut = day(old.paidOut); const days = choice({ 365: 'Real days, a year has 365 (France)', 360: 'Every month 30 days, a year 360 (Germany)' }, old.days || '365'); const only = money(old.interestOnly || 0, { inputmode: 'numeric' });
  const insurance = money(old.insurance || 0); const apart = h('input', { type: 'checkbox', checked: old.insuranceApart }); const fees = money(old.fees || 0); const costs = money(old.costs || 0);
  const names = (list, chosen) => ({ '': 'Any', ...Object.fromEntries(list), ...(chosen && !list.some(([one]) => one === chosen) ? { [chosen]: chosen } : {}) });
  const category = choice(names(categories.expense.map((c) => [c.id, c.name]), m.category), m.category ?? '');
  const account = choice(names(accounts.filter((a) => !a.invested).map((a) => [a.id, a.title || (a.bank === a.name ? a.bank : `${a.bank} ${a.name}`)]), m.account), m.account ?? '');
  const words = text(m.text); const low = money(m.low); const high = money(m.high); const note = h('p', { class: 'warn', role: 'alert' });
  const read = () => ({
    ...old, name: name.value, lender: lender.value, amount: amount(euro), rate: amount(rate), first: first.value, months: by.value === 'months' ? amount(months) : null, payment: by.value === 'payment' ? amount(payment) : null,
    paidOut: paidOut.value || null, days: days.value, interestOnly: amount(only) || 0, insurance: amount(insurance) || 0, insuranceApart: apart.checked, fees: amount(fees) || 0, costs: amount(costs) || 0,
    match: { category: category.value, account: account.value, text: words.value, low: amount(low), high: amount(high) },
  });
  const save = async () => {
    note.textContent = '';
    try {
      const made = await call(id ? `/loans/${id}` : '/loans', { method: id ? 'PUT' : 'POST', body: read() });
      dialog.close(); if (id) await app.route(); else app.go(`/loans/${made.id}`);
    } catch (error) { if (error instanceof Away || !error.message) problem(error); else note.textContent = error.message; }
  };
  const remove = async () => { if (await attempt(() => call(`/loans/${id}`, { method: 'DELETE' }), 'Loan removed.')) { dialog.close(); app.go('/plan'); } };
  const drop = h('button', { type: 'button', class: 'plain', onclick: () => { if (drop.dataset.sure) remove(); else { drop.dataset.sure = 1; drop.textContent = 'Really remove it'; } } }, 'Remove the loan');
  const more = Boolean(old.paidOut || old.interestOnly || old.costs || old.fees);
  const dialog = sheet(id ? 'Terms of the loan' : 'New loan', h('form', { onsubmit: (event) => { event.preventDefault(); save(); } },
    field('Name', name), field('Bank', lender), field('Amount borrowed, in euros', euro), h('div', { class: 'two' }, field('Rate in % a year', rate, 'The nominal rate, not the effective one.'), field('First instalment', first)),
    field('The contract says', by), byMonths, byPayment,
    field('Insurance a month, in euros', insurance), h('label', { class: 'switch' }, apart, 'The insurer collects it, not the bank'),
    h('details', { open: more }, h('summary', null, 'Payout, interest-only months, fees'), field('Paid out on', paidOut, 'Only if it was not a month before the first instalment.'), field('Days until then', days), field('Months with interest only', only), h('div', { class: 'two' }, field('Fees a month', fees), field('Costs at the start', costs))),
    h('details', { open: Boolean(old.match) }, h('summary', null, 'Find the instalments in your bookings'), h('p', { class: 'small quiet' }, 'Only bookings that fit everything here count.'), field('Category', category), field('Account', account), field('Name or text contains', words), h('div', { class: 'two' }, field('From, in euros', low), field('To, in euros', high))),
    note, h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'), id && drop)));
}
