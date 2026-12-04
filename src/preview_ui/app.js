(function () {
  const stageEl = document.getElementById("broadcast-stage");
  const gameColumnEl = document.getElementById("game-column");
  const showdownFrameEl = document.getElementById("showdown-frame");
  const gameFeedEl = document.getElementById("game-feed");
  const speakerTagEl = document.getElementById("speaker-tag");
  const actionPillEl = document.getElementById("action-pill");
  const subtitleEl = document.getElementById("subtitle-text");
  const subtitleViEl = document.getElementById("subtitle-vi-text");
  const vtuberStatusLabelEl = document.getElementById("vtuber-status-label");
  const vtuberRigEl = document.getElementById("vtuber-rig");
  const demoDrawerEl = document.getElementById("demo-drawer");

  const ALL_MOODS = ["idle", "thinking", "hype", "panic", "smug", "salty", "ko"];
  const CORE_MOODS = ["idle", "thinking", "hype", "panic"];
  const MOOD_FALLBACK = {
    smug: "hype",
    salty: "panic",
    ko: "panic",
    thinking: "idle",
    hype: "idle",
    panic: "idle",
  };

  const missingSprites = new Set();
  let demoOverride = false;
  let currentMood = "idle";
  let fullThought = "Live on air everyone! Let's jump into Showdown and see what our opponents bring today.";
  let pendingThought = null;
  let fullSubtitleVi = "";
  let pendingSubtitleVi = "";
  let revealedChars = fullThought.length;
  let lastTypeTick = performance.now();
  let thoughtShownAt = performance.now();
  const MIN_SUBTITLE_DWELL_MS = 1400;

  function resolveSpriteMood(mood) {
    let cur = ALL_MOODS.includes(mood) ? mood : "idle";
    const visited = new Set();
    while (missingSprites.has(cur) && !visited.has(cur)) {
      visited.add(cur);
      cur = MOOD_FALLBACK[cur] || "idle";
    }
    return cur;
  }

  function setMoodSprite(mood) {
    const clean = ALL_MOODS.includes(mood) ? mood : "idle";
    currentMood = clean;
    stageEl.dataset.mood = clean;
    const spriteMood = resolveSpriteMood(clean);
    for (const m of ALL_MOODS) {
      const el = document.getElementById(`sprite-${m}`);
      if (el) el.classList.toggle("active", m === spriteMood);
    }
  }

  window.markSpriteMissing = function (mood) {
    missingSprites.add(mood);
    if (CORE_MOODS.every((m) => missingSprites.has(m))) {
      vtuberRigEl.classList.add("use-fallback");
    }
    setMoodSprite(currentMood);
  };

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function highlightSubtitle(text) {
    let html = escapeHtml(text);
    html = html.replace(/\b(x4|x2|TERA|STAB|OHKO|2HKO|EZ|9000 IQ)\b/gi, '<span class="kw-gold">$1</span>');
    html = html.replace(/(MIỄN NHIỄM|KHẮC HỆ|Choice Scarf|Air Balloon|Levitate|Aria|BỔN AI|NON LẮM|BẮT BÀI)/gi, '<span class="kw-cyan">$1</span>');
    html = html.replace(/(CHIẾN THẮNG|THẮNG|HẠ GỤC|CHỐT ĐƠN|CHUẨN BÀI|OUTPLAY)/gi, '<span class="kw-green">$1</span>');
    html = html.replace(/(NGUY HIỂM|THUA|HOẢNG|TOANG|CĂNG QUÁ|LỖI SERVER|NHÁP|BAY MÀU|404|SẬP NGUỒN|\bLAG\b|\bCAY\b)/gi, '<span class="kw-red">$1</span>');
    return html;
  }

  function formatActionLabel(raw) {
    const clean = String(raw || "").trim();
    if (!clean) return "READY";
    if (clean.startsWith("move:")) return clean.slice(5).toUpperCase();
    if (clean.startsWith("switch:")) return "SWITCH " + clean.slice(7).toUpperCase();
    return clean.toUpperCase();
  }

  function applySubtitleVi(viText) {
    if (!subtitleViEl) return;
    const clean = String(viText || "").trim();
    if (clean && clean !== fullThought) {
      subtitleViEl.textContent = clean;
      subtitleViEl.classList.add("visible");
    } else {
      subtitleViEl.textContent = "";
      subtitleViEl.classList.remove("visible");
    }
  }

  function applyState(st) {
    if (!st) return;
    const status = String(st.status || "PLAYING").toUpperCase();
    stageEl.dataset.status = status;

    const charName = st.character_name ? String(st.character_name).toUpperCase() : "ARIA";
    if (st.character_name) {
      speakerTagEl.textContent = charName;
    }

    const moodVal = st.mood || "idle";
    setMoodSprite(moodVal);
    if (vtuberStatusLabelEl) {
      vtuberStatusLabelEl.textContent = `${charName} • ${String(moodVal).toUpperCase()}`;
    }

    if (st.last_action) {
      actionPillEl.textContent = formatActionLabel(st.last_action);
    } else if (status === "THINKING" || status === "DEEP-THINK") {
      actionPillEl.textContent = "THINKING...";
    }

    const nextThought = String(st.thought || "").trim();
    const nextVi = String(st.subtitle_vi || "").trim();
    if (nextThought && nextThought !== fullThought) {
      const now = performance.now();
      const finishedCurrent = revealedChars >= fullThought.length;
      const dwelledEnough = (now - thoughtShownAt) >= MIN_SUBTITLE_DWELL_MS;
      const urgentStatus = status === "WON" || status === "LOST";
      if (urgentStatus || (finishedCurrent && dwelledEnough)) {
        fullThought = nextThought;
        fullSubtitleVi = nextVi;
        pendingThought = null;
        pendingSubtitleVi = "";
        revealedChars = 0;
        thoughtShownAt = now;
        applySubtitleVi(fullSubtitleVi);
      } else {
        pendingThought = nextThought;
        pendingSubtitleVi = nextVi;
      }
    } else if (nextVi && nextVi !== fullSubtitleVi && !pendingThought) {
      fullSubtitleVi = nextVi;
      applySubtitleVi(fullSubtitleVi);
    }
  }

  // Smooth 60fps typewriter + speaking bounce with readable dwell pacing
  function tickAnimation(now) {
    if (revealedChars < fullThought.length) {
      if (now - lastTypeTick >= 24) {
        revealedChars = Math.min(fullThought.length, revealedChars + 2);
        lastTypeTick = now;
      }
      vtuberRigEl.classList.add("speaking");
    } else {
      vtuberRigEl.classList.remove("speaking");
      if (pendingThought && (now - thoughtShownAt) >= MIN_SUBTITLE_DWELL_MS) {
        fullThought = pendingThought;
        fullSubtitleVi = pendingSubtitleVi;
        pendingThought = null;
        pendingSubtitleVi = "";
        revealedChars = 0;
        thoughtShownAt = now;
        lastTypeTick = now;
        applySubtitleVi(fullSubtitleVi);
      }
    }
    subtitleEl.innerHTML = highlightSubtitle(fullThought.slice(0, revealedChars));
    requestAnimationFrame(tickAnimation);
  }
  requestAnimationFrame(tickAnimation);

  async function fetchJsonSafe(res) {
    try { return await res.json(); } catch (_) { return null; }
  }

  // Poll backend state every 200ms
  async function pollState() {
    if (!demoOverride) {
      try {
        const res = await fetch("/api/state", { cache: "no-store" });
        if (res.ok) {
          const data = await fetchJsonSafe(res);
          if (data) applyState(data);
        }
      } catch (_) {
        // Ignore transient network errors while server starts/restarts
      }
    }
    setTimeout(pollState, 200);
  }
  pollState();

  window.toggleDemoDrawer = function () {
    const open = demoDrawerEl.classList.toggle("open");
    demoDrawerEl.setAttribute("aria-hidden", open ? "false" : "true");
  };

  window.toggleSound = function () {
    if (showdownFrameEl && showdownFrameEl.contentWindow) {
      showdownFrameEl.contentWindow.postMessage({ type: "toggleMute" }, "*");
    }
  };

  window.toggleGameMode = function () {
    const isMjpeg = gameColumnEl.classList.toggle("mjpeg-mode");
    if (isMjpeg && gameFeedEl) {
      gameFeedEl.src = "/game.mjpg?t=" + Date.now();
    }
  };

  window.reloadFeed = function () {
    if (gameColumnEl.classList.contains("mjpeg-mode") && gameFeedEl) {
      gameFeedEl.src = "/game.mjpg?t=" + Date.now();
    } else if (showdownFrameEl) {
      showdownFrameEl.src = "/showdown-stage?t=" + Date.now();
    }
  };

  window.toggleFullscreen = function () {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen?.();
    } else {
      document.exitFullscreen?.();
    }
  };

  window.resumeLive = function () {
    demoOverride = false;
  };

  window.triggerDemo = function (mood) {
    demoOverride = true;
    const samples = {
      idle: {
        status: "PLAYING",
        mood: "idle",
        last_action: "move:thunderbolt",
        thought: "Keeping things steady here while we see what switch-in they want to reveal next.",
        subtitle_vi: "Giữ nhịp ổn áp trước đã, xem bên kia định tung con nào ra tiếp theo nào!",
      },
      thinking: {
        status: "THINKING",
        mood: "thinking",
        last_action: "THINKING...",
        thought: "Hold on chat, checking if that lead is holding Choice Scarf before I lock my move.",
        subtitle_vi: "Khoan đã cả nhà, để tui soi xem con kia có cầm Choice Scarf không rồi chốt nước!",
      },
      hype: {
        status: "PLAYING",
        mood: "hype",
        last_action: "move:icebeam+tera",
        thought: "Boom! Locking in that super-effective Ice Beam for a huge knockout!",
        subtitle_vi: "Bùng nổ luôn cả nhà ơi! Chốt hạ pha Ice Beam khắc hệ cực cháy!",
      },
      panic: {
        status: "PLAYING",
        mood: "panic",
        last_action: "switch:corviknight",
        thought: "Whoa, 18% HP left?! Switching out right now before things get ugly!",
        subtitle_vi: "Ối còn 18% máu thôi hả?! Rút lẹ về giữ quân trước khi toang!",
      },
      smug: {
        status: "PLAYING",
        mood: "smug",
        last_action: "move:protect",
        thought: "Read that switch like an open book, chat — free momentum for us!",
        subtitle_vi: "Đọc bài gọn ơ luôn cả nhà ạ, lấy lại nhịp ép sân miễn phí!",
      },
      salty: {
        status: "PLAYING",
        mood: "salty",
        last_action: "move:thunderbolt",
        thought: "Wait, how did that miss?! RNG is definitely messing with me today!",
        subtitle_vi: "Ủa sao lại hụt pha đó được chứ?! Nay RNG chơi tui rồi!",
      },
      ko: {
        status: "PLAYING",
        mood: "ko",
        last_action: "switch:garchomp",
        thought: "No way, our main sweeper just went down... time to regroup fast!",
        subtitle_vi: "Toang rồi cả nhà ơi, chủ lực vừa rụng mất tiêu, phải xoay bài gấp!",
      },
    };
    applyState({ character_name: "ARIA", ...samples[mood] });
  };

  document.addEventListener("keydown", (e) => {
    if (e.key === "d" || e.key === "D") window.toggleDemoDrawer();
    if (e.key === "m" || e.key === "M") window.toggleSound();
    if (e.key === "v" || e.key === "V") window.toggleGameMode();
    if (e.key === "f" || e.key === "F") window.toggleFullscreen();
    if (e.key === "r" || e.key === "R") window.reloadFeed();
  });
})();
