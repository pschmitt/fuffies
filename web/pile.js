// A picture of what you own if it were all fifties: bundles of 100 notes, stacked, the rest lies on the floor.
import { asset, count, h, s } from './lib.js';
import { replay } from './motion.js';

const NOTE_CM = 0.011; // a banknote is about 0.11 mm thick
const W = 78; const H = 15; const GAP = 6;
const wobble = (n, by) => (((n * 7919) % 97) / 97 - 0.5) * 2 * by;

/** How many stacks, and how many bundles in each: a heap that is highest in the middle. */
function heap(bundles, wide) {
  const columns = Math.min(Math.max(Math.ceil(Math.sqrt(bundles / 1.6)), 1), wide);
  const stacks = Array(columns).fill(0);
  const middle = (columns - 1) / 2;
  const want = stacks.map((_, i) => 1 / (1 + Math.abs(i - middle) * 0.45));
  for (let n = 0; n < bundles; n += 1) {
    let best = 0;
    for (let i = 1; i < columns; i += 1) if (stacks[i] / want[i] < stacks[best] / want[best]) best = i;
    stacks[best] += 1;
  }
  return stacks;
}

const height = (notes) => {
  const cm = notes * NOTE_CM;
  return cm >= 100 ? `${(cm / 100).toLocaleString(navigator.language, { maximumFractionDigits: 1 })} metres` : cm >= 1 ? `${Math.round(cm)} centimetres` : `${Math.max(Math.round(cm * 10), 1)} millimetres`;
};

export function pile(euro, note) {
  const notes = Math.floor(euro / note);
  // A bundle is 100 notes. Very large sums use bricks of 1,000, so the heap stays a picture.
  const size = notes > 14000 ? 1000 : 100;
  const bundles = Math.floor(notes / size); const loose = notes % size;
  const stacks = heap(Math.min(bundles, 140), 7);
  const lying = Math.min(Math.ceil(loose / (size / 20)), 20);
  const tall = Math.max(...stacks, 1) * H; const crow = 84;
  const width = 7 * (W + GAP) + 40; const total = tall + crow + 20; const floor = total - 8;
  const left = (width - stacks.length * (W + GAP) + GAP) / 2;
  let n = 0;
  const bundle = (x, y) => {
    n += 1;
    return s('g', { transform: `translate(${(x + wobble(n, 2.5)).toFixed(1)} ${y})` }, s('g', { class: 'drop', '--n': n },
      s('rect', { class: 'p-note', width: W, height: H - 1.5, rx: 2 }), s('path', { class: 'p-ink', d: `M2 4.5H${W - 2}M2 7.5H${W - 2}M2 10.5H${W - 2}` }),
      s('rect', { class: 'p-foil', x: W - 14, width: 5, height: H - 1.5 }), s('rect', { class: 'p-strap', x: W / 2 - 8, width: 16, height: H - 1.5 })));
  };
  const top = stacks.indexOf(Math.max(...stacks));
  const picture = s('svg', { class: 'pile', viewBox: `0 0 ${width} ${total}`, role: 'img', 'aria-label': `${count(notes, 'fifty', 'fifties')} as a pile`, onclick: () => replay(picture, 'falling') },
    s('path', { class: 'p-floor', d: `M0 ${floor}H${width}` }),
    Array.from({ length: lying }, (_, i) => {
      const x = 14 + ((i * 6151) % (width - 80)); const turn = wobble(i + 3, 9);
      return s('g', { transform: `translate(${x} ${floor - 5 - (i % 3)}) rotate(${turn.toFixed(1)})` }, s('rect', { class: 'p-side', y: 2, width: 50, height: 3, rx: 1 }), s('rect', { class: 'p-note', width: 50, height: 3.5, rx: 1 }));
    }),
    stacks.map((high, i) => Array.from({ length: high }, (_, k) => bundle(left + i * (W + GAP), floor - (k + 1) * H))),
    s('image', { class: 'crow', '--n': n, href: asset('icons/crow.svg'), x: left + top * (W + GAP) + W / 2 - crow / 2, y: floor - Math.max(...stacks) * H - crow + 6, width: crow, height: crow }));
  // It falls into place when it comes into view.
  new IntersectionObserver((entries, watch) => { if (entries[0].isIntersecting) { picture.classList.add('falling'); watch.disconnect(); } }, { threshold: 0.4 }).observe(picture);
  return h('figure', null, picture, h('figcaption', { class: 'small quiet' },
    `${count(notes, 'fuffi', 'fuffies')}. ${notes > 1 ? `In one stack they would be ${height(notes)} high.` : 'A start.'}`));
}
