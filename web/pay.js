// A transfer as a code for the bank's own app. Fuffies itself never moves money.
import { icon } from './icon.js';
import { call, cents, h, s } from './lib.js';
import { attempt, field, sheet, toast } from './ui.js';

const grouped = (iban) => iban.replace(/(.{4})(?=.)/g, '$1 ');

function code(rows) {
  const size = rows.length;
  const path = rows.flatMap((line, y) => [...line].map((dot, x) => (dot === '1' ? `M${x} ${y}h1v1h-1z` : ''))).join('');
  return s('svg', { viewBox: `-4 -4 ${size + 8} ${size + 8}`, role: 'img', 'aria-label': 'Code to scan with a banking app', 'shape-rendering': 'crispEdges', class: 'code' },
    s('rect', { x: -4, y: -4, width: size + 8, height: size + 8, fill: '#fff' }), s('path', { d: path, fill: '#000' }));
}

function picture(rows) {
  const dot = 10; const canvas = document.createElement('canvas');
  canvas.width = canvas.height = (rows.length + 8) * dot;
  const pen = canvas.getContext('2d');
  pen.fillStyle = '#fff'; pen.fillRect(0, 0, canvas.width, canvas.height); pen.fillStyle = '#000';
  rows.forEach((line, y) => [...line].forEach((on, x) => on === '1' && pen.fillRect((x + 4) * dot, (y + 4) * dot, dot, dot)));
  return new Promise((done) => { canvas.toBlob(done, 'image/png'); });
}

async function share(answer) {
  const file = new File([await picture(answer.code)], 'transfer.png', { type: 'image/png' });
  if (navigator.canShare?.({ files: [file] })) { await navigator.share({ files: [file] }).catch(() => {}); return; }
  const link = h('a', { href: URL.createObjectURL(file), download: file.name }); link.click(); URL.revokeObjectURL(link.href);
}

function showCode(answer) {
  const copy = (name, text) => h('li', null, h('span', { class: 'small quiet' }, name), h('button', { class: 'more', onclick: () => attempt(() => navigator.clipboard.writeText(text.replace(name === 'IBAN' ? / /g : '', '')), `${name} copied.`) }, 'Copy'), h('span', { class: 'who' }, text));
  sheet(`${cents(answer.amount)} to ${answer.name}`, code(answer.code),
    h('p', { class: 'quiet' }, 'Scan it in your banking app and confirm there. On this phone: save the picture and open it in the app, most of them can read one.'),
    h('div', { class: 'buttons' }, h('button', { class: 'go', onclick: () => share(answer) }, 'Send or save the picture')),
    h('ul', { class: 'accounts' }, copy('Name', answer.name), copy('IBAN', grouped(answer.iban)), answer.text && copy('Text', answer.text)));
}

export async function openPay(known = {}) {
  let people = [];
  await attempt(async () => { people = await call('/recipients'); });
  const name = h('input', { id: 'to', required: true, maxlength: 70, autocomplete: 'off', value: known.name ?? '' });
  const iban = h('input', { id: 'iban', required: true, autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false', value: known.iban ? grouped(known.iban) : '' });
  const amount = h('input', { id: 'sum', required: true, inputmode: 'decimal', placeholder: '0.00' });
  const text = h('input', { id: 'text', maxlength: 140, autocomplete: 'off' });
  const remember = h('input', { type: 'checkbox', checked: true });
  const dialog = sheet('Pay someone',
    people.length > 0 && h('div', { class: 'pick', role: 'group', 'aria-label': 'Paid before' }, people.slice(0, 8).map((p) => h('button', { class: 'chip with', type: 'button', onclick: () => { name.value = p.name; iban.value = grouped(p.iban); amount.focus(); } }, icon(p.name, p.icon), p.name))),
    h('form', {
      onsubmit: async (event) => {
        event.preventDefault();
        // 1.234,56 and 1,234.56 both work: the last separator is the decimal one.
        const value = Number(amount.value.replace(/[^\d.,]/g, '').replace(/[.,](?=.*[.,])/g, '').replace(',', '.'));
        if (!value) { toast('How much is it?'); return; }
        await attempt(async () => {
          const answer = await call('/transfers', { method: 'POST', body: { name: name.value, iban: iban.value, amount: value, text: text.value, remember: remember.checked } });
          dialog.close(); showCode(answer);
        });
      },
    }, field('Who', name), field('IBAN', iban), field('Euros', amount), field('Text', text),
    h('label', { class: 'switch' }, remember, 'Remember this person'),
    h('div', { class: 'buttons' }, h('button', { class: 'go' }, 'Make the code'))));
  (known.iban ? amount : name).focus();
}
