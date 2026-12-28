// ==UserScript==
// @name         Windows 10 Streaming 4K HDR & SDR-Protect Assistant
// @namespace    https://github.com/HarryPD168/Netflix-4K-HDR-Fix
// @version      1.1.2
// @description  Zero-shortcut Smart HDR10 / Dolby Autopilot, automatic SDR desktop restore on exit, zero-F5 seamless reload, and 10-bit SDR washout protection for YouTube, Bilibili, Tencent Video (v.qq.com), and Quark Cloud Drive (pan.quark.cn)
// @match        https://www.youtube.com/*
// @match        https://m.youtube.com/*
// @match        https://www.bilibili.com/*
// @match        https://bangumi.bilibili.com/*
// @match        https://live.bilibili.com/*
// @match        https://v.qq.com/*
// @match        https://pan.quark.cn/*
// @match        http://127.0.0.1:18924/install*
// @connect      127.0.0.1
// @updateURL    http://127.0.0.1:18924/userscripts/Streaming_HDR_Assistant.user.js
// @downloadURL  http://127.0.0.1:18924/userscripts/Streaming_HDR_Assistant.user.js
// @run-at       document-start
// @sandbox      raw
// @grant        unsafeWindow
// ==/UserScript==

(() => {
    "use strict";

    const win = typeof unsafeWindow !== "undefined" ? unsafeWindow : window;
    if (win.__WIN10_STREAMING_HDR_ASSISTANT__) return;
    win.__WIN10_STREAMING_HDR_ASSISTANT__ = "v1.1.2";

    const VERSION = "v1.1.2";
    if (
        win.location &&
        win.location.hostname === "127.0.0.1" &&
        String(win.location.pathname || "").indexOf("/install") === 0
    ) {
        const stampInstallProbe = () => {
            try {
                win.__NF4K_INSTALL_ACTIVE__ = win.__NF4K_INSTALL_ACTIVE__ || {};
                win.__NF4K_INSTALL_ACTIVE__.streaming = VERSION;
                const root = win.document && win.document.documentElement;
                if (root && typeof root.setAttribute === "function") {
                    root.setAttribute("data-nf4k-streaming-active", VERSION);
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
    const COMPANION_API_BASE = "http://127.0.0.1:18924";
    const COMPANION_HEADER_NAME = "X-Netflix-4K-Companion";
    const COMPANION_HEADER_VALUE = "v3";

    const STORAGE_KEY_SESSION_ID = "shdr_session_id";
    const STORAGE_KEY_LEASE_ARMED = "shdr_lease_armed";
    const STORAGE_KEY_RELOAD_GUARD = "shdr_reload_guard_ts";
    const STORAGE_KEY_YT_AUTO_MAX = "shdr_yt_auto_max";
    const STORAGE_KEY_AUTOPILOT_KEY = "shdr_autopilot_key";
    const STORAGE_KEY_MANUAL_OVERRIDE_KEY = "shdr_manual_override_key";

    const STATUS_POLL_INTERVAL_MS = 4000;
    const LEASE_HEARTBEAT_INTERVAL_MS = 5000;
    const ADAPTER_TICK_INTERVAL_MS = 1000;
    const MATCHED_FADE_MS = 5500;
    const MISMATCH_FADE_MS = 10000;
    const PAUSE_SETTLE_BEFORE_HDR_MS = 150;
    const RELOAD_AFTER_HDR_ON_MS = 200;

    const origFetch = typeof win.fetch === "function" ? win.fetch.bind(win) : null;
    const origJsonParse = win.JSON && typeof win.JSON.parse === "function" ? win.JSON.parse.bind(win.JSON) : JSON.parse;
    const origJsonStringify =
        win.JSON && typeof win.JSON.stringify === "function" ? win.JSON.stringify.bind(win.JSON) : JSON.stringify;
    const URLCtor = typeof win.URL === "function" ? win.URL : typeof URL === "function" ? URL : null;
    const URLSearchParamsCtor =
        typeof win.URLSearchParams === "function"
            ? win.URLSearchParams
            : typeof URLSearchParams === "function"
              ? URLSearchParams
              : null;
    const nowMs = () => ((win.Date && typeof win.Date.now === "function" ? win.Date.now() : Date.now()) || 0);

    function readSearchQueryParam(searchStr, key) {
        const s = String(searchStr || "");
        if (!s) return "";
        if (URLSearchParamsCtor) {
            try {
                const sp = new URLSearchParamsCtor(s);
                return String(sp.get(key) || "");
            } catch (_) {}
        }
        const esc = key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const m = s.match(new RegExp("(?:^|[?&])" + esc + "=([^&#]*)"));
        if (!m || !m[1]) return "";
        try {
            return decodeURIComponent(m[1].replace(/\+/g, " "));
        } catch (_) {
            return m[1];
        }
    }

    // -------------------------------------------------------------------------
    // Strict Domain Isolation & Sub-Iframe Filter
    // -------------------------------------------------------------------------
    const rawHostname = String((win.location && win.location.hostname) || "").toLowerCase();

    function detectPlatform(host) {
        if (host === "www.youtube.com" || host === "m.youtube.com" || host.endsWith(".youtube.com")) {
            return { id: "youtube", label: "YouTube" };
        }
        if (
            host === "www.bilibili.com" ||
            host === "bangumi.bilibili.com" ||
            host === "live.bilibili.com" ||
            host.endsWith(".bilibili.com")
        ) {
            return { id: "bilibili", label: "Bilibili" };
        }
        if (host === "v.qq.com") {
            return { id: "tencent", label: "腾讯视频" };
        }
        if (host === "pan.quark.cn") {
            return { id: "quark", label: "夸克网盘" };
        }
        return null;
    }

    const PLATFORM = detectPlatform(rawHostname);
    if (!PLATFORM) return;

    const PLATFORM_ID = PLATFORM.id;
    const PLATFORM_LABEL = PLATFORM.label;

    // Skip non-player sub-iframes (live chat, analytics, login widgets)
    if (win.top && win.top !== win) {
        const subPath = String((win.location && win.location.pathname) || "");
        const isYoutubeEmbed = PLATFORM_ID === "youtube" && subPath.startsWith("/embed/");
        if (!isYoutubeEmbed) return;
    }

    // -------------------------------------------------------------------------
    // Session Identity & Storage Helpers
    // -------------------------------------------------------------------------
    function safeSessionGet(key) {
        try {
            return win.sessionStorage ? win.sessionStorage.getItem(key) : null;
        } catch (_) {
            return null;
        }
    }

    function safeSessionSet(key, val) {
        try {
            if (win.sessionStorage) win.sessionStorage.setItem(key, val);
        } catch (_) {}
    }

    function safeSessionRemove(key) {
        try {
            if (win.sessionStorage) win.sessionStorage.removeItem(key);
        } catch (_) {}
    }

    function safeLocalGet(key) {
        try {
            return win.localStorage ? win.localStorage.getItem(key) : null;
        } catch (_) {
            return null;
        }
    }

    function safeLocalSet(key, val) {
        try {
            if (win.localStorage) win.localStorage.setItem(key, val);
        } catch (_) {}
    }

    function generateRandomHex(len) {
        const chars = "0123456789abcdef";
        let out = "";
        try {
            if (win.crypto && typeof win.crypto.getRandomValues === "function") {
                const buf = new Uint8Array(len);
                win.crypto.getRandomValues(buf);
                for (let i = 0; i < len; i++) {
                    out += chars[buf[i] & 0x0f];
                }
                return out;
            }
        } catch (_) {}
        for (let i = 0; i < len; i++) {
            out += chars[Math.floor(Math.random() * 16) & 0x0f];
        }
        return out;
    }

    function initSessionId() {
        const existing = safeSessionGet(STORAGE_KEY_SESSION_ID);
        if (existing && typeof existing === "string" && existing.length >= 12) {
            return existing;
        }
        const created = "shdr_" + PLATFORM_ID + "_" + nowMs().toString(36) + "_" + generateRandomHex(8);
        safeSessionSet(STORAGE_KEY_SESSION_ID, created);
        return created;
    }

    const SESSION_ID = initSessionId();

    // Clear short-lived reload guard from a prior 1-click HDR switch reload
    safeSessionRemove(STORAGE_KEY_RELOAD_GUARD);

    function isYtAutoMaxEnabled() {
        return safeLocalGet(STORAGE_KEY_YT_AUTO_MAX) !== "0";
    }

    function setYtAutoMaxEnabled(enabled) {
        safeLocalSet(STORAGE_KEY_YT_AUTO_MAX, enabled ? "1" : "0");
    }

    // -------------------------------------------------------------------------
    // Runtime State
    // -------------------------------------------------------------------------
    let leaseArmed = safeSessionGet(STORAGE_KEY_LEASE_ARMED) === "1";
    let reloadingForHdrSwitch = false;
    let hdrSwitchInFlight = false;
    let prefsUpdateInFlight = false;
    let leaseHeartbeatInFlight = false;
    let sdrOverrideInFlight = false;
    let pageUnloadReleaseSent = false;
    let autopilotActedKeyMem = safeSessionGet(STORAGE_KEY_AUTOPILOT_KEY) || "";
    let manualOverrideKeyMem = safeSessionGet(STORAGE_KEY_MANUAL_OVERRIDE_KEY) || "";
    let lastMouseMoveCheckTs = 0;

    let companionOnline = false;
    let companionStatus = null;
    let companionProbeInFlight = null;
    let lastCompanionProbeTs = 0;
    let localHdrOverride = null;
    let localHdrOverrideUntil = 0;

    let isPlaybackSessionActive = false;
    let currentMediaKey = "";
    let currentMediaKeyEnteredTs = 0;
    let lastSdrOverrideKey = "";
    let lastSdrOverrideTs = 0;
    let lastReleasedHdrMediaKey = "";
    let quarkVidUidSeq = 0;

    // Current detected stream/master state
    const mediaState = {
        contentRange: "unknown", // "unknown" | "hdr" | "sdr"
        hdrStandard: "", // "HDR10" | "HLG" | "Dolby Vision" | "HDR10 / 杜比视界" | "HDR"
        masterBadge: "片源检测中…",
        maxMasterRes: "", // "4320p 8K" | "2160p 4K" | "1440p" | "1080p" | ...
        audioBadge: "", // "杜比全景声" | "Hi-Res 无损" | ""
        codecLabel: "", // "AV1" | "VP9.2" | "VP9" | "HEVC" | "AVC" | ""
        fpsLabel: "", // "60fps" | ""
        playingQualityLabel: "",
        liveWidth: 0,
        liveHeight: 0,
        videoPlaying: false,
        extraHint: "",
        metadataReady: false,
    };

    // Timers & Observers (strictly cleaned up when leaving playback pages)
    let statusPollTimer = null;
    let heartbeatTimer = null;
    let adapterTickTimer = null;
    let fadeTimer = null;
    let noticeTimer = null;
    let routeCheckTimer = null;
    let quarkDomObserver = null;
    let quarkDomDebounceTimer = null;
    let topRightMouseListenerBound = false;

    // HUD Elements & View Mode
    let hudMode = "compact"; // "compact" | "full" | "hidden"
    let hudHovering = false;
    let lastHudStateSignature = "";
    let noticeMessage = "";

    let pillEl = null;
    let pillCompactEl = null;
    let pillHintEl = null;
    let pillFullEl = null;
    let pillFullTextEl = null;
    let pillFullControlsEl = null;
    let pillFullHdrBtnEl = null;
    let pillFullAuto4kBtnEl = null;
    let pillActionsEl = null;
    let pillActionBtnEl = null;
    let pillAutoHdrBtnEl = null;
    let pillDetailsBtnEl = null;

    function getAutopilotActedKey() {
        const s = safeSessionGet(STORAGE_KEY_AUTOPILOT_KEY);
        if (typeof s === "string") {
            autopilotActedKeyMem = s;
            return s;
        }
        return autopilotActedKeyMem;
    }

    function setAutopilotActedKey(key) {
        const clean = String(key || "").trim();
        autopilotActedKeyMem = clean;
        if (clean) safeSessionSet(STORAGE_KEY_AUTOPILOT_KEY, clean);
        else safeSessionRemove(STORAGE_KEY_AUTOPILOT_KEY);
    }

    function getManualOverrideKey() {
        const s = safeSessionGet(STORAGE_KEY_MANUAL_OVERRIDE_KEY);
        if (typeof s === "string") {
            manualOverrideKeyMem = s;
            return s;
        }
        return manualOverrideKeyMem;
    }

    function setManualOverrideKey(key) {
        const clean = String(key || "").trim();
        manualOverrideKeyMem = clean;
        if (clean) safeSessionSet(STORAGE_KEY_MANUAL_OVERRIDE_KEY, clean);
        else safeSessionRemove(STORAGE_KEY_MANUAL_OVERRIDE_KEY);
    }

    function isAutoEnableHdrPrefOn() {
        return Boolean(
            companionStatus &&
                companionStatus.hdr_lease &&
                companionStatus.hdr_lease.auto_enable_hdr === true
        );
    }

    function resetMediaState() {
        mediaState.contentRange = "unknown";
        mediaState.hdrStandard = "";
        mediaState.masterBadge = "片源检测中…";
        mediaState.maxMasterRes = "";
        mediaState.audioBadge = "";
        mediaState.codecLabel = "";
        mediaState.fpsLabel = "";
        mediaState.playingQualityLabel = "";
        mediaState.liveWidth = 0;
        mediaState.liveHeight = 0;
        mediaState.videoPlaying = false;
        mediaState.extraHint = "";
        mediaState.metadataReady = false;
    }

    // -------------------------------------------------------------------------
    // Display HDR Detection (Companion CCD Primary + CSS Media Query Fallback)
    // -------------------------------------------------------------------------
    function isBrowserDynamicRangeHigh() {
        try {
            if (win.matchMedia) {
                if (win.matchMedia("(dynamic-range: high)").matches) return true;
                if (win.matchMedia("(video-dynamic-range: high)").matches) return true;
            }
        } catch (_) {}
        return false;
    }

    function isWindowsHdrActive() {
        if (localHdrOverride !== null) {
            if (nowMs() <= localHdrOverrideUntil) return localHdrOverride;
            localHdrOverride = null;
        }
        if (companionOnline && companionStatus && companionStatus.display) {
            return Boolean(companionStatus.display.hdr_enabled);
        }
        return isBrowserDynamicRangeHigh();
    }

    function isDisplayHdrSupported() {
        if (companionOnline && companionStatus && companionStatus.display) {
            return companionStatus.display.hdr_supported !== false;
        }
        return true;
    }

    function isCompanionLeaseActive() {
        return Boolean(
            companionOnline &&
                companionStatus &&
                companionStatus.hdr_lease &&
                companionStatus.hdr_lease.active === true
        );
    }

    // -------------------------------------------------------------------------
    // Video Element Selection & Resolution Helpers
    // -------------------------------------------------------------------------
    function classifyResolutionTier(width, height) {
        const w = Number(width) || 0;
        const h = Number(height) || 0;
        if (w <= 0 && h <= 0) return "";
        const longEdge = Math.max(w, h);
        const shortEdge = Math.min(w, h);
        if (longEdge >= 7600 || shortEdge >= 4300) return "4320p 8K";
        if (longEdge >= 3800 || shortEdge >= 2100) return "2160p 4K";
        if (longEdge >= 2500 || shortEdge >= 1400) return "1440p";
        if (longEdge >= 1900 || shortEdge >= 1050) return "1080p";
        if (longEdge >= 1260 || shortEdge >= 700) return "720p";
        return shortEdge + "p";
    }

    function resolutionRank(label) {
        if (label === "4320p 8K") return 5;
        if (label === "2160p 4K") return 4;
        if (label === "1440p") return 3;
        if (label === "1080p") return 2;
        if (label === "720p") return 1;
        return 0;
    }

    function isElementVisiblyRendered(el) {
        if (!el || el.isConnected === false) return false;
        try {
            if (typeof el.getBoundingClientRect === "function") {
                const r = el.getBoundingClientRect();
                if (r && (r.width < 120 || r.height < 68)) {
                    return false;
                }
            }
            if (typeof win.getComputedStyle === "function") {
                const st = win.getComputedStyle(el);
                if (st && (st.display === "none" || st.visibility === "hidden" || Number(st.opacity) === 0)) {
                    return false;
                }
            }
        } catch (_) {}
        return true;
    }

    function isVideoActivelyPlayingOrLoaded(vid) {
        if (!vid || vid.ended) return false;
        const rs = typeof vid.readyState === "number" ? vid.readyState : 4;
        if (!vid.paused && rs >= 2) return true;
        if (Number(vid.currentTime) > 0) return true;
        if (Number(vid.videoWidth) > 0 && !vid.paused) return true;
        return false;
    }

    function pickPrimaryVideoElement() {
        const doc = win.document;
        if (!doc || typeof doc.querySelectorAll !== "function") return null;

        try {
            if (PLATFORM_ID === "youtube") {
                const path = String((win.location && win.location.pathname) || "");
                if (path.startsWith("/shorts/")) {
                    const ytShorts = doc.querySelector(
                        "#shorts-player video.html5-main-video, #shorts-player video, ytd-shorts video"
                    );
                    if (ytShorts) return ytShorts;
                } else {
                    const ytMain = doc.querySelector("#movie_player video.html5-main-video, #movie_player video");
                    if (ytMain) return ytMain;
                }
            } else if (PLATFORM_ID === "bilibili") {
                const biliMain = doc.querySelector(
                    ".bpx-player-video-wrap video, #bilibili-player video, .bilibili-live-player-video video, #live-player video"
                );
                if (biliMain) return biliMain;
            } else if (PLATFORM_ID === "tencent") {
                const txMain = doc.querySelector(
                    "#tenvideo_player video, .txp_video_container video, [data-role='txp-video-container'] video"
                );
                if (txMain && (txMain.videoWidth > 0 || isElementVisiblyRendered(txMain))) return txMain;
            }
        } catch (_) {}

        let best = null;
        let bestScore = -1;
        try {
            const vids = doc.querySelectorAll("video");
            for (let i = 0; i < vids.length; i++) {
                const v = vids[i];
                if (!v || v.isConnected === false) continue;
                const vw = Number(v.videoWidth) || 0;
                const vh = Number(v.videoHeight) || 0;
                const visible = isElementVisiblyRendered(v);
                if (vw <= 0 && !visible) continue;
                let area = vw * vh;
                try {
                    if (typeof v.getBoundingClientRect === "function") {
                        const r = v.getBoundingClientRect();
                        if (r && r.width > 0 && r.height > 0) {
                            area = Math.max(area, r.width * r.height);
                        }
                    }
                } catch (_) {}
                let score = area;
                if (!v.paused && v.readyState >= 2) score += 1e8;
                else if (v.currentTime > 0 || v.readyState >= 2) score += 1e7;
                if (visible) score += 5e6;
                if (score > bestScore) {
                    bestScore = score;
                    best = v;
                }
            }
        } catch (_) {}
        return best;
    }

    function collectActiveVideos() {
        const doc = win.document;
        if (!doc || typeof doc.querySelectorAll !== "function") return [];
        const out = [];
        try {
            const vids = doc.querySelectorAll("video");
            for (let i = 0; i < vids.length; i++) {
                if (vids[i] && vids[i].isConnected !== false) out.push(vids[i]);
            }
        } catch (_) {}
        return out;
    }

    function pauseActiveVideosBriefly(settleMs) {
        const P = win.Promise || Promise;
        const pausedList = [];
        const vids = collectActiveVideos();
        for (let i = 0; i < vids.length; i++) {
            const v = vids[i];
            try {
                const wasPlaying = !v.paused && !v.ended;
                if (wasPlaying && typeof v.pause === "function") {
                    v.pause();
                    pausedList.push(v);
                }
            } catch (_) {}
        }
        return new P((resolve) => {
            win.setTimeout(() => resolve(pausedList), settleMs);
        });
    }

    function resumePausedVideos(vids) {
        if (!Array.isArray(vids)) return;
        for (let i = 0; i < vids.length; i++) {
            const v = vids[i];
            try {
                if (v && v.isConnected !== false && v.paused && typeof v.play === "function") {
                    const p = v.play();
                    if (p && typeof p.catch === "function") p.catch(() => {});
                }
            } catch (_) {}
        }
    }

    // -------------------------------------------------------------------------
    // Companion `:18924` Loopback Client & Semi-Auto HDR Lease Protocol
    // -------------------------------------------------------------------------
    function callCompanion(path, method, bodyObj, timeoutMs, keepalive) {
        const P = win.Promise || Promise;
        if (!origFetch) return P.resolve(null);
        const ctrl = !keepalive && typeof win.AbortController === "function" ? new win.AbortController() : null;
        const tid =
            ctrl && timeoutMs > 0
                ? win.setTimeout(() => {
                      try {
                          ctrl.abort();
                      } catch (_) {}
                  }, timeoutMs)
                : null;
        const headers = {};
        headers[COMPANION_HEADER_NAME] = COMPANION_HEADER_VALUE;
        const init = {
            method: method || "GET",
            mode: "cors",
            headers,
        };
        if (keepalive) init.keepalive = true;
        if (ctrl) init.signal = ctrl.signal;
        if (bodyObj !== undefined) {
            headers["Content-Type"] = "application/json";
            init.body = origJsonStringify(bodyObj);
        }
        return origFetch(COMPANION_API_BASE + path, init)
            .then((resp) => {
                if (tid !== null) win.clearTimeout(tid);
                if (!resp || !resp.ok || typeof resp.text !== "function") return null;
                return resp.text().then((txt) => {
                    if (!txt) return null;
                    try {
                        return origJsonParse(txt);
                    } catch (_) {
                        return null;
                    }
                });
            })
            .catch(() => {
                if (tid !== null) win.clearTimeout(tid);
                return null;
            });
    }

    function probeCompanionStatus(force) {
        const P = win.Promise || Promise;
        if (!origFetch) return P.resolve(null);
        const now = nowMs();
        if (!force && companionProbeInFlight) return companionProbeInFlight;
        if (!force && lastCompanionProbeTs > 0 && now - lastCompanionProbeTs < 1500) {
            return P.resolve(companionStatus);
        }
        lastCompanionProbeTs = now;
        const req = callCompanion("/status", "GET", undefined, 1000, false).then((data) => {
            companionProbeInFlight = null;
            if (data && data.ok) {
                companionOnline = true;
                companionStatus = data;
                if (
                    data.hdr_lease &&
                    data.hdr_lease.active === true &&
                    Array.isArray(data.hdr_lease.platforms) &&
                    data.hdr_lease.platforms.indexOf(PLATFORM_ID) !== -1 &&
                    safeSessionGet(STORAGE_KEY_LEASE_ARMED) === "1"
                ) {
                    leaseArmed = true;
                }
                evaluateAutopilotHdrEnable();
                evaluateSdrWashoutProtection();
                syncHeartbeatLoop();
                renderHud();
                return data;
            }
            companionOnline = false;
            renderHud();
            return null;
        });
        companionProbeInFlight = req;
        return req;
    }

    function sendLeaseHeartbeat() {
        if (!isPlaybackSessionActive || !companionOnline || leaseHeartbeatInFlight) return;
        if (reloadingForHdrSwitch || hdrSwitchInFlight) return;
        if (mediaState.contentRange !== "hdr") return;
        if (!isWindowsHdrActive()) return;
        if (!leaseArmed && !isCompanionLeaseActive()) return;

        leaseHeartbeatInFlight = true;
        callCompanion(
            "/hdr/lease",
            "POST",
            {
                action: "heartbeat",
                session_id: SESSION_ID,
                platform: PLATFORM_ID,
                content_range: "hdr",
                active: true,
            },
            1800,
            false
        ).then((res) => {
            leaseHeartbeatInFlight = false;
            if (res && res.ok) {
                if (res.hdr_lease && companionStatus) {
                    companionStatus.hdr_lease = res.hdr_lease;
                }
                return;
            }
            companionOnline = false;
            syncHeartbeatLoop();
        });
    }

    function syncHeartbeatLoop() {
        const shouldHeartbeat =
            isPlaybackSessionActive &&
            companionOnline &&
            mediaState.contentRange === "hdr" &&
            isWindowsHdrActive() &&
            (leaseArmed || isCompanionLeaseActive());

        if (shouldHeartbeat) {
            if (heartbeatTimer === null) {
                sendLeaseHeartbeat();
                heartbeatTimer = win.setInterval(sendLeaseHeartbeat, LEASE_HEARTBEAT_INTERVAL_MS);
            }
        } else if (heartbeatTimer !== null) {
            win.clearInterval(heartbeatTimer);
            heartbeatTimer = null;
        }
    }

    function releaseHdrLease(reason, useKeepalive) {
        if (reloadingForHdrSwitch) return;
        const hadArmed = leaseArmed || safeSessionGet(STORAGE_KEY_LEASE_ARMED) === "1";
        const platformListedInLease = Boolean(
            companionStatus &&
                companionStatus.hdr_lease &&
                companionStatus.hdr_lease.active === true &&
                Array.isArray(companionStatus.hdr_lease.platforms) &&
                companionStatus.hdr_lease.platforms.indexOf(PLATFORM_ID) !== -1
        );
        if (!hadArmed && !platformListedInLease) return;

        leaseArmed = false;
        if (!useKeepalive) {
            safeSessionRemove(STORAGE_KEY_LEASE_ARMED);
        }
        if (heartbeatTimer !== null) {
            win.clearInterval(heartbeatTimer);
            heartbeatTimer = null;
        }

        callCompanion(
            "/hdr/lease",
            "POST",
            {
                action: "release",
                session_id: SESSION_ID,
                platform: PLATFORM_ID,
                reason: reason || "switched_to_sdr_or_left",
            },
            useKeepalive ? 0 : 2500,
            Boolean(useKeepalive)
        ).then((res) => {
            if (!useKeepalive && res && res.ok) {
                if (companionStatus && res.hdr_lease) {
                    companionStatus.hdr_lease = res.hdr_lease;
                }
                probeCompanionStatus(true);
            }
        });
    }

    function evaluateSdrWashoutProtection() {
        if (
            !sdrOverrideInFlight &&
            companionStatus &&
            companionStatus.display &&
            companionStatus.display.hdr_enabled === false
        ) {
            lastSdrOverrideKey = "";
        }

        if (!isPlaybackSessionActive || hdrSwitchInFlight || reloadingForHdrSwitch || sdrOverrideInFlight) return;
        if (mediaState.contentRange !== "sdr" || !mediaState.metadataReady) return;

        const canTriggerSdrOverrideNow = Boolean(
            mediaState.videoPlaying &&
                companionOnline &&
                companionStatus &&
                companionStatus.display &&
                companionStatus.display.hdr_enabled === true &&
                companionStatus.hdr_lease &&
                companionStatus.hdr_lease.active === true
        );

        // If this tab previously armed an HDR lease on a prior HDR video and navigated to an SDR video
        // (where sdr_override isn't immediately taking over), release this session once.
        if (!canTriggerSdrOverrideNow && leaseArmed && currentMediaKey && lastReleasedHdrMediaKey !== currentMediaKey) {
            lastReleasedHdrMediaKey = currentMediaKey;
            releaseHdrLease("switched_to_sdr_or_left", false);
        }

        if (!canTriggerSdrOverrideNow) return;

        // Automatic `sdr_override` ONLY when Windows HDR is held by a temporary auto-restore lease
        const overrideDedupeKey = (currentMediaKey || "active") + "::lease_override";
        if (lastSdrOverrideKey === overrideDedupeKey) return;
        if (lastSdrOverrideTs > 0 && nowMs() - lastSdrOverrideTs < 4000 && lastSdrOverrideKey !== "") return;
        lastSdrOverrideKey = overrideDedupeKey;
        lastSdrOverrideTs = nowMs();
        sdrOverrideInFlight = true;

        callCompanion(
            "/hdr/lease",
            "POST",
            {
                action: "sdr_override",
                session_id: SESSION_ID,
                platform: PLATFORM_ID,
                content_range: "sdr",
            },
            3500,
            false
        ).then((res) => {
            sdrOverrideInFlight = false;
            leaseArmed = false;
            safeSessionRemove(STORAGE_KEY_LEASE_ARMED);
            if (res && res.ok) {
                if (typeof res.hdr_enabled === "boolean") {
                    localHdrOverride = res.hdr_enabled;
                    localHdrOverrideUntil = nowMs() + 2000;
                    if (companionStatus && companionStatus.display) {
                        companionStatus.display.hdr_enabled = res.hdr_enabled;
                    }
                }
                if (companionStatus && res.hdr_lease) {
                    companionStatus.hdr_lease = res.hdr_lease;
                }
                const remainingSessions =
                    res.hdr_lease && typeof res.hdr_lease.session_count === "number"
                        ? res.hdr_lease.session_count
                        : 0;
                if (remainingSessions === 0) {
                    showHudNotice("🎬 检测到 SDR 片源 · 正在自动归还临时 HDR 租约并切回原生 SDR 防发灰…", 5000);
                }
                renderHud();
            }
        });
    }

    function buildTimestampPreservingReloadUrl() {
        const href = String((win.location && win.location.href) || "");
        if (!href) return "";
        if (PLATFORM_ID !== "youtube" && PLATFORM_ID !== "bilibili") return href;

        let sec = 0;
        try {
            if (PLATFORM_ID === "youtube") {
                const ytPlayer = win.document && win.document.getElementById("movie_player");
                if (ytPlayer && typeof ytPlayer.getCurrentTime === "function") {
                    sec = Math.floor(Number(ytPlayer.getCurrentTime()) || 0);
                }
            }
            if (sec <= 0) {
                const vid = pickPrimaryVideoElement();
                if (vid && Number(vid.currentTime) > 0) {
                    sec = Math.floor(Number(vid.currentTime) || 0);
                }
            }
        } catch (_) {}

        if (sec < 2) return href;

        try {
            if (URLCtor) {
                const u = new URLCtor(href);
                if (PLATFORM_ID === "youtube") {
                    if (u.pathname === "/watch" || u.pathname.startsWith("/watch/")) {
                        u.searchParams.set("t", sec + "s");
                        return u.toString();
                    }
                } else if (PLATFORM_ID === "bilibili") {
                    if (
                        /^\/video\/(bv[0-9a-z]+|av\d+)/i.test(u.pathname) ||
                        u.pathname.startsWith("/bangumi/play/")
                    ) {
                        u.searchParams.set("t", String(sec));
                        return u.toString();
                    }
                }
                return href;
            }
            const tVal = PLATFORM_ID === "youtube" ? sec + "s" : String(sec);
            const hashIdx = href.indexOf("#");
            const base = hashIdx === -1 ? href : href.slice(0, hashIdx);
            const hash = hashIdx === -1 ? "" : href.slice(hashIdx);
            const replaced = /[?&]t=[^&#]*/.test(base)
                ? base.replace(/([?&])t=[^&#]*/, "$1t=" + tVal)
                : base + (base.indexOf("?") === -1 ? "?t=" : "&t=") + tVal;
            return replaced + hash;
        } catch (_) {}
        return href;
    }

    function reloadPreservingPlaybackPosition() {
        const targetUrl = buildTimestampPreservingReloadUrl();
        const curHref = String((win.location && win.location.href) || "");
        try {
            if (targetUrl && targetUrl !== curHref && typeof win.location.replace === "function") {
                win.location.replace(targetUrl);
            } else if (win.location && typeof win.location.reload === "function") {
                win.location.reload();
            }
        } catch (_) {}
        win.setTimeout(() => {
            reloadingForHdrSwitch = false;
        }, 1500);
    }

    function isAutopilotEligibleView() {
        if (PLATFORM_ID === "youtube") {
            const path = String((win.location && win.location.pathname) || "");
            // Explicitly allow YouTube full-length `/watch` & `/live/`, and EXCLUDE `/shorts/`!
            return path === "/watch" || path.startsWith("/watch/") || path.startsWith("/live/");
        }
        if (PLATFORM_ID === "bilibili") {
            const host = String((win.location && win.location.hostname) || "").toLowerCase();
            const path = String((win.location && win.location.pathname) || "");
            if (host === "live.bilibili.com") return false;
            return /^\/video\/(bv[0-9a-z]+|av\d+)/i.test(path) || path.startsWith("/bangumi/play/");
        }
        if (PLATFORM_ID === "quark") {
            return isQuarkActiveView();
        }
        if (PLATFORM_ID === "tencent") {
            return getTencentMediaKey() !== "";
        }
        return false;
    }

    function evaluateAutopilotHdrEnable() {
        if (!isPlaybackSessionActive || hdrSwitchInFlight || reloadingForHdrSwitch) return false;
        if (!isAutopilotEligibleView()) return false;
        if (!companionOnline || !isDisplayHdrSupported() || !isAutoEnableHdrPrefOn()) return false;
        if (!mediaState.metadataReady || mediaState.contentRange !== "hdr") return false;
        if (isWindowsHdrActive()) return false;

        const key = currentMediaKey || computeCurrentMediaKey();
        if (!key) return false;

        const prevActed = getAutopilotActedKey();
        if (prevActed && prevActed !== key) {
            setAutopilotActedKey("");
        }
        const prevManual = getManualOverrideKey();
        if (prevManual && prevManual !== key) {
            setManualOverrideKey("");
        }
        if (getAutopilotActedKey() === key || getManualOverrideKey() === key) {
            return false;
        }

        setAutopilotActedKey(key);
        showHudNotice("🤖 检测到 HDR 母带 · 正在全自动开启系统 HDR10（看完自动回 SDR）…", 4500);
        performHdrSwitch(true, "autopilot");
        return true;
    }

    function toggleAutoEnableHdrPref() {
        const P = win.Promise || Promise;
        if (prefsUpdateInFlight || !origFetch) return P.resolve(false);
        const nextAuto = !isAutoEnableHdrPrefOn();
        prefsUpdateInFlight = true;
        renderHud();

        return callCompanion("/prefs", "POST", { auto_enable_hdr: nextAuto }, 2500, false).then((res) => {
            prefsUpdateInFlight = false;
            if (res && res.ok) {
                companionOnline = true;
                if (!companionStatus) companionStatus = { ok: true, display: {} };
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
                const finalAuto = isAutoEnableHdrPrefOn();
                showHudNotice(
                    finalAuto
                        ? "🤖 已开启「全自动傻瓜 HDR 模式」(看 HDR 片自动开 · 看完自动回 SDR)"
                        : "👆 已切换为「手动模式」(仅提示片源规格，点击按钮才切换 HDR)",
                    4200
                );
                renderHud();
                if (finalAuto) {
                    evaluateAutopilotHdrEnable();
                }
                return true;
            }
            renderHud();
            return false;
        });
    }

    function performHdrSwitch(wantEnable, triggerSource) {
        const P = win.Promise || Promise;
        if (hdrSwitchInFlight || !origFetch) return P.resolve(false);
        const enableHdr = typeof wantEnable === "boolean" ? wantEnable : !isWindowsHdrActive();
        const shouldReloadAfterHdrOn = PLATFORM_ID !== "quark";
        if (triggerSource === "manual") {
            const key = currentMediaKey || computeCurrentMediaKey();
            if (key) setManualOverrideKey(key);
        }
        hdrSwitchInFlight = true;
        renderHud();

        return pauseActiveVideosBriefly(PAUSE_SETTLE_BEFORE_HDR_MS).then((pausedVids) => {
            const payload = enableHdr
                ? {
                      enable: true,
                      acquire_lease: true,
                      session_id: SESSION_ID,
                      platform: PLATFORM_ID,
                      pre_watch: false,
                  }
                : {
                      enable: false,
                      release_lease: true,
                      session_id: SESSION_ID,
                      platform: PLATFORM_ID,
                  };

            if (enableHdr) {
                reloadingForHdrSwitch = shouldReloadAfterHdrOn;
                leaseArmed = true;
                safeSessionSet(STORAGE_KEY_LEASE_ARMED, "1");
                if (shouldReloadAfterHdrOn) {
                    safeSessionSet(STORAGE_KEY_RELOAD_GUARD, String(nowMs()));
                }
            }

            return callCompanion("/hdr", "POST", payload, 9500, false).then((res) => {
                hdrSwitchInFlight = false;
                if (res && res.ok) {
                    companionOnline = true;
                    const finalHdr = typeof res.hdr_enabled === "boolean" ? res.hdr_enabled : enableHdr;
                    localHdrOverride = finalHdr;
                    localHdrOverrideUntil = nowMs() + 2500;
                    if (!companionStatus) companionStatus = { ok: true, display: {} };
                    if (!companionStatus.display) companionStatus.display = {};
                    companionStatus.display.hdr_enabled = finalHdr;
                    if (res.hdr_lease) {
                        companionStatus.hdr_lease = res.hdr_lease;
                    }

                    if (enableHdr) {
                        if (shouldReloadAfterHdrOn) {
                            showHudNotice(
                                triggerSource === "autopilot"
                                    ? "🤖 已全自动开启系统 HDR10（看完自动回 SDR）· 正在续播拉取 HDR 母带…"
                                    : "✨ 已开启系统 HDR10 (退出自动回 SDR) · 正在续播拉取 HDR 母带…",
                                4000
                            );
                            renderHud();
                            win.setTimeout(() => {
                                reloadPreservingPlaybackPosition();
                            }, RELOAD_AFTER_HDR_ON_MS);
                        } else {
                            reloadingForHdrSwitch = false;
                            syncHeartbeatLoop();
                            showHudNotice(
                                triggerSource === "autopilot"
                                    ? "🤖 已全自动开启系统 HDR10 (关闭预览自动回 SDR)"
                                    : "✨ 已开启系统 HDR10 (关闭预览自动回 SDR)",
                                4000
                            );
                            renderHud();
                            resumePausedVideos(pausedVids);
                        }
                    } else {
                        reloadingForHdrSwitch = false;
                        leaseArmed = false;
                        safeSessionRemove(STORAGE_KEY_LEASE_ARMED);
                        safeSessionRemove(STORAGE_KEY_RELOAD_GUARD);
                        syncHeartbeatLoop();
                        showHudNotice("🎬 已切回原生 SDR 桌面 · 彻底消除暗部发灰", 4500);
                        renderHud();

                        // Reload only if an HDR stream was actively loaded on YouTube/Bilibili so it re-negotiates SDR
                        const wasHdrStreamLoaded =
                            (PLATFORM_ID === "youtube" || PLATFORM_ID === "bilibili") &&
                            mediaState.contentRange === "hdr" &&
                            /HDR|杜比视界|vp09\.02/i.test(
                                mediaState.playingQualityLabel + " " + mediaState.codecLabel
                            );
                        if (wasHdrStreamLoaded) {
                            reloadingForHdrSwitch = true;
                            win.setTimeout(() => {
                                reloadPreservingPlaybackPosition();
                            }, RELOAD_AFTER_HDR_ON_MS);
                        } else {
                            resumePausedVideos(pausedVids);
                        }
                    }
                    return true;
                }

                // Roll back optimistic lease flags if Companion failed or was unreachable
                if (enableHdr) {
                    reloadingForHdrSwitch = false;
                    leaseArmed = false;
                    safeSessionRemove(STORAGE_KEY_LEASE_ARMED);
                    safeSessionRemove(STORAGE_KEY_RELOAD_GUARD);
                }
                resumePausedVideos(pausedVids);
                companionOnline = false;
                showHudNotice("💡 守护进程未响应 (:18924) · 请启动控制中心守护进程或按 Win+Alt+B 切换", 5500);
                renderHud();
                return false;
            });
        });
    }

    // -------------------------------------------------------------------------
    // Adapter 1: YouTube (`*.youtube.com`)
    // -------------------------------------------------------------------------
    const ytCacheByVideoId = new Map();
    let ytAutoMaxAppliedVideoId = "";

    function getYoutubeVideoIdFromLocation() {
        const loc = win.location;
        if (!loc) return "";
        const path = String(loc.pathname || "");
        if (path === "/watch" || path.startsWith("/watch/")) {
            return readSearchQueryParam(loc.search, "v");
        }
        const m = path.match(/^\/(?:shorts|live|embed)\/([A-Za-z0-9_-]{6,})/);
        return m ? m[1] : "";
    }

    function isYoutubePlaybackRoute() {
        const path = String((win.location && win.location.pathname) || "");
        return (
            path === "/watch" ||
            path.startsWith("/watch/") ||
            path.startsWith("/shorts/") ||
            path.startsWith("/live/") ||
            path.startsWith("/embed/")
        );
    }

    function getActiveYoutubePlayerElement() {
        const doc = win.document;
        if (!doc || typeof doc.getElementById !== "function") return null;
        const path = String((win.location && win.location.pathname) || "");
        if (path.startsWith("/shorts/")) {
            return doc.getElementById("shorts-player") || doc.getElementById("movie_player");
        }
        return doc.getElementById("movie_player");
    }

    function isYoutubeActiveView() {
        if (!isYoutubePlaybackRoute()) return false;
        const doc = win.document;
        if (!doc) return false;
        if (getActiveYoutubePlayerElement()) return true;
        return Boolean(pickPrimaryVideoElement());
    }

    function parseYoutubeCodecName(mime) {
        const m = String(mime || "").toLowerCase();
        if (m.includes("vp09.02")) return "VP9.2 (10-bit)";
        if (m.includes("vp09") || m.includes("vp9")) return "VP9";
        if (m.includes("av01.0.") && m.includes(".10.")) return "AV1 (10-bit)";
        if (m.includes("av01")) return "AV1";
        if (m.includes("hev1") || m.includes("hvc1")) return "HEVC";
        if (m.includes("avc1")) return "AVC";
        return "";
    }

    function inspectYoutubeFormatForHdr(fmt) {
        if (!fmt || typeof fmt !== "object") return "";
        const tc = String((fmt.colorInfo && fmt.colorInfo.transferCharacteristics) || "");
        if (tc === "COLOR_TRANSFER_CHARACTERISTICS_SMPTEST2084") return "HDR10";
        if (tc === "COLOR_TRANSFER_CHARACTERISTICS_ARIB_STD_B67") return "HLG";

        const mime = String(fmt.mimeType || "");
        if (/vp09\.02\b/i.test(mime)) return "HDR10";
        if (/av01\.0\.[0-9a-z]+\.10\.[^"']*09\.16\.09/i.test(mime)) return "HDR10";
        if (/av01\.0\.[0-9a-z]+\.10\.[^"']*09\.18\.09/i.test(mime)) return "HLG";

        const qLabel = String(fmt.qualityLabel || "");
        if (/\bHDR\b/i.test(qLabel)) return "HDR10";
        return "";
    }

    function ingestYoutubePlayerResponse(pr) {
        if (!pr || typeof pr !== "object") return;
        const vidId = String((pr.videoDetails && pr.videoDetails.videoId) || getYoutubeVideoIdFromLocation() || "");
        if (!vidId) return;

        const sd = pr.streamingData;
        if (!sd || typeof sd !== "object") return;

        const adaptive = Array.isArray(sd.adaptiveFormats) ? sd.adaptiveFormats : [];
        const muxed = Array.isArray(sd.formats) ? sd.formats : [];
        const allFormats = adaptive.concat(muxed);
        if (allFormats.length === 0 && !sd.hlsManifestUrl) return;

        let hasHdr10 = false;
        let hasHlg = false;
        let maxRes = "";
        let maxFps = 0;
        const codecsSet = new Set();

        for (let i = 0; i < allFormats.length; i++) {
            const f = allFormats[i];
            if (!f || typeof f !== "object") continue;
            const mime = String(f.mimeType || "");
            const isVideo = mime.startsWith("video/") || Number(f.width) > 0 || Number(f.height) > 0 || Boolean(f.qualityLabel);
            if (!isVideo) continue;

            const hdrKind = inspectYoutubeFormatForHdr(f);
            if (hdrKind === "HDR10") hasHdr10 = true;
            else if (hdrKind === "HLG") hasHlg = true;

            let tier = classifyResolutionTier(f.width, f.height);
            if (!tier && f.qualityLabel) {
                const qm = String(f.qualityLabel).match(/(\d{3,4})p/);
                if (qm) tier = classifyResolutionTier(0, Number(qm[1]));
            }
            if (resolutionRank(tier) > resolutionRank(maxRes)) {
                maxRes = tier;
            }
            const fps = Number(f.fps) || 0;
            if (fps > maxFps) maxFps = fps;

            const cName = parseYoutubeCodecName(mime);
            if (cName) codecsSet.add(cName);
        }

        while (ytCacheByVideoId.size > 40) {
            const oldest = ytCacheByVideoId.keys().next().value;
            if (oldest === undefined) break;
            ytCacheByVideoId.delete(oldest);
        }

        ytCacheByVideoId.set(vidId, {
            hasHdr10,
            hasHlg,
            hasAnyHdr: hasHdr10 || hasHlg,
            maxRes,
            maxFps,
            codecs: Array.from(codecsSet),
            hasFormats: allFormats.length > 0,
        });

        if (isPlaybackSessionActive && vidId === getYoutubeVideoIdFromLocation()) {
            refreshYoutubeState();
        } else if (isYoutubePlaybackRoute()) {
            scheduleRouteEvaluation(30);
        }
    }

    function tryApplyYoutubeAutoMaxQuality(player, vidId, forceNow) {
        if (!player || !vidId) return;
        if (!forceNow && !isYtAutoMaxEnabled()) return;
        if (!forceNow && ytAutoMaxAppliedVideoId === vidId) return;
        if (typeof player.getAvailableQualityLevels !== "function") return;

        let levels = null;
        try {
            levels = player.getAvailableQualityLevels();
        } catch (_) {}
        if (!Array.isArray(levels) || levels.length === 0) return;

        const preferredOrder = ["highres", "hd2160", "hd1440", "hd1080", "hd720"];
        let target = "";
        for (let i = 0; i < preferredOrder.length; i++) {
            if (levels.indexOf(preferredOrder[i]) !== -1) {
                target = preferredOrder[i];
                break;
            }
        }
        if (!target) target = String(levels[0] || "");
        if (!target) return;

        try {
            if (typeof player.setPlaybackQualityRange === "function") {
                player.setPlaybackQualityRange(target);
            } else if (typeof player.setPlaybackQuality === "function") {
                player.setPlaybackQuality(target);
            }
            ytAutoMaxAppliedVideoId = vidId;
        } catch (_) {}
    }

    function refreshYoutubeState() {
        const player = getActiveYoutubePlayerElement();
        let vidId = getYoutubeVideoIdFromLocation();
        let playerLoadedVidId = "";

        if (player && typeof player.getVideoData === "function") {
            try {
                const vd = player.getVideoData();
                if (vd && vd.video_id) {
                    playerLoadedVidId = String(vd.video_id);
                    if (!vidId) vidId = playerLoadedVidId;
                }
            } catch (_) {}
        }

        // Guard against SPA transition window where `#movie_player` still holds the previous video's runtime stats
        const playerMatchesRouteVid = !vidId || !playerLoadedVidId || playerLoadedVidId === vidId;

        // Check `player.getPlayerResponse()` or `win.ytInitialPlayerResponse` if not cached yet
        if (vidId && !ytCacheByVideoId.has(vidId)) {
            if (player && typeof player.getPlayerResponse === "function") {
                try {
                    const pr = player.getPlayerResponse();
                    if (pr && pr.videoDetails && pr.videoDetails.videoId === vidId) {
                        ingestYoutubePlayerResponse(pr);
                    }
                } catch (_) {}
            }
            if (!ytCacheByVideoId.has(vidId) && win.ytInitialPlayerResponse) {
                const initPr = win.ytInitialPlayerResponse;
                if (initPr && initPr.videoDetails && initPr.videoDetails.videoId === vidId) {
                    ingestYoutubePlayerResponse(initPr);
                }
            }
        }

        if (player && vidId && playerMatchesRouteVid) {
            tryApplyYoutubeAutoMaxQuality(player, vidId, false);
        }

        const vid = pickPrimaryVideoElement();
        mediaState.liveWidth = playerMatchesRouteVid && vid ? Number(vid.videoWidth) || 0 : 0;
        mediaState.liveHeight = playerMatchesRouteVid && vid ? Number(vid.videoHeight) || 0 : 0;
        mediaState.videoPlaying = playerMatchesRouteVid ? isVideoActivelyPlayingOrLoaded(vid) : false;

        let qLabel = "";
        let statsCodec = "";
        let statsColor = "";
        let availMaxTier = "";
        if (player && playerMatchesRouteVid) {
            try {
                if (typeof player.getPlaybackQualityLabel === "function") {
                    qLabel = String(player.getPlaybackQualityLabel() || "");
                }
                if (typeof player.getAvailableQualityLevels === "function") {
                    const lvls = player.getAvailableQualityLevels() || [];
                    if (lvls.indexOf("highres") !== -1) availMaxTier = "4320p 8K";
                    else if (lvls.indexOf("hd2160") !== -1) availMaxTier = "2160p 4K";
                    else if (lvls.indexOf("hd1440") !== -1) availMaxTier = "1440p";
                    else if (lvls.indexOf("hd1080") !== -1) availMaxTier = "1080p";
                }
                if (typeof player.getStatsForNerds === "function") {
                    const st = player.getStatsForNerds();
                    if (st && typeof st === "object") {
                        statsCodec = parseYoutubeCodecName(st.codecs || "");
                        statsColor = String(st.color || "");
                    }
                }
            } catch (_) {}
        }

        mediaState.playingQualityLabel = qLabel;
        const cached = vidId ? ytCacheByVideoId.get(vidId) : null;
        const liveHdrFromStats =
            /\bHDR\b/i.test(qLabel) || /smpte2084|arib-std-b67|bt2020/i.test(statsColor);

        if (cached && cached.hasFormats) {
            mediaState.metadataReady = true;
            mediaState.maxMasterRes =
                resolutionRank(cached.maxRes) >= resolutionRank(availMaxTier) ? cached.maxRes : availMaxTier;
            mediaState.codecLabel = statsCodec || (cached.codecs.length > 0 ? cached.codecs[0] : "");
            mediaState.fpsLabel = cached.maxFps > 0 ? cached.maxFps + "fps" : "";

            if (cached.hasAnyHdr || liveHdrFromStats) {
                mediaState.contentRange = "hdr";
                mediaState.hdrStandard = cached.hasHdr10 ? "HDR10" : cached.hasHlg ? "HLG" : "HDR10";
                mediaState.masterBadge =
                    (mediaState.maxMasterRes ? mediaState.maxMasterRes + " · " : "") +
                    mediaState.hdrStandard +
                    " 母带";
            } else {
                mediaState.contentRange = "sdr";
                mediaState.hdrStandard = "";
                mediaState.masterBadge = (mediaState.maxMasterRes || "高清") + " SDR";
            }
        } else if (liveHdrFromStats) {
            mediaState.metadataReady = true;
            mediaState.contentRange = "hdr";
            mediaState.hdrStandard = /arib-std-b67/i.test(statsColor) ? "HLG" : "HDR10";
            mediaState.maxMasterRes = availMaxTier || classifyResolutionTier(mediaState.liveWidth, mediaState.liveHeight);
            mediaState.codecLabel = statsCodec;
            mediaState.masterBadge =
                (mediaState.maxMasterRes ? mediaState.maxMasterRes + " · " : "") + mediaState.hdrStandard + " 母带";
        } else if (availMaxTier || mediaState.liveWidth > 0) {
            // HLS live stream or embed fallback once quality levels & video frame are active
            mediaState.metadataReady = Boolean(availMaxTier || (vid && vid.readyState >= 2));
            mediaState.contentRange = "sdr";
            mediaState.hdrStandard = "";
            mediaState.maxMasterRes = availMaxTier || classifyResolutionTier(mediaState.liveWidth, mediaState.liveHeight);
            mediaState.codecLabel = statsCodec;
            mediaState.masterBadge = (mediaState.maxMasterRes || "高清") + " SDR";
        }

        evaluateAutopilotHdrEnable();
        evaluateSdrWashoutProtection();
        syncHeartbeatLoop();
        renderHud();
    }

    // -------------------------------------------------------------------------
    // Adapter 2: Bilibili (`*.bilibili.com`)
    // -------------------------------------------------------------------------
    const biliCacheByKey = new Map();
    let biliInitialSsrConsumed = false;

    function getBilibiliMediaKey() {
        const loc = win.location;
        if (!loc) return "";
        const host = String(loc.hostname || "").toLowerCase();
        const path = String(loc.pathname || "");
        if (host === "live.bilibili.com") {
            const lm = path.match(/^\/(?:blanc\/)?(\d+)/);
            return lm ? "live_" + lm[1] : "";
        }
        const vm = path.match(/^\/video\/(bv[0-9a-z]+|av\d+)/i);
        if (vm) {
            const pagePart = readSearchQueryParam(loc.search, "p") || "1";
            return vm[1].toLowerCase() + "_p" + pagePart;
        }
        const bm = path.match(/^\/bangumi\/play\/(ep\d+|ss\d+)/i);
        if (bm) return bm[1].toLowerCase();
        return "";
    }

    // Bind `window.__playinfo__` strictly to the initial SSR boot route so in-page SPA BV navigations
    // can NEVER consume stale SSR metadata from the initial video!
    const biliBootSsrKey = PLATFORM_ID === "bilibili" ? getBilibiliMediaKey() : "";

    function isBilibiliPlaybackRoute() {
        return getBilibiliMediaKey() !== "";
    }

    function parseBilibiliCodec(codecStr) {
        const c = String(codecStr || "").toLowerCase();
        if (c.startsWith("hev1") || c.startsWith("hvc1") || c.includes("hev1") || c.includes("hvc1")) return "HEVC";
        if (c.startsWith("av01") || c.includes("av01")) return "AV1";
        if (c.startsWith("avc1") || c.includes("avc1")) return "AVC";
        return "";
    }

    function ingestBilibiliPlayinfo(raw, targetKey) {
        if (!raw || typeof raw !== "object") return;
        const info =
            (raw.data && (raw.data.video_info || raw.data)) ||
            (raw.result && (raw.result.video_info || raw.result)) ||
            raw;
        if (!info || typeof info !== "object") return;

        const acceptQ = Array.isArray(info.accept_quality) ? info.accept_quality.map(Number) : [];
        const supFormats = Array.isArray(info.support_formats) ? info.support_formats : [];
        const dash = info.dash && typeof info.dash === "object" ? info.dash : null;
        const dashVideos = dash && Array.isArray(dash.video) ? dash.video : [];

        if (acceptQ.length === 0 && supFormats.length === 0 && dashVideos.length === 0) return;

        const qSet = new Set(acceptQ);
        let descHasDv = false;
        let descHasHdr = false;
        for (let i = 0; i < supFormats.length; i++) {
            const sf = supFormats[i];
            if (!sf) continue;
            if (sf.quality !== undefined) qSet.add(Number(sf.quality));
            const desc = String(sf.new_description || sf.display_desc || "");
            if (/杜比视界|Dolby\s*Vision/i.test(desc)) descHasDv = true;
            else if (/\bHDR\b|真彩/i.test(desc)) descHasHdr = true;
        }
        for (let i = 0; i < dashVideos.length; i++) {
            const dv = dashVideos[i];
            if (dv && dv.id !== undefined) qSet.add(Number(dv.id));
        }

        const hasDolbyVision = qSet.has(126) || descHasDv;
        const hasHdr10 = qSet.has(125) || descHasHdr;
        const has8K = qSet.has(127);
        const has4K = qSet.has(120);
        const hasDolbyAtmos = Boolean(dash && dash.dolby && Array.isArray(dash.dolby.audio) && dash.dolby.audio.length > 0);
        const hasHiResFlac = Boolean(dash && dash.flac && dash.flac.audio);

        const key = targetKey || getBilibiliMediaKey();
        if (!key) return;

        while (biliCacheByKey.size > 30) {
            const first = biliCacheByKey.keys().next().value;
            if (first === undefined) break;
            biliCacheByKey.delete(first);
        }

        biliCacheByKey.set(key, {
            hasDolbyVision,
            hasHdr10,
            has8K,
            has4K,
            hasDolbyAtmos,
            hasHiResFlac,
            currentQn: Number(info.quality) || 0,
            dashVideos: dashVideos.map((v) => ({
                id: Number(v.id) || 0,
                width: Number(v.width) || 0,
                height: Number(v.height) || 0,
                codecs: String(v.codecs || v.codecid || ""),
                fps: String(v.frameRate || v.frame_rate || ""),
            })),
        });

        if (isPlaybackSessionActive && key === getBilibiliMediaKey()) {
            refreshBilibiliState();
        } else if (isBilibiliPlaybackRoute()) {
            scheduleRouteEvaluation(30);
        }
    }

    function refreshBilibiliState() {
        const key = getBilibiliMediaKey();
        if (!key) return;

        if (!biliInitialSsrConsumed && biliBootSsrKey && key === biliBootSsrKey && win.__playinfo__) {
            biliInitialSsrConsumed = true;
            ingestBilibiliPlayinfo(win.__playinfo__, biliBootSsrKey);
        } else if (!biliInitialSsrConsumed && key !== biliBootSsrKey) {
            biliInitialSsrConsumed = true;
        }

        const vid = pickPrimaryVideoElement();
        mediaState.liveWidth = vid ? Number(vid.videoWidth) || 0 : 0;
        mediaState.liveHeight = vid ? Number(vid.videoHeight) || 0 : 0;
        mediaState.videoPlaying = isVideoActivelyPlayingOrLoaded(vid);

        // Read visible player quality label if rendered
        let domQ = "";
        try {
            const qEl =
                win.document &&
                win.document.querySelector(
                    ".bpx-player-ctrl-quality-result, .squirtle-quality-wrap .squirtle-select-result"
                );
            if (qEl && qEl.textContent) domQ = String(qEl.textContent).trim();
        } catch (_) {}
        mediaState.playingQualityLabel = domQ;

        const cached = biliCacheByKey.get(key);
        if (cached) {
            mediaState.metadataReady = true;
            mediaState.maxMasterRes = cached.has8K
                ? "4320p 8K"
                : cached.has4K || cached.hasDolbyVision || cached.hasHdr10
                  ? "2160p 4K"
                  : classifyResolutionTier(mediaState.liveWidth, mediaState.liveHeight) || "1080p";

            if (cached.hasDolbyAtmos && cached.hasHiResFlac) {
                mediaState.audioBadge = "杜比全景声 / Hi-Res";
            } else if (cached.hasDolbyAtmos) {
                mediaState.audioBadge = "杜比全景声";
            } else if (cached.hasHiResFlac) {
                mediaState.audioBadge = "Hi-Res 无损";
            } else {
                mediaState.audioBadge = "";
            }

            // Match active stream codec & FPS from DASH video tracks
            let matchedStream = null;
            if (mediaState.liveWidth > 0 && cached.dashVideos.length > 0) {
                matchedStream = cached.dashVideos.find(
                    (dv) => dv.width === mediaState.liveWidth && dv.height === mediaState.liveHeight
                );
            }
            if (!matchedStream && cached.currentQn > 0 && cached.dashVideos.length > 0) {
                matchedStream = cached.dashVideos.find((dv) => dv.id === cached.currentQn);
            }
            if (!matchedStream && cached.dashVideos.length > 0) {
                matchedStream = cached.dashVideos[0];
            }
            if (matchedStream) {
                mediaState.codecLabel = parseBilibiliCodec(matchedStream.codecs);
                if (matchedStream.fps) {
                    const fpsNum = Math.round(Number(matchedStream.fps) || 0);
                    mediaState.fpsLabel = fpsNum > 0 ? fpsNum + "fps" : "";
                }
            }

            if (cached.hasDolbyVision || cached.hasHdr10) {
                mediaState.contentRange = "hdr";
                if (cached.hasDolbyVision && cached.hasHdr10) {
                    mediaState.hdrStandard = "HDR10 / 杜比视界";
                    mediaState.masterBadge = "真彩 HDR / 杜比母带";
                } else if (cached.hasDolbyVision) {
                    mediaState.hdrStandard = "Dolby Vision";
                    mediaState.masterBadge = "杜比视界母带";
                } else {
                    mediaState.hdrStandard = "HDR10";
                    mediaState.masterBadge = "真彩 HDR10 母带";
                }
            } else {
                mediaState.contentRange = "sdr";
                mediaState.hdrStandard = "";
                mediaState.masterBadge = cached.has8K ? "8K 超高清 SDR" : cached.has4K ? "4K 超清 SDR" : "SDR 片源";
            }
        } else if (key.startsWith("live_") && mediaState.liveWidth > 0) {
            mediaState.metadataReady = true;
            const liveIsHdr = /HDR|杜比/i.test(domQ);
            mediaState.contentRange = liveIsHdr ? "hdr" : "sdr";
            mediaState.hdrStandard = liveIsHdr ? "HDR10" : "";
            mediaState.maxMasterRes = classifyResolutionTier(mediaState.liveWidth, mediaState.liveHeight);
            mediaState.masterBadge = liveIsHdr
                ? "直播 HDR 母带"
                : (mediaState.maxMasterRes || "直播") + " SDR";
        } else if (
            mediaState.liveWidth > 0 &&
            mediaState.videoPlaying &&
            currentMediaKeyEnteredTs > 0 &&
            nowMs() - currentMediaKeyEnteredTs >= 1500
        ) {
            mediaState.metadataReady = true;
            const domIsHdr = /杜比视界|HDR/i.test(domQ);
            mediaState.contentRange = domIsHdr ? "hdr" : "sdr";
            mediaState.hdrStandard = /杜比视界/i.test(domQ) ? "Dolby Vision" : domIsHdr ? "HDR10" : "";
            mediaState.maxMasterRes = classifyResolutionTier(mediaState.liveWidth, mediaState.liveHeight);
            mediaState.masterBadge = domIsHdr
                ? mediaState.hdrStandard + " 母带"
                : (mediaState.maxMasterRes || "高清") + " SDR";
        }

        evaluateAutopilotHdrEnable();
        evaluateSdrWashoutProtection();
        syncHeartbeatLoop();
        renderHud();
    }

    // -------------------------------------------------------------------------
    // Adapter 3: Tencent Video Web (`v.qq.com`)
    // -------------------------------------------------------------------------
    let tencentObservedInfo = {
        mediaKey: "",
        tierName: "",
        hasExplicitHdr: false,
        codec: "",
        hasVinfo: false,
    };

    function getTencentMediaKey() {
        const path = String((win.location && win.location.pathname) || "");
        if (path.startsWith("/x/cover/") || path.startsWith("/x/page/")) {
            return path;
        }
        return "";
    }

    function isTencentActiveView() {
        if (!getTencentMediaKey()) return false;
        return Boolean(pickPrimaryVideoElement());
    }

    function ingestTencentVinfoObject(vinfoObj) {
        if (!vinfoObj || typeof vinfoObj !== "object") return;
        const fl = vinfoObj.fl;
        const fiList = fl && Array.isArray(fl.fi) ? fl.fi : [];
        if (fiList.length === 0) return;

        let bestTierName = "";
        let explicitHdr = false;
        let selectedItem = null;

        for (let i = 0; i < fiList.length; i++) {
            const item = fiList[i];
            if (!item || typeof item !== "object") continue;
            const name = String(item.name || "").toLowerCase();
            const cname = String(item.cname || item.sname || "");
            if (Number(item.sl) === 1) {
                selectedItem = item;
            }
            // Explicit HDR10 / Dolby Vision stream check (note: `臻彩MAX` / `臻彩视听` on Web is 10-bit BT.709 SDR!)
            if (
                name === "hdr10" ||
                name === "dolby" ||
                name.includes("dolbyvision") ||
                /(?:HDR10|真HDR|杜比视界|Dolby\s*Vision)/i.test(cname)
            ) {
                explicitHdr = true;
            }
        }

        if (selectedItem) {
            bestTierName = String(selectedItem.cname || selectedItem.sname || selectedItem.name || "").trim();
        } else {
            const last = fiList[fiList.length - 1];
            bestTierName = String((last && (last.cname || last.sname || last.name)) || "").trim();
        }

        let codec = "";
        const vc = Number(vinfoObj.vl && vinfoObj.vl.vi && vinfoObj.vl.vi[0] && vinfoObj.vl.vi[0].hevc);
        if (vc > 0 || /hevc|h265|臻彩/i.test(bestTierName)) {
            codec = "HEVC";
        }

        tencentObservedInfo = {
            mediaKey: getTencentMediaKey(),
            tierName: bestTierName,
            hasExplicitHdr: explicitHdr,
            codec,
            hasVinfo: true,
        };

        if (isPlaybackSessionActive) {
            refreshTencentState();
        } else if (getTencentMediaKey()) {
            scheduleRouteEvaluation(30);
        }
    }

    function ingestTencentNetworkJson(data) {
        if (!data || typeof data !== "object") return;
        if (typeof data.vinfo === "string") {
            try {
                const inner = origJsonParse(data.vinfo);
                ingestTencentVinfoObject(inner);
                return;
            } catch (_) {}
        }
        if (data.vinfo && typeof data.vinfo === "object") {
            ingestTencentVinfoObject(data.vinfo);
            return;
        }
        if (data.fl && Array.isArray(data.fl.fi)) {
            ingestTencentVinfoObject(data);
        }
    }

    function readTencentDomQualityLabel() {
        const doc = win.document;
        if (!doc || typeof doc.querySelector !== "function") return "";
        try {
            const selectors = [
                ".txp_btn_definition .txp_label",
                "[data-role='txp-button-definition'] .txp_label",
                ".txp_menuitem.txp_current",
                "[data-role='txp-ui-definition-menuitem'].txp_current",
            ];
            for (let i = 0; i < selectors.length; i++) {
                const el = doc.querySelector(selectors[i]);
                if (el && el.textContent) {
                    const txt = String(el.textContent).replace(/\s+/g, " ").trim();
                    if (txt) return txt;
                }
            }
        } catch (_) {}
        return "";
    }

    function refreshTencentState() {
        const key = getTencentMediaKey();
        if (!key) return;
        if (tencentObservedInfo.mediaKey && tencentObservedInfo.mediaKey !== key) {
            tencentObservedInfo = { mediaKey: key, tierName: "", hasExplicitHdr: false, codec: "", hasVinfo: false };
        }

        const vid = pickPrimaryVideoElement();
        mediaState.liveWidth = vid ? Number(vid.videoWidth) || 0 : 0;
        mediaState.liveHeight = vid ? Number(vid.videoHeight) || 0 : 0;
        mediaState.videoPlaying = isVideoActivelyPlayingOrLoaded(vid);
        mediaState.maxMasterRes = classifyResolutionTier(mediaState.liveWidth, mediaState.liveHeight);

        const domLabel = readTencentDomQualityLabel();
        const activeTier = domLabel || tencentObservedInfo.tierName;
        mediaState.playingQualityLabel = activeTier;
        mediaState.codecLabel = tencentObservedInfo.codec || (/臻彩|4K/i.test(activeTier) ? "HEVC" : "");

        const explicitDomHdr =
            /(?:HDR10|杜比视界|Dolby\s*Vision)/i.test(activeTier) ||
            (/\bHDR\b/i.test(activeTier) && !/臻彩/i.test(activeTier));
        const isTrueHdr = Boolean(tencentObservedInfo.hasExplicitHdr || explicitDomHdr);

        if (tencentObservedInfo.hasVinfo || activeTier || mediaState.liveWidth > 0) {
            mediaState.metadataReady = true;
            if (isTrueHdr) {
                mediaState.contentRange = "hdr";
                mediaState.hdrStandard = /杜比|Dolby/i.test(activeTier) ? "Dolby Vision" : "HDR10";
                mediaState.masterBadge = (activeTier || mediaState.hdrStandard) + " 母带";
            } else {
                // Tencent Web `臻彩MAX` / `臻彩视听` / standard 4K is 10-bit BT.709 SDR
                mediaState.contentRange = "sdr";
                mediaState.hdrStandard = "";
                if (/臻彩MAX/i.test(activeTier)) {
                    mediaState.masterBadge = "臻彩MAX (10-bit SDR)";
                } else if (/臻彩视听/i.test(activeTier)) {
                    mediaState.masterBadge = "臻彩视听 (10-bit SDR)";
                } else if (/4K/i.test(activeTier) || mediaState.maxMasterRes === "2160p 4K") {
                    mediaState.masterBadge = "4K SDR (BT.709)";
                } else {
                    mediaState.masterBadge = (activeTier || mediaState.maxMasterRes || "高清") + " SDR";
                }
            }
        }

        evaluateAutopilotHdrEnable();
        evaluateSdrWashoutProtection();
        syncHeartbeatLoop();
        renderHud();
    }

    // -------------------------------------------------------------------------
    // Adapter 4: Quark Cloud Drive Web (`pan.quark.cn`)
    // -------------------------------------------------------------------------
    const QUARK_HDR_WORD_RE = /\b(HDR10\+|HDR10|HDR|DoVi|DV|Dolby[\s._-]?Vision|HLG)\b/i;
    const QUARK_HDR_DELIM_RE =
        /(?:^|[\s._\-\[\]()【】])(HDR10\+|HDR10|HDR|DoVi|DV|Dolby[\s._-]?Vision|HLG)(?=$|[\s._\-\[\]()【】])/i;
    const VIDEO_EXT_RE = /\.(mkv|mp4|m2ts|ts|mov|webm|avi|iso|flv|wmv)\b/i;

    function getActiveQuarkModalVideo() {
        const vid = pickPrimaryVideoElement();
        if (!vid) return null;
        if (Number(vid.videoWidth) > 0 && Number(vid.videoHeight) > 0) return vid;
        if (isElementVisiblyRendered(vid)) return vid;
        return null;
    }

    function isQuarkActiveView() {
        return Boolean(getActiveQuarkModalVideo());
    }

    function extractQuarkVideoTitle(vid) {
        const doc = win.document;
        if (!doc) return "";

        const leafCandidates = [];
        const containerCandidates = [];
        const pushCandidate = (el, txt) => {
            if (!txt || txt.length < 2 || txt.length > 260) return;
            const isLeaf = !el.children || el.children.length === 0;
            if (isLeaf) leafCandidates.push(txt);
            else containerCandidates.push(txt);
        };

        try {
            const selectors = [
                "[class*='video-title']",
                "[class*='file-name']",
                "[class*='filename']",
                "[class*='preview-title']",
                ".ant-modal-title",
                "[class*='header-title']",
                "[class*='player-header']",
                "[class*='title']",
            ];
            // Walk up from `<video>` first to prioritize title inside the active player modal
            let cur = vid ? vid.parentElement : null;
            let depth = 0;
            while (cur && depth < 10) {
                if (typeof cur.querySelectorAll === "function") {
                    const localHits = cur.querySelectorAll(
                        "[class*='title'], [class*='file-name'], [class*='filename'], [class*='name']"
                    );
                    for (let i = 0; i < localHits.length && i < 20; i++) {
                        const txt = String(localHits[i].textContent || "").replace(/\s+/g, " ").trim();
                        pushCandidate(localHits[i], txt);
                    }
                }
                cur = cur.parentElement;
                depth++;
            }

            for (let s = 0; s < selectors.length; s++) {
                const els = doc.querySelectorAll(selectors[s]);
                for (let i = 0; i < els.length && i < 12; i++) {
                    const txt = String(els[i].textContent || "").replace(/\s+/g, " ").trim();
                    pushCandidate(els[i], txt);
                }
            }
        } catch (_) {}

        const candidates = leafCandidates.concat(containerCandidates);
        // Prefer strings containing an actual video filename extension
        for (let i = 0; i < candidates.length; i++) {
            if (VIDEO_EXT_RE.test(candidates[i])) {
                return candidates[i].replace(/\s+\d{1,2}:\d{2}(?::\d{2})?\s*\/\s*\d{1,2}:\d{2}(?::\d{2})?.*$/, "").trim();
            }
        }
        if (candidates.length > 0) {
            return candidates[0].replace(/\s+\d{1,2}:\d{2}(?::\d{2})?\s*\/\s*\d{1,2}:\d{2}(?::\d{2})?.*$/, "").trim();
        }
        return String(doc.title || "").trim();
    }

    function classifyQuarkHdrToken(title) {
        if (!title) return "";
        const m = title.match(QUARK_HDR_WORD_RE) || title.match(QUARK_HDR_DELIM_RE);
        if (!m || !m[1]) return "";
        const tok = String(m[1]).toUpperCase();
        if (tok === "DOVI" || tok === "DV" || tok.startsWith("DOLBY")) return "Dolby Vision";
        if (tok === "HDR10+") return "HDR10+";
        if (tok === "HLG") return "HLG";
        return "HDR10";
    }

    function getQuarkMediaKey() {
        const vid = getActiveQuarkModalVideo();
        if (!vid) return "";
        if (!vid.__shdrVidUid) {
            vid.__shdrVidUid = "v" + ++quarkVidUidSeq;
        }
        const src = String(vid.currentSrc || vid.src || "").slice(0, 96);
        if (src) {
            vid.__shdrLockedKey = "quark::" + vid.__shdrVidUid + "::" + src;
            return vid.__shdrLockedKey;
        }
        const title = extractQuarkVideoTitle(vid);
        if (title && !vid.__shdrLockedKey) {
            vid.__shdrLockedKey = "quark::" + vid.__shdrVidUid + "::" + title;
        }
        return vid.__shdrLockedKey || "quark::" + vid.__shdrVidUid;
    }

    function refreshQuarkState() {
        const vid = getActiveQuarkModalVideo();
        if (!vid) return;

        mediaState.liveWidth = Number(vid.videoWidth) || 0;
        mediaState.liveHeight = Number(vid.videoHeight) || 0;
        mediaState.videoPlaying = isVideoActivelyPlayingOrLoaded(vid);
        mediaState.maxMasterRes = classifyResolutionTier(mediaState.liveWidth, mediaState.liveHeight);

        const title = extractQuarkVideoTitle(vid);
        mediaState.playingQualityLabel = title ? title.slice(0, 48) : "";
        const hdrToken = classifyQuarkHdrToken(title);

        if (title || mediaState.liveWidth > 0) {
            mediaState.metadataReady = true;
            if (hdrToken) {
                mediaState.contentRange = "hdr";
                mediaState.hdrStandard = hdrToken;
                mediaState.masterBadge = "原盘含 " + hdrToken + " 标记";
                mediaState.extraHint =
                    "💡 网盘在线转码常限 SDR，4K HDR 原盘推荐下载至本地 Windows 媒体播放器 / PotPlayer 硬解直通";
            } else {
                mediaState.contentRange = "sdr";
                mediaState.hdrStandard = "";
                mediaState.masterBadge = (mediaState.maxMasterRes || "在线视频") + " SDR";
                mediaState.extraHint = "";
            }
        }

        evaluateAutopilotHdrEnable();
        evaluateSdrWashoutProtection();
        syncHeartbeatLoop();
        renderHud();
    }

    // -------------------------------------------------------------------------
    // Passive Network Observers (`fetch` & `XMLHttpRequest`, Zero Byte Mutation)
    // -------------------------------------------------------------------------
    function shouldObserveNetworkUrl(urlStr) {
        if (!urlStr || typeof urlStr !== "string") return false;
        if (urlStr.startsWith("blob:") || urlStr.startsWith("data:")) return false;

        const qIdx = urlStr.indexOf("?");
        const hIdx = urlStr.indexOf("#");
        let endIdx = urlStr.length;
        if (qIdx !== -1 && qIdx < endIdx) endIdx = qIdx;
        if (hIdx !== -1 && hIdx < endIdx) endIdx = hIdx;
        const pathPart = urlStr.slice(0, endIdx);

        // Hard fast-exit for media segments (`videoplayback`, `.m4s`, `.ts`, `.mp4`, `.m3u8`, `.webm`) & analytics
        if (
            pathPart.indexOf("videoplayback") !== -1 ||
            /\.(?:m4s|ts|mp4|m3u8|webm|aac|mp3|flv)$/i.test(pathPart) ||
            pathPart.indexOf("/log") !== -1 ||
            pathPart.indexOf("ptracking") !== -1 ||
            pathPart.indexOf("stats/") !== -1
        ) {
            return false;
        }

        if (PLATFORM_ID === "youtube") {
            return (
                pathPart.indexOf("/youtubei/v1/player") !== -1 &&
                pathPart.indexOf("/youtubei/v1/player/heartbeat") === -1
            );
        }
        if (PLATFORM_ID === "bilibili") {
            return pathPart.indexOf("/playurl") !== -1 || pathPart.indexOf("getRoomPlayInfo") !== -1;
        }
        if (PLATFORM_ID === "tencent") {
            return pathPart.indexOf("proxyhttp") !== -1 || pathPart.indexOf("getvinfo") !== -1;
        }
        return false;
    }

    function extractBilibiliTargetKeyFromUrl(urlStr) {
        if (!urlStr) return "";
        const qIdx = urlStr.indexOf("?");
        if (qIdx === -1) return "";
        const qs = urlStr.slice(qIdx);
        const bvid = readSearchQueryParam(qs, "bvid");
        if (bvid && /^bv[0-9a-z]+$/i.test(bvid)) {
            const curKey = getBilibiliMediaKey();
            const lowerBv = bvid.toLowerCase();
            if (curKey.startsWith(lowerBv + "_")) return curKey;
            return lowerBv + "_p1";
        }
        const epId = readSearchQueryParam(qs, "ep_id");
        if (epId && /^\d+$/.test(epId)) {
            return "ep" + epId;
        }
        return "";
    }

    function dispatchObservedJson(urlStr, jsonObj) {
        if (!jsonObj || typeof jsonObj !== "object") return;
        if (PLATFORM_ID === "youtube" && urlStr.indexOf("/youtubei/v1/player") !== -1) {
            ingestYoutubePlayerResponse(jsonObj);
        } else if (PLATFORM_ID === "bilibili") {
            ingestBilibiliPlayinfo(jsonObj, extractBilibiliTargetKeyFromUrl(urlStr));
        } else if (PLATFORM_ID === "tencent") {
            ingestTencentNetworkJson(jsonObj);
        }
    }

    function installPassiveNetworkObservers() {
        if (PLATFORM_ID === "quark") return; // Quark adapter uses pure modal DOM + `<video>` inspection

        if (origFetch && !win.fetch.__shdrObserved) {
            const wrappedFetch = function (input, init) {
                const urlStr =
                    typeof input === "string"
                        ? input
                        : input && typeof input.url === "string"
                          ? input.url
                          : "";
                const p =
                    arguments.length <= 1
                        ? origFetch(input)
                        : arguments.length === 2
                          ? origFetch(input, init)
                          : origFetch.apply(win, arguments);
                if (urlStr && shouldObserveNetworkUrl(urlStr) && p && typeof p.then === "function") {
                    p.then((resp) => {
                        try {
                            if (resp && resp.ok && typeof resp.clone === "function") {
                                const ct =
                                    resp.headers && typeof resp.headers.get === "function"
                                        ? String(resp.headers.get("content-type") || "")
                                        : "";
                                if (ct && /^(?:video|audio|image|application\/octet-stream)\b/i.test(ct)) {
                                    return;
                                }
                                resp.clone()
                                    .text()
                                    .then((txt) => {
                                        if (!txt) return;
                                        const parsed = origJsonParse(txt);
                                        dispatchObservedJson(urlStr, parsed);
                                    })
                                    .catch(() => {});
                            }
                        } catch (_) {}
                    }).catch(() => {});
                }
                return p;
            };
            wrappedFetch.__shdrObserved = true;
            try {
                win.fetch = wrappedFetch;
            } catch (_) {}
        }

        const XHR = win.XMLHttpRequest;
        if (XHR && XHR.prototype && !XHR.prototype.__shdrObserved) {
            const origOpen = XHR.prototype.open;
            const origSend = XHR.prototype.send;
            if (typeof origOpen === "function" && typeof origSend === "function") {
                XHR.prototype.open = function (method, url, ...rest) {
                    try {
                        this.__shdrUrl = typeof url === "string" ? url : String(url || "");
                    } catch (_) {}
                    return origOpen.call(this, method, url, ...rest);
                };
                XHR.prototype.send = function (...sargs) {
                    try {
                        const u = this.__shdrUrl || "";
                        if (u && shouldObserveNetworkUrl(u) && typeof this.addEventListener === "function") {
                            this.addEventListener(
                                "load",
                                () => {
                                    try {
                                        let parsed = null;
                                        if (this.responseType === "json" && this.response) {
                                            parsed = this.response;
                                        } else if (
                                            (!this.responseType || this.responseType === "text") &&
                                            typeof this.responseText === "string" &&
                                            this.responseText
                                        ) {
                                            parsed = origJsonParse(this.responseText);
                                        }
                                        if (parsed) dispatchObservedJson(u, parsed);
                                    } catch (_) {}
                                },
                                { once: true }
                            );
                        }
                    } catch (_) {}
                    return origSend.apply(this, sargs);
                };
                XHR.prototype.__shdrObserved = true;
            }
        }
    }

    // -------------------------------------------------------------------------
    // Top-Right Glassmorphism Capsule HUD (`#shdr-assistant-pill`)
    // -------------------------------------------------------------------------
    function getHudMountContainer() {
        const doc = win.document;
        if (!doc) return null;
        try {
            const fsEl = doc.fullscreenElement || doc.webkitFullscreenElement;
            if (
                fsEl &&
                fsEl !== doc.documentElement &&
                String(fsEl.tagName || "").toUpperCase() !== "VIDEO" &&
                typeof fsEl.appendChild === "function"
            ) {
                return fsEl;
            }
        } catch (_) {}
        return doc.body || doc.documentElement || null;
    }

    function ensurePillMounted() {
        const container = getHudMountContainer();
        if (!container) return false;

        if (pillEl) {
            const curParent = pillEl.parentElement || pillEl.parentNode;
            if (curParent !== container || pillEl.isConnected === false) {
                try {
                    container.appendChild(pillEl);
                } catch (_) {}
            }
            return true;
        }

        const doc = win.document;
        if (!doc || typeof doc.createElement !== "function") return false;

        pillEl = doc.createElement("div");
        pillEl.id = "shdr-assistant-pill";
        pillEl.style.cssText =
            "position:fixed;top:14px;right:14px;z-index:2147483646;box-sizing:border-box;" +
            "background:rgba(10,14,18,0.86);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);" +
            'color:#00ff9d;font:600 12.5px/1.45 system-ui,"Microsoft YaHei UI","Segoe UI",sans-serif;' +
            "padding:7px 13px;border:1px solid rgba(0,255,157,0.75);border-radius:8px;" +
            "max-width:min(86vw,540px);text-align:left;letter-spacing:0.2px;" +
            "box-shadow:0 4px 18px rgba(0,0,0,0.55);opacity:1;display:block;" +
            "transition:opacity 0.45s ease,border-color 0.25s ease;user-select:none;";
        pillEl.title = "点击胶囊按钮切换自动 HDR / 详情 · 鼠标移至右上角自动唤醒";

        pillEl.addEventListener("mouseenter", () => {
            hudHovering = true;
            clearHudFadeTimer();
            if (pillEl && hudMode !== "hidden") {
                pillEl.style.opacity = "1";
                pillEl.style.pointerEvents = "auto";
            }
        });
        pillEl.addEventListener("mouseleave", () => {
            hudHovering = false;
            scheduleHudAutoFade();
        });

        pillCompactEl = doc.createElement("div");
        pillCompactEl.id = "shdr-assistant-compact";
        pillCompactEl.style.cssText = "white-space:normal;word-break:break-word;";

        pillHintEl = doc.createElement("div");
        pillHintEl.id = "shdr-assistant-hint";
        pillHintEl.style.cssText =
            "display:none;margin-top:3px;font-size:11px;font-weight:500;color:rgba(255,243,191,0.88);";

        pillFullEl = doc.createElement("div");
        pillFullEl.id = "shdr-assistant-full";
        pillFullEl.style.cssText =
            "display:none;margin-top:6px;padding-top:6px;border-top:1px solid rgba(255,255,255,0.15);" +
            "font:11.5px/1.45 Consolas,Monaco,monospace;color:#e6edf3;white-space:pre-wrap;";

        pillFullTextEl = doc.createElement("div");
        pillFullControlsEl = doc.createElement("div");
        pillFullControlsEl.style.cssText =
            "display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:6px;";

        pillFullHdrBtnEl = doc.createElement("button");
        pillFullHdrBtnEl.type = "button";
        pillFullHdrBtnEl.style.cssText =
            "cursor:pointer;padding:2px 9px;border-radius:4px;" +
            'font:600 11px/1.35 system-ui,"Microsoft YaHei UI",sans-serif;' +
            "border:1px solid rgba(0,255,157,0.6);background:rgba(0,255,157,0.14);color:#d8fff0;";
        pillFullHdrBtnEl.addEventListener("click", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            performHdrSwitch(!isWindowsHdrActive(), "manual");
        });
        pillFullControlsEl.appendChild(pillFullHdrBtnEl);

        if (PLATFORM_ID === "youtube") {
            pillFullAuto4kBtnEl = doc.createElement("button");
            pillFullAuto4kBtnEl.type = "button";
            pillFullAuto4kBtnEl.style.cssText =
                "cursor:pointer;padding:2px 9px;border-radius:4px;" +
                'font:600 11px/1.35 system-ui,"Microsoft YaHei UI",sans-serif;' +
                "border:1px solid rgba(126,232,250,0.6);background:rgba(126,232,250,0.14);color:#d9faff;";
            pillFullAuto4kBtnEl.addEventListener("click", (ev) => {
                ev.preventDefault();
                ev.stopPropagation();
                const next = !isYtAutoMaxEnabled();
                setYtAutoMaxEnabled(next);
                if (next) {
                    const player = getActiveYoutubePlayerElement();
                    tryApplyYoutubeAutoMaxQuality(player, getYoutubeVideoIdFromLocation(), true);
                }
                renderHud();
            });
            pillFullControlsEl.appendChild(pillFullAuto4kBtnEl);
        }

        pillFullEl.appendChild(pillFullTextEl);
        pillFullEl.appendChild(pillFullControlsEl);

        pillActionsEl = doc.createElement("div");
        pillActionsEl.id = "shdr-assistant-actions";
        pillActionsEl.style.cssText =
            "display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:6px;padding-top:5px;" +
            "border-top:1px solid rgba(255,255,255,0.14);";

        pillAutoHdrBtnEl = doc.createElement("button");
        pillAutoHdrBtnEl.id = "shdr-assistant-autopilot-btn";
        pillAutoHdrBtnEl.type = "button";
        pillAutoHdrBtnEl.style.cssText =
            "display:none;cursor:pointer;padding:2px 9px;border-radius:5px;" +
            'font:600 11.5px/1.35 system-ui,"Microsoft YaHei UI",sans-serif;' +
            "border:1px solid rgba(0,255,157,0.55);background:rgba(0,255,157,0.15);color:#d8fff0;";
        pillAutoHdrBtnEl.addEventListener("click", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            toggleAutoEnableHdrPref();
        });
        pillActionsEl.appendChild(pillAutoHdrBtnEl);

        pillActionBtnEl = doc.createElement("button");
        pillActionBtnEl.id = "shdr-assistant-action-btn";
        pillActionBtnEl.type = "button";
        pillActionBtnEl.style.cssText =
            "cursor:pointer;padding:2px 10px;border-radius:5px;" +
            'font:700 11.5px/1.35 system-ui,"Microsoft YaHei UI",sans-serif;' +
            "border:1px solid #ffd166;background:rgba(245,176,65,0.24);color:#fff3bf;";
        pillActionBtnEl.addEventListener("click", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            const hdrDisp = isWindowsHdrActive();
            if (mediaState.contentRange === "hdr" && !hdrDisp) {
                performHdrSwitch(true, "manual");
            } else if (mediaState.contentRange === "sdr" && hdrDisp) {
                performHdrSwitch(false, "manual");
            } else {
                performHdrSwitch(!hdrDisp, "manual");
            }
        });
        pillActionsEl.appendChild(pillActionBtnEl);

        pillDetailsBtnEl = doc.createElement("button");
        pillDetailsBtnEl.id = "shdr-assistant-details-btn";
        pillDetailsBtnEl.type = "button";
        pillDetailsBtnEl.style.cssText =
            "display:inline-block;cursor:pointer;padding:2px 9px;border-radius:5px;" +
            'font:600 11.5px/1.35 system-ui,"Microsoft YaHei UI",sans-serif;' +
            "border:1px solid rgba(255,255,255,0.28);background:rgba(255,255,255,0.10);color:#e9ecef;";
        pillDetailsBtnEl.addEventListener("click", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            hudMode = hudMode === "full" ? "compact" : "full";
            renderHud();
            if (hudMode === "compact") {
                revealHudPill();
            }
        });
        pillActionsEl.appendChild(pillDetailsBtnEl);

        pillEl.appendChild(pillCompactEl);
        pillEl.appendChild(pillHintEl);
        pillEl.appendChild(pillActionsEl);
        pillEl.appendChild(pillFullEl);
        container.appendChild(pillEl);
        return true;
    }

    function unmountPill() {
        clearHudFadeTimer();
        if (pillEl) {
            const parent = pillEl.parentElement || pillEl.parentNode;
            if (parent && typeof parent.removeChild === "function") {
                try {
                    parent.removeChild(pillEl);
                } catch (_) {}
            } else if (typeof pillEl.remove === "function") {
                try {
                    pillEl.remove();
                } catch (_) {}
            }
            try {
                if (pillEl.parentElement === parent) pillEl.parentElement = null;
                if (pillEl.parentNode === parent) pillEl.parentNode = null;
            } catch (_) {}
        }
        hudHovering = false;
        lastHudStateSignature = "";
    }

    function clearHudFadeTimer() {
        if (fadeTimer !== null) {
            win.clearTimeout(fadeTimer);
            fadeTimer = null;
        }
    }

    function computeMismatchKind() {
        if (!mediaState.metadataReady) return "none";
        const hdrDisp = isWindowsHdrActive();
        if (mediaState.contentRange === "hdr" && !hdrDisp && isDisplayHdrSupported()) {
            return "need_hdr";
        }
        if (mediaState.contentRange === "sdr" && hdrDisp && !isCompanionLeaseActive()) {
            return "need_sdr";
        }
        return "none";
    }

    function scheduleHudAutoFade() {
        clearHudFadeTimer();
        if (!pillEl || hudMode !== "compact" || hudHovering || hdrSwitchInFlight || noticeMessage) return;
        const mismatch = computeMismatchKind();
        const delay = mismatch !== "none" ? MISMATCH_FADE_MS : MATCHED_FADE_MS;
        fadeTimer = win.setTimeout(() => {
            fadeTimer = null;
            if (pillEl && hudMode === "compact" && !hudHovering && !hdrSwitchInFlight && !noticeMessage) {
                pillEl.style.opacity = "0";
                pillEl.style.pointerEvents = "none";
            }
        }, delay);
    }

    function revealHudPill() {
        if (!pillEl || hudMode === "hidden") return;
        pillEl.style.display = "block";
        pillEl.style.opacity = "1";
        pillEl.style.pointerEvents = "auto";
        scheduleHudAutoFade();
    }

    function showHudNotice(msg, durationMs) {
        noticeMessage = msg;
        if (noticeTimer !== null) {
            win.clearTimeout(noticeTimer);
            noticeTimer = null;
        }
        renderHud();
        revealHudPill();
        noticeTimer = win.setTimeout(() => {
            noticeTimer = null;
            noticeMessage = "";
            renderHud();
            scheduleHudAutoFade();
        }, durationMs || 5000);
    }

    function buildCompactSummaryText() {
        if (noticeMessage) return noticeMessage;

        const parts = [PLATFORM_LABEL];
        if (mediaState.liveWidth > 0 && mediaState.liveHeight > 0) {
            parts.push(mediaState.liveWidth + "×" + mediaState.liveHeight);
        } else if (mediaState.maxMasterRes) {
            parts.push(mediaState.maxMasterRes);
        }

        parts.push(mediaState.masterBadge || "片源检测中…");
        if (mediaState.audioBadge) {
            parts.push(mediaState.audioBadge);
        }

        const hdrDisp = isWindowsHdrActive();
        if (mediaState.contentRange === "hdr") {
            parts.push(hdrDisp ? "系统 HDR10 已就绪" : "当前桌面为 SDR");
        } else if (mediaState.contentRange === "sdr") {
            if (hdrDisp) {
                parts.push(isCompanionLeaseActive() ? "正在自动切回原生 SDR…" : "当前桌面为 HDR");
            } else {
                parts.push("原生 SDR 已就绪");
            }
        } else {
            parts.push(hdrDisp ? "HDR 桌面" : "SDR 桌面");
        }
        return parts.join(" · ");
    }

    function buildFullDiagnosticsText() {
        const resStr =
            mediaState.liveWidth > 0 && mediaState.liveHeight > 0
                ? mediaState.liveWidth + "×" + mediaState.liveHeight
                : "加载中";
        const masterRes = mediaState.maxMasterRes ? " (最高 " + mediaState.maxMasterRes + ")" : "";
        const codecStr = mediaState.codecLabel || "自动";
        const fpsStr = mediaState.fpsLabel ? " " + mediaState.fpsLabel : "";
        const qStr = mediaState.playingQualityLabel ? " | 档位: " + mediaState.playingQualityLabel : "";
        const audStr = mediaState.audioBadge ? " | 音频: " + mediaState.audioBadge : "";
        const hdrDisp = isWindowsHdrActive();
        const leaseStr = isCompanionLeaseActive()
            ? "已激活 (退出自动回 SDR)"
            : leaseArmed
              ? "本页已武装"
              : "未占用 (手动桌面状态)";
        const compStr = companionOnline ? "在线 (:18924)" : "离线 (浏览器媒体查询回退)";

        return (
            "平台: " +
            PLATFORM_LABEL +
            " (" +
            VERSION +
            ") | 实时画面: " +
            resStr +
            masterRes +
            "\n编码: " +
            codecStr +
            fpsStr +
            " | 母带范围: " +
            mediaState.contentRange.toUpperCase() +
            (mediaState.hdrStandard ? " (" + mediaState.hdrStandard + ")" : "") +
            qStr +
            audStr +
            "\n桌面状态: " +
            (hdrDisp ? "Windows HDR10 开启" : "原生 SDR (BT.709)") +
            " | 租约: " +
            leaseStr +
            "\n守护接口: " +
            compStr
        );
    }

    function renderHud() {
        if (!isPlaybackSessionActive) return;
        if (!ensurePillMounted() || !pillEl) return;

        if (hudMode === "hidden") {
            pillEl.style.display = "none";
            pillEl.style.opacity = "0";
            pillEl.style.pointerEvents = "none";
            return;
        }

        const mismatch = computeMismatchKind();
        const isAmber = Boolean(noticeMessage || mismatch !== "none");
        const accentColor = isAmber ? "#ffb84d" : "#00ff9d";
        const borderColor = isAmber ? "rgba(255,184,77,0.82)" : "rgba(0,255,157,0.72)";

        pillEl.style.display = "block";
        pillEl.style.color = accentColor;
        pillEl.style.borderColor = borderColor;

        pillCompactEl.textContent = buildCompactSummaryText();

        // Optional Quark / offline hint row
        let hintText = "";
        if (mediaState.extraHint && !noticeMessage) {
            hintText = mediaState.extraHint;
        } else if (mismatch !== "none" && !companionOnline && !noticeMessage) {
            hintText =
                mismatch === "need_hdr"
                    ? "💡 按 Win+Alt+B 可开启系统 HDR (启动本地守护进程可解锁网页一键零弹窗切换)"
                    : "💡 当前为 SDR 片源，按 Win+Alt+B 切回原生 SDR 可防止暗部发灰";
        }
        if (hintText) {
            pillHintEl.style.display = "block";
            pillHintEl.textContent = hintText;
        } else {
            pillHintEl.style.display = "none";
        }

        // Mouse-Driven Capsule Action Pills (`🤖 自动 HDR: 开/关`, `⚡ 切 HDR/SDR`, `📊 详情/收起`)
        const showHdrControls = Boolean(companionOnline && isDisplayHdrSupported());
        pillActionsEl.style.display = "flex";
        if (pillAutoHdrBtnEl) {
            if (showHdrControls) {
                const autoOn = isAutoEnableHdrPrefOn();
                pillAutoHdrBtnEl.style.display = "inline-block";
                pillAutoHdrBtnEl.textContent = prefsUpdateInFlight
                    ? "⏳ 保存中…"
                    : autoOn
                      ? "🤖 自动 HDR: 开"
                      : "👆 自动 HDR: 关";
                pillAutoHdrBtnEl.style.border = autoOn
                    ? "1px solid rgba(0,255,157,0.55)"
                    : "1px solid rgba(255,255,255,0.25)";
                pillAutoHdrBtnEl.style.background = autoOn
                    ? "rgba(0,255,157,0.15)"
                    : "rgba(255,255,255,0.08)";
                pillAutoHdrBtnEl.style.color = autoOn ? "#d8fff0" : "#ced4da";
            } else {
                pillAutoHdrBtnEl.style.display = "none";
            }
        }
        if (showHdrControls) {
            pillActionBtnEl.style.display = "inline-block";
            if (hdrSwitchInFlight) {
                pillActionBtnEl.textContent = "⏳ 正在安全切换 HDR/SDR…";
            } else if (mismatch === "need_hdr") {
                pillActionBtnEl.textContent = "⚡ 一键开启系统 HDR (退出自动回 SDR)";
            } else if (mismatch === "need_sdr") {
                pillActionBtnEl.textContent = "⚡ 一键切回原生 SDR (防暗部发灰)";
            } else {
                pillActionBtnEl.textContent = isWindowsHdrActive() ? "⚡ 切 SDR" : "⚡ 切 HDR";
            }
            const hi = mismatch !== "none" || hdrSwitchInFlight;
            pillActionBtnEl.style.border = hi ? "1px solid #ffd166" : "1px solid rgba(255,255,255,0.28)";
            pillActionBtnEl.style.background = hi ? "rgba(245,176,65,0.24)" : "rgba(255,255,255,0.10)";
            pillActionBtnEl.style.color = hi ? "#fff3bf" : "#f1f3f5";
        } else {
            pillActionBtnEl.style.display = "none";
        }
        if (pillDetailsBtnEl) {
            pillDetailsBtnEl.style.display = "inline-block";
            pillDetailsBtnEl.textContent = hudMode === "full" ? "📊 收起" : "📊 详情";
        }

        // Full Diagnostics Panel (`Alt + Q`)
        if (hudMode === "full") {
            pillFullEl.style.display = "block";
            pillFullTextEl.textContent = buildFullDiagnosticsText();
            if (companionOnline && isDisplayHdrSupported()) {
                pillFullHdrBtnEl.style.display = "inline-block";
                pillFullHdrBtnEl.textContent = hdrSwitchInFlight
                    ? "⏳ 切换中…"
                    : isWindowsHdrActive()
                      ? "⚡ 一键切回原生 SDR"
                      : "⚡ 一键开启系统 HDR (含自动回退租约)";
            } else {
                pillFullHdrBtnEl.style.display = "none";
            }
            if (pillFullAuto4kBtnEl) {
                const autoOn = isYtAutoMaxEnabled();
                pillFullAuto4kBtnEl.textContent = "自动最高 4K 画质: " + (autoOn ? "开启" : "关闭");
            }
            clearHudFadeTimer();
            pillEl.style.opacity = "1";
            pillEl.style.pointerEvents = "auto";
        } else {
            pillFullEl.style.display = "none";
        }

        // Wake up HUD pill whenever meaningful state transitions occur (e.g. SDR -> HDR master or desktop HDR toggle)
        const sig = [
            currentMediaKey,
            mediaState.contentRange,
            mediaState.hdrStandard,
            isWindowsHdrActive() ? "HDR" : "SDR",
            mismatch,
            companionOnline ? "1" : "0",
        ].join("|");
        if (sig !== lastHudStateSignature) {
            lastHudStateSignature = sig;
            revealHudPill();
        }
    }

    function cycleHudMode() {
        if (!isPlaybackSessionActive) return;
        if (hudMode === "compact") {
            hudMode = "full";
        } else if (hudMode === "full") {
            hudMode = "hidden";
        } else {
            hudMode = "compact";
        }
        renderHud();
        if (hudMode === "compact") {
            revealHudPill();
        }
    }

    // -------------------------------------------------------------------------
    // Hover-to-Reveal Top-Right Corner & Keyboard Shortcut (`Alt + Q`)
    // -------------------------------------------------------------------------
    function onWindowMouseMove(ev) {
        if (!isPlaybackSessionActive || hudMode === "hidden" || !pillEl || !ev) return;
        const now = nowMs();
        if (now - lastMouseMoveCheckTs < 200) return;
        lastMouseMoveCheckTs = now;
        const vw = Number(win.innerWidth) || 1920;
        const inTopRightZone = ev.clientY >= 0 && ev.clientY <= 160 && vw - ev.clientX <= 440;
        if (inTopRightZone && pillEl.style.opacity === "0") {
            revealHudPill();
        }
    }

    function bindTopRightHoverReveal() {
        if (topRightMouseListenerBound || typeof win.addEventListener !== "function") return;
        win.addEventListener("mousemove", onWindowMouseMove, { passive: true });
        topRightMouseListenerBound = true;
    }

    function unbindTopRightHoverReveal() {
        if (!topRightMouseListenerBound || typeof win.removeEventListener !== "function") return;
        win.removeEventListener("mousemove", onWindowMouseMove);
        topRightMouseListenerBound = false;
    }

    function installKeyboardShortcut() {
        if (typeof win.addEventListener !== "function") return;
        win.addEventListener(
            "keydown",
            (ev) => {
                if (!isPlaybackSessionActive) return;
                if (!ev || !ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
                const keyLow = String(ev.key || "").toLowerCase();
                if (ev.code !== "KeyQ" && keyLow !== "q") return;
                const tgt = ev.target;
                if (tgt) {
                    const tag = String(tgt.tagName || "").toUpperCase();
                    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tgt.isContentEditable) {
                        return;
                    }
                }
                if (typeof ev.preventDefault === "function") ev.preventDefault();
                if (typeof ev.stopPropagation === "function") ev.stopPropagation();
                cycleHudMode();
            },
            true
        );

        const doc = win.document;
        if (doc && typeof doc.addEventListener === "function") {
            const onFullscreenChange = () => {
                if (isPlaybackSessionActive && pillEl) {
                    ensurePillMounted();
                }
            };
            doc.addEventListener("fullscreenchange", onFullscreenChange);
            doc.addEventListener("webkitfullscreenchange", onFullscreenChange);
        }
    }

    // -------------------------------------------------------------------------
    // SPA Lifecycle Coordinator (Zero Timer / Observer Leaks on Non-Video Pages)
    // -------------------------------------------------------------------------
    function isCurrentViewPlaybackActive() {
        if (PLATFORM_ID === "youtube") return isYoutubeActiveView();
        if (PLATFORM_ID === "bilibili") return isBilibiliPlaybackRoute();
        if (PLATFORM_ID === "tencent") return isTencentActiveView();
        if (PLATFORM_ID === "quark") return isQuarkActiveView();
        return false;
    }

    function computeCurrentMediaKey() {
        if (PLATFORM_ID === "youtube") return "yt::" + (getYoutubeVideoIdFromLocation() || String(win.location.pathname));
        if (PLATFORM_ID === "bilibili") return "bili::" + getBilibiliMediaKey();
        if (PLATFORM_ID === "tencent") return "tx::" + getTencentMediaKey();
        if (PLATFORM_ID === "quark") return getQuarkMediaKey();
        return "";
    }

    function runPlatformAdapterTick() {
        if (!isCurrentViewPlaybackActive()) {
            leavePlaybackSession("left_playback_view");
            return;
        }
        const nextKey = computeCurrentMediaKey();
        if (nextKey && currentMediaKey && nextKey !== currentMediaKey) {
            // SPA video-to-video transition (e.g. YouTube /watch?v=A -> /watch?v=B or Bilibili BV1 -> BV2)
            currentMediaKey = nextKey;
            currentMediaKeyEnteredTs = nowMs();
            if (getAutopilotActedKey() && getAutopilotActedKey() !== nextKey) {
                setAutopilotActedKey("");
            }
            if (getManualOverrideKey() && getManualOverrideKey() !== nextKey) {
                setManualOverrideKey("");
            }
            resetMediaState();
            lastHudStateSignature = "";
        } else if (nextKey && !currentMediaKey) {
            currentMediaKey = nextKey;
            currentMediaKeyEnteredTs = nowMs();
            if (getAutopilotActedKey() && getAutopilotActedKey() !== nextKey) {
                setAutopilotActedKey("");
            }
            if (getManualOverrideKey() && getManualOverrideKey() !== nextKey) {
                setManualOverrideKey("");
            }
        }

        if (PLATFORM_ID === "youtube") refreshYoutubeState();
        else if (PLATFORM_ID === "bilibili") refreshBilibiliState();
        else if (PLATFORM_ID === "tencent") refreshTencentState();
        else if (PLATFORM_ID === "quark") refreshQuarkState();
    }

    function enterPlaybackSession() {
        if (isPlaybackSessionActive) {
            runPlatformAdapterTick();
            return;
        }
        isPlaybackSessionActive = true;
        pageUnloadReleaseSent = false;
        currentMediaKey = computeCurrentMediaKey();
        currentMediaKeyEnteredTs = nowMs();
        resetMediaState();
        lastHudStateSignature = "";

        bindTopRightHoverReveal();
        probeCompanionStatus(true);
        runPlatformAdapterTick();

        if (statusPollTimer === null) {
            statusPollTimer = win.setInterval(() => {
                if (win.document && win.document.visibilityState === "hidden") return;
                probeCompanionStatus(false);
            }, STATUS_POLL_INTERVAL_MS);
        }
        if (adapterTickTimer === null) {
            adapterTickTimer = win.setInterval(() => {
                if (win.document && win.document.visibilityState === "hidden") return;
                runPlatformAdapterTick();
            }, ADAPTER_TICK_INTERVAL_MS);
        }
    }

    function leavePlaybackSession(reason) {
        if (!isPlaybackSessionActive) return;
        isPlaybackSessionActive = false;
        reloadingForHdrSwitch = false;
        clearBootProbeTimers();

        if (statusPollTimer !== null) {
            win.clearInterval(statusPollTimer);
            statusPollTimer = null;
        }
        if (adapterTickTimer !== null) {
            win.clearInterval(adapterTickTimer);
            adapterTickTimer = null;
        }
        if (heartbeatTimer !== null) {
            win.clearInterval(heartbeatTimer);
            heartbeatTimer = null;
        }
        if (noticeTimer !== null) {
            win.clearTimeout(noticeTimer);
            noticeTimer = null;
            noticeMessage = "";
        }

        unbindTopRightHoverReveal();
        unmountPill();
        releaseHdrLease(reason || "switched_to_sdr_or_left", false);

        currentMediaKey = "";
        currentMediaKeyEnteredTs = 0;
        setAutopilotActedKey("");
        setManualOverrideKey("");
        resetMediaState();
    }

    let bootProbeTimers = [];

    function clearBootProbeTimers() {
        for (let i = 0; i < bootProbeTimers.length; i++) {
            win.clearTimeout(bootProbeTimers[i]);
        }
        bootProbeTimers = [];
    }

    function isDelayedPlayerRouteCandidate() {
        if (PLATFORM_ID === "youtube") return isYoutubePlaybackRoute();
        if (PLATFORM_ID === "tencent") return getTencentMediaKey() !== "";
        return false;
    }

    function evaluateRouteAndModalLifecycle() {
        if (isCurrentViewPlaybackActive()) {
            clearBootProbeTimers();
            enterPlaybackSession();
        } else {
            leavePlaybackSession("switched_to_sdr_or_left");
            if (isDelayedPlayerRouteCandidate() && bootProbeTimers.length === 0) {
                const delays = [180, 500, 1100, 2200];
                for (let i = 0; i < delays.length; i++) {
                    const tid = win.setTimeout(() => {
                        if (!isPlaybackSessionActive && isCurrentViewPlaybackActive()) {
                            clearBootProbeTimers();
                            enterPlaybackSession();
                        }
                    }, delays[i]);
                    bootProbeTimers.push(tid);
                }
            } else if (!isDelayedPlayerRouteCandidate()) {
                clearBootProbeTimers();
            }
        }
    }

    function scheduleRouteEvaluation(delayMs) {
        if (routeCheckTimer !== null) {
            win.clearTimeout(routeCheckTimer);
        }
        routeCheckTimer = win.setTimeout(() => {
            routeCheckTimer = null;
            evaluateRouteAndModalLifecycle();
        }, delayMs || 60);
    }

    function handleImmediateSpaRouteChange() {
        // Synchronously invalidate stale video metadata or exit session on SPA route transitions
        if (isPlaybackSessionActive) {
            if (!isCurrentViewPlaybackActive()) {
                leavePlaybackSession("switched_to_sdr_or_left");
            } else {
                const nextKey = computeCurrentMediaKey();
                if (nextKey && currentMediaKey && nextKey !== currentMediaKey) {
                    runPlatformAdapterTick();
                }
            }
        }
        scheduleRouteEvaluation(40);
    }

    function installLifecycleHooks() {
        // Hook SPA History navigation (`pushState` / `replaceState` / `popstate` / `hashchange`)
        try {
            if (win.history && !win.history.__shdrPatched) {
                for (const fn of ["pushState", "replaceState"]) {
                    const orig = win.history[fn];
                    if (typeof orig === "function") {
                        win.history[fn] = function (...args) {
                            const ret = orig.apply(this, args);
                            try {
                                handleImmediateSpaRouteChange();
                            } catch (_) {}
                            return ret;
                        };
                    }
                }
                win.history.__shdrPatched = true;
            }
        } catch (_) {}

        if (typeof win.addEventListener === "function") {
            win.addEventListener("popstate", handleImmediateSpaRouteChange);
            win.addEventListener("hashchange", handleImmediateSpaRouteChange);

            if (PLATFORM_ID === "youtube") {
                win.addEventListener("yt-navigate-finish", handleImmediateSpaRouteChange);
                win.addEventListener("yt-player-updated", () => scheduleRouteEvaluation(40));
                win.addEventListener("yt-page-data-updated", () => scheduleRouteEvaluation(40));
            }

            // Release auto-restore HDR lease on tab close / cross-origin navigation (unless reloading for HDR switch)
            const onUnloadRelease = () => {
                if (!reloadingForHdrSwitch && !pageUnloadReleaseSent) {
                    pageUnloadReleaseSent = true;
                    releaseHdrLease("switched_to_sdr_or_left", true);
                }
            };
            win.addEventListener("pagehide", onUnloadRelease);
            win.addEventListener("beforeunload", onUnloadRelease);
            win.addEventListener("pageshow", () => {
                pageUnloadReleaseSent = false;
                reloadingForHdrSwitch = false;
            });

            win.addEventListener("visibilitychange", () => {
                if (win.document && win.document.visibilityState === "visible" && isPlaybackSessionActive) {
                    probeCompanionStatus(true);
                    runPlatformAdapterTick();
                }
            });
        }

        const doc = win.document;
        if (doc && typeof doc.addEventListener === "function") {
            // Event-capturing `loadedmetadata` & `playing` on `<video>` elements catches delayed SPA players
            // (Tencent / Quark modal / YouTube / Bilibili) with zero polling when idle on non-video pages!
            const onMediaEvent = (ev) => {
                const t = ev && ev.target;
                if (t && String(t.tagName || "").toUpperCase() === "VIDEO") {
                    scheduleRouteEvaluation(30);
                }
            };
            doc.addEventListener("loadedmetadata", onMediaEvent, true);
            doc.addEventListener("playing", onMediaEvent, true);
            doc.addEventListener("emptied", onMediaEvent, true);

            // Quark modal close detection via lightweight throttled observer on `pan.quark.cn`
            if (PLATFORM_ID === "quark" && typeof win.MutationObserver === "function") {
                const startQuarkObserver = () => {
                    if (quarkDomObserver || !doc.body) return;
                    quarkDomObserver = new win.MutationObserver(() => {
                        if (doc.visibilityState === "hidden") return;
                        if (quarkDomDebounceTimer !== null) return;
                        quarkDomDebounceTimer = win.setTimeout(() => {
                            quarkDomDebounceTimer = null;
                            evaluateRouteAndModalLifecycle();
                        }, 350);
                    });
                    quarkDomObserver.observe(doc.body, { childList: true, subtree: true });
                };
                if (doc.body) startQuarkObserver();
                else doc.addEventListener("DOMContentLoaded", startQuarkObserver, { once: true });
            }

            if (doc.readyState === "loading") {
                doc.addEventListener("DOMContentLoaded", () => scheduleRouteEvaluation(20), { once: true });
            } else {
                scheduleRouteEvaluation(20);
            }
        }

        // React to live external `Win + Alt + B` / Tray physical HDR toggles via `(dynamic-range: high)` media query change
        try {
            if (win.matchMedia) {
                const mq = win.matchMedia("(dynamic-range: high)");
                if (mq && typeof mq.addEventListener === "function") {
                    mq.addEventListener("change", () => {
                        const from1Click = localHdrOverride !== null && nowMs() <= localHdrOverrideUntil;
                        localHdrOverride = null;
                        if (!from1Click && companionStatus && companionStatus.display) {
                            companionStatus.display.hdr_enabled = isBrowserDynamicRangeHigh();
                        }
                        if (!isPlaybackSessionActive) return;
                        if (
                            !from1Click &&
                            !hdrSwitchInFlight &&
                            !reloadingForHdrSwitch &&
                            (PLATFORM_ID === "youtube" || PLATFORM_ID === "bilibili") &&
                            isAutopilotEligibleView()
                        ) {
                            const key = currentMediaKey || computeCurrentMediaKey();
                            if (key) setManualOverrideKey(key);
                            reloadingForHdrSwitch = true;
                            showHudNotice("✨ 检测到系统 HDR 切换 · 正在自动续播刷新匹配最佳画质流…", 4000);
                            pauseActiveVideosBriefly(120).then(() => {
                                reloadPreservingPlaybackPosition();
                            });
                            return;
                        }
                        probeCompanionStatus(true);
                        renderHud();
                    });
                }
            }
        } catch (_) {}
    }

    // -------------------------------------------------------------------------
    // Bootstrap
    // -------------------------------------------------------------------------
    installPassiveNetworkObservers();
    installKeyboardShortcut();
    installLifecycleHooks();
})();
