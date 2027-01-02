// Bảng kỳ: bấm vào một môn mở bảng bên (chuyển kỳ, đổi chỗ chọn từ danh sách, môn học trước/sau), tô sáng các môn
// liên quan, ô tìm môn. Không có JavaScript thì thẻ môn là link sang trang môn, ở đó cũng có form chuyển kỳ.
(function () {
  const board = document.querySelector('.board');
  const panel = document.getElementById('course-panel');
  const dataEl = document.getElementById('board-data');
  if (!board || !panel || !dataEl) return;
  const data = JSON.parse(dataEl.textContent);
  const termOf = {};
  for (const t of data.terms) for (const c of t.cards) if (c.code) termOf[c.code] = t;
  const form = document.getElementById('panel-move');
  const termSel = form.elements.term;
  const swapSel = form.elements.swap;
  const cards = () => board.querySelectorAll('.course[data-code]');
  let current = null;

  function clearMarks() {
    for (const el of cards()) el.classList.remove('sel', 'rel-before', 'rel-after', 'rel-with');
  }
  function fillSwap() {
    const t = data.terms.find((x) => String(x.term) === termSel.value);
    swapSel.length = 1;
    if (!t) return;
    for (const c of t.cards) {
      if (!c.code) continue;
      swapSel.add(new Option(`${c.code} ${c.name} (${c.credits} TC)`, c.code));
    }
  }
  const esc = (v) => String(v).replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  function relList(title, items) {
    if (!items || !items.length) return '';
    const li = items.map((x) => {
      const t = termOf[x.code];
      const where = t ? `kỳ ${t.term}` : 'ngoài chương trình';
      return `<li><a href="#" data-goto="${esc(x.code)}">${esc(x.code)}</a> ${esc(x.name || '')} <span class="muted">· ${esc(x.label)}, ${where}</span></li>`;
    }).join('');
    return `<dt>${title}</dt><dd><ul>${li}</ul></dd>`;
  }
  function open(code) {
    const t = termOf[code];
    if (!t) return;
    const c = t.cards.find((x) => x.code === code);
    const rel = data.relations[code] || { before: [], after: [], with: [] };
    current = code;
    clearMarks();
    for (const el of cards()) {
      const k = el.dataset.code;
      if (k === code) el.classList.add('sel');
      else if (rel.before.some((x) => x.code === k)) el.classList.add('rel-before');
      else if (rel.after.some((x) => x.code === k)) el.classList.add('rel-after');
      else if (rel.with.some((x) => x.code === k)) el.classList.add('rel-with');
    }
    document.getElementById('panel-title').textContent = `${code} ${c.name}`;
    document.getElementById('panel-where').textContent = `Đang ở kỳ ${t.term} (${t.label}) · ${c.credits} tín chỉ`;
    const html = relList('Phải học trước', rel.before) + relList('Mở đường cho', rel.after) + relList('Học cùng', rel.with);
    document.getElementById('panel-rel').innerHTML = html || '<dd class="muted">Môn này không có quan hệ tiên quyết trong chương trình.</dd>';
    form.elements.course.value = code;
    termSel.length = 0;
    for (const x of data.terms) {
      if (x.term === t.term) continue;
      termSel.add(new Option(`Kỳ ${x.term} · ${x.label} · đang ${x.credits} TC`, x.term));
    }
    fillSwap();
    document.getElementById('panel-edit').href = `${location.pathname}/mon/${code}`;
    panel.hidden = false;
    termSel.focus();
  }
  function close() {
    panel.hidden = true;
    clearMarks();
    const el = current && board.querySelector(`.course[data-code="${current}"]`);
    current = null;
    if (el) el.focus();
  }
  termSel.addEventListener('change', fillSwap);
  board.addEventListener('click', (e) => {
    const card = e.target.closest('.course[data-code]');
    if (!card || e.metaKey || e.ctrlKey || e.shiftKey) return;   // Ctrl+bấm: mở trang môn như link thường
    e.preventDefault();
    open(card.dataset.code);
  });
  panel.addEventListener('click', (e) => {
    if (e.target.closest('[data-close]')) { close(); return; }
    const go = e.target.closest('[data-goto]');
    if (go) { e.preventDefault(); if (termOf[go.dataset.goto]) open(go.dataset.goto); }
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !panel.hidden) close(); });

  const search = document.getElementById('course-search');
  if (search) {
    search.addEventListener('input', () => {
      const q = search.value.trim().toLowerCase();
      for (const el of cards()) {
        const hit = !q || el.dataset.code.toLowerCase().includes(q) || (el.dataset.name || '').toLowerCase().includes(q);
        el.classList.toggle('dim', !hit);
        el.classList.toggle('hit', Boolean(q) && hit);
      }
    });
  }
})();

// Kéo một môn sang cột kỳ khác (cách nhanh cho người quen; bấm vào môn vẫn là cách chính).
(function () {
  const board = document.querySelector('.board');
  const form = document.getElementById('move-form');
  if (!board || !form) return;
  let dragged = null;
  board.addEventListener('dragstart', (e) => {
    const card = e.target.closest('.course[data-code]');
    if (!card) return;
    dragged = card;
    e.dataTransfer.setData('text/plain', card.dataset.code);
  });
  board.addEventListener('dragover', (e) => {
    const term = e.target.closest('.term');
    if (term && dragged && !term.contains(dragged)) { e.preventDefault(); term.classList.add('drop'); }
  });
  board.addEventListener('dragleave', (e) => {
    const term = e.target.closest('.term');
    if (term) term.classList.remove('drop');
  });
  board.addEventListener('drop', (e) => {
    const term = e.target.closest('.term');
    if (!term || !dragged) return;
    e.preventDefault();
    const target = e.target.closest('.course[data-code]');
    form.course.value = dragged.dataset.code;
    form.term.value = term.dataset.term;
    // Thả lên một môn khác = đổi chỗ hai môn (giữ tín chỉ hai kỳ cân bằng)
    form.swap.value = target && target !== dragged ? target.dataset.code : '';
    form.submit();
  });
})();

// Nút "Chép" cạnh ô link/mã nhúng.
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-copy]');
  if (!b) return;
  const input = document.getElementById(b.dataset.copy);
  input.select();
  (navigator.clipboard ? navigator.clipboard.writeText(input.value) : Promise.reject()).catch(() => document.execCommand('copy'));
  const old = b.textContent; b.textContent = 'Đã chép'; setTimeout(() => { b.textContent = old; }, 1500);
});

// Thống kê kênh: tự lấy số mới mỗi 5 giây (khi chạy thử tải thấy số tăng dần), bỏ tích để dừng.
(function () {
  const root = document.getElementById('stats-root');
  const live = document.getElementById('live');
  if (!root) return;
  const fmt = (n) => Number(n).toLocaleString('vi-VN');
  async function tick() {
    if (live && !live.checked) return;
    try {
      const r = await fetch(root.dataset.src, { headers: { Accept: 'application/json' } });
      if (!r.ok) return;
      const d = await r.json();
      for (const k of ['received', 'duplicates', 'limited', 'requests']) {
        const el = root.querySelector(`[data-k="${k}"]`); if (el) el.textContent = fmt(d[k]);
      }
      const dup = root.querySelector('[data-dup]'); if (dup) dup.textContent = d.duplicates ? 'có tin trùng' : 'không trùng';
      for (const c of d.channels) {
        const li = root.querySelector(`.hbars li[data-ch="${c.channel}"]`);
        if (li) {
          li.querySelector('.hb-bar').style.width = c.pct + '%';
          li.querySelector('.hb-value').textContent = fmt(c.received);
          li.title = `${c.label}: ${c.received} tin`;
        }
        const tr = root.querySelector(`tr[data-ch="${c.channel}"]`);
        if (tr) {
          for (const f of ['received', 'unique', 'limited']) tr.querySelector(`[data-f="${f}"]`).textContent = c[f];
          const b = tr.querySelector('[data-f="duplicates"] .badge');
          b.textContent = c.duplicates; b.className = 'badge ' + (c.duplicates ? 'rejected' : 'merged');
        }
      }
    } catch (_) { /* máy giả tạm không trả lời: giữ số cũ */ }
  }
  setInterval(tick, 5000);
})();

/* Trạng thái phát hành: tải lại phần bảng mỗi 5 giây, giữ nguyên vị trí cuộn ngang của các bảng */
(function () {
  const root = document.getElementById('release-status');
  const live = document.getElementById('live');
  if (!root) return;
  setInterval(async () => {
    if (!live.checked || document.hidden) return;
    try {
      const r = await fetch(location.href);
      const next = new DOMParser().parseFromString(await r.text(), 'text/html').getElementById('release-status');
      if (!r.ok || !next || next.innerHTML === root.innerHTML) return;
      const left = [...root.querySelectorAll('.table-wrap')].map((el) => el.scrollLeft);
      root.replaceChildren(...next.childNodes);
      root.querySelectorAll('.table-wrap').forEach((el, i) => { el.scrollLeft = left[i] || 0; });
    } catch (_) { /* mất mạng một lúc: giữ bảng cũ */ }
  }, 5000);
})();
