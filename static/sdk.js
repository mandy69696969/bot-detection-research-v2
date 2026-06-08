const BotDetectionClient = (() => {
    const SESSION_KEY = "bd_session_id";
    const pageLoadTime = Date.now();
    let firstInteractionTime = null;
    let interactionTimes = [];
    let sameReferrerBurstCount = 0;
    let centerClickStreak = 0;
    let trackedClicks = 0;
    let clickPositions = [];
    let maxRequestGapMs = 0;
    let lastRequestStart = performance.now();

    function logDebug(message, extra) {
        if (extra === undefined) {
            console.info("[bot-detection]", message);
            return;
        }
        console.info("[bot-detection]", message, extra);
    }

    function getApiBaseUrl() {
        const configuredBase = typeof window.BOT_DETECTION_API_BASE === "string"
            ? window.BOT_DETECTION_API_BASE.trim()
            : "";
        if (configuredBase) {
            return configuredBase.replace(/\/$/, "");
        }

        const { protocol, hostname, port, origin } = window.location;
        const isLocalhost = hostname === "localhost" || hostname === "127.0.0.1";

        if ((protocol === "http:" || protocol === "https:") && isLocalhost && port && port !== "8000") {
            return `${protocol}//${hostname}:8000`;
        }

        return origin;
    }

    function buildApiUrl(path) {
        return getApiBaseUrl() + path;
    }

    function getSessionId() {
        let id = sessionStorage.getItem(SESSION_KEY);
        if (!id) {
            id = self.crypto && crypto.randomUUID
                ? crypto.randomUUID()
                : "00000000-0000-4000-8000-" + Math.random().toString(16).slice(2, 14).padEnd(12, "0");
            sessionStorage.setItem(SESSION_KEY, id);
        }
        return id;
    }

    function detectCDPGetter() {
        let fired = false;
        const probe = new Error("cdp_probe");
        Object.defineProperty(probe, "stack", {
            get() {
                fired = true;
                return "cdp_probe";
            },
        });
        console.debug(probe);
        return fired;
    }

    function detectWebRTCWebGL() {
        let webrtcDisabled = false;
        let webglDisabled = false;

        try {
            new RTCPeerConnection();
        } catch (_) {
            webrtcDisabled = true;
        }

        try {
            const canvas = document.createElement("canvas");
            const gl = canvas.getContext("webgl") || canvas.getContext("experimental-webgl");
            webglDisabled = !gl;
        } catch (_) {
            webglDisabled = true;
        }

        return { webrtcDisabled, webglDisabled };
    }

    async function detectPermissionsAllDenied() {
        const permissionNames = ["geolocation", "notifications", "midi", "camera", "microphone"];
        let deniedCount = 0;

        for (const name of permissionNames) {
            try {
                const result = await navigator.permissions.query({ name });
                if (result.state === "denied") {
                    deniedCount += 1;
                }
            } catch (_) {
            }
        }

        return deniedCount === permissionNames.length;
    }

    function trackInteraction() {
        ["mousemove", "click", "keydown"].forEach((eventName) => {
            window.addEventListener(eventName, (event) => {
                if (!firstInteractionTime) {
                    firstInteractionTime = Date.now();
                }
                interactionTimes.push(Date.now());
                interactionTimes = interactionTimes.slice(-5);
                if (eventName === "click") {
                    trackedClicks += 1;
                    clickPositions.push({
                        x: Number(event.clientX || 0),
                        y: Number(event.clientY || 0),
                    });
                    clickPositions = clickPositions.slice(-12);
                    if (isCenterClick(event)) {
                        centerClickStreak += 1;
                    } else {
                        centerClickStreak = 0;
                    }
                }
            });
        });
    }

    function isCenterClick(event) {
        const target = event && event.target;
        if (!target || typeof target.getBoundingClientRect !== "function") {
            return false;
        }
        const rect = target.getBoundingClientRect();
        if (!rect || rect.width <= 0 || rect.height <= 0) {
            return false;
        }
        const centerX = rect.left + (rect.width / 2);
        const centerY = rect.top + (rect.height / 2);
        const deltaX = Math.abs((event.clientX || 0) - centerX);
        const deltaY = Math.abs((event.clientY || 0) - centerY);
        return deltaX <= 1 && deltaY <= 1;
    }

    function updateSameReferrerBurst(navReferrer) {
        const now = Date.now();
        const key = "bd_ref_burst_state";
        const currentRef = (navReferrer || "").trim();
        let state = { referrer: currentRef, timestamp: now, count: 1 };
        try {
            const raw = sessionStorage.getItem(key);
            if (raw) {
                const prev = JSON.parse(raw);
                const withinBurstWindow = now - Number(prev.timestamp || 0) <= 500;
                if (withinBurstWindow && prev.referrer === currentRef && currentRef) {
                    state.count = Number(prev.count || 1) + 1;
                }
            }
        } catch (_) {
        }
        sameReferrerBurstCount = state.count;
        try {
            sessionStorage.setItem(key, JSON.stringify({ referrer: currentRef, timestamp: now, count: state.count }));
        } catch (_) {
        }
    }

    function getTimingLowVariance() {
        if (interactionTimes.length < 5) {
            return 0;
        }
        const intervals = [];
        for (let index = 1; index < interactionTimes.length; index += 1) {
            intervals.push(interactionTimes[index] - interactionTimes[index - 1]);
        }
        if (!intervals.length) {
            return 0;
        }
        const mean = intervals.reduce((sum, value) => sum + value, 0) / intervals.length;
        const variance = intervals.reduce((sum, value) => sum + ((value - mean) ** 2), 0) / intervals.length;
        return variance < 25 ? 1 : 0;
    }

    function hashString(value) {
        let hash = 0;
        for (let index = 0; index < value.length; index += 1) {
            hash = ((hash << 5) - hash + value.charCodeAt(index)) | 0;
        }
        return Math.abs(hash).toString(16);
    }

    function trackNetworkGaps() {
        const observer = new PerformanceObserver((list) => {
            for (const entry of list.getEntries()) {
                if (entry.initiatorType) {
                    const gap = entry.startTime - lastRequestStart;
                    if (gap > maxRequestGapMs) {
                        maxRequestGapMs = Math.round(gap);
                    }
                    lastRequestStart = entry.startTime;
                }
            }
        });

        try {
            observer.observe({ entryTypes: ["resource"] });
        } catch (_) {
        }
    }

    function getInteractionDelay() {
        if (!firstInteractionTime) {
            return 0;
        }
        return firstInteractionTime - pageLoadTime;
    }

    function getClickPositionLowVariance() {
        if (clickPositions.length < 5) {
            return 0;
        }
        const xs = clickPositions.map((point) => point.x);
        const ys = clickPositions.map((point) => point.y);
        const xMean = xs.reduce((sum, value) => sum + value, 0) / xs.length;
        const yMean = ys.reduce((sum, value) => sum + value, 0) / ys.length;
        const xVariance = xs.reduce((sum, value) => sum + ((value - xMean) ** 2), 0) / xs.length;
        const yVariance = ys.reduce((sum, value) => sum + ((value - yMean) ** 2), 0) / ys.length;
        return xVariance < 4 && yVariance < 4 ? 1 : 0;
    }

    function collectFingerprint() {
        let webglRenderer = "";
        try {
            const canvas = document.createElement("canvas");
            const gl = canvas.getContext("webgl");
            if (gl) {
                const debugInfo = gl.getExtension("WEBGL_debug_renderer_info");
                if (debugInfo) {
                    webglRenderer = gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL) || "";
                }
            }
        } catch (_) {
        }

        let canvasHash = "";
        try {
            const canvas = document.createElement("canvas");
            const ctx = canvas.getContext("2d");
            if (ctx) {
                ctx.textBaseline = "top";
                ctx.font = "14px Arial";
                ctx.fillStyle = "#f60";
                ctx.fillRect(0, 0, 120, 40);
                ctx.fillStyle = "#069";
                ctx.fillText("bot-fingerprint", 2, 2);
                canvasHash = hashString(canvas.toDataURL());
            }
        } catch (_) {
        }

        return {
            user_agent: navigator.userAgent || "",
            platform: navigator.platform || "",
            screen: `${screen.width}x${screen.height}`,
            color_depth: screen.colorDepth || 0,
            timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "",
            language_count: navigator.languages ? navigator.languages.length : 0,
            hardware_concurrency: navigator.hardwareConcurrency || 0,
            device_memory: navigator.deviceMemory || 0,
            webgl_renderer: webglRenderer,
            canvas_hash: canvasHash,
        };
    }

    function getNavigationType() {
        const entry = performance.getEntriesByType("navigation")[0];
        const type = entry && entry.type ? entry.type : "navigate";
        if (["navigate", "reload", "back_forward", "prerender"].includes(type)) {
            return type;
        }
        return "navigate";
    }

    async function collect(page) {
        const { webrtcDisabled, webglDisabled } = detectWebRTCWebGL();
        const permissionsAllDenied = await detectPermissionsAllDenied();
        const requestUrl = buildApiUrl("/api/collect");

        const payload = {
            session_id: getSessionId(),
            timestamp: Date.now(),
            page: page || window.location.pathname,
            signals: {
                cdp_getter: detectCDPGetter(),
                webrtc_disabled: webrtcDisabled,
                webgl_disabled: webglDisabled,
                permissions_all_denied: permissionsAllDenied,
                nav_referrer: document.referrer || "",
                nav_type: getNavigationType(),
                is_first_page: window.history.length <= 1,
                interaction_delay_ms: getInteractionDelay(),
                request_gap_ms: maxRequestGapMs,
                timing_low_variance: getTimingLowVariance(),
                same_referrer_burst_count: 0,
                center_click_streak: centerClickStreak,
                tracked_clicks: trackedClicks,
                click_position_low_variance: getClickPositionLowVariance(),
            },
            fingerprint: collectFingerprint(),
        };
        updateSameReferrerBurst(payload.signals.nav_referrer);
        payload.signals.same_referrer_burst_count = sameReferrerBurstCount;

        logDebug("collect request", {
            url: requestUrl,
            origin: window.location.origin,
            page: payload.page,
            session_id: payload.session_id,
        });

        return fetch(requestUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
            keepalive: true,
        });
    }

    function init() {
        logDebug("api base resolved", {
            page_origin: window.location.origin,
            api_base: getApiBaseUrl(),
        });
        trackInteraction();
        trackNetworkGaps();
    }

    return { init, collect, getSessionId, buildApiUrl, getApiBaseUrl };
})();

BotDetectionClient.init();
