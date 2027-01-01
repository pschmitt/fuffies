// Ctrl K: type a few letters and go to a screen, an account, a contact, a category or a booking.
import { emblem, icons } from './art.js';
import { icon } from './icon.js';
import { Away, call, dayShort, h, signed } from './lib.js';
import { openPay } from './pay.js';
import { openSettings } from './settings.js';
import { openStatements } from './statements.js';
import { app, KINDS, problem, sheet } from './ui.js';

const PLACES = [
  ['Month', '/', icons.month], ['Transactions', '/bookings', icons.bookings], ['Plan', '/plan', icons.plan], ['Wealth', '/wealth', icons.wealth],
  ['Contacts', '/contacts', icons.people], ['Data sources', '/sources', icons.sources, 'add upload a statement connect a bank'],
];
const DEEDS = [['New transfer', () => openPay(), icons.pay, 'pay girocode qr'], ['Get statement', () => openStatements(), icons.sources, 'download export pdf csv camt ofx qif bank statement'], ['Settings', () => openSettings(), icons.settings, 'profile picture theme token sign out']];
const plain = (text) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

/** How well a name fits what was typed: lower is better, null is not at all. */
export function fit(typed, name, more = '') {
  const words = plain(typed).split(/\s+/).filter(Boolean); const text = plain(name);
  if (text.startsWith(words.join(' '))) return 0;
  const starts = text.split(/[^\p{L}\p{N}]+/u);
  if (words.every((word) => starts.some((start) => start.startsWith(word)))) return 1;
  return words.every((word) => text.includes(word) || plain(more).includes(word)) ? 2 : null;
}

let open = null;

export function find() {
  if (open) { open.close(); return; }
  if (document.querySelector('dialog[open]')) return;
  const leave = (then) => { dialog.close(); then(); };
  const to = (href) => () => leave(() => { app.go(href); scrollTo(0, 0); });
  // A booking has to be fetched first. Its sheet comes once the entry of this one is out of the history.
  const show = (id) => () => leave(() => addEventListener('popstate', () => app.openBooking(id), { once: true }));
  const art = (svg) => h('span', { class: 'art', art: svg });
  let things = [
    ...PLACES.map(([name, href, svg, more]) => ({ name, kind: 'Page', more, mark: () => art(svg), run: to(href) })),
    ...DEEDS.map(([name, run, svg, more]) => ({ name, kind: 'Action', more, mark: () => art(svg), run: () => leave(run) })),
  ];
  const first = things.length;
  let bookings = []; let shown = []; let at = 0; let timer; let control = new AbortController();

  const list = h('ul', { id: 'found', role: 'listbox', 'aria-label': 'Results' });
  const input = h('input', {
    type: 'search', placeholder: 'Pages, accounts, contacts, categories, transactions', 'aria-label': 'Search', autocomplete: 'off', spellcheck: 'false',
    role: 'combobox', 'aria-expanded': 'true', 'aria-controls': 'found', 'aria-autocomplete': 'list',
    oninput: () => { at = 0; bookings = []; paint(); clearTimeout(timer); control.abort(); timer = setTimeout(search, 120); },
    onkeydown: (event) => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (step && shown.length) { event.preventDefault(); point((at + step + shown.length) % shown.length, true); }
      if (event.key === 'Enter' && !event.isComposing) { event.preventDefault(); shown[at]?.run(); }
    },
  });
  const point = (index, scroll) => {
    at = index;
    [...list.children].forEach((node, n) => node.setAttribute('aria-selected', String(n === at)));
    if (list.children[at]) input.setAttribute('aria-activedescendant', list.children[at].id); else input.removeAttribute('aria-activedescendant');
    if (scroll) list.children[at]?.scrollIntoView({ block: 'nearest' });
  };
  const paint = () => {
    const typed = input.value.trim();
    shown = typed
      ? things.map((thing) => ({ thing, rank: fit(typed, thing.name, thing.more) })).filter((one) => one.rank !== null)
        .sort((a, b) => a.rank - b.rank).slice(0, 8).map((one) => one.thing)
      : things.slice(0, first);
    if (typed) shown.push(...bookings, { name: `All transactions containing “${typed}”`, kind: 'Search', mark: () => art(icons.search), run: to(`/bookings?q=${encodeURIComponent(typed)}`) });
    list.replaceChildren(...shown.map((one, n) => h('li', {
      id: `found-${n}`, role: 'option', onclick: one.run, onpointermove: () => n !== at && point(n),
    }, one.mark(), h('span', { class: 'who' }, one.name), h('span', { class: 'small quiet' }, one.kind))));
    point(Math.min(at, shown.length - 1));
  };
  const search = async () => {
    const typed = input.value.trim(); if (typed.length < 2) return;
    control = new AbortController();
    try {
      const data = await call(`/bookings?q=${encodeURIComponent(typed)}&limit=6`, { signal: control.signal });
      if (input.value.trim() !== typed) return;
      bookings = data.bookings.map((b) => ({ name: b.traded?.name || b.payee, kind: `${dayShort(b.date)}, ${b.kind === 'transfer' ? KINDS.transfer.toLowerCase() : signed(b.amount)}`, mark: () => icon(b.payee, b.icon), run: show(b.id) }));
      paint();
    } catch (error) { if (error.name !== 'AbortError' && !(error instanceof Away)) problem(error); }
  };

  const dialog = open = sheet('Search', h('div', { class: 'find' }, h('span', { art: icons.search }), input), list);
  dialog.classList.add('finder');
  dialog.addEventListener('close', () => { open = null; clearTimeout(timer); control.abort(); });
  paint(); input.focus();
  // What the names of your own things are comes a moment later. Without a network it is what this device knows.
  const add = (path, make) => call(path).then((data) => { things = [...things, ...make(data)]; if (input.value.trim()) paint(); }).catch(() => {});
  add('/accounts', (all) => all.map((a) => ({ name: a.title, kind: 'Account', mark: () => icon(a.title, a.icon), run: to(`/bookings?account=${encodeURIComponent(a.id)}`) })));
  add('/contacts', (data) => data.contacts.map((c) => ({ name: c.name, kind: 'Contact', mark: () => icon(c.name, c.icon), run: to(`/bookings?contact=${c.id}`) })));
  add('/categories', (all) => [...all.expense, ...all.income].map((c) => ({ name: c.name, kind: 'Category', mark: () => icon(c.name, null, '', emblem(c.id)), run: to(`/bookings?category=${encodeURIComponent(c.id)}`) })));
}

document.addEventListener('keydown', (event) => {
  if (event.key.toLowerCase() !== 'k' || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || !document.querySelector('.bar')) return;
  event.preventDefault(); // Firefox would go to its own search
  find();
});
