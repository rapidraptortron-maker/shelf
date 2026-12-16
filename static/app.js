/* «Полка» — интерактивная полка: раскладка корешков, карточка книги, OCR. */

(() => {
  "use strict";

  const books = JSON.parse(document.getElementById("initialData").textContent || "[]");
  const OCR_AVAILABLE = Boolean(window.OCR_AVAILABLE);
  const $ = (id) => document.getElementById(id);

  const el = {
    rows: $("shelfRows"),
    empty: $("shelfEmpty"),
    stats: $("stats"),
    search: $("search"),
    searchInfo: $("searchInfo"),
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

  const state = {
    mode: "add",
    editId: null,
    status: "unread",
    rating: 0,
    pending: null,
    busy: false,
    query: "",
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
    button.addEventListener("click", () => openEdit(book.id));
    return button;
  }

  function renderShelf() {
    el.rows.querySelectorAll(".shelf-row").forEach((node) => node.remove());

    if (!books.length) {
      el.empty.classList.remove("hidden");
      el.rows.classList.add("hidden");
      return;
    }
    el.empty.classList.add("hidden");
    el.rows.classList.remove("hidden");

    const width = el.rows.clientWidth || 900;
    const rowH = width < 560 ? 150 : width < 860 ? 185 : 225;
    const gap = 3;
    const reserve = 34;
    const rows = [];
    let current = [];
    let used = 0;

    for (const book of books) {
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

    applySearch(state.query);
  }

  function applySearch(query) {
    state.query = query || "";
    const q = state.query.trim().toLowerCase();
    let hits = 0;

    el.rows.querySelectorAll(".spine").forEach((node) => {
      const book = books.find((b) => String(b.id) === node.dataset.id);
      if (!book) return;
      const haystack = [book.title, book.author, book.genre, book.ocr_text]
        .filter(Boolean).join(" ").toLowerCase();
      const match = !q || haystack.includes(q);
      node.classList.toggle("dim", Boolean(q) && !match);
      node.classList.toggle("hit", Boolean(q) && match);
      if (match && q) hits += 1;
    });

    el.searchInfo.textContent = q ? `Найдено: ${hits} из ${books.length}` : "";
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
    el.ocrNote.textContent = "";
    el.ocrStatus.classList.add("hidden");
    el.photoBlock.classList.remove("hidden");
    el.dropzone.classList.remove("hidden");
    el.preview.classList.add("hidden");
    el.replacePhoto.classList.remove("hidden");
    state.pending = null;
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

    el.modalTitle.textContent = "Книга";
    el.save.textContent = "Сохранить";
    el.del.classList.remove("hidden");

    if (book.photo) {
      el.dropzone.classList.add("hidden");
      el.preview.classList.remove("hidden");
      el.previewImg.src = `/static/uploads/books/${book.photo}`;
      el.replacePhoto.classList.add("hidden");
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

  /* ---------------------------------------------------------- фото + OCR */

  function openPicker() {
    el.photoInput.click();
  }

  async function recognize(file) {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      toast("Нужен файл изображения: JPG, PNG или WebP");
      return;
    }

    el.ocrStatus.classList.remove("hidden");
    el.dropzone.classList.add("hidden");
    el.preview.classList.add("hidden");
    el.save.disabled = true;
    state.busy = true;

    try {
      const form = new FormData();
      form.append("photo", file);
      const res = await fetch("/api/recognize", { method: "POST", body: form });
      let data = {};
      try { data = await res.json(); } catch (_) { /* ignore */ }
      if (!res.ok) throw new Error(data.error || "Не удалось обработать фото");

      state.pending = data;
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
      } else if (data.detected) {
        el.ocrNote.textContent =
          "Корешок найден, но текст не распознан — впиши название вручную.";
      } else {
        el.ocrNote.textContent =
          "Корешок не найден на фото — впиши название вручную или сфотографируй ровнее.";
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
      ocr_text: state.pending ? state.pending.text : (base?.ocr_text ?? null),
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
    const file = el.photoInput.files && el.photoInput.files[0];
    if (file) recognize(file);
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
    const file = event.dataTransfer?.files?.[0];
    if (file) recognize(file);
  });

  el.search.addEventListener("input", () => applySearch(el.search.value));

  let resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(renderShelf, 140);
  });

  /* ---------------------------------------------------------- старт */

  renderAll();
})();
