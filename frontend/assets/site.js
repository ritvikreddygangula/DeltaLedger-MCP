/* Delta Ledger — site script. One clock (gsap.ticker), one driver per
   signature. Without GSAP or with reduced motion, every element is already
   in its finished, readable state (see site.css): motion only adds. */
{
  const API_ORIGIN = "https://materiality-engine-api.onrender.com";
  const API_BASE = `${API_ORIGIN}/api`;
  const MCP_URL = `${API_ORIGIN}/mcp`;
  const NAMES = {
    AAPL: "Apple", HD: "Home Depot", JNJ: "Johnson & Johnson", JPM: "JPMorgan Chase", KO: "Coca-Cola",
    LYV: "Live Nation", MGM: "MGM Resorts", MSFT: "Microsoft", NKE: "Nike", PG: "Procter & Gamble",
    SBUX: "Starbucks", V: "Visa",
  };
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };
  const root = document.documentElement;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const G = window.gsap, ST = window.ScrollTrigger;
  const motion = !reduce && G && ST;
  if (!motion) root.classList.remove("js-motion");
  root.classList.add("motion-ready");

  $$(".mcp-url").forEach((n) => (n.textContent = MCP_URL));

  // ---------- optional dark mode (saved per visitor; light by default) ----------
  const themeBtn = $("#theme-btn");
  const themeMeta = $('meta[name="theme-color"]');
  const syncTheme = () => {
    const dark = root.getAttribute("data-theme") === "dark";
    if (themeBtn) {
      themeBtn.setAttribute("aria-pressed", String(dark));
      themeBtn.setAttribute("aria-label", dark ? "Light mode" : "Dark mode");
    }
    if (themeMeta) themeMeta.setAttribute("content", dark ? "#0e0f11" : "#ffffff");
  };
  if (themeBtn) themeBtn.addEventListener("click", () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch {}
    syncTheme();
  });
  syncTheme();

  // ---------- smooth scroll + frame (one clock) ----------
  let lenis = null;
  if (motion) {
    G.registerPlugin(ST);
    if (window.Lenis) {
      lenis = new window.Lenis({ duration: 1.1, smoothWheel: true });
      lenis.on("scroll", ST.update);
      G.ticker.add((t) => lenis.raf(t * 1000));
      G.ticker.lagSmoothing(0);
    }
  }
  let lastY = 0;
  const onScrollFrame = (y) => {
    root.classList.toggle("scrolled", y > 8);
    if (Math.abs(y - lastY) > 4) {
      root.classList.toggle("frame-away", y > 220 && y > lastY);
      lastY = y;
    }
  };
  if (lenis) lenis.on("scroll", ({ scroll }) => onScrollFrame(scroll));
  else addEventListener("scroll", () => onScrollFrame(scrollY), { passive: true });

  $$('a[href^="#"]').forEach((a) => a.addEventListener("click", (e) => {
    const id = a.getAttribute("href");
    const target = id.length > 1 && $(id);
    if (!target) return;
    e.preventDefault();
    if (lenis) lenis.scrollTo(target, { offset: -70 });
    else target.scrollIntoView({ behavior: reduce ? "auto" : "smooth" });
    history.replaceState(null, "", id);
  }));

  // ---------- strike-in reveal (the motion verb) ----------
  if (motion) {
    $$("[data-reveal]").forEach((n) => {
      G.set(n, { "--rl": 0, "--ro": 1 });
      G.timeline({ scrollTrigger: { trigger: n, start: "top 88%", once: true } })
        .to(n, { "--rl": 1, duration: 0.35, ease: "power2.inOut" })
        .to(n, { clipPath: "inset(0 0% 0 0)", duration: 0.75, ease: "expo.inOut" }, 0.15)
        .to(n, { "--ro": 0, duration: 0.3 }, 0.7);
    });
  }

  // ---------- hero: the redline driver ----------
  const hero = $(".hero");
  if (hero) {
    const edits = $$(".edit", hero).map((e) => ({ o: $(".o", e), n: $(".n", e) }));
    const caret = $(".caret", hero), stamp = $("#stamp"), stampWrap = $("#stamp-wrap"), note = $("#note");
    const cueBar = $(".cue .bar i"), cueText = $("#cue-text"), text = $("#redline");
    const clamp01 = (x) => Math.min(1, Math.max(0, x));
    const W = 0.22; // scroll share per edit
    const phase = (p, i) => {
      const start = 0.06 + i * W;
      return { s: clamp01((p - start) / 0.09), u: clamp01((p - start - 0.07) / 0.1) };
    };
    let current = 0, landed = false;
    const apply = (p) => {
      current = p;
      let next = -1;
      edits.forEach((e, i) => {
        const { s, u } = phase(p, i);
        e.o.style.setProperty("--s", s.toFixed(3));
        e.o.style.color = s > 0.05 ? "var(--strike)" : "";
        e.u = u;
        e.n.style.opacity = (0.16 + 0.84 * u).toFixed(3);
        e.n.style.setProperty("--u", u.toFixed(3));
        if (u < 1 && next < 0) next = i;
      });
      const sp = clamp01((p - 0.74) / 0.1);
      G.set(stamp, { scale: 1.7 - 0.7 * sp, rotate: -24 + 15 * sp, opacity: sp });
      G.set(note, { opacity: 0.25 + 0.75 * clamp01((p - 0.64) / 0.12) });
      landed = sp >= 1;
      if (cueBar) cueBar.parentElement.style.setProperty("--p", p.toFixed(3));
      if (cueText) cueText.textContent = landed ? "Every quote checked against the filing" : "Scroll to redline the filing";
      caret.dataset.next = next;
    };
    if (motion) {
      // Caret sits above the next pending insertion; measured, not guessed.
      const place = () => {
        const i = +caret.dataset.next;
        if (i < 0 || Number.isNaN(i)) return null;
        const r = edits[i].n.getBoundingClientRect(), t = text.getBoundingClientRect();
        return { x: r.left - t.left - 6, y: r.top - t.top - 16 };
      };
      apply(0);
      G.from(".hero h1 .l", { yPercent: 105, opacity: 0, duration: 0.9, stagger: 0.07, ease: "expo.out" });
      G.from("#exhibit", { clipPath: "inset(0 100% 0 0)", duration: 1.1, ease: "expo.inOut", delay: 0.15 });
      ST.create({ trigger: hero, start: "top top", end: "bottom bottom", scrub: 0.6, onUpdate: (st) => apply(st.progress) });
      // Idle (same clock): pending insertions breathe like tracked changes
      // waiting to be accepted, the caret blinks over the next one, and the
      // landed stamp settles with a slow pulse.
      let onScreen = true;
      ST.create({ trigger: hero, start: "top bottom", end: "bottom top", onToggle: (st) => (onScreen = st.isActive) });
      const pos = { x: 0, y: 0 };
      G.ticker.add((t) => {
        if (!onScreen) return;
        const target = place();
        if (target) {
          pos.x += (target.x - pos.x) * 0.12;
          pos.y += (target.y - pos.y) * 0.12;
          G.set(caret, { x: pos.x, y: pos.y + Math.sin(t * 2.2) * 2, opacity: Math.sin(t * 5) > -0.3 ? 1 : 0.15 });
        } else G.set(caret, { opacity: 0 });
        edits.forEach((e) => {
          if (e.u < 1) e.n.style.opacity = (0.16 + 0.84 * e.u + (1 - e.u) * 0.3 * (0.5 + 0.5 * Math.sin(t * 1.8))).toFixed(3);
        });
        if (landed) G.set(stampWrap, { scale: 1 + Math.sin(t * 1.4) * 0.012 });
      });
    }
  }

  // ---------- pipeline: the strike line travels the stations ----------
  const pipe = $("#pipe");
  if (pipe && motion) {
    const items = $$("li", pipe), rule = $(".pipe__rule", pipe);
    ST.create({
      trigger: pipe, start: "top 78%", end: "bottom 60%", scrub: 0.5,
      onUpdate: (st) => {
        rule.style.setProperty("--p", st.progress.toFixed(3));
        items.forEach((li, i) => li.classList.toggle("on", st.progress >= i / (items.length - 1) - 0.001));
      },
    });
    rule.style.setProperty("--p", 0);
  } else if (pipe) $$("li", pipe).forEach((li) => li.classList.add("on"));

  // ---------- counters (real numbers only) ----------
  const count = (node) => {
    const target = +node.dataset.count;
    if (!motion) { node.textContent = target; return; }
    const o = { v: 0 };
    G.to(o, { v: target, duration: 1.4, ease: "expo.out", onUpdate: () => (node.textContent = Math.round(o.v)) });
  };
  const numbers = $("#numbers");
  if (numbers) {
    if (motion) ST.create({ trigger: numbers, start: "top 70%", once: true, onEnter: () => $$("[data-count]", numbers).forEach(count) });
  }

  // ---------- footer wordmark: § struck as it arrives ----------
  const word = $(".word .mark .s");
  if (word && motion) {
    ST.create({ trigger: ".foot", start: "top 90%", end: "top 40%", scrub: 0.6, onUpdate: (st) => word.style.setProperty("--w", st.progress.toFixed(3)) });
    word.style.setProperty("--w", 0);
  }

  // ---------- redline helpers (sentence-level, like a legal blackline) ----------
  const splitSentences = (t) => t.split(/(?<=[.!?])\s+(?=[A-Z0-9(“"$])/).map((s) => s.trim()).filter(Boolean);
  function diffArr(a, b) {
    const n = a.length, m = b.length;
    const dp = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    const ops = []; let i = 0, j = 0;
    while (i < n && j < m) {
      if (a[i] === b[j]) { ops.push(["eq", a[i]]); i++; j++; }
      else if (dp[i + 1][j] >= dp[i][j + 1]) ops.push(["del", a[i++]]);
      else ops.push(["ins", b[j++]]);
    }
    while (i < n) ops.push(["del", a[i++]]);
    while (j < m) ops.push(["ins", b[j++]]);
    return ops;
  }
  const cap = (s, n) => (s.length > n ? s.slice(0, n).trimEnd() + "…" : s);
  function redline(oldStr, newStr) {
    const box = el("div", "card__red");
    if (oldStr && newStr) {
      diffArr(splitSentences(oldStr), splitSentences(newStr)).forEach(([t, s]) => {
        box.append(t === "eq" ? document.createTextNode(cap(s, 160) + " ") : el(t, null, cap(s, 260)), document.createTextNode(" "));
      });
    } else if (newStr) box.append(el("ins", null, cap(newStr, 420)));
    else if (oldStr) box.append(el("del", null, cap(oldStr, 420)));
    return box;
  }

  // ---------- live index ----------
  const indexEl = $("#index");
  const tickersForCheck = [];
  if (indexEl) {
    const status = $("#index-status");
    const wake = setTimeout(() => { status.textContent = "Waking the free API server, this can take up to a minute…"; }, 4000);
    (async () => {
      try {
        const tickers = await (await fetch(`${API_BASE}/tickers`)).json();
        tickersForCheck.push(...tickers);
        fillCheckTickers();
        const reports = await Promise.all(tickers.map((t) => fetch(`${API_BASE}/reports/${encodeURIComponent(t)}`).then((r) => (r.ok ? r.json() : null)).catch(() => null)));
        clearTimeout(wake);
        const live = reports.filter((r) => r && r.findings.length);
        let total = 0, verified = 0;
        live.forEach((r) => { total += r.findings.length; verified += r.findings.filter((f) => f.excerpt_verified).length; });
        if (total) { $("#n-findings").dataset.count = total; $("#n-verified").dataset.count = verified; if (!motion) { $("#n-findings").textContent = total; $("#n-verified").textContent = verified; } }
        status.remove();
        live.sort((a, b) => b.findings.length - a.findings.length).forEach((r) => indexEl.append(row(r)));
        if (motion) {
          G.from($$(".idx__row", indexEl), { clipPath: "inset(0 100% 0 0)", duration: 0.8, stagger: 0.04, ease: "expo.inOut" });
          ST.refresh();
        }
      } catch (err) {
        clearTimeout(wake);
        status.textContent = "Couldn't reach the API right now. It runs on a free server; try again in a minute.";
      }
    })();
  }

  function row(report) {
    const t = report.ticker, f = report.findings;
    const high = f.filter((x) => (x.final_tier || x.tier) === "high").length;
    const proven = f.filter((x) => x.excerpt_verified).length;
    const wrap = el("div", "idx__row");
    const btn = el("button", "idx__btn");
    btn.type = "button";
    btn.setAttribute("aria-expanded", "false");
    const panelId = `panel-${t}`;
    btn.setAttribute("aria-controls", panelId);
    btn.append(
      el("span", "idx__tk", t),
      el("span", "idx__name", NAMES[t] || t),
      Object.assign(el("span", "idx__num keep"), { textContent: `${f.length} findings · ${high} high` }),
      el("span", "idx__num", `${proven} of ${f.length} quotes proven`),
      Object.assign(el("span", "idx__plus"), { ariaHidden: "true" }),
    );
    const panel = el("div", "idx__panel");
    panel.id = panelId;
    panel.hidden = true;
    btn.addEventListener("click", () => {
      const open = btn.getAttribute("aria-expanded") !== "true";
      btn.setAttribute("aria-expanded", String(open));
      if (open && !panel.childElementCount) fillPanel(panel, report);
      panel.hidden = !open;
      if (open && motion) G.from(panel, { clipPath: "inset(0 100% 0 0)", duration: 0.7, ease: "expo.inOut" });
      if (motion) ST.refresh();
    });
    wrap.append(btn, panel);
    return wrap;
  }

  function fillPanel(panel, report) {
    const filings = el("div", "filings");
    [["Older 10-K", report.older_filing], ["Newer 10-K", report.newer_filing]].forEach(([label, fl]) => {
      const box = el("div");
      box.append(el("div", null, `${label}, filed ${fl.filing_date}`));
      const a = el("a", "ul", fl.accession_number);
      a.href = fl.source_url; a.rel = "noopener";
      box.append(a);
      filings.append(box);
    });
    const tiers = el("div", "tiers");
    tiers.setAttribute("role", "group");
    tiers.setAttribute("aria-label", "Filter by tier");
    const list = el("div");
    const more = el("button", "btn more-btn");
    more.type = "button";
    let tier = "all", all = false;
    const LIMIT = 5;
    const cards = report.findings.map((f) => ({ f, node: card(f) }));
    const render = () => {
      const match = cards.filter(({ f }) => tier === "all" || (f.final_tier || f.tier) === tier);
      const shown = all ? match : match.slice(0, LIMIT);
      list.replaceChildren(...shown.map((c) => c.node));
      const rest = match.length - shown.length;
      more.hidden = rest <= 0;
      more.textContent = `Show ${rest} more`;
    };
    ["all", "high", "medium", "low"].forEach((name) => {
      const n = report.findings.filter((f) => name === "all" || (f.final_tier || f.tier) === name).length;
      const c = el("button", "chip", `${name[0].toUpperCase() + name.slice(1)} · ${n}`);
      c.type = "button";
      c.setAttribute("aria-pressed", String(name === "all"));
      c.addEventListener("click", () => {
        tier = name; all = false;
        $$(".chip", tiers).forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
        render();
      });
      tiers.append(c);
    });
    more.addEventListener("click", () => { all = true; render(); if (motion) ST.refresh(); });
    panel.append(filings, tiers, list, more);
    render();
  }

  function card(f) {
    const c = el("article", "card");
    const meta = el("div", "card__meta");
    const tier = f.final_tier || f.tier || "low";
    meta.append(
      el("span", `tier ${["high", "medium", "low"].includes(tier) ? tier : "low"}`, tier),
      el("span", null, `Item ${f.item_key}`),
      el("span", null, (f.category || "").replaceAll("_", " ")),
      el("span", f.excerpt_verified ? "ok" : "bad", f.excerpt_verified ? "✓ quote proven" : "✗ quote not found"),
      el("span", null, `confidence ${f.confidence != null ? Math.round(f.confidence * 100) + "%" : "n/a"}`),
      el("span", "mono", `#${f.id}`),
    );
    c.append(meta, el("p", "card__why", f.reasoning), redline(f.older_excerpt, f.newer_excerpt));
    return c;
  }

  // ---------- Ask the filings (precomputed, free) ----------
  const qs = $("#qs");
  if (qs) {
    const answerEl = $("#answer");
    const showAnswer = (item) => {
      answerEl.replaceChildren();
      answerEl.append(el("p", "q", `${NAMES[item.ticker] || item.ticker} · ${item.question}`));
      const a = el("p", "a");
      item.answer.split(/(\[\d+\])/).forEach((part) => a.append(/^\[\d+\]$/.test(part) ? el("sup", null, part) : document.createTextNode(part)));
      answerEl.append(a);
      item.citations.forEach((c) => {
        const box = el("div", "cite");
        box.append(el("q", null, c.quote));
        const meta = el("div", "meta");
        meta.append(el("span", null, `[${c.n}]`), el("span", "ok", "✓ found word for word"), el("span", null, `${c.ticker} · Item ${c.item_key} · 10-K filed ${c.filing_date}`));
        const link = el("a", "ul", "SEC filing ↗"); link.href = c.source_url; link.rel = "noopener";
        meta.append(link);
        box.append(meta);
        answerEl.append(box);
      });
      if (motion) G.from(answerEl, { clipPath: "inset(0 100% 0 0)", duration: 0.7, ease: "expo.inOut" });
    };
    fetch("/sample_answers.json").then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then((data) => {
      qs.replaceChildren();
      data.answers.filter((a) => a.citations.length).forEach((item, i) => {
        const c = el("button", "chip");
        c.type = "button";
        c.append(el("span", "tk", item.ticker), document.createTextNode(item.question));
        c.setAttribute("aria-pressed", String(i === 0));
        c.addEventListener("click", () => {
          $$(".chip", qs).forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
          showAnswer(item);
        });
        qs.append(c);
        if (i === 0) showAnswer(item);
      });
      if (motion) ST.refresh();
    }).catch(() => {
      qs.replaceChildren(el("p", "small", "Sample answers aren't published yet. Ask your own questions in Claude with search_filings and verify_quote."));
      $("#ask-note").hidden = true;
    });
  }

  // ---------- Check a quote (GET /api/verify, free) ----------
  const checkForm = $("#check");
  function fillCheckTickers() {
    const sel = $("#check-ticker");
    if (!sel || sel.options.length > 1) return;
    tickersForCheck.forEach((t) => { const o = el("option", null, `${t}  ${NAMES[t] || ""}`.trim()); o.value = t; sel.append(o); });
    sel.value = tickersForCheck.includes("JNJ") ? "JNJ" : "";
  }
  if (checkForm) {
    const verdict = $("#verdict"), btn = $("#check-btn");
    checkForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const ticker = $("#check-ticker").value, quote = $("#check-quote").value.trim();
      if (!ticker || !quote) { verdict.replaceChildren(el("p", "bad", "Pick a company and paste a sentence first.")); return; }
      btn.disabled = true;
      verdict.replaceChildren(el("p", "small", "Checking the filing…"));
      const slow = setTimeout(() => verdict.replaceChildren(el("p", "small", "Waking the free API server, up to a minute…")), 4500);
      try {
        const r = await fetch(`${API_BASE}/verify?${new URLSearchParams({ ticker, quote })}`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const res = await r.json();
        verdict.replaceChildren();
        if (!res.verified) { verdict.append(el("p", "bad", `✗ ${res.reason}`)); return; }
        const m = res.matches[0];
        verdict.append(el("p", "ok", `✓ Found word for word in ${m.ticker}'s 10-K filed ${m.filing_date}, Item ${m.item_key}${res.matches.length > 1 ? ` (and ${res.matches.length - 1} more place${res.matches.length > 2 ? "s" : ""})` : ""}`));
        const ctx = el("p", "ctx");
        const norm = quote.replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/[–—]/g, "-").replace(/\s+/g, " ");
        const i = m.context.indexOf(norm);
        if (i >= 0) ctx.append(document.createTextNode("…" + m.context.slice(0, i)), el("mark", null, m.context.slice(i, i + norm.length)), document.createTextNode(m.context.slice(i + norm.length) + "…"));
        else ctx.textContent = `…${m.context}…`;
        const link = el("a", "ul", "Open the filing on SEC.gov ↗"); link.href = m.source_url; link.rel = "noopener";
        verdict.append(ctx, link);
      } catch (err) {
        verdict.replaceChildren(el("p", "bad", `Couldn't check right now (${err.message}). The free server may be waking up.`));
      } finally { clearTimeout(slow); btn.disabled = false; }
    });
    if (!indexEl) fetch(`${API_BASE}/tickers`).then((r) => r.json()).then((t) => { tickersForCheck.push(...t); fillCheckTickers(); }).catch(() => {});
  }

  // ---------- copy the MCP install command (hero strip + Connect section) ----------
  const CMD = `claude mcp add --transport http delta-ledger ${MCP_URL}`;
  $$(".copy-cmd, #copy-btn").forEach((btn) => {
    const label = btn.textContent;
    btn.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(CMD); btn.textContent = "Copied"; }
      catch { btn.textContent = "Select it to copy"; }
      setTimeout(() => (btn.textContent = label), 2000);
    });
  });

  // ---------- 404: strike the requested path ----------
  const path = $("#nf-path");
  if (path) {
    $(".o", path).textContent = location.pathname;
    if (motion) G.fromTo($(".o", path), { "--s": 0 }, { "--s": 1, duration: 0.9, delay: 0.4, ease: "expo.inOut" });
  }
}
