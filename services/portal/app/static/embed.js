// Nhúng một trang của cổng chương trình đào tạo vào web bất kỳ:
//   <script src="https://<cổng>/static/embed.js" data-view="nganh/cs" async></script>
// data-view: "" (danh sách ngành), "nganh/<mã>", "hoi-dap", "hoi-dap?nganh=cs".
// Web phải có trong PORTAL_EMBED_ORIGINS của cổng, nếu không trình duyệt sẽ chặn khung.
(function () {
  var s = document.currentScript;
  if (!s) return;
  var base = new URL(s.src).origin;
  var view = (s.getAttribute('data-view') || '').replace(/^\/+/, '');
  if (!/^[a-z0-9\-\/]*(\?nganh=[a-z0-9\-]+)?$/i.test(view)) view = '';
  var f = document.createElement('iframe');
  f.src = base + '/nhung/' + view;
  f.title = s.getAttribute('data-title') || 'Chương trình đào tạo';
  f.loading = 'lazy';
  f.style.cssText = 'display:block;width:100%;border:0;min-height:' + (s.getAttribute('data-min-height') || '360') + 'px';
  s.parentNode.insertBefore(f, s.nextSibling);
  window.addEventListener('message', function (e) {
    if (e.origin !== base || e.source !== f.contentWindow) return;
    var d = e.data;
    if (d && d.type === 'ctdt:height' && typeof d.height === 'number' && d.height > 0 && d.height < 20000) {
      f.style.height = d.height + 'px';
    }
  });
})();
