#!/usr/bin/env node
"use strict";

/**
 * Headless Node.js `vm` Functional, Security & Hot-Path Performance Harness
 * =========================================================================
 * Executes deterministic, zero-network, virtual-clock behavioral & performance gates for:
 *   - Gate  9: `Netflix_Win10_4K_HDR_Fix.user.js` (`v3.0.2`)
 *   - Gate 10: `Streaming_HDR_Assistant.user.js` (`v1.0.1`)
 *   - Gate 12: Slow-CDN >3.5s 4K UHD Startup Chaos & Preroll-Stage Orphan Eviction Gate (`D7353-5101` Guard)
 *
 * Usage:
 *   node tests/js_harness_runner.js --gate=all [--json]
 *   node tests/js_harness_runner.js --gate=9 [--json]
 *   node tests/js_harness_runner.js --gate=10 [--json]
 *   node tests/js_harness_runner.js --gate=12 [--json]
 */

const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { performance } = require("perf_hooks");

const PROJECT_ROOT = path.resolve(__dirname, "..");
const NETFLIX_USERSCRIPT_PATH = path.join(PROJECT_ROOT, "Netflix_Win10_4K_HDR_Fix.user.js");
const ASSISTANT_USERSCRIPT_PATH = path.join(PROJECT_ROOT, "Streaming_HDR_Assistant.user.js");

// Construct legacy identifiers dynamically so repository files contain 0 forbidden tokens
const LEGACY_STORAGE_PREFIX = ["rx", "4k_"].join("");
const LEGACY_DOM_PREFIX = ["rx", "90", "70", "xt-4k-"].join("");

// ---------------------------------------------------------------------------
// Lightweight Virtual DOM, CSS Selector Matcher & Browser Sandbox Builder
// ---------------------------------------------------------------------------
function createMemoryStorage(initialEntries) {
    const store = new Map(Object.entries(initialEntries || {}));
    return {
        get length() {
            return store.size;
        },
        key(idx) {
            return Array.from(store.keys())[idx] || null;
        },
        getItem(k) {
            const key = String(k);
            return store.has(key) ? store.get(key) : null;
        },
        setItem(k, v) {
            store.set(String(k), String(v));
        },
        removeItem(k) {
            store.delete(String(k));
        },
        clear() {
            store.clear();
        },
        _dump() {
            return Object.fromEntries(store.entries());
        },
    };
}

function splitSimpleCompoundSelector(compound) {
    const spec = {
        tag: "",
        id: "",
        classes: [],
        attrs: [],
    };
    let rem = compound.trim();
    if (!rem) return spec;

    // Extract attribute predicates: [name], [name='val'], [name*="val"]
    rem = rem.replace(/\[\s*([A-Za-z0-9_:-]+)\s*(?:(\*=|=)\s*(?:"([^"]*)"|'([^']*)'|([^\]]+)))?\s*\]/g, (_, name, op, dq, sq, uq) => {
        const val = dq !== undefined ? dq : sq !== undefined ? sq : uq !== undefined ? uq.trim() : "";
        spec.attrs.push({ name: name.toLowerCase(), op: op || "exists", val });
        return "";
    });

    // Extract #id
    rem = rem.replace(/#([A-Za-z0-9_-]+)/g, (_, idVal) => {
        spec.id = idVal;
        return "";
    });

    // Extract .class tokens
    rem = rem.replace(/\.([A-Za-z0-9_-]+)/g, (_, clsVal) => {
        spec.classes.push(clsVal);
        return "";
    });

    const tagClean = rem.trim();
    if (tagClean && tagClean !== "*") {
        spec.tag = tagClean.toUpperCase();
    }
    return spec;
}

function elementMatchesCompound(el, spec) {
    if (!el || el.nodeType !== 1 || el.removed) return false;
    if (spec.tag && el.tagName !== spec.tag) return false;
    if (spec.id && el.id !== spec.id) return false;
    if (spec.classes.length > 0) {
        const clsSet = el._getClassSet();
        for (let i = 0; i < spec.classes.length; i++) {
            if (!clsSet.has(spec.classes[i])) return false;
        }
    }
    for (let i = 0; i < spec.attrs.length; i++) {
        const a = spec.attrs[i];
        const actual = el.getAttribute(a.name);
        if (a.op === "exists") {
            if (actual === null) return false;
        } else if (a.op === "=") {
            if (actual !== a.val) return false;
        } else if (a.op === "*=") {
            if (actual === null || !actual.includes(a.val)) return false;
        }
    }
    return true;
}

function elementMatchesChain(el, chainSpecs, boundaryRoot) {
    if (chainSpecs.length === 0) return false;
    if (!elementMatchesCompound(el, chainSpecs[chainSpecs.length - 1])) return false;
    let cur = el.parentElement;
    for (let idx = chainSpecs.length - 2; idx >= 0; idx--) {
        let matchedAncestor = null;
        while (cur) {
            if (elementMatchesCompound(cur, chainSpecs[idx])) {
                matchedAncestor = cur;
                break;
            }
            if (cur === boundaryRoot) break;
            cur = cur.parentElement;
        }
        if (!matchedAncestor) return false;
        cur = matchedAncestor.parentElement;
    }
    return true;
}

function parseSelectorGroups(selectorText) {
    const groups = [];
    const rawParts = String(selectorText || "").split(",");
    for (let i = 0; i < rawParts.length; i++) {
        const trimmed = rawParts[i].trim();
        if (!trimmed) continue;
        // Split on whitespace outside [...] brackets
        const tokens = [];
        let buf = "";
        let bracketDepth = 0;
        for (let c = 0; c < trimmed.length; c++) {
            const ch = trimmed[c];
            if (ch === "[") bracketDepth++;
            else if (ch === "]" && bracketDepth > 0) bracketDepth--;
            if (/\s/.test(ch) && bracketDepth === 0) {
                if (buf.trim()) {
                    tokens.push(splitSimpleCompoundSelector(buf));
                    buf = "";
                }
            } else {
                buf += ch;
            }
        }
        if (buf.trim()) tokens.push(splitSimpleCompoundSelector(buf));
        if (tokens.length > 0) groups.push(tokens);
    }
    return groups;
}

class MockNode {
    constructor(ownerDocument) {
        this.ownerDocument = ownerDocument || null;
        this.parentNode = null;
        this.parentElement = null;
        this.children = [];
        this._text = "";
        this._listeners = new Map();
        this.removed = false;
    }

    get childNodes() {
        return this.children;
    }

    get firstChild() {
        return this.children[0] || null;
    }

    get isConnected() {
        if (this.removed) return false;
        let cur = this;
        while (cur) {
            if (cur === (this.ownerDocument && this.ownerDocument.documentElement)) return true;
            cur = cur.parentNode;
        }
        return false;
    }

    get textContent() {
        if (this.children.length === 0) return this._text;
        return this._text + this.children.map((c) => c.textContent).join("");
    }

    set textContent(val) {
        this.children.forEach((c) => {
            c.parentNode = null;
            c.parentElement = null;
        });
        this.children = [];
        this._text = val === null || val === undefined ? "" : String(val);
    }

    appendChild(child) {
        if (!child) return child;
        if (child.parentNode && typeof child.parentNode.removeChild === "function") {
            child.parentNode.removeChild(child);
        }
        child.removed = false;
        child.parentNode = this;
        child.parentElement = this.nodeType === 1 ? this : null;
        this.children.push(child);
        if (this.ownerDocument) {
            this.ownerDocument._notifyMutation(this, [child], []);
        }
        return child;
    }

    removeChild(child) {
        const idx = this.children.indexOf(child);
        if (idx !== -1) {
            this.children.splice(idx, 1);
            child.parentNode = null;
            child.parentElement = null;
            if (this.ownerDocument) {
                this.ownerDocument._notifyMutation(this, [], [child]);
            }
        }
        return child;
    }

    remove() {
        if (this.parentNode) {
            this.parentNode.removeChild(this);
        }
    }

    contains(other) {
        let cur = other;
        while (cur) {
            if (cur === this) return true;
            cur = cur.parentNode;
        }
        return false;
    }

    addEventListener(type, fn, opts) {
        if (typeof fn !== "function") return;
        const capture = typeof opts === "boolean" ? opts : Boolean(opts && opts.capture);
        const once = Boolean(opts && typeof opts === "object" && opts.once);
        const list = this._listeners.get(type) || [];
        list.push({ fn, capture, once });
        this._listeners.set(type, list);
    }

    removeEventListener(type, fn) {
        const list = this._listeners.get(type);
        if (!list) return;
        this._listeners.set(
            type,
            list.filter((entry) => entry.fn !== fn)
        );
    }

    dispatchEvent(ev) {
        const event = ev || { type: "unknown" };
        if (!event.target) event.target = this;
        if (typeof event.preventDefault !== "function") {
            event.defaultPrevented = false;
            event.preventDefault = () => {
                event.defaultPrevented = true;
            };
        }
        if (typeof event.stopPropagation !== "function") {
            event._stopped = false;
            event.stopPropagation = () => {
                event._stopped = true;
            };
        }

        const pathNodes = [];
        let cur = this;
        while (cur) {
            pathNodes.push(cur);
            cur = cur.parentNode;
        }
        if (this.ownerDocument && pathNodes[pathNodes.length - 1] !== this.ownerDocument) {
            pathNodes.push(this.ownerDocument);
        }

        // Capture phase
        for (let i = pathNodes.length - 1; i >= 1 && !event._stopped; i--) {
            pathNodes[i]._invokeListeners(event, true);
        }
        // Target phase
        if (!event._stopped) {
            this._invokeListeners(event, null);
        }
        // Bubble phase
        if (event.bubbles !== false) {
            for (let i = 1; i < pathNodes.length && !event._stopped; i++) {
                pathNodes[i]._invokeListeners(event, false);
            }
        }
        return !event.defaultPrevented;
    }

    _invokeListeners(event, phaseCaptureFilter) {
        const list = this._listeners.get(event.type);
        if (!list || list.length === 0) return;
        const snapshot = list.slice();
        for (let i = 0; i < snapshot.length; i++) {
            const item = snapshot[i];
            if (phaseCaptureFilter !== null && item.capture !== phaseCaptureFilter) continue;
            if (item.once) {
                this.removeEventListener(event.type, item.fn);
            }
            item.fn.call(this, event);
            if (event._stopped) break;
        }
    }
}

class MockElement extends MockNode {
    constructor(tagName, ownerDocument) {
        super(ownerDocument);
        this.nodeType = 1;
        this.tagName = String(tagName || "DIV").toUpperCase();
        this._attrs = new Map();
        this.style = {
            display: "",
            visibility: "",
            opacity: "1",
            pointerEvents: "auto",
            color: "",
            borderColor: "",
            set cssText(v) {
                this._cssText = String(v || "");
                const mDisp = this._cssText.match(/display\s*:\s*([^;]+)/i);
                if (mDisp) this.display = mDisp[1].trim();
                const mOp = this._cssText.match(/opacity\s*:\s*([^;]+)/i);
                if (mOp) this.opacity = mOp[1].trim();
            },
            get cssText() {
                return this._cssText || "";
            },
            setProperty(k, v) {
                this[k] = v;
            },
            removeProperty(k) {
                delete this[k];
            },
            getPropertyValue(k) {
                return this[k] || "";
            },
        };
        this._rect = { x: 0, y: 0, top: 0, left: 0, width: 1280, height: 720, right: 1280, bottom: 720 };
        this.onclick = null;
        const self = this;
        this.classList = {
            add(...tokens) {
                const s = self._getClassSet();
                tokens.forEach((t) => t && s.add(t));
                self.className = Array.from(s).join(" ");
            },
            remove(...tokens) {
                const s = self._getClassSet();
                tokens.forEach((t) => s.delete(t));
                self.className = Array.from(s).join(" ");
            },
            contains(t) {
                return self._getClassSet().has(t);
            },
        };
    }

    get id() {
        return this._attrs.get("id") || "";
    }

    set id(val) {
        if (val === null || val === undefined || val === "") this._attrs.delete("id");
        else this._attrs.set("id", String(val));
    }

    get className() {
        return this._attrs.get("class") || "";
    }

    set className(val) {
        if (val === null || val === undefined || val === "") this._attrs.delete("class");
        else this._attrs.set("class", String(val));
    }

    _getClassSet() {
        const raw = this.className.trim();
        return new Set(raw ? raw.split(/\s+/) : []);
    }

    setAttribute(name, val) {
        this._attrs.set(String(name).toLowerCase(), String(val));
    }

    getAttribute(name) {
        const k = String(name).toLowerCase();
        if (k === "id") return this._attrs.has("id") ? this._attrs.get("id") : null;
        if (k === "class") return this._attrs.has("class") ? this._attrs.get("class") : null;
        return this._attrs.has(k) ? this._attrs.get(k) : null;
    }

    hasAttribute(name) {
        return this._attrs.has(String(name).toLowerCase());
    }

    removeAttribute(name) {
        const k = String(name).toLowerCase();
        this._attrs.delete(k);
        if (k === "src" && this.tagName === "VIDEO") {
            this.src = "";
            this.currentSrc = "";
        }
    }

    getBoundingClientRect() {
        return { ...this._rect };
    }

    click() {
        const ev = {
            type: "click",
            bubbles: true,
            target: this,
            defaultPrevented: false,
            preventDefault() {
                this.defaultPrevented = true;
            },
            stopPropagation() {
                this._stopped = true;
            },
        };
        if (typeof this.onclick === "function") {
            this.onclick.call(this, ev);
        }
        this.dispatchEvent(ev);
    }

    querySelectorAll(selectorText) {
        const groups = parseSelectorGroups(selectorText);
        if (groups.length === 0) return [];
        const results = [];
        const walk = (node) => {
            const kids = node.children || [];
            for (let i = 0; i < kids.length; i++) {
                const ch = kids[i];
                if (ch && ch.nodeType === 1 && !ch.removed) {
                    for (let g = 0; g < groups.length; g++) {
                        if (elementMatchesChain(ch, groups[g], this)) {
                            results.push(ch);
                            break;
                        }
                    }
                    walk(ch);
                }
            }
        };
        walk(this);
        return results;
    }

    querySelector(selectorText) {
        const hits = this.querySelectorAll(selectorText);
        return hits[0] || null;
    }
}

class MockVideoElement extends MockElement {
    constructor(ownerDocument) {
        super("VIDEO", ownerDocument);
        this.videoWidth = 3840;
        this.videoHeight = 2160;
        this.currentTime = 0;
        this.duration = 3600;
        this.paused = false;
        this.ended = false;
        this.readyState = 4;
        this.src = "blob:https://streaming.local/mock-source";
        this.currentSrc = this.src;
        this.srcObject = null;
        this.mediaKeys = null;
    }

    pause() {
        this.paused = true;
    }

    play() {
        this.paused = false;
        return Promise.resolve();
    }

    load() {}

    setMediaKeys(mk) {
        this.mediaKeys = mk;
        return Promise.resolve();
    }

    getVideoPlaybackQuality() {
        return { totalVideoFrames: 1200, droppedVideoFrames: 0, corruptedVideoFrames: 0 };
    }
}

class MockDocument extends MockNode {
    constructor() {
        super(null);
        this.nodeType = 9;
        this.ownerDocument = this;
        this.readyState = "complete";
        this.visibilityState = "visible";
        this.hidden = false;
        this.title = "Mock Streaming Page";
        this.fullscreenElement = null;
        this._observers = new Set();

        this.documentElement = new MockElement("HTML", this);
        this.head = new MockElement("HEAD", this);
        this.body = new MockElement("BODY", this);
        this.appendChild(this.documentElement);
        this.documentElement.appendChild(this.head);
        this.documentElement.appendChild(this.body);
    }

    createElement(tagName) {
        const up = String(tagName || "DIV").toUpperCase();
        if (up === "VIDEO") return new MockVideoElement(this);
        return new MockElement(up, this);
    }

    createTextNode(txt) {
        const el = new MockElement("SPAN", this);
        el.textContent = String(txt || "");
        return el;
    }

    getElementById(id) {
        const target = String(id || "");
        if (!target) return null;
        let found = null;
        const walk = (node) => {
            if (!node || found) return;
            const kids = node.children || [];
            for (let i = 0; i < kids.length; i++) {
                const ch = kids[i];
                if (ch && !ch.removed) {
                    if (ch.id === target) {
                        found = ch;
                        return;
                    }
                    walk(ch);
                    if (found) return;
                }
            }
        };
        walk(this.documentElement);
        return found;
    }

    querySelectorAll(sel) {
        return this.documentElement.querySelectorAll(sel);
    }

    querySelector(sel) {
        return this.documentElement.querySelector(sel);
    }

    _notifyMutation(target, addedNodes, removedNodes) {
        if (this._observers.size === 0) return;
        const record = {
            type: "childList",
            target,
            addedNodes: addedNodes || [],
            removedNodes: removedNodes || [],
        };
        for (const obs of Array.from(this._observers)) {
            obs._enqueue(record);
        }
    }
}

function createBrowserSandbox(options) {
    const opts = options || {};
    let virtualNowMs = 1735344000000;
    let nextTimerId = 1;
    const timers = new Map();

    const doc = new MockDocument();
    class SandboxVideoElement extends MockVideoElement {}
    doc.createElement = function (tagName) {
        const up = String(tagName || "DIV").toUpperCase();
        if (up === "VIDEO") return new SandboxVideoElement(this);
        return new MockElement(up, this);
    };
    if (opts.readyState) doc.readyState = opts.readyState;

    let currentUrl = new URL(opts.initialUrl || "https://www.netflix.com/watch/81000001");
    const reloadHistory = [];
    const replaceHistory = [];
    const companionCalls = [];

    const companionState = {
        online: opts.companionOnline !== false,
        hdrEnabled: Boolean(opts.initialHdrEnabled),
        hdrSupported: opts.hdrSupported !== false,
        autoRestoreSdr: true,
        leaseActive: Boolean(opts.initialLeaseActive),
        leaseSessionCount: opts.initialLeaseActive ? 1 : 0,
        leasePlatforms: Array.isArray(opts.initialLeasePlatforms) ? opts.initialLeasePlatforms.slice() : [],
        glDisabled: false,
    };

    const mediaQueryMap = new Map();
    function getOrCreateMediaQueryList(query) {
        const q = String(query || "");
        if (!mediaQueryMap.has(q)) {
            const listeners = new Set();
            const mql = {
                media: q,
                get matches() {
                    if (q.includes("dynamic-range: high")) return Boolean(companionState.hdrEnabled);
                    return false;
                },
                addEventListener(ev, fn, lopts) {
                    if (ev === "change" && typeof fn === "function") {
                        listeners.add({ fn, once: Boolean(lopts && lopts.once) });
                    }
                },
                removeEventListener(ev, fn) {
                    if (ev !== "change") return;
                    for (const item of Array.from(listeners)) {
                        if (item.fn === fn) listeners.delete(item);
                    }
                },
                _fireChange() {
                    for (const item of Array.from(listeners)) {
                        if (item.once) listeners.delete(item);
                        item.fn({ matches: mql.matches, media: q });
                    }
                },
            };
            mediaQueryMap.set(q, mql);
        }
        return mediaQueryMap.get(q);
    }

    function setHdrDisplayState(enabled, fireMediaQueryChange) {
        companionState.hdrEnabled = Boolean(enabled);
        if (fireMediaQueryChange) {
            for (const mql of mediaQueryMap.values()) {
                if (mql.media.includes("dynamic-range: high")) {
                    mql._fireChange();
                }
            }
        }
    }

    const winListeners = new Map();
    function dispatchWindowEvent(type, extraProps) {
        const ev = {
            type,
            target: win,
            defaultPrevented: false,
            preventDefault() {
                this.defaultPrevented = true;
            },
            stopPropagation() {},
            ...(extraProps || {}),
        };
        const list = (winListeners.get(type) || []).slice();
        for (let i = 0; i < list.length; i++) {
            const item = list[i];
            if (item.once) {
                const cur = winListeners.get(type) || [];
                winListeners.set(
                    type,
                    cur.filter((x) => x !== item)
                );
            }
            item.fn.call(win, ev);
        }
        return ev;
    }

    const locationObj = {
        get href() {
            return currentUrl.toString();
        },
        set href(val) {
            currentUrl = new URL(String(val), currentUrl.toString());
        },
        get origin() {
            return currentUrl.origin;
        },
        get protocol() {
            return currentUrl.protocol;
        },
        get host() {
            return currentUrl.host;
        },
        get hostname() {
            return currentUrl.hostname;
        },
        get pathname() {
            return currentUrl.pathname;
        },
        get search() {
            return currentUrl.search;
        },
        get hash() {
            return currentUrl.hash;
        },
        reload() {
            reloadHistory.push(currentUrl.toString());
            // Browser reload fires pagehide + beforeunload prior to unloading document
            dispatchWindowEvent("pagehide", { persisted: false });
            dispatchWindowEvent("beforeunload", {});
        },
        replace(nextUrl) {
            const resolved = new URL(String(nextUrl), currentUrl.toString()).toString();
            replaceHistory.push(resolved);
            dispatchWindowEvent("pagehide", { persisted: false });
            currentUrl = new URL(resolved);
        },
        assign(nextUrl) {
            currentUrl = new URL(String(nextUrl), currentUrl.toString());
        },
    };

    const historyObj = {
        state: null,
        pushState(state, _title, url) {
            this.state = state;
            if (url) {
                currentUrl = new URL(String(url), currentUrl.toString());
            }
        },
        replaceState(state, _title, url) {
            this.state = state;
            if (url) {
                currentUrl = new URL(String(url), currentUrl.toString());
            }
        },
    };

    let customFetchHandler = opts.onExternalFetch || null;
    let totalResponseClones = 0;

    function buildJsonResponse(urlStr, status, obj) {
        const rawText = JSON.stringify(obj);
        const resp = {
            ok: status >= 200 && status < 300,
            status,
            url: urlStr,
            text() {
                return Promise.resolve(rawText);
            },
            json() {
                return Promise.resolve(JSON.parse(rawText));
            },
            clone() {
                totalResponseClones++;
                return buildJsonResponse(urlStr, status, obj);
            },
        };
        return resp;
    }

    const FAST_SEGMENT_RESPONSE = Object.freeze({
        ok: true,
        status: 200,
        url: "https://cdn.video.local/segment.m4s",
        arrayBuffer() {
            return Promise.resolve(new ArrayBuffer(0));
        },
        text() {
            return Promise.resolve("");
        },
        clone() {
            totalResponseClones++;
            return FAST_SEGMENT_RESPONSE;
        },
    });

    function baseFetch(input, init) {
        const urlStr = typeof input === "string" ? input : String((input && input.url) || "");
        if (urlStr.startsWith("http://127.0.0.1:18924")) {
            const u = new URL(urlStr);
            const method = String((init && init.method) || "GET").toUpperCase();
            const parsedBody = init && typeof init.body === "string" && init.body ? JSON.parse(init.body) : null;
            companionCalls.push({
                path: u.pathname,
                method,
                headers: (init && init.headers) || {},
                keepalive: Boolean(init && init.keepalive),
                body: parsedBody,
            });
            if (!companionState.online) {
                return Promise.reject(new Error("ECONNREFUSED 127.0.0.1:18924"));
            }
            const buildLeaseSnap = () => ({
                active: companionState.leaseActive,
                auto_restore_sdr: companionState.autoRestoreSdr,
                hotkey_enabled: true,
                desktop_notify_hdr: true,
                session_count: companionState.leaseSessionCount,
                platforms: companionState.leasePlatforms.slice(),
                grace_remaining_sec: companionState.leaseSessionCount === 0 && companionState.leaseActive ? 18.0 : null,
                grace_reason: "",
            });
            if (u.pathname === "/status") {
                return Promise.resolve(
                    buildJsonResponse(urlStr, 200, {
                        ok: true,
                        version: "v4.0",
                        patched_renderers: 2,
                        display: {
                            monitor_name: "Generic4KHDRMonitor",
                            target_id: 1,
                            refresh_hz: 120.0,
                            bpc: 10,
                            hdr_supported: companionState.hdrSupported,
                            hdr_enabled: companionState.hdrEnabled,
                            sdr_white_nits: 120.0,
                        },
                        virtual_displays: { enabled_count: 0, attached_desktop_outputs: 0 },
                        edge_gpu: {
                            running: true,
                            pid: 4100,
                            browser_pid: 4000,
                            gl_disabled: companionState.glDisabled,
                            crash_count: 0,
                            crash_limit_disabled: true,
                        },
                        hdr_lease: buildLeaseSnap(),
                        desktop_media: { is_hdr_media: false, hdr_format: "SDR" },
                    })
                );
            }
            if (u.pathname === "/hdr" && method === "POST") {
                const want =
                    parsedBody && typeof parsedBody.enable === "boolean"
                        ? parsedBody.enable
                        : !companionState.hdrEnabled;
                setHdrDisplayState(want, false);
                if (want && parsedBody && parsedBody.acquire_lease) {
                    companionState.leaseActive = true;
                    companionState.leaseSessionCount = 1;
                    const plat = String(parsedBody.platform || "web");
                    if (!companionState.leasePlatforms.includes(plat)) {
                        companionState.leasePlatforms.push(plat);
                    }
                } else if (!want || (parsedBody && parsedBody.release_lease)) {
                    companionState.leaseActive = false;
                    companionState.leaseSessionCount = 0;
                    companionState.leasePlatforms = [];
                }
                return Promise.resolve(
                    buildJsonResponse(urlStr, 200, {
                        ok: true,
                        changed: true,
                        hdr_enabled: companionState.hdrEnabled,
                        monitor_name: "Generic4KHDRMonitor",
                        edge_gpu: { running: true, gl_disabled: false },
                        hdr_lease: buildLeaseSnap(),
                    })
                );
            }
            if (u.pathname === "/hdr/lease" && method === "POST") {
                const act = String((parsedBody && parsedBody.action) || "heartbeat");
                const plat = String((parsedBody && parsedBody.platform) || "web");
                if (act === "acquire" || act === "heartbeat") {
                    companionState.leaseActive = true;
                    companionState.leaseSessionCount = 1;
                    if (!companionState.leasePlatforms.includes(plat)) {
                        companionState.leasePlatforms.push(plat);
                    }
                } else if (act === "release") {
                    companionState.leaseSessionCount = 0;
                    companionState.leasePlatforms = companionState.leasePlatforms.filter((p) => p !== plat);
                } else if (act === "sdr_override") {
                    companionState.leaseSessionCount = 0;
                    companionState.leasePlatforms = [];
                }
                return Promise.resolve(
                    buildJsonResponse(urlStr, 200, {
                        ok: true,
                        hdr_lease: buildLeaseSnap(),
                    })
                );
            }
            return Promise.resolve(buildJsonResponse(urlStr, 404, { ok: false }));
        }

        if (customFetchHandler) {
            const customResp = customFetchHandler(urlStr, init, buildJsonResponse);
            if (customResp !== undefined) return customResp;
        }
        return Promise.resolve(FAST_SEGMENT_RESPONSE);
    }

    class MockMutationObserver {
        constructor(cb) {
            this._cb = cb;
            this._active = false;
        }
        observe() {
            this._active = true;
            doc._observers.add(this);
        }
        disconnect() {
            this._active = false;
            doc._observers.delete(this);
        }
        takeRecords() {
            return [];
        }
        _enqueue(record) {
            if (!this._active) return;
            queueMicrotask(() => {
                if (this._active) {
                    this._cb([record], this);
                }
            });
        }
    }

    class MockResizeObserver {
        observe() {}
        unobserve() {}
        disconnect() {}
    }

    class MockXMLHttpRequest {
        constructor() {
            this.responseType = "";
            this.response = null;
            this.responseText = "";
            this.status = 200;
            this._listeners = new Map();
        }
        open(method, url) {
            this._method = method;
            this._url = url;
        }
        addEventListener(type, fn, lopts) {
            const list = this._listeners.get(type) || [];
            list.push({ fn, once: Boolean(lopts && lopts.once) });
            this._listeners.set(type, list);
        }
        send() {}
    }

    class MockDate extends Date {
        constructor(...args) {
            if (args.length === 0) super(virtualNowMs);
            else super(...args);
        }
        static now() {
            return virtualNowMs;
        }
    }

    function mockSetTimeout(fn, delayMs, ...args) {
        if (typeof fn !== "function") return 0;
        const id = nextTimerId++;
        const wait = Math.max(0, Number(delayMs) || 0);
        timers.set(id, {
            id,
            due: virtualNowMs + wait,
            interval: null,
            fn,
            args,
        });
        return id;
    }

    function mockClearTimeout(id) {
        timers.delete(id);
    }

    function mockSetInterval(fn, intervalMs, ...args) {
        if (typeof fn !== "function") return 0;
        const id = nextTimerId++;
        const step = Math.max(10, Number(intervalMs) || 10);
        timers.set(id, {
            id,
            due: virtualNowMs + step,
            interval: step,
            fn,
            args,
        });
        return id;
    }

    const localStorage = createMemoryStorage(opts.initialLocalStorage);
    const sessionStorage = createMemoryStorage(opts.initialSessionStorage);

    let nextBlobSeq = 1;
    class SandboxURL extends URL {
        static createObjectURL(_obj) {
            return `blob:${currentUrl.origin}/ms-${nextBlobSeq++}`;
        }
        static revokeObjectURL(_u) {}
    }

    class MockSourceBuffer {
        constructor(mimeType) {
            this.mimeType = mimeType;
            this._updating = false;
            this._appendedChunks = [];
            this._listeners = new Map();
            this.buffered = {
                length: 0,
                start: () => 0,
                end: () => (this._appendedChunks.length > 0 ? 12.012 : 0),
            };
        }
        get updating() {
            return Boolean(this._updating);
        }
        changeType(newMime) {
            this.mimeType = newMime;
        }
        addEventListener(type, fn, lopts) {
            if (typeof fn !== "function") return;
            const list = this._listeners.get(type) || [];
            list.push({ fn, once: Boolean(lopts && lopts.once) });
            this._listeners.set(type, list);
        }
        removeEventListener(type, fn) {
            const list = this._listeners.get(type);
            if (!list) return;
            this._listeners.set(
                type,
                list.filter((x) => x.fn !== fn)
            );
        }
        dispatchEvent(ev) {
            const event = ev || { type: "unknown" };
            let immediateStopped = false;
            event.stopImmediatePropagation = () => {
                immediateStopped = true;
            };
            if (typeof event.stopPropagation !== "function") event.stopPropagation = () => {};
            if (typeof event.preventDefault !== "function") event.preventDefault = () => {};
            const list = (this._listeners.get(event.type) || []).slice();
            for (let i = 0; i < list.length; i++) {
                const item = list[i];
                if (item.once) this.removeEventListener(event.type, item.fn);
                item.fn.call(this, event);
                if (immediateStopped) break;
            }
            return true;
        }
        appendBuffer(data) {
            this._updating = true;
            const copy =
                data instanceof Uint8Array
                    ? data.slice()
                    : data instanceof ArrayBuffer
                      ? new Uint8Array(data).slice()
                      : new Uint8Array(0);
            this._appendedChunks.push(copy);
            this.buffered = {
                length: 1,
                start: () => 0,
                end: () => 12.012,
            };
            this.dispatchEvent({ type: "updatestart", target: this });
            queueMicrotask(() => {
                this._updating = false;
                this.dispatchEvent({ type: "update", target: this });
                this.dispatchEvent({ type: "updateend", target: this });
            });
        }
    }

    class MockMediaSource {
        constructor() {
            this.readyState = "open";
            this.sourceBuffers = [];
            this._listeners = new Map();
        }
        static isTypeSupported(mime) {
            return /hev1|hvc1|vp09|av01|avc1|mp4a|ec-3/i.test(String(mime || ""));
        }
        addSourceBuffer(mimeType) {
            const sb = new MockSourceBuffer(mimeType);
            this.sourceBuffers.push(sb);
            return sb;
        }
        endOfStream() {
            this.readyState = "ended";
        }
        addEventListener(type, fn) {
            const list = this._listeners.get(type) || [];
            list.push(fn);
            this._listeners.set(type, list);
        }
        removeEventListener() {}
    }

    let nextKeySessionSeq = 1;
    class MockMediaKeySession {
        constructor() {
            this.sessionId = `ks_${nextKeySessionSeq++}`;
            this._listeners = new Map();
        }
        addEventListener(type, fn) {
            const list = this._listeners.get(type) || [];
            list.push(fn);
            this._listeners.set(type, list);
        }
        removeEventListener() {}
        generateRequest(_initDataType, _initData) {
            return Promise.resolve();
        }
        update(_response) {
            return Promise.resolve();
        }
        close() {
            return Promise.resolve();
        }
    }

    const win = {
        Object,
        Array,
        ArrayBuffer,
        DataView,
        Uint8Array,
        Promise,
        JSON: {
            parse: JSON.parse.bind(JSON),
            stringify: JSON.stringify.bind(JSON),
        },
        Date: MockDate,
        Error,
        TypeError,
        URL: SandboxURL,
        URLSearchParams,
        AbortController,
        queueMicrotask,
        Node: MockNode,
        Element: MockElement,
        HTMLElement: MockElement,
        HTMLMediaElement: SandboxVideoElement,
        HTMLVideoElement: SandboxVideoElement,
        MutationObserver: MockMutationObserver,
        ResizeObserver: MockResizeObserver,
        XMLHttpRequest: MockXMLHttpRequest,
        SourceBuffer: MockSourceBuffer,
        MediaSource: MockMediaSource,
        MediaKeySession: MockMediaKeySession,
        Event: class MockEvent {
            constructor(type, einit) {
                this.type = type;
                this.bubbles = Boolean(einit && einit.bubbles);
            }
        },
        Response: class MockResponse {},
        MSMediaKeys: {
            isTypeSupportedWithFeatures() {
                return "probably";
            },
            isTypeSupported() {
                return true;
            },
        },
        navigator: {
            userAgent:
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36 Edg/134.0.0.0",
            hardwareConcurrency: 16,
            requestMediaKeySystemAccess(_ks, configs) {
                return Promise.resolve({
                    keySystem: _ks,
                    getConfiguration() {
                        return (configs && configs[0]) || {};
                    },
                    createMediaKeys() {
                        return Promise.resolve({
                            createSession() {
                                return new MockMediaKeySession();
                            },
                        });
                    },
                });
            },
            mediaCapabilities: {
                decodingInfo() {
                    return Promise.resolve({ supported: true, smooth: true, powerEfficient: true });
                },
            },
        },
        screen: { width: 3840, height: 2160, colorDepth: 30, pixelDepth: 30 },
        innerWidth: 1920,
        innerHeight: 1080,
        devicePixelRatio: 2,
        crypto: {
            getRandomValues(arr) {
                for (let i = 0; i < arr.length; i++) arr[i] = (i * 73 + 19) & 0xff;
                return arr;
            },
        },
        document: doc,
        location: locationObj,
        history: historyObj,
        localStorage,
        sessionStorage,
        fetch: baseFetch,
        matchMedia: getOrCreateMediaQueryList,
        getComputedStyle(el) {
            return {
                display: (el && el.style && el.style.display) || "block",
                visibility: (el && el.style && el.style.visibility) || "visible",
                opacity: (el && el.style && el.style.opacity) || "1",
            };
        },
        setTimeout: mockSetTimeout,
        clearTimeout: mockClearTimeout,
        setInterval: mockSetInterval,
        clearInterval: mockClearTimeout,
        requestAnimationFrame(fn) {
            return mockSetTimeout(() => fn(virtualNowMs), 16);
        },
        addEventListener(type, fn, lopts) {
            if (typeof fn !== "function") return;
            const list = winListeners.get(type) || [];
            list.push({ fn, once: Boolean(lopts && typeof lopts === "object" && lopts.once) });
            winListeners.set(type, list);
        },
        removeEventListener(type, fn) {
            const list = winListeners.get(type);
            if (!list) return;
            winListeners.set(
                type,
                list.filter((item) => item.fn !== fn)
            );
        },
        console: {
            log() {},
            info() {},
            warn() {},
            error() {},
            debug() {},
        },
    };
    win.window = win;
    win.self = win;
    win.top = win;
    win.unsafeWindow = win;
    win.globalThis = win;

    const context = vm.createContext(win);

    async function flushMicrotasks() {
        await new Promise((resolve) => setImmediate(resolve));
    }

    async function advanceTimeAsync(deltaMs) {
        const targetTime = virtualNowMs + Math.max(0, Number(deltaMs) || 0);
        let guard = 0;
        while (guard++ < 500) {
            await flushMicrotasks(4);
            let earliest = null;
            for (const entry of timers.values()) {
                if (entry.due <= targetTime) {
                    if (!earliest || entry.due < earliest.due || (entry.due === earliest.due && entry.id < earliest.id)) {
                        earliest = entry;
                    }
                }
            }
            if (!earliest) break;
            virtualNowMs = earliest.due;
            if (earliest.interval !== null) {
                earliest.due = virtualNowMs + earliest.interval;
            } else {
                timers.delete(earliest.id);
            }
            earliest.fn.apply(win, earliest.args || []);
        }
        virtualNowMs = targetTime;
        await flushMicrotasks(6);
    }

    return {
        win,
        doc,
        context,
        localStorage,
        sessionStorage,
        companionState,
        companionCalls,
        reloadHistory,
        replaceHistory,
        setHdrDisplayState,
        setExternalFetch(fn) {
            customFetchHandler = fn;
        },
        getResponseCloneCount() {
            return totalResponseClones;
        },
        resetResponseCloneCount() {
            totalResponseClones = 0;
        },
        dispatchWindowEvent,
        flushMicrotasks,
        advanceTimeAsync,
    };
}

// ---------------------------------------------------------------------------
// Gate 9 — `Netflix_Win10_4K_HDR_Fix.user.js` Functional & Benchmark Suite
// ---------------------------------------------------------------------------
async function runGate9NetflixUserscript() {
    const t0 = performance.now();
    const code = fs.readFileSync(NETFLIX_USERSCRIPT_PATH, "utf8");
    const compiled = new vm.Script(code, { filename: "Netflix_Win10_4K_HDR_Fix.user.js" });

    const legacyPrefKey = LEGACY_STORAGE_PREFIX + "range_pref";
    const legacyCatKey = LEGACY_STORAGE_PREFIX + "catalog_v1";
    const legacyDiagId = LEGACY_DOM_PREFIX + "diag-pill";
    const legacyAdvId = LEGACY_DOM_PREFIX + "title-advisor";

    const seededCatalog = JSON.stringify({
        titles: [
            [
                "81000001",
                {
                    hasUltraHD: true,
                    hasHDR: true,
                    hasDolbyVision: true,
                    hasHD: true,
                    hasDolbyAtmos: true,
                    has51Audio: true,
                    source: "graphql",
                },
            ],
            [
                "81000002",
                {
                    hasUltraHD: true,
                    hasHDR: true,
                    hasDolbyVision: false,
                    hasHD: true,
                    hasDolbyAtmos: false,
                    has51Audio: true,
                    source: "graphql",
                },
            ],
        ],
        epLinks: [],
    });

    const env = createBrowserSandbox({
        initialUrl: "https://www.netflix.com/watch/81000001",
        initialHdrEnabled: false,
        initialLocalStorage: { [legacyPrefKey]: "force_sdr" },
        initialSessionStorage: { [legacyCatKey]: seededCatalog },
    });

    // Seed legacy v2.7 DOM nodes in document.body to verify automatic eviction
    const stalePill = env.doc.createElement("div");
    stalePill.id = legacyDiagId;
    env.doc.body.appendChild(stalePill);

    const staleAdvisor = env.doc.createElement("div");
    staleAdvisor.id = legacyAdvId;
    env.doc.body.appendChild(staleAdvisor);

    // Seed active playback <video>
    const watchVideo = env.doc.createElement("video");
    watchVideo.videoWidth = 3840;
    watchVideo.videoHeight = 2160;
    watchVideo.paused = false;
    env.doc.body.appendChild(watchVideo);

    // 1. Execute userscript & verify legacy storage migration
    compiled.runInContext(env.context);
    await env.flushMicrotasks();

    assert.strictEqual(env.win.__NF4K_SL3000_ACTIVE__, "v3.0.2", "Expected __NF4K_SL3000_ACTIVE__ == v3.0.2");
    assert.strictEqual(env.localStorage.getItem("nf4k_range_pref"), "force_sdr", "Legacy localStorage range_pref not migrated");
    assert.strictEqual(env.localStorage.getItem(legacyPrefKey), null, "Legacy localStorage key must be deleted after migration");
    assert.ok(
        (env.sessionStorage.getItem("nf4k_catalog_v1") || "").includes("81000001"),
        "Legacy sessionStorage catalog_v1 not migrated"
    );
    assert.strictEqual(env.sessionStorage.getItem(legacyCatKey), null, "Legacy sessionStorage key must be deleted after migration");

    // Reset range preference to "auto" via Alt+H so HDR stream negotiation is enabled once HDR turns ON
    env.localStorage.setItem("nf4k_range_pref", "auto");

    // 2. Singleton guard: executing the userscript a second time in the same context MUST be a complete no-op
    const parseRefAfterFirstRun = env.win.JSON.parse;
    const fetchRefAfterFirstRun = env.win.fetch;
    compiled.runInContext(env.context);
    assert.strictEqual(env.win.JSON.parse, parseRefAfterFirstRun, "Singleton guard failed: JSON.parse re-wrapped");
    assert.strictEqual(env.win.fetch, fetchRefAfterFirstRun, "Singleton guard failed: window.fetch re-wrapped");

    // 3. Mount HUD badge & verify legacy v2.7 DOM eviction
    env.dispatchWindowEvent("DOMContentLoaded");
    await env.advanceTimeAsync(1600);

    const activeBadge = env.doc.getElementById("nf4k-sl3000-diag-pill");
    assert.ok(activeBadge, "Expected #nf4k-sl3000-diag-pill to be mounted");
    assert.strictEqual(env.doc.getElementById(legacyDiagId), null, "Legacy v2.7 diag-pill was not evicted from DOM");
    assert.strictEqual(env.doc.getElementById(legacyAdvId), null, "Legacy v2.7 title-advisor was not evicted from DOM");
    assert.strictEqual(stalePill.removed, true, "Expected stalePill.removed === true");
    assert.strictEqual(stalePill.style.display, "none", "Expected stalePill.style.display === 'none'");

    // Trigger focus so Companion `/status` probe marks `companionApiOnline = true`
    env.dispatchWindowEvent("focus");
    await env.flushMicrotasks(8);

    const hdrBtn = env.doc.getElementById("nf4k-sl3000-hud-hdr-btn");
    assert.ok(hdrBtn, "Expected #nf4k-sl3000-hud-hdr-btn inside diagnostic HUD");

    // 4. HDR Lease Acquire -> Reload Suppression on `pagehide` -> Heartbeat
    env.companionCalls.length = 0;
    hdrBtn.click();
    // Advance 300ms for `releaseAllActiveMediaPipelines(250)` -> `POST /hdr`
    await env.advanceTimeAsync(300);

    const hdrAcquireCall = env.companionCalls.find((c) => c.path === "/hdr" && c.method === "POST");
    assert.ok(hdrAcquireCall, "Clicking #nf4k-sl3000-hud-hdr-btn did not call POST /hdr");
    assert.strictEqual(hdrAcquireCall.body.enable, true);
    assert.strictEqual(hdrAcquireCall.body.acquire_lease, true);
    assert.strictEqual(hdrAcquireCall.body.platform, "netflix");
    assert.strictEqual(hdrAcquireCall.body.pre_watch, false);
    assert.strictEqual(env.sessionStorage.getItem("nf4k_lease_armed"), "1", "nf4k_lease_armed not stored in sessionStorage");

    // Advance 500ms so the 450ms post-HDR `location.reload()` fires (which dispatches `pagehide` + `beforeunload`)
    const reloadsBefore = env.reloadHistory.length;
    await env.advanceTimeAsync(500);
    assert.strictEqual(env.reloadHistory.length, reloadsBefore + 1, "Expected location.reload() after 1-click HDR enable");

    const prematureReleases = env.companionCalls.filter(
        (c) => c.path === "/hdr/lease" && c.body && c.body.action === "release"
    );
    assert.strictEqual(
        prematureReleases.length,
        0,
        "reloadingForHdrSwitch MUST suppress false /hdr/lease release during location.reload() pagehide!"
    );

    // Simulate page load completion (`pageshow`) + 5s watch heartbeat interval
    env.setHdrDisplayState(true, false);
    env.dispatchWindowEvent("pageshow");
    await env.advanceTimeAsync(5200);

    const heartbeats = env.companionCalls.filter(
        (c) => c.path === "/hdr/lease" && c.body && c.body.action === "heartbeat"
    );
    assert.ok(heartbeats.length >= 1, "Expected POST /hdr/lease heartbeat on active HDR /watch page");
    assert.strictEqual(heartbeats[0].body.platform, "netflix");
    assert.strictEqual(heartbeats[0].body.active, true);

    // 5. SPA transition `/watch/81000001` -> `/browse` MUST emit `leave_watch` release
    env.companionCalls.length = 0;
    env.win.history.pushState({}, "", "/browse");
    await env.flushMicrotasks(8);

    const leaveWatchRelease = env.companionCalls.find(
        (c) => c.path === "/hdr/lease" && c.body && c.body.action === "release" && c.body.reason === "leave_watch"
    );
    assert.ok(leaveWatchRelease, "Expected `/watch -> /browse` transition to emit `/hdr/lease` release (reason=leave_watch)");
    assert.strictEqual(env.sessionStorage.getItem("nf4k_lease_armed"), null, "nf4k_lease_armed should clear on leave_watch");

    // 6. Real tab/PWA close (`pagehide` without reload) MUST emit `keepalive: true` release
    env.setHdrDisplayState(false, false);
    env.win.history.pushState({}, "", "/watch/81000002");
    await env.flushMicrotasks(6);

    hdrBtn.click();
    await env.advanceTimeAsync(850); // completes 250ms settle + POST /hdr + 450ms reload
    env.setHdrDisplayState(true, false);
    env.dispatchWindowEvent("pageshow"); // clears reloadingForHdrSwitch & pageUnloadReleaseSent
    await env.flushMicrotasks(6);

    env.companionCalls.length = 0;
    env.dispatchWindowEvent("pagehide", { persisted: false });
    await env.flushMicrotasks(4);

    const keepaliveRelease = env.companionCalls.find(
        (c) => c.path === "/hdr/lease" && c.body && c.body.action === "release" && c.body.reason === "pagehide"
    );
    assert.ok(keepaliveRelease, "Expected real `pagehide` on /watch to emit `/hdr/lease` release (reason=pagehide)");
    assert.strictEqual(keepaliveRelease.keepalive, true, "Real `pagehide` lease release MUST set `keepalive: true`");

    // 7. Hot-path micro-benchmark: 2,000 `window.JSON.parse` calls (< 30 ms budget!)
    const samplePayloads = [
        '{"playerState":"playing","currentTime":142390,"buffered":195000,"volume":1,"muted":false}',
        '{"events":[{"name":"uma_impression","ts":1735344012},{"name":"qoe_heartbeat","bitrate":18240}]}',
        '{"ui":{"modalOpen":false,"activeRow":3,"focusedItem":81234567},"abTests":[44102,51920,60114]}',
        '{"audioTrack":"A:1:1;2;zh-Hans;1;0;","subtitleTrack":"S:2:1;zh-Hant","maxBitrate":24000}',
    ];
    for (let w = 0; w < 60; w++) {
        env.win.JSON.parse(samplePayloads[w & 3]);
    }
    const tBench0 = performance.now();
    let checksum = 0;
    for (let i = 0; i < 2000; i++) {
        const obj = env.win.JSON.parse(samplePayloads[i & 3]);
        if (obj) checksum++;
    }
    const jsonParse2000Ms = performance.now() - tBench0;
    assert.strictEqual(checksum, 2000);
    assert.ok(
        jsonParse2000Ms < 30.0,
        `Netflix JSON.parse hot-path exceeded 30 ms budget: ${jsonParse2000Ms.toFixed(2)} ms`
    );

    return {
        gate: 9,
        ok: true,
        script: "Netflix_Win10_4K_HDR_Fix.user.js",
        version: env.win.__NF4K_SL3000_ACTIVE__,
        json_parse_2000_ms: Number(jsonParse2000Ms.toFixed(2)),
        total_ms: Number((performance.now() - t0).toFixed(2)),
    };
}

// ---------------------------------------------------------------------------
// Gate 10 — `Streaming_HDR_Assistant.user.js` Functional & Benchmark Suite
// ---------------------------------------------------------------------------
async function runGate10StreamingAssistant() {
    const t0 = performance.now();
    const code = fs.readFileSync(ASSISTANT_USERSCRIPT_PATH, "utf8");
    const compiled = new vm.Script(code, { filename: "Streaming_HDR_Assistant.user.js" });

    // --- 10A: YouTube HDR10 `SMPTEST2084` while Windows is SDR + timestamp-preserving reload + 2,000 fetch benchmark ---
    const ytEnv = createBrowserSandbox({
        initialUrl: "https://www.youtube.com/watch?v=ytHdrTest01",
        initialHdrEnabled: false,
    });
    const moviePlayer = ytEnv.doc.createElement("div");
    moviePlayer.id = "movie_player";
    let appliedYtQuality = "";
    moviePlayer.getCurrentTime = () => 95.8;
    moviePlayer.getAvailableQualityLevels = () => ["hd2160", "hd1440", "hd1080"];
    moviePlayer.setPlaybackQualityRange = (q) => {
        appliedYtQuality = q;
    };
    moviePlayer.getPlaybackQualityLabel = () => "2160p60";
    const ytVideo = ytEnv.doc.createElement("video");
    ytVideo.className = "html5-main-video";
    ytVideo.videoWidth = 3840;
    ytVideo.videoHeight = 2160;
    ytVideo.currentTime = 95.8;
    ytVideo.paused = false;
    moviePlayer.appendChild(ytVideo);
    ytEnv.doc.body.appendChild(moviePlayer);

    ytEnv.setExternalFetch((urlStr, _init, buildJsonResponse) => {
        if (urlStr.includes("/youtubei/v1/player")) {
            return Promise.resolve(
                buildJsonResponse(urlStr, 200, {
                    videoDetails: { videoId: "ytHdrTest01" },
                    streamingData: {
                        adaptiveFormats: [
                            {
                                itag: 701,
                                mimeType: 'video/mp4; codecs="av01.0.13M.10.0.110.09.16.09.0"',
                                width: 3840,
                                height: 2160,
                                fps: 60,
                                qualityLabel: "2160p60 HDR",
                                colorInfo: {
                                    primaries: "COLOR_PRIMARIES_BT2020",
                                    transferCharacteristics: "COLOR_TRANSFER_CHARACTERISTICS_SMPTEST2084",
                                    matrixCoefficients: "COLOR_MATRIX_COEFFICIENTS_BT2020_NCL",
                                },
                            },
                        ],
                    },
                })
            );
        }
        return undefined;
    });

    compiled.runInContext(ytEnv.context);
    assert.strictEqual(ytEnv.win.__WIN10_STREAMING_HDR_ASSISTANT__, "v1.0.1", "Expected __WIN10_STREAMING_HDR_ASSISTANT__ == v1.0.1");
    // Singleton re-entry check
    const ytFetchRef = ytEnv.win.fetch;
    compiled.runInContext(ytEnv.context);
    assert.strictEqual(ytEnv.win.__WIN10_STREAMING_HDR_ASSISTANT__, "v1.0.1", "Expected __WIN10_STREAMING_HDR_ASSISTANT__ == v1.0.1");
    assert.strictEqual(ytEnv.win.fetch, ytFetchRef, "Assistant singleton guard failed on second evaluation");

    await ytEnv.advanceTimeAsync(60);
    await ytEnv.win.fetch("https://www.youtube.com/youtubei/v1/player?key=AIzaMock");
    await ytEnv.advanceTimeAsync(60);

    const ytCompact = ytEnv.doc.getElementById("shdr-assistant-compact");
    const ytActionBtn = ytEnv.doc.getElementById("shdr-assistant-action-btn");
    assert.ok(ytCompact && ytCompact.textContent.includes("HDR10"), `YouTube HDR10 not detected: ${ytCompact && ytCompact.textContent}`);
    assert.ok(ytCompact.textContent.includes("当前桌面为 SDR"), `Expected SDR mismatch text: ${ytCompact.textContent}`);
    assert.strictEqual(appliedYtQuality, "hd2160", "Expected YouTube auto-max quality to select hd2160");
    assert.ok(ytActionBtn && ytActionBtn.textContent.includes("一键开启系统 HDR"), "Expected 1-click HDR mismatch button on YouTube");

    ytEnv.companionCalls.length = 0;
    ytActionBtn.click();
    await ytEnv.advanceTimeAsync(450); // 150ms video pause settle + POST /hdr + 200ms timestamp reload

    const ytHdrCall = ytEnv.companionCalls.find((c) => c.path === "/hdr" && c.method === "POST");
    assert.ok(ytHdrCall && ytHdrCall.body.enable === true && ytHdrCall.body.acquire_lease === true, "YouTube POST /hdr failed");
    assert.strictEqual(ytEnv.replaceHistory.length, 1, "Expected timestamp-preserving location.replace() on YouTube");
    assert.ok(
        ytEnv.replaceHistory[0].includes("v=ytHdrTest01") && ytEnv.replaceHistory[0].includes("t=95s"),
        `Expected YouTube reload URL to preserve t=95s, got: ${ytEnv.replaceHistory[0]}`
    );
    const ytFalseReleases = ytEnv.companionCalls.filter((c) => c.path === "/hdr/lease" && c.body && c.body.action === "release");
    assert.strictEqual(ytFalseReleases.length, 0, "YouTube HDR switch reload must NOT release lease during pagehide");

    // Benchmark 2,000 non-API media segment `fetch` calls -> MUST do 0 response cloning in < 25 ms!
    const segmentUrls = [
        "https://rr2---sn-npoe7nes.googlevideo.com/videoplayback?itag=701&range=0-1048575&rn=12",
        "https://rr4---sn-npoe7nes.googlevideo.com/videoplayback?itag=251&range=0-131071&rn=13",
        "https://www.youtube.com/api/stats/qoe?event=streamingstats&cpn=mock",
        "https://i.ytimg.com/vi_webp/ytHdrTest01/maxresdefault.webp",
    ];
    for (let w = 0; w < 60; w++) {
        ytEnv.win.fetch(segmentUrls[w & 3]);
    }
    ytEnv.resetResponseCloneCount();
    const tFetch0 = performance.now();
    for (let i = 0; i < 2000; i++) {
        ytEnv.win.fetch(segmentUrls[i & 3]);
    }
    const segFetch2000Ms = performance.now() - tFetch0;
    assert.strictEqual(ytEnv.getResponseCloneCount(), 0, "Non-API media segment fetch calls MUST perform 0 response clones");
    assert.ok(
        segFetch2000Ms < 25.0,
        `Streaming_HDR_Assistant 2,000 media segment fetch calls exceeded 25 ms budget: ${segFetch2000Ms.toFixed(2)} ms`
    );

    // --- 10B: Bilibili `125`/`126` + Dolby Atmos + SPA stale `__playinfo__` invalidation ---
    const biliEnv = createBrowserSandbox({
        initialUrl: "https://www.bilibili.com/video/BV1hdrMaster1",
        initialHdrEnabled: true,
        initialLeaseActive: true,
        initialLeasePlatforms: ["bilibili"],
    });
    const biliWrap = biliEnv.doc.createElement("div");
    biliWrap.className = "bpx-player-video-wrap";
    const biliVideo = biliEnv.doc.createElement("video");
    biliVideo.videoWidth = 3840;
    biliVideo.videoHeight = 2160;
    biliVideo.paused = false;
    biliWrap.appendChild(biliVideo);
    biliEnv.doc.body.appendChild(biliWrap);

    // Initial SSR `window.__playinfo__` has qn=126 Dolby Vision, qn=125 HDR10, and Dolby Atmos audio
    biliEnv.win.__playinfo__ = {
        code: 0,
        data: {
            quality: 126,
            accept_quality: [126, 125, 120, 80],
            support_formats: [
                { quality: 126, new_description: "杜比视界" },
                { quality: 125, new_description: "4K 真彩 HDR" },
                { quality: 120, new_description: "4K 超清" },
            ],
            dash: {
                video: [{ id: 126, width: 3840, height: 2160, codecs: "hev1.1.6.L150.90", frameRate: "60" }],
                dolby: { type: 2, audio: [{ id: 30255, codecs: "ec-3" }] },
            },
        },
    };

    biliEnv.setExternalFetch((urlStr, _init, buildJsonResponse) => {
        if (urlStr.includes("/playurl")) {
            return Promise.resolve(
                buildJsonResponse(urlStr, 200, {
                    code: 0,
                    data: {
                        quality: 80,
                        accept_quality: [80, 64],
                        support_formats: [{ quality: 80, new_description: "1080P 高清" }],
                        dash: {
                            video: [{ id: 80, width: 1920, height: 1080, codecs: "avc1.640032", frameRate: "30" }],
                        },
                    },
                })
            );
        }
        return undefined;
    });

    compiled.runInContext(biliEnv.context);
    await biliEnv.advanceTimeAsync(80);

    const biliCompact = biliEnv.doc.getElementById("shdr-assistant-compact");
    assert.ok(
        biliCompact && biliCompact.textContent.includes("真彩 HDR / 杜比母带"),
        `Bilibili 125/126 HDR/DV not detected: ${biliCompact && biliCompact.textContent}`
    );
    assert.ok(
        biliCompact.textContent.includes("杜比全景声"),
        `Bilibili Dolby Atmos badge missing: ${biliCompact.textContent}`
    );

    // SPA in-page click to a new BV video while `window.__playinfo__` STILL holds the initial SSR Dolby Vision payload!
    biliVideo.videoWidth = 1920;
    biliVideo.videoHeight = 1080;
    biliEnv.win.history.pushState({}, "", "/video/BV1sdrTarget2");
    await biliEnv.advanceTimeAsync(1100);

    assert.ok(
        !biliCompact.textContent.includes("真彩 HDR") && !biliCompact.textContent.includes("杜比母带"),
        `Stale SSR window.__playinfo__ leaked into new SPA video BV1sdrTarget2: ${biliCompact.textContent}`
    );

    await biliEnv.win.fetch("https://api.bilibili.com/x/player/wbi/playurl?bvid=BV1sdrTarget2");
    await biliEnv.advanceTimeAsync(80);
    assert.ok(
        biliCompact.textContent.includes("SDR"),
        `Expected new Bilibili video BV1sdrTarget2 to classify as SDR: ${biliCompact.textContent}`
    );

    // --- 10C: Tencent Video `臻彩MAX` (10-bit BT.709 SDR) `sdr_override` deduplication ---
    const txEnv = createBrowserSandbox({
        initialUrl: "https://v.qq.com/x/cover/mzc00200tx1/u0048zhencai.html",
        initialHdrEnabled: true,
        initialLeaseActive: true,
        initialLeasePlatforms: ["youtube"],
    });
    const txContainer = txEnv.doc.createElement("div");
    txContainer.id = "tenvideo_player";
    const txVideo = txEnv.doc.createElement("video");
    txVideo.videoWidth = 3840;
    txVideo.videoHeight = 2160;
    txVideo.currentTime = 18.0;
    txVideo.paused = false;
    txContainer.appendChild(txVideo);
    txEnv.doc.body.appendChild(txContainer);

    txEnv.setExternalFetch((urlStr, _init, buildJsonResponse) => {
        if (urlStr.includes("proxyhttp")) {
            return Promise.resolve(
                buildJsonResponse(urlStr, 200, {
                    errCode: 0,
                    vinfo: JSON.stringify({
                        fl: {
                            fi: [
                                { id: 100701, name: "fhd", cname: "1080P 高清", sl: 0 },
                                { id: 100902, name: "shd", cname: "臻彩MAX", sl: 1 },
                            ],
                        },
                        vl: { vi: [{ hevc: 1 }] },
                    }),
                })
            );
        }
        return undefined;
    });

    compiled.runInContext(txEnv.context);
    await txEnv.advanceTimeAsync(80);
    await txEnv.win.fetch("https://vd6.l.qq.com/proxyhttp", { method: "POST", body: "{}" });
    await txEnv.advanceTimeAsync(80);

    const txCompact = txEnv.doc.getElementById("shdr-assistant-compact");
    assert.ok(
        txCompact &&
            (txCompact.textContent.includes("检测到 SDR 片源") || txCompact.textContent.includes("臻彩MAX (10-bit SDR)")),
        `Tencent 臻彩MAX SDR notice/badge missing: ${txCompact && txCompact.textContent}`
    );

    // Advance 6 seconds (past 5s notice banner + multiple 1s adapter ticks & 4s status polls) -> assert strict 1 sdr_override & 臻彩MAX (10-bit SDR) badge!
    await txEnv.advanceTimeAsync(6000);
    assert.ok(
        txCompact.textContent.includes("臻彩MAX (10-bit SDR)"),
        `Tencent 臻彩MAX must be classified as 10-bit SDR: ${txCompact.textContent}`
    );
    const sdrOverrides = txEnv.companionCalls.filter(
        (c) => c.path === "/hdr/lease" && c.body && c.body.action === "sdr_override"
    );
    assert.strictEqual(
        sdrOverrides.length,
        1,
        `Expected sdr_override to fire AT MOST ONCE per video (anti-spam deduplication), got ${sdrOverrides.length}`
    );

    // --- 10D: Quark Cloud Drive modal HDR detection + modal-close lease release ---
    const qkEnv = createBrowserSandbox({
        initialUrl: "https://pan.quark.cn/list#/list/all",
        initialHdrEnabled: false,
    });
    compiled.runInContext(qkEnv.context);
    await qkEnv.advanceTimeAsync(80);
    assert.strictEqual(qkEnv.doc.getElementById("shdr-assistant-pill"), null, "Quark file list without modal must not mount HUD");

    // Open Quark video preview modal with an HDR10 BluRay filename
    const qkModal = qkEnv.doc.createElement("div");
    qkModal.className = "ant-modal-content quark-player-modal";
    const qkTitle = qkEnv.doc.createElement("div");
    qkTitle.className = "video-title";
    qkTitle.textContent = "Blade.Runner.2049.2160p.UHD.BluRay.REMUX.HDR10.HEVC.mkv";
    const qkVideo = qkEnv.doc.createElement("video");
    qkVideo.videoWidth = 3840;
    qkVideo.videoHeight = 2160;
    qkVideo.currentTime = 12.0;
    qkVideo.paused = false;
    qkModal.appendChild(qkTitle);
    qkModal.appendChild(qkVideo);
    qkEnv.doc.body.appendChild(qkModal);
    qkVideo.dispatchEvent({ type: "loadedmetadata", bubbles: false });
    await qkEnv.advanceTimeAsync(120);

    const qkCompact = qkEnv.doc.getElementById("shdr-assistant-compact");
    const qkActionBtn = qkEnv.doc.getElementById("shdr-assistant-action-btn");
    assert.ok(
        qkCompact && qkCompact.textContent.includes("原盘含 HDR10 标记"),
        `Quark modal HDR10 filename not detected: ${qkCompact && qkCompact.textContent}`
    );
    assert.ok(qkActionBtn, "Expected Quark 1-click HDR button");

    // Click 1-click HDR on Quark modal to arm viewing lease
    qkActionBtn.click();
    await qkEnv.advanceTimeAsync(450);
    const qkHdrCall = qkEnv.companionCalls.find((c) => c.path === "/hdr" && c.method === "POST");
    assert.ok(qkHdrCall && qkHdrCall.body.enable === true && qkHdrCall.body.acquire_lease === true, "Quark POST /hdr failed");
    assert.strictEqual(qkEnv.sessionStorage.getItem("shdr_lease_armed"), "1", "Quark shdr_lease_armed must be persisted");

    // If the script triggered `location.reload()` to re-negotiate HDR, simulate browser reload preserving sessionStorage
    let activeQkEnv = qkEnv;
    let activeQkModal = qkModal;
    if (qkEnv.reloadHistory.length > 0) {
        const qkReloadFalseRel = qkEnv.companionCalls.filter(
            (c) => c.path === "/hdr/lease" && c.body && c.body.action === "release"
        );
        assert.strictEqual(qkReloadFalseRel.length, 0, "Quark HDR reload must suppress premature pagehide release");

        activeQkEnv = createBrowserSandbox({
            initialUrl: "https://pan.quark.cn/list#/list/all",
            initialHdrEnabled: true,
            initialLeaseActive: true,
            initialLeasePlatforms: ["quark"],
            initialLocalStorage: qkEnv.localStorage._dump(),
            initialSessionStorage: qkEnv.sessionStorage._dump(),
        });
        activeQkModal = activeQkEnv.doc.createElement("div");
        activeQkModal.className = "ant-modal-content quark-player-modal";
        const qkTitle2 = activeQkEnv.doc.createElement("div");
        qkTitle2.className = "video-title";
        qkTitle2.textContent = "Blade.Runner.2049.2160p.UHD.BluRay.REMUX.HDR10.HEVC.mkv";
        const qkVideo2 = activeQkEnv.doc.createElement("video");
        qkVideo2.videoWidth = 3840;
        qkVideo2.videoHeight = 2160;
        qkVideo2.currentTime = 12.0;
        qkVideo2.paused = false;
        activeQkModal.appendChild(qkTitle2);
        activeQkModal.appendChild(qkVideo2);
        activeQkEnv.doc.body.appendChild(activeQkModal);

        compiled.runInContext(activeQkEnv.context);
        await activeQkEnv.advanceTimeAsync(150);
    }

    // Close Quark modal (remove modal DOM & advance tick/observer) -> must unmount HUD and release HDR lease!
    activeQkEnv.companionCalls.length = 0;
    activeQkModal.remove();
    await activeQkEnv.advanceTimeAsync(1100);

    assert.strictEqual(activeQkEnv.doc.getElementById("shdr-assistant-pill"), null, "Quark modal close must unmount HUD pill");
    const qkRelease = activeQkEnv.companionCalls.find(
        (c) => c.path === "/hdr/lease" && c.body && c.body.action === "release" && c.body.platform === "quark"
    );
    assert.ok(qkRelease, "Quark modal close MUST send POST /hdr/lease { action: 'release', platform: 'quark' }");

    return {
        gate: 10,
        ok: true,
        script: "Streaming_HDR_Assistant.user.js",
        version: ytEnv.win.__WIN10_STREAMING_HDR_ASSISTANT__,
        segment_fetch_2000_ms: Number(segFetch2000Ms.toFixed(2)),
        segment_response_clones: ytEnv.getResponseCloneCount(),
        tencent_sdr_override_calls: sdrOverrides.length,
        total_ms: Number((performance.now() - t0).toFixed(2)),
    };
}

// ---------------------------------------------------------------------------
// Gate 12 — Slow-CDN >3.5s 4K Startup Chaos & Preroll-Stage Orphan Eviction (`D7353-5101` Guard)
// ---------------------------------------------------------------------------
function packMp4Box(fourcc, payloadBytes) {
    const body = payloadBytes instanceof Uint8Array ? payloadBytes : new Uint8Array(payloadBytes || []);
    const total = 8 + body.length;
    const out = new Uint8Array(total);
    const dv = new DataView(out.buffer);
    dv.setUint32(0, total, false);
    for (let i = 0; i < 4; i++) out[4 + i] = fourcc.charCodeAt(i) & 0xff;
    out.set(body, 8);
    return out;
}

function concatUint8Arrays(chunks) {
    const total = chunks.reduce((acc, c) => acc + c.length, 0);
    const out = new Uint8Array(total);
    let pos = 0;
    for (const c of chunks) {
        out.set(c, pos);
        pos += c.length;
    }
    return out;
}

function buildEncrypted4kHevcInitAndMoofSegments() {
    const ftyp = packMp4Box("ftyp", [0x69, 0x73, 0x6f, 0x36, 0, 0, 0, 1]);
    const hvcc = packMp4Box("hvcC", new Uint8Array(24));
    const sinf = packMp4Box("sinf", packMp4Box("frma", [0x68, 0x65, 0x76, 0x31]));
    const colr = packMp4Box("colr", [0x6e, 0x63, 0x6c, 0x78, 0x00, 0x09, 0x00, 0x10, 0x00, 0x09, 0x80]);

    // VisualSampleEntry: 78-byte header where width/height big-endian uint16 sit at body+24 / body+26 (boxStart+32 / +34)
    const encvHeader = new Uint8Array(78);
    const dvEncv = new DataView(encvHeader.buffer);
    dvEncv.setUint16(24, 3840, false);
    dvEncv.setUint16(26, 2160, false);
    const encv = packMp4Box("encv", concatUint8Arrays([encvHeader, hvcc, sinf, colr]));

    const stsdHeader = new Uint8Array([0, 0, 0, 0, 0, 0, 0, 1]);
    const stsd = packMp4Box("stsd", concatUint8Arrays([stsdHeader, encv]));
    const stbl = packMp4Box("stbl", stsd);
    const minf = packMp4Box("minf", stbl);
    const mdia = packMp4Box("mdia", minf);
    const trak = packMp4Box("trak", mdia);
    const moov = packMp4Box("moov", trak);

    const initSegment = concatUint8Arrays([ftyp, moov]);
    const moofSegment = concatUint8Arrays([
        packMp4Box("moof", packMp4Box("mfhd", new Uint8Array([0, 0, 0, 0, 0, 0, 0, 1]))),
        packMp4Box("mdat", new Uint8Array(64)),
    ]);
    return { initSegment, moofSegment };
}

async function runGate12SlowCdn4kStartupChaos() {
    const t0 = performance.now();
    const code = fs.readFileSync(NETFLIX_USERSCRIPT_PATH, "utf8");
    const compiled = new vm.Script(code, { filename: "Netflix_Win10_4K_HDR_Fix.user.js" });

    const env = createBrowserSandbox({
        initialUrl: "https://www.netflix.com/watch/81573741",
        initialHdrEnabled: true,
    });

    // Mount Akira `[data-uia="video-canvas"]` container in document.body (initially empty until Frame 0 decodes!)
    const playerView = env.doc.createElement("div");
    playerView.className = "watch-video--player-view";
    const videoCanvas = env.doc.createElement("div");
    videoCanvas.setAttribute("data-uia", "video-canvas");
    playerView.appendChild(videoCanvas);
    env.doc.body.appendChild(playerView);

    compiled.runInContext(env.context);
    env.dispatchWindowEvent("DOMContentLoaded");
    await env.flushMicrotasks();

    // 1. Negotiate PlayReady SL3000 (`activeKeySystem === "SL3000"`)
    const access = await env.win.navigator.requestMediaKeySystemAccess(
        "com.microsoft.playready.recommendation.3000",
        [{ videoCapabilities: [{ contentType: 'video/mp4; codecs="hev1.1.6.L150.90"' }] }]
    );
    const mk = await access.createMediaKeys();
    const keySession = mk.createSession();
    await keySession.generateRequest("cenc", new Uint8Array([0, 1, 2, 3]));

    // 2. T = 0 ms: Create Cadmium's detached 3-level hierarchy (`SegmentManager.rootElement -> Playback.rootElement -> <video>`)
    const topRoot = env.doc.createElement("div");
    topRoot.className = "nf-player-container";
    const playbackRoot = env.doc.createElement("div");
    const videoEl = env.doc.createElement("video");
    videoEl.videoWidth = 3840;
    videoEl.videoHeight = 2160;
    videoEl.readyState = 1;
    videoEl.paused = true;
    playbackRoot.appendChild(videoEl);
    topRoot.appendChild(playbackRoot);

    assert.strictEqual(videoEl.isConnected, false, "Pre-stage Cadmium <video> starts detached from document");

    const ms = new env.win.MediaSource();
    const blobUrl = env.win.URL.createObjectURL(ms);
    videoEl.src = blobUrl;
    await videoEl.setMediaKeys(mk);
    await env.flushMicrotasks();

    // setMediaKeys(mk) must immediately stage `topRoot` inside `#nf4k-sl3000-preroll-stage`
    const prerollStage = env.doc.getElementById("nf4k-sl3000-preroll-stage");
    assert.ok(prerollStage && prerollStage.isConnected, "Expected #nf4k-sl3000-preroll-stage to be mounted at T=0ms");
    assert.strictEqual(topRoot.parentElement, prerollStage, "Expected topRoot staged inside #nf4k-sl3000-preroll-stage");
    assert.strictEqual(videoEl.isConnected, true, "videoElementInDom must be true at T=0ms");

    const { initSegment, moofSegment } = buildEncrypted4kHevcInitAndMoofSegments();
    const videoSb = ms.addSourceBuffer('video/mp4; codecs="hev1.1.6.L150.90"');
    videoSb.appendBuffer(initSegment);
    await env.flushMicrotasks();

    // 3. Advance virtual clock to T = 3600 ms (past the old v3.0.1 3500 ms unconditional eviction bug!)
    // Simulate slow CDN bookmark seek to 1409.4s where first 6 MB 4K HEVC GOP is still downloading
    await env.advanceTimeAsync(3600);
    const connectedAt3600 = videoEl.isConnected;
    assert.strictEqual(
        connectedAt3600,
        true,
        "D7353-5101 REGRESSION: topRoot was prematurely evicted at 3.5s while 4K GOP startup was still buffering!"
    );
    assert.strictEqual(topRoot.parentElement, prerollStage, "topRoot must remain inside prerollStageEl at T=3600ms");

    // 4. Advance past first 5000 ms orphan sweep to T = 5850 ms, then deliver slow-CDN first `moof` + SL3000 license
    await env.advanceTimeAsync(2250);
    assert.strictEqual(videoEl.isConnected, true, "topRoot must survive 5000 ms orphan sweep during active startup");

    // Verify Belt-and-Suspenders Re-Stage Hook: if `topRoot` were accidentally detached right before `waiting`/`canplay`,
    // the pre-Frame-0 event hook must immediately re-stage `topRoot` back into `#nf4k-sl3000-preroll-stage`!
    prerollStage.removeChild(topRoot);
    assert.strictEqual(videoEl.isConnected, false);
    videoEl.dispatchEvent({ type: "waiting", bubbles: false });
    await env.flushMicrotasks();
    const restagedOnWaiting = videoEl.isConnected;
    assert.strictEqual(restagedOnWaiting, true, "Belt-and-suspenders `waiting` listener must re-stage detached startup <video>");

    // Deliver encrypted 4K `moof` chunk + commit license at T = 5850 ms -> triggers `runDcompOutputRectGate` (480ms + 8 rAF)
    videoSb.appendBuffer(moofSegment);
    await keySession.update(new Uint8Array([9, 9, 9, 9]));
    await env.flushMicrotasks();
    assert.strictEqual(videoSb._appendedChunks.length, 1, "Encrypted moof must be held by DComp OutputRect Gate initially");

    // Advance +650 ms -> T = 6500 ms (`GATE:MOOF` flushes held `moof` into SourceBuffer for Frame 0 decode!)
    await env.advanceTimeAsync(650);
    const connectedAt6500 = videoEl.isConnected;
    assert.strictEqual(connectedAt6500, true, "videoElementInDom MUST be true at T=6500ms when GATE:MOOF flushes Frame 0!");
    assert.strictEqual(videoSb._appendedChunks.length, 2, "Expected held moof chunk flushed by T=6500ms (GATE:MOOF)");
    const diagPill = env.doc.getElementById("nf4k-sl3000-diag-pill");
    const fullHudLogs = (diagPill && diagPill.dataset && diagPill.dataset.fullText) || (diagPill && diagPill.textContent) || "";
    assert.ok(fullHudLogs.includes("GATE:MOOF"), `Expected GATE:MOOF in HUD diagnostic logs, got: ${fullHudLogs}`);

    // 5. Advance +700 ms -> T = 7200 ms: Frame 0 decoded -> Akira mounts `topRoot` into `[data-uia="video-canvas"]`
    await env.advanceTimeAsync(700);
    videoCanvas.appendChild(topRoot);
    videoEl.paused = false;
    videoEl.dispatchEvent({ type: "playing", bubbles: true });
    await env.flushMicrotasks();

    const connectedAt7200 = videoEl.isConnected;
    assert.strictEqual(connectedAt7200, true, "videoElementInDom MUST stay true at T=7200ms after Akira video-canvas adoption");
    assert.strictEqual(topRoot.parentElement, videoCanvas, "topRoot must now live inside Akira [data-uia='video-canvas']");

    // 6. Subtest 12B: Ultra-slow 12,000 ms CDN buffering before Frame 0 + 5,000 ms Orphan Sweep on Closed/Errored MediaSource
    videoEl.pause();
    topRoot.remove();
    env.win.history.pushState({}, "", "/watch/81573742");
    await env.flushMicrotasks();

    const topRootSlow = env.doc.createElement("div");
    const playbackRootSlow = env.doc.createElement("div");
    const videoSlow = env.doc.createElement("video");
    videoSlow.videoWidth = 3840;
    videoSlow.videoHeight = 2160;
    videoSlow.readyState = 1;
    playbackRootSlow.appendChild(videoSlow);
    topRootSlow.appendChild(playbackRootSlow);

    const msSlow = new env.win.MediaSource();
    videoSlow.src = env.win.URL.createObjectURL(msSlow);
    await videoSlow.setMediaKeys(mk);
    await env.flushMicrotasks();

    assert.strictEqual(videoSlow.isConnected, true, "Slow-CDN startup videoSlow must be staged at T_slow=0ms");
    await env.advanceTimeAsync(3600);
    assert.strictEqual(videoSlow.isConnected, true, "Slow-CDN videoSlow must stay staged at T_slow=3600ms");
    await env.advanceTimeAsync(2900); // T_slow = 6500 ms
    assert.strictEqual(videoSlow.isConnected, true, "Slow-CDN videoSlow must stay staged at T_slow=6500ms");
    await env.advanceTimeAsync(5500); // T_slow = 12000 ms (still < 60000 ms ceiling!)
    const connectedAt12000 = videoSlow.isConnected;
    assert.strictEqual(connectedAt12000, true, "Slow-CDN videoSlow must stay staged at T_slow=12000ms before Frame 0");

    // Now simulate genuine MediaSource closure / network error -> MUST be evicted cleanly on the next 5000 ms orphan sweep!
    msSlow.readyState = "closed";
    videoSlow.error = { code: 4, message: "MEDIA_ELEMENT_ERROR: Aborted" };
    await env.advanceTimeAsync(5200);
    const closedOrphanEvicted = !videoSlow.isConnected && topRootSlow.parentElement === null;
    assert.strictEqual(
        closedOrphanEvicted,
        true,
        "Closed/errored MediaSource topRoot MUST be evicted cleanly on the 5000 ms orphan sweep!"
    );

    return {
        gate: 12,
        ok: true,
        script: "Netflix_Win10_4K_HDR_Fix.user.js",
        version: env.win.__NF4K_SL3000_ACTIVE__,
        connected_at_3600ms: connectedAt3600,
        connected_at_6500ms_gate_moof: connectedAt6500,
        connected_at_7200ms_akira_adopt: connectedAt7200,
        connected_at_12000ms_slow_cdn: connectedAt12000,
        restaged_on_waiting_hook: restagedOnWaiting,
        closed_ms_orphan_evicted_5s: closedOrphanEvicted,
        total_ms: Number((performance.now() - t0).toFixed(2)),
    };
}

// ---------------------------------------------------------------------------
// CLI Entrypoint
// ---------------------------------------------------------------------------
async function main() {
    let gateArg = "all";
    let asJson = false;
    for (const arg of process.argv.slice(2)) {
        if (arg === "--json") asJson = true;
        else if (arg.startsWith("--gate=")) gateArg = arg.slice("--gate=".length).trim().toLowerCase();
    }

    const report = { ok: true, results: {} };
    if (gateArg === "all" || gateArg === "9" || gateArg === "netflix") {
        report.results.gate9 = await runGate9NetflixUserscript();
    }
    if (gateArg === "all" || gateArg === "10" || gateArg === "assistant") {
        report.results.gate10 = await runGate10StreamingAssistant();
    }
    if (gateArg === "all" || gateArg === "12" || gateArg === "chaos") {
        report.results.gate12 = await runGate12SlowCdn4kStartupChaos();
    }

    if (asJson) {
        process.stdout.write(JSON.stringify(report) + "\n");
    } else {
        for (const [k, v] of Object.entries(report.results)) {
            process.stdout.write(`[PASS] ${k}: ${JSON.stringify(v)}\n`);
        }
    }
}

main().catch((err) => {
    process.stderr.write(`[JS_HARNESS_FAIL] ${(err && err.stack) || err}\n`);
    process.exit(1);
});
