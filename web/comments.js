// What people say about a transaction.
import { icons } from './art.js';
import { icon } from './icon.js';
import { call, dayNear, h } from './lib.js';
import { app, glyph, once, problem, toast } from './ui.js';

const pad = (n) => String(n).padStart(2, '0');
const when = (seconds) => {
  const at = new Date(seconds * 1000); const day = `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`;
  return `${new Date().toDateString() === at.toDateString() ? 'Today' : dayNear(day)}, ${at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
};

/** The comments of `booking` with a field for another one. `changed` hears of the booking after every change. */
export function remarks(booking, changed) {
  const path = `/bookings/${encodeURIComponent(booking.id)}/comments`; let list = booking.comments || []; let editing = null;
  const act = async (method, number, body) => {
    try {
      const now = await call(number ? `${path}/${number}` : path, { method, body }); list = now.comments; editing = null; show();
      await changed(now); return true;
    } catch (error) { problem(error); return false; }
  };
  /** A field that grows with its text. Ctrl and Enter send it. */
  const writer = (value, name, label, send, cancel) => {
    const go = h('button', { class: 'go', disabled: true }, label);
    const fit = () => { text.style.setProperty('height', 'auto'); text.style.setProperty('height', `${text.scrollHeight + 3}px`); };
    const text = h('textarea', { rows: 1, maxlength: 2000, 'aria-label': name, placeholder: name, value, oninput: () => { go.disabled = !text.value.trim() || text.value.trim() === value; form.classList.toggle('busy', Boolean(text.value.trim())); fit(); },
      onkeydown: (event) => { if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); form.requestSubmit(go); } } });
    const form = h('form', { class: `writer${value ? ' busy' : ''}`, onsubmit: (event) => { event.preventDefault(); if (!go.disabled) send(text.value.trim()); } }, text,
      h('div', { class: 'buttons' }, go, cancel && h('button', { type: 'button', class: 'plain', onclick: cancel }, 'Cancel')));
    form.start = () => { fit(); text.focus(); text.setSelectionRange(text.value.length, text.value.length); };
    form.clear = () => { text.value = ''; text.dispatchEvent(new Event('input')); };
    return form;
  };
  const add = writer('', 'Add a comment', 'Comment', once(async (text) => { if (await act('POST', null, { text })) add.clear(); }));
  const remove = once(async (c) => {
    if (await act('DELETE', c.id)) toast('Comment deleted.', { name: 'Undo', run: () => act('POST', null, { text: c.text, at: c.at }) });
  });
  const lines = h('ul'); const title = h('h3', null, 'Comments');
  const show = () => {
    title.classList.toggle('hidden', !list.length); let form;
    lines.replaceChildren(...list.map((c) => h('li', null, icon(c.by, null, 'little round'),
      h('div', null, h('p', { class: 'small quiet' }, h('strong', null, c.by), ` ${when(c.at)}${c.edited ? ', edited' : ''}`),
        editing === c.id ? form = writer(c.text, 'Comment', 'Save', once((text) => act('PUT', c.id, { text })), () => { editing = null; show(); }) : h('p', { class: 'says' }, c.text)),
      c.author === app.author && editing !== c.id && h('span', { class: 'deeds' },
        h('button', { class: 'icon', 'aria-label': 'Edit comment', title: 'Edit', onclick: () => { editing = c.id; show(); } }, glyph(icons.edit)),
        h('button', { class: 'icon', 'aria-label': 'Delete comment', title: 'Delete', onclick: () => remove(c) }, glyph(icons.bin))))));
    form?.start();
  };
  show();
  return { node: h('section', { class: 'remarks' }, title, lines, add) };
}
