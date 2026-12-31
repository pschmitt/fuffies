// Where the bookings come from: bank connections, wallets, folders and files.
import { Away, BASE, call, cents, count, dayFull, dayShort, h, number } from './lib.js';
import { app, attempt, field, head, problem, sheet, toast } from './ui.js';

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
      const response = await fetch(`${BASE}/api/v1/uploads?name=${encodeURIComponent(file.name)}`, { method: 'POST', body: file });
      if (response.status === 401) { app.door(); return; }
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || 'The file did not arrive.');
      good += 1;
    } catch (error) { toast(`${file.name}: ${error.message}`); }
  }
  if (good) toast(good === 1 ? 'Got it. Reading the file now.' : `Got ${good} files. Reading them now.`);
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
  }, h('strong', null, 'Add bank statements'), h('span', { class: 'small quiet' }, 'PDF, CSV, CAMT, MT940, OFX, QIF or a ZIP of them. Bookings you have already are not added again.'), input);
  const said = { waiting: 'being read', done: 'read', failed: 'not read' };
  return h('section', null, zone, uploads.files.length > 0 && h('ul', { class: 'accounts' }, uploads.files.slice(0, 6).map((f) => h('li', null,
    h('span', { class: 'cut' }, f.name), h('span', { class: f.state === 'failed' ? 'warn' : 'quiet' }, said[f.state] || f.state),
    f.message && h('span', { class: 'small quiet' }, f.message)))));
}

// --- one source ------------------------------------------------------------

function values(kind, now = {}) {
  const inputs = kind.fields.map((f) => {
    const id = `f-${f.name}`;
    const old = now[f.name] ?? f.default;
    const more = { id, required: f.needed && !(f.kind === 'secret' && now.id) };
    if (f.choices.length) return [f, h('select', more, f.choices.map(([value, name]) => h('option', { value, selected: value === old }, name)))];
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
      if (await attempt(() => call(source ? `/sources/${source.id}` : '/sources', { method: source ? 'PUT' : 'POST', body }))) { dialog.close(); toast('Saved. Fetching now.'); again(); }
    } }, field('Name', name), ...inputs.nodes, h('div', { class: 'buttons' }, h('button', { class: 'go' }, source ? 'Save' : 'Connect'),
      source && h('button', { type: 'button', class: 'plain', onclick: () => {
        if (!confirm(`Remove ${source.name}? Bookings that only came from it go too.`)) return;
        attempt(() => call(`/sources/${source.id}`, { method: 'DELETE' }), 'Removed.').then((ok) => { if (ok) { dialog.close(); again(); } });
      } }, 'Remove'))));
}

const choose = (kinds, again) => {
  const dialog = sheet('Connect something', h('ul', { class: 'accounts' }, kinds.map((kind) => h('li', null,
    h('span', null, h('strong', null, kind.title)), h('button', { class: 'more', onclick: () => { dialog.close(); form(kind, null, again); } }, 'Connect'),
    h('span', { class: 'small quiet' }, kind.about)))));
};

function question(source, again) {
  const ask = source.question;
  const answer = (text) => attempt(() => call(`/sources/${source.id}/answer`, { method: 'POST', body: { text } })).then(again);
  if (ask.kind === 'link') return h('div', { class: 'ask' }, h('p', null, ask.text), h('a', { class: 'go', href: ask.link }, 'Go to the bank'));
  if (ask.kind === 'code') {
    const code = h('input', { id: `code-${source.id}`, required: true, autocomplete: 'one-time-code' });
    return h('form', { class: 'ask', onsubmit: (event) => { event.preventDefault(); answer(code.value); } }, field(ask.text, code), h('button', { class: 'go' }, 'Send'));
  }
  return h('div', { class: 'ask' }, h('p', null, ask.text), h('button', { class: 'go', onclick: () => answer('') }, 'I have approved it'));
}

function place(source, stream, accounts, again) {
  const save = (account) => attempt(() => call(`/sources/${source.id}/account`, { method: 'PUT', body: { key: stream.key, account } })).then((ok) => { if (ok) { again(); } });
  const other = accounts.filter((a) => !a.id.startsWith('wallet:'));
  if (stream.wallet) {
    const own = h('select', { 'aria-label': `Where does ${stream.name} count?`, onchange: () => save(own.value) },
      h('option', { value: stream.key }, 'An account of its own'),
      other.filter((a) => a.invested || a.id === stream.account).map((a) => h('option', { value: a.id, selected: a.id === stream.account }, `Part of ${a.title}`)),
      h('option', { value: '', selected: stream.account === '' }, 'Leave it out'));
    return own;
  }
  const select = h('select', { 'aria-label': `What is ${stream.name}?`, onchange: () => {
    if (select.value !== 'new') { save(select.value === 'none' ? '' : select.value || null); return; }
    const word = stream.name.normalize('NFD').replace(/[^A-Za-z0-9 ]/g, '').split(' ').filter(Boolean).map((w) => w[0].toUpperCase() + w.slice(1)).join('');
    save(`Assets:${word || 'Bank'}:Account`);
  } }, h('option', { value: '' }, 'Which account is this?'),
  other.map((a) => h('option', { value: a.id, selected: a.id === stream.account }, a.shared ? `${a.title}, shared` : a.title)),
  stream.account && !other.some((a) => a.id === stream.account) && h('option', { value: stream.account, selected: true }, stream.account),
  h('option', { value: 'new' }, 'A new account'), h('option', { value: 'none', selected: stream.account === '' }, 'Leave it out'));
  const hint = stream.suggest && accounts.find((a) => a.id === stream.suggest);
  return [select, stream.account === null && hint && h('button', { class: 'more', onclick: () => save(hint.id) }, `It looks like ${hint.title}`)];
}

function verdict(stream) {
  if (stream.wallet) {
    const units = `${number(stream.balance)} ${stream.currency}`;
    return stream.account === '' ? `${units}. Left out.` : stream.account === stream.key ? units : `${units}, counted instead of what your ledger says.`;
  }
  if (stream.account === null) return 'Its bookings are not shown until you say which account it is.';
  if (stream.account === '') return 'Left out.';
  const parts = [stream.provisional ? `${count(stream.provisional, 'booking')} not in your ledger yet` : 'Nothing your ledger does not have'];
  if (stream.leftOut) parts.push(`${stream.leftOut} left out, because your ledger does not have them for those days`);
  if (stream.difference === 0) parts.push('the balance matches the bank');
  return `${parts.join(', ')}.`;
}

// A long list, such as a folder with the files of many years: what is in use stays in sight, the rest folds up.
const FEW = 8;

function streams(source, accounts, again) {
  const line = (stream) => h('li', null,
    h('span', null, stream.name),
    h('span', { class: 'sum' }, !stream.wallet && stream.balance !== null && (stream.currency === 'EUR' ? cents(stream.balance) : `${number(stream.balance)} ${stream.currency}`)),
    h('span', { class: 'small quiet full' }, verdict(stream), stream.balanceDay && ` Balance of ${(stream.balanceDay.slice(0, 4) === String(new Date().getFullYear()) ? dayShort : dayFull)(stream.balanceDay)}.`),
    !!stream.difference && h('span', { class: 'small warn full' }, `The bank has ${cents(Math.abs(stream.difference))} ${stream.difference > 0 ? 'more' : 'less'} than your bookings add up to.`),
    h('span', { class: 'full place' }, place(source, stream, accounts, again)));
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
    if (!confirm(`Leave out ${count(open.length, 'account')}? You can still change each of them later.`)) return;
    const ok = await attempt(async () => { for (const s of open) await call(`/sources/${source.id}/account`, { method: 'PUT', body: { key: s.key, account: '' } }); return true; });
    if (ok) again();
  };
  return [live.length > 0 && list(live),
    open.length > 0 && folded(`${count(open.length, 'earlier account')} Fuffies could not place`, open,
      h('p', { class: 'small quiet' }, 'Their bookings are not shown until you say which account it is.'), h('button', { class: 'more', onclick: out }, 'Leave them all out')),
    folded(`${count(rest.length, 'earlier account')}`, rest)];
}

function card(source, kind, accounts, again) {
  const state = source.busy ? 'Fetching now' : source.ran ? `Last fetched ${ago(source.ran)}` : 'Not fetched yet';
  const files = source.kind === 'files';
  return h('section', { class: 'source' },
    head(source.name, !files && h('span', { class: 'tools' },
      kind && h('button', { class: 'more', disabled: source.busy, onclick: () => attempt(() => call(`/sources/${source.id}/run`, { method: 'POST' })).then(again) }, 'Fetch now'),
      source.renews && kind && h('button', { class: 'more', disabled: source.busy, onclick: () => attempt(() => call(`/sources/${source.id}/run`, { method: 'POST', body: { renew: true } })).then(again) }, 'Renew consent'),
      !source.fixed && kind && h('button', { class: 'more', onclick: () => form(kind, source, again) }, 'Change'))),
    !files && h('p', { class: 'small quiet' }, kind ? state : 'This installation cannot use this kind of source.', source.fixed && ', set up on the server'),
    source.state === 'failed' && !source.busy && h('p', { class: 'warn' }, source.message),
    source.state === 'ok' && source.message && h('p', { class: 'small' }, source.message),
    source.question && !source.busy && question(source, again),
    ...streams(source, accounts, again));
}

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
    const typing = main.contains(document.activeElement) && ['INPUT', 'SELECT'].includes(document.activeElement.tagName);
    if (now !== last && !(typing && last)) {
      last = now;
      const folds = () => [...main.querySelectorAll('.source')].flatMap((n, i) => [...n.querySelectorAll('details')].map((d, k) => [`${i}-${k}`, d]));
      const unfolded = new Set(folds().filter(([, d]) => d.open).map(([id]) => id));
      app.attention();
      const kinds = Object.fromEntries(data.kinds.map((k) => [k.kind, k]));
      const order = { asks: 0, failed: 1 };
      const list = data.sources.filter((s) => s.kind !== 'files' || s.streams.length)
        .sort((a, b) => (order[a.state] ?? 2) - (order[b.state] ?? 2) || (a.kind === 'files') - (b.kind === 'files'));
      main.replaceChildren(
        h('header', { class: 'page-top' }, h('h1', null, 'Sources'),
          h('button', { class: 'go', onclick: () => choose(data.kinds, again) }, 'Connect a bank or wallet')),
        uploads.enabled && drop(uploads, again) || '',
        ...list.map((s) => card(s, kinds[s.kind], accounts, again)));
      for (const [id, d] of folds()) if (unfolded.has(id)) d.open = true;  // a new answer must not close what you read
    }
    const busy = data.sources.some((s) => s.busy) || uploads.files.some((f) => f.state === 'waiting');
    timer = setTimeout(again, busy ? 1500 : 30000);
  };
  await again();
}
