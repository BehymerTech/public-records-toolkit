// Collects what is VISIBLE on the page into window.__h, merging with what earlier calls found (feeds drop posts that scroll out of view, so call this after EVERY scroll).
// 1) Paste this whole file into javascript_tool once per page load: it defines window.__harvestStep() and runs it.
// 2) After each scroll call:  window.__harvestStep()   -> returns a short count line.
// 3) When done call:  JSON.stringify(window.__h)   and save the result as harvest.json (add "logged_in": true from probe.js, "captured_at", "scrolled").
// Lists of people: open the Followers / Following / Friends tab or dialog, scroll it, and call  window.__harvestPeople("followers")  (or "following" / "friends") after each scroll.
(() => {
  const run = () => {
  const h = (window.__h = window.__h || { url: location.href, platform: location.hostname.replace(/^www\./, ""), account: {}, followers: [], following: [], friends: [], posts: [], scrolled: {} });
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const profileHref = (a) => { try { const u = new URL(a.href, location.href); if (u.hostname !== location.hostname) return ""; const p = u.pathname.replace(/\/$/, "");
      if (/^\/(hashtag|explore|search|watch|groups|events|marketplace|reel|reels|stories|photo|photos|posts|permalink|story\.php|share|login|help|policies|privacy)(\/|$)/i.test(p) || p === "" ) return "";
      return u.origin + u.pathname + (u.pathname === "/profile.php" ? u.search.split("&")[0] : ""); } catch (e) { return ""; } };
  const handleOf = (href) => { try { const u = new URL(href); return u.pathname === "/profile.php" ? "id:" + (u.searchParams.get("id") || "") : u.pathname.replace(/^\/(in\/|@)?/, "").replace(/\/$/, ""); } catch (e) { return ""; } };
  const have = (arr, k) => arr.some((x) => x._k === k);
  // account header
  const title = clean((document.querySelector("h1") || {}).innerText);
  if (title && !h.account.name) h.account.name = title;
  h.account.handle = h.account.handle || handleOf(location.href);
  const body = clean(document.body.innerText);
  const f1 = body.match(/([\d.,]+\s?[KkMm]?)\s+followers/i), f2 = body.match(/([\d.,]+\s?[KkMm]?)\s+following/i), f3 = body.match(/([\d.,]+\s?[KkMm]?)\s+friends/i);
  if (f1) h.account.followers_count = f1[1]; if (f2) h.account.following_count = f2[1]; if (f3) h.account.friends_count = f3[1];
  h.page_text = h.page_text || body.slice(0, 3000);
  // posts: articles (Facebook, Instagram, X, LinkedIn feed items) in the order shown
  const items = [...document.querySelectorAll('[role="article"], article, [data-testid="tweet"], .feed-shared-update-v2, div[data-urn]')];
  let added = 0;
  for (const el of items) {
    if (el.parentElement && el.parentElement.closest('[role="article"], article')) continue;       // comments inside a post are not posts
    const text = clean(el.innerText);
    if (text.length < 20) continue;
    const t = el.querySelector("time[datetime]"), when = t ? t.getAttribute("datetime") : (el.querySelector("abbr[data-utime]") ? new Date(+el.querySelector("abbr[data-utime]").getAttribute("data-utime") * 1000).toISOString() : "");
    const date = when ? when.slice(0, 10) : clean((t && t.innerText) || "").slice(0, 40);
    const link = [...el.querySelectorAll("a[href]")].find((a) => /\/(posts|permalink|status|p|reel|photo|videos|feed\/update)\b/.test(a.href));
    const url = link ? link.href.split("?")[0] : "";
    const tags = [], seen = new Set();
    for (const a of el.querySelectorAll("a[href]")) {
      if (a.closest("time") || a === link) continue;
      const href = profileHref(a), name = clean(a.innerText);
      if (!href || !name || name.length > 80 || /^(like|comment|share|reply|follow|see more|more|home)$/i.test(name) || seen.has(href) || handleOf(href).toLowerCase() === (h.account.handle || "").toLowerCase()) continue;      // not the page itself (the author line)
      seen.add(href); tags.push({ name, handle: handleOf(href), url: href });
    }
    const hashtags = [...new Set((text.match(/#[\w]+/g) || []))];
    const loc = el.querySelector('a[href*="/places/"],a[href*="/locations/"]');
    const k = url || (date + "|" + text.slice(0, 120));
    if (have(h.posts, k)) continue;
    h.posts.push({ _k: k, id: url.split("/").filter(Boolean).pop() || "", url, date, text: text.slice(0, 4000), tags, hashtags, location: loc ? clean(loc.innerText) : "" });
    added++;
  }
  h.scrolled.posts = h.posts.length;
  const dates = h.posts.map((p) => p.date).filter((d) => /^\d{4}-\d\d-\d\d/.test(d)).sort();
  h.scrolled.oldest_post_date = dates[0] || ""; h.scrolled.newest_post_date = dates[dates.length - 1] || "";
  window.__harvestPeople = (kind) => {
    const list = h[kind] = h[kind] || [];
    const root = document.querySelector('[role="dialog"]') || document.querySelector('[role="main"]') || document.body;
    let n = 0;
    for (const a of root.querySelectorAll("a[href]")) {
      const href = profileHref(a), name = clean(a.innerText).split("\n")[0];
      if (!href || !name || name.length > 80 || /^(follow|following|message|add friend|see all|home)$/i.test(name) || have(list, href)) continue;
      list.push({ _k: href, name, handle: handleOf(href), url: href }); n++;
    }
    h.scrolled[kind] = list.length;
    return kind + " " + list.length + " (+" + n + ")";
  };
  return "posts " + h.posts.length + " (+" + added + ")";
  };
  window.__harvestStep = run;
  return run();
})()
