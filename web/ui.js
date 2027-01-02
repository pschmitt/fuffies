// What every screen uses: messages, sheets, fields and rows.
import { icons } from './art.js';
import { icon } from './icon.js';
import { amountOf, asTyped, Away, cents, count, dayShort, euros, h, signed, SignedOut, trade } from './lib.js';
import { afterwards } from './motion.js';

/** Filled in by app.js: go(address, replace), door(failed), refresh(booking, many), route(), openBooking(id). */
export const app = {};

export function toast(text, action) {
  document.querySelector('.toast')?.remove();
  const node = h('div', { class: 'toast', role: 'status' }, text,
    action && h('button', { onclick: () => { node.remove(); action.run(); } }, action.name));
  (topSheet() || document.body).append(node);
  setTimeout(() => node.remove(), action ? 7000 : 4000);
}

export const problem = (error) => {
  if (error instanceof SignedOut) return app.door();
  if (error.name === 'AbortError') return undefined;
  return toast(error instanceof Away || navigator.onLine ? error.message : 'You are offline. Showing the last saved data.');
};

/** Runs a change and says what went wrong, if something did. */
export async function attempt(work, done) {
  try { await work(); if (done) toast(done); return true; } catch (error) { problem(error); return false; }
}

/** A second tap while the first is still at work does nothing. */
export function once(run) {
  let busy = false;
  return async (...given) => {
    if (busy) return undefined;
    busy = true;
    try { return await run(...given); } finally { busy = false; }
  };
}

// Every open sheet has an entry in the history, so that Back closes it and stays on the page.
let sheets = 0; let skip = 0;
const topSheet = () => [...document.querySelectorAll('dialog[open]')].at(-1);

/** True if Back only closed a sheet. */
export function backClosed() {
  if (skip) { skip -= 1; return true; }
  const open = topSheet();
  open?.close();
  return Boolean(open);
}

export function sheet(title, ...children) {
  sheets += 1; const mine = sheets;
  const outside = ({ target, clientX: x, clientY: y }) => {
    const box = dialog.getBoundingClientRect();
    return target === dialog && (x < box.left || x > box.right || y < box.top || y > box.bottom);
  };
  let pressed = false; // text dragged out of a field is no wish to close
  const close = h('button', { class: 'icon', 'aria-label': 'Close', art: icons.close, onclick: () => dialog.close() });
  const dialog = h('dialog', { 'aria-label': title, onpointerdown: (event) => { pressed = outside(event) && !dialog.querySelector('.popup'); }, onclick: (event) => pressed && outside(event) && dialog.close() },
    h('div', { class: 'sheet-top' }, h('h2', null, title), close), ...children);
  dialog.addEventListener('close', () => {
    const said = dialog.querySelector('.toast');
    if (said) (topSheet() || document.body).append(said);
    if (history.state?.sheet === mine) { skip += 1; history.back(); }
    afterwards(() => dialog.remove());
  });
  history[history.state?.sheet && !topSheet() ? 'replaceState' : 'pushState']({ sheet: mine }, '');
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

/** A field for a figure, written as people write it. `figure()` is its number, null when it is empty. */
export function figureField({ value, read = amountOf, min = 0, max = Infinity, oninput, ...more }) {
  const input = h('input', { inputmode: 'decimal', autocomplete: 'off', ...more, value: asTyped(value) });
  input.figure = () => (input.value.trim() ? read(input.value) : null);
  input.look = () => {
    const now = input.figure();
    input.setCustomValidity(now === null ? '' : Number.isNaN(now) ? 'Enter a number like 1200 or 1200.50.'
      : now < min ? `Must be at least ${asTyped(min)}.` : now > max ? `Must be at most ${asTyped(max)}.` : '');
  };
  input.addEventListener('input', () => { input.look(); oninput?.(); });
  input.look();
  return input;
}

/** A small drawing in front of words. */
export const glyph = (drawn, more = '') => h('span', { class: `glyph ${more}`, art: drawn });
export const field = (label, input, hint) => h('div', { class: 'field' }, h('label', { for: input.id }, label), input, hint && h('span', { class: 'small quiet' }, hint));
/** On or off, for everything that is one. `input` is a checkbox, so a form reads it as ever. */
export const toggle = (text, input, hint) => { input.setAttribute('role', 'switch'); return h('label', { class: 'switch' }, h('span', null, text, hint && h('span', { class: 'small quiet' }, hint)), input); };
/** One of a few, all in sight: [value, name, drawing]. */
export const segments = (title, options, value, run) => h('fieldset', { class: 'segments' }, h('legend', null, title),
  h('div', null, options.map(([own, name, drawn]) => h('label', null,
    h('input', { type: 'radio', class: 'hidden', name: title, value: own, checked: own === value, onchange: () => run(own) }), glyph(drawn), name))));
/** A line that leads somewhere: what it is, how it stands now. */
export const entry = (drawn, text, { now, href, run, last = icons.next }) => h('li', null,
  h(href ? 'a' : 'button', { href, type: href ? null : 'button', onclick: run }, glyph(drawn), h('span', { class: 'what' }, text), now && h('span', { class: 'now quiet' }, now), last && h('span', { class: 'glyph last', art: last })));
export const EVERY = { month: 'monthly', quarter: 'quarterly', half: 'every 6 months', year: 'yearly' };
export const facts = (rows) => h('dl', { class: 'facts' }, rows.map(([name, value, href]) => h('div', null, h('dt', null, name),
  h('dd', null, href ? h('a', { href, 'aria-label': `${name}: ${euros(value)}. View transactions` }, euros(value)) : euros(value)))));
/** The figure of a screen, small enough for its digits to fit. */
export const big = (value, more = '') => { const text = euros(value); return h('strong', { class: `wide ${more}`, '--n': text.length }, text); };
export const head = (title, ...more) => h('header', null, h('h2', null, title), ...more);

export const KINDS = {
  transfer: 'Transfer between your accounts', shared: 'To shared account', invest: 'Invested', unmatched: 'Unknown counterparty', opening: 'Opening balance',
};

/** LCL → BoursoBank, with their logos. */
export function way({ from, to }) {
  const end = (one) => [icon(one.name, one.icon, 'tiny'), one.name];
  const parts = from && to ? [...end(from), h('span', { role: 'img', 'aria-label': 'to' }, ' → '), ...end(to)] : from ? ['From ', ...end(from)] : ['To ', ...end(to)];
  return h('span', { class: 'way' }, parts);
}

/** `run`: what a click does instead of opening it. */
export function row(b, withDay, run) {
  const open = b.category === 'Uncategorized';
  const title = b.traded?.name || b.payee;
  const what = b.route ? way(b.route) : b.traded ? trade(b.traded) : b.categoryName && !open ? b.categoryName : KINDS[b.own ? 'transfer' : b.kind];
  const extra = b.counts && (b.counts.spent && !['expense', 'shared'].includes(b.kind) ? 'spent' : 'earned');
  const node = h('button', { class: 'row', 'data-id': b.id, onclick: run || (() => app.openBooking(b.id)) },
    icon(title, b.traded ? b.traded.icon : b.icon, '', b.cash && icons.cash),
    h('span', { class: 'who' }, title),
    h('span', { class: `sum${b.amount > 0 && b.kind !== 'transfer' ? ' plus' : ''}` }, b.kind === 'transfer' ? cents(b.amount) : signed(b.amount)),
    h('span', { class: 'what' }, b.linked && h('span', { class: 'said', title: 'Linked to another transaction' }, glyph(icons.link), h('span', { class: 'hidden' }, 'Linked. ')), b.comments && h('span', { class: 'said', title: b.comments.at(-1).text }, glyph(icons.comment), h('span', { class: 'hidden' }, `${count(b.comments.length, 'comment')}. `), b.comments.length > 1 && h('span', { 'aria-hidden': 'true' }, b.comments.length)), open ? h('span', { class: 'open' }, 'Choose a category') : what, withDay && `, ${dayShort(b.date)}`, extra && `, including ${cents(Math.abs(b.counts[extra]))} of ${extra === 'spent' ? 'costs' : 'income'}`, b.shared && ', shared', b.pending && ', pending'));
  node.says = JSON.stringify(b);
  return node;
}

/** Draws a chart in the width its box has, as soon as it has one. */
export function draw(box, make) {
  if (box.clientWidth) box.replaceChildren(make(box.clientWidth));
  else if (box.isConnected) requestAnimationFrame(() => draw(box, make));
}

/** Long lists: the first few, the rest behind one line. */
export const fold = (items, first, name) => (items.length <= first + 2 ? h('ul', null, items) : h('div', null, h('ul', null, items.slice(0, first)),
  h('details', null, h('summary', null, count(items.length - first, ...name)), h('ul', null, items.slice(first)))));
