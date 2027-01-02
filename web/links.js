// Transactions that belong together: shown next to each other, linked and separated by hand.
import { icons } from './art.js';
import { Away, call, h } from './lib.js';
import { app, glyph, once, problem, row, sheet, toast } from './ui.js';

const change = (method, one, other) => call(`/bookings/${encodeURIComponent(one)}/links/${encodeURIComponent(other)}`, { method });

/** What is linked to `b`. `leave` closes its sheet, `changed` hears of the booking after a change. */
export function linksPart(b, leave, changed) {
  if (!b.links?.length) return null;
  const separate = once(async (other) => {
    try {
      await changed(await change('DELETE', b.id, other.id));
      toast('Link removed.', { name: 'Undo', run: async () => { try { await changed(await change('PUT', b.id, other.id)); } catch (error) { problem(error); } } });
    } catch (error) { problem(error); }
  });
  // The other sheet opens once the entry of this one is out of the history.
  const open = (other) => { addEventListener('popstate', () => app.openBooking(other.id), { once: true }); leave(); };
  return h('section', { class: 'linked' }, h('h3', null, b.links.length > 1 ? 'Linked transactions' : 'Linked transaction'),
    h('ul', null, b.links.map((other) => h('li', null, row({ ...other, linked: null }, true, () => open(other)),
      h('button', { class: 'icon', 'aria-label': `Remove link to ${other.payee}`, title: 'Remove link', onclick: () => separate(other) }, glyph(icons.close))))));
}

/** Choose the transaction that belongs to `b`: likely ones first, or search. */
export function linkTo(b, changed) {
  const taken = new Set([b.id, ...(b.links || []).map((one) => one.id)]);
  const title = h('h3', null, 'Suggested'); const list = h('ul'); const none = h('p', { class: 'quiet', hidden: true });
  let likely = []; let timer; let control = new AbortController();
  const choose = once(async (other) => {
    try { const now = await change('PUT', b.id, other.id); dialog.close(); toast(`Linked to ${other.payee}.`); await changed(now); } catch (error) { problem(error); }
  });
  const show = (found, typed) => {
    const shown = found.filter((one) => !taken.has(one.id) && one.kind !== 'opening');
    title.textContent = typed ? 'Results' : 'Suggested'; title.hidden = !shown.length;
    none.hidden = Boolean(shown.length); none.textContent = typed ? 'No transactions found.' : 'Search for the transaction that belongs to this one.';
    list.replaceChildren(...shown.map((one) => h('li', null, row(one, true, () => choose(one)))));
  };
  const search = async () => {
    const typed = input.value.trim(); control.abort(); control = new AbortController();
    if (!typed) { show(likely); return; }
    try {
      const data = await call(`/bookings?q=${encodeURIComponent(typed)}&limit=30`, { signal: control.signal });
      if (input.value.trim() === typed) show(data.bookings, typed);
    } catch (error) { if (error.name !== 'AbortError') problem(error); }
  };
  const input = h('input', { type: 'search', placeholder: 'Name, amount or date', 'aria-label': 'Search transactions', autocomplete: 'off', spellcheck: 'false', oninput: () => { clearTimeout(timer); timer = setTimeout(search, 150); } });
  const dialog = sheet('Link transaction', h('div', { class: 'find' }, h('span', { art: icons.search }), input), h('div', { class: 'found' }, title, none, list));
  dialog.classList.add('linkable'); dialog.addEventListener('close', () => { clearTimeout(timer); control.abort(); });
  title.hidden = true;
  call(`/bookings/${encodeURIComponent(b.id)}/links`).then((data) => { likely = data.bookings; if (!input.value.trim()) show(likely); })
    .catch((error) => { if (error instanceof Away) show([]); else problem(error); });
}
