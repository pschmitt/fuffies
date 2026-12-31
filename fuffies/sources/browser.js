// Runs inside browser-daemon (POST /api/run) with Playwright's `page`: signs in, walks to the export and
// downloads it. What a bank's pages look like is in recipes.py; this file only knows the way through them.
//
// The answer is one of {file}, {needs: 'code' | 'approve' | 'person', wrong} and {refused}. Errors are
// `fuffies:<word>`: the text of a page, a value or Playwright's own message never leaves this function.
async ({ page, context, args }) => {
  const { recipe, user, password, code, resumed, since, until } = args;
  const pause = recipe.pause || 1; // the tests are in a hurry
  const stop = (word) => { throw new Error(`fuffies:${word}`); };

  const seen = async (selectors) => {
    for (const selector of selectors || []) {
      const at = page.locator(selector).filter({ visible: true }).first();
      if (await at.isVisible().catch(() => false)) return at;
    }
    return null;
  };
  const wait = async (selectors, seconds) => {
    const end = Date.now() + seconds * 1000 * pause;
    for (;;) {
      const at = await seen(selectors);
      if (at || Date.now() > end) return at;
      await page.waitForTimeout(250);
    }
  };
  const look = async () => {
    for (const sign of ['bot', 'refused', 'code', 'approve', 'password', 'user', 'ready']) {
      if (await seen(recipe[sign])) return sign;
    }
    return '';
  };

  // Something secret is typed on the bank's own pages and nowhere else.
  const home = () => { if (!recipe.origins.includes(new URL(page.url()).origin)) stop('elsewhere'); };
  const type = async (sign, value) => {
    home();
    const at = await seen(recipe[sign]);
    if (!at) return;
    if ((recipe.boxes || []).includes(sign)) { // one box for each digit
      for (const selector of recipe[sign]) { // what an earlier try left there
        for (const box of await page.locator(selector).filter({ visible: true }).all()) await box.fill('').catch(() => {});
      }
      const trust = await seen(recipe.stay);
      if (trust && !(await trust.isChecked().catch(() => true))) await trust.check().catch(() => {});
      await at.click();
      await page.keyboard.type(value, { delay: 60 });
      // Some are sent by the last digit, others have a button, which must not be missed.
      const send = recipe.send ? await wait(recipe.send, 2) : null;
      if (send && (await seen(recipe[sign]))) await send.click({ timeout: 5000 }).catch(() => {});
      return;
    }
    await at.fill(value);
    const stay = await seen(recipe.stay);
    if (stay && !(await stay.isChecked().catch(() => true))) await stay.check().catch(() => {});
    const next = await seen(recipe.next);
    await (next ? next.click() : at.press('Enter'));
  };

  // Goes on until the bank shows the signed-in page (null) or a person is needed.
  const typed = new Set();
  let reopened = !resumed;
  const enter = async () => {
    let last = null;
    let start = Date.now();
    for (;;) {
      const forms = {};
      for (const sign of ['user', 'password', 'code']) forms[sign] = await seen(recipe[sign]);
      const refuse = await seen(recipe.dismiss);
      if (refuse) await refuse.click().catch(() => {});
      let now = await look();
      if (now === 'bot') { // a form that is still empty comes first: some have a small captcha frame all the time
        now = ['password', 'user'].find((sign) => !typed.has(sign) && forms[sign]) || now;
      }
      if (now === 'refused' && forms.code) {
        if (!code || typed.has('code')) return { needs: 'code', wrong: true };
        now = 'code'; // what is refused is the last one
      }
      if (now !== last) { last = now; start = Date.now(); }
      const waited = (Date.now() - start) / 1000 / pause;
      if (now === 'ready') return null;
      if (now === 'refused') return { refused: true };
      if (now === 'bot' && waited > (resumed ? 20 : 8)) return { needs: 'person' };
      if (now === 'approve' && waited > (resumed ? 25 : 5)) return { needs: 'approve' };
      if (now === 'code') {
        if (code && !typed.has('code')) {
          typed.add('code');
          await type('code', code);
          start = Date.now();
        } else if (!typed.has('code') || waited > 15) return { needs: 'code', wrong: typed.has('code') };
      }
      if (now === 'user' || now === 'password') {
        if (!typed.has(now)) {
          if (now === 'password' && !typed.has('user') && forms.user) {
            typed.add('user');
            home();
            await forms.user.fill(user);
          }
          typed.add(now);
          await type(now, now === 'user' ? user : password);
          start = Date.now();
        } else if (waited > 25) {
          // The form is still there, or there again. The password counts as refused: it is never sent twice.
          if (now === 'password') return { refused: true };
          stop('user');
        }
      }
      if (now === '' && waited > (reopened ? 30 : 8)) {
        if (reopened) stop('page');
        reopened = true; // somebody finished it by hand and the tab is somewhere else now
        await page.goto(recipe.start, { waitUntil: 'domcontentloaded' });
        start = Date.now();
      }
      await page.waitForTimeout(400);
    }
  };

  // `forms` is one form of a date for each language of the page, '' for the rest.
  const day = async (iso, forms) => {
    const language = await page.locator('html').getAttribute('lang').catch(() => '') || '';
    const form = forms[language] || forms[language.slice(0, 2)] || forms[''];
    const [y, m, d] = iso.split('-');
    return form.replace('yyyy', y).replace('mm', m).replace('dd', d);
  };
  let before = null;
  const list = async (selector) => {
    const rows = page.locator(selector).filter({ visible: true });
    const count = await rows.count();
    return { count, first: count ? await rows.first().innerText().catch(() => '') : '', row: rows.first() };
  };

  const steps = {
    click: async (step, at) => at.click(),
    fill: async (step, at) => { await at.fill(await day(step.fill === 'since' ? since : until, step.form)); await at.press('Tab'); },
    // Remembers the list of finished exports, to tell the new one from older ones.
    // The page may still be fetching it: it counts once it has not changed for a while.
    mark: async (step) => {
      const end = Date.now() + 20000 * pause;
      let since = Date.now();
      before = await list(step.mark);
      while (Date.now() < end && Date.now() - since < (before.count ? 2500 : 8000) * pause) {
        await page.waitForTimeout(300);
        const now = await list(step.mark);
        if (now.count !== before.count || now.first !== before.first) since = Date.now();
        before = now;
      }
    },
    // Waits for the new export at the top of the list. With `take` alone the button is the export itself.
    take: async (step, at) => {
      let button = at;
      if (step.rows) {
        const end = Date.now() + step.seconds * 1000 * pause;
        let fresh = false;
        for (;;) {
          const now = await list(step.rows);
          fresh = fresh || now.count > before.count || now.first !== before.first;
          button = null;
          for (const selector of fresh ? step.take : []) {
            const link = now.row.locator(selector).first();
            if (await link.isVisible().catch(() => false)) { button = link; break; }
          }
          if (button) break;
          if (Date.now() > end) stop('late');
          const again = await seen(step.again);
          if (again) await again.click().catch(() => {});
          await page.waitForTimeout(again ? 5000 * pause : 500);
        }
      }
      let got;
      const file = new Promise((done) => { got = done; });
      page.on('download', got);
      context.on('page', (other) => other.on('download', got));
      await button.click();
      const none = new Promise((done) => { setTimeout(done, 60000 * pause, null); });
      const download = await Promise.race([file, none]);
      if (!download) stop('file');
      // The file is in browser-daemon's folder, which this process may not read: Fuffies asks for it there.
      const failure = await Promise.race([download.failure(), none.then(() => 'late')]);
      if (failure) stop('file');
      return { file: download.suggestedFilename() };
    },
  };

  const walk = async () => {
    if (!resumed) await page.goto(recipe.start, { waitUntil: 'domcontentloaded' });
    const need = await enter();
    if (need) return need;
    for (const step of recipe.steps) {
      const kind = ['fill', 'mark', 'take', 'click'].find((k) => k in step);
      const where = kind === 'click' ? step.click : step.at || (kind === 'take' && !step.rows ? step.take : null);
      const at = where ? await wait(where, step.maybe ? 3 : 25) : null;
      if (where && !at) {
        if (step.maybe) continue;
        const now = await look();
        if (now === 'bot') return { needs: 'person' };
        if (now === 'approve' || now === 'code') return { needs: now };
        stop(`step:${step.name}`);
      }
      const out = await steps[kind](step, at);
      if (out && out.file !== undefined) return out;
    }
    return stop('file');
  };

  let out;
  try {
    out = await walk();
  } catch (error) {
    await page.close().catch(() => {});
    throw /^fuffies:[a-z]+(:[\w ]+)?$/.test(error?.message) ? error : new Error('fuffies:page');
  }
  if (!out.needs) await page.close().catch(() => {}); // a person may need the tab, nobody else does
  return out;
}
