// Works without the server: a copy of the figures on this device, and changes that wait.
// The server counts as away when it does not answer, also while the device has a network.
import { BASE, call, count, h, local, shift, SignedOut } from './lib.js';
import { Schedule } from './loan.js';
import { app, toast } from './ui.js';

const KEY = '/api/v1/copy';
const OFTEN = 15 * 60 * 1000;
const kept = (name, value) => { if (value === undefined) return localStorage.getItem(name); if (value === null) localStorage.removeItem(name); else localStorage.setItem(name, value); return value; };
/** Inside Home Assistant the storage belongs to Home Assistant: no copy there. */
export const possible = !BASE && 'caches' in self;
export const wanted = () => possible && kept('offline') !== 'off';
export const copied = () => (kept('copied') ? new Date(Number(kept('copied'))) : null);
const waiting = () => JSON.parse(kept('waiting') || '[]');

let copy = null;
let probe = 0;
export const note = h('p', { class: 'away small', role: 'status', hidden: true });

function tell() {
  const n = waiting().length; const at = copied();
  note.hidden = !local.away;
  const day = at && at.toDateString() !== new Date().toDateString() ? `${at.toLocaleDateString('en-GB', { day: 'numeric', month: 'long' })}, ` : '';
  note.textContent = `You are offline. ${at ? `Last updated ${day}${at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.` : 'Showing the last saved data.'}${n ? ` ${count(n, 'change')} will be synced later.` : ''}`;
}

async function open() {
  copy ??= await caches.open('answers').then((cache) => cache.match(KEY)).then((hit) => hit?.json()) ?? null;
  return copy;
}

/** A booking with the change that still waits. */
const changed = (b) => { const w = waiting().find((one) => one.id === b.id); return w ? { ...b, category: w.category, categoryName: w.name, changed: 'choice', parts: undefined } : b; };

const MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];

/** The same as `Views.means` on the server: a day, a month, a year, or the start of a word in the category. */
function means(word, b, parts, titles) {
  const [year, month, day] = b.date.split('-');
  if (MONTHS.includes(word)) return Number(month) === MONTHS.indexOf(word) + 1;
  if (/^\d/.test(word)) {
    const short = `${Number(day)}.${Number(month)}.`; const long = `${day}.${month}.`;
    return b.date === word || ([4, 7].includes(word.length) && b.date.startsWith(word)) || [short, short + year, long, long + year].includes(word);
  }
  return word.length > 2 && parts.some((id) => titles[id]?.some((part) => part.startsWith(word)));
}

const sum = (list) => Math.round(list.reduce((all, b) => all + b.amount * 100, 0)) / 100;

/** The same as `Views.history`: what a regular payment cost each time. */
function history(b) {
  const series = copy.regular?.find((one) => one.ids.includes(b.id)); if (!series) return null;
  const ids = new Set(series.ids); const sign = b.kind === 'income' ? 1 : -1; const now = new Date();
  const past = copy.bookings.filter((one) => ids.has(one.id)).sort((x, y) => series.ids.indexOf(x.id) - series.ids.indexOf(y.id));
  const since = `${now.getFullYear() - 1}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  return { every: series.every, since: past[0].date, count: past.length, total: sign * sum(past), lastYear: sign * sum(past.filter((one) => one.date > since)),
    payments: past.map((one) => ({ id: one.id, date: one.date, amount: sign * one.amount })) };
}

/** How much of a booking is spending or income: cents. */
const COUNTS = { spent: ['expense', 'shared'], earned: ['income'] };
const counted = (b, kind) => Math.round((b.counts ? b.counts[kind] : COUNTS[kind].includes(b.kind) ? Math.abs(b.amount) * (b.amount < 0 === (kind === 'spent') ? 1 : -1) : 0) * 100);

function search(c, q) {
  const words = (q.get('q') || '').toLowerCase().split(/\s+/).filter(Boolean);
  const [month, account, scope, kind, category, contact] = ['month', 'account', 'scope', 'kind', 'category', 'contact'].map((key) => q.get(key));
  const [since, until, least, most] = ['since', 'until', 'min', 'max'].map((key) => q.get(key)); const named = (q.get('name') || '').toLowerCase().split(/\s+/).filter(Boolean);
  const titles = Object.fromEntries([...c.categories.expense, ...c.categories.income].map((one) => [one.id, one.name.toLowerCase().split(/\s+/)]));
  const found = c.bookings.map(changed).filter((b) => {
    const parts = b.parts || [b.category];
    if ((month && !b.date.startsWith(month)) || (scope && b.shared !== (scope === 'shared')) || (kind && !(kind in COUNTS ? counted(b, kind) : b.kind === kind))) return false;
    if (account && !b.accounts.includes(account)) return false;
    if ((since && b.date < since) || (until && b.date > until)) return false;
    if ((least && Math.abs(b.amount) < Number(least)) || (most && Math.abs(b.amount) > Number(most))) return false;
    if (named.length && !named.every((word) => `${b.payee} ${b.bankName || ''} ${b.traded?.name || ''}`.toLowerCase().includes(word))) return false;
    if (contact && b.contact !== Number(contact)) return false;
    if (q.get('commented') === '1' && !b.comments) return false;
    if (q.get('open') === '1' && !(['expense', 'income'].includes(b.kind) && parts.includes('Uncategorized'))) return false;
    if (category && !(category === 'SharedAccount' ? b.kind === 'shared' : parts.includes(category))) return false;
    const amount = Math.abs(b.amount).toFixed(2);
    const hay = words.length ? `${b.payee} ${b.bankName || ''} ${b.traded?.name || ''} ${b.note} ${b.comments?.map((c) => c.text).join(' ') || ''} ${amount} ${amount.replace('.', ',')}`.toLowerCase() : '';
    return words.every((word) => hay.includes(word) || means(word, b, parts, titles));
  });
  const offset = Number(q.get('offset') || 0); const limit = Number(q.get('limit') || 60);
  const cents = found.reduce((sum, b) => sum + (kind in COUNTS ? counted(b, kind) * (kind === 'spent' ? -1 : 1) : b.kind === 'transfer' ? 0 : Math.round(b.amount * 100)), 0);
  return { bookings: found.slice(offset, offset + limit), total: found.length, sum: cents / 100, next: found.length > offset + limit ? offset + limit : null };
}

local.read = async (path) => {
  const { pathname, searchParams: q } = new URL(path, location.origin);
  if (pathname === '/sources/attention') return { count: 0 };
  const c = possible && await open();
  if (!c) return undefined;
  if (pathname === '/overview') {
    const one = c.overviews[q.get('month') || c.month];
    return one && { ...one, recent: one.recent.map(changed) };
  }
  if (pathname === '/wealth') return c.wealth.filter((m) => m.month >= (q.get('month') || ''));
  if (pathname === '/bookings') return search(c, q);
  if (pathname === '/bookings/months') {
    return Array.from({ length: Number(q.get('count') || 12) }, (_, n, size = Number(q.get('count') || 12)) => {
      const month = shift(c.month, n + 1 - size);
      const [own, shared] = ['own', 'shared'].map((scope) => { if (q.get('scope') && q.get('scope') !== scope) return 0; const one = new URLSearchParams(q); one.set('month', month); one.set('scope', scope); return search(c, one).sum; });
      return { month, own, shared };
    });
  }
  if (pathname.startsWith('/bookings/')) {
    const b = c.bookings.find((one) => one.id === decodeURIComponent(pathname.slice(10)));
    const accountList = b?.accounts.map((id) => { const a = c.accounts.find((one) => one.id === id); return { id, title: a?.title || id, icon: a?.icon }; });
    if (!b) return b;
    const name = (one) => (one.contact ? `contact ${one.contact}` : one.payee.toLowerCase());
    const same = b.payee || b.contact ? copy.bookings.filter((one) => one.kind === b.kind && name(one) === name(b)) : [b];
    const year = same.filter((one) => one.date.slice(0, 4) === b.date.slice(0, 4));
    return { ...changed(b), accountList, samePayee: same.length, sameYear: year.length, sameYearSum: sum(year), guesses: [], splits: [], bills: [], history: history(b),
      links: (b.linked || []).map((id) => copy.bookings.find((one) => one.id === id)).filter(Boolean).map(changed) };
  }
  const loan = /^\/loans\/(\d+)(\/schedule)?$/.exec(pathname);
  if (loan) {
    const one = c.loans?.loans.find((l) => l.id === Number(loan[1])); if (!one || !loan[2]) return one;
    const made = new Schedule(one.terms); return { rows: made.table(), events: made.happened() };
  }
  return { '/loans': c.loans, '/plan': c.plan, '/accounts': c.accounts, '/categories': c.categories }[pathname];
};

/** Only a booking's category can be changed without the server. Everything else says that it needs one. */
local.write = async (path, method, body) => {
  if (method !== 'PATCH' || !path.startsWith('/bookings/') || body.always || body.category === 'Transfer') return undefined;
  const c = possible && await open(); const id = decodeURIComponent(path.slice(10));
  const b = c && c.bookings.find((one) => one.id === id);
  if (!b) return undefined;
  const others = waiting().filter((one) => one.id !== id);
  if (body.category === null) {
    if (others.length === waiting().length) return undefined;
    kept('waiting', JSON.stringify(others));
  } else {
    const name = [...c.categories.expense, ...c.categories.income].find((one) => one.id === body.category)?.name || body.category;
    kept('waiting', JSON.stringify([...others, { id, category: body.category, name }]));
  }
  tell();
  return changed(b);
};

local.ready = () => possible && Boolean(kept('copied'));

local.failed = () => {
  if (local.away) return;
  local.away = true; tell();
  probe = setInterval(look, 15000);
};

async function look() {
  if (!local.away || document.hidden) return;
  try {
    const answer = await fetch(`${BASE}/healthz`, { cache: 'no-store', signal: AbortSignal.timeout(4000) });
    if (typeof (await answer.json()).ok !== 'boolean') return;
  } catch { return; }
  local.away = false; clearInterval(probe); tell();
  await send();
  if (!document.querySelector('dialog[open]')) app.route();
}

/** Sends what waited, oldest first. What the server refuses is dropped, and said. */
async function send() {
  let sent = 0; let refused = 0;
  for (const one of waiting()) {
    try {
      await call(`/bookings/${encodeURIComponent(one.id)}`, { method: 'PATCH', body: { category: one.category }, wait: false });
      sent += 1;
    } catch (error) {
      if (error instanceof SignedOut || local.away) return;
      refused += 1;
    }
    kept('waiting', JSON.stringify(waiting().filter((other) => other.id !== one.id || other.category !== one.category)));
  }
  if (sent || refused) toast(`${sent ? `${count(sent, 'change')} synced.` : ''}${refused ? ` ${count(refused, 'change')} could not be applied.` : ''}`.trim());
}

/** Fetches the copy again, at most every quarter of an hour. */
export async function renew(now) {
  if (!wanted() || local.away || document.hidden || (!now && Date.now() - Number(kept('copied') || 0) < OFTEN)) return;
  const answer = await fetch(KEY).catch(() => null);
  if (!answer?.ok) return;
  const cache = await caches.open('answers');
  await cache.put(KEY, answer);
  copy = null; kept('copied', Date.now());
}

/** Signed out: nothing stays on this device. A session that only ran out keeps the waiting changes. */
local.forget = async (all) => {
  copy = null; kept('copied', null);
  if (all) kept('waiting', null);
  if (possible) await caches.delete('answers');
};

export async function choose(on) {
  kept('offline', on ? null : 'off');
  if (on) await renew(true);
  else { copy = null; kept('copied', null); await caches.open('answers').then((cache) => cache.delete(KEY)); }
}

export function start() {
  if (!possible) return;
  addEventListener('online', look);
  document.addEventListener('visibilitychange', look);
  send().then(() => renew());
  setInterval(renew, 60000);
}
