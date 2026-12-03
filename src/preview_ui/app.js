(function () {
  const stageEl = document.getElementById("broadcast-stage");
  const gameColumnEl = document.getElementById("game-column");
  const showdownFrameEl = document.getElementById("showdown-frame");
  const gameFeedEl = document.getElementById("game-feed");
  const speakerTagEl = document.getElementById("speaker-tag");
  const actionPillEl = document.getElementById("action-pill");
  const subtitleEl = document.getElementById("subtitle-text");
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
  let fullThought = "Hé lô mấy ông, bổn AI 9000 IQ lên sóng rồi đây, nay vào Showdown gáy ez cho cả nhà xem!";
  let pendingThought = null;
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
    if (!clean) return "SẴN SÀNG";
    if (clean.startsWith("move:")) return clean.slice(5).toUpperCase();
    if (clean.startsWith("switch:")) return "ĐỔI " + clean.slice(7).toUpperCase();
    return clean.toUpperCase();
  }

  function applyState(st) {
    if (!st) return;
    const status = String(st.status || "PLAYING").toUpperCase();
    stageEl.dataset.status = status;

    if (st.character_name) {
      speakerTagEl.textContent = String(st.character_name).toUpperCase();
    }

    setMoodSprite(st.mood || "idle");

    if (st.last_action) {
      actionPillEl.textContent = formatActionLabel(st.last_action);
    } else if (status === "THINKING" || status === "DEEP-THINK") {
      actionPillEl.textContent = "ĐANG TÍNH...";
    }

    const nextThought = String(st.thought || "").trim();
    if (nextThought && nextThought !== fullThought) {
      const now = performance.now();
      const finishedCurrent = revealedChars >= fullThought.length;
      const dwelledEnough = (now - thoughtShownAt) >= MIN_SUBTITLE_DWELL_MS;
      const urgentStatus = status === "WON" || status === "LOST";
      if (urgentStatus || (finishedCurrent && dwelledEnough)) {
        fullThought = nextThought;
        pendingThought = null;
        revealedChars = 0;
        thoughtShownAt = now;
      } else {
        pendingThought = nextThought;
      }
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
        pendingThought = null;
        revealedChars = 0;
        thoughtShownAt = now;
        lastTypeTick = now;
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
        thought: "Ổn áp nha mấy ông, để bổn AI coi đối thủ định giở trò gì tiếp theo nè!",
      },
      thinking: {
        status: "THINKING",
        mood: "thinking",
        last_action: "ĐANG TÍNH...",
        thought: "Khoan nha cả nhà... não 9000 IQ đang quét kèo Choice Scarf, chờ tui một giây!",
      },
      hype: {
        status: "PLAYING",
        mood: "hype",
        last_action: "move:icebeam+tera",
        thought: "Chốt đơn Ice Beam x4 cực cháy luôn mấy ông ơi, ez game chuẩn bài chưa!",
      },
      panic: {
        status: "PLAYING",
        mood: "panic",
        last_action: "switch:corviknight",
        thought: "Ối toang rồi mấy ông ơi còn 18% HP! Căng quá chắc lỗi server chứ tui không yếu!",
      },
      smug: {
        status: "PLAYING",
        mood: "smug",
        last_action: "move:protect",
        thought: "9000 IQ bắt bài gọn ơ luôn mấy ông ạ, bổn AI chấp luôn lượt này, non lắm!",
      },
      salty: {
        status: "PLAYING",
        mood: "salty",
        last_action: "move:thunderbolt",
        thought: "Ván này nháp thôi cả nhà ơi! Nãy lag với RNG chơi hèn chứ tui chưa thua đâu!",
      },
      ko: {
        status: "PLAYING",
        mood: "ko",
        last_action: "switch:garchomp",
        thought: "404 não bổn AI quá nhiệt rồi mấy ông ơi, con cưng bay màu mất tiêu rồi!",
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
