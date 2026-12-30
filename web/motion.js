// Movement. Things move when a screen arrives or when they answer you, never when figures are only refreshed.
const still = matchMedia('(prefers-reduced-motion: reduce)');
const LONG = 1500; // ms, until everything that moves in is at rest
let shown = null; // the address on the screen
let began = 0; let timer; let first = true;

/** To be called right after a screen was drawn. Drawn again meanwhile, it goes on where it was. */
export function arrive(main) {
  if (still.matches) return;
  const now = performance.now(); const address = location.pathname + location.search;
  if (address !== shown) {
    const month = (from) => new URLSearchParams((from || '').split('?')[1]).get('month') || '9999';
    const same = shown?.split('?')[0] === location.pathname;
    const turned = same && month(shown) !== month(address);
    main.classList.toggle('later', turned && month(address) > month(shown));
    main.classList.toggle('earlier', turned && month(address) < month(shown));
    main.classList.toggle('first', first);
    main.classList.add('arriving');
    shown = address; first = false; began = now;
    clearTimeout(timer);
    timer = setTimeout(() => main.classList.remove('arriving', 'later', 'earlier', 'first'), LONG);
  }
  main.style.setProperty('--since', `${Math.round(began - now)}ms`);
  main.querySelectorAll('.spend li').forEach((item, index) => item.style.setProperty('--i', Math.min(index, 12)));
}

/** Shows which row an answer belongs to. */
export function mark(id) {
  document.querySelectorAll('.row').forEach((row) => row.dataset.id === id && row.classList.add('changed'));
}

/** Runs once a closed sheet is out of sight. */
export const afterwards = (run) => (still.matches ? run() : setTimeout(run, 220));

/** The class again, from the start. */
export function replay(node, name) {
  node.classList.remove(name);
  node.getBoundingClientRect();
  node.classList.add(name);
}
