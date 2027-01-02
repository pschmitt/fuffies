import { icons } from './art.js';
import { pictureField } from './contacts.js';
import { icon, setMe } from './icon.js';
import { Away, call, count, euros, h, local } from './lib.js';
import { choose, copied, possible, wanted } from './offline.js';
import { app, attempt, entry, field, figureField, once, problem, segments, sheet, toast, toggle } from './ui.js';
import { categoryOption, select } from './select.js';

export const look = () => { document.documentElement.dataset.look = localStorage.getItem('look') || ''; };
const when = (seconds) => new Date(seconds * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });

/** Tokens for other programs. */
function openAccess(tokens, changed) {
  const list = h('ul', { class: 'accounts' });
  const line = (t) => {
    const item = h('li', null, h('span', null, t.name), h('button', { class: 'more', onclick: async () => {
      if (!confirm(`Delete ${t.name}? Anything that uses this token will lose access.`)) return;
      if (await attempt(() => call(`/tokens/${t.id}`, { method: 'DELETE' }), 'Token deleted.')) { item.remove(); tokens.splice(tokens.findIndex((one) => one.id === t.id), 1); changed(); }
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
    tokens.splice(0, tokens.length, ...await call('/tokens')); list.replaceChildren(...tokens.map(line)); changed();
  }));
  sheet('API access',
    h('p', { class: 'small quiet' }, 'Create a token to use the API from scripts and other apps. ', h('a', { href: '/api/v1/openapi.json', target: '_blank' }, 'API documentation')),
    list,
    h('form', { onsubmit: (event) => { event.preventDefault(); make(); } }, field('Token name', name), toggle('Allow changes', writes, 'Without this, the token can only read.'), h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Create token'))),
    fresh);
}

/** One rule: another category, or none. `rule.payees` are all the names of one contact. */
function openRule(rule, categories, done) {
  const category = select({ id: 'category' }, categories[rule.kind].filter((c) => c.id !== 'Uncategorized').map(categoryOption), rule.category);
  const put = async (category) => { for (const payee of rule.payees) await call('/rules', { method: category ? 'PUT' : 'DELETE', body: { kind: rule.kind, payee, category } }); };
  const change = once(async (category, said) => {
    if (!await attempt(() => put(category))) return;
    dialog.close(); done(); app.route();
    toast(said, { name: 'Undo', run: async () => { if (await attempt(() => put(rule.category), 'Restored.')) { done(); app.route(); } } });
  });
  const dialog = sheet('Edit rule',
    h('p', { class: 'via' }, icon(rule.name, rule.icon), h('strong', null, rule.name)),
    h('form', { onsubmit: (event) => { event.preventDefault(); if (category.value === rule.category) dialog.close(); else change(category.value, 'Rule saved.'); } },
      field('Category', select, rule.count ? `Used for ${count(rule.count, 'transaction')} so far and for all new ones. Categories you chose for a single transaction stay.` : 'No transactions use this rule at the moment.'),
      rule.count > 0 && h('div', { class: 'buttons' }, h('a', { class: 'more', href: rule.contact ? `/bookings?contact=${rule.contact}` : `/bookings?q=${encodeURIComponent(rule.payees[0])}` }, 'View transactions')),
      h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'), h('button', { type: 'button', class: 'plain', onclick: () => change(null, `Rule for ${rule.name} deleted.`) }, 'Delete rule'))));
}

/** Names of the same contact with the same category are one rule to people. */
function together(rules) {
  const found = new Map();
  rules.forEach((r) => {
    const own = [r.kind, r.contact || r.payee, r.category].join('|'); const one = found.get(own);
    if (one) { one.payees.push(r.payee); one.count += r.count; } else found.set(own, { ...r, payees: [r.payee] });
  });
  return [...found.values()].sort((a, b) => a.name.localeCompare(b.name));
}

function openRules(rules, categories, changed) {
  const list = h('ul', { class: 'menu' }); const none = h('p', { class: 'quiet' }, 'No rules yet. Open a transaction, turn on “Use for all” and choose a category.');
  const show = () => {
    none.hidden = rules.length > 0; list.hidden = !rules.length;
    list.replaceChildren(...rules.map((r) => h('li', null, h('button', { type: 'button', onclick: () => openRule(r, categories, renew) },
      icon(r.name, r.icon), h('span', { class: 'what' }, r.name, h('span', { class: 'small quiet' }, `${r.categoryName}, ${count(r.count, 'transaction')}`)), h('span', { class: 'glyph last', art: icons.next })))));
  };
  const renew = async () => { try { rules = together((await call('/settings')).rules); show(); changed(rules); } catch (error) { problem(error); } };
  show();
  sheet('Category rules', h('p', { class: 'small quiet' }, 'A rule gives all transactions with a name the same category.'), none, list);
}

function openBudget(value, done) {
  const amount = figureField({ id: 'amount', min: 1, placeholder: 'This month’s income', value });
  const store = once(async (allowance) => {
    if (await attempt(() => call('/settings', { method: 'PATCH', body: { allowance } }))) { dialog.close(); toast('Saved.'); done(allowance); app.route(); }
  });
  const dialog = sheet('Monthly budget', h('form', { onsubmit: (event) => { event.preventDefault(); store(amount.figure()); } },
    field('Amount (€)', amount, 'Leave empty to use this month’s income, or your usual income until it arrives.'),
    h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Save'))));
}

/** What belongs to the device and works without the server. */
const device = () => [
  segments('Theme', [['', 'System', icons.screen], ['light', 'Light', icons.sun], ['dark', 'Dark', icons.moon]], localStorage.getItem('look') || '', (value) => { localStorage.setItem('look', value); look(); }),
  possible && toggle('Save data on this device for offline use', h('input', { type: 'checkbox', checked: wanted(), onchange: (event) => choose(event.target.checked) }),
    copied() && `Last saved ${copied().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`),
];

export async function openSettings(categories = () => call('/categories')) {
  let data; let me; let tokens; let names;
  try { [data, me, tokens, names] = await Promise.all([call('/settings'), call('/me'), call('/tokens'), categories()]); } catch (error) {
    if (!(error instanceof Away)) { problem(error); return; }
    sheet('Settings', h('p', { class: 'quiet' }, 'You are offline. Only the settings of this device are available.'), ...device());
    return;
  }
  const picture = pictureField(me.name, me.icon, Boolean(me.icon), 'huge round', async () => {
    if (await attempt(() => picture.save('/me/picture'), 'Saved.')) app.portrait();
  });
  let rules = together(data.rules);
  const menu = h('ul', { class: 'menu' });
  const show = () => menu.replaceChildren(
    entry(icons.wallet, 'Monthly budget', { now: data.allowance ? euros(data.allowance) : 'Your income', run: () => openBudget(data.allowance, (value) => { data.allowance = value; show(); }) }),
    entry(icons.sources, 'Data sources', { now: app.needs ? count(app.needs, 'needs', 'need') + ' attention' : 'Banks, files, email', href: '/sources', run: () => dialog.close() }),
    entry(icons.people, 'Contacts and icons', { href: '/contacts', run: () => dialog.close() }),
    entry(icons.tag, 'Category rules', { now: String(rules.length), run: () => openRules(rules, names, (now) => { rules = now; show(); }) }),
    entry(icons.key, 'API access', { now: count(tokens.length, 'token'), run: () => openAccess(tokens, show) }));
  show();
  const dialog = sheet('Settings',
    h('div', { class: 'me' }, picture.node, h('strong', null, me.name)),
    menu,
    ...device(),
    !me.ingress && h('ul', { class: 'menu' }, entry(icons.out, 'Sign out', { last: null, run: async () => {
      setMe(null);
      try { await call('/logout', { method: 'POST' }); } catch { /* signed out already */ }
      await local.forget?.(true);
      await self.caches?.delete('shared');
      dialog.close(); app.door();
    } })),
    h('p', { class: 'small quiet version' }, `Version ${me.version}`));
}
