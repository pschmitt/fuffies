// The small picture next to a name: a logo or photo, and the first letters until one is there.
import { asset, h, inside } from './lib.js';

const TONES = 7; // the euro notes, see app.css

function letters(name) {
  const words = name.replace(/^(visa|mastercard|maestro|girocard|paypal|sumup|klarna|zettle)\b[\s\d*]*(?=\p{L})/iu, '').match(/[\p{L}\p{N}]+/gu) || ['?'];
  const first = words.length > 1 && /\p{L}/u.test(words[1]) ? words[0][0] + words[1][0] : [...words[0]].slice(0, 2).join('');
  return first.toUpperCase();
}

function tone(name) {
  let sum = 7;
  for (const char of name.toLowerCase()) sum = (sum * 31 + char.codePointAt(0)) % 100003;
  return sum % TONES;
}

// The person at the screen: what they move between their accounts carries their own picture.
const AROUND = new Set('m mr mrs ms mme monsieur madame herr herrn frau vir virement de du vers interne permanent automatique compte cheques transfer to from'.split(' '));
const wordsOf = (name) => name.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
let me = {};
try { me = JSON.parse(localStorage.getItem('me')) || {}; } catch { /* as good as nobody */ }
/** Remembers who is signed in; true if that is news. */
export function setMe(person) {
  const now = person?.icon ? { name: person.name, icon: person.icon } : {};
  const news = JSON.stringify(now) !== JSON.stringify(me);
  me = now;
  try { localStorage.setItem('me', JSON.stringify(now)); } catch { /* only for this visit then */ }
  return news;
}
function portrait(name) {
  const mine = me.icon ? wordsOf(me.name) : []; const said = wordsOf(name || '');
  return mine.length > 1 && mine.every((word) => said.includes(word)) && said.every((word) => mine.includes(word) || AROUND.has(word)) ? me.icon : null;
}

/** `kind`: "big" for the top of a sheet, "round" for people who use Fuffies. `drawn`: from art.js, instead of the letters. */
export function icon(name, src, kind = '', drawn = '') {
  const mine = !src && !drawn && portrait(name);
  if (mine) { src = mine; kind += ' round'; }
  const box = h('span', { class: `mark ${kind}`, 'data-tone': tone(name || '?'), 'aria-hidden': 'true', art: drawn || null }, !drawn && letters(name || '?'));
  if (src) {
    const ours = src.startsWith('/s/-/'); // a coin: round, and drawn without a ground
    if (ours) box.classList.add('coin');
    if (src.endsWith('#room')) box.classList.add('room');
    const image = h('img', {
      loading: 'lazy', decoding: 'async', alt: '', width: 40, height: 40,
      // Brandfetch refuses images without the origin; nobody else learns where Fuffies runs.
      referrerpolicy: src.startsWith('https://cdn.brandfetch.io/') ? 'origin' : 'no-referrer',
      onload: () => box.classList.add('full'), onerror: () => image.remove(),
      src: ours ? asset(src.slice(5)) : src.startsWith('/') ? inside(src) : src,
    });
    box.append(image);
  }
  return box;
}
