// Kéo một môn sang cột kỳ khác. Không có JavaScript thì vẫn dùng được nút "Chuyển" trong từng thẻ.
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
