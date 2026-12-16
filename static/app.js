'use strict';

(function () {
  const appEl = document.getElementById('app');
  const SHELF_ID = Number(appEl.dataset.shelfId);
  const initialEl = document.getElementById('initialData');
  const initial = initialEl ? JSON.parse(initialEl.textContent) : { books: [], candidates: [] };

  const state = {
    books: initial.books || [],
    candidates: initial.candidates || [],
    editingId: null,
    pickMode: false,
    candExpanded: false,
  };

  const MAX_CHIPS = 24;

  const $ = (sel, root) => (root || document).querySelector(sel);

  const shelfEl = $('#shelf');
  const shelfCountEl = $('#shelfCount');
  const candListEl = $('#candList');
  const candCountEl = $('#candCount');
  const candEmptyEl = $('#candEmpty');
  const overlayEl = $('#photoOverlay');
  const photoWrap = $('#photoWrap');
  const photoImg = $('#shelfPhoto');
  const pickRect = $('#pickRect');
  const pickToggle = $('#pickToggle');
  const pickHint = $('#pickHint');
  const searchEl = $('#search');
  const searchInfo = $('#searchInfo');
  const statsEl = $('#stats');
  const topAuthorsEl = $('#topAuthors');
  const modal = $('#modal');
  const modalTitle = $('#modalTitle');
  const form = $('#bookForm');
  const deleteBookBtn = $('#deleteBook');
  const colorInput = $('#f_color');
  const colorSwatch = $('#colorSwatch');
  const toastEl = $('#toast');

  /* ----------------------------------------------------------- утилиты */

  function normalizeColor(color) {
    return /^#[0-9a-fA-F]{6}$/.test(color || '') ? color : '#6b5b4a';
  }

  function hexToRgb(hex) {
    const c = normalizeColor(hex).slice(1);
    return {
      r: parseInt(c.slice(0, 2), 16),
      g: parseInt(c.slice(2, 4), 16),
      b: parseInt(c.slice(4, 6), 16),
    };
  }

  function rgbToHex(r, g, b) {
    const f = (v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0');
    return '#' + f(r) + f(g) + f(b);
  }

  function shade(hex, amount) {
    const { r, g, b } = hexToRgb(hex);
    const mix = (c) => amount >= 0 ? c + (255 - c) * amount : c * (1 + amount);
    return rgbToHex(mix(r), mix(g), mix(b));
  }

  function luminance(hex) {
    const { r, g, b } = hexToRgb(hex);
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  }

  function hexToRgba(hex, alpha) {
    const { r, g, b } = hexToRgb(hex);
    return 'rgba(' + r + ',' + g + ',' + b + ',' + alpha + ')';
  }

  function plural(n, one, few, many) {
    const n10 = n % 10;
    const n100 = n % 100;
    if (n10 === 1 && n100 !== 11) return n + ' ' + one;
    if (n10 >= 2 && n10 <= 4 && (n100 < 12 || n100 > 14)) return n + ' ' + few;
    return n + ' ' + many;
  }

  function pct(value) {
    return (Math.max(0, Math.min(1, Number(value) || 0)) * 100).toFixed(3) + '%';
  }

  async function api(url, options) {
    const opts = Object.assign({ headers: { 'Content-Type': 'application/json' } }, options || {});
    const res = await fetch(url, opts);
    let data = {};
    try { data = await res.json(); } catch (err) { /* пусто */ }
    if (!res.ok) throw new Error(data.error || 'Ошибка запроса');
    return data;
  }

  let toastTimer = null;
  function toast(message) {
    toastEl.textContent = message;
    toastEl.classList.remove('hidden');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.add('hidden'); }, 2600);
  }

  /* ---------------------------------------------------------- рендеринг */

  function sortBooks() {
    state.books.sort(function (a, b) {
      return (a.sort_order || 0) - (b.sort_order || 0)
        || (a.x || 0) - (b.x || 0)
        || a.id - b.id;
    });
  }

  function renderShelf() {
    shelfEl.innerHTML = '';
    if (!state.books.length) {
      const empty = document.createElement('div');
      empty.className = 'shelf-empty';
      empty.textContent = 'Полка пока пуста — добавь книги из найденных корешков выше или нажми «＋ Книга».';
      shelfEl.appendChild(empty);
      shelfCountEl.textContent = '0 книг';
      return;
    }

    const heights = state.books.map(function (b) { return Number(b.h) || 0.3; });
    const maxH = Math.max.apply(null, heights.concat([0.01]));

    state.books.forEach(function (book) {
      const color = normalizeColor(book.color);
      const spine = document.createElement('button');
      spine.type = 'button';
      spine.className = 'spine';
      spine.dataset.id = String(book.id);

      const width = Math.max(26, Math.min(88, Math.round((Number(book.w) || 0.045) * 1100)));
      const height = Math.round(150 + ((Number(book.h) || maxH) / maxH) * 80);

      spine.style.width = width + 'px';
      spine.style.height = height + 'px';
      spine.style.background = 'linear-gradient(180deg, ' + shade(color, 0.18) + ', ' + color + ' 62%, ' + shade(color, -0.25) + ')';
      spine.style.color = luminance(color) < 0.55 ? '#f6efe2' : '#251b12';
      spine.title = [book.title, book.author].filter(Boolean).join(' — ');

      const label = document.createElement('span');
      label.textContent = book.title;
      spine.appendChild(label);

      spine.addEventListener('click', function () { openEdit(book); });
      shelfEl.appendChild(spine);
    });

    shelfCountEl.textContent = plural(state.books.length, 'книга', 'книги', 'книг');
  }

  function renderOverlay() {
    overlayEl.innerHTML = '';

    state.books.forEach(function (book) {
      if (book.x == null || book.y == null) return;
      const mark = document.createElement('div');
      mark.className = 'bookmark';
      mark.style.left = pct(book.x);
      mark.style.top = pct(book.y);
      mark.style.width = pct(book.w);
      mark.style.height = pct(book.h);
      mark.style.borderColor = hexToRgba(normalizeColor(book.color), 0.9);
      mark.title = book.title;
      overlayEl.appendChild(mark);
    });

    state.candidates.forEach(function (cand, index) {
      if (cand.x == null || cand.y == null) return;
      const el = document.createElement('button');
      el.type = 'button';
      el.className = 'cand';
      el.style.left = pct(cand.x);
      el.style.top = pct(cand.y);
      el.style.width = pct(cand.w);
      el.style.height = pct(cand.h);
      el.title = 'Корешок #' + (index + 1) + ' — добавить книгу';

      const num = document.createElement('span');
      num.className = 'cand-num';
      num.textContent = String(index + 1);
      el.appendChild(num);

      el.addEventListener('click', function () { openNewFromCandidate(cand); });
      overlayEl.appendChild(el);
    });
  }

  function renderCandidates() {
    candListEl.innerHTML = '';
    candCountEl.textContent = String(state.candidates.length);
    candEmptyEl.classList.toggle('hidden', state.candidates.length > 0);

    const showAll = state.candExpanded || state.candidates.length <= MAX_CHIPS;

    state.candidates.forEach(function (cand, index) {
      if (!showAll && index >= MAX_CHIPS) return;

      const chip = document.createElement('div');
      chip.className = 'cand-chip';

      const swatch = document.createElement('span');
      swatch.className = 'cand-swatch';
      swatch.style.background = normalizeColor(cand.color);

      const label = document.createElement('span');
      label.className = 'cand-label';
      label.textContent = 'Корешок #' + (index + 1);

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'cand-btn';
      btn.textContent = 'Добавить';
      btn.addEventListener('click', function () { openNewFromCandidate(cand); });

      chip.appendChild(swatch);
      chip.appendChild(label);
      chip.appendChild(btn);
      candListEl.appendChild(chip);
    });

    if (state.candidates.length > MAX_CHIPS) {
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'cand-btn';
      toggle.style.alignSelf = 'center';
      toggle.textContent = state.candExpanded
        ? 'Свернуть'
        : '+ ещё ' + (state.candidates.length - MAX_CHIPS);
      toggle.addEventListener('click', function () {
        state.candExpanded = !state.candExpanded;
        renderCandidates();
      });
      candListEl.appendChild(toggle);
    }
  }

  function renderStats() {
    const books = state.books;
    const total = books.length;
    const read = books.filter(function (b) { return b.status === 'read'; }).length;
    const reading = books.filter(function (b) { return b.status === 'reading'; }).length;
    const unread = total - read - reading;

    const authors = {};
    books.forEach(function (b) {
      const name = (b.author || '').trim();
      if (name) authors[name] = (authors[name] || 0) + 1;
    });
    const authorNames = Object.keys(authors);

    const cards = [
      { value: total, label: plural(total, 'книга', 'книги', 'книг') + ' всего' },
      { value: read, label: 'прочитано' },
      { value: reading, label: 'читаю сейчас' },
      { value: authorNames.length, label: plural(authorNames.length, 'автор', 'автора', 'авторов') },
    ];

    statsEl.innerHTML = '';
    cards.forEach(function (card) {
      const el = document.createElement('div');
      el.className = 'stat';
      const b = document.createElement('b');
      b.textContent = String(card.value);
      const span = document.createElement('span');
      span.textContent = card.label;
      el.appendChild(b);
      el.appendChild(span);
      statsEl.appendChild(el);
    });

    if (unread > 0) {
      const el = document.createElement('div');
      el.className = 'stat';
      const b = document.createElement('b');
      b.textContent = String(unread);
      const span = document.createElement('span');
      span.textContent = 'не прочитано';
      el.appendChild(b);
      el.appendChild(span);
      statsEl.appendChild(el);
    }

    const top = authorNames
      .map(function (name) { return { name: name, count: authors[name] }; })
      .sort(function (a, b) { return b.count - a.count || a.name.localeCompare(b.name, 'ru'); })
      .slice(0, 6);

    topAuthorsEl.innerHTML = '';
    top.forEach(function (item) {
      const chip = document.createElement('span');
      chip.className = 'author-chip';
      chip.textContent = item.count > 1 ? item.name + ' · ' + item.count : item.name;
      topAuthorsEl.appendChild(chip);
    });
  }

  function applySearch() {
    const query = (searchEl.value || '').trim().toLowerCase();
    const spines = shelfEl.querySelectorAll('.spine');

    let visible = 0;
    state.books.forEach(function (book) {
      const haystack = [book.title, book.author, book.genre].filter(Boolean).join(' ').toLowerCase();
      const match = !query || haystack.indexOf(query) !== -1;
      const el = shelfEl.querySelector('.spine[data-id="' + book.id + '"]');
      if (el) el.classList.toggle('dim', !match);
      if (match) visible += 1;
    });

    if (!query) {
      searchInfo.textContent = '';
    } else {
      searchInfo.textContent = 'Поиск «' + searchEl.value.trim() + '»: найдено '
        + visible + ' из ' + spines.length;
    }
  }

  function renderAll() {
    sortBooks();
    renderShelf();
    renderOverlay();
    renderCandidates();
    renderStats();
    applySearch();
  }

  /* -------------------------------------------------------------- модалка */

  function setColor(color) {
    const value = normalizeColor(color).toLowerCase();
    colorInput.value = value;
    colorSwatch.style.background = value;
  }

  function openModal(book, prefill) {
    const p = prefill || {};
    const source = book || {};
    state.editingId = book ? book.id : null;

    modalTitle.textContent = book ? 'Карточка книги' : 'Новая книга';

    $('#f_title').value = source.title || '';
    $('#f_author').value = source.author || '';
    $('#f_genre').value = source.genre || '';
    $('#f_year').value = source.year || '';
    $('#f_status').value = source.status || 'unread';
    $('#f_rating').value = String(source.rating || 0);
    $('#f_note').value = source.note || '';

    setColor(source.color || p.color || '#6b5b4a');

    $('#f_candidate').value = p.candidate_id ? String(p.candidate_id) : '';
    $('#f_x').value = source.x != null ? source.x : (p.x != null ? p.x : '');
    $('#f_y').value = source.y != null ? source.y : (p.y != null ? p.y : '');
    $('#f_w').value = source.w != null ? source.w : (p.w != null ? p.w : '');
    $('#f_h').value = source.h != null ? source.h : (p.h != null ? p.h : '');

    deleteBookBtn.classList.toggle('hidden', !book);
    modal.classList.remove('hidden');
    document.body.classList.add('modal-open');
    setTimeout(function () { $('#f_title').focus(); }, 60);
  }

  function openNewFromCandidate(cand) {
    openModal(null, {
      color: cand.color,
      x: cand.x, y: cand.y, w: cand.w, h: cand.h,
      candidate_id: cand.id,
    });
  }

  function openEdit(book) {
    openModal(book, null);
  }

  function closeModal() {
    modal.classList.add('hidden');
    document.body.classList.remove('modal-open');
    state.editingId = null;
  }

  /* ---------------------------------------------------------- сохранение */

  form.addEventListener('submit', async function (event) {
    event.preventDefault();

    const title = $('#f_title').value.trim();
    if (!title) {
      $('#f_title').focus();
      toast('Название книги обязательно');
      return;
    }

    const payload = {
      title: title,
      author: $('#f_author').value.trim(),
      genre: $('#f_genre').value.trim(),
      year: $('#f_year').value ? Number($('#f_year').value) : null,
      status: $('#f_status').value,
      rating: Number($('#f_rating').value),
      note: $('#f_note').value.trim(),
      color: colorInput.value,
    };

    ['x', 'y', 'w', 'h'].forEach(function (key) {
      const raw = $('#f_' + key).value;
      payload[key] = raw === '' ? null : Number(raw);
    });

    try {
      if (state.editingId) {
        const res = await api('/api/books/' + state.editingId, {
          method: 'PATCH',
          body: JSON.stringify(payload),
        });
        state.books = state.books.map(function (b) {
          return b.id === res.book.id ? res.book : b;
        });
        toast('Книга обновлена');
      } else {
        const candidateId = $('#f_candidate').value;
        if (candidateId) payload.candidate_id = Number(candidateId);
        const res = await api('/api/shelves/' + SHELF_ID + '/books', {
          method: 'POST',
          body: JSON.stringify(payload),
        });
        state.books.push(res.book);
        if (candidateId) {
          state.candidates = state.candidates.filter(function (c) {
            return c.id !== Number(candidateId);
          });
        }
        toast('Книга добавлена на полку');
      }
      closeModal();
      renderAll();
    } catch (err) {
      toast(err.message);
    }
  });

  deleteBookBtn.addEventListener('click', async function () {
    if (!state.editingId) return;
    if (!window.confirm('Удалить книгу с полки?')) return;
    try {
      await api('/api/books/' + state.editingId, { method: 'DELETE' });
      state.books = state.books.filter(function (b) { return b.id !== state.editingId; });
      closeModal();
      renderAll();
      toast('Книга удалена');
    } catch (err) {
      toast(err.message);
    }
  });

  $('#cancelModal').addEventListener('click', closeModal);
  modal.addEventListener('click', function (event) {
    if (event.target === modal) closeModal();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && !modal.classList.contains('hidden')) closeModal();
  });

  colorInput.addEventListener('input', function () {
    colorSwatch.style.background = colorInput.value;
  });

  $('#addBook').addEventListener('click', function () { openModal(null, null); });

  /* ------------------------------------------------------------ выделение */

  let pickStart = null;
  let sampleCanvas = null;

  function ensureSampleCanvas() {
    if (sampleCanvas) return sampleCanvas;
    if (!photoImg.naturalWidth || !photoImg.naturalHeight) return null;
    const canvas = document.createElement('canvas');
    canvas.width = photoImg.naturalWidth;
    canvas.height = photoImg.naturalHeight;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(photoImg, 0, 0);
    sampleCanvas = canvas;
    return canvas;
  }

  function sampleAverage(nx, ny, nw, nh) {
    const canvas = ensureSampleCanvas();
    if (!canvas) return '#6b5b4a';
    const sx = Math.max(0, Math.floor(nx * canvas.width));
    const sy = Math.max(0, Math.floor(ny * canvas.height));
    const sw = Math.max(1, Math.floor(nw * canvas.width));
    const sh = Math.max(1, Math.floor(nh * canvas.height));
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    let data;
    try {
      data = ctx.getImageData(sx, sy, sw, sh).data;
    } catch (err) {
      return '#6b5b4a';
    }
    const total = data.length / 4;
    const step = Math.max(1, Math.floor(total / 4000));
    let r = 0, g = 0, b = 0, count = 0;
    for (let i = 0; i < total; i += step) {
      const o = i * 4;
      r += data[o]; g += data[o + 1]; b += data[o + 2];
      count += 1;
    }
    if (!count) return '#6b5b4a';
    return rgbToHex(r / count, g / count, b / count);
  }

  function setPickMode(on) {
    state.pickMode = on;
    photoWrap.classList.toggle('picking', on);
    pickToggle.classList.toggle('primary', on);
    pickToggle.textContent = on ? 'Отменить выделение' : 'Выделить книгу вручную';
    pickHint.textContent = on
      ? 'Обведи корешок книги мышкой на фото — откроется карточка с автоматически подобранным цветом.'
      : 'Зелёные рамки — найденные корешки, нажми на рамку, чтобы добавить книгу. Если рамок нет или они неточные — включи «Выделить книгу вручную» и обведи корешок мышкой.';
  }

  pickToggle.addEventListener('click', function () { setPickMode(!state.pickMode); });

  function pointInPhoto(event) {
    const rect = photoImg.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(rect.width, event.clientX - rect.left)),
      y: Math.max(0, Math.min(rect.height, event.clientY - rect.top)),
      width: rect.width,
      height: rect.height,
    };
  }

  photoWrap.addEventListener('pointerdown', function (event) {
    if (!state.pickMode || event.button !== 0) return;
    event.preventDefault();
    const point = pointInPhoto(event);
    pickStart = point;
    pickRect.classList.remove('hidden');
    pickRect.style.left = point.x + 'px';
    pickRect.style.top = point.y + 'px';
    pickRect.style.width = '0px';
    pickRect.style.height = '0px';
    photoWrap.setPointerCapture(event.pointerId);
  });

  photoWrap.addEventListener('pointermove', function (event) {
    if (!pickStart) return;
    const point = pointInPhoto(event);
    const left = Math.min(pickStart.x, point.x);
    const top = Math.min(pickStart.y, point.y);
    pickRect.style.left = left + 'px';
    pickRect.style.top = top + 'px';
    pickRect.style.width = Math.abs(point.x - pickStart.x) + 'px';
    pickRect.style.height = Math.abs(point.y - pickStart.y) + 'px';
  });

  photoWrap.addEventListener('pointerup', function (event) {
    if (!pickStart) return;
    const start = pickStart;
    pickStart = null;
    pickRect.classList.add('hidden');

    const point = pointInPhoto(event);
    const width = Math.abs(point.x - start.x);
    const height = Math.abs(point.y - start.y);
    if (width < 8 || height < 20) { setPickMode(false); return; }

    const x = Math.min(start.x, point.x) / start.width;
    const y = Math.min(start.y, point.y) / start.height;
    const w = width / start.width;
    const h = height / start.height;
    const color = sampleAverage(x, y, w, h);

    setPickMode(false);
    openModal(null, { color: color, x: x, y: y, w: w, h: h });
  });

  /* -------------------------------------------------------------- удаление */

  $('#deleteShelf').addEventListener('click', async function () {
    if (!window.confirm('Удалить полку вместе со всеми книгами? Это действие необратимо.')) return;
    try {
      await api('/api/shelves/' + SHELF_ID, { method: 'DELETE' });
      window.location.href = '/';
    } catch (err) {
      toast(err.message);
    }
  });

  $('#redetect').addEventListener('click', async function () {
    if (!window.confirm('Заново найти корешки на фото? Уже добавленные книги останутся.')) return;
    try {
      const res = await api('/api/shelves/' + SHELF_ID + '/detect', { method: 'POST' });
      state.candidates = res.candidates || [];
      state.candExpanded = false;
      renderOverlay();
      renderCandidates();
      toast('Найдено корешков: ' + res.count);
    } catch (err) {
      toast(err.message);
    }
  });

  /* ----------------------------------------------------------------- старт */

  searchEl.addEventListener('input', applySearch);
  renderAll();
})();
