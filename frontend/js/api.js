/**
 * Healthcare API & Real-Time SSE Client with PLAS Bearer Session Auth
 */

export class ApiClient {
  constructor(getToken, onUnauthorized = null) {
    this.getToken = getToken;
    this.onUnauthorized = onUnauthorized;
  }

  async request(method, path, body = null, { skipAuthRedirect = false } = {}) {
    const headers = {};
    const token = this.getToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
    if (body !== null) headers["Content-Type"] = "application/json";

    const res = await fetch(path, {
      method,
      headers,
      body: body !== null ? JSON.stringify(body) : undefined,
    });

    const text = await res.text();
    let payload = {};
    try {
      payload = text ? JSON.parse(text) : {};
    } catch {
      payload = { error: text || `HTTP ${res.status}` };
    }

    if (!res.ok) {
      if (res.status === 401 && !skipAuthRedirect && this.onUnauthorized) {
        this.onUnauthorized(payload.error || "Session expired.");
      }
      const err = new Error(payload.error || `Request failed (${res.status})`);
      err.status = res.status;
      err.code = payload.code || "api_error";
      throw err;
    }
    return payload;
  }

  get(path, opts) {
    return this.request("GET", path, null, opts);
  }
  post(path, body = {}, opts) {
    return this.request("POST", path, body, opts);
  }
  put(path, body = {}, opts) {
    return this.request("PUT", path, body, opts);
  }
  del(path, opts) {
    return this.request("DELETE", path, null, opts);
  }

  async downloadCsv(dataset) {
    const token = this.getToken();
    const res = await fetch(`/api/export/${encodeURIComponent(dataset)}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      const err = new Error(data.error || `Export failed (${res.status})`);
      err.status = res.status;
      throw err;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `healthcare_${dataset}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }
}

export function connectRealtimeStream({ onEvent, onStatusChange }) {
  let source = null;
  let fallbackTimer = null;

  const startFallbackPolling = () => {
    if (fallbackTimer) return;
    onStatusChange("polling");
    fallbackTimer = setInterval(() => onEvent({ event: "poll_tick" }), 12000);
  };

  const stopFallbackPolling = () => {
    if (fallbackTimer) {
      clearInterval(fallbackTimer);
      fallbackTimer = null;
    }
  };

  const connect = () => {
    if (typeof EventSource === "undefined") {
      startFallbackPolling();
      return;
    }
    source = new EventSource("/api/events");
    source.addEventListener("connected", () => {
      stopFallbackPolling();
      onStatusChange("live");
    });
    source.addEventListener("ops_update", (ev) => {
      stopFallbackPolling();
      onStatusChange("live");
      try {
        onEvent(JSON.parse(ev.data));
      } catch {
        onEvent({ event: "ops_update" });
      }
    });
    source.onerror = () => {
      onStatusChange("reconnecting");
      startFallbackPolling();
    };
  };

  connect();
  return () => {
    stopFallbackPolling();
    if (source) source.close();
  };
}
