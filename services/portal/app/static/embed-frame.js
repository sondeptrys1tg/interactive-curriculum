// Chạy BÊN TRONG khung nhúng: báo chiều cao trang cho web cha (embed.js) để khung không có thanh cuộn.
// Chỉ gửi một con số, không gửi dữ liệu nào khác, nên gửi tới mọi origin ("*") cũng không lộ gì.
(function () {
  if (window.parent === window) return;
  var last = 0;
  function report() {
    var h = Math.ceil(document.documentElement.scrollHeight);
    if (h !== last) { last = h; window.parent.postMessage({ type: 'ctdt:height', height: h }, '*'); }
  }
  window.addEventListener('load', report);
  if (window.ResizeObserver) new ResizeObserver(report).observe(document.body);
  report();
})();
