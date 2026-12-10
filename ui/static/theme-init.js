// Classic script, loaded in <head> before first paint so the saved theme never flashes. Keep it tiny.
(function () {
  var saved = null;
  try { saved = localStorage.getItem("prt-theme"); } catch (e) {}
  var dark = window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches;
  var q = /[?&]theme=([\w-]+)/.exec(location.search);   // ?theme=<id> overrides for this view (handy for screenshots and links)
  document.documentElement.setAttribute("data-theme", (q && q[1]) || saved || (dark ? "dark" : "light"));
})();
