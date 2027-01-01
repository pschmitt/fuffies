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

/** `kind`: "big" for the top of a sheet, "round" for people who use Fuffies. `drawn`: from art.js, instead of the letters. */
export function icon(name, src, kind = '', drawn = '') {
  const box = h('span', { class: `mark ${kind}`, 'data-tone': tone(name || '?'), 'aria-hidden': 'true', art: drawn || null }, !drawn && letters(name || '?'));
  if (src) {
    const ours = src.startsWith('/s/-/'); // a coin: round, and drawn without a ground
    if (ours) box.classList.add('coin');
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
