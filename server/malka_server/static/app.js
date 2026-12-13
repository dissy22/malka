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

  const nowPlaying = document.getElementById("nowPlaying");
  const npCollapse = document.getElementById("npCollapse");
  const npCover = document.getElementById("npCover");
  const npVideoBadge = document.getElementById("npVideoBadge");
  const npTitle = document.getElementById("npTitle");
  const npArtist = document.getElementById("npArtist");
  const npAlbum = document.getElementById("npAlbum");
  const npSeek = document.getElementById("npSeek");
  const npNow = document.getElementById("npNow");
  const npTotal = document.getElementById("npTotal");
  const npPlay = document.getElementById("npPlay");
  const npPlayIcon = document.getElementById("npPlayIcon");
  const npPrev = document.getElementById("npPrev");
  const npNext = document.getElementById("npNext");
  const npStop = document.getElementById("npStop");
  const npVolume = document.getElementById("npVolume");
  const npAdd = document.getElementById("npAdd");
  const npVideoPlay = document.getElementById("npVideoPlay");
  const npMore = document.getElementById("npMore");
  const npExtra = document.getElementById("npExtra");
  const dialogOverlay = document.getElementById("dialogOverlay");
  const dialogTitle = document.getElementById("dialogTitle");
  const dialogText = document.getElementById("dialogText");
  const dialogInput = document.getElementById("dialogInput");
  const dialogList = document.getElementById("dialogList");
  const dialogCancel = document.getElementById("dialogCancel");
  const dialogOk = document.getElementById("dialogOk");
  const videoOverlay = document.getElementById("videoOverlay");
  const video = document.getElementById("video");
  const videoClose = document.getElementById("videoClose");
  const videoTitle = document.getElementById("videoTitle");

  const state = {
    tab: "albums",
    back: null,
    queue: [],
    index: -1,
    current: null,
    dragging: false,
    artists: [],
    genres: [],
    npOpen: false,
    videoOpen: false,
    videoWasPlaying: false,
    videoPosition: 0,
    dragging: false,
    npDragging: false,
    currentPlaylistUid: null,
    dialogResolve: null,
    dialogMode: "text",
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
      location.href = "login";
      throw new Error("unauthorized");
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  async function apiPost(path, payload) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
    });
    if (response.status === 401) {
      location.href = "login";
      throw new Error("unauthorized");
    }
    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const body = await response.json();
        if (body && body.error) detail = body.error;
      } catch {
        /* ignore */
      }
      throw new Error(detail);
    }
    return response.json();
  }

  // ------------------------------------------------------------------
  // Dialogs
  // ------------------------------------------------------------------
  function closeDialog(value) {
    dialogOverlay.classList.add("hidden");
    const resolve = state.dialogResolve;
    state.dialogResolve = null;
    if (resolve) resolve(value);
  }

  function showTextDialog(title, label, initial = "") {
    return new Promise((resolve) => {
      state.dialogResolve = resolve;
      state.dialogMode = "text";
      dialogTitle.textContent = title;
      dialogText.textContent = label;
      dialogText.classList.remove("hidden");
      dialogInput.classList.remove("hidden");
      dialogInput.value = initial;
      dialogList.classList.add("hidden");
      dialogList.innerHTML = "";
      dialogOk.classList.remove("hidden");
      dialogCancel.textContent = "Отмена";
      dialogOverlay.classList.remove("hidden");
      setTimeout(() => dialogInput.focus(), 30);
    });
  }

  function showPlaylistChooser(playlists) {
    return new Promise((resolve) => {
      state.dialogResolve = resolve;
      state.dialogMode = "list";
      dialogTitle.textContent = "Добавить в плейлист";
      dialogText.textContent = "Выбери плейлист";
      dialogText.classList.remove("hidden");
      dialogInput.classList.add("hidden");
      dialogList.classList.remove("hidden");
      dialogOk.classList.add("hidden");
      dialogCancel.textContent = "Закрыть";
      const items = playlists.map((playlist) => `
        <button class="dialog-item" data-uid="${esc(playlist.uid)}">
          <span class="dialog-cover">${playlist.cover_url
            ? `<img src="${esc(playlist.cover_url)}" alt="">`
            : "♪"}</span>
          <span>
            <span class="dialog-item-title">${esc(playlist.name)}</span><br>
            <span class="dialog-item-sub">${playlist.track_count} трек.</span>
          </span>
        </button>`).join("");
      dialogList.innerHTML = `${items}
        <button class="dialog-item dialog-new" data-new="1">
          <span class="dialog-cover">＋</span>
          <span class="dialog-item-title">Новый плейлист</span>
        </button>`;
      dialogList.querySelectorAll("[data-uid]").forEach((element) => {
        element.addEventListener("click", () => closeDialog(element.dataset.uid));
      });
      dialogList.querySelector("[data-new]").addEventListener("click", () => closeDialog("__new__"));
      dialogOverlay.classList.remove("hidden");
    });
  }

  dialogCancel.addEventListener("click", () => closeDialog(null));
  dialogOk.addEventListener("click", () => closeDialog(dialogInput.value.trim() || null));
  dialogInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      closeDialog(dialogInput.value.trim() || null);
    }
  });
  dialogOverlay.addEventListener("click", (event) => {
    if (event.target === dialogOverlay) closeDialog(null);
  });

  async function createPlaylist(name) {
    const playlist = await apiPost("api/playlists", { name });
    toast(`Плейлист «${playlist.name}» создан`);
    return playlist;
  }

  async function addTrackToPlaylist(track, uid) {
    await apiPost(`api/playlists/${encodeURIComponent(uid)}/tracks`, {
      track_id: track.id,
    });
    toast("Трек добавлен в плейлист");
    if (state.currentPlaylistUid === uid) {
      await openPlaylist(uid, { keepBack: true });
    }
  }

  async function choosePlaylistForTrack(track) {
    if (!track || !track.id) return;
    let playlists = [];
    try {
      playlists = (await api("api/playlists")).playlists;
    } catch {
      toast("Не удалось загрузить плейлисты");
      return;
    }
    let uid = await showPlaylistChooser(playlists);
    if (uid === "__new__") {
      const name = await showTextDialog("Новый плейлист", "Название плейлиста");
      if (!name) return;
      try {
        const playlist = await createPlaylist(name);
        await addTrackToPlaylist(track, playlist.uid);
      } catch (error) {
        toast(`Не удалось создать плейлист: ${error.message}`);
      }
      return;
    }
    if (!uid) return;
    try {
      await addTrackToPlaylist(track, uid);
    } catch (error) {
      toast(`Не удалось добавить трек: ${error.message}`);
    }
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
        const data = await api("api/artists");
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
        const data = await api("api/albums");
        renderRoot("Альбомы", `${data.albums.length} шт.`, albumGrid(data.albums));
        bindAlbums(view, () => loadTab("albums"));
      } else if (tab === "genres") {
        const data = await api("api/genres");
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
        state.currentPlaylistUid = null;
        const data = await api("api/playlists");
        const rows = data.playlists.map((playlist) => `
          <button class="playlist-row" data-playlist="${esc(playlist.uid)}">
            ${coverMarkup(playlist.cover_url, "♪", "avatar")}
            <span class="row-text">
              <span class="row-title">${esc(playlist.name)}</span>
              <span class="row-sub">${playlist.track_count} трек.</span>
            </span>
          </button>`).join("");
        view.innerHTML = `<div class="section-head">
            <div><h1>Плейлисты</h1><p class="muted small">${data.playlists.length}</p></div>
            <button class="round-add" id="newPlaylistBtn" aria-label="Новый плейлист">＋</button>
          </div>
          <div style="height:12px"></div>
          <div class="playlist-list">${rows || '<div class="empty">Пока ничего нет</div>'}</div>`;
        hydrateCovers(view);
        view.querySelectorAll("[data-playlist]").forEach((element) => {
          element.addEventListener("click", () => openPlaylist(element.dataset.playlist));
        });
        document.getElementById("newPlaylistBtn").addEventListener("click", async () => {
          const name = await showTextDialog("Новый плейлист", "Название плейлиста");
          if (!name) return;
          try {
            await createPlaylist(name);
            await loadTab("playlists");
          } catch (error) {
            toast(`Не удалось создать плейлист: ${error.message}`);
          }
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
    const add = track.id
      ? `<button class="track-add" data-add="${index}" aria-label="Добавить в плейлист">＋</button>`
      : "";
    const artist = (track.artist || "").trim();
    const albumArtist = (track.album_artist || "").trim();
    const showArtist = artist && (
      !albumArtist || artist.toLocaleLowerCase() !== albumArtist.toLocaleLowerCase()
    );
    const video = track.video_url
      ? '<img class="video-icon" src="static/video.png" alt="video">'
      : "";
    return `<div class="track-row${active}${disabled}" data-index="${index}"
        data-track-id="${esc(track.id || "")}" role="button" tabindex="0">
      <span class="track-num">${esc(number)}</span>
      <span class="track-text">
        <span class="track-title">${esc(track.title)}</span>
        ${showArtist ? `<span class="track-sub">${esc(artist)}</span>` : ""}
      </span>
      ${add}
      <span class="track-dur">${video}${fmtDuration(track.duration)}</span>
    </div>`;
  }

  function renderTracks(tracks) {
    if (!tracks.length) return '<div class="empty">Треков нет</div>';
    return `<div class="tracklist">${tracks.map(trackRow).join("")}</div>`;
  }

  function bindTracks(tracks) {
    view.querySelectorAll(".track-row").forEach((element) => {
      const play = () => {
        const index = Number(element.dataset.index);
        if (Number.isInteger(index) && tracks[index] && tracks[index].stream_url) {
          playQueue(tracks, index);
          openNowPlaying();
        }
      };
      element.addEventListener("click", play);
      element.addEventListener("keydown", (event) => {
        if (event.target !== element) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          play();
        }
      });
    });
    view.querySelectorAll(".track-add").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        const index = Number(button.dataset.add);
        if (Number.isInteger(index) && tracks[index]) {
          choosePlaylistForTrack(tracks[index]);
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
        if (index >= 0) {
          playQueue(tracks, index);
          openNowPlaying();
        }
      });
    }
  }

  async function openAlbum(id, back = null) {
    setBack(back || (() => loadTab(state.tab)));
    view.innerHTML = '<div class="loading">Загрузка…</div>';
    try {
      const album = await api(`api/albums/${encodeURIComponent(id)}`);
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
      const data = await api(`api/artists/albums?name=${encodeURIComponent(name)}`);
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
      const data = await api(`api/genres/albums?name=${encodeURIComponent(name)}`);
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
    state.currentPlaylistUid = uid;
    setBack(() => loadTab("playlists"));
    view.innerHTML = '<div class="loading">Загрузка…</div>';
    try {
      const playlist = await api(`api/playlists/${encodeURIComponent(uid)}`);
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
    if (state.videoOpen) closeVideo(false);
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

  function setCoverImage(container, url, fallback) {
    container.querySelectorAll("img.cover-img, .cover-fallback").forEach((el) => el.remove());
    if (!url) {
      const placeholder = document.createElement("span");
      placeholder.className = "cover-fallback";
      placeholder.textContent = fallback;
      container.appendChild(placeholder);
      return;
    }
    const image = document.createElement("img");
    image.className = "cover-img";
    image.alt = "";
    image.addEventListener("error", () => {
      image.remove();
      const placeholder = document.createElement("span");
      placeholder.className = "cover-fallback";
      placeholder.textContent = fallback;
      container.appendChild(placeholder);
    });
    image.src = url;
    container.appendChild(image);
  }

  function updatePlayer() {
    const track = state.current;
    if (!track) return;
    playerTitle.textContent = track.title || "—";
    playerArtist.textContent = track.artist || "";
    npTitle.textContent = track.title || "—";
    npArtist.textContent = track.artist || "";
    npAlbum.textContent = [track.album, track.format].filter(Boolean).join(" · ");

    setCoverImage(playerCover, track.cover_url, "♪");
    setCoverImage(npCover, track.cover_url, "♪");

    const hasVideo = Boolean(track.video_url);
    npCover.classList.toggle("has-video", hasVideo);
    npVideoBadge.classList.toggle("hidden", !hasVideo);
    npVideoPlay.classList.toggle("hidden", !hasVideo);
    npCover.setAttribute(
      "aria-label",
      hasVideo ? "Открыть видео" : "Обложка трека"
    );

    updatePlayIcon();
    syncTimeUI();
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
    const icon = audio.paused ? playSvg : pauseSvg;
    playIcon.innerHTML = icon;
    npPlayIcon.innerHTML = icon;
  }

  function syncTimeUI() {
    const duration = audio.duration || 0;
    const progress = duration ? Math.round((audio.currentTime / duration) * 1000) : 0;
    if (!state.dragging) {
      seek.value = String(progress);
      npSeek.value = String(progress);
    }
    const now = fmtDuration(audio.currentTime) || "0:00";
    const total = fmtDuration(duration) || "0:00";
    timeNow.textContent = now;
    timeTotal.textContent = total;
    npNow.textContent = now;
    npTotal.textContent = total;
  }

  function openNowPlaying() {
    if (!state.current) return;
    state.npOpen = true;
    nowPlaying.classList.remove("hidden");
    nowPlaying.setAttribute("aria-hidden", "false");
    document.body.classList.add("np-open");
    updatePlayer();
  }

  function closeNowPlaying() {
    state.npOpen = false;
    nowPlaying.classList.add("hidden");
    nowPlaying.setAttribute("aria-hidden", "true");
    document.body.classList.remove("np-open");
  }

  function togglePlay() {
    if (!state.current) return;
    if (audio.paused) audio.play().catch(() => toast("Не удалось воспроизвести"));
    else audio.pause();
  }

  function stopPlayback() {
    if (state.videoOpen) closeVideo(false);
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    state.current = null;
    state.queue = [];
    state.index = -1;
    player.classList.add("hidden");
    closeNowPlaying();
    updatePlayIcon();
    updateActiveRows();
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

  // ------------------------------------------------------------------
  // Video
  // ------------------------------------------------------------------
  function openVideo() {
    const track = state.current;
    if (!track || !track.video_url) {
      toast("У этого трека нет видео");
      return;
    }
    state.videoWasPlaying = !audio.paused;
    state.videoPosition = audio.currentTime || 0;
    audio.pause();
    state.videoOpen = true;
    videoOverlay.classList.remove("hidden");
    videoTitle.textContent = `${track.title} — видео`;
    video.src = track.video_url;
    const startAt = state.videoPosition;
    const onMetadata = () => {
      video.removeEventListener("loadedmetadata", onMetadata);
      const duration = video.duration || 0;
      const position = duration ? Math.min(startAt, Math.max(0, duration - 0.1)) : startAt;
      try {
        video.currentTime = position;
      } catch {
        /* ignore */
      }
      video.play().catch(() => {
        toast("Браузер не смог запустить видео");
        closeVideo(false);
      });
    };
    video.addEventListener("loadedmetadata", onMetadata);
    video.load();
  }

  function closeVideo(resume = true) {
    if (!state.videoOpen) return;
    const position = Number.isFinite(video.currentTime) ? video.currentTime : state.videoPosition;
    state.videoOpen = false;
    video.pause();
    video.removeAttribute("src");
    video.load();
    videoOverlay.classList.add("hidden");
    if (state.current) {
      const duration = audio.duration || 0;
      const target = duration ? Math.min(position, Math.max(0, duration - 0.05)) : position;
      try {
        audio.currentTime = target;
      } catch {
        /* ignore */
      }
      if (resume && state.videoWasPlaying) {
        audio.play().catch(() => {});
      }
      syncTimeUI();
    }
  }

  // ------------------------------------------------------------------
  // Player events
  // ------------------------------------------------------------------
  playBtn.addEventListener("click", togglePlay);
  npPlay.addEventListener("click", togglePlay);
  nextBtn.addEventListener("click", next);
  npNext.addEventListener("click", next);
  prevBtn.addEventListener("click", previous);
  npPrev.addEventListener("click", previous);
  npStop.addEventListener("click", stopPlayback);
  npAdd.addEventListener("click", () => choosePlaylistForTrack(state.current));
  npCollapse.addEventListener("click", closeNowPlaying);
  npCover.addEventListener("click", openVideo);
  npVideoPlay.addEventListener("click", (event) => {
    event.stopPropagation();
    openVideo();
  });
  npMore.addEventListener("click", () => {
    const open = npExtra.classList.toggle("hidden") === false;
    npMore.classList.toggle("open", open);
    npMore.setAttribute("aria-expanded", open ? "true" : "false");
  });
  npCover.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openVideo();
    }
  });
  playerCover.addEventListener("click", openNowPlaying);
  document.querySelector(".player-meta").addEventListener("click", openNowPlaying);

  videoClose.addEventListener("click", () => closeVideo(true));
  video.addEventListener("ended", () => closeVideo(false));
  video.addEventListener("error", () => {
    toast("Формат видео не поддерживается браузером");
    closeVideo(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (state.videoOpen) closeVideo(true);
    else if (state.npOpen) closeNowPlaying();
  });

  audio.addEventListener("play", updatePlayIcon);
  audio.addEventListener("pause", updatePlayIcon);
  audio.addEventListener("ended", next);
  audio.addEventListener("loadedmetadata", syncTimeUI);
  audio.addEventListener("timeupdate", syncTimeUI);
  audio.addEventListener("error", () => {
    toast("Формат не поддерживается браузером");
  });

  npVolume.addEventListener("input", () => {
    audio.volume = Math.max(0, Math.min(1, Number(npVolume.value) / 100));
  });

  function bindSeek(input) {
    input.addEventListener("input", () => {
      state.dragging = true;
      const duration = audio.duration || 0;
      if (duration) {
        const value = (Number(input.value) / 1000) * duration;
        seek.value = input.value;
        npSeek.value = input.value;
        npNow.textContent = fmtDuration(value) || "0:00";
        timeNow.textContent = fmtDuration(value) || "0:00";
      }
    });
    input.addEventListener("change", () => {
      const duration = audio.duration || 0;
      if (duration) audio.currentTime = (Number(input.value) / 1000) * duration;
      state.dragging = false;
      syncTimeUI();
    });
  }
  bindSeek(seek);
  bindSeek(npSeek);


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
