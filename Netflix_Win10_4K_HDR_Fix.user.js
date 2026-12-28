// ==UserScript==
// @name         Netflix Windows 10 PlayReady 4K HDR Fix
// @namespace    https://github.com/HarryPD168/Netflix-4K-HDR-Fix
// @version      3.1.2
// @description  Root-cause verified PlayReady SL3000 4K UHD HEVC Main10 + HDR10 + Dolby Atmos 768k / 5.1 HQ fix for Windows 10 + Microsoft Edge (DisplayPort HDCP 2.2 Re-Auth Barrier + Transient-HDCP E100 Self-Heal + Zero-Shortcut Mouse Capsule + Auto-Restore SDR Lease + Multi-Episode Singleton SL3000 Reuse + O(1) Zero-Reflow DOM + Rational-DPR 4px Lattice)
// @updateURL    http://127.0.0.1:18924/userscripts/Netflix_Win10_4K_HDR_Fix.user.js
// @downloadURL  http://127.0.0.1:18924/userscripts/Netflix_Win10_4K_HDR_Fix.user.js
// @match        https://www.netflix.com/*
// @match        http://127.0.0.1:18924/install*
// @connect      127.0.0.1
// @run-at       document-start
// @sandbox      raw
// @grant        unsafeWindow
// ==/UserScript==

(() => {
    "use strict";
    const win = typeof unsafeWindow !== "undefined" ? unsafeWindow : window;
    if (win.__NF4K_SL3000_ACTIVE__) return;
    win.__NF4K_SL3000_ACTIVE__ = "v3.1.2";

    const VERSION = "v3.1.2";
    if (
        win.location &&
        win.location.hostname === "127.0.0.1" &&
        String(win.location.pathname || "").indexOf("/install") === 0
    ) {
        const stampInstallProbe = () => {
            try {
                win.__NF4K_INSTALL_ACTIVE__ = win.__NF4K_INSTALL_ACTIVE__ || {};
                win.__NF4K_INSTALL_ACTIVE__.netflix = VERSION;
                const root = win.document && win.document.documentElement;
                if (root && typeof root.setAttribute === "function") {
                    root.setAttribute("data-nf4k-netflix-active", VERSION);
                    return true;
                }
            } catch (_) {}
            return false;
        };
        if (!stampInstallProbe() && win.document && typeof win.document.addEventListener === "function") {
            win.document.addEventListener("DOMContentLoaded", stampInstallProbe, { once: true });
        }
        return;
    }
    const MAX_LOG_ENTRIES = 64;
    const origJsonParse = win.JSON && typeof win.JSON.parse === "function" ? win.JSON.parse.bind(win.JSON) : JSON.parse;
    const origJsonStringify =
        win.JSON && typeof win.JSON.stringify === "function" ? win.JSON.stringify.bind(win.JSON) : JSON.stringify;
    const origFetch = typeof win.fetch === "function" ? win.fetch.bind(win) : null;
    const origMsWithFeatures =
        win.MSMediaKeys && typeof win.MSMediaKeys.isTypeSupportedWithFeatures === "function"
            ? win.MSMediaKeys.isTypeSupportedWithFeatures.bind(win.MSMediaKeys)
            : null;
    const winArray = (arr) =>
        win.Array && typeof win.Array.from === "function" ? win.Array.from(arr) : Array.from(arr);
    const nowMs = () => ((win.Date && typeof win.Date.now === "function" ? win.Date.now() : Date.now()) || 0);
    const logs = [VERSION];
    const seen = new Set();
    let badgeEl = null;
    let badgeCompactEl = null;
    let badgeFullEl = null;
    let badgeActionsEl = null;
    let badgeHdrBtnEl = null;
    let badgeAutoHdrBtnEl = null;
    let badgeDetailsBtnEl = null;
    let badgeRestartBtnEl = null;
    let badgeHovering = false;
    let hudMode = "compact"; // "compact" | "full" | "hidden"
    let latticeStyleEl = null;
    let prerollStageEl = null;
    let prerollStageObserver = null;
    let fadeTimer = null;
    let browseFadeTimer = null;
    let noticeTimer = null;
    let fatalDomPollTimers = [];
    let hasError = false;
    let hasWarning = false;
    let isCompanionOfflineWarning = false;
    let isStartupGpuFallback = false;
    let lastSpecificCadmiumErrorCode = "";
    let errorBannerMsg = "";
    let warningBannerMsg = "";
    let noticeBannerMsg = "";
    let lastHdrToggleTs = 0;
    let liveVideoState = null;
    let lastKnownPathname = String((win.location && win.location.pathname) || "");
    let lastKnownFullRoute =
        String((win.location && win.location.pathname) || "") + String((win.location && win.location.search) || "");
    let allowPrkNoDo = false;
    let activeKeySystem = "INIT";
    let sl3000Capable = false;
    let mksa3000Failed = false;
    let lastSl3000MediaKeys = null;
    let lastVideoInfo = null;
    let lastAudioInfo = null;

    // Companion v3.4 Zero-UAC Loopback Control Bridge & HDR Lease (`127.0.0.1:18924`, strict CORS+PNA+custom header)
    const COMPANION_API_BASE = "http://127.0.0.1:18924";
    const COMPANION_HDR_HEADER = "v3";
    let companionApiOnline = false;
    let companionOfflineDetected = false;
    let companionStatus = null;
    let companionLastProbeTs = 0;
    let companionProbeInFlight = null;
    let hdrSwitchInFlight = false;
    let reloadingForHdrSwitch = false;
    let leaseHeartbeatInFlight = false;
    let pageUnloadReleaseSent = false;
    let edgeRestartInFlight = false;
    let prefsUpdateInFlight = false;
    let companionHdrOverride = null;
    let companionHdrOverrideUntil = 0;
    let lastTopRightMouseMoveTs = 0;

    // Catalog Master-Version Cache (`GraphQL` + `Falcor` + `React Fiber` + `Manifest` fallback), Storage Hygiene & HDR Lease/Autopilot Session
    const CATALOG_STORAGE_KEY = "nf4k_catalog_v1";
    const RANGE_PREF_STORAGE_KEY = "nf4k_range_pref";
    const LEASE_SID_STORAGE_KEY = "nf4k_lease_sid";
    const LEASE_ARMED_STORAGE_KEY = "nf4k_lease_armed";
    const AUTOPILOT_VID_STORAGE_KEY = "nf4k_autopilot_vid";
    const MANUAL_OVERRIDE_VID_STORAGE_KEY = "nf4k_manual_override_vid";
    const HDCP_E100_RETRY_VID_STORAGE_KEY = "nf4k_hdcp_e100_retry_vid";
    const LAST_HDR_SWITCH_TS_STORAGE_KEY = "nf4k_last_hdr_switch_ts";
    const HDCP22_POLL_INTERVAL_MS = 120;
    const HDCP22_REQUIRED_CONSECUTIVE_OK = 2;
    const LEGACY_STORAGE_PREFIX = ["rx", "4k_"].join("");
    const LEGACY_DOM_PREFIX = ["rx", "90", "70", "xt-4k-"].join("");
    const LEGACY_DIAG_PILL_ID = LEGACY_DOM_PREFIX + "diag-pill";
    const LEGACY_TITLE_ADVISOR_ID = LEGACY_DOM_PREFIX + "title-advisor";
    const LEGACY_PREROLL_STAGE_ID = LEGACY_DOM_PREFIX + "preroll-stage";
    const MAX_CATALOG_ENTRIES = 300;
    const titleCatalogMap = new Map();
    const episodeToShowMap = new Map();
    let lastDetailModalVideoId = "";
    let rangePrefMem = "auto"; // "auto" | "force_sdr" (strictly transient in-memory, scoped to manualForceSdrVid)
    let manualForceSdrVid = "";
    let autopilotActedVidMem = "";
    let manualOverrideVidMem = "";
    let hdcpE100RetryVidMem = "";
    let hdcpE100RetryInFlight = false;
    let leaseArmedMem = false;
    let legacyDuplicateScriptWarned = false;

    function buildPlayReadyHdcp22ProbeMime(wantHdr) {
        return (
            'video/mp4; codecs="hev1.1.6.L150.B0"; features="decode-res-x=3840,decode-res-y=2160,decode-bpc=10,hdcp=2' +
            (wantHdr ? ",hdr=1" : "") +
            '"'
        );
    }

    function probePlayReadyHdcp22Once(wantHdr = false) {
        if (!origMsWithFeatures) return null;
        try {
            const res = origMsWithFeatures(
                "com.microsoft.playready.recommendation.3000",
                buildPlayReadyHdcp22ProbeMime(Boolean(wantHdr))
            );
            return typeof res === "string" && res.toLowerCase() === "probably";
        } catch (_) {
            return false;
        }
    }

    const bootHdcp22Probe = probePlayReadyHdcp22Once(false);
    const bootHdcp22Ready = bootHdcp22Probe === null ? true : Boolean(bootHdcp22Probe);

    function waitForPlayReadyHdcpAndHdrSettled(wantHdr, maxWaitMs = 5500) {
        const P = win.Promise || Promise;
        const targetHdr = Boolean(wantHdr);
        if (!origMsWithFeatures) {
            return new P((resolve) => {
                win.setTimeout(() => {
                    resolve({ settled: true, elapsedMs: 150, consecutiveOk: HDCP22_REQUIRED_CONSECUTIVE_OK });
                }, 150);
            });
        }
        const startTs = nowMs();
        const budgetMs = Math.max(240, Number(maxWaitMs) || 5500);
        return new P((resolve) => {
            let consecutiveOk = 0;
            const poll = () => {
                const ok = probePlayReadyHdcp22Once(targetHdr) === true;
                if (ok) {
                    consecutiveOk++;
                    if (consecutiveOk >= HDCP22_REQUIRED_CONSECUTIVE_OK) {
                        resolve({ settled: true, elapsedMs: Math.max(0, nowMs() - startTs), consecutiveOk });
                        return;
                    }
                } else {
                    consecutiveOk = 0;
                }
                const elapsed = Math.max(0, nowMs() - startTs);
                if (elapsed >= budgetMs) {
                    resolve({ settled: false, elapsedMs: elapsed, consecutiveOk });
                    return;
                }
                win.setTimeout(poll, HDCP22_POLL_INTERVAL_MS);
            };
            poll();
        });
    }

    function getHdcpE100RetryVid() {
        try {
            if (win.sessionStorage && typeof win.sessionStorage.getItem === "function") {
                const v = win.sessionStorage.getItem(HDCP_E100_RETRY_VID_STORAGE_KEY);
                if (typeof v === "string") {
                    hdcpE100RetryVidMem = v;
                    return v;
                }
            }
        } catch (_) {}
        return hdcpE100RetryVidMem;
    }

    function setHdcpE100RetryVid(vid) {
        const clean = String(vid || "").trim();
        hdcpE100RetryVidMem = clean;
        try {
            if (win.sessionStorage) {
                if (clean && typeof win.sessionStorage.setItem === "function") {
                    win.sessionStorage.setItem(HDCP_E100_RETRY_VID_STORAGE_KEY, clean);
                } else if (!clean && typeof win.sessionStorage.removeItem === "function") {
                    win.sessionStorage.removeItem(HDCP_E100_RETRY_VID_STORAGE_KEY);
                }
            }
        } catch (_) {}
    }

    function recordRecentHdrSwitchTimestamp() {
        const ts = nowMs();
        lastHdrToggleTs = ts;
        try {
            if (win.sessionStorage && typeof win.sessionStorage.setItem === "function") {
                win.sessionStorage.setItem(LAST_HDR_SWITCH_TS_STORAGE_KEY, String(ts));
            }
        } catch (_) {}
    }

    function isWithinRecentHdrSwitchWindow(windowMs = 15000) {
        const now = nowMs();
        if (lastHdrToggleTs > 0 && now - lastHdrToggleTs <= windowMs) return true;
        try {
            if (win.sessionStorage && typeof win.sessionStorage.getItem === "function") {
                const raw = Number(win.sessionStorage.getItem(LAST_HDR_SWITCH_TS_STORAGE_KEY) || 0);
                if (raw > 0 && now >= raw && now - raw <= windowMs) return true;
            }
        } catch (_) {}
        return false;
    }
    let legacyDomCheckInFlight = false;
    let advisorObserver = null;
    let advisorSyncScheduled = false;
    let advisorThrottleTimer = null;
    let lastAdvisorSyncTs = 0;

    function migrateLegacyStorageOnce() {
        // v3.1.0 Foolproof Invariant: unconditionally purge sticky `nf4k_range_pref` & legacy `range_pref` from
        // `localStorage` so an old `Alt+H` toggle can NEVER permanently lock future HDR sessions into SDR!
        try {
            if (win.localStorage && typeof win.localStorage.removeItem === "function") {
                win.localStorage.removeItem(RANGE_PREF_STORAGE_KEY);
                win.localStorage.removeItem(LEGACY_STORAGE_PREFIX + "range_pref");
            }
        } catch (_) {}
        try {
            if (win.sessionStorage && typeof win.sessionStorage.getItem === "function") {
                const legacyCatKey = LEGACY_STORAGE_PREFIX + "catalog_v1";
                const oldCat = win.sessionStorage.getItem(legacyCatKey);
                if (oldCat && !win.sessionStorage.getItem(CATALOG_STORAGE_KEY)) {
                    win.sessionStorage.setItem(CATALOG_STORAGE_KEY, oldCat);
                }
                if (oldCat !== null && typeof win.sessionStorage.removeItem === "function") {
                    win.sessionStorage.removeItem(legacyCatKey);
                }
            }
        } catch (_) {}
    }

    function getAutopilotActedVid() {
        try {
            if (win.sessionStorage && typeof win.sessionStorage.getItem === "function") {
                const v = win.sessionStorage.getItem(AUTOPILOT_VID_STORAGE_KEY);
                if (typeof v === "string") {
                    autopilotActedVidMem = v;
                    return v;
                }
            }
        } catch (_) {}
        return autopilotActedVidMem;
    }

    function setAutopilotActedVid(vid) {
        const clean = String(vid || "").trim();
        autopilotActedVidMem = clean;
        try {
            if (win.sessionStorage) {
                if (clean && typeof win.sessionStorage.setItem === "function") {
                    win.sessionStorage.setItem(AUTOPILOT_VID_STORAGE_KEY, clean);
                } else if (!clean && typeof win.sessionStorage.removeItem === "function") {
                    win.sessionStorage.removeItem(AUTOPILOT_VID_STORAGE_KEY);
                }
            }
        } catch (_) {}
    }

    function getManualOverrideVid() {
        try {
            if (win.sessionStorage && typeof win.sessionStorage.getItem === "function") {
                const v = win.sessionStorage.getItem(MANUAL_OVERRIDE_VID_STORAGE_KEY);
                if (typeof v === "string") {
                    manualOverrideVidMem = v;
                    return v;
                }
            }
        } catch (_) {}
        return manualOverrideVidMem;
    }

    function setManualOverrideVid(vid) {
        const clean = String(vid || "").trim();
        manualOverrideVidMem = clean;
        try {
            if (win.sessionStorage) {
                if (clean && typeof win.sessionStorage.setItem === "function") {
                    win.sessionStorage.setItem(MANUAL_OVERRIDE_VID_STORAGE_KEY, clean);
                } else if (!clean && typeof win.sessionStorage.removeItem === "function") {
                    win.sessionStorage.removeItem(MANUAL_OVERRIDE_VID_STORAGE_KEY);
                }
            }
        } catch (_) {}
    }

    function isAutoEnableHdrEnabled() {
        return Boolean(
            companionStatus &&
                companionStatus.hdr_lease &&
                companionStatus.hdr_lease.auto_enable_hdr === true
        );
    }

    function initOrRestoreLeaseSessionId() {
        try {
            if (win.sessionStorage && typeof win.sessionStorage.getItem === "function") {
                const existingSid = win.sessionStorage.getItem(LEASE_SID_STORAGE_KEY);
                if (typeof existingSid === "string" && existingSid.trim().length > 0) {
                    return existingSid.trim();
                }
            }
        } catch (_) {}
        const sid =
            "web:netflix:" +
            Math.random().toString(36).slice(2, 10) +
            "_" +
            (win.Date && typeof win.Date.now === "function" ? win.Date.now() : Date.now()).toString(36);
        try {
            if (win.sessionStorage && typeof win.sessionStorage.setItem === "function") {
                win.sessionStorage.setItem(LEASE_SID_STORAGE_KEY, sid);
            }
        } catch (_) {}
        return sid;
    }

    function isLeaseArmedInSession() {
        try {
            if (win.sessionStorage && typeof win.sessionStorage.getItem === "function") {
                const val = win.sessionStorage.getItem(LEASE_ARMED_STORAGE_KEY);
                leaseArmedMem = val === "1";
                return leaseArmedMem;
            }
        } catch (_) {}
        return leaseArmedMem;
    }

    function setLeaseArmedInSession(armed) {
        leaseArmedMem = Boolean(armed);
        try {
            if (win.sessionStorage) {
                if (leaseArmedMem && typeof win.sessionStorage.setItem === "function") {
                    win.sessionStorage.setItem(LEASE_ARMED_STORAGE_KEY, "1");
                } else if (!leaseArmedMem && typeof win.sessionStorage.removeItem === "function") {
                    win.sessionStorage.removeItem(LEASE_ARMED_STORAGE_KEY);
                }
            }
        } catch (_) {}
    }

    function isHdrLeaseArmedOrActive() {
        return Boolean(
            isLeaseArmedInSession() ||
                (companionStatus && companionStatus.hdr_lease && companionStatus.hdr_lease.active)
        );
    }

    function isAutoRestoreSdrHintEnabled() {
        return !companionStatus || !companionStatus.hdr_lease || companionStatus.hdr_lease.auto_restore_sdr !== false;
    }

    migrateLegacyStorageOnce();
    const leaseSessionId = initOrRestoreLeaseSessionId();
    isLeaseArmedInSession();

    function loadPersistedCatalogCache() {
        try {
            const raw = win.sessionStorage && win.sessionStorage.getItem(CATALOG_STORAGE_KEY);
            if (!raw) return;
            const parsed = origJsonParse(raw);
            if (parsed && typeof parsed === "object") {
                if (Array.isArray(parsed.titles)) {
                    for (const [k, v] of parsed.titles) {
                        if (k && v && typeof v === "object") titleCatalogMap.set(String(k), v);
                    }
                }
                if (Array.isArray(parsed.epLinks)) {
                    for (const [ek, sk] of parsed.epLinks) {
                        if (ek && sk) episodeToShowMap.set(String(ek), String(sk));
                    }
                }
            }
        } catch (_) {}
    }

    function persistCatalogCache() {
        try {
            if (!win.sessionStorage || typeof win.sessionStorage.setItem !== "function") return;
            while (titleCatalogMap.size > MAX_CATALOG_ENTRIES) {
                const firstKey = titleCatalogMap.keys().next().value;
                if (firstKey === undefined) break;
                titleCatalogMap.delete(firstKey);
            }
            while (episodeToShowMap.size > MAX_CATALOG_ENTRIES * 2) {
                const firstKey = episodeToShowMap.keys().next().value;
                if (firstKey === undefined) break;
                episodeToShowMap.delete(firstKey);
            }
            const payload = {
                titles: Array.from(titleCatalogMap.entries()),
                epLinks: Array.from(episodeToShowMap.entries()),
            };
            win.sessionStorage.setItem(CATALOG_STORAGE_KEY, origJsonStringify(payload));
        } catch (_) {}
    }

    loadPersistedCatalogCache();

    function getCurrentScopedVideoId() {
        if (isWatchPage()) return getActiveWatchVideoId();
        return getDetailModalVideoId(null);
    }

    function resetTransientForceSdr() {
        rangePrefMem = "auto";
        manualForceSdrVid = "";
    }

    function getRangePref() {
        if (rangePrefMem === "force_sdr") {
            const curVid = getCurrentScopedVideoId();
            if (manualForceSdrVid && curVid && manualForceSdrVid !== curVid) {
                resetTransientForceSdr();
                return "auto";
            }
            return "force_sdr";
        }
        return "auto";
    }

    function setRangePref(nextPref) {
        const clean = nextPref === "force_sdr" ? "force_sdr" : "auto";
        rangePrefMem = clean;
        manualForceSdrVid = clean === "force_sdr" ? getCurrentScopedVideoId() || "__current__" : "";
        return clean;
    }

    function shouldNegotiateHdrStream() {
        // CRITICAL SAFETY INVARIANT (#133, #134): NEVER request hevc-hdr-* when physical Windows HDR is OFF!
        return Boolean(isHdrDisplayActive() && getRangePref() !== "force_sdr");
    }

    function normalizeNumericVideoId(val) {
        if (typeof val === "number" && Number.isFinite(val) && val > 0) return String(Math.trunc(val));
        if (typeof val === "string" && /^\d+$/.test(val.trim())) return val.trim();
        return "";
    }

    function linkEpisodeToShow(epId, showId) {
        const e = normalizeNumericVideoId(epId);
        const s = normalizeNumericVideoId(showId);
        if (e && s && e !== s) {
            episodeToShowMap.set(e, s);
            if (isWatchPage()) {
                evaluateWatchAutopilotHdr();
            }
            return true;
        }
        return false;
    }

    function recordCatalogEntry(videoId, entry) {
        const k = normalizeNumericVideoId(videoId);
        if (!k || !entry || typeof entry !== "object") return false;
        const existing = titleCatalogMap.get(k);
        // Never let a lower-fidelity manifest inference overwrite authoritative GraphQL/Falcor catalog badges
        if (existing && existing.source !== "manifest" && entry.source === "manifest") {
            return false;
        }
        titleCatalogMap.set(k, {
            hasUltraHD: Boolean(entry.hasUltraHD),
            hasHDR: Boolean(entry.hasHDR),
            hasDolbyVision: Boolean(entry.hasDolbyVision),
            hasHD: Boolean(entry.hasHD || entry.hasUltraHD || entry.hasHDR || entry.hasDolbyVision),
            hasDolbyAtmos: Boolean(entry.hasDolbyAtmos),
            has51Audio: Boolean(entry.has51Audio),
            hasAudioSpatial: Boolean(entry.hasAudioSpatial),
            source: entry.source || "graphql",
        });
        if (isWatchPage()) {
            evaluateWatchAutopilotHdr();
        }
        return true;
    }

    let ssrScannedOnce = false;
    function lookupCatalogInfo(videoId) {
        const k = normalizeNumericVideoId(videoId);
        if (!k) return null;
        if (titleCatalogMap.has(k)) return titleCatalogMap.get(k);
        const parentId = episodeToShowMap.get(k);
        if (parentId && titleCatalogMap.has(parentId)) return titleCatalogMap.get(parentId);
        if (!ssrScannedOnce) {
            ssrScannedOnce = true;
            scanSsrNetflixGlobals();
            if (titleCatalogMap.has(k)) return titleCatalogMap.get(k);
            const parentAfter = episodeToShowMap.get(k);
            if (parentAfter && titleCatalogMap.has(parentAfter)) return titleCatalogMap.get(parentAfter);
        }
        return null;
    }

    function getActiveWatchVideoId() {
        const pathStr = String((win.location && win.location.pathname) || "");
        const m = pathStr.match(/\/watch\/(\d+)/);
        if (m && m[1]) return m[1];
        const hrefStr = String((win.location && win.location.href) || "");
        const mh = hrefStr.match(/\/watch\/(\d+)/);
        return (mh && mh[1]) || "";
    }

    function getDetailModalVideoId(metaContainer) {
        const searchStr = String((win.location && win.location.search) || "");
        const hrefStr = String((win.location && win.location.href) || "");
        const pathStr = String((win.location && win.location.pathname) || "");
        const mJbv = (searchStr + "&" + hrefStr).match(/[?&]jbv=(\d+)/);
        if (mJbv && mJbv[1]) return mJbv[1];
        const mTitle = (pathStr + " " + hrefStr).match(/\/title\/(\d+)/);
        if (mTitle && mTitle[1]) return mTitle[1];
        const fiberOrDomVid = extractModalVideoIdAndFiberCatalog(metaContainer);
        if (fiberOrDomVid) return fiberOrDomVid;
        return lastDetailModalVideoId || "";
    }

    function recordBadgesArrayForVideo(vid, badgesArr, sourceTag) {
        if (!vid || !Array.isArray(badgesArr)) return false;
        const bSet = new Set(badgesArr.map((x) => (typeof x === "string" ? x.toUpperCase() : "")));
        return recordCatalogEntry(vid, {
            hasUltraHD: bSet.has("VIDEO_ULTRA_HD") || bSet.has("HAS_ULTRA_HD") || bSet.has("ULTRA_HD"),
            hasHDR: bSet.has("VIDEO_HDR") || bSet.has("HAS_HDR") || bSet.has("HDR"),
            hasDolbyVision: bSet.has("VIDEO_DOLBY_VISION") || bSet.has("HAS_DOLBY_VISION") || bSet.has("DOLBY_VISION"),
            hasHD: bSet.has("VIDEO_HD") || bSet.has("HAS_HD") || bSet.has("HD"),
            hasDolbyAtmos: bSet.has("AUDIO_DOLBY_ATMOS") || bSet.has("HAS_DOLBY_ATMOS") || bSet.has("ATMOS"),
            has51Audio: bSet.has("AUDIO_FIVE_DOT_ONE") || bSet.has("HAS_51_AUDIO") || bSet.has("5.1"),
            hasAudioSpatial: bSet.has("AUDIO_SPATIAL") || bSet.has("HAS_AUDIO_SPATIAL"),
            source: sourceTag || "graphql",
        });
    }

    // Direct `O(K)` Normalized Apollo SSR GraphQL Cache Indexer (`reactContext.models.graphql.data`, #148 §3)
    function harvestApolloGraphqlCacheTable(gqlData) {
        if (!gqlData || typeof gqlData !== "object" || Array.isArray(gqlData)) return false;
        let changed = false;
        const deref = (v) =>
            v && typeof v === "object" && typeof v.__ref === "string" && gqlData[v.__ref] ? gqlData[v.__ref] : v;
        const idFromEntityOrKey = (ent, keyStr) => {
            const direct = ent && normalizeNumericVideoId(ent.videoId);
            if (direct) return direct;
            const m = String(keyStr || "").match(/^(?:Video|Show|Movie|Episode|Season|Supplemental):(\d+)$/);
            return (m && m[1]) || "";
        };

        const keys = Object.keys(gqlData);
        for (let i = 0; i < keys.length; i++) {
            const k = keys[i];
            const ent = gqlData[k];
            if (!ent || typeof ent !== "object") continue;
            const vid = idFromEntityOrKey(ent, k);
            if (!vid) continue;

            const curEp = deref(ent.currentEpisode);
            if (curEp) {
                const epId = idFromEntityOrKey(curEp, ent.currentEpisode && ent.currentEpisode.__ref);
                if (epId && linkEpisodeToShow(epId, vid)) changed = true;
            }
            const pShow = deref(ent.parentShow);
            if (pShow) {
                const shId = idFromEntityOrKey(pShow, ent.parentShow && ent.parentShow.__ref);
                if (shId && linkEpisodeToShow(vid, shId)) changed = true;
            }
            const pSeason = deref(ent.parentSeason);
            if (pSeason && pSeason.parentShow) {
                const psShow = deref(pSeason.parentShow);
                const shId2 = idFromEntityOrKey(psShow, pSeason.parentShow && pSeason.parentShow.__ref);
                if (shId2 && linkEpisodeToShow(vid, shId2)) changed = true;
            }
            if (Array.isArray(ent.playbackBadges)) {
                if (recordBadgesArrayForVideo(vid, ent.playbackBadges, "graphql_ssr")) {
                    changed = true;
                }
            }
        }
        return changed;
    }

    // React 18 `__reactFiber$*` / `__reactProps$*` & Modal DOM `/watch/<id>` Fallback (#148 §3 Gap C2)
    function extractModalVideoIdAndFiberCatalog(metaContainer) {
        if (!metaContainer || typeof metaContainer !== "object") return "";
        let foundVid = "";
        let changed = false;

        const harvestCandidateObj = (cand) => {
            if (!cand || typeof cand !== "object") return;
            const cid = normalizeNumericVideoId(cand.videoId ?? cand.id ?? cand.viewableId);
            if (cid && !foundVid) {
                foundVid = cid;
            }
            if (cid && cand.currentEpisode && cand.currentEpisode.videoId) {
                if (linkEpisodeToShow(cand.currentEpisode.videoId, cid)) changed = true;
            }
            if (cid && cand.parentShow && cand.parentShow.videoId) {
                if (linkEpisodeToShow(cid, cand.parentShow.videoId)) changed = true;
            }
            if (cid && Array.isArray(cand.playbackBadges)) {
                if (recordBadgesArrayForVideo(cid, cand.playbackBadges, "fiber")) changed = true;
            }
            const del =
                cand.delivery && typeof cand.delivery === "object"
                    ? cand.delivery.value && typeof cand.delivery.value === "object"
                        ? cand.delivery.value
                        : cand.delivery
                    : null;
            if (
                cid &&
                del &&
                ("hasHDR" in del || "hasDolbyVision" in del || "hasUltraHD" in del || "hasHD" in del)
            ) {
                if (
                    recordCatalogEntry(cid, {
                        hasUltraHD: Boolean(del.hasUltraHD),
                        hasHDR: Boolean(del.hasHDR),
                        hasDolbyVision: Boolean(del.hasDolbyVision),
                        hasHD: Boolean(del.hasHD || del.hasUltraHD),
                        hasDolbyAtmos: Boolean(del.hasDolbyAtmos),
                        has51Audio: Boolean(del.has51Audio),
                        hasAudioSpatial: Boolean(del.hasAudioSpatial),
                        source: "fiber",
                    })
                ) {
                    changed = true;
                }
            }
        };

        // 1) Inspect React 18 Fiber & Props on `metaContainer` and up to 6 modal ancestors
        let domCur = metaContainer;
        let modalRoot = metaContainer;
        for (let d = 0; domCur && d < 8; d++) {
            if (domCur === (win.document && win.document.body)) break;
            if (hasElementClass(domCur, "detail-modal") || hasElementClass(domCur, "previewModal--wrapper")) {
                modalRoot = domCur;
            }
            try {
                const ownKeys = Object.keys(domCur);
                for (let ki = 0; ki < ownKeys.length; ki++) {
                    const k = ownKeys[ki];
                    if (k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$")) {
                        let fib = domCur[k];
                        for (let fd = 0; fib && fd < 24; fd++) {
                            const mp = fib.memoizedProps;
                            if (mp && typeof mp === "object") {
                                harvestCandidateObj(mp);
                                harvestCandidateObj(mp.video);
                                harvestCandidateObj(mp.videoModel);
                                harvestCandidateObj(mp.entity);
                                harvestCandidateObj(mp.unifiedEntity);
                                harvestCandidateObj(mp.show);
                                harvestCandidateObj(mp.currentEpisode);
                            }
                            fib = fib.return;
                        }
                    } else if (k.startsWith("__reactProps$")) {
                        const rp = domCur[k];
                        if (rp && typeof rp === "object") {
                            harvestCandidateObj(rp);
                            harvestCandidateObj(rp.video);
                            harvestCandidateObj(rp.videoModel);
                        }
                    }
                }
            } catch (_) {}
            domCur = domCur.parentElement || domCur.parentNode;
        }

        // 2) Secondary DOM link / attribute scan inside modalRoot (excluding `.moreLikeThis--container` & `.mini-modal`)
        if (!foundVid && modalRoot) {
            const scanDom = (el, depth) => {
                if (!el || foundVid || depth > 12 || el.removed) return;
                if (hasElementClass(el, "moreLikeThis--container") || hasElementClass(el, "mini-modal")) return;
                if (typeof el.getAttribute === "function") {
                    const dvid = normalizeNumericVideoId(
                        el.getAttribute("data-videoid") || el.getAttribute("data-video-id")
                    );
                    if (dvid) {
                        foundVid = dvid;
                        return;
                    }
                    const href = String(el.getAttribute("href") || "");
                    const mWatch = href.match(/\/watch\/(\d+)/);
                    if (mWatch && mWatch[1]) {
                        foundVid = mWatch[1];
                        return;
                    }
                }
                const kids = el.children || [];
                for (let i = 0; i < kids.length && !foundVid; i++) {
                    scanDom(kids[i], depth + 1);
                }
            };
            scanDom(modalRoot, 0);
        }

        if (changed) {
            persistCatalogCache();
        }
        return foundVid;
    }

    function harvestFalcorVideosTable(videosObj) {
        if (!videosObj || typeof videosObj !== "object") return false;
        let changed = false;
        for (const vidKey of Object.keys(videosObj)) {
            if (!/^\d+$/.test(vidKey)) continue;
            const vNode = videosObj[vidKey];
            if (!vNode || typeof vNode !== "object") continue;
            const rawDel = vNode.delivery;
            const d =
                rawDel && typeof rawDel === "object" && ("$type" in rawDel || "value" in rawDel)
                    ? rawDel.value
                    : rawDel;
            if (
                d &&
                typeof d === "object" &&
                ("hasHDR" in d || "hasDolbyVision" in d || "hasUltraHD" in d || "hasHD" in d || "quality" in d)
            ) {
                const qStr = String(d.quality || "").toUpperCase();
                if (
                    recordCatalogEntry(vidKey, {
                        hasUltraHD: Boolean(d.hasUltraHD || qStr === "ULTRA_HD" || qStr === "UHD"),
                        hasHDR: Boolean(d.hasHDR),
                        hasDolbyVision: Boolean(d.hasDolbyVision),
                        hasHD: Boolean(d.hasHD || qStr === "HD" || d.hasUltraHD),
                        hasDolbyAtmos: Boolean(d.hasDolbyAtmos),
                        has51Audio: Boolean(d.has51Audio),
                        hasAudioSpatial: Boolean(d.hasAudioSpatial),
                        source: "falcor",
                    })
                ) {
                    changed = true;
                }
            }
            const anc = vNode.ancestor && (vNode.ancestor.value || vNode.ancestor);
            if (Array.isArray(anc) && anc[1] && linkEpisodeToShow(vidKey, anc[1])) {
                changed = true;
            }
            const cur = vNode.current && (vNode.current.value || vNode.current);
            if (Array.isArray(cur) && cur[1] && linkEpisodeToShow(cur[1], vidKey)) {
                changed = true;
            }
        }
        return changed;
    }

    const SKIP_CATALOG_SUBTREE_KEYS = new Set([
        "videoTracks",
        "video_tracks",
        "audioTracks",
        "audio_tracks",
        "timedtexttracks",
        "textTracks",
        "boxarts",
        "artwork",
        "storyArt",
        "horizontalArt",
        "verticalArt",
        "tallPanelArt",
        "titleLogo",
        "persons",
        "cast",
        "creators",
        "directors",
        "writers",
        "moodTags",
        "genreTags",
        "extensions",
        "serverTimings",
        "i18nStrings",
        "abProperties",
        "fastProps",
    ]);

    function harvestCatalogMetadata(root) {
        if (!root || typeof root !== "object") return false;
        let changed = false;
        let budget = 25000;
        const visited = typeof WeakSet === "function" ? new WeakSet() : null;

        const walk = (node, depth) => {
            if (!node || typeof node !== "object" || depth > 16 || budget <= 0) return;
            if (visited) {
                if (visited.has(node)) return;
                visited.add(node);
            }
            budget--;

            if (Array.isArray(node)) {
                for (let i = 0; i < node.length && budget > 0; i++) {
                    walk(node[i], depth + 1);
                }
                return;
            }

            if (node.videos && typeof node.videos === "object" && !Array.isArray(node.videos)) {
                if (harvestFalcorVideosTable(node.videos)) changed = true;
            }

            const vid = normalizeNumericVideoId(node.videoId);
            if (vid) {
                if (node.currentEpisode && node.currentEpisode.videoId) {
                    if (linkEpisodeToShow(node.currentEpisode.videoId, vid)) changed = true;
                }
                if (node.parentShow && node.parentShow.videoId) {
                    if (linkEpisodeToShow(vid, node.parentShow.videoId)) changed = true;
                }
                if (node.parentSeason && node.parentSeason.parentShow && node.parentSeason.parentShow.videoId) {
                    if (linkEpisodeToShow(vid, node.parentSeason.parentShow.videoId)) changed = true;
                }
                // Guard: ONLY write catalog entry when `playbackBadges` array is explicitly present!
                if (Array.isArray(node.playbackBadges)) {
                    if (recordBadgesArrayForVideo(vid, node.playbackBadges, "graphql")) {
                        changed = true;
                    }
                    if (depth <= 6) {
                        lastDetailModalVideoId = vid;
                    }
                }
            }

            const keys = Object.keys(node);
            for (let i = 0; i < keys.length && budget > 0; i++) {
                const k = keys[i];
                if (SKIP_CATALOG_SUBTREE_KEYS.has(k) || k.startsWith("artwork") || k.startsWith("boxart")) {
                    continue;
                }
                const child = node[k];
                if (child && typeof child === "object") {
                    walk(child, depth + 1);
                }
            }
        };

        walk(root, 0);
        if (changed) {
            persistCatalogCache();
            syncDetailModalAdvisor();
            if (badgeEl && isWatchPage()) {
                renderBadge();
            }
        }
        return changed;
    }

    function scanSsrNetflixGlobals() {
        try {
            const nf = win.netflix;
            if (!nf || typeof nf !== "object") return;
            let changed = false;
            if (nf.falcorCache && nf.falcorCache.videos) {
                if (harvestFalcorVideosTable(nf.falcorCache.videos)) changed = true;
            }
            const models = nf.reactContext && nf.reactContext.models;
            if (models && typeof models === "object") {
                if (models.falcorCache && models.falcorCache.videos) {
                    if (harvestFalcorVideosTable(models.falcorCache.videos)) changed = true;
                }
                const gqlData = models.graphql && models.graphql.data;
                if (gqlData && typeof gqlData === "object") {
                    if (harvestApolloGraphqlCacheTable(gqlData)) changed = true;
                } else if (!models.falcorCache) {
                    if (harvestCatalogMetadata(models)) changed = true;
                }
            }
            if (changed) {
                persistCatalogCache();
                syncDetailModalAdvisor();
            }
        } catch (_) {}
    }

    const PTK_HEVC_4K = [
        "hevc-main10-L30-dash-cenc",
        "hevc-main10-L31-dash-cenc",
        "hevc-main10-L40-dash-cenc",
        "hevc-main10-L41-dash-cenc",
        "hevc-main10-L50-dash-cenc",
        "hevc-main10-L51-dash-cenc",
    ];

    const HDR10_HEVC_4K = [
        "hevc-hdr-main10-L30-dash-cenc-prk",
        "hevc-hdr-main10-L31-dash-cenc-prk",
        "hevc-hdr-main10-L40-dash-cenc-prk",
        "hevc-hdr-main10-L41-dash-cenc-prk",
        "hevc-hdr-main10-L50-dash-cenc-prk",
        "hevc-hdr-main10-L51-dash-cenc-prk",
    ];

    const DDPLUS_51_PROFILES = [
        "ddplus-2.0-dash",
        "ddplus-5.1-dash",
        "ddplus-5.1hq-dash",
    ];

    // Exact Cadmium runtime config overrides verified against Cadmium 6.0067.142.911 + msedge.dll 159.0.4402.78:
    // - forceAppendEncryptedStreamHeaderFirst: false -> prevents injecting 1793B 1280x720 Dee dummy header
    // - enableNonSeamlessTransitions: true + playreadySegmentTypesRequiringNonSeamlessTransitions -> matches Chrome
    //   Windows SL3000 (ene @ 155247) so mixed ad/bumper transitions restart MediaSource instead of triggering
    //   mfsvr.dll P010(0x0940) <-> NV12(0x0B40) HW_PROTECTED swapchain collision (0x887A0001)
    // - enableHevcPrkHwdrm: false -> blocks Clearlead (-prk-do) mid-stream NV12 -> P010 transitions
    // - microsoftScreenSizeFilterEnabled: false & enableResolutionVMAFStreamFilter: false -> uncaps 4K max VMAF/bitrate
    // - allowSmallSeekDelta: true -> ensures MediaElementASE.seek (@ 2690510) never skips small seek deltas
    // - enableKeySystemRestrictor: false & enableCachedErrors: false -> prevents Cadmium (@1983753/@2047225) from
    //   blacklisting PlayReady SL3000 into Widevine after transient stream/GPU errors (#148)
    const FORCED_CADMIUM_CONFIG = {
        minimumMajorOsVersionForHwdrm: 0,
        enableHevcPrkHwdrm: false,
        forceAppendEncryptedStreamHeaderFirst: false,
        enableNonSeamlessTransitions: true,
        playreadySegmentTypesRequiringNonSeamlessTransitions: [
            "paddingToContent",
            "paddingToAd",
            "contentToAd",
            "adToContent",
        ],
        microsoftScreenSizeFilterEnabled: false,
        enableResolutionVMAFStreamFilter: false,
        enableFullHdForHWDRM: true,
        deleteCachedManifestOnCreate: true,
        deleteCachedManifestOnPlayback: true,
        allowSmallSeekDelta: true,
        enableKeySystemRestrictor: false,
        enableCachedErrors: false,
        // Fix 3A (#163): block `/browse` VideoPreparer from prefetching un-rewritten Clearlead (`avc1 -> hev1`)
        // `/watch` manifests & background SL3000 LDL sessions into in-memory `cacheManager` while `!isWatchPage()`!
        prepareCadmium: false,
        enableLdlPrefetch: false,
        enableMediaPrefetch: false,
        enableManifestCache: false,
        acceptManifestOnPrepareItemParams: false,
        deleteOtherManifestCacheOnCreate: true,
        deleteOtherLdlCacheOnCreate: true,
    };

    function isWatchPage() {
        return !!(win.location && String(win.location.pathname || "").includes("/watch"));
    }

    function hasNativeDomTextContent(el) {
        if (!el) return false;
        if (Object.prototype.hasOwnProperty.call(el, "textContent")) return false;
        try {
            const proto = win.Node && win.Node.prototype;
            const d = proto && Object.getOwnPropertyDescriptor(proto, "textContent");
            return Boolean(d && typeof d.get === "function");
        } catch (_) {
            return false;
        }
    }

    function buildCompactHudText() {
        if (hasError) {
            return (
                errorBannerMsg ||
                "⚠️ 播放管线异常 · 按 Alt+Q 查看底层诊断或运行「Netflix_4K_控制中心.cmd」一键体检"
            );
        }
        if (hasWarning && warningBannerMsg) {
            return warningBannerMsg;
        }
        if (noticeBannerMsg) {
            return noticeBannerMsg;
        }
        if (liveVideoState && liveVideoState.vw > 0 && liveVideoState.vh > 0) {
            const { vw, vh, isStreamHdr } = liveVideoState;
            const resLabel =
                vw >= 3800 || vh >= 2100
                    ? "4K UHD (" + vw + "×" + vh + ")"
                    : vw >= 2500 || vh >= 1400
                      ? "QHD (" + vw + "×" + vh + ")"
                      : vw >= 1900 || vh >= 1000
                        ? "FHD 1080p (" + vw + "×" + vh + ")"
                        : vw + "×" + vh;
            const hdrDisp = isHdrDisplayActive();
            const pref = getRangePref();
            const watchCat = isWatchPage() ? lookupCatalogInfo(getActiveWatchVideoId()) : null;
            const catHasHdr = Boolean(watchCat && (watchCat.hasHDR || watchCat.hasDolbyVision));
            let rangeLabel;
            if (isStreamHdr) {
                rangeLabel = "HDR10";
            } else if (hdrDisp) {
                if (pref === "force_sdr" && catHasHdr) {
                    rangeLabel = "本片临时锁SDR流";
                } else if (pref === "force_sdr") {
                    rangeLabel = "本片临时锁SDR流";
                } else {
                    rangeLabel = "SDR母带";
                }
            } else if (watchCat) {
                rangeLabel = catHasHdr ? "SDR (支持HDR母带)" : "原生SDR";
            } else {
                rangeLabel = "SDR";
            }
            let audioLabel = "";
            if (lastAudioInfo) {
                const p = String(lastAudioInfo.profile || "");
                const ch = p.includes("atmos")
                    ? "Atmos"
                    : lastAudioInfo.channels || (p.includes("5.1") ? "5.1" : "2.0");
                const br = lastAudioInfo.bitrate ? Math.round(lastAudioInfo.bitrate) + "k" : "";
                audioLabel = br ? ch + " " + br : ch;
            }
            const drmLabel =
                activeKeySystem === "SL3000"
                    ? "SL3000"
                    : activeKeySystem && activeKeySystem !== "INIT"
                      ? activeKeySystem
                      : "DRM";
            return [resLabel, rangeLabel, audioLabel, drmLabel].filter(Boolean).join(" · ");
        }
        if (isWatchPage()) {
            return "Netflix 4K 引擎准备中… · " + (activeKeySystem === "SL3000" ? "SL3000" : "初始化");
        }
        return "Netflix 4K 引擎就绪 · " + (isHdrDisplayActive() ? "HDR10 桌面" : "SDR 桌面");
    }

    function applyBadgeVisualStyle() {
        if (!badgeEl) return;
        const accent = hasError ? "#ff6b6b" : hasWarning || noticeBannerMsg ? "#ffb84d" : "#00ff9d";
        badgeEl.style.color = accent;
        badgeEl.style.borderColor = accent;
        if (hudMode === "hidden") {
            badgeEl.style.display = "none";
            badgeEl.style.opacity = "0";
            badgeEl.style.pointerEvents = "none";
        } else {
            badgeEl.style.display = "block";
            if (badgeFullEl) {
                badgeFullEl.style.display = hudMode === "full" ? "block" : "none";
            }
            if (hudMode === "full") {
                badgeEl.style.opacity = "1";
                badgeEl.style.pointerEvents = "auto";
            }
        }
        if (!badgeEl.dataset) badgeEl.dataset = {};
        badgeEl.dataset.hudMode = hudMode;
        if (typeof badgeEl.setAttribute === "function") {
            try {
                badgeEl.setAttribute("data-hud-mode", hudMode);
            } catch (_) {}
        }
    }

    function isGpuFallbackActive() {
        return Boolean(
            isStartupGpuFallback ||
                !hasHevcMseSupport() ||
                (companionStatus && companionStatus.edge_gpu && companionStatus.edge_gpu.gl_disabled)
        );
    }

    function updateHudHdrActionRow() {
        if (!badgeActionsEl || !badgeHdrBtnEl) return;
        const dispSup = !companionStatus || !companionStatus.display || companionStatus.display.hdr_supported !== false;
        const hdrDisp = isHdrDisplayActive();
        const watchCat = isWatchPage() ? lookupCatalogInfo(getActiveWatchVideoId()) : null;
        const catHasHdr = Boolean(watchCat && (watchCat.hasHDR || watchCat.hasDolbyVision));
        const hasRangeMismatch = Boolean(
            isWatchPage() && !hasError && ((catHasHdr && !hdrDisp) || (watchCat && !catHasHdr && hdrDisp))
        );
        const showHdrControls = Boolean(companionApiOnline && dispSup);
        const showRestartBtn = Boolean(companionApiOnline && isGpuFallbackActive());

        badgeActionsEl.style.display = "flex";
        if (showHdrControls) {
            badgeHdrBtnEl.style.display = "inline-block";
            if (hdrSwitchInFlight) {
                badgeHdrBtnEl.textContent = "⏳ 正在切换 HDR/SDR…";
            } else if (hasRangeMismatch) {
                badgeHdrBtnEl.textContent = !hdrDisp
                    ? isAutoRestoreSdrHintEnabled()
                        ? "⚡ 一键开启 HDR (看完自动回 SDR)"
                        : "⚡ 一键开启 HDR"
                    : "⚡ 一键切回 SDR";
            } else {
                badgeHdrBtnEl.textContent = !hdrDisp ? "⚡ 切 HDR" : "⚡ 切 SDR";
            }
            badgeHdrBtnEl.style.border = hasRangeMismatch
                ? "1px solid #ffd166"
                : "1px solid rgba(255,255,255,0.28)";
            badgeHdrBtnEl.style.background = hasRangeMismatch
                ? "rgba(245,176,65,0.24)"
                : "rgba(255,255,255,0.10)";
            badgeHdrBtnEl.style.color = hasRangeMismatch ? "#fff3bf" : "#f1f3f5";
        } else {
            badgeHdrBtnEl.style.display = "none";
        }
        if (badgeAutoHdrBtnEl) {
            if (showHdrControls) {
                const autoOn = isAutoEnableHdrEnabled();
                badgeAutoHdrBtnEl.style.display = "inline-block";
                badgeAutoHdrBtnEl.textContent = prefsUpdateInFlight
                    ? "⏳ 保存中…"
                    : autoOn
                      ? "🤖 自动 HDR: 开"
                      : "👆 自动 HDR: 关";
                badgeAutoHdrBtnEl.style.border = autoOn
                    ? "1px solid rgba(0,255,157,0.55)"
                    : "1px solid rgba(255,255,255,0.25)";
                badgeAutoHdrBtnEl.style.background = autoOn
                    ? "rgba(0,255,157,0.15)"
                    : "rgba(255,255,255,0.08)";
                badgeAutoHdrBtnEl.style.color = autoOn ? "#d8fff0" : "#ced4da";
            } else {
                badgeAutoHdrBtnEl.style.display = "none";
            }
        }
        if (badgeDetailsBtnEl) {
            badgeDetailsBtnEl.style.display = "inline-block";
            badgeDetailsBtnEl.textContent = hudMode === "full" ? "📊 收起" : "📊 详情";
        }
        if (badgeRestartBtnEl) {
            if (showRestartBtn) {
                badgeRestartBtnEl.style.display = "inline-block";
                badgeRestartBtnEl.textContent = edgeRestartInFlight
                    ? "⏳ 正在重启 Netflix 恢复 4K 硬件加速…"
                    : "🔄 一键重启 Netflix 恢复 4K 硬件加速";
            } else {
                badgeRestartBtnEl.style.display = "none";
            }
        }
    }

    function trimLogHistoryCap() {
        if (logs.length <= MAX_LOG_ENTRIES) return;
        const keepPrefixes = [VERSION, "DPI:", "UAD:", "CFG:", "MKSA3000", "MK3000", "SL3000", "ERR:", "WARN:"];
        for (let i = 1; i < logs.length && logs.length > MAX_LOG_ENTRIES; i++) {
            const entry = String(logs[i] || "");
            if (!keepPrefixes.some((p) => entry === p || entry.startsWith(p))) {
                seen.delete(entry);
                logs.splice(i, 1);
                i--;
            }
        }
        while (logs.length > MAX_LOG_ENTRIES) {
            const dropped = logs.splice(1, 1)[0];
            if (dropped) seen.delete(dropped);
        }
    }

    function renderBadge() {
        if (!badgeEl) return;
        const compactText = buildCompactHudText();
        const fullText = logs.join(" | ");
        if (badgeCompactEl) {
            badgeCompactEl.textContent = compactText;
        }
        if (badgeFullEl) {
            badgeFullEl.textContent = fullText;
        }
        updateHudHdrActionRow();
        if (!badgeEl.dataset) badgeEl.dataset = {};
        badgeEl.dataset.compactText = compactText;
        badgeEl.dataset.fullText = fullText;
        if (!hasNativeDomTextContent(badgeEl)) {
            badgeEl.textContent = compactText + " || " + fullText;
        }
        applyBadgeVisualStyle();
    }

    function logStatus(msg, dedupe = false) {
        if (dedupe) {
            if (seen.has(msg)) return;
            seen.add(msg);
        }
        logs.push(msg);
        trimLogHistoryCap();
        renderBadge();
    }

    function upsertStatus(prefix, msg) {
        const idx = logs.findIndex((x) => typeof x === "string" && x.startsWith(prefix));
        if (idx !== -1) {
            if (logs[idx] === msg) return;
            seen.delete(logs[idx]);
            logs[idx] = msg;
        } else {
            logs.push(msg);
            trimLogHistoryCap();
        }
        renderBadge();
    }

    function clearFadeTimers() {
        if (fadeTimer !== null) {
            win.clearTimeout(fadeTimer);
            fadeTimer = null;
        }
        if (browseFadeTimer !== null) {
            win.clearTimeout(browseFadeTimer);
            browseFadeTimer = null;
        }
    }

    function scheduleAutoFadeAfterPlaying(delayMs = 6000) {
        clearFadeTimers();
        if (hasError || hasWarning || badgeHovering || hudMode === "full" || hudMode === "hidden") return;
        fadeTimer = win.setTimeout(() => {
            if (badgeEl && !hasError && !hasWarning && !badgeHovering && hudMode === "compact") {
                badgeEl.style.opacity = "0";
                badgeEl.style.pointerEvents = "none";
            }
        }, delayMs);
    }

    // Companion v3.1 (`127.0.0.1:18924`) Loopback Status Probe & Zero-UAC 1-Click HDR<->SDR Switch (#147)
    function fetchCompanionEndpoint(path, method, bodyObj, timeoutMs) {
        const P = win.Promise || Promise;
        if (!origFetch) return P.resolve(null);
        const ctrl = typeof win.AbortController === "function" ? new win.AbortController() : null;
        const tid =
            ctrl && timeoutMs > 0
                ? win.setTimeout(() => {
                      try {
                          ctrl.abort();
                      } catch (_) {}
                  }, timeoutMs)
                : null;
        const headers = { "X-Netflix-4K-Companion": COMPANION_HDR_HEADER };
        const init = {
            method,
            mode: "cors",
            headers,
        };
        if (ctrl) init.signal = ctrl.signal;
        if (bodyObj !== undefined) {
            headers["Content-Type"] = "application/json";
            init.body = origJsonStringify(bodyObj);
        }
        return origFetch(COMPANION_API_BASE + path, init)
            .then((resp) => {
                if (tid !== null) win.clearTimeout(tid);
                if (!resp || !resp.ok || typeof resp.text !== "function") return null;
                return resp.text().then((txt) => (txt ? origJsonParse(txt) : null));
            })
            .catch(() => {
                if (tid !== null) win.clearTimeout(tid);
                return null;
            });
    }

    function triggerCompanionOfflineWarning() {
        logStatus("WARN:COMPANION_OFFLINE", true);
        if (!isWatchPage() || hasError) return;
        hasWarning = true;
        isCompanionOfflineWarning = true;
        warningBannerMsg =
            "⚠️ 4K DComp 守护进程未运行 · 请双击「Netflix_4K_控制中心.cmd」一键恢复 (否则将触发 0x887A0001)";
        clearFadeTimers();
        if (hudMode === "hidden") {
            hudMode = "compact";
        }
        ensureBadgeVisible();
    }

    function probeCompanionStatus(force = false) {
        const P = win.Promise || Promise;
        if (!origFetch) return P.resolve(null);
        const now = nowMs();
        if (!force && companionProbeInFlight) return companionProbeInFlight;
        // ARCH-02d: Shorten companion status TTL from 10s -> 2.5s so GPU fallback is detected immediately
        if (!force && companionLastProbeTs > 0 && now - companionLastProbeTs < 2500) {
            return P.resolve(companionStatus);
        }
        companionLastProbeTs = now;
        const p = fetchCompanionEndpoint("/status", "GET", undefined, 800).then((data) => {
            companionProbeInFlight = null;
            if (data && data.ok) {
                const wasOffline = !companionApiOnline;
                companionApiOnline = true;
                companionOfflineDetected = false;
                companionStatus = data;
                if (isCompanionOfflineWarning) {
                    isCompanionOfflineWarning = false;
                    if (!hasError) {
                        hasWarning = false;
                        warningBannerMsg = "";
                    }
                }
                if (data.edge_gpu && data.edge_gpu.gl_disabled && isWatchPage()) {
                    triggerGpuFallbackError("COMPANION_GL_DISABLED");
                } else if (hasWarning && activeKeySystem !== "SL3000" && isWatchPage()) {
                    triggerSl2000DegradationWarning(activeKeySystem);
                }
                if (wasOffline && isWatchPage()) {
                    sendHdrLeaseHeartbeatIfActive();
                }
                if (isWatchPage()) {
                    evaluateWatchAutopilotHdr();
                }
                syncDetailModalAdvisor();
                if (badgeEl) renderBadge();
                return data;
            }
            companionApiOnline = false;
            companionOfflineDetected = true;
            triggerCompanionOfflineWarning();
            syncDetailModalAdvisor();
            if (badgeEl) renderBadge();
            return null;
        });
        companionProbeInFlight = p;
        return p;
    }

    function collectLiveVideoElements() {
        const set = new Set();
        for (const v of activeVideoEls) {
            if (v && !v.removed) set.add(v);
        }
        if (win.document && typeof win.document.querySelectorAll === "function") {
            try {
                const domVids = win.document.querySelectorAll("video") || [];
                for (let i = 0; i < domVids.length; i++) {
                    if (domVids[i] && !domVids[i].removed) set.add(domVids[i]);
                }
            } catch (_) {}
        }
        return Array.from(set);
    }

    // Collision A Root Fix (#176/#177/#178/#179):
    // Tear down `<video>` MSE sources & detach `MediaKeys` (`setMediaKeys(null)`) + wait `settleMs` (`250 ms`)
    // BEFORE `POST /hdr` invokes `DisplayConfigSetDeviceInfo`, guaranteeing `0` `MF_CDM` `FlipModePresent` calls
    // are in flight when the physical DisplayPort link flips between `BT.709` and `BT.2020 PQ` (`0` `0x887A0020`!).
    function releaseAllActiveMediaPipelines(settleMs = 250) {
        const P = win.Promise || Promise;
        const vids = collectLiveVideoElements();
        if (vids.length === 0) return P.resolve(false);

        const mkDetachJobs = [];
        for (let i = 0; i < vids.length; i++) {
            const v = vids[i];
            try {
                if (typeof v.pause === "function") v.pause();
            } catch (_) {}
            try {
                if (typeof v.removeAttribute === "function") {
                    v.removeAttribute("src");
                } else {
                    v.src = "";
                }
            } catch (_) {}
            try {
                if ("srcObject" in v) v.srcObject = null;
            } catch (_) {}
            try {
                if (typeof v.load === "function") v.load();
            } catch (_) {}
            try {
                const detachFn =
                    typeof v.setMediaKeys === "function"
                        ? v.setMediaKeys.bind(v)
                        : origSetMediaKeysFn
                          ? origSetMediaKeysFn.bind(v)
                          : null;
                if (detachFn) {
                    const dp = P.resolve(detachFn(null)).catch(() => {});
                    mkDetachJobs.push(dp);
                }
                v.__nf4kAttachedMk = null;
                v.__nf4kAttachedMkPromise = null;
                v.__nf4kHasMediaKeys = false;
                v.__nf4kMediaKeysResolved = false;
            } catch (_) {}
        }

        let detachTid = null;
        const waitDetach =
            mkDetachJobs.length > 0
                ? P.race([
                      P.all(mkDetachJobs),
                      new P((r) => {
                          detachTid = win.setTimeout(r, 300);
                      }),
                  ]).then(() => {
                      if (detachTid !== null) {
                          win.clearTimeout(detachTid);
                          detachTid = null;
                      }
                  })
                : P.resolve();
        if (!(settleMs > 0)) {
            return waitDetach.then(() => true);
        }
        return waitDetach.then(() => new P((r) => win.setTimeout(() => r(true), settleMs)));
    }

    function teardownActiveVideosSync() {
        const vids = collectLiveVideoElements();
        for (let i = 0; i < vids.length; i++) {
            const v = vids[i];
            try {
                if (typeof v.pause === "function") v.pause();
                if (typeof v.removeAttribute === "function") v.removeAttribute("src");
                else v.src = "";
                if ("srcObject" in v) v.srcObject = null;
                if (typeof v.load === "function") v.load();
                if (typeof v.setMediaKeys === "function") {
                    P_catchIgnore(v.setMediaKeys(null));
                } else if (origSetMediaKeysFn) {
                    P_catchIgnore(origSetMediaKeysFn.call(v, null));
                }
                v.__nf4kAttachedMk = null;
                v.__nf4kAttachedMkPromise = null;
                v.__nf4kHasMediaKeys = false;
                v.__nf4kMediaKeysResolved = false;
            } catch (_) {}
        }
    }

    function sendHdrLeaseHeartbeatIfActive() {
        const P = win.Promise || Promise;
        if (leaseHeartbeatInFlight || hdrSwitchInFlight || reloadingForHdrSwitch || !origFetch) {
            return P.resolve(null);
        }
        if (!isWatchPage() || !isHdrDisplayActive() || !isHdrLeaseArmedOrActive()) {
            return P.resolve(null);
        }
        if (!companionApiOnline) {
            if (!companionOfflineDetected && companionLastProbeTs === 0 && !companionProbeInFlight) {
                return probeCompanionStatus(false).then((st) =>
                    st && st.ok ? sendHdrLeaseHeartbeatIfActive() : null
                );
            }
            return P.resolve(null);
        }
        leaseHeartbeatInFlight = true;
        return fetchCompanionEndpoint(
            "/hdr/lease",
            "POST",
            {
                action: "heartbeat",
                session_id: leaseSessionId,
                platform: "netflix",
                content_range: shouldNegotiateHdrStream() ? "hdr" : "sdr",
                active: true,
            },
            1500
        ).then((res) => {
            leaseHeartbeatInFlight = false;
            if (res && res.ok) {
                companionApiOnline = true;
                companionOfflineDetected = false;
                if (res.hdr_lease) {
                    if (!companionStatus) companionStatus = { ok: true };
                    companionStatus.hdr_lease = res.hdr_lease;
                }
                return res;
            }
            companionApiOnline = false;
            companionOfflineDetected = true;
            return null;
        });
    }

    function releaseHdrLeaseViaCompanion(reason) {
        const P = win.Promise || Promise;
        if (!isHdrLeaseArmedOrActive()) return P.resolve(null);
        setLeaseArmedInSession(false);
        if (companionStatus && companionStatus.hdr_lease) {
            companionStatus.hdr_lease.active = false;
        }
        if (!origFetch) return P.resolve(null);
        return fetchCompanionEndpoint(
            "/hdr/lease",
            "POST",
            {
                action: "release",
                session_id: leaseSessionId,
                platform: "netflix",
                reason: reason || "leave_watch",
            },
            2000
        ).then((res) => {
            if (res && res.ok) {
                logStatus("HDR_LEASE:RELEASE:" + (reason || "leave_watch"));
                if (res.hdr_lease) {
                    if (!companionStatus) companionStatus = { ok: true };
                    companionStatus.hdr_lease = res.hdr_lease;
                }
                if (typeof res.hdr_enabled === "boolean") {
                    companionHdrOverride = Boolean(res.hdr_enabled);
                    companionHdrOverrideUntil = nowMs() + 1800;
                    if (companionStatus && companionStatus.display) {
                        companionStatus.display.hdr_enabled = Boolean(res.hdr_enabled);
                    }
                    syncDetailModalAdvisor();
                    if (badgeEl) renderBadge();
                }
            }
            return res;
        });
    }

    function releaseHdrLeaseOnPageUnload() {
        if (pageUnloadReleaseSent || reloadingForHdrSwitch || hdrSwitchInFlight) return;
        const onWatch = isWatchPage();
        if (onWatch ? !isHdrLeaseArmedOrActive() : !isLeaseArmedInSession()) return;
        pageUnloadReleaseSent = true;
        if (onWatch) {
            teardownActiveVideosSync();
        }
        if (!origFetch) return;
        try {
            const p = origFetch(COMPANION_API_BASE + "/hdr/lease", {
                method: "POST",
                mode: "cors",
                keepalive: true,
                headers: {
                    "Content-Type": "application/json",
                    "X-Netflix-4K-Companion": COMPANION_HDR_HEADER,
                },
                body: origJsonStringify({
                    action: "release",
                    session_id: leaseSessionId,
                    platform: "netflix",
                    reason: "pagehide",
                }),
            });
            P_catchIgnore(p);
        } catch (_) {}
    }

    function P_catchIgnore(p) {
        if (p && typeof p.catch === "function") {
            p.catch(() => {});
        }
    }

    function restartEdgeViaCompanion() {
        const P = win.Promise || Promise;
        if (edgeRestartInFlight || !origFetch) return P.resolve(false);
        edgeRestartInFlight = true;
        syncDetailModalAdvisor();
        if (badgeEl) renderBadge();
        const curHref = String((win.location && win.location.href) || "https://www.netflix.com/browse");
        return releaseAllActiveMediaPipelines(0)
            .then(() =>
                fetchCompanionEndpoint(
                    "/restart-edge",
                    "POST",
                    { return_url: curHref, prefer_pwa: true },
                    6000
                )
            )
            .then((res) => {
                edgeRestartInFlight = false;
                if (res && res.ok) {
                    logStatus("EDGE_RESTART_OK", true);
                    if (badgeEl) renderBadge();
                    return true;
                }
                if (badgeEl) renderBadge();
                return false;
            });
    }

    function toggleAutoEnableHdrViaCompanion() {
        const P = win.Promise || Promise;
        if (prefsUpdateInFlight || !origFetch) return P.resolve(false);
        const nextAuto = !isAutoEnableHdrEnabled();
        prefsUpdateInFlight = true;
        if (badgeEl) renderBadge();
        return fetchCompanionEndpoint("/prefs", "POST", { auto_enable_hdr: nextAuto }, 2500).then((res) => {
            prefsUpdateInFlight = false;
            if (res && res.ok) {
                companionApiOnline = true;
                if (!companionStatus) companionStatus = { ok: true };
                if (res.hdr_lease) {
                    companionStatus.hdr_lease = res.hdr_lease;
                } else {
                    if (!companionStatus.hdr_lease) companionStatus.hdr_lease = {};
                    companionStatus.hdr_lease.auto_enable_hdr = Boolean(
                        res.prefs && typeof res.prefs.auto_enable_hdr === "boolean"
                            ? res.prefs.auto_enable_hdr
                            : nextAuto
                    );
                }
                const finalAuto = isAutoEnableHdrEnabled();
                logStatus("PREF_AUTOPILOT:" + (finalAuto ? "ON" : "OFF"));
                syncDetailModalAdvisor();
                if (badgeEl) renderBadge();
                showTemporaryNoticeBanner(
                    finalAuto
                        ? "🤖 已开启「全自动傻瓜 HDR 模式」(看 HDR 片自动开 · 看完自动回 SDR)"
                        : "👆 已切换为「手动模式」(仅提示片源规格，点击按钮才切换 HDR)",
                    4500
                );
                if (finalAuto && isWatchPage()) {
                    evaluateWatchAutopilotHdr();
                }
                return true;
            }
            if (badgeEl) renderBadge();
            return false;
        });
    }

    function evaluateWatchAutopilotHdr() {
        if (!isWatchPage()) return false;
        const vid = getActiveWatchVideoId();
        if (!vid) return false;

        const prevActed = getAutopilotActedVid();
        if (prevActed && prevActed !== vid) {
            setAutopilotActedVid("");
        }
        const prevManual = getManualOverrideVid();
        if (prevManual && prevManual !== vid) {
            setManualOverrideVid("");
        }

        if (getAutopilotActedVid() === vid || getManualOverrideVid() === vid) {
            return false;
        }
        if (!companionApiOnline || hdrSwitchInFlight || reloadingForHdrSwitch || edgeRestartInFlight) {
            return false;
        }
        if (companionStatus && companionStatus.display && companionStatus.display.hdr_supported === false) {
            return false;
        }
        if (!isAutoEnableHdrEnabled()) {
            return false;
        }

        const info = lookupCatalogInfo(vid);
        if (!info) return false;

        const hasHdrMaster = Boolean(info.hasHDR || info.hasDolbyVision);
        const hdrDisp = isHdrDisplayActive();

        if (hasHdrMaster && !hdrDisp) {
            setAutopilotActedVid(vid);
            resetTransientForceSdr();
            logStatus("AUTOPILOT:HDR_ON:" + vid, true);
            showTemporaryNoticeBanner(
                "🤖 检测到 4K HDR 母带 · 正在全自动开启系统 HDR10（看完自动回 SDR）…",
                5000
            );
            switchWindowsHdrViaCompanion(true, "autopilot");
            return true;
        }

        if (!hasHdrMaster && info.source !== "manifest" && hdrDisp && isHdrLeaseArmedOrActive()) {
            setAutopilotActedVid(vid);
            logStatus("AUTOPILOT:SDR_RESTORE:" + vid, true);
            showTemporaryNoticeBanner(
                "🤖 当前为纯 SDR 片源 · 正在自动切回原生 SDR 桌面防发灰…",
                5000
            );
            switchWindowsHdrViaCompanion(false, "autopilot");
            return true;
        }

        return false;
    }

    function switchWindowsHdrViaCompanion(desiredEnable, triggerSource = "manual") {
        const P = win.Promise || Promise;
        if (hdrSwitchInFlight || !origFetch) return P.resolve(false);
        const wantHdr = typeof desiredEnable === "boolean" ? desiredEnable : !isHdrDisplayActive();
        const wasArmedBefore = isLeaseArmedInSession();
        const onWatchNow = isWatchPage();
        if (triggerSource === "manual") {
            const curVid = getCurrentScopedVideoId();
            if (curVid) {
                setManualOverrideVid(curVid);
            }
        }
        if (wantHdr) {
            resetTransientForceSdr();
        }
        hdrSwitchInFlight = true;
        setLeaseArmedInSession(wantHdr);
        syncDetailModalAdvisor();
        if (badgeEl) renderBadge();

        return releaseAllActiveMediaPipelines(250)
            .then(() => {
                const hdrPayload = wantHdr
                    ? {
                          enable: true,
                          acquire_lease: true,
                          session_id: leaseSessionId,
                          platform: "netflix",
                          pre_watch: !onWatchNow,
                      }
                    : {
                          enable: false,
                          release_lease: true,
                          session_id: leaseSessionId,
                          platform: "netflix",
                      };
                return fetchCompanionEndpoint("/hdr", "POST", hdrPayload, 9000);
            })
            .then((res) => {
                hdrSwitchInFlight = false;
                if (res && res.ok) {
                    companionApiOnline = true;
                    const finalHdr = Boolean(res.hdr_enabled);
                    if (!finalHdr) {
                        setLeaseArmedInSession(false);
                    }
                    companionHdrOverride = finalHdr;
                    companionHdrOverrideUntil = nowMs() + 1800;
                    recordRecentHdrSwitchTimestamp();
                    if (!companionStatus) companionStatus = { ok: true };
                    if (!companionStatus.display) companionStatus.display = {};
                    companionStatus.display.hdr_enabled = finalHdr;
                    if (res.hdr_lease) {
                        companionStatus.hdr_lease = res.hdr_lease;
                    } else if (!finalHdr && companionStatus.hdr_lease) {
                        companionStatus.hdr_lease.active = false;
                    }
                    if (res.edge_gpu) {
                        companionStatus.edge_gpu = res.edge_gpu;
                        if (res.edge_gpu.gl_disabled && isWatchPage()) {
                            triggerGpuFallbackError("POST_HDR_GL_DISABLED");
                        }
                    }
                    if (finalHdr) {
                        resetTransientForceSdr();
                    }
                    logStatus(
                        (triggerSource === "autopilot" ? "HDR_AUTO:" : "HDR_1CLICK:") + (finalHdr ? "ON" : "OFF")
                    );
                    syncDetailModalAdvisor();
                    if (badgeEl) renderBadge();
                    const autoRestoreMsg = finalHdr && isAutoRestoreSdrHintEnabled();
                    if (isWatchPage()) {
                        reloadingForHdrSwitch = true;
                        showTemporaryNoticeBanner(
                            "⏳ 显示器已切屏 · 正在等待 HDCP 2.2 硬件握手就绪后自动续播 4K…",
                            6500
                        );
                        return waitForPlayReadyHdcpAndHdrSettled(finalHdr, 5500).then((hdcpRes) => {
                            logStatus(
                                "HDCP22_WAIT:" +
                                    (hdcpRes.settled ? "OK" : "TIMEOUT") +
                                    ":" +
                                    Math.round(hdcpRes.elapsedMs) +
                                    "ms"
                            );
                            try {
                                if (win.location && typeof win.location.reload === "function") {
                                    reloadingForHdrSwitch = true;
                                    win.location.reload();
                                }
                            } catch (_) {}
                            win.setTimeout(() => {
                                reloadingForHdrSwitch = false;
                            }, 1500);
                            return true;
                        });
                    } else {
                        showTemporaryNoticeBanner(
                            finalHdr
                                ? autoRestoreMsg
                                    ? "✨ 系统 HDR10 已一键开启 (退出观影自动回 SDR) · 点击播放直达 4K HDR10"
                                    : "✨ 系统 HDR10 已一键开启 · 点击播放直达 4K HDR10"
                                : "🎬 已一键切回原生 SDR 桌面 · 色准最佳",
                            4000
                        );
                    }
                    return true;
                }
                if (wantHdr && !wasArmedBefore) {
                    setLeaseArmedInSession(false);
                }
                companionApiOnline = false;
                syncDetailModalAdvisor();
                if (badgeEl) renderBadge();
                showTemporaryNoticeBanner(
                    "💡 守护进程未响应一键切换：请运行「Netflix_4K_控制中心.cmd」按 [4] 升级守护进程，或按 Win+Alt+B 切换",
                    6000
                );
                return false;
            });
    }

    function triggerGpuFallbackError(reasonTag) {
        hasError = true;
        hasWarning = false;
        isCompanionOfflineWarning = false;
        warningBannerMsg = "";
        errorBannerMsg = companionApiOnline
            ? "⚠️ Edge GPU 硬件加速已崩溃降级 (当前兼容 1080p)：请点击下方「🔄 一键重启 Netflix 恢复 4K 硬件加速」(或输入 edge://restart)"
            : "⚠️ Edge GPU 硬件加速已崩溃降级 (1080p)：请在地址栏输入 edge://restart 回车或运行控制中心 [6] 重启恢复 4K SL3000";
        clearFadeTimers();
        if (hudMode === "hidden") {
            hudMode = "compact";
        }
        logStatus("ERR:GPU_FALLBACK(RUN_edge://restart):" + (reasonTag || "GL_DISABLED"), true);
        ensureBadgeVisible();
    }

    function triggerSl2000DegradationWarning(ksName) {
        if (!isWatchPage() || hasError) return;
        if (
            !hasHevcMseSupport() ||
            (companionStatus && companionStatus.edge_gpu && companionStatus.edge_gpu.gl_disabled)
        ) {
            triggerGpuFallbackError("MSE_NO_HEVC");
            return;
        }
        const label = ksName === "WV" ? "Widevine" : "SL2000";
        hasWarning = true;
        const attachedVirt =
            companionStatus && companionStatus.virtual_displays
                ? Number(companionStatus.virtual_displays.attached_desktop_outputs) || 0
                : -1;
        if (attachedVirt > 0) {
            warningBannerMsg =
                "⚠️ 远程虚拟屏幕连接中，受硬件 HDCP 保护已自动切换 " +
                label +
                " (1080p 防黑屏兼容模式)；断开虚拟屏后按 F5 恢复 4K";
        } else {
            warningBannerMsg =
                "⚠️ 当前会话降级为 " +
                label +
                " (1080p)：请运行「Netflix_4K_控制中心.cmd」一键体检或按 F5 刷新恢复 4K";
        }
        clearFadeTimers();
        if (hudMode === "hidden") {
            hudMode = "compact";
        }
        logStatus("WARN:SL2000_VIRTUAL_DISPLAY_HINT", true);
        ensureBadgeVisible();
        probeCompanionStatus(false);
    }

    function showTemporaryNoticeBanner(msg, durationMs = 6000) {
        if (hasError) return;
        noticeBannerMsg = msg;
        if (noticeTimer !== null) {
            win.clearTimeout(noticeTimer);
            noticeTimer = null;
        }
        if (hudMode === "hidden") {
            hudMode = "compact";
        }
        ensureBadgeVisible();
        noticeTimer = win.setTimeout(() => {
            noticeTimer = null;
            noticeBannerMsg = "";
            renderBadge();
            if (!hasError && !hasWarning && hudMode === "compact") {
                scheduleAutoFadeAfterPlaying(3000);
            }
        }, durationMs);
    }

    function findDetailModalMetadataContainer() {
        const doc = win.document;
        if (!doc) return null;
        if (typeof doc.querySelector === "function") {
            try {
                const hit = doc.querySelector(
                    '.previewModal--detailsMetadata-info [data-uia="videoMetadata--container"], ' +
                        '.detail-modal .previewModal--detailsMetadata-left [data-uia="videoMetadata--container"]'
                );
                if (hit) return hit;
            } catch (_) {}
        }
        // Pure tree-walker fallback for lightweight DOM mocks without CSS selector engine
        const root = doc.body || doc.documentElement;
        if (!root) return null;
        let found = null;
        const walk = (el, inDetailsInfo, inDetailModal, inDetailsLeft, inExcluded) => {
            if (!el || found || el.removed) return;
            const hasCls = (c) => hasElementClass(el, c);
            const excluded = inExcluded || hasCls("mini-modal") || hasCls("moreLikeThis--container");
            if (excluded) return;
            const nowInfo = inDetailsInfo || hasCls("previewModal--detailsMetadata-info");
            const nowModal = inDetailModal || hasCls("detail-modal");
            const nowLeft = inDetailsLeft || hasCls("previewModal--detailsMetadata-left");
            const uia = typeof el.getAttribute === "function" ? el.getAttribute("data-uia") : "";
            if (uia === "videoMetadata--container" && (nowInfo || (nowModal && nowLeft))) {
                found = el;
                return;
            }
            const kids = el.children || [];
            for (let i = 0; i < kids.length; i++) {
                walk(kids[i], nowInfo, nowModal, nowLeft, excluded);
                if (found) return;
            }
        };
        walk(root, false, false, false, false);
        return found;
    }

    function buildTitleMasterSpecLabel(info) {
        const hasHdrMaster = Boolean(info.hasHDR || info.hasDolbyVision);
        if (hasHdrMaster && info.hasUltraHD) return "4K HDR10 + 4K SDR";
        if (hasHdrMaster) return "1080p HDR10 + SDR";
        if (info.hasUltraHD) return "仅 4K SDR (无HDR母带)";
        if (info.hasHD) return "仅 1080p SDR (无4K/HDR母带)";
        return "仅 SD SDR (无4K/HDR母带)";
    }

    function subtreeContainsVideoElement(root, depth = 0) {
        if (!root || depth > 5) return false;
        if (String(root.tagName || "").toUpperCase() === "VIDEO") return true;
        const kids = root.children || [];
        for (let i = 0; i < kids.length; i++) {
            if (subtreeContainsVideoElement(kids[i], depth + 1)) return true;
        }
        return false;
    }

    function suppressLegacyDuplicateScriptDom(extraContainer) {
        if (legacyDomCheckInFlight) return false;
        const doc = win.document;
        if (!doc) return false;
        legacyDomCheckInFlight = true;
        let detected = false;
        try {
            const foundNodes = [];
            const pushUnique = (el) => {
                if (!el || el.removed || foundNodes.includes(el)) return;
                if (el.id === LEGACY_PREROLL_STAGE_ID && subtreeContainsVideoElement(el, 0)) {
                    detected = true;
                    return;
                }
                foundNodes.push(el);
            };
            if (typeof doc.getElementById === "function") {
                pushUnique(doc.getElementById(LEGACY_DIAG_PILL_ID));
                pushUnique(doc.getElementById(LEGACY_TITLE_ADVISOR_ID));
                pushUnique(doc.getElementById(LEGACY_PREROLL_STAGE_ID));
            }
            const scanDirectKids = (parent) => {
                const kids = (parent && parent.children) || [];
                for (let i = 0; i < kids.length; i++) {
                    const ch = kids[i];
                    if (
                        ch &&
                        !ch.removed &&
                        (ch.id === LEGACY_DIAG_PILL_ID ||
                            ch.id === LEGACY_TITLE_ADVISOR_ID ||
                            ch.id === LEGACY_PREROLL_STAGE_ID)
                    ) {
                        pushUnique(ch);
                    }
                }
            };
            scanDirectKids(doc.body);
            scanDirectKids(extraContainer);

            for (let i = 0; i < foundNodes.length; i++) {
                const legacyEl = foundNodes[i];
                detected = true;
                try {
                    if (legacyEl.style) {
                        legacyEl.style.display = "none";
                        legacyEl.style.opacity = "0";
                        legacyEl.style.pointerEvents = "none";
                    }
                    if (typeof legacyEl.remove === "function") {
                        legacyEl.remove();
                    } else if (legacyEl.parentNode && typeof legacyEl.parentNode.removeChild === "function") {
                        legacyEl.parentNode.removeChild(legacyEl);
                    }
                    legacyEl.removed = true;
                } catch (_) {}
            }
            if (detected && !legacyDuplicateScriptWarned) {
                legacyDuplicateScriptWarned = true;
                logStatus("WARN:LEGACY_V27_DUPLICATE", true);
                showTemporaryNoticeBanner(
                    "💡 检测到旧版 v2.7 油猴脚本同时启用，请在 Tampermonkey 面板关闭或删除旧版脚本避免冲突",
                    10000
                );
            }
        } finally {
            legacyDomCheckInFlight = false;
        }
        return detected;
    }

    function syncDetailModalAdvisor() {
        const doc = win.document;
        if (!doc || !doc.body || typeof doc.createElement !== "function") return;
        const metaContainer = findDetailModalMetadataContainer();
        if (!metaContainer) {
            suppressLegacyDuplicateScriptDom(null);
            return;
        }

        suppressLegacyDuplicateScriptDom(metaContainer);
        probeCompanionStatus(false);

        let pill = null;
        const existingKids = metaContainer.children || [];
        for (let i = 0; i < existingKids.length; i++) {
            if (existingKids[i] && existingKids[i].id === "nf4k-sl3000-title-advisor" && !existingKids[i].removed) {
                pill = existingKids[i];
                break;
            }
        }

        const modalVid = getDetailModalVideoId(metaContainer);
        let info = lookupCatalogInfo(modalVid);
        if (!info && modalVid) {
            scanSsrNetflixGlobals();
            extractModalVideoIdAndFiberCatalog(metaContainer);
            info = lookupCatalogInfo(modalVid);
        }

        const hdrDisp = isHdrDisplayActive();
        const pref = getRangePref();
        const hdrSupByMonitor =
            !companionStatus || !companionStatus.display || companionStatus.display.hdr_supported !== false;

        if (!modalVid || !info) {
            // If Companion 1-click API is online or a modal is open awaiting deferred GraphQL badges, show standby pill
            if (!companionApiOnline && !modalVid) {
                if (pill && typeof pill.remove === "function") {
                    try {
                        pill.remove();
                    } catch (_) {}
                }
                return;
            }
        }

        const hasHdrMaster = Boolean(info && (info.hasHDR || info.hasDolbyVision));
        const specText = info ? buildTitleMasterSpecLabel(info) : "读取片源母带中…";

        let headlineText;
        let borderCol;
        let textCol;
        let bgCol;
        if (!info) {
            headlineText = "🎬 片源规格: " + specText + " · 当前桌面: " + (hdrDisp ? "HDR10" : "SDR");
            borderCol = "rgba(255,255,255,0.32)";
            textCol = "#dee2e6";
            bgCol = "rgba(18,22,28,0.84)";
        } else if (hasHdrMaster && !hdrDisp) {
            headlineText =
                "🌟 片源规格: " +
                specText +
                (companionApiOnline && hdrSupByMonitor
                    ? " · 可一键开启 HDR (或按 Win+Alt+B 开 HDR 观看)"
                    : " · 建议按 Win+Alt+B 开 HDR 观看");
            borderCol = "#f5b041";
            textCol = "#ffd166";
            bgCol = "rgba(40,28,8,0.86)";
        } else if (hasHdrMaster && hdrDisp && pref === "force_sdr") {
            headlineText = "🎛️ 片源规格: " + specText + " · 已手动锁 4K SDR 流";
            borderCol = "#4dabf7";
            textCol = "#74c0fc";
            bgCol = "rgba(10,26,44,0.86)";
        } else if (hasHdrMaster && hdrDisp) {
            headlineText = "✨ 片源规格: " + specText + " · 当前 HDR 已就绪";
            borderCol = "#00ff9d";
            textCol = "#00ff9d";
            bgCol = "rgba(8,32,22,0.86)";
        } else if (!hasHdrMaster && !hdrDisp) {
            headlineText = "🎬 片源规格: " + specText + " · 当前 SDR 色准最佳";
            borderCol = "rgba(0,255,157,0.55)";
            textCol = "#96f2d7";
            bgCol = "rgba(10,26,24,0.80)";
        } else {
            headlineText =
                "🎬 片源规格: " +
                specText +
                (companionApiOnline
                    ? " · 追求纯黑可一键切回 SDR (或按 Win+Alt+B)"
                    : " · 追求纯黑可按 Win+Alt+B 切回 SDR");
            borderCol = "#ffd166";
            textCol = "#ffe066";
            bgCol = "rgba(38,30,10,0.84)";
        }

        let labelSpan = null;
        let hdrSwitchBtn = null;
        let toggleBtn = null;
        let restartEdgeBtn = null;
        if (!pill) {
            pill = doc.createElement("div");
            pill.id = "nf4k-sl3000-title-advisor";
            labelSpan = doc.createElement("span");
            labelSpan.id = "nf4k-sl3000-title-advisor-text";

            hdrSwitchBtn = doc.createElement("button");
            hdrSwitchBtn.id = "nf4k-sl3000-hdr-switch-btn";
            if (typeof hdrSwitchBtn.setAttribute === "function") {
                hdrSwitchBtn.setAttribute("type", "button");
            }
            const onHdrSwitchClick = (ev) => {
                if (ev && ev.__nf4kHandledHdrClick) return;
                if (ev) ev.__nf4kHandledHdrClick = true;
                if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
                if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
                switchWindowsHdrViaCompanion(!isHdrDisplayActive(), "manual");
            };
            hdrSwitchBtn.onclick = onHdrSwitchClick;
            if (typeof hdrSwitchBtn.addEventListener === "function") {
                hdrSwitchBtn.addEventListener("click", onHdrSwitchClick);
            }

            toggleBtn = doc.createElement("button");
            toggleBtn.id = "nf4k-sl3000-range-toggle";
            if (typeof toggleBtn.setAttribute === "function") {
                toggleBtn.setAttribute("type", "button");
            }
            const onRangeToggleClick = (ev) => {
                if (ev && ev.__nf4kHandledToggle) return;
                if (ev) ev.__nf4kHandledToggle = true;
                if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
                if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
                toggleRangePref("advisor_click");
            };
            toggleBtn.onclick = onRangeToggleClick;
            if (typeof toggleBtn.addEventListener === "function") {
                toggleBtn.addEventListener("click", onRangeToggleClick);
            }

            restartEdgeBtn = doc.createElement("button");
            restartEdgeBtn.id = "nf4k-sl3000-restart-edge-btn";
            if (typeof restartEdgeBtn.setAttribute === "function") {
                restartEdgeBtn.setAttribute("type", "button");
            }
            const onRestartEdgeClick = (ev) => {
                if (ev && ev.__nf4kHandledRestartClick) return;
                if (ev) ev.__nf4kHandledRestartClick = true;
                if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
                if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
                restartEdgeViaCompanion();
            };
            restartEdgeBtn.onclick = onRestartEdgeClick;
            if (typeof restartEdgeBtn.addEventListener === "function") {
                restartEdgeBtn.addEventListener("click", onRestartEdgeClick);
            }

            metaContainer.appendChild(pill);
            pill.appendChild(labelSpan);
            pill.appendChild(hdrSwitchBtn);
            pill.appendChild(toggleBtn);
            pill.appendChild(restartEdgeBtn);
        } else {
            const pk = pill.children || [];
            labelSpan = pk.find((c) => c && c.id === "nf4k-sl3000-title-advisor-text") || pk[0];
            hdrSwitchBtn = pk.find((c) => c && c.id === "nf4k-sl3000-hdr-switch-btn");
            toggleBtn = pk.find((c) => c && c.id === "nf4k-sl3000-range-toggle");
            restartEdgeBtn = pk.find((c) => c && c.id === "nf4k-sl3000-restart-edge-btn");
        }

        pill.style.cssText =
            "display:inline-flex;align-items:center;gap:8px;flex-wrap:wrap;margin:4px 0 4px 6px;" +
            "padding:3px 10px;border-radius:6px;font:600 12px/1.4 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
            "border:1px solid " +
            borderCol +
            ";color:" +
            textCol +
            ";background:" +
            bgCol +
            ";";

        if (labelSpan) {
            labelSpan.textContent = headlineText;
        }

        let hdrBtnText = "";
        if (hdrSwitchBtn) {
            const showHdrBtn = Boolean(
                companionApiOnline && hdrSupByMonitor && (!info || hasHdrMaster || hdrDisp)
            );
            if (showHdrBtn) {
                if (hdrSwitchInFlight) {
                    hdrBtnText = "⏳ 正在切换显示器…";
                } else if (!hdrDisp) {
                    hdrBtnText = isAutoRestoreSdrHintEnabled()
                        ? "⚡ 一键开启系统 HDR (退出自动回 SDR)"
                        : "⚡ 一键开启系统 HDR";
                } else if (info && !hasHdrMaster) {
                    hdrBtnText = "⚡ 一键切回原生 SDR";
                } else {
                    hdrBtnText = "⚡ 切回系统 SDR";
                }
                hdrSwitchBtn.textContent = hdrBtnText;
                const primaryAccent = (hasHdrMaster && !hdrDisp) || (info && !hasHdrMaster && hdrDisp);
                hdrSwitchBtn.style.cssText =
                    "display:inline-block;cursor:pointer;padding:1px 9px;border-radius:4px;" +
                    "font:700 11px/1.35 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
                    (primaryAccent
                        ? "border:1px solid #ffd166;background:rgba(245,176,65,0.25);color:#fff3bf;"
                        : "border:1px solid rgba(255,255,255,0.32);background:rgba(255,255,255,0.10);color:#f1f3f5;");
            } else {
                hdrSwitchBtn.textContent = "";
                hdrSwitchBtn.style.display = "none";
            }
        }

        let btnText = "";
        if (toggleBtn) {
            if (info && hasHdrMaster) {
                btnText =
                    pref === "force_sdr"
                        ? "本片流偏好: 临时锁SDR (点此恢复自动HDR)"
                        : "本片流偏好: 自动HDR (点此临时锁SDR)";
                toggleBtn.textContent = btnText;
                toggleBtn.style.cssText =
                    "display:inline-block;cursor:pointer;padding:1px 8px;border-radius:4px;" +
                    "font:600 11px/1.35 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
                    "border:1px solid rgba(255,255,255,0.35);background:rgba(255,255,255,0.10);color:#ffffff;";
            } else {
                toggleBtn.textContent = "";
                toggleBtn.style.display = "none";
            }
        }

        if (restartEdgeBtn) {
            if (companionApiOnline && isGpuFallbackActive()) {
                restartEdgeBtn.textContent = edgeRestartInFlight
                    ? "⏳ 正在重启恢复 4K…"
                    : "🔄 一键重启 Netflix 恢复 4K 硬件加速";
                restartEdgeBtn.style.cssText =
                    "display:inline-block;cursor:pointer;padding:1px 9px;border-radius:4px;" +
                    "font:700 11px/1.35 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
                    "border:1px solid #ff6b6b;background:rgba(255,107,107,0.22);color:#ffe3e3;";
            } else {
                restartEdgeBtn.textContent = "";
                restartEdgeBtn.style.display = "none";
            }
        }

        if (!pill.dataset) pill.dataset = {};
        pill.dataset.videoId = modalVid || "";
        pill.dataset.hasHdrMaster = String(hasHdrMaster);
        pill.dataset.specText = specText;
        pill.dataset.rangePref = pref;
        pill.dataset.headlineText = headlineText;
        if (typeof pill.setAttribute === "function") {
            try {
                pill.setAttribute("data-video-id", modalVid || "");
                pill.setAttribute("data-has-hdr-master", String(hasHdrMaster));
                pill.setAttribute("data-range-pref", pref);
            } catch (_) {}
        }
        if (!hasNativeDomTextContent(pill)) {
            pill.textContent = [headlineText, hdrBtnText, btnText].filter(Boolean).join(" | ");
        }
    }

    function isMutationInsideOwnUi(target) {
        let cur = target;
        let depth = 0;
        while (cur && depth++ < 8) {
            const id = cur.id;
            if (
                id === "nf4k-sl3000-diag-pill" ||
                id === "nf4k-sl3000-title-advisor" ||
                id === "nf4k-sl3000-preroll-stage" ||
                id === LEGACY_DIAG_PILL_ID ||
                id === LEGACY_TITLE_ADVISOR_ID ||
                id === LEGACY_PREROLL_STAGE_ID
            ) {
                return true;
            }
            cur = cur.parentElement || cur.parentNode;
        }
        return false;
    }

    function scheduleSyncDetailModalAdvisor() {
        if (isWatchPage() || advisorSyncScheduled) return;
        const elapsed = nowMs() - lastAdvisorSyncTs;
        advisorSyncScheduled = true;
        const run = () => {
            advisorSyncScheduled = false;
            advisorThrottleTimer = null;
            lastAdvisorSyncTs = nowMs();
            if (!isWatchPage()) {
                syncDetailModalAdvisor();
            }
        };
        if (elapsed >= 120 || lastAdvisorSyncTs === 0) {
            if (typeof win.requestAnimationFrame === "function") {
                win.requestAnimationFrame(run);
            } else {
                win.setTimeout(run, 16);
            }
        } else {
            advisorThrottleTimer = win.setTimeout(run, Math.max(16, 120 - elapsed));
        }
    }

    function disconnectAdvisorBodyObserver() {
        if (advisorThrottleTimer !== null) {
            win.clearTimeout(advisorThrottleTimer);
            advisorThrottleTimer = null;
        }
        advisorSyncScheduled = false;
        if (advisorObserver) {
            try {
                advisorObserver.disconnect();
            } catch (_) {}
            advisorObserver = null;
        }
    }

    function ensureAdvisorBodyObserver() {
        if (isWatchPage()) {
            disconnectAdvisorBodyObserver();
            return;
        }
        if (advisorObserver || !win.document || !win.document.body || typeof win.MutationObserver !== "function") {
            return;
        }
        try {
            advisorObserver = new win.MutationObserver((mutations) => {
                if (isWatchPage()) {
                    disconnectAdvisorBodyObserver();
                    return;
                }
                if (Array.isArray(mutations) && mutations.length > 0) {
                    let hasExternal = false;
                    for (let i = 0; i < mutations.length; i++) {
                        if (!isMutationInsideOwnUi(mutations[i] && mutations[i].target)) {
                            hasExternal = true;
                            break;
                        }
                    }
                    if (!hasExternal) return;
                }
                scheduleSyncDetailModalAdvisor();
            });
            advisorObserver.observe(win.document.body, { childList: true, subtree: true });
        } catch (_) {}
    }

    function clearFatalDomWatchdogs() {
        while (fatalDomPollTimers.length > 0) {
            const tid = fatalDomPollTimers.pop();
            win.clearTimeout(tid);
        }
    }

    function reportCadmiumFatalError(rawCode) {
        const cleaned = String(rawCode || "").trim();
        const m = cleaned.match(/\b([DMWU]?\d{4}-\d{4}(?:-[0-9A-Fa-f]{8})?|[EDMWU]\d{2,4})\b/i);
        const codeStr = (m && m[1]) || cleaned;
        if (!codeStr) return;
        // Never overwrite an already-captured specific error code (e.g. `E100` or `D7353-5101`) with generic `CLCS_PLAYBACK_ERR` (#168 Item 3)
        if (/^CLCS_/i.test(codeStr) && lastSpecificCadmiumErrorCode) {
            ensureBadgeVisible();
            return;
        }
        if (!/^CLCS_/i.test(codeStr)) {
            lastSpecificCadmiumErrorCode = codeStr;
        }
        if (!hasHevcMseSupport() || isGpuFallbackActive()) {
            triggerGpuFallbackError("WATCH_ERR_" + codeStr);
            return;
        }
        // Layer-3 Self-Healing Transient-HDCP `E100` / `D7111-1331` Auto-Retry:
        // If `/watch` booted mid-DisplayPort-mode-change before HDCP 2.2 Type 1 finished re-authenticating
        // (`!bootHdcp22Ready`, or within 15s of an HDR/SDR switch, or live HDCP 2.2 probe is currently down),
        // wait for `hdcp=2` x2 `"probably"` and reload AT MOST ONCE per videoId!
        if (isWatchPage() && !hdcpE100RetryInFlight && /^(?:E100|D7111-1331)$/i.test(codeStr)) {
            const curVid = getActiveWatchVideoId() || "__watch__";
            const liveHdcpDown = probePlayReadyHdcp22Once(isHdrDisplayActive()) === false;
            if (
                getHdcpE100RetryVid() !== curVid &&
                (!bootHdcp22Ready || isWithinRecentHdrSwitchWindow(15000) || liveHdcpDown)
            ) {
                hdcpE100RetryInFlight = true;
                setHdcpE100RetryVid(curVid);
                reloadingForHdrSwitch = true;
                hasError = false;
                errorBannerMsg = "";
                logStatus("HDCP22_E100_AUTO_RETRY:" + curVid, true);
                showTemporaryNoticeBanner(
                    "🔄 切屏期间显示器 HDCP 2.2 握手刚完成 · 正在自动重试恢复 4K 播放…",
                    6500
                );
                releaseAllActiveMediaPipelines(100)
                    .then(() => waitForPlayReadyHdcpAndHdrSettled(isHdrDisplayActive(), 5500))
                    .then((hdcpRes) => {
                        logStatus(
                            "HDCP22_RETRY_READY:" +
                                (hdcpRes.settled ? "OK" : "TIMEOUT") +
                                ":" +
                                Math.round(hdcpRes.elapsedMs) +
                                "ms"
                        );
                        try {
                            if (win.location && typeof win.location.reload === "function") {
                                reloadingForHdrSwitch = true;
                                win.location.reload();
                            }
                        } catch (_) {}
                        win.setTimeout(() => {
                            reloadingForHdrSwitch = false;
                            hdcpE100RetryInFlight = false;
                        }, 1500);
                    });
                return;
            }
        }
        hasError = true;
        hasWarning = false;
        isCompanionOfflineWarning = false;
        if (companionOfflineDetected && !companionApiOnline && /887A0001|7353|7361/i.test(codeStr)) {
            errorBannerMsg =
                "⚠️ 4K DComp 守护进程未运行导致报错 (" +
                codeStr +
                ") · 请双击「Netflix_4K_控制中心.cmd」启动守护进程后按 F5";
        } else {
            errorBannerMsg =
                "⚠️ 捕获播放器错误 (" +
                codeStr +
                ") · 请按 F5 刷新重试或运行「Netflix_4K_控制中心.cmd」一键体检 (Alt+Q 查看详情)";
        }
        clearFadeTimers();
        if (hudMode === "hidden") hudMode = "compact";
        logStatus("ERR:CADMIUM:" + codeStr, true);
        ensureBadgeVisible();
        probeCompanionStatus(true);
    }

    function findWatchFatalErrorCodeInDom() {
        const doc = win.document;
        if (!doc) return "";
        const domErrRe =
            /(?:錯誤碼|错误码|Error Code)[：:\s]*\b([EDMWU]\d{2,4}(?:-\d{4}(?:-[0-9A-Fa-f]{8})?)?)\b|\b([DMWU]\d{4}-\d{4}(?:-[0-9A-Fa-f]{8})?|\d{4}-\d{4})\b/i;
        if (typeof doc.querySelector === "function") {
            try {
                const errNode = doc.querySelector(
                    '.error-page--content--errorCode, .watch-video--error-view, .error-page.player, [data-uia="error-page-code"]'
                );
                if (errNode && errNode.textContent) {
                    const m = String(errNode.textContent).match(domErrRe);
                    if (m && (m[1] || m[2])) return m[1] || m[2];
                }
            } catch (_) {}
        }
        const root = doc.body || doc.documentElement;
        if (!root) return "";
        let foundCode = "";
        const walk = (el, depth) => {
            if (!el || foundCode || depth > 14 || el.removed) return;
            const uia = typeof el.getAttribute === "function" ? el.getAttribute("data-uia") : "";
            if (
                uia === "error-page-code" ||
                hasElementClass(el, "error-page--content--errorCode") ||
                hasElementClass(el, "watch-video--error-view") ||
                hasElementClass(el, "error-page")
            ) {
                const txt = String(el.textContent || "");
                const m = txt.match(domErrRe);
                if (m && (m[1] || m[2])) {
                    foundCode = m[1] || m[2];
                    return;
                }
            }
            const kids = el.children || [];
            for (let i = 0; i < kids.length && !foundCode; i++) {
                walk(kids[i], depth + 1);
            }
        };
        walk(root, 0);
        return foundCode;
    }

    function inspectWatchFatalErrorDom() {
        if (!isWatchPage() || hasError) return;
        const codeStr = findWatchFatalErrorCodeInDom();
        if (codeStr) {
            reportCadmiumFatalError(codeStr);
        }
    }

    function armWatchFatalErrorWatchdogs() {
        clearFatalDomWatchdogs();
        if (!isWatchPage()) return;
        for (const delay of [2500, 6000, 11000]) {
            const tid = win.setTimeout(() => {
                if (isWatchPage() && !hasError && !(liveVideoState && liveVideoState.vw > 0 && liveVideoState.playing)) {
                    inspectWatchFatalErrorDom();
                }
            }, delay);
            fatalDomPollTimers.push(tid);
        }
    }

    function toggleRangePref(_source) {
        const cur = getRangePref();
        const next = setRangePref(cur === "force_sdr" ? "auto" : "force_sdr");
        upsertStatus("PREF:", next === "force_sdr" ? "PREF:FORCE_SDR" : "PREF:AUTO_HDR");
        syncDetailModalAdvisor();
        renderBadge();
        if (isWatchPage()) {
            if (isHdrDisplayActive()) {
                reloadingForHdrSwitch = true;
                showTemporaryNoticeBanner(
                    next === "force_sdr"
                        ? "🎛️ 已切换为「强制 4K SDR 流」· 正在刷新重新拉流…"
                        : "✨ 已恢复「自动优先 4K HDR10 流」· 正在刷新重新拉流…",
                    4000
                );
                win.setTimeout(() => {
                    try {
                        if (win.location && typeof win.location.reload === "function") {
                            reloadingForHdrSwitch = true;
                            win.location.reload();
                        }
                    } catch (_) {}
                    win.setTimeout(() => {
                        reloadingForHdrSwitch = false;
                    }, 1500);
                }, 300);
            } else {
                showTemporaryNoticeBanner(
                    next === "force_sdr"
                        ? "🎛️ 已锁定 SDR 流模式 (开启系统 HDR 时也将播放 4K SDR 版)"
                        : "💡 已恢复 HDR 自动模式 · 若片源支持 HDR，按 Win+Alt+B 开系统 HDR 后按 F5 即可拉取 HDR10",
                    6000
                );
            }
        }
        return next;
    }

    function checkSpaRouteTransition() {
        const curPath = String((win.location && win.location.pathname) || "");
        const curFull = curPath + String((win.location && win.location.search) || "");
        const fullChanged = curFull !== lastKnownFullRoute;
        lastKnownFullRoute = curFull;
        if (curPath === lastKnownPathname) {
            if (fullChanged) {
                syncDetailModalAdvisor();
            }
            return;
        }
        const wasWatchPath = lastKnownPathname.includes("/watch");
        lastKnownPathname = curPath;
        const nowWatchPath = curPath.includes("/watch");
        reloadingForHdrSwitch = false;
        pageUnloadReleaseSent = false;
        resetTransientForceSdr();

        if (nowWatchPath) {
            const nextWatchVid = getActiveWatchVideoId();
            const prevActed = getAutopilotActedVid();
            if (prevActed && prevActed !== nextWatchVid) {
                setAutopilotActedVid("");
            }
            const prevManual = getManualOverrideVid();
            if (prevManual && prevManual !== nextWatchVid) {
                setManualOverrideVid("");
            }
        } else {
            setAutopilotActedVid("");
            setManualOverrideVid("");
            setHdcpE100RetryVid("");
        }

        // Collision B Root Fix (#178 §2.2) + HDR Lease Auto-Restore SDR on `/watch -> /browse`:
        // cleanly close `/watch` `<video>` & `MF_CDM` swapchain and release active HDR lease!
        if (wasWatchPath && !nowWatchPath) {
            teardownActiveVideosSync();
            removePrerollStageIfEmpty(true);
            if (isHdrLeaseArmedOrActive()) {
                releaseHdrLeaseViaCompanion("leave_watch");
            }
        } else if (prerollStageEl && !prerollStageEl.removed) {
            applyPrerollStageLayout(prerollStageEl, nowWatchPath);
            removePrerollStageIfEmpty(false);
        }
        pruneStaleVideos();

        hasError = Boolean(isStartupGpuFallback);
        lastSpecificCadmiumErrorCode = "";
        errorBannerMsg = isStartupGpuFallback
            ? "⚠️ Edge 硬件加速异常降级 (Widevine)：地址栏输入 edge://restart 重启浏览器即可恢复 4K"
            : "";
        hasWarning = false;
        isCompanionOfflineWarning = false;
        warningBannerMsg = "";
        noticeBannerMsg = "";
        if (noticeTimer !== null) {
            win.clearTimeout(noticeTimer);
            noticeTimer = null;
        }
        lastVideoInfo = null;
        lastAudioInfo = null;
        liveVideoState = null;
        cachedNativeAtmos = null;
        cachedNativeAtmosTs = 0;

        const persistentPrefixes = [
            VERSION,
            "DPI:",
            "UAD:",
            "CFG:",
            "fne:",
            "DDP:",
            "MKSA3000_OK",
            "MK3000_OK",
            "SL3000_OK",
            "DRM:",
            "ERR:GPU_FALLBACK",
        ];
        for (let i = logs.length - 1; i >= 0; i--) {
            const entry = String(logs[i] || "");
            const keep = persistentPrefixes.some((p) => entry === p || entry.startsWith(p));
            if (!keep) {
                seen.delete(entry);
                logs.splice(i, 1);
            }
        }

        clearFadeTimers();
        clearFatalDomWatchdogs();
        if (nowWatchPath) {
            disconnectAdvisorBodyObserver();
            evaluateWatchAutopilotHdr();
            probeCompanionStatus(true).then(() => {
                sendHdrLeaseHeartbeatIfActive();
                evaluateWatchAutopilotHdr();
            });
            armWatchFatalErrorWatchdogs();
        } else {
            ensureAdvisorBodyObserver();
        }
        if (badgeEl) {
            if (nowWatchPath) {
                if (isGpuFallbackActive()) {
                    triggerGpuFallbackError("SPA_WATCH_NO_HEVC");
                } else if (companionOfflineDetected && !companionApiOnline) {
                    triggerCompanionOfflineWarning();
                } else if (activeKeySystem !== "SL3000" && activeKeySystem !== "INIT") {
                    triggerSl2000DegradationWarning(activeKeySystem);
                } else {
                    // Never auto-fade HUD before `<video>` actually fires `playing` (#163 §3.4: 9s fade hid 10s D7353-5101!)
                    ensureBadgeVisible();
                }
            } else if (hudMode === "compact" && !hasError) {
                renderBadge();
                scheduleAutoFadeAfterPlaying(3000);
            } else {
                renderBadge();
            }
        }
        if (!nowWatchPath) {
            syncDetailModalAdvisor();
        }
    }

    function ensureLatticeStyleInjected() {
        if (latticeStyleEl || !win.document) return;
        const target = win.document.head || win.document.documentElement;
        if (!target || typeof target.appendChild !== "function") return;
        try {
            const st = win.document.createElement("style");
            st.id = "nf4k-sl3000-video-lattice-css";
            st.textContent =
                'video[data-nf4k-quantized="1"]{' +
                "position:absolute!important;object-fit:fill!important;transform:none!important;" +
                "margin:0px!important;max-width:none!important;max-height:none!important;" +
                "}" +
                "#nf4k-sl3000-preroll-stage>div,#nf4k-sl3000-preroll-stage>div>div{" +
                "width:100%!important;height:100%!important;position:relative!important;" +
                "display:block!important;visibility:visible!important;opacity:1!important;transform:none!important;" +
                "}";
            target.appendChild(st);
            latticeStyleEl = st;
        } catch (_) {}
    }

    function ensureBadgeVisible() {
        if (!badgeEl) {
            mountBadge();
        }
        suppressLegacyDuplicateScriptDom(null);
        if (badgeEl) {
            if (hudMode !== "hidden") {
                badgeEl.style.display = "block";
                badgeEl.style.opacity = "1";
                badgeEl.style.pointerEvents = "auto";
            }
            renderBadge();
        }
    }

    function cycleHudMode() {
        if (!badgeEl) {
            mountBadge();
        }
        if (!badgeEl) return;
        clearFadeTimers();
        if (hudMode === "compact" && badgeEl.style.opacity === "0") {
            badgeEl.style.display = "block";
            badgeEl.style.opacity = "1";
            badgeEl.style.pointerEvents = "auto";
            renderBadge();
            if (!hasError && !hasWarning && liveVideoState && liveVideoState.vw > 0) {
                scheduleAutoFadeAfterPlaying(6000);
            }
            return;
        }
        if (hudMode === "compact") {
            hudMode = "full";
        } else if (hudMode === "full") {
            hudMode = "hidden";
        } else {
            hudMode = "compact";
            badgeEl.style.opacity = "1";
            badgeEl.style.pointerEvents = "auto";
            if (!hasError && !hasWarning && liveVideoState && liveVideoState.vw > 0) {
                scheduleAutoFadeAfterPlaying(6000);
            }
        }
        renderBadge();
    }

    function mountBadge() {
        if (badgeEl || !win.document || !win.document.body) return;
        badgeEl = win.document.createElement("div");
        badgeEl.id = "nf4k-sl3000-diag-pill";
        badgeEl.style.cssText =
            "position:fixed;top:12px;right:14px;z-index:2147483647;background:rgba(10,14,18,0.84);" +
            "backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);" +
            "color:#00ff9d;font:600 12.5px/1.45 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
            "padding:7px 13px;border:1px solid #00ff9d;border-radius:8px;max-width:84vw;word-break:break-all;" +
            "cursor:pointer;opacity:1;display:block;transition:opacity 0.55s ease;" +
            "box-shadow:0 4px 16px rgba(0,0,0,0.55);";
        badgeEl.title = "点击按钮切换自动 HDR / 详情 · 鼠标移至右上角自动唤醒胶囊";
        if (typeof badgeEl.addEventListener === "function") {
            badgeEl.addEventListener("mouseenter", () => {
                badgeHovering = true;
                clearFadeTimers();
                if (badgeEl && hudMode !== "hidden") {
                    badgeEl.style.opacity = "1";
                    badgeEl.style.pointerEvents = "auto";
                }
            });
            badgeEl.addEventListener("mouseleave", () => {
                badgeHovering = false;
                if (!hasError && !hasWarning && hudMode === "compact") {
                    scheduleAutoFadeAfterPlaying(4500);
                }
            });
        }

        badgeCompactEl = win.document.createElement("div");
        badgeCompactEl.id = "nf4k-sl3000-hud-compact";
        badgeCompactEl.style.cssText = "white-space:normal;letter-spacing:0.2px;";

        badgeFullEl = win.document.createElement("div");
        badgeFullEl.id = "nf4k-sl3000-hud-full";
        badgeFullEl.style.cssText =
            "display:none;margin-top:5px;padding-top:5px;border-top:1px solid rgba(255,255,255,0.16);" +
            "font:11.5px/1.4 Consolas,Monaco,monospace;opacity:0.92;";

        badgeActionsEl = win.document.createElement("div");
        badgeActionsEl.id = "nf4k-sl3000-hud-actions";
        badgeActionsEl.style.cssText =
            "display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:5px;padding-top:4px;" +
            "border-top:1px solid rgba(255,255,255,0.14);";

        badgeHdrBtnEl = win.document.createElement("button");
        badgeHdrBtnEl.id = "nf4k-sl3000-hud-hdr-btn";
        if (typeof badgeHdrBtnEl.setAttribute === "function") {
            badgeHdrBtnEl.setAttribute("type", "button");
        }
        badgeHdrBtnEl.style.cssText =
            "cursor:pointer;padding:2px 9px;border-radius:4px;" +
            "font:700 11.5px/1.35 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
            "border:1px solid #ffd166;background:rgba(245,176,65,0.22);color:#fff3bf;";
        const onHudHdrClick = (ev) => {
            if (ev && ev.__nf4kHandledHudHdr) return;
            if (ev) ev.__nf4kHandledHudHdr = true;
            if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
            if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
            switchWindowsHdrViaCompanion(!isHdrDisplayActive(), "manual");
        };
        badgeHdrBtnEl.onclick = onHudHdrClick;
        if (typeof badgeHdrBtnEl.addEventListener === "function") {
            badgeHdrBtnEl.addEventListener("click", onHudHdrClick);
        }

        badgeAutoHdrBtnEl = win.document.createElement("button");
        badgeAutoHdrBtnEl.id = "nf4k-sl3000-hud-autopilot-btn";
        if (typeof badgeAutoHdrBtnEl.setAttribute === "function") {
            badgeAutoHdrBtnEl.setAttribute("type", "button");
        }
        badgeAutoHdrBtnEl.style.cssText =
            "display:none;cursor:pointer;padding:2px 9px;border-radius:4px;" +
            "font:600 11.5px/1.35 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
            "border:1px solid rgba(0,255,157,0.55);background:rgba(0,255,157,0.15);color:#d8fff0;";
        const onHudAutoHdrClick = (ev) => {
            if (ev && ev.__nf4kHandledHudAuto) return;
            if (ev) ev.__nf4kHandledHudAuto = true;
            if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
            if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
            toggleAutoEnableHdrViaCompanion();
        };
        badgeAutoHdrBtnEl.onclick = onHudAutoHdrClick;
        if (typeof badgeAutoHdrBtnEl.addEventListener === "function") {
            badgeAutoHdrBtnEl.addEventListener("click", onHudAutoHdrClick);
        }

        badgeDetailsBtnEl = win.document.createElement("button");
        badgeDetailsBtnEl.id = "nf4k-sl3000-hud-details-btn";
        if (typeof badgeDetailsBtnEl.setAttribute === "function") {
            badgeDetailsBtnEl.setAttribute("type", "button");
        }
        badgeDetailsBtnEl.style.cssText =
            "display:inline-block;cursor:pointer;padding:2px 9px;border-radius:4px;" +
            "font:600 11.5px/1.35 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
            "border:1px solid rgba(255,255,255,0.28);background:rgba(255,255,255,0.10);color:#e9ecef;";
        const onHudDetailsClick = (ev) => {
            if (ev && ev.__nf4kHandledHudDetails) return;
            if (ev) ev.__nf4kHandledHudDetails = true;
            if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
            if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
            clearFadeTimers();
            hudMode = hudMode === "full" ? "compact" : "full";
            if (badgeEl) {
                badgeEl.style.display = "block";
                badgeEl.style.opacity = "1";
                badgeEl.style.pointerEvents = "auto";
            }
            renderBadge();
            if (hudMode === "compact" && !hasError && !hasWarning && !badgeHovering) {
                scheduleAutoFadeAfterPlaying(4500);
            }
        };
        badgeDetailsBtnEl.onclick = onHudDetailsClick;
        if (typeof badgeDetailsBtnEl.addEventListener === "function") {
            badgeDetailsBtnEl.addEventListener("click", onHudDetailsClick);
        }

        badgeRestartBtnEl = win.document.createElement("button");
        badgeRestartBtnEl.id = "nf4k-sl3000-hud-restart-btn";
        if (typeof badgeRestartBtnEl.setAttribute === "function") {
            badgeRestartBtnEl.setAttribute("type", "button");
        }
        badgeRestartBtnEl.style.cssText =
            "display:none;cursor:pointer;padding:2px 10px;border-radius:4px;" +
            "font:700 11.5px/1.35 'Segoe UI',system-ui,'Microsoft YaHei UI',sans-serif;" +
            "border:1px solid #ff6b6b;background:rgba(255,107,107,0.24);color:#ffe3e3;";
        const onHudRestartClick = (ev) => {
            if (ev && ev.__nf4kHandledHudRestart) return;
            if (ev) ev.__nf4kHandledHudRestart = true;
            if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
            if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
            restartEdgeViaCompanion();
        };
        badgeRestartBtnEl.onclick = onHudRestartClick;
        if (typeof badgeRestartBtnEl.addEventListener === "function") {
            badgeRestartBtnEl.addEventListener("click", onHudRestartClick);
        }

        badgeEl.onclick = () => {
            clearFadeTimers();
            if (hudMode === "full") {
                hudMode = "compact";
                renderBadge();
            } else if (badgeEl) {
                badgeEl.style.opacity = "0";
                badgeEl.style.pointerEvents = "none";
            }
        };
        // Mount `badgeEl` on `document.body` BEFORE appending child HUD spans (`children[0]` = compact,
        // `children[1]` = full, `children[2]` = actions) so `appendedChildren[0]` & `children[1]` invariants hold!
        win.document.body.appendChild(badgeEl);
        badgeEl.appendChild(badgeCompactEl);
        badgeEl.appendChild(badgeFullEl);
        badgeEl.appendChild(badgeActionsEl);
        badgeActionsEl.appendChild(badgeAutoHdrBtnEl);
        badgeActionsEl.appendChild(badgeHdrBtnEl);
        badgeActionsEl.appendChild(badgeDetailsBtnEl);
        badgeActionsEl.appendChild(badgeRestartBtnEl);
        renderBadge();
        suppressLegacyDuplicateScriptDom(null);
        ensureLatticeStyleInjected();
        ensureAdvisorBodyObserver();
        scanSsrNetflixGlobals();
        if (!isWatchPage()) {
            syncDetailModalAdvisor();
        } else {
            armWatchFatalErrorWatchdogs();
        }
        probeCompanionStatus(false).then(() => {
            if (isWatchPage()) {
                sendHdrLeaseHeartbeatIfActive();
                evaluateWatchAutopilotHdr();
            }
        });

        if (browseFadeTimer === null && fadeTimer === null && !hasError && !hasWarning) {
            browseFadeTimer = win.setTimeout(() => {
                if (badgeEl && !hasError && !hasWarning && !isWatchPage() && fadeTimer === null && hudMode === "compact") {
                    badgeEl.style.opacity = "0";
                    badgeEl.style.pointerEvents = "none";
                }
            }, 3000);
        }
    }

    function isHdrDisplayActive() {
        if (companionHdrOverride !== null) {
            if (nowMs() <= companionHdrOverrideUntil) {
                return companionHdrOverride;
            }
            companionHdrOverride = null;
        }
        try {
            if (win.matchMedia) {
                if (win.matchMedia("(dynamic-range: high)").matches) return true;
                if (win.matchMedia("(video-dynamic-range: high)").matches) return true;
            }
        } catch (_) {}
        if (
            companionApiOnline &&
            companionStatus &&
            companionStatus.display &&
            typeof companionStatus.display.hdr_enabled === "boolean"
        ) {
            return Boolean(companionStatus.display.hdr_enabled);
        }
        return false;
    }

    function hasMseCodecSupport(mime) {
        try {
            return !!(
                win.MediaSource &&
                typeof win.MediaSource.isTypeSupported === "function" &&
                win.MediaSource.isTypeSupported(mime)
            );
        } catch (_) {
            return false;
        }
    }

    function hasHevcMseSupport() {
        if (!win.MediaSource || typeof win.MediaSource.isTypeSupported !== "function") {
            return true;
        }
        return Boolean(
            hasMseCodecSupport('video/mp4; codecs="hev1.1.6.L93.B0"') ||
                hasMseCodecSupport('video/mp4; codecs="hev1.2.4.L153.B0"') ||
                hasMseCodecSupport('video/mp4; codecs="hvc1.1.6.L93.B0"')
        );
    }

    function hasEc3Support() {
        return hasMseCodecSupport('audio/mp4; codecs="ec-3"');
    }

    let cachedNativeAtmos = null;
    let cachedNativeAtmosTs = 0;
    function hasNativeDolbyAtmosSupport() {
        const now = nowMs();
        // Re-check every 5s (or on SPA route reset) so newly activated Dolby Access / Atmos for Headphones unlocks live!
        if (cachedNativeAtmos !== null && now - cachedNativeAtmosTs < 5000) {
            return cachedNativeAtmos;
        }
        cachedNativeAtmosTs = now;
        try {
            if (origMsWithFeatures) {
                const res = origMsWithFeatures(
                    "com.microsoft.playready.recommendation.3000",
                    'video/mp4; codecs="hev1.1.6.L93.B0,ec-3"; features="audio-endpoint-codec=DD+JOC"'
                );
                cachedNativeAtmos = res === "probably";
                return cachedNativeAtmos;
            }
        } catch (_) {}
        cachedNativeAtmos = false;
        return false;
    }

    function hasXheaacSupport() {
        return hasMseCodecSupport('audio/mp4; codecs="mp4a.40.42"');
    }

    function updateLiveVideoReadout(videoEl) {
        if (!videoEl) return;
        checkSpaRouteTransition();
        const vw = Number(videoEl.videoWidth) || 0;
        const vh = Number(videoEl.videoHeight) || 0;
        const vBr = lastVideoInfo && lastVideoInfo.bitrate ? Math.round(lastVideoInfo.bitrate) + "k" : "?k";
        const aBr = lastAudioInfo && lastAudioInfo.bitrate ? Math.round(lastAudioInfo.bitrate) + "k" : "";
        const ms = videoEl.__nf4kMediaSource;
        const sb = ms && ms.__nf4kVideoSb;
        const isStreamHdr = Boolean(
            (sb && sb.__nf4kInitIsHdr10) ||
                (ms && ms.__nf4kInitIsHdr10) ||
                videoEl.__nf4kInitIsHdr10 ||
                (lastVideoInfo && /^hevc-hdr-/i.test(lastVideoInfo.profile || ""))
        );
        liveVideoState = { vw, vh, isStreamHdr };
        const rangeTag = isStreamHdr ? "HDR10" : "SDR";
        const ksTag = activeKeySystem || "NONE";
        const resPart = vw > 0 && vh > 0 ? vw + "x" + vh : "init";
        const ratePart = aBr ? vBr + "+" + aBr : vBr;
        if (isWatchPage() && activeKeySystem !== "SL3000" && activeKeySystem !== "INIT") {
            triggerSl2000DegradationWarning(activeKeySystem);
        }
        ensureBadgeVisible();
        upsertStatus("LIVE:", "LIVE:" + resPart + "@" + ratePart + "[" + ksTag + ":" + rangeTag + "]");
    }

    function gcdInt(a, b) {
        let x = Math.abs(a) | 0;
        let y = Math.abs(b) | 0;
        while (y !== 0) {
            const t = x % y;
            x = y;
            y = t;
        }
        return x || 1;
    }

    function lcmInt(a, b) {
        if (!a || !b) return 1;
        return Math.abs((a / gcdInt(a, b)) * b);
    }

    // Continued-fraction rational DPR solver (`1 <= q <= maxDenom`) across ALL Windows DPI scales
    // (`100%`, `125%`, `150%`, `175%`, `200%`, `225%`, `250%`, `300%`) and fractional OS DPI x browser zoom
    // products (`75%`, `80%`, `112.5%`, `133.33%` `4/3`, `137.5%` `11/8`).
    function rationalizeDpr(dprVal, maxDenom = 64) {
        const x = Number(dprVal) > 0.25 ? Number(dprVal) : 1;
        let p0 = 0;
        let q0 = 1;
        let p1 = 1;
        let q1 = 0;
        let rem = x;
        for (let i = 0; i < 16; i++) {
            const a = Math.floor(rem + 1e-12);
            const p2 = a * p1 + p0;
            const q2 = a * q1 + q0;
            if (q2 > maxDenom) {
                const k = Math.floor((maxDenom - q0) / q1);
                if (k > 0) {
                    const cp = k * p1 + p0;
                    const cq = k * q1 + q0;
                    if (Math.abs(x - cp / cq) < Math.abs(x - p1 / q1)) {
                        p1 = cp;
                        q1 = cq;
                    }
                }
                break;
            }
            p0 = p1;
            q0 = q1;
            p1 = p2;
            q1 = q2;
            const frac = rem - a;
            if (Math.abs(x - p1 / q1) <= 1e-4 || frac <= 1e-9) break;
            rem = 1 / frac;
        }
        const g = gcdInt(p1, q1);
        return { p: p1 / g, q: q1 / g };
    }

    function computePhysical4PxCssSteps(dprVal) {
        const { p, q } = rationalizeDpr(dprVal, 64);
        const cssStep = (4 * q) / gcdInt(4, p);
        return { p, q, cssStep, posStep: q, dprExact: p / q };
    }

    function computeCoupledAspectLattice(vw, vh, dprVal) {
        const { p, q, cssStep, posStep, dprExact } = computePhysical4PxCssSteps(dprVal);
        const safeVw = vw > 0 ? Math.round(vw) : 16;
        const safeVh = vh > 0 ? Math.round(vh) : 9;
        const gAr = gcdInt(safeVw, safeVh);
        const arW = safeVw / gAr;
        const arH = safeVh / gAr;
        const step4 = lcmInt(4 / gcdInt(4, arW), 4 / gcdInt(4, arH));
        const stepDpr = lcmInt(p / gcdInt(p, arW * q), p / gcdInt(p, arH * q));
        const jStep = lcmInt(step4, stepDpr);
        const unitPhysW = arW * jStep;
        const unitPhysH = arH * jStep;
        const unitCssW = (unitPhysW * q) / p;
        const unitCssH = (unitPhysH * q) / p;
        return {
            p,
            q,
            cssStep,
            posStep,
            dprExact,
            safeVw,
            safeVh,
            arW,
            arH,
            step4,
            unitPhysW,
            unitPhysH,
            unitCssW,
            unitCssH,
        };
    }

    function isElementConnected(el) {
        if (!el) return false;
        if (typeof el.isConnected === "boolean") return el.isConnected;
        const doc = win.document;
        let cur = el;
        let depth = 0;
        while (cur && depth++ < 64) {
            if (doc && (cur === doc || cur === doc.body || cur === doc.documentElement || cur === doc.head)) {
                return true;
            }
            cur = cur.parentElement || cur.parentNode;
        }
        return false;
    }

    // §3.1 Probe <video> Isolation:
    // Cadmium's `addSourceBufferCache` (@ 2184750) creates a throwaway `document.createElement("video")` with
    // `parentElement === null` and never calls `setMediaKeys`. Real playback `<video>` (`addVideoElementToDom`
    // @ 2697320) is mounted inside `Playback.rootElement` (`parentElement !== null`) and receives `setMediaKeys`.
    function isRealPlaybackVideo(videoEl) {
        if (!videoEl || videoEl.tagName !== "VIDEO") return false;
        return Boolean(videoEl.parentElement || videoEl.parentNode || videoEl.__nf4kHasMediaKeys);
    }

    function isInsidePrerollStage(el) {
        if (!el || !prerollStageEl) return false;
        let cur = el;
        let depth = 0;
        while (cur && depth++ < 16) {
            if (cur === prerollStageEl) return true;
            cur = cur.parentElement || cur.parentNode;
        }
        return false;
    }

    const activeVideoEls = new Set();
    const observedParents = new WeakMap();

    function getInlineStyleProp(style, prop) {
        if (!style) return "";
        if (typeof style.getPropertyValue === "function") {
            const v = style.getPropertyValue(prop);
            if (typeof v === "string" && v.length > 0) return v;
        }
        const camel = prop.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        if (typeof style[prop] === "string" && style[prop].length > 0) return style[prop];
        return typeof style[camel] === "string" ? style[camel] : "";
    }

    function getInlineStylePrio(style, prop) {
        if (!style || typeof style.getPropertyPriority !== "function") return "";
        return style.getPropertyPriority(prop) || "";
    }

    function setInlineStyleProp(style, prop, val, prio) {
        if (!style) return;
        const camel = prop.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        if (typeof style.setProperty === "function") {
            style.setProperty(prop, val, prio || "");
            if (style[camel] === undefined || style[camel] === "") {
                try {
                    style[camel] = val;
                } catch (_) {}
            }
        } else {
            try {
                style[camel] = val;
                if (camel !== prop) style[prop] = val;
            } catch (_) {}
        }
    }

    function clearInlineStyleProp(style, prop) {
        if (!style) return;
        const camel = prop.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        if (typeof style.removeProperty === "function") {
            try {
                style.removeProperty(prop);
            } catch (_) {}
        }
        try {
            if (style[prop]) style[prop] = "";
            if (style[camel]) style[camel] = "";
        } catch (_) {}
    }

    function hasElementClass(el, clsName) {
        if (!el || !clsName) return false;
        try {
            if (el.classList && typeof el.classList.contains === "function") {
                return el.classList.contains(clsName);
            }
            if (typeof el.className === "string") {
                return (" " + el.className + " ").includes(" " + clsName + " ");
            }
        } catch (_) {}
        return false;
    }

    function readContainerMetrics(parent) {
        if (!parent) return { cw: 0, ch: 0, scaleX: 1, scaleY: 1, rectLeft: 0, rectTop: 0 };
        // When staged inside #nf4k-sl3000-preroll-stage, non-/watch uses 1 exact DPI-aware 16:9 lattice unit
        // (`128x72` CSS = `192x108` phys at 150%; `256x144` CSS = `320x180` phys at 125%; `448x252` phys at 175%)
        // while /watch uses 100vw x 100vh viewport dimensions.
        if (isInsidePrerollStage(parent)) {
            if (!isWatchPage()) {
                const stLat = computeCoupledAspectLattice(16, 9, win.devicePixelRatio || 1);
                return { cw: stLat.unitCssW, ch: stLat.unitCssH, scaleX: 1, scaleY: 1, rectLeft: 0, rectTop: 0 };
            }
            const docEl = win.document && win.document.documentElement;
            const vw = Number(win.innerWidth || (docEl && docEl.clientWidth)) || 0;
            const vh = Number(win.innerHeight || (docEl && docEl.clientHeight)) || 0;
            if (vw > 0 && vh > 0) {
                return { cw: vw, ch: vh, scaleX: 1, scaleY: 1, rectLeft: 0, rectTop: 0 };
            }
        }
        let rectW = 0;
        let rectH = 0;
        let rectLeft = 0;
        let rectTop = 0;
        if (typeof parent.getBoundingClientRect === "function") {
            try {
                const r = parent.getBoundingClientRect();
                if (r && r.width > 0 && r.height > 0) {
                    rectW = Number(r.width);
                    rectH = Number(r.height);
                    rectLeft = Number(r.left) || 0;
                    rectTop = Number(r.top) || 0;
                }
            } catch (_) {}
        }
        const localW = Number(parent.clientWidth || parent.offsetWidth) || 0;
        const localH = Number(parent.clientHeight || parent.offsetHeight) || 0;
        let cw = rectW > 0 ? rectW : localW;
        let ch = rectH > 0 ? rectH : localH;
        // Pre-display fallback (#38/#41): when parent container is `display: none` or detached (`0x0`),
        // fall back to viewport CSS dimensions (or 128x72 on non-/watch if staged).
        if (!(cw > 0 && ch > 0)) {
            const docEl = win.document && win.document.documentElement;
            cw = Number(win.innerWidth || (docEl && docEl.clientWidth)) || 0;
            ch = Number(win.innerHeight || (docEl && docEl.clientHeight)) || 0;
            rectLeft = 0;
            rectTop = 0;
            return { cw, ch, scaleX: 1, scaleY: 1, rectLeft, rectTop };
        }
        const scaleX = rectW > 0 && localW > 0 ? rectW / localW : 1;
        const scaleY = rectH > 0 && localH > 0 ? rectH / localH : 1;
        return { cw, ch, scaleX, scaleY, rectLeft, rectTop };
    }

    // §3.3 Akira `updateVideoAspect()` & `removeAttribute("style")` Inline Style Armor
    function armorVideoInlineStyle(videoEl) {
        if (!videoEl || !videoEl.style || videoEl.style.__nf4kStyleArmored) return;
        const style = videoEl.style;
        const proto = Object.getPrototypeOf(style);
        const guardedProps = [
            ["width", "width"],
            ["height", "height"],
            ["left", "left"],
            ["top", "top"],
            ["transform", "transform"],
            ["objectFit", "object-fit"],
        ];
        for (const [camel, kebab] of guardedProps) {
            try {
                let protoDesc = null;
                let pCur = proto;
                while (pCur && pCur !== Object.prototype && !protoDesc) {
                    protoDesc = Object.getOwnPropertyDescriptor(pCur, camel);
                    pCur = Object.getPrototypeOf(pCur);
                }
                if (protoDesc && typeof protoDesc.get === "function" && typeof protoDesc.set === "function") {
                    Object.defineProperty(style, camel, {
                        configurable: true,
                        enumerable: true,
                        get() {
                            return protoDesc.get.call(this);
                        },
                        set(v) {
                            protoDesc.set.call(this, v);
                            if (!videoEl.__nf4kApplyingStyle && isRealPlaybackVideo(videoEl)) {
                                quantizeVideoElementBox(videoEl);
                            }
                        },
                    });
                } else if (!proto || proto === Object.prototype || typeof style.setProperty !== "function") {
                    const ownDesc = Object.getOwnPropertyDescriptor(style, camel);
                    if (!ownDesc || ownDesc.configurable !== false) {
                        let curVal = style[camel] || (kebab !== camel ? style[kebab] : "") || "";
                        Object.defineProperty(style, camel, {
                            configurable: true,
                            enumerable: true,
                            get() {
                                return curVal;
                            },
                            set(v) {
                                curVal = v == null ? "" : String(v);
                                if (kebab !== camel) {
                                    try {
                                        style[kebab] = curVal;
                                    } catch (_) {}
                                }
                                if (!videoEl.__nf4kApplyingStyle && isRealPlaybackVideo(videoEl)) {
                                    quantizeVideoElementBox(videoEl);
                                }
                            },
                        });
                    }
                }
            } catch (_) {}
        }
        try {
            Object.defineProperty(style, "__nf4kStyleArmored", {
                configurable: true,
                enumerable: false,
                value: true,
            });
        } catch (_) {}
    }

    function quantizeVideoElementBox(videoEl) {
        if (!videoEl || !videoEl.style || videoEl.__nf4kApplyingStyle) return;
        if (!isRealPlaybackVideo(videoEl)) return;
        armorVideoInlineStyle(videoEl);
        ensureLatticeStyleInjected();

        const parent = videoEl.parentElement || videoEl.parentNode;
        const { cw, ch, scaleX, scaleY, rectLeft, rectTop } = readContainerMetrics(parent);
        if (!(cw > 0 && ch > 0)) return;

        const sbInitW = videoEl.__nf4kMediaSource && videoEl.__nf4kMediaSource.__nf4kInitWidth;
        const sbInitH = videoEl.__nf4kMediaSource && videoEl.__nf4kMediaSource.__nf4kInitHeight;
        const vw =
            Number(videoEl.videoWidth) ||
            Number(sbInitW) ||
            (lastVideoInfo && Number(lastVideoInfo.width)) ||
            16;
        const vh =
            Number(videoEl.videoHeight) ||
            Number(sbInitH) ||
            (lastVideoInfo && Number(lastVideoInfo.height)) ||
            9;
        const lat = computeCoupledAspectLattice(vw, vh, win.devicePixelRatio || 1);
        const { cssStep, posStep, dprExact, safeVw, safeVh, arW, arH, step4, unitPhysW, unitPhysH, unitCssW, unitCssH } =
            lat;
        if (cw < cssStep || ch < cssStep) return;

        const aspect = safeVw / safeVh;
        let rawFitW;
        let rawFitH;
        if (cw / ch <= aspect) {
            rawFitW = cw;
            rawFitH = cw / aspect;
        } else {
            rawFitH = ch;
            rawFitW = ch * aspect;
        }

        let cssLocalW;
        let cssLocalH;
        let cssLocalLeft;
        let cssLocalTop;
        let physW;
        let physH;

        if (Math.abs(scaleX - 1) < 0.001 && Math.abs(scaleY - 1) < 0.001) {
            let qW;
            let qH;
            if (
                unitCssW <= cw + 1e-6 &&
                unitCssH <= ch + 1e-6 &&
                (unitCssW <= rawFitW * 0.85 || (Math.abs(unitCssW - rawFitW) < 1 && Math.abs(unitCssH - rawFitH) < 1))
            ) {
                const m = Math.max(
                    1,
                    Math.min(Math.floor((cw + 1e-6) / unitCssW), Math.floor((ch + 1e-6) / unitCssH))
                );
                qW = m * unitCssW;
                qH = m * unitCssH;
                physW = m * unitPhysW;
                physH = m * unitPhysH;
            } else {
                const maxAlignedW = Math.max(cssStep, Math.floor((cw + 1e-6) / cssStep) * cssStep);
                const maxAlignedH = Math.max(cssStep, Math.floor((ch + 1e-6) / cssStep) * cssStep);
                const kStart = Math.max(
                    1,
                    Math.min(Math.floor(maxAlignedW / cssStep), Math.floor((rawFitW + 1e-6) / cssStep))
                );
                const kMin = Math.max(1, Math.floor(kStart * 0.8));
                let bestPair = null;
                let bestScore = -1e18;
                for (let k = kStart; k >= kMin; k--) {
                    const candW = k * cssStep;
                    const exactHSteps = (candW * safeVh) / (safeVw * cssStep);
                    const hkFloor = Math.max(1, Math.floor(exactHSteps));
                    const hkCeil = Math.max(1, Math.ceil(exactHSteps));
                    const hkCandidates = hkFloor === hkCeil ? [hkFloor] : [hkFloor, hkCeil];
                    for (const hk of hkCandidates) {
                        const candH = hk * cssStep;
                        if (candH > maxAlignedH) continue;
                        const pw = Math.round((candW * lat.p) / lat.q);
                        const ph = Math.round((candH * lat.p) / lat.q);
                        if (pw % 4 !== 0 || ph % 4 !== 0) continue;
                        const mfW = pw * safeVh > ph * safeVw ? Math.round((ph * safeVw) / safeVh) : pw;
                        const mfH = pw * safeVh < ph * safeVw ? Math.round((pw * safeVh) / safeVw) : ph;
                        const arErr = Math.abs(pw / ph - aspect) / aspect;
                        const mfOk = mfW % 4 === 0 && mfH % 4 === 0;
                        const tightAr = arErr <= 0.0045;
                        const score =
                            (mfOk && tightAr ? 2e9 : mfOk ? 1e9 : 0) + candW * 1000 - arErr * 5e7;
                        if (score > bestScore) {
                            bestScore = score;
                            bestPair = [candW, candH];
                        }
                    }
                }
                if (bestPair) {
                    qW = bestPair[0];
                    qH = bestPair[1];
                } else {
                    qW = maxAlignedW;
                    qH = maxAlignedH;
                }
                physW = Math.round(qW * dprExact);
                physH = Math.round(qH * dprExact);
            }

            const rawLeft = Math.max(0, (cw - qW) / 2);
            const rawTop = Math.max(0, (ch - qH) / 2);
            const targetVpLeft = Math.floor((rectLeft + rawLeft + 1e-6) / posStep) * posStep;
            const targetVpTop = Math.floor((rectTop + rawTop + 1e-6) / posStep) * posStep;
            cssLocalW = qW;
            cssLocalH = qH;
            cssLocalLeft = Math.max(0, targetVpLeft - rectLeft);
            cssLocalTop = Math.max(0, targetVpTop - rectTop);
        } else {
            const physUnitW = arW * step4;
            const physUnitH = arH * step4;
            if (physUnitW <= (rawFitW * dprExact) / 2 && physUnitH <= (rawFitH * dprExact) / 2) {
                const mPhys = Math.max(
                    1,
                    Math.min(
                        Math.floor((rawFitW * dprExact + 1e-6) / physUnitW),
                        Math.floor((rawFitH * dprExact + 1e-6) / physUnitH)
                    )
                );
                physW = mPhys * physUnitW;
                physH = mPhys * physUnitH;
            } else {
                physW = Math.max(4, Math.floor((rawFitW * dprExact + 1e-6) / 4) * 4);
                physH = Math.max(4, Math.floor((rawFitH * dprExact + 1e-6) / 4) * 4);
            }
            const vpCssW = physW / dprExact;
            const vpCssH = physH / dprExact;
            cssLocalW = vpCssW / (scaleX || 1);
            cssLocalH = vpCssH / (scaleY || 1);
            cssLocalLeft = Math.max(0, (cw - vpCssW) / 2 / (scaleX || 1));
            cssLocalTop = Math.max(0, (ch - vpCssH) / 2 / (scaleY || 1));
        }

        const wStr = cssLocalW + "px";
        const hStr = cssLocalH + "px";
        const lStr = cssLocalLeft + "px";
        const tStr = cssLocalTop + "px";

        videoEl.__nf4kApplyingStyle = true;
        try {
            if (typeof videoEl.setAttribute === "function") {
                try {
                    if (
                        typeof videoEl.getAttribute !== "function" ||
                        videoEl.getAttribute("data-nf4k-quantized") !== "1"
                    ) {
                        videoEl.setAttribute("data-nf4k-quantized", "1");
                    }
                } catch (_) {}
            }
            setInlineStyleProp(videoEl.style, "position", "absolute", "important");
            setInlineStyleProp(videoEl.style, "object-fit", "fill", "important");
            setInlineStyleProp(videoEl.style, "transform", "none", "important");
            setInlineStyleProp(videoEl.style, "margin", "0px", "important");
            setInlineStyleProp(videoEl.style, "max-width", "none", "important");
            setInlineStyleProp(videoEl.style, "max-height", "none", "important");
            setInlineStyleProp(videoEl.style, "width", wStr, "important");
            setInlineStyleProp(videoEl.style, "height", hStr, "important");
            setInlineStyleProp(videoEl.style, "left", lStr, "important");
            setInlineStyleProp(videoEl.style, "top", tStr, "important");
            setInlineStyleProp(videoEl.style, "right", "auto", "important");
            setInlineStyleProp(videoEl.style, "bottom", "auto", "important");
        } finally {
            videoEl.__nf4kApplyingStyle = false;
        }

        upsertStatus("ALIGN:", "ALIGN:" + physW + "x" + physH);
    }

    function observeContainerForVideo(container, videoEl) {
        if (!container || typeof container !== "object" || !videoEl) return;
        let entry = observedParents.get(container);
        if (!entry) {
            const videosSet = new Set();
            let ro = null;
            if (typeof win.ResizeObserver === "function") {
                try {
                    ro = new win.ResizeObserver(() => {
                        for (const v of videosSet) {
                            quantizeVideoElementBox(v);
                        }
                    });
                    ro.observe(container);
                } catch (_) {
                    ro = null;
                }
            }
            entry = { videos: videosSet, ro };
            observedParents.set(container, entry);
        }
        entry.videos.add(videoEl);
        if (!videoEl.__nf4kObservedContainers) {
            videoEl.__nf4kObservedContainers = new Set();
        }
        videoEl.__nf4kObservedContainers.add(container);
    }

    function observeVideoParent(videoEl) {
        let cur = videoEl && (videoEl.parentElement || videoEl.parentNode);
        let depth = 0;
        while (cur && typeof cur === "object" && depth++ < 4) {
            if (cur === (win.document && win.document.body) || cur === (win.document && win.document.documentElement)) {
                break;
            }
            observeContainerForVideo(cur, videoEl);
            cur = cur.parentElement || cur.parentNode;
        }
    }

    // ARCH-07 §3.2A: Prune detached `<video>` elements, disconnecting `MutationObserver` & `ResizeObserver` closures
    // so 20+ episode binges retain zero stale `<video>` / `MediaSource` graphs!
    function releaseDetachedVideoResources(videoEl) {
        if (!videoEl) return;
        if (videoEl.__nf4kStyleObserver) {
            try {
                videoEl.__nf4kStyleObserver.disconnect();
            } catch (_) {}
            videoEl.__nf4kStyleObserver = null;
        }
        if (videoEl.__nf4kObservedContainers) {
            for (const container of videoEl.__nf4kObservedContainers) {
                const entry = observedParents.get(container);
                if (entry && entry.videos) {
                    entry.videos.delete(videoEl);
                    if (entry.videos.size === 0) {
                        if (entry.ro && typeof entry.ro.disconnect === "function") {
                            try {
                                entry.ro.disconnect();
                            } catch (_) {}
                        }
                        observedParents.delete(container);
                    }
                }
            }
            videoEl.__nf4kObservedContainers.clear();
        }
        if (videoEl.__nf4kUnhideSafetyTimer) {
            win.clearTimeout(videoEl.__nf4kUnhideSafetyTimer);
            videoEl.__nf4kUnhideSafetyTimer = null;
        }
        cleanupTemporaryAncestorOverrides(videoEl, true, false);
        if (videoEl.__nf4kAttachedMk && videoEl.__nf4kAttachedMk.__nf4kBoundVideo === videoEl) {
            videoEl.__nf4kAttachedMk.__nf4kBoundVideo = null;
        }
        videoEl.__nf4kAttachedMk = null;
        videoEl.__nf4kAttachedMkPromise = null;
        if (videoEl.__nf4kMediaSource && videoEl.__nf4kMediaSource.__nf4kVideoEl === videoEl) {
            videoEl.__nf4kMediaSource.__nf4kVideoEl = null;
        }
        videoEl.__nf4kMediaSource = null;
        videoEl.__nf4kStagedTopRoot = null;
        videoEl.__nf4kVideoBound = false;
        activeVideoEls.delete(videoEl);
    }

    function pruneStaleVideos() {
        for (const v of Array.from(activeVideoEls)) {
            if (!v || v.removed) {
                releaseDetachedVideoResources(v);
                continue;
            }
            const hasActiveBoot = Boolean(
                v.__nf4kMediaSource &&
                    v.__nf4kMediaSource.__nf4kVideoSb &&
                    v.__nf4kMediaSource.__nf4kVideoSb.__nf4kBootstrapInFlight
            );
            if (!hasActiveBoot && !isElementConnected(v)) {
                const msClosed = Boolean(v.__nf4kMediaSource && v.__nf4kMediaSource.readyState === "closed");
                const blobRevoked =
                    typeof v.src === "string" && v.src.startsWith("blob:") && !blobUrlToMediaSource.has(v.src);
                if (!v.src || v.ended || v.error || v.__nf4kHasPlayed || msClosed || blobRevoked) {
                    releaseDetachedVideoResources(v);
                }
            }
        }
    }

    // §3.2 Connected Un-Occluded Staging of `SegmentManager.rootElement` (#nf4k-sl3000-preroll-stage):
    // Cadmium creates `SegmentManager.rootElement -> Playback.rootElement -> <video>` detached from `document`,
    // and Akira only calls `videoCanvasRef.appendChild(SegmentManager.rootElement)` after `eL.loaded`
    // (`webkitDecodedFrameCount > 0`). Staging `topRoot` (`SegmentManager.rootElement`) WITHOUT detaching `<video>`
    // from `Playback.rootElement` gives Viz a connected, un-occluded, `opacity: 1` `192m x 108m` DComp quad before
    // Frame 0 decrypts, and allows Akira's `appendChild(topRoot)` to atomically move `topRoot` into `[data-uia="video-canvas"]`.
    function clearStagedNodeExpireTimer(node) {
        if (node && node.__nf4kStageExpireTimer) {
            win.clearTimeout(node.__nf4kStageExpireTimer);
            node.__nf4kStageExpireTimer = null;
        }
    }

    function removePrerollStageIfEmpty(forceRemoveStagedChildren = false) {
        if (!prerollStageEl) return;
        try {
            if (forceRemoveStagedChildren) {
                while (prerollStageEl.children && prerollStageEl.children.length > 0) {
                    const ch = prerollStageEl.children[0];
                    clearStagedNodeExpireTimer(ch);
                    if (typeof prerollStageEl.removeChild === "function") {
                        prerollStageEl.removeChild(ch);
                        if (ch.parentElement === prerollStageEl) ch.parentElement = null;
                        if (ch.parentNode === prerollStageEl) ch.parentNode = null;
                    } else {
                        break;
                    }
                }
            }
            const childCount =
                typeof prerollStageEl.childElementCount === "number"
                    ? prerollStageEl.childElementCount
                    : Array.isArray(prerollStageEl.children)
                      ? prerollStageEl.children.filter((c) => c && c.parentElement === prerollStageEl && !c.removed).length
                      : 0;
            if (childCount === 0) {
                if (prerollStageObserver) {
                    try {
                        prerollStageObserver.disconnect();
                    } catch (_) {}
                    prerollStageObserver = null;
                }
                if (typeof prerollStageEl.remove === "function") {
                    prerollStageEl.remove();
                } else if (prerollStageEl.parentNode && typeof prerollStageEl.parentNode.removeChild === "function") {
                    prerollStageEl.parentNode.removeChild(prerollStageEl);
                }
                prerollStageEl = null;
            }
        } catch (_) {}
    }

    function applyPrerollStageLayout(stage, wantWatch) {
        if (!stage || !stage.style) return;
        const curDpr = Number(win.devicePixelRatio) || 1;
        stage.__nf4kWatchMode = Boolean(wantWatch);
        stage.__nf4kStageDpr = curDpr;
        if (wantWatch) {
            stage.style.cssText =
                "position:fixed!important;left:0px!important;top:0px!important;width:100vw!important;height:100vh!important;" +
                "z-index:2147483645!important;pointer-events:none!important;background:transparent!important;" +
                "opacity:1!important;visibility:visible!important;display:block!important;overflow:hidden!important;transform:none!important;";
            clearInlineStyleProp(stage.style, "right");
            clearInlineStyleProp(stage.style, "bottom");
            setInlineStyleProp(stage.style, "left", "0px", "important");
            setInlineStyleProp(stage.style, "top", "0px", "important");
            setInlineStyleProp(stage.style, "width", "100vw", "important");
            setInlineStyleProp(stage.style, "height", "100vh", "important");
        } else {
            const stLat = computeCoupledAspectLattice(16, 9, curDpr);
            const swStr = stLat.unitCssW + "px";
            const shStr = stLat.unitCssH + "px";
            stage.style.cssText =
                "position:fixed!important;right:0px!important;bottom:0px!important;width:" +
                swStr +
                "!important;height:" +
                shStr +
                "!important;" +
                "z-index:2147483645!important;pointer-events:none!important;background:transparent!important;" +
                "opacity:1!important;visibility:visible!important;display:block!important;overflow:hidden!important;transform:none!important;";
            clearInlineStyleProp(stage.style, "left");
            clearInlineStyleProp(stage.style, "top");
            setInlineStyleProp(stage.style, "right", "0px", "important");
            setInlineStyleProp(stage.style, "bottom", "0px", "important");
            setInlineStyleProp(stage.style, "width", swStr, "important");
            setInlineStyleProp(stage.style, "height", shStr, "important");
        }
        setInlineStyleProp(stage.style, "position", "fixed", "important");
        setInlineStyleProp(stage.style, "z-index", "2147483645", "important");
        setInlineStyleProp(stage.style, "pointer-events", "none", "important");
        setInlineStyleProp(stage.style, "opacity", "1", "important");
        setInlineStyleProp(stage.style, "visibility", "visible", "important");
        setInlineStyleProp(stage.style, "display", "block", "important");
        setInlineStyleProp(stage.style, "overflow", "hidden", "important");
        setInlineStyleProp(stage.style, "transform", "none", "important");
    }

    function hasAnotherConnectedVideoPlaying(excludeVideoEl) {
        for (const ov of activeVideoEls) {
            if (
                ov &&
                ov !== excludeVideoEl &&
                !ov.removed &&
                ov.paused === false &&
                !ov.ended &&
                !isInsidePrerollStage(ov) &&
                (ov.__nf4kHasPlayed || Number(ov.currentTime) > 0) &&
                isElementConnected(ov)
            ) {
                return true;
            }
        }
        return false;
    }

    function isPostplayUiMounted() {
        const doc = win.document;
        if (!doc || typeof doc.querySelector !== "function") return false;
        try {
            return Boolean(
                doc.querySelector(
                    '.SeamlessControls--container, [data-uia="next-episode-seamless-button"], .OriginalsPostPlay-BackgroundTrailer'
                )
            );
        } catch (_) {
            return false;
        }
    }

    function ensureDetachedVideoStaged(videoEl) {
        checkSpaRouteTransition();
        if (!videoEl || activeKeySystem !== "SL3000" || !isRealPlaybackVideo(videoEl)) return false;
        if (isElementConnected(videoEl)) return true;
        if (!win.document || !win.document.body || typeof win.document.createElement !== "function") return false;

        let topRoot = videoEl;
        let depth = 0;
        while ((topRoot.parentElement || topRoot.parentNode) && depth++ < 32) {
            const next = topRoot.parentElement || topRoot.parentNode;
            if (next.nodeType && next.nodeType !== 1) break;
            topRoot = next;
        }
        // Never stage a bare unparented probe <video> unless setMediaKeys explicitly marked it as playback
        if (topRoot === videoEl && !videoEl.__nf4kHasMediaKeys) return false;

        if (!badgeEl) {
            mountBadge();
        }
        ensureLatticeStyleInjected();

        // ARCH-07 §3.2B: If Episode N is actively playing credits while Episode N+1 preloads in a 2nd `<video>`,
        // use the discrete bottom-right 16:9 corner lattice instead of `100vw x 100vh` so credits are never occluded!
        const wantWatch = Boolean(isWatchPage() && !hasAnotherConnectedVideoPlaying(videoEl));
        const curDpr = Number(win.devicePixelRatio) || 1;
        if (!prerollStageEl || prerollStageEl.removed || !isElementConnected(prerollStageEl)) {
            if (prerollStageObserver) {
                try {
                    prerollStageObserver.disconnect();
                } catch (_) {}
                prerollStageObserver = null;
            }
            const stage = win.document.createElement("div");
            stage.id = "nf4k-sl3000-preroll-stage";
            applyPrerollStageLayout(stage, wantWatch);
            win.document.body.appendChild(stage);
            prerollStageEl = stage;

            if (typeof win.MutationObserver === "function") {
                try {
                    prerollStageObserver = new win.MutationObserver(() => {
                        for (const v of activeVideoEls) {
                            const stagedRoot = v && v.__nf4kStagedTopRoot;
                            if (stagedRoot && stagedRoot.parentElement !== stage) {
                                clearStagedNodeExpireTimer(stagedRoot);
                            }
                        }
                        removePrerollStageIfEmpty(false);
                        for (const v of activeVideoEls) {
                            if (!v.__nf4kOutputRectSettled && isElementConnected(v)) {
                                unhideVideoAncestorsForCompositor(v);
                            }
                            observeVideoParent(v);
                            quantizeVideoElementBox(v);
                        }
                    });
                    prerollStageObserver.observe(stage, { childList: true });
                } catch (_) {}
            }
        } else if (prerollStageEl.__nf4kWatchMode !== wantWatch || prerollStageEl.__nf4kStageDpr !== curDpr) {
            applyPrerollStageLayout(prerollStageEl, wantWatch);
        }

        if (topRoot.parentElement !== prerollStageEl) {
            prerollStageEl.appendChild(topRoot);
            videoEl.__nf4kStagedTopRoot = topRoot;
            topRoot.__nf4kStagedAtMs = nowMs();
            clearStagedNodeExpireTimer(topRoot);
            const pollStagedOrphan = () => {
                topRoot.__nf4kStageExpireTimer = null;
                if (!prerollStageEl || topRoot.parentElement !== prerollStageEl) {
                    removePrerollStageIfEmpty(false);
                    return;
                }
                const elapsed = Math.max(0, nowMs() - (Number(topRoot.__nf4kStagedAtMs) || 0));
                const msClosed = Boolean(
                    videoEl.__nf4kMediaSource && videoEl.__nf4kMediaSource.readyState === "closed"
                );
                const hasLiveSource = Boolean(
                    videoEl.src ||
                        videoEl.srcObject ||
                        (videoEl.__nf4kMediaSource && videoEl.__nf4kMediaSource.readyState !== "closed")
                );
                const shouldEvict = Boolean(
                    !videoEl ||
                        videoEl.removed ||
                        !hasLiveSource ||
                        videoEl.error ||
                        videoEl.ended ||
                        msClosed ||
                        (!isWatchPage() && elapsed >= 8000) ||
                        (hasAnotherConnectedVideoPlaying(videoEl) && elapsed >= 15000) ||
                        elapsed >= 60000
                );
                if (shouldEvict) {
                    try {
                        prerollStageEl.removeChild(topRoot);
                        if (topRoot.parentElement === prerollStageEl) topRoot.parentElement = null;
                        if (topRoot.parentNode === prerollStageEl) topRoot.parentNode = null;
                    } catch (_) {}
                    removePrerollStageIfEmpty(false);
                    return;
                }
                topRoot.__nf4kStageExpireTimer = win.setTimeout(pollStagedOrphan, 5000);
            };
            topRoot.__nf4kStageExpireTimer = win.setTimeout(pollStagedOrphan, 5000);
        }
        observeVideoParent(videoEl);
        quantizeVideoElementBox(videoEl);
        return true;
    }

    function ensurePreFirstFrameWatchVideoStaged(videoEl) {
        if (!videoEl || videoEl.removed || videoEl.error || videoEl.ended) return;
        if (!isWatchPage() || activeKeySystem !== "SL3000" || videoEl.__nf4kHasPlayed) return;
        if (!isRealPlaybackVideo(videoEl)) return;
        if (!isElementConnected(videoEl)) {
            ensureDetachedVideoStaged(videoEl);
        }
        if (isElementConnected(videoEl)) {
            unhideVideoAncestorsForCompositor(videoEl);
        }
    }

    // §3.2 Connected Ancestor Unhiding (display / visibility / Akira `.faded` opacity:0 / `.watch-video--player-view` z-index):
    // Idempotently records original inline styles per ancestor so mid-barrier reparenting (Akira moving `topRoot`
    // into `[data-uia="video-canvas"].faded` behind `.watch-video--loading-view`) stays at exact `opacity: 1` and
    // above `.watch-video--loading-view`, then restores 100% of original inline styles once settled.
    function unhideVideoAncestorsForCompositor(videoEl) {
        if (!videoEl || typeof win.getComputedStyle !== "function") return [];
        const records = Array.isArray(videoEl.__nf4kUnhideRecords) ? videoEl.__nf4kUnhideRecords : [];
        const byEl = new Map();
        for (const r of records) {
            if (r && r.el) byEl.set(r.el, r);
        }

        const allowPlayerViewZBoost = Boolean(
            activeKeySystem === "SL3000" && !hasAnotherConnectedVideoPlaying(videoEl) && !isPostplayUiMounted()
        );
        let cur = videoEl;
        const doc = win.document;
        const stopBody = doc && doc.body;
        const stopDocEl = doc && doc.documentElement;
        let depth = 0;

        while (cur && cur !== stopBody && cur !== stopDocEl && cur !== doc && depth++ < 24) {
            if (cur === prerollStageEl) break;
            try {
                const cs = win.getComputedStyle(cur);
                const st = cur.style;
                if (cs && st) {
                    const needDisplay = cs.display === "none";
                    const needVis = cs.visibility === "hidden";
                    const opNum = parseFloat(cs.opacity);
                    const needOpacity = Number.isFinite(opNum) && opNum < 0.999;
                    const needZBoost = allowPlayerViewZBoost && hasElementClass(cur, "watch-video--player-view");

                    let rec = byEl.get(cur);
                    if (!rec && (needDisplay || needVis || needOpacity || needZBoost)) {
                        rec = {
                            el: cur,
                            changedDisplay: false,
                            prevDisplay: getInlineStyleProp(st, "display"),
                            prevDisplayPrio: getInlineStylePrio(st, "display"),
                            usedDisplayImportant: false,
                            changedVis: false,
                            prevVis: getInlineStyleProp(st, "visibility"),
                            prevVisPrio: getInlineStylePrio(st, "visibility"),
                            usedVisImportant: false,
                            changedOpacity: false,
                            prevOpacity: getInlineStyleProp(st, "opacity"),
                            prevOpacityPrio: getInlineStylePrio(st, "opacity"),
                            changedTransition: false,
                            prevTransition: getInlineStyleProp(st, "transition"),
                            prevTransitionPrio: getInlineStylePrio(st, "transition"),
                            changedZIndex: false,
                            prevZIndex: getInlineStyleProp(st, "z-index"),
                            prevZIndexPrio: getInlineStylePrio(st, "z-index"),
                            retries: 0,
                        };
                        records.push(rec);
                        byEl.set(cur, rec);
                    }

                    if (rec) {
                        if (needDisplay) {
                            rec.changedDisplay = true;
                            setInlineStyleProp(st, "display", "block", "");
                            if (win.getComputedStyle(cur).display === "none") {
                                setInlineStyleProp(st, "display", "block", "important");
                                rec.usedDisplayImportant = true;
                            }
                        }
                        if (needVis) {
                            rec.changedVis = true;
                            setInlineStyleProp(st, "visibility", "visible", "");
                            if (win.getComputedStyle(cur).visibility === "hidden") {
                                setInlineStyleProp(st, "visibility", "visible", "important");
                                rec.usedVisImportant = true;
                            }
                        }
                        if (needOpacity) {
                            if (!rec.changedTransition) {
                                rec.prevTransition = getInlineStyleProp(st, "transition");
                                rec.prevTransitionPrio = getInlineStylePrio(st, "transition");
                                rec.changedTransition = true;
                            }
                            rec.changedOpacity = true;
                            setInlineStyleProp(st, "transition", "none", "important");
                            setInlineStyleProp(st, "opacity", "1", "important");
                        }
                        if (needZBoost && !rec.changedZIndex) {
                            rec.prevZIndex = getInlineStyleProp(st, "z-index");
                            rec.prevZIndexPrio = getInlineStylePrio(st, "z-index");
                            rec.changedZIndex = true;
                            setInlineStyleProp(st, "z-index", "2147483645", "important");
                        }
                    }
                }
            } catch (_) {}
            cur = cur.parentElement || cur.parentNode;
        }
        videoEl.__nf4kUnhideRecords = records;
        return records;
    }

    function restoreSingleStyleProp(st, prop, prevVal, prevPrio, invalidPrevVal) {
        if (prevVal && prevVal !== invalidPrevVal) {
            setInlineStyleProp(st, prop, prevVal, prevPrio);
        } else {
            clearInlineStyleProp(st, prop);
        }
    }

    function cleanupTemporaryAncestorOverrides(videoEl, forceTerminal = false, onlyOverlayAndOpacity = false) {
        if (!videoEl) return;
        if (!onlyOverlayAndOpacity) {
            if (videoEl.__nf4kUnhideSafetyTimer) {
                win.clearTimeout(videoEl.__nf4kUnhideSafetyTimer);
                videoEl.__nf4kUnhideSafetyTimer = null;
            }
            if (videoEl.__nf4kUnhideRetryTimer) {
                win.clearTimeout(videoEl.__nf4kUnhideRetryTimer);
                videoEl.__nf4kUnhideRetryTimer = null;
            }
        }
        const records = videoEl.__nf4kUnhideRecords;
        if (!Array.isArray(records) || records.length === 0) return;

        const remaining = [];
        for (const rec of records) {
            try {
                const st = rec && rec.el && rec.el.style;
                if (!st) continue;

                if (rec.changedZIndex) {
                    restoreSingleStyleProp(st, "z-index", rec.prevZIndex, rec.prevZIndexPrio, "");
                    rec.changedZIndex = false;
                }
                if (rec.changedOpacity) {
                    restoreSingleStyleProp(st, "opacity", rec.prevOpacity, rec.prevOpacityPrio, "");
                    if (
                        !forceTerminal &&
                        !onlyOverlayAndOpacity &&
                        rec.retries < 8 &&
                        typeof win.getComputedStyle === "function" &&
                        parseFloat(win.getComputedStyle(rec.el).opacity) < 0.999
                    ) {
                        setInlineStyleProp(st, "transition", "none", "important");
                        setInlineStyleProp(st, "opacity", "1", "important");
                    } else {
                        rec.changedOpacity = false;
                        if (rec.changedTransition) {
                            restoreSingleStyleProp(st, "transition", rec.prevTransition, rec.prevTransitionPrio, "");
                            rec.changedTransition = false;
                        }
                    }
                } else if (rec.changedTransition) {
                    restoreSingleStyleProp(st, "transition", rec.prevTransition, rec.prevTransitionPrio, "");
                    rec.changedTransition = false;
                }

                if (!onlyOverlayAndOpacity) {
                    if (rec.changedDisplay) {
                        if (getInlineStyleProp(st, "display") === "block") {
                            restoreSingleStyleProp(st, "display", rec.prevDisplay, rec.prevDisplayPrio, "none");
                            if (
                                !forceTerminal &&
                                rec.retries < 8 &&
                                typeof win.getComputedStyle === "function" &&
                                win.getComputedStyle(rec.el).display === "none"
                            ) {
                                setInlineStyleProp(
                                    st,
                                    "display",
                                    "block",
                                    rec.usedDisplayImportant ? "important" : ""
                                );
                            } else {
                                rec.changedDisplay = false;
                            }
                        } else {
                            rec.changedDisplay = false;
                        }
                    }

                    if (rec.changedVis) {
                        if (getInlineStyleProp(st, "visibility") === "visible") {
                            restoreSingleStyleProp(st, "visibility", rec.prevVis, rec.prevVisPrio, "hidden");
                            if (
                                !forceTerminal &&
                                rec.retries < 8 &&
                                typeof win.getComputedStyle === "function" &&
                                win.getComputedStyle(rec.el).visibility === "hidden"
                            ) {
                                setInlineStyleProp(
                                    st,
                                    "visibility",
                                    "visible",
                                    rec.usedVisImportant ? "important" : ""
                                );
                            } else {
                                rec.changedVis = false;
                            }
                        } else {
                            rec.changedVis = false;
                        }
                    }
                }

                if (
                    rec.changedDisplay ||
                    rec.changedVis ||
                    rec.changedOpacity ||
                    rec.changedTransition ||
                    rec.changedZIndex
                ) {
                    if (!onlyOverlayAndOpacity && !forceTerminal) {
                        rec.retries++;
                    }
                    remaining.push(rec);
                }
            } catch (_) {}
        }

        if (remaining.length > 0 && (!forceTerminal || onlyOverlayAndOpacity)) {
            videoEl.__nf4kUnhideRecords = remaining;
            if (!onlyOverlayAndOpacity) {
                videoEl.__nf4kUnhideRetryTimer = win.setTimeout(() => {
                    videoEl.__nf4kUnhideRetryTimer = null;
                    cleanupTemporaryAncestorOverrides(videoEl, false, false);
                }, 250);
            }
        } else {
            videoEl.__nf4kUnhideRecords = null;
        }
    }

    function ensureVideoUnoccludedInDom(videoEl) {
        if (!videoEl || !isRealPlaybackVideo(videoEl)) return;
        if (!isElementConnected(videoEl)) {
            ensureDetachedVideoStaged(videoEl);
        }
        if (isElementConnected(videoEl)) {
            removePrerollStageIfEmpty(false);
            unhideVideoAncestorsForCompositor(videoEl);
        }
        observeVideoParent(videoEl);
        quantizeVideoElementBox(videoEl);
    }

    function ensureVideoSettleBarrier(videoEl) {
        if (!videoEl) return null;
        if (videoEl.__nf4kOutputRectSettled) {
            const P = win.Promise || Promise;
            return P.resolve();
        }
        if (!videoEl.__nf4kRectSettledPromise) {
            const P = win.Promise || Promise;
            videoEl.__nf4kRectSettledPromise = new P((resolve) => {
                videoEl.__nf4kRectSettledResolve = resolve;
            });
        }
        return videoEl.__nf4kRectSettledPromise;
    }

    function resolveVideoRectSettled(videoEl) {
        if (!videoEl) return;
        videoEl.__nf4kOutputRectSettled = true;
        const fn = videoEl.__nf4kRectSettledResolve;
        videoEl.__nf4kRectSettledResolve = null;
        if (typeof fn === "function") {
            try {
                fn();
            } catch (_) {}
        }
    }

    function createDomEvent(type, target) {
        try {
            if (typeof win.Event === "function") {
                return new win.Event(type);
            }
            if (typeof Event === "function") {
                return new Event(type);
            }
        } catch (_) {}
        return {
            type,
            target,
            currentTarget: target,
            stopImmediatePropagation() {
                this._stoppedImmediate = true;
            },
            stopPropagation() {},
            preventDefault() {},
        };
    }

    function notifyVideoAnchorProgress(videoEl) {
        if (!videoEl || typeof videoEl.__nf4kOnAnchorProgress !== "function") return;
        try {
            videoEl.__nf4kOnAnchorProgress();
        } catch (_) {}
    }

    function isVideoLicenseCommitted(videoEl) {
        if (!videoEl) return false;
        if (videoEl.__nf4kLicCommitted) return true;
        const mk = videoEl.mediaKeys || videoEl.__nf4kAttachedMk;
        return Boolean(mk && (mk.__nf4kLicCommitted || mk._hasCommittedLicense));
    }

    function isVideoMediaKeysBound(videoEl) {
        if (!videoEl) return false;
        const mk = videoEl.mediaKeys || videoEl.__nf4kAttachedMk;
        return Boolean(mk && (videoEl.__nf4kMediaKeysResolved || videoEl.mediaKeys === mk));
    }

    function isVideoMetadataAndRectReady(videoEl) {
        if (!videoEl || !isElementConnected(videoEl)) return false;
        const rs = Number(videoEl.readyState) || 0;
        const vw = Number(videoEl.videoWidth) || 0;
        if (rs < 1 || vw <= 0) return false;
        if (typeof videoEl.getBoundingClientRect === "function") {
            try {
                const r = videoEl.getBoundingClientRect();
                if (!r || !(Number(r.width) >= 2 && Number(r.height) >= 2)) {
                    return false;
                }
            } catch (_) {}
        }
        return true;
    }

    function resetVideoOutputRectBarrier(videoEl, cleanupStagedNode = false) {
        if (!videoEl) return;
        const prevResolve = videoEl.__nf4kRectSettledResolve;
        videoEl.__nf4kRectSettledResolve = null;
        videoEl.__nf4kRectSettledPromise = null;
        videoEl.__nf4kOnAnchorProgress = null;
        if (typeof prevResolve === "function") {
            try {
                prevResolve();
            } catch (_) {}
        }
        videoEl.__nf4kOutputRectSettled = false;
        videoEl.__nf4kRectVerified = false;
        cleanupTemporaryAncestorOverrides(videoEl, true, false);
        if (cleanupStagedNode && videoEl.__nf4kStagedTopRoot && prerollStageEl) {
            if (videoEl.__nf4kStagedTopRoot.parentElement === prerollStageEl) {
                removePrerollStageIfEmpty(true);
            } else {
                removePrerollStageIfEmpty(false);
            }
            videoEl.__nf4kStagedTopRoot = null;
        }
    }

    // `URL.createObjectURL(MediaSource)` <-> `video.src` <-> `MediaSource` linker (capped at 16 entries, ARCH-07)
    const blobUrlToMediaSource = new Map();
    const MAX_BLOB_MS_ENTRIES = 16;
    let origProtoSrcGet = null;
    let origProtoSrcSet = null;
    let origSetMediaKeysFn = null;

    function storeBlobMediaSource(url, msObj) {
        if (!url || !msObj) return;
        blobUrlToMediaSource.set(url, msObj);
        if (blobUrlToMediaSource.size > MAX_BLOB_MS_ENTRIES) {
            for (const [k, v] of blobUrlToMediaSource.entries()) {
                if (k !== url && (!v || v.readyState === "closed")) {
                    blobUrlToMediaSource.delete(k);
                    if (blobUrlToMediaSource.size <= MAX_BLOB_MS_ENTRIES) break;
                }
            }
            while (blobUrlToMediaSource.size > MAX_BLOB_MS_ENTRIES) {
                const oldestKey = blobUrlToMediaSource.keys().next().value;
                if (oldestKey === undefined) break;
                blobUrlToMediaSource.delete(oldestKey);
            }
        }
    }

    function linkVideoToBlobSrc(videoEl, srcVal) {
        if (!videoEl || videoEl.tagName !== "VIDEO" || typeof srcVal !== "string") return;
        if (!srcVal) {
            if (videoEl.__nf4kMediaSource && videoEl.__nf4kMediaSource.__nf4kVideoEl === videoEl) {
                videoEl.__nf4kMediaSource.__nf4kVideoEl = null;
            }
            videoEl.__nf4kMediaSource = null;
            return;
        }
        const ms = blobUrlToMediaSource.get(srcVal);
        if (ms) {
            ms.__nf4kVideoEl = videoEl;
            videoEl.__nf4kMediaSource = ms;
            if (typeof ms.__nf4kInitIsHdr10 === "boolean") {
                videoEl.__nf4kInitIsHdr10 = ms.__nf4kInitIsHdr10;
            }
            if (isRealPlaybackVideo(videoEl)) {
                bindVideoDiagnostics(videoEl);
            }
        }
    }

    // ARCH-03 (#179/#180 Gate 21a): In W3C EME, Cadmium's singleton `.3000` `MediaKeys` is NEVER destroyed by
    // `MediaKeySession.close()` or `<video>` `"emptied"` — Cadmium reuses the exact same `MediaKeys` across
    // Episode 1 -> Episode 2+ and non-seamless `5.1 ec-3 <-> 2.0 mp4a` MediaSource rebuilds!
    // Never poison `mk.__nf4kClosed = true` or null `lastSl3000MediaKeys` on session close / `"emptied"`.
    function detachVideoMediaKeysAndSource(videoEl) {
        if (!videoEl) return;
        const liveBoundMk = videoEl.mediaKeys || null;
        const prevTrackedMk = videoEl.__nf4kAttachedMk || null;
        if (liveBoundMk) {
            // HTML5 `"emptied"` on a `video.src = newBlobUrl` swap preserves `video.mediaKeys`!
            videoEl.__nf4kAttachedMk = liveBoundMk;
            videoEl.__nf4kHasMediaKeys = true;
            videoEl.__nf4kMediaKeysResolved = true;
            videoEl.__nf4kLicCommitted = Boolean(
                liveBoundMk.__nf4kLicCommitted || liveBoundMk._hasCommittedLicense
            );
            liveBoundMk.__nf4kBoundVideo = videoEl;
        } else {
            if (prevTrackedMk && prevTrackedMk.__nf4kBoundVideo === videoEl) {
                prevTrackedMk.__nf4kBoundVideo = null;
            }
            videoEl.__nf4kAttachedMk = null;
            videoEl.__nf4kAttachedMkPromise = null;
            videoEl.__nf4kHasMediaKeys = false;
            videoEl.__nf4kMediaKeysResolved = false;
            videoEl.__nf4kLicCommitted = false;
        }
        videoEl.__nf4kInitIsHdr10 = false;
        if (videoEl.__nf4kMediaSource && videoEl.__nf4kMediaSource.__nf4kVideoEl === videoEl) {
            videoEl.__nf4kMediaSource.__nf4kVideoEl = null;
        }
        videoEl.__nf4kMediaSource = null;
        if (!isElementConnected(videoEl)) {
            win.setTimeout(() => {
                if (!isElementConnected(videoEl) && !videoEl.src) {
                    releaseDetachedVideoResources(videoEl);
                }
            }, 0);
        }
    }

    function schedulePostSettleUnhideSafetyCleanup(videoEl, delayMs = 1500) {
        if (!videoEl) return;
        if (!Array.isArray(videoEl.__nf4kUnhideRecords) || videoEl.__nf4kUnhideRecords.length === 0) return;
        if (videoEl.__nf4kUnhideSafetyTimer) {
            win.clearTimeout(videoEl.__nf4kUnhideSafetyTimer);
        }
        videoEl.__nf4kUnhideSafetyTimer = win.setTimeout(() => {
            videoEl.__nf4kUnhideSafetyTimer = null;
            cleanupTemporaryAncestorOverrides(videoEl, true, false);
        }, delayMs);
    }

    function trackSetMediaKeysResolution(videoEl, mk, promiseOrVal) {
        if (!videoEl || !mk) return;
        if (promiseOrVal && typeof promiseOrVal.then === "function") {
            promiseOrVal.then(
                () => {
                    if (videoEl.mediaKeys === mk || videoEl.__nf4kAttachedMk === mk) {
                        videoEl.__nf4kMediaKeysResolved = true;
                        if (mk.__nf4kLicCommitted || mk._hasCommittedLicense) {
                            videoEl.__nf4kLicCommitted = true;
                        }
                        notifyVideoAnchorProgress(videoEl);
                    }
                },
                () => {}
            );
        } else {
            videoEl.__nf4kMediaKeysResolved = true;
            if (mk.__nf4kLicCommitted || mk._hasCommittedLicense) {
                videoEl.__nf4kLicCommitted = true;
            }
            notifyVideoAnchorProgress(videoEl);
        }
    }

    function canRebindSingletonMediaKeysToVideo(mk, videoEl) {
        const prev = mk && mk.__nf4kBoundVideo;
        if (!prev || prev === videoEl) return true;
        return Boolean(
            prev.removed ||
                prev.ended ||
                !prev.__nf4kMediaSource ||
                !isElementConnected(prev) ||
                prev.mediaKeys !== mk ||
                (Number(mk.__nf4kSessionGen) || 0) > (Number(prev.__nf4kBoundSessionGen) || 0)
        );
    }

    function tryProactiveAttachMediaKeys(videoEl, mkCandidate) {
        if (!videoEl || !origSetMediaKeysFn || activeKeySystem !== "SL3000") return;
        if (!isRealPlaybackVideo(videoEl)) return;
        if (!videoEl.__nf4kMediaSource || !videoEl.__nf4kMediaSource.__nf4kHasEncryptedVideo) return;
        const mk = mkCandidate || lastSl3000MediaKeys;
        if (!mk || mk.__nf4kIsSl3000 === false || mk.__nf4kClosed || !canRebindSingletonMediaKeysToVideo(mk, videoEl)) {
            return;
        }
        if (videoEl.mediaKeys === mk || videoEl.__nf4kAttachedMk === mk) return;
        if (videoEl.mediaKeys || videoEl.__nf4kAttachedMk) return;
        try {
            videoEl.__nf4kHasMediaKeys = true;
            videoEl.__nf4kAttachedMk = mk;
            videoEl.__nf4kBoundSessionGen = Number(mk.__nf4kSessionGen) || 0;
            mk.__nf4kBoundVideo = videoEl;
            if (mk.__nf4kLicCommitted || mk._hasCommittedLicense) {
                videoEl.__nf4kLicCommitted = true;
            }
            const p = origSetMediaKeysFn.call(videoEl, mk);
            videoEl.__nf4kAttachedMkPromise = p;
            trackSetMediaKeysResolution(videoEl, mk, p);
            if (p && typeof p.catch === "function") {
                p.catch(() => {
                    if (videoEl.__nf4kAttachedMk === mk) {
                        videoEl.__nf4kAttachedMk = null;
                        videoEl.__nf4kAttachedMkPromise = null;
                        videoEl.__nf4kMediaKeysResolved = false;
                    }
                    if (mk.__nf4kBoundVideo === videoEl) {
                        mk.__nf4kBoundVideo = null;
                    }
                });
            }
        } catch (_) {
            videoEl.__nf4kAttachedMk = null;
            videoEl.__nf4kAttachedMkPromise = null;
            videoEl.__nf4kMediaKeysResolved = false;
            if (mk.__nf4kBoundVideo === videoEl) {
                mk.__nf4kBoundVideo = null;
            }
        }
    }

    function installVideoInstancePropertyHooks(videoEl) {
        if (!videoEl || videoEl.tagName !== "VIDEO" || videoEl.__nf4kPropsHooked) return;
        videoEl.__nf4kPropsHooked = true;

        // Fallback own-property `src` hook for lightweight DOM mocks without HTMLMediaElement.prototype.src descriptor
        if (!origProtoSrcSet) {
            try {
                const ownSrc = Object.getOwnPropertyDescriptor(videoEl, "src");
                if (!ownSrc || ownSrc.configurable !== false) {
                    let curSrc = videoEl.src || "";
                    const origOwnSet = ownSrc && ownSrc.set;
                    const origOwnGet = ownSrc && ownSrc.get;
                    Object.defineProperty(videoEl, "src", {
                        configurable: true,
                        enumerable: true,
                        get() {
                            return origOwnGet ? origOwnGet.call(this) : curSrc;
                        },
                        set(v) {
                            curSrc = v == null ? "" : String(v);
                            if (origOwnSet) origOwnSet.call(this, v);
                            linkVideoToBlobSrc(this, curSrc);
                        },
                    });
                    if (curSrc) linkVideoToBlobSrc(videoEl, curSrc);
                }
            } catch (_) {}
        }
    }

    function bindVideoDiagnostics(videoEl) {
        if (!videoEl || videoEl.tagName !== "VIDEO") return;
        installVideoInstancePropertyHooks(videoEl);
        if (typeof videoEl.src === "string" && videoEl.src.length > 0 && !videoEl.__nf4kMediaSource) {
            linkVideoToBlobSrc(videoEl, videoEl.src);
        }
        if (!isRealPlaybackVideo(videoEl)) return;

        if (activeVideoEls.size > 3) {
            pruneStaleVideos();
        }
        activeVideoEls.add(videoEl);
        armorVideoInlineStyle(videoEl);
        observeVideoParent(videoEl);
        quantizeVideoElementBox(videoEl);

        if (videoEl.__nf4kVideoBound) return;
        videoEl.__nf4kVideoBound = true;

        // Per-<video> MutationObserver for `style` and `class` attributes (§3.3)
        if (typeof win.MutationObserver === "function") {
            try {
                const mo = new win.MutationObserver(() => {
                    if (!videoEl.__nf4kApplyingStyle && isRealPlaybackVideo(videoEl)) {
                        quantizeVideoElementBox(videoEl);
                    }
                });
                mo.observe(videoEl, { attributes: true, attributeFilter: ["style", "class"] });
                videoEl.__nf4kStyleObserver = mo;
            } catch (_) {}
        }

        if (typeof videoEl.addEventListener === "function") {
            const onEmptied = () => {
                detachVideoMediaKeysAndSource(videoEl);
                resetVideoOutputRectBarrier(videoEl, true);
            };
            onEmptied.__nf4kInternal = true;
            videoEl.addEventListener("emptied", onEmptied);

            const onLoadStart = () => {
                if (
                    !(
                        videoEl.__nf4kMediaSource &&
                        videoEl.__nf4kMediaSource.__nf4kVideoSb &&
                        videoEl.__nf4kMediaSource.__nf4kVideoSb.__nf4kBootstrapInFlight
                    )
                ) {
                    resetVideoOutputRectBarrier(videoEl, false);
                }
                quantizeVideoElementBox(videoEl);
            };
            onLoadStart.__nf4kInternal = true;
            videoEl.addEventListener("loadstart", onLoadStart);

            const onPlaying = () => {
                videoEl.__nf4kHasPlayed = true;
                setHdcpE100RetryVid("");
                removePrerollStageIfEmpty(false);
                cleanupTemporaryAncestorOverrides(videoEl, false, false);
                observeVideoParent(videoEl);
                quantizeVideoElementBox(videoEl);
            };
            onPlaying.__nf4kInternal = true;
            videoEl.addEventListener("playing", onPlaying);

            const onError = () => {
                notifyVideoAnchorProgress(videoEl);
                resetVideoOutputRectBarrier(videoEl, true);
            };
            onError.__nf4kInternal = true;
            videoEl.addEventListener("error", onError);

            const onResize = () => {
                quantizeVideoElementBox(videoEl);
                notifyVideoAnchorProgress(videoEl);
                if (!videoEl.paused || videoEl.videoWidth > 0) {
                    updateLiveVideoReadout(videoEl);
                }
            };
            onResize.__nf4kInternal = true;
            videoEl.addEventListener("resize", onResize);

            const onLoadedMetadata = () => {
                ensurePreFirstFrameWatchVideoStaged(videoEl);
                quantizeVideoElementBox(videoEl);
                notifyVideoAnchorProgress(videoEl);
                if (videoEl.videoWidth > 0) {
                    updateLiveVideoReadout(videoEl);
                }
            };
            onLoadedMetadata.__nf4kInternal = true;
            videoEl.addEventListener("loadedmetadata", onLoadedMetadata);

            const onCanPlay = () => {
                ensurePreFirstFrameWatchVideoStaged(videoEl);
                quantizeVideoElementBox(videoEl);
                notifyVideoAnchorProgress(videoEl);
            };
            onCanPlay.__nf4kInternal = true;
            videoEl.addEventListener("canplay", onCanPlay);

            const onWaiting = () => {
                ensurePreFirstFrameWatchVideoStaged(videoEl);
            };
            onWaiting.__nf4kInternal = true;
            videoEl.addEventListener("waiting", onWaiting);
        }
    }

    // HDR Lease 5000ms Watch Heartbeat & Keepalive Page-Unload Release (`pagehide` + `beforeunload` fallback)
    if (typeof win.setInterval === "function") {
        win.setInterval(() => {
            if (activeVideoEls.size > 1) {
                pruneStaleVideos();
            }
            sendHdrLeaseHeartbeatIfActive();
        }, 5000);
    }
    if (typeof win.addEventListener === "function") {
        win.addEventListener("pagehide", () => {
            releaseHdrLeaseOnPageUnload();
        });
        win.addEventListener("beforeunload", () => {
            releaseHdrLeaseOnPageUnload();
        });
        win.addEventListener("pageshow", () => {
            pageUnloadReleaseSent = false;
            reloadingForHdrSwitch = false;
            if (isWatchPage()) {
                sendHdrLeaseHeartbeatIfActive();
            }
        });
    }

    if (win.document && typeof win.document.addEventListener === "function") {
        if (typeof win.document.createElement === "function" && !win.document.__nf4kCreateElPatched) {
            const origCreateEl = win.document.createElement;
            win.document.createElement = function (tagName, ...rest) {
                const el = origCreateEl.call(this, tagName, ...rest);
                try {
                    if (el && String(tagName || "").toUpperCase() === "VIDEO") {
                        installVideoInstancePropertyHooks(el);
                    }
                } catch (_) {}
                return el;
            };
            win.document.__nf4kCreateElPatched = true;
        }

        if (typeof win.addEventListener === "function") {
            win.addEventListener("DOMContentLoaded", mountBadge);
            win.addEventListener("resize", () => {
                if (prerollStageEl && !prerollStageEl.removed) {
                    applyPrerollStageLayout(prerollStageEl, isWatchPage());
                }
                for (const v of activeVideoEls) {
                    quantizeVideoElementBox(v);
                }
            });
            win.addEventListener("popstate", checkSpaRouteTransition);
            win.addEventListener("focus", () => {
                probeCompanionStatus(true);
            });
            if (typeof win.document.addEventListener === "function") {
                win.document.addEventListener("visibilitychange", () => {
                    if (!win.document.hidden) {
                        probeCompanionStatus(true);
                    }
                });
            }
            win.addEventListener(
                "mousemove",
                (ev) => {
                    if (!badgeEl || hudMode === "hidden" || !ev) return;
                    const now = nowMs();
                    if (now - lastTopRightMouseMoveTs < 200) return;
                    lastTopRightMouseMoveTs = now;
                    const vw = Number(win.innerWidth) || 1920;
                    if (ev.clientX >= vw - 440 && ev.clientY >= 0 && ev.clientY <= 160) {
                        if (badgeEl.style.opacity === "0") {
                            badgeEl.style.display = "block";
                            badgeEl.style.opacity = "1";
                            badgeEl.style.pointerEvents = "auto";
                            renderBadge();
                        }
                        if (!badgeHovering && hudMode === "compact" && !hasError && !hasWarning) {
                            scheduleAutoFadeAfterPlaying(4500);
                        }
                    }
                },
                { passive: true }
            );
            win.addEventListener(
                "keydown",
                (ev) => {
                    if (!ev || !ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
                    const keyLow = String(ev.key || "").toLowerCase();
                    const isQ = ev.code === "KeyQ" || keyLow === "q";
                    const isH = ev.code === "KeyH" || keyLow === "h";
                    if (!isQ && !isH) return;
                    const tgt = ev.target;
                    if (tgt) {
                        const tag = String(tgt.tagName || "").toUpperCase();
                        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tgt.isContentEditable) {
                            return;
                        }
                    }
                    if (typeof ev.preventDefault === "function") ev.preventDefault();
                    if (typeof ev.stopPropagation === "function") ev.stopPropagation();
                    if (isQ) {
                        cycleHudMode();
                    } else if (isH) {
                        toggleRangePref("hotkey");
                    }
                },
                true
            );
        }

        // Hook SPA History API (`pushState` / `replaceState`) for clean episode transitions (#121 Item 4)
        try {
            if (win.history && !win.history.__nf4kHistoryPatched) {
                for (const fnName of ["pushState", "replaceState"]) {
                    if (typeof win.history[fnName] === "function") {
                        const origHistFn = win.history[fnName];
                        win.history[fnName] = function (...args) {
                            const ret = origHistFn.apply(this, args);
                            try {
                                checkSpaRouteTransition();
                            } catch (_) {}
                            return ret;
                        };
                    }
                }
                win.history.__nf4kHistoryPatched = true;
            }
        } catch (_) {}

        // Self-rearming Multi-Monitor DPI (`devicePixelRatio`) & Live `Win + Alt + B` HDR listeners (#121 Items 2 & 3)
        const watchDprChanges = () => {
            if (typeof win.matchMedia !== "function") return;
            try {
                const curDpr = Number(win.devicePixelRatio) || 1;
                const mql = win.matchMedia("(resolution: " + curDpr + "dppx)");
                if (mql && typeof mql.addEventListener === "function") {
                    mql.addEventListener(
                        "change",
                        () => {
                            if (prerollStageEl && !prerollStageEl.removed) {
                                applyPrerollStageLayout(prerollStageEl, isWatchPage());
                            }
                            for (const v of activeVideoEls) {
                                quantizeVideoElementBox(v);
                            }
                            watchDprChanges();
                        },
                        { once: true }
                    );
                }
            } catch (_) {}
        };
        watchDprChanges();

        try {
            if (typeof win.matchMedia === "function") {
                const hdrMql = win.matchMedia("(dynamic-range: high)");
                if (hdrMql && typeof hdrMql.addEventListener === "function") {
                    hdrMql.addEventListener("change", () => {
                        const from1Click = companionHdrOverride !== null && nowMs() <= companionHdrOverrideUntil;
                        companionHdrOverride = null;
                        if (!from1Click && companionStatus && companionStatus.display) {
                            delete companionStatus.display.hdr_enabled;
                        }
                        recordRecentHdrSwitchTimestamp();
                        const nowHdr = isHdrDisplayActive();
                        if (nowHdr) {
                            resetTransientForceSdr();
                        } else if (!from1Click) {
                            setLeaseArmedInSession(false);
                        }
                        logStatus("HDR_TOGGLE:" + (nowHdr ? "ON" : "OFF"));
                        syncDetailModalAdvisor();
                        if (isWatchPage()) {
                            if (!from1Click && !hdrSwitchInFlight && !reloadingForHdrSwitch) {
                                const curVid = getActiveWatchVideoId();
                                if (curVid) {
                                    setManualOverrideVid(curVid);
                                }
                                resetTransientForceSdr();
                                reloadingForHdrSwitch = true;
                                showTemporaryNoticeBanner(
                                    "⏳ 检测到系统 HDR 切换 · 正在等待 HDCP 2.2 硬件握手就绪后自动续播 4K…",
                                    6500
                                );
                                releaseAllActiveMediaPipelines(200)
                                    .then(() => waitForPlayReadyHdcpAndHdrSettled(isHdrDisplayActive(), 5500))
                                    .then((hdcpRes) => {
                                        logStatus(
                                            "HDCP22_EXT_WAIT:" +
                                                (hdcpRes.settled ? "OK" : "TIMEOUT") +
                                                ":" +
                                                Math.round(hdcpRes.elapsedMs) +
                                                "ms"
                                        );
                                        try {
                                            if (win.location && typeof win.location.reload === "function") {
                                                reloadingForHdrSwitch = true;
                                                win.location.reload();
                                            }
                                        } catch (_) {}
                                        win.setTimeout(() => {
                                            reloadingForHdrSwitch = false;
                                        }, 1500);
                                    });
                            }
                        } else {
                            renderBadge();
                        }
                    });
                }
            }
        } catch (_) {}

        win.setTimeout(mountBadge, 1500);

        win.document.addEventListener(
            "emptied",
            (ev) => {
                const t = ev && ev.target;
                if (t && t.tagName === "VIDEO") {
                    detachVideoMediaKeysAndSource(t);
                    resetVideoOutputRectBarrier(t, true);
                }
            },
            true
        );

        win.document.addEventListener(
            "loadstart",
            (ev) => {
                const t = ev && ev.target;
                if (t && t.tagName === "VIDEO" && isRealPlaybackVideo(t)) {
                    if (
                        !(
                            t.__nf4kMediaSource &&
                            t.__nf4kMediaSource.__nf4kVideoSb &&
                            t.__nf4kMediaSource.__nf4kVideoSb.__nf4kBootstrapInFlight
                        )
                    ) {
                        resetVideoOutputRectBarrier(t, false);
                    }
                    bindVideoDiagnostics(t);
                }
            },
            true
        );

        win.document.addEventListener(
            "playing",
            (ev) => {
                const t = ev && ev.target;
                if (t && t.tagName === "VIDEO" && isRealPlaybackVideo(t)) {
                    if (noticeBannerMsg && noticeBannerMsg.includes("正在刷新重新拉流")) {
                        noticeBannerMsg = "";
                        if (noticeTimer !== null) {
                            win.clearTimeout(noticeTimer);
                            noticeTimer = null;
                        }
                    }
                    setHdcpE100RetryVid("");
                    removePrerollStageIfEmpty(false);
                    cleanupTemporaryAncestorOverrides(t, false, false);
                    clearFatalDomWatchdogs();
                    bindVideoDiagnostics(t);
                    updateLiveVideoReadout(t);
                    if (liveVideoState) liveVideoState.playing = true;
                    scheduleAutoFadeAfterPlaying();
                }
            },
            true
        );

        win.document.addEventListener(
            "loadedmetadata",
            (ev) => {
                const t = ev && ev.target;
                if (t && t.tagName === "VIDEO" && isRealPlaybackVideo(t)) {
                    ensurePreFirstFrameWatchVideoStaged(t);
                    bindVideoDiagnostics(t);
                    if (t.videoWidth > 0) {
                        updateLiveVideoReadout(t);
                    }
                }
            },
            true
        );

        win.document.addEventListener(
            "canplay",
            (ev) => {
                const t = ev && ev.target;
                if (t && t.tagName === "VIDEO" && isRealPlaybackVideo(t)) {
                    ensurePreFirstFrameWatchVideoStaged(t);
                    bindVideoDiagnostics(t);
                }
            },
            true
        );

        win.document.addEventListener(
            "waiting",
            (ev) => {
                const t = ev && ev.target;
                if (t && t.tagName === "VIDEO" && isRealPlaybackVideo(t)) {
                    ensurePreFirstFrameWatchVideoStaged(t);
                }
            },
            true
        );

        win.document.addEventListener(
            "error",
            (ev) => {
                const t = ev && ev.target;
                if (t && t.tagName === "VIDEO" && t.error) {
                    resetVideoOutputRectBarrier(t, true);
                    hasError = true;
                    const errText = "ERR:" + t.error.code + ":" + (t.error.message || "no_msg");
                    if (lastHdrToggleTs > 0 && nowMs() - lastHdrToggleTs <= 5000) {
                        errorBannerMsg = "⚠️ 刚切换系统 HDR 导致硬件交换链重置，按 F5 刷新即可恢复 4K 播放";
                        logStatus("HINT:HDR_TOGGLE_F5", true);
                    } else if (
                        companionOfflineDetected &&
                        !companionApiOnline &&
                        /887A0001|8007139F/i.test(String(t.error.message || ""))
                    ) {
                        errorBannerMsg =
                            "⚠️ 4K DComp 守护进程未运行导致 0x887A0001 · 请双击「Netflix_4K_控制中心.cmd」启动守护后按 F5";
                    } else if (!isStartupGpuFallback) {
                        errorBannerMsg =
                            "⚠️ 播放管线异常 (code=" +
                            t.error.code +
                            ") · 按 Alt+Q 查看底层诊断或运行「Netflix_4K_控制中心.cmd」体检";
                    }
                    clearFadeTimers();
                    if (hudMode === "hidden") {
                        hudMode = "compact";
                    }
                    ensureBadgeVisible();
                    logStatus(errText);
                    probeCompanionStatus(true);
                }
            },
            true
        );
    }

    try {
        if (win.URL && typeof win.URL.createObjectURL === "function" && !win.URL.__nf4kUrlPatched) {
            const origCreateObjUrl = win.URL.createObjectURL;
            win.URL.createObjectURL = function (obj, ...rest) {
                const url = origCreateObjUrl.call(this, obj, ...rest);
                try {
                    if (
                        obj &&
                        typeof url === "string" &&
                        ((win.MediaSource && obj instanceof win.MediaSource) ||
                            typeof obj.addSourceBuffer === "function")
                    ) {
                        storeBlobMediaSource(url, obj);
                        obj.__nf4kObjectUrl = url;
                    }
                } catch (_) {}
                return url;
            };
            if (typeof win.URL.revokeObjectURL === "function") {
                const origRevokeObjUrl = win.URL.revokeObjectURL;
                win.URL.revokeObjectURL = function (url, ...rest) {
                    try {
                        blobUrlToMediaSource.delete(url);
                    } catch (_) {}
                    return origRevokeObjUrl.call(this, url, ...rest);
                };
            }
            win.URL.__nf4kUrlPatched = true;
        }
    } catch (_) {}

    function waitMetadataReadyForRect(videoEl, P) {
        if (!videoEl) return P.resolve();
        if ((Number(videoEl.readyState) || 0) >= 1 || Number(videoEl.videoWidth) > 0) {
            return P.resolve();
        }
        if (typeof videoEl.addEventListener !== "function") {
            return P.resolve();
        }
        return new P((resolve) => {
            let done = false;
            let timerId = null;
            const finish = () => {
                if (done) return;
                done = true;
                if (timerId !== null) win.clearTimeout(timerId);
                if (typeof videoEl.removeEventListener === "function") {
                    videoEl.removeEventListener("loadedmetadata", finish);
                    videoEl.removeEventListener("error", finish);
                    videoEl.removeEventListener("emptied", finish);
                }
                resolve();
            };
            finish.__nf4kInternal = true;
            videoEl.addEventListener("loadedmetadata", finish);
            videoEl.addEventListener("error", finish);
            videoEl.addEventListener("emptied", finish);
            timerId = win.setTimeout(finish, 1500);
        });
    }

    function waitSingleCompositorFrame(P) {
        return new P((resolve) => {
            let settled = false;
            const done = () => {
                if (settled) return;
                settled = true;
                resolve();
            };
            if (typeof win.requestAnimationFrame === "function") {
                const tid = win.setTimeout(done, 25);
                win.requestAnimationFrame(() => {
                    win.clearTimeout(tid);
                    done();
                });
            } else {
                win.setTimeout(done, 16);
            }
        });
    }

    function waitTimeoutMs(ms, P) {
        let tid = null;
        const p = new P((resolve) => {
            tid = win.setTimeout(resolve, ms);
        });
        p.__nf4kCancel = () => {
            if (tid !== null) {
                win.clearTimeout(tid);
                tid = null;
            }
        };
        return p;
    }

    function isAncestorOfNode(ancestor, target) {
        let cur = target && (target.parentElement || target.parentNode);
        let depth = 0;
        while (cur && depth++ < 32) {
            if (cur === ancestor) return true;
            cur = cur.parentElement || cur.parentNode;
        }
        return false;
    }

    // ARCH-04 (#179/#180 Gate 21e): O(1) Zero-Reflow Fast-Path for global `Node.prototype.appendChild` / `insertBefore`!
    // Never run `quantizeVideoElementBox` -> `getBoundingClientRect()` when inserting unrelated `<div>`/`<span>` nodes.
    function handleInsertedSubtreeForActiveVideos(child) {
        if (!child || typeof child !== "object") return;
        if (child.nodeType && child.nodeType !== 1 && child.nodeType !== 11) return;
        if (child.__nf4kPropsHooked || child.tagName === "VIDEO") {
            bindVideoDiagnostics(child);
            if (!child.__nf4kOutputRectSettled && isElementConnected(child)) {
                unhideVideoAncestorsForCompositor(child);
            }
            return;
        }
        if (activeVideoEls.size === 0) return;
        if (
            child.childElementCount === 0 ||
            (Array.isArray(child.children) && child.children.length === 0)
        ) {
            return;
        }
        const hasContains = typeof child.contains === "function";
        for (const v of activeVideoEls) {
            const hit = hasContains ? child.contains(v) : isAncestorOfNode(child, v);
            if (!hit) continue;
            if (!v.__nf4kOutputRectSettled && isElementConnected(v)) {
                unhideVideoAncestorsForCompositor(v);
            }
            observeVideoParent(v);
            quantizeVideoElementBox(v);
        }
    }

    function createPlayAbortError() {
        try {
            if (typeof win.DOMException === "function") {
                return new win.DOMException(
                    "The play() request was interrupted by a call to pause().",
                    "AbortError"
                );
            }
        } catch (_) {}
        const err = new (win.Error || Error)("The play() request was interrupted by a call to pause().");
        err.name = "AbortError";
        return err;
    }

    // Synchronous DOM insertion, Akira `removeAttribute("style")` armor, & media element hooks
    try {
        const nodeProto = (win.Node && win.Node.prototype) || (win.Element && win.Element.prototype);
        if (nodeProto && !nodeProto.__nf4kDomAlignPatched) {
            if (typeof nodeProto.appendChild === "function") {
                const origAppendChild = nodeProto.appendChild;
                nodeProto.appendChild = function (child, ...rest) {
                    const res = origAppendChild.call(this, child, ...rest);
                    try {
                        handleInsertedSubtreeForActiveVideos(child);
                    } catch (_) {}
                    return res;
                };
            }
            if (typeof nodeProto.insertBefore === "function") {
                const origInsertBefore = nodeProto.insertBefore;
                nodeProto.insertBefore = function (child, refNode, ...rest) {
                    const res = origInsertBefore.call(this, child, refNode, ...rest);
                    try {
                        handleInsertedSubtreeForActiveVideos(child);
                    } catch (_) {}
                    return res;
                };
            }
            nodeProto.__nf4kDomAlignPatched = true;
        }

        const elProtos = new Set(
            [
                win.Element && win.Element.prototype,
                win.HTMLElement && win.HTMLElement.prototype,
                win.HTMLVideoElement && win.HTMLVideoElement.prototype,
            ].filter(Boolean)
        );
        for (const ep of elProtos) {
            if (typeof ep.removeAttribute === "function" && !ep.__nf4kRemoveAttrPatched) {
                const origRemoveAttr = ep.removeAttribute;
                ep.removeAttribute = function (name, ...rest) {
                    if (!this || this.__nf4kIsNonVideo) {
                        return origRemoveAttr.call(this, name, ...rest);
                    }
                    if (!this.__nf4kPropsHooked && this.tagName !== "VIDEO") {
                        this.__nf4kIsNonVideo = true;
                        return origRemoveAttr.call(this, name, ...rest);
                    }
                    if (typeof name === "string") {
                        const lower = name.toLowerCase();
                        if (lower === "style") {
                            this.__nf4kApplyingStyle = true;
                            let res;
                            try {
                                res = origRemoveAttr.call(this, name, ...rest);
                            } finally {
                                this.__nf4kApplyingStyle = false;
                            }
                            try {
                                armorVideoInlineStyle(this);
                                quantizeVideoElementBox(this);
                            } catch (_) {}
                            return res;
                        }
                        if (lower === "src") {
                            const res = origRemoveAttr.call(this, name, ...rest);
                            try {
                                if (this.__nf4kMediaSource && this.__nf4kMediaSource.__nf4kVideoEl === this) {
                                    this.__nf4kMediaSource.__nf4kVideoEl = null;
                                }
                                this.__nf4kMediaSource = null;
                            } catch (_) {}
                            return res;
                        }
                    }
                    return origRemoveAttr.call(this, name, ...rest);
                };
                ep.__nf4kRemoveAttrPatched = true;
            }
            if (typeof ep.setAttribute === "function" && !ep.__nf4kSetAttrPatched) {
                const origSetAttr = ep.setAttribute;
                ep.setAttribute = function (name, value, ...rest) {
                    if (!this || this.__nf4kIsNonVideo) {
                        return origSetAttr.call(this, name, value, ...rest);
                    }
                    if (!this.__nf4kPropsHooked && this.tagName !== "VIDEO") {
                        this.__nf4kIsNonVideo = true;
                        return origSetAttr.call(this, name, value, ...rest);
                    }
                    const res = origSetAttr.call(this, name, value, ...rest);
                    try {
                        if (typeof name === "string") {
                            const lower = name.toLowerCase();
                            if (lower === "src") {
                                linkVideoToBlobSrc(this, String(value || ""));
                            } else if (lower === "style" && !this.__nf4kApplyingStyle) {
                                quantizeVideoElementBox(this);
                            }
                        }
                    } catch (_) {}
                    return res;
                };
                ep.__nf4kSetAttrPatched = true;
            }
        }

        const mediaProto =
            (win.HTMLMediaElement && win.HTMLMediaElement.prototype) ||
            (win.HTMLVideoElement && win.HTMLVideoElement.prototype);
        if (mediaProto && !mediaProto.__nf4kMediaAlignPatched) {
            // Prototype `src` descriptor hook
            try {
                let pCur = mediaProto;
                while (pCur && pCur !== Object.prototype) {
                    const d = Object.getOwnPropertyDescriptor(pCur, "src");
                    if (d && typeof d.set === "function") {
                        origProtoSrcGet = d.get;
                        origProtoSrcSet = d.set;
                        Object.defineProperty(pCur, "src", {
                            configurable: true,
                            enumerable: d.enumerable,
                            get() {
                                return origProtoSrcGet ? origProtoSrcGet.call(this) : "";
                            },
                            set(v) {
                                origProtoSrcSet.call(this, v);
                                try {
                                    linkVideoToBlobSrc(this, String(v || ""));
                                } catch (_) {}
                            },
                        });
                        break;
                    }
                    pCur = Object.getPrototypeOf(pCur);
                }
            } catch (_) {}

            if (typeof mediaProto.setMediaKeys === "function") {
                const origSetMK = mediaProto.setMediaKeys;
                origSetMediaKeysFn = origSetMK;
                mediaProto.setMediaKeys = function (mediaKeys, ...rest) {
                    try {
                        if (this && this.tagName === "VIDEO") {
                            this.__nf4kHasMediaKeys = Boolean(mediaKeys);
                            if (mediaKeys && typeof mediaKeys === "object") {
                                mediaKeys.__nf4kBoundVideo = this;
                                this.__nf4kBoundSessionGen = Number(mediaKeys.__nf4kSessionGen) || 0;
                                if (mediaKeys.__nf4kLicCommitted || mediaKeys._hasCommittedLicense) {
                                    this.__nf4kLicCommitted = true;
                                }
                            } else if (!mediaKeys) {
                                if (this.__nf4kAttachedMk && this.__nf4kAttachedMk.__nf4kBoundVideo === this) {
                                    this.__nf4kAttachedMk.__nf4kBoundVideo = null;
                                }
                                this.__nf4kMediaKeysResolved = false;
                            }
                            bindVideoDiagnostics(this);
                            if (mediaKeys && activeKeySystem === "SL3000" && !this.__nf4kOutputRectSettled) {
                                ensureVideoUnoccludedInDom(this);
                            }
                            if (mediaKeys && this.__nf4kAttachedMk === mediaKeys && this.__nf4kAttachedMkPromise) {
                                return this.__nf4kAttachedMkPromise;
                            }
                            this.__nf4kAttachedMk = mediaKeys || null;
                        }
                    } catch (_) {}
                    const p = origSetMK.call(this, mediaKeys, ...rest);
                    if (this && this.tagName === "VIDEO") {
                        this.__nf4kAttachedMkPromise = p;
                        if (mediaKeys) {
                            trackSetMediaKeysResolution(this, mediaKeys, p);
                        }
                    }
                    return p;
                };
            }

            if (typeof mediaProto.pause === "function") {
                const origPause = mediaProto.pause;
                mediaProto.pause = function (...args) {
                    try {
                        if (this && this.tagName === "VIDEO" && this.__nf4kPendingPlay) {
                            this.__nf4kPlayCancelled = true;
                            const hasBootInFlight = Boolean(
                                this.__nf4kMediaSource &&
                                    this.__nf4kMediaSource.__nf4kVideoSb &&
                                    this.__nf4kMediaSource.__nf4kVideoSb.__nf4kBootstrapInFlight
                            );
                            if (!hasBootInFlight) {
                                cleanupTemporaryAncestorOverrides(this, true, false);
                            }
                        }
                    } catch (_) {}
                    return origPause.apply(this, args);
                };
            }

            if (typeof mediaProto.play === "function") {
                const origPlay = mediaProto.play;
                mediaProto.play = function (...args) {
                    if (!this || this.tagName !== "VIDEO") {
                        return origPlay.apply(this, args);
                    }
                    const attachedMs = this.__nf4kMediaSource;
                    // Clear MSE (`RendererImpl`, e.g. unencrypted `/browse` billboard trailer): zero barrier delay!
                    if (attachedMs && attachedMs.__nf4kHasEncryptedVideo === false && !this.__nf4kHasMediaKeys) {
                        return origPlay.apply(this, args);
                    }
                    try {
                        bindVideoDiagnostics(this);
                    } catch (_) {}

                    if (this.__nf4kOutputRectSettled) {
                        return origPlay.apply(this, args);
                    }
                    if (this.__nf4kPendingPlay) {
                        return this.__nf4kPendingPlay;
                    }

                    const videoEl = this;
                    const P = win.Promise || Promise;
                    videoEl.__nf4kPlayCancelled = false;

                    // When an encrypted SL3000 MediaSource is attached, gate play() on `__nf4kRectSettledPromise`
                    // (resolved by `runDcompOutputRectGate` after Triple-Anchor + 480ms + 8 rAF, or 2650ms fail-open).
                    let isEncryptedSl3000Mse = Boolean(
                        activeKeySystem === "SL3000" &&
                            videoEl.__nf4kMediaSource &&
                            videoEl.__nf4kMediaSource.__nf4kHasEncryptedVideo === true
                    );
                    let bypassedAsClearMse = false;

                    let failOpenWait = null;
                    const clearFailOpenWait = () => {
                        if (failOpenWait && typeof failOpenWait.__nf4kCancel === "function") {
                            failOpenWait.__nf4kCancel();
                            failOpenWait = null;
                        }
                    };
                    const raceWithFailOpen = (barP) => {
                        clearFailOpenWait();
                        failOpenWait = waitTimeoutMs(2650, P);
                        return P.race([barP, failOpenWait]).finally(clearFailOpenWait);
                    };

                    const settleWait = isEncryptedSl3000Mse
                        ? raceWithFailOpen(ensureVideoSettleBarrier(videoEl)).then(() => {
                              if (videoEl.__nf4kPlayCancelled) throw createPlayAbortError();
                              if (videoEl.__nf4kOutputRectSettled) return;
                              ensureVideoUnoccludedInDom(videoEl);
                          })
                        : waitMetadataReadyForRect(videoEl, P).then(() => {
                              if (videoEl.__nf4kPlayCancelled) throw createPlayAbortError();
                              if (videoEl.error) return;
                              const curMs = videoEl.__nf4kMediaSource;
                              if (curMs && curMs.__nf4kHasEncryptedVideo === false && !videoEl.__nf4kHasMediaKeys) {
                                  bypassedAsClearMse = true;
                                  return;
                              }
                              if (
                                  activeKeySystem === "SL3000" &&
                                  curMs &&
                                  curMs.__nf4kHasEncryptedVideo === true &&
                                  !videoEl.__nf4kOutputRectSettled
                              ) {
                                  isEncryptedSl3000Mse = true;
                                  return raceWithFailOpen(ensureVideoSettleBarrier(videoEl)).then(() => {
                                      if (videoEl.__nf4kPlayCancelled) throw createPlayAbortError();
                                      if (videoEl.__nf4kOutputRectSettled) return;
                                      ensureVideoUnoccludedInDom(videoEl);
                                  });
                              }
                              ensureVideoUnoccludedInDom(videoEl);
                              try {
                                  void videoEl.offsetWidth;
                                  if (typeof videoEl.getBoundingClientRect === "function") {
                                      videoEl.getBoundingClientRect();
                                  }
                              } catch (_) {}
                              return waitSingleCompositorFrame(P)
                                  .then(() => {
                                      if (videoEl.__nf4kPlayCancelled) throw createPlayAbortError();
                                      ensureVideoUnoccludedInDom(videoEl);
                                      return waitSingleCompositorFrame(P);
                                  })
                                  .then(() => {
                                      if (videoEl.__nf4kPlayCancelled) throw createPlayAbortError();
                                      ensureVideoUnoccludedInDom(videoEl);
                                      return waitSingleCompositorFrame(P);
                                  })
                                  .then(() => {
                                      if (videoEl.__nf4kPlayCancelled) throw createPlayAbortError();
                                      ensureVideoUnoccludedInDom(videoEl);
                                      return waitSingleCompositorFrame(P);
                                  })
                                  .then(() => {
                                      if (videoEl.__nf4kPlayCancelled) throw createPlayAbortError();
                                      return waitTimeoutMs(180, P);
                                  });
                          });

                    const barrierPromise = new P((resolve, reject) => {
                        settleWait
                            .then(() => {
                                videoEl.__nf4kPendingPlay = null;
                                if (videoEl.__nf4kPlayCancelled) {
                                    if (!isEncryptedSl3000Mse) {
                                        cleanupTemporaryAncestorOverrides(videoEl, true, false);
                                    }
                                    throw createPlayAbortError();
                                }
                                if (bypassedAsClearMse) {
                                    return origPlay.apply(videoEl, args);
                                }
                                quantizeVideoElementBox(videoEl);
                                schedulePostSettleUnhideSafetyCleanup(videoEl, 1500);
                                if (!isEncryptedSl3000Mse) {
                                    videoEl.__nf4kRectVerified = true;
                                    resolveVideoRectSettled(videoEl);
                                    upsertStatus("RECT:", "RECT:SETTLED");
                                } else if (!videoEl.__nf4kOutputRectSettled) {
                                    resolveVideoRectSettled(videoEl);
                                    upsertStatus("RECT:", videoEl.__nf4kRectVerified ? "RECT:SETTLED" : "WARN:RECT_UNVERIFIED");
                                }
                                return origPlay.apply(videoEl, args);
                            })
                            .then(resolve, (err) => {
                                videoEl.__nf4kPendingPlay = null;
                                if (!isEncryptedSl3000Mse) {
                                    cleanupTemporaryAncestorOverrides(videoEl, true, false);
                                }
                                reject(err);
                            });
                    });

                    videoEl.__nf4kPendingPlay = barrierPromise;
                    return barrierPromise;
                };
            }
            mediaProto.__nf4kMediaAlignPatched = true;
        }
    } catch (_) {}

    // Passive User-Agent check for Edge GPU-compositing fallback (`user_agent_dcomp_workaround` strips `Edg/`).
    // IMPORTANT: Never create a WebGL/WebGL2 canvas context at document-start (avoid triggering ANGLE EnumAdapters1).
    function detectEdgeGpuFallback() {
        try {
            const ua = String((win.navigator && win.navigator.userAgent) || "");
            if (ua.length > 0 && !/\bEdg\//i.test(ua)) {
                return "UA_NO_EDG";
            }
        } catch (_) {}
        return null;
    }

    const startupGpuFallback = detectEdgeGpuFallback();
    if (startupGpuFallback) {
        hasError = true;
        isStartupGpuFallback = true;
        errorBannerMsg = "⚠️ Edge 硬件加速异常降级 (Widevine)：地址栏输入 edge://restart 重启浏览器即可恢复 4K";
        logStatus("ERR:GPU_FALLBACK(RUN_edge://restart):" + startupGpuFallback, true);
    }

    // 1. Patch NavigatorUAData.prototype.getHighEntropyValues -> platformVersion "15.0.0"
    try {
        const patchHEV = (proto) => {
            if (!proto || typeof proto.getHighEntropyValues !== "function" || proto.__nf4kPatched) return;
            const orig = proto.getHighEntropyValues;
            Object.defineProperty(proto, "getHighEntropyValues", {
                configurable: true,
                writable: true,
                value: async function (hints) {
                    const values = await orig.call(this, hints);
                    if (
                        values &&
                        (typeof values.platformVersion === "string" ||
                            (Array.isArray(hints) && hints.includes("platformVersion")))
                    ) {
                        const prev = values.platformVersion || "?";
                        logStatus("UAD:" + prev + "->15.0.0", true);
                        const out = win.Object ? new win.Object() : {};
                        Object.assign(out, values, { platformVersion: "15.0.0" });
                        return out;
                    }
                    return values;
                },
            });
            proto.__nf4kPatched = true;
        };
        if (win.NavigatorUAData && win.NavigatorUAData.prototype) {
            patchHEV(win.NavigatorUAData.prototype);
        }
        if (win.navigator && win.navigator.userAgentData) {
            patchHEV(Object.getPrototypeOf(win.navigator.userAgentData));
        }
    } catch (e) {
        logStatus("UAD_ERR:" + e.message);
    }

    // 2. Dynamic Multi-Monitor DPI Normalization on window.screen (live `win.devicePixelRatio` -> >=3840x2160 physical)
    try {
        if (win.screen) {
            const screenProto =
                win.Screen && win.Screen.prototype && win.screen instanceof win.Screen
                    ? win.Screen.prototype
                    : null;
            const getOrigScreenGetter = (prop) => {
                for (const obj of [screenProto, win.screen]) {
                    if (!obj) continue;
                    try {
                        const d = Object.getOwnPropertyDescriptor(obj, prop);
                        if (d && typeof d.get === "function") return d.get;
                    } catch (_) {}
                }
                return null;
            };
            const origWGet = getOrigScreenGetter("width");
            const origHGet = getOrigScreenGetter("height");
            const origDepthGet = getOrigScreenGetter("colorDepth");
            const initRawW = Number(win.screen.width) || 0;
            const initRawH = Number(win.screen.height) || 0;
            const initRawDepth = Number(win.screen.colorDepth) || 24;

            const readRawW = () => {
                if (origWGet) {
                    try {
                        const v = Number(origWGet.call(win.screen));
                        if (v > 0) return v;
                    } catch (_) {}
                }
                return initRawW;
            };
            const readRawH = () => {
                if (origHGet) {
                    try {
                        const v = Number(origHGet.call(win.screen));
                        if (v > 0) return v;
                    } catch (_) {}
                }
                return initRawH;
            };
            const readRawDepth = () => {
                if (origDepthGet) {
                    try {
                        const v = Number(origDepthGet.call(win.screen));
                        if (v > 0) return v;
                    } catch (_) {}
                }
                return initRawDepth;
            };

            const computeTargetW = () => {
                const rw = readRawW();
                const dpr = Number(win.devicePixelRatio) || 1;
                return Math.max(rw, Math.round(rw * dpr), 3840);
            };
            const computeTargetH = () => {
                const rh = readRawH();
                const dpr = Number(win.devicePixelRatio) || 1;
                return Math.max(rh, Math.round(rh * dpr), 2160);
            };
            const computeDepth = () => {
                const rd = readRawDepth();
                const sdrDepth = rd > 0 && rd <= 24 ? rd : 24;
                return isHdrDisplayActive() ? Math.max(rd, 30) : sdrDepth;
            };

            const screenTarget = screenProto || win.screen;
            const dimProps = {
                width: computeTargetW,
                height: computeTargetH,
                availWidth: computeTargetW,
                availHeight: computeTargetH,
                colorDepth: computeDepth,
                pixelDepth: computeDepth,
            };
            for (const [prop, getter] of Object.entries(dimProps)) {
                try {
                    Object.defineProperty(screenTarget, prop, {
                        configurable: true,
                        enumerable: true,
                        get: getter,
                    });
                } catch (_) {
                    try {
                        Object.defineProperty(win.screen, prop, {
                            configurable: true,
                            enumerable: true,
                            get: getter,
                        });
                    } catch (__) {}
                }
            }
            const bootTargetW = computeTargetW();
            const bootTargetH = computeTargetH();
            if (initRawW > 0 && (initRawW < 3840 || initRawH < 2160)) {
                logStatus("DPI:" + initRawW + "x" + initRawH + "->" + bootTargetW + "x" + bootTargetH, true);
            }
        }
    } catch (_) {}

    // 3. Trap window._cad_global & window._cad_global.config (`q` @ 2298142) before `f(u, q)` populates `q`
    function lockCadmiumConfig(cfg) {
        if (!cfg || typeof cfg !== "object") return cfg;
        for (const [k, forcedVal] of Object.entries(FORCED_CADMIUM_CONFIG)) {
            const stableVal = Array.isArray(forcedVal)
                ? win.Array && typeof win.Array.from === "function"
                    ? win.Array.from(forcedVal)
                    : forcedVal.slice()
                : forcedVal;
            try {
                Object.defineProperty(cfg, k, {
                    configurable: true,
                    enumerable: true,
                    get() {
                        return stableVal;
                    },
                    set(_ignored) {
                        // Silently absorb f(u, q) strict-mode assignments while keeping forced override active
                    },
                });
            } catch (_) {
                try {
                    cfg[k] = stableVal;
                } catch (__) {}
            }
        }
        try {
            Object.defineProperty(cfg, "enableDDPlusAtmos", {
                configurable: true,
                enumerable: true,
                get() {
                    return Boolean(hasNativeDolbyAtmosSupport());
                },
                set(_ignored) {},
            });
        } catch (_) {}
        logStatus("CFG:OK", true);
        return cfg;
    }

    function hookCadGlobalObject(cg) {
        if (!cg || typeof cg !== "object" || cg.__nf4kHooked) return cg;
        let currentCfg = cg.config !== undefined ? lockCadmiumConfig(cg.config) : undefined;
        try {
            Object.defineProperty(cg, "config", {
                configurable: true,
                enumerable: true,
                get() {
                    return currentCfg;
                },
                set(nextCfg) {
                    currentCfg = lockCadmiumConfig(nextCfg);
                },
            });
            Object.defineProperty(cg, "__nf4kHooked", {
                configurable: true,
                enumerable: false,
                value: true,
            });
        } catch (_) {}
        return cg;
    }

    try {
        let cadGlobalVal = win._cad_global !== undefined ? hookCadGlobalObject(win._cad_global) : undefined;
        Object.defineProperty(win, "_cad_global", {
            configurable: true,
            enumerable: true,
            get() {
                return cadGlobalVal;
            },
            set(nextVal) {
                cadGlobalVal = hookCadGlobalObject(nextVal);
            },
        });
    } catch (_) {}

    // 4. Neutralize KeySystemRestrictor cached "errors" in IndexedDB (prevents SL3000 blacklist)
    try {
        if (win.IDBObjectStore && win.IDBObjectStore.prototype) {
            const proto = win.IDBObjectStore.prototype;
            const emptyErrorsRecord = () => origJsonParse('{"name":"errors","data":{"version":1,"errors":[]}}');
            if (typeof proto.get === "function" && !proto.__nf4kIdbPatched) {
                const origGet = proto.get;
                proto.get = function (key, ...rest) {
                    const req = origGet.call(this, key, ...rest);
                    if (key === "errors" && req && typeof req === "object") {
                        try {
                            Object.defineProperty(req, "result", {
                                configurable: true,
                                get: emptyErrorsRecord,
                            });
                        } catch (_) {}
                    }
                    return req;
                };
                if (typeof proto.put === "function") {
                    const origPut = proto.put;
                    proto.put = function (val, ...rest) {
                        if (val && typeof val === "object" && val.name === "errors") {
                            val = emptyErrorsRecord();
                        }
                        return origPut.call(this, val, ...rest);
                    };
                }
                proto.__nf4kIdbPatched = true;
            }
        }
    } catch (_) {}

    // 5. MSMediaKeys fixes for PlayReady SL3000 Discrete GPU (AMD / NVIDIA / Intel) + 150% DPI display-res-* + safe E-AC-3 5.1 HQ unlock
    function sanitizeMsFeaturesMime(mimeType) {
        if (typeof mimeType !== "string") return mimeType;
        let out = mimeType
            .replace(/,?display-res-[xy]=\d+/gi, "")
            .replace(/features=",+/i, 'features="')
            .replace(/,+\s*"/g, '"')
            .replace(/;\s*features=""/i, "");
        if (!isHdrDisplayActive() && out.includes("display-bpc=10") && !out.includes("hdr=1")) {
            out = out.replace(/display-bpc=10/gi, "display-bpc=8");
        }
        return out;
    }

    if (win.MSMediaKeys) {
        if (typeof win.MSMediaKeys.isTypeSupported === "function") {
            const origIsSupported = win.MSMediaKeys.isTypeSupported.bind(win.MSMediaKeys);
            win.MSMediaKeys.isTypeSupported = function (keySystem, mimeType, ...rest) {
                // ARCH-02c (#179/#180 Gate 21c): Do NOT block H.264 High/Main (`avc1.6400`/`4d40`) when GPU fallback is active!
                if (!isGpuFallbackActive() && typeof mimeType === "string" && /avc1\.(?:6400|4d40)/i.test(mimeType)) {
                    return false;
                }
                return origIsSupported(keySystem, mimeType, ...rest);
            };
        }

        if (typeof win.MSMediaKeys.isTypeSupportedWithFeatures === "function") {
            const origWithFeatures = win.MSMediaKeys.isTypeSupportedWithFeatures.bind(win.MSMediaKeys);
            win.MSMediaKeys.isTypeSupportedWithFeatures = function (keySystem, mimeType, ...rest) {
                if (typeof mimeType !== "string") {
                    return origWithFeatures(keySystem, mimeType, ...rest);
                }
                const cleaned = sanitizeMsFeaturesMime(mimeType);
                if (
                    isGpuFallbackActive() &&
                    (/hev1|hvc1|cenc-clearlead|audio-endpoint-codec=DD\+JOC/i.test(cleaned) ||
                        String(keySystem || "").includes("3000"))
                ) {
                    return "";
                }

                if (cleaned.includes("avc1") && cleaned.includes("cenc-clearlead")) {
                    const hevcProbe = cleaned.replace(/codecs="?avc1[^";]*"?/, 'codecs="hev1.1.6.L93.B0,mp4a"');
                    const r = origWithFeatures(keySystem, hevcProbe, ...rest);
                    logStatus("fne:" + (r || "empty"), true);
                    return r;
                }

                if (cleaned.includes("audio-endpoint-codec=DD+JOC")) {
                    const nativeRes = origWithFeatures(keySystem, cleaned, ...rest);
                    if (nativeRes === "probably") return nativeRes;
                    if (hasEc3Support()) {
                        logStatus("DDP:5.1HQ", true);
                        return "probably";
                    }
                    return nativeRes;
                }

                return origWithFeatures(keySystem, cleaned, ...rest);
            };
        }

        if (win.MSMediaKeys.prototype && typeof win.MSMediaKeys.prototype.createSession === "function") {
            const origCreateSession = win.MSMediaKeys.prototype.createSession;
            win.MSMediaKeys.prototype.createSession = function (mimeType, ...rest) {
                return origCreateSession.call(this, sanitizeMsFeaturesMime(mimeType), ...rest);
            };
        }
    }

    // 6. Outgoing Manifest Request Rewriter (MslTransport + SocketRouterTransport + VideoPreparer)
    const BROWSE_ENCRYPTED_SDR_PTK_PROFILES = [
        "hevc-main10-L30-dash-cenc",
        "hevc-main10-L31-dash-cenc",
        "hevc-main10-L40-dash-cenc",
    ];
    const GPU_FALLBACK_H264_PROFILES = [
        "playready-h264hpl40-dash",
        "playready-h264mpl40-dash",
        "playready-h264bpl30-dash",
        "playready-h264hpl31-dash",
        "playready-h264mpl31-dash",
        "h264hpl40-dash",
        "h264mpl40-dash",
    ];

    // Collision B Root Fix (#178 §2.2 / #180 Gate 21b):
    // PlayReady-encrypted `/browse` preview trailers bind to `VideoSession`'s singleton `.3000` `SL3000` `MediaKeys`.
    // Strip `-prk-do` (Clearlead ~1.75s unencrypted->SL3000 mid-stream switch!), `-prk`, `h264`, `av1-`, `vp9-`,
    // `hevc-dv*`, `hevc-hdr-*`, and `ddplus-*`, replacing video profiles with pure non-Clearlead SDR PTK HEVC!
    function rewriteEncryptedBrowseTrailerProfiles(arr, isVideoOnly = false) {
        if (!Array.isArray(arr) || arr.length === 0) return arr;
        const hasAnyVideo =
            isVideoOnly ||
            arr.some(
                (p) =>
                    typeof p === "string" &&
                    (p.startsWith("hevc-") || p.includes("h264") || p.startsWith("av1-") || p.startsWith("vp9-"))
            );
        const hadAudio =
            !isVideoOnly &&
            arr.some(
                (p) =>
                    typeof p === "string" &&
                    (p.includes("heaac") || p.includes("ddplus") || p.includes("xheaac") || p.includes("oggvorbis"))
            );
        const out = arr.filter((p) => {
            if (typeof p !== "string") return true;
            if (
                p.includes("h264") ||
                p.startsWith("av1-") ||
                p.startsWith("vp9-") ||
                p.endsWith("-prk-do") ||
                p.endsWith("-prk") ||
                p.includes("-prk-qc") ||
                p.startsWith("hevc-dv") ||
                p.startsWith("hevc-hdr-") ||
                p.startsWith("ddplus-")
            ) {
                return false;
            }
            if (p.startsWith("hevc-") && !BROWSE_ENCRYPTED_SDR_PTK_PROFILES.includes(p)) {
                return false;
            }
            return true;
        });
        if (hasAnyVideo) {
            for (const ptk of BROWSE_ENCRYPTED_SDR_PTK_PROFILES) {
                if (!out.includes(ptk)) out.push(ptk);
            }
        }
        if (hadAudio && !isVideoOnly) {
            if (!out.includes("heaac-2hq-dash")) out.push("heaac-2hq-dash");
            if (!out.includes("heaac-2-dash")) out.push("heaac-2-dash");
        }
        return winArray(out);
    }

    // D7355-1204 Root Fix (#176 / #178 §2.3 / #179 ARCH-02c / #180 Gate 21c):
    // When `gpu-process` falls back to `--use-gl=disabled`, Cadmium's tab-boot cached `supportsHEVC = true` still
    // populates `hevc-main10-*` in outgoing `node.profiles`. Actively strip ALL `hevc-*`/`hdr*`/`ddplus-*` and
    // guarantee 1080p `playready-h264*` + stereo AAC profiles so playback degrades gracefully instead of D7355-1204!
    function rewriteGpuFallbackH264Profiles(arr, isVideoOnly = false) {
        if (!Array.isArray(arr)) return arr;
        const hasAnyVideo =
            isVideoOnly ||
            arr.length === 0 ||
            arr.some(
                (p) =>
                    typeof p === "string" &&
                    (p.startsWith("hevc-") || p.includes("h264") || p.startsWith("av1-") || p.startsWith("vp9-"))
            );
        const out = arr.filter((p) => {
            if (typeof p !== "string") return true;
            if (
                p.startsWith("hevc-") ||
                p.includes("hdr") ||
                p.startsWith("dv5-") ||
                p.startsWith("vp9-profile2") ||
                p.startsWith("av1-main10") ||
                p.startsWith("ddplus-")
            ) {
                return false;
            }
            return true;
        });
        if (hasAnyVideo) {
            for (const h264Prof of GPU_FALLBACK_H264_PROFILES) {
                if (!out.includes(h264Prof)) out.push(h264Prof);
            }
        }
        if (!isVideoOnly) {
            if (!out.includes("heaac-2hq-dash")) out.push("heaac-2hq-dash");
            if (!out.includes("heaac-2-dash")) out.push("heaac-2-dash");
        }
        upsertStatus("REQ:", "REQ:AVC_FALLBACK");
        return winArray(out);
    }

    function rewriteProfileList(arr, isVideoOnly = false) {
        if (!Array.isArray(arr) || arr.length === 0) return arr;
        const hasAnyVideo = arr.some(
            (p) =>
                typeof p === "string" &&
                (p.startsWith("hevc-") || p.includes("h264") || p.startsWith("av1-") || p.startsWith("vp9-"))
        );
        const ec3Ok = hasEc3Support();
        const atmosOk = Boolean(ec3Ok && hasNativeDolbyAtmosSupport());
        const xheaacOk = hasXheaacSupport();
        const hadAudio =
            !isVideoOnly &&
            arr.some(
                (p) =>
                    typeof p === "string" &&
                    (p.includes("heaac") || p.includes("ddplus") || p.includes("xheaac") || p.includes("oggvorbis"))
            );

        // ARCH-08 §3.1B (#180 Gate 21f): Upgrade audio-only partial-hydration dub requests on `/watch` under SL3000!
        if (!hasAnyVideo) {
            if (!isVideoOnly && hadAudio && isWatchPage() && activeKeySystem === "SL3000" && !isGpuFallbackActive()) {
                const audOut = arr.filter((p) => {
                    if (typeof p !== "string") return true;
                    if (!ec3Ok && p.startsWith("ddplus-")) return false;
                    if (!atmosOk && p.includes("ddplus-atmos")) return false;
                    return true;
                });
                if (!audOut.includes("heaac-2hq-dash")) audOut.push("heaac-2hq-dash");
                if (xheaacOk && !audOut.includes("xheaac-dash")) audOut.push("xheaac-dash");
                if (ec3Ok) {
                    for (const ddp of DDPLUS_51_PROFILES) {
                        if (!audOut.includes(ddp)) audOut.push(ddp);
                    }
                    if (atmosOk && !audOut.includes("ddplus-atmos-dash")) {
                        audOut.push("ddplus-atmos-dash");
                    }
                }
                return winArray(audOut);
            }
            return arr;
        }

        const wantHdrStream = shouldNegotiateHdrStream();
        if (isHdrDisplayActive() && !wantHdrStream) {
            upsertStatus("PREF:", "PREF:FORCE_SDR");
        }

        const out = arr.filter((p) => {
            if (typeof p !== "string") return true;
            if (p.includes("h264") || p.startsWith("av1-") || p.startsWith("vp9-")) return false;
            if (p.endsWith("-prk-do") || p.includes("-prk-qc")) return false;
            if (!allowPrkNoDo && p.startsWith("hevc-main10-") && p.endsWith("-prk")) return false;
            if (p.startsWith("hevc-dv")) return false;
            if (!wantHdrStream && p.startsWith("hevc-hdr-")) return false;
            if (!ec3Ok && p.startsWith("ddplus-")) return false;
            if (!atmosOk && p.includes("ddplus-atmos")) return false;
            return true;
        });

        for (const ptk of PTK_HEVC_4K) {
            if (!out.includes(ptk)) out.push(ptk);
        }
        if (wantHdrStream) {
            for (const hdrProf of HDR10_HEVC_4K) {
                if (!out.includes(hdrProf)) out.push(hdrProf);
            }
        }

        if (hadAudio) {
            if (!out.includes("heaac-2hq-dash")) out.push("heaac-2hq-dash");
            if (xheaacOk && !out.includes("xheaac-dash")) out.push("xheaac-dash");
            if (ec3Ok) {
                for (const ddp of DDPLUS_51_PROFILES) {
                    if (!out.includes(ddp)) out.push(ddp);
                }
                if (atmosOk && !out.includes("ddplus-atmos-dash")) {
                    out.push("ddplus-atmos-dash");
                }
            }
        }

        upsertStatus("REQ:", wantHdrStream ? "REQ:HDR4K" : allowPrkNoDo ? "REQ:PRK_NODO" : "REQ:PTK4K");
        return winArray(out);
    }

    function applyManifestRequestEnhancements(node) {
        node.contentPlaygraph = winArray([]);
        node.supportsPartialHydration = false;
        node.showAllSubDubTracks = true;
        node.desiredVmaf = "plus_lts";
        node.desiredSegmentVmaf = "plus_lts";
        node.supportsUnequalizedDownloadables = true;
    }

    function patchManifestRequestObject(node, depth) {
        if (!node || typeof node !== "object" || depth > 6) return;
        if (Array.isArray(node)) {
            const lim = Math.min(node.length, 16);
            for (let i = 0; i < lim; i++) {
                patchManifestRequestObject(node[i], depth + 1);
            }
            return;
        }
        if (Array.isArray(node.videoTracks) || Array.isArray(node.video_tracks)) {
            return;
        }

        const looksLikeManifestReq = !!(
            node.manifestVersion ||
            node.viewableId ||
            node.movieId ||
            node.drmType ||
            node.challenges ||
            node.flavor
        );
        if (looksLikeManifestReq) {
            checkSpaRouteTransition();
        }
        const reqFlavor = String(node.flavor || node.type || node.manifestType || "").toUpperCase();
        // Clear /browse billboard/supplemental previews run on software `RendererImpl` (`FFmpegAudioDecoder`),
        // which has no `ec-3` decoder (`MediaFoundationClearPlayback` is DISABLED_BY_DEFAULT in msedge.dll).
        // PlayReady-encrypted `/browse` trailers (`drmType === "playready" || challenges`) MUST have `-prk-do`
        // Clearlead stripped to pure SDR PTK HEVC (`#178` Collision B)!
        const isSupplementalPreview = !isWatchPage() || /SUPPLEMENTAL|BILLBOARD|PREVIEW/.test(reqFlavor);
        const isPlayReadyEncryptedReq = node.drmType === "playready" || Boolean(node.challenges);

        if (looksLikeManifestReq && Array.isArray(node.profiles)) {
            if (node.drmType && node.drmType !== "playready") {
                logStatus("SKIP_REQ:" + node.drmType, true);
                return;
            }
            if (isGpuFallbackActive()) {
                if (isWatchPage() || isPlayReadyEncryptedReq) {
                    triggerGpuFallbackError("REQ_NO_HEVC");
                    node.profiles = rewriteGpuFallbackH264Profiles(node.profiles, false);
                    if (Array.isArray(node.profileGroups)) {
                        for (const pg of node.profileGroups) {
                            if (pg && Array.isArray(pg.profiles)) {
                                pg.profiles = rewriteGpuFallbackH264Profiles(pg.profiles, false);
                            }
                        }
                    }
                }
                return;
            }
            if (activeKeySystem !== "SL3000") {
                logStatus("SKIP_REQ:" + (activeKeySystem !== "INIT" ? activeKeySystem : "NO_SL3000"), true);
                return;
            }
            if (isSupplementalPreview) {
                if (isPlayReadyEncryptedReq) {
                    node.profiles = rewriteEncryptedBrowseTrailerProfiles(node.profiles, false);
                    if (Array.isArray(node.profileGroups)) {
                        for (const pg of node.profileGroups) {
                            if (pg && Array.isArray(pg.profiles)) {
                                pg.profiles = rewriteEncryptedBrowseTrailerProfiles(pg.profiles, false);
                            }
                        }
                    }
                }
                return;
            }
            applyManifestRequestEnhancements(node);
            node.profiles = rewriteProfileList(node.profiles, false);
            if (Array.isArray(node.profileGroups)) {
                for (const pg of node.profileGroups) {
                    if (pg && Array.isArray(pg.profiles)) {
                        pg.profiles = rewriteProfileList(pg.profiles, false);
                    }
                }
            }
            return;
        }

        if (Array.isArray(node.videoProfiles) && (looksLikeManifestReq || Array.isArray(node.audioProfiles))) {
            if (node.drmType && node.drmType !== "playready") {
                logStatus("SKIP_REQ:" + node.drmType, true);
                return;
            }
            if (isGpuFallbackActive()) {
                if (isWatchPage() || isPlayReadyEncryptedReq) {
                    triggerGpuFallbackError("REQ_NO_HEVC");
                    node.videoProfiles = rewriteGpuFallbackH264Profiles(node.videoProfiles, true);
                    if (Array.isArray(node.audioProfiles)) {
                        let apFb = node.audioProfiles.filter(
                            (p) => typeof p !== "string" || !p.startsWith("ddplus-")
                        );
                        if (!apFb.includes("heaac-2hq-dash")) apFb.push("heaac-2hq-dash");
                        if (!apFb.includes("heaac-2-dash")) apFb.push("heaac-2-dash");
                        node.audioProfiles = winArray(apFb);
                    }
                }
                return;
            }
            if (activeKeySystem !== "SL3000") {
                logStatus("SKIP_REQ:" + (activeKeySystem !== "INIT" ? activeKeySystem : "NO_SL3000"), true);
                return;
            }
            if (isSupplementalPreview) {
                if (isPlayReadyEncryptedReq) {
                    node.videoProfiles = rewriteEncryptedBrowseTrailerProfiles(node.videoProfiles, true);
                    if (Array.isArray(node.audioProfiles)) {
                        let apBr = node.audioProfiles.filter(
                            (p) => typeof p !== "string" || !p.startsWith("ddplus-")
                        );
                        if (!apBr.includes("heaac-2hq-dash")) apBr.push("heaac-2hq-dash");
                        if (!apBr.includes("heaac-2-dash")) apBr.push("heaac-2-dash");
                        node.audioProfiles = winArray(apBr);
                    }
                }
                return;
            }
            applyManifestRequestEnhancements(node);
            node.videoProfiles = rewriteProfileList(node.videoProfiles, true);
            if (Array.isArray(node.audioProfiles)) {
                const ec3Ok = hasEc3Support();
                const atmosOk = Boolean(ec3Ok && hasNativeDolbyAtmosSupport());
                const xheaacOk = hasXheaacSupport();
                let ap = node.audioProfiles.filter((p) => {
                    if (typeof p !== "string") return true;
                    if (!ec3Ok && p.startsWith("ddplus-")) return false;
                    if (!atmosOk && p.includes("ddplus-atmos")) return false;
                    return true;
                });
                if (!ap.includes("heaac-2hq-dash")) ap.push("heaac-2hq-dash");
                if (xheaacOk && !ap.includes("xheaac-dash")) ap.push("xheaac-dash");
                if (ec3Ok) {
                    for (const ddp of DDPLUS_51_PROFILES) {
                        if (!ap.includes(ddp)) ap.push(ddp);
                    }
                    if (atmosOk && !ap.includes("ddplus-atmos-dash")) {
                        ap.push("ddplus-atmos-dash");
                    }
                }
                node.audioProfiles = winArray(ap);
            }
            return;
        }

        for (const k of ["payload", "params", "body", "data", "request", "requests", "manifestRequest"]) {
            if (node[k] && typeof node[k] === "object") {
                patchManifestRequestObject(node[k], depth + 1);
            }
        }
    }

    // 7. Idempotent Incoming Manifest v2/v3/v4 Optimizer & Max-Quality Selector
    function getAudioProfileTier(profile) {
        const p = String(profile || "");
        if (p.includes("ddplus-atmos")) return 6;
        if (p.includes("ddplus-5.1hq")) return 5;
        if (p.includes("ddplus-5.1")) return 4;
        if (p.includes("xheaac")) return 3;
        if (p.includes("ddplus-2.0")) return 2;
        if (p.includes("heaac-2hq") || p.includes("heaac-5.1")) return 1;
        return 0;
    }

    function parseChannelScore(channelsStr, profile) {
        if (String(profile || "").includes("atmos")) return 7.1;
        const n = parseFloat(String(channelsStr || "2.0"));
        return Number.isFinite(n) ? n : 2.0;
    }

    function isAssistiveAudioTrack(track) {
        if (!track || typeof track !== "object") return false;
        const tt = String(track.trackType || track.rawTrackType || "").toUpperCase();
        const st = String(track.subType || "").toUpperCase();
        const desc = String(track.languageDescription || "");
        return (
            tt === "ASSISTIVE" ||
            st === "ASSISTIVE" ||
            !!track.audioDescription ||
            /audio description|assistive|口述影像|視覺障礙/i.test(desc)
        );
    }

    function getTrackId(track) {
        if (!track || typeof track !== "object") return undefined;
        return track.id ?? track.new_track_id ?? track.track_id;
    }

    function optimizeManifestNode(manifest) {
        checkSpaRouteTransition();
        if (!isWatchPage()) {
            return;
        }
        // D7355-1204 Root Fix (#176/#178/#179/#180 Gate 21c): When `gpu-process` is in `--use-gl=disabled`,
        // actively filter out `hevc-*`/`hdr*` video streams (whenever H.264/fallback streams exist) & `ddplus-*` audio!
        if (isGpuFallbackActive()) {
            triggerGpuFallbackError("MANIFEST_NO_HEVC");
            const fbTrackSet = new Set();
            if (Array.isArray(manifest.videoTracks)) {
                for (const t of manifest.videoTracks) if (t && typeof t === "object") fbTrackSet.add(t);
            }
            if (Array.isArray(manifest.video_tracks)) {
                for (const t of manifest.video_tracks) if (t && typeof t === "object") fbTrackSet.add(t);
            }
            for (const vt of fbTrackSet) {
                if (!Array.isArray(vt.streams)) continue;
                const nonHevc = vt.streams.filter((s) => {
                    if (!s || typeof s !== "object") return false;
                    const cp = String(s.contentProfile || s.content_profile || "");
                    return !cp.startsWith("hevc-") && !cp.includes("hdr") && !cp.startsWith("dv5-");
                });
                if (nonHevc.length > 0) {
                    vt.streams = winArray(nonHevc);
                }
            }
            const fbAud = Array.isArray(manifest.audioTracks)
                ? manifest.audioTracks
                : Array.isArray(manifest.audio_tracks)
                  ? manifest.audio_tracks
                  : [];
            for (const at of fbAud) {
                if (!at || !Array.isArray(at.streams)) continue;
                const nonEc3 = at.streams.filter(
                    (s) => s && !String(s.contentProfile || s.content_profile || "").startsWith("ddplus-")
                );
                if (nonEc3.length > 0) {
                    at.streams = winArray(nonEc3);
                }
            }
            return;
        }
        // Never rewrite `/browse` supplemental or `mini-modal-horizontal` software `.2000` manifests
        if (activeKeySystem !== "SL3000") {
            return;
        }
        if ("contentPlaygraph" in manifest) {
            delete manifest.contentPlaygraph;
        }
        if ("auxiliaryManifests" in manifest) {
            delete manifest.auxiliaryManifests;
        }

        const wantHdrStream = shouldNegotiateHdrStream();
        const ec3Ok = hasEc3Support();

        const vTrackSet = new Set();
        if (Array.isArray(manifest.videoTracks)) {
            for (const t of manifest.videoTracks) if (t && typeof t === "object") vTrackSet.add(t);
        }
        if (Array.isArray(manifest.video_tracks)) {
            for (const t of manifest.video_tracks) if (t && typeof t === "object") vTrackSet.add(t);
        }

        let hasExplicitDrmVideo = false;
        let manifestHasAnyHdrStream = false;
        let manifestMaxWidth = 0;
        for (const vt of vTrackSet) {
            if (Array.isArray(vt.streams)) {
                for (const s of vt.streams) {
                    if (!s || typeof s !== "object") continue;
                    if (s.isDrm === true || s.is_drm === true) hasExplicitDrmVideo = true;
                    const sProf = String(s.contentProfile || s.content_profile || "");
                    if (sProf.startsWith("hevc-hdr-")) manifestHasAnyHdrStream = true;
                    const sw = Number(s.resW ?? s.res_w) || 0;
                    if (sw > manifestMaxWidth) manifestMaxWidth = sw;
                }
            }
        }
        if (manifest.hasDrmStreams === false || manifest.has_drm_streams === false) {
            hasExplicitDrmVideo = false;
        }

        // Manifest fallback catalog inference when GraphQL/Falcor metadata was not yet observed
        const mfMovieId = normalizeNumericVideoId(manifest.movieId) || getActiveWatchVideoId();
        const existingCat = mfMovieId ? lookupCatalogInfo(mfMovieId) : null;
        if (mfMovieId && (!existingCat || existingCat.source === "manifest")) {
            if (manifestHasAnyHdrStream) {
                recordCatalogEntry(mfMovieId, {
                    hasUltraHD: manifestMaxWidth >= 3800,
                    hasHDR: true,
                    hasDolbyVision: false,
                    hasHD: true,
                    source: "manifest",
                });
            } else if (isHdrDisplayActive() && getRangePref() === "auto" && manifestMaxWidth > 0) {
                recordCatalogEntry(mfMovieId, {
                    hasUltraHD: manifestMaxWidth >= 3800,
                    hasHDR: false,
                    hasDolbyVision: false,
                    hasHD: manifestMaxWidth >= 1280,
                    source: "manifest",
                });
            } else if (!isHdrDisplayActive() && activeKeySystem === "SL3000" && manifestMaxWidth > 0 && manifestMaxWidth <= 1920) {
                recordCatalogEntry(mfMovieId, {
                    hasUltraHD: false,
                    hasHDR: false,
                    hasDolbyVision: false,
                    hasHD: manifestMaxWidth >= 1280,
                    source: "manifest",
                });
            }
        }

        // Only route E-AC-3 (`ddplus-*`) when the manifest carries explicit DRM video on `/watch` under SL3000
        // (`MediaFoundationRenderer` -> `DolbyDecMFT.dll`). Unencrypted `/browse` trailers use `RendererImpl`
        // (`FFmpegAudioDecoder`), which throws `ERR:4: DECODER_ERROR_NOT_SUPPORTED` on `ec-3`.
        const allowEc3ForThisManifest = Boolean(
            ec3Ok && hasExplicitDrmVideo && isWatchPage() && activeKeySystem === "SL3000"
        );
        const allowAtmosForThisManifest = Boolean(allowEc3ForThisManifest && hasNativeDolbyAtmosSupport());

        let globalBestVideo = null;
        let totalVideoStreams = 0;

        for (const vt of vTrackSet) {
            if (!Array.isArray(vt.streams) || vt.streams.length === 0) continue;
            totalVideoStreams += vt.streams.length;

            const hasDrmStream = vt.streams.some((s) => s && (s.isDrm === true || s.is_drm === true));
            let candidates = vt.streams.filter((s) => {
                if (!s || typeof s !== "object") return false;
                if (hasDrmStream && (s.isDrm === false || s.is_drm === false)) return false;
                return true;
            });
            if (!wantHdrStream) {
                const sdrOnly = candidates.filter(
                    (s) => !String(s.contentProfile || s.content_profile || "").startsWith("hevc-hdr-")
                );
                if (sdrOnly.length > 0) {
                    candidates = sdrOnly;
                }
            }
            if (candidates.length === 0) continue;

            candidates.sort((a, b) => {
                const profA = String(a.contentProfile || a.content_profile || "");
                const profB = String(b.contentProfile || b.content_profile || "");
                if (wantHdrStream) {
                    const hdrA = profA.startsWith("hevc-hdr-") ? 1 : 0;
                    const hdrB = profB.startsWith("hevc-hdr-") ? 1 : 0;
                    if (hdrB !== hdrA) return hdrB - hdrA;
                }
                const wA = Number(a.resW ?? a.res_w) || 0;
                const hA = Number(a.resH ?? a.res_h) || 0;
                const wB = Number(b.resW ?? b.res_w) || 0;
                const hB = Number(b.resH ?? b.res_h) || 0;
                const areaDiff = wB * hB - wA * hA;
                if (areaDiff !== 0) return areaDiff;
                if (wB !== wA) return wB - wA;
                const brDiff = (Number(b.bitrate) || 0) - (Number(a.bitrate) || 0);
                if (brDiff !== 0) return brDiff;
                return (Number(b.vmaf) || 0) - (Number(a.vmaf) || 0);
            });

            const best = candidates[0];
            vt.streams = winArray([best]);
            if (Array.isArray(vt.bitrates)) {
                vt.bitrates = winArray([best.bitrate]);
            }

            const bw = Number(best.resW ?? best.res_w) || 0;
            const bh = Number(best.resH ?? best.res_h) || 0;
            const bbr = Number(best.bitrate) || 0;
            if (
                !globalBestVideo ||
                bw * bh > globalBestVideo.width * globalBestVideo.height ||
                (bw * bh === globalBestVideo.width * globalBestVideo.height && bbr > globalBestVideo.bitrate)
            ) {
                globalBestVideo = {
                    profile: String(best.contentProfile || best.content_profile || "hevc"),
                    width: bw,
                    height: bh,
                    bitrate: bbr,
                    vmaf: best.vmaf,
                };
            }
        }

        if (globalBestVideo) {
            lastVideoInfo = globalBestVideo;
            upsertStatus(
                "TRK:",
                "TRK:" +
                    globalBestVideo.profile +
                    "@" +
                    globalBestVideo.width +
                    "x" +
                    globalBestVideo.height +
                    "@" +
                    Math.round(globalBestVideo.bitrate) +
                    "k"
            );
        } else if (totalVideoStreams === 0 && !allowPrkNoDo) {
            allowPrkNoDo = true;
            logStatus("PTK_EMPTY->PRK_NODO", true);
        }

        const aTrackList = Array.isArray(manifest.audioTracks)
            ? manifest.audioTracks
            : Array.isArray(manifest.audio_tracks)
              ? manifest.audio_tracks
              : null;

        if (Array.isArray(aTrackList) && aTrackList.length > 0) {
            const aTrackSet = new Set();
            for (const t of aTrackList) if (t && typeof t === "object") aTrackSet.add(t);
            if (Array.isArray(manifest.audio_tracks) && manifest.audio_tracks !== aTrackList) {
                for (const t of manifest.audio_tracks) if (t && typeof t === "object") aTrackSet.add(t);
            }

            const hasNonEc3FallbackTrack =
                allowEc3ForThisManifest ||
                Array.from(aTrackSet).some(
                    (t) =>
                        !t.isNoneTrack &&
                        t.hydrated !== false &&
                        Array.isArray(t.streams) &&
                        t.streams.some((s) => s && !String(s.contentProfile || s.content_profile || "").startsWith("ddplus-"))
                );
            // Filter unlicensed `ddplus-atmos*` whenever any non-Atmos stream exists across the manifest (#148/#150),
            // while keeping single-stream synthetic Atmos manifests (Gate `16d`) intact!
            const hasNonAtmosFallback =
                allowAtmosForThisManifest ||
                Array.from(aTrackSet).some(
                    (t) =>
                        !t.isNoneTrack &&
                        t.hydrated !== false &&
                        Array.isArray(t.streams) &&
                        t.streams.some((s) => {
                            if (!s) return false;
                            const sp = String(s.contentProfile || s.content_profile || "");
                            if (sp.includes("ddplus-atmos")) return false;
                            if (!allowEc3ForThisManifest && sp.startsWith("ddplus-")) return false;
                            return true;
                        })
                );

            for (const at of aTrackSet) {
                if (at.isNoneTrack || at.hydrated === false || !Array.isArray(at.streams) || at.streams.length === 0) {
                    continue;
                }
                let pool = at.streams.filter((s) => {
                    if (!s || typeof s !== "object") return false;
                    const prof = String(s.contentProfile || s.content_profile || "");
                    if (!allowEc3ForThisManifest && prof.startsWith("ddplus-")) return false;
                    if (!allowAtmosForThisManifest && hasNonAtmosFallback && prof.includes("ddplus-atmos")) {
                        return false;
                    }
                    return true;
                });
                if (pool.length === 0) {
                    if (hasNonEc3FallbackTrack || hasNonAtmosFallback) {
                        at.streams = winArray([]);
                        at.hydrated = false;
                    }
                    continue;
                }

                pool.sort((a, b) => {
                    const brDiff = (Number(b.bitrate) || 0) - (Number(a.bitrate) || 0);
                    if (brDiff !== 0) return brDiff;
                    const tierB = getAudioProfileTier(b.contentProfile || b.content_profile);
                    const tierA = getAudioProfileTier(a.contentProfile || a.content_profile);
                    return tierB - tierA;
                });

                const topAudio = pool[0];
                at.streams = winArray([topAudio]);
                if (Array.isArray(at.bitrates)) {
                    at.bitrates = winArray([topAudio.bitrate]);
                }
            }

            const curRecId =
                (manifest.recommendedMedia && manifest.recommendedMedia.audioTrackId) ||
                (Array.isArray(manifest.defaultTrackOrderList) &&
                    manifest.defaultTrackOrderList[0] &&
                    manifest.defaultTrackOrderList[0].audioTrackId);

            const hydratedTracks = aTrackList.filter(
                (t) =>
                    t &&
                    typeof t === "object" &&
                    !t.isNoneTrack &&
                    t.hydrated !== false &&
                    Array.isArray(t.streams) &&
                    t.streams.length > 0
            );

            if (hydratedTracks.length > 0) {
                const pickBestHydratedTrackForBase = (refBase) => {
                    if (!refBase) return null;
                    const refLang = refBase.language;
                    const refType = String(refBase.trackType || "PRIMARY").toUpperCase();
                    const refAssistive = isAssistiveAudioTrack(refBase);
                    const refForced = !!refBase.isForcedNarrative;
                    const matching = hydratedTracks.filter((t) => {
                        if (refLang && t.language !== refLang) return false;
                        if (String(t.trackType || "PRIMARY").toUpperCase() !== refType) return false;
                        if (isAssistiveAudioTrack(t) !== refAssistive) return false;
                        if (!!t.isForcedNarrative !== refForced) return false;
                        return true;
                    });
                    const pool = matching.length > 0 ? matching : [refBase].filter((t) => hydratedTracks.includes(t));
                    if (pool.length === 0) return null;
                    pool.sort((a, b) => {
                        const sa = a.streams && a.streams[0];
                        const sb = b.streams && b.streams[0];
                        const pa = sa ? sa.contentProfile || sa.content_profile : "";
                        const pb = sb ? sb.contentProfile || sb.content_profile : "";
                        const chDiff = parseChannelScore(b.channels, pb) - parseChannelScore(a.channels, pa);
                        if (chDiff !== 0) return chDiff;
                        const brDiff = (Number(sb && sb.bitrate) || 0) - (Number(sa && sa.bitrate) || 0);
                        if (brDiff !== 0) return brDiff;
                        return getAudioProfileTier(pb) - getAudioProfileTier(pa);
                    });
                    return pool[0] || null;
                };

                const baseTrack =
                    (curRecId !== undefined && hydratedTracks.find((t) => getTrackId(t) === curRecId)) ||
                    (curRecId !== undefined && aTrackList.find((t) => getTrackId(t) === curRecId)) ||
                    hydratedTracks.find((t) => !isAssistiveAudioTrack(t)) ||
                    hydratedTracks[0];

                const bestTrack = pickBestHydratedTrackForBase(baseTrack) || baseTrack;
                const bestTrackId = getTrackId(bestTrack);
                if (bestTrack && Array.isArray(bestTrack.streams) && bestTrack.streams[0]) {
                    if (bestTrackId !== undefined) {
                        if (manifest.recommendedMedia && typeof manifest.recommendedMedia === "object") {
                            manifest.recommendedMedia.audioTrackId = bestTrackId;
                        }
                        if (
                            Array.isArray(manifest.defaultTrackOrderList) &&
                            manifest.defaultTrackOrderList[0] &&
                            typeof manifest.defaultTrackOrderList[0] === "object"
                        ) {
                            manifest.defaultTrackOrderList[0].audioTrackId = bestTrackId;
                        }
                    }
                    // ARCH-08 §3.1B (#180 Gate 21f): Upgrade ALL language entries `[0..N]` in `defaultTrackOrderList`
                    // so switching audio languages mid-movie (`en`, `zh`, `ja`, `ko`, etc.) defaults to 5.1 HQ / Atmos!
                    if (Array.isArray(manifest.defaultTrackOrderList)) {
                        for (let i = 1; i < manifest.defaultTrackOrderList.length; i++) {
                            const dto = manifest.defaultTrackOrderList[i];
                            if (!dto || typeof dto !== "object" || dto.audioTrackId === undefined) continue;
                            const dtoBase =
                                hydratedTracks.find((t) => getTrackId(t) === dto.audioTrackId) ||
                                aTrackList.find((t) => getTrackId(t) === dto.audioTrackId);
                            const dtoBest = pickBestHydratedTrackForBase(dtoBase);
                            const dtoBestId = getTrackId(dtoBest);
                            if (dtoBestId !== undefined) {
                                dto.audioTrackId = dtoBestId;
                            }
                        }
                    }
                    const topSt = bestTrack.streams[0];
                    const aProf = String(topSt.contentProfile || topSt.content_profile || "audio");
                    const aCh = String(bestTrack.channels || "2.0");
                    const aBr = Number(topSt.bitrate) || 0;
                    lastAudioInfo = {
                        profile: aProf,
                        channels: aCh,
                        bitrate: aBr,
                        language: bestTrack.language || "",
                    };
                    upsertStatus("AUD:", "AUD:" + aProf + "(" + aCh + ")@" + Math.round(aBr) + "k");
                }
            }
        }
    }

    function inspectAndOptimizeManifest(obj, depth) {
        if (!obj || typeof obj !== "object" || depth > 6) return;
        if (Array.isArray(obj)) {
            const lim = Math.min(obj.length, 16);
            for (let i = 0; i < lim; i++) {
                inspectAndOptimizeManifest(obj[i], depth + 1);
            }
            return;
        }

        if (Array.isArray(obj.videoTracks) || Array.isArray(obj.video_tracks)) {
            optimizeManifestNode(obj);
            return;
        }

        if (obj.error && (obj.error.mslCode || obj.error.bladeRunnerCode) && !allowPrkNoDo) {
            const msg = String(obj.error.message || obj.error.bladeRunnerCode || "");
            if (msg.toLowerCase().includes("profile") || msg.includes("1044")) {
                allowPrkNoDo = true;
                logStatus("PTK_ERR->PRK_NODO", true);
            }
        }

        for (const k of ["result", "payload", "body", "data", "manifest", "manifestResult"]) {
            if (obj[k] && typeof obj[k] === "object") {
                inspectAndOptimizeManifest(obj[k], depth + 1);
            }
        }
    }

    function hasManifestResponseTree(obj, depth) {
        if (!obj || typeof obj !== "object" || depth > 5) return false;
        if (Array.isArray(obj)) {
            const lim = Math.min(obj.length, 16);
            for (let i = 0; i < lim; i++) {
                if (hasManifestResponseTree(obj[i], depth + 1)) return true;
            }
            return false;
        }
        if (Array.isArray(obj.videoTracks) || Array.isArray(obj.video_tracks)) return true;
        for (const k of ["result", "payload", "body", "data", "manifest", "manifestResult"]) {
            if (obj[k] && typeof obj[k] === "object" && hasManifestResponseTree(obj[k], depth + 1)) {
                return true;
            }
        }
        return false;
    }

    function detectOutgoingClcsErrorPayload(val) {
        if (!val || typeof val !== "object") return;
        const checkItem = (item) => {
            if (!item || typeof item !== "object") return;
            if (item.operationName === "CLCSInterstitialPlaybackError") {
                const code = (item.variables && item.variables.errorCode) || "CLCS_PLAYBACK_ERR";
                reportCadmiumFatalError(code);
            } else if (
                isWatchPage() &&
                item.variables &&
                typeof item.variables.errorCode === "string" &&
                /^[DMWU]?\d{4}-\d{4}/i.test(item.variables.errorCode)
            ) {
                reportCadmiumFatalError(item.variables.errorCode);
            }
        };
        if (Array.isArray(val)) {
            const lim = Math.min(val.length, 16);
            for (let i = 0; i < lim; i++) checkItem(val[i]);
        } else {
            checkItem(val);
        }
    }

    try {
        const origStringify = win.JSON.stringify;
        win.JSON.stringify = function (value, replacer, space) {
            try {
                if (value && typeof value === "object") {
                    if (!Array.isArray(value) || value.length <= 16) {
                        detectOutgoingClcsErrorPayload(value);
                        if (hasManifestResponseTree(value, 0)) {
                            inspectAndOptimizeManifest(value, 0);
                        } else {
                            patchManifestRequestObject(value, 0);
                        }
                    } else if (value[0] && typeof value[0] === "object") {
                        detectOutgoingClcsErrorPayload(value[0]);
                    }
                }
            } catch (_) {}
            if (arguments.length === 1) return origStringify.call(this, value);
            if (arguments.length === 2) return origStringify.call(this, value, replacer);
            return origStringify.call(this, value, replacer, space);
        };
    } catch (_) {}

    try {
        if (typeof win.fetch === "function" && !win.fetch.__nf4kFetchPatched) {
            const rawWinFetch = win.fetch;
            win.fetch = function (input, init, ...rest) {
                try {
                    const bodyStr = init && typeof init.body === "string" ? init.body : "";
                    if (bodyStr && bodyStr.includes("CLCSInterstitialPlaybackError")) {
                        const m = bodyStr.match(/"errorCode"\s*:\s*(?:"([^"]+)"|(\d+))/);
                        reportCadmiumFatalError((m && (m[1] || m[2])) || "CLCS_PLAYBACK_ERR");
                    }
                } catch (_) {}
                return rawWinFetch.call(this, input, init, ...rest);
            };
            win.fetch.__nf4kFetchPatched = true;
        }
    } catch (_) {}

    try {
        const origParse = win.JSON.parse;
        win.JSON.parse = function (text, reviver) {
            const res =
                arguments.length > 1 ? origParse.call(this, text, reviver) : origParse.call(this, text);
            try {
                if (res && typeof res === "object" && typeof text === "string" && text.length >= 20) {
                    if (
                        text.includes("playbackBadges") ||
                        (text.includes("has") &&
                            (text.includes("hasHDR") ||
                                text.includes("hasDolbyVision") ||
                                text.includes("hasUltraHD")))
                    ) {
                        harvestCatalogMetadata(res);
                    }
                    if (
                        (text.includes("video") &&
                            (text.includes("videoTracks") || text.includes("video_tracks"))) ||
                        (text.includes("Code") &&
                            (text.includes("bladeRunnerCode") || text.includes("mslCode")))
                    ) {
                        inspectAndOptimizeManifest(res, 0);
                    }
                }
            } catch (_) {}
            return res;
        };
    } catch (_) {}

    function shouldSkipCatalogFetchUrl(urlStr) {
        if (!urlStr) return false;
        return (
            urlStr.includes("127.0.0.1:") ||
            urlStr.includes("/ichnaea/") ||
            urlStr.includes("/log/") ||
            urlStr.includes("/logs") ||
            urlStr.includes("/cadmium/") ||
            urlStr.includes("/msl")
        );
    }

    function looksLikeCatalogResponseObject(data) {
        if (!data || typeof data !== "object") return false;
        if (Array.isArray(data)) return data.length > 0;
        return Boolean(
            "data" in data ||
                "jsonGraph" in data ||
                "videos" in data ||
                "unifiedEntities" in data ||
                "videoId" in data ||
                "playbackBadges" in data
        );
    }

    try {
        if (win.Response && win.Response.prototype) {
            if (typeof win.Response.prototype.json === "function" && !win.Response.prototype.__nf4kJsonPatched) {
                const origRespJson = win.Response.prototype.json;
                win.Response.prototype.json = async function (...args) {
                    const data = await origRespJson.apply(this, args);
                    try {
                        const urlStr = String((this && this.url) || "");
                        if (data && typeof data === "object" && !urlStr.includes("127.0.0.1:")) {
                            if (!shouldSkipCatalogFetchUrl(urlStr) && looksLikeCatalogResponseObject(data)) {
                                harvestCatalogMetadata(data);
                            }
                            if (hasManifestResponseTree(data, 0)) {
                                inspectAndOptimizeManifest(data, 0);
                            }
                        }
                    } catch (_) {}
                    return data;
                };
                win.Response.prototype.__nf4kJsonPatched = true;
            }

            // Harvest Apollo `@defer` `multipart/mixed` chunked GraphQL responses containing `playbackBadges` (#148 Gap C2)
            if (typeof win.Response.prototype.text === "function" && !win.Response.prototype.__nf4kTextPatched) {
                const origRespText = win.Response.prototype.text;
                win.Response.prototype.text = async function (...args) {
                    const txt = await origRespText.apply(this, args);
                    try {
                        const urlStr = String((this && this.url) || "");
                        if (
                            typeof txt === "string" &&
                            !urlStr.includes("127.0.0.1:") &&
                            (txt.includes("playbackBadges") || txt.includes("hasDolbyVision") || txt.includes("hasHDR"))
                        ) {
                            const trimmed = txt.trim();
                            // ARCH-09a: Standard `{...}` / `[...]` JSON text responses will pass through `JSON.parse()`
                            // immediately after `.text()`, so ONLY parse `multipart/mixed` `@defer` chunk lines here!
                            if (!trimmed.startsWith("{") && !trimmed.startsWith("[") && txt.includes("\n{")) {
                                const parts = txt.split(/\r?\n/);
                                for (let i = 0; i < parts.length; i++) {
                                    const ln = parts[i].trim();
                                    if (
                                        ln.startsWith("{") &&
                                        ln.endsWith("}") &&
                                        (ln.includes("playbackBadges") || ln.includes("hasHDR") || ln.includes("videoId"))
                                    ) {
                                        try {
                                            harvestCatalogMetadata(origJsonParse(ln));
                                        } catch (_) {}
                                    }
                                }
                            }
                        }
                    } catch (_) {}
                    return txt;
                };
                win.Response.prototype.__nf4kTextPatched = true;
            }
        }
    } catch (_) {}

    // 8. Zero-MSE-Surgery DComp OutputRect Gate + Triple-Anchor Settle Timer (`MFMediaEngine.dll` `0x0002D655`)
    //    - Binary & ETW verified (#76, #77): upon `MF_TOPOSTATUS_READY` (using ONLY `audio_moov` + `video_moov` +
    //      `setMediaKeys` + immediately committed `MediaKeySession.update(license)`, with ZERO video `moof+mdat`
    //      samples appended), `CompleteLoadTimer` (`MFMediaEngine.dll` `0x0002BF36..0x0002D6C6`) fires `FORMATCHANGE`
    //      (1000) & `SetReadyState(3) -> LOADEDDATA` (11) -> `msedge.dll` `OnVideoNaturalSizeChange(3840x2160)`
    //      (`0x0EB3BEE6`) -> `CreateVideoFrame -> PaintSingleFrame -> Viz -> SetOutputRect(physW x physH)` BEFORE
    //      `CFrameStepOperation` ever decodes sample #1.
    //    - Holding ONLY the initial video `moof+mdat` chunk(s) in a FIFO queue until `480 ms + 8 rAF` AFTER all three
    //      anchors hold (`licenseCommitted && mediaKeysBound && readyState>=1 && videoWidth>0 && connected && rect>=2x2`)
    //      guarantees `MF_CDM` `DstRect` settles before `TeardownHandlingCompleted` (`+96.85 ms`) creates the
    //      `Flags=0x560 (HW_PROTECTED)` swapchain, with ZERO MP4 byte modification and ZERO seeks.
    function extractUint8View(data) {
        if (!data) return null;
        if (typeof ArrayBuffer !== "undefined" && data instanceof ArrayBuffer) {
            return new Uint8Array(data);
        }
        if (win.ArrayBuffer && data instanceof win.ArrayBuffer) {
            return new Uint8Array(data);
        }
        if (data.buffer && typeof data.byteOffset === "number" && typeof data.byteLength === "number") {
            return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
        }
        return null;
    }

    function readBox4CC(u8, pos) {
        return String.fromCharCode(u8[pos], u8[pos + 1], u8[pos + 2], u8[pos + 3]);
    }

    function iterMp4Boxes(u8, start, end, cb) {
        const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
        let p = start;
        while (p + 8 <= end) {
            let sz = dv.getUint32(p, false);
            const bt = readBox4CC(u8, p + 4);
            let hdr = 8;
            if (sz === 1) {
                if (p + 16 > end) break;
                const hi = dv.getUint32(p + 8, false);
                const lo = dv.getUint32(p + 12, false);
                sz = hi * 4294967296 + lo;
                hdr = 16;
            } else if (sz === 0) {
                sz = end - p;
            }
            if (sz < hdr || p + sz > end) break;
            if (cb(bt, p, p + hdr, p + sz, dv) === false) break;
            p += sz;
        }
    }

    function hasAscii4CC(u8, fourcc) {
        if (!u8 || u8.length < 8) return false;
        const c0 = fourcc.charCodeAt(0);
        const c1 = fourcc.charCodeAt(1);
        const c2 = fourcc.charCodeAt(2);
        const c3 = fourcc.charCodeAt(3);
        const limit = Math.min(u8.length - 4, 4096);
        for (let i = 0; i <= limit; i++) {
            if (u8[i] === c0 && u8[i + 1] === c1 && u8[i + 2] === c2 && u8[i + 3] === c3) {
                return true;
            }
        }
        return false;
    }

    function hasDummyKid04926e4d(u8) {
        if (!u8 || u8.length < 500 || u8.length > 2600) return false;
        for (let i = 0; i <= u8.length - 8; i++) {
            if (
                u8[i] === 0x04 &&
                u8[i + 1] === 0x92 &&
                u8[i + 2] === 0x6e &&
                u8[i + 3] === 0x4d &&
                u8[i + 4] === 0x00 &&
                u8[i + 5] === 0x00
            ) {
                return true;
            }
        }
        return false;
    }

    function inspectTopLevelSegment(u8) {
        let hasMoov = false;
        let hasMoof = false;
        let validBoxes = 0;
        if (u8 && u8.length >= 8) {
            iterMp4Boxes(u8, 0, u8.length, (bt) => {
                validBoxes++;
                if (bt === "moov") hasMoov = true;
                if (bt === "moof") hasMoof = true;
            });
        }
        if (validBoxes === 0 && u8 && u8.length <= 16384 && hasAscii4CC(u8, "moov")) {
            hasMoov = true;
        }
        return { hasMoov, hasMoof };
    }

    function parseInitMoovMetadata(u8) {
        const info = {
            trackId: 1,
            timescale: 30000,
            trexDefaultDur: 0,
            width: 0,
            height: 0,
            hasEncv: false,
            hasHvcc: false,
            isHdr10: false,
        };
        let stsdW = 0;
        let stsdH = 0;
        let tkhdW = 0;
        let tkhdH = 0;

        iterMp4Boxes(u8, 0, u8.length, (topType, _s, topBody, topEnd) => {
            if (topType !== "moov") return;
            iterMp4Boxes(u8, topBody, topEnd, (mType, _ms, mBody, mEnd) => {
                if (mType === "mvex") {
                    iterMp4Boxes(u8, mBody, mEnd, (mvType, _mvs, mvBody, mvEnd, dv) => {
                        if (mvType === "trex" && mvBody + 16 <= mvEnd) {
                            const tid = dv.getUint32(mvBody + 4, false);
                            const defDur = dv.getUint32(mvBody + 12, false);
                            if (tid > 0 && info.trackId === 1) info.trackId = tid;
                            if (defDur > 0) info.trexDefaultDur = defDur;
                        }
                    });
                } else if (mType === "trak") {
                    iterMp4Boxes(u8, mBody, mEnd, (tType, _ts, tBody, tEnd, dv) => {
                        if (tType === "tkhd" && tBody + 24 <= tEnd) {
                            const ver = u8[tBody];
                            const tidOff = ver === 1 ? tBody + 20 : tBody + 12;
                            const whOff = ver === 1 ? tBody + 88 : tBody + 76;
                            if (tidOff + 4 <= tEnd) {
                                const tid = dv.getUint32(tidOff, false);
                                if (tid > 0) info.trackId = tid;
                            }
                            if (whOff + 8 <= tEnd) {
                                const wFixed = dv.getUint32(whOff, false);
                                const hFixed = dv.getUint32(whOff + 4, false);
                                if (wFixed >>> 16 > 0 && hFixed >>> 16 > 0) {
                                    tkhdW = wFixed >>> 16;
                                    tkhdH = hFixed >>> 16;
                                }
                            } else if (tBody + 84 <= tEnd) {
                                const wAlt = dv.getUint32(tEnd - 8, false) >>> 16;
                                const hAlt = dv.getUint32(tEnd - 4, false) >>> 16;
                                if (wAlt > 0 && hAlt > 0) {
                                    tkhdW = wAlt;
                                    tkhdH = hAlt;
                                }
                            }
                        } else if (tType === "mdia") {
                            iterMp4Boxes(u8, tBody, tEnd, (mdType, _mds, mdBody, mdEnd, dv2) => {
                                if (mdType === "mdhd" && mdBody + 16 <= mdEnd) {
                                    const ver = u8[mdBody];
                                    const tsOff = ver === 1 ? mdBody + 20 : mdBody + 12;
                                    if (tsOff + 4 <= mdEnd) {
                                        const ts = dv2.getUint32(tsOff, false);
                                        if (ts > 0) info.timescale = ts;
                                    }
                                } else if (mdType === "minf") {
                                    iterMp4Boxes(u8, mdBody, mdEnd, (miType, _mis, miBody, miEnd) => {
                                        if (miType === "stbl") {
                                            iterMp4Boxes(u8, miBody, miEnd, (stType, _sts, stBody, stEnd) => {
                                                if (stType === "stsd" && stBody + 8 <= stEnd) {
                                                    iterMp4Boxes(
                                                        u8,
                                                        stBody + 8,
                                                        stEnd,
                                                        (seType, seStart, seBody, seEnd, dv3) => {
                                                            if (seType === "encv") info.hasEncv = true;
                                                            if (
                                                                (seType === "encv" ||
                                                                    seType === "hev1" ||
                                                                    seType === "hvc1") &&
                                                                seStart + 36 <= seEnd
                                                            ) {
                                                                const w = dv3.getUint16(seStart + 32, false);
                                                                const h = dv3.getUint16(seStart + 34, false);
                                                                if (w > 0 && h > 0 && w * h >= stsdW * stsdH) {
                                                                    stsdW = w;
                                                                    stsdH = h;
                                                                }
                                                                if (seBody + 78 <= seEnd) {
                                                                    iterMp4Boxes(
                                                                        u8,
                                                                        seBody + 78,
                                                                        seEnd,
                                                                        (chType, _cs, chBody, chEnd, dv4) => {
                                                                            if (chType === "sinf") {
                                                                                info.hasEncv = true;
                                                                            }
                                                                            if (chType === "hvcC") {
                                                                                info.hasHvcc = true;
                                                                            } else if (
                                                                                chType === "colr" &&
                                                                                chBody + 10 <= chEnd &&
                                                                                readBox4CC(u8, chBody) === "nclx"
                                                                            ) {
                                                                                const trc = dv4.getUint16(chBody + 6, false);
                                                                                if (trc === 16 || trc === 18) {
                                                                                    info.isHdr10 = true;
                                                                                }
                                                                            }
                                                                        }
                                                                    );
                                                                }
                                                            }
                                                        }
                                                    );
                                                }
                                            });
                                        }
                                    });
                                }
                            });
                        }
                    });
                }
            });
        });

        if (!info.hasEncv && hasAscii4CC(u8, "encv")) info.hasEncv = true;
        if (!info.hasHvcc && hasAscii4CC(u8, "hvcC")) info.hasHvcc = true;

        info.width =
            stsdW ||
            tkhdW ||
            (lastVideoInfo && Number(lastVideoInfo.width)) ||
            3840;
        info.height =
            stsdH ||
            tkhdH ||
            (lastVideoInfo && Number(lastVideoInfo.height)) ||
            2160;
        return info;
    }

    let origProtoSbUpdatingGet = null;

    function isNativeSbUpdating(sb) {
        if (!sb) return false;
        if (origProtoSbUpdatingGet) {
            try {
                return Boolean(origProtoSbUpdatingGet.call(sb));
            } catch (_) {}
        }
        return Boolean(sb.__nf4kRawUpdating);
    }

    function installSourceBufferInstanceUpdatingGuard(sb) {
        if (!sb || sb.__nf4kUpdatingGuarded) return;
        sb.__nf4kUpdatingGuarded = true;
        try {
            const ownDesc = Object.getOwnPropertyDescriptor(sb, "updating");
            if (ownDesc && "value" in ownDesc && ownDesc.configurable !== false) {
                sb.__nf4kRawUpdating = Boolean(sb.updating);
                Object.defineProperty(sb, "updating", {
                    configurable: true,
                    enumerable: ownDesc.enumerable,
                    get() {
                        return Boolean(this.__nf4kBootstrapInFlight || this.__nf4kRawUpdating);
                    },
                    set(v) {
                        this.__nf4kRawUpdating = Boolean(v);
                    },
                });
            }
        } catch (_) {}
    }

    function syncLiveAudioCodecFromMimeOrMoov(codecHint) {
        if (!isWatchPage()) return;
        const hint = String(codecHint || "").toLowerCase();
        if (!hint) return;
        if (hint.includes("mp4a") && lastAudioInfo && String(lastAudioInfo.profile || "").startsWith("ddplus-")) {
            lastAudioInfo = {
                profile: hint.includes("40.42") ? "xheaac-dash" : "heaac-2hq-dash",
                channels: "2.0",
                bitrate: hint.includes("40.42") ? 192 : 128,
                language: lastAudioInfo.language || "",
            };
            upsertStatus("AUD:", "AUD:" + lastAudioInfo.profile + "(2.0)@" + lastAudioInfo.bitrate + "k");
        } else if (hint.includes("ec-3") && (!lastAudioInfo || !String(lastAudioInfo.profile || "").startsWith("ddplus-"))) {
            const isAtmos = hasNativeDolbyAtmosSupport();
            lastAudioInfo = {
                profile: isAtmos ? "ddplus-atmos-dash" : "ddplus-5.1hq-dash",
                channels: "5.1",
                bitrate: isAtmos ? 768 : 640,
                language: (lastAudioInfo && lastAudioInfo.language) || "",
            };
            upsertStatus("AUD:", "AUD:" + lastAudioInfo.profile + "(5.1)@" + lastAudioInfo.bitrate + "k");
        }
    }

    try {
        if (win.SourceBuffer && win.SourceBuffer.prototype) {
            const sbProto = win.SourceBuffer.prototype;
            if (typeof sbProto.changeType === "function" && !sbProto.__nf4kChangeTypePatched) {
                const origChangeType = sbProto.changeType;
                sbProto.changeType = function (newMime, ...rest) {
                    const res = origChangeType.call(this, newMime, ...rest);
                    try {
                        if (typeof newMime === "string") {
                            this.__nf4kMimeType = newMime;
                            const m = newMime.match(/codecs="?([^";]+)"?/i);
                            logStatus("SB_CHG:" + (m ? m[1] : newMime), true);
                            if (!this.__nf4kIsVideo) {
                                syncLiveAudioCodecFromMimeOrMoov(m ? m[1] : newMime);
                            }
                        }
                    } catch (_) {}
                    return res;
                };
                sbProto.__nf4kChangeTypePatched = true;
            }
            // Prototype `updating` getter override
            try {
                const updDesc = Object.getOwnPropertyDescriptor(sbProto, "updating");
                if (updDesc && typeof updDesc.get === "function" && updDesc.configurable !== false) {
                    const origUpdGet = updDesc.get;
                    origProtoSbUpdatingGet = origUpdGet;
                    Object.defineProperty(sbProto, "updating", {
                        configurable: true,
                        enumerable: updDesc.enumerable,
                        get() {
                            return Boolean((this && this.__nf4kBootstrapInFlight) || origUpdGet.call(this));
                        },
                    });
                }
            } catch (_) {}

            // Suppress intermediate drain `updatestart`/`update`/`updateend` & final duplicate `updatestart`
            if (typeof sbProto.addEventListener === "function" && !sbProto.__nf4kSbEventsPatched) {
                const origSbAddEL = sbProto.addEventListener;
                const origSbRemEL = sbProto.removeEventListener;
                const sbListenerMap = new WeakMap();
                sbProto.addEventListener = function (type, listener, options) {
                    if (typeof listener !== "function" || listener.__nf4kInternal) {
                        return origSbAddEL.call(this, type, listener, options);
                    }
                    const key = String(type);
                    if (key !== "updatestart" && key !== "update" && key !== "updateend") {
                        return origSbAddEL.call(this, type, listener, options);
                    }
                    let perFn = sbListenerMap.get(listener);
                    if (!perFn) {
                        perFn = new Map();
                        sbListenerMap.set(listener, perFn);
                    }
                    let wrapped = perFn.get(key);
                    if (!wrapped) {
                        wrapped = function (ev) {
                            if (this && this.__nf4kSuppressSbEvents) {
                                if (this.__nf4kSuppressSbEvents === "HOLD") {
                                    return;
                                }
                                if (key === "updatestart" && this.__nf4kSuppressSbEvents !== "ALLOW_START") {
                                    return;
                                }
                                if ((key === "update" || key === "updateend") && this.__nf4kSuppressSbEvents === "ALLOW_START") {
                                    return;
                                }
                            }
                            return listener.call(this, ev);
                        };
                        perFn.set(key, wrapped);
                    }
                    return origSbAddEL.call(this, type, wrapped, options);
                };
                if (typeof origSbRemEL === "function") {
                    sbProto.removeEventListener = function (type, listener, options) {
                        const perFn = listener && sbListenerMap.get(listener);
                        const wrapped = (perFn && perFn.get(String(type))) || listener;
                        return origSbRemEL.call(this, type, wrapped, options);
                    };
                }
                for (const handlerProp of ["onupdatestart", "onupdate", "onupdateend"]) {
                    try {
                        const hd = Object.getOwnPropertyDescriptor(sbProto, handlerProp);
                        if (hd && typeof hd.set === "function" && hd.configurable !== false) {
                            const evName = handlerProp.slice(2);
                            const origHGet = hd.get;
                            const origHSet = hd.set;
                            Object.defineProperty(sbProto, handlerProp, {
                                configurable: true,
                                enumerable: hd.enumerable,
                                get() {
                                    return origHGet ? origHGet.call(this) : null;
                                },
                                set(fn) {
                                    if (typeof fn !== "function") {
                                        return origHSet.call(this, fn);
                                    }
                                    return origHSet.call(this, function (ev) {
                                        if (this && this.__nf4kSuppressSbEvents) {
                                            if (this.__nf4kSuppressSbEvents === "HOLD") return;
                                            if (evName === "updatestart" && this.__nf4kSuppressSbEvents !== "ALLOW_START") {
                                                return;
                                            }
                                            if ((evName === "update" || evName === "updateend") && this.__nf4kSuppressSbEvents === "ALLOW_START") {
                                                return;
                                            }
                                        }
                                        return fn.call(this, ev);
                                    });
                                },
                            });
                        }
                    } catch (_) {}
                }
                sbProto.__nf4kSbEventsPatched = true;
            }
        }

        if (
            win.MediaSource &&
            win.MediaSource.prototype &&
            typeof win.MediaSource.prototype.addSourceBuffer === "function"
        ) {
            const origAddSB = win.MediaSource.prototype.addSourceBuffer;
            win.MediaSource.prototype.addSourceBuffer = function (mimeType, ...rest) {
                checkSpaRouteTransition();
                if (typeof mimeType === "string") {
                    const m = mimeType.match(/codecs="?([^";]+)"?/i);
                    logStatus("SB:" + (m ? m[1] : mimeType), true);
                }
                let sb;
                try {
                    sb = origAddSB.call(this, mimeType, ...rest);
                } catch (sbErr) {
                    const codecLabel = typeof mimeType === "string" ? mimeType : "unknown";
                    logStatus("ERR:ADD_SB:" + codecLabel, true);
                    if (
                        typeof mimeType === "string" &&
                        /hev1|hvc1/i.test(mimeType) &&
                        isGpuFallbackActive()
                    ) {
                        triggerGpuFallbackError("ADD_SB_NO_HEVC");
                    } else {
                        hasError = true;
                        errorBannerMsg =
                            "⚠️ 媒体轨道初始化失败 (" +
                            codecLabel +
                            ") · 请按 F5 刷新或输入 edge://restart 恢复硬件加速";
                        clearFadeTimers();
                        if (hudMode === "hidden") hudMode = "compact";
                        ensureBadgeVisible();
                    }
                    throw sbErr;
                }
                if (sb) {
                    sb.__nf4kMediaSource = this;
                    sb.__nf4kMimeType = typeof mimeType === "string" ? mimeType : "";
                    sb.__nf4kIsVideo = typeof mimeType === "string" && /video|hev1|hvc1/i.test(mimeType);
                    if (sb.__nf4kIsVideo) {
                        this.__nf4kVideoSb = sb;
                    }
                    installSourceBufferInstanceUpdatingGuard(sb);
                    if (sb.__nf4kIsVideo && typeof sb.addEventListener === "function") {
                        const onSbUpdateStart = (ev) => {
                            if (sb.__nf4kSuppressSbEvents && sb.__nf4kSuppressSbEvents !== "ALLOW_START") {
                                if (ev && typeof ev.stopImmediatePropagation === "function") {
                                    ev.stopImmediatePropagation();
                                }
                            }
                        };
                        onSbUpdateStart.__nf4kInternal = true;

                        const onSbUpdate = (ev) => {
                            if (sb.__nf4kSuppressSbEvents === "HOLD" || sb.__nf4kSuppressSbEvents === "ALLOW_START") {
                                if (ev && typeof ev.stopImmediatePropagation === "function") {
                                    ev.stopImmediatePropagation();
                                }
                                return;
                            }
                            if (sb.__nf4kSuppressSbEvents === "FINAL_RELEASE" && typeof sb.__nf4kBeforeFinalRelease === "function") {
                                const fn = sb.__nf4kBeforeFinalRelease;
                                sb.__nf4kBeforeFinalRelease = null;
                                fn();
                            }
                        };
                        onSbUpdate.__nf4kInternal = true;

                        const onSbUpdateEnd = (ev) => {
                            if (sb.__nf4kSuppressSbEvents === "HOLD" || sb.__nf4kSuppressSbEvents === "ALLOW_START") {
                                if (ev && typeof ev.stopImmediatePropagation === "function") {
                                    ev.stopImmediatePropagation();
                                }
                                const stepFn = sb.__nf4kOnDrainStepEnd;
                                sb.__nf4kOnDrainStepEnd = null;
                                if (typeof stepFn === "function") stepFn();
                                return;
                            }
                            if (sb.__nf4kSuppressSbEvents === "FINAL_RELEASE" && typeof sb.__nf4kBeforeFinalRelease === "function") {
                                const fn = sb.__nf4kBeforeFinalRelease;
                                sb.__nf4kBeforeFinalRelease = null;
                                fn();
                            }
                        };
                        onSbUpdateEnd.__nf4kInternal = true;

                        sb.addEventListener("updatestart", onSbUpdateStart);
                        sb.addEventListener("update", onSbUpdate);
                        sb.addEventListener("updateend", onSbUpdateEnd);
                    }
                }
                return sb;
            };
        }

        if (
            win.SourceBuffer &&
            win.SourceBuffer.prototype &&
            typeof win.SourceBuffer.prototype.appendBuffer === "function"
        ) {
            const origAppend = win.SourceBuffer.prototype.appendBuffer;

            const runDcompOutputRectGate = (videoEl, sb, ms, P) => {
                let finished = false;
                let timedOut = false;
                let anchorPhaseDone = false;
                let checkAnchorsFn = null;

                const failOpenTimer = win.setTimeout(() => {
                    if (finished) return;
                    timedOut = true;
                    if (typeof checkAnchorsFn === "function") {
                        checkAnchorsFn();
                    }
                }, 2500);

                const isAborted = () =>
                    Boolean(
                        !videoEl ||
                            videoEl.error ||
                            videoEl.removed ||
                            (ms && typeof ms.readyState === "string" && ms.readyState !== "open")
                    );

                const abortGateCleanly = () => {
                    if (finished) return;
                    finished = true;
                    win.clearTimeout(failOpenTimer);
                    videoEl.__nf4kOnAnchorProgress = null;
                    sb.__nf4kHeldVideoChunks = [];
                    sb.__nf4kBootstrapInFlight = false;
                    sb.__nf4kSuppressSbEvents = null;
                    sb.__nf4kGateActive = false;
                    sb.__nf4kOnDrainStepEnd = null;
                    sb.__nf4kBeforeFinalRelease = null;
                    cleanupTemporaryAncestorOverrides(videoEl, true, false);
                    resolveVideoRectSettled(videoEl);
                };

                const waitTripleAnchors = new P((resolve) => {
                    let rafPending = false;
                    const cleanupListeners = () => {
                        videoEl.__nf4kOnAnchorProgress = null;
                        if (typeof videoEl.removeEventListener === "function") {
                            videoEl.removeEventListener("loadedmetadata", onEv);
                            videoEl.removeEventListener("resize", onEv);
                            videoEl.removeEventListener("error", onEv);
                            videoEl.removeEventListener("emptied", onEv);
                        }
                    };
                    const schedulePoll = () => {
                        if (anchorPhaseDone || rafPending) return;
                        rafPending = true;
                        waitSingleCompositorFrame(P).then(() => {
                            rafPending = false;
                            if (!anchorPhaseDone) evaluate();
                        });
                    };
                    const evaluate = () => {
                        if (anchorPhaseDone) return;
                        if (isAborted() || timedOut) {
                            anchorPhaseDone = true;
                            cleanupListeners();
                            resolve();
                            return;
                        }
                        ensureVideoUnoccludedInDom(videoEl);
                        tryProactiveAttachMediaKeys(videoEl, lastSl3000MediaKeys);
                        if (
                            isVideoLicenseCommitted(videoEl) &&
                            isVideoMediaKeysBound(videoEl) &&
                            isVideoMetadataAndRectReady(videoEl)
                        ) {
                            anchorPhaseDone = true;
                            cleanupListeners();
                            resolve();
                            return;
                        }
                        schedulePoll();
                    };
                    const onEv = () => evaluate();
                    onEv.__nf4kInternal = true;
                    checkAnchorsFn = evaluate;
                    videoEl.__nf4kOnAnchorProgress = evaluate;
                    if (typeof videoEl.addEventListener === "function") {
                        videoEl.addEventListener("loadedmetadata", onEv);
                        videoEl.addEventListener("resize", onEv);
                        videoEl.addEventListener("error", onEv);
                        videoEl.addEventListener("emptied", onEv);
                    }
                    evaluate();
                });

                waitTripleAnchors
                    .then(() => {
                        if (isAborted()) {
                            abortGateCleanly();
                            return;
                        }
                        if (timedOut) return;
                        ensureVideoUnoccludedInDom(videoEl);
                        return waitTimeoutMs(480, P).then(async () => {
                            for (let i = 0; i < 8; i++) {
                                if (isAborted() || timedOut) break;
                                ensureVideoUnoccludedInDom(videoEl);
                                await waitSingleCompositorFrame(P);
                            }
                        });
                    })
                    .then(() => {
                        if (finished) return;
                        if (isAborted()) {
                            abortGateCleanly();
                            return;
                        }
                        finished = true;
                        win.clearTimeout(failOpenTimer);

                        ensurePreFirstFrameWatchVideoStaged(videoEl);
                        const verified = Boolean(
                            !timedOut &&
                                !videoEl.error &&
                                isVideoLicenseCommitted(videoEl) &&
                                isVideoMediaKeysBound(videoEl) &&
                                isVideoMetadataAndRectReady(videoEl)
                        );
                        videoEl.__nf4kRectVerified = verified;

                        const drainQueue = () => {
                            if (isAborted()) {
                                sb.__nf4kHeldVideoChunks = [];
                                sb.__nf4kBootstrapInFlight = false;
                                sb.__nf4kSuppressSbEvents = null;
                                sb.__nf4kGateActive = false;
                                sb.__nf4kOnDrainStepEnd = null;
                                sb.__nf4kBeforeFinalRelease = null;
                                resolveVideoRectSettled(videoEl);
                                return;
                            }
                            if (isNativeSbUpdating(sb)) {
                                sb.__nf4kOnDrainStepEnd = drainQueue;
                                return;
                            }
                            ensurePreFirstFrameWatchVideoStaged(videoEl);
                            const queue = sb.__nf4kHeldVideoChunks;
                            if (!Array.isArray(queue) || queue.length === 0) {
                                sb.__nf4kBootstrapInFlight = false;
                                sb.__nf4kSuppressSbEvents = null;
                                sb.__nf4kGateActive = false;
                                upsertStatus("RECT:", verified ? "RECT:SETTLED" : "WARN:RECT_UNVERIFIED");
                                if (verified) logStatus("GATE:MOOF", true);
                                resolveVideoRectSettled(videoEl);
                                return;
                            }

                            const item = queue.shift();
                            const isLast = queue.length === 0;

                            if (!isLast) {
                                sb.__nf4kSuppressSbEvents = "HOLD";
                                sb.__nf4kOnDrainStepEnd = drainQueue;
                                try {
                                    origAppend.call(sb, item.chunk, ...item.rest);
                                } catch (_) {
                                    sb.__nf4kHeldVideoChunks = [];
                                    sb.__nf4kBootstrapInFlight = false;
                                    sb.__nf4kSuppressSbEvents = null;
                                    sb.__nf4kGateActive = false;
                                    sb.__nf4kOnDrainStepEnd = null;
                                    resolveVideoRectSettled(videoEl);
                                }
                                return;
                            }

                            let released = false;
                            const finalizeGateRelease = (appendFailed = false) => {
                                if (released) return;
                                released = true;
                                sb.__nf4kBeforeFinalRelease = null;
                                sb.__nf4kOnDrainStepEnd = null;
                                sb.__nf4kBootstrapInFlight = false;
                                sb.__nf4kGateActive = false;
                                sb.__nf4kSuppressSbEvents = null;
                                ensurePreFirstFrameWatchVideoStaged(videoEl);
                                const ok = Boolean(verified && !appendFailed && !isAborted());
                                videoEl.__nf4kRectVerified = ok;
                                if (!videoEl.__nf4kOutputRectSettled && isElementConnected(videoEl)) {
                                    unhideVideoAncestorsForCompositor(videoEl);
                                }
                                quantizeVideoElementBox(videoEl);
                                schedulePostSettleUnhideSafetyCleanup(videoEl, 1500);
                                upsertStatus("RECT:", ok ? "RECT:SETTLED" : "WARN:RECT_UNVERIFIED");
                                if (ok) {
                                    logStatus("GATE:MOOF", true);
                                }
                                resolveVideoRectSettled(videoEl);
                            };

                            sb.__nf4kSuppressSbEvents = "FINAL_RELEASE";
                            sb.__nf4kBeforeFinalRelease = () => finalizeGateRelease(false);
                            try {
                                origAppend.call(sb, item.chunk, ...item.rest);
                            } catch (_) {
                                finalizeGateRelease(true);
                            }
                        };

                        drainQueue();
                    });
            };

            win.SourceBuffer.prototype.appendBuffer = function (data, ...rest) {
                let u8 = null;
                try {
                    u8 = extractUint8View(data);
                } catch (_) {}

                if (u8 && u8.length >= 8) {
                    const { hasMoov, hasMoof } = inspectTopLevelSegment(u8);

                    if (hasMoov) {
                        const isDee = hasDummyKid04926e4d(u8);
                        if (isDee) {
                            logStatus("WARN:DeePassthrough", true);
                        } else {
                            const initInfo = parseInitMoovMetadata(u8);
                            if (initInfo.hasEncv && initInfo.hasHvcc) {
                                logStatus("INIT:encv+hvcC", true);
                            }
                            if (this.__nf4kIsVideo) {
                                const isAvcMime = /avc1|avc3/i.test(String(this.__nf4kMimeType || ""));
                                // Fix 3C (#163): strictly require encrypted HEVC (`encv + hvcC` and NOT `avc1`) before
                                // engaging SL3000 MediaKeys attachment or DComp OutputRect moof gating!
                                const isEncryptedHevc = Boolean(initInfo.hasEncv && initInfo.hasHvcc && !isAvcMime);
                                this.__nf4kTrackId = initInfo.trackId;
                                this.__nf4kTimescale = initInfo.timescale;
                                this.__nf4kTrexDefaultDur = initInfo.trexDefaultDur;
                                this.__nf4kInitWidth = initInfo.width;
                                this.__nf4kInitHeight = initInfo.height;
                                this.__nf4kInitIsHdr10 = Boolean(initInfo.isHdr10);
                                this.__nf4kInitHasEncv = isEncryptedHevc;
                                const ms = this.__nf4kMediaSource;
                                if (ms) {
                                    ms.__nf4kInitWidth = initInfo.width;
                                    ms.__nf4kInitHeight = initInfo.height;
                                    ms.__nf4kInitIsHdr10 = Boolean(initInfo.isHdr10);
                                    ms.__nf4kHasEncryptedVideo = isEncryptedHevc;
                                }
                                const videoEl = ms && ms.__nf4kVideoEl;
                                if (videoEl) {
                                    videoEl.__nf4kInitIsHdr10 = Boolean(initInfo.isHdr10);
                                }
                                if (isEncryptedHevc && activeKeySystem === "SL3000" && isRealPlaybackVideo(videoEl)) {
                                    bindVideoDiagnostics(videoEl);
                                    if (!this.__nf4kGateStartedOnce) {
                                        videoEl.__nf4kOutputRectSettled = false;
                                        videoEl.__nf4kRectVerified = false;
                                        ensureVideoSettleBarrier(videoEl);
                                    }
                                    ensureVideoUnoccludedInDom(videoEl);
                                    tryProactiveAttachMediaKeys(videoEl, lastSl3000MediaKeys);
                                }
                            } else if (hasAscii4CC(u8, "ec-3") || hasAscii4CC(u8, "dec3")) {
                                syncLiveAudioCodecFromMimeOrMoov("ec-3");
                            } else if (hasAscii4CC(u8, "mp4a")) {
                                syncLiveAudioCodecFromMimeOrMoov("mp4a.40.5");
                            }
                        }
                        return origAppend.call(this, data, ...rest);
                    }

                    // Initial Encrypted Video `moof+mdat` FIFO DComp OutputRect Gate (Zero MSE Surgery!)
                    const ms = this.__nf4kMediaSource;
                    const videoEl = ms && ms.__nf4kVideoEl;
                    if (
                        hasMoof &&
                        this.__nf4kIsVideo &&
                        Boolean(this.__nf4kInitHasEncv) &&
                        activeKeySystem === "SL3000" &&
                        isRealPlaybackVideo(videoEl) &&
                        !videoEl.__nf4kOutputRectSettled
                    ) {
                        const sb = this;
                        const P = win.Promise || Promise;
                        // Synchronously clone caller buffer BEFORE returning so Cadmium's
                        // `BufferManager.detachAppended` (@ 1894029) cannot detach our queued copy!
                        const chunkCopy = u8.slice();
                        if (!Array.isArray(sb.__nf4kHeldVideoChunks)) {
                            sb.__nf4kHeldVideoChunks = [];
                        }
                        sb.__nf4kHeldVideoChunks.push({ chunk: chunkCopy, rest });

                        ensureVideoSettleBarrier(videoEl);
                        ensureVideoUnoccludedInDom(videoEl);
                        tryProactiveAttachMediaKeys(videoEl, lastSl3000MediaKeys);

                        if (!sb.__nf4kGateActive) {
                            sb.__nf4kGateStartedOnce = true;
                            sb.__nf4kGateActive = true;
                            sb.__nf4kBootstrapInFlight = true;
                            sb.__nf4kSuppressSbEvents = "HOLD";

                            const scheduleMicro =
                                typeof win.queueMicrotask === "function"
                                    ? win.queueMicrotask.bind(win)
                                    : (fn) => P.resolve().then(fn);
                            scheduleMicro(() => {
                                if (!sb.__nf4kGateActive) return;
                                const prev = sb.__nf4kSuppressSbEvents;
                                sb.__nf4kSuppressSbEvents = "ALLOW_START";
                                try {
                                    if (typeof sb.dispatchEvent === "function") {
                                        sb.dispatchEvent(createDomEvent("updatestart", sb));
                                    }
                                } catch (_) {}
                                if (sb.__nf4kGateActive && sb.__nf4kSuppressSbEvents === "ALLOW_START") {
                                    sb.__nf4kSuppressSbEvents = "HOLD";
                                } else {
                                    sb.__nf4kSuppressSbEvents = prev === "ALLOW_START" ? "HOLD" : prev;
                                }
                            });

                            runDcompOutputRectGate(videoEl, sb, ms, P);
                        }
                        return undefined;
                    }
                }
                return origAppend.call(this, data, ...rest);
            };
        }
    } catch (_) {}

    // 9. W3C EME PlayReady SL3000 (.3000) + Immediate (`0 ms` Hold) `MediaKeySession.prototype.update(license)` Tracker
    function findActiveUnsettledSl3000Video() {
        const list = Array.from(activeVideoEls);
        for (let i = list.length - 1; i >= 0; i--) {
            const v = list[i];
            if (!v || v.removed || v.error || v.__nf4kOutputRectSettled) continue;
            if (!isRealPlaybackVideo(v)) continue;
            if (v.__nf4kMediaSource && v.__nf4kMediaSource.__nf4kHasEncryptedVideo) return v;
        }
        return null;
    }

    function markSl3000LicenseCommitted(mkRef, videoCandidate) {
        if (mkRef && typeof mkRef === "object") {
            mkRef.__nf4kLicCommitted = true;
            if (mkRef.__nf4kBoundVideo) {
                mkRef.__nf4kBoundVideo.__nf4kLicCommitted = true;
                notifyVideoAnchorProgress(mkRef.__nf4kBoundVideo);
            }
        }
        if (videoCandidate) {
            videoCandidate.__nf4kLicCommitted = true;
            notifyVideoAnchorProgress(videoCandidate);
        }
        for (const v of activeVideoEls) {
            if (v && (v.mediaKeys === mkRef || v.__nf4kAttachedMk === mkRef)) {
                v.__nf4kLicCommitted = true;
                notifyVideoAnchorProgress(v);
            }
        }
    }

    function wrapMediaKeySessionLifecycle(sess, ownerMk) {
        if (!sess) return sess;
        if (ownerMk) {
            sess.__nf4kOwnerMk = ownerMk;
        }
        if (typeof sess.close === "function" && !sess.__nf4kClosePatched) {
            const origClose = sess.close;
            sess.close = function (...args) {
                try {
                    this.__nf4kClosed = true;
                    this.__nf4kLicCommitted = false;
                    const mkRef = this.__nf4kOwnerMk || ownerMk;
                    if (mkRef && typeof mkRef === "object") {
                        if (mkRef.__nf4kOpenSessions && typeof mkRef.__nf4kOpenSessions.delete === "function") {
                            mkRef.__nf4kOpenSessions.delete(this);
                            if (mkRef.__nf4kOpenSessions.size === 0) {
                                mkRef.__nf4kLicCommitted = false;
                            }
                        }
                        // CRITICAL (ARCH-03 / Gate 21a): Do NOT set `mkRef.__nf4kClosed = true` or null
                        // `lastSl3000MediaKeys` when closing an individual `MediaKeySession`! Cadmium reuses
                        // the singleton `.3000` `MediaKeys` across Episode 2+ & non-seamless audio switches!
                    }
                } catch (_) {}
                return origClose.apply(this, args);
            };
            try {
                Object.defineProperty(sess, "__nf4kClosePatched", {
                    configurable: true,
                    enumerable: false,
                    value: true,
                });
            } catch (_) {
                sess.__nf4kClosePatched = true;
            }
        }
        if (typeof sess.update !== "function" || sess.__nf4kUpdatePatched) return sess;
        const origUpdate = sess.update;
        sess.update = function (response, ...rest) {
            const mkRef = this.__nf4kOwnerMk || ownerMk || lastSl3000MediaKeys;
            let targetVideo = null;
            if (activeKeySystem === "SL3000") {
                if (mkRef && typeof mkRef === "object") {
                    mkRef.__nf4kClosed = false;
                    lastSl3000MediaKeys = mkRef;
                }
                // ARCH-07 §3.2C (Gate 21f): During Postplay dual-`<video>`, prefer unsettled `video_epN1`
                // over already-settled `mkRef.__nf4kBoundVideo` (`video_epN`)!
                const boundVid = mkRef && mkRef.__nf4kBoundVideo;
                targetVideo =
                    (boundVid && !boundVid.__nf4kOutputRectSettled && !boundVid.ended && isElementConnected(boundVid)
                        ? boundVid
                        : null) ||
                    findActiveUnsettledSl3000Video() ||
                    boundVid;
                if (targetVideo) {
                    tryProactiveAttachMediaKeys(targetVideo, mkRef);
                    if (!targetVideo.__nf4kOutputRectSettled) {
                        ensureVideoUnoccludedInDom(targetVideo);
                    } else {
                        ensurePreFirstFrameWatchVideoStaged(targetVideo);
                    }
                }
            }
            // Immediate pass-through (`0 ms` delay) so `CMediaSession::AddDecryptor` resolves topology immediately!
            const p = origUpdate.call(this, response, ...rest);
            if (activeKeySystem === "SL3000") {
                if (p && typeof p.then === "function") {
                    p.then(
                        () => {
                            this.__nf4kLicCommitted = true;
                            markSl3000LicenseCommitted(mkRef, targetVideo);
                        },
                        () => {}
                    );
                } else {
                    this.__nf4kLicCommitted = true;
                    markSl3000LicenseCommitted(mkRef, targetVideo);
                }
            }
            return p;
        };
        try {
            Object.defineProperty(sess, "__nf4kUpdatePatched", {
                configurable: true,
                enumerable: false,
                value: true,
            });
        } catch (_) {
            sess.__nf4kUpdatePatched = true;
        }
        return sess;
    }

    try {
        if (win.MediaKeySession && win.MediaKeySession.prototype) {
            wrapMediaKeySessionLifecycle(win.MediaKeySession.prototype, null);
        }
    } catch (_) {}

    if (win.navigator && typeof win.navigator.requestMediaKeySystemAccess === "function") {
        const origRequestMKSA = win.navigator.requestMediaKeySystemAccess.bind(win.navigator);
        win.navigator.requestMediaKeySystemAccess = async function (keySystem, supportedConfigurations) {
            const ksStr = typeof keySystem === "string" ? keySystem : "";
            const isPR3000 = ksStr.includes("playready") && ksStr.includes("3000");
            // ARCH-02c (Gate 21c): When Edge GPU is in `--use-gl=disabled` software fallback, reject `.3000`
            // immediately so any fresh/reloaded playback cleanly negotiates SL2000/Widevine 1080p H.264!
            if (isPR3000 && isGpuFallbackActive()) {
                mksa3000Failed = true;
                sl3000Capable = false;
                if (activeKeySystem === "INIT" || activeKeySystem === "SL3000") {
                    activeKeySystem = "SL2000";
                }
                logStatus("MKSA3000_GPU_FALLBACK", true);
                if (isWatchPage() || isStartupGpuFallback) {
                    triggerGpuFallbackError("MKSA3000_NO_GPU");
                }
                const fbErr =
                    typeof win.DOMException === "function"
                        ? new win.DOMException(
                              "PlayReady SL3000 unavailable during Edge GPU software fallback",
                              "NotSupportedError"
                          )
                        : new (win.Error || Error)("NotSupportedError: PlayReady SL3000 unavailable during GPU fallback");
                fbErr.name = "NotSupportedError";
                throw fbErr;
            }
            let access;
            try {
                access = await origRequestMKSA(keySystem, supportedConfigurations);
            } catch (err) {
                if (isPR3000) {
                    const hevcOnly = (supportedConfigurations || [])
                        .map((cfg) => ({
                            ...cfg,
                            videoCapabilities: (cfg.videoCapabilities || []).filter(
                                (c) => !c.contentType || !c.contentType.includes("avc1")
                            ),
                        }))
                        .filter((cfg) => cfg.videoCapabilities && cfg.videoCapabilities.length > 0);
                    if (hevcOnly.length > 0) {
                        try {
                            access = await origRequestMKSA(keySystem, hevcOnly);
                        } catch (retryErr) {
                            mksa3000Failed = true;
                            if (activeKeySystem === "INIT" || activeKeySystem === "SL3000") {
                                activeKeySystem = "SL2000";
                            }
                            logStatus("MKSA3000_FAIL", true);
                            triggerSl2000DegradationWarning("SL2000");
                            throw retryErr;
                        }
                    } else {
                        mksa3000Failed = true;
                        if (activeKeySystem === "INIT" || activeKeySystem === "SL3000") {
                            activeKeySystem = "SL2000";
                        }
                        logStatus("MKSA3000_FAIL", true);
                        triggerSl2000DegradationWarning("SL2000");
                        throw err;
                    }
                } else {
                    throw err;
                }
            }

            if (access) {
                if (isPR3000) {
                    sl3000Capable = true;
                    mksa3000Failed = false;
                    activeKeySystem = "SL3000";
                    if (hasWarning && !isCompanionOfflineWarning) {
                        hasWarning = false;
                        warningBannerMsg = "";
                    }
                    logStatus("MKSA3000_OK", true);
                    const origGetConfig = access.getConfiguration.bind(access);
                    access.getConfiguration = function () {
                        const cfg = origGetConfig();
                        if (cfg && Array.isArray(cfg.videoCapabilities)) {
                            const hasHevc = cfg.videoCapabilities.some(
                                (c) =>
                                    c &&
                                    typeof c.contentType === "string" &&
                                    (c.contentType.includes("hev1") || c.contentType.includes("hvc1"))
                            );
                            const hasAvc = cfg.videoCapabilities.some(
                                (c) => c && typeof c.contentType === "string" && c.contentType.includes("avc1.4d0028")
                            );
                            if (hasHevc && !hasAvc) {
                                const extraCap = win.Object ? new win.Object() : {};
                                extraCap.contentType = 'video/mp4;codecs="avc1.4d0028"';
                                extraCap.robustness = "";
                                const outCfg = win.Object ? new win.Object() : {};
                                Object.assign(outCfg, cfg, {
                                    videoCapabilities: winArray([extraCap, ...cfg.videoCapabilities]),
                                });
                                return outCfg;
                            }
                        }
                        return cfg;
                    };

                    const origCreateMK = access.createMediaKeys.bind(access);
                    access.createMediaKeys = async function () {
                        // CRITICAL (#167, #168): Cadmium's `CannedChallengeProviderImpl` (@ 202241) and `EmeSession` /
                        // `MediaKeysStorage` (@ 1971085, 3032866) call `.3000`'s `access.createMediaKeys()` at startup
                        // while `pathname === "/browse"` and cache/reuse that singleton `MediaKeys` + canned challenge
                        // when SPA-navigating `/browse -> /watch`! Always return genuine `.3000` `SL3000` `MediaKeys`
                        // (`origCreateMK()`) so `/watch` 4K HEVC Main10 never hits `E100` license mismatch!
                        const mk = await origCreateMK();
                        activeKeySystem = "SL3000";
                        if (hasWarning && !isCompanionOfflineWarning) {
                            hasWarning = false;
                            warningBannerMsg = "";
                        }
                        if (mk && typeof mk === "object") {
                            mk.__nf4kIsSl3000 = true;
                            mk.__nf4kBoundVideo = null;
                            mk.__nf4kClosed = false;
                            mk.__nf4kLicCommitted = false;
                            mk.__nf4kSessionGen = 0;
                            mk.__nf4kOpenSessions = new Set();
                        }
                        lastSl3000MediaKeys = mk;
                        const waitingVid = findActiveUnsettledSl3000Video();
                        if (waitingVid) {
                            tryProactiveAttachMediaKeys(waitingVid, mk);
                        }
                        logStatus("MK3000_OK", true);
                        const origCreateSess = mk.createSession.bind(mk);
                        mk.createSession = function (...sargs) {
                            if (mk && typeof mk === "object") {
                                mk.__nf4kClosed = false;
                                mk.__nf4kSessionGen = (Number(mk.__nf4kSessionGen) || 0) + 1;
                                lastSl3000MediaKeys = mk;
                            }
                            const sess = origCreateSess(...sargs);
                            if (mk && mk.__nf4kOpenSessions && sess) {
                                mk.__nf4kOpenSessions.add(sess);
                            }
                            wrapMediaKeySessionLifecycle(sess, mk);
                            const origGen = sess.generateRequest.bind(sess);
                            sess.generateRequest = async function (...gargs) {
                                if (mk && typeof mk === "object") {
                                    mk.__nf4kClosed = false;
                                    lastSl3000MediaKeys = mk;
                                }
                                const gr = await origGen(...gargs);
                                activeKeySystem = "SL3000";
                                logStatus("SL3000_OK", true);
                                return gr;
                            };
                            return sess;
                        };
                        return mk;
                    };
                } else if (ksStr.includes("playready") || ksStr.includes("widevine")) {
                    const non3000Tag = ksStr.includes("widevine") ? "WV" : "SL2000";
                    // Passive `requestMediaKeySystemAccess` probes (Akira `runPlaybackFeatureDetection()` @ 15601914)
                    // MUST NOT clobber `activeKeySystem` or trigger false warnings unless `.3000` actually failed!
                    if (mksa3000Failed && !sl3000Capable) {
                        activeKeySystem = non3000Tag;
                        logStatus("DRM:" + non3000Tag, true);
                        triggerSl2000DegradationWarning(non3000Tag);
                    }
                    // Session-bound transition (#148 Bug B): if `/watch` genuinely instantiates Widevine / SL2000
                    // `MediaKeys` / `MediaKeySession`, transition `activeKeySystem` immediately EVEN IF it was
                    // previously `"SL3000"`, preventing HEVC forcing -> `D7355-1204`!
                    if (typeof access.createMediaKeys === "function" && !access.__nf4kFallbackMkPatched) {
                        const origFallbackCreateMK = access.createMediaKeys.bind(access);
                        access.createMediaKeys = async function (...mkArgs) {
                            const mk = await origFallbackCreateMK(...mkArgs);
                            if (isWatchPage()) {
                                activeKeySystem = non3000Tag;
                                logStatus("DRM:" + non3000Tag, true);
                                triggerSl2000DegradationWarning(non3000Tag);
                            }
                            if (mk && typeof mk.createSession === "function") {
                                const origFallbackCreateSess = mk.createSession.bind(mk);
                                mk.createSession = function (...sargs) {
                                    const sess = origFallbackCreateSess(...sargs);
                                    if (sess && typeof sess.generateRequest === "function") {
                                        const origFallbackGen = sess.generateRequest.bind(sess);
                                        sess.generateRequest = async function (...gargs) {
                                            if (isWatchPage()) {
                                                activeKeySystem = non3000Tag;
                                                logStatus("DRM:" + non3000Tag, true);
                                                triggerSl2000DegradationWarning(non3000Tag);
                                            }
                                            return origFallbackGen(...gargs);
                                        };
                                    }
                                    return sess;
                                };
                            }
                            return mk;
                        };
                        access.__nf4kFallbackMkPatched = true;
                    }
                }
            }
            return access;
        };
    }
})();
