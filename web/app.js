import { emblem, icons } from './art.js';
import { monthsChart, paymentsChart } from './charts.js';
import {
  Away, BASE, here, inside, SignedOut,
  asset, call, cents, count, dayFull, dayName, dayNear, h, load, local, monthName, signed, trade,
} from './lib.js';
import { openBill } from './bill.js';
import { contactOf, contactsView } from './contacts.js';
import { remarks } from './comments.js';
import { linkTo, linksPart } from './links.js';
import { openFilter, spans, sums, TYPES } from './filter.js';
import { find } from './find.js';
import { icon, setMe } from './icon.js';
import { loanView } from './loans.js';
import { monthView } from './month.js';
import { arrive, mark, pulled } from './motion.js';
import { note, renew, start } from './offline.js';
import { openPay } from './pay.js';
import { planView } from './plan.js';
import { look, openSettings } from './settings.js';
import { openStatements } from './statements.js';
import { sourcesView, takeShared } from './sources.js';
import { app, backClosed, draw, entry, EVERY, glyph, KINDS, once, problem, row, sheet, toast, toggle } from './ui.js';
import { firstMonth, wealthView } from './wealth.js';

const root = document.getElementById('app');
const main = h('main', { id: 'main' });
const tabs = h('nav', { class: 'tabs', 'aria-label': 'Fuffies' });
pulled(tabs, () => find());
let categories = null;
const names = async () => { categories ??= await call('/categories'); return categories; };
let visit = 0;

// --- frame -----------------------------------------------------------------

function frame() {
  if (main.isConnected) return;
  tabs.replaceChildren(...[['/', 'Month', icons.month], ['/bookings', 'Transactions', icons.bookings], ['/plan', 'Plan', icons.plan], ['/wealth', 'Wealth', icons.wealth]]
    .map(([href, name, art]) => h('a', { href }, h('span', { art }), name)));
  root.replaceChildren(
    h('div', { class: 'bar' },
      h('a', { class: 'brand wide', href: '/' }, h('img', { src: asset('icons/logo.svg'), alt: '', width: 40, height: 40 }), 'Fuffies'),
      tabs,
      h('button', { class: 'icon', 'aria-label': 'Search', title: 'Search (Ctrl K)', art: icons.search, onclick: () => find() }),
      h('button', { class: 'icon', 'aria-label': 'New transfer', title: 'New transfer', art: icons.pay, onclick: () => openPay() }),
      h('button', { class: 'icon to-settings', 'aria-label': 'Settings', title: 'Settings', art: icons.settings, onclick: once(() => openSettings(names)) })),
    note, trouble, main);
  mind();
}

/** Marks the tab the address belongs to. */
function mind() {
  const tab = inside(here().startsWith('/loans/') ? '/plan' : here());
  tabs.childNodes.forEach((a) => { if (a.pathname === tab) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
}

function door(failed) {
  document.title = 'Fuffies';
  document.querySelectorAll('dialog').forEach((dialog) => dialog.close());
  root.replaceChildren(h('div', { class: 'door' },
    h('img', { src: asset('icons/logo.svg'), alt: '', width: 200, height: 200 }),
    h('h1', { class: 'wide' }, 'Fuffies'),
    failed ? h('p', { class: 'alarm', role: 'alert' }, 'Sign-in failed. Please try again.') : h('p', null, 'Your spending, plans and net worth in one place.'),
    BASE ? h('p', null, 'Open Fuffies from Home Assistant to sign in.') : h('a', { class: 'go', href: '/auth/login' }, 'Sign in')));
}

function go(address, replace) {
  if (app.outdated && !local.away && !local.busy) { location[replace ? 'replace' : 'assign'](inside(address)); return; }
  // The entry of a sheet that closes with this step is of no more use.
  history[replace || history.state?.sheet ? 'replaceState' : 'pushState'](null, '', inside(address));
  route();
}
document.addEventListener('click', (event) => {
  const link = event.target.closest('a[href^="/"]');
  if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || /^\/(auth|api)\//.test(link.pathname.slice(BASE.length))) return;
  event.preventDefault();
  go(link.getAttribute('href'));
  scrollTo(0, 0);
});

// --- screens that are one answer -------------------------------------------

async function showMonth(params, mine) {
  const month = params.get('month');
  await load(`/overview${month ? `?month=${month}` : ''}`, (data) => {
    if (mine !== visit) return;
    document.title = `${monthName(data.summary.month)} | Fuffies`;
    paint(() => { const { view, draw } = monthView(data); main.replaceChildren(...view); draw(); });
  });
}

async function showSources(params, mine) {
  document.title = 'Data sources | Fuffies';
  if (params.has('shared')) { history.replaceState(null, '', inside('/sources')); await takeShared(); }
  frame();
  await sourcesView(main, () => mine === visit);
}

/** The bank sent the user back here. Its answer must not stay in the address. */
async function connect() {
  const query = location.search.slice(1);
  history.replaceState(null, '', inside('/sources'));
  try { await call('/sources/link', { method: 'POST', body: { query } }); } catch (error) { problem(error); }
  await route();
}

/** Says on every screen what does not come in by itself any more. */
const trouble = h('div', { class: 'trouble', role: 'status', hidden: true });
let told = '[]';
const placeTrouble = () => { trouble.hidden = told === '[]' || sessionStorage.getItem('hushed') === told || here() === '/sources'; };

function warn(troubles) {
  const what = JSON.stringify(troubles.map((t) => [t.id, t.text]));
  if (told === what) return;
  told = what;
  placeTrouble();
  const [first] = troubles;
  if (!first) { trouble.replaceChildren(); return; }
  const since = first.since ? ` Last updated ${new Date(first.since * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'long' })}.` : '';
  trouble.replaceChildren(
    h('p', null, h('strong', null, troubles.length > 1 ? `${troubles.length} data sources need attention. ` : first.asks ? `${first.name} needs your input. ` : `${first.name} could not be updated. `),
      troubles.length > 1 ? troubles.map((t) => t.name).join(', ') : `${first.text}${first.asks ? '' : since}`),
    h('a', { class: 'more', href: '/sources' }, 'View'),
    h('button', { class: 'icon', 'aria-label': 'Dismiss', title: 'Dismiss', art: icons.close, onclick: () => { sessionStorage.setItem('hushed', what); placeTrouble(); } }));
}

/** The banner, and a dot on the way to the data sources, while something there needs the user. */
async function attention() {
  try {
    const { count: open, troubles = [] } = await call('/sources/attention');
    if (!local.away) warn(troubles);
    app.needs = open;
    const button = document.querySelector('.bar .to-settings'); if (!button) return;
    const name = `Settings${open ? `, ${count(open, 'data source needs', 'data sources need')} your attention` : ''}`;
    button.classList.toggle('dot', open > 0); button.title = name; button.setAttribute('aria-label', name);
  } catch { /* the page itself says what is wrong */ }
}

async function showContacts(params, mine) {
  document.title = 'Contacts | Fuffies';
  frame();
  await contactsView(main, params, () => mine === visit);
}

/** Your own picture on the settings button, if you have one. */
async function portrait() {
  try {
    const me = await call('/me');
    app.author = me.author;
    if (setMe(me) && me.icon && !document.querySelector('dialog[open]')) route();
    const button = document.querySelector('.bar [aria-label="Settings"]');
    if (me.icon) button?.replaceChildren(icon(me.name, me.icon, 'round'));
    else if (button?.querySelector('.mark')) button.innerHTML = icons.settings;
  } catch { /* the page itself says what is wrong */ }
}

async function showPlan(_params, mine) {
  document.title = 'Plan | Fuffies';
  let accounts = [];
  await Promise.all([
    load('/plan', (data) => mine === visit && paint(() => main.replaceChildren(...planView(data, () => accounts)))),
    load('/accounts', (data) => { accounts = data; }),
  ]);
}

async function showLoan(_params, mine) {
  await load(here(), (loan) => {
    if (mine !== visit) return;
    document.title = `${loan.terms.name} | Fuffies`;
    const { view, draw } = loanView(loan); // once: a turned phone keeps what is typed
    paint(() => { main.replaceChildren(...view); draw(); });
  });
}

async function showWealth(params, mine) {
  document.title = 'Wealth | Fuffies';
  const range = params.get('range') || '2';
  let accounts; let series; let loans;
  const show = () => {
    if (mine !== visit || !accounts || !series) return;
    paint(() => { const { view, draw } = wealthView(accounts, series, range, loans); main.replaceChildren(...view); draw(); });
  };
  await Promise.all([
    load('/accounts', (data) => { accounts = data; show(); }),
    load(`/wealth?month=${firstMonth(range)}`, (data) => { series = data; show(); }),
    load('/loans', (data) => { loans = data; show(); }).catch(() => {}),
  ]);
}

// --- bookings --------------------------------------------------------------

async function showBookings(params, mine) {
  document.title = 'Transactions | Fuffies';
  await names();
  if (mine !== visit) return;
  const list = h('div');
  const total = h('p', { class: 'quiet small', role: 'status' });
  const trend = h('div', { class: 'draw' });
  const end = h('div');
  let next = 0; let busy = false; let day = null; let group = null; let control = new AbortController();
  const titles = {}; // of the account and the contact the list is narrowed to

  const more = async (fresh) => {
    if (busy && !fresh) return;
    if (fresh) { control.abort(); control = new AbortController(); next = 0; }
    if (next === null) return;
    busy = true;
    const { signal } = control;
    try {
      const query = new URLSearchParams(params); query.set('offset', next);
      const data = await call(`/bookings?${query}`, { signal });
      if (mine !== visit) return;
      if (fresh) { list.replaceChildren(); day = null; }
      if (fresh && params.get('contact') && data.bookings.length) { titles.contact = data.bookings[0].payee; chips(); }
      add(data.bookings);
      next = data.next;
      tell(data);
      busy = false;
      if (next !== null && end.getBoundingClientRect().top < innerHeight + 800) more();
    } catch (error) {
      if (error.name === 'AbortError') return;
      busy = false;
      if (list.firstChild || error instanceof SignedOut) problem(error);
      else list.append(h('div', { class: 'empty', role: 'alert' }, h('p', null, error.message), h('button', { class: 'go', onclick: () => { list.replaceChildren(); more(true); } }, 'Try again')));
    }
  };
  const add = (bookings) => {
    for (const b of bookings) {
      if (b.date !== day) { day = b.date; group = h('section', { class: 'group' }, h('h2', { class: 'day' }, dayName(day))); list.append(group); }
      group.append(row(b));
    }
  };
  const tell = (data) => {
    const narrow = [...params.keys()].some((key) => key !== 'scope');
    total.replaceChildren(...(data.total ? [`${count(data.total, 'transaction')}${narrow ? `, ${signed(data.sum)} in total` : ''}. `,
      h('a', { href: `/api/v1/bookings.csv?${params}`, download: '' }, 'Export CSV'),
      ...(params.get('account') ? [', ', h('button', { class: 'more', onclick: () => openStatements(params.get('account')) }, 'get statement')] : [])] : []));
    if (!data.total) {
      list.replaceChildren(h('p', { class: 'empty' }, params.get('open') ? 'All transactions are categorized.'
        : narrow || params.has('scope') ? 'No matching transactions. Try fewer words or a different filter.'
          : ['No transactions yet. ', h('a', { href: '/sources' }, 'Connect a bank or upload a statement'), ' to get started.']));
    }
  };

  /** After a change: every row that is there says what is true now, and stays where it is. */
  app.sync = async (changed) => {
    if (mine !== visit) return;
    control.abort(); control = new AbortController(); busy = true;
    const swap = (node, b) => { const now = row(b); const held = node === document.activeElement; node.replaceWith(now); if (held) now.focus({ preventScroll: true }); mark(b.id); };
    list.querySelectorAll('.row').forEach((node) => node.dataset.id === changed.id && swap(node, changed));
    const { signal } = control; const nodes = new Map([...list.querySelectorAll('.row')].map((node) => [node.dataset.id, node]));
    try {
      const found = []; let data; const wanted = Math.max(nodes.size, 60);
      do {
        const query = new URLSearchParams(params); query.set('offset', found.length); query.set('limit', Math.min(wanted - found.length, 500));
        data = await call(`/bookings?${query}`, { signal });
        found.push(...data.bookings);
      } while (data.next !== null && found.length < wanted);
      if (mine !== visit) return;
      const fresh = found.filter((b) => !nodes.has(b.id));
      if (fresh.length && found.slice(-fresh.length).some((b) => nodes.has(b.id))) {
        list.replaceChildren(); day = null; add(found); // some came back in between
      } else {
        const now = new Map(found.map((b) => [b.id, b])); if (!now.has(changed.id)) now.set(changed.id, changed);
        nodes.forEach((node, id) => {
          if (!now.has(id)) node.remove();
          else if (node.says !== JSON.stringify(now.get(id))) swap(node, now.get(id));
        });
        list.querySelectorAll('.group').forEach((one) => one.querySelector('.row') || one === group || one.remove());
        add(fresh);
      }
      next = data.next; tell(data);
    } catch (error) { if (error.name !== 'AbortError') problem(error); } finally { if (signal === control.signal) busy = false; }
  };

  // A filter is a step that Back undoes. Words are not, and Safari allows only so many addresses while somebody types.
  let late;
  const address = (step) => {
    clearTimeout(late); late = undefined;
    if (mine === visit) history[step ? 'pushState' : 'replaceState'](step ? null : history.state, '', inside(`/bookings${params.size ? `?${params}` : ''}`));
  };
  const change = (key, value) => {
    if (late) address();
    if (key === 'month' && value) { params.delete('since'); params.delete('until'); }
    Object.entries(typeof key === 'string' ? { [key]: value } : key).forEach(([name, now]) => { if (now) params.set(name, now); else params.delete(name); });
    if (key === 'q') late = setTimeout(address, 400); else address(true);
    chips();
    drawTrend();
    more(true);
  };
  let wantedTrend;
  const drawTrend = async () => {
    if (!params.get('category') && !params.get('contact')) { trend.replaceChildren(); return; }
    const query = new URLSearchParams(params); ['month', 'since', 'until'].forEach((name) => query.delete(name)); query.set('count', 12); const asked = String(query); wantedTrend = asked;
    try {
      const found = await call(`/bookings/months?${asked}`);
      if (mine !== visit || asked !== wantedTrend) return;
      const sign = found.reduce((sum, m) => sum + m.own + m.shared, 0) > 0 ? 1 : -1; // what the list below adds up to
      const months = found.map((m) => ({ month: m.month, own: sign * m.own, shared: sign * m.shared }));
      const stack = { own: ['Personal', 'Personal', sign > 0 ? 'var(--in)' : 'var(--out)'], shared: ['Shared', 'Shared', 'var(--kept)'] };
      draw(trend, (width) => monthsChart(width, months, params.get('month'), (m) => change('month', params.get('month') === m ? null : m), { stack, height: 150 }));
    } catch (error) { if (error instanceof Away) trend.replaceChildren(); else problem(error); }
  };
  const bar = h('div', { class: 'chips' });
  const filter = h('button', { type: 'button', class: 'icon filter', title: 'Filter', art: icons.filter, onclick: once(() => openFilter(params, categories, change)) });
  const chip = (name, on, run) => h('button', { class: 'chip', 'aria-pressed': String(on), onclick: run }, name);
  const chips = () => {
    const category = params.get('category'); const month = params.get('month'); const account = params.get('account');
    const names = [...categories.expense, ...categories.income];
    const held = bar.contains(document.activeElement) && document.activeElement.textContent;
    bar.replaceChildren(...[
      month && chip(monthName(month), true, () => change('month')),
      category && chip(category === 'SharedAccount' ? KINDS.shared : names.find((c) => c.id === category)?.name || category, true, () => change('category')),
      (params.get('since') || params.get('until')) && chip(spans(params), true, () => change({ since: null, until: null })),
      (params.get('min') || params.get('max')) && chip(sums(params), true, () => change({ min: null, max: null })),
      params.get('commented') && chip('With comments', true, () => change('commented')),
      params.get('name') && chip(`Name: ${params.get('name')}`, true, () => change('name')),
      params.get('kind') && chip(TYPES[params.get('kind')] || params.get('kind'), true, () => change('kind')),
      account && chip(titles.account || 'Account', true, () => change('account')),
      params.get('contact') && chip(titles.contact || 'Contact', true, () => change('contact')),
      chip('Uncategorized', params.get('open') === '1', () => change('open', params.get('open') ? null : '1')),
      chip('Personal', params.get('scope') === 'own', () => change('scope', params.get('scope') === 'own' ? null : 'own')),
      chip('Shared', params.get('scope') === 'shared', () => change('scope', params.get('scope') === 'shared' ? null : 'shared')),
    ].filter(Boolean));
    const set = ['month', 'since', 'min', 'name', 'category', 'kind', 'account', 'contact', 'open', 'scope', 'commented'].filter((key) => params.get(key) || params.get({ since: 'until', min: 'max' }[key])).length;
    filter.classList.toggle('set', set > 0); filter.setAttribute('aria-label', set ? `Filter, ${set} active` : 'Filter');
    if (held) ([...bar.children].find((one) => one.textContent === held) || bar.firstChild).focus();
  };
  chips();
  if (params.get('account')) call('/accounts').then((all) => { titles.account = all.find((a) => a.id === params.get('account'))?.title; if (mine === visit) chips(); }).catch(() => {});
  let timer;
  main.replaceChildren(
    h('h1', { class: 'hidden' }, 'Transactions'),
    h('div', { class: 'find' }, h('span', { art: icons.search }), h('input', {
      type: 'search', placeholder: 'Search transactions', 'aria-label': 'Search transactions', autocomplete: 'off', value: params.get('q') || '',
      oninput: (event) => { const { value } = event.target; clearTimeout(timer); timer = setTimeout(() => mine === visit && change('q', value.trim()), 90); },
      onblur: () => late && address(),
    }), filter),
    bar, trend, total, list, end);
  drawTrend();
  new IntersectionObserver((entries) => entries[0].isIntersecting && more(), { rootMargin: '1200px' }).observe(end);
  await more(true);
}

const openBooking = once(async (id) => {
  const from = [...document.querySelectorAll('.row')].filter((node) => node.dataset.id === id);
  from.forEach((node) => node.setAttribute('aria-busy', 'true'));
  let b;
  try {
    [b, categories] = await Promise.all([call(`/bookings/${encodeURIComponent(id)}`), names()]);
  } catch (error) { problem(error); return; } finally { from.forEach((node) => node.removeAttribute('aria-busy')); }
  const thing = b.traded; const title = thing?.name || b.payee; const body = h('div', { class: 'booking' });
  const save = async (change, undo) => {
    try {
      const now = await call(`/bookings/${encodeURIComponent(id)}`, { method: 'PATCH', body: change });
      b = { ...b, ...now }; show();
      toast(change.category === 'Transfer' ? 'Marked as a transfer between your accounts.' : undo ? `${now.categoryName}${change.always ? ` for all from ${b.payee}` : ''}.` : 'Undone.', undo && { name: 'Undo', run: () => save({ ...undo, before: now.before }) });
      await refresh(now);
      if (dialog.open) body.querySelector('.change')?.focus({ preventScroll: true });
    } catch (error) { problem(error); }
  };
  /** The switch for all with this name, and buttons for categories. `over` is the sheet that closes with a choice. */
  const choice = (over) => {
    const always = h('input', { type: 'checkbox', checked: b.samePayee > 1 });
    return {
      all: b.samePayee > 1 && toggle(`Use for all ${b.samePayee} transactions with this name, and for new ones`, always),
      pick: (c) => h('button', { class: 'chip with', 'aria-pressed': String(c.id === b.category), onclick: () => {
        const all = always.checked && b.samePayee > 1;
        over().close();
        save({ category: c.id, always: all }, { category: b.changed ? b.category : null, always: all || b.changed === 'rule' });
      } }, glyph(emblem(c.id)), c.name),
    };
  };
  const likely = (pick) => b.guesses.length > 0 && [h('p', { class: 'small quiet' }, 'Suggested'), h('div', { class: 'pick likely', role: 'group', 'aria-label': 'Suggested categories' }, b.guesses.map(pick))];
  const choose = () => {
    const { all, pick } = choice(() => over);
    const over = sheet('Choose category', all, likely(pick),
      h('div', { class: 'pick', role: 'group', 'aria-label': 'Category' }, categories[b.kind].filter((c) => c.id !== 'Uncategorized' && !b.guesses.some((g) => g.id === c.id)).map(pick)),
      b.movable && h('ul', { class: 'menu' }, entry(icons.pay, 'Mark as transfer between my accounts', { last: null, run: () => { over.close(); save({ category: 'Transfer' }, { category: b.changed && b.changed !== 'rule' ? b.category : null }); } })));
  };
  const said = remarks(b, (now) => { b = { ...b, ...now }; return refresh(now); });
  const show = () => {
    const editable = b.category !== null && (b.kind === 'expense' || b.kind === 'income'); const open = b.category === 'Uncategorized';
    const first = editable && open && b.guesses.length > 0 && choice(() => dialog);
    const past = b.history; const chart = past && h('div', { class: 'draw' }); const leave = () => dialog.close();
    body.replaceChildren(...[
      h('p', { class: 'sheet-sum wide' }, b.kind === 'transfer' ? cents(b.amount) : signed(b.amount)),
      h('p', { class: 'via quiet' }, h('span', null, dayFull(b.date)), b.accountList.flatMap((a, n) => [h('span', { 'aria-hidden': n ? null : 'true' }, n ? 'to' : '·'), h('span', { class: 'on' }, icon(a.title, a.icon), a.title)])),
      (thing || (b.note && b.note !== b.payee)) && h('p', { class: 'note-text' }, thing ? trade(thing, true) : b.note),
      b.bankName && b.bankName !== b.payee && h('p', { class: 'small quiet' }, `Name from the bank: ${b.bankName}`),
      b.own && h('p', { class: 'small quiet' }, b.changed === 'own' ? 'You marked this as a transfer between your accounts, so it is neither income nor spending.' : 'A transfer between your accounts. The other account hasn’t listed it yet.'),
      first && h('div', { class: 'first' }, likely(first.pick), first.all),
      h('ul', { class: 'menu' },
        editable && h('li', null, h('button', { type: 'button', class: 'change', onclick: choose }, glyph(open ? icons.tag : emblem(b.category)),
          h('span', { class: 'what' }, h('span', { class: 'small quiet' }, 'Category'), open ? 'None yet' : b.categoryName), h('span', { class: 'pill' }, open ? 'Choose' : 'Change'))),
        b.bills?.map((bill) => entry(icons.receipt, [b.bills.length > 1 ? bill.name : 'Bill', h('span', { class: 'small quiet' }, `${bill.from}, ${dayNear(bill.date)}`)], { now: 'View', run: () => openBill(bill, b, (now) => { b = { ...b, ...now }; show(); }) })),
        b.changed === 'own' && entry(icons.pay, 'This is not a transfer', { last: null, run: () => save({ category: null }) }),
        !thing && b.kind !== 'opening' && entry(icons.people, b.contact ? 'Edit contact' : 'Create contact', { run: () => { leave(); contactOf(b); } }),
        b.kind !== 'opening' && entry(icons.link, 'Link transaction', { run: () => linkTo(b, (now) => { b = { ...b, ...now }; show(); return refresh(now); }) }),
        thing ? entry(icons.bookings, `All ${thing.name} trades`, { href: `/bookings?kind=invest&q=${encodeURIComponent(thing.name)}`, run: leave })
          : b.samePayee > 1 && entry(icons.bookings, [`All ${b.samePayee} transactions`, h('span', { class: 'small quiet' }, `${b.sameYear} in ${b.date.slice(0, 4)}, ${signed(b.sameYearSum)} in total`)],
            { href: b.contact ? `/bookings?contact=${b.contact}` : `/bookings?q=${encodeURIComponent(b.payee)}`, run: leave })),
      linksPart(b, leave, (now) => { b = { ...b, ...now }; show(); return refresh(now); }),
      said.node,
      past && h('section', { class: 'past' },
        h('h3', null, b.kind === 'income' ? 'Income over time' : 'Cost over time', h('span', { class: 'small quiet' }, EVERY[past.every])),
        h('dl', { class: 'facts' }, [['Last 12 months', past.lastYear], [`Since ${monthName(past.since)}`, past.total]].map(([name, value]) => h('div', null, h('dt', null, name), h('dd', null, cents(value))))),
        chart),
    ].filter(Boolean));
    if (past) draw(chart, (width) => paymentsChart(width, past.payments, { id: b.id, color: b.kind === 'income' ? 'var(--in)' : 'var(--out)', name: b.kind === 'income' ? `from ${title}` : `to ${title}` }));
  };
  const dialog = sheet(title, body);
  dialog.querySelector('.sheet-top').prepend(icon(title, thing ? thing.icon : b.icon, 'big', b.cash && icons.cash));
  show();
});

/** After a change: the list keeps its place, any other screen loads again. */
async function refresh(b) {
  const position = scrollY;
  const done = here() === '/bookings' && app.sync ? app.sync(b) : route().then(() => { scrollTo(0, position); mark(b.id); });
  if (!document.querySelector('dialog[open]') && [document.body, null].includes(document.activeElement)) {
    [...document.querySelectorAll('.row')].find((node) => node.dataset.id === b.id)?.focus({ preventScroll: true });
  }
  await done;
}

// --- start -----------------------------------------------------------------

/** Draws a screen. What had the focus gets it back, if it is still there. */
function paint(draw) {
  frame();
  const held = main.contains(document.activeElement) ? document.activeElement : null;
  const same = (node) => ['id', 'data-id', 'aria-label', 'href'].some((name) => held.hasAttribute(name) && node.getAttribute(name) === held.getAttribute(name));
  draw(); arrive(main); redraw = draw;
  if (held && !held.isConnected) [...main.querySelectorAll('a, button, input, select')].find(same)?.focus({ preventScroll: true });
}

/** Instead of a screen that could not be fetched. */
function missing(error) {
  frame();
  main.replaceChildren(h('div', { class: 'empty', role: 'alert' },
    h('p', null, error instanceof Away || error instanceof TypeError ? 'You are offline, and this page is not saved on this device.' : error.message),
    h('button', { class: 'go', onclick: route }, 'Try again')));
}
let onScreen = null; // the address whose screen is drawn
let redraw = null;
let width = innerWidth;
addEventListener('resize', () => { if (innerWidth !== width) { width = innerWidth; requestAnimationFrame(() => redraw?.()); } });

async function route() {
  visit += 1; redraw = null; placeTrouble();
  const mine = visit;
  const params = new URLSearchParams(location.search);
  if (params.get('signin') === 'failed') { door(true); return; }
  const before = main.firstChild; const address = location.pathname + location.search;
  if (here() !== '/bookings') app.sync = null;
  const slow = setTimeout(() => { if (mine === visit) { frame(); main.setAttribute('aria-busy', 'true'); } }, 200);
  const view = { '/': showMonth, '/bookings': showBookings, '/plan': showPlan, '/wealth': showWealth, '/sources': showSources, '/contacts': showContacts, '/connect': connect }[here()] || (/^\/loans\/\d+$/.test(here()) ? showLoan : showMonth);
  try {
    if (view === showBookings) { frame(); arrive(main); }
    const task = view(params, mine);
    mind();
    await task;
    if (mine === visit) onScreen = location.pathname + location.search;
  } catch (error) {
    if (mine !== visit) return;
    if (main.firstChild !== before || onScreen === address || error instanceof SignedOut || error.name === 'AbortError') problem(error);
    else { onScreen = null; missing(error); }
  } finally {
    clearTimeout(slow);
    if (mine === visit) { main.removeAttribute('aria-busy'); mind(); }
  }
}

Object.assign(app, { go, door, refresh, route, openBooking, portrait, attention });
look();
// The installed app has the screen's width, always: a slight pinch would leave it a little too wide. A browser still zooms.
const installed = matchMedia('(display-mode: standalone)');
const fit = () => { document.querySelector('meta[name=viewport]').content = `width=device-width, initial-scale=1, viewport-fit=cover${installed.matches ? ', maximum-scale=1' : ''}`; };
fit(); installed.addEventListener('change', fit);
addEventListener('popstate', () => { if (!backClosed()) route(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden && !['/bookings', '/sources', '/contacts'].includes(here()) && !here().startsWith('/loans/') && !document.querySelector('dialog[open]')) route(); });
start();
route().then(attention).then(portrait);
document.addEventListener('visibilitychange', () => renew());
setInterval(() => { if (!document.hidden) attention(); }, 120000);

// A new version loads in the background. The open app changes to it when that disturbs nobody:
// right after it was opened, while it is out of sight, or with the next tap on a page.
let seen = Date.now(); let touched = false;
const disturbs = () => local.busy || local.away || document.querySelector('dialog[open]') || [...document.querySelectorAll('input, textarea')].some((field) => field.type !== 'checkbox' && field.value !== field.defaultValue);
const change = () => { if (app.outdated && !disturbs() && (document.hidden || (!touched && Date.now() - seen < 15000))) location.reload(); };
if ('serviceWorker' in navigator && !BASE) {
  const worker = navigator.serviceWorker; const first = !worker.controller;
  let asked = Date.now();
  const ready = worker.register('/sw.js');
  const check = () => { asked = Date.now(); ready.then((r) => r.update()).catch(() => {}); };
  worker.addEventListener('controllerchange', () => { if (!first) { app.outdated = true; change(); } });
  addEventListener('pointerdown', () => { touched = true; }, { passive: true });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { change(); return; }
    seen = Date.now(); touched = false; check();
  });
  setInterval(() => { if (!document.hidden && Date.now() - asked > 900000) check(); }, 60000);
}
