// A statement of any account for any time: the bank's own file if there is one, or one made by Fuffies.
import { icons } from './art.js';
import { icon } from './icon.js';
import { call, cents, count, dayNear, decimal, h, shift } from './lib.js';
import { field, glyph, once, problem, sheet } from './ui.js';

const MADE = [['pdf', 'PDF', 'To read, print or send'], ['csv', 'CSV', 'For Excel and other spreadsheets'], ['xml', 'CAMT.053', 'For accounting software'], ['ofx', 'OFX', 'For finance apps'], ['qif', 'QIF', 'For older finance apps']];
const KINDS = { xml: 'CAMT', sta: 'MT940', txt: 'MT940' };
const iso = (day) => `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;
const lastOf = (month) => iso(new Date(Number(month.slice(0, 4)), Number(month.slice(5)), 0));

/** [name, first day, last day] */
function periods(now = new Date()) {
  const today = iso(now); const month = today.slice(0, 7); const year = today.slice(0, 4); const before = shift(month, -1);
  return [['Last month', `${before}-01`, lastOf(before)], ['This month', `${month}-01`, today], ['Last 3 months', `${shift(month, -3)}-01`, lastOf(before)],
    ['This year', `${year}-01-01`, today], ['Last year', `${year - 1}-01-01`, `${year - 1}-12-31`]];
}

export const openStatements = once(async (account) => {
  let accounts;
  try { accounts = (await call('/accounts')).filter((a) => !a.invested); } catch (error) { problem(error); return; }
  if (!accounts.length) { sheet('Get statement', h('p', { class: 'quiet' }, 'No accounts yet.')); return; }
  const open = (a) => !a.closed && Math.abs(a.balance) >= 0.005;
  const option = (a) => h('option', { value: a.id, selected: a.id === account }, a.title);
  const sorted = [...accounts].sort((a, b) => a.title.localeCompare(b.title)); const old = sorted.filter((a) => !open(a));
  const select = h('select', { id: 'of', onchange: () => look() }, sorted.filter(open).map(option), old.length > 0 && h('optgroup', { label: 'Empty or closed' }, old.map(option)));
  const all = periods(); const from = h('input', { id: 'from', type: 'date', value: all[0][1], oninput: () => look() }); const to = h('input', { id: 'to', type: 'date', value: all[0][2], oninput: () => look() });
  const chips = h('div', { class: 'pick', role: 'group', 'aria-label': 'Period' }, all.map(([name, first, last]) => h('button', { class: 'chip', onclick: () => { from.value = first; to.value = last; look(); } }, name)));
  const result = h('div', { class: 'statement', role: 'status' }); let turn = 0;
  const line = (href, name, small, art) => h('li', null, h('a', { href: `/api/v1${href}`, download: '' }, glyph(art), h('span', { class: 'who' }, name), h('span', { class: 'small quiet' }, small)));
  const look = async () => {
    const mine = turn += 1; const chosen = accounts.find((a) => a.id === select.value);
    chips.childNodes.forEach((chip, n) => chip.setAttribute('aria-pressed', String(all[n][1] === from.value && all[n][2] === to.value)));
    spot.replaceChildren(icon(chosen.title, chosen.icon));
    if (!from.value || !to.value || from.value > to.value) { result.replaceChildren(h('p', { class: 'warn' }, 'Choose a start date that is before the end date.')); return; }
    const path = `/accounts/${encodeURIComponent(chosen.id)}/statement`; const span = new URLSearchParams({ from: from.value, to: to.value });
    let found;
    try { found = await call(`${path}s?${span}`); } catch (error) { if (mine === turn) result.replaceChildren(h('p', { class: 'warn' }, error.message)); return; }
    if (mine !== turn) return;
    const files = found.files.map((f) => line(`/statements/${f.id}`, `${f.since === f.until ? '' : `${dayNear(f.since)} to `}${dayNear(f.until)}`, `${KINDS[f.kind] || f.kind.toUpperCase()}, ${f.name}`, icons.bookings));
    result.replaceChildren(...[
      h('p', { class: 'small quiet' }, `${count(found.transactions, 'transaction')}, balance ${cents(found.opening)} to ${cents(found.closing)}`),
      files.length > 0 && h('h3', null, 'From the bank'), files.length > 0 && h('ul', { class: 'files' }, files.slice(0, 4)),
      files.length > 4 && h('details', null, h('summary', null, `${files.length - 4} more`), h('ul', { class: 'files' }, files.slice(4))),
      h('h3', null, 'Made by Fuffies'), !files.length && h('p', { class: 'small quiet' }, 'The bank’s own statement for this period isn’t in your files.'),
      h('ul', { class: 'files' }, MADE.filter(([kind]) => found.formats.includes(kind)).map(([kind, name, use]) => line(`${path}.${kind}?${span}&decimal=${encodeURIComponent(decimal)}`, name, use, icons.sources))),
    ].filter(Boolean));
  };
  const spot = h('span', { class: 'spot' });
  sheet('Get statement', h('div', { class: 'field of' }, h('label', { for: 'of' }, 'Account'), h('div', null, spot, select)), chips,
    h('div', { class: 'two' }, field('From', from), field('To', to)), result);
  await look();
});
