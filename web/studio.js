'use strict';
const $ = (id) => document.getElementById(id);
const esc = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const paths = {
  studio: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M3 9h18M10 9v12"/>',
  live: '<circle cx="12" cy="12" r="2"/><path d="M7.5 7.5a6.4 6.4 0 0 0 0 9m9-9a6.4 6.4 0 0 1 0 9M4.5 4.5a10.6 10.6 0 0 0 0 15m15-15a10.6 10.6 0 0 1 0 15"/>',
  clips:
    '<rect x="3" y="7" width="16" height="14" rx="2"/><path d="m9 11 5 3-5 3zM7 3h12a3 3 0 0 1 3 3v10"/>',
  folder: '<path d="M3 7V5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v11H3z"/>',
  settings:
    '<path d="m10 3-1 3-3 1-2 3 2 2-1 3 2 3h3l2 3 3-2 3-1 1-3 2-2-2-3-1-3-3-1-2-2z"/><circle cx="12" cy="12" r="3"/>',
  link: '<path d="m10 14 4-4m-5 6-2 2a4 4 0 0 1-6-6l4-4a4 4 0 0 1 6 0m2 0 2-2a4 4 0 0 1 6 6l-4 4a4 4 0 0 1-6 0" transform="translate(1 -1)"/>',
  upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5"/>',
  cut: '<path d="m6 4 12 16M18 4l-5 7m-3 3-4 6"/><circle cx="5.5" cy="4.5" r="2.5"/><circle cx="18.5" cy="4.5" r="2.5"/>',
  sliders:
    '<path d="M3 7h5m5 0h8M3 17h10m5 0h3"/><circle cx="10.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
  format: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
};
const ico = (name) =>
  '<i aria-hidden="true" data-i="' +
  name +
  '"><svg viewBox="0 0 24 24">' +
  (paths[name] || '') +
  '</svg></i>';
document.querySelectorAll('i[data-i]').forEach((el) => (el.outerHTML = ico(el.dataset.i)));
const terminal = ['completed', 'stopped', 'failed', 'interrupted'];
const keys = [
  'engine',
  'ratio',
  'framing',
  'captions',
  'minimum',
  'maximum',
  'threshold',
  'limit',
  'before',
  'after',
  'quality',
  'font',
  'color',
  'approval',
];
const numeric = new Set(['minimum', 'maximum', 'threshold', 'limit', 'before', 'after']);
const state = { jobs: [], clips: [], cloud: false, model: 'gemini-3.5-flash-lite' };
let mode = 'link',
  page = 'studio',
  currentJob = null,
  currentClip = null,
  uploading = false,
  polling = false,
  noticeTimer;
const time = (v) => {
  const s = Math.floor(Math.max(0, v));
  return (
    (s >= 3600 ? Math.floor(s / 3600) + ':' : '') +
    String(Math.floor(s / 60) % 60).padStart(2, '0') +
    ':' +
    String(s % 60).padStart(2, '0')
  );
};
const date = (v) =>
  new Date(v * 1000).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
const clipPath = (c, kind) => '/api/clips/' + c.id + '/' + kind + '?v=' + c.meta.revision;
const notify = (msg) => {
  $('notice').textContent = msg;
  $('notice').hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => ($('notice').hidden = true), 6500);
};
async function api(path, method = 'GET', payload) {
  const init = { method, headers: { 'X-ReplayCut': 'studio' } };
  if (payload !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(payload);
  }
  const r = await fetch('/api/' + path, init);
  const data = await r.json().catch(() => ({ detail: 'The server returned an unreadable response.' }));
  if (!r.ok)
    throw Error(
      typeof data.detail === 'string' ? data.detail : data.detail?.[0]?.msg || 'The request failed.',
    );
  return data;
}
function options() {
  const o = {};
  for (const k of keys) o[k] = numeric.has(k) ? Number($(k).value) : $(k).value;
  o.categories = $('category').value ? [$('category').value] : [];
  o.best = $('selection').value === 'best';
  return o;
}
function updateOptions() {
  const o = options();
  $('settingsSummary').textContent =
    o.minimum + '–' + o.maximum + 's · ' + (o.engine === 'local' ? 'Local' : 'Gemini');
  $('formatTag').lastElementChild.textContent =
    { '9:16': 'Vertical', '1:1': 'Square', '16:9': 'Landscape' }[o.ratio] + ' · ' + o.ratio;
  $('qualityField').hidden = o.engine !== 'local';
  $('engineHint').textContent =
    o.engine === 'local'
      ? 'Local mode uses Whisper, sound classification, English dialogue analysis and motion detection. It downloads models on first use.'
      : 'Gemini sends video and audio windows to Google using your configured API key.';
  try {
    localStorage.setItem('replaycut.settings', JSON.stringify(o));
  } catch {}
}
function applySettings(saved) {
  if (!saved) return;
  for (const k of keys) if (k in saved) $(k).value = saved[k];
  $('category').value = saved.categories?.[0] || '';
  $('selection').value = saved.best ? 'best' : 'all';
  updateOptions();
}
let templates = [];
try {
  applySettings(JSON.parse(localStorage.getItem('replaycut.settings') || 'null'));
  templates = JSON.parse(localStorage.getItem('replaycut.templates') || '[]');
} catch {}
function templateList(current = '') {
  $('templateList').replaceChildren(new Option('Choose a template', ''));
  for (const t of templates) $('templateList').add(new Option(t.name, t.name));
  $('templateList').value = current;
  $('removeTemplate').hidden = !current;
}
templateList();
$('templateList').onchange = (e) => {
  applySettings(templates.find((t) => t.name === e.target.value)?.options);
  $('removeTemplate').hidden = !e.target.value;
};
$('saveTemplate').onclick = () => {
  const name = prompt('Name your clip settings template')?.trim();
  if (!name) return;
  if (templates.some((t) => t.name === name) && !confirm('Replace this template?')) return;
  templates = templates.filter((t) => t.name !== name).concat({ name, options: options() });
  localStorage.setItem('replaycut.templates', JSON.stringify(templates));
  templateList(name);
};
$('removeTemplate').onclick = () => {
  const name = $('templateList').value;
  templates = templates.filter((t) => t.name !== name);
  localStorage.setItem('replaycut.templates', JSON.stringify(templates));
  templateList();
};
updateOptions();
for (const k of [...keys, 'category', 'selection']) $(k).onchange = updateOptions;
function changeMode(m) {
  mode = m;
  const file = m === 'upload',
    live = m === 'live';
  for (const b of document.querySelectorAll('[data-mode]'))
    b.setAttribute('aria-pressed', String(b.dataset.mode === m));
  $('linkPane').hidden = file;
  $('filePane').hidden = !file;
  $('sourceUrl').required = !file;
  $('sourceFile').required = file;
  $('sourceUrl').disabled = file;
  $('sourceFile').disabled = !file;
  $('urlLabel').textContent = live ? 'Live stream URL' : 'Video URL';
  $('sourceUrl').placeholder = live
    ? 'Paste a live channel, HLS or RTMP URL'
    : 'Paste a YouTube, Twitch or Kick video link';
  $('sourceHint').textContent = live
    ? 'Monitoring starts at the current live position and saves clips during the broadcast.'
    : 'Use a public video, VOD, or platform clip.';
  $('generate').lastElementChild.textContent = live ? 'Start monitoring' : 'Generate clips';
  $('limitLabel').firstChild.textContent = live ? 'Clips per live window' : 'Clip limit';
  $('formStatus').textContent = '';
}
for (const b of document.querySelectorAll('[data-mode]')) b.onclick = () => changeMode(b.dataset.mode);
$('sourceUrl').addEventListener('change', (e) => {
  const text = e.target.value.trim();
  if (/^(?:www\.|m\.|clips\.)?(?:youtube\.com|youtu\.be|twitch\.tv|kick\.com)\//i.test(text)) {
    e.target.value = 'https://' + text;
  }
});
$('sourceFile').onchange = () => {
  $('fileLabel').textContent = $('sourceFile').files[0]?.name || 'Choose a video or drop it here';
};
for (const event of ['dragenter', 'dragleave', 'drop'])
  $('drop').addEventListener(event, () => $('drop').classList.toggle('hover', event === 'dragenter'));
function upload(file, opts) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(
      'POST',
      '/api/uploads?' + new URLSearchParams({ name: file.name, options: JSON.stringify(opts) }),
    );
    xhr.setRequestHeader('X-ReplayCut', 'studio');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) {
        $('uploadProgress').value = (e.loaded / e.total) * 100;
        $('formStatus').textContent = 'Uploading ' + Math.round((e.loaded / e.total) * 100) + '%';
      }
    };
    xhr.onload = () => {
      let d;
      try {
        d = JSON.parse(xhr.responseText);
      } catch {
        d = { detail: 'Upload failed.' };
      }
      if (xhr.status === 201) resolve(d);
      else reject(Error(d.detail || 'Upload failed.'));
    };
    xhr.onerror = () => reject(Error('Lost connection during upload.'));
    xhr.send(file);
  });
}
$('sourceForm').onsubmit = async (e) => {
  e.preventDefault();
  if (uploading) return;
  const opts = options(),
    status = $('formStatus');
  status.className = '';
  if (opts.minimum > opts.maximum) {
    status.className = 'error';
    status.textContent = 'Maximum length must be at least the minimum.';
    return;
  }
  uploading = true;
  $('generate').disabled = true;
  status.textContent = 'Creating project…';
  try {
    const file = $('sourceFile').files[0];
    if (mode === 'upload' && !file) throw Error('Choose a video first.');
    $('uploadProgress').hidden = mode !== 'upload';
    const created =
      mode === 'upload'
        ? await upload(file, opts)
        : await api('jobs', 'POST', { kind: mode, url: $('sourceUrl').value.trim(), options: opts });
    status.textContent = mode === 'live' ? 'Monitor started.' : 'Project queued.';
    $('sourceUrl').value = '';
    $('sourceFile').value = '';
    $('sourceFile').onchange();
    await refresh(true);
    showJob(created.id);
  } catch (err) {
    status.className = 'error';
    status.textContent = err.message;
  } finally {
    uploading = false;
    $('generate').disabled = false;
    $('uploadProgress').hidden = true;
  }
};
function empty(icon, title, desc) {
  return (
    '<div class="empty">' +
    ico(icon) +
    '<div><strong>' +
    esc(title) +
    '</strong><small>' +
    esc(desc) +
    '</small></div></div>'
  );
}
function jobs(items) {
  return items
    .map(
      (j) =>
        '<button class="job" data-job="' +
        j.id +
        '"><span class="jobIcon">' +
        ico(j.kind === 'live' ? 'live' : j.kind === 'link' ? 'link' : 'upload') +
        '</span><span><strong>' +
        esc(j.title) +
        '</strong><small>' +
        esc(j.detail) +
        '</small></span><span class="pill ' +
        (j.state === 'failed' ? 'bad' : '') +
        '">' +
        esc(j.state) +
        '</span></button>',
    )
    .join('');
}
function cards(items) {
  return items
    .map(
      (c) =>
        '<button class="card" data-clip="' +
        c.id +
        '"><span class="thumb"><img loading="lazy" src="' +
        clipPath(c, 'cover') +
        '" alt=""><span class="pill">' +
        c.meta.score +
        ' / 100</span></span><div><strong>' +
        esc(c.meta.title) +
        '</strong><small>' +
        (c.meta.approved === false ? 'Review · ' : '') +
        esc(c.meta.category) +
        ' · ' +
        time(c.meta.trim[1] - c.meta.trim[0]) +
        ' · ' +
        esc(c.meta.ratio) +
        '</small></div></button>',
    )
    .join('');
}
function renderPage() {
  const j = state.jobs,
    c = state.clips,
    live = j.filter((x) => x.kind === 'live' && !terminal.includes(x.state));
  $('statVideos').textContent = j.filter((x) => x.kind !== 'live' && x.state === 'completed').length;
  $('statClips').textContent = c.length;
  $('statLive').textContent = live.length;
  const noJobs = empty(
    'folder',
    'No projects yet',
    'Your imports and processing status will appear here.',
  );
  const noClips = empty(
    'clips',
    'No clips yet',
    'Generated highlights will appear here as projects are processed.',
  );
  if (page === 'studio') {
    $('recentJobs').innerHTML = jobs(j.slice(0, 3)) || noJobs;
    $('topClips').innerHTML =
      cards([...c].sort((a, b) => b.meta.score - a.meta.score).slice(0, 4)) || noClips;
  } else if (page === 'library') {
    const select = $('filterJob'),
      value = select.value;
    const filterHtml =
      '<option value="">All projects</option>' +
      j.map((x) => '<option value="' + x.id + '">' + esc(x.title) + '</option>').join('');
    if (select.innerHTML !== filterHtml) {
      select.innerHTML = filterHtml;
      select.value = value;
    }
    const sort = $('sort').value;
    const result = c
      .filter((x) => !select.value || x.job === select.value)
      .sort((a, b) =>
        sort === 'recent'
          ? b.created - a.created
          : sort === 'score'
            ? b.meta.score - a.meta.score
            : b.meta.dims[sort] - a.meta.dims[sort],
      );
    $('pageItems').innerHTML = cards(result) || noClips;
  } else {
    $('pageItems').innerHTML =
      jobs(page === 'live' ? j.filter((x) => x.kind === 'live') : j) ||
      (page === 'live'
        ? empty(
            'live',
            'No live monitors',
            'Start a monitor to capture highlights while a stream is running.',
          )
        : noJobs);
  }
  if ($('jobDialog').open && currentJob) renderJob();
}
const titles = {
  studio: ['Clipping studio', ''],
  library: ['Clip library', 'Preview, edit, and download your generated highlights.'],
  projects: ['Projects', 'Track imports, analysis, and exports across your sources.'],
  live: ['Live monitors', 'Follow active captures and the clips saved during each broadcast.'],
};
function route() {
  const target = location.hash.slice(1);
  page = Object.hasOwn(titles, target) ? target : 'studio';
  $('studioPage').hidden = page !== 'studio';
  $('otherPage').hidden = page === 'studio';
  $('libraryTools').hidden = page !== 'library';
  $('pageItems').className = page === 'library' ? 'cards' : '';
  $('crumb').textContent = $('pageTitle').textContent = titles[page][0];
  $('pageDesc').textContent = titles[page][1];
  $('newProject').textContent = page === 'live' ? 'Add monitor' : 'New project';
  document.querySelectorAll('[data-page]').forEach((a) => {
    a.classList.toggle('active', a.dataset.page === page);
    if (a.dataset.page === page) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  renderPage();
}
$('newProject').onclick = () => {
  changeMode(page === 'live' ? 'live' : 'link');
  location.hash = 'studio';
  setTimeout(() => $('sourceUrl').focus(), 30);
};
$('sort').onchange = $('filterJob').onchange = renderPage;
window.addEventListener('hashchange', route);
route();
async function refresh(force = false) {
  if (polling && !force) return;
  polling = true;
  try {
    const latest = await api('studio' + (!force && state.revision ? '?since=' + state.revision : ''));
    if (!state.revision && (!Array.isArray(latest.jobs) || !Array.isArray(latest.clips))) {
      throw new Error('The ReplayCut service did not respond.');
    }
    Object.assign(state, latest);
    $('serverState').textContent = 'Studio online';
    document.querySelector('.status em').className = 'ready';
    if (latest.jobs) renderPage();
    else if ($('jobDialog').open && $('jobBody').querySelector('.previewFrame')) {
      const frame = $('jobBody').querySelector('.previewFrame');
      const url = '/api/jobs/' + currentJob + '/frame?t=' + Math.floor(Date.now() / 8000);
      if (frame.getAttribute('src') !== url) frame.src = url;
    }
    document.body.classList.remove('launching');
  } catch {
    $('serverState').textContent = 'Server offline';
    document.querySelector('.status em').className = 'fail';
  } finally {
    polling = false;
  }
}
refresh();
setInterval(() => {
  if (!document.hidden) refresh();
}, 2300);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refresh();
});
$('settingsOpen').onclick = () => {
  $('modelName').value = state.model;
  $('cloudKey').value = '';
  $('cloudState').textContent = state.cloud
    ? 'A server key is configured. Leave blank to keep it.'
    : 'The key stays in server memory until ReplayCut closes.';
  $('engineDialog').showModal();
};
$('engineForm').onsubmit = async (e) => {
  e.preventDefault();
  try {
    await api('engine', 'PUT', { key: $('cloudKey').value, model: $('modelName').value.trim() });
    $('cloudKey').value = '';
    $('engineDialog').close();
    await refresh(true);
    notify('Engine settings saved.');
  } catch (err) {
    $('cloudState').textContent = err.message;
  }
};
document.querySelectorAll('[data-close]').forEach((b) => (b.onclick = () => b.closest('dialog').close()));
function showJob(id) {
  currentJob = id;
  renderJob();
  if (!$('jobDialog').open) $('jobDialog').showModal();
}
function renderJob() {
  const j = state.jobs.find((x) => x.id === currentJob);
  if (!j) return;
  $('jobTitle').textContent = j.title;
  const c = state.clips.filter((x) => x.job === j.id);
  let html = '<p>' + esc(j.state) + ' · ' + esc(date(j.created)) + '</p><p>' + esc(j.detail) + '</p>';
  if (j.kind !== 'live' && !terminal.includes(j.state))
    html += '<progress aria-label="Processing progress" value="' + j.progress + '" max="100"></progress>';
  if (j.kind === 'live' && j.state === 'monitoring' && j.progress > 0)
    html +=
      '<img class="previewFrame" alt="Latest captured frame" src="/api/jobs/' +
      j.id +
      '/frame?t=' +
      Math.floor(Date.now() / 8000) +
      '">';
  html += '<div class="actions">';
  if (!terminal.includes(j.state))
    html +=
      '<button data-stop="' +
      j.id +
      '" ' +
      (j.stop ? 'disabled' : '') +
      '>' +
      (j.stop ? 'Stopping…' : 'Stop ' + (j.kind === 'live' ? 'monitor' : 'project')) +
      '</button>';
  if (['stopped', 'failed', 'interrupted'].includes(j.state))
    html +=
      '<button data-retry="' +
      j.id +
      '">' +
      (j.kind === 'live' ? 'Reconnect monitor' : 'Retry project') +
      '</button>';
  if (terminal.includes(j.state))
    html += '<button class="danger" data-remove="' + j.id + '">Delete project</button>';
  $('jobBody').innerHTML =
    html +
    '</div><h3>Generated clips (' +
    c.length +
    ')</h3><div class="cards">' +
    (cards(c) ||
      empty(
        'clips',
        'No saved clips',
        j.state === 'completed'
          ? 'No clips matched this project’s settings.'
          : 'Saved clips appear here as they finish.',
      )) +
    '</div>';
}
function showClip(id) {
  const c = state.clips.find((x) => x.id === id);
  if (!c) return;
  currentClip = c;
  const m = c.meta;
  $('clipTitle').textContent = m.title;
  $('clipBody').innerHTML =
    '<video controls playsinline preload="metadata" src="' +
    clipPath(c, 'video') +
    '"></video><div class="actions"><b class="pill">' +
    m.score +
    '/100 estimate</b><b class="pill">' +
    esc(m.category) +
    '</b><small>Source ' +
    time(c.start + m.trim[0]) +
    '–' +
    time(c.start + m.trim[1]) +
    '</small></div><p>' +
    esc(m.description) +
    '</p><h3>Why this moment</h3><p>' +
    esc(m.reason) +
    '</p><small>' +
    m.tags.map((t) => '#' + esc(t)).join(' ') +
    '</small><div class="actions"><a class="primary" href="' +
    clipPath(c, 'download') +
    '" download>Download MP4</a>' +
    (m.cues.length
      ? '<a class="btn" href="' + clipPath(c, 'captions') + '" download>Captions (.srt)</a>'
      : '') +
    '<button id="editClip">Edit clip</button><button class="danger" id="deleteClip">Delete</button></div><details><summary>Transcript</summary><p class="transcript">' +
    esc(m.cues.map((c) => c.text).join(' ') || 'No speech detected.') +
    '</p></details>';
  if (m.approved === false) {
    const approve = document.createElement('button');
    approve.className = 'primary';
    approve.textContent = 'Approve clip';
    $('clipBody').querySelector('a[download]').replaceWith(approve);
    approve.onclick = async () => {
      try {
        await api('clips/' + id + '/approve?revision=' + encodeURIComponent(m.revision), 'POST');
        await refresh(true);
        showClip(id);
      } catch (err) {
        approve.textContent = err.message;
      }
    };
  }
  $('editClip').onclick = () => editView(c);
  const music = document.createElement('details');
  music.innerHTML =
    '<summary>Background music' +
    (m.music ? ' · ' + Number(m.music) + '%' : '') +
    '</summary><label>Music file<input id="track" type="file" accept=".mp3,.m4a,.aac,.wav"></label><label>Track level (%)<input id="mixLevel" type="number" min="1" max="50" value="' +
    Number(m.music || 12) +
    '"></label><div class="actions"><button id="mixAudio">Mix and render</button>' +
    (m.music ? '<button id="removeAudio">Remove music</button>' : '') +
    '</div><p id="mixResult" role="status"></p>';
  $('clipBody').append(music);
  async function saveMusic(remove) {
    const file = $('track').files[0];
    if (!remove && (!file || !$('mixLevel').reportValidity())) {
      $('mixResult').textContent = 'Choose a music file and track level.';
      return;
    }
    music.querySelectorAll('button').forEach((btn) => (btn.disabled = true));
    $('mixResult').textContent = 'Rendering audio…';
    try {
      const params = new URLSearchParams({
        revision: m.revision,
        volume: remove ? 0 : $('mixLevel').value,
      });
      const response = await fetch('/api/clips/' + c.id + '/music?' + params, {
        method: 'PUT',
        headers: { 'X-ReplayCut': 'studio' },
        body: remove ? null : file,
      });
      if (!response.ok) throw Error((await response.json()).detail);
      await refresh(true);
      if ($('clipDialog').open && currentClip?.id === id) showClip(id);
    } catch (err) {
      music.querySelector('p').textContent = err.message;
      music.querySelectorAll('button').forEach((btn) => (btn.disabled = false));
    }
  }
  $('mixAudio').onclick = () => saveMusic(false);
  if ($('removeAudio')) $('removeAudio').onclick = () => saveMusic(true);
  $('deleteClip').onclick = async () => {
    if (!confirm('Delete this clip and its saved video?')) return;
    try {
      await api('clips/' + id, 'DELETE');
      $('clipDialog').close();
      await refresh(true);
    } catch (err) {
      notify(err.message);
    }
  };
  if (!$('clipDialog').open) $('clipDialog').showModal();
}
function selectOptions(items, current) {
  return items
    .map(
      ([v, label]) =>
        '<option value="' +
        esc(v) +
        '" ' +
        (v === current ? 'selected' : '') +
        '>' +
        esc(label) +
        '</option>',
    )
    .join('');
}
function editView(c) {
  const m = c.meta,
    total = Number((c.end - c.start).toFixed(3));
  $('clipBody').innerHTML =
    '<form id="editForm"><label>Title<input id="editTitle" required maxlength="140" value="' +
    esc(m.title) +
    '"></label><div class="controls"><label>Start in original clip (s)<input id="trimA" type="number" step=".001" min="0" max="' +
    total +
    '" value="' +
    m.trim[0] +
    '" required></label><label>End in original clip (s)<input id="trimB" type="number" step=".001" min=".2" max="' +
    total +
    '" value="' +
    m.trim[1] +
    '" required></label><label>Aspect ratio<select id="editRatio">' +
    selectOptions(
      ['9:16', '16:9', '1:1'].map((x) => [x, x]),
      m.ratio,
    ) +
    '</select></label><label>Framing<select id="editFrame">' +
    selectOptions(
      [
        ['fit', 'Full frame + blur'],
        ['track', 'Track face or action'],
      ],
      m.framing,
    ) +
    '</select></label><label>Caption style<select id="editStyle">' +
    selectOptions(
      [
        ['studio', 'Studio bold'],
        ['minimal', 'Minimal'],
        ['pop', 'Amber pop'],
        ['off', 'Off'],
      ],
      m.captions,
    ) +
    '</select></label></div><label>Caption text · one line per timed cue<textarea id="editCues" rows="6"></textarea></label><div class="dialogFoot"><button type="button" id="cancelEdit">Cancel</button><button class="primary" id="saveEdit">Save and render</button></div><p id="editStatus" role="status"></p></form>';
  $('editForm')
    .querySelector('.controls')
    .insertAdjacentHTML(
      'beforeend',
      '<label>Subtitle font<select id="editFont">' +
        $('font').innerHTML +
        '</select></label><label>Highlight color<input type="color" id="editColor"></label>',
    );
  $('editFont').value = m.font || 'Arial';
  $('editColor').value = m.color || '#ffdb6d';
  $('editCues').value = m.cues.map((c) => c.text).join('\n');
  $('cancelEdit').onclick = () => showClip(c.id);
  $('editCues').disabled = !m.cues.length;
  $('editForm').onsubmit = async (e) => {
    e.preventDefault();
    const start = Number($('trimA').value),
      end = Number($('trimB').value),
      lines = $('editCues').value.split('\n');
    if (lines.length !== m.cues.length && m.cues.length) {
      $('editStatus').textContent = 'Keep one line per original cue. Blank a line to remove it.';
      return;
    }
    const cues = m.cues
      .map((c, i) => ({
        text: (lines[i] || '').trim(),
        start: Math.max(0, c.start + m.trim[0] - start),
        end: Math.min(end - start, c.end + m.trim[0] - start),
      }))
      .filter((c) => c.text && c.end > c.start);
    $('saveEdit').disabled = true;
    $('editStatus').textContent = 'Rendering the edited clip…';
    try {
      await api('clips/' + c.id, 'PUT', {
        revision: m.revision,
        title: $('editTitle').value.trim(),
        start,
        end,
        cues,
        ratio: $('editRatio').value,
        framing: $('editFrame').value,
        captions: $('editStyle').value,
        font: $('editFont').value,
        color: $('editColor').value,
      });
      await refresh(true);
      if ($('clipDialog').open && currentClip?.id === c.id) showClip(c.id);
    } catch (err) {
      $('editStatus').textContent = err.message;
      $('saveEdit').disabled = false;
    }
  };
}
document.addEventListener('click', async (e) => {
  const b = e.target.closest('[data-job],[data-clip],[data-stop],[data-retry],[data-remove]');
  if (!b) return;
  if (b.dataset.remove) {
    if (!confirm('Delete this project, its imported footage and all its clips?')) return;
    try {
      await api('jobs/' + b.dataset.remove, 'DELETE');
      $('jobDialog').close();
      currentJob = null;
      await refresh(true);
    } catch (err) {
      alert(err.message);
    }
    return;
  }
  if (b.dataset.job) return showJob(b.dataset.job);
  if (b.dataset.clip) return showClip(b.dataset.clip);
  b.disabled = true;
  try {
    const result = await api(
      'jobs/' + (b.dataset.stop || b.dataset.retry) + '/' + (b.dataset.stop ? 'stop' : 'retry'),
      'POST',
    );
    await refresh(true);
    if (result.id) showJob(result.id);
  } catch (err) {
    notify(err.message);
    b.disabled = false;
  }
});
$('clipDialog').addEventListener('close', () => {
  $('clipBody').replaceChildren();
  currentClip = null;
});
