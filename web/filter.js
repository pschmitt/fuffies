// The filters of the transactions: when, how much, who, what.
import { amountOf, call, count, dayNear, euros, h } from './lib.js';
import { field, figureField, problem, sheet, toggle } from './ui.js';
import { icons } from './art.js';
import { accountOption, categoryOption, option, pairs, select } from './select.js';

export const TYPES = { spent: 'Spent', earned: 'Income', expense: 'Spent', income: 'Income', shared: 'To shared account', invest: 'Invested', transfer: 'Transfers' };
const exact = (value) => (Number(value) % 1 ? new Intl.NumberFormat(navigator.language, { style: 'currency', currency: 'EUR' }).format(value) : euros(Number(value)));

export const spans = (q) => {
  const [since, until] = [q.get('since'), q.get('until')];
  if (since && until) return since === until ? dayNear(since) : `${dayNear(since)} – ${dayNear(until)}`;
  return since ? `From ${dayNear(since)}` : `Until ${dayNear(until)}`;
};
export const sums = (q) => {
  const [min, max] = [q.get('min'), q.get('max')];
  if (min && max) return Number(min) === Number(max) ? `Exactly ${exact(min)}` : `${exact(min)} – ${exact(max)}`;
  return min ? `${exact(min)} or more` : `${exact(max)} or less`;
};

const iso = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
/** Spans people ask for: [name, first day, last day]. */
function ready() {
  const now = new Date(); const [y, m, d] = [now.getFullYear(), now.getMonth(), now.getDate()];
  return [['This month', new Date(y, m, 1), new Date(y, m + 1, 0)], ['Last month', new Date(y, m - 1, 1), new Date(y, m, 0)], ['Last 12 months', new Date(y - 1, m, d + 1), now],
    ['This year', new Date(y, 0, 1), new Date(y, 11, 31)], ['Last year', new Date(y - 1, 0, 1), new Date(y - 1, 11, 31)]].map(([name, a, b]) => [name, iso(a), iso(b)]);
}

export async function openFilter(params, categories, change) {
  let accounts = [];
  try { accounts = await call('/accounts'); } catch (error) { problem(error); }
  const month = params.get('month'); const [year, number] = (month || '').split('-').map(Number);
  const first = (key) => params.get(key) || (month && iso(key === 'since' ? new Date(year, number - 1, 1) : new Date(year, number, 0))) || '';
  const since = h('input', { type: 'date', id: 'since', value: first('since') }); const until = h('input', { type: 'date', id: 'until', value: first('until') });
  const [min, max] = [params.get('min'), params.get('max')];
  const how = select({ id: 'how' }, pairs([['', 'Any amount'], ['is', 'Exactly'], ['min', 'At least'], ['max', 'At most'], ['both', 'Between']]), min && max ? (Number(min) === Number(max) ? 'is' : 'both') : min ? 'min' : max ? 'max' : '');
  const low = figureField({ id: 'low', 'aria-label': 'Amount in euros', placeholder: '0.00', value: min ? Number(min) : how.value === 'max' ? Number(max) : null, oninput: () => later() });
  const high = figureField({ id: 'high', 'aria-label': 'Highest amount in euros', placeholder: '0.00', value: how.value === 'both' ? Number(max) : null, oninput: () => later() });
  const and = h('span', { class: 'quiet' }, 'and'); const fields = h('div', { class: 'between' }, low, and, high);
  const name = h('input', { id: 'name', autocomplete: 'off', maxlength: 100, placeholder: 'For example Amazon', value: params.get('name') || '' });
  const open = params.get('open') ? 'open' : params.get('category');
  const group = (title, list) => ({ group: title, options: list.filter((c) => c.id !== 'Uncategorized').map(categoryOption) });
  const category = select({ id: 'category' }, [option('', 'All categories', icons.tag), option('open', 'Uncategorized', icons.ask), group('Spending', categories.expense), group('Income', categories.income)], open ?? '');
  const kinds = { expense: 'spent', income: 'earned' }[params.get('kind')] || params.get('kind');
  const kind = select({ id: 'kind' }, pairs([['', 'All types'], ...['spent', 'earned', 'shared', 'invest', 'transfer'].map((k) => [k, TYPES[k]])], { '': icons.bookings, spent: icons.receipt, earned: icons.month, shared: icons.people, invest: icons.wealth, transfer: icons.refresh }), kinds ?? '');
  const account = select({ id: 'account' }, [option('', 'All accounts', icons.wallet), ...accounts.map((a) => accountOption(a))], params.get('account') ?? '');
  const scope = select({ id: 'scope' }, pairs([['', 'Personal and shared'], ['own', 'Personal'], ['shared', 'Shared']]), params.get('scope') ?? '');
  const commented = h('input', { type: 'checkbox', id: 'commented', checked: params.get('commented') === '1' });
  const figure = (input) => { const n = input.value.trim() ? amountOf(input.value) : NaN; return Number.isNaN(n) ? null : String(n); };

  const wanted = () => {
    let [a, b] = [since.value, until.value]; if (a && b && a > b) [a, b] = [b, a];
    let [x, y] = { is: [figure(low), figure(low)], min: [figure(low), null], max: [null, figure(low)], both: [figure(low), figure(high)] }[how.value] || [null, null];
    if (x && y && Number(x) > Number(y)) [x, y] = [y, x];
    // A whole month keeps its short address, which the chart above the list knows.
    const whole = month && a === first('since') && b === first('until') && !params.get('since') && !params.get('until');
    return { month: whole ? month : null, since: whole ? null : a, until: whole ? null : b, min: x, max: y, name: name.value.trim(), category: category.value === 'open' ? null : category.value,
      open: category.value === 'open' ? '1' : null, commented: commented.checked ? '1' : null, kind: kind.value, account: account.value, scope: scope.value };
  };
  const go = h('button', { class: 'go' }, 'Show transactions');
  let asked = 0; let timer;
  const tell = async () => {
    asked += 1; const mine = asked; const query = new URLSearchParams({ limit: 1 });
    ['q', 'contact'].forEach((key) => params.get(key) && query.set(key, params.get(key)));
    Object.entries(wanted()).forEach(([key, value]) => value && query.set(key, value));
    try { const { total } = await call(`/bookings?${query}`); if (mine === asked) go.textContent = total ? `Show ${count(total, 'transaction')}` : 'No matching transactions'; } catch { if (mine === asked) go.textContent = 'Show transactions'; }
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(tell, 200); };
  const chips = h('div', { class: 'chips' });
  const look = () => {
    fields.hidden = !how.value; and.hidden = high.hidden = how.value !== 'both';
    chips.replaceChildren(...ready().map(([title, a, b]) => h('button', { type: 'button', class: 'chip', 'aria-pressed': String(since.value === a && until.value === b), onclick: () => {
      const on = since.value === a && until.value === b; since.value = on ? '' : a; until.value = on ? '' : b; look(); tell();
    } }, title)));
  };
  const form = h('form', { class: 'filters', onsubmit: (event) => { event.preventDefault(); const now = wanted(); dialog.close(); addEventListener('popstate', () => change(now), { once: true }); }, oninput: () => { look(); later(); } },
    h('fieldset', null, h('legend', null, 'Date'), chips, h('div', { class: 'two' }, field('From', since), field('To', until))),
    h('fieldset', null, h('legend', null, 'Amount'), h('div', { class: 'two' }, h('div', { class: 'field' }, h('label', { class: 'hidden', for: 'how' }, 'Compare the amount'), how), fields)),
    field('Name', name),
    h('div', { class: 'two' }, field('Category', category), field('Type', kind), field('Account', account), field('Personal or shared', scope)),
    toggle('Only with comments', commented),
    h('div', { class: 'buttons' }, go, h('button', { type: 'button', class: 'plain', onclick: () => {
      [since, until, low, high, name].forEach((input) => { input.value = ''; }); [how, category, kind, account, scope].forEach((one) => { one.value = ''; }); commented.checked = false; look(); tell();
    } }, 'Reset')));
  const dialog = sheet('Filter', form);
  look(); tell();
}
