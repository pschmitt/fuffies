import { icons } from './art.js';
import { monthsChart } from './charts.js';
import {
  Away, BASE, here, inside,
  asset, call, cents, count, dayFull, dayName, h, load, monthName, signed,
} from './lib.js';
import { contactOf, contactsView } from './contacts.js';
import { icon } from './icon.js';
import { loanView } from './loans.js';
import { monthView } from './month.js';
import { arrive, mark } from './motion.js';
import { note, renew, start } from './offline.js';
import { openPay } from './pay.js';
import { planView } from './plan.js';
import { look, openSettings } from './settings.js';
import { sourcesView, takeShared } from './sources.js';
import { app, draw, KINDS, problem, row, sheet, toast } from './ui.js';
import { firstMonth, wealthView } from './wealth.js';

const root = document.getElementById('app');
const main = h('main', { id: 'main' });
const tabs = h('nav', { class: 'tabs', 'aria-label': 'Fuffies' });
let categories = null;
const names = async () => { categories ??= await call('/categories'); return categories; };
let visit = 0;

// --- frame -----------------------------------------------------------------

function frame() {
  if (main.isConnected) return;
  tabs.replaceChildren(...[['/', 'Month', icons.month], ['/bookings', 'Bookings', icons.bookings], ['/plan', 'Plan', icons.plan], ['/wealth', 'Wealth', icons.wealth]]
    .map(([href, name, art]) => h('a', { href }, h('span', { art }), name)));
  root.replaceChildren(
    h('div', { class: 'bar' },
      h('a', { class: 'brand wide', href: '/' }, h('img', { src: asset('icons/logo.svg'), alt: '', width: 40, height: 40 }), 'Fuffies'),
      tabs,
      h('a', { class: 'icon', 'aria-label': 'Where bookings come from', title: 'Where bookings come from', href: '/sources', art: icons.sources }),
      h('button', { class: 'icon', 'aria-label': 'Pay someone', title: 'Pay someone', art: icons.pay, onclick: () => openPay() }),
      h('button', { class: 'icon', 'aria-label': 'Settings', title: 'Settings', art: icons.settings, onclick: () => openSettings(names) })),
    note, main);
}

function door(failed) {
  document.title = 'Fuffies';
  document.querySelectorAll('dialog').forEach((dialog) => dialog.close());
  root.replaceChildren(h('div', { class: 'door' },
    h('img', { src: asset('icons/logo.svg'), alt: '', width: 200, height: 200 }),
    h('h1', { class: 'wide' }, 'Fuffies'),
    failed ? h('p', { class: 'alarm', role: 'alert' }, 'The sign-in did not work. Try it again.') : h('p', null, 'Where your money goes and what you own.'),
    BASE ? h('p', null, 'Open Fuffies from Home Assistant to sign in.') : h('a', { class: 'go', href: '/auth/login' }, 'Sign in')));
}

function go(address, replace) {
  history[replace ? 'replaceState' : 'pushState'](null, '', inside(address));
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
  document.title = 'Sources | Fuffies';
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

/** A dot on the sources button while something there needs the user. */
async function attention() {
  try {
    const { count: open } = await call('/sources/attention');
    document.querySelector('.bar [href$="/sources"]')?.classList.toggle('dot', open > 0);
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
  document.title = 'Bookings | Fuffies';
  await names();
  if (mine !== visit) return;
  const list = h('div');
  const total = h('p', { class: 'quiet small', role: 'status' });
  const trend = h('div', { class: 'draw' });
  const end = h('div');
  let next = 0; let busy = false; let day = null; let group = null; let control = new AbortController();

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
      for (const b of data.bookings) {
        if (b.date !== day) { day = b.date; group = h('section', { class: 'group' }, h('h2', { class: 'day' }, dayName(day))); list.append(group); }
        group.append(row(b));
      }
      next = data.next;
      const narrow = [...params.keys()].some((key) => key !== 'scope');
      total.replaceChildren(...(data.total ? [`${count(data.total, 'booking')}${narrow ? `, ${signed(data.sum)} in total` : ''}. `,
        h('a', { href: `/api/v1/bookings.csv?${params}`, download: '' }, 'Save as CSV')] : []));
      if (!data.total) {
        list.replaceChildren(h('p', { class: 'empty' }, params.get('open') ? 'Everything has a category.'
          : narrow || params.has('scope') ? 'No booking matches this. Try fewer words or another filter.'
            : ['No bookings yet. ', h('a', { href: '/sources' }, 'Connect a bank or add a statement'), ' to begin.']));
      }
      busy = false;
      if (next !== null && end.getBoundingClientRect().top < innerHeight + 800) more();
    } catch (error) {
      if (error.name !== 'AbortError') { busy = false; problem(error); }
    }
  };

  const change = (key, value) => {
    if (value) params.set(key, value); else params.delete(key);
    history.replaceState(null, '', inside(`/bookings${params.size ? `?${params}` : ''}`));
    chips();
    drawTrend();
    more(true);
  };
  const drawTrend = async () => {
    const category = params.get('category');
    if (!category) { trend.replaceChildren(); return; }
    try {
      const months = await call(`/months?count=12&category=${encodeURIComponent(category)}`);
      if (mine !== visit || params.get('category') !== category) return;
      const only = months.some((m) => m.spent) ? 'spent' : 'income';
      draw(trend, (width) => monthsChart(width, months, params.get('month'), (m) => change('month', params.get('month') === m ? null : m), { only, height: 150 }));
    } catch (error) { if (error instanceof Away) trend.replaceChildren(); else problem(error); }
  };
  const bar = h('div', { class: 'chips' });
  const chip = (name, on, run) => h('button', { class: 'chip', 'aria-pressed': String(on), onclick: run }, name);
  const chips = () => {
    const category = params.get('category'); const month = params.get('month'); const account = params.get('account');
    const names = [...categories.expense, ...categories.income];
    bar.replaceChildren(...[
      month && chip(monthName(month), true, () => change('month')),
      category && chip(category === 'SharedAccount' ? KINDS.shared : names.find((c) => c.id === category)?.name || category, true, () => change('category')),
      account && chip('One account', true, () => change('account')),
      params.get('contact') && chip('One contact', true, () => change('contact')),
      chip('No category', params.get('open') === '1', () => change('open', params.get('open') ? null : '1')),
      chip('Only mine', params.get('scope') === 'own', () => change('scope', params.get('scope') === 'own' ? null : 'own')),
      chip('Only shared', params.get('scope') === 'shared', () => change('scope', params.get('scope') === 'shared' ? null : 'shared')),
    ].filter(Boolean));
  };
  chips();
  let timer;
  main.replaceChildren(
    h('h1', { class: 'hidden' }, 'Bookings'),
    h('div', { class: 'find' }, h('span', { art: icons.search }), h('input', {
      type: 'search', placeholder: 'Shop, person or amount', 'aria-label': 'Search bookings', autocomplete: 'off', value: params.get('q') || '',
      oninput: (event) => { const { value } = event.target; clearTimeout(timer); timer = setTimeout(() => change('q', value.trim()), 90); },
    })),
    bar, trend, total, list, end);
  drawTrend();
  new IntersectionObserver((entries) => entries[0].isIntersecting && more(), { rootMargin: '1200px' }).observe(end);
  await more(true);
}

async function openBooking(id) {
  let b;
  try {
    [b, categories] = await Promise.all([call(`/bookings/${encodeURIComponent(id)}`), names()]);
  } catch (error) { problem(error); return; }
  const editable = b.category !== null && (b.kind === 'expense' || b.kind === 'income');
  const always = h('input', { type: 'checkbox', checked: b.samePayee > 1 });
  const save = async (body, undo) => {
    try {
      const now = await call(`/bookings/${encodeURIComponent(id)}`, { method: 'PATCH', body });
      toast(undo ? `${now.categoryName}${body.always ? `, for all from ${b.payee}` : ''}.` : 'Undone.', undo && { name: 'Undo', run: () => save({ ...undo, before: now.before }) });
      await refresh(now, body.always || !undo);
    } catch (error) { problem(error); }
  };
  const pick = (c) => h('button', {
    class: 'chip', 'aria-pressed': String(c.id === b.category),
    onclick: () => {
      const all = always.checked && b.samePayee > 1;
      dialog.close();
      save({ category: c.id, always: all }, { category: b.changed ? b.category : null, always: all || b.changed === 'rule' });
    },
  }, c.name);
  const dialog = sheet(b.payee,
    h('p', { class: 'sheet-sum wide' }, b.kind === 'transfer' ? cents(b.amount) : signed(b.amount)),
    h('p', { class: 'note-text quiet' }, dayFull(b.date), h('br'), b.note !== b.payee && b.note),
    b.bankName && b.bankName !== b.payee && h('p', { class: 'small quiet' }, `The bank calls it ${b.bankName}`),
    h('p', { class: 'via small quiet' }, b.accountList.flatMap((a, n) => [n > 0 && h('span', null, 'to'), h('span', { class: 'on' }, icon(a.title, a.icon), a.title)])),
    h('p', { class: 'sheet-links' },
      b.kind !== 'opening' && h('button', { class: 'more', onclick: () => { dialog.close(); contactOf(b); } }, b.contact ? 'Edit contact' : 'Make a contact'),
      b.sameYear > 1 && h('a', { class: 'small', href: b.contact ? `/bookings?contact=${b.contact}` : `/bookings?q=${encodeURIComponent(b.payee)}`, onclick: () => dialog.close() },
        `${count(b.sameYear, 'booking')} in ${b.date.slice(0, 4)}, ${signed(b.sameYearSum)} together`)),
    editable && h('div', null,
      b.samePayee > 1 && h('label', { class: 'switch' }, always, `Same category for all ${b.samePayee} from here, and new ones`),
      b.guesses.length > 0 && [h('p', { class: 'small quiet' }, 'Probably'), h('div', { class: 'pick likely', role: 'group', 'aria-label': 'Probable category' }, b.guesses.map(pick))],
      h('div', { class: 'pick', role: 'group', 'aria-label': 'Category' }, categories[b.kind].filter((c) => c.id !== 'Uncategorized' && !b.guesses.some((g) => g.id === c.id)).map(pick))));
  dialog.querySelector('.sheet-top').prepend(icon(b.payee, b.icon, 'big'));
}

/** After a change: swap the one row, or load again when others changed too. */
async function refresh(b, many) {
  if (here() === '/bookings' && !many) {
    document.querySelectorAll('.row').forEach((node) => node.dataset.id === b.id && node.replaceWith(row(b)));
    mark(b.id);
    return;
  }
  const position = scrollY;
  await route();
  scrollTo(0, position);
  mark(b.id);
}

// --- start -----------------------------------------------------------------

function paint(draw) { frame(); draw(); arrive(main); redraw = draw; }
let redraw = null;
let width = innerWidth;
addEventListener('resize', () => { if (innerWidth !== width) { width = innerWidth; requestAnimationFrame(() => redraw?.()); } });

async function route() {
  visit += 1; redraw = null;
  const mine = visit;
  const params = new URLSearchParams(location.search);
  if (params.get('signin') === 'failed') { door(true); return; }
  const tab = inside(here().startsWith('/loans/') ? '/plan' : here());
  const view = { '/': showMonth, '/bookings': showBookings, '/plan': showPlan, '/wealth': showWealth, '/sources': showSources, '/contacts': showContacts, '/connect': connect }[here()] || (/^\/loans\/\d+$/.test(here()) ? showLoan : showMonth);
  try {
    if (view === showBookings) { frame(); arrive(main); }
    const task = view(params, mine);
    tabs.childNodes.forEach((a) => { if (a.pathname === tab) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    await task;
  } catch (error) { problem(error); }
  tabs.childNodes.forEach((a) => { if (a.pathname === tab) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
}

Object.assign(app, { go, door, refresh, route, openBooking, portrait });
look();
addEventListener('popstate', route);
document.addEventListener('visibilitychange', () => { if (!document.hidden && !['/bookings', '/sources', '/contacts'].includes(here()) && !here().startsWith('/loans/') && !document.querySelector('dialog[open]')) route(); });
start();
route().then(attention).then(portrait);
document.addEventListener('visibilitychange', () => renew());
setInterval(() => { if (!document.hidden) attention(); }, 120000);
if ('serviceWorker' in navigator && !BASE) navigator.serviceWorker.register('/sw.js');
