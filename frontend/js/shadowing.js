import { api } from "./api.js";

/**
 * Handles A-B sentence looping and local MediaRecorder mic shadowing checks.
 */
export class ShadowingController {
  constructor({
    panelEl,
    targetTextEl,
    recordBtn,
    statusEl,
    resultEl,
    scoreBadgeEl,
    spokenEl,
    expectedKanaEl,
    tokenChipsEl,
    onPausePlayback,
  }) {
    this.panelEl = panelEl;
    this.targetTextEl = targetTextEl;
    this.recordBtn = recordBtn;
    this.statusEl = statusEl;
    this.resultEl = resultEl;
    this.scoreBadgeEl = scoreBadgeEl;
    this.spokenEl = spokenEl;
    this.expectedKanaEl = expectedKanaEl;
    this.tokenChipsEl = tokenChipsEl;
    this.onPausePlayback = onPausePlayback;

    this.activeSentence = null;
    this.mediaRecorder = null;
    this.chunks = [];
    this.stream = null;
    this.isRecording = false;

    this.recordBtn.addEventListener("click", () => this.toggleRecording());
  }

  setActiveSentence(sentence) {
    this.activeSentence = sentence;
    if (!sentence) {
      this.targetTextEl.textContent = "Play or select a sentence";
      return;
    }
    this.targetTextEl.textContent = sentence.text || (sentence.tokens || []).map((t) => t.surface).join("");
  }

  async toggleRecording() {
    if (this.isRecording) {
      this.stopRecording();
    } else {
      await this.startRecording();
    }
  }

  async startRecording() {
    if (!this.activeSentence) {
      this.statusEl.textContent = "Select a sentence card first.";
      return;
    }

    try {
      this.onPausePlayback();
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      this.chunks = [];

      const mimeType = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "";
      this.mediaRecorder = mimeType
        ? new MediaRecorder(this.stream, { mimeType })
        : new MediaRecorder(this.stream);

      this.mediaRecorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) this.chunks.push(ev.data);
      };
      this.mediaRecorder.onstop = () => this._submitRecording();

      this.mediaRecorder.start();
      this.isRecording = true;
      this.recordBtn.textContent = "■ Stop & Check";
      this.recordBtn.classList.add("recording");
      this.statusEl.textContent = "Listening... speak the Japanese sentence clearly.";
    } catch (err) {
      this.statusEl.textContent = `Mic access error: ${err.message}`;
    }
  }

  stopRecording() {
    if (this.mediaRecorder && this.mediaRecorder.state !== "inactive") {
      this.mediaRecorder.stop();
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    this.isRecording = false;
    this.recordBtn.textContent = "● Start Recording";
    this.recordBtn.classList.remove("recording");
    this.statusEl.textContent = "Evaluating locally with faster-whisper...";
  }

  async _submitRecording() {
    const blob = new Blob(this.chunks, { type: "audio/webm" });
    const expectedText =
      this.activeSentence?.text ||
      (this.activeSentence?.tokens || []).map((t) => t.surface).join("");
    const expectedHiragana = (this.activeSentence?.tokens || []).map((t) => t.hiragana).join("");

    try {
      const res = await api.checkShadowing(blob, expectedText, expectedHiragana);
      this.renderResult(res);
      this.statusEl.textContent = res.passed ? "Great pronunciation!" : "Try looping and recording again.";
    } catch (err) {
      this.statusEl.textContent = `Error: ${err.message}`;
    }
  }

  renderResult(res) {
    this.resultEl.classList.remove("hidden");
    this.scoreBadgeEl.textContent = `${res.score}%`;
    this.scoreBadgeEl.classList.toggle("low", res.score < 75);
    this.spokenEl.textContent = res.spoken_text || "(no speech detected)";
    this.expectedKanaEl.textContent = res.expected_hiragana || res.expected_text;

    this.tokenChipsEl.innerHTML = "";
    (res.token_feedback || []).forEach((item) => {
      const chip = document.createElement("span");
      chip.className = `match-chip ${item.matched ? "ok" : "miss"}`;
      chip.textContent = `${item.surface} (${item.romaji})`;
      this.tokenChipsEl.appendChild(chip);
    });
  }
}
