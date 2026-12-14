// Classic script, loaded in <head> before first paint so the saved theme never flashes. Keep it tiny.
(function () {
  var saved = null;
  try { saved = localStorage.getItem("prt-theme"); } catch (e) {}
  var dark = window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches;
  var q = /[?&]theme=([\w-]+)/.exec(location.search);   // ?theme=<id> overrides for this view (handy for screenshots and links)
  var id = (q && q[1]) || saved || (dark ? "dark" : "light"), root = document.documentElement;
  // A Gogh theme (gogh-…) has no CSS block: paint its saved tokens inline (theme.js keeps them in prt-theme-vars). If they are not
  // saved yet (a ?theme= link), use plain light or dark for now and let theme.js load it (data-theme-pending).
  if (id.indexOf("gogh-") === 0) {
    var g = null;
    try { g = JSON.parse(localStorage.getItem("prt-theme-vars") || "null"); } catch (e) {}
    if (g && g.id === id && g.vars) {
      for (var k in g.vars) root.style.setProperty("--" + k, g.vars[k]);
      root.style.setProperty("color-scheme", g.scheme);
    } else {
      root.setAttribute("data-theme-pending", id);
      id = dark ? "dark" : "light";
    }
  }
  root.setAttribute("data-theme", id);
  // page (card) width: 75-95% of the window in 5% steps, default 90% (Settings > Appearance); see effects.js
  var w = null;
  try { w = parseInt(localStorage.getItem("prt-card-width"), 10); } catch (e) {}
  if (w >= 75 && w <= 95 && w % 5 === 0) document.documentElement.style.setProperty("--page-width", w + "vw");
})();
