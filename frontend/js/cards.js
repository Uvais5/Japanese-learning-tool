/**
 * Phrase-card renderer (<ruby> furigana, romaji, gloss) and high-FPS sync loop.
 */
export class PhraseCardController {
  constructor({ feedEl, recenterBtn, onSeek, onTokenInspect, onActiveSentenceChange }) {
    this.feedEl = feedEl;
    this.recenterBtn = recenterBtn;
    this.onSeek = onSeek;
    this.onTokenInspect = onTokenInspect;
    this.onActiveSentenceChange = onActiveSentenceChange;

    this.sentences = [];
    this.cardEls = [];
    this.activeSentenceIdx = -1;
    this.activeTokenEl = null;

    this.userScrollingUntil = 0;
    this._programmaticScroll = false;

    this.feedEl.addEventListener("wheel", () => this._markManualScroll(), { passive: true });
    this.feedEl.addEventListener("touchstart", () => this._markManualScroll(), { passive: true });
    this.recenterBtn.addEventListener("click", () => {
      this.userScrollingUntil = 0;
      this.recenterBtn.classList.add("hidden");
      this._scrollActiveToCenter(true);
    });
  }

  _markManualScroll() {
    if (this._programmaticScroll) return;
    this.userScrollingUntil = performance.now() + 3500;
    if (this.activeSentenceIdx >= 0) {
      this.recenterBtn.classList.remove("hidden");
    }
  }

  render(sentences) {
    this.sentences = sentences || [];
    this.cardEls = [];
    this.activeSentenceIdx = -1;
    this.activeTokenEl = null;
    this.feedEl.innerHTML = "";

    if (!this.sentences.length) {
      this.feedEl.innerHTML = `<div class="empty-feed-state"><p>No Japanese speech segments detected in this video.</p></div>`;
      return;
    }

    const fragment = document.createDocumentFragment();

    this.sentences.forEach((sentence, sIdx) => {
      const card = document.createElement("article");
      card.className = "phrase-card";
      card.dataset.index = String(sIdx);
      card.dataset.start = String(sentence.start);
      card.dataset.end = String(sentence.end);

      const tokensRow = document.createElement("div");
      tokensRow.className = "tokens-row";

      (sentence.tokens || []).forEach((tok) => {
        const tokenEl = document.createElement("span");
        tokenEl.className = "token";
        tokenEl.dataset.start = String(tok.start);
        tokenEl.dataset.end = String(tok.end);

        const pill = document.createElement("span");
        pill.className = "token-pill";

        const romajiEl = document.createElement("span");
        romajiEl.className = "romaji";
        romajiEl.textContent = tok.romaji || "";
        pill.appendChild(romajiEl);

        const rubyEl = document.createElement("ruby");
        rubyEl.appendChild(document.createTextNode(tok.surface));
        const showRt = tok.has_kanji && tok.hiragana && tok.hiragana !== tok.surface;
        if (showRt) {
          const rtEl = document.createElement("rt");
          rtEl.textContent = tok.hiragana;
          rubyEl.appendChild(rtEl);
        }
        pill.appendChild(rubyEl);
        tokenEl.appendChild(pill);

        const glossEl = document.createElement("span");
        glossEl.className = "gloss";
        glossEl.textContent = tok.gloss || "";
        tokenEl.appendChild(glossEl);

        tokenEl.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.onSeek(tok.start, true);
          this.onTokenInspect(tok);
        });

        tokensRow.appendChild(tokenEl);
      });

      card.appendChild(tokensRow);

      const translationEl = document.createElement("div");
      translationEl.className = "sentence-translation";
      translationEl.textContent = sentence.translation_en || "";
      card.appendChild(translationEl);

      card.addEventListener("click", () => {
        this.userScrollingUntil = 0;
        this.onSeek(sentence.start, true);
      });

      fragment.appendChild(card);
      this.cardEls.push(card);
    });

    this.feedEl.appendChild(fragment);
  }

  getActiveSentence() {
    if (this.activeSentenceIdx >= 0 && this.activeSentenceIdx < this.sentences.length) {
      return this.sentences[this.activeSentenceIdx];
    }
    return null;
  }

  getSentenceAt(index) {
    return this.sentences[index] || null;
  }

  sync(currentTime) {
    if (!this.sentences.length) return;

    // Locate active sentence card
    let nextIdx = -1;
    for (let i = 0; i < this.sentences.length; i++) {
      const s = this.sentences[i];
      if (currentTime >= s.start - 0.08 && currentTime <= s.end + 0.12) {
        nextIdx = i;
        break;
      }
    }

    // If between sentences, keep the closest just-passed card softly active until next starts
    if (nextIdx === -1) {
      for (let i = this.sentences.length - 1; i >= 0; i--) {
        if (currentTime >= this.sentences[i].start) {
          nextIdx = i;
          break;
        }
      }
      if (nextIdx === -1) nextIdx = 0;
    }

    if (nextIdx !== this.activeSentenceIdx) {
      if (this.activeSentenceIdx >= 0 && this.cardEls[this.activeSentenceIdx]) {
        this.cardEls[this.activeSentenceIdx].classList.remove("active-card");
      }
      this.activeSentenceIdx = nextIdx;
      const activeCard = this.cardEls[nextIdx];
      if (activeCard) {
        activeCard.classList.add("active-card");
        this._scrollActiveToCenter(false);
      }
      this.onActiveSentenceChange(this.sentences[nextIdx], nextIdx);
    }

    // Locate active token inside the active card
    const activeCard = this.cardEls[this.activeSentenceIdx];
    let nextTokenEl = null;
    if (activeCard) {
      const tokenEls = activeCard.querySelectorAll(".token");
      for (const el of tokenEls) {
        const tStart = Number(el.dataset.start);
        const tEnd = Number(el.dataset.end);
        if (currentTime >= tStart - 0.04 && currentTime <= tEnd + 0.08) {
          nextTokenEl = el;
          break;
        }
      }
    }

    if (nextTokenEl !== this.activeTokenEl) {
      if (this.activeTokenEl) {
        this.activeTokenEl.classList.remove("active-token");
      }
      this.activeTokenEl = nextTokenEl;
      if (this.activeTokenEl) {
        this.activeTokenEl.classList.add("active-token");
      }
    }
  }

  _scrollActiveToCenter(force) {
    const activeCard = this.cardEls[this.activeSentenceIdx];
    if (!activeCard) return;
    if (!force && performance.now() < this.userScrollingUntil) return;

    this.recenterBtn.classList.add("hidden");
    this._programmaticScroll = true;
    activeCard.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => {
      this._programmaticScroll = false;
    }, 450);
  }
}
