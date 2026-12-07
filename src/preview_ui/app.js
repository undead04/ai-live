(function () {
  const stageEl = document.getElementById("broadcast-stage");
  const gameColumnEl = document.getElementById("game-column");
  const showdownFrameEl = document.getElementById("showdown-frame");
  const gameFeedEl = document.getElementById("game-feed");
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

  function applyState(st) {
    if (!st) return;
    const status = String(st.status || "PLAYING").toUpperCase();
    stageEl.dataset.status = status;

    const charName = st.character_name ? String(st.character_name).toUpperCase() : "ARIA";
    const moodVal = st.mood || "idle";
    setMoodSprite(moodVal);
    if (vtuberStatusLabelEl) {
      vtuberStatusLabelEl.textContent = `${charName} • ${String(moodVal).toUpperCase()}`;
    }
  }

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
      idle: { status: "PLAYING", mood: "idle" },
      thinking: { status: "THINKING", mood: "thinking" },
      hype: { status: "PLAYING", mood: "hype" },
      panic: { status: "PLAYING", mood: "panic" },
      smug: { status: "PLAYING", mood: "smug" },
      salty: { status: "PLAYING", mood: "salty" },
      ko: { status: "PLAYING", mood: "ko" },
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
