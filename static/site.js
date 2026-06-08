(function () {
    let monitorIntervalId = null;
    let lastMonitorSignature = null;
    let lastStatusSignature = null;
    let monitorRequestInFlight = false;
    let collectState = {
        status: "pending",
        detail: "",
        classification: "--",
        action: "--",
        httpStatus: "--",
    };
    let dashboardState = {
        status: "pending",
        detail: "",
        events: "--",
    };
    let logState = {
        status: "pending",
        detail: "",
        count: "--",
        items: [],
    };

    function shortSession(value) {
        return value ? value.slice(0, 12) + "..." : "pending";
    }

    function riskClass(classification) {
        if (classification === "BOT") {
            return "risk-bot";
        }
        if (classification === "SUSPICIOUS") {
            return "risk-suspicious";
        }
        return "risk-human";
    }

    async function collectPageSignal() {
        const requestUrl = BotDetectionClient.buildApiUrl("/api/collect");
        try {
            const response = await BotDetectionClient.collect(window.location.pathname);
            const rawText = await response.text();
            let payload = null;

            try {
                payload = rawText ? JSON.parse(rawText) : {};
            } catch (_) {
                payload = {
                    detail: rawText || "empty response body",
                };
            }

            payload._httpStatus = response.status;
            payload._ok = response.ok;
            payload._rawText = rawText;
            payload._requestUrl = response.url || requestUrl;
            console.info("[bot-detection]", "collect response", {
                url: payload._requestUrl,
                status: response.status,
                ok: response.ok,
                body: payload,
            });
            return payload;
        } catch (error) {
            console.error("[bot-detection]", "collect failed", {
                url: requestUrl,
                error: error.message,
            });
            return {
                _ok: false,
                _httpStatus: "network-error",
                detail: [error.message],
                _requestUrl: requestUrl,
            };
        }
    }

    function syncStatusPanel() {
        const rows = [
            "collect: " + collectState.status + " (" + collectState.httpStatus + ")",
            "collect detail: " + (collectState.detail || "none"),
            "dashboard: " + dashboardState.status,
            "dashboard detail: " + (dashboardState.detail || "none"),
            "logs: " + logState.status,
            "logs detail: " + (logState.detail || "none"),
            "events: " + dashboardState.events,
            "logs count: " + logState.count,
        ];
        const signature = JSON.stringify(rows);
        if (signature === lastStatusSignature) {
            return;
        }
        lastStatusSignature = signature;
        renderList("monitorStatus", rows);
    }

    function setCollectState(nextState) {
        collectState = {
            ...collectState,
            ...nextState,
        };
        syncStatusPanel();
    }

    function setDashboardState(nextState) {
        dashboardState = {
            ...dashboardState,
            ...nextState,
        };
        syncStatusPanel();
    }

    function setLogState(nextState) {
        logState = {
            ...logState,
            ...nextState,
        };
        syncStatusPanel();
    }

    function setSessionPreview() {
        const session = document.getElementById("sessionId");
        const monitorSession = document.getElementById("monitorSessionId");
        const current = shortSession(BotDetectionClient.getSessionId());
        if (session) {
            session.textContent = current;
        }
        if (monitorSession) {
            monitorSession.textContent = current;
        }
    }

    function normalizeDetail(detail) {
        if (!detail) {
            return null;
        }
        if (Array.isArray(detail)) {
            return JSON.stringify(detail);
        }
        if (typeof detail === "string") {
            return detail;
        }
        return JSON.stringify(detail);
    }

    function renderLiveDecision(data) {
        const score = document.getElementById("liveScore");
        const classification = document.getElementById("liveClassification");
        const reasons = document.getElementById("liveReasons");
        const action = document.getElementById("liveAction");
        const session = document.getElementById("sessionId");

        if (!session) {
            return;
        }

        setSessionPreview();
        if (!data) {
            return;
        }

        if (score) score.textContent = data.score;
        if (classification) classification.textContent = data.classification;
        if (reasons) reasons.textContent = data.reasons.join(" | ") || "No reasons";
        if (action) action.textContent = data.action;
    }

    function formatTime(timestamp) {
        if (!timestamp) {
            return "--";
        }
        return new Date(timestamp).toLocaleTimeString();
    }

    function formatDateTime(timestamp) {
        if (!timestamp) {
            return "--";
        }
        return new Date(timestamp).toLocaleString();
    }

    function createMonitor() {
        if (document.getElementById("sessionMonitor")) {
            return;
        }

        const monitor = document.createElement("aside");
        monitor.id = "sessionMonitor";
        monitor.className = "session-monitor";
        monitor.innerHTML = [
            "<div class=\"monitor-head\">",
            "<div>",
            "<p class=\"monitor-kicker\">Live telemetry</p>",
            "<h2>Session monitor</h2>",
            "</div>",
            "<button class=\"monitor-toggle\" id=\"monitorToggle\" type=\"button\">Hide</button>",
            "</div>",
            "<div class=\"monitor-body\" id=\"monitorBody\">",
            "<section class=\"monitor-block\">",
            "<p class=\"monitor-label\">Monitor status</p>",
            "<ul class=\"monitor-list\" id=\"monitorStatus\"></ul>",
            "</section>",
            "<section class=\"monitor-block\">",
            "<p class=\"monitor-label\">Session</p>",
            "<div class=\"monitor-grid\">",
            "<div><span>Id</span><strong id=\"monitorSessionId\">pending</strong></div>",
            "<div><span>Page</span><strong id=\"monitorPage\">--</strong></div>",
            "<div><span>Class</span><strong id=\"monitorClass\">--</strong></div>",
            "<div><span>Action</span><strong id=\"monitorAction\">--</strong></div>",
            "</div>",
            "</section>",
            "<section class=\"monitor-block\">",
            "<p class=\"monitor-label\">Device</p>",
            "<ul class=\"monitor-list\" id=\"monitorDevice\"></ul>",
            "</section>",
            "<section class=\"monitor-block\">",
            "<p class=\"monitor-label\">Signals</p>",
            "<ul class=\"monitor-list\" id=\"monitorSignals\"></ul>",
            "</section>",
            "<section class=\"monitor-block\">",
            "<p class=\"monitor-label\">Risk profile</p>",
            "<ul class=\"monitor-list\" id=\"monitorRisk\"></ul>",
            "</section>",
            "<section class=\"monitor-block\">",
            "<p class=\"monitor-label\">Recent logs</p>",
            "<div class=\"monitor-logs\" id=\"monitorLogs\"></div>",
            "</section>",
            "<section class=\"monitor-block\">",
            "<p class=\"monitor-label\">Navigation</p>",
            "<div class=\"monitor-chips\" id=\"monitorNav\"></div>",
            "</section>",
            "<section class=\"monitor-block\">",
            "<p class=\"monitor-label\">Recent events</p>",
            "<div class=\"monitor-events\" id=\"monitorEvents\"></div>",
            "</section>",
            "</div>",
        ].join("");
        document.body.appendChild(monitor);

        document.getElementById("monitorToggle").addEventListener("click", () => {
            monitor.classList.toggle("collapsed");
            document.getElementById("monitorToggle").textContent = monitor.classList.contains("collapsed")
                ? "Show"
                : "Hide";
        });
    }

    function renderList(targetId, rows) {
        const target = document.getElementById(targetId);
        if (!target) {
            return;
        }
        const nextMarkup = rows.map((row) => "<li>" + row + "</li>").join("");
        if (target.innerHTML === nextMarkup) {
            return;
        }
        target.innerHTML = nextMarkup;
    }

    function renderMonitor(detail) {
        const sessionId = BotDetectionClient.getSessionId();
        const sessionNode = document.getElementById("monitorSessionId");
        const pageNode = document.getElementById("monitorPage");
        const classNode = document.getElementById("monitorClass");
        const actionNode = document.getElementById("monitorAction");
        const navNode = document.getElementById("monitorNav");
        const eventsNode = document.getElementById("monitorEvents");
        const logsNode = document.getElementById("monitorLogs");
        const riskProfile = detail.risk_profile || {};

        if (!sessionNode || !detail) {
            return;
        }

        const signature = JSON.stringify({
            sessionId,
            latest_page: detail.latest_page,
            latest_classification: detail.latest_classification,
            latest_action: detail.latest_action,
            device: detail.device,
            latest_signals: detail.latest_signals,
            risk_profile: detail.risk_profile,
            temp_block_until: detail.temp_block_until,
            navigation_history: detail.navigation_history,
            recent_events: detail.recent_events,
        });
        if (signature === lastMonitorSignature) {
            return;
        }
        lastMonitorSignature = signature;

        sessionNode.textContent = shortSession(sessionId);
        pageNode.textContent = detail.latest_page || window.location.pathname;
        classNode.textContent = detail.latest_classification || "HUMAN";
        actionNode.textContent = detail.latest_action || "ALLOW";

        renderList("monitorDevice", [
            "UA: " + (detail.device.user_agent || "--"),
            "Platform: " + (detail.device.platform || "--"),
            "Screen: " + (detail.device.screen || "--"),
            "Timezone: " + (detail.device.timezone || "--"),
            "Languages: " + detail.device.language_count,
            "CPU cores: " + detail.device.hardware_concurrency,
            "Memory: " + detail.device.device_memory,
            "WebGL: " + (detail.device.webgl_renderer || "unavailable"),
        ]);

        renderList("monitorSignals", Object.entries(detail.latest_signals || {}).map(([key, value]) => {
            return key.replaceAll("_", " ") + ": " + value;
        }));

        renderList("monitorRisk", [
            "aggregate score: " + (detail.latest_score == null ? "--" : detail.latest_score),
            "rolling average: " + (riskProfile.rolling_average == null ? "--" : riskProfile.rolling_average),
            "rolling max: " + (riskProfile.rolling_max == null ? "--" : riskProfile.rolling_max),
            "event score: " + (riskProfile.event_score == null ? "--" : riskProfile.event_score),
            "window size: " + (riskProfile.window_size == null ? "--" : riskProfile.window_size),
            "suspicious events: " + (riskProfile.suspicious_events == null ? "--" : riskProfile.suspicious_events),
            "bot events: " + (riskProfile.bot_events == null ? "--" : riskProfile.bot_events),
            "protected entries: " + (riskProfile.protected_page_entries == null ? "--" : riskProfile.protected_page_entries),
            "current event class: " + (riskProfile.current_event_classification || "--"),
            "temp block until: " + formatDateTime(detail.temp_block_until),
        ]);

        if (navNode) {
            const navMarkup = (detail.navigation_history || []).map((page) => {
                return "<span>" + page + "</span>";
            }).join("");
            if (navNode.innerHTML !== navMarkup) {
                navNode.innerHTML = navMarkup;
            }
        }

        if (eventsNode) {
            const events = detail.recent_events || [];
            const eventsMarkup = events.slice().reverse().map((event) => {
                const status = event.classification || "pending";
                const score = event.score == null ? "--" : event.score;
                return [
                    "<article class=\"monitor-event\">",
                    "<div class=\"monitor-event-head\">",
                    "<strong>" + event.page + "</strong>",
                    "<span>" + formatTime(event.timestamp) + "</span>",
                    "</div>",
                    "<p>" + status + " | score " + score + " | action " + (event.action || "pending") + "</p>",
                    "<p>delay " + event.interaction_delay_ms + "ms | gap " + event.request_gap_ms + "ms</p>",
                    "</article>",
                ].join("");
            }).join("");
            if (eventsNode.innerHTML !== eventsMarkup) {
                eventsNode.innerHTML = eventsMarkup;
            }
        }

        if (logsNode && Array.isArray(logState.items)) {
            const logsMarkup = logState.items.map((item) => {
                const kindLabel = item.kind === "decision" ? "Decision" : "Event";
                const timestamp = formatTime(item.timestamp);
                const summary = item.summary || "--";
                return [
                    "<article class=\"monitor-log\">",
                    "<div class=\"monitor-event-head\">",
                    "<strong>" + kindLabel + " | " + item.action + "</strong>",
                    "<span>" + timestamp + "</span>",
                    "</div>",
                    "<p>" + item.classification + " | score " + item.score + " | " + summary + "</p>",
                    "<p>session " + shortSession(item.session_id) + "</p>",
                    "</article>",
                ].join("");
            }).join("");
            if (logsNode.innerHTML !== logsMarkup) {
                logsNode.innerHTML = logsMarkup || "<p class=\"monitor-empty\">No logs yet.</p>";
            }
        }
    }

    async function refreshMonitor() {
        if (document.hidden || monitorRequestInFlight) {
            return;
        }
        monitorRequestInFlight = true;
        const sessionId = BotDetectionClient.getSessionId();
        const requestUrl = BotDetectionClient.buildApiUrl(
            "/api/dashboard/session/" + encodeURIComponent(sessionId)
        );
        try {
            const response = await fetch(requestUrl);
            if (!response.ok) {
                console.warn("[bot-detection]", "dashboard fetch failed", {
                    url: response.url || requestUrl,
                    status: response.status,
                });
                setDashboardState({
                    status: "failed",
                    detail: "HTTP " + response.status + " @ " + (response.url || requestUrl),
                    events: "--",
                });
                return;
            }
            const payload = await response.json();
            console.info("[bot-detection]", "dashboard fetch ok", {
                url: response.url || requestUrl,
                event_count: payload.event_count,
            });
            setDashboardState({
                status: "ok",
                detail: "session loaded",
                events: payload.event_count,
            });
            renderMonitor(payload);
            await refreshLogs();
        } catch (error) {
            console.error("[bot-detection]", "dashboard fetch errored", {
                url: requestUrl,
                error: error.message,
            });
            setDashboardState({
                status: "failed",
                detail: error.message + " @ " + requestUrl,
                events: "--",
            });
        } finally {
            monitorRequestInFlight = false;
        }
    }

    async function refreshLogs() {
        const sessionId = BotDetectionClient.getSessionId();
        const requestUrl = BotDetectionClient.buildApiUrl("/api/dashboard/logs?limit=8");
        try {
            const response = await fetch(requestUrl);
            if (!response.ok) {
                setLogState({
                    status: "failed",
                    detail: "HTTP " + response.status,
                    count: "--",
                    items: [],
                });
                return;
            }
            const payload = await response.json();
            setLogState({
                status: "ok",
                detail: sessionId ? "recent logs loaded" : "logs loaded",
                count: payload.count,
                items: payload.logs || [],
            });
        } catch (error) {
            setLogState({
                status: "failed",
                detail: error.message,
                count: "--",
                items: [],
            });
        }
    }

    function renderDataset(payload) {
        const title = document.getElementById("datasetTitle");
        const description = document.getElementById("datasetDescription");
        const records = document.getElementById("datasetRecords");
        const score = document.getElementById("datasetScore");
        const classification = document.getElementById("datasetClassification");
        const reasons = document.getElementById("datasetReasons");
        const riskBox = document.getElementById("datasetRisk");

        if (!records || !payload) {
            return;
        }

        title.textContent = payload.title || payload.dataset;
        description.textContent = payload.description || payload.message || "";
        score.textContent = payload.risk.score;
        classification.textContent = payload.risk.classification;
        reasons.textContent = payload.risk.reasons.join(" | ");
        riskBox.classList.remove("risk-human", "risk-suspicious", "risk-bot");
        riskBox.classList.add(riskClass(payload.risk.classification));

        records.innerHTML = "";
        if (!payload.records.length) {
            records.innerHTML = "<article class=\"data-card\"><h3>Access restricted</h3><p>No records returned for this request.</p></article>";
            return;
        }

        payload.records.forEach((record) => {
            const entries = Object.entries(record);
            const heading = entries[0] ? entries[0][1] : "Record";
            const body = entries.slice(1).map(([key, value]) => {
                return "<div><dt>" + key.replaceAll("_", " ") + "</dt><dd>" + value + "</dd></div>";
            }).join("");

            records.innerHTML += "<article class=\"data-card\"><h3>" + heading + "</h3><dl>" + body + "</dl></article>";
        });
    }

    async function loadDataset() {
        const dataset = document.body.dataset.dataset;
        if (!dataset) {
            return;
        }

        const sessionId = BotDetectionClient.getSessionId();
        const requestUrl = BotDetectionClient.buildApiUrl(
            "/api/demo/data/" + dataset + "?session_id=" + encodeURIComponent(sessionId)
        );
        const response = await fetch(requestUrl);
        const payload = await response.json();
        console.info("[bot-detection]", "dataset fetch", {
            url: response.url || requestUrl,
            status: response.status,
            dataset,
        });
        renderDataset(payload);
    }

    async function boot() {
        createMonitor();
        setSessionPreview();
        syncStatusPanel();
        renderLiveDecision(null);
        const decision = await collectPageSignal();
        if (decision && decision._ok) {
            setCollectState({
                status: "ok",
                detail: "session accepted",
                classification: decision.classification || "--",
                action: decision.action || "--",
                httpStatus: decision._httpStatus || 200,
            });
            renderLiveDecision(decision);
        } else {
            setCollectState({
                status: "failed",
                detail:
                    normalizeDetail(decision && decision.detail) ||
                    normalizeDetail(decision && decision._rawText) ||
                    "unknown error",
                classification: "--",
                action: "--",
                httpStatus: decision && decision._httpStatus ? decision._httpStatus : "error",
            });
        }
        await refreshMonitor();

        if (monitorIntervalId === null) {
            monitorIntervalId = window.setInterval(refreshMonitor, 10000);
        }

        if (document.body.dataset.dataset) {
            await loadDataset();
            const reload = document.getElementById("reloadDataset");
            if (reload) {
                reload.addEventListener("click", loadDataset);
            }
        }
    }

    document.addEventListener("visibilitychange", () => {
        if (!document.hidden) {
            refreshMonitor();
        }
    });

    window.addEventListener("load", boot);
})();
