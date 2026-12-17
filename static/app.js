/* GGM SCREENER JP Frontend (Splash + Web Audio Coin Sound + Auto-Scan + China Risk + 10Y Dividend Stability) */

const state = {
  groupId: "all",
  sectorFilter: "ALL",
  includeWatchlist: true,
  watchlist: [],
  groups: [],
  sectors: [],
  jpx: null,
  coverage: null,
  isMarketWide: false,
  results: [],
  summary: null,
  cache: null,
  valuationMode: "yoichi", // "yoichi" (default) | "dividend"
  holdingPeriod: 10, // 5 | 10 | 20
  filterTab: "undervalued", // undervalued | notable | all | favorites
  chartTab: "scatter",
  searchQuery: "",
  sortKey: "margin_of_safety",
  sortDir: "desc",
  visibleLimit: 120,
  activePresetKey: "default",
  isLoading: true,
  fetchJobId: null,
  fetchPollTimer: null,
  autoScanEnabled: true,
  autoScanNextTimer: null,
  aiEngine: { gemini_enabled: false, model: "ローカル分析エンジン" },
  chatHistory: [],
  chatSending: false,
  favorites: {}, // { "7203.T": { ...stockSnapshot } } persisted in localStorage
  drawerStock: null,
  passcodeSig: null,
  passcodeDigits: "",
  soundEnabled: localStorage.getItem("ggm_sound_enabled") !== "false",
  launchSoundPlayed: false,
};

const FAVORITES_STORAGE_KEY = "ggm_favorites_v1";
const PASSCODE_STORAGE_KEY = "ggm_passcode_verified_sig";

function loadFavorites() {
  try {
    const raw = localStorage.getItem(FAVORITES_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    state.favorites = parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    state.favorites = {};
  }
}

function saveFavorites() {
  try {
    localStorage.setItem(FAVORITES_STORAGE_KEY, JSON.stringify(state.favorites));
  } catch {}
  updateFavoritesTabCount();
}

function isFavorite(code) {
  return Boolean(state.favorites && state.favorites[code]);
}

function toggleFavorite(stockObj, ev = null) {
  if (ev) ev.stopPropagation();
  const code = stockObj.code;
  if (isFavorite(code)) {
    delete state.favorites[code];
    showToast(`お気に入りから削除: ${stockObj.short_code} ${stockObj.name}`);
  } else {
    state.favorites[code] = { ...stockObj, fav_saved_at: new Date().toISOString() };
    showToast(`★ お気に入りに保存: ${stockObj.short_code} ${stockObj.name}`);
  }
  saveFavorites();
  if (state.drawerStock && state.drawerStock.code === code) {
    updateDrawerFavButton(code);
  }
  renderResults();
}

function syncFavoritesWithLiveResults() {
  let changed = false;
  for (const r of state.results) {
    if (state.favorites[r.code]) {
      state.favorites[r.code] = { ...r, fav_saved_at: state.favorites[r.code].fav_saved_at };
      changed = true;
    }
  }
  if (changed) saveFavorites();
  else updateFavoritesTabCount();
}

function updateFavoritesTabCount() {
  const tab = el("tabFavorites");
  if (tab) {
    tab.textContent = `★ お気に入り (${Object.keys(state.favorites).length})`;
  }
}

/* =========================================================
   4-DIGIT PASSCODE LOCK (DEVICE-REMEMBERED)
   ========================================================= */
function maybeShowPasscodeLock() {
  if (!state.passcodeSig) return;
  const savedSig = localStorage.getItem(PASSCODE_STORAGE_KEY);
  if (savedSig === state.passcodeSig) {
    return; // Already verified on this device!
  }
  state.passcodeDigits = "";
  renderPasscodeDots();
  el("passcodeError").classList.add("hidden");
  el("passcodeOverlay").classList.remove("hidden");
}

function renderPasscodeDots() {
  const dots = document.querySelectorAll("#passcodeDots .pc-dot");
  dots.forEach((dot, idx) => {
    dot.classList.toggle("filled", idx < state.passcodeDigits.length);
  });
}

async function handlePasscodeDigit(digit) {
  if (state.passcodeDigits.length >= 4) return;
  state.passcodeDigits += String(digit);
  el("passcodeError").classList.add("hidden");
  renderPasscodeDots();

  if (state.passcodeDigits.length === 4) {
    const entered = state.passcodeDigits;
    try {
      const res = await fetch("/api/passcode/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passcode: entered }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        localStorage.setItem(PASSCODE_STORAGE_KEY, data.sig || state.passcodeSig);
        el("passcodeOverlay").classList.add("hidden");
        showToast("ロックを解除しました（この端末を記憶しました）");
        return;
      }
    } catch {}
    // Incorrect passcode -> shake & clear
    el("passcodeError").classList.remove("hidden");
    const card = el("passcodeCard");
    card.classList.remove("pc-shake");
    void card.offsetWidth;
    card.classList.add("pc-shake");
    setTimeout(() => {
      state.passcodeDigits = "";
      renderPasscodeDots();
    }, 360);
  }
}

function bindPasscodeEvents() {
  document.querySelectorAll(".pc-key[data-digit]").forEach((btn) => {
    btn.addEventListener("click", () => handlePasscodeDigit(btn.dataset.digit));
  });
  el("btnPasscodeClear").addEventListener("click", () => {
    state.passcodeDigits = "";
    el("passcodeError").classList.add("hidden");
    renderPasscodeDots();
  });
  el("btnPasscodeBack").addEventListener("click", () => {
    state.passcodeDigits = state.passcodeDigits.slice(0, -1);
    renderPasscodeDots();
  });
  document.addEventListener("keydown", (e) => {
    if (el("passcodeOverlay").classList.contains("hidden")) return;
    if (/^[0-9]$/.test(e.key)) {
      handlePasscodeDigit(e.key);
    } else if (e.key === "Backspace") {
      state.passcodeDigits = state.passcodeDigits.slice(0, -1);
      renderPasscodeDots();
    }
  });
}

const YOICHI_HOLDING_PRESETS = {
  5: { years: 5, label: "5年保有", r: 0.080, g_cap: 0.020, max_per: 16.7, std_70y: 11.3 },
  10: { years: 10, label: "10年保有", r: 0.072, g_cap: 0.020, max_per: 19.2, std_70y: 8.2 },
  20: { years: 20, label: "20年保有", r: 0.063, g_cap: 0.018, max_per: 22.2, std_70y: 6.3 },
};

const QUICK_PRESETS = {
  default: {
    label: "デフォルト",
    discount_rate: 0.052,
    g_cap: 0.02,
    g_cap_bonus: 0.028,
    g_years: 5,
    min_margin_of_safety: 0.05,
    exclude_dividend_cut: false,
    clamp_negative_g_zero: false,
    min_operating_margin: 0.07,
    min_operating_income_oku: 100,
    min_profitable_years: 3,
    require_op_growth: false,
    include_financials: true,
    min_equity_ratio: 0.35,
    exempt_financials_equity: false,
    enable_payout_limit: true,
    max_payout_ratio: 0.65,
    require_positive_ocf: true,
    min_positive_ocf_years: 3,
    require_ocf_ge_op: false,
  },
  ironclad: {
    label: "鉄壁高配当",
    discount_rate: 0.052,
    g_cap: 0.02,
    g_cap_bonus: 0.028,
    g_years: 5,
    min_margin_of_safety: 0.05,
    exclude_dividend_cut: true,
    clamp_negative_g_zero: false,
    min_operating_margin: 0.08,
    min_operating_income_oku: 100,
    min_profitable_years: 3,
    require_op_growth: false,
    include_financials: true,
    min_equity_ratio: 0.45,
    exempt_financials_equity: false,
    enable_payout_limit: true,
    max_payout_ratio: 0.55,
    require_positive_ocf: true,
    min_positive_ocf_years: 3,
    require_ocf_ge_op: false,
  },
  cashflow: {
    label: "キャッシュ創出力重視",
    discount_rate: 0.052,
    g_cap: 0.02,
    g_cap_bonus: 0.028,
    g_years: 5,
    min_margin_of_safety: 0.05,
    exclude_dividend_cut: false,
    clamp_negative_g_zero: false,
    min_operating_margin: 0.09,
    min_operating_income_oku: 100,
    min_profitable_years: 3,
    require_op_growth: false,
    include_financials: true,
    min_equity_ratio: 0.35,
    exempt_financials_equity: false,
    enable_payout_limit: true,
    max_payout_ratio: 0.60,
    require_positive_ocf: true,
    min_positive_ocf_years: 3,
    require_ocf_ge_op: true,
  },
};

const el = (id) => document.getElementById(id);

/* =========================================================
   WEB AUDIO API — TWO-STAGE METALLIC COIN SOUND ("チャリン♪")
   ========================================================= */
let _sharedAudioCtx = null;

function getAudioContext() {
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return null;
  if (!_sharedAudioCtx) {
    _sharedAudioCtx = new AudioCtx();
  }
  return _sharedAudioCtx;
}

/**
 * Synthesize a crisp 2-stage metallic coin sound ("キン・リーン" / チャリン♪) with zero external files.
 * Returns true if audio playback actually started (not blocked by browser autoplay policy).
 */
function playCoinSound(force = false) {
  if (!force && !state.soundEnabled) return false;
  try {
    const ctx = getAudioContext();
    if (!ctx) return false;

    if (ctx.state === "suspended") {
      // Attempt resume; on iOS without a user gesture, resume() stays suspended until first tap
      ctx.resume().catch(() => {});
      if (ctx.state === "suspended" && !force) {
        return false;
      }
    }

    const now = ctx.currentTime + 0.005;
    const master = ctx.createGain();
    master.gain.setValueAtTime(0.24, now);
    master.connect(ctx.destination);

    // Helper for a bright metallic overtone chime
    const triggerTone = (freq, startAt, duration, peakGain, type = "sine") => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, startAt);

      gain.gain.setValueAtTime(0.0001, startAt);
      gain.gain.linearRampToValueAtTime(peakGain, startAt + 0.005);
      gain.gain.exponentialRampToValueAtTime(0.0001, startAt + duration);

      osc.connect(gain);
      gain.connect(master);
      osc.start(startAt);
      osc.stop(startAt + duration + 0.02);
    };

    // Stage 1: "キン" (initial metallic strike: B6 + F#7 + metallic overtone)
    triggerTone(1975.53, now, 0.19, 0.42, "sine");
    triggerTone(2959.96, now, 0.14, 0.24, "triangle");
    triggerTone(4434.92, now, 0.09, 0.12, "sine");

    // Stage 2: "リーン♪" (bright lingering ring: E7 + B7 + E8 shimmer)
    const t2 = now + 0.072;
    triggerTone(2637.02, t2, 0.56, 0.48, "sine");
    triggerTone(3951.07, t2, 0.44, 0.22, "triangle");
    triggerTone(5274.04, t2, 0.30, 0.13, "sine");

    return true;
  } catch {
    return false;
  }
}

function setupLaunchCoinSound() {
  updateSoundButtonUI();

  // 1) Try automatic play right as splash screen appears
  if (state.soundEnabled && !state.launchSoundPlayed) {
    const played = playCoinSound(false);
    if (played) {
      state.launchSoundPlayed = true;
    }
  }

  // 2) Fallback for iOS Safari autoplay policy: play reliably on the VERY FIRST tap (once per launch)
  const onFirstInteraction = (ev) => {
    if (state.launchSoundPlayed) {
      cleanupFirstTapListeners();
      return;
    }
    // If user's very first tap is on the sound toggle button, let that button handler play/toggle cleanly
    if (ev.target && ev.target.closest && ev.target.closest("#btnSoundToggle")) {
      state.launchSoundPlayed = true;
      cleanupFirstTapListeners();
      return;
    }
    state.launchSoundPlayed = true;
    cleanupFirstTapListeners();
    if (state.soundEnabled) {
      const ctx = getAudioContext();
      if (ctx && ctx.state === "suspended") {
        ctx.resume().then(() => playCoinSound(true)).catch(() => {});
      } else {
        playCoinSound(true);
      }
    }
  };

  const cleanupFirstTapListeners = () => {
    document.removeEventListener("pointerdown", onFirstInteraction, true);
    document.removeEventListener("touchstart", onFirstInteraction, true);
    document.removeEventListener("click", onFirstInteraction, true);
  };

  if (!state.launchSoundPlayed) {
    document.addEventListener("pointerdown", onFirstInteraction, true);
    document.addEventListener("touchstart", onFirstInteraction, true);
    document.addEventListener("click", onFirstInteraction, true);
  }
}

function updateSoundButtonUI() {
  const btn = el("btnSoundToggle");
  const icon = el("soundIcon");
  if (!btn || !icon) return;
  icon.textContent = state.soundEnabled ? "🔊" : "🔇";
  btn.classList.toggle("sound-off", !state.soundEnabled);
  btn.setAttribute("aria-pressed", state.soundEnabled ? "true" : "false");
}

function toggleSoundAndPreview() {
  state.soundEnabled = !state.soundEnabled;
  localStorage.setItem("ggm_sound_enabled", state.soundEnabled ? "true" : "false");
  updateSoundButtonUI();
  if (state.soundEnabled) {
    const ctx = getAudioContext();
    if (ctx && ctx.state === "suspended") {
      ctx.resume().then(() => playCoinSound(true)).catch(() => {});
    } else {
      playCoinSound(true);
    }
    showToast("効果音 ON（チャリン♪）");
  } else {
    showToast("効果音 OFF");
  }
}

/* Splash Screen Lifecycle (~1.5s then smooth fade-out -> passcode lock if unverified device) */
function scheduleSplashDismiss() {
  const splash = el("splashOverlay");
  if (!splash) return;
  setTimeout(() => {
    splash.classList.add("splash-fade-out");
    maybeShowPasscodeLock();
    setTimeout(() => {
      splash.style.display = "none";
    }, 500);
  }, 1500);
}

/* Formatters */
function fmtYen(v) {
  if (v === null || v === undefined) return "—";
  return `¥${Number(v).toLocaleString("ja-JP", { maximumFractionDigits: 1 })}`;
}

function fmtPct(v, digits = 1, signed = false) {
  if (v === null || v === undefined) return "—";
  const pct = v * 100;
  const sign = signed && pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(digits)}%`;
}

function fmtOku(v) {
  if (v === null || v === undefined) return "—";
  if (Math.abs(v) >= 10000) {
    return `${(v / 10000).toFixed(2)}兆円`;
  }
  return `${Math.round(v).toLocaleString("ja-JP")}億円`;
}

function chinaGoogleSearchUrl(stockName) {
  return `https://www.google.com/search?q=${encodeURIComponent(`${stockName} 中国 売上比率`)}`;
}

function showToast(msg) {
  const t = el("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => t.classList.add("hidden"), 3400);
}

function setSkeletonLoading(loading) {
  state.isLoading = loading;
  const sk = el("skeletonList");
  const tbody = el("resultsTbody");
  const cards = el("mobileCardList");
  const empty = el("emptyState");
  if (loading) {
    sk.classList.remove("hidden");
    tbody.innerHTML = "";
    cards.innerHTML = "";
    empty.classList.add("hidden");
  } else {
    sk.classList.add("hidden");
  }
}

function readParamsFromUI() {
  const hp = YOICHI_HOLDING_PRESETS[state.holdingPeriod] || YOICHI_HOLDING_PRESETS[10];
  const jgbPct = parseFloat(el("jgb10yYield")?.value);
  const depPct = parseFloat(el("depositRate")?.value);
  return {
    valuation_mode: state.valuationMode,
    holding_period: state.holdingPeriod,
    yoichi_r: hp.r,
    yoichi_g_cap: hp.g_cap,
    yoichi_min_spread: 0.035,
    jgb_10y_yield: Number.isFinite(jgbPct) ? jgbPct / 100 : 0.0266,
    deposit_rate: Number.isFinite(depPct) ? depPct / 100 : 0.003,
    discount_rate: parseFloat(el("discountRate").value) / 100,
    g_cap: parseFloat(el("gCap").value) / 100,
    g_cap_bonus: Math.max(0.028, parseFloat(el("gCap").value) / 100),
    g_years: parseInt(el("gYears").value, 10),
    min_margin_of_safety: parseFloat(el("minMos").value) / 100,
    exclude_dividend_cut: el("excludeDividendCut").checked,
    clamp_negative_g_zero: el("clampNegativeG").checked,
    min_operating_margin: parseFloat(el("minOpMargin").value) / 100,
    min_operating_income_oku: parseFloat(el("minOpIncome").value) || 0,
    min_profitable_years: parseInt(el("minProfitYears").value, 10),
    require_op_growth: el("requireOpGrowth").checked,
    include_financials: el("includeFinancials").checked,
    min_equity_ratio: parseFloat(el("minEquityRatio").value) / 100,
    exempt_financials_equity: el("exemptFinancialsEquity").checked,
    enable_payout_limit: el("enablePayoutLimit").checked,
    max_payout_ratio: parseFloat(el("maxPayoutRatio").value) / 100,
    require_positive_ocf: el("requirePositiveOcf").checked,
    min_positive_ocf_years: parseInt(el("minPositiveOcfYears").value, 10),
    require_ocf_ge_op: el("requireOcfGeOp").checked,
    exclude_china_risk: el("excludeChinaRisk").checked,
    require_5y_non_cut: el("require5yNonCut").checked,
    exclude_high_payout_70: el("excludeHighPayout70").checked,
    exclude_small_cap_100: el("excludeSmallCap100").checked,
    require_low_volatility_22: el("requireLowVol22").checked,
  };
}

function applyPresetToUI(presetKey, notify = false) {
  const p = QUICK_PRESETS[presetKey] || QUICK_PRESETS.default;
  state.activePresetKey = presetKey;

  el("discountRate").value = (p.discount_rate * 100).toFixed(2);
  el("gCap").value = (p.g_cap * 100).toFixed(2);
  el("gYears").value = String(p.g_years);
  el("minMos").value = String(Math.round(p.min_margin_of_safety * 100));
  el("excludeDividendCut").checked = p.exclude_dividend_cut;
  el("clampNegativeG").checked = p.clamp_negative_g_zero;
  el("minOpMargin").value = String(Math.round(p.min_operating_margin * 100));
  el("minOpIncome").value = String(p.min_operating_income_oku);
  el("minProfitYears").value = String(p.min_profitable_years);
  el("requireOpGrowth").checked = p.require_op_growth;
  el("includeFinancials").checked = p.include_financials;
  el("minEquityRatio").value = String(Math.round(p.min_equity_ratio * 100));
  el("exemptFinancialsEquity").checked = p.exempt_financials_equity;
  el("enablePayoutLimit").checked = p.enable_payout_limit;
  el("maxPayoutRatio").value = String(Math.round(p.max_payout_ratio * 100));
  el("requirePositiveOcf").checked = p.require_positive_ocf;
  el("minPositiveOcfYears").value = String(p.min_positive_ocf_years);
  el("requireOcfGeOp").checked = p.require_ocf_ge_op;

  updatePresetPillHighlight();
  updateSliderLabels();
  if (notify) {
    showToast(`条件プリセット「${p.label}」を適用しました`);
  }
  runScreen();
}

function updatePresetPillHighlight() {
  document.querySelectorAll(".preset-pill").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.presetKey === state.activePresetKey);
  });
}

function updateSliderLabels() {
  const r = parseFloat(el("discountRate").value);
  const gCap = parseFloat(el("gCap").value);
  const minMos = parseFloat(el("minMos").value);
  const minOpMargin = parseFloat(el("minOpMargin").value);
  const minOpIncome = parseFloat(el("minOpIncome").value) || 0;
  const minEq = parseFloat(el("minEquityRatio").value);
  const maxPayout = parseFloat(el("maxPayoutRatio").value);

  el("discountRateVal").textContent = `${r.toFixed(2)}%`;
  el("gCapVal").textContent = `${gCap.toFixed(2)}%`;
  el("minMosVal").textContent = `${minMos.toFixed(0)}%`;
  el("minOpMarginVal").textContent = `${minOpMargin.toFixed(1)}%`;
  el("minOpIncomeVal").textContent = `${minOpIncome.toLocaleString("ja-JP")}億円`;
  el("minEquityRatioVal").textContent = `${minEq.toFixed(0)}%`;
  el("maxPayoutRatioVal").textContent = `${maxPayout.toFixed(0)}%`;
  const bonusCap = Math.max(2.8, gCap).toFixed(2);
  el("formulaSummary").textContent = `r = ${r.toFixed(2)}%, 通常g上限 = ${gCap.toFixed(2)}%（連続増配ボーナス ${bonusCap}%）`;

  el("payoutSliderGroup").style.opacity = el("enablePayoutLimit").checked ? "1" : "0.45";
  el("ocfYearsGroup").style.opacity = el("requirePositiveOcf").checked ? "1" : "0.45";
  updateYoichiModeUI();
}

function updateYoichiModeUI() {
  const isYoichi = state.valuationMode === "yoichi";
  const hp = YOICHI_HOLDING_PRESETS[state.holdingPeriod] || YOICHI_HOLDING_PRESETS[10];
  const jgbVal = parseFloat(el("jgb10yYield")?.value);
  const jgbStr = Number.isFinite(jgbVal) ? jgbVal.toFixed(2) : "2.66";

  document.querySelectorAll("[data-valuation-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.valuationMode === state.valuationMode);
  });
  document.querySelectorAll("[data-holding-period]").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.holdingPeriod) === state.holdingPeriod);
  });

  const hpGroup = el("holdingPresetGroup");
  const chalkBar = el("yoichiChalkboardBar");
  if (hpGroup) hpGroup.classList.toggle("hidden", !isYoichi);
  if (chalkBar) chalkBar.classList.toggle("hidden", !isYoichi);

  const statusTxt = el("yoichiStatusText");
  if (statusTxt) {
    statusTxt.textContent = `洋一モード中｜${hp.label} r=${(hp.r * 100).toFixed(1)}% / g上限${(hp.g_cap * 100).toFixed(1)}% / 理論PER上限${hp.max_per.toFixed(1)}倍 / 国債${jgbStr}%（70年参考σ ${hp.std_70y}%）`;
  }
  const noteEl = el("yoichiFormulaNote");
  if (noteEl) {
    noteEl.textContent = `${hp.label}: r=${(hp.r * 100).toFixed(1)}% / g上限=${(hp.g_cap * 100).toFixed(1)}%（分母下限3.5%ガード・理論PER上限${hp.max_per.toFixed(1)}倍）`;
  }
}

function populateUniverseDropdowns() {
  const sel = el("presetSelect");
  const prev = sel.value || state.groupId;
  sel.innerHTML = "";
  for (const g of state.groups) {
    const opt = document.createElement("option");
    opt.value = g.id;
    opt.textContent = g.label;
    sel.appendChild(opt);
  }
  if (state.groups.some((g) => g.id === prev)) {
    sel.value = prev;
    state.groupId = prev;
  } else {
    sel.value = state.groupId;
  }

  const sSel = el("sectorSelect");
  const prevSec = sSel.value || state.sectorFilter;
  sSel.innerHTML = `<option value="ALL">全業種</option>`;
  for (const sec of state.sectors) {
    const opt = document.createElement("option");
    opt.value = sec;
    opt.textContent = sec;
    sSel.appendChild(opt);
  }
  sSel.value = state.sectors.includes(prevSec) ? prevSec : "ALL";
  state.sectorFilter = sSel.value;

  renderJpxStatus();
}

function renderJpxStatus() {
  const jpx = state.jpx || {};
  const txt = el("jpxStatusText");
  const btn = el("btnSyncJpx");
  if (jpx.loaded) {
    const c = jpx.counts || {};
    txt.innerHTML = `同期済（${escapeHtml(jpx.as_of_date || "-")}）<br/>プライム <strong>${(c.tse_prime || 0).toLocaleString()}</strong> / スタンダード ${(c.tse_standard || 0).toLocaleString()} / グロース ${(c.tse_growth || 0).toLocaleString()}`;
    btn.textContent = "再同期";
  } else {
    txt.textContent = "未取得（ボタンでJPX公式の東証プライム・全市場一覧を取得）";
    btn.textContent = "公式一覧を同期";
  }
}

/* Mobile Filter Bottom Sheet */
function openFilterSheet() {
  el("filterSidebar").classList.add("sheet-open");
  el("filterSheetBackdrop").classList.remove("hidden");
  document.body.style.overflow = "hidden";
}

function closeFilterSheet() {
  el("filterSidebar").classList.remove("sheet-open");
  el("filterSheetBackdrop").classList.add("hidden");
  document.body.style.overflow = "";
}

async function init() {
  loadFavorites();
  bindPasscodeEvents();

  // 1) Launch splash fade timer & Web Audio coin sound immediately
  scheduleSplashDismiss();
  setupLaunchCoinSound();

  // 2) Register PWA Service Worker
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  setSkeletonLoading(true);
  try {
    const res = await fetch("/api/presets");
    const data = await res.json();
    state.groups = data.groups || [];
    state.sectors = data.sectors || [];
    state.jpx = data.jpx || {};
    state.watchlist = data.watchlist || [];
    state.cache = data.cache || {};
    state.passcodeSig = data.passcode_sig || null;
    state.aiEngine = data.ai_engine || { gemini_enabled: false, model: "ローカル分析エンジン" };
    updateChatEngineBadge();
    updateFavoritesTabCount();

    if (state.jpx.loaded && (state.cache.cached_live_count || 0) > 60) {
      state.groupId = "tse_prime";
    } else {
      state.groupId = "all";
    }

    populateUniverseDropdowns();
    renderWatchlistChips();
    updateSliderLabels();
    bindEvents();
    initWelcomeChatMessage();
    await runScreen();

    // If splash already finished before /api/presets resolved, trigger passcode check now
    if (el("splashOverlay").classList.contains("splash-fade-out")) {
      maybeShowPasscodeLock();
    }

    // 3) Re-attach active scan OR immediately launch continuous background auto-scan if unfetched stocks remain
    if (data.active_job && !data.active_job.done) {
      state.autoScanEnabled = true;
      attachFetchPoller(data.active_job);
    } else {
      maybeStartContinuousAutoScan(true);
    }
  } catch (err) {
    setSkeletonLoading(false);
    showToast(`初期読み込みに失敗しました: ${err}`);
  }
}

function bindEvents() {
  el("btnSoundToggle").addEventListener("click", toggleSoundAndPreview);
  el("btnSyncJpx").addEventListener("click", syncJpxList);

  el("presetSelect").addEventListener("change", async (e) => {
    state.groupId = e.target.value;
    state.visibleLimit = 120;
    await runScreen();
    if (state.autoScanEnabled && !state.fetchJobId && !state.autoScanNextTimer) {
      maybeStartContinuousAutoScan(true);
    }
  });

  el("sectorSelect").addEventListener("change", async (e) => {
    state.sectorFilter = e.target.value;
    state.visibleLimit = 120;
    await runScreen();
    if (state.autoScanEnabled && !state.fetchJobId && !state.autoScanNextTimer) {
      maybeStartContinuousAutoScan(true);
    }
  });

  el("includeWatchlist").addEventListener("change", (e) => {
    state.includeWatchlist = e.target.checked;
    runScreen();
  });

  // Yoichi Mode / Traditional Mode Switcher & Holding Period Presets
  document.querySelectorAll("[data-valuation-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.valuationMode = btn.dataset.valuationMode;
      updateYoichiModeUI();
      showToast(state.valuationMode === "yoichi" ? "洋一モード（利益還元モデル）へ切り替えました" : "従来（配当モデル）へ切り替えました");
      runScreen();
    });
  });

  document.querySelectorAll("[data-holding-period]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.holdingPeriod = parseInt(btn.dataset.holdingPeriod, 10) || 10;
      updateYoichiModeUI();
      const hp = YOICHI_HOLDING_PRESETS[state.holdingPeriod];
      showToast(`保有期間「${hp.label}」（r=${(hp.r * 100).toFixed(1)}% / g上限${(hp.g_cap * 100).toFixed(1)}%）を適用`);
      runScreen();
    });
  });

  ["jgb10yYield", "depositRate"].forEach((id) => {
    el(id).addEventListener("input", () => {
      updateYoichiModeUI();
      runScreen();
    });
    el(id).addEventListener("change", () => {
      updateYoichiModeUI();
      runScreen();
    });
  });

  // Top-bar quick toggles (Volatility, Payout Risk, Liquidity, China Risk, 5Y Non-Cut)
  ["requireLowVol22", "excludeHighPayout70", "excludeSmallCap100", "excludeChinaRisk", "require5yNonCut"].forEach((id) => {
    el(id).addEventListener("change", () => runScreen());
  });

  el("btnDrawerFav").addEventListener("click", () => {
    if (state.drawerStock) toggleFavorite(state.drawerStock);
  });

  // Direct ticker code add inside Favorites tab
  el("favDirectForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    await addFavoriteDirectlyByCode();
  });

  // Quick condition preset pills
  document.querySelectorAll(".preset-pill").forEach((btn) => {
    btn.addEventListener("click", () => applyPresetToUI(btn.dataset.presetKey, true));
  });

  let debounceTimer = null;
  const triggerDebounced = () => {
    state.activePresetKey = null;
    updatePresetPillHighlight();
    updateSliderLabels();
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(runScreen, 90);
  };

  [
    "discountRate",
    "gCap",
    "gYears",
    "minMos",
    "excludeDividendCut",
    "clampNegativeG",
    "minOpMargin",
    "minOpIncome",
    "minProfitYears",
    "requireOpGrowth",
    "includeFinancials",
    "minEquityRatio",
    "exemptFinancialsEquity",
    "enablePayoutLimit",
    "maxPayoutRatio",
    "requirePositiveOcf",
    "minPositiveOcfYears",
    "requireOcfGeOp",
  ].forEach((id) => {
    el(id).addEventListener("input", triggerDebounced);
    el(id).addEventListener("change", triggerDebounced);
  });

  el("btnResetParams").addEventListener("click", () => applyPresetToUI("default", true));
  el("btnAddWatchlist").addEventListener("click", addWatchlist);
  el("watchlistInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") addWatchlist();
  });

  // Scan toggle / Export triggers (Desktop & Mobile)
  el("btnFetchLive").addEventListener("click", handleScanToggleClick);
  el("btnMobileScan").addEventListener("click", handleScanToggleClick);
  el("btnBannerFetch").addEventListener("click", resumeAutoScan);
  el("btnEmptyScan").addEventListener("click", resumeAutoScan);
  el("btnEmptyNotable").addEventListener("click", () => {
    document.querySelectorAll("[data-filter-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.filterTab === "notable");
    });
    state.filterTab = "notable";
    renderResults();
  });
  el("btnRefreshPassed").addEventListener("click", refreshPassedStocks);
  el("btnStopFetch").addEventListener("click", pauseAutoScan);
  el("btnExportCsv").addEventListener("click", exportCsv);
  el("btnMobileCsv").addEventListener("click", exportCsv);

  // LINE-style AI Investment Consultation Chat
  el("fabChat").addEventListener("click", openChatModal);
  el("btnMobileChat").addEventListener("click", openChatModal);
  el("btnCloseChat").addEventListener("click", closeChatModal);
  el("chatBackdrop").addEventListener("click", closeChatModal);
  el("btnClearChat").addEventListener("click", clearChatHistory);
  el("chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = el("chatInput").value.trim();
    if (!q) return;
    el("chatInput").value = "";
    sendChatMessage(q);
  });
  document.querySelectorAll(".chat-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const q = chip.dataset.q;
      if (q) sendChatMessage(q);
    });
  });

  // Mobile Filter Sheet open/close
  el("btnOpenFilterSheet").addEventListener("click", openFilterSheet);
  el("btnCloseFilterSheet").addEventListener("click", closeFilterSheet);
  el("btnApplyFilterSheet").addEventListener("click", closeFilterSheet);
  el("filterSheetBackdrop").addEventListener("click", closeFilterSheet);

  el("btnLoadMore").addEventListener("click", () => {
    state.visibleLimit += 120;
    renderResults();
  });

  document.querySelectorAll("[data-filter-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-filter-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.filterTab = btn.dataset.filterTab;
      renderResults();
    });
  });

  document.querySelectorAll("[data-chart-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-chart-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.chartTab = btn.dataset.chartTab;
      renderCharts();
    });
  });

  el("searchInput").addEventListener("input", (e) => {
    state.searchQuery = e.target.value.trim().toLowerCase();
    renderResults();
  });

  el("mobileSortSelect").addEventListener("change", (e) => {
    const [key, dir] = e.target.value.split(":");
    state.sortKey = key;
    state.sortDir = dir;
    renderResults();
  });

  document.querySelectorAll("#resultsTable th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      if (state.sortKey === key) {
        state.sortDir = state.sortDir === "desc" ? "asc" : "desc";
      } else {
        state.sortKey = key;
        state.sortDir = key === "short_code" || key === "name" ? "asc" : "desc";
      }
      renderResults();
    });
  });

  el("btnCloseDrawer").addEventListener("click", closeDrawer);
  el("drawerBackdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeDrawer();
      closeFilterSheet();
      closeChatModal();
    }
  });
}

function renderWatchlistChips() {
  const container = el("watchlistChips");
  container.innerHTML = "";
  if (!state.watchlist.length) {
    container.innerHTML = `<span class="help-text">登録済みマイ銘柄はまだありません</span>`;
    return;
  }
  for (const item of state.watchlist) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.innerHTML = `<span>${escapeHtml(item.code.replace(".T", ""))} ${escapeHtml(item.name !== item.code.replace(".T", "") ? item.name : "")}</span>`;
    const delBtn = document.createElement("button");
    delBtn.textContent = "×";
    delBtn.title = "削除";
    delBtn.addEventListener("click", () => removeWatchlist(item.code));
    chip.appendChild(delBtn);
    container.appendChild(chip);
  }
}

async function addFavoriteDirectlyByCode() {
  const input = el("favDirectInput");
  const btn = el("btnFavDirectAdd");
  const raw = input.value.trim();
  if (!raw) return;

  btn.disabled = true;
  const origTxt = btn.textContent;
  btn.textContent = "取得中...";
  try {
    const res = await fetch("/api/stock/fetch-now", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tickers: raw,
        params: readParamsFromUI(),
      }),
    });
    const data = await res.json();
    if (!res.ok || (!data.stocks || !data.stocks.length)) {
      const errDetail =
        data.error ||
        (data.errors && data.errors.length ? data.errors.map((e) => `${e.code}: ${e.error}`).join(" / ") : "取得に失敗しました");
      showToast(errDetail);
      return;
    }

    const addedNames = [];
    for (const st of data.stocks) {
      state.favorites[st.code] = { ...st, fav_saved_at: new Date().toISOString() };
      addedNames.push(`${st.short_code} ${st.name}`);
      // Also merge into current in-memory results if not present
      const idx = state.results.findIndex((r) => r.code === st.code);
      if (idx >= 0) state.results[idx] = st;
      else state.results.push(st);
    }
    saveFavorites();
    input.value = "";
    renderResults();
    showToast(`★ お気に入りに追加・取得しました: ${addedNames.join(", ")}`);
    if (data.errors && data.errors.length) {
      showToast(`一部取得失敗: ${data.errors.map((e) => e.code).join(", ")}`);
    }
  } catch (err) {
    showToast(`通信エラー: ${err}`);
  } finally {
    btn.disabled = false;
    btn.textContent = origTxt;
  }
}

async function addWatchlist() {
  const input = el("watchlistInput");
  const raw = input.value.trim();
  if (!raw) return;
  const res = await fetch("/api/watchlist", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tickers: raw }),
  });
  const data = await res.json();
  state.watchlist = data.watchlist || [];
  renderWatchlistChips();
  input.value = "";
  if (data.added && data.added.length) {
    showToast(`${data.added.length}銘柄を追加しました。スキャンで実データを取得できます。`);
  }
  if (data.invalid && data.invalid.length) {
    showToast(`形式エラー: ${data.invalid.join(", ")}（4桁の証券コードを入力）`);
  }
  await runScreen();
}

async function removeWatchlist(code) {
  const res = await fetch(`/api/watchlist?code=${encodeURIComponent(code)}`, { method: "DELETE" });
  const data = await res.json();
  state.watchlist = data.watchlist || [];
  renderWatchlistChips();
  await runScreen();
}

async function syncJpxList() {
  const btn = el("btnSyncJpx");
  btn.disabled = true;
  btn.textContent = "同期中...";
  try {
    const res = await fetch("/api/jpx/sync", { method: "POST" });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      showToast(`JPX取得失敗: ${data.error || "接続を確認してください"}`);
      return;
    }
    state.jpx = data.jpx || {};
    state.groups = data.groups || state.groups;
    state.sectors = data.sectors || state.sectors;
    populateUniverseDropdowns();
    showToast(`JPX公式一覧を同期しました（プライム ${state.jpx.counts?.tse_prime?.toLocaleString()}社 / 全上場 ${state.jpx.counts?.tse_all?.toLocaleString()}社）`);
    await runScreen();
  } catch (err) {
    showToast(`JPX取得エラー: ${err}`);
  } finally {
    btn.disabled = false;
    renderJpxStatus();
  }
}

async function runScreen(showSkeleton = false) {
  if (showSkeleton) setSkeletonLoading(true);
  const params = readParamsFromUI();
  try {
    const res = await fetch("/api/screen", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        group_id: state.groupId,
        sector_filter: state.sectorFilter,
        include_watchlist: state.includeWatchlist,
        params,
      }),
    });
    const data = await res.json();
    state.results = data.results || [];
    state.summary = data.summary || {};
    state.cache = data.cache || {};
    state.coverage = data.coverage || {};
    state.isMarketWide = Boolean(data.is_market_wide);
    if (data.jpx) {
      state.jpx = data.jpx;
      renderJpxStatus();
    }
  } finally {
    setSkeletonLoading(false);
  }

  syncFavoritesWithLiveResults();
  renderHeaderStatus();
  renderCoverage();
  renderKPIs();
  renderCharts();
  renderResults();
}

function renderCoverage() {
  const cov = state.coverage || {};
  const total = cov.universe_total || 0;
  const cached = cov.cached_live_in_universe || 0;
  const unfetched = cov.unfetched_in_universe || 0;
  const pct = total > 0 ? Math.round((cached / total) * 100) : 0;
  el("coverageText").textContent = `対象 ${total.toLocaleString()}銘柄（取得済 ${cached.toLocaleString()} / 未取得 ${unfetched.toLocaleString()}）`;
  el("coveragePct").textContent = `${pct}%`;
  el("coverageFill").style.width = `${pct}%`;
}

function renderHeaderStatus() {
  const pill = el("cacheStatusPill");
  const banner = el("sampleNoticeBanner");
  const cov = state.coverage || {};
  const total = cov.universe_total || 0;
  const cached = cov.cached_live_in_universe || 0;
  const unfetched = cov.unfetched_in_universe || 0;
  const isScanning = Boolean(state.fetchJobId || state.autoScanNextTimer);

  updateScanToggleButtons();

  if (cached === 0) {
    pill.className = isScanning ? "status-pill status-live" : "status-pill status-sample";
    pill.textContent = isScanning ? `取得済 0 / ${total.toLocaleString()}` : `未スキャン (${total.toLocaleString()}社)`;
    el("noticeTitle").textContent = isScanning
      ? `起動時・完全自動スキャンをバックグラウンド実行中です...`
      : `選択中の対象（${total.toLocaleString()}銘柄）は一時停止中です。`;
    el("noticeSub").textContent = isScanning
      ? "取得完了した銘柄から自動でリアルタイム表示されます（完了まで連続自動取得）。"
      : "「再開」を押すと未取得銘柄の自動スキャンを再開します。";
    el("btnBannerFetch").textContent = "▶ 再開";
    el("btnBannerFetch").classList.toggle("hidden", isScanning);
    banner.classList.remove("hidden");
  } else if (unfetched > 0) {
    pill.className = "status-pill status-live";
    pill.textContent = `取得済 ${cached.toLocaleString()} / ${total.toLocaleString()}`;
    if (isScanning) {
      banner.classList.add("hidden");
    } else {
      el("noticeTitle").textContent = `${cached.toLocaleString()} / ${total.toLocaleString()} 銘柄を取得済（未取得残り ${unfetched.toLocaleString()}社）`;
      el("noticeSub").textContent = "自動スキャンは一時停止中です。「再開」を押すと未取得分から全銘柄完了まで自動取得します。";
      el("btnBannerFetch").textContent = "▶ 再開";
      el("btnBannerFetch").classList.remove("hidden");
      banner.classList.remove("hidden");
    }
  } else {
    pill.className = "status-pill status-live";
    pill.textContent = `取得済 ${cached.toLocaleString()} / ${total.toLocaleString()}`;
    banner.classList.add("hidden");
  }
}

function updateScanToggleButtons() {
  const cov = state.coverage || {};
  const unfetched = cov.unfetched_in_universe || 0;
  const isRunning = Boolean(state.fetchJobId || state.autoScanNextTimer);

  const dBtn = el("btnFetchLive");
  const dDot = el("desktopScanDot");
  const dLbl = el("desktopScanLabel");

  const mBtn = el("btnMobileScan");
  const mIcon = el("mobileScanIcon");
  const mLbl = el("mobileScanLabel");
  const mSub = el("mobileScanSub");

  if (isRunning) {
    dBtn.disabled = false;
    dBtn.classList.add("btn-scanning");
    dDot.classList.remove("hidden");
    dLbl.textContent = state.autoScanNextTimer && !state.fetchJobId
      ? "自動スキャン中（次バッチ待機・タップで停止）"
      : "自動スキャン中（タップで停止）";

    mBtn.classList.add("btn-scanning");
    mIcon.innerHTML = `<span class="scan-dot"></span>`;
    mLbl.textContent = "自動スキャン中";
    mSub.textContent = "タップで停止";
  } else if (unfetched > 0) {
    dBtn.disabled = false;
    dBtn.classList.remove("btn-scanning");
    dDot.classList.add("hidden");
    dLbl.textContent = "▶ 再開（続きから自動取得）";

    mBtn.classList.remove("btn-scanning");
    mIcon.textContent = "▶";
    mLbl.textContent = "再開";
    mSub.textContent = `残${unfetched}社`;
  } else {
    dBtn.disabled = false;
    dBtn.classList.remove("btn-scanning");
    dDot.classList.add("hidden");
    dLbl.textContent = "✓ 全取得済（再スキャン）";

    mBtn.classList.remove("btn-scanning");
    mIcon.textContent = "✓";
    mLbl.textContent = "全取得済";
    mSub.textContent = "タップで再更新";
  }
}

function handleScanToggleClick() {
  if (state.fetchJobId || state.autoScanNextTimer) {
    pauseAutoScan();
  } else {
    const unfetched = state.coverage?.unfetched_in_universe || 0;
    if (unfetched === 0 && (state.coverage?.universe_total || 0) > 0) {
      state.autoScanEnabled = true;
      startLiveFetch(null, true, false);
    } else {
      resumeAutoScan();
    }
  }
}

function maybeStartContinuousAutoScan(isAutoLaunch = true) {
  if (!state.autoScanEnabled) {
    updateScanToggleButtons();
    return;
  }
  const unfetched = state.coverage?.unfetched_in_universe || 0;
  const total = state.coverage?.universe_total || 0;
  const latestTs = state.cache?.latest_ts ? Number(state.cache.latest_ts) : 0;
  const ttlDays = parseFloat(el("cacheTtlSelect").value) || 7;
  const cacheAgeDays = latestTs > 0 ? (Date.now() / 1000 - latestTs) / 86400 : 9999;

  if (total > 0 && (unfetched > 0 || cacheAgeDays >= ttlDays)) {
    startLiveFetch(null, false, isAutoLaunch);
  } else {
    updateScanToggleButtons();
  }
}

function resumeAutoScan() {
  state.autoScanEnabled = true;
  clearTimeout(state.autoScanNextTimer);
  state.autoScanNextTimer = null;
  updateScanToggleButtons();
  startLiveFetch(null, false, false);
}

async function pauseAutoScan() {
  state.autoScanEnabled = false;
  clearTimeout(state.autoScanNextTimer);
  state.autoScanNextTimer = null;
  if (state.fetchJobId) {
    el("btnStopFetch").disabled = true;
    await fetch(`/api/fetch/stop/${state.fetchJobId}`, { method: "POST" });
  }
  updateScanToggleButtons();
  renderHeaderStatus();
  showToast("自動スキャンを一時停止しました（取得済みはすべて保存済。「再開」で続きから取得できます）");
}

function renderKPIs() {
  const s = state.summary || {};
  el("kpiPassed").textContent = `${s.undervalued_count ?? 0} 銘柄`;
  el("kpiPassedSub").textContent = `取得済 ${s.total_count ?? 0} 銘柄中（5年非減配: ${s.no_cut_5y_count ?? 0}）`;
  el("kpiAvgMos").textContent = fmtPct(s.avg_margin_of_safety, 1, true);
  el("kpiAvgOpMargin").textContent = fmtPct(s.avg_op_margin, 1);
  el("kpiAvgEquity").textContent = fmtPct(s.avg_equity_ratio, 1);
  el("kpiAvgYield").textContent = fmtPct(s.avg_dividend_yield, 2);
  el("kpiAvgGSub").textContent = `配当性向 ${fmtPct(s.avg_payout_ratio, 1)} / g ${fmtPct(s.avg_g_used, 2)}`;

  el("tabUndervalued").textContent = `割安 (${s.undervalued_count ?? 0})`;
  el("tabNotable").textContent = `注目 (${s.notable_count ?? 0})`;
  el("tabAll").textContent = `全取得済 (${s.total_count ?? 0})`;
}

function formatEta(seconds) {
  if (!seconds || seconds <= 0) return "";
  if (seconds < 60) return `残り約 ${seconds}秒`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `残り約 ${m}分${s > 0 ? `${s}秒` : ""}`;
}

async function startLiveFetch(explicitCodes = null, forceOverride = null, isAutoLaunch = false) {
  clearTimeout(state.autoScanNextTimer);
  state.autoScanNextTimer = null;

  const forceRefresh = forceOverride !== null ? forceOverride : el("forceRefreshCheck").checked;
  const delaySec = parseFloat(el("delaySecSelect").value) || 0.9;
  const concurrency = parseInt(el("concurrencySelect").value, 10) || 2;
  const batchLimit = explicitCodes ? 0 : parseInt(el("batchLimitSelect").value, 10) || 50;
  const cacheTtlDays = parseFloat(el("cacheTtlSelect").value) || 7;

  const payload = {
    group_id: state.groupId,
    sector_filter: state.sectorFilter,
    include_watchlist: state.includeWatchlist,
    force_refresh: forceRefresh,
    delay_sec: delaySec,
    concurrency,
    batch_limit: batchLimit,
    cache_ttl_days: cacheTtlDays,
  };
  if (explicitCodes) payload.codes = explicitCodes;

  if (!state.results.length) {
    setSkeletonLoading(true);
  }

  try {
    const res = await fetch("/api/fetch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const job = await res.json();
    if (!res.ok) {
      setSkeletonLoading(false);
      updateScanToggleButtons();
      if (!isAutoLaunch) showToast(job.error || "スキャン開始に失敗しました");
      return;
    }

    if (job.done && job.total === 0) {
      setSkeletonLoading(false);
      updateScanToggleButtons();
      if (!isAutoLaunch) {
        showToast(`全${job.skipped_cached.toLocaleString()}銘柄がキャッシュ有効期間内です。`);
      }
      await runScreen();
      return;
    }

    attachFetchPoller(job, Boolean(explicitCodes));
  } catch (err) {
    setSkeletonLoading(false);
    updateScanToggleButtons();
    if (!isAutoLaunch) showToast(`通信エラー: ${err}`);
  }
}

async function refreshPassedStocks() {
  const targetCodes = state.results.filter((r) => r.is_undervalued).map((r) => r.code);
  if (!targetCodes.length) {
    showToast("現在割安判定の銘柄がありません。");
    return;
  }
  showToast(`割安 ${targetCodes.length}銘柄を最新データへ更新します...`);
  await startLiveFetch(targetCodes, true, false);
}

function attachFetchPoller(job, isExplicitRefresh = false) {
  state.fetchJobId = job.job_id;
  el("btnStopFetch").disabled = false;
  el("fetchProgressBar").classList.remove("hidden");
  updateFetchBanner(job);
  updateScanToggleButtons();

  let lastCompleted = -1;
  clearInterval(state.fetchPollTimer);
  state.fetchPollTimer = setInterval(async () => {
    const sRes = await fetch(`/api/fetch/status/${state.fetchJobId}`);
    if (!sRes.ok) return;
    const status = await sRes.json();
    updateFetchBanner(status);
    if (status.completed > lastCompleted && (status.completed - lastCompleted >= 2 || status.done)) {
      lastCompleted = status.completed;
      await runScreen();
    }
    if (status.done) {
      clearInterval(state.fetchPollTimer);
      state.fetchJobId = null;
      el("btnStopFetch").disabled = true;
      await runScreen();

      // Continuous auto-chaining: automatically fetch next batch after a polite 3.5s pause until 100% done!
      const moreUnfetched = (status.remaining_after_batch || 0) > 0 || (state.coverage?.unfetched_in_universe || 0) > 0;
      const shouldChainNext =
        !isExplicitRefresh &&
        state.autoScanEnabled &&
        !status.paused &&
        !status.stopped_by_user &&
        moreUnfetched;

      if (shouldChainNext) {
        el("fetchProgressTitle").textContent = `バッチ完了（次バッチを 3.5秒後に自動開始します...）`;
        updateScanToggleButtons();
        state.autoScanNextTimer = setTimeout(() => {
          state.autoScanNextTimer = null;
          if (state.autoScanEnabled) {
            startLiveFetch(null, false, true);
          } else {
            updateScanToggleButtons();
          }
        }, 3500);
      } else {
        if (status.paused) {
          state.autoScanEnabled = false;
        }
        updateScanToggleButtons();
        renderHeaderStatus();
        setTimeout(() => {
          if (!state.fetchJobId && !state.autoScanNextTimer) {
            el("fetchProgressBar").classList.add("hidden");
          }
        }, 3500);
        if (!moreUnfetched && !status.paused) {
          showToast(`全銘柄の自動スキャンが完了しました（取得済 ${(state.coverage?.cached_live_in_universe || 0).toLocaleString()}社）`);
        }
      }
    }
  }, 1000);
}

function updateFetchBanner(job) {
  const pct = job.total > 0 ? Math.round((job.completed / job.total) * 100) : 100;
  el("fetchProgressFill").style.width = `${pct}%`;
  el("fetchProgressTitle").textContent = job.status_message || `取得中 (${job.completed}/${job.total})`;
  const eta = formatEta(job.eta_seconds);
  const rlNote = job.rate_limit_hits > 0 ? ` | 制限回避:${job.rate_limit_hits}回` : "";
  const remNote = job.remaining_after_batch > 0 ? ` | 残:${job.remaining_after_batch}社` : "";
  el("fetchProgressDetail").textContent =
    `${job.completed}/${job.total} (${pct}%) | 成功 ${job.succeeded} / 失敗 ${job.failed} ${eta ? `| ${eta}` : ""}${rlNote}${remNote}`;
}

async function exportCsv() {
  const params = readParamsFromUI();
  const passedOnly = state.filterTab === "undervalued";
  const res = await fetch("/api/export/csv", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      group_id: state.groupId,
      sector_filter: state.sectorFilter,
      include_watchlist: state.includeWatchlist,
      passed_only: passedOnly,
      params,
    }),
  });
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = passedOnly ? "gordon_undervalued_jp.csv" : "gordon_all_jp.csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  showToast("CSVをダウンロードしました（Excel対応 UTF-8 BOM）");
}

function getFilteredAndSortedResults() {
  if (state.filterTab === "favorites") {
    let favRows = Object.values(state.favorites || {});
    if (state.searchQuery) {
      const q = state.searchQuery;
      favRows = favRows.filter(
        (r) =>
          (r.short_code || "").toLowerCase().includes(q) ||
          (r.name || "").toLowerCase().includes(q) ||
          (r.sector || "").toLowerCase().includes(q)
      );
    }
    const key = state.sortKey;
    const dir = state.sortDir === "asc" ? 1 : -1;
    favRows.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      if (typeof va === "string") return va.localeCompare(vb, "ja") * dir;
      return (va - vb) * dir;
    });
    return favRows;
  }

  let rows = state.results.slice();
  const excludeChina = el("excludeChinaRisk").checked;
  const req5y = el("require5yNonCut").checked;
  const reqLowVol = el("requireLowVol22").checked;
  const exHighPayout = el("excludeHighPayout70").checked;
  const exSmallCap = el("excludeSmallCap100").checked;

  // Apply top-bar display filters cleanly across tabs
  if (excludeChina) rows = rows.filter((r) => !r.china_risk);
  if (req5y) rows = rows.filter((r) => r.no_cut_5y);
  if (reqLowVol) rows = rows.filter((r) => r.annual_volatility === null || r.annual_volatility <= 0.22);
  if (exHighPayout) rows = rows.filter((r) => !r.high_payout_risk);
  if (exSmallCap) rows = rows.filter((r) => !r.small_cap_risk);

  if (state.filterTab === "undervalued") {
    rows = rows.filter((r) => r.is_undervalued);
  } else if (state.filterTab === "notable") {
    const notables = rows.filter((r) => r.is_notable);
    rows = notables.length ? notables : rows.slice().sort((a, b) => (b.score || 0) - (a.score || 0)).slice(0, 20);
  }

  if (state.searchQuery) {
    const q = state.searchQuery;
    rows = rows.filter(
      (r) =>
        r.short_code.toLowerCase().includes(q) ||
        r.name.toLowerCase().includes(q) ||
        r.sector.toLowerCase().includes(q)
    );
  }

  const key = state.filterTab === "notable" && state.sortKey === "margin_of_safety" ? "score" : state.sortKey;
  const dir = state.sortDir === "asc" ? 1 : -1;
  rows.sort((a, b) => {
    const va = a[key];
    const vb = b[key];
    if (va === null || va === undefined) return 1;
    if (vb === null || vb === undefined) return -1;
    if (typeof va === "string") return va.localeCompare(vb, "ja") * dir;
    return (va - vb) * dir;
  });
  return rows;
}

function renderResults() {
  const tbody = el("resultsTbody");
  const cards = el("mobileCardList");
  const empty = el("emptyState");
  const emptyText = el("emptyStateText");
  const emptyBtn = el("btnEmptyScan");
  const emptyNotableBtn = el("btnEmptyNotable");
  const loadMoreWrap = el("loadMoreWrap");
  const allRows = getFilteredAndSortedResults();

  document.querySelectorAll("#resultsTable th[data-sort]").forEach((th) => {
    th.classList.remove("sorted-asc", "sorted-desc");
    if (th.dataset.sort === state.sortKey) {
      th.classList.add(state.sortDir === "asc" ? "sorted-asc" : "sorted-desc");
    }
  });

  const favPanel = el("favDirectAddPanel");
  if (favPanel) {
    favPanel.classList.toggle("hidden", state.filterTab !== "favorites");
  }

  tbody.innerHTML = "";
  cards.innerHTML = "";

  if (!allRows.length) {
    loadMoreWrap.classList.add("hidden");
    empty.classList.remove("hidden");
    emptyNotableBtn.classList.add("hidden");
    if (state.filterTab === "favorites") {
      emptyText.textContent = "お気に入り銘柄はまだありません。気になる銘柄の「☆」をタップするとこの端末に永続保存されます。";
      emptyBtn.classList.add("hidden");
    } else if ((state.coverage?.cached_live_in_universe || 0) === 0) {
      emptyText.textContent = state.fetchJobId
        ? "初回スキャンを自動実行しています。主力・高流動性銘柄から順に表示されます..."
        : "まだ実データが取得されていません。下のボタンからYahoo Financeの実データスキャンを開始してください。";
      emptyBtn.classList.toggle("hidden", Boolean(state.fetchJobId));
    } else {
      emptyText.textContent =
        "現在の条件に一致する割安銘柄がありません。「注目（スコア上位）」または「全取得済」タブで候補を確認するか、条件を調整してください。";
      emptyBtn.classList.add("hidden");
      if (state.filterTab === "undervalued" && state.results.length > 0) {
        emptyNotableBtn.classList.remove("hidden");
      }
    }
    return;
  }

  empty.classList.add("hidden");

  const rows = allRows.slice(0, state.visibleLimit);
  if (allRows.length > rows.length) {
    loadMoreWrap.classList.remove("hidden");
    el("btnLoadMore").textContent = `さらに表示（表示中 ${rows.length} / 全 ${allRows.length.toLocaleString()}件）`;
  } else {
    loadMoreWrap.classList.add("hidden");
  }

  const params = readParamsFromUI();

  for (const r of rows) {
    const mosCls = r.margin_of_safety !== null && r.margin_of_safety > 0 ? "val-pos" : "val-neg";
    const eqCls =
      r.equity_ratio === null
        ? ""
        : r.equity_ratio >= params.min_equity_ratio
          ? "val-pos"
          : r.equity_exempted
            ? "val-warn"
            : "val-neg";
    const payoutCls =
      r.payout_ratio === null
        ? ""
        : params.enable_payout_limit && r.payout_ratio > params.max_payout_ratio
          ? "val-neg"
          : "";
    const ocfCls = r.ocf_oku !== null && r.ocf_oku > 0 ? "val-pos" : r.ocf_oku !== null ? "val-neg" : "";

    const gCapHtml = r.g_growth_bonus_applied
      ? `<span class="bonus-tag" title="${escapeHtml(r.g_cap_reason || "")}">増配優遇</span>`
      : r.g_capped
        ? `<span class="cap-tag" title="${escapeHtml(r.g_cap_reason || "")}">上限</span>`
        : "";
    const gRawSub = r.g_raw !== null ? `<span class="sub-tag">トレンド ${fmtPct(r.g_raw, 1)}</span>` : "";
    const opMetricSub =
      r.op_metric_label !== "営業利益"
        ? `<span class="sub-tag">${escapeHtml(r.op_metric_label)}</span>`
        : `<span class="sub-tag">${r.consecutive_profitable_years}/${r.total_financial_years || "-"}期黒字</span>`;
    const eqSub = r.equity_exempted ? `<span class="sub-tag">金融免除</span>` : "";
    const ocfSub =
      r.total_ocf_years > 0
        ? `<span class="sub-tag">${r.consecutive_positive_ocf_years}/${r.total_ocf_years}期+</span>`
        : "";

    const chinaBadge = r.china_risk
      ? `<span class="badge-china" title="${escapeHtml(r.china_risk_reason || "外需・中国関連")}">外需・中国関連注意</span>`
      : "";
    const spikeBadge = r.single_year_div_spike
      ? `<span class="badge-spike" title="直近配当が前年比 ${fmtPct(r.single_year_div_spike_pct, 0, true)} 急増">単年急増注意</span>`
      : "";
    const highPayoutBadge = r.high_payout_risk
      ? `<span class="badge-highpayout" title="配当性向70%以上">高配当性向注意</span>`
      : "";
    const cut5yBadge = r.had_cut_5y
      ? `<span class="badge-spike" title="過去5年以内に減配実績あり">5年内減配あり</span>`
      : "";
    const smallCapBadge = r.small_cap_risk
      ? `<span class="badge-highpayout" title="時価総額100億円未満">超小型株注意</span>`
      : "";
    const lowEqBadge = r.low_equity_risk
      ? `<span class="badge-highpayout" title="自己資本比率35%未満">低自己資本比率注意</span>`
      : "";
    const roeWarnBadge = r.special_profit_low_roe_warn
      ? `<span class="badge-roe-warn" title="${escapeHtml((r.special_profit_low_roe_reasons || []).join(" / "))}">特益・低ROE注意</span>`
      : "";
    const jgbWarnBadge = r.weak_vs_jgb_warn
      ? `<span class="badge-jgb-warn" title="対10年国債 配当スプレッド +1.5%未満">国債対比で妙味薄い注意</span>`
      : "";
    const deficitBadge = r.yoichi_deficit
      ? `<span class="badge-highvol">赤字(算出対象外)</span>`
      : "";
    const volBadge = r.low_volatility
      ? `<span class="badge-lowvol" title="年率標準偏差 18%以下">低ボラ安定</span>`
      : r.high_volatility
        ? `<span class="badge-highvol" title="年率標準偏差 25%超">値動き荒い注意</span>`
        : "";
    const goodNonCutBadge = r.no_cut_5y ? `<span class="badge-good">5年非減配</span>` : "";
    const goodOcfBadge = r.ocf_positive ? `<span class="badge-good">営業CFプラス</span>` : "";

    const volCls = r.low_volatility ? "val-pos" : r.high_volatility ? "val-neg" : "";
    const favActive = isFavorite(r.code);
    const isYoichiMode = state.valuationMode === "yoichi";

    const yPriceStr = r.yoichi_deficit ? "赤字(対象外)" : fmtYen(r.yoichi_intrinsic_price);
    const yPerSub = r.yoichi_theoretical_per ? `理論PER ${r.yoichi_theoretical_per.toFixed(1)}倍` : "";
    const yMosCls = r.yoichi_margin_of_safety !== null && r.yoichi_margin_of_safety > 0 ? "val-pos" : "val-neg";
    const dMosCls = r.dividend_margin_of_safety !== null && r.dividend_margin_of_safety > 0 ? "val-pos" : "val-neg";

    const nonCutText = r.consecutive_non_cut_years > 0 ? `非減配 ${r.consecutive_non_cut_years}年` : "直近減配あり";
    const nonCutBadge =
      r.consecutive_non_cut_years >= 5
        ? `<span class="badge-noncut">${nonCutText}</span>`
        : `<span class="sub-tag">${nonCutText}</span>`;
    const googleUrl = chinaGoogleSearchUrl(r.name);

    const allBadgesHtml = [
      r.is_undervalued ? `<span class="badge-pass">✓ 割安</span>` : r.is_notable ? `<span class="badge-notable">★ 注目</span>` : `<span class="badge-fail">対象外</span>`,
      deficitBadge,
      volBadge,
      goodNonCutBadge,
      goodOcfBadge,
      roeWarnBadge,
      jgbWarnBadge,
      highPayoutBadge,
      cut5yBadge,
      lowEqBadge,
      smallCapBadge,
      chinaBadge,
      spikeBadge,
    ]
      .filter(Boolean)
      .join("");

    // 1) Desktop Table Row (Dual-model side-by-side)
    const tr = document.createElement("tr");
    if (r.is_undervalued) tr.className = "row-pass";
    tr.innerHTML = `
      <td><button type="button" class="btn-star${favActive ? " is-fav" : ""}" data-fav-btn title="お気に入り登録">${favActive ? "★" : "☆"}</button></td>
      <td><span class="code-badge">${escapeHtml(r.short_code)}</span></td>
      <td>
        <div class="stock-name-cell">
          <a class="stock-name-link" href="${googleUrl}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()" title="Googleで「${escapeHtml(r.name)} 中国 売上比率」を検索">${escapeHtml(r.name)} <span class="ext-arrow">↗</span></a>
          <span class="stock-sector">${escapeHtml(r.sector)}</span>
        </div>
      </td>
      <td class="num">${fmtYen(r.current_price)}</td>
      <td class="num"><strong>${yPriceStr}</strong><span class="sub-tag">${yPerSub}${r.yoichi_margin_of_safety !== null ? ` (${fmtPct(r.yoichi_margin_of_safety, 0, true)})` : ""}</span></td>
      <td class="num"><strong>${fmtYen(r.dividend_intrinsic_price)}</strong><span class="sub-tag">${r.dividend_margin_of_safety !== null ? fmtPct(r.dividend_margin_of_safety, 0, true) : "—"}${r.d0_stabilized ? " 補正" : ""}</span></td>
      <td class="num ${mosCls}">${fmtPct(r.margin_of_safety, 1, true)}<span class="sub-tag">上昇 ${fmtPct(r.upside_pct, 0, true)}</span></td>
      <td class="num ${volCls}">${fmtPct(r.annual_volatility, 1)}</td>
      <td class="num">${fmtPct(r.dividend_yield, 2)}<span class="sub-tag">対国債 ${fmtPct(r.div_spread_jgb, 2, true)}</span></td>
      <td class="num">${nonCutBadge}<span class="div-trend-str">${escapeHtml(r.div_trend_5y_str || "—")}</span></td>
      <td class="num">${fmtPct(r.op_margin, 1)}</td>
      <td class="num ${eqCls}">${fmtPct(r.equity_ratio, 1)}${eqSub}</td>
      <td class="num ${payoutCls}">${fmtPct(r.payout_ratio, 1)}</td>
      <td class="num ${ocfCls}">${fmtOku(r.ocf_oku)}${ocfSub}</td>
      <td class="num">
        <div class="score-bar-wrap">
          <span>${r.score.toFixed(0)}</span>
          <div class="score-bar"><div class="score-bar-fill" style="width:${Math.min(100, r.score)}%"></div></div>
        </div>
      </td>
      <td><div class="badge-row">${allBadgesHtml}</div></td>
    `;
    tr.querySelector("[data-fav-btn]").addEventListener("click", (ev) => toggleFavorite(r, ev));
    tr.addEventListener("click", () => openDrawer(r));
    tbody.appendChild(tr);

    // 2) Mobile Stock Card (Dual-model side-by-side + all badges, zero auto-exclusion)
    const card = document.createElement("article");
    card.className = `stock-card${r.is_undervalued ? " card-pass" : ""}`;
    const cardBadgesHtml = [
      deficitBadge,
      volBadge,
      goodNonCutBadge,
      goodOcfBadge,
      roeWarnBadge,
      jgbWarnBadge,
      highPayoutBadge,
      cut5yBadge,
      lowEqBadge,
      smallCapBadge,
      chinaBadge,
      spikeBadge,
    ]
      .filter(Boolean)
      .join("");
    card.innerHTML = `
      <div class="sc-top">
        <div class="sc-title-block">
          <div class="sc-code-row">
            <span class="code-badge">${escapeHtml(r.short_code)}</span>
            <span class="stock-sector">${escapeHtml(r.sector)}</span>
          </div>
          <div class="sc-name">
            <a class="stock-name-link" href="${googleUrl}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()" title="Googleで中国売上比率を検索">${escapeHtml(r.name)} <span class="ext-arrow">↗</span></a>
          </div>
        </div>
        <div class="sc-badges">
          <div class="sc-badges-top-row">
            <span class="sc-score-pill">スコア ${r.score.toFixed(0)}</span>
            <button type="button" class="btn-star${favActive ? " is-fav" : ""}" data-fav-btn aria-label="お気に入り">${favActive ? "★" : "☆"}</button>
          </div>
          ${r.is_undervalued ? `<span class="badge-pass">✓ 割安</span>` : r.is_notable ? `<span class="badge-notable">★ 注目</span>` : `<span class="badge-fail">対象外</span>`}
        </div>
      </div>

      ${cardBadgesHtml ? `<div class="sc-warn-row">${cardBadgesHtml}</div>` : ""}

      <div class="sc-val-strip">
        <div class="sc-prices">
          <span class="sc-price-label">現在株価（配当利回り ${fmtPct(r.dividend_yield, 2)} / 対国債 ${fmtPct(r.div_spread_jgb, 2, true)}）</span>
          <span class="sc-price-main">${fmtYen(r.current_price)}</span>
        </div>
        <div class="sc-gap-box">
          <div class="sc-gap-val ${mosCls}">${fmtPct(r.margin_of_safety, 1, true)}</div>
          <div class="sc-gap-sub">${isYoichiMode ? "利益モデル割安度" : "配当モデル割安度"}</div>
        </div>
      </div>

      <div class="sc-dual-grid">
        <div class="sc-model-box${isYoichiMode ? " model-primary" : ""}">
          <div class="sc-model-label">🎓 利益モデル P*（${yPerSub || "—"}）</div>
          <div class="sc-model-price">${yPriceStr}</div>
          <div class="sc-model-sub ${yMosCls}">割安度 ${fmtPct(r.yoichi_margin_of_safety, 1, true)}</div>
        </div>
        <div class="sc-model-box${!isYoichiMode ? " model-primary" : ""}">
          <div class="sc-model-label">💰 配当モデル P*（g=${fmtPct(r.g_used, 1)}）</div>
          <div class="sc-model-price">${fmtYen(r.dividend_intrinsic_price)}</div>
          <div class="sc-model-sub ${dMosCls}">割安度 ${fmtPct(r.dividend_margin_of_safety, 1, true)}</div>
        </div>
      </div>

      <div class="sc-metrics-3">
        <div class="sc-m-box">
          <div class="sc-m-label">自己資本比率</div>
          <div class="sc-m-val ${eqCls}">${fmtPct(r.equity_ratio, 1)}</div>
          <div class="sc-m-sub">${r.low_equity_risk ? "35%未満注意" : "財務安全性"}</div>
        </div>
        <div class="sc-m-box">
          <div class="sc-m-label">配当性向</div>
          <div class="sc-m-val ${payoutCls}">${fmtPct(r.payout_ratio, 1)}</div>
          <div class="sc-m-sub">営業利益率 ${fmtPct(r.op_margin, 1)}</div>
        </div>
        <div class="sc-m-box">
          <div class="sc-m-label">営業CF</div>
          <div class="sc-m-val ${ocfCls}">${fmtOku(r.ocf_oku)}</div>
          <div class="sc-m-sub">${r.total_ocf_years ? `${r.consecutive_positive_ocf_years}/${r.total_ocf_years}期+` : "—"}</div>
        </div>
      </div>

      <div class="sc-div-strip">
        <span><strong>標準偏差(年率): <span class="${volCls}">${fmtPct(r.annual_volatility, 1)}</span></strong></span>
        <span class="div-trend-str">${nonCutText}・${escapeHtml(r.div_trend_5y_str || "—")}</span>
      </div>

      <div class="sc-footer">
        <span>時価総額 ${fmtOku(r.market_cap_oku)} ・ 益利回り対国債 ${fmtPct(r.earnings_spread_jgb, 2, true)}</span>
        <span>詳細を見る ›</span>
      </div>
    `;
    card.querySelector("[data-fav-btn]").addEventListener("click", (ev) => toggleFavorite(r, ev));
    card.addEventListener("click", () => openDrawer(r));
    cards.appendChild(card);
  }
}

/* Interactive SVG Charts */
function renderCharts() {
  const container = el("chartContainer");
  el("chartLegend").style.display = state.chartTab === "scatter" ? "flex" : "none";
  if (state.chartTab === "scatter") {
    renderScatterChart(container);
  } else {
    renderValuationBarChart(container);
  }
}

function renderScatterChart(container) {
  const params = readParamsFromUI();
  let source = state.results;
  if (el("excludeChinaRisk").checked) source = source.filter((r) => !r.china_risk);
  if (el("require5yNonCut").checked) source = source.filter((r) => r.no_cut_5y);
  if (el("requireLowVol22").checked) source = source.filter((r) => r.annual_volatility === null || r.annual_volatility <= 0.22);
  if (el("excludeHighPayout70").checked) source = source.filter((r) => !r.high_payout_risk);
  if (el("excludeSmallCap100").checked) source = source.filter((r) => !r.small_cap_risk);

  const points = source.filter(
    (r) => r.op_margin !== null && r.margin_of_safety !== null && r.margin_of_safety > -1.5 && r.margin_of_safety < 1.2
  );

  if (!points.length) {
    container.innerHTML = `<div class="empty-state"><p>実データをスキャンすると「割安度 × 営業利益率」の分布が表示されます</p></div>`;
    return;
  }

  const isNarrow = window.innerWidth <= 768;
  const W = isNarrow ? 520 : 900;
  const H = isNarrow ? 270 : 285;
  const pad = { top: 20, right: 20, bottom: 40, left: 52 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const xVals = points.map((p) => p.op_margin * 100);
  const yVals = points.map((p) => p.margin_of_safety * 100);
  const xMin = Math.min(0, Math.floor(Math.min(...xVals) / 5) * 5);
  const xMax = Math.max(25, Math.ceil(Math.max(...xVals, params.min_operating_margin * 100 + 5) / 5) * 5);
  const yMin = Math.min(-30, Math.floor(Math.min(...yVals) / 10) * 10);
  const yMax = Math.max(40, Math.ceil(Math.max(...yVals, params.min_margin_of_safety * 100 + 10) / 10) * 10);

  const sx = (x) => pad.left + ((x - xMin) / (xMax - xMin || 1)) * plotW;
  const sy = (y) => pad.top + plotH - ((y - yMin) / (yMax - yMin || 1)) * plotH;

  const threshX = sx(params.min_operating_margin * 100);
  const threshY = sy(params.min_margin_of_safety * 100);

  let gridSvg = "";
  for (let i = 0; i <= 5; i++) {
    const xv = xMin + ((xMax - xMin) * i) / 5;
    const gx = sx(xv);
    gridSvg += `<line x1="${gx}" y1="${pad.top}" x2="${gx}" y2="${pad.top + plotH}" stroke="#e2e8e4" stroke-width="1"/>`;
    gridSvg += `<text x="${gx}" y="${H - 20}" text-anchor="middle" font-size="11" fill="#64748b">${xv.toFixed(0)}%</text>`;
  }
  for (let i = 0; i <= 4; i++) {
    const yv = yMin + ((yMax - yMin) * i) / 4;
    const gy = sy(yv);
    gridSvg += `<line x1="${pad.left}" y1="${gy}" x2="${pad.left + plotW}" y2="${gy}" stroke="#e2e8e4" stroke-width="1"/>`;
    gridSvg += `<text x="${pad.left - 7}" y="${gy + 4}" text-anchor="end" font-size="11" fill="#64748b">${yv.toFixed(0)}%</text>`;
  }

  const qx = Math.max(pad.left, Math.min(pad.left + plotW, threshX));
  const qy = Math.max(pad.top, Math.min(pad.top + plotH, threshY));
  const quadSvg = `
    <rect x="${qx}" y="${pad.top}" width="${Math.max(0, pad.left + plotW - qx)}" height="${Math.max(0, qy - pad.top)}" fill="rgba(15, 81, 50, 0.07)"/>
    <line x1="${qx}" y1="${pad.top}" x2="${qx}" y2="${pad.top + plotH}" stroke="#0f5132" stroke-dasharray="4 4" stroke-width="1.3"/>
    <line x1="${pad.left}" y1="${qy}" x2="${pad.left + plotW}" y2="${qy}" stroke="#0f5132" stroke-dasharray="4 4" stroke-width="1.3"/>
    <text x="${pad.left + plotW - 6}" y="${pad.top + 14}" text-anchor="end" font-size="11" font-weight="700" fill="#0f5132">★ 割安 × 高収益</text>
  `;

  let dotsSvg = "";
  let labeledPassCount = 0;
  for (const p of points) {
    const cx = sx(p.op_margin * 100);
    const cy = sy(p.margin_of_safety * 100);
    const rSize = p.op_income_oku ? Math.max(4.5, Math.min(11.5, 4.0 + Math.log10(Math.max(10, p.op_income_oku)) * 1.9)) : 5.5;
    let color = "#94a3b8";
    if (p.is_undervalued) color = "#0f5132";
    else if (p.is_notable) color = "#d4af37";
    else if (p.passes_op && p.passes_health) color = "#2563eb";

    const showLabel = p.is_undervalued && labeledPassCount < (isNarrow ? 10 : 18);
    if (showLabel) labeledPassCount += 1;

    dotsSvg += `
      <g class="scatter-pt" data-code="${escapeHtml(p.code)}" style="cursor:pointer">
        <circle cx="${cx}" cy="${cy}" r="${rSize}" fill="${color}" fill-opacity="${p.is_undervalued ? 0.88 : 0.65}" stroke="#ffffff" stroke-width="1.2"/>
        ${showLabel ? `<text x="${cx}" y="${cy - rSize - 3}" text-anchor="middle" font-size="10" font-weight="700" fill="#0f172a">${escapeHtml(p.name.slice(0, 6))}</text>` : ""}
      </g>
    `;
  }

  container.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}">
      ${gridSvg}
      ${quadSvg}
      ${dotsSvg}
      <text x="${pad.left + plotW / 2}" y="${H - 4}" text-anchor="middle" font-size="11.5" font-weight="600" fill="#475569">営業利益率 (%)</text>
      <text x="14" y="${pad.top + plotH / 2}" text-anchor="middle" font-size="11.5" font-weight="600" fill="#475569" transform="rotate(-90 14 ${pad.top + plotH / 2})">割安度 (%)</text>
    </svg>
  `;

  const tooltip = el("chartTooltip");
  const byCode = Object.fromEntries(points.map((p) => [p.code, p]));
  container.querySelectorAll(".scatter-pt").forEach((node) => {
    const item = byCode[node.dataset.code];
    node.addEventListener("mouseenter", (e) => {
      tooltip.innerHTML = `
        <strong>${escapeHtml(item.short_code)} ${escapeHtml(item.name)}</strong><br/>
        現在値: ${fmtYen(item.current_price)} / 利益P*: ${item.yoichi_deficit ? "赤字(対象外)" : fmtYen(item.yoichi_intrinsic_price)} / 配当P*: ${fmtYen(item.dividend_intrinsic_price)}<br/>
        割安度: ${fmtPct(item.margin_of_safety, 1, true)} / 営業利益率: ${fmtPct(item.op_margin, 1)}<br/>
        対国債配当SP: ${fmtPct(item.div_spread_jgb, 2, true)} / 標準偏差: ${fmtPct(item.annual_volatility, 1)}<br/>
        5年配当: ${escapeHtml(item.div_trend_5y_str || "—")}
      `;
      tooltip.classList.remove("hidden");
      positionTooltip(e, tooltip, container);
    });
    node.addEventListener("mousemove", (e) => positionTooltip(e, tooltip, container));
    node.addEventListener("mouseleave", () => tooltip.classList.add("hidden"));
    node.addEventListener("click", () => openDrawer(item));
  });
}

function renderValuationBarChart(container) {
  let source = state.results;
  if (el("excludeChinaRisk").checked) source = source.filter((r) => !r.china_risk);
  if (el("require5yNonCut").checked) source = source.filter((r) => r.no_cut_5y);
  if (el("requireLowVol22").checked) source = source.filter((r) => r.annual_volatility === null || r.annual_volatility <= 0.22);
  if (el("excludeHighPayout70").checked) source = source.filter((r) => !r.high_payout_risk);
  if (el("excludeSmallCap100").checked) source = source.filter((r) => !r.small_cap_risk);

  let items = source.filter((r) => r.is_undervalued && r.intrinsic_price && r.current_price);
  if (!items.length) {
    items = source.filter((r) => r.intrinsic_price && r.current_price).slice(0, 10);
  } else {
    items = items.slice(0, 10);
  }
  if (!items.length) {
    container.innerHTML = `<div class="empty-state"><p>比較チャートを表示できる銘柄がありません</p></div>`;
    return;
  }

  const isNarrow = window.innerWidth <= 768;
  const W = isNarrow ? 500 : 900;
  const rowH = 28;
  const pad = { top: 14, right: isNarrow ? 76 : 155, bottom: 20, left: isNarrow ? 125 : 165 };
  const H = pad.top + pad.bottom + items.length * rowH;
  const plotW = W - pad.left - pad.right;

  const maxUpside = Math.max(30, ...items.map((x) => Math.max(0, (x.upside_pct || 0) * 100)));
  const sx = (v) => pad.left + (Math.max(0, v) / maxUpside) * plotW;

  let rowsSvg = "";
  items.forEach((item, idx) => {
    const y = pad.top + idx * rowH;
    const up = (item.upside_pct || 0) * 100;
    const bw = Math.max(3, sx(up) - pad.left);
    const barColor = item.is_undervalued ? "#0f5132" : "#2563eb";
    const rightTxt = isNarrow
      ? `+${up.toFixed(0)}%`
      : `+${up.toFixed(1)}% (${fmtYen(item.current_price)} → ${fmtYen(item.intrinsic_price)})`;
    rowsSvg += `
      <g class="bar-row" data-code="${escapeHtml(item.code)}" style="cursor:pointer">
        <text x="${pad.left - 8}" y="${y + 17}" text-anchor="end" font-size="11.5" font-weight="600" fill="#0f172a">${escapeHtml(item.short_code)} ${escapeHtml(item.name.slice(0, isNarrow ? 6 : 10))}</text>
        <rect x="${pad.left}" y="${y + 5}" width="${plotW}" height="16" rx="4" fill="#eef2ef"/>
        <rect x="${pad.left}" y="${y + 5}" width="${bw}" height="16" rx="4" fill="${barColor}"/>
        <text x="${pad.left + bw + 6}" y="${y + 17}" font-size="11.5" font-weight="700" fill="${barColor}">${rightTxt}</text>
      </g>
    `;
  });

  container.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${rowsSvg}</svg>`;

  const byCode = Object.fromEntries(items.map((p) => [p.code, p]));
  container.querySelectorAll(".bar-row").forEach((node) => {
    node.addEventListener("click", () => openDrawer(byCode[node.dataset.code]));
  });
}

function positionTooltip(e, tooltip, container) {
  const rect = container.getBoundingClientRect();
  let left = e.clientX - rect.left + 14;
  let top = e.clientY - rect.top - 10;
  if (left + 260 > rect.width) left = e.clientX - rect.left - 260;
  if (top < 0) top = 6;
  tooltip.style.left = `${left}px`;
  tooltip.style.top = `${top}px`;
}

/* Stock Detail Drawer / Mobile Bottom Sheet */
function updateDrawerFavButton(code) {
  const btn = el("btnDrawerFav");
  if (!btn) return;
  const fav = isFavorite(code);
  btn.textContent = fav ? "★ お気に入り済" : "☆ お気に入り";
  btn.classList.toggle("is-fav", fav);
}

function openDrawer(r) {
  state.drawerStock = r;
  updateDrawerFavButton(r.code);
  el("drawerCode").textContent = r.short_code;
  el("drawerSector").textContent = r.sector;
  el("drawerName").textContent = r.name;
  const srcBadge = el("drawerSourceBadge");
  srcBadge.textContent = `Yahoo Finance (${r.fetched_at || "LIVE"})`;
  srcBadge.className = "source-pill source-live";

  const mosCls = r.margin_of_safety !== null && r.margin_of_safety > 0 ? "val-pos" : "val-neg";
  const volCls = r.low_volatility ? "val-pos" : r.high_volatility ? "val-neg" : "";
  const googleUrl = chinaGoogleSearchUrl(r.name);
  const kabutanUrl = `https://kabutan.jp/stock/?code=${encodeURIComponent(r.short_code)}`;
  const yahooUrl = `https://finance.yahoo.co.jp/quote/${encodeURIComponent(r.short_code)}.T`;

  let checksHtml = r.is_undervalued
    ? `<div class="check-item check-ok">✓ 現在のモデル（${state.valuationMode === "yoichi" ? "洋一モード・利益還元式" : "従来・配当モデル"}）で理論株価が現在株価を上回っています。</div>`
    : `<div class="check-item check-ng">✕ 現在のモデルでは理論株価が現在株価以下です（別モデルとのギャップも下で比較できます）。</div>`;

  if (r.yoichi_deficit) {
    checksHtml += `<div class="check-item check-ng">⚠ 赤字（算出対象外）：EPSが0以下のため利益モデルの理論株価は算出対象外です。</div>`;
  }
  if (r.special_profit_low_roe_warn) {
    checksHtml += `<div class="check-item check-warn">⚠ 特益・低ROE注意（${escapeHtml((r.special_profit_low_roe_reasons || []).join(" / "))}）：一時的特益や低収益による割安の罠にご注意ください。</div>`;
  }
  if (r.weak_vs_jgb_warn) {
    checksHtml += `<div class="check-item check-warn">⚠ 国債対比で妙味薄い注意：対10年国債 配当スプレッド（${fmtPct(r.div_spread_jgb, 2, true)}）が +1.5% 未満です。</div>`;
  }
  if (r.low_volatility) {
    checksHtml += `<div class="check-item check-ok">★ 低ボラ安定（個別株年率標準偏差 ${fmtPct(r.annual_volatility, 1)} ≦ 18%）：直近1年の値動きが安定しています。</div>`;
  }
  if (r.high_volatility) {
    checksHtml += `<div class="check-item check-warn">⚠ 値動き荒い注意（個別株年率標準偏差 ${fmtPct(r.annual_volatility, 1)} ＞ 25%）：株価変動が大きめです。</div>`;
  }
  if (r.high_payout_risk) {
    checksHtml += `<div class="check-item check-warn">⚠ 高配当性向注意（配当性向 ${fmtPct(r.payout_ratio, 1)} ≧ 70%）：減配リスクに注意してください。</div>`;
  }
  if (r.low_equity_risk) {
    checksHtml += `<div class="check-item check-warn">⚠ 低自己資本比率注意（${fmtPct(r.equity_ratio, 1)} ＜ 35%）：財務レバレッジに注意してください。</div>`;
  }
  if (r.small_cap_risk) {
    checksHtml += `<div class="check-item check-warn">⚠ 超小型株注意（時価総額 ${fmtOku(r.market_cap_oku)} ＜ 100億円）：流動性リスクに注意してください。</div>`;
  }
  if (r.china_risk) {
    checksHtml += `<div class="check-item check-warn">⚠ 外需・中国関連注意（${escapeHtml(r.china_risk_reason || "外需業種")}）：中国景気・輸出規制の影響を確認してください。</div>`;
  }
  if (r.single_year_div_spike) {
    checksHtml += `<div class="check-item check-warn">⚠ 単年急増注意（直近配当 ${fmtPct(r.single_year_div_spike_pct, 0, true)}）：配当モデルでは基準配当をトレンド補正済みです。</div>`;
  }

  let sensHtml = `<p class="help-text">理論株価が算出できないため感応度表を表示できません。</p>`;
  if (r.sensitivity && r.sensitivity.rows && r.sensitivity.rows.length) {
    const gHeaders = r.sensitivity.g_values
      .map((g, i) => `<th${i === 2 ? ' style="color:#0f5132"' : ""}>g=${(g * 100).toFixed(2)}%</th>`)
      .join("");
    const bodyRows = r.sensitivity.rows
      .map((row, ri) => {
        const tds = row.cells
          .map((cell, ci) => {
            const active = ri === 2 && ci === 2 ? " sens-active" : "";
            if (cell.price === null) return `<td class="${active}">—</td>`;
            const cls = cell.mos !== null && cell.mos > 0 ? "sens-under" : "sens-over";
            return `<td class="${cls}${active}">¥${Math.round(cell.price).toLocaleString("ja-JP")}</td>`;
          })
          .join("");
        return `<tr><th${ri === 2 ? ' style="color:#0f5132"' : ""}>r=${(row.r * 100).toFixed(2)}%</th>${tds}</tr>`;
      })
      .join("");
    sensHtml = `
      <div class="sens-scroll">
        <table class="sens-table">
          <thead><tr><th>r ＼ g</th>${gHeaders}</tr></thead>
          <tbody>${bodyRows}</tbody>
        </table>
      </div>
      <p class="help-text">緑＝現在株価(${fmtYen(r.current_price)})より割安。深緑枠が現在の設定値です。</p>
    `;
  }

  const yPriceDetail = r.yoichi_deficit ? "赤字(対象外)" : fmtYen(r.yoichi_intrinsic_price);
  const yPerDetail = r.yoichi_theoretical_per ? `理論PER ${r.yoichi_theoretical_per.toFixed(1)}倍` : "—";

  el("drawerBody").innerHTML = `
    <div class="detail-grid">
      <div class="detail-stat">
        <div class="detail-stat-label">現在株価 P</div>
        <div class="detail-stat-val">${fmtYen(r.current_price)}</div>
      </div>
      <div class="detail-stat">
        <div class="detail-stat-label">🎓 利益モデル P*（${yPerDetail}）</div>
        <div class="detail-stat-val ${r.yoichi_margin_of_safety !== null ? (r.yoichi_margin_of_safety > 0 ? "val-pos" : "val-neg") : ""}">${yPriceDetail}</div>
      </div>
      <div class="detail-stat">
        <div class="detail-stat-label">💰 配当モデル P*</div>
        <div class="detail-stat-val ${r.dividend_margin_of_safety !== null ? (r.dividend_margin_of_safety > 0 ? "val-pos" : "val-neg") : ""}">${fmtYen(r.dividend_intrinsic_price)}</div>
      </div>
    </div>

    <div class="detail-section">
      <h3>対国債・対預金スプレッド比較（『NISAの嘘』基準）</h3>
      <div class="calc-breakdown">
        <div class="calc-line"><span>配当利回り − 10年国債利回り（対国債配当スプレッド）</span><strong class="${r.div_spread_jgb !== null ? (r.div_spread_jgb >= 0.015 ? "val-pos" : "val-warn") : ""}">${fmtPct(r.div_spread_jgb, 2, true)}（配当 ${fmtPct(r.dividend_yield, 2)} − 国債 ${fmtPct(r.jgb_10y_yield, 2)}）</strong></div>
        <div class="calc-line"><span>益利回り（EPS÷株価） − 10年国債利回り</span><strong class="${r.earnings_spread_jgb !== null ? (r.earnings_spread_jgb > 0 ? "val-pos" : "val-neg") : ""}">${fmtPct(r.earnings_spread_jgb, 2, true)}（益利回り ${fmtPct(r.earnings_yield, 2)}）</strong></div>
        <div class="calc-line"><span>配当利回り − 定期預金金利（対預金スプレッド）</span><strong>${fmtPct(r.div_spread_deposit, 2, true)}（預金 ${fmtPct(r.deposit_rate, 2)}）</strong></div>
      </div>
      <details class="ref-details">
        <summary>参考データ（1990年以降の10年保有比較・試算注記）</summary>
        <p class="help-text">1990年以降の10年保有参考：株式 2.0%（標準偏差6.6%）／国債 1.7%（標準偏差1.8%）／預金 0.9%（標準偏差1.7%）</p>
        <p class="help-text">※動画内の厳密な金利・成長率の原数値は非公開のため、利益還元式に保有期間別平均収益率を組み合わせた試算値です。</p>
      </details>
    </div>

    <div class="detail-section">
      <h3>判定バッジ・外部サイト1タップ連携</h3>
      <div class="check-list">${checksHtml}</div>
      <div class="ext-links-grid">
        <a class="ext-site-btn" href="${kabutanUrl}" target="_blank" rel="noopener noreferrer">📊 株探（かぶたん）で決算を見る ↗</a>
        <a class="ext-site-btn" href="${yahooUrl}" target="_blank" rel="noopener noreferrer">📈 Yahoo!ファイナンスでチャートを見る ↗</a>
        <a class="ext-site-btn" href="${googleUrl}" target="_blank" rel="noopener noreferrer">🔍 中国売上比率をGoogle検索 ↗</a>
      </div>
    </div>

    <div class="detail-section">
      <h3>両モデル計算内訳・ボラティリティ（個別株日次尺度）</h3>
      <div class="calc-breakdown">
        <div class="calc-line"><span>🎓 洋一モード（${r.holding_period || 10}年保有: r=${fmtPct(r.yoichi_r, 1)} / g=${fmtPct(r.yoichi_g_used, 2)}）</span><strong>EPS ${fmtYen(r.eps_used)}（${escapeHtml(r.eps_source || "-")}）÷ ${fmtPct(r.yoichi_denom, 2)} = ${yPriceDetail}</strong></div>
        <div class="calc-line"><span>複数年平均EPS（特益チェック用）</span><strong>${fmtYen(r.avg_eps)}（予想PER ${r.per ?? "—"}倍 / ROE ${fmtPct(r.roe, 1)}）</strong></div>
        <div class="calc-line"><span>💰 配当モデル（r=${fmtPct(r.discount_rate, 2)} / g=${fmtPct(r.g_used, 2)}）</span><strong>${fmtYen(r.dividend_intrinsic_price)}（割安度 ${fmtPct(r.dividend_margin_of_safety, 1, true)}）</strong></div>
        <div class="calc-line"><span>個別株の年率標準偏差（日次リターン×√245）</span><strong class="${volCls}">${fmtPct(r.annual_volatility, 1)}${r.low_volatility ? "（低ボラ安定）" : r.high_volatility ? "（値動き荒い注意）" : ""}</strong></div>
        <div class="calc-line"><span>時価総額 / 非減配年数（最大10年）</span><strong>${fmtOku(r.market_cap_oku)} / ${r.consecutive_non_cut_years}年連続</strong></div>
        <div class="calc-line"><span>過去5年間の年間配当推移</span><strong class="div-trend-str">${escapeHtml(r.div_trend_5y_str || "—")}</strong></div>
        <div class="calc-line"><span>年間配当 D<sub>0</sub>（${escapeHtml(r.d0_source)}）</span><strong>${fmtYen(r.d0)}${r.d0_stabilized ? ` → 配当モデル計算用 ${fmtYen(r.d0_effective)}（単年急増補正）` : ""}</strong></div>
        <div class="calc-line"><span>参考バリュエーション</span><strong>PER ${r.per ?? "—"}倍 / PBR ${r.pbr ?? "—"}倍 / ROE ${fmtPct(r.roe, 1)}</strong></div>
      </div>
    </div>

    <div class="detail-section">
      <h3>財務健全性・キャッシュフロー</h3>
      <div class="calc-breakdown">
        <div class="calc-line"><span>自己資本比率（マスト指標）</span><strong>${fmtPct(r.equity_ratio, 1)}${r.equity_oku && r.total_assets_oku ? `（自己資本 ${fmtOku(r.equity_oku)} / 総資産 ${fmtOku(r.total_assets_oku)}）` : ""}</strong></div>
        <div class="calc-line"><span>配当性向</span><strong>${fmtPct(r.payout_ratio, 1)}${r.eps !== null ? `（EPS ¥${r.eps}）` : ""}</strong></div>
        <div class="calc-line"><span>直近 営業キャッシュフロー</span><strong>${fmtOku(r.ocf_oku)}（連続プラス ${r.consecutive_positive_ocf_years}/${r.total_ocf_years || "-"}期）</strong></div>
        <div class="calc-line"><span>直近 フリーキャッシュフロー</span><strong>${fmtOku(r.fcf_oku)}</strong></div>
        <div class="calc-line"><span>営業CF / 営業利益 倍率</span><strong>${r.ocf_to_op_ratio !== null ? `${r.ocf_to_op_ratio.toFixed(2)}倍` : "—"}</strong></div>
      </div>
    </div>

    <div class="detail-section">
      <h3>配当（最大10年）・営業利益・営業CFの推移</h3>
      <div class="mini-charts-grid-3">
        <div class="mini-chart-box">
          <h4>年間配当金（円/株）</h4>
          <div id="miniDivChart"></div>
        </div>
        <div class="mini-chart-box">
          <h4>${escapeHtml(r.op_metric_label)}（億円）</h4>
          <div id="miniOpChart"></div>
        </div>
        <div class="mini-chart-box">
          <h4>営業CF推移（億円）</h4>
          <div id="miniOcfChart"></div>
        </div>
      </div>
    </div>

    <div class="detail-section">
      <h3>理論株価 感応度マトリクス（r × g）</h3>
      ${sensHtml}
    </div>
  `;

  renderMiniBarChart(
    el("miniDivChart"),
    (r.annual_dividends || []).slice(-10).map((d) => ({ label: String(d.year).slice(-2), value: d.amount })),
    "#d4af37",
    (v) => `${v >= 100 ? Math.round(v) : v.toFixed(v >= 10 ? 0 : 1)}`
  );

  renderMiniBarChart(
    el("miniOpChart"),
    (r.financial_history || []).slice(-5).map((f) => ({
      label: String(f.year),
      value: f.operating_income !== null ? f.operating_income / 1e8 : 0,
    })),
    "#0f5132",
    (v) => `${Math.round(v).toLocaleString("ja-JP")}`
  );

  renderMiniBarChart(
    el("miniOcfChart"),
    (r.cashflow_history || []).slice(-5).map((c) => ({
      label: String(c.year),
      value: c.operating_cf !== null ? c.operating_cf / 1e8 : 0,
    })),
    "#2563eb",
    (v) => `${Math.round(v).toLocaleString("ja-JP")}`
  );

  el("drawerBackdrop").classList.remove("hidden");
  el("detailDrawer").classList.remove("hidden");
  el("detailDrawer").setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
}

function renderMiniBarChart(container, data, color, fmtVal) {
  if (!data.length) {
    container.innerHTML = `<p class="help-text">データなし</p>`;
    return;
  }
  const W = 320;
  const H = 148;
  const pad = { top: 24, right: 8, bottom: 26, left: 8 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const hasNeg = data.some((d) => d.value < 0);
  const maxAbs = Math.max(1e-6, ...data.map((d) => Math.abs(d.value)));
  const zeroY = hasNeg ? pad.top + plotH * 0.68 : pad.top + plotH;
  const upH = zeroY - pad.top;
  const downH = pad.top + plotH - zeroY;

  const slot = plotW / data.length;
  const bw = Math.min(34, slot * 0.6);
  const valFontSize = data.length > 7 ? 8.5 : 10;

  let bars = "";
  if (hasNeg) {
    bars += `<line x1="${pad.left}" y1="${zeroY}" x2="${W - pad.right}" y2="${zeroY}" stroke="#cbd5d0" stroke-width="1"/>`;
  }

  data.forEach((d, i) => {
    const x = pad.left + i * slot + (slot - bw) / 2;
    const isNeg = d.value < 0;
    let y;
    let bh;
    let labelY;
    if (isNeg) {
      bh = Math.max(3, (Math.abs(d.value) / maxAbs) * downH);
      y = zeroY;
      labelY = Math.min(H - 18, zeroY + bh + 11);
    } else {
      bh = Math.max(3, (d.value / maxAbs) * upH);
      y = zeroY - bh;
      labelY = y - 5;
    }
    const fill = isNeg ? "#e11d48" : color;
    bars += `
      <rect x="${x}" y="${y}" width="${bw}" height="${bh}" rx="3.5" fill="${fill}"/>
      <text x="${x + bw / 2}" y="${labelY}" text-anchor="middle" font-size="${valFontSize}" font-weight="700" fill="${isNeg ? "#e11d48" : "#334155"}">${fmtVal(d.value)}</text>
      <text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle" font-size="9.5" fill="#64748b">${escapeHtml(d.label)}</text>
    `;
  });

  container.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${bars}</svg>`;
}

function closeDrawer() {
  el("drawerBackdrop").classList.add("hidden");
  el("detailDrawer").classList.add("hidden");
  el("detailDrawer").setAttribute("aria-hidden", "true");
  document.body.style.overflow = "";
}

/* =========================================================
   LINE-STYLE AI INVESTMENT CONSULTATION CHAT
   ========================================================= */
function updateChatEngineBadge() {
  const badge = el("chatEngineBadge");
  if (!badge) return;
  if (state.aiEngine?.gemini_enabled) {
    badge.textContent = `Gemini (${state.aiEngine.model}) 連携中`;
  } else {
    badge.textContent = "ローカル財務分析エンジン（APIキー不要）";
  }
}

function nowTimeStr() {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function initWelcomeChatMessage() {
  if (state.chatHistory.length > 0) return;
  const welcome =
    "こんにちは！GGM投資相談チャットです。\n" +
    "スキャン済みの財務データ（理論株価・自己資本比率・配当性向・営業CF・中国リスク）をもとに、割安優良株の抽出や個別銘柄診断をお手伝いします。\n\n" +
    "下のワンタップ質問チップを押すか、銘柄名・4桁コードを入力してみてください！";
  appendChatBubble("assistant", welcome, []);
}

function openChatModal() {
  el("chatBackdrop").classList.remove("hidden");
  el("chatModal").classList.remove("hidden");
  el("chatModal").setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
  scrollChatToBottom();
}

function closeChatModal() {
  el("chatBackdrop").classList.add("hidden");
  el("chatModal").classList.add("hidden");
  el("chatModal").setAttribute("aria-hidden", "true");
  document.body.style.overflow = "";
}

function clearChatHistory() {
  state.chatHistory = [];
  el("chatMessages").innerHTML = "";
  initWelcomeChatMessage();
}

function scrollChatToBottom() {
  const box = el("chatMessages");
  if (box) {
    requestAnimationFrame(() => {
      box.scrollTop = box.scrollHeight;
    });
  }
}

function appendChatBubble(role, text, matchedCodes = []) {
  const box = el("chatMessages");
  const row = document.createElement("div");
  row.className = `chat-row ${role === "user" ? "chat-row-user" : "chat-row-ai"}`;

  let linksHtml = "";
  if (role === "assistant" && matchedCodes && matchedCodes.length) {
    const byShort = Object.fromEntries(state.results.map((r) => [r.short_code, r]));
    const btns = matchedCodes
      .filter((code) => byShort[code])
      .map(
        (code) =>
          `<button type="button" class="chat-stock-pill" data-open-code="${escapeHtml(code)}">📊 ${escapeHtml(code)} ${escapeHtml(byShort[code].name.slice(0, 8))} 詳細</button>`
      )
      .join("");
    if (btns) linksHtml = `<div class="chat-stock-links">${btns}</div>`;
  }

  row.innerHTML = `
    ${role === "assistant" ? `<div class="chat-mini-avatar">GGM</div>` : ""}
    <div class="chat-bubble-col">
      <div class="chat-bubble">${escapeHtml(text)}</div>
      ${linksHtml}
    </div>
    <span class="chat-time">${nowTimeStr()}</span>
  `;

  row.querySelectorAll("[data-open-code]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = state.results.find((r) => r.short_code === btn.dataset.openCode);
      if (target) {
        closeChatModal();
        openDrawer(target);
      }
    });
  });

  box.appendChild(row);
  scrollChatToBottom();
  return row;
}

function appendTypingIndicator() {
  const box = el("chatMessages");
  const row = document.createElement("div");
  row.className = "chat-row chat-row-ai";
  row.id = "chatTypingRow";
  row.innerHTML = `
    <div class="chat-mini-avatar">GGM</div>
    <div class="chat-bubble-col">
      <div class="chat-bubble"><div class="typing-dots"><span></span><span></span><span></span></div></div>
    </div>
  `;
  box.appendChild(row);
  scrollChatToBottom();
  return row;
}

async function sendChatMessage(message) {
  if (state.chatSending) return;
  state.chatSending = true;
  el("btnSendChat").disabled = true;

  appendChatBubble("user", message);
  const typingRow = appendTypingIndicator();

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message,
        history: state.chatHistory.slice(-6),
        group_id: state.groupId,
        sector_filter: state.sectorFilter,
        include_watchlist: state.includeWatchlist,
        params: readParamsFromUI(),
      }),
    });
    const data = await res.json();
    typingRow.remove();

    const reply = data.reply || data.error || "回答を取得できませんでした。";
    appendChatBubble("assistant", reply, data.matched_codes || []);
    state.chatHistory.push({ role: "user", text: message });
    state.chatHistory.push({ role: "assistant", text: reply });
    if (data.engine === "gemini") {
      state.aiEngine = { gemini_enabled: true, model: data.model || "gemini-2.5-flash" };
      updateChatEngineBadge();
    }
  } catch (err) {
    typingRow.remove();
    appendChatBubble("assistant", `通信エラーが発生しました: ${err}`);
  } finally {
    state.chatSending = false;
    el("btnSendChat").disabled = false;
  }
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

document.addEventListener("DOMContentLoaded", init);
