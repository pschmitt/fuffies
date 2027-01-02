// A bill as the company sent it, page by page.
import { BASE, call, cents, dayFull, h } from './lib.js';
import { once, problem, sheet, toast } from './ui.js';

export function openBill(bill, booking, changed) {
  const address = `${BASE}/api/v1/bills/${bill.id}`; const several = bill.pages > 1;
  // A tap brings a page closer, where it was touched; another one goes back.
  const page = (n) => {
    const image = h('img', { src: `${address}/pages/${n}`, alt: several ? `Page ${n} of ${bill.pages}` : 'The bill', loading: n > 2 ? 'lazy' : null, onerror: () => {
      frame.replaceWith(h('p', { class: 'quiet', role: 'alert' }, 'This page could not be loaded.'));
    }, onload: () => frame.classList.remove('waits') });
    const frame = h('button', { type: 'button', class: 'page waits', 'aria-label': `${several ? `Page ${n}` : 'Bill'}: zoom in or out`, onclick: (event) => {
      const box = frame.getBoundingClientRect(); const key = !event.detail;
      const x = key ? 0.5 : (event.clientX - box.left + frame.scrollLeft) / image.clientWidth;
      if (frame.classList.toggle('near')) frame.scrollLeft = x * image.clientWidth - frame.clientWidth / 2;
    } }, image);
    return frame;
  };
  const fits = async (value) => call(`/bills/${bill.id}`, { method: 'PATCH', body: { booking: booking.id, fits: value } });
  const wrong = once(async () => {
    try {
      changed(await fits(false)); dialog.close();
      toast('Bill removed from this transaction.', { name: 'Undo', run: async () => { try { changed(await fits(true)); toast('Undone.'); } catch (error) { problem(error); } } });
    } catch (error) { problem(error); }
  });
  const dialog = sheet('Bill',
    h('p', null, `${bill.from}, ${dayFull(bill.date)}`),
    h('p', { class: 'small quiet' }, `${bill.name}. Paid: ${cents(Math.abs(booking.amount))}`),
    h('div', { class: 'pages' }, Array.from({ length: Math.min(bill.pages, 30) }, (_, n) => page(n + 1))),
    h('div', { class: 'buttons' }, h('a', { class: 'go', href: address, download: bill.name }, 'Download PDF'),
      h('button', { type: 'button', class: 'plain', onclick: wrong }, 'Not the right bill')));
  dialog.classList.add('paper');
  return dialog;
}
