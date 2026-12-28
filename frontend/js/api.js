function resolveApiBase() {
  const saved = (localStorage.getItem("jp_api_base") || "").trim().replace(/\/+$/, "");
  if (saved) return saved;

  const configured = (window.__JP_CONFIG__?.API_BASE || "").trim().replace(/\/+$/, "");
  if (configured) return configured;

  const host = window.location.hostname;
  if (host === "127.0.0.1" || host === "localhost") {
    return window.location.origin;
  }
  if (!window.location.origin.startsWith("http")) {
    return "http://127.0.0.1:8000";
  }
  return "";
}

async function requestJson(path, options = {}) {
  const base = resolveApiBase();
  if (!base) {
    throw new Error("Backend Server URL is not configured. Open ⚙ Engine to set your backend URL.");
  }
  const resp = await fetch(`${base}${path}`, options);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data;
}

export const api = {
  get baseUrl() {
    return resolveApiBase();
  },

  setBaseUrl(url) {
    const cleaned = (url || "").trim().replace(/\/+$/, "");
    if (cleaned) {
      localStorage.setItem("jp_api_base", cleaned);
    } else {
      localStorage.removeItem("jp_api_base");
    }
  },

  health() {
    return requestJson("/health");
  },

  listVideos() {
    return requestJson("/api/video/");
  },

  getVideo(videoId) {
    return requestJson(`/api/video/${encodeURIComponent(videoId)}`);
  },

  async processYouTube(url, force = false, onStage = null) {
    try {
      let job = await requestJson("/api/video/process-async", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, force }),
      });
      if (job.status === "done" && job.result) {
        return job.result;
      }
      while (job.status === "running") {
        if (onStage && job.stage) onStage(job.stage);
        await new Promise((r) => setTimeout(r, 2000));
        job = await requestJson(`/api/video/job/${encodeURIComponent(job.job_id)}`);
      }
      if (job.status === "error") {
        throw new Error(job.error || "Video processing failed");
      }
      return job.result;
    } catch (err) {
      // Fallback to synchronous endpoint if connected to an older backend without /process-async
      const msg = err.message || "";
      if (msg.includes("404") || msg.includes("405") || msg.includes("Method Not Allowed")) {
        return requestJson("/api/video/process", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url, force }),
        });
      }
      throw err;
    }
  },

  prepareYouTubeFallback(videoId) {
    return requestJson(`/api/video/youtube-video/${encodeURIComponent(videoId)}`, {
      method: "POST",
    });
  },

  processSample(filename = "Video-97801.mp4", force = false) {
    return requestJson("/api/video/process-sample", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename, force }),
    });
  },

  uploadLocalVideo(file, subtitleFile = null) {
    const formData = new FormData();
    formData.append("file", file);
    if (subtitleFile) {
      formData.append("subtitle_file", subtitleFile);
    }
    return requestJson("/api/video/upload", {
      method: "POST",
      body: formData,
    });
  },

  deleteVideo(videoId) {
    return requestJson(`/api/video/${encodeURIComponent(videoId)}`, {
      method: "DELETE",
    });
  },

  lookupDict(word, reading = "", lemma = "") {
    const params = new URLSearchParams({ word });
    if (reading) params.set("reading", reading);
    if (lemma) params.set("lemma", lemma);
    return requestJson(`/api/dict/lookup?${params.toString()}`);
  },

  checkShadowing(audioBlob, expectedText, expectedHiragana = "") {
    const formData = new FormData();
    formData.append("audio", audioBlob, "shadowing.webm");
    formData.append("expected_text", expectedText);
    formData.append("expected_hiragana", expectedHiragana);
    return requestJson("/api/shadow/check", {
      method: "POST",
      body: formData,
    });
  },

  getSettings() {
    return requestJson("/api/settings/");
  },

  updateSettings(payload) {
    return requestJson("/api/settings/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },
};
