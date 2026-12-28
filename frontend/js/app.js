import { api } from "./api.js";
import { PhraseCardController } from "./cards.js";
import { MediaPlayer } from "./player.js";
import { ShadowingController } from "./shadowing.js";

const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5];

const els = {
  healthPill: document.getElementById("health-pill"),
  ytForm: document.getElementById("yt-form"),
  ytUrlInput: document.getElementById("yt-url-input"),
  ytLoadBtn: document.getElementById("yt-load-btn"),
  localFileInput: document.getElementById("local-file-input"),
  sampleBtn: document.getElementById("sample-btn"),
  libraryBtn: document.getElementById("library-btn"),
  libraryCount: document.getElementById("library-count"),
  libraryModal: document.getElementById("library-modal"),
  libraryClose: document.getElementById("library-close"),
  libraryList: document.getElementById("library-list"),
  settingsBtn: document.getElementById("settings-btn"),
  settingsModal: document.getElementById("settings-modal"),
  settingsClose: document.getElementById("settings-close"),
  settingsForm: document.getElementById("settings-form"),
  backendUrlInput: document.getElementById("backend-url-input"),
  asrEngineSelect: document.getElementById("asr-engine-select"),
  groqKeyInput: document.getElementById("groq-key-input"),
  settingsStatusLine: document.getElementById("settings-status-line"),
  videoPlaceholder: document.getElementById("video-placeholder"),
  loadingOverlay: document.getElementById("loading-overlay"),
  loadingText: document.getElementById("loading-text"),
  playPauseBtn: document.getElementById("play-pause-btn"),
  playIcon: document.getElementById("play-icon"),
  prevCardBtn: document.getElementById("prev-card-btn"),
  nextCardBtn: document.getElementById("next-card-btn"),
  timeDisplay: document.getElementById("time-display"),
  scrubber: document.getElementById("scrubber"),
  ytFallbackBtn: document.getElementById("yt-fallback-btn"),
  speedBtn: document.getElementById("speed-btn"),
  loopBtn: document.getElementById("loop-btn"),
  toggleFurigana: document.getElementById("toggle-furigana"),
  toggleRomaji: document.getElementById("toggle-romaji"),
  toggleGloss: document.getElementById("toggle-gloss"),
  toggleTranslation: document.getElementById("toggle-translation"),
  shadowBtn: document.getElementById("shadow-btn"),
  dictPopover: document.getElementById("dict-popover"),
  dictWord: document.getElementById("dict-word"),
  dictReading: document.getElementById("dict-reading"),
  dictRomaji: document.getElementById("dict-romaji"),
  dictSenses: document.getElementById("dict-senses"),
  dictClose: document.getElementById("dict-close"),
  shadowPanel: document.getElementById("shadow-panel"),
  shadowClose: document.getElementById("shadow-close"),
  shadowLoopBtn: document.getElementById("shadow-loop-btn"),
};

let currentVideoData = null;
let speedIdx = 2; // 1x
let abLoopEnabled = false;
let isScrubbing = false;
let fallbackInProgress = false;

async function switchToYouTubeFallbackStream(videoId, seekTime = 0) {
  if (!videoId || fallbackInProgress) return;
  fallbackInProgress = true;
  setLoading(true, "YouTube embed blocked — loading local video stream...");
  try {
    const res = await api.prepareYouTubeFallback(videoId);
    player.loadLocal(`${api.baseUrl}${res.media_url}`);
    player.setPlaybackRate(SPEEDS[speedIdx]);
    els.ytFallbackBtn.classList.add("hidden");
    if (seekTime > 0) player.seekTo(seekTime);
    player.play();
  } catch (err) {
    console.error("Fallback stream failed:", err);
  } finally {
    fallbackInProgress = false;
    setLoading(false);
  }
}

const player = new MediaPlayer({
  ytHostId: "yt-player-host",
  localVideoEl: document.getElementById("local-player"),
  onStateChange: (playing) => {
    els.playIcon.textContent = playing ? "⏸" : "▶";
  },
  onYouTubeError: (code, videoId) => {
    console.warn("YouTube IFrame error:", code, "switching to local stream for", videoId);
    switchToYouTubeFallbackStream(videoId, player.getCurrentTime());
  },
});

const shadowing = new ShadowingController({
  panelEl: els.shadowPanel,
  targetTextEl: document.getElementById("shadow-target-text"),
  recordBtn: document.getElementById("shadow-record-btn"),
  statusEl: document.getElementById("shadow-status"),
  resultEl: document.getElementById("shadow-result"),
  scoreBadgeEl: document.getElementById("shadow-score-badge"),
  spokenEl: document.getElementById("shadow-spoken"),
  expectedKanaEl: document.getElementById("shadow-expected-kana"),
  tokenChipsEl: document.getElementById("shadow-token-chips"),
  onPausePlayback: () => player.pause(),
});

const cards = new PhraseCardController({
  feedEl: document.getElementById("cards-feed"),
  recenterBtn: document.getElementById("recenter-btn"),
  onSeek: (timeSec, autoplay) => {
    player.seekTo(timeSec);
    if (autoplay) player.play();
  },
  onTokenInspect: (tok) => inspectToken(tok),
  onActiveSentenceChange: (sentence) => {
    shadowing.setActiveSentence(sentence);
  },
});

function formatTime(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, "0")}`;
}

function setLoading(visible, message = "Processing Japanese audio locally...") {
  els.loadingText.textContent = message;
  els.loadingOverlay.classList.toggle("hidden", !visible);
}

function enablePlayerControls(enabled) {
  els.playPauseBtn.disabled = !enabled;
  els.prevCardBtn.disabled = !enabled;
  els.nextCardBtn.disabled = !enabled;
  els.scrubber.disabled = !enabled;
}

async function applyVideoPayload(data) {
  currentVideoData = data;
  els.videoPlaceholder.classList.add("hidden");
  enablePlayerControls(true);
  cards.render(data.sentences || []);

  if (data.source_type === "local" && data.media_url) {
    els.ytFallbackBtn.classList.add("hidden");
    player.loadLocal(`${api.baseUrl}${data.media_url}`);
  } else {
    els.ytFallbackBtn.classList.remove("hidden");
    await player.loadYouTube(data.video_id);
  }

  player.setPlaybackRate(SPEEDS[speedIdx]);
  if (data.sentences?.length) {
    shadowing.setActiveSentence(data.sentences[0]);
  }
  await refreshLibraryMetadata();
}

async function inspectToken(tok) {
  els.dictPopover.classList.remove("hidden");
  els.dictWord.textContent = tok.surface;
  els.dictReading.textContent = tok.hiragana ? `(${tok.hiragana})` : "";
  els.dictRomaji.textContent = tok.romaji || "";
  els.dictSenses.innerHTML = `<div class="dict-sense-item">Looking up offline JMdict...</div>`;

  try {
    const res = await api.lookupDict(tok.surface, tok.hiragana, tok.lemma);
    if (!res.found || !res.senses?.length) {
      els.dictSenses.innerHTML = `<div class="dict-sense-item">${tok.gloss || "No JMdict entry found."}</div>`;
      return;
    }
    els.dictSenses.innerHTML = res.senses
      .slice(0, 4)
      .map(
        (s) => `
          <div class="dict-sense-item">
            ${s.pos ? `<div class="dict-pos">${s.pos}</div>` : ""}
            <div>${s.glosses.slice(0, 4).join("; ")}</div>
          </div>
        `
      )
      .join("");
  } catch (err) {
    els.dictSenses.innerHTML = `<div class="dict-sense-item">Lookup failed: ${err.message}</div>`;
  }
}

function toggleLoopMode() {
  abLoopEnabled = !abLoopEnabled;
  els.loopBtn.classList.toggle("loop-active", abLoopEnabled);
  els.shadowLoopBtn.classList.toggle("loop-active", abLoopEnabled);
}

function setupToggles() {
  const bindings = [
    { btn: els.toggleFurigana, cls: "hide-furigana", key: "jp_show_furigana" },
    { btn: els.toggleRomaji, cls: "hide-romaji", key: "jp_show_romaji" },
    { btn: els.toggleGloss, cls: "hide-gloss", key: "jp_show_gloss" },
    { btn: els.toggleTranslation, cls: "hide-translation", key: "jp_show_translation" },
  ];

  bindings.forEach(({ btn, cls, key }) => {
    const saved = localStorage.getItem(key);
    const active = saved === null ? true : saved === "true";
    btn.classList.toggle("active", active);
    document.body.classList.toggle(cls, !active);

    btn.addEventListener("click", () => {
      const next = !btn.classList.contains("active");
      btn.classList.toggle("active", next);
      document.body.classList.toggle(cls, !next);
      localStorage.setItem(key, String(next));
    });
  });
}

async function refreshLibraryMetadata() {
  if (!api.baseUrl) return;
  try {
    const res = await api.listVideos();
    els.libraryCount.textContent = String(res.videos?.length || 0);
    els.sampleBtn.classList.toggle("hidden", !res.sample_available);

    els.libraryList.innerHTML = "";
    if (!res.videos?.length) {
      els.libraryList.innerHTML = `<p style="color: var(--text-muted); font-size: 13px;">No cached videos yet.</p>`;
      return;
    }

    res.videos.forEach((v) => {
      const row = document.createElement("div");
      row.className = "library-item";
      row.innerHTML = `
        <div class="library-meta">
          <span class="library-title">${v.title}</span>
          <span class="library-sub">${v.source_type.toUpperCase()} • ${formatTime(v.duration)} • ${v.video_id}</span>
        </div>
        <button type="button" class="btn btn-secondary">Open</button>
      `;
      row.addEventListener("click", async () => {
        els.libraryModal.classList.add("hidden");
        setLoading(true, `Loading cached video "${v.title}"...`);
        try {
          const payload = await api.getVideo(v.video_id);
          await applyVideoPayload(payload);
        } finally {
          setLoading(false);
        }
      });
      els.libraryList.appendChild(row);
    });
  } catch (err) {
    console.warn("Library refresh failed:", err);
  }
}

async function checkBackendHealth() {
  if (!api.baseUrl) {
    els.healthPill.textContent = "Set Backend URL in ⚙ Engine";
    els.healthPill.classList.remove("online");
    return;
  }
  try {
    const h = await api.health();
    const asrLabel = h.groq_active ? "Groq Whisper" : `Local • ${h.device.toUpperCase()}`;
    els.healthPill.textContent = `${asrLabel}${h.jmdict_ready ? " • JMdict" : ""}`;
    els.healthPill.classList.add("online");
    els.settingsBtn.textContent = h.groq_active ? "⚡ Groq" : "⚙ Engine";
  } catch {
    els.healthPill.textContent = "Backend offline";
    els.healthPill.classList.remove("online");
  }
}

async function openSettingsModal() {
  els.settingsModal.classList.remove("hidden");
  els.backendUrlInput.value = localStorage.getItem("jp_api_base") || window.__JP_CONFIG__?.API_BASE || "";
  if (!api.baseUrl) {
    els.settingsStatusLine.textContent = "Enter your deployed Backend Server URL above, then click Save Settings.";
    return;
  }
  try {
    const s = await api.getSettings();
    els.asrEngineSelect.value = s.asr_engine || "auto";
    els.groqKeyInput.value = "";
    els.settingsStatusLine.textContent = s.groq_configured
      ? `Saved key: ${s.groq_key_masked} (${s.groq_model})`
      : "No Groq API key saved yet. Enter your gsk_... key to enable fast cloud transcription.";
  } catch (err) {
    els.settingsStatusLine.textContent = `Could not load settings: ${err.message}`;
  }
}

// High-FPS Sync Loop (requestAnimationFrame)
function syncLoop() {
  if (currentVideoData) {
    const now = player.getCurrentTime();
    const duration = player.getDuration() || currentVideoData.duration || 0;

    if (!isScrubbing && duration > 0) {
      els.scrubber.max = String(duration);
      els.scrubber.value = String(now);
    }
    els.timeDisplay.textContent = `${formatTime(now)} / ${formatTime(duration)}`;

    // Enforce A-B Sentence Loop if enabled
    if (abLoopEnabled && player.isPlaying()) {
      const activeSentence = cards.getActiveSentence();
      if (activeSentence && now >= activeSentence.end + 0.05) {
        player.seekTo(activeSentence.start);
      }
    }

    cards.sync(now);
  }
  requestAnimationFrame(syncLoop);
}

// Event Wiring
els.ytForm.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const url = els.ytUrlInput.value.trim();
  if (!url) return;

  setLoading(true, "Starting YouTube processing...");
  els.ytLoadBtn.disabled = true;
  try {
    const data = await api.processYouTube(url, false, (stage) => {
      setLoading(true, stage);
    });
    await applyVideoPayload(data);
  } catch (err) {
    alert(`Failed to load YouTube video: ${err.message}`);
  } finally {
    els.ytLoadBtn.disabled = false;
    setLoading(false);
  }
});

els.localFileInput.addEventListener("change", async (ev) => {
  const file = ev.target.files?.[0];
  if (!file) return;

  setLoading(true, `Processing "${file.name}" locally with faster-whisper...`);
  try {
    const data = await api.uploadLocalVideo(file);
    await applyVideoPayload(data);
  } catch (err) {
    alert(`Upload failed: ${err.message}`);
  } finally {
    setLoading(false);
    els.localFileInput.value = "";
  }
});

els.sampleBtn.addEventListener("click", async () => {
  setLoading(true, "Processing workspace demo video (Video-97801.mp4)...");
  try {
    const data = await api.processSample("Video-97801.mp4");
    await applyVideoPayload(data);
  } catch (err) {
    alert(`Demo failed: ${err.message}`);
  } finally {
    setLoading(false);
  }
});

els.playPauseBtn.addEventListener("click", () => player.togglePlay());

els.prevCardBtn.addEventListener("click", () => {
  const idx = Math.max(0, cards.activeSentenceIdx - 1);
  const s = cards.getSentenceAt(idx);
  if (s) {
    player.seekTo(s.start);
    player.play();
  }
});

els.nextCardBtn.addEventListener("click", () => {
  const maxIdx = (currentVideoData?.sentences?.length || 1) - 1;
  const idx = Math.min(maxIdx, cards.activeSentenceIdx + 1);
  const s = cards.getSentenceAt(idx);
  if (s) {
    player.seekTo(s.start);
    player.play();
  }
});

els.scrubber.addEventListener("input", () => {
  isScrubbing = true;
  player.seekTo(Number(els.scrubber.value));
});

els.scrubber.addEventListener("change", () => {
  isScrubbing = false;
  player.seekTo(Number(els.scrubber.value));
});

els.speedBtn.addEventListener("click", () => {
  speedIdx = (speedIdx + 1) % SPEEDS.length;
  const rate = SPEEDS[speedIdx];
  els.speedBtn.textContent = `${rate}x`;
  player.setPlaybackRate(rate);
});

els.ytFallbackBtn.addEventListener("click", () => {
  if (currentVideoData?.video_id) {
    switchToYouTubeFallbackStream(currentVideoData.video_id, player.getCurrentTime());
  }
});

els.loopBtn.addEventListener("click", toggleLoopMode);
els.shadowLoopBtn.addEventListener("click", toggleLoopMode);

els.shadowBtn.addEventListener("click", () => {
  const hidden = els.shadowPanel.classList.toggle("hidden");
  els.shadowBtn.classList.toggle("active", !hidden);
});

els.shadowClose.addEventListener("click", () => {
  els.shadowPanel.classList.add("hidden");
  els.shadowBtn.classList.remove("active");
});

els.dictClose.addEventListener("click", () => els.dictPopover.classList.add("hidden"));

els.libraryBtn.addEventListener("click", async () => {
  await refreshLibraryMetadata();
  els.libraryModal.classList.remove("hidden");
});

els.libraryClose.addEventListener("click", () => els.libraryModal.classList.add("hidden"));

els.settingsBtn.addEventListener("click", openSettingsModal);
els.settingsClose.addEventListener("click", () => els.settingsModal.classList.add("hidden"));
els.settingsForm.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  api.setBaseUrl(els.backendUrlInput.value);

  const payload = { asr_engine: els.asrEngineSelect.value };
  const typedKey = els.groqKeyInput.value.trim();
  if (typedKey) {
    payload.groq_api_key = typedKey;
  }
  try {
    const res = await api.updateSettings(payload);
    els.settingsStatusLine.textContent = res.groq_configured
      ? `Saved! Active mode: ${res.groq_active ? "Groq Whisper API" : "Local Whisper"} (${res.groq_key_masked})`
      : "Saved! Using Local Whisper (no Groq key set).";
    els.groqKeyInput.value = "";
    await checkBackendHealth();
    await refreshLibraryMetadata();
  } catch (err) {
    els.settingsStatusLine.textContent = `Save failed: ${err.message}`;
  }
});

document.addEventListener("keydown", (ev) => {
  if (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA") return;
  if (ev.code === "Space") {
    ev.preventDefault();
    player.togglePlay();
  } else if (ev.code === "ArrowLeft") {
    els.prevCardBtn.click();
  } else if (ev.code === "ArrowRight") {
    els.nextCardBtn.click();
  } else if (ev.key.toLowerCase() === "l") {
    toggleLoopMode();
  } else if (ev.key.toLowerCase() === "f") {
    els.toggleFurigana.click();
  } else if (ev.key.toLowerCase() === "r") {
    els.toggleRomaji.click();
  } else if (ev.key.toLowerCase() === "g") {
    els.toggleGloss.click();
  } else if (ev.key.toLowerCase() === "s") {
    els.shadowBtn.click();
  }
});

// Initialize
setupToggles();
checkBackendHealth();
refreshLibraryMetadata();
requestAnimationFrame(syncLoop);
