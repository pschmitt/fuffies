// The rules of a loan, the same as in fuffies/loans.py: whole cents, rates in millionths of a percent.
// Nothing here touches the page, so tests/test_loans.py can run it and compare it with Python.
const LONGEST = 1200;
const MILLION = 1000000n;
const SCALE = 10n ** 30n;

/** Decimal digits as they are written, so 1.005 is not 1.00499. */
function scaled(value, digits) {
  const [, sign, whole, part = '', power = '0'] = /^(-?)(\d*)\.?(\d*)(?:e([+-]?\d+))?$/.exec(String(value ?? 0)) || [];
  if (whole === undefined) throw new Error('This is no number.');
  const all = BigInt(whole + part || '0'); const by = digits + Number(power) - part.length;
  const made = by >= 0 ? all * 10n ** BigInt(by) : rounded(all, 10n ** BigInt(-by));
  return sign ? -made : made;
}
const rounded = (top, bottom) => (2n * top + bottom) / (2n * bottom);
const cents = (value) => scaled(value, 2);
const micro = (rate) => scaled(rate, 6);
const euros = (value) => Number(value) / 100;
const least = (a, b) => (a < b ? a : b);
const sum = (list, of) => list.reduce((all, one) => all + of(one), 0n);

const pad = (n, size = 2) => String(n).padStart(size, '0');
export function addMonths(day, count) {
  const [y, m, d] = day.split('-').map(Number); const index = y * 12 + m - 1 + count;
  const year = Math.floor(index / 12); const month = (index % 12) + 1;
  return `${pad(year, 4)}-${pad(month)}-${pad(Math.min(d, new Date(Date.UTC(year, month, 0)).getUTCDate()))}`;
}
const days = (from, to) => Math.round((Date.parse(to) - Date.parse(from)) / 864e5);
const apart = (a, b) => { const [y, m] = a.split('-').map(Number); const [v, w] = b.split('-').map(Number); return (y - v) * 12 + m - w; };
const compare = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

const monthly = (debt, rate) => rounded(debt * rate, 1200n * MILLION);

export function annuity(debt, rate, count) {
  let left = BigInt(Math.max(count, 1));
  if (!rate) return rounded(debt, left);
  const step = (rate * SCALE) / (1200n * MILLION);
  let growth = SCALE; let power = SCALE + step;
  while (left) {
    if (left & 1n) growth = (growth * power) / SCALE;
    power = (power * power) / SCALE; left >>= 1n;
  }
  return rounded(debt * step * growth, SCALE * (growth - SCALE));
}

function needed(debt, rate, payment) {
  let count = 0; let left = debt;
  while (left > 0n && count < LONGEST) {
    const interest = monthly(left, rate);
    if (payment <= interest) throw new Error('The instalment does not cover the interest.');
    left -= payment - interest; count += 1;
  }
  return count;
}

const legal = (repaid, debt, rate) => least(rounded(repaid * rate, 200n * MILLION), rounded(debt * 3n, 100n));
const chargeOf = (charge, repaid, debt, rate) => (charge === 'france' ? legal(repaid, debt, rate) : cents(charge || 0));

function occurrences(extra, first, last) {
  const step = { once: 0, month: 1, year: 12 }[extra.every];
  if (!step) return first <= extra.day && extra.day < last ? [extra.day] : [];
  const out = [];
  for (let n = Math.floor(Math.max(apart(first, extra.day) - 1, 0) / step); ; n += 1) {
    const one = addMonths(extra.day, n * step);
    if (one >= last || (extra.until && one > extra.until)) return out;
    if (one >= first) out.push(one);
  }
}

export class Schedule {
  constructor(terms) {
    this.terms = terms; this.rows = []; this.events = [];
    this.amount = this.debt = cents(terms.amount);
    this.rate = micro(terms.rate); this.only = terms.interestOnly; this.end = terms.months;
    this.payment = this.end ? annuity(this.debt, this.rate, this.end - this.only) : cents(terms.payment);
    const usual = addMonths(terms.first, -1); const start = terms.paidOut || usual;
    this.steps = [[start, this.debt]]; this.owed = 0n;
    this.rates = [...terms.rates].sort((a, b) => compare(a.from, b.from));
    this.known = [...terms.known].sort((a, b) => compare(a.day, b.day));
    const fees = cents(terms.fees);
    let before = start; let n = 0;
    this.between(start, terms.first);
    while ((this.debt > 0n || this.owed) && n < LONGEST) {
      const due = addMonths(terms.first, n);
      this.changeRate(before, n);
      n += 1;
      const usually = monthly(this.debt, this.rate);
      let interest = n === 1 && start !== usual ? this.firstPeriod(start) : usually;
      let principal = 0n;
      if (n > this.only) {
        if (this.debt && this.payment <= usually) throw new Error('The instalment does not cover the interest.');
        principal = least(this.payment - usually - this.owed, this.debt);
        if (principal < 0n) principal = 0n;
        if (this.end && n >= this.end && this.debt - principal <= this.payment) principal = this.debt;
      }
      interest += this.owed; this.owed = 0n; this.debt -= principal;
      this.rows.push({ n, day: due, interest, principal, insurance: this.premium(due), fees, rest: this.debt });
      this.steps.push([due, this.debt]);
      before = due;
      this.between(due, addMonths(terms.first, n));
    }
    if (this.debt > 0n) throw new Error('At this pace the loan is never paid back.');
  }

  firstPeriod(start) {
    const { first } = this.terms;
    if (this.terms.days === '360') {
      const [d, e] = [first, start].map((day) => Math.min(Number(day.slice(8)), 30));
      return rounded(this.debt * this.rate * BigInt(apart(first, start) * 30 + d - e), 36000n * MILLION);
    }
    return rounded(this.debt * this.rate * BigInt(days(start, first)), 36500n * MILLION);
  }

  premium(due) {
    const past = this.terms.premiums.filter((p) => p.from <= due).sort((a, b) => compare(a.from, b.from));
    return cents(past.length ? past.at(-1).amount : this.terms.insurance);
  }

  left(done) { return this.end ? Math.max(this.end - Math.max(done, this.only), 1) : needed(this.debt, this.rate, this.payment); }

  again(left, done) { this.payment = annuity(this.debt, this.rate, left); this.end = Math.max(done, this.only) + left; }

  changeRate(before, done) {
    while (this.rates.length && this.rates[0].from <= before) {
      const next = this.rates.shift();
      const left = !next.payment && next.keep === 'end' ? this.left(done) : null;
      this.rate = micro(next.rate);
      if (next.payment) { this.payment = cents(next.payment); this.end = null; } else if (left) this.again(left, done); else this.end = null;
    }
  }

  between(first, last) {
    const happens = this.terms.extras.flatMap((extra, index) => occurrences(extra, first, last).map((day) => ({ day, kind: 0, index, extra })));
    while (this.known.length && this.known[0].day < last) happens.push({ day: this.known[0].day, kind: 1, index: 0, known: this.known.shift() });
    happens.sort((a, b) => compare(a.day, b.day) || a.kind - b.kind || a.index - b.index);
    for (const { day, extra, known } of happens) {
      if (known) {
        const debt = cents(known.debt);
        this.events.push({ day, kind: 'known', amount: debt, charge: 0n, off: this.debt - debt });
        this.debt = debt;
        if (!debt) this.owed = 0n;
      } else if (this.debt > 0n) {
        const done = this.rows.length;
        const left = extra.effect === 'lower' ? this.left(done) : null;
        const amount = least(cents(extra.amount), this.debt);
        this.events.push({ day, kind: 'extra', amount, off: 0n, charge: chargeOf(extra.charge, amount, this.debt, this.rate) });
        this.debt -= amount;
        this.owed += rounded(amount * this.rate * BigInt(days(first, day)), 1200n * MILLION * BigInt(days(first, last)));
        if (left) this.again(left, done); else this.end = null;
      }
      this.steps.push([day, this.debt]);
    }
  }

  debtOn(day) { return this.steps.findLast(([when]) => when <= day)?.[1] ?? this.amount; }

  costs() {
    const once = cents(this.terms.costs);
    return [...(once ? [[this.steps[0][0], once]] : []), ...this.rows.map((r) => [r.day, r.interest + r.insurance + r.fees]),
      ...this.events.filter((e) => e.charge).map((e) => [e.day, e.charge])];
  }

  instalment(r) { return r.interest + r.principal + r.fees + (this.terms.insuranceApart ? 0n : r.insurance); }

  table() {
    return this.rows.map((r) => ({
      n: r.n, date: r.day, payment: euros(this.instalment(r)), interest: euros(r.interest), principal: euros(r.principal),
      insurance: euros(r.insurance), fees: euros(r.fees), debt: euros(r.rest),
    }));
  }

  happened() { return this.events.map((e) => ({ date: e.day, kind: e.kind, amount: euros(e.amount), charge: euros(e.charge), off: euros(e.off) })); }
}

function saving(now, then, once = []) {
  const perDay = new Map();
  for (const [day, amount] of now.costs()) perDay.set(day, (perDay.get(day) || 0n) + amount);
  for (const [day, amount] of [...then.costs(), ...once]) perDay.set(day, (perDay.get(day) || 0n) - amount);
  let balance = 0n; let behind = false; let ahead = null;
  for (const day of [...perDay.keys()].sort()) {
    balance += perDay.get(day);
    if (balance < 0n) { behind = true; ahead = null; } else if (behind && ahead === null) ahead = day;
  }
  const [end, other] = [now, then].map((one) => one.rows.at(-1).day);
  return {
    interestSaved: euros(sum(now.rows, (r) => r.interest) - sum(then.rows, (r) => r.interest)), saved: euros(balance),
    charges: euros(sum(then.events, (e) => e.charge) - sum(now.events, (e) => e.charge) + sum(once, (o) => o[1])),
    monthsSaved: apart(end, other), end: other, pays: ahead,
  };
}

function rateOn(terms, day) {
  const past = terms.rates.filter((r) => r.from <= day).sort((a, b) => compare(a.from, b.from));
  return micro(past.length ? past.at(-1).rate : terms.rate);
}

/** What an extra repayment, another rate or another loan would change. */
export function whatIf(terms, change) {
  const now = new Schedule(terms);
  if (change.kind === 'refinance') {
    const index = now.rows.findIndex((r) => r.day >= change.day);
    if (index < 0 || index + 1 >= now.rows.length) throw new Error('The loan is paid back by then.');
    const { day } = now.rows[index]; const debt = now.debtOn(day);
    const charge = chargeOf(change.charge, debt, debt, rateOn(terms, day));
    const next = new Schedule({
      ...terms, amount: euros(debt), paidOut: null, costs: 0, days: '365', rates: [], first: now.rows[index + 1].day,
      rate: change.rate, months: change.months ?? null, payment: change.payment ?? null, interestOnly: 0, extras: [], known: [],
      ...((change.insurance ?? null) === null ? {} : { insurance: change.insurance, premiums: [] }),
    });
    const then = {
      rows: [...now.rows.filter((r) => r.day <= day), ...next.rows], events: [...now.events.filter((e) => e.day <= day), ...next.events],
      costs: () => [...now.costs().filter(([when]) => when <= day), ...next.costs()],
    };
    return {
      ...saving(now, then, [[day, charge + cents(change.costs)]]), from: day, debt: euros(debt), charge: euros(charge),
      payment: euros(next.instalment(next.rows[0])), paymentNow: euros(now.instalment(now.rows[index + 1])),
    };
  }
  const first = change.kind === 'extra' ? change.extra.day : change.rate.from;
  const then = new Schedule(change.kind === 'extra' ? { ...terms, extras: [...terms.extras, change.extra] }
    : { ...terms, rates: [...terms.rates.filter((r) => r.from < first), change.rate] });
  const [payment, paymentNow] = [then, now].map((one) => { const r = one.rows.find((row) => row.day > first); return r ? euros(one.instalment(r)) : null; });
  return {
    ...saving(now, then), from: first, debt: euros(now.debtOn(first)),
    charge: euros(sum(then.events.filter((e) => e.day === first), (e) => e.charge)), payment, paymentNow,
  };
}
