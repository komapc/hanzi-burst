/* Статические страницы /c/, /p/, /hsk/, /en/c/ … :
   1) точки у знакомых иероглифов (hanzi-known из localStorage): зелёная = знаю, синяя = знаю все части,
      жёлтая = знаю часть частей. Как в приложении;
   2) на странице знака — кнопки его карточки из приложения (index.html, select): «Знаю», «Слушать», «Копировать»,
      «Запоминалка». Разметка готовая (<div class="act" data-ch="大">, build_static.actions), здесь — только работа. */
(function () {
  const KEY = 'hanzi-known', EN = document.documentElement.lang === 'en';
  // null — ключа нет (данные сайта стёрли) или он испорчен: это не «пустой список» (см. index.html)
  const read = () => { try { const v = localStorage.getItem(KEY); return v === null ? null : new Set(JSON.parse(v)); } catch (e) { return null; } };
  let known = read() || new Set();

  /* ---------- точки у ссылок на знаки ---------- */
  const links = [...document.querySelectorAll('a[data-c]')];
  let comps = null, marked = false;
  const state = ch => {
    if (known.has(ch)) return 'known';
    let total = 0, got = 0;
    const walk = (c, covered, depth) => {
      const parts = comps[c] || '';
      if (!parts || depth > 6) { total++; if (covered || known.has(c)) got++; return; }
      [...parts].forEach(x => walk(x, covered || known.has(x), depth + 1));
    };
    [...(comps[ch] || '')].forEach(x => walk(x, known.has(x), 1));
    return !total || !got ? '' : got === total ? 'allp' : 'somep';
  };
  async function mark() {
    if (!links.length || (!known.size && !marked)) return;
    try { comps = comps || await fetch('/comps.json').then(r => r.json()); } catch (e) { return; }
    let any = false;
    links.forEach(a => {
      const s = state(a.dataset.c);
      ['known', 'allp', 'somep'].forEach(c => a.classList.toggle(c, c === s));
      any = any || !!s;
    });
    marked = any;
    const box = document.querySelector('.chs');
    if (any && box && !document.querySelector('.legend') && /^\/(en\/)?c\/(index\.html)?$/.test(location.pathname)) {
      const lg = document.createElement('p'); lg.className = 'legend m';
      lg.innerHTML = EN
        ? '<span class="k">●</span> known <span class="a">●</span> all parts known <span class="s">●</span> some parts known'
        : '<span class="k">●</span> знаю / known <span class="a">●</span> знаю все части / all parts <span class="s">●</span> знаю часть / some parts';
      box.before(lg);
    }
  }

  /* ---------- кнопки знака ---------- */
  const bar = document.querySelector('.act[data-ch]');
  let showKnown = () => {};
  if (bar) {
    const ch = bar.dataset.ch;
    const T = EN
      ? { add: 'Know it', known: 'Known', sayT: 'Read aloud (speech synthesis in your browser; voice quality depends on the device)', copied: 'Copied',
          more: 'Another', busy: 'Thinking…', err: 'Failed, try again later', limit: 'Daily limit reached', note: 'A memory aid, not etymology' }
      : { add: 'Знаю', known: 'Знаю', sayT: 'Прочитать вслух (синтез речи в браузере; качество голоса зависит от устройства)', copied: 'Скопировано',
          more: 'Ещё', busy: 'Думаю…', err: 'Не получилось, попробуй позже', limit: 'Лимит на сегодня исчерпан', note: 'Выдумка для памяти, не этимология' };
    const CHECK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
    const button = id => bar.querySelector(`[data-a=${id}]`);

    /* «Знаю». Изменение накладывается на то, что сейчас в localStorage, а не на нашу копию: её могла обновить другая
       вкладка. Событие hanzi-known-saved слушает расширение. Входа через Google на этих страницах нет: когда его включат
       (GOOGLE_CLIENT_ID), снятие отметки отсюда надо будет слать и в /api/known, иначе сервер вернёт знак. */
    const kb = button('known'), STAR = kb.firstChild.outerHTML;
    showKnown = () => {
      const on = known.has(ch);
      kb.classList.toggle('on', on); kb.setAttribute('aria-pressed', on);
      kb.innerHTML = on ? CHECK + T.known : STAR + T.add;
    };
    kb.onclick = () => {
      const cur = read() || new Set(known);
      if (known.has(ch)) cur.delete(ch); else cur.add(ch);
      known = cur;
      try { localStorage.setItem(KEY, JSON.stringify([...known])); } catch (e) {}
      window.dispatchEvent(new Event('hanzi-known-saved'));
      showKnown(); mark();
    };
    showKnown();

    /* «Слушать»: голос выбираем как TTS в index.html; списка голосов ещё нет — считаем, что голос есть (Android) */
    const ss = window.speechSynthesis, sb = button('say');
    sb.title = T.sayT;
    if (!ss || typeof SpeechSynthesisUtterance === 'undefined') sb.hidden = true;
    else {
      const voice = () => {
        const vs = ss.getVoices(), m = vs.filter(v => /^(zh[-_](CN|Hans|SG)|cmn)/i.test(v.lang)), any = m.length ? m : vs.filter(v => /^zh/i.test(v.lang));
        return any.find(v => /google|natural|neural|premium|enhanced|online/i.test(v.name)) || any[0] || null;
      };
      const sync = () => { sb.hidden = !!ss.getVoices().length && !voice(); };
      if (ss.addEventListener) ss.addEventListener('voiceschanged', sync);
      sync();
      sb.onclick = () => {
        ss.cancel();
        const u = new SpeechSynthesisUtterance(ch), v = voice();
        if (v) try { u.voice = v; } catch (e) {}
        u.lang = v ? v.lang : 'zh-CN'; u.rate = .8;
        ss.speak(u);
      };
    }

    const cb = button('copy'), COPY = cb.innerHTML;
    cb.onclick = async () => {
      let ok = false;
      try { await navigator.clipboard.writeText(ch); ok = true; } catch (e) {
        const ta = document.createElement('textarea'); ta.value = ch; ta.style.cssText = 'position:fixed;opacity:0';
        document.body.append(ta); ta.select(); try { ok = document.execCommand('copy'); } catch (e2) {} ta.remove(); cb.focus();
      }
      cb.innerHTML = ok ? CHECK + T.copied : '—';
      setTimeout(() => { cb.innerHTML = COPY; }, 1500);
    };

    /* «Запоминалка»: запрос к Worker'у только по нажатию — страниц тысячи, их обходят роботы, а запросы и Gemini с лимитом.
       Первое нажатие показывает готовую (кэш) или придумывает, следующие — ещё вариант, всего до трёх. */
    const MAX = 3, mb = button('mnemo'), out = document.createElement('div');
    out.className = 'mn'; out.setAttribute('aria-live', 'polite'); bar.after(out);
    let variants = [];
    const api = async (path, body) => {
      try {
        const r = await fetch(path, body ? { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { credentials: 'same-origin' });
        return { ok: r.ok, status: r.status, v: ((await r.json().catch(() => null)) || {}).variants };
      } catch (e) { return { ok: false, status: 0 }; }
    };
    const show = note => {   // текст пришёл от LLM: только textContent, никакой разметки
      const p = (cls, text) => { const e = document.createElement('p'); e.className = cls; e.textContent = text; return e; };
      out.replaceChildren(...variants.map(v => p('mv', v.text)), ...(variants.length && !note ? [p('m', T.note)] : []), ...(note ? [p('m', note)] : []));
      mb.hidden = variants.length >= MAX;
      if (variants.length) mb.lastChild.textContent = T.more;
    };
    mb.onclick = async () => {
      if (mb.disabled) return;
      mb.disabled = true; show(T.busy);
      const lang = EN ? 'en' : 'ru';
      let r = null;
      if (!variants.length) r = await api(`/api/mnemonics?ch=${encodeURIComponent(ch)}&lang=${lang}`);
      if (!r || (r.ok && !(r.v || []).length)) r = await api('/api/explain', { ch, lang, more: variants.length > 0 });
      if (r.v && r.v.length) variants = r.v;
      mb.disabled = false;
      show(r.ok ? '' : r.status === 429 ? T.limit : T.err);
    };
  }

  /* список изменился не здесь: расширение, другая вкладка или эта страница вернулась из кэша «назад» */
  const reload = () => { const k = read(); if (!k) return; known = k; showKnown(); mark(); };
  window.addEventListener('hanzi-known', reload);
  window.addEventListener('storage', e => { if (e.key === KEY && e.newValue !== null) reload(); });
  window.addEventListener('pageshow', e => { if (e.persisted) reload(); });
  mark();
})();
