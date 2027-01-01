import { icons } from './art.js';
import { pictureField } from './contacts.js';
import { setMe } from './icon.js';
import { Away, call, count, h, local } from './lib.js';
import { choose, copied, possible, wanted } from './offline.js';
import { app, attempt, field, figureField, glyph, once, problem, sheet, toast } from './ui.js';

export const look = () => { document.documentElement.dataset.look = localStorage.getItem('look') || ''; };
const when = (seconds) => new Date(seconds * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });

function access(tokens) {
  const list = h('ul', { class: 'accounts' });
  const line = (t) => {
    const item = h('li', null, h('span', null, t.name), h('button', { class: 'more', onclick: async () => {
      if (!confirm(`Delete ${t.name}? Anything that uses this token will lose access.`)) return;
      if (await attempt(() => call(`/tokens/${t.id}`, { method: 'DELETE' }), 'Token deleted.')) item.remove();
    } }, 'Delete'), h('span', { class: 'small quiet' }, `${t.writes ? 'Read and write' : 'Read only'}, ${t.used ? `last used ${when(t.used)}` : 'never used'}`));
    return item;
  };
  list.append(...tokens.map(line));
  const name = h('input', { id: 'token', required: true, maxlength: 60, placeholder: 'For example Home Assistant' });
  const writes = h('input', { type: 'checkbox' });
  const fresh = h('div');
  const make = once(() => attempt(async () => {
    const made = await call('/tokens', { method: 'POST', body: { name: name.value, writes: writes.checked } });
    const shown = h('input', { id: 'shown', readonly: true, value: made.token, onfocus: (e) => e.target.select() });
    fresh.replaceChildren(field('Your new token', shown, 'Copy it now. You won’t be able to see it again.'),
      h('button', { type: 'button', class: 'plain', onclick: () => attempt(() => navigator.clipboard.writeText(made.token), 'Copied.') }, 'Copy'));
    name.value = '';
    shown.focus(); fresh.scrollIntoView({ block: 'nearest' });
    list.replaceChildren(...(await call('/tokens')).map(line));
  }));
  return h('details', null, h('summary', null, glyph(icons.key), 'API access'),
    h('p', { class: 'small quiet' }, 'Create a token to use the API from scripts and other apps. ', h('a', { href: '/api/v1/openapi.json', target: '_blank' }, 'API documentation')),
    list,
    h('form', { onsubmit: (event) => { event.preventDefault(); make(); } }, field('Token name', name), h('label', { class: 'switch' }, writes, 'Allow changes'), h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Create token'))),
    fresh);
}
/** What belongs to the device and works without the server. */
const device = () => [
  field('Theme', h('select', { id: 'look', onchange: (event) => { localStorage.setItem('look', event.target.value); look(); } },
    [['', 'System'], ['light', 'Light'], ['dark', 'Dark']].map(([value, name]) => h('option', { value, selected: (localStorage.getItem('look') || '') === value }, name)))),
  possible && h('label', { class: 'switch' }, h('input', { type: 'checkbox', checked: wanted(), onchange: (event) => choose(event.target.checked) }),
    h('span', null, 'Save data on this device for offline use', copied() && h('span', { class: 'small quiet' }, ` Last saved ${copied().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.`))),
];

export async function openSettings(categories = () => call('/categories')) {
  let data; let me; let tokens; let names;
  try { [data, me, tokens, names] = await Promise.all([call('/settings'), call('/me'), call('/tokens'), categories()]); } catch (error) {
    if (!(error instanceof Away)) { problem(error); return; }
    sheet('Settings', h('p', { class: 'quiet' }, 'You are offline. Only the settings of this device are available.'), ...device());
    return;
  }
  names = Object.fromEntries([...names.expense, ...names.income].map((c) => [c.id, c.name]));
  const amount = figureField({ id: 'amount', min: 1, placeholder: 'This month’s income', value: data.allowance });
  const store = once(async (allowance) => {
    if (await attempt(() => call('/settings', { method: 'PATCH', body: { allowance } }))) { dialog.close(); toast('Saved.'); app.route(); }
  });
  const picture = pictureField(me.name, me.icon, Boolean(me.icon), 'big round', async () => {
    if (await attempt(() => picture.save('/me/picture'), 'Saved.')) app.portrait();
  });
  const dialog = sheet('Settings',
    picture.node,
    h('div', { class: 'buttons' }, h('a', { class: 'more', href: '/contacts', onclick: () => dialog.close() }, glyph(icons.people), 'Manage contacts and icons')),
    h('form', { onsubmit: (event) => { event.preventDefault(); store(amount.figure()); } },
      field('Monthly budget (€)', amount, 'Leave empty to use this month’s income, or your usual income until it arrives.'),
      h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'))),
    ...device(),
    data.rules.length > 0 && h('details', null, h('summary', null, glyph(icons.tag), count(data.rules.length, 'category rule')),
      h('ul', { class: 'accounts' }, data.rules.map((rule) => {
        const item = h('li', null, h('span', null, rule.name), h('button', { class: 'more', onclick: async () => {
          if (!await attempt(() => call('/rules', { method: 'DELETE', body: rule }))) return;
          item.hidden = true; app.route();
          toast(`Rule for ${rule.name} deleted.`, { name: 'Undo', run: async () => {
            if (await attempt(() => call('/rules', { method: 'PUT', body: rule }), 'Restored.')) { item.hidden = false; app.route(); }
          } });
        } }, 'Delete'), h('span', { class: 'small quiet' }, names[rule.category] || rule.category));
        return item;
      }))),
    access(tokens),
    !me.ingress && h('div', { class: 'buttons' }, h('button', { class: 'plain', onclick: async () => {
      setMe(null);
      try { await call('/logout', { method: 'POST' }); } catch { /* signed out already */ }
      await local.forget?.(true);
      await self.caches?.delete('shared');
      dialog.close(); app.door();
    } }, glyph(icons.out), 'Sign out')),
    h('p', { class: 'small quiet' }, `Signed in as ${me.name}. Version ${me.version}.`));
}
