/**
 * Unified MediaPlayer supporting both YouTube IFrame API and HTML5 local video/audio.
 */
export class MediaPlayer {
  constructor({ ytHostId, localVideoEl, onStateChange, onYouTubeError }) {
    this.ytHostId = ytHostId;
    this.localEl = localVideoEl;
    this.onStateChange = onStateChange || (() => {});
    this.onYouTubeError = onYouTubeError || (() => {});

    this.mode = null; // "youtube" | "local"
    this.currentYouTubeId = null;
    this.ytPlayer = null;
    this.ytReady = false;
    this._ytApiReadyPromise = this._waitForYouTubeAPI();

    this.localEl.addEventListener("play", () => this.onStateChange(true));
    this.localEl.addEventListener("pause", () => this.onStateChange(false));
    this.localEl.addEventListener("ended", () => this.onStateChange(false));
    this.localEl.addEventListener("click", () => this.togglePlay());
  }

  _waitForYouTubeAPI() {
    return new Promise((resolve) => {
      if (window.YT && window.YT.Player) {
        resolve();
        return;
      }
      const prev = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => {
        if (typeof prev === "function") prev();
        resolve();
      };
      // Fallback poll in case script loaded before listener attached
      const timer = setInterval(() => {
        if (window.YT && window.YT.Player) {
          clearInterval(timer);
          resolve();
        }
      }, 200);
    });
  }

  async loadYouTube(videoId) {
    this._stopLocal();
    this.mode = "youtube";
    this.currentYouTubeId = videoId;
    document.getElementById(this.ytHostId).classList.remove("hidden");
    this.localEl.classList.add("hidden");

    await this._ytApiReadyPromise;

    if (this.ytPlayer && this.ytReady) {
      this.ytPlayer.loadVideoById(videoId);
      return;
    }

    await new Promise((resolve) => {
      this.ytPlayer = new window.YT.Player("yt-player", {
        videoId,
        host: "https://www.youtube.com",
        playerVars: {
          rel: 0,
          modestbranding: 1,
          playsinline: 1,
          enablejsapi: 1,
          origin: window.location.origin,
          widget_referrer: window.location.href,
        },
        events: {
          onReady: (ev) => {
            this.ytReady = true;
            try {
              const iframe = ev.target.getIframe();
              if (iframe) iframe.referrerPolicy = "strict-origin-when-cross-origin";
            } catch {}
            resolve();
          },
          onStateChange: (ev) => {
            const playing = ev.data === window.YT.PlayerState.PLAYING;
            this.onStateChange(playing);
          },
          onError: (ev) => {
            this.onYouTubeError(ev.data, this.currentYouTubeId);
            resolve();
          },
        },
      });
    });
  }

  loadLocal(mediaUrl) {
    this._stopYouTube();
    this.mode = "local";
    document.getElementById(this.ytHostId).classList.add("hidden");
    this.localEl.classList.remove("hidden");
    this.localEl.src = mediaUrl;
    this.localEl.load();
  }

  _stopLocal() {
    if (!this.localEl.paused) this.localEl.pause();
    this.localEl.removeAttribute("src");
  }

  _stopYouTube() {
    if (this.ytPlayer && this.ytReady && typeof this.ytPlayer.stopVideo === "function") {
      this.ytPlayer.stopVideo();
    }
  }

  play() {
    if (this.mode === "youtube" && this.ytReady) {
      this.ytPlayer.playVideo();
    } else if (this.mode === "local") {
      this.localEl.play().catch(() => {});
    }
  }

  pause() {
    if (this.mode === "youtube" && this.ytReady) {
      this.ytPlayer.pauseVideo();
    } else if (this.mode === "local") {
      this.localEl.pause();
    }
  }

  isPlaying() {
    if (this.mode === "youtube" && this.ytReady && typeof this.ytPlayer.getPlayerState === "function") {
      return this.ytPlayer.getPlayerState() === window.YT.PlayerState.PLAYING;
    }
    if (this.mode === "local") {
      return !this.localEl.paused && !this.localEl.ended;
    }
    return false;
  }

  togglePlay() {
    if (this.isPlaying()) {
      this.pause();
    } else {
      this.play();
    }
  }

  seekTo(seconds) {
    const target = Math.max(0, Number(seconds) || 0);
    if (this.mode === "youtube" && this.ytReady) {
      this.ytPlayer.seekTo(target, true);
    } else if (this.mode === "local") {
      this.localEl.currentTime = target;
    }
  }

  getCurrentTime() {
    if (this.mode === "youtube" && this.ytReady && typeof this.ytPlayer.getCurrentTime === "function") {
      return Number(this.ytPlayer.getCurrentTime()) || 0;
    }
    if (this.mode === "local") {
      return Number(this.localEl.currentTime) || 0;
    }
    return 0;
  }

  getDuration() {
    if (this.mode === "youtube" && this.ytReady && typeof this.ytPlayer.getDuration === "function") {
      return Number(this.ytPlayer.getDuration()) || 0;
    }
    if (this.mode === "local") {
      return Number(this.localEl.duration) || 0;
    }
    return 0;
  }

  setPlaybackRate(rate) {
    if (this.mode === "youtube" && this.ytReady && typeof this.ytPlayer.setPlaybackRate === "function") {
      this.ytPlayer.setPlaybackRate(rate);
    } else if (this.mode === "local") {
      this.localEl.playbackRate = rate;
    }
  }
}
