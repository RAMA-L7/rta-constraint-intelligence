/* ═══════════════════════════════════════════════════════════════════════════
   Ṛta | Business Site JS
   Shared chrome injection · glass nav scroll state · scroll reveals ·
   animated counters · hero terminal typing · install-copy buttons ·
   lightbox-free page transitions
   ═══════════════════════════════════════════════════════════════════════════ */

(function () {
  "use strict";

  document.documentElement.classList.add("js");

  var REDUCED = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Depth-aware base: feature pages live in features/ so shared chrome links
  // need a ../ prefix; every other page lives at the site root.
  var BASE = (window.location.pathname.indexOf("/features/") !== -1) ? "../" : "";

  function rel(path) {
    if (path.indexOf("http") === 0 || path.charAt(0) === "#") return path;
    return BASE + path;
  }

  /* ── Live product facts (keep in sync with rta/evidence/manifest) ─────── */
  var FACTS = {
    productName: "Ṛta Constraint Intelligence with I/O Budgeting",
    version: /* METRICS:start:version_js_str */"2.0.4"/* METRICS:end:version_js_str */,
    totalChecks: /* METRICS:start:total_checks_raw */174/* METRICS:end:total_checks_raw */,
    rules: /* METRICS:start:rule_count_raw */118/* METRICS:end:rule_count_raw */,
    iobEngine: /* METRICS:start:iob_engine_rule_count_raw */35/* METRICS:end:iob_engine_rule_count_raw */,
    iobDiagnostics: /* METRICS:start:iob_diagnostic_code_count_raw */21/* METRICS:end:iob_diagnostic_code_count_raw */,
    iobTotal: /* METRICS:start:iob_total_count_raw */56/* METRICS:end:iob_total_count_raw */,
    tests: /* METRICS:start:test_count_raw */942/* METRICS:end:test_count_raw */,
    suites: /* METRICS:start:benchmark_suites_raw */42/* METRICS:end:benchmark_suites_raw */,
    runners: /* METRICS:start:golden_runner_count_raw */9/* METRICS:end:golden_runner_count_raw */,
    app: "https://github.com/RAMA-L7/rta-constraint-intelligence/releases/latest",
    docs: "https://github.com/RAMA-L7/rta-constraint-intelligence/tree/main/docs",
  };

  /* ── Shared nav / footer ───────────────────────────────────────────────── */
  var NAV_LINKS = [
    ["Features", "index.html#features"],
    ["Platform", "index.html#platform"],
    ["Why Ṛta", "index.html#why"],
    ["Listen", "index.html#audio"],
    ["Install", "index.html#install"],
    ["I/O Budget", "features/budget.html"],
    ["Rules", "features/rules.html"],
    ["Benchmarks", "features/benchmarks.html"],
    ["Launch tool", "https://rta-constraint-intelligence-294wudzqxdnhluyqk6eskp.streamlit.app/"],
  ];
  var FOOTER_GROUPS = [
    ["Capabilities", [
      ["SDC Validation", "features/validation.html"],
      ["Clock Intelligence", "features/clocks.html"],
      ["Design Context", "features/context.html"],
      ["Coverage", "features/coverage.html"],
      ["Interactions", "features/interactions.html"],
      ["Readiness & Gates", "features/readiness.html"],
    ]],
    ["Tools", [
      ["Generator", "features/generator.html"],
      ["Linter", "features/linter.html"],
      ["Converter", "features/converter.html"],
      ["Diff", "features/diff.html"],
      ["Batch", "features/batch.html"],
      ["Corners / MMC", "features/corners.html"],
      ["I/O Budget", "features/budget.html"],
    ]],
    ["Resources", [
      ["Rules Reference", "features/rules.html"],
      ["Advanced Rules", "features/advanced-rules.html"],
      ["GitHub", "https://github.com/RAMA-L7/rta-constraint-intelligence"],
      ["Releases", "https://github.com/RAMA-L7/rta-constraint-intelligence/releases/latest"],
      ["Docs", "https://github.com/RAMA-L7/rta-constraint-intelligence/tree/main/docs"],
    ]],
  ];

  // Lockup logo in nav/footer; the square mark stays as the app icon / favicon.
  function brandImg(cls) {
    return '<img class="' + (cls || "brand-img") + '" src="' + rel("assets/img/rta-lockup.png") + '" alt="Ṛta logo">';
  }

  function renderHeader() {
    var el = document.getElementById("site-header");
    if (!el) return;
    var links = NAV_LINKS.map(function (l) {
      var target = l[1].indexOf("http") === 0 ? ' target="_blank" rel="noopener"' : "";
      return '<a href="' + rel(l[1]) + '"' + target + ">" + l[0] + "</a>";
    }).join("");
    el.innerHTML =
      '<div class="nav-wrap" id="nav-wrap">'
      + '<div class="container-wide nav">'
      + '<a class="brand" href="' + rel("index.html") + '" aria-label="Ṛta home" title="Ṛta">' + brandImg() + "</a>"
      + '<button class="nav-burger" aria-label="Toggle navigation" aria-expanded="false" aria-controls="nav-links">☰</button>'
      + '<nav class="nav-links" id="nav-links">' + links
      + '<a class="btn btn--primary btn--sm nav-cta" href="' + FACTS.docs + '" target="_blank" rel="noopener">Docs &amp; CLI ↗</a>'
      + "</nav></div></div>";
    var burger = el.querySelector(".nav-burger");
    var navLinks = el.querySelector(".nav-links");
    burger.addEventListener("click", function () {
      var open = navLinks.classList.toggle("open");
      burger.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  function renderFooter() {
    var el = document.getElementById("site-footer");
    if (!el) return;
    var cols = FOOTER_GROUPS.map(function (g) {
      var items = g[1].map(function (l) {
        var target = l[1].indexOf("http") === 0 ? ' target="_blank" rel="noopener"' : "";
        return '<a href="' + rel(l[1]) + '"' + target + ">" + l[0] + "</a>";
      }).join("");
      return '<div><h4>' + g[0] + "</h4>" + items + "</div>";
    }).join("");
    el.innerHTML =
      '<div class="footer">'
      + '<div class="container">'
      + '<div class="footer-grid">'      + '<div><a class="brand" href="' + rel("index.html") + '" title="Ṛta">' + brandImg("brand-img brand-img--lg") + "</a>"
      +     '<p style="color:var(--text-secondary);font-size:13.5px;max-width:38ch;margin-top:14px">'
      +     "Ṛta brings order to timing intent, transforming constraints into trusted engineering knowledge through deterministic precision.</p>"
      +     '<div class="chip-row" style="margin-top:16px">'
      +       '<span class="badge badge--success"><span class="sq"></span>Deterministic</span>'
      +       '<span class="badge badge--accent"><span class="sq"></span>Offline-capable</span>'
      +       '<span class="badge badge--info"><span class="sq"></span>No LLM required</span>'
      +     "</div></div>"
      +   cols
      + "</div>"
      + '<div class="footer-bottom">'
      +   '<span>' + FACTS.productName + ' v' + FACTS.version + ' · MIT License</span>'
      +   '<span>Validates SDC &amp; I/O-budget constraint quality, not an STA timing signoff tool.</span>'
      + "</div></div></div>";
  }

  /* ── Glass nav scroll state ───────────────────────────────────────────── */
  function initNavScroll() {
    var wrap = document.getElementById("nav-wrap");
    if (!wrap) return;
    function onScroll() {
      wrap.classList.toggle("scrolled", window.scrollY > 12);
    }
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
  }

  /* ── Scroll reveals ───────────────────────────────────────────────────── */
  function initReveals() {
    var els = document.querySelectorAll(".reveal, .reveal-scale, .reveal-left, .reveal-right, .reveal-zoom, .reveal-blur, .uline");
    if (REDUCED || !("IntersectionObserver" in window)) {
      els.forEach(function (el) { el.classList.add("in"); });
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
    els.forEach(function (el) { io.observe(el); });
  }

  /* ── Animated counters ────────────────────────────────────────────────── */
  function initCounters() {
    var els = document.querySelectorAll("[data-count]");
    if (!els.length) return;
    function animate(el) {
      var target = parseInt(el.getAttribute("data-count"), 10) || 0;
      if (REDUCED) { el.textContent = target.toLocaleString(); return; }
      var dur = 1400;
      var start = null;
      function frame(now) {
        if (!start) start = now;
        var t = Math.min((now - start) / dur, 1);
        var eased = 1 - Math.pow(1 - t, 3);
        el.textContent = Math.round(target * eased).toLocaleString();
        if (t < 1) requestAnimationFrame(frame);
      }
      requestAnimationFrame(frame);
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { animate(en.target); io.unobserve(en.target); }
      });
    }, { threshold: 0.4 });
    els.forEach(function (el) { io.observe(el); });
  }

  /* ── Hero terminal typing ─────────────────────────────────────────────── */
  var HERO_LINES = [
    '<span class="t-cmd">$ rta check design.sdc --netlist top.v --top soc_top</span>',
    '<span class="t-dim">preprocess · 43 constraints · tcl vars resolved</span>',
    '<span class="t-ok">✓ clocks: 4 (2 primary, 2 generated)</span>',
    '<span class="t-ok">✓ references: 61/61 resolved against netlist</span>',
    '<span class="t-dim">clock relations: 6 pairs · coverage: 94% inputs</span>',
    '<span class="t-warn">▲ SDC-151  reset tree rst_n has no timing exception</span>',
    '<span class="t-err">✗ SDC-008  input delay 9.0ns ≥ clock period</span>',
    '<span class="t-dim">readiness: REVIEW_REQUIRED · 2 errors · 1 warning</span>',
    '<span class="t-acc">CONSTRAINT QUALITY ASSESSED - exit 1</span>',
  ];

  function initHeroTerminal() {
    var body = document.getElementById("hero-terminal-body");
    if (!body) return;
    if (REDUCED) {
      body.innerHTML = HERO_LINES.map(function (l) {
        return '<div class="term-line">' + l + "</div>";
      }).join("");
      return;
    }
    var li = 0;
    body.innerHTML = "";
    function typeLine() {
      if (li >= HERO_LINES.length) {
        var cur = document.createElement("div");
        cur.className = "term-line term-cursor";
        body.appendChild(cur);
        return;
      }
      var line = HERO_LINES[li];
      var div = document.createElement("div");
      div.className = "term-line";
      div.style.animationDelay = "0ms";
      body.appendChild(div);
      var plain = line.replace(/<[^>]+>/g, "");
      var i = 0;
      var t = setInterval(function () {
        i++;
        div.innerHTML = renderPartial(line, i);
        if (i >= plain.length) { clearInterval(t); li++; setTimeout(typeLine, 320); }
      }, 12);
    }
    function renderPartial(line, count) {
      var re = /<span class="([^"]+)">([^<]*)<\/span>/g;
      var m, acc = 0;
      var html = "";
      while ((m = re.exec(line)) !== null) {
        var cls = m[1], text = m[2];
        var segStart = acc;
        acc += text.length;
        if (acc <= count) { html += '<span class="' + cls + '">' + text + "</span>"; }
        else {
          var keep = count - segStart;
          if (keep > 0) html += '<span class="' + cls + '">' + text.slice(0, keep) + "</span>";
          return html;
        }
      }
      return html;
    }
    setTimeout(typeLine, 400);
  }

  /* ── Install-copy buttons ─────────────────────────────────────────────── */
  function initInstallCopy() {
    document.querySelectorAll("[data-copy]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var text = btn.getAttribute("data-copy");
        function done() {
          btn.classList.add("copied");
          btn.textContent = "Copied ✓";
          setTimeout(function () {
            btn.classList.remove("copied");
            btn.textContent = "Copy";
          }, 1600);
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(done, done);
        } else {
          var ta = document.createElement("textarea");
          ta.value = text;
          document.body.appendChild(ta);
          ta.select();
          try { document.execCommand("copy"); } catch (e) {}
          document.body.removeChild(ta);
          done();
        }
      });
    });
  }

  /* ── Page transition on internal links (progressive enhancement) ──────── */
  function initPageTransitions() {
    document.body.classList.add("page-enter");
    if (REDUCED || !("requestAnimationFrame" in window)) return;
    document.querySelectorAll("a[href]").forEach(function (a) {
      var href = a.getAttribute("href") || "";
      if (href.indexOf("http") === 0 || href.charAt(0) === "#" || href.indexOf("mailto:") === 0) return;
      a.addEventListener("click", function (e) {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        var target = href;
        document.body.style.transition = "opacity 220ms var(--ease-out)";
        document.body.style.opacity = "0";
        setTimeout(function () { window.location.href = target; }, 220);
      });
    });
  }

  /* ═══ Audio overview player: language switch + NotebookLM-style waveform ═══ */
  function initAudioPlayer() {
    var shell = document.getElementById("audio-player");
    if (!shell) return;

    var audio = new Audio();
    audio.preload = "metadata";

    var playBtn   = document.getElementById("audio-play");
    var iconPlay  = document.getElementById("icon-play");
    var iconPause = document.getElementById("icon-pause");
    var curEl     = document.getElementById("audio-cur");
    var durEl     = document.getElementById("audio-dur");
    var titleEl   = document.getElementById("audio-title");
    var canvas    = document.getElementById("audio-viz");
    var langBtns  = shell.querySelectorAll(".lang-btn");

    var ctx2d = canvas.getContext("2d");
    var rafId = null;
    var dragging = false;

    /* NotebookLM-style full-track waveform: deterministic pseudo-random heights */
    var BARS = 72;
    var heights = [];
    (function seedHeights() {
      var seed = 42;
      function rnd() { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }
      for (var i = 0; i < BARS; i++) {
        var envelope = Math.sin((i / (BARS - 1)) * Math.PI) * 0.55 + 0.45;
        heights.push(0.22 + 0.78 * ((rnd() * 0.6 + rnd() * 0.4) * envelope));
      }
    })();

    function fmt(t) {
      if (!isFinite(t) || t < 0) t = 0;
      var m = Math.floor(t / 60), s = Math.floor(t % 60);
      return m + ":" + (s < 10 ? "0" : "") + s;
    }

    function sizeCanvas() {
      var dpr = window.devicePixelRatio || 1;
      var cw = canvas.clientWidth, ch = canvas.clientHeight;
      if (canvas.width !== Math.round(cw * dpr) || canvas.height !== Math.round(ch * dpr)) {
        canvas.width = Math.round(cw * dpr);
        canvas.height = Math.round(ch * dpr);
        ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
      }
    }

    function progress() {
      return (isFinite(audio.duration) && audio.duration > 0)
        ? audio.currentTime / audio.duration : 0;
    }

    function draw(now) {
      sizeCanvas();
      var w = canvas.clientWidth, h = canvas.clientHeight;
      var mid = h / 2;
      var playing = !audio.paused && !audio.ended;
      var prog = progress();
      var gap = 2;
      var bw = Math.max(2, (w - gap * (BARS - 1)) / BARS);

      ctx2d.clearRect(0, 0, w, h);

      for (var i = 0; i < BARS; i++) {
        var x = i * (bw + gap);
        var frac = (i + 0.5) / BARS;
        var bh = heights[i] * (h - 8);

        if (playing) {
          /* gentle organic wobble, strongest near the playhead */
          var near = 1 - Math.min(1, Math.abs(frac - prog) * 9);
          var wob = Math.sin(now / 240 + i * 0.55) * (2.5 + near * 7);
          bh = Math.max(4, Math.min(h - 4, bh + wob));
        }

        var y = mid - bh / 2;
        if (frac <= prog) {
          var g = ctx2d.createLinearGradient(x, y, x, y + bh);
          g.addColorStop(0, "#38BDF8");
          g.addColorStop(1, "#818CF8");
          ctx2d.fillStyle = g;
        } else {
          ctx2d.fillStyle = "rgba(148,163,184,0.20)";
        }
        ctx2d.beginPath();
        if (ctx2d.roundRect) { ctx2d.roundRect(x, y, bw, bh, bw / 2); } else { ctx2d.rect(x, y, bw, bh); }
        ctx2d.fill();
      }

      /* playhead glow */
      if (prog > 0 && prog < 1) {
        var px = prog * w;
        var pg = ctx2d.createLinearGradient(px - 12, 0, px + 12, 0);
        pg.addColorStop(0, "rgba(56,189,248,0)");
        pg.addColorStop(0.5, "rgba(56,189,248," + (playing ? "0.35" : "0.18") + ")");
        pg.addColorStop(1, "rgba(56,189,248,0)");
        ctx2d.fillStyle = pg;
        ctx2d.fillRect(px - 12, 0, 24, h);
      }
    }

    function loop(ts) {
      draw(ts);
      curEl.textContent = fmt(audio.currentTime);
      if (!audio.paused && !audio.ended) {
        rafId = requestAnimationFrame(loop);
      } else {
        rafId = null;
      }
    }

    function startLoop() {
      if (!rafId) rafId = requestAnimationFrame(loop);
    }

    function stopLoopAndDraw() {
      if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
      draw(0);
      curEl.textContent = fmt(audio.currentTime);
    }

    function setLang(btn) {
      var wasPlaying = !audio.paused;
      langBtns.forEach(function (b) {
        var active = b === btn;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-selected", active ? "true" : "false");
      });
      audio.src = btn.getAttribute("data-src");
      titleEl.textContent = btn.getAttribute("data-title") || btn.textContent;
      curEl.textContent = "0:00";
      durEl.textContent = "0:00";
      draw(0);
      if (wasPlaying) { audio.play().catch(function () {}); }
    }

    function updatePlayIcon() {
      var playing = !audio.paused && !audio.ended;
      iconPlay.style.display = playing ? "none" : "";
      iconPause.style.display = playing ? "" : "none";
      playBtn.classList.toggle("is-playing", playing);
      playBtn.setAttribute("aria-label", playing ? "Pause" : "Play");
      if (playing) { startLoop(); } else { stopLoopAndDraw(); }
    }

    langBtns.forEach(function (b) {
      b.addEventListener("click", function () { setLang(b); });
    });

    playBtn.addEventListener("click", function () {
      if (audio.paused) { audio.play().catch(function () {}); }
      else { audio.pause(); }
    });

    audio.addEventListener("play", updatePlayIcon);
    audio.addEventListener("pause", updatePlayIcon);
    audio.addEventListener("ended", updatePlayIcon);

    audio.addEventListener("loadedmetadata", function () {
      durEl.textContent = fmt(audio.duration);
    });

    /* click or drag on the waveform to seek (NotebookLM behaviour) */
    function seekFromEvent(e) {
      var rect = canvas.getBoundingClientRect();
      var frac = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
      if (isFinite(audio.duration) && audio.duration > 0) {
        audio.currentTime = frac * audio.duration;
        curEl.textContent = fmt(audio.currentTime);
        draw(0);
      }
    }
    canvas.style.cursor = "pointer";
    canvas.addEventListener("pointerdown", function (e) {
      dragging = true;
      try { canvas.setPointerCapture(e.pointerId); } catch (err) {}
      seekFromEvent(e);
    });
    canvas.addEventListener("pointermove", function (e) {
      if (dragging) seekFromEvent(e);
    });
    canvas.addEventListener("pointerup", function () { dragging = false; });

    window.addEventListener("resize", function () {
      if (!rafId) draw(0);
    });

    // Preload metadata for default language so duration shows immediately.
    audio.src = langBtns[0].getAttribute("data-src");
    draw(0);
  }

/* ── Evidence plate viewer: a focused inspection surface for one diagram ───
     Vanilla, no dependency, no toolbar. Loads the original SVG so the artwork
     stays vector-sharp, scaled to fit the viewport with no scrolling. The
     trigger is a real <button>, so keyboard activation and focus come from the
     platform. Three ways out, always: close button, ESC, or the backdrop.

     The overlay is attached to <html>, never <body>: the page-entry animation
     leaves a transform on <body>, and a transformed ancestor becomes the
     containing block for position:fixed descendants — which would drag the
     overlay (and its close button) off-screen. */
  function initPlateViewer() {
    var figures = document.querySelectorAll(".plate");
    if (!figures.length) return;

    var box = document.createElement("div");
    box.className = "plate-lightbox";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-labelledby", "plate-viewer-title");
    box.innerHTML =
      '<div class="plate-lightbox-bar">' +
        '<span class="plate-lightbox-title" id="plate-viewer-title"></span>' +
        '<button type="button" class="plate-lightbox-close" data-plate-close aria-label="Close plate preview">&times;</button>' +
      '</div>' +
      '<div class="plate-lightbox-canvas"><img class="plate-lightbox-image" data-plate-image alt=""></div>';
    document.documentElement.appendChild(box);

    var titleEl = box.querySelector(".plate-lightbox-title");
    var img = box.querySelector("[data-plate-image]");
    var closeBtn = box.querySelector("[data-plate-close]");

    var lastFocus = null;
    var locked = null;

    function open(trigger) {
      var plateImg = trigger.querySelector("img");
      if (!plateImg) return;
      var tag = trigger.closest(".plate").querySelector(".plate-tag");

      img.src = plateImg.getAttribute("src");
      img.alt = plateImg.getAttribute("alt") || "";
      // Title reuses the existing caption; no second block of copy.
      titleEl.textContent = tag ? tag.textContent : (plateImg.getAttribute("alt") || "Evidence plate");

      lastFocus = trigger;
      box.classList.add("is-open");
      // Lock scrolling with overflow:hidden rather than position:fixed on
      // <body>. position:fixed would also re-anchor the overlay (see above)
      // and needs manual scroll restoration to avoid drift. overflow:hidden
      // keeps the current offset untouched, so nothing has to be restored.
      if (!locked) {
        locked = { y: window.pageYOffset || 0, html: document.documentElement.style.overflow, body: document.body.style.overflow };
        document.documentElement.style.overflow = "hidden";
        document.body.style.overflow = "hidden";
      }
      // The overlay fades in via visibility, so it is still unfocusable in
      // the same tick it gains .is-open. Move focus on the next frame.
      requestAnimationFrame(function () { closeBtn.focus(); });
    }

    function close() {
      if (!box.classList.contains("is-open")) return;
      box.classList.remove("is-open");
      var restoreY = null;
      if (locked) {
        document.documentElement.style.overflow = locked.html;
        document.body.style.overflow = locked.body;
        restoreY = locked.y;
        locked = null;
      }
      img.removeAttribute("src");
      // Return focus without letting the browser scroll the trigger back into
      // view, then re-assert the offset: on narrow screens the focus scroll
      // could otherwise land after the unlock and leave the reader a few
      // pixels from where they were.
      if (lastFocus && lastFocus.focus) {
        try { lastFocus.focus({ preventScroll: true }); }
        catch (err) { lastFocus.focus(); }
      }
      lastFocus = null;
      if (restoreY !== null && window.pageYOffset !== restoreY) window.scrollTo(0, restoreY);
    }

    /* Wrap each plate's <img> in a labelled button, once. */
    Array.prototype.forEach.call(figures, function (figure) {
      var plateImg = figure.querySelector("img");
      if (!plateImg || figure.querySelector(".plate-open")) return;
      var tag = figure.querySelector(".plate-tag");
      var name = tag ? tag.textContent.trim() : (plateImg.getAttribute("alt") || "evidence plate");

      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "plate-open";
      btn.setAttribute("aria-label", "View evidence plate larger: " + name);
      btn.innerHTML =
        '<span class="plate-hint" aria-hidden="true">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
        '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>View larger</span>';

      figure.insertBefore(btn, plateImg);
      btn.appendChild(plateImg);
      btn.addEventListener("click", function () { open(btn); });
    });

    /* Close via the button, or by clicking anywhere outside the diagram.
       The canvas fills the viewport, so "outside the diagram" means the
       canvas area around the image, not the overlay box itself. */
    box.addEventListener("click", function (e) {
      if (e.target.closest("[data-plate-close]")) { close(); return; }
      if (e.target === box || e.target.classList.contains("plate-lightbox-canvas")) close();
    });

    document.addEventListener("keydown", function (e) {
      if (!box.classList.contains("is-open")) return;
      if (e.key === "Escape" || e.key === "Esc") { e.preventDefault(); close(); return; }
      if (e.key !== "Tab") return;
      // One focusable control inside, so Tab is held here.
      e.preventDefault();
      closeBtn.focus();
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    renderHeader();
    renderFooter();
    initNavScroll();
    initReveals();
    initCounters();
    initHeroTerminal();
    initInstallCopy();
    initPageTransitions();
    initAudioPlayer();
    initPlateViewer();
  });
})();
