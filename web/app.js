import { icons, landscape } from './art.js';
import { monthsChart, wealthChart } from './charts.js';
import {
  asset, call, cents, count, dayFull, dayName, dayShort, euros, h, load, monthName, shift, signed, SignedOut,
} from './lib.js';

const root = document.getElementById('app');
const main = h('main', { id: 'main' });
const tabs = h('nav', { class: 'tabs', 'aria-label': 'Fuffies' });
let categories = null;
let thrown = false; // the notes fly once per visit
let visit = 0;

// --- frame -----------------------------------------------------------------

function frame() {
  if (main.isConnected) return;
  tabs.replaceChildren(...[['/', 'Month', icons.month], ['/bookings', 'Bookings', icons.bookings], ['/wealth', 'Wealth', icons.wealth]]
    .map(([href, name, art]) => h('a', { href }, h('span', { art }), name)));
  root.replaceChildren(
    h('div', { class: 'bar' },
      h('a', { class: 'brand wide', href: '/' }, h('img', { src: asset('icons/logo.svg'), alt: '', width: 40, height: 40 }), 'Fuffies'),
      tabs,
      h('button', { class: 'icon', 'aria-label': 'Settings', art: icons.settings, onclick: openSettings })),
    main);
}

function door(failed) {
  document.title = 'Fuffies';
  root.replaceChildren(h('div', { class: 'door' },
    h('img', { src: asset('icons/logo.svg'), alt: '', width: 200, height: 200 }),
    h('h1', { class: 'wide' }, 'Fuffies'),
    failed ? h('p', { class: 'alarm', role: 'alert' }, 'The sign-in did not work. Try it again.') : h('p', null, 'Your money, counted in fifties.'),
    h('a', { class: 'go', href: '/auth/login' }, 'Sign in')));
}

function toast(text, action) {
  document.querySelector('.toast')?.remove();
  const node = h('div', { class: 'toast', role: 'status' }, text,
    action && h('button', { onclick: () => { node.remove(); action.run(); } }, action.name));
  document.body.append(node);
  setTimeout(() => node.remove(), action ? 7000 : 4000);
}

function sheet(label, ...children) {
  const dialog = h('dialog', { 'aria-label': label, onclick: (event) => event.target === dialog && dialog.close() }, ...children);
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}
const closer = () => h('button', { class: 'icon', 'aria-label': 'Close', art: icons.close, onclick: (event) => event.currentTarget.closest('dialog').close() });

function go(address, replace) {
  history[replace ? 'replaceState' : 'pushState'](null, '', address);
  route();
}
document.addEventListener('click', (event) => {
  const link = event.target.closest('a[href^="/"]');
  if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || link.pathname.startsWith('/auth/')) return;
  event.preventDefault();
  go(link.getAttribute('href'));
  scrollTo(0, 0);
});

const problem = (error) => {
  if (error instanceof SignedOut) return door();
  if (error.name === 'AbortError') return undefined;
  return toast(navigator.onLine ? error.message : 'No connection. This is the last known state.');
};

// --- month -----------------------------------------------------------------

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

function monthView(data) {
  const { summary: sum, months, recent } = data;
  const over = sum.left < 0;
  const notes = wall(sum);
  const top = Math.max(...sum.categories.map((c) => Math.max(c.amount, c.usual)), 1);
  const pace = sum.spent - sum.usualByNow;
  const month = (by) => { const target = shift(sum.month, by); return target === sum.today.slice(0, 7) ? '/' : `/?month=${target}`; };
  const facts = (rows) => h('dl', { class: 'facts' }, rows.map(([name, value]) => h('div', null, h('dt', null, name), h('dd', null, euros(value)))));
  const latest = sum.month >= sum.today.slice(0, 7);

  return [
    h('div', { class: 'top' },
      h('div', null,
        h('section', { class: `fifty${over ? ' over' : ''}` },
          h('div', { class: 'land', art: landscape }),
          h('div', { class: 'month' },
            h('button', { class: 'icon', 'aria-label': 'Month before', art: icons.back, onclick: () => go(month(-1)) }),
            h('h1', null, monthName(sum.month)),
            h('button', { class: 'icon', 'aria-label': 'Month after', art: icons.next, disabled: latest, onclick: () => go(month(1)) })),
          h('p', { class: 'left' },
            h('strong', { class: 'wide' }, euros(Math.abs(sum.left))),
            h('span', null, over
              ? `over ${sum.allowanceSource === 'set' ? 'your monthly amount' : 'a usual month’s income'}`
              : `left, that’s ${count(Math.round(sum.left / sum.note), 'fuffi', 'fuffies')}`)),
          h('div', { class: 'days', role: 'img', 'aria-label': `Day ${sum.day} of ${sum.days}` },
            Array.from({ length: sum.days }, (_, index) => h('i', { class: index < sum.day ? 'past' : null })))),
        notes.node,
        facts([['Came in', sum.income], ['Spent', sum.spent], ['Invested', sum.invested]]),
        h('p', { class: 'pace quiet' }, Math.abs(pace) < 25
          ? `You spent about as much as usual${sum.current ? ' by now' : ''}.`
          : `${euros(Math.abs(pace))} ${pace > 0 ? 'more' : 'less'} than usual${sum.current ? ' by this day of the month' : ''}.`)),
      h('div', { class: 'columns' },
        h('section', null,
          h('header', null, h('h2', null, 'Where it went'),
            sum.uncategorised > 0 && h('a', { class: 'more', href: `/bookings?month=${sum.month}&open=1` }, `Sort ${count(sum.uncategorised, 'booking')}`)),
          h('div', { class: 'key' }, h('span', null, h('i', { '--c': 'var(--out)' }), 'This month'), h('span', null, h('i', { class: 'tick' }), 'Three months before, on average')),
          sum.categories.length ? h('ul', { class: 'spend', onpointerleave: () => notes.light(null) }, sum.categories.map((c, index) => h('li', null,
            h('a', {
              href: `/bookings?month=${sum.month}&category=${encodeURIComponent(c.id)}`,
              onpointerenter: (event) => event.pointerType === 'mouse' && notes.light(index), onfocus: () => notes.light(index), onblur: () => notes.light(null),
            },
            h('span', null, c.name), h('span', { class: 'amount' }, euros(c.amount)),
            h('span', { class: 'track' }, c.amount > 0 && h('b', { '--w': `${(c.amount / top) * 100}%` }), c.usual > 0 && h('u', { '--u': `${(c.usual / top) * 100}%`, title: `Usually ${euros(c.usual)}` })))))) : h('p', { class: 'empty' }, 'Nothing spent yet.')))),
    h('div', { class: 'columns two' },
      h('section', null,
        h('header', null, h('h2', null, 'Latest bookings'), h('a', { class: 'more', href: `/bookings?month=${sum.month}` }, 'All of this month')),
        recent.length ? recent.map((b) => row(b, true)) : h('p', { class: 'empty' }, 'No bookings this month.')),
      h('div', { class: 'columns inner' },
        h('section', { class: 'shared' },
          h('h2', null, 'Shared account'),
          h('p', { class: 'big wide' }, euros(sum.shared.balance)),
          facts([['Spent together', sum.shared.spent], ['You paid in', sum.shared.youPaidIn], ['Others paid in', sum.shared.othersPaidIn]]),
          h('a', { class: 'more', href: `/bookings?month=${sum.month}&scope=shared` }, 'See its bookings')),
        h('section', null, h('header', null, h('h2', null, 'Twelve months')), h('div', { class: 'draw', id: 'months' })))),
  ];
}

async function showMonth(params, mine) {
  const month = params.get('month');
  await load(`/overview${month ? `?month=${month}` : ''}`, (data) => {
    if (mine !== visit) return;
    document.title = `${monthName(data.summary.month)} | Fuffies`;
    paint(() => {
      main.replaceChildren(...monthView(data));
      const box = document.getElementById('months');
      box.append(monthsChart(box.clientWidth, data.months, data.summary.month, (m) => { go(`/?month=${m}`); scrollTo(0, 0); }));
    });
  });
}

// --- bookings --------------------------------------------------------------

const KINDS = {
  transfer: 'Between your accounts', shared: 'To the shared account', invest: 'Invested', unmatched: 'Other side unknown', opening: 'Opening balance',
};

function row(b, withDay) {
  const open = b.category === 'Uncategorized';
  const what = b.categoryName && !open ? b.categoryName : KINDS[b.kind];
  return h('button', { class: 'row', 'data-id': b.id, onclick: () => openBooking(b.id) },
    h('span', { class: 'who' }, b.payee),
    h('span', { class: `sum${b.amount > 0 && b.kind !== 'transfer' ? ' plus' : ''}` }, b.kind === 'transfer' ? cents(b.amount) : signed(b.amount)),
    h('span', { class: 'what' }, open ? h('span', { class: 'open' }, 'Pick a category') : what, withDay && `, ${dayShort(b.date)}`, b.shared && ', shared'));
}

async function showBookings(params, mine) {
  document.title = 'Bookings | Fuffies';
  categories ??= await call('/categories');
  if (mine !== visit) return;
  const list = h('div');
  const total = h('p', { class: 'quiet small', role: 'status' });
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
      total.textContent = data.total ? `${count(data.total, 'booking')}, ${signed(data.sum)} in total` : '';
      if (!data.total) list.replaceChildren(h('p', { class: 'empty' }, params.get('open') ? 'Everything has a category.' : 'No booking matches this. Try fewer words or another filter.'));
      busy = false;
      if (next !== null && end.getBoundingClientRect().top < innerHeight + 800) more();
    } catch (error) {
      if (error.name !== 'AbortError') { busy = false; problem(error); }
    }
  };

  const change = (key, value) => {
    if (value) params.set(key, value); else params.delete(key);
    history.replaceState(null, '', `/bookings${params.size ? `?${params}` : ''}`);
    chips();
    more(true);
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
    bar, total, list, end);
  new IntersectionObserver((entries) => entries[0].isIntersecting && more(), { rootMargin: '1200px' }).observe(end);
  await more(true);
}

async function openBooking(id) {
  let b;
  try {
    [b, categories] = await Promise.all([call(`/bookings/${encodeURIComponent(id)}`), categories || call('/categories')]);
  } catch (error) { problem(error); return; }
  const editable = b.category !== null && (b.kind === 'expense' || b.kind === 'income');
  const always = h('input', { type: 'checkbox', checked: b.samePayee > 1 });
  const save = async (body, undo) => {
    try {
      const now = await call(`/bookings/${encodeURIComponent(id)}`, { method: 'PATCH', body });
      toast(undo ? `${now.categoryName}${body.always ? `, for all from ${b.payee}` : ''}.` : 'Undone.', undo && { name: 'Undo', run: () => save(undo) });
      await refresh(now, body.always || !undo);
    } catch (error) { problem(error); }
  };
  const dialog = sheet('Booking',
    h('div', { class: 'sheet-top' }, h('h2', null, b.payee), closer()),
    h('p', { class: 'sheet-sum wide' }, b.kind === 'transfer' ? cents(b.amount) : signed(b.amount)),
    h('p', { class: 'note-text quiet' }, dayFull(b.date), h('br'), b.note !== b.payee && b.note),
    h('p', { class: 'small quiet' }, b.accounts.map((a) => a.split(':').slice(1).join(' ').replace(/([a-z])([A-Z])/g, '$1 $2')).join(' to ')),
    editable && h('div', null,
      b.samePayee > 1 && h('label', { class: 'switch' }, always, `Same category for all ${b.samePayee} from here, and new ones`),
      h('div', { class: 'pick', role: 'group', 'aria-label': 'Category' }, categories[b.kind].filter((c) => c.id !== 'Uncategorized').map((c) => h('button', {
        class: 'chip', 'aria-pressed': String(c.id === b.category),
        onclick: () => {
          const all = always.checked && b.samePayee > 1;
          dialog.close();
          save({ category: c.id, always: all }, { category: b.changed ? b.category : null, always: all || b.changed === 'rule' });
        },
      }, c.name)))));
}

/** After a change: swap the one row, or load again when others changed too. */
async function refresh(b, many) {
  if (location.pathname === '/bookings' && !many) {
    document.querySelectorAll('.row').forEach((node) => node.dataset.id === b.id && node.replaceWith(row(b)));
    return;
  }
  const position = scrollY;
  await route();
  scrollTo(0, position);
}

// --- wealth ----------------------------------------------------------------

function wealthView(accounts, series) {
  const open = accounts.filter((a) => !a.closed && Math.abs(a.balance) >= 0.005);
  const own = open.filter((a) => !a.shared); const shared = open.filter((a) => a.shared);
  const old = accounts.filter((a) => !open.includes(a));
  const sum = (list) => list.reduce((all, a) => all + a.balance, 0);
  const list = (items) => h('ul', { class: 'accounts' }, [...items].sort((a, b) => b.balance - a.balance).map((a) => h('li', null,
    h('span', null, a.bank === a.name ? a.bank : `${a.bank} ${a.name}`), h('span', { class: 'sum' }, cents(a.balance)),
    h('span', { class: 'small quiet' }, a.atCost ? 'What you paid, not today’s price' : `Last booking ${dayFull(a.last)}`))));
  const before = series.at(-13);
  return [
    h('h1', { class: 'hidden' }, 'Wealth'),
    h('section', null,
      h('p', { class: 'left' }, h('strong', { class: 'wide' }, euros(sum(own))),
        before && h('span', null, `${signed(Math.round(sum(own) - before.cash - before.invested)).replace(/[.,]00/, '')} in twelve months`)),
      h('div', { class: 'draw', id: 'wealth' })),
    h('div', { class: 'columns two' },
      h('section', null, h('header', null, h('h2', null, 'Your accounts')), list(own)),
      h('section', null, h('header', null, h('h2', null, 'Shared accounts'), h('span', { class: 'quiet' }, `${euros(sum(shared))}, not counted above`)), list(shared),
        old.length > 0 && h('details', null, h('summary', null, `${count(old.length, 'empty or closed account')}`), list(old)))),
  ];
}

async function showWealth(_params, mine) {
  document.title = 'Wealth | Fuffies';
  let accounts; let series;
  const show = () => {
    if (mine !== visit || !accounts || !series) return;
    paint(() => {
      main.replaceChildren(...wealthView(accounts, series));
      const box = document.getElementById('wealth');
      box.append(wealthChart(box.clientWidth, series));
    });
  };
  await Promise.all([
    load('/accounts', (data) => { accounts = data; show(); }),
    load('/wealth', (data) => { series = data; show(); }),
  ]);
}

// --- settings --------------------------------------------------------------

async function openSettings() {
  let data; let me;
  try { [data, me, categories] = await Promise.all([call('/settings'), call('/me'), categories || call('/categories')]); } catch (error) { problem(error); return; }
  const names = Object.fromEntries([...categories.expense, ...categories.income].map((c) => [c.id, c.name]));
  const amount = h('input', { id: 'amount', type: 'number', inputmode: 'numeric', min: 1, step: 10, placeholder: 'Your usual income', value: data.allowance ?? '' });
  const store = async (allowance) => {
    try { await call('/settings', { method: 'PATCH', body: { allowance } }); toast('Saved.'); dialog.close(); route(); } catch (error) { problem(error); }
  };
  const dialog = sheet('Settings',
    h('div', { class: 'sheet-top' }, h('h2', null, 'Settings'), closer()),
    h('form', { onsubmit: (event) => { event.preventDefault(); store(amount.value ? Number(amount.value) : null); } },
      h('div', { class: 'field' }, h('label', { for: 'amount' }, 'What a month may cost, in euros'), amount,
        h('span', { class: 'small quiet' }, 'Leave it empty to use your usual monthly income.')),
      h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'))),
    h('div', { class: 'field' }, h('label', { for: 'look' }, 'Look'),
      h('select', { id: 'look', onchange: (event) => { localStorage.setItem('look', event.target.value); look(); } },
        [['', 'Like the device'], ['light', 'By day'], ['dark', 'In the club']].map(([value, name]) => h('option', { value, selected: (localStorage.getItem('look') || '') === value }, name)))),
    data.rules.length > 0 && h('details', null, h('summary', null, `${count(data.rules.length, 'remembered shop')}`),
      h('ul', { class: 'accounts' }, data.rules.map((rule) => h('li', null, h('span', null, rule.payee),
        h('button', { class: 'more', onclick: async (event) => {
          const item = event.currentTarget.closest('li');
          try { await call('/rules', { method: 'DELETE', body: rule }); item.remove(); route(); } catch (error) { problem(error); }
        } }, 'Forget'), h('span', { class: 'small quiet' }, names[rule.category] || rule.category))))),
    h('div', { class: 'buttons' }, h('button', { class: 'plain', onclick: async () => {
      try { await call('/logout', { method: 'POST' }); } catch { /* signed out already */ }
      await self.caches?.delete('answers');
      dialog.close(); door();
    } }, 'Sign out')),
    h('p', { class: 'small quiet' }, `Signed in as ${me.name}. Version ${me.version}.`));
}

const look = () => { document.documentElement.dataset.look = localStorage.getItem('look') || ''; };

// --- start -----------------------------------------------------------------

function paint(draw) { frame(); draw(); redraw = draw; }
let redraw = null;
let width = innerWidth;
addEventListener('resize', () => { if (innerWidth !== width) { width = innerWidth; requestAnimationFrame(() => redraw?.()); } });

async function route() {
  visit += 1; redraw = null;
  const mine = visit;
  const params = new URLSearchParams(location.search);
  if (params.get('signin') === 'failed') { door(true); return; }
  const view = { '/': showMonth, '/bookings': showBookings, '/wealth': showWealth }[location.pathname] || showMonth;
  try {
    if (view === showBookings) frame();
    const task = view(params, mine);
    tabs.childNodes.forEach((a) => { if (a.pathname === location.pathname) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    await task;
  } catch (error) { problem(error); }
  tabs.childNodes.forEach((a) => { if (a.pathname === location.pathname) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
}

look();
addEventListener('popstate', route);
document.addEventListener('visibilitychange', () => { if (!document.hidden && location.pathname !== '/bookings' && !document.querySelector('dialog')) route(); });
route();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
