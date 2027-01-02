// Where the bookings come from: bank connections, wallets, folders and files.
import { icons } from './art.js';
import { icon } from './icon.js';
import { Away, BASE, busy, call, cents, count, dayFull, dayShort, h, number } from './lib.js';
import { app, attempt, field, glyph, problem, sheet, toast } from './ui.js';
import { accountOption, option, pairs, select } from './select.js';

// What stands for a kind of source until its logo is there.
const DRAWN = {
  files: icons.upload, folder: icons.folder, mail: icons.mail, bichon: icons.archive, bills: icons.receipt, prices: icons.wealth, homeassistant: icons.house,
  fints: icons.bank, enablebanking: icons.bank, woob: icons.bank, browser: icons.globe, bitcoin: icons.wallet, monero: icons.wallet, coinbase: icons.wallet,
};
const FILED = { files: 'files', folder: 'files', mail: 'files', bichon: 'files', bills: 'files', prices: 'prices' };
const face = (kind, name, src, size) => icon(name, src, size, DRAWN[kind] || icons.sources);

const ago = (seconds) => {
  const minutes = Math.round((Date.now() / 1000 - seconds) / 60);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${count(minutes, 'minute')} ago`;
  if (minutes < 48 * 60) return `${count(Math.round(minutes / 60), 'hour')} ago`;
  return `${count(Math.round(minutes / 1440), 'day')} ago`;
};

// --- files -----------------------------------------------------------------

export async function send(files) {
  let good = 0;
  for (const file of files) {
    try {
      const response = await busy(fetch(`${BASE}/api/v1/uploads?name=${encodeURIComponent(file.name)}`, { method: 'POST', body: file }));
      if (response.status === 401) { app.door(); return; }
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || 'Upload failed.');
      good += 1;
    } catch (error) { toast(`${file.name}: ${error.message}`); }
  }
  if (good) toast(good === 1 ? 'File uploaded. Importing now.' : `${good} files uploaded. Importing now.`);
}

/** Files another app shared with Fuffies: the service worker kept them for us. */
export async function takeShared() {
  const cache = await self.caches?.open('shared');
  if (!cache) return;
  const files = [];
  for (const key of await cache.keys()) {
    const blob = await (await cache.match(key)).blob();
    files.push(new File([blob], new URL(key.url).searchParams.get('name') || 'shared.pdf'));
    await cache.delete(key);
  }
  if (files.length) await send(files);
}

function drop(uploads, again) {
  const input = h('input', { type: 'file', id: 'files', multiple: true, accept: '.pdf,.csv,.xml,.sta,.mt940,.txt,.ofx,.qif,.zip', onchange: async () => { await send(input.files); again(); } });
  const zone = h('label', { class: 'dropzone', for: 'files',
    ondragover: (event) => { event.preventDefault(); zone.classList.add('over'); },
    ondragleave: () => zone.classList.remove('over'),
    ondrop: async (event) => { event.preventDefault(); zone.classList.remove('over'); await send(event.dataTransfer.files); again(); },
  }, h('span', { class: 'glyph large', art: icons.upload }), h('strong', null, 'Upload bank statements'), h('span', { class: 'small quiet' }, 'PDF, CSV, CAMT, MT940, OFX, QIF or ZIP. Transactions you already have are not added twice.'), input);
  const said = { waiting: [icons.clock, 'importing'], done: [icons.check, 'imported', 'fine'], failed: [icons.alert, 'failed'] };
  return h('section', null, zone, uploads.files.length > 0 && h('ul', { class: 'accounts' }, uploads.files.slice(0, 6).map((f) => h('li', null,
    h('span', { class: 'cut' }, glyph(icons.file), f.name), h('span', { class: f.state === 'failed' ? 'warn' : 'quiet' }, said[f.state] && glyph(said[f.state][0], said[f.state][2]), said[f.state]?.[1] || f.state),
    f.message && h('span', { class: 'small quiet' }, f.message)))));
}

// --- one source ------------------------------------------------------------

function values(kind, now = {}) {
  const inputs = kind.fields.map((f) => {
    const id = `f-${f.name}`;
    const old = now[f.name] ?? f.default;
    const more = { id, required: f.needed && !(f.kind === 'secret' && now.id) };
    if (f.choices.length) return [f, select(more, pairs(f.choices), old)];
    if (f.kind === 'lines' || (f.kind === 'secret' && f.hint.includes('BEGIN'))) return [f, h('textarea', { ...more, rows: 4, spellcheck: 'false', value: old })];
    return [f, h('input', { ...more, value: old, autocomplete: f.kind === 'secret' ? 'new-password' : 'off', spellcheck: 'false',
      type: { secret: 'password', number: 'number' }[f.kind] || 'text', placeholder: f.kind === 'secret' && now.id ? 'Unchanged' : null })];
  });
  return { nodes: inputs.map(([f, input]) => field(f.label, input, f.hint)), read: () => Object.fromEntries(inputs.map(([f, input]) => [f.name, input.value])) };
}

function form(kind, source, again) {
  const name = h('input', { id: 'name', maxlength: 60, placeholder: kind.title, value: source?.name || '' });
  const inputs = values(kind, source ? { ...source.config, id: source.id } : {});
  const dialog = sheet(source ? source.name : kind.title, h('p', { class: 'quiet' }, kind.about),
    h('form', { onsubmit: async (event) => {
      event.preventDefault();
      const body = { kind: kind.kind, name: name.value, config: inputs.read() };
      if (await attempt(() => call(source ? `/sources/${source.id}` : '/sources', { method: source ? 'PUT' : 'POST', body }))) { dialog.close(); toast('Saved. Updating now.'); again(); }
    } }, field('Name', name), ...inputs.nodes, h('div', { class: 'buttons' }, h('button', { class: 'go' }, source ? 'Save' : 'Connect'),
      source && h('button', { type: 'button', class: 'plain', onclick: () => {
        if (!confirm(`Delete ${source.name}? Transactions that only come from this source are deleted too.`)) return;
        attempt(() => call(`/sources/${source.id}`, { method: 'DELETE' }), 'Deleted.').then((ok) => { if (ok) { dialog.close(); again(); } });
      } }, 'Delete'))));
}

const choose = (kinds, again) => {
  const dialog = sheet('Add data source', h('ul', { class: 'lines kinds' }, kinds.map((kind) => h('li', null,
    h('button', { onclick: () => { dialog.close(); form(kind, null, again); } }, face(kind.kind, kind.title, kind.icon),
      h('span', { class: 'who' }, kind.title), h('span', { class: 'glyph', art: icons.next }), h('span', { class: 'small quiet' }, kind.about))))));
};

function question(source, again) {
  const ask = source.question;
  const answer = (text) => attempt(() => call(`/sources/${source.id}/answer`, { method: 'POST', body: { text } })).then(again);
  if (ask.kind === 'link') return h('div', { class: 'ask' }, h('p', null, ask.text), h('a', { class: 'go', href: ask.link }, 'Continue to your bank'));
  // The browser that waits at the bank, for whoever wants or has to do it there.
  const look = ask.link && h('a', { class: 'plain', href: ask.link, target: '_blank', rel: 'noreferrer' }, 'Open browser');
  if (ask.kind === 'code') {
    const code = h('input', { id: `code-${source.id}`, required: true, autocomplete: 'one-time-code' });
    return h('form', { class: 'ask', onsubmit: (event) => { event.preventDefault(); answer(code.value); } }, field(ask.text, code), h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Submit'), look));
  }
  return h('div', { class: 'ask' }, h('p', null, ask.text),
    h('div', { class: 'buttons' }, look, h('button', { class: 'go', onclick: () => answer('') }, ask.kind === 'first' ? 'Sign in now' : look ? 'Done' : 'I’ve approved it')));
}

/** What is chosen now, in words. The choice itself only opens on request, and nothing changes before a confirmation. */
function place(source, stream, accounts, again) {
  const others = accounts.filter((a) => !a.id.startsWith('wallet:'));
  const title = (id) => (id === '' ? 'Ignore' : id === stream.key ? 'Separate account' : others.find((a) => a.id === id)?.title || id);
  const put = (account, closed) => call(`/sources/${source.id}/account`, { method: 'PUT', body: { key: stream.key, account, closed: closed || null } });
  const save = async (account, closed) => {
    const before = [stream.account, stream.closed];
    if (!confirm(account === '' ? `Ignore ${stream.name}? Its transactions will no longer be shown.`
      : account === stream.key ? `Show ${stream.name} as a separate account?`
        : `Assign ${stream.name} to ${title(account)}? Its transactions will be added to that account.${closed ? ` Its balance will be zero from ${dayFull(closed)}.` : ''}`)) return;
    if (!await attempt(() => put(account, closed))) return;
    box.replaceChildren(...shown);
    toast(account === '' ? `${stream.name} is ignored.` : `${stream.name}: ${title(account)}.`, { name: 'Undo', run: () => attempt(() => put(...before), 'Undone.').then(again) });
    again();
  };
  const choose = () => {
    const which = select({ 'aria-label': `Account for ${stream.name}`, onchange: () => check() }, [
      stream.account === null && option('', 'Choose an account', icons.ask),
      stream.wallet
        ? [option(stream.key, 'Separate account', icons.wallet), ...others.filter((a) => a.invested || a.id === stream.account).map((a) => accountOption(a, `Part of ${a.title}`))]
        : [...others.map((a) => accountOption(a, a.shared ? `${a.title}, shared` : a.title)),
          stream.account && !others.some((a) => a.id === stream.account) && option(stream.account, stream.account, icons.bank),
          option('new', 'New account', icons.plus)],
      option('none', 'Ignore', icons.off)], stream.account === '' ? 'none' : stream.account ?? '');
    const button = h('button', { class: 'go', disabled: true }, 'Save');
    const now = which.value;
    const date = h('input', { type: 'date', value: stream.closed ?? '', max: new Date().toISOString().slice(0, 10), oninput: check });
    const ended = h('label', { class: 'small' }, 'Closed on (optional)', date);
    // The ledger knows when its own accounts were closed.
    const separate = () => which.value === 'new' || which.value && which.value !== 'none' && !others.find((a) => a.id === which.value)?.inLedger;
    function check() {
      ended.hidden = stream.wallet || !separate();
      button.disabled = !which.value || which.value === now && (ended.hidden || date.value === (stream.closed ?? ''));
    }
    check();
    box.replaceChildren(h('form', { class: 'choice', onsubmit: (event) => {
      event.preventDefault();
      const word = stream.name.normalize('NFD').replace(/[^A-Za-z0-9 ]/g, '').split(' ').filter(Boolean).map((w) => w[0].toUpperCase() + w.slice(1)).join('');
      save({ none: '', new: `Assets:${word || 'Bank'}:Account` }[which.value] ?? which.value, ended.hidden ? null : date.value);
    } }, which, ended, h('div', { class: 'buttons' }, button, h('button', { type: 'button', class: 'plain', onclick: () => { box.replaceChildren(...shown); box.querySelector('.more')?.focus(); } }, 'Cancel'))));
    which.focus();
  };
  const hint = stream.account === null && stream.suggest && others.find((a) => a.id === stream.suggest);
  const shown = [
    stream.account && stream.account !== stream.key && h('span', { class: 'small' }, `Assigned to ${title(stream.account)}`),
    hint && h('button', { class: 'more', onclick: () => save(hint.id) }, glyph(icons.check), `Use ${hint.title}`),
    h('button', { class: 'more', 'aria-label': `${stream.account === null ? 'Choose account' : 'Change account'} for ${stream.name}`, onclick: choose }, glyph(icons.edit), stream.account === null ? 'Choose account' : 'Change'),
  ].filter(Boolean);
  const box = h('span', { class: 'full place' }, shown);
  return box;
}

function verdict(stream) {
  if (stream.wallet) {
    const units = `${number(stream.balance)} ${stream.currency}`;
    return stream.account === '' ? `${units}. Ignored.` : stream.account === stream.key ? `${units}.` : `${units}, used instead of the amount in your ledger.`;
  }
  if (stream.account === null) return 'Choose an account to show these transactions.';
  if (stream.account === '') return 'Ignored. Its transactions are not shown.';
  const parts = [stream.provisional ? `${count(stream.provisional, 'transaction')} not in your ledger yet` : 'No new transactions'];
  if (stream.leftOut) parts.push(`${stream.leftOut} skipped because your ledger covers those days without them`);
  if (stream.difference === 0) parts.push('the balance matches the bank');
  return `${parts.join(', ')}.${stream.closed ? ` Closed on ${dayFull(stream.closed)}.` : ''}`;
}

/** The picture of the account it belongs to, else of the bank in its name. */
function look(stream, accounts) {
  const account = accounts.find((a) => a.id === stream.account);
  return icon(account?.title || stream.name, stream.account === '' ? null : account?.icon || stream.icon, '',
    stream.account === '' ? icons.off : stream.account === null && !stream.icon ? icons.ask : '');
}

// A long list, such as a folder with the files of many years: what is in use stays in sight, the rest folds up.
const FEW = 8;

function streams(source, accounts, again) {
  const line = (stream) => h('li', { class: stream.account === '' ? 'off' : null },
    look(stream, accounts),
    h('span', { class: 'who' }, stream.name),
    h('span', { class: 'sum' }, !stream.wallet && stream.balance !== null && (stream.currency === 'EUR' ? cents(stream.balance) : `${number(stream.balance)} ${stream.currency}`)),
    h('span', { class: 'small quiet full' }, verdict(stream), stream.balanceDay && ` Balance as of ${(stream.balanceDay.slice(0, 4) === String(new Date().getFullYear()) ? dayShort : dayFull)(stream.balanceDay)}.`),
    !!stream.difference && h('span', { class: 'small warn full' }, `The bank’s balance is ${cents(Math.abs(stream.difference))} ${stream.difference > 0 ? 'higher' : 'lower'} than the total of your transactions. Banks often update the balance first and list the transaction later.`),
    place(source, stream, accounts, again));
  const list = (some) => h('ul', { class: 'accounts' }, some.map(line));
  const all = [...source.streams].sort((a, b) => (b.last || '').localeCompare(a.last || ''));
  if (all.length <= FEW) return all.length ? [list(all)] : [];
  const recent = new Date(Date.now() - 366 * 864e5).toISOString().slice(0, 10);
  const asks = (s) => s.account === null && !s.wallet;
  const open = all.filter((s) => asks(s) && (s.last || '') < recent);
  const live = all.filter((s) => !open.includes(s) && s.account !== '' && (s.wallet || s.difference || s.provisional || (s.last || '') >= recent))
    .sort((a, b) => asks(b) - asks(a));
  const rest = all.filter((s) => !open.includes(s) && !live.includes(s));
  const folded = (title, some, ...more) => some.length > 0 && h('details', null, h('summary', null, title), ...more, list(some));
  const out = async () => {
    if (!confirm(`Ignore ${count(open.length, 'account')}? You can change this later.`)) return;
    const ok = await attempt(async () => { for (const s of open) await call(`/sources/${source.id}/account`, { method: 'PUT', body: { key: s.key, account: '' } }); return true; });
    if (ok) again();
  };
  return [live.length > 0 && list(live),
    open.length > 0 && folded(`${count(open.length, 'unassigned old account')}`, open,
      h('p', { class: 'small quiet' }, 'Assign them to an account to show their transactions.'), h('button', { class: 'more', onclick: out }, 'Ignore all')),
    folded(`${count(rest.length, 'old account')}`, rest)];
}

/** A source as a card of its own. What it brings in is inside, and opens by itself when it needs somebody. */
function card(source, kind, accounts, again) {
  const files = source.kind === 'files'; const all = source.streams; const loose = all.filter((s) => s.account === null && !s.wallet).length;
  const [drawn, state, tone] = !kind && !files ? [icons.off, 'Not available on this server', ''] : source.busy ? [icons.refresh, 'Updating…', 'turning']
    : source.state === 'failed' ? [icons.alert, `Update failed ${ago(source.ran)}`, 'bad'] : source.question ? [icons.ask, 'Waiting for you', 'bad']
      : source.ran ? [icons.check, `Updated ${ago(source.ran)}`, 'fine'] : [icons.clock, files ? 'Added by you' : 'Not updated yet', ''];
  const run = (body) => () => attempt(() => call(`/sources/${source.id}/run`, { method: 'POST', body })).then(again);
  const tools = !files && kind && h('div', { class: 'tools' },
    h('button', { class: 'more', disabled: source.busy, onclick: run() }, glyph(icons.refresh), 'Update now'),
    source.renews && h('button', { class: 'more', disabled: source.busy, onclick: run({ renew: true }) }, glyph(icons.shield), 'Renew consent'),
    !source.fixed && h('button', { class: 'more', onclick: () => form(kind, source, again) }, glyph(icons.edit), 'Edit'));
  return h('details', { class: 'source', 'data-id': source.id, 'data-asks': String(source.state === 'failed' || Boolean(source.question) || loose > 0), open: source.state === 'failed' || Boolean(source.question) || loose > 0 },
    h('summary', null, face(source.kind, source.name, source.icon, 'large'),
      h('span', { class: 'names' }, h('h3', null, source.name), h('span', { class: 'small quiet' }, glyph(drawn, tone), state)),
      h('span', { class: 'many' }, all.length > 0 && h('span', { class: 'small' }, count(all.length, 'account')), loose > 0 && h('span', { class: 'small warn' }, `${loose} to assign`)),
      h('span', { class: 'glyph turn', art: icons.next })),
    h('div', { class: 'inside' },
      source.state === 'failed' && !source.busy && h('p', { class: 'warn' }, source.message),
      source.state === 'ok' && source.message && h('p', { class: 'small' }, source.message),
      source.question && !source.busy && question(source, again),
      kind && h('p', { class: 'small quiet' }, kind.about, source.fixed && ' Configured on the server.'),
      tools,
      all.length > 0 && h('div', { class: 'gives' }, h('h4', null, `Accounts from ${source.name}`), ...streams(source, accounts, again))));
}

const GROUPS = [['Banks and services', (kind) => !(kind in FILED)], ['Files and email', (kind) => FILED[kind] === 'files'], ['Prices', (kind) => FILED[kind] === 'prices']];

// --- the page --------------------------------------------------------------

let timer = null;

export async function sourcesView(main, current) {
  clearTimeout(timer);
  let last = '';
  const again = async () => {
    clearTimeout(timer);
    if (!current()) return;
    let data; let uploads; let accounts;
    try {
      [data, uploads, accounts] = await Promise.all([call('/sources'), call('/uploads'), call('/accounts')]);
    } catch (error) {
      if (!last) throw error;
      problem(error);
      if (error instanceof Away) timer = setTimeout(again, 30000);
      return;
    }
    if (!current()) return;
    const now = JSON.stringify([data, uploads, accounts]);
    const typing = main.querySelector('.choice') || (main.contains(document.activeElement) && document.activeElement.tagName === 'INPUT');
    if (now !== last && !(typing && last)) {
      last = now;
      // A card keeps what the user opened or closed, unless it starts to need them.
      const folds = () => [...main.querySelectorAll('.source')].flatMap((n) => [n, ...n.querySelectorAll('details')].map((d, k) => [`${n.dataset.id}-${k}`, d]));
      const before = new Map(folds().map(([id, d]) => [id, [d.open, d.dataset.asks]]));
      app.attention();
      const kinds = Object.fromEntries(data.kinds.map((k) => [k.kind, k]));
      const order = { asks: 0, failed: 1 };
      const list = data.sources.filter((s) => s.kind !== 'files' || s.streams.length)
        .sort((a, b) => (order[a.state] ?? 2) - (order[b.state] ?? 2) || (a.kind === 'files') - (b.kind === 'files'));
      main.replaceChildren(
        h('header', { class: 'page-top' }, h('h1', null, 'Data sources'),
          h('button', { class: 'go', onclick: () => choose(data.kinds, again) }, glyph(icons.plus), 'Add data source')),
        uploads.enabled && drop(uploads, again) || '',
        ...GROUPS.map(([title, mine]) => [title, list.filter((s) => mine(s.kind))]).filter(([, some]) => some.length)
          .map(([title, some]) => h('section', { class: 'sources' }, h('h2', null, title), ...some.map((s) => card(s, kinds[s.kind], accounts, again)))));
      for (const [id, d] of folds()) { const [open, asks] = before.get(id) || []; if (open !== undefined && asks === d.dataset.asks) d.open = open; }
    }
    const busy = data.sources.some((s) => s.busy) || uploads.files.some((f) => f.state === 'waiting');
    timer = setTimeout(again, busy ? 1500 : 30000);
  };
  await again();
}
