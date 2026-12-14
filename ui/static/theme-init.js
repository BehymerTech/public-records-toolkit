// Classic script, loaded in <head> before first paint so the saved theme never flashes. Keep it tiny.
(function () {
  var saved = null;
  try { saved = localStorage.getItem("prt-theme"); } catch (e) {}
  var dark = window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches;
  var q = /[?&]theme=([\w-]+)/.exec(location.search);   // ?theme=<id> overrides for this view (handy for screenshots and links)
  document.documentElement.setAttribute("data-theme", (q && q[1]) || saved || (dark ? "dark" : "light"));
  // page (card) width: 75-95% of the window in 5% steps, default 90% (Settings > Appearance); see effects.js
  var w = null;
  try { w = parseInt(localStorage.getItem("prt-card-width"), 10); } catch (e) {}
  if (w >= 75 && w <= 95 && w % 5 === 0) document.documentElement.style.setProperty("--page-width", w + "vw");
})();
