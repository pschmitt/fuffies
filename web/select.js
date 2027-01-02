// A choice out of a list: a field that shows what is chosen, and a list with pictures that opens below it,
// or from the bottom edge of a phone. Long lists can be searched.
import { emblem, icons } from './art.js';
import { icon } from './icon.js';
import { h } from './lib.js';

const LONG = 9; const SMALL = '(max-width: 639px)';
const plain = (text) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const drawn = (art) => () => h('span', { class: 'glyph', art });
let serial = 0;

/** Options for accounts and categories, each with its picture. */
export const accountOption = (a, name = a.title) => ({ value: a.id, name, mark: () => icon(a.title, a.icon, 'little') });
export const categoryOption = (c) => ({ value: c.id, name: c.name, mark: drawn(emblem(c.id)) });
export const option = (value, name, art) => ({ value, name, mark: art && drawn(art) });

/**
 * Options are `{value, name, mark}` or `{group, options}`. The button that comes back has a
 * `value` like a native select, and says `input` and `change` when somebody chooses.
 */
export function select(props, options, chosen) {
  const entries = options.flat().filter(Boolean);
  const all = entries.flatMap((one) => (one.group ? one.options.map((o) => ({ ...o, group: one.group })) : [one]));
  serial += 1; const listId = `choices-${serial}`;
  let now = all.find((o) => o.value === chosen) || all[0];
  const button = h('button', { type: 'button', class: 'select', role: 'combobox', 'aria-haspopup': 'listbox', 'aria-expanded': 'false', 'aria-controls': listId, ...props });
  const show = () => button.replaceChildren(...[now?.mark?.(), h('span', { class: 'chosen' }, now?.name ?? ''), h('span', { class: 'glyph turn', art: icons.next })].filter(Boolean));
  Object.defineProperty(button, 'value', { get: () => now?.value ?? '', set: (value) => { now = all.find((o) => o.value === value) || now; show(); } });
  show();

  let box = null;
  const open = () => {
    if (box) { box.hidePopover(); return; }
    let shown = []; let at = -1;
    const list = h('div', { class: 'choices', id: listId, role: 'listbox', 'aria-label': props['aria-label'] || document.querySelector(`label[for="${props.id}"]`)?.textContent || 'Choices' });
    const point = (n, scroll) => {
      at = n; shown.forEach((node, i) => node.classList.toggle('at', i === n));
      const node = shown[n]; (search || box).setAttribute('aria-activedescendant', node?.id || '');
      if (scroll) node?.scrollIntoView({ block: 'nearest' });
    };
    const take = (one) => {
      const news = one !== now; now = one; show(); box.hidePopover();
      if (news) ['input', 'change'].forEach((name) => button.dispatchEvent(new Event(name, { bubbles: true })));
    };
    const fill = () => {
      const words = plain(search?.value || '').split(/\s+/).filter(Boolean); let group; shown = []; const nodes = [];
      const hits = all.filter((o) => words.every((word) => plain(`${o.name} ${o.group || ''}`).includes(word)));
      hits.forEach((one, n) => {
        if (one.group !== group) { group = one.group; if (group) nodes.push(h('div', { class: 'group-name', role: 'presentation' }, group)); }
        const node = h('div', { class: 'choice-line', id: `${listId}-${n}`, role: 'option', 'aria-selected': String(one === now), onclick: () => take(one), onpointermove: () => at !== n && point(n) },
          one.mark?.(), h('span', { class: 'chosen' }, one.name), one === now && h('span', { class: 'glyph tick', art: icons.check }));
        node.one = one; shown.push(node); nodes.push(node);
      });
      list.replaceChildren(...(nodes.length ? nodes : [h('p', { class: 'small quiet' }, 'No matches.')]));
      point(words.length ? 0 : Math.max(hits.indexOf(now), 0));
    };
    const keys = (event) => {
      const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8 }[event.key];
      if (step) point(Math.min(Math.max(at + step, 0), shown.length - 1), true);
      else if (event.key === 'Home' && !search) point(0, true);
      else if (event.key === 'End' && !search) point(shown.length - 1, true);
      else if (event.key === 'Enter' || (event.key === ' ' && !search)) { if (shown[at]) take(shown[at].one); }
      else if (event.key === 'Tab') { box.hidePopover(); return; } else return;
      event.preventDefault(); event.stopPropagation();
    };
    const search = all.length > LONG ? h('input', { type: 'search', placeholder: 'Search', 'aria-label': 'Search', autocomplete: 'off', spellcheck: 'false', role: 'combobox', 'aria-expanded': 'true', 'aria-controls': listId }) : null;
    box = h('div', { class: 'popup', popover: 'auto', tabindex: -1, onkeydown: keys }, search && h('div', { class: 'popup-search' }, h('span', { class: 'glyph', art: icons.search }), search), list);
    // The form around the field hears of a choice, not of a search for one.
    ['input', 'change'].forEach((name) => box.addEventListener(name, (event) => { event.stopPropagation(); if (name === 'input') fill(); }));
    const small = matchMedia(SMALL).matches;
    const place = () => {
      if (small) {
        const view = visualViewport; // what the keyboard leaves
        box.style.setProperty('--below', `${Math.max(innerHeight - view.height - view.offsetTop, 0)}px`); box.style.setProperty('--room', `${view.height * 0.8}px`);
        return;
      }
      const at = button.getBoundingClientRect(); const below = innerHeight - at.bottom - 16; const above = at.top - 16; const up = below < 260 && above > below;
      const wide = Math.max(at.width, 240);
      box.style.setProperty('--wide', `${wide}px`); box.style.setProperty('--room', `${Math.min(up ? above : below, 420)}px`);
      box.style.setProperty('left', `${Math.max(Math.min(at.left, innerWidth - wide - 8), 8)}px`);
      box.style.setProperty(up ? 'bottom' : 'top', `${up ? innerHeight - at.top + 6 : at.bottom + 6}px`);
    };
    const moved = (event) => { if (!box?.contains(event.target)) box?.hidePopover(); };
    const mine = box;
    box.addEventListener('toggle', (event) => {
      if (event.newState !== 'closed') return;
      removeEventListener('scroll', moved, true); removeEventListener('resize', moved); visualViewport.removeEventListener('resize', place);
      const held = mine.contains(document.activeElement) || document.activeElement === document.body;
      mine.remove(); box = null; button.setAttribute('aria-expanded', 'false'); if (held) button.focus({ preventScroll: true });
    });
    button.after(box); fill(); place(); box.showPopover(); button.setAttribute('aria-expanded', 'true');
    (search && !small ? search : box).focus({ preventScroll: true });
    shown[at]?.scrollIntoView({ block: 'center' });
    if (small) visualViewport.addEventListener('resize', place);
    else { addEventListener('scroll', moved, true); addEventListener('resize', moved); }
  };
  // Pressing the button while the list is open closes it: the press itself does, so the click must not open it again.
  let was = false;
  button.addEventListener('pointerdown', () => { was = Boolean(box); });
  button.addEventListener('click', () => { if (was && !box) { was = false; return; } was = false; open(); });
  button.addEventListener('keydown', (event) => { if (['ArrowDown', 'ArrowUp'].includes(event.key) && !box) { event.preventDefault(); open(); } });
  return button;
}
/** `[value, name]` pairs as options. */
export const pairs = (list, art = {}) => list.map(([value, name]) => option(value, name, art[value]));
