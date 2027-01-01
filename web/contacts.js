// Who is on the other side of a booking, and how accounts are called: names, logos, pictures.
import { icons } from './art.js';
import { call, count, dayFull, h, number } from './lib.js';
import { icon } from './icon.js';
import { app, attempt, field, problem, sheet, toast, toggle } from './ui.js';

const KINDS = [['company', 'Business'], ['person', 'Person'], ['own', 'You']];
const MATCHES = [['name', 'Name'], ['text', 'Name contains'], ['iban', 'IBAN']];
const HINTS = { name: 'Name as shown by the bank', text: 'One or more words', iban: 'IBAN' };
const LARGEST = 10 * 1024 * 1024;

export async function sendPicture(path, file) {
  await call(path, file ? { method: 'PUT', file } : { method: 'DELETE' });
}

/** A picture with a pen: a tap chooses one, or offers to remove the one that is there. Nothing is sent before `save`; `changed` runs after every choice. */
export function pictureField(name, src, uploaded, kind = 'huge', changed = () => {}) {
  let file; // undefined: as it is, null: removed
  let has = uploaded;
  const spot = h('span', { class: 'spot' }, icon(name, src, kind));
  const input = h('input', { type: 'file', id: 'picture', accept: 'image/png,image/jpeg,image/webp', class: 'hidden', tabindex: -1, 'aria-hidden': 'true', onchange: () => {
    const [chosen] = input.files;
    if (!chosen) return;
    if (chosen.size > LARGEST) { toast('The image must be smaller than 10 MB.'); return; }
    file = chosen; has = true;
    const reader = new FileReader(); // the page may show data: but no blob:
    reader.onload = () => spot.replaceChildren(icon(name, reader.result, kind));
    reader.readAsDataURL(chosen);
    open(false); changed();
  } });
  const choices = h('div', { class: 'buttons' },
    h('button', { type: 'button', class: 'chip', onclick: () => input.click() }, 'Choose image'),
    h('button', { type: 'button', class: 'chip', onclick: () => {
      file = uploaded ? null : undefined; input.value = ''; has = false;
      spot.replaceChildren(icon(name, uploaded ? null : src, kind));
      open(false); pen.focus(); changed();
    } }, 'Remove'));
  const pen = h('button', { type: 'button', class: 'avatar', 'aria-label': 'Change picture', onclick: () => (has ? open(choices.hidden) : input.click()) }, spot, h('span', { class: 'pen', art: icons.edit }));
  const open = (on) => { choices.hidden = !on; pen.setAttribute('aria-expanded', String(on)); };
  open(false);
  return {
    node: h('div', { class: 'portrait' }, pen, input, choices),
    save: async (path) => { if (file !== undefined) await sendPicture(path, file); },
  };
}

function logoField(logo, { logos, search }) {
  const input = h('input', { id: 'logo', autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false', placeholder: 'example.com', value: logo === 'none' ? '' : logo });
  const none = h('input', { type: 'checkbox', checked: logo === 'none', onchange: () => { input.disabled = none.checked; } });
  input.disabled = none.checked;
  return {
    nodes: [field('Website (for the logo)', input, search ? 'Leave empty to find the logo by name.' : logos ? 'Finding logos by name is not set up on this server.' : 'Logos are not set up on this server. You can choose an image instead.'),
      toggle('Don’t show a logo', none)],
    read: () => (none.checked ? 'none' : input.value),
  };
}

// --- one contact -----------------------------------------------------------

/** `contact` without an id is a new one. */
export function openContact(contact, data, done = () => app.refresh(null, true)) {
  const name = h('input', { id: 'name', required: true, maxlength: 80, autocomplete: 'off', value: contact.name || '' });
  const kind = h('select', { id: 'kind' }, KINDS.map(([value, title]) => h('option', { value, selected: value === contact.kind }, title)));
  const picture = pictureField(contact.name || '?', contact.icon, contact.picture);
  const logo = logoField(contact.logo || '', data);
  const list = h('ul', { class: 'matches' });
  const said = h('p', { class: 'small quiet', role: 'status' });
  const read = () => [...list.children].map((line) => ({ kind: line.querySelector('select').value, value: line.querySelector('input').value.trim() })).filter((m) => m.value);
  let timer; let asked = 0;
  const look = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      asked += 1; const mine = asked;
      if (!read().length) { said.textContent = 'Add at least one rule to assign transactions to this contact.'; return; }
      let text;
      try {
        const hits = await call('/contacts/preview', { method: 'POST', body: { matches: read(), id: contact.id } });
        const more = hits.allNames - hits.names.length;
        text = hits.bookings ? `${count(hits.bookings, 'transaction')}: ${hits.names.join(', ')}${more > 0 ? ` and ${count(more, 'other name')}` : ''}.` : 'No matching transactions.';
        if (hits.takenFrom.length) text += ` This removes a rule from ${hits.takenFrom.join(' and ')}.`;
      } catch (error) { text = error.message; }
      if (mine === asked) said.textContent = text;
    }, 250);
  };
  const line = (match, focus) => {
    const value = h('input', { 'aria-label': 'Value', autocomplete: 'off', spellcheck: 'false', placeholder: HINTS[match.kind], value: match.value, oninput: look });
    const how = h('select', { 'aria-label': 'Match by', onchange: () => { value.placeholder = HINTS[how.value]; look(); } }, MATCHES.map(([id, title]) => h('option', { value: id, selected: id === match.kind }, title)));
    const item = h('li', null, how, value, h('button', { type: 'button', class: 'more', 'aria-label': `Remove rule ${match.value}`, onclick: () => { item.remove(); look(); } }, 'Remove'));
    list.append(item);
    if (focus) value.focus();
  };
  (contact.matches || []).forEach((match) => line(match));
  const dialog = sheet(contact.id ? 'Contact' : 'New contact', h('form', {
    onsubmit: async (event) => {
      event.preventDefault();
      let id = contact.id;
      const body = { name: name.value, kind: kind.value, logo: logo.read(), matches: read() };
      if (!await attempt(async () => {
        const answer = await call(id ? `/contacts/${id}` : '/contacts', { method: id ? 'PUT' : 'POST', body });
        id = contact.id = answer.id; // a second try after a refused picture changes this one
        await picture.save(`/contacts/${id}/picture`);
      })) return;
      dialog.close(); toast('Saved.'); done();
    },
  }, picture.node, field('Name', name), field('Type', kind),
  h('div', { class: 'field' }, h('span', null, 'Assign transactions by'), list,
    h('div', null, h('button', { type: 'button', class: 'more', onclick: () => line({ kind: 'text', value: '' }, true) }, 'Add rule')), said),
  ...logo.nodes,
  h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'),
    contact.id && h('button', { type: 'button', class: 'plain', onclick: async () => {
      if (!confirm(`Delete ${contact.name}? The transactions are kept and show the name from the bank again.`)) return;
      if (await attempt(() => call(`/contacts/${contact.id}`, { method: 'DELETE' }), 'Deleted.')) { dialog.close(); done(); }
    } }, 'Delete'),
    contact.id && contact.bookings > 0 && h('a', { class: 'plain', href: `/bookings?contact=${contact.id}`, onclick: () => dialog.close() }, 'View transactions'))));
  look();
}

/** From a booking: its contact, or a choice between a new one and one that is there. */
export async function contactOf(booking) {
  let data;
  try { data = await call('/contacts'); } catch (error) { problem(error); return; }
  const known = data.contacts.find((c) => c.id === booking.contact);
  if (known) { openContact(known, data); return; }
  const matches = [booking.iban && { kind: 'iban', value: booking.iban }, booking.bankName && { kind: 'name', value: booking.bankName }].filter(Boolean);
  const fresh = () => openContact({ name: booking.payee, kind: booking.maybePerson ? 'person' : 'company', icon: booking.icon, matches }, data);
  if (!data.contacts.length) { fresh(); return; }
  const list = h('ul', { class: 'lines' });
  const show = (text) => list.replaceChildren(...data.contacts.filter((c) => c.name.toLowerCase().includes(text.toLowerCase())).slice(0, 30)
    .map((c) => h('li', null, h('button', { onclick: () => { dialog.close(); openContact({ ...c, matches: [...c.matches, ...matches] }, data); } },
      icon(c.name, c.icon), h('span', { class: 'who' }, c.name), h('span', { class: 'small quiet' }, count(c.bookings, 'transaction'))))));
  const dialog = sheet(booking.payee,
    h('div', { class: 'buttons' }, h('button', { class: 'go', onclick: () => { dialog.close(); fresh(); } }, 'Create contact')),
    field('Or add to an existing contact', h('input', { id: 'which', type: 'search', autocomplete: 'off', placeholder: 'Search contacts', oninput: (event) => show(event.target.value.trim()) })), list);
  show('');
}

// --- one account -----------------------------------------------------------

function openAccount(account, data) {
  const name = h('input', { id: 'name', maxlength: 80, autocomplete: 'off', placeholder: account.bank === account.name ? account.bank : `${account.bank} ${account.name}`, value: account.given || '' });
  const picture = pictureField(account.title, account.icon, account.picture);
  const logo = logoField(account.logo, data);
  const path = `/accounts/${encodeURIComponent(account.id)}`;
  const dialog = sheet(account.title, h('form', {
    onsubmit: async (event) => {
      event.preventDefault();
      if (!await attempt(async () => {
        await call(path, { method: 'PUT', body: { name: name.value, logo: logo.read() } });
        await picture.save(`${path}/picture`);
      })) return;
      dialog.close(); toast('Saved.'); app.route();
    },
  }, picture.node, field('Name', name, 'Leave empty to use the name from the ledger.'), ...logo.nodes,
  h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'))));
}

// --- the page --------------------------------------------------------------

const about = (c) => c.matches.map((m) => m.value).slice(0, 3).join(', ') || 'No rules yet';

function people(data) {
  const list = h('div');
  const show = (text) => {
    const words = text.toLowerCase().split(/\s+/).filter(Boolean);
    const some = data.contacts.filter((c) => { const all = `${c.name} ${c.matches.map((m) => m.value).join(' ')}`.toLowerCase(); return words.every((w) => all.includes(w)); });
    list.replaceChildren(...(some.length ? some.map((c) => h('button', { class: 'row', onclick: () => openContact(c, data) },
      icon(c.name, c.icon), h('span', { class: 'who' }, c.name), h('span', { class: 'sum' }, number(c.bookings)),
      h('span', { class: 'what' }, about(c), c.last && `, last on ${dayFull(c.last)}`)))
      : [h('p', { class: 'empty' }, data.contacts.length ? 'No matching contacts.' : 'No contacts yet. Add one here, or open a transaction and choose “Create contact”. Its name and logo are then used everywhere.')]));
  };
  show('');
  const decide = (name, kind) => attempt(() => call('/contacts', { method: 'POST', body: { name, kind, matches: [{ kind: 'name', value: name }] } }), 'Contact created.').then((ok) => ok && app.route());
  return [
    data.contacts.length > 5 && h('div', { class: 'find' }, h('input', { type: 'search', class: 'bare', placeholder: 'Search by name or IBAN', 'aria-label': 'Search contacts', autocomplete: 'off', oninput: (event) => show(event.target.value) })),
    h('section', null, list),
    data.unsure.length > 0 && h('section', null, h('details', null, h('summary', null, `${count(data.unsure.length, 'name')} skipped by the logo search`),
      h('p', { class: 'small quiet' }, 'These may be people, so their names are not sent to the logo service. Choose a type to create a contact.'),
      h('ul', { class: 'accounts' }, data.unsure.map((u) => h('li', null, h('span', { class: 'cut' }, u.name),
        h('span', { class: 'tools' }, h('button', { class: 'more', onclick: () => decide(u.name, 'company') }, 'Business'), h('button', { class: 'more', onclick: () => decide(u.name, 'person') }, 'Person')),
        h('span', { class: 'small quiet' }, count(u.bookings, 'transaction'))))))),
  ].filter(Boolean);
}

function accountList(accounts, data) {
  const line = (a) => h('li', null, h('button', { onclick: () => openAccount(a, data) }, icon(a.title, a.icon), h('span', { class: 'who' }, a.title),
    h('span', { class: 'small quiet' }, a.given ? `${a.bank} ${a.bank === a.name ? '' : a.name}`.trim() : a.shared ? 'Shared account' : 'Name from the ledger')));
  const open = accounts.filter((a) => !a.closed); const old = accounts.filter((a) => a.closed);
  return [h('section', null, h('ul', { class: 'lines' }, open.map(line)),
    old.length > 0 && h('details', null, h('summary', null, count(old.length, 'closed account')), h('ul', { class: 'lines' }, old.map(line))))];
}

export async function contactsView(main, params, current) {
  const accounts = params.get('show') === 'accounts';
  const [data, own] = await Promise.all([call('/contacts'), accounts ? call('/accounts') : []]);
  if (!current()) return;
  const tab = (title, href, on) => h('button', { class: 'chip', 'aria-pressed': String(on), onclick: () => app.go(href, true) }, title);
  main.replaceChildren(
    h('div', { class: 'page-top' }, h('h1', null, 'Contacts'),
      !accounts && h('button', { class: 'go', onclick: () => openContact({ matches: [{ kind: 'name', value: '' }] }, data) }, 'Add contact')),
    h('div', { class: 'chips' }, tab('People and businesses', '/contacts', !accounts), tab('Accounts', '/contacts?show=accounts', accounts)),
    ...(accounts ? accountList(own, data) : people(data)));
}
