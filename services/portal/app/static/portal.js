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
