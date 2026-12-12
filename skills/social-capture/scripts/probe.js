// Is this browser signed in to the site on the current tab? Paste into javascript_tool (or pass to evaluate) on the target page BEFORE recording anything.
// Returns {logged_in, signals, title, url}. Deterministic: a visible password box or a "Log in"/"Sign in" form = NOT signed in.
(() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none"; };
  const signals = [];
  const pw = [...document.querySelectorAll('input[type="password"]')].filter(vis);
  if (pw.length) signals.push("visible password box");
  const loginWords = /^(log ?in|sign ?in|create (new )?account|sign ?up|join now|forgot (your )?password\??)$/i;
  const loginBtns = [...document.querySelectorAll('a,button,[role="button"]')].filter((e) => vis(e) && loginWords.test((e.innerText || e.getAttribute("aria-label") || "").trim()));
  if (loginBtns.length >= 2) signals.push(loginBtns.length + " log in / sign up buttons");
  if (/\/(login|signin|checkpoint|accounts\/login|i\/flow\/login|authwall|uas\/login)/i.test(location.pathname + location.search)) signals.push("address is a login page: " + location.pathname);
  const ok = [];
  if (document.querySelector('[aria-label="Your profile"],[aria-label="Account"],[aria-label="Account menu"],[aria-label="Settings and privacy"],[data-testid="SideNav_AccountSwitcher_Button"],a[href*="/logout"],form[action*="logout"],.global-nav__me,[aria-label="Home"][role="link"] ~ [aria-label="Messenger"],[aria-label="Messenger"],[aria-label="Notifications"]')) ok.push("signed-in navigation present");
  const logged_in = signals.length === 0 && ok.length > 0;
  return JSON.stringify({ logged_in, signals: signals.concat(ok), title: document.title, url: location.href });
})()
