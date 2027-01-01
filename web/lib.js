// Small helpers: elements, numbers, dates and the API.
export const VERSION = document.body.dataset.version;
// Home Assistant shows the app under a path of its own.
export const BASE = document.body.dataset.base || '';
export const inside = (path) => (path.startsWith('/') && !(BASE && path.startsWith(`${BASE}/`)) ? BASE + path : path);
export const here = () => location.pathname.slice(BASE.length) || '/';
export const asset = (name) => `${BASE}/s/${VERSION}/${name}`;

/** h('p', {class: 'x', onclick}, 'text', child): text is always text, never markup. */
export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key.startsWith('--')) node.style.setProperty(key, value);
    else if (key === 'art') node.innerHTML = value; // only constants from art.js
    else if (key === 'value') node.value = value;
    else node.setAttribute(key, value === true ? '' : key === 'href' ? inside(value) : value);
  }
  node.append(...children.flat(3).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

const SVG = 'http://www.w3.org/2000/svg';
export function s(tag, props, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key.startsWith('--')) node.style.setProperty(key, value);
    else if (value !== undefined && value !== null) node.setAttribute(key, value);
  }
  node.append(...children.flat(3).filter(Boolean));
  return node;
}

const locale = navigator.language;
const whole = new Intl.NumberFormat(locale, { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 });
const exact = new Intl.NumberFormat(locale, { style: 'currency', currency: 'EUR' });
const plus = new Intl.NumberFormat(locale, { style: 'currency', currency: 'EUR', signDisplay: 'exceptZero' });
const short = new Intl.NumberFormat(locale, { notation: 'compact', maximumFractionDigits: 1 });
const plain = new Intl.NumberFormat(locale, { maximumSignificantDigits: 6 });
// In some places money is written €1,234.50 and other numbers 1.234,5: one app, one way, that of the money.
const signs = Object.fromEntries(exact.formatToParts(12345.6).map((p) => [p.type, p.value]));
const alike = (format) => (value) => format.formatToParts(value).map((p) => (['decimal', 'group'].includes(p.type) && signs[p.type]) || p.value).join('');
export const written = (options) => alike(new Intl.NumberFormat(locale, options));
export const number = alike(plain);
const counted = written({});
/** The sign before the cents, here. */
export const decimal = signs.decimal;
export const euros = (value) => whole.format(Math.round(value) || 0);
export const cents = (value) => exact.format(value);
export const signed = (value) => plus.format(value);
export const compact = alike(short);
export const count = (n, one, many = `${one}s`) => `${counted(n)} ${n === 1 ? one : many}`;

const brief = written({ maximumSignificantDigits: 3 });
/** How many: "0.0507 BTC", "6.88 shares". An ISIN says nothing. */
export const amount = (x, exactly) => {
  const unit = /^[A-Z]{2}[A-Z0-9]{9}\d$/.test(x.currency) ? (x.units === 1 ? 'share' : 'shares') : x.currency;
  return `${exactly ? number(x.units) : brief(x.units)} ${unit}`;
};
/** "Bought 0.0104 BTC" */
export const trade = (x, exactly) => `${x.units > 0 ? 'Bought' : 'Sold'} ${amount({ ...x, units: Math.abs(x.units) }, exactly)}`;

// 1.234,56 and 1,234.56, and a single separator before three digits means thousands.
const GROUPED = /^[1-9]\d{0,2}([.,])\d{3}(?:\1\d{3})*(?:(?!\1)[.,](\d{1,2}))?$/;
const PLAIN = /^\d*(?:[.,](\d{0,2}))?$/;
/** The number in what somebody typed as an amount, NaN if it can't be one. */
export function amountOf(text) {
  const bare = text.replace(/[\s€'’]|eur/gi, '');
  const found = GROUPED.exec(bare); const part = (found ? found[2] : PLAIN.exec(bare)?.[1]) ?? '';
  if (!/\d/.test(bare) || !(found || PLAIN.test(bare))) return NaN;
  return Number(`${(part ? bare.slice(0, -part.length) : bare).replace(/\D/g, '') || 0}.${part || 0}`);
}
/** A rate: here a single separator is always the decimal one. */
export const rateOf = (text) => (/^\s*\d+([.,]\d*)?\s*%?\s*$/.test(text) ? parseFloat(text.replace(',', '.')) : NaN);
const asWritten = written({ useGrouping: false, maximumFractionDigits: 6 });
export const asTyped = (value) => (value === null || value === undefined || value === '' ? '' : asWritten(value));

const at = (iso) => new Date(`${iso.length === 7 ? `${iso}-01` : iso}T12:00:00`);
const format = (options) => { const f = new Intl.DateTimeFormat('en-GB', options); return (iso) => f.format(at(iso)); };
export const monthName = format({ month: 'long', year: 'numeric' });
export const monthShort = format({ month: 'short' });
export const monthYear = format({ month: 'short', year: 'numeric' });
export const dayShort = format({ day: 'numeric', month: 'short' });
export const dayFull = format({ day: 'numeric', month: 'long', year: 'numeric' });
/** Short, with the year only when it is not this one. */
export const dayNear = (iso) => dayShort(iso) + (iso.slice(0, 4) === String(new Date().getFullYear()) ? '' : ` ${iso.slice(0, 4)}`);
const weekday = format({ weekday: 'long', day: 'numeric', month: 'long' });
export const dayName = (iso) => (iso.slice(0, 4) === String(new Date().getFullYear()) ? weekday(iso) : `${weekday(iso)} ${iso.slice(0, 4)}`);
export function shift(month, by) {
  const [year, number] = month.split('-').map(Number);
  const index = year * 12 + number - 1 + by;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, '0')}`;
}

export class SignedOut extends Error {}
/** The server does not answer. */
export class Away extends Error {}
const ANSWERS = 'answers';
/** Filled in by offline.js: away, ready(), read(path), write(path, method, body), failed(), forget(all). */
export const local = { away: false };

/** `body` goes as JSON, `file` as it is. */
/** Waits for something the page must not be left for, such as an upload. */
export async function busy(task) {
  local.busy = (local.busy || 0) + 1;
  try { return await task; } finally { local.busy -= 1; }
}

export async function call(path, { method = 'GET', body, file, signal, wait = true } = {}) {
  const read = method === 'GET';
  const here = async () => (read ? local.read?.(path) : wait ? local.write?.(path, method, body) : undefined);
  const lost = async () => {
    const answer = await here();
    if (answer !== undefined) return answer;
    throw new Away(read ? 'You are offline, and this is not saved on this device.' : 'This is not available offline. Try again later.');
  };
  if (local.away) return lost();
  let response;
  try {
    // With a copy at hand nobody has to wait for a server that is out of reach.
    const limits = [signal, local.ready?.() && (read || method === 'PATCH') && AbortSignal.timeout(6000)].filter(Boolean);
    const ask = fetch(`${BASE}/api/v1${path}`, {
      method, signal: limits.length ? AbortSignal.any(limits) : undefined,
      headers: body ? { 'Content-Type': 'application/json' } : {}, body: file || (body && JSON.stringify(body)),
    });
    response = await (read ? ask : busy(ask));
    if (response.status >= 502 && response.status <= 504) throw new Away();
  } catch (error) {
    if (signal?.aborted) throw error;
    local.failed?.();
    return lost();
  }
  if (response.status === 401) {
    if (local.forget) await local.forget(); else await self.caches?.delete(ANSWERS);
    throw new SignedOut();
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Server error (${response.status}).`);
  return data;
}

/** Shows the last known answer at once, then the current one if it differs. */
export async function load(path, show) {
  // Inside Home Assistant the storage belongs to Home Assistant: nothing is kept there.
  const cache = BASE ? null : await self.caches?.open(ANSWERS).catch(() => null);
  const key = `/api/v1${path}`;
  const before = await cache?.match(key).then((hit) => hit?.text());
  if (before) show(JSON.parse(before), true);
  let data;
  try {
    data = await call(path);
  } catch (error) {
    if (before && error instanceof Away) return;
    throw error;
  }
  const now = JSON.stringify(data);
  if (now !== before) {
    show(data, false);
    if (!local.away) cache?.put(key, new Response(now, { headers: { 'Content-Type': 'application/json' } }));
  }
}
