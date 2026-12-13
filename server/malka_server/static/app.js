(() => {
  "use strict";

  const view = document.getElementById("view");
  const backBtn = document.getElementById("backBtn");
  const themeBtn = document.getElementById("themeBtn");
  const themeIcon = document.getElementById("themeIcon");
  const player = document.getElementById("player");
  const audio = document.getElementById("audio");
  const seek = document.getElementById("seek");
  const timeNow = document.getElementById("timeNow");
  const timeTotal = document.getElementById("timeTotal");
  const playBtn = document.getElementById("playBtn");
  const playIcon = document.getElementById("playIcon");
  const prevBtn = document.getElementById("prevBtn");
  const nextBtn = document.getElementById("nextBtn");
  const playerCover = document.getElementById("playerCover");
  const playerTitle = document.getElementById("playerTitle");
  const playerArtist = document.getElementById("playerArtist");
  const toastEl = document.getElementById("toast");

  const state = {
    tab: "albums",
    back: null,
    queue: [],
    index: -1,
    current: null,
    dragging: false,
    artists: [],
    genres: [],
  };

  const playSvg = '<path d="M8 5v14l11-7z"/>';
  const pauseSvg = '<path d="M6 5h4v14H6zM14 5h4v14h-4z"/>';

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------
  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  function fmtDuration(seconds) {
    const value = Number(seconds) || 0;
    if (!value) return "";
    const total = Math.round(value);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function initials(name) {
    const words = String(name || "").trim().split(/\s+/).filter(Boolean);
    if (!words.length) return "?";
    if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
    return (words[0][0] + words[words.length - 1][0]).toUpperCase();
  }

  function toast(message) {
    toastEl.textContent = message;
    toastEl.classList.remove("hidden");
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => toastEl.classList.add("hidden"), 3200);
  }

  async function api(path) {
    const response = await fetch(path, { headers: { Accept: "application/json" } });
    if (response.status === 401) {
      location.href = "/login";
      throw new Error("unauthorized");
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  function hydrateCovers(root = document) {
    root.querySelectorAll("[data-cover]").forEach((element) => {
      const url = element.getAttribute("data-cover");
      const fallback = element.getAttribute("data-fallback") || "♪";
      if (!url) {
        element.textContent = fallback;
        element.classList.add("cover-emoji");
        return;
      }
      const image = document.createElement("img");
      image.alt = "";
      image.loading = "lazy";
      image.addEventListener("error", () => {
        image.remove();
        element.textContent = fallback;
        element.classList.add("cover-emoji");
      });
      image.src = url;
      element.appendChild(image);
    });
  }

  function coverMarkup(url, fallback, className = "cover") {
    return `<div class="${className}" data-cover="${esc(url || "")}" data-fallback="${esc(fallback)}"></div>`;
  }

  // ------------------------------------------------------------------
  // Theme
  // ------------------------------------------------------------------
  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("malka-theme", theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "light" ? "#f6f8fa" : "#0d1117");
    themeIcon.innerHTML = theme === "light"
      ? '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'
      : '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>';
  }

  // ------------------------------------------------------------------
  // Album cards / lists
  // ------------------------------------------------------------------
  function albumCard(album) {
    const sub = [album.display_artist, album.year].filter(Boolean).join(" · ");
    return `<button class="album-card" data-album="${esc(album.id)}">
      ${coverMarkup(album.cover_url, "♪")}
      <div class="card-title">${esc(album.album)}</div>
      <div class="card-sub">${esc(sub)}</div>
    </button>`;
  }

  function albumGrid(albums) {
    if (!albums.length) return '<div class="empty">Пока ничего нет</div>';
    return `<div class="album-grid">${albums.map(albumCard).join("")}</div>`;
  }

  function bindAlbums(root, back = null) {
    root.querySelectorAll("[data-album]").forEach((element) => {
      element.addEventListener("click", () => openAlbum(element.dataset.album, back));
    });
  }

  function renderRoot(title, subtitle, content) {
    view.innerHTML = `
      <h1>${esc(title)}</h1>
      <p class="muted small">${esc(subtitle)}</p>
      <div style="height:14px"></div>
      ${content}`;
    hydrateCovers(view);
  }

  function setBack(callback) {
    state.back = callback;
    backBtn.classList.toggle("hidden", !callback);
  }

  backBtn.addEventListener("click", () => {
    if (state.back) state.back();
  });

  // ------------------------------------------------------------------
  // Root tabs
  // ------------------------------------------------------------------
  async function loadTab(tab) {
    state.tab = tab;
    setBack(null);
    document.querySelectorAll(".tab").forEach((element) => {
      element.classList.toggle("active", element.dataset.tab === tab);
    });
    view.innerHTML = '<div class="loading">Загрузка…</div>';
    try {
      if (tab === "artists") {
        const data = await api("/api/artists");
        state.artists = data.artists;
        const rows = data.artists.map((artist) => `
          <button class="artist-row" data-artist="${esc(artist.name)}">
            ${coverMarkup(artist.image_url, artist.initials, "avatar")}
            <span class="row-text">
              <span class="row-title">${esc(artist.name)}</span>
              <span class="row-sub">${artist.album_count} альб. · ${artist.track_count} трек.</span>
            </span>
          </button>`).join("");
        view.innerHTML = `<h1>Артисты</h1><p class="muted small">${data.artists.length}</p>
          <div style="height:12px"></div>
          <div class="artist-list">${rows || '<div class="empty">Пока ничего нет</div>'}</div>`;
        hydrateCovers(view);
        view.querySelectorAll("[data-artist]").forEach((element) => {
          element.addEventListener("click", () => openArtist(element.dataset.artist));
        });
      } else if (tab === "albums") {
        const data = await api("/api/albums");
        renderRoot("Альбомы", `${data.albums.length} шт.`, albumGrid(data.albums));
        bindAlbums(view, () => loadTab("albums"));
      } else if (tab === "genres") {
        const data = await api("/api/genres");
        state.genres = data.genres;
        const rows = data.genres.map((genre) => `
          <button class="genre-row" data-genre="${esc(genre.name)}">
            ${coverMarkup(genre.cover_url, "♪", "avatar")}
            <span class="row-text">
              <span class="row-title">${esc(genre.name)}</span>
              <span class="row-sub">${genre.album_count} альб. · ${genre.track_count} трек.</span>
            </span>
          </button>`).join("");
        view.innerHTML = `<h1>Жанры</h1><p class="muted small">${data.genres.length}</p>
          <div style="height:12px"></div>
          <div class="genre-list">${rows || '<div class="empty">Пока ничего нет</div>'}</div>`;
        hydrateCovers(view);
        view.querySelectorAll("[data-genre]").forEach((element) => {
          element.addEventListener("click", () => openGenre(element.dataset.genre));
        });
      } else if (tab === "playlists") {
        const data = await api("/api/playlists");
        const rows = data.playlists.map((playlist) => `
          <button class="playlist-row" data-playlist="${esc(playlist.uid)}">
            ${coverMarkup(playlist.cover_url, "♪", "avatar")}
            <span class="row-text">
              <span class="row-title">${esc(playlist.name)}</span>
              <span class="row-sub">${playlist.track_count} трек.</span>
            </span>
          </button>`).join("");
        view.innerHTML = `<h1>Плейлисты</h1><p class="muted small">${data.playlists.length}</p>
          <div style="height:12px"></div>
          <div class="playlist-list">${rows || '<div class="empty">Пока ничего нет</div>'}</div>`;
        hydrateCovers(view);
        view.querySelectorAll("[data-playlist]").forEach((element) => {
          element.addEventListener("click", () => openPlaylist(element.dataset.playlist));
        });
      }
    } catch (error) {
      if (String(error.message) !== "unauthorized") {
        view.innerHTML = '<div class="empty">Не удалось загрузить данные</div>';
      }
    }
  }

  // ------------------------------------------------------------------
  // Detail pages
  // ------------------------------------------------------------------
  function trackRow(track, index) {
    const active = state.current && state.current.id === track.id ? " active" : "";
    const disabled = track.stream_url ? "" : " unplayable";
    const number = String(track.track_no || index + 1).padStart(2, "0");
    return `<button class="track-row${active}${disabled}" data-index="${index}"
        data-track-id="${esc(track.id || "")}" ${track.stream_url ? "" : "disabled"}>
      <span class="track-num">${esc(number)}</span>
      <span class="track-text">
        <span class="track-title">${esc(track.title)}</span>
        <span class="track-sub">${esc(track.artist || "")}</span>
      </span>
      <span class="track-dur">${fmtDuration(track.duration)}</span>
    </button>`;
  }

  function renderTracks(tracks) {
    if (!tracks.length) return '<div class="empty">Треков нет</div>';
    return `<div class="tracklist">${tracks.map(trackRow).join("")}</div>`;
  }

  function bindTracks(tracks) {
    view.querySelectorAll(".track-row").forEach((element) => {
      element.addEventListener("click", () => {
        const index = Number(element.dataset.index);
        if (Number.isInteger(index) && tracks[index] && tracks[index].stream_url) {
          playQueue(tracks, index);
        }
      });
    });
  }

  function detailHero({ cover, title, subtitle, playAll }) {
    return `<section class="hero">
      ${coverMarkup(cover, "♪", "hero-cover")}
      <div class="hero-info">
        <h1>${esc(title)}</h1>
        <div class="hero-sub">${esc(subtitle)}</div>
        ${playAll ? '<button class="primary-btn" id="playAllBtn">▶ Слушать</button>' : ""}
      </div>
    </section>`;
  }

  function renderDetail({ cover, title, subtitle, tracks, playAll = true }) {
    view.innerHTML = detailHero({ cover, title, subtitle, playAll }) + renderTracks(tracks);
    hydrateCovers(view);
    bindTracks(tracks);
    const playAllBtn = document.getElementById("playAllBtn");
    if (playAllBtn) {
      playAllBtn.addEventListener("click", () => {
        const index = tracks.findIndex((track) => track.stream_url);
        if (index >= 0) playQueue(tracks, index);
      });
    }
  }

  async function openAlbum(id, back = null) {
    setBack(back || (() => loadTab(state.tab)));
    view.innerHTML = '<div class="loading">Загрузка…</div>';
    try {
      const album = await api(`/api/albums/${encodeURIComponent(id)}`);
      const subtitle = [album.display_artist, album.year].filter(Boolean).join(" · ");
      renderDetail({
        cover: album.cover_url,
        title: album.album,
        subtitle,
        tracks: album.tracks,
      });
    } catch {
      view.innerHTML = '<div class="empty">Альбом не найден</div>';
    }
  }

  async function openArtist(name) {
    setBack(() => loadTab("artists"));
    view.innerHTML = '<div class="loading">Загрузка…</div>';
    try {
      const data = await api(`/api/artists/albums?name=${encodeURIComponent(name)}`);
      const artist = state.artists.find((item) => item.name === name);
      view.innerHTML = `${detailHero({
        cover: artist ? artist.image_url : null,
        title: name,
        subtitle: `${data.albums.length} альбомов`,
        playAll: false,
      })}${albumGrid(data.albums)}`;
      hydrateCovers(view);
      bindAlbums(view, () => openArtist(name));
    } catch {
      view.innerHTML = '<div class="empty">Артист не найден</div>';
    }
  }

  async function openGenre(name) {
    setBack(() => loadTab("genres"));
    view.innerHTML = '<div class="loading">Загрузка…</div>';
    try {
      const data = await api(`/api/genres/albums?name=${encodeURIComponent(name)}`);
      const genre = state.genres.find((item) => item.name === name);
      view.innerHTML = `${detailHero({
        cover: genre ? genre.cover_url : null,
        title: name,
        subtitle: `${data.albums.length} альбомов`,
        playAll: false,
      })}${albumGrid(data.albums)}`;
      hydrateCovers(view);
      bindAlbums(view, () => openGenre(name));
    } catch {
      view.innerHTML = '<div class="empty">Жанр не найден</div>';
    }
  }

  async function openPlaylist(uid) {
    setBack(() => loadTab("playlists"));
    view.innerHTML = '<div class="loading">Загрузка…</div>';
    try {
      const playlist = await api(`/api/playlists/${encodeURIComponent(uid)}`);
      renderDetail({
        cover: playlist.cover_url,
        title: playlist.name,
        subtitle: `${playlist.track_count} треков`,
        tracks: playlist.tracks,
      });
    } catch {
      view.innerHTML = '<div class="empty">Плейлист не найден</div>';
    }
  }

  // ------------------------------------------------------------------
  // Player
  // ------------------------------------------------------------------
  function playQueue(tracks, index) {
    state.queue = tracks;
    state.index = -1;
    playAt(index);
  }

  function playAt(index) {
    if (index < 0 || index >= state.queue.length) return;
    let target = index;
    while (target < state.queue.length && !state.queue[target].stream_url) target += 1;
    if (target >= state.queue.length) {
      toast("Нет доступных треков");
      return;
    }
    state.index = target;
    const track = state.queue[target];
    state.current = track;
    audio.src = track.stream_url;
    audio.play().catch(() => toast("Браузер не смог запустить воспроизведение"));
    player.classList.remove("hidden");
    updatePlayer();
    updateActiveRows();
  }

  function updatePlayer() {
    const track = state.current;
    if (!track) return;
    playerTitle.textContent = track.title || "—";
    playerArtist.textContent = track.artist || "";
    playerCover.innerHTML = "";
    const image = document.createElement("img");
    if (track.cover_url) {
      image.alt = "";
      image.addEventListener("error", () => {
        image.remove();
        playerCover.textContent = "♪";
      });
      image.src = track.cover_url;
      playerCover.appendChild(image);
    } else {
      playerCover.textContent = "♪";
    }
    updatePlayIcon();
    if ("mediaSession" in navigator) {
      if (typeof MediaMetadata !== "undefined") {
        navigator.mediaSession.metadata = new MediaMetadata({
        title: track.title || "",
        artist: track.artist || "",
        album: track.album || "",
          artwork: track.cover_url ? [{ src: track.cover_url, sizes: "512x512" }] : [],
        });
      }
    }
  }

  function updatePlayIcon() {
    playIcon.innerHTML = audio.paused ? playSvg : pauseSvg;
  }

  function updateActiveRows() {
    view.querySelectorAll(".track-row").forEach((element) => {
      const active = state.current && element.dataset.trackId === state.current.id;
      element.classList.toggle("active", Boolean(active));
    });
  }

  function next() {
    let index = state.index + 1;
    while (index < state.queue.length && !state.queue[index].stream_url) index += 1;
    if (index >= state.queue.length) {
      audio.pause();
      return;
    }
    playAt(index);
  }

  function previous() {
    if (audio.currentTime > 3) {
      audio.currentTime = 0;
      return;
    }
    let index = state.index - 1;
    while (index >= 0 && !state.queue[index].stream_url) index -= 1;
    if (index >= 0) playAt(index);
  }

  playBtn.addEventListener("click", () => {
    if (!state.current) return;
    if (audio.paused) audio.play().catch(() => toast("Не удалось воспроизвести"));
    else audio.pause();
  });
  nextBtn.addEventListener("click", next);
  prevBtn.addEventListener("click", previous);

  audio.addEventListener("play", updatePlayIcon);
  audio.addEventListener("pause", updatePlayIcon);
  audio.addEventListener("ended", next);
  audio.addEventListener("loadedmetadata", () => {
    timeTotal.textContent = fmtDuration(audio.duration) || "0:00";
  });
  audio.addEventListener("timeupdate", () => {
    const duration = audio.duration || 0;
    if (!state.dragging && duration) {
      seek.value = String(Math.round((audio.currentTime / duration) * 1000));
    }
    timeNow.textContent = fmtDuration(audio.currentTime) || "0:00";
  });
  audio.addEventListener("error", () => {
    toast("Формат не поддерживается браузером");
  });
  seek.addEventListener("input", () => {
    state.dragging = true;
    if (audio.duration) {
      timeNow.textContent = fmtDuration((Number(seek.value) / 1000) * audio.duration) || "0:00";
    }
  });
  seek.addEventListener("change", () => {
    if (audio.duration) {
      audio.currentTime = (Number(seek.value) / 1000) * audio.duration;
    }
    state.dragging = false;
  });

  if ("mediaSession" in navigator) {
    navigator.mediaSession.setActionHandler("play", () => audio.play());
    navigator.mediaSession.setActionHandler("pause", () => audio.pause());
    navigator.mediaSession.setActionHandler("nexttrack", next);
    navigator.mediaSession.setActionHandler("previoustrack", previous);
  }

  // ------------------------------------------------------------------
  // Init
  // ------------------------------------------------------------------
  const storedTheme = localStorage.getItem("malka-theme") || "dark";
  applyTheme(storedTheme);

  themeBtn.addEventListener("click", () => {
    applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
  });

  document.querySelectorAll(".tab").forEach((element) => {
    element.addEventListener("click", () => loadTab(element.dataset.tab));
  });

  loadTab("albums");
})();
