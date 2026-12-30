// What every screen uses: messages, sheets, fields and rows.
import { icons } from './art.js';
import { icon } from './icon.js';
import { Away, cents, count, dayShort, euros, h, signed, SignedOut } from './lib.js';
import { afterwards } from './motion.js';

/** Filled in by app.js: go(address, replace), door(failed), refresh(booking, many), route(), openBooking(id). */
export const app = {};

export function toast(text, action) {
  document.querySelector('.toast')?.remove();
  const node = h('div', { class: 'toast', role: 'status' }, text,
    action && h('button', { onclick: () => { node.remove(); action.run(); } }, action.name));
  (document.querySelector('dialog[open]') || document.body).append(node);
  setTimeout(() => node.remove(), action ? 7000 : 4000);
}

export const problem = (error) => {
  if (error instanceof SignedOut) return app.door();
  if (error.name === 'AbortError') return undefined;
  return toast(error instanceof Away || navigator.onLine ? error.message : 'No connection. This is the last known state.');
};

/** Runs a change and says what went wrong, if something did. */
export async function attempt(work, done) {
  try { await work(); if (done) toast(done); return true; } catch (error) { problem(error); return false; }
}

export function sheet(title, ...children) {
  const close = h('button', { class: 'icon', 'aria-label': 'Close', art: icons.close, onclick: () => dialog.close() });
  const dialog = h('dialog', { 'aria-label': title, onclick: (event) => event.target === dialog && dialog.close() },
    h('div', { class: 'sheet-top' }, h('h2', null, title), close), ...children);
  dialog.addEventListener('close', () => afterwards(() => dialog.remove()));
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

export const field = (label, input, hint) => h('div', { class: 'field' }, h('label', { for: input.id }, label), input, hint && h('span', { class: 'small quiet' }, hint));
export const facts = (rows) => h('dl', { class: 'facts' }, rows.map(([name, value]) => h('div', null, h('dt', null, name), h('dd', null, euros(value)))));
export const head = (title, ...more) => h('header', null, h('h2', null, title), ...more);

export const KINDS = {
  transfer: 'Between your accounts', shared: 'To the shared account', invest: 'Invested', unmatched: 'Other side unknown', opening: 'Opening balance',
};

export function row(b, withDay) {
  const open = b.category === 'Uncategorized';
  const what = b.categoryName && !open ? b.categoryName : KINDS[b.kind];
  return h('button', { class: 'row', 'data-id': b.id, onclick: () => app.openBooking(b.id) },
    icon(b.payee, b.icon),
    h('span', { class: 'who' }, b.payee),
    h('span', { class: `sum${b.amount > 0 && b.kind !== 'transfer' ? ' plus' : ''}` }, b.kind === 'transfer' ? cents(b.amount) : signed(b.amount)),
    h('span', { class: 'what' }, open ? h('span', { class: 'open' }, 'Pick a category') : what, withDay && `, ${dayShort(b.date)}`, b.shared && ', shared', b.pending && ', not final yet'));
}

/** Draws a chart in the width its box has, as soon as it has one. */
export function draw(box, make) {
  if (box.clientWidth) box.replaceChildren(make(box.clientWidth));
  else if (box.isConnected) requestAnimationFrame(() => draw(box, make));
}

/** Long lists: the first few, the rest behind one line. */
export const fold = (items, first, name) => (items.length <= first + 2 ? h('ul', null, items) : h('div', null, h('ul', null, items.slice(0, first)),
  h('details', null, h('summary', null, count(items.length - first, ...name)), h('ul', null, items.slice(first)))));
