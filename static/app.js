/* «Полка» — интерактивная полка: раскладка корешков, карточка книги, OCR. */

(() => {
  "use strict";

  const books = JSON.parse(document.getElementById("initialData").textContent || "[]");
  const OCR_AVAILABLE = Boolean(window.OCR_AVAILABLE);
  const $ = (id) => document.getElementById(id);

  const el = {
    rows: $("shelfRows"),
    empty: $("shelfEmpty"),
    filterEmpty: $("filterEmpty"),
    stats: $("stats"),
    search: $("search"),
    searchInfo: $("searchInfo"),
    sortBy: $("sortBy"),
    sortDirBtn: $("sortDirBtn"),
    filterStatus: $("filterStatus"),
    filterGenre: $("filterGenre"),
    resetFiltersBtn: $("resetFiltersBtn"),
    filterEmptyResetBtn: $("filterEmptyResetBtn"),
    about: $("aboutPanel"),
    genres: $("genreChips"),
    authors: $("topAuthors"),
    ocrHint: $("ocrHint"),
    modal: $("bookModal"),
    modalTitle: $("modalTitle"),
    photoBlock: $("photoBlock"),
    dropzone: $("dropzone"),
    dropInner: $("dropInner"),
    preview: $("dropPreview"),
    previewImg: $("previewImg"),
    ocrNote: $("ocrNote"),
    ocrStatus: $("ocrStatus"),
    replacePhoto: $("replacePhotoBtn"),
    manualFrameBtn: $("manualFrameBtn"),
    multiDetectBtn: $("multiDetectBtn"),
    frameEditor: $("frameEditor"),
    frameStage: $("frameStage"),
    frameImg: $("frameImg"),
    frameBox: $("frameBox"),
    cancelFrameBtn: $("cancelFrameBtn"),
    applyFrameBtn: $("applyFrameBtn"),
    batchPanel: $("batchPanel"),
    batchList: $("batchList"),
    batchProgress: $("batchProgress"),
    batchAddBtn: $("batchAddBtn"),
    batchClearBtn: $("batchClearBtn"),
    lookupBtn: $("lookupBtn"),
    lookupStatus: $("lookupStatus"),
    lookupResults: $("lookupResults"),
    coverPreview: $("coverPreview"),
    coverImg: $("coverImg"),
    removeCoverBtn: $("removeCoverBtn"),
    photoInput: $("photoInput"),
    form: $("bookForm"),
    title: $("fTitle"),
    author: $("fAuthor"),
    genre: $("fGenre"),
    year: $("fYear"),
    note: $("fNote"),
    color: $("fColor"),
    statusGroup: $("statusGroup"),
    ratingGroup: $("ratingGroup"),
    save: $("saveBookBtn"),
    cancel: $("cancelBtn"),
    del: $("deleteBookBtn"),
    add: $("addBookBtn"),
    emptyAdd: $("emptyAddBtn"),
    toast: $("toast"),
  };

  const PREFS_KEY = "shelf.prefs.v1";
  const savedPrefs = (() => {
    try { return JSON.parse(localStorage.getItem(PREFS_KEY) || "{}"); }
    catch (_) { return {}; }
  })();

  const state = {
    mode: "add",
    editId: null,
    status: "unread",
    rating: 0,
    pending: null,
    busy: false,
    query: "",
    lastFile: null,
    frameBox: null, // {x1,y1,x2,y2} normalized
    frameDrag: null,
    sortBy: ["manual", "title", "author", "year", "rating"].includes(savedPrefs.sortBy) ? savedPrefs.sortBy : "manual",
    sortDir: savedPrefs.sortDir === "desc" ? "desc" : "asc",
    filterStatus: ["all", "unread", "reading", "read"].includes(savedPrefs.filterStatus) ? savedPrefs.filterStatus : "all",
    filterGenre: typeof savedPrefs.filterGenre === "string" ? savedPrefs.filterGenre : "all",
    drag: null,
    suppressClickUntil: 0,
    batch: [],
    cover: null, // local filename or external url (downloaded on save)
  };

  /* ---------------------------------------------------------- утилиты */

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function shade(hex, amount) {
    const raw = String(hex || "").replace("#", "");
    if (!/^[0-9a-f]{6}$/i.test(raw)) return "#6b5b4a";
    const num = parseInt(raw, 16);
    let r = (num >> 16) & 255;
    let g = (num >> 8) & 255;
    let b = num & 255;
    if (amount >= 0) {
      r = Math.round(r + (255 - r) * amount);
      g = Math.round(g + (255 - g) * amount);
      b = Math.round(b + (255 - b) * amount);
    } else {
      r = Math.round(r * (1 + amount));
      g = Math.round(g * (1 + amount));
      b = Math.round(b * (1 + amount));
    }
    return "#" + [r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("");
  }

  function luminance(hex) {
    const raw = String(hex || "").replace("#", "");
    if (!/^[0-9a-f]{6}$/i.test(raw)) return 0.35;
    const num = parseInt(raw, 16);
    const r = ((num >> 16) & 255) / 255;
    const g = ((num >> 8) & 255) / 255;
    const b = (num & 255) / 255;
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }

  function plural(n, one, few, many) {
    const n10 = n % 10;
    const n100 = n % 100;
    if (n10 === 1 && n100 !== 11) return one;
    if (n10 >= 2 && n10 <= 4 && !(n100 >= 12 && n100 <= 14)) return few;
    return many;
  }

  let toastTimer = null;
  function toast(message) {
    el.toast.textContent = message;
    el.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.add("hidden"), 2800);
  }

  async function api(url, method = "GET", body = null) {
    const options = { method, headers: {} };
    if (body !== null) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const res = await fetch(url, options);
    let data = {};
    try { data = await res.json(); } catch (_) { /* ignore */ }
    if (!res.ok) throw new Error(data.error || "Что-то пошло не так");
    return data;
  }

  /* ---------------------------------------------------------- полка */

  function spineWidth(aspect, rowH) {
    const ratio = clamp(Number(aspect) || 0.12, 0.05, 0.5);
    return Math.round(clamp(rowH * ratio * 2.6, 30, 100));
  }

  function makeSpine(book, width, height) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "spine";
    button.dataset.id = book.id;
    button.style.width = width + "px";
    button.style.height = height + "px";

    const color = /^#[0-9a-f]{6}$/i.test(book.color || "") ? book.color : "#6b5b4a";
    button.style.background =
      `linear-gradient(180deg, ${shade(color, 0.18)}, ${color} 62%, ${shade(color, -0.25)})`;
    button.style.color = luminance(color) < 0.55 ? "#f6efe2" : "#2a2017";
    button.title = book.author ? `${book.title} — ${book.author}` : book.title;

    const label = document.createElement("span");
    label.textContent = book.title;
    const strip = document.createElement("i");
    strip.className = "status-strip " + (book.status || "unread");
    button.append(label, strip);
    button.addEventListener("click", (event) => {
      if (Date.now() < state.suppressClickUntil) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      if (state.drag && state.drag.started) return;
      openEdit(book.id);
    });
    bindSpineDrag(button, book);
    return button;
  }

  function savePrefs() {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify({
        sortBy: state.sortBy,
        sortDir: state.sortDir,
        filterStatus: state.filterStatus,
        filterGenre: state.filterGenre,
      }));
    } catch (_) { /* ignore */ }
  }

  function matchesQuery(book, q) {
    if (!q) return true;
    const haystack = [book.title, book.author, book.genre, book.ocr_text]
      .filter(Boolean).join(" ").toLowerCase();
    return haystack.includes(q);
  }

  function matchesFilters(book) {
    if (state.filterStatus !== "all" && book.status !== state.filterStatus) return false;
    if (state.filterGenre !== "all" && (book.genre || "").trim() !== state.filterGenre) return false;
    return true;
  }

  function sortedBooks(list) {
    const dir = state.sortDir === "desc" ? -1 : 1;
    const arr = list.slice();
    const byTitle = (a, b) => (a.title || "").localeCompare(b.title || "", "ru", { sensitivity: "base" });
    const byAuthor = (a, b) => {
      const aa = (a.author || "").trim();
      const bb = (b.author || "").trim();
      if (!aa && !bb) return byTitle(a, b);
      if (!aa) return 1;
      if (!bb) return -1;
      return aa.localeCompare(bb, "ru", { sensitivity: "base" }) || byTitle(a, b);
    };
    const byYear = (a, b) => {
      const ya = Number(a.year) || 0;
      const yb = Number(b.year) || 0;
      if (!ya && !yb) return byTitle(a, b);
      if (!ya) return 1;
      if (!yb) return -1;
      return (ya - yb) * dir || byTitle(a, b);
    };
    const byRating = (a, b) => ((Number(a.rating) || 0) - (Number(b.rating) || 0)) * dir || byTitle(a, b);

    if (state.sortBy === "title") arr.sort((a, b) => byTitle(a, b) * dir);
    else if (state.sortBy === "author") arr.sort(byAuthor);
    else if (state.sortBy === "year") arr.sort(byYear);
    else if (state.sortBy === "rating") arr.sort(byRating);
    // manual: keep original order (books array order)
    if (state.sortBy === "author" && state.sortDir === "desc") arr.reverse();
    return arr;
  }

  function visibleBooks() {
    const q = state.query.trim().toLowerCase();
    return sortedBooks(books.filter((b) => matchesFilters(b) && matchesQuery(b, q)));
  }

  function refreshGenreOptions() {
    const genres = countBy("genre").map(([g]) => g);
    const current = state.filterGenre;
    el.filterGenre.textContent = "";
    const allOpt = document.createElement("option");
    allOpt.value = "all";
    allOpt.textContent = "Все жанры";
    el.filterGenre.appendChild(allOpt);
    for (const g of genres) {
      const opt = document.createElement("option");
      opt.value = g;
      opt.textContent = g;
      el.filterGenre.appendChild(opt);
    }
    // keep selection if still present
    if (current !== "all" && !genres.includes(current)) {
      const opt = document.createElement("option");
      opt.value = current;
      opt.textContent = current;
      el.filterGenre.appendChild(opt);
    }
    el.filterGenre.value = current;
    if (el.filterGenre.value !== current) state.filterGenre = "all";
  }

  function syncControls() {
    el.sortBy.value = state.sortBy;
    el.filterStatus.value = state.filterStatus;
    el.filterGenre.value = state.filterGenre;
    el.sortDirBtn.textContent = state.sortDir === "desc" ? "↓" : "↑";
    el.sortDirBtn.title = state.sortDir === "desc" ? "По убыванию" : "По возрастанию";
    const hasFilters = state.filterStatus !== "all" || state.filterGenre !== "all" || Boolean(state.query.trim()) || state.sortBy !== "manual";
    el.resetFiltersBtn.classList.toggle("hidden", !(state.filterStatus !== "all" || state.filterGenre !== "all" || Boolean(state.query.trim())));
  }

  function renderShelf() {
    el.rows.querySelectorAll(".shelf-row").forEach((node) => node.remove());

    const list = visibleBooks();
    const q = state.query.trim();
    const filteredActive = state.filterStatus !== "all" || state.filterGenre !== "all" || Boolean(q);

    if (!books.length) {
      el.empty.classList.remove("hidden");
      el.filterEmpty.classList.add("hidden");
      el.rows.classList.add("hidden");
      el.searchInfo.textContent = "";
      return;
    }

    if (!list.length) {
      el.empty.classList.add("hidden");
      el.filterEmpty.classList.remove("hidden");
      el.rows.classList.add("hidden");
      el.searchInfo.textContent = `Найдено: 0 из ${books.length}`;
      return;
    }

    el.empty.classList.add("hidden");
    el.filterEmpty.classList.add("hidden");
    el.rows.classList.remove("hidden");

    const width = el.rows.clientWidth || 900;
    const rowH = width < 560 ? 150 : width < 860 ? 185 : 225;
    const gap = 3;
    const reserve = 34;
    const rows = [];
    let current = [];
    let used = 0;

    for (const book of list) {
      const w = spineWidth(book.aspect, rowH);
      if (current.length && used + w + gap + reserve > width) {
        rows.push(current);
        current = [];
        used = 0;
      }
      current.push({ book, w });
      used += w + gap;
    }
    if (current.length) rows.push(current);

    for (const row of rows) {
      const rowEl = document.createElement("div");
      rowEl.className = "shelf-row";

      const booksEl = document.createElement("div");
      booksEl.className = "books";
      for (const { book, w } of row) booksEl.appendChild(makeSpine(book, w, rowH));

      const bookend = document.createElement("div");
      bookend.className = "bookend";
      booksEl.appendChild(bookend);

      const board = document.createElement("div");
      board.className = "shelf-board";

      rowEl.append(booksEl, board);
      el.rows.appendChild(rowEl);
    }

    if (filteredActive) {
      el.searchInfo.textContent = `Найдено: ${list.length} из ${books.length}`;
    } else {
      el.searchInfo.textContent = "";
    }
  }

  function applySearch(query) {
    state.query = query || "";
    syncControls();
    renderShelf();
  }

  function countBy(field) {
    const map = new Map();
    for (const book of books) {
      const value = String(book[field] || "").trim();
      if (!value) continue;
      map.set(value, (map.get(value) || 0) + 1);
    }
    return [...map.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "ru"));
  }

  function renderStats() {
    const total = books.length;
    const read = books.filter((b) => b.status === "read").length;
    const reading = books.filter((b) => b.status === "reading").length;
    const authors = new Set(books.map((b) => (b.author || "").trim()).filter(Boolean)).size;

    const items = [
      [total, plural(total, "книга", "книги", "книг")],
      [read, "прочитано"],
      [reading, "читаю"],
      [authors, plural(authors, "автор", "автора", "авторов")],
    ];

    el.stats.textContent = "";
    for (const [value, label] of items) {
      const card = document.createElement("div");
      card.className = "stat";
      const b = document.createElement("b");
      b.textContent = value;
      const span = document.createElement("span");
      span.textContent = label;
      card.append(b, span);
      el.stats.appendChild(card);
    }
  }

  function renderAbout() {
    if (!books.length) {
      el.about.classList.add("hidden");
      return;
    }
    el.about.classList.remove("hidden");

    el.genres.textContent = "";
    for (const [genre, count] of countBy("genre").slice(0, 12)) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.append(document.createTextNode(genre));
      const b = document.createElement("b");
      b.textContent = count;
      chip.append(b);
      el.genres.appendChild(chip);
    }

    el.authors.textContent = "";
    for (const [author, count] of countBy("author").slice(0, 8)) {
      const chip = document.createElement("span");
      chip.className = "author-chip";
      const b = document.createElement("b");
      b.textContent = author;
      chip.append(b, document.createTextNode(` · ${count}`));
      el.authors.appendChild(chip);
    }

    el.ocrHint.textContent = OCR_AVAILABLE
      ? "Текст с корешка распознаётся автоматически"
      : "Автораспознавание текста недоступно — впиши название вручную";
  }

  function renderAll() {
    renderStats();
    refreshGenreOptions();
    syncControls();
    renderShelf();
    renderAbout();
  }

  /* ---------------------------------------------------------- модалка */

  function openModal() {
    el.modal.classList.remove("hidden");
    document.body.classList.add("modal-open");
  }

  function closeModal() {
    el.modal.classList.add("hidden");
    document.body.classList.remove("modal-open");
    el.photoInput.value = "";
    el.ocrStatus.classList.add("hidden");
  }

  function setStatus(status) {
    state.status = status;
    for (const btn of el.statusGroup.querySelectorAll("button")) {
      btn.classList.toggle("active", btn.dataset.status === status);
    }
  }

  function setRating(rating) {
    state.rating = rating;
    for (const btn of el.ratingGroup.querySelectorAll("button")) {
      btn.classList.toggle("active", Number(btn.dataset.rating) <= rating);
    }
  }

  function resetForm() {
    el.form.reset();
    el.title.value = "";
    el.author.value = "";
    el.genre.value = "";
    el.year.value = "";
    el.note.value = "";
    el.color.value = "#5b6b8c";
    el.previewImg.removeAttribute("src");
    el.frameImg.removeAttribute("src");
    el.frameImg.dataset.src = "";
    el.ocrNote.textContent = "";
    el.ocrStatus.classList.add("hidden");
    el.photoBlock.classList.remove("hidden");
    el.dropzone.classList.remove("hidden");
    el.preview.classList.add("hidden");
    el.frameEditor.classList.add("hidden");
    el.replacePhoto.classList.remove("hidden");
    el.manualFrameBtn.classList.remove("hidden");
    el.multiDetectBtn.classList.remove("hidden");
    state.pending = null;
    state.lastFile = null;
    state.frameBox = null;
    state.frameDrag = null;
    clearBatch();
    state.cover = null;
    el.coverPreview.classList.add("hidden");
    el.coverImg.removeAttribute("src");
    el.lookupResults.classList.add("hidden");
    el.lookupResults.textContent = "";
    el.lookupStatus.textContent = "";
  }

  function openAdd() {
    state.mode = "add";
    state.editId = null;
    resetForm();
    setStatus("unread");
    setRating(0);
    el.modalTitle.textContent = "Новая книга";
    el.save.textContent = "Добавить на полку";
    el.del.classList.add("hidden");

    if (!OCR_AVAILABLE) {
      el.dropInner.querySelector(".drop-sub").textContent =
        "Название впиши вручную — распознавание текста недоступно";
    }
    openModal();
    setTimeout(() => el.title.focus(), 60);
  }

  function openEdit(id) {
    const book = books.find((b) => b.id === id);
    if (!book) return;

    state.mode = "edit";
    state.editId = id;
    resetForm();

    el.title.value = book.title || "";
    el.author.value = book.author || "";
    el.genre.value = book.genre || "";
    el.year.value = book.year || "";
    el.note.value = book.note || "";
    el.color.value = /^#[0-9a-f]{6}$/i.test(book.color || "") ? book.color : "#5b6b8c";
    setStatus(book.status || "unread");
    setRating(Number(book.rating) || 0);
    state.cover = book.cover || null;
    if (state.cover) {
      el.coverImg.src = `/static/uploads/books/${state.cover}`;
      el.coverPreview.classList.remove("hidden");
    }

    el.modalTitle.textContent = "Книга";
    el.save.textContent = "Сохранить";
    el.del.classList.remove("hidden");

    if (book.photo) {
      el.dropzone.classList.add("hidden");
      el.preview.classList.remove("hidden");
      el.previewImg.src = `/static/uploads/books/${book.photo}`;
      el.replacePhoto.classList.add("hidden");
      el.manualFrameBtn.classList.add("hidden");
      el.multiDetectBtn.classList.add("hidden");
      if (book.ocr_text) {
        const b = document.createElement("b");
        b.textContent = "Распознано: ";
        el.ocrNote.append(b, document.createTextNode(`«${book.ocr_text}»`));
      }
    } else {
      el.photoBlock.classList.add("hidden");
    }

    openModal();
  }

  /* ---------------------------------------------------------- ручная рамка */

  function clampBox(box) {
    const minSize = 0.02;
    let x1 = clamp(box.x1, 0, 1);
    let y1 = clamp(box.y1, 0, 1);
    let x2 = clamp(box.x2, 0, 1);
    let y2 = clamp(box.y2, 0, 1);
    if (x2 - x1 < minSize) x2 = Math.min(1, x1 + minSize);
    if (y2 - y1 < minSize) y2 = Math.min(1, y1 + minSize);
    x1 = clamp(x1, 0, 1 - minSize);
    y1 = clamp(y1, 0, 1 - minSize);
    x2 = clamp(x2, minSize, 1);
    y2 = clamp(y2, minSize, 1);
    if (x2 <= x1) x2 = Math.min(1, x1 + minSize);
    if (y2 <= y1) y2 = Math.min(1, y1 + minSize);
    return { x1, y1, x2, y2 };
  }

  function defaultFrameBox() {
    return { x1: 0.18, y1: 0.12, x2: 0.82, y2: 0.88 };
  }

  function renderFrameBox() {
    const box = state.frameBox || defaultFrameBox();
    el.frameBox.style.left = (box.x1 * 100) + "%";
    el.frameBox.style.top = (box.y1 * 100) + "%";
    el.frameBox.style.width = ((box.x2 - box.x1) * 100) + "%";
    el.frameBox.style.height = ((box.y2 - box.y1) * 100) + "%";
  }

  function showFrameEditor() {
    if (!state.lastFile) {
      toast("Сначала выбери фото корешка");
      return;
    }
    const src = (state.pending && state.pending.preview) || el.frameImg.dataset.src || "";
    if (!src) {
      toast("Нет превью для обводки — загрузи фото ещё раз");
      return;
    }
    el.frameImg.src = src;
    if (!state.frameBox) state.frameBox = (state.pending && state.pending.box) || defaultFrameBox();
    renderFrameBox();
    el.frameEditor.classList.remove("hidden");
    el.preview.classList.add("hidden");
  }

  function hideFrameEditor() {
    el.frameEditor.classList.add("hidden");
    if (state.pending && state.pending.url) {
      el.preview.classList.remove("hidden");
    }
  }

  function framePoint(event) {
    const rect = el.frameStage.getBoundingClientRect();
    const x = clamp((event.clientX - rect.left) / rect.width, 0, 1);
    const y = clamp((event.clientY - rect.top) / rect.height, 0, 1);
    return { x, y };
  }

  function startFrameDrag(event) {
    if (el.frameEditor.classList.contains("hidden")) return;
    event.preventDefault();
    const point = framePoint(event);
    const handle = event.target.dataset.handle || null;
    const box = clampBox(state.frameBox || defaultFrameBox());
    state.frameBox = box;

    let mode = "draw";
    if (handle) {
      mode = "resize-" + handle;
    } else if (
      point.x >= box.x1 && point.x <= box.x2 &&
      point.y >= box.y1 && point.y <= box.y2
    ) {
      mode = "move";
    } else {
      // start drawing a new box
      state.frameBox = { x1: point.x, y1: point.y, x2: point.x, y2: point.y };
      mode = "draw";
    }

    state.frameDrag = {
      mode,
      startX: point.x,
      startY: point.y,
      startBox: { ...state.frameBox },
      pointerId: event.pointerId,
    };
    el.frameStage.setPointerCapture(event.pointerId);
    renderFrameBox();
  }

  function moveFrameDrag(event) {
    const drag = state.frameDrag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const point = framePoint(event);
    const dx = point.x - drag.startX;
    const dy = point.y - drag.startY;
    const b = drag.startBox;
    let next = { ...b };

    if (drag.mode === "move") {
      const w = b.x2 - b.x1;
      const h = b.y2 - b.y1;
      let nx1 = b.x1 + dx;
      let ny1 = b.y1 + dy;
      nx1 = clamp(nx1, 0, 1 - w);
      ny1 = clamp(ny1, 0, 1 - h);
      next = { x1: nx1, y1: ny1, x2: nx1 + w, y2: ny1 + h };
    } else if (drag.mode === "draw") {
      next = {
        x1: Math.min(drag.startX, point.x),
        y1: Math.min(drag.startY, point.y),
        x2: Math.max(drag.startX, point.x),
        y2: Math.max(drag.startY, point.y),
      };
    } else if (drag.mode === "resize-nw") {
      next = { x1: b.x1 + dx, y1: b.y1 + dy, x2: b.x2, y2: b.y2 };
    } else if (drag.mode === "resize-ne") {
      next = { x1: b.x1, y1: b.y1 + dy, x2: b.x2 + dx, y2: b.y2 };
    } else if (drag.mode === "resize-sw") {
      next = { x1: b.x1 + dx, y1: b.y1, x2: b.x2, y2: b.y2 + dy };
    } else if (drag.mode === "resize-se") {
      next = { x1: b.x1, y1: b.y1, x2: b.x2 + dx, y2: b.y2 + dy };
    }

    // normalize in case of flipped resize
    next = {
      x1: Math.min(next.x1, next.x2),
      y1: Math.min(next.y1, next.y2),
      x2: Math.max(next.x1, next.x2),
      y2: Math.max(next.y1, next.y2),
    };
    state.frameBox = clampBox(next);
    renderFrameBox();
  }

  function endFrameDrag(event) {
    if (!state.frameDrag || state.frameDrag.pointerId !== event.pointerId) return;
    // if box is too small (a click), keep previous/default
    const b = state.frameBox;
    if (b && (b.x2 - b.x1 < 0.02 || b.y2 - b.y1 < 0.02)) {
      state.frameBox = clampBox(state.frameDrag.startBox);
      renderFrameBox();
    }
    state.frameDrag = null;
  }

  function renderBatch() {
    el.batchList.textContent = "";
    if (!state.batch.length) {
      el.batchPanel.classList.add("hidden");
      el.batchProgress.textContent = "";
      return;
    }
    el.batchPanel.classList.remove("hidden");
    const selected = state.batch.filter((x) => x.selected).length;
    el.batchProgress.textContent = `${selected} из ${state.batch.length} выбрано`;

    for (const item of state.batch) {
      const row = document.createElement("div");
      row.className = "batch-item";

      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = item.selected;
      cb.addEventListener("change", () => {
        item.selected = cb.checked;
        renderBatch();
      });

      const img = document.createElement("img");
      img.className = "batch-thumb";
      img.src = item.url || "";
      img.alt = "Корешок";

      const fields = document.createElement("div");
      fields.className = "batch-fields";
      const title = document.createElement("input");
      title.className = "batch-title-input";
      title.value = item.title || "";
      title.placeholder = "Название книги";
      title.addEventListener("input", () => { item.title = title.value; });
      const meta = document.createElement("div");
      meta.className = "batch-meta";
      const bits = [];
      if (item.detected === false) bits.push("корешок не найден");
      else if (!item.ocr) bits.push("текст не распознан");
      if (item.color) bits.push(item.color);
      meta.textContent = bits.join(" · ") || "готово к добавлению";
      fields.append(title, meta);

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "batch-remove";
      remove.title = "Убрать";
      remove.textContent = "×";
      remove.addEventListener("click", () => {
        state.batch = state.batch.filter((x) => x !== item);
        renderBatch();
      });

      row.append(cb, img, fields, remove);
      el.batchList.appendChild(row);
    }
  }

  function clearBatch() {
    state.batch = [];
    renderBatch();
  }

  async function addBatchSelected() {
    const items = state.batch.filter((x) => x.selected && (x.title || "").trim());
    if (!items.length) {
      toast("Выбери хотя бы одну книгу с названием");
      return;
    }
    el.batchAddBtn.disabled = true;
    let added = 0;
    try {
      for (const item of items) {
        const payload = {
          title: (item.title || "").trim(),
          author: (item.author || "").trim(),
          genre: "",
          year: null,
          status: "unread",
          rating: 0,
          note: "",
          color: item.color || "#5b6b8c",
          aspect: item.aspect || 0.12,
          photo: item.photo || null,
          ocr_text: item.raw_text || item.text || null,
        };
        const data = await api("/api/books", "POST", payload);
        books.push(data.book);
        item._added = true;
        added += 1;
      }
      state.batch = state.batch.filter((x) => !x._added);
      renderAll();
      renderBatch();
      if (!state.batch.length) {
        toast(`Добавлено книг: ${added}`);
        closeModal();
      } else {
        toast(`Добавлено книг: ${added}. Остальные можно поправить или убрать.`);
      }
    } catch (err) {
      renderAll();
      renderBatch();
      toast(err.message || "Не удалось добавить некоторые книги");
    } finally {
      el.batchAddBtn.disabled = false;
    }
  }

  async function recognizeMany(files) {
    const list = [...files].filter((f) => f && f.type.startsWith("image/"));
    if (!list.length) {
      toast("Нужны файлы изображений: JPG, PNG или WebP");
      return;
    }

    // Single file: keep the old detailed flow
    if (list.length === 1) {
      await recognize(list[0], null);
      return;
    }

    clearBatch();
    state.lastFile = null;
    state.pending = null;
    el.dropzone.classList.add("hidden");
    el.preview.classList.add("hidden");
    el.frameEditor.classList.add("hidden");
    el.ocrStatus.classList.remove("hidden");
    el.save.disabled = true;
    state.busy = true;

    let done = 0;
    try {
      for (const file of list) {
        el.ocrStatus.innerHTML = `<span class="spinner"></span> Распознаю ${done + 1} из ${list.length}…`;
        const form = new FormData();
        form.append("photo", file);
        try {
          const res = await fetch("/api/recognize", { method: "POST", body: form });
          let data = {};
          try { data = await res.json(); } catch (_) {}
          if (!res.ok) throw new Error(data.error || "Ошибка распознавания");
          state.batch.push({
            selected: true,
            title: data.title || "",
            author: data.author || "",
            color: data.color || "#5b6b8c",
            aspect: data.aspect || 0.12,
            photo: data.photo || null,
            url: data.url || "",
            text: data.text || "",
            raw_text: data.raw_text || "",
            detected: data.detected,
            ocr: data.ocr,
          });
        } catch (err) {
          state.batch.push({
            selected: false,
            title: "",
            author: "",
            color: "#5b6b8c",
            aspect: 0.12,
            photo: null,
            url: "",
            text: "",
            raw_text: "",
            detected: false,
            ocr: false,
            error: err.message,
          });
        }
        done += 1;
        renderBatch();
      }
      if (!state.batch.length) {
        el.dropzone.classList.remove("hidden");
      }
      el.ocrNote.textContent = "Пакетная загрузка: проверь названия и нажми «Добавить выбранные».";
      el.preview.classList.add("hidden");
      el.dropzone.classList.remove("hidden");
    } finally {
      el.ocrStatus.classList.add("hidden");
      el.ocrStatus.innerHTML = `<span class="spinner"></span> Распознаю текст на корешке…`;
      el.save.disabled = false;
      state.busy = false;
    }
  }

  async function recognize(file, box = null) {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      toast("Нужен файл изображения: JPG, PNG или WebP");
      return;
    }

    clearBatch();
    state.lastFile = file;
    el.ocrStatus.classList.remove("hidden");
    el.dropzone.classList.add("hidden");
    el.preview.classList.add("hidden");
    el.frameEditor.classList.add("hidden");
    el.save.disabled = true;
    state.busy = true;

    try {
      const form = new FormData();
      form.append("photo", file);
      if (box) {
        form.append("box", [box.x1, box.y1, box.x2, box.y2].map((v) => v.toFixed(5)).join(","));
      }
      const res = await fetch("/api/recognize", { method: "POST", body: form });
      let data = {};
      try { data = await res.json(); } catch (_) { /* ignore */ }
      if (!res.ok) throw new Error(data.error || "Не удалось обработать фото");

      state.pending = data;
      state.frameBox = data.box || state.frameBox || defaultFrameBox();
      if (data.preview) el.frameImg.dataset.src = data.preview;

      el.previewImg.src = data.url;
      el.preview.classList.remove("hidden");
      el.dropzone.classList.add("hidden");
      el.replacePhoto.classList.remove("hidden");

      if (data.title) el.title.value = data.title;
      if (data.author && !el.author.value) el.author.value = data.author;
      if (data.color) el.color.value = data.color;

      el.ocrNote.textContent = "";
      if (data.ocr) {
        const b = document.createElement("b");
        b.textContent = "Распознано: ";
        el.ocrNote.append(b, document.createTextNode(`«${data.text}»`));
        if (data.raw_text && data.raw_text !== data.text) {
          const hint = document.createElement("span");
          hint.className = "ocr-raw";
          hint.textContent = ` (исходник: «${data.raw_text}»)`;
          el.ocrNote.append(hint);
        }
      } else if (data.detected) {
        el.ocrNote.textContent =
          "Корешок найден, но текст не распознан — попробуй обвести рамку вручную или впиши название.";
      } else {
        el.ocrNote.textContent =
          "Корешок не найден автоматически — обведи его вручную и нажми «Распознать выделенное».";
      }

      // If auto-detect failed, open frame editor to help user
      if (!data.detected && data.preview) {
        showFrameEditor();
      }
    } catch (err) {
      toast(err.message || "Не удалось обработать фото");
      el.dropzone.classList.remove("hidden");
      el.preview.classList.add("hidden");
    } finally {
      el.ocrStatus.classList.add("hidden");
      el.save.disabled = false;
      state.busy = false;
    }
  }

  /* ---------------------------------------------------------- фото + OCR */

  function openPicker() {
    el.photoInput.click();
  }


  /* ---------------------------------------------------------- сохранение */

  function currentBook() {
    return books.find((b) => b.id === state.editId);
  }

  function collectPayload() {
    const base = state.mode === "edit" ? currentBook() : null;
    return {
      title: el.title.value.trim(),
      author: el.author.value.trim(),
      genre: el.genre.value.trim(),
      year: el.year.value ? Number(el.year.value) : null,
      status: state.status,
      rating: state.rating,
      note: el.note.value.trim(),
      color: el.color.value,
      aspect: state.pending ? state.pending.aspect : (base?.aspect ?? 0.12),
      photo: state.pending ? state.pending.photo : (base?.photo ?? null),
      ocr_text: state.pending
        ? (state.pending.raw_text || state.pending.text || null)
        : (base?.ocr_text ?? null),
      cover: state.cover || null,
    };
  }

  async function saveBook() {
    if (state.busy) return;
    const payload = collectPayload();
    if (!payload.title) {
      toast("Впиши название книги");
      el.title.focus();
      return;
    }

    el.save.disabled = true;
    try {
      if (state.mode === "add") {
        const data = await api("/api/books", "POST", payload);
        books.push(data.book);
        toast("Книга встала на полку");
      } else {
        const data = await api(`/api/books/${state.editId}`, "PATCH", payload);
        const index = books.findIndex((b) => b.id === state.editId);
        if (index !== -1) books[index] = data.book;
        toast("Изменения сохранены");
      }
      closeModal();
      renderAll();
    } catch (err) {
      toast(err.message || "Не удалось сохранить книгу");
    } finally {
      el.save.disabled = false;
    }
  }

  async function deleteBook() {
    const book = currentBook();
    if (!book) return;
    if (!window.confirm(`Удалить «${book.title}» с полки?`)) return;

    el.del.disabled = true;
    try {
      await api(`/api/books/${book.id}`, "DELETE");
      const index = books.findIndex((b) => b.id === book.id);
      if (index !== -1) books.splice(index, 1);
      closeModal();
      renderAll();
      toast("Книга удалена");
    } catch (err) {
      toast(err.message || "Не удалось удалить книгу");
    } finally {
      el.del.disabled = false;
    }
  }

  /* ---------------------------------------------------------- перетаскивание */

  function canDrag() {
    return state.sortBy === "manual"
      && state.filterStatus === "all"
      && state.filterGenre === "all"
      && !state.query.trim()
      && !state.busy;
  }

  function clearDragMarkers() {
    el.rows.querySelectorAll(".spine.drag-over-left,.spine.drag-over-right,.spine.dragging")
      .forEach((n) => n.classList.remove("drag-over-left", "drag-over-right", "dragging"));
  }

  function removeGhost() {
    if (state.drag && state.drag.ghost) {
      state.drag.ghost.remove();
      state.drag.ghost = null;
    }
  }

  function dragPointerPos(event) {
    return { x: event.clientX, y: event.clientY };
  }

  function onWindowDragMove(event) { updateDrag(event); }
  function onWindowDragUp(event) { finishDrag(event); }
  function onWindowDragCancel(event) {
    const drag = state.drag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    cancelDrag();
  }

  function startDrag(event, spine, bookId) {
    if (!canDrag()) return;
    const rect = spine.getBoundingClientRect();
    const ghost = spine.cloneNode(true);
    ghost.className = "spine-ghost";
    ghost.style.width = rect.width + "px";
    ghost.style.height = rect.height + "px";
    ghost.style.left = rect.left + "px";
    ghost.style.top = rect.top + "px";
    ghost.style.background = spine.style.background;
    ghost.style.color = spine.style.color;
    // copy label text only (no status strip duplication issues)
    ghost.textContent = "";
    const label = document.createElement("span");
    label.textContent = (books.find((b) => b.id === bookId) || {}).title || "";
    ghost.appendChild(label);
    document.body.appendChild(ghost);

    spine.classList.add("dragging");
    document.querySelector(".shelf-frame")?.classList.add("drag-active");

    state.drag = {
      bookId,
      source: spine,
      ghost,
      offsetX: event.clientX - rect.left,
      offsetY: event.clientY - rect.top,
      pointerId: event.pointerId,
      started: true,
    };
    state.suppressClickUntil = Date.now() + 800;
    window.addEventListener("pointermove", onWindowDragMove);
    window.addEventListener("pointerup", onWindowDragUp);
    window.addEventListener("pointercancel", onWindowDragCancel);
  }

  function updateDrag(event) {
    const drag = state.drag;
    if (!drag || !drag.started || drag.pointerId !== event.pointerId) return;
    if (drag.ghost) {
      drag.ghost.style.left = (event.clientX - drag.offsetX) + "px";
      drag.ghost.style.top = (event.clientY - drag.offsetY) + "px";
    }

    clearDragMarkers();
    if (drag.source) drag.source.classList.add("dragging");

    const nodes = [...el.rows.querySelectorAll(".spine")].filter((n) => n !== drag.source);
    if (!nodes.length) {
      drag.insertBeforeId = null;
      return;
    }

    // Find insertion point: closest spine by position.
    let target = null;
    let before = true;
    let best = Infinity;
    for (const node of nodes) {
      const r = node.getBoundingClientRect();
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      const d = Math.hypot(event.clientX - cx, event.clientY - cy);
      if (d < best) {
        best = d;
        target = node;
        before = event.clientX < cx;
      }
    }
    if (target) {
      target.classList.add(before ? "drag-over-left" : "drag-over-right");
      drag.insertBeforeId = before ? Number(target.dataset.id) : null;
      drag.insertAfterId = before ? null : Number(target.dataset.id);
    } else {
      drag.insertBeforeId = null;
      drag.insertAfterId = null;
    }
  }

  async function finishDrag(event) {
    const drag = state.drag;
    if (!drag) return;
    if (drag.pointerId !== event.pointerId) return;

    // If not started (long-press not fired / no move) just cleanup
    if (!drag.started) {
      if (drag.timer) clearTimeout(drag.timer);
      state.drag = null;
      return;
    }

    const { bookId, insertBeforeId, insertAfterId } = drag;
    window.removeEventListener("pointermove", onWindowDragMove);
    window.removeEventListener("pointerup", onWindowDragUp);
    window.removeEventListener("pointercancel", onWindowDragCancel);
    removeGhost();
    clearDragMarkers();
    document.querySelector(".shelf-frame")?.classList.remove("drag-active");
    state.drag = null;
    state.suppressClickUntil = Date.now() + 400;

    const ids = books.map((b) => b.id);
    const from = ids.indexOf(bookId);
    if (from === -1) return;

    let to = ids.length; // default append
    if (insertBeforeId != null) {
      to = ids.indexOf(insertBeforeId);
    } else if (insertAfterId != null) {
      to = ids.indexOf(insertAfterId) + 1;
    } else {
      // dropped nowhere specific - no reorder
      renderShelf();
      return;
    }
    if (to === -1) { renderShelf(); return; }

    // adjust for removal
    const newIds = ids.slice();
    newIds.splice(from, 1);
    let insertAt = to;
    if (from < to) insertAt = to - 1;
    if (insertAt < 0) insertAt = 0;
    if (insertAt > newIds.length) insertAt = newIds.length;
    newIds.splice(insertAt, 0, bookId);

    if (newIds.join(",") === ids.join(",")) {
      renderShelf();
      return;
    }

    // Optimistic update
    const reordered = newIds.map((id) => books.find((b) => b.id === id)).filter(Boolean);
    books.splice(0, books.length, ...reordered);
    renderShelf();

    try {
      const data = await api("/api/books/reorder", "POST", { ids: newIds });
      if (Array.isArray(data.books)) {
        books.splice(0, books.length, ...data.books);
        renderShelf();
      }
    } catch (err) {
      toast(err.message || "Не удалось сохранить порядок");
      renderShelf();
    }
  }

  function cancelDrag() {
    const drag = state.drag;
    if (!drag) return;
    if (drag.timer) clearTimeout(drag.timer);
    window.removeEventListener("pointermove", onWindowDragMove);
    window.removeEventListener("pointerup", onWindowDragUp);
    window.removeEventListener("pointercancel", onWindowDragCancel);
    removeGhost();
    clearDragMarkers();
    document.querySelector(".shelf-frame")?.classList.remove("drag-active");
    state.drag = null;
  }

  function bindSpineDrag(spine, book) {
    spine.addEventListener("pointerdown", (event) => {
      if (!canDrag()) return;
      if (event.button !== 0) return;
      if (event.target.closest(".frame-handle")) return;

      const startX = event.clientX;
      const startY = event.clientY;
      const pointerId = event.pointerId;

      const begin = () => {
        if (!state.drag || state.drag.pointerId !== pointerId || state.drag.started) return;
        if (state.drag.timer) { clearTimeout(state.drag.timer); state.drag.timer = null; }
        startDrag(event, spine, book.id);
        try { spine.setPointerCapture(pointerId); } catch (_) {}
      };

      if (event.pointerType === "touch") {
        // long press to start drag on touch
        state.drag = { bookId: book.id, pointerId, started: false, startX, startY, timer: null, source: spine };
        state.drag.timer = setTimeout(begin, 320);
      } else {
        // mouse: start on small movement
        state.drag = { bookId: book.id, pointerId, started: false, startX, startY, timer: null, source: spine };
      }
    });

    spine.addEventListener("pointermove", (event) => {
      const drag = state.drag;
      if (!drag || drag.pointerId !== event.pointerId) return;

      if (!drag.started) {
        const dx = event.clientX - drag.startX;
        const dy = event.clientY - drag.startY;
        const dist = Math.hypot(dx, dy);

        if (event.pointerType === "touch") {
          // If moved too much before long press, cancel (allow scroll/tap)
          if (dist > 10) {
            if (drag.timer) clearTimeout(drag.timer);
            state.drag = null;
          }
          return;
        }

        // mouse: start drag after threshold
        if (dist > 6) {
          if (drag.timer) clearTimeout(drag.timer);
          startDrag(event, spine, book.id);
          try { spine.setPointerCapture(event.pointerId); } catch (_) {}
          updateDrag(event);
        }
        return;
      }

      updateDrag(event);
    });

    spine.addEventListener("pointerup", (event) => {
      const drag = state.drag;
      if (!drag || drag.pointerId !== event.pointerId) return;
      if (!drag.started) {
        if (drag.timer) clearTimeout(drag.timer);
        state.drag = null;
        return; // normal click will happen
      }
      finishDrag(event);
    });

    spine.addEventListener("pointercancel", (event) => {
      const drag = state.drag;
      if (!drag || drag.pointerId !== event.pointerId) return;
      cancelDrag();
    });
  }

  // Suppress click after drag
  el.rows.addEventListener("click", (event) => {
    if (Date.now() < state.suppressClickUntil) {
      const spine = event.target.closest(".spine");
      if (spine) {
        event.stopPropagation();
        event.preventDefault();
      }
    }
  }, true);

  // Keyboard reorder (Alt+Arrow) when a spine is focused
  el.rows.addEventListener("keydown", async (event) => {
    if (!event.altKey) return;
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    const spine = event.target.closest(".spine");
    if (!spine) return;
    event.preventDefault();
    if (!canDrag()) {
      toast("Перетаскивание доступно только в ручном режиме без фильтров");
      return;
    }
    const id = Number(spine.dataset.id);
    const ids = books.map((b) => b.id);
    const idx = ids.indexOf(id);
    if (idx === -1) return;
    const swapWith = event.key === "ArrowLeft" ? idx - 1 : idx + 1;
    if (swapWith < 0 || swapWith >= ids.length) return;
    const newIds = ids.slice();
    [newIds[idx], newIds[swapWith]] = [newIds[swapWith], newIds[idx]];
    const reordered = newIds.map((bid) => books.find((b) => b.id === bid)).filter(Boolean);
    books.splice(0, books.length, ...reordered);
    renderShelf();
    // focus moved element
    const newSpine = el.rows.querySelector(`.spine[data-id="${id}"]`);
    if (newSpine) newSpine.focus();
    try {
      const data = await api("/api/books/reorder", "POST", { ids: newIds });
      if (Array.isArray(data.books)) {
        books.splice(0, books.length, ...data.books);
      }
    } catch (err) {
      toast(err.message || "Не удалось сохранить порядок");
    }
  });

  /* ---------------------------------------------------------- поиск в интернете */

  function showCover(cover) {
    state.cover = cover || null;
    if (state.cover) {
      const src = state.cover.startsWith("http")
        ? state.cover
        : `/static/uploads/books/${state.cover}`;
      el.coverImg.src = src;
      el.coverPreview.classList.remove("hidden");
    } else {
      el.coverImg.removeAttribute("src");
      el.coverPreview.classList.add("hidden");
    }
  }

  function renderLookupResults(items) {
    el.lookupResults.textContent = "";
    if (!items.length) {
      el.lookupResults.classList.add("hidden");
      return;
    }
    el.lookupResults.classList.remove("hidden");
    for (const item of items) {
      const row = document.createElement("div");
      row.className = "lookup-item";

      const img = document.createElement("img");
      img.className = "lookup-cover";
      if (item.cover) img.src = item.cover;
      img.alt = "";

      const body = document.createElement("div");
      const title = document.createElement("div");
      title.className = "lookup-title";
      title.textContent = item.title || "Без названия";
      const meta = document.createElement("div");
      meta.className = "lookup-meta";
      const bits = [item.author, item.year ? String(item.year) : "", item.pages ? `${item.pages} стр.` : ""].filter(Boolean);
      meta.textContent = bits.join(" · ");
      body.append(title, meta);

      const action = document.createElement("button");
      action.type = "button";
      action.className = "btn small ghost";
      action.textContent = "Выбрать";

      row.append(img, body, action);
      row.addEventListener("click", () => {
        if (item.title) el.title.value = item.title;
        if (item.author && !el.author.value) el.author.value = item.author;
        if (item.year && !el.year.value) el.year.value = item.year;
        if (item.genre && !el.genre.value) el.genre.value = item.genre;
        if (item.cover) showCover(item.cover);
        el.lookupStatus.textContent = "Данные подставлены — можно поправить и сохранить";
        el.lookupResults.classList.add("hidden");
      });
      el.lookupResults.appendChild(row);
    }
  }

  async function lookupBook() {
    const title = el.title.value.trim();
    const author = el.author.value.trim();
    const q = [title, author].filter(Boolean).join(" ");
    if (q.length < 2) {
      toast("Введи название книги для поиска");
      el.title.focus();
      return;
    }

    el.lookupBtn.disabled = true;
    el.lookupStatus.textContent = "Ищу в интернете…";
    el.lookupResults.classList.add("hidden");
    el.lookupResults.textContent = "";
    try {
      const params = new URLSearchParams({ title, author });
      const res = await fetch(`/api/lookup?${params.toString()}`);
      let data = {};
      try { data = await res.json(); } catch (_) {}
      if (!res.ok) throw new Error(data.error || "Не удалось выполнить поиск");
      const items = Array.isArray(data.items) ? data.items : [];
      if (!items.length) {
        el.lookupStatus.textContent = "Ничего не найдено";
        return;
      }
      el.lookupStatus.textContent = `Найдено: ${items.length}`;
      renderLookupResults(items);
    } catch (err) {
      el.lookupStatus.textContent = err.message || "Ошибка поиска";
    } finally {
      el.lookupBtn.disabled = false;
    }
  }

  /* ---------------------------------------------------------- события */

  el.add.addEventListener("click", openAdd);
  el.emptyAdd.addEventListener("click", openAdd);
  el.cancel.addEventListener("click", closeModal);
  el.save.addEventListener("click", saveBook);
  el.del.addEventListener("click", deleteBook);

  el.modal.addEventListener("click", (event) => {
    if (event.target === el.modal) closeModal();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !el.modal.classList.contains("hidden")) closeModal();
  });

  el.statusGroup.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-status]");
    if (btn) setStatus(btn.dataset.status);
  });

  el.ratingGroup.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-rating]");
    if (!btn) return;
    const value = Number(btn.dataset.rating);
    setRating(state.rating === value ? 0 : value);
  });

  el.form.addEventListener("submit", (event) => {
    event.preventDefault();
    saveBook();
  });

  el.dropzone.addEventListener("click", openPicker);
  el.dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openPicker();
    }
  });
  el.replacePhoto.addEventListener("click", (event) => {
    event.stopPropagation();
    openPicker();
  });

  el.photoInput.addEventListener("change", () => {
    const files = el.photoInput.files;
    if (files && files.length) recognizeMany(files);
  });

  for (const type of ["dragenter", "dragover"]) {
    el.dropzone.addEventListener(type, (event) => {
      event.preventDefault();
      el.dropzone.classList.add("dragging");
    });
  }
  for (const type of ["dragleave", "drop"]) {
    el.dropzone.addEventListener(type, (event) => {
      event.preventDefault();
      el.dropzone.classList.remove("dragging");
    });
  }
  el.dropzone.addEventListener("drop", (event) => {
    const files = event.dataTransfer?.files;
    if (files && files.length) recognizeMany(files);
  });

  el.manualFrameBtn.addEventListener("click", () => {
    if (!state.lastFile && !(state.pending && state.pending.preview)) {
      toast("Сначала загрузи фото корешка");
      return;
    }
    // If we don't have lastFile but have a pending preview (editing existing), we can't re-recognize.
    // But manual frame is meant for the add/recognize flow.
    if (!state.lastFile) {
      toast("Чтобы обвести вручную, загрузи фото заново");
      return;
    }
    showFrameEditor();
  });

  el.cancelFrameBtn.addEventListener("click", () => {
    hideFrameEditor();
  });

  el.applyFrameBtn.addEventListener("click", () => {
    if (!state.lastFile) {
      toast("Нет исходного фото");
      return;
    }
    const box = clampBox(state.frameBox || defaultFrameBox());
    // minimum size in normalized units (~24px on a ~900px preview is ~0.027)
    if ((box.x2 - box.x1) < 0.02 || (box.y2 - box.y1) < 0.02) {
      toast("Рамка слишком маленькая — выдели корешок крупнее");
      return;
    }
    recognize(state.lastFile, box);
  });

  el.batchAddBtn.addEventListener("click", addBatchSelected);
  el.batchClearBtn.addEventListener("click", () => {
    clearBatch();
    el.ocrNote.textContent = "";
    toast("Список очищен");
  });

  el.lookupBtn.addEventListener("click", lookupBook);
  el.removeCoverBtn.addEventListener("click", () => showCover(null));

  async function recognizeMultiFromCurrent() {
    if (!state.lastFile) {
      toast("Сначала загрузи фото");
      return;
    }
    clearBatch();
    el.frameEditor.classList.add("hidden");
    el.ocrStatus.classList.remove("hidden");
    el.ocrStatus.innerHTML = `<span class="spinner"></span> Ищу все корешки на фото…`;
    el.save.disabled = true;
    state.busy = true;
    try {
      const form = new FormData();
      form.append("photo", state.lastFile);
      const res = await fetch("/api/recognize_batch", { method: "POST", body: form });
      let data = {};
      try { data = await res.json(); } catch (_) {}
      if (!res.ok) throw new Error(data.error || "Не удалось обработать фото");

      const items = Array.isArray(data.items) ? data.items : [];
      if (!items.length) {
        toast("На фото не нашёл отдельных корешков");
        return;
      }
      state.batch = items.map((item) => ({
        selected: true,
        title: item.title || "",
        author: item.author || "",
        color: item.color || "#5b6b8c",
        aspect: item.aspect || 0.12,
        photo: item.photo || null,
        url: item.url || "",
        text: item.text || "",
        raw_text: item.raw_text || "",
        detected: item.detected,
        ocr: item.ocr,
      }));
      renderBatch();
      el.ocrNote.textContent = `Найдено книг на фото: ${items.length}. Проверь названия и добавь выбранные.`;
      if (data.preview) el.frameImg.dataset.src = data.preview;
    } catch (err) {
      toast(err.message || "Не удалось найти книги на фото");
    } finally {
      el.ocrStatus.classList.add("hidden");
      el.ocrStatus.innerHTML = `<span class="spinner"></span> Распознаю текст на корешке…`;
      el.save.disabled = false;
      state.busy = false;
    }
  }

  el.multiDetectBtn.addEventListener("click", recognizeMultiFromCurrent);

  el.frameStage.addEventListener("pointerdown", startFrameDrag);
  el.frameStage.addEventListener("pointermove", moveFrameDrag);
  el.frameStage.addEventListener("pointerup", endFrameDrag);
  el.frameStage.addEventListener("pointercancel", endFrameDrag);

  el.sortBy.addEventListener("change", () => {
    state.sortBy = el.sortBy.value;
    // When leaving manual mode, drag will be disabled (handled by render/drag logic)
    savePrefs();
    syncControls();
    renderShelf();
  });

  el.sortDirBtn.addEventListener("click", () => {
    state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
    savePrefs();
    syncControls();
    renderShelf();
  });

  el.filterStatus.addEventListener("change", () => {
    state.filterStatus = el.filterStatus.value;
    savePrefs();
    syncControls();
    renderShelf();
  });

  el.filterGenre.addEventListener("change", () => {
    state.filterGenre = el.filterGenre.value;
    savePrefs();
    syncControls();
    renderShelf();
  });

  function resetFilters() {
    state.filterStatus = "all";
    state.filterGenre = "all";
    state.query = "";
    el.search.value = "";
    savePrefs();
    syncControls();
    renderShelf();
  }

  el.resetFiltersBtn.addEventListener("click", resetFilters);
  el.filterEmptyResetBtn.addEventListener("click", resetFilters);

  el.search.addEventListener("input", () => applySearch(el.search.value));

  let resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(renderShelf, 140);
  });

  /* ---------------------------------------------------------- старт */

  renderAll();

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }
})();
