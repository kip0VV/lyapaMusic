const baseTracks = [];
const defaults = {
  sameService: false,
  sameArtist: false,
  sameMood: false,
  excludeLiked: false,
  excludeSaved: false,
  downloadedOnly: false,
  waveLikes: true,
  waveDownloads: true,
  shortcut: {
    alt: true,
    ctrl: false,
    meta: false,
    shift: false,
    code: 'Space',
    key: ' '
  }
};
let stored = window.lyapaPreferences || {};
if (!window.lyapaNative) {
  try {
    stored = JSON.parse(localStorage.getItem('lyapa-v1') || '{}')
  } catch (e) {}
}
let settings = {
    ...defaults,
    ...stored.settings,
    ...(window.lyapaShortcut ? {
      shortcut: window.lyapaShortcut
    } : {})
  },
  tracks = baseTracks.map(t => ({
    ...t,
    ...(stored.tracks || []).find(x => x.id === t.id)
  }));
let level = window.lyapaInitialLevel || 1,
  source = 'Все',
  likesSource = 'Все',
  query = '',
  current = {
    id: 0,
    title: 'Выберите трек',
    artist: '',
    source: '',
    liked: false
  },
  paused = true,
  view = 'Поиск',
  connected = false,
  timer, capturing = false,
  waveSeed = 0,
  likesSort = stored.likesSort || 'newest',
  settingsTab = 'Основное',
  folderOrigin = 'library',
  queueOpen = false,
  queue = [],
  history = [];
const app = document.getElementById('app');
async function nativeMessage(message) {
  const handler = window.webkit?.messageHandlers?.lyapa;
  if (!handler) return {
    ok: true
  };
  return await handler.postMessage(message)
}
if (window.webkit?.messageHandlers?.lyapa) document.documentElement.classList.add('native');
async function applyShortcut(value) {
  const result = await nativeMessage({
    action: 'shortcut',
    shortcut: value
  });
  if (!result.ok) {
    openSettings();
    toast(result.error || 'Сочетание занято');
    return false
  }
  settings.shortcut = value;
  persist();
  render();
  openSettings();
  return true
}
async function resetShortcut() {
  await applyShortcut({
    ...defaults.shortcut
  })
}

function startCapture() {
  nativeMessage({
    action: 'capture',
    active: true
  }).catch(() => {});
  capturing = true;
  const el = document.getElementById('capture');
  el.textContent = 'Нажмите сочетание';
  document.getElementById('shortcut-help').textContent = 'Зажмите ⌥, ⌃ или ⌘ и нажмите клавишу. Esc — отмена.'
}

function persist() {
  const value = {
    settings,
    likesSort,
    localLikes: Object.fromEntries(tracks.filter(t => t.provider === 'local' && t.liked).map(t => [t.providerId, t.likedAt]))
  };
  stored = value;
  if (window.lyapaNative) {
    nativeMessage({
      action: 'preferences',
      value
    }).catch(() => toast('Не удалось сохранить настройки'))
  } else {
    try {
      localStorage.setItem('lyapa-v1', JSON.stringify(value))
    } catch (e) {
      toast('Не удалось сохранить настройки')
    }
  }
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  } [c]))
}

function toast(s) {
  let e = document.getElementById('toast');
  e.textContent = s;
  e.style.display = 'block';
  clearTimeout(timer);
  timer = setTimeout(() => e.style.display = 'none', 2400)
}

function shortcutLabel() {
  const h = settings.shortcut;
  return (h.ctrl ? '⌃ ' : '') + (h.alt ? '⌥ ' : '') + (h.shift ? '⇧ ' : '') + (h.meta ? '⌘ ' : '') + (h.code === 'Space' ? 'Space' : h.code.startsWith('Key') ? h.code.slice(3) : h.code.startsWith('Digit') ? h.code.slice(5) : h.key.toUpperCase())
}

function setLevel(n) {
  level = Math.min(2, Math.max(0, n));
  render();
  nativeMessage({
    action: 'level',
    ...(n === 0 && window.lyapaNative ? {snapshot: snapshotUI()} : {}),
    level
  }).catch(() => {})
}

function advance() {
  setLevel(level === 2 ? 0 : level + 1)
}

function chooseView(v) {
  view = v;
  query = '';
  searchResults = [];
  render();
  if (v === 'Лайкнутые' && window.MUZYCHKA_KEY && ymSession.status === 'connected' && Date.now() - lastLikesSync > 60000) importYandexLikes()
}
const audio = new Audio();
audio.preload = 'none';
let loadingTrack = false;
const remoteIds = new Map();
let nextTrackId = 10000,
  searchResults = [],
  searchTimer, searchAbort, searchStatus = '',
  searchErrors = {};

function upsert(t) {
  const provider = t.provider || 'yandex',
    key = provider + ':' + t.providerId;
  let id = remoteIds.get(key);
  if (!id) {
    id = nextTrackId++;
    remoteIds.set(key, id)
  }
  let existing = tracks.find(x => x.id === id);
  const values = {
    id,
    title: t.title,
    artist: t.artist,
    artistIds: t.artistIds || [],
    source: provider === 'local' ? 'На Mac' : 'Яндекс',
    saved: provider === 'local',
    liked: !!t.liked,
    likedAt: t.likedAt ? (typeof t.likedAt === 'number' ? t.likedAt : Date.parse(t.likedAt) || 0) : 0,
    real: true,
    provider,
    providerId: t.providerId,
    url: t.url || '',
    mood: '',
    duration: t.duration || 0
  };
  if (existing) Object.assign(existing, values);
  else {
    existing = values;
    tracks.push(existing)
  }
  return existing
}
function playbackQueue() {
  const ids = [...queue];
  if (view === 'Моя волна') {
    for (const t of candidates()) if (!ids.includes(t.id) && t.id !== current.id) ids.push(t.id)
  }
  return ids.map(id => tracks.find(t => t.id === id)).filter(Boolean).map(t => ({...t, providerId: String(t.providerId)}))
}
function snapshotUI() {
  return {tracks, queue, history, source, likesSource, query, view, searchResults,
    nextTrackId, remoteIds: [...remoteIds], waveSeed}
}
let nativeTime = 0, nativeDuration = 0, lastPlaybackError = '', applyingNativeState = false;
function nativePlaybackState(state) {
  applyingNativeState = true;
  const before = [current.id, paused, loadingTrack, queue.join(',')].join('|');
  if (state.track && state.track.id) {
    current = tracks.find(t => t.id === state.track.id) || state.track;
    if (!tracks.some(t => t.id === current.id)) tracks.push(current)
  }
  queue = (state.queue || []).map(t => {
    if (!tracks.some(x => x.id === t.id)) tracks.push(t);
    return t.id
  });
  paused = state.paused;
  loadingTrack = state.loading;
  nativeTime = state.time || 0;
  nativeDuration = state.duration || current.duration || 0;
  if (before !== [current.id, paused, loadingTrack, queue.join(',')].join('|')) render();
  updateTime(nativeTime, nativeDuration);
  if (state.error && state.error !== lastPlaybackError) toast(state.error);
  lastPlaybackError = state.error || '';
  applyingNativeState = false
}
function updateTime(position, duration) {
  const time = document.getElementById('elapsed'), total = document.getElementById('duration'), bar = document.getElementById('position');
  if (time) time.textContent = formatTime(position);
  if (total) total.textContent = formatTime(duration);
  if (bar) bar.style.width = (duration ? Math.min(100, 100 * position / duration) : 0) + '%'
}
function seekTrack(ratio) {
  const seconds = Math.max(0, Math.min(1, ratio)) * (window.lyapaNative ? nativeDuration : audio.duration);
  if (!Number.isFinite(seconds)) return;
  if (window.lyapaNative) nativeMessage({action:'playback', command:'seek', time:seconds}).catch(() => {});
  else audio.currentTime = seconds
}

async function play(id) {
  const selected = tracks.find(t => t.id === id);
  if (!selected) return;
  if (current.id && current.id !== id) history.push(current.id);
  if (!window.lyapaNative) audio.pause();
  current = selected;
  queue = queue.filter(x => x !== id);
  paused = true;
  loadingTrack = true;
  render();
  if (window.lyapaNative) {
    try {
      await nativeMessage({action:'playback', command:'play', track:{...selected, providerId:String(selected.providerId)}, queue:playbackQueue()})
    } catch (e) { loadingTrack=false; render(); toast('Не удалось связаться с плеером') }
    return
  }
  try {
    const stream = await api('/api/playback/resolve?provider=' + encodeURIComponent(selected.provider) + '&id=' + encodeURIComponent(selected.providerId));
    audio.src = stream.url;
    await audio.play();
    paused = false
  } catch (e) {
    toast(e.message || 'Не удалось воспроизвести. Проверьте подключение и доступность трека.')
  } finally {
    loadingTrack = false;
    render()
  }
}
async function togglePlayback() {
  if (!current.id) return;
  if (window.lyapaNative) { await nativeMessage({action:'playback',command:'toggle'}); return }
  if (audio.paused) {
    try {
      await audio.play();
      paused = false
    } catch (e) {
      toast('Воспроизведение недоступно')
    }
  } else {
    audio.pause();
    paused = true
  }
  render()
}
async function toggleLike(id) {
  const t = tracks.find(t => t.id === id);
  if (!t || t.busy) return;
  const value = !t.liked;
  if (t.provider === 'yandex') {
    t.busy = true;
    render();
    try {
      await api('/api/like', 'POST', {
        provider: 'yandex',
        id: t.providerId,
        liked: value
      });
      t.liked = value;
      t.likedAt = value ? Date.now() : null
    } catch (e) {
      toast(e.message)
    } finally {
      t.busy = false;
      render()
    }
  } else {
    t.liked = value;
    t.likedAt = value ? Date.now() : null;
    persist();
    render()
  }
}
audio.addEventListener('ended', () => {
  paused = true;
  next()
});
audio.addEventListener('timeupdate', () => updateTime(audio.currentTime, audio.duration));

function formatTime(n) {
  if (!Number.isFinite(n)) return '0:00';
  return Math.floor(n / 60) + ':' + String(Math.floor(n % 60)).padStart(2, '0')
}

function onSearch(value) {
  query = value;
  refreshList();
  clearTimeout(searchTimer);
  if (searchAbort) searchAbort.abort();
  if (view === 'Поиск' && query.trim() && source !== 'На Mac' && window.MUZYCHKA_KEY) {
    searchStatus = 'loading';
    searchTimer = setTimeout(searchRemote, 300)
  } else {
    searchStatus = '';
    searchResults = [];
    refreshList()
  }
}

function setSource(s) {
  if (view === 'Лайкнутые') likesSource = s;
  else source = s;
  render();
  if (view === 'Поиск' && query.trim()) onSearch(query)
}
async function searchRemote() {
  const requested = query,
    provider = source === 'Яндекс' ? 'yandex' : 'all';
  searchAbort = new AbortController();
  refreshList();
  try {
    const response = await fetch('/api/search?q=' + encodeURIComponent(requested) + '&provider=' + provider, {
      headers: {
        'X-Muzychka-Key': window.MUZYCHKA_KEY
      },
      signal: searchAbort.signal
    });
    const data = await response.json();
    if (!response.ok) throw Error(data.error || 'Поиск недоступен');
    if (query !== requested) return;
    searchResults = data.tracks.map(t => upsert(t).id);
    searchErrors = data.errors || {};
    searchStatus = 'ready';
    refreshList()
  } catch (e) {
    if (e.name !== 'AbortError' && query === requested) {
      searchStatus = 'error';
      searchErrors = {
        yandex: e.message
      };
      refreshList()
    }
  }
}

let recommendationIds = [], recommendationKey = '', recommendationStatus = '', recommendationError = '';
let recommendationVersion = 0;
function localSuggestionsOnly() {
  return settings.downloadedOnly || source === 'На Mac' || (settings.sameService && current.provider === 'local')
}
async function loadRecommendations(force = false) {
  if (view !== 'Поиск' || query.trim() || !current.id || !window.MUZYCHKA_KEY || localSuggestionsOnly()) return;
  const seed = current;
  const key = seed.provider + ':' + seed.providerId + ':' + !!settings.sameArtist;
  if (!force && key === recommendationKey) return;
  recommendationKey = key;
  recommendationIds = [];
  recommendationStatus = 'loading';
  recommendationError = '';
  const version = ++recommendationVersion;
  try {
    const result = await api('/api/recommendations?provider=' + encodeURIComponent(seed.provider) + '&id=' + encodeURIComponent(seed.providerId) + '&sameArtist=' + (settings.sameArtist ? '1' : '0'));
    if (version !== recommendationVersion || current.id !== seed.id) return;
    recommendationIds = result.tracks.map(t => upsert(t).id);
    recommendationStatus = 'ready'
  } catch (e) {
    if (version !== recommendationVersion || current.id !== seed.id) return;
    recommendationStatus = 'error';
    recommendationError = e.message
  }
  refreshList()
}

function sameArtistAsCurrent(track) {
  if (current.artistIds?.length && track.artistIds?.length) return track.artistIds.some(id => current.artistIds.includes(id));
  const names = current.artist.toLowerCase().split(',').map(s => s.trim());
  return track.artist.toLowerCase().split(',').some(s => names.includes(s.trim()))
}
function candidates() {
  const suggested = view === 'Поиск' && !query.trim();
  let rows = tracks.filter(t => {
    if (suggested && (!current.id || (localSuggestionsOnly() ? !t.saved : !recommendationIds.includes(t.id)))) return false;
    if (view === 'Поиск' && query.trim() && source !== 'На Mac' && t.provider !== 'local' && !searchResults.includes(t.id)) return false;
    const f = view === 'Лайкнутые' ? likesSource : source;
    return (f === 'Все' || (f === 'На Mac' ? t.saved : t.source === f)) && (view !== 'Лайкнутые' || t.liked) && (view !== 'Скачанное' || t.saved) && (t.title + ' ' + t.artist).toLowerCase().includes(query.toLowerCase())
  });
  if (view === 'Моя волна') {
    const seeds = tracks.filter(t => (settings.waveLikes && t.liked) || (settings.waveDownloads && t.saved));
    if (!seeds.length) return [];
    rows = rows.filter(t => seeds.some(s => s.artist === t.artist || (s.mood && s.mood === t.mood)));
    rows.sort((a, b) => {
      const score = t => seeds.reduce((n, s) => n + (s.artist === t.artist ? 3 : 0) + ((s.mood && s.mood === t.mood) ? 1 : 0), 0);
      return score(b) - score(a) || ((a.id + waveSeed) % 9 - (b.id + waveSeed) % 9)
    })
  }
  if (!query && (view === 'Поиск' || view === 'Моя волна')) rows = rows.filter(t => t.id !== current.id && (!settings.sameService || t.source === current.source) && (!settings.sameArtist || sameArtistAsCurrent(t)) && (!settings.sameMood || !current.mood || t.mood === current.mood) && (!settings.excludeLiked || !t.liked) && (!settings.excludeSaved || !t.saved) && (!settings.downloadedOnly || t.saved));
  if (view === 'Лайкнутые') rows.sort((a, b) => likesSort === 'title' ? a.title.localeCompare(b.title, 'ru') : likesSort === 'artist' ? a.artist.localeCompare(b.artist, 'ru') || a.title.localeCompare(b.title, 'ru') : (b.likedAt || b.id) - (a.likedAt || a.id));
  return rows
}

function next() {
  if (window.lyapaNative) { nativeMessage({action:'playback',command:'next'}).catch(()=>{}); return }
  if (queue.length) {
    play(queue[0]);
    return
  }
  const rows = candidates();
  if (view === 'Моя волна' && rows.length) play(rows[0].id);
  else toast('Очередь пуста')
}

function prev() {
  if (window.lyapaNative) { nativeMessage({action:'playback',command:'previous'}).catch(()=>{}); return }
  const id = history.pop();
  if (id) {
    queue.unshift(current.id);
    play(id)
  }
}

function enqueue(id) {
  if (id === current.id || queue.includes(id)) {
    toast('Уже в очереди');
    return
  }
  queue.push(id);
  render();
  toast('Добавлено в очередь')
}

function moveQueue(index, delta) {
  const target = index + delta;
  if (target < 0 || target >= queue.length) return;
  [queue[index], queue[target]] = [queue[target], queue[index]];
  render()
}

function queuePanel() {
  return `<section class="queue-panel" aria-label="Очередь"><div class="queue-heading"><h2>Очередь</h2><button aria-label="Закрыть очередь" onclick="queueOpen=false;render()">${icon('close')}</button></div><div class="queue-label">Сейчас играет</div><div class="queue-current"><span class="green">${icon('wave')}</span><div><div class="name">${esc(current.title)}</div><div class="artist">${esc(current.artist)}</div></div></div><div class="queue-heading"><span class="queue-label">Далее · ${queue.length}</span><button class="quiet" onclick="queue=[];render()">Очистить</button></div><div class="queue-items">${queue.map((id,i)=>{const t=tracks.find(t=>t.id===id);return `<div class="queue-row"><button class="queue-play" aria-label="Включить ${esc(t.title)}" onclick="play(${id})">${icon('play')}</button><div class="meta"><div class="name">${esc(t.title)}</div><div class="artist">${esc(t.artist)}</div></div><div class="queue-actions"><button ${i===0?'disabled':''} aria-label="Выше" onclick="moveQueue(${i},-1)">${icon('up')}</button><button ${i===queue.length-1?'disabled':''} aria-label="Ниже" onclick="moveQueue(${i},1)">${icon('down')}</button><button aria-label="Убрать из очереди" onclick="queue.splice(${i},1);render()">${icon('close')}</button></div></div>`}).join('')||'<div class="empty">Очередь пуста</div>'}</div></section>`
}

function icon(name) {
  const paths = {
    profile: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
    disconnect: '<path d="M9 5H4v14h5m5-14 7 7-7 7M8 12h13"/>',
    refresh: '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6 7a7 7 0 0 1 12-1l2 6M4 12l2 6a7 7 0 0 0 12-1"/>',
    queue: '<path d="M3 5h14M3 11h14M3 17h8m6-2 4 3-4 3Z"/>',
    up: '<path d="m6 15 6-6 6 6"/>',
    down: '<path d="m6 9 6 6 6-6"/>',
    add: '<path d="M12 5v14M5 12h14"/>',
    heart: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/>',
    prev: '<path d="M6 5v14M19 5l-10 7 10 7Z"/>',
    next: '<path d="M18 5v14M5 5l10 7-10 7Z"/>',
    play: '<path d="m8 5 11 7-11 7Z"/>',
    pause: '<path d="M8 5v14M16 5v14"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    close: '<path d="m6 6 12 12M6 18 18 6"/>',
    settings: '<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3" fill="#1e2022"/><circle cx="15" cy="17" r="3" fill="#1e2022"/>',
    wave: '<path d="M2 12c4-12 6 12 10 0s6 12 10 0"/>'
  };
  return `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${paths[name]||paths.play}</svg>`
}

function heart(t) {
  return `<button class="like ${t.liked?'active':''}" aria-label="${t.liked?'Убрать лайк':'Лайкнуть'} ${esc(t.title)}" aria-pressed="${t.liked}" ${t.busy?'disabled':''} onclick="toggleLike(${t.id})">${icon('heart')}</button>`
}

function playing() {
  const position = window.lyapaNative ? nativeTime : audio.currentTime;
  const duration = window.lyapaNative ? nativeDuration : audio.duration;
  return `<div class="playing"><div><div class="track">${esc(current.title)}</div><div class="muted">${esc(current.artist)}${current.artist?' · ':''}${current.source}</div></div><div class="controls">${heart(current)}<button aria-label="Предыдущий трек" onclick="prev()">${icon('prev')}</button><button class="primary" aria-label="${paused?'Играть':'Пауза'}" onclick="togglePlayback()">${icon(loadingTrack?'refresh':paused?'play':'pause')}</button><button aria-label="Следующий трек" onclick="next()">${icon('next')}</button><button class="${queueOpen?'queue-active':''}" aria-label="Очередь" aria-expanded="${queueOpen}" title="Очередь" onclick="queueOpen=!queueOpen;render()">${icon('queue')}</button></div><div class="progress" onclick="seekTrack(event.offsetX/this.clientWidth)"><span id="position" style="width:${duration?100*position/duration:0}%"></span></div><div class="time"><span id="elapsed">${formatTime(position)}</span><span id="duration">${formatTime(duration)}</span></div></div>`
}

function sources() {
  const f = view === 'Лайкнутые' ? likesSource : source;
  return `<div class="sources" role="group" aria-label="Источник">${['Все','Яндекс','На Mac'].map(s=>`<button aria-pressed="${s===f}" class="${s===f?'active':''}" onclick="setSource('${s}')">${s}</button>`).join('')}</div>`
}

function sortMenu() {
  return `<select class="sort" aria-label="Сортировка лайкнутых" onchange="likesSort=this.value;persist();refreshList()">${[['newest','Сначала новые'],['title','По названию'],['artist','По исполнителю']].map(([v,t])=>`<option value="${v}" ${likesSort===v?'selected':''}>${t}</option>`).join('')}</select>`
}

function list() {
  const rows = candidates();
  return `<div class="section-title"><span>${query?'Результаты':view==='Поиск'?'К текущему треку':view==='Очередь'?'Далее':view}</span>${view==='Лайкнутые'?`<div class="list-tools">${window.MUZYCHKA_KEY&&ymSession.status==='connected'?`<button class="refresh-likes" aria-label="Обновить лайкнутые" title="Обновить" onclick="importYandexLikes()">${icon('refresh')}</button>`:''}${sortMenu()}</div>`:`<span>${rows.length}</span>`}</div>${view==='Поиск'&&query&&source!=='На Mac'?`<div class="search-state">${searchStatus==='loading'?'Ищем…':Object.values(searchErrors).map(esc).join(' · ')}</div>`:''}${view==='Поиск'&&!query.trim()&&!localSuggestionsOnly()&&recommendationStatus==='loading'?'<div class="search-state">Ищем похожие…</div>':''}${view==='Поиск'&&!query.trim()&&!localSuggestionsOnly()&&recommendationStatus==='error'?`<div class="search-state">${esc(recommendationError)} <button class="quiet" onclick="loadRecommendations(true)">Повторить</button></div>`:''}${rows.map(t=>`<div class="row ${current.id===t.id?'selected':''}"><button class="art" aria-label="Включить ${esc(t.title)}" onclick="play(${t.id})">${icon('play')}</button><div class="meta"><div class="name">${esc(t.title)}</div><div class="artist">${esc(t.artist)}</div></div><span class="badge">${t.source==='Яндекс'?'ЯМ':'Mac'}${t.saved&&t.source!=='На Mac'?' · Mac':''}</span>${heart(t)}<button class="enqueue" aria-label="В очередь ${esc(t.title)}" title="В очередь" onclick="enqueue(${t.id})">${icon('add')}</button><span class="asset-status" title="${t.saved?'Скачано':'Онлайн'}">${t.saved?icon('check'):''}</span></div>`).join('')||(view==='Поиск'&&!query.trim()&&recommendationStatus==='loading'?'':`<div class="empty">${view==='Поиск'&&!query.trim()&&!current.id?'Включите трек или начните поиск':'Нет треков'}</div>`)}`
}

function searchArea() {
  return `<section class="search-area"><nav class="collection-tabs" aria-label="Раздел">${[['Поиск','Поиск'],['Моя волна','Моя волна'],['Лайкнутые','Лайкнутые']].map(([v,t])=>`<button class="${view===v?'active':''} ${v==='Лайкнутые'?'liked-collection':''}" aria-pressed="${view===v}" onclick="chooseView('${v}')">${v==='Лайкнутые'?icon('heart'):v==='Моя волна'?icon('wave'):''}${t}</button>`).join('')}</nav><div class="search"><input id="search" aria-label="Поиск" placeholder="${view==='Лайкнутые'?'Поиск в лайкнутых':'Трек, исполнитель или ссылка'}" value="${esc(query)}" oninput="onSearch(this.value)"></div>${sources()}<div class="list" id="list">${list()}</div></section>`
}

function refreshList() {
  loadRecommendations();
  const el = document.getElementById('list');
  if (el) el.innerHTML = list()
}

function showDialog(html) {
  nativeMessage({
    action: 'modal',
    open: true
  }).catch(() => {});
  document.getElementById('modal').classList.remove('hidden');
  document.getElementById('modal').innerHTML = `<div class="dialog" role="dialog" aria-modal="true">${html}</div>`
}

function check(key, label) {
  return `<label class="setting"><span>${label}</span><input type="checkbox" ${settings[key]?'checked':''} onchange="settings['${key}']=this.checked;persist();render()"></label>`
}

function showWelcome() {
  showDialog(`<h2>lyapa</h2><p class="welcome-key">${shortcutLabel()}</p><p class="shortcut-help">Открывает плеер поверх других окон.<br>Ещё раз — поиск. Третье нажатие — скрыть.<br>Музыка продолжает играть.</p><button class="download-start" onclick="nativeMessage({action:'onboarded'});window.lyapaFirstLaunch=false;closeModal()">Начать</button><button class="quiet" onclick="nativeMessage({action:'onboarded'});window.lyapaFirstLaunch=false;openSettings()">Изменить клавиши</button>`)
}

function openSettings() {
  const tabs = ['Основное', 'Подбор', 'Волна'];
  let body = settingsTab === 'Основное' ? `<div class="setting"><span>Открыть плеер</span><button class="kbd" title="Нажмите, чтобы изменить сочетание" id="capture" onclick="startCapture()">${shortcutLabel()} · изменить</button></div><p id="shortcut-help" class="shortcut-help">Одно нажатие — плеер, второе — поиск, третье — скрыть.</p><div class="setting"><span>Папки</span><button onclick="folder('settings')">Открыть</button></div><div class="setting"><span>Аккаунт Яндекса</span><button onclick="auth()">Открыть</button></div><div class="setting"><span>Скачать из SoundCloud</span><button onclick="openDownload()">По ссылке</button></div><button class="quiet" onclick="resetShortcut()">Сбросить клавиши</button>` : settingsTab === 'Подбор' ? `${check('sameService','Тот же сервис')}${check('sameArtist','Тот же артист')}${check('sameMood','Похожий вайб')}${check('downloadedOnly','Только скачанные')}<details><summary>Исключить</summary>${check('excludeLiked','Лайкнутые')}${check('excludeSaved','Скачанные')}</details>` : `${check('waveLikes','Из лайкнутых')}${check('waveDownloads','Из скачанных')}`;
  showDialog(`<h2>Настройки <button aria-label="Закрыть" onclick="closeModal()">${icon('close')}</button></h2><div class="settings-tabs">${tabs.map(t=>`<button class="${settingsTab===t?'active':''}" onclick="settingsTab='${t}';openSettings()">${t}</button>`).join('')}</div>${body}`)
}
let ymSession = {
    status: 'disconnected'
  },
  authPoll = null,
  authVisible = false,
  lastLikesSync = 0;
async function api(path, method = 'GET', body) {
  const response = await fetch(path, {
    method,
    headers: {
      'X-Muzychka-Key': window.MUZYCHKA_KEY || '',
      ...(body ? {
        'Content-Type': 'application/json'
      } : {})
    },
    ...(body ? {
      body: JSON.stringify(body)
    } : {}),
    cache: 'no-store'
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || 'Сервер недоступен');
  return data
}

function auth() {
  authVisible = true;
  drawAuth();
  if (window.MUZYCHKA_KEY) pollAuth()
}

function drawAuth() {
  const t = ymSession;
  let body = '';
  if (!window.MUZYCHKA_KEY) body = '<div class="auth-message">Откройте «lyapa.app».</div>';
  else if (t.status === 'connected') body = `<div class="account-profile"><div class="account-avatar">${icon('profile')}</div><div class="account-name">${esc(t.account)}</div><div class="account-service"><span class="status-dot"></span>Яндекс Музыка</div></div><div class="account-actions"><button class="account-tile" onclick="closeModal();setLevel(2);likesSource='Яндекс';chooseView('Лайкнутые')">${icon('heart')}<strong>Лайкнутые</strong><span>${t.likes_status==='loading'?'Обновляются…':t.imported!==undefined?t.imported+' треков':'Открыть'}</span></button><button class="account-tile" onclick="showDisconnect()">${icon('disconnect')}<strong>Подключение</strong><span>Настроить</span></button></div>${t.likes_status==='error'?`<p class="auth-message">${esc(t.message)}</p>`:''}`;
  else if (t.status === 'waiting') body = `<div class="auth-code">${esc(t.code)}</div><a class="auth-link" href="${esc(t.url)}" target="_blank" rel="noopener noreferrer">Подтвердить в Яндексе</a><p class="auth-message">Ожидаем подтверждение</p><button class="quiet" onclick="logoutYandex()">Отменить</button>`;
  else if (t.status === 'restoring') body = '<p class="auth-message">Подключаем аккаунт…</p>';
  else if (t.status === 'offline') body = `<p class="auth-message">${esc(t.message)}</p><button onclick="reconnectYandex()">Повторить</button>`;
  else if (t.status === 'starting') body = '<p class="auth-message">Получаем код…</p>';
  else body = `${t.status==='error'?`<p class="auth-message">${esc(t.message)}</p>`:''}<div class="connect-services"><button onclick="startYandex()"><strong>Яндекс Музыка</strong><span>Подключить</span></button></div>`;
  showDialog(`<h2>Аккаунты <button aria-label="Закрыть" onclick="closeModal()">${icon('close')}</button></h2>${body}`)
}

function showDisconnect() {
  showDialog(`<h2><button aria-label="Назад" onclick="auth()">${icon('prev')}</button> Яндекс Музыка <button aria-label="Закрыть" onclick="closeModal()">${icon('close')}</button></h2><button onclick="logoutYandex()">Отключить аккаунт</button>`)
}
async function reconnectYandex() {
  try { ymSession = await api('/api/reconnect', 'POST'); drawAuth(); pollAuth() }
  catch (e) { toast(e.message) }
}
async function startYandex() {
  try {
    ymSession = await api('/api/start', 'POST');
    drawAuth();
    pollAuth()
  } catch (e) {
    toast(e.message)
  }
}

function installLikes(items) {
  const liked = new Set(items.map(t => t.providerId));
  tracks.filter(t => t.provider === 'yandex').forEach(t => {
    t.liked = liked.has(t.providerId)
  });
  for (const t of items) upsert({
    ...t,
    liked: true
  });
  connected = true;
  if (level > 1) render()
}
async function importYandexLikes() {
  try {
    lastLikesSync = Date.now();
    ymSession = await api('/api/import', 'POST');
    if (authVisible) drawAuth();
    else refreshList();
    pollAuth()
  } catch (e) {
    toast(e.message)
  }
}
async function logoutYandex() {
  try {
    ymSession = await api('/api/logout', 'POST');
    if (current.provider === 'yandex') {
      if (window.lyapaNative) await nativeMessage({action:'playback',command:'stop'});
      else audio.pause();
      current = {
        id: 0,
        title: 'Выберите трек',
        artist: '',
        source: '',
        liked: false
      };
      paused = true
    }
    tracks = tracks.filter(t => t.provider !== 'yandex');
    queue = queue.filter(id => tracks.some(t => t.id === id));
    connected = false;
    recommendationVersion++; recommendationKey=''; recommendationIds=[]; recommendationStatus='';
    drawAuth();
    render()
  } catch (e) {
    toast(e.message)
  }
}
async function pollAuth() {
  clearTimeout(authPoll);
  try {
    const old = ymSession;
    ymSession = await api('/api/session');
    if (ymSession.status === 'connected' && ymSession.likes_status === 'idle') {
      ymSession = await api('/api/import', 'POST')
    }
    if (ymSession.likes_status === 'ready' && (old.likes_status !== 'ready' || old.imported !== ymSession.imported)) {
      installLikes(ymSession.tracks || []);
      lastLikesSync = Date.now();
      recommendationKey = '';
      refreshList()
    }
    if (authVisible && !document.getElementById('modal').classList.contains('hidden')) drawAuth();
    if (['starting', 'waiting', 'restoring'].includes(ymSession.status) || ymSession.likes_status === 'loading') authPoll = setTimeout(pollAuth, 2000)
  } catch (e) {
    toast(e.message)
  }
}
let downloadState = {
    status: 'idle'
  },
  downloadPoll = null,
  downloadVisible = false,
  downloadLink = '';

function openDownload() {
  authVisible = false;
  downloadVisible = true;
  drawDownload();
  if (window.MUZYCHKA_KEY) pollDownloads()
}

function drawDownload() {
  const d = downloadState;
  const busy = ['resolving', 'downloading', 'processing'].includes(d.status);
  showDialog(`<h2><button aria-label="Назад" onclick="downloadVisible=false;openSettings()">${icon('prev')}</button> Скачать трек <button aria-label="Закрыть" onclick="closeModal()">${icon('close')}</button></h2><label class="download-label" for="sc-link">SoundCloud</label><input id="sc-link" type="url" placeholder="Ссылка на трек" value="${esc(downloadLink)}" oninput="downloadLink=this.value" ${busy?'disabled':''}><button class="download-start" onclick="startDownload()" ${busy?'disabled':''}>${busy?d.status==='resolving'?'Находим трек…':d.status==='processing'?'Сохраняем…':'Загрузка · '+d.percent+'%':'Скачать'}</button>${d.status==='error'?`<div class="auth-message">${esc(d.message)}</div>`:d.status==='done'?`<div class="download-done"><span>${esc(d.title)}</span><button onclick="downloadVisible=false;closeModal();setLevel(2);source='На Mac';chooseView('Поиск')">На Mac</button></div>`:''}`)
}
async function startDownload() {
  if (!window.MUZYCHKA_KEY) {
    toast('Откройте lyapa.app');
    return
  }
  try {
    downloadState = await api('/api/download', 'POST', {
      url: downloadLink
    });
    drawDownload();
    pollDownloads()
  } catch (e) {
    downloadState = {
      status: 'error',
      message: e.message
    };
    drawDownload()
  }
}
async function pollDownloads() {
  clearTimeout(downloadPoll);
  try {
    const data = await api('/api/downloads');
    downloadState = data.download;
    for (const e of data.library) {
      const previous = tracks.find(t => t.provider === 'local' && t.providerId === e.id);
      upsert({
        provider: 'local',
        providerId: e.id,
        title: e.title,
        artist: e.artist,
        duration: e.duration,
        liked: previous ? previous.liked : !!stored.localLikes?.[e.id],
        likedAt: previous?.likedAt || stored.localLikes?.[e.id] || 0
      })
    }
    if (downloadVisible && !document.getElementById('modal').classList.contains('hidden')) {
      const active = document.activeElement;
      if (active?.id !== 'sc-link' || ['resolving', 'downloading', 'processing'].includes(downloadState.status)) drawDownload()
    }
    refreshList();
    if (['resolving', 'downloading', 'processing'].includes(downloadState.status)) downloadPoll = setTimeout(pollDownloads, 1000)
  } catch (e) {
    if (downloadVisible) {
      downloadState = {
        status: 'error',
        message: 'Перезапустите сервер через lyapa.app'
      };
      drawDownload()
    }
  }
}

function folder(origin = 'library') {
  folderOrigin = origin;
  showDialog(`<h2><button aria-label="Назад" onclick="folderBack()">${icon('prev')}</button> Папки <button aria-label="Закрыть" onclick="closeModal()">${icon('close')}</button></h2><div class="folder-card"><div class="name">lyapa / Tracks</div><div class="artist">~/Music/lyapa/Tracks</div></div><button onclick="nativeMessage({action:'downloadsFolder'}).catch(()=>toast('Не удалось открыть папку'))">Открыть папку</button>`)
}

function folderBack() {
  if (folderOrigin === 'settings') openSettings();
  else closeModal()
}

function closeModal() {
  nativeMessage({
    action: 'modal',
    open: false
  }).catch(() => {});
  nativeMessage({
    action: 'capture',
    active: false
  }).catch(() => {});
  downloadVisible = false;
  authVisible = false;
  capturing = false;
  document.getElementById('modal').classList.add('hidden')
}

function render() {
  loadRecommendations();
  if (window.lyapaNative && !applyingNativeState) nativeMessage({action:'playback',command:'queue',queue:playbackQueue()}).catch(()=>{});
  document.getElementById('shortcut-label').textContent = shortcutLabel();
  app.className = 'app ' + (level === 2 ? 'quick' : '');
  app.classList.toggle('hidden', level === 0);
  document.getElementById('restore').classList.toggle('hidden', level !== 0);
  document.querySelectorAll('.steps button').forEach((b, i) => b.classList.toggle('active', i === level - 1));
  app.innerHTML = `<div class="top"><span>lyapa</span><div><button class="settings-button" aria-label="Настройки" title="Настройки" onclick="openSettings()">${icon('settings')}</button><button aria-label="Скрыть" onclick="setLevel(0)">${icon('close')}</button></div></div>${level===1?'':searchArea()}${playing()}${queueOpen?queuePanel():''}`
}
document.addEventListener('keydown', e => {
  if (capturing) {
    e.preventDefault();
    e.stopPropagation();
    if (e.key === 'Escape') {
      capturing = false;
      nativeMessage({
        action: 'capture',
        active: false
      }).catch(() => {});
      openSettings();
      return
    }
    if (['Alt', 'Shift', 'Meta', 'Control'].includes(e.key)) return;
    if (!(e.altKey || e.ctrlKey || e.metaKey)) {
      document.getElementById('capture').textContent = 'Добавьте ⌥, ⌃ или ⌘';
      return
    }
    if ((e.metaKey && ['KeyQ', 'KeyW', 'KeyR', 'KeyL'].includes(e.code)) || (e.altKey && e.metaKey && e.code === 'Escape')) {
      document.getElementById('capture').textContent = 'Другое сочетание';
      return
    }
    const value = {
      alt: e.altKey,
      ctrl: e.ctrlKey,
      meta: e.metaKey,
      shift: e.shiftKey,
      code: e.code,
      key: e.key
    };
    capturing = false;
    applyShortcut(value);
    return
  }
  if (e.repeat) return;
  const h = settings.shortcut;
  if (!window.lyapaNative && e.code === h.code && e.altKey === h.alt && e.ctrlKey === h.ctrl && e.metaKey === h.meta && e.shiftKey === h.shift) {
    e.preventDefault();
    if (!document.getElementById('modal').classList.contains('hidden')) closeModal();
    advance()
  } else if (e.key === 'Escape') {
    if (!document.getElementById('modal').classList.contains('hidden')) closeModal();
    else setLevel(0)
  }
});
if (window.lyapaSnapshot && Array.isArray(window.lyapaSnapshot.tracks)) {
  const saved = window.lyapaSnapshot;
  tracks = saved.tracks; queue = saved.queue || []; history = saved.history || [];
  source = saved.source || 'Все'; likesSource = saved.likesSource || 'Все'; query = saved.query || '';
  view = saved.view || 'Поиск'; searchResults = saved.searchResults || []; waveSeed = saved.waveSeed || 0;
  nextTrackId = saved.nextTrackId || 10000;
  for (const [key, id] of saved.remoteIds || []) remoteIds.set(key, id)
}
if (window.lyapaPlayback) nativePlaybackState(window.lyapaPlayback);
render();
if (window.lyapaShortcut) settings.shortcut = window.lyapaShortcut;
if (window.lyapaFirstLaunch) showWelcome();
nativeMessage({
  action: 'ready'
}).catch(() => {});
if (window.MUZYCHKA_KEY) {
  pollAuth();
  pollDownloads()
}
