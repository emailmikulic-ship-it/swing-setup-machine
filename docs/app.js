(() => {
  "use strict";

  const WL_KEY = "swing_setup_watchlist_v1";

  const state = {
    latest: null,
    charts: null,
    activeTab: "setups",
    filter: "all",
    indexFilter: "all",
    search: "",
    sectorSort: "chg_1w",
    selectedSymbol: null,
    customTvQuery: null,
    layers: { patterns: true, fibo: true, mas: true, trade: true, channel: true, gaps: true },
    watchlist: loadWatchlist(),
    lwChart: null,
    resizeObserver: null,
    mpRangeDays: 252,
    mpShow: { ema21: true, sma50: true, sma200: true, regimes: true, signals: true },
    mpHoverIndex: null,
    mpChartGeometry: null,
  };

  const SCANNER_LABELS = {
    sma200: "🎯 200 SMA",
    bollinger: "💥 Squeeze",
    trend: "📈 Trend",
    volpop: "🚀 Vol-Pop",
    focus: "📐 Fokuszone",
    pattern: "🔷 Formation",
  };

  const FILTER_HINTS = {
    all: "Sortiert nach höchstem Setup-Score (Mehrfach-Signale, Fokuszone, Formationen, Trend, Qualität & CRV).",
    watchlist: "Deine persönlich mit ★ angepinnten Swing-Kandidaten (lokal auf diesem Gerät gespeichert).",
    multi: "Aktien, die gleichzeitig in 2 oder mehr Scannern auftauchen – stärkste Bestätigung.",
    focus: "Long-Pullbacks direkt (±2 %) an einer Überlagerung aus Auto-Fibo, SMA 200, Wochen-EMA 50, Support oder offenem Gap.",
    pattern: "Nur bullische Chartformationen (Doppelboden W, Bullenflagge, Inverse SKS) – ODER-Logik mit sanftem Bonus (+6/+9 Pkt.), inkl. Nackenlinie & Kontur im Chart.",
    sma200: "Profitable Qualitätsaktien (ROE ≥ 12 % oder Marge ≥ 8 %) innerhalb von ±5 % der 200-Tage-Linie.",
    bollinger: "Extreme Volatilitäts-Kompression (Bandbreite ≤ 8 % & ≥ 30 % enger als üblich) – Ausbruch beobachten.",
    trend: "Aufwärtstrend auf Wochen- (EMA 50) & Tagesbasis (EMA 20) mit starkem Wochen-ADX > 20.",
    volpop: "Starker Tagesimpuls (≥ +2,0 % Kursplus & ≥ 1,8× Normalvolumen gegenüber 20-Tage-Schnitt).",
  };

  const FALLBACK_ALIASES = {
    "GOOGL": ["Google", "Alphabet", "GOOG"],
    "PROT.OL": ["Protektor", "Protector", "Protector Forsikring"],
    "MUV2.DE": ["Munich Re", "Münchener Rück", "Muenchner Rueck"],
    "HNR1.DE": ["Hannover Re", "Hannover Rück", "Hannover Rueck"],
    "ALV.DE": ["Allianz"],
    "CS.PA": ["AXA"],
    "AV.L": ["Aviva"],
    "LGEN.L": ["Legal & General", "L&G"],
    "ADM.L": ["Admiral", "Admiral Group"],
    "PRU.L": ["Prudential UK", "Prudential London", "Prudential plc"],
    "PRU": ["Prudential US", "Prudential Financial"],
    "PGR": ["Progressive"],
    "GJF.OL": ["Gjensidige", "Gjensidige Forsikring"],
    "STB.OL": ["Storebrand"],
    "8058.T": ["Mitsubishi", "Mitsubishi Corp", "Mitsubishi Tokio"],
    "MSBHF": ["Mitsubishi ADR"],
    "META": ["Facebook", "Meta"],
    "BRK-B": ["Berkshire", "Buffett"],
    "ZURN.SW": ["Zürich", "Zurich"],
    "FHZN.SW": ["Flughafen Zürich", "Zurich Airport"],
    "EIN.DE": ["Einhell"],
  };

  function normText(str) {
    return String(str ?? "")
      .toLowerCase()
      .replace(/ä/g, "a")
      .replace(/ö/g, "o")
      .replace(/ü/g, "u")
      .replace(/ß/g, "ss")
      .trim();
  }

  function toTradingViewSymbol(rawInput) {
    const t = String(rawInput || "").trim().toUpperCase();
    if (!t) return "SPY";
    if (t.includes(":")) return t;
    const specialMap = {
      "^GSPC": "SP:SPX",
      "^NDX": "NASDAQ:NDX",
      "^GDAXI": "XETR:DAX",
      "^N225": "TSE:NI225",
      "^HSI": "HSI:HSI",
      "DX-Y.NYB": "TVC:DXY",
      "BTC-USD": "BITSTAMP:BTCUSD",
    };
    if (specialMap[t]) return specialMap[t];
    const exchangeMap = [
      [".DE", "XETR"], [".PA", "EURONEXT"], [".AS", "EURONEXT"], [".BR", "EURONEXT"],
      [".MI", "MIL"], [".MC", "BME"], [".SW", "SIX"], [".HE", "OMXHEX"], [".OL", "OSL"],
      [".TO", "TSX"], [".V", "TSXV"], [".SI", "SGX"], [".KS", "KRX"], [".L", "LSE"],
      [".T", "TSE"], [".HK", "HKEX"],
    ];
    for (const [suffix, exch] of exchangeMap) {
      if (t.endsWith(suffix)) {
        let base = t.slice(0, -suffix.length).replace(/-/g, "_");
        if (suffix === ".HK") base = base.replace(/^0+/, "") || base;
        return `${exch}:${base}`;
      }
    }
    return t.replace(/-/g, ".");
  }

  function toTradingViewUrl(symbolOrTv) {
    const tvSym = toTradingViewSymbol(symbolOrTv);
    return `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(tvSym)}`;
  }

  function getItemAliases(item) {
    const fromItem = Array.isArray(item && item.aliases) ? item.aliases : [];
    const fromFallback = (item && FALLBACK_ALIASES[item.symbol]) || [];
    return [...new Set([...fromItem, ...fromFallback])];
  }

  function getChartCatalog() {
    if (!state.latest) return [];
    if (Array.isArray(state.latest.chart_catalog) && state.latest.chart_catalog.length) {
      return state.latest.chart_catalog;
    }
    // Abwärtskompatibilität für ältere latest.json ohne chart_catalog
    return (state.latest.setups || []).map((s) => ({
      symbol: s.symbol,
      name: s.name,
      aliases: getItemAliases(s),
      sector: s.sector || "",
      indices: s.indices || [],
      is_favorite: (s.indices || []).includes("Favorit"),
      has_setup: true,
      has_chart: Boolean(s.has_chart),
      score: s.score,
      setup_type: s.setup_type,
      price_eur: s.price_eur,
      day_chg: s.day_chg,
      dist_sma200: s.dist_sma200,
      rsi14: s.rsi14,
      stop_eur: s.stop_eur,
      target1_eur: s.target1_eur,
      target2_eur: s.target2_eur,
      risk_pct: s.risk_pct,
      reward_pct: s.reward_pct,
      crv: s.crv,
      focus_signals: s.focus_signals || [],
      patterns: s.patterns || [],
      earnings_date: s.earnings_date,
      earnings_days: s.earnings_days,
      tv_url: s.tv_url || toTradingViewUrl(s.symbol),
      tv_symbol: s.tv_symbol || toTradingViewSymbol(s.symbol),
    }));
  }

  function loadWatchlist() {
    try {
      const raw = JSON.parse(localStorage.getItem(WL_KEY) || "[]");
      return new Set(Array.isArray(raw) ? raw : []);
    } catch {
      return new Set();
    }
  }

  function saveWatchlist() {
    try {
      localStorage.setItem(WL_KEY, JSON.stringify([...state.watchlist]));
    } catch {}
    const el = document.getElementById("wl-count");
    if (el) el.textContent = String(state.watchlist.size);
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtEur(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "–";
    return `${Number(val).toFixed(2).replace(".", ",")} €`;
  }

  function fmtPct(val, digits = 1) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "–";
    const n = Number(val);
    const sign = n > 0 ? "+" : "";
    return `${sign}${n.toFixed(digits).replace(".", ",")} %`;
  }

  function formatLocalTimestamp(isoUtc) {
    if (!isoUtc) return "–";
    const d = new Date(isoUtc);
    if (Number.isNaN(d.getTime())) return isoUtc;
    return d.toLocaleString("de-DE", {
      day: "2-digit", month: "2-digit", year: "numeric",
      hour: "2-digit", minute: "2-digit",
    }) + " Uhr";
  }

  function heatColor(pct) {
    if (pct === null || pct === undefined) return { bg: "#f8fafc", fg: "#64748b" };
    if (pct >= 3.0) return { bg: "#bbf7d0", fg: "#14532d" };
    if (pct >= 1.0) return { bg: "#dcfce7", fg: "#166534" };
    if (pct > 0.1) return { bg: "#f0fdf4", fg: "#15803d" };
    if (pct <= -3.0) return { bg: "#fecaca", fg: "#7f1d1d" };
    if (pct <= -1.0) return { bg: "#fee2e2", fg: "#991b1b" };
    if (pct < -0.1) return { bg: "#fef2f2", fg: "#b91c1c" };
    return { bg: "#f8fafc", fg: "#475569" };
  }

  // ---------------------------------------------------------------------------
  // Daten laden (latest.json sofort, charts.json im Hintergrund)
  // ---------------------------------------------------------------------------
  async function loadData(bust = false) {
    const q = bust ? `?t=${Date.now()}` : "";
    const metaEl = document.getElementById("header-meta");
    if (metaEl) metaEl.textContent = "Lade Scan-Daten…";
    try {
      const resp = await fetch(`data/latest.json${q}`, { cache: bust ? "no-store" : "default" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.latest = await resp.json();
      renderAll();

      // Charts im Hintergrund nachladen
      fetch(`data/charts.json${q}`, { cache: bust ? "no-store" : "default" })
        .then((r) => (r.ok ? r.json() : null))
        .then((ch) => {
          if (ch) {
            state.charts = ch;
            if (state.activeTab === "chart") renderChartTab();
          }
        })
        .catch(() => {});
    } catch (err) {
      if (metaEl) metaEl.textContent = "Fehler beim Laden";
      const grid = document.getElementById("setup-grid");
      if (grid) {
        grid.innerHTML = `<div class="surface empty-state">❌ Daten konnten nicht geladen werden (${esc(err.message)}). Bitte kurz neu laden.</div>`;
      }
    }
  }

  // ---------------------------------------------------------------------------
  // Rendering: Header & Startseiten-Briefing
  // ---------------------------------------------------------------------------
  function renderHeader() {
    const d = state.latest;
    if (!d) return;
    const ts = formatLocalTimestamp(d.generated_at_utc);
    const demoTag = d.is_demo ? " · Demo-Vorschau" : "";
    const metaEl = document.getElementById("header-meta");
    if (metaEl) {
      metaEl.textContent = `Stand: ${ts} · ${d.universe_count} Aktien · EUR/USD ${d.eurusd}${demoTag}`;
    }
    const wlEl = document.getElementById("wl-count");
    if (wlEl) wlEl.textContent = String(state.watchlist.size);
  }

  function renderBriefing() {
    const el = document.getElementById("home-briefing");
    if (!el || !state.latest) return;
    const macro = state.latest.macro || {};
    const tl = macro.traffic_light || { level: "green", title: "Ruhiges Umfeld", text: "" };
    const fg = macro.fear_greed;
    const vix = (macro.market || {}).vix;
    const sched = macro.schedule || [];
    const dangers = sched.filter((r) => r.phase === "danger").slice(0, 3);

    const fgTxt = fg ? `Fear &amp; Greed: <b>${fg.score}</b> (${esc(fg.rating_de)})` : "Fear &amp; Greed: –";
    const vixTxt = vix !== null && vix !== undefined ? `VIX: <b>${Number(vix).toFixed(1).replace(".", ",")}</b>` : "VIX: –";
    const ampelIcon = { green: "🟢", yellow: "🟡", orange: "🟠", red: "🔴" }[tl.level] || "🟢";

    const dangerPills = dangers.length
      ? dangers
          .map((r) => {
            const tag = (r.danger_tags || []).join(" + ") || "Makro";
            return `<span class="pill pill-red">⚠️ ${esc(r.date_label)}: ${esc(tag)}</span>`;
          })
          .join("")
      : `<span class="pill pill-green">✅ Keine großen US-Gefahren-Termine in den nächsten 14 Tagen</span>`;

    const sec = state.latest.sectors || {};
    const reg = sec.regime || { code: "mixed", label: "Rotation", detail: "" };
    const regPillClass = reg.code === "risk_on" ? "pill-green" : reg.code === "defensive" ? "pill-amber" : "pill-slate";
    const topPills = (sec.top3 || [])
      .map((r) => `<span class="pill pill-green">${esc(r.label.split(" /")[0])} ${fmtPct(r.chg_1w)}</span>`)
      .join("");
    const flopPills = (sec.flop3 || [])
      .map((r) => `<span class="pill pill-red">${esc(r.label.split(" /")[0])} ${fmtPct(r.chg_1w)}</span>`)
      .join("");

    const extraBits = [];
    if (sec.gold && sec.gold.chg_1w !== null) {
      extraBits.push(`Gold: <b>${fmtPct(sec.gold.chg_1d)}</b> (1T) / <b>${fmtPct(sec.gold.chg_1w)}</b> (1W)`);
    }
    if (sec.dxy && sec.dxy.chg_1w !== null) {
      extraBits.push(`USD (DXY): <b>${fmtPct(sec.dxy.chg_1d)}</b> (1T) / <b>${fmtPct(sec.dxy.chg_1w)}</b> (1W)`);
    }

    const mpWrap = state.latest.market_pulse;
    let pulseBannerHtml = "";
    if (mpWrap && mpWrap.market_pulse) {
      const mp = mpWrap.market_pulse;
      const distCount = (mpWrap.distribution_days || {}).active_count ?? 0;
      const ma = mpWrap.moving_averages || {};
      const spLatest = mpWrap.latest || {};
      const light = mp.traffic_light || "yellow";
      const distPillCls = distCount >= 5 ? "pill-red" : distCount >= 3 ? "pill-amber" : "pill-green";
      const maPill = (lbl, obj) => {
        if (!obj || obj.above === null || obj.above === undefined) return "";
        return `<span class="pill ${obj.above ? "pill-green" : "pill-red"}">${obj.above ? "✓" : "✕"} ${lbl}</span>`;
      };
      const rally = (mpWrap.rally_and_ftd || {}).current_rally || {};
      const rallyPill = rally.in_correction && rally.attempt_active
        ? `<span class="pill pill-amber">Rallye-Tag ${rally.rally_day}${rally.ftd_window_open ? " · FTD-Fenster offen" : ""}</span>`
        : "";
      const spCloseTxt = spLatest.close != null
        ? `S&amp;P 500: <b>${Number(spLatest.close).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b> (${fmtPct(spLatest.pct_change, 2)})`
        : "";

      pulseBannerHtml = `
        <div class="briefing-pulse mp-state-${esc(light)}" data-open-tab="pulse" role="button" tabindex="0" title="IBD Market Pulse Details &amp; Chart öffnen">
          <div class="bp-top">
            <div class="bp-left">
              <div class="bp-mini-light" aria-hidden="true">
                <span class="bp-dot red ${light === "red" ? "is-on" : ""}"></span>
                <span class="bp-dot yellow ${light === "yellow" ? "is-on" : ""}"></span>
                <span class="bp-dot green ${light === "green" ? "is-on" : ""}"></span>
              </div>
              <div>
                <div class="bp-title-row">
                  <span class="bp-title">S&amp;P 500 IBD Market Pulse: ${esc(mp.trend_status)}</span>
                  <span class="pill pill-slate mono">Quote: ${esc(mp.recommended_exposure)}</span>
                </div>
                <div class="bp-sub">${esc(mp.beginner_subtitle || mp.beginner_verdict)}</div>
              </div>
            </div>
            <div class="bp-right">
              <span class="ampel-metrics mono">${spCloseTxt} · Score <b>${mp.health_score}/100</b></span>
              <span class="bp-cta">Details &amp; Chart →</span>
            </div>
          </div>
          <div class="bp-meta-row">
            <span class="pill ${distPillCls}">D-Days (25T): ${distCount} aktiv</span>
            ${maPill("21-EMA", ma.ema_21)}
            ${maPill("50-SMA", ma.sma_50)}
            ${maPill("200-SMA", ma.sma_200)}
            ${rallyPill}
          </div>
        </div>
      `;
    }

    el.innerHTML = `
      ${pulseBannerHtml}

      <div class="ampel-banner ampel-${esc(tl.level)}">
        <div class="ampel-top">
          <div class="ampel-title">${ampelIcon} Makro &amp; Sentiment: ${esc(tl.title)}</div>
          <div class="ampel-metrics mono">${fgTxt} · ${vixTxt}</div>
        </div>
        <div class="ampel-text">${esc(tl.text)}</div>
        <div class="danger-row">
          <b>Gefahren-Termine:</b> ${dangerPills}
        </div>
      </div>

      <div class="sector-pulse">
        <div class="pulse-row">
          <span class="pill ${regPillClass}">${esc(reg.label)}</span>
          <span class="mono" style="font-size:11.5px;color:#475569;">${extraBits.join(" · ")}</span>
        </div>
        <div class="pulse-pills">
          <b style="font-size:11.8px;">🔥 Top (1W):</b> ${topPills || "–"}
        </div>
        <div class="pulse-pills">
          <b style="font-size:11.8px;">❄️ Schwach:</b> ${flopPills || "–"}
        </div>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Rendering: Tab 1 (Setups)
  // ---------------------------------------------------------------------------
  function getFilteredSetups() {
    if (!state.latest || !Array.isArray(state.latest.setups)) return [];
    const q = normText(state.search);
    return state.latest.setups.filter((s) => {
      if (state.filter === "watchlist" && !state.watchlist.has(s.symbol)) return false;
      if (state.filter === "multi" && s.scanners.length < 2) return false;
      if (["focus", "pattern", "sma200", "bollinger", "trend", "volpop"].includes(state.filter) && !s.scanners.includes(state.filter)) {
        return false;
      }
      if (state.indexFilter !== "all" && !(s.indices || []).includes(state.indexFilter)) return false;
      if (q) {
        const aliases = getItemAliases(s).join(" ");
        const patTxt = (s.patterns || []).map((p) => `${p.label} ${p.status}`).join(" ");
        const hay = normText(`${s.symbol} ${s.name} ${aliases} ${s.sector || ""} ${(s.focus_signals || []).join(" ")} ${patTxt}`);
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderSetups() {
    const grid = document.getElementById("setup-grid");
    const hint = document.getElementById("filter-hint");
    if (!grid || !state.latest) return;

    const list = getFilteredSetups();
    if (hint) {
      hint.innerHTML = `<span><b>${list.length} Setups</b> · ${esc(FILTER_HINTS[state.filter] || "")}</span>`;
    }

    if (!list.length) {
      const msg = state.filter === "watchlist"
        ? "Deine Merkliste ist noch leer – tippe bei spannenden Aktien auf ☆, um sie hier festzupinnen."
        : "Keine Aktien für diesen Filter gefunden.";
      grid.innerHTML = `<div class="surface empty-state" style="grid-column:1/-1;">${msg}</div>`;
      return;
    }

    grid.innerHTML = list
      .map((s) => {
        const scCls = s.score >= 75 ? "score-high" : s.score >= 58 ? "score-mid" : "score-std";
        const chgCls = s.day_chg >= 0 ? "chg-pos" : "chg-neg";
        const starred = state.watchlist.has(s.symbol);
        const patterns = Array.isArray(s.patterns) ? s.patterns : [];

        const scannerBadges = s.scanners
          .filter((k) => !(k === "pattern" && patterns.length))
          .map((k) => `<span class="pill ${k === "focus" || k === "sma200" ? "pill-blue" : k === "pattern" ? "pill-cyan" : "pill-slate"}">${SCANNER_LABELS[k] || k}</span>`)
          .join("");

        const patternBadges = patterns
          .map((p) => `<span class="pill pill-cyan">🔷 ${esc(p.label)} (${esc(p.status)})</span>`)
          .join("");

        const earningsBadge =
          s.earnings_days !== null && s.earnings_days !== undefined && s.earnings_days <= 14
            ? `<span class="pill pill-red">⚠️ Zahlen in ${s.earnings_days} T. (${esc(s.earnings_date)})</span>`
            : "";

        const dipBadge =
          s.rsi14 <= 40
            ? `<span class="pill pill-green">RSI ${s.rsi14} (Dip)</span>`
            : s.willr <= -80
              ? `<span class="pill pill-green">W%R ${s.willr} (Dip)</span>`
              : "";

        const focusLine =
          s.focus_signals && s.focus_signals.length
            ? `<span><b>Fokuszone:</b> ${esc(s.focus_signals.join(" · "))}</span>`
            : patterns.length
              ? `<span><b>Formation:</b> ${esc(patterns[0].label)} · Nackenlinie ${fmtEur(patterns[0].neckline_eur)}</span>`
              : s.bb_comp_pct
                ? `<span><b>Squeeze:</b> ${s.bb_comp_pct}% enger (BW ${s.bb_bw}%)</span>`
                : s.dist_sma200 !== null
                  ? `<span><b>SMA 200:</b> ${fmtPct(s.dist_sma200)} · RSI ${s.rsi14}</span>`
                  : `<span><b>W-ADX:</b> ${s.w_adx} · RSI ${s.rsi14}</span>`;

        const crvCls = s.crv >= 2.0 ? "crv-good" : "";
        return `
          <article class="setup-card" data-symbol="${esc(s.symbol)}">
            <div class="setup-head">
              <div class="setup-id">
                <div class="score-ring ${scCls}">${s.score}<small>Score</small></div>
                <div class="setup-title-wrap">
                  <div class="setup-sym-row">
                    <span class="setup-sym">${esc(s.symbol)}</span>
                    <span class="pill pill-amber">${esc(s.setup_type)}</span>
                  </div>
                  <div class="setup-name">${esc(s.name)}${s.sector ? ` · ${esc(s.sector)}` : ""}</div>
                </div>
              </div>
              <div class="setup-right">
                <div class="setup-price-block mono">
                  <div class="setup-price">${fmtEur(s.price_eur)}</div>
                  <div class="setup-chg ${chgCls}">${fmtPct(s.day_chg, 2)}</div>
                </div>
                <button type="button" class="star-btn ${starred ? "starred" : ""}" data-star="${esc(s.symbol)}" aria-label="Merkliste umschalten">${starred ? "★" : "☆"}</button>
              </div>
            </div>

            <div class="setup-tags">${scannerBadges}${patternBadges}${dipBadge}${earningsBadge}</div>

            <div class="trade-plan-strip mono">
              <div class="tp-cell">
                <div class="tp-lbl">Entry</div>
                <div class="tp-val">${fmtEur(s.price_eur)}</div>
              </div>
              <div class="tp-cell">
                <div class="tp-lbl">Stop (-${s.risk_pct}%)</div>
                <div class="tp-val stop">${fmtEur(s.stop_eur)}</div>
              </div>
              <div class="tp-cell">
                <div class="tp-lbl">Ziel (+${s.reward_pct}%)</div>
                <div class="tp-val target">${fmtEur(s.target1_eur)}</div>
              </div>
              <div class="tp-cell">
                <div class="tp-lbl">CRV</div>
                <div class="tp-val ${crvCls}">${String(s.crv).replace(".", ",")} : 1</div>
              </div>
            </div>

            <div class="setup-foot">
              ${focusLine}
              <span style="color:#1d4ed8;font-weight:600;">Chart öffnen →</span>
            </div>
          </article>
        `;
      })
      .join("");
  }

  // ---------------------------------------------------------------------------
  // Rendering: Tab 2 (Interaktiver Chart + Freie Suche + TradingView Embed)
  // ---------------------------------------------------------------------------
  function populateChartSelect() {
    const sel = document.getElementById("chart-select");
    if (!sel || !state.latest) return;
    const catalog = getChartCatalog();
    const setupItems = catalog.filter((c) => c.has_setup);
    const favOnlyItems = catalog.filter((c) => !c.has_setup);

    let html = "";
    if (setupItems.length) {
      html += `<optgroup label="🔥 Aktive Setups (${setupItems.length})">` +
        setupItems
          .map((c) => `<option value="${esc(c.symbol)}">${esc(c.symbol)} — ${esc(c.name)} (Score ${c.score} · ${esc(c.setup_type)})</option>`)
          .join("") +
        `</optgroup>`;
    }
    if (favOnlyItems.length) {
      html += `<optgroup label="⭐ Weitere Favoriten (${favOnlyItems.length})">` +
        favOnlyItems
          .map((c) => `<option value="${esc(c.symbol)}">${esc(c.symbol)} — ${esc(c.name)}${c.has_chart ? " (Favorit)" : " (TradingView)"}</option>`)
          .join("") +
        `</optgroup>`;
    }
    sel.innerHTML = html;

    if (!state.selectedSymbol && catalog.length) {
      state.selectedSymbol = catalog[0].symbol;
    }
    if (!state.customTvQuery && state.selectedSymbol && catalog.some((c) => c.symbol === state.selectedSymbol)) {
      sel.value = state.selectedSymbol;
    }
  }

  function findCatalogMatches(rawQuery) {
    const q = normText(rawQuery);
    if (!q) return [];
    const catalog = getChartCatalog();
    const scored = [];
    for (const item of catalog) {
      const symN = normText(item.symbol);
      const nameN = normText(item.name);
      const aliasesN = getItemAliases(item).map(normText);
      const secN = normText(item.sector || "");
      let rank = 0;
      if (symN === q) rank = 100;
      else if (aliasesN.some((a) => a === q)) rank = 95;
      else if (symN.startsWith(q)) rank = 85;
      else if (aliasesN.some((a) => a.startsWith(q))) rank = 80;
      else if (nameN.startsWith(q)) rank = 75;
      else if (aliasesN.some((a) => a.includes(q))) rank = 65;
      else if (nameN.includes(q) || symN.includes(q)) rank = 55;
      else if (secN.includes(q)) rank = 35;
      if (rank > 0) {
        if (item.has_chart) rank += 4;
        if (item.has_setup) rank += 2;
        scored.push({ item, rank });
      }
    }
    scored.sort((a, b) => b.rank - a.rank || (b.item.score || 0) - (a.item.score || 0));
    return scored.slice(0, 8).map((x) => x.item);
  }

  function hideChartSuggestions() {
    const box = document.getElementById("chart-suggestions");
    if (box) {
      box.hidden = true;
      box.innerHTML = "";
    }
  }

  function renderChartSuggestions(rawQuery) {
    const box = document.getElementById("chart-suggestions");
    if (!box) return;
    const trimmed = String(rawQuery || "").trim();
    if (!trimmed) {
      hideChartSuggestions();
      return;
    }
    const matches = findCatalogMatches(trimmed);
    const tvSym = toTradingViewSymbol(trimmed);
    const localRows = matches
      .map((m) => {
        const badge = m.has_setup
          ? `<span class="pill pill-blue">Score ${m.score}</span>`
          : m.has_chart
            ? `<span class="pill pill-amber">⭐ Favorit</span>`
            : `<span class="pill pill-slate">TradingView</span>`;
        const priceTxt = m.price_eur !== null && m.price_eur !== undefined ? `<span class="mono" style="font-size:12px;color:#475569;">${fmtEur(m.price_eur)}</span>` : "";
        return `
          <button type="button" class="chart-suggestion-item" data-pick-symbol="${esc(m.symbol)}">
            <span class="chart-suggestion-main">
              <span class="chart-suggestion-sym">${esc(m.symbol)}</span>
              <span class="chart-suggestion-name">${esc(m.name)}</span>
              ${badge}
            </span>
            ${priceTxt}
          </button>
        `;
      })
      .join("");

    const tvRow = `
      <button type="button" class="chart-suggestion-item chart-suggestion-tv" data-pick-tv="${esc(trimmed)}">
        <span class="chart-suggestion-main">
          <span class="chart-suggestion-sym">🌍 ${esc(tvSym)}</span>
          <span class="chart-suggestion-name">Direkt als TradingView-Live-Chart einbetten</span>
        </span>
        <span class="pill pill-slate">Weltweit ↗</span>
      </button>
    `;

    box.innerHTML = localRows + tvRow;
    box.hidden = false;
  }

  function submitChartSearch(rawQuery) {
    const trimmed = String(rawQuery || "").trim();
    if (!trimmed) return;
    hideChartSuggestions();
    const matches = findCatalogMatches(trimmed);
    if (matches.length) {
      const top = matches[0];
      const qN = normText(trimmed);
      const exactOrGood =
        normText(top.symbol) === qN ||
        normText(top.symbol).startsWith(qN) ||
        normText(top.name).includes(qN) ||
        getItemAliases(top).some((a) => normText(a).includes(qN));
      if (exactOrGood) {
        openChartFor(top.symbol);
        return;
      }
    }
    openTradingViewEmbed(trimmed);
  }

  function openChartFor(symbol) {
    state.customTvQuery = null;
    state.selectedSymbol = symbol;
    hideChartSuggestions();
    switchTab("chart");
    const sel = document.getElementById("chart-select");
    if (sel) sel.value = symbol;
    renderChartTab();
  }

  function openTradingViewEmbed(rawQuery, catalogItem = null) {
    const raw = String(rawQuery || "").trim();
    if (!raw) return;
    const tvSymbol = catalogItem && catalogItem.tv_symbol ? catalogItem.tv_symbol : toTradingViewSymbol(raw);
    state.customTvQuery = {
      raw: raw.toUpperCase(),
      symbol: catalogItem ? catalogItem.symbol : raw.toUpperCase(),
      name: catalogItem ? catalogItem.name : raw.toUpperCase(),
      tvSymbol,
      tvUrl: catalogItem && catalogItem.tv_url ? catalogItem.tv_url : toTradingViewUrl(tvSymbol),
      isFavorite: Boolean(catalogItem && catalogItem.is_favorite),
    };
    hideChartSuggestions();
    switchTab("chart");
    renderChartTab();
  }

  function destroyLocalChart() {
    if (state.lwChart) {
      state.lwChart.remove();
      state.lwChart = null;
    }
    if (state.resizeObserver) {
      state.resizeObserver.disconnect();
      state.resizeObserver = null;
    }
  }

  function sanitizeLinePts(pts) {
    if (!Array.isArray(pts)) return [];
    const byT = new Map();
    for (const p of pts) {
      if (p && p.t && p.v !== null && p.v !== undefined && !Number.isNaN(Number(p.v))) {
        byT.set(String(p.t), Number(p.v));
      }
    }
    return [...byT.entries()]
      .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
      .map(([time, value]) => ({ time, value }));
  }

  function renderTradingViewEmbedView(tvInfo) {
    const sumEl = document.getElementById("chart-summary");
    const tvLink = document.getElementById("chart-tv-link");
    const starBtn = document.getElementById("chart-star-btn");
    const layersEl = document.getElementById("chart-layers");
    const legendEl = document.getElementById("chart-legend");
    const chartEl = document.getElementById("lw-chart");

    destroyLocalChart();
    if (layersEl) layersEl.style.display = "none";
    if (legendEl) legendEl.style.display = "none";
    if (tvLink) tvLink.href = tvInfo.tvUrl || toTradingViewUrl(tvInfo.tvSymbol);
    if (starBtn) {
      const st = state.watchlist.has(tvInfo.symbol);
      starBtn.textContent = st ? "★ Auf Merkliste" : "☆ Merkliste";
      starBtn.classList.toggle("starred", st);
    }

    if (sumEl) {
      const titleTxt = tvInfo.name && tvInfo.name !== tvInfo.symbol
        ? `${esc(tvInfo.symbol)} – ${esc(tvInfo.name)}`
        : esc(tvInfo.tvSymbol);
      sumEl.innerHTML = `
        <div class="setup-head">
          <div>
            <div class="setup-sym-row">
              <span style="font-size:17px;font-weight:800;">🌍 ${titleTxt}</span>
              <span class="pill pill-blue">TradingView Live-Chart</span>
              ${tvInfo.isFavorite ? `<span class="pill pill-amber">⭐ Favorit</span>` : ""}
            </div>
            <div style="font-size:12.5px;color:#475569;margin-top:3px;">
              Direkt eingebetteter TradingView-Chart für <b>${esc(tvInfo.tvSymbol)}</b> (beliebiger Ticker weltweit · Zeitrahmen, Indikatoren &amp; Symbol direkt im Chart anpassbar).
            </div>
          </div>
        </div>
      `;
    }

    if (!chartEl) return;
    const embedUrl =
      `https://s.tradingview.com/widgetembed/?frameElementId=tv_embed_chart` +
      `&symbol=${encodeURIComponent(tvInfo.tvSymbol)}` +
      `&interval=D&hidesidetoolbar=0&symboledit=1&saveimage=0` +
      `&toolbarbg=f1f3f6&studies=MASimple%40tv-basicstudies` +
      `&theme=light&style=1&timezone=Europe%2FBerlin&withdateranges=1&locale=de_DE`;

    chartEl.innerHTML = `<iframe class="tv-embed-frame" src="${esc(embedUrl)}" title="TradingView Chart ${esc(tvInfo.tvSymbol)}" loading="lazy" allowtransparency="true" allowfullscreen></iframe>`;
  }

  function renderChartTab() {
    if (!state.latest) return;
    populateChartSelect();

    if (state.customTvQuery) {
      renderTradingViewEmbedView(state.customTvQuery);
      return;
    }

    const catalog = getChartCatalog();
    const sym = state.selectedSymbol || (document.getElementById("chart-select") || {}).value;
    const item = catalog.find((c) => c.symbol === sym) || (state.latest.setups || []).find((s) => s.symbol === sym);
    const sumEl = document.getElementById("chart-summary");
    const tvLink = document.getElementById("chart-tv-link");
    const starBtn = document.getElementById("chart-star-btn");
    const layersEl = document.getElementById("chart-layers");
    const legendEl = document.getElementById("chart-legend");
    const chartEl = document.getElementById("lw-chart");

    if (!item) {
      if (sumEl) sumEl.innerHTML = `<div class="empty-state">Wähle eine Aktie aus der Liste oder suche oben nach einem beliebigen Ticker.</div>`;
      return;
    }

    // Falls Katalog-Eintrag keinen lokalen Chart hat -> direkt TradingView Embed anzeigen
    if (item.has_chart === false && (!state.charts || !state.charts[sym])) {
      renderTradingViewEmbedView({
        raw: sym,
        symbol: item.symbol,
        name: item.name,
        tvSymbol: item.tv_symbol || toTradingViewSymbol(item.symbol),
        tvUrl: item.tv_url || toTradingViewUrl(item.symbol),
        isFavorite: Boolean(item.is_favorite),
      });
      return;
    }

    if (layersEl) layersEl.style.display = "";
    if (legendEl) legendEl.style.display = "";
    if (tvLink) tvLink.href = item.tv_url || toTradingViewUrl(item.symbol);
    if (starBtn) {
      const st = state.watchlist.has(sym);
      starBtn.textContent = st ? "★ Auf Merkliste" : "☆ Merkliste";
      starBtn.classList.toggle("starred", st);
    }

    const chartData = state.charts ? state.charts[sym] : null;
    const patterns = (chartData && Array.isArray(chartData.patterns) && chartData.patterns.length)
      ? chartData.patterns
      : (Array.isArray(item.patterns) ? item.patterns : []);

    const gapTxt = chartData && chartData.open_gaps && chartData.open_gaps.length
      ? chartData.open_gaps.map((g) => `${g.type === "up" ? "Up" : "Down"}-Gap (${fmtEur(g.low)} – ${fmtEur(g.high)})`).join(", ")
      : "Keine offenen Gaps im 120T-Fenster";
    const earnTxt = item.earnings_days !== null && item.earnings_days !== undefined
      ? `<span class="pill ${item.earnings_days <= 14 ? "pill-red" : "pill-slate"}">📅 Earnings: ${esc(item.earnings_date)} (in ${item.earnings_days} T.)</span>`
      : "";
    const statusBadge = item.has_setup !== false && item.score !== null && item.score !== undefined
      ? `<span class="pill pill-blue">Score ${item.score}</span>`
      : `<span class="pill pill-amber">⭐ Favorit (kein aktives Signal)</span>`;
    const patBadges = patterns
      .map((p) => `<span class="pill pill-cyan">🔷 ${esc(p.label)} (${esc(p.status)}) · Nackenlinie ${fmtEur(p.neckline_eur)}</span>`)
      .join("");

    const detailParts = [];
    if (item.focus_signals && item.focus_signals.length) {
      detailParts.push(`<b>Fokuszone:</b> ${esc(item.focus_signals.join(" · "))}`);
    } else if (item.has_setup !== false) {
      detailParts.push(esc(item.setup_type || "Setup"));
    } else {
      const smaTxt = item.dist_sma200 !== null && item.dist_sma200 !== undefined ? `SMA 200: ${fmtPct(item.dist_sma200)}` : "Favoriten-Chart";
      const rsiTxt = item.rsi14 !== null && item.rsi14 !== undefined ? ` · RSI ${item.rsi14}` : "";
      detailParts.push(`${smaTxt}${rsiTxt}`);
    }
    detailParts.push(`<b>Gaps:</b> ${esc(gapTxt)}`);

    if (sumEl) {
      const stopLbl = item.has_setup !== false ? `Stop (-${item.risk_pct}%)` : `Orient.-Stop (-${item.risk_pct}%)`;
      const targetLbl = item.has_setup !== false ? "Ziel 1 / Ziel 2" : "Orient.-Ziel 1 / 2";
      sumEl.innerHTML = `
        <div class="setup-head">
          <div>
            <div class="setup-sym-row">
              <span style="font-size:17px;font-weight:800;">${esc(item.symbol)} – ${esc(item.name)}</span>
              ${statusBadge}
              ${patBadges}
              ${earnTxt}
            </div>
            <div style="font-size:12.5px;color:#475569;margin-top:3px;">
              ${detailParts.join(" · ")}
            </div>
          </div>
        </div>
        <div class="trade-plan-strip mono">
          <div class="tp-cell"><div class="tp-lbl">Aktuell</div><div class="tp-val">${fmtEur(item.price_eur)}</div></div>
          <div class="tp-cell"><div class="tp-lbl">${stopLbl}</div><div class="tp-val stop">${fmtEur(item.stop_eur)}</div></div>
          <div class="tp-cell"><div class="tp-lbl">${targetLbl}</div><div class="tp-val target">${fmtEur(item.target1_eur)} / ${fmtEur(item.target2_eur)}</div></div>
          <div class="tp-cell"><div class="tp-lbl">CRV</div><div class="tp-val crv-good">${item.crv !== null && item.crv !== undefined ? `${String(item.crv).replace(".", ",")} : 1` : "–"}</div></div>
        </div>
      `;
    }

    if (!chartEl) return;
    if (!chartData) {
      if (state.charts) {
        // charts.json wurde schon geladen, Symbol fehlt darin -> nahtloser TradingView-Embed Fallback
        renderTradingViewEmbedView({
          raw: sym,
          symbol: item.symbol,
          name: item.name,
          tvSymbol: item.tv_symbol || toTradingViewSymbol(item.symbol),
          tvUrl: item.tv_url || toTradingViewUrl(item.symbol),
          isFavorite: Boolean(item.is_favorite),
        });
        return;
      }
      chartEl.innerHTML = `<div class="empty-state">⏳ Lade Chart-Daten für ${esc(sym)}… (oder öffne direkt in TradingView ↗)</div>`;
      return;
    }
    if (typeof window.LightweightCharts === "undefined") {
      chartEl.innerHTML = `<div class="empty-state">Chart-Bibliothek wird geladen… Nutze sonst den TradingView-Link oben.</div>`;
      return;
    }

    destroyLocalChart();
    chartEl.innerHTML = "";

    const LW = window.LightweightCharts;
    const chart = LW.createChart(chartEl, {
      width: chartEl.clientWidth || 340,
      height: chartEl.clientHeight || 430,
      layout: {
        background: { color: "#ffffff" },
        textColor: "#334155",
        fontFamily: "Inter, -apple-system, sans-serif",
      },
      grid: {
        vertLines: { color: "#f1f5f9" },
        horzLines: { color: "#e2e8f0" },
      },
      rightPriceScale: { borderColor: "#cbd5e1" },
      timeScale: { borderColor: "#cbd5e1", timeVisible: false },
      crosshair: { mode: LW.CrosshairMode.Normal },
    });
    state.lwChart = chart;

    // 1. Candlesticks
    const candleSeries = chart.addCandlestickSeries({
      upColor: "#16a34a",
      downColor: "#dc2626",
      borderVisible: false,
      wickUpColor: "#16a34a",
      wickDownColor: "#dc2626",
    });
    candleSeries.setData(
      chartData.candles.map((c) => ({ time: c.t, open: c.o, high: c.h, low: c.l, close: c.c }))
    );

    // 2. Volume Histogram
    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "vol",
    });
    chart.priceScale("vol").applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });
    volSeries.setData(
      chartData.candles.map((c) => ({
        time: c.t,
        value: c.v,
        color: c.c >= c.o ? "rgba(22, 163, 74, 0.28)" : "rgba(220, 38, 38, 0.28)",
      }))
    );

    // 3. Moving Averages
    if (state.layers.mas) {
      if (chartData.sma200 && chartData.sma200.length) {
        const s200 = chart.addLineSeries({ color: "#1d4ed8", lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
        s200.setData(sanitizeLinePts(chartData.sma200));
      }
      if (chartData.ema50d && chartData.ema50d.length) {
        const e50d = chart.addLineSeries({ color: "#0ea5e9", lineWidth: 1.6, priceLineVisible: false, lastValueVisible: false });
        e50d.setData(sanitizeLinePts(chartData.ema50d));
      }
      if (chartData.ema50w && chartData.ema50w.length) {
        const e50w = chart.addLineSeries({ color: "#7c3aed", lineWidth: 2, lineStyle: LW.LineStyle.Dotted, priceLineVisible: false, lastValueVisible: false });
        e50w.setData(sanitizeLinePts(chartData.ema50w));
      }
    }

    // 4. Auto-Fibonacci Price Lines
    if (state.layers.fibo && chartData.fibos) {
      const fibColors = { "38,2%": "#64748b", "50,0%": "#0284c7", "61,8%": "#d97706", "78,6%": "#9333ea" };
      Object.entries(chartData.fibos).forEach(([lbl, val]) => {
        candleSeries.createPriceLine({
          price: val,
          color: fibColors[lbl] || "#64748b",
          lineWidth: lbl === "61,8%" ? 2 : 1,
          lineStyle: LW.LineStyle.Dashed,
          axisLabelVisible: true,
          title: `Fibo ${lbl}`,
        });
      });
    }

    // 5. Stop & Target Price Lines
    if (state.layers.trade) {
      if (chartData.stop) {
        candleSeries.createPriceLine({
          price: chartData.stop,
          color: "#dc2626",
          lineWidth: 2,
          lineStyle: LW.LineStyle.Solid,
          axisLabelVisible: true,
          title: "STOP",
        });
      }
      if (chartData.target1) {
        candleSeries.createPriceLine({
          price: chartData.target1,
          color: "#15803d",
          lineWidth: 2,
          lineStyle: LW.LineStyle.Solid,
          axisLabelVisible: true,
          title: "ZIEL 1",
        });
      }
    }

    // 6. Open Gaps Price Lines
    if (state.layers.gaps && chartData.open_gaps) {
      chartData.open_gaps.forEach((g) => {
        const col = g.type === "up" ? "#16a34a" : "#ef4444";
        candleSeries.createPriceLine({
          price: (g.low + g.high) / 2,
          color: col,
          lineWidth: 1,
          lineStyle: LW.LineStyle.LargeDashed,
          axisLabelVisible: false,
          title: g.type === "up" ? "Up-Gap" : "Down-Gap",
        });
      });
    }

    // 7. Linear Regression Trend Channel
    if (state.layers.channel && chartData.channel) {
      const ch = chartData.channel;
      const upPts = sanitizeLinePts([{ t: ch.start_date, v: ch.upper_start }, { t: ch.end_date, v: ch.upper_end }]);
      const loPts = sanitizeLinePts([{ t: ch.start_date, v: ch.lower_start }, { t: ch.end_date, v: ch.lower_end }]);
      if (upPts.length >= 2) {
        const upCh = chart.addLineSeries({ color: "rgba(71, 85, 105, 0.7)", lineWidth: 1, lineStyle: LW.LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false });
        upCh.setData(upPts);
      }
      if (loPts.length >= 2) {
        const loCh = chart.addLineSeries({ color: "rgba(71, 85, 105, 0.7)", lineWidth: 1, lineStyle: LW.LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false });
        loCh.setData(loPts);
      }
    }

    // 8. Bullische Chartformationen (Nackenlinie & Kontur)
    if (state.layers.patterns && Array.isArray(chartData.patterns) && chartData.patterns.length) {
      chartData.patterns.forEach((p) => {
        const contPts = sanitizeLinePts(p.contour);
        if (contPts.length >= 2) {
          const contLine = chart.addLineSeries({
            color: "#06b6d4",
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: false,
          });
          contLine.setData(contPts);
        }
        const neckPts = sanitizeLinePts(p.neckline);
        if (neckPts.length >= 2) {
          const neckLine = chart.addLineSeries({
            color: "#0e7490",
            lineWidth: 2,
            lineStyle: LW.LineStyle.Dashed,
            priceLineVisible: false,
            lastValueVisible: false,
          });
          neckLine.setData(neckPts);
        }
        const loPts = sanitizeLinePts(p.lower_line);
        if (loPts.length >= 2) {
          const flLo = chart.addLineSeries({
            color: "#0e7490",
            lineWidth: 1.5,
            lineStyle: LW.LineStyle.Dashed,
            priceLineVisible: false,
            lastValueVisible: false,
          });
          flLo.setData(loPts);
        }
        if (p.neckline_eur) {
          candleSeries.createPriceLine({
            price: p.neckline_eur,
            color: "#0e7490",
            lineWidth: 1,
            lineStyle: LW.LineStyle.Dotted,
            axisLabelVisible: true,
            title: p.code === "bull_flag" ? "Flagge" : "Nackenlinie",
          });
        }
      });
    }

    chart.timeScale().fitContent();

    if (typeof ResizeObserver !== "undefined") {
      state.resizeObserver = new ResizeObserver(() => {
        if (state.lwChart && chartEl.clientWidth > 0) {
          state.lwChart.applyOptions({ width: chartEl.clientWidth });
        }
      });
      state.resizeObserver.observe(chartEl);
    }
  }

  // ---------------------------------------------------------------------------
  // Rendering: Tab 3 (Sektoren Heatmap – 27 Märkte)
  // ---------------------------------------------------------------------------
  function renderSectors() {
    const el = document.getElementById("sectors-container");
    if (!el || !state.latest || !state.latest.sectors) return;
    const sec = state.latest.sectors;
    const reg = sec.regime || { code: "mixed", label: "Rotation", detail: "" };
    const ampelCls = reg.code === "risk_on" ? "ampel-green" : reg.code === "defensive" ? "ampel-orange" : "ampel-yellow";

    const topPills = (sec.top3 || [])
      .map((r) => `<span class="pill pill-green">${esc(r.label.split(" /")[0])} ${fmtPct(r.chg_1w)}</span>`)
      .join("");
    const flopPills = (sec.flop3 || [])
      .map((r) => `<span class="pill pill-red">${esc(r.label.split(" /")[0])} ${fmtPct(r.chg_1w)}</span>`)
      .join("");

    const banner = `
      <div class="ampel-banner ${ampelCls}" style="margin-bottom:12px;">
        <div class="ampel-title">${esc(reg.label)}</div>
        <div class="ampel-text">${esc(reg.detail)}</div>
        <div class="pulse-pills" style="margin-top:8px;">
          <b>🔥 Top 3 (Woche):</b> ${topPills || "–"}
          &nbsp;&nbsp;<b>❄️ Schwach:</b> ${flopPills || "–"}
        </div>
      </div>
    `;

    const groupsHtml = (sec.groups || [])
      .map((g) => {
        const sorted = [...g.items].sort((a, b) => {
          const av = a[state.sectorSort] ?? -999;
          const bv = b[state.sectorSort] ?? -999;
          return bv - av;
        });
        const rows = sorted
          .map((r) => {
            const c1d = heatColor(r.chg_1d);
            const c1w = heatColor(r.chg_1w);
            const c1m = heatColor(r.chg_1m);
            const tr = r.above_sma50 === true ? "🟢 > SMA50" : r.above_sma50 === false ? "🔴 < SMA50" : "–";
            return `
              <tr>
                <td><b>${esc(r.label)}</b></td>
                <td><a class="sym-link" href="${esc(r.tv_url)}" target="_blank" rel="noopener noreferrer">${esc(r.symbol)} ↗</a></td>
                <td class="num mono">${r.last !== null ? Number(r.last).toFixed(2).replace(".", ",") : "–"}</td>
                <td class="num mono" style="background:${c1d.bg};color:${c1d.fg};font-weight:700;">${fmtPct(r.chg_1d, 2)}</td>
                <td class="num mono" style="background:${c1w.bg};color:${c1w.fg};font-weight:700;">${fmtPct(r.chg_1w, 2)}</td>
                <td class="num mono" style="background:${c1m.bg};color:${c1m.fg};font-weight:700;">${fmtPct(r.chg_1m, 2)}</td>
                <td style="white-space:nowrap;">${tr}</td>
              </tr>
            `;
          })
          .join("");
        return `
          <div class="surface">
            <div style="font-size:14px;font-weight:700;margin-bottom:8px;">${esc(g.name)}</div>
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Sektor / Markt</th><th>Symbol</th><th class="num">Kurs</th>
                    <th class="num">Tag (1T)</th><th class="num">Woche (5T)</th>
                    <th class="num">Monat (1M)</th><th>Trend</th>
                  </tr>
                </thead>
                <tbody>${rows}</tbody>
              </table>
            </div>
          </div>
        `;
      })
      .join("");

    el.innerHTML = banner + groupsHtml;
  }

  // ---------------------------------------------------------------------------
  // Rendering: Tab 4 (Makro & Taktik)
  // ---------------------------------------------------------------------------
  function renderMacro() {
    const el = document.getElementById("macro-container");
    if (!el || !state.latest || !state.latest.macro) return;
    const m = state.latest.macro;
    const tl = m.traffic_light || { level: "green", title: "", text: "" };
    const ampelIcon = { green: "🟢", yellow: "🟡", orange: "🟠", red: "🔴" }[tl.level] || "🟢";
    const fg = m.fear_greed;
    const mkt = m.market || {};
    const ind = m.indicators || {};

    const fgCard = fg
      ? `
        <div class="kpi-card" style="grid-column: span 1;">
          <div class="kpi-lbl">CNN Fear &amp; Greed (${esc(fg.source)})</div>
          <div style="display:flex;align-items:baseline;gap:8px;margin-top:3px;">
            <span class="kpi-val mono">${fg.score}</span>
            <span class="pill ${fg.score <= 35 ? "pill-red" : fg.score >= 65 ? "pill-green" : "pill-slate"}">${esc(fg.rating_de)}</span>
          </div>
          <div class="fg-bar"><div class="fg-marker" style="left:${Math.min(100, Math.max(0, fg.score))}%;"></div></div>
          <div class="kpi-sub mono">${fg.prev_close !== null ? `Vortag: ${fg.prev_close} · Vorwoche: ${fg.prev_week}` : "Live-Näherung"}</div>
        </div>
      `
      : `<div class="kpi-card"><div class="kpi-lbl">Fear &amp; Greed</div><div class="kpi-val">–</div></div>`;

    const vix = mkt.vix;
    const vixLbl = vix === null || vix === undefined ? "–" : vix >= 25 ? "Panik / Kaufzone" : vix >= 19 ? "Nervös" : vix >= 14 ? "Normal" : "Sehr ruhig";
    const vixCard = `
      <div class="kpi-card">
        <div class="kpi-lbl">VIX (Angstbarometer)</div>
        <div class="kpi-val mono">${vix !== null && vix !== undefined ? Number(vix).toFixed(2).replace(".", ",") : "–"}</div>
        <div class="kpi-sub"><b>${vixLbl}</b>${mkt.vix_chg !== null && mkt.vix_chg !== undefined ? ` (${fmtPct(mkt.vix_chg)})` : ""}</div>
      </div>
    `;

    const spCard = `
      <div class="kpi-card">
        <div class="kpi-lbl">US 10J-Rendite &amp; S&amp;P 500</div>
        <div class="kpi-val mono">${mkt.us10y !== null && mkt.us10y !== undefined ? `${Number(mkt.us10y).toFixed(2).replace(".", ",")} %` : "–"}</div>
        <div class="kpi-sub mono">${mkt.sp500_sma50_pct !== null ? `S&amp;P: ${fmtPct(mkt.sp500_sma50_pct)} vs SMA50 · ${fmtPct(mkt.sp500_sma200_pct)} vs SMA200` : "–"}</div>
      </div>
    `;

    function fredCard(title, rec, unit, goodDown, prefixPlus = false) {
      if (!rec) {
        return `<div class="kpi-card"><div class="kpi-lbl">${title}</div><div class="kpi-val">–</div><div class="kpi-sub">Keine Daten</div></div>`;
      }
      const valStr = `${prefixPlus && rec.val > 0 ? "+" : ""}${String(rec.val).replace(".", ",")}${unit}`;
      const diffCls = rec.diff === 0 ? "" : (rec.diff > 0 ? (goodDown ? "chg-neg" : "chg-pos") : (goodDown ? "chg-pos" : "chg-neg"));
      const arrow = rec.diff > 0 ? "▲" : rec.diff < 0 ? "▼" : "▬";
      return `
        <div class="kpi-card">
          <div class="kpi-lbl">${title}</div>
          <div class="kpi-val mono">${valStr}</div>
          <div class="kpi-sub mono ${diffCls}" style="font-weight:600;">${arrow} ${rec.diff > 0 ? "+" : ""}${String(rec.diff).replace(".", ",")} vs. Vorperiode</div>
          <div class="kpi-sub">Stand: ${esc(rec.date)}</div>
        </div>
      `;
    }

    const sched = m.schedule || [];
    const schedRows = sched
      .map((r) => `
        <tr class="row-${esc(r.phase)}">
          <td style="font-weight:700;white-space:nowrap;">${esc(r.date_label)}</td>
          <td style="min-width:190px;">${esc(r.events)}</td>
          <td style="min-width:190px;">${esc(r.model)}</td>
          <td style="min-width:170px;font-weight:600;">${esc(r.tactic)}</td>
        </tr>
      `)
      .join("");

    const dangers = sched.filter((r) => r.phase === "danger");
    const fazit = dangers.length
      ? `<b>Fazit für die nächsten 2 Wochen:</b> Die entscheidenden Härtetests liegen an <b>${dangers.map((d) => esc(d.date_label)).join(", ")}</b>. Wer in nervöse Rücksetzer rund um NFP, Fed oder CPI gestaffelt einkauft – statt in grüne Tage hinterherzulaufen – nutzt die Volatilität optimal.`
      : `<b>Fazit für die nächsten 2 Wochen:</b> Keine großen US-Leitdaten (NFP/Fed/CPI) im unmittelbaren Fenster – ruhige Phase für selektive Swing-Einstiege an Fokuszonen.`;

    el.innerHTML = `
      <div class="ampel-banner ampel-${esc(tl.level)}" style="margin-bottom:12px;">
        <div class="ampel-top">
          <div class="ampel-title">${ampelIcon} MAKRO- &amp; SENTIMENT-AMPEL: ${esc(tl.title)}</div>
          <button type="button" class="bp-cta" data-open-tab="pulse" style="cursor:pointer;">🚦 Zur S&amp;P 500 Trend-Ampel →</button>
        </div>
        <div class="ampel-text">${esc(tl.text)}</div>
      </div>

      <div class="section-label">1. Marktstimmung &amp; Stress</div>
      <div class="kpi-grid">${fgCard}${vixCard}${spCard}</div>

      <div class="section-label">2. Offizielle US-Makrodaten (St. Louis Fed / FRED)</div>
      <div class="kpi-grid">
        ${fredCard("US-Inflation (CPI YoY)", ind.cpi_yoy, " %", true)}
        ${fredCard("US-Kerninflation (Core)", ind.core_cpi_yoy, " %", true)}
        ${fredCard("US-Arbeitslosenquote", ind.unrate, " %", true)}
        ${fredCard("Neue Stellen (US NFP)", ind.nfp, " Tsd.", false, true)}
        ${fredCard("US-Erstanträge (Woche)", ind.icsa, " Tsd.", true)}
        ${fredCard("US-Leitzins (Fed)", ind.fedfunds, " %", true)}
      </div>

      <div class="surface" style="margin-top:12px;">
        <div style="font-size:15px;font-weight:800;margin-bottom:8px;">3. Synoptischer 14-Tage-Fahrplan &amp; Zukauf-Taktik</div>
        <div class="table-scroll">
          <table class="data-table playbook-table">
            <thead>
              <tr>
                <th>Datum</th><th>Wichtige Termine (MEZ)</th>
                <th>Wahrscheinliche Kurs-Genese</th><th>Taktik für Zukäufe</th>
              </tr>
            </thead>
            <tbody>${schedRows}</tbody>
          </table>
        </div>
        <div class="fazit-box">${fazit}</div>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Rendering: Tab 2 (S&P 500 IBD Market Pulse + Interactive HiDPI Canvas Chart)
  // ---------------------------------------------------------------------------
  function mpFmtNum(n, decimals = 2) {
    if (n === null || n === undefined || Number.isNaN(Number(n))) return "–";
    return Number(n).toLocaleString("de-DE", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
  }

  function mpFmtPct(n, decimals = 2) {
    if (n === null || n === undefined || Number.isNaN(Number(n))) return "–";
    const sign = Number(n) > 0 ? "+" : "";
    return `${sign}${mpFmtNum(n, decimals)} %`;
  }

  function mpFmtDateDE(iso) {
    if (!iso) return "–";
    const [y, m, d] = String(iso).split("-");
    return d && m && y ? `${d}.${m}.${y}` : iso;
  }

  function mpFmtDateShort(iso) {
    if (!iso) return "";
    const [y, m, d] = String(iso).split("-");
    const months = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
    return `${Number(d)}. ${months[Number(m) - 1] || m} ${y.slice(2)}`;
  }

  function mpFmtVolume(vol) {
    if (!vol) return "–";
    if (vol >= 1e9) return `${mpFmtNum(vol / 1e9, 2)} Mrd.`;
    if (vol >= 1e6) return `${mpFmtNum(vol / 1e6, 1)} Mio.`;
    return Number(vol).toLocaleString("de-DE");
  }

  function mpStatusBadgeHtml(status) {
    if (status === "Confirmed Uptrend") return `<span class="mp-badge pos">Confirmed Uptrend</span>`;
    if (status === "Uptrend Under Pressure") return `<span class="mp-badge warn">Under Pressure</span>`;
    return `<span class="mp-badge neg">Market in Correction</span>`;
  }

  function renderMarketPulse() {
    const emptyEl = document.getElementById("mp-empty");
    const contentEl = document.getElementById("mp-content");
    if (!emptyEl || !contentEl) return;

    const data = state.latest && state.latest.market_pulse;
    if (!data || !data.market_pulse) {
      emptyEl.hidden = false;
      contentEl.hidden = true;
      return;
    }

    emptyEl.hidden = true;
    contentEl.hidden = false;

    const pulse = data.market_pulse;
    const latest = data.latest || {};
    const ma = data.moving_averages || {};
    const dist = data.distribution_days || { active_count: 0, items: [] };
    const rf = data.rally_and_ftd || { current_rally: {}, recent_ftds: [] };

    // 1. Hero Traffic Light
    const hero = document.getElementById("mpHeroCard");
    if (hero) {
      hero.classList.remove("state-red", "state-yellow", "state-green");
      hero.classList.add(`state-${pulse.traffic_light}`);
    }

    const setActive = (id, cond) => {
      const el = document.getElementById(id);
      if (el) el.classList.toggle("is-active", Boolean(cond));
    };
    setActive("mpLampRed", pulse.traffic_light === "red");
    setActive("mpLampYellow", pulse.traffic_light === "yellow");
    setActive("mpLampGreen", pulse.traffic_light === "green");

    const tag = document.getElementById("mpStatusTag");
    if (tag) {
      tag.className = `mp-status-tag ${pulse.traffic_light}`;
      tag.textContent =
        pulse.traffic_light === "red"
          ? "Ampel Rot · Nicht kaufen"
          : pulse.traffic_light === "yellow"
            ? "Ampel Gelb · Vorsicht"
            : "Ampel Grün · Trend intakt";
    }

    const setText = (id, text) => {
      const el = document.getElementById(id);
      if (el) el.textContent = text;
    };

    setText("mpIbdOfficialLabel", `IBD Status: ${pulse.trend_status}`);
    setText("mpLastDate", data.meta && data.meta.last_trading_date ? `· Handelstag: ${mpFmtDateDE(data.meta.last_trading_date)}` : "");
    setText("mpHeroVerdict", pulse.beginner_verdict);
    setText("mpHeroAdvice", pulse.beginner_advice);
    setText("mpRecommendedExposure", pulse.recommended_exposure);
    setText("mpHealthScore", `${pulse.health_score} / 100`);

    const bar = document.getElementById("mpHealthScoreBar");
    if (bar) {
      bar.className = `mp-meter-fill ${pulse.traffic_light}`;
      bar.style.width = `${Math.max(4, pulse.health_score)}%`;
    }

    const strip = document.getElementById("mpChecklistStrip");
    if (strip) {
      strip.innerHTML = (pulse.checklist || [])
        .map(
          (item) => `
          <div class="mp-check-item">
            <div class="mp-check-head">
              <span class="mp-dot ${esc(item.state)}"></span>
              <span>${esc(item.title)}</span>
            </div>
            <div class="mp-check-val">${esc(item.value)}</div>
            <div class="mp-check-desc">${esc(item.explanation)}</div>
          </div>`
        )
        .join("");
    }

    // 2. KPI Cards
    setText("mpKpiClose", `${mpFmtNum(latest.close, 2)} Pkt`);
    const dayBadge = document.getElementById("mpKpiDayBadge");
    if (dayBadge) {
      dayBadge.textContent = mpFmtPct(latest.pct_change, 2);
      dayBadge.className = `mp-badge mono ${latest.pct_change >= 0 ? "pos" : "neg"}`;
    }
    setText("mpKpiDrawdown", `${mpFmtPct(latest.drawdown_from_high_pct, 2)} vom 12M-Hoch`);
    setText("mpKpiPerf12m", `12M: ${mpFmtPct(latest.perf_12m_pct, 2)}`);

    const fillMa = (info, valId, diffId, badgeId) => {
      setText(valId, info && info.value != null ? `${mpFmtNum(info.value, 2)} Pkt` : "–");
      setText(diffId, info && info.diff_pct != null ? mpFmtPct(info.diff_pct, 2) : "–");
      const badge = document.getElementById(badgeId);
      if (!badge) return;
      if (info && info.above === true) {
        badge.textContent = "Kurs darüber";
        badge.className = "mp-badge pos";
      } else if (info && info.above === false) {
        badge.textContent = "Kurs darunter";
        badge.className = "mp-badge neg";
      } else {
        badge.textContent = "–";
        badge.className = "mp-badge neutral";
      }
    };
    fillMa(ma.ema_21, "mpValEma21", "mpDiffEma21", "mpBadgeEma21");
    fillMa(ma.sma_50, "mpValSma50", "mpDiffSma50", "mpBadgeSma50");
    fillMa(ma.sma_200, "mpValSma200", "mpDiffSma200", "mpBadgeSma200");

    // 3. Distribution Days
    const count = dist.active_count || 0;
    const countEl = document.getElementById("mpDistCountBig");
    if (countEl) {
      countEl.textContent = `${count} aktiv`;
      countEl.style.color = count >= 5 ? "var(--red)" : count >= 3 ? "var(--amber)" : "var(--green)";
    }

    const segContainer = document.getElementById("mpDistSegments");
    if (segContainer) {
      const totalSegs = 6;
      const fillClass = count >= 5 ? "filled-red" : count >= 3 ? "filled-yellow" : "filled-green";
      segContainer.innerHTML = Array.from({ length: totalSegs }, (_, idx) => {
        const active = idx < Math.min(count, totalSegs);
        return `<span class="mp-dist-seg ${active ? fillClass : ""}"></span>`;
      }).join("");
    }

    const riskBadge = document.getElementById("mpDistRiskBadge");
    if (riskBadge) {
      if (count >= 5) {
        riskBadge.textContent = "Hohes Risiko (5+)";
        riskBadge.className = "mp-badge neg";
      } else if (count >= 3) {
        riskBadge.textContent = "Erhöhter Druck (3–4)";
        riskBadge.className = "mp-badge warn";
      } else {
        riskBadge.textContent = "Unauffällig (0–2)";
        riskBadge.className = "mp-badge pos";
      }
    }

    const distTbody = document.getElementById("mpDistTableBody");
    if (distTbody) {
      if (!dist.items || !dist.items.length) {
        distTbody.innerHTML = `<tr><td colspan="5" class="empty-state">Keine Distribution Days in den letzten 25 Handelstagen.</td></tr>`;
      } else {
        distTbody.innerHTML = dist.items
          .map((item) => {
            const statusBadge = item.active
              ? `<span class="mp-badge neg">Aktiv · verfällt in ${item.sessions_until_expiry} T.</span>`
              : item.expired_by_rally
                ? `<span class="mp-badge neutral">Gelöscht (+5%-Rallye am ${mpFmtDateDE(item.expired_rally_date)})</span>`
                : `<span class="mp-badge neutral">Vor FTD-Neustart</span>`;
            return `
              <tr class="${item.active ? "" : "row-muted"}">
                <td class="mono">${mpFmtDateDE(item.date)}</td>
                <td class="num mono">${mpFmtNum(item.close, 2)}</td>
                <td class="num mono" style="color:${item.active ? "var(--red)" : "inherit"};font-weight:600;">${mpFmtPct(item.pct_change, 2)}</td>
                <td class="num mono">${mpFmtVolume(item.volume)} (${mpFmtPct(item.vol_change_pct, 1)})</td>
                <td>${statusBadge}</td>
              </tr>`;
          })
          .join("");
      }
    }

    // 4. Rally Attempts & Follow-Through Days
    const cur = rf.current_rally || {};
    const box = document.getElementById("mpRallyStatusBox");
    const rTitle = document.getElementById("mpRallyBoxTitle");
    const rText = document.getElementById("mpRallyBoxText");
    const rFacts = document.getElementById("mpRallyBoxFacts");

    if (box && rTitle && rText && rFacts) {
      box.className = "mp-rally-box";
      if (cur.in_correction && cur.attempt_active) {
        box.classList.add("is-waiting");
        rTitle.textContent = `Aktiver Rallye-Versuch: Tag ${cur.rally_day} ${cur.ftd_window_open ? "(FTD-Fenster offen)" : "(Vorlauf Tag 1–3)"}`;
        rText.textContent = cur.ftd_window_open
          ? "Der Markt befindet sich weiterhin in Korrektur, hält aber sein Rallye-Tief. Ab jetzt kann jeder Tag mit mind. +1,25 % (ideal >= +1,50 %) bei höherem Volumen als Follow-Through Day die Trendwende bestätigen."
          : "Ein erster Erholungsversuch läuft. Vor Tag 4 ist nach IBD-Regeln noch kein gültiger Follow-Through Day möglich – weiter abwarten.";
        rFacts.innerHTML = `
          <span><strong>Start Tag 1:</strong> ${mpFmtDateDE(cur.rally_start_date)}</span>
          <span><strong>Kritisches Rallye-Tief:</strong> <span class="mono">${mpFmtNum(cur.rally_low, 2)} Pkt</span></span>
          <span><strong>FTD-Schwelle:</strong> ≥ +1,25 % &amp; höheres Volumen</span>
        `;
      } else if (cur.in_correction) {
        box.classList.add("is-danger");
        rTitle.textContent = "Markt in Korrektur — noch kein gültiger Rallye-Versuch";
        rText.textContent = "Der S&P 500 bildet aktuell neue Tiefs ohne bestätigten Boden. Warte zunächst auf Rallye-Tag 1 (Schlusskurs im Plus oder Erholung in obere Tageshälfte).";
        rFacts.innerHTML = "";
      } else {
        box.classList.add("is-healthy");
        rTitle.textContent =
          pulse.trend_status === "Confirmed Uptrend"
            ? "Kein Rallye-Versuch nötig — Aufwärtstrend ist bestätigt"
            : "Aufwärtstrend steht unter Druck — auf Distribution Days achten";
        rText.textContent = cur.last_ftd
          ? `Der letzte bestätigte Follow-Through Day fand am ${mpFmtDateDE(cur.last_ftd.date)} statt (${mpFmtPct(cur.last_ftd.pct_change, 2)} an Rallye-Tag ${cur.last_ftd.rally_day}).`
          : "Aktuell befindet sich der Index außerhalb einer Korrekturphase.";
        rFacts.innerHTML = "";
      }
    }

    const ftdBody = document.getElementById("mpFtdTableBody");
    if (ftdBody) {
      if (!rf.recent_ftds || !rf.recent_ftds.length) {
        ftdBody.innerHTML = `<tr><td colspan="5" class="empty-state">Kein Follow-Through Day in den letzten 12 Monaten erforderlich oder erkannt.</td></tr>`;
      } else {
        ftdBody.innerHTML = rf.recent_ftds
          .map(
            (ftd) => `
            <tr>
              <td class="mono">${mpFmtDateDE(ftd.date)}</td>
              <td class="num mono">Tag ${ftd.rally_day}</td>
              <td class="num mono" style="color:var(--green);font-weight:700;">${mpFmtPct(ftd.pct_change, 2)}</td>
              <td class="num mono">${mpFmtPct(ftd.vol_change_pct, 1)}</td>
              <td><span class="mp-badge pos">${esc(ftd.strength)}</span></td>
            </tr>`
          )
          .join("");
      }
    }

    const transEl = document.getElementById("mpTransitionsList");
    if (transEl) {
      const list = data.status_transitions || [];
      if (!list.length) {
        transEl.innerHTML = `<div class="empty-state">Keine Statuswechsel im betrachteten Zeitraum.</div>`;
      } else {
        transEl.innerHTML = list
          .slice(0, 6)
          .map(
            (t) => `
            <div class="mp-transition-item">
              <span class="mono" style="color:var(--ink-muted);">${mpFmtDateDE(t.date)}</span>
              <div class="mp-transition-flow">
                ${mpStatusBadgeHtml(t.from)}
                <span style="color:var(--ink-muted);">→</span>
                ${mpStatusBadgeHtml(t.to)}
              </div>
              <span class="mono" style="color:var(--ink-secondary);font-size:12px;">${mpFmtNum(t.close, 2)} Pkt</span>
            </div>`
          )
          .join("");
      }
    }

    if (state.activeTab === "pulse") {
      requestAnimationFrame(() => drawMpChart());
    }
  }

  function getMpVisibleHistory() {
    const data = state.latest && state.latest.market_pulse;
    if (!data || !Array.isArray(data.history) || !data.history.length) return [];
    const all = data.history;
    return all.slice(Math.max(0, all.length - state.mpRangeDays));
  }

  function drawMpChart() {
    const canvas = document.getElementById("mpMarketChart");
    const data = state.latest && state.latest.market_pulse;
    if (!canvas || !data) return;

    const rows = getMpVisibleHistory();
    if (rows.length < 2) return;

    const rect = canvas.parentElement.getBoundingClientRect();
    if (rect.width < 40) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.max(300, Math.floor(rect.width));
    const height = Math.max(260, Math.floor(rect.height));

    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;

    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, width, height);

    const pad = { top: 20, right: 60, bottom: 28, left: 10 };
    const plotW = width - pad.left - pad.right;
    const totalPlotH = height - pad.top - pad.bottom;
    const priceH = Math.floor(totalPlotH * 0.74);
    const gapH = 14;
    const volTop = pad.top + priceH + gapH;
    const volH = totalPlotH - priceH - gapH;

    let minP = Infinity;
    let maxP = -Infinity;
    let maxV = 0;

    for (const r of rows) {
      minP = Math.min(minP, r.low, r.close);
      maxP = Math.max(maxP, r.high, r.close);
      if (state.mpShow.ema21 && r.ema_21 != null) {
        minP = Math.min(minP, r.ema_21);
        maxP = Math.max(maxP, r.ema_21);
      }
      if (state.mpShow.sma50 && r.sma_50 != null) {
        minP = Math.min(minP, r.sma_50);
        maxP = Math.max(maxP, r.sma_50);
      }
      if (state.mpShow.sma200 && r.sma_200 != null) {
        minP = Math.min(minP, r.sma_200);
        maxP = Math.max(maxP, r.sma_200);
      }
      if (r.volume > maxV) maxV = r.volume;
    }

    const priceMargin = (maxP - minP) * 0.08 || 50;
    minP -= priceMargin;
    maxP += priceMargin;

    const xOf = (idx) => pad.left + (idx / (rows.length - 1)) * plotW;
    const yOf = (p) => pad.top + ((maxP - p) / (maxP - minP)) * priceH;
    const stepX = plotW / Math.max(1, rows.length - 1);

    state.mpChartGeometry = { rows, pad, plotW, priceH, volTop, volH, xOf, yOf, width, height };

    // 1. Ampel-Phasen Hintergrundbänder
    if (state.mpShow.regimes) {
      for (let i = 0; i < rows.length; i++) {
        const status = rows[i].trend_status;
        if (status === "Market in Correction") ctx.fillStyle = "rgba(239, 68, 68, 0.09)";
        else if (status === "Uptrend Under Pressure") ctx.fillStyle = "rgba(245, 158, 11, 0.095)";
        else ctx.fillStyle = "rgba(34, 197, 94, 0.045)";

        const xStart = i === 0 ? pad.left : xOf(i) - stepX / 2;
        const xEnd = i === rows.length - 1 ? pad.left + plotW : xOf(i) + stepX / 2;
        ctx.fillRect(xStart, pad.top, Math.max(1, xEnd - xStart + 0.5), priceH);
      }
    }

    // 2. Horizontale Hilfslinien & rechte Preisachse
    const gridSteps = 5;
    ctx.font = '11px "JetBrains Mono", Menlo, monospace';
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";

    for (let g = 0; g <= gridSteps; g++) {
      const val = minP + ((maxP - minP) * g) / gridSteps;
      const y = Math.round(yOf(val)) + 0.5;
      ctx.strokeStyle = "#e2e8f0";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(pad.left + plotW, y);
      ctx.stroke();

      ctx.fillStyle = "#64748b";
      ctx.fillText(Math.round(val).toLocaleString("de-DE"), pad.left + plotW + 7, y);
    }

    // Trennlinie zwischen Kurs und Volumen
    ctx.strokeStyle = "#cbd5e1";
    ctx.beginPath();
    ctx.moveTo(pad.left, volTop - 5);
    ctx.lineTo(pad.left + plotW, volTop - 5);
    ctx.stroke();

    ctx.fillStyle = "#64748b";
    ctx.font = '10px "Inter", sans-serif';
    ctx.fillText("Vol.", pad.left + plotW + 7, volTop + 8);

    // 3. Volumenbalken
    const barW = Math.max(1.5, Math.min(8, stepX * 0.65));
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      if (!maxV) continue;
      const bh = Math.max(1, (r.volume / maxV) * volH);
      const x = xOf(i) - barW / 2;
      const y = volTop + volH - bh;

      if (r.is_ftd) ctx.fillStyle = "#15803d";
      else if (r.is_distribution_day) ctx.fillStyle = "#dc2626";
      else if (r.pct_change >= 0) ctx.fillStyle = "rgba(34, 197, 94, 0.35)";
      else ctx.fillStyle = "rgba(239, 68, 68, 0.32)";
      ctx.fillRect(x, y, barW, bh);
    }

    // 4. Gleitende Durchschnitte
    const drawLine = (key, color, lineWidth = 1.6, dash = []) => {
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = lineWidth;
      ctx.setLineDash(dash);
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < rows.length; i++) {
        const val = rows[i][key];
        if (val == null) continue;
        const x = xOf(i);
        const y = yOf(val);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      }
      ctx.stroke();
      ctx.restore();
    };

    if (state.mpShow.sma200) drawLine("sma_200", "#b45309", 1.7, [5, 3]);
    if (state.mpShow.sma50) drawLine("sma_50", "#2563eb", 1.8);
    if (state.mpShow.ema21) drawLine("ema_21", "#0d9488", 1.5);

    // 5. Haupt-Kurslinie (S&P 500 Close)
    ctx.save();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 2.1;
    ctx.lineJoin = "round";
    ctx.beginPath();
    rows.forEach((r, i) => {
      const x = xOf(i);
      const y = yOf(r.close);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.restore();

    // 6. IBD-Signalmarker (Distribution Days, FTD, Rallye Tag 1)
    if (state.mpShow.signals) {
      const activeDates = new Set(
        ((data.distribution_days && data.distribution_days.items) || [])
          .filter((d) => d.active)
          .map((d) => d.date)
      );

      rows.forEach((r, i) => {
        const x = xOf(i);
        const y = yOf(r.close);

        if (r.is_distribution_day) {
          const isActive = activeDates.has(r.date);
          const my = Math.max(pad.top + 8, y - 11);
          ctx.fillStyle = isActive ? "#dc2626" : "rgba(220, 38, 38, 0.42)";
          ctx.beginPath();
          ctx.moveTo(x, my + 5);
          ctx.lineTo(x - 4.2, my - 3);
          ctx.lineTo(x + 4.2, my - 3);
          ctx.closePath();
          ctx.fill();
        }

        if (r.is_rally_day1) {
          const my = Math.min(pad.top + priceH - 6, y + 10);
          ctx.fillStyle = "#2563eb";
          ctx.beginPath();
          ctx.arc(x, my, 3.2, 0, Math.PI * 2);
          ctx.fill();
        }

        if (r.is_ftd) {
          const my = Math.min(pad.top + priceH - 12, y + 14);
          ctx.fillStyle = "#15803d";
          ctx.beginPath();
          ctx.moveTo(x, my - 6);
          ctx.lineTo(x - 5.5, my + 4);
          ctx.lineTo(x + 5.5, my + 4);
          ctx.closePath();
          ctx.fill();

          ctx.font = 'bold 10px "Inter", sans-serif';
          ctx.textAlign = "center";
          ctx.fillStyle = "#15803d";
          ctx.fillText("FTD", x, Math.min(pad.top + priceH - 2, my + 14));
        }
      });
    }

    // 7. X-Achsen-Datumsbeschriftung
    ctx.fillStyle = "#64748b";
    ctx.font = '11px "Inter", sans-serif';
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    const labelCount = Math.min(6, Math.max(3, Math.floor(plotW / 120)));
    for (let k = 0; k < labelCount; k++) {
      const idx = Math.round((k / (labelCount - 1)) * (rows.length - 1));
      ctx.fillText(mpFmtDateShort(rows[idx].date), xOf(idx), height - pad.bottom + 8);
    }

    // 8. Hover Crosshair
    if (state.mpHoverIndex !== null && rows[state.mpHoverIndex]) {
      const idx = state.mpHoverIndex;
      const r = rows[idx];
      const hx = xOf(idx);
      const hy = yOf(r.close);

      ctx.save();
      ctx.strokeStyle = "rgba(15, 23, 42, 0.35)";
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(hx, pad.top);
      ctx.lineTo(hx, volTop + volH);
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(pad.left, hy);
      ctx.lineTo(pad.left + plotW, hy);
      ctx.stroke();
      ctx.restore();

      ctx.fillStyle = "#0f172a";
      ctx.beginPath();
      ctx.arc(hx, hy, 4.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.stroke();
    }
  }

  function updateMpTooltip(clientX, clientY) {
    const canvas = document.getElementById("mpMarketChart");
    const tooltip = document.getElementById("mpChartTooltip");
    if (!state.mpChartGeometry || !canvas || !tooltip) return;

    const rect = canvas.getBoundingClientRect();
    const relX = clientX - rect.left;
    const { rows, pad, plotW } = state.mpChartGeometry;

    if (relX < pad.left || relX > pad.left + plotW) {
      hideMpTooltip();
      return;
    }

    const ratio = (relX - pad.left) / plotW;
    const idx = Math.max(0, Math.min(rows.length - 1, Math.round(ratio * (rows.length - 1))));

    if (state.mpHoverIndex !== idx) {
      state.mpHoverIndex = idx;
      drawMpChart();
    }

    const r = rows[idx];
    const signals = [];
    if (r.is_distribution_day) signals.push("▼ Distribution Day (Abverkauf)");
    if (r.is_ftd) signals.push(`▲ Follow-Through Day (${esc(r.ftd_strength)})`);
    if (r.is_rally_day1) signals.push("● Rallye-Versuch Tag 1");
    else if (r.rally_day > 1) signals.push(`Rallye-Versuch Tag ${r.rally_day}`);

    const pctColor = r.pct_change >= 0 ? "#4ade80" : "#f87171";

    tooltip.innerHTML = `
      <div class="mp-tt-date">
        <span>${mpFmtDateDE(r.date)}</span>
        <span style="color:${pctColor}">${mpFmtPct(r.pct_change, 2)}</span>
      </div>
      <div class="mp-tt-row"><span>Schlusskurs</span><strong class="mono">${mpFmtNum(r.close, 2)}</strong></div>
      <div class="mp-tt-row"><span>Hoch / Tief</span><strong class="mono">${mpFmtNum(r.high, 0)} / ${mpFmtNum(r.low, 0)}</strong></div>
      <div class="mp-tt-row"><span>Volumen</span><strong class="mono">${mpFmtVolume(r.volume)} (${mpFmtPct(r.vol_change_pct, 1)})</strong></div>
      <div class="mp-tt-row"><span>21-EMA / 50-SMA</span><strong class="mono">${mpFmtNum(r.ema_21, 0)} / ${mpFmtNum(r.sma_50, 0)}</strong></div>
      <div class="mp-tt-row"><span>200-SMA</span><strong class="mono">${mpFmtNum(r.sma_200, 0)}</strong></div>
      <div class="mp-tt-row"><span>Status (D-Days)</span><strong>${esc(r.trend_status)} (${r.active_dist_count_25d})</strong></div>
      ${signals.length ? `<div class="mp-tt-signal">${signals.join("<br>")}</div>` : ""}
    `;

    const touchBar = document.getElementById("mpTouchReadout");
    if (touchBar) {
      const sigText = signals.length ? ` · <strong>${signals[0]}</strong>` : "";
      touchBar.innerHTML = `<strong>${mpFmtDateDE(r.date)}</strong>: <span class="mono">${mpFmtNum(r.close, 2)} Pkt (${mpFmtPct(r.pct_change, 2)})</span> · D-Days: <strong>${r.active_dist_count_25d}</strong> · ${esc(r.trend_status)}${sigText}`;
    }

    tooltip.classList.add("is-visible");

    const ttRect = tooltip.getBoundingClientRect();
    let left = relX + 16;
    if (left + ttRect.width > rect.width - 10) {
      left = relX - ttRect.width - 16;
    }
    const top = Math.max(10, Math.min(rect.height - ttRect.height - 10, clientY - rect.top - 24));
    tooltip.style.left = `${Math.max(8, left)}px`;
    tooltip.style.top = `${top}px`;
  }

  function hideMpTooltip() {
    const tooltip = document.getElementById("mpChartTooltip");
    if (tooltip) tooltip.classList.remove("is-visible");
    const touchBar = document.getElementById("mpTouchReadout");
    if (touchBar) {
      touchBar.textContent = "Tipp oder ziehe über den Chart, um einzelne Handelstage zu prüfen.";
    }
    if (state.mpHoverIndex !== null) {
      state.mpHoverIndex = null;
      drawMpChart();
    }
  }

  // ---------------------------------------------------------------------------
  // Navigation & Events
  // ---------------------------------------------------------------------------
  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
    document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
    if (tabName === "chart") renderChartTab();
    if (tabName === "pulse") requestAnimationFrame(() => drawMpChart());
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function renderAll() {
    renderHeader();
    renderBriefing();
    renderSetups();
    renderMarketPulse();
    populateChartSelect();
    renderSectors();
    renderMacro();
    if (state.activeTab === "chart") renderChartTab();
  }

  function bindEvents() {
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    document.addEventListener("click", (e) => {
      const openTabEl = e.target.closest("[data-open-tab]");
      if (openTabEl) {
        switchTab(openTabEl.dataset.openTab);
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        const openTabEl = e.target.closest && e.target.closest("[data-open-tab]");
        if (openTabEl && openTabEl.tagName !== "BUTTON") {
          e.preventDefault();
          switchTab(openTabEl.dataset.openTab);
        }
      }
    });

    const reloadBtn = document.getElementById("btn-reload-data");
    if (reloadBtn) reloadBtn.addEventListener("click", () => loadData(true));

    // Market Pulse Chart Controls
    document.querySelectorAll("[data-mp-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-mp-range]").forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        state.mpRangeDays = Number(btn.dataset.mpRange);
        state.mpHoverIndex = null;
        drawMpChart();
      });
    });

    document.querySelectorAll("[data-mp-toggle]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const key = chip.dataset.mpToggle;
        state.mpShow[key] = !state.mpShow[key];
        chip.classList.toggle("is-active", state.mpShow[key]);
        drawMpChart();
      });
    });

    const mpCanvas = document.getElementById("mpMarketChart");
    if (mpCanvas) {
      mpCanvas.addEventListener("mousemove", (e) => updateMpTooltip(e.clientX, e.clientY));
      mpCanvas.addEventListener("mouseleave", hideMpTooltip);
      mpCanvas.addEventListener(
        "touchstart",
        (e) => {
          if (e.touches.length) updateMpTooltip(e.touches[0].clientX, e.touches[0].clientY);
        },
        { passive: true }
      );
      mpCanvas.addEventListener(
        "touchmove",
        (e) => {
          if (e.touches.length) updateMpTooltip(e.touches[0].clientX, e.touches[0].clientY);
        },
        { passive: true }
      );
      mpCanvas.addEventListener("touchend", hideMpTooltip);
    }

    window.addEventListener("resize", () => {
      if (state.activeTab === "pulse") drawMpChart();
    });

    const searchInput = document.getElementById("setup-search");
    if (searchInput) {
      searchInput.addEventListener("input", (e) => {
        state.search = e.target.value;
        renderSetups();
      });
    }

    const idxSel = document.getElementById("index-filter");
    if (idxSel) {
      idxSel.addEventListener("change", (e) => {
        state.indexFilter = e.target.value;
        renderSetups();
      });
    }

    document.querySelectorAll("#filter-chips .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        document.querySelectorAll("#filter-chips .chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        state.filter = chip.dataset.filter;
        renderSetups();
      });
    });

    const grid = document.getElementById("setup-grid");
    if (grid) {
      grid.addEventListener("click", (e) => {
        const star = e.target.closest("[data-star]");
        if (star) {
          e.stopPropagation();
          const sym = star.dataset.star;
          if (state.watchlist.has(sym)) state.watchlist.delete(sym);
          else state.watchlist.add(sym);
          saveWatchlist();
          renderSetups();
          return;
        }
        const card = e.target.closest(".setup-card");
        if (card) openChartFor(card.dataset.symbol);
      });
    }

    const chartSearch = document.getElementById("chart-search");
    const chartSearchGo = document.getElementById("chart-search-go");
    const chartSug = document.getElementById("chart-suggestions");

    if (chartSearch) {
      chartSearch.addEventListener("input", (e) => {
        renderChartSuggestions(e.target.value);
      });
      chartSearch.addEventListener("focus", (e) => {
        if (e.target.value.trim()) renderChartSuggestions(e.target.value);
      });
      chartSearch.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          submitChartSearch(chartSearch.value);
        } else if (e.key === "Escape") {
          hideChartSuggestions();
        }
      });
    }

    if (chartSearchGo && chartSearch) {
      chartSearchGo.addEventListener("click", () => {
        submitChartSearch(chartSearch.value);
      });
    }

    if (chartSug) {
      chartSug.addEventListener("click", (e) => {
        const symBtn = e.target.closest("[data-pick-symbol]");
        if (symBtn) {
          const sym = symBtn.dataset.pickSymbol;
          if (chartSearch) chartSearch.value = sym;
          openChartFor(sym);
          return;
        }
        const tvBtn = e.target.closest("[data-pick-tv]");
        if (tvBtn) {
          const raw = tvBtn.dataset.pickTv;
          if (chartSearch) chartSearch.value = raw;
          openTradingViewEmbed(raw);
        }
      });
    }

    document.addEventListener("click", (e) => {
      if (!e.target.closest(".chart-search-wrap")) {
        hideChartSuggestions();
      }
    });

    const chartSel = document.getElementById("chart-select");
    if (chartSel) {
      chartSel.addEventListener("change", (e) => {
        state.customTvQuery = null;
        state.selectedSymbol = e.target.value;
        renderChartTab();
      });
    }

    const chartStar = document.getElementById("chart-star-btn");
    if (chartStar) {
      chartStar.addEventListener("click", () => {
        const sym = state.customTvQuery ? state.customTvQuery.symbol : state.selectedSymbol;
        if (!sym) return;
        if (state.watchlist.has(sym)) state.watchlist.delete(sym);
        else state.watchlist.add(sym);
        saveWatchlist();
        renderSetups();
        renderChartTab();
      });
    }

    document.querySelectorAll("#chart-layers .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const key = chip.dataset.layer;
        state.layers[key] = !state.layers[key];
        chip.classList.toggle("active", state.layers[key]);
        renderChartTab();
      });
    });

    document.querySelectorAll("#sector-sort-chips .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        document.querySelectorAll("#sector-sort-chips .chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        state.sectorSort = chip.dataset.sort;
        renderSectors();
      });
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    saveWatchlist();
    loadData(false);
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("sw.js").catch(() => {});
    }
  });
})();
