(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  let token = '';
  const hashParams = new URLSearchParams((location.hash || '').replace(/^#/, ''));
  const hashToken = hashParams.get('t');
  if (hashToken) {
    token = hashToken;
    try { sessionStorage.setItem('agHostToken', token); } catch (_) {}
    history.replaceState(null, '', location.pathname);
  } else {
    try { token = sessionStorage.getItem('agHostToken') || ''; } catch (_) {}
  }

  let lastState = null;
  let lastListSignature = '';
  let toastTimer = null;

  function toast(text) {
    const el = $('toast');
    el.textContent = text;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3600);
  }

  async function api(path, body) {
    const res = await fetch(path, {
      method: 'POST',
      headers: { 'X-Afterglow-Token': token, 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
      credentials: 'omit',
    });
    const data = await res.json().catch(() => ({ ok: false, error: 'Bad server response.' }));
    if (data && data.state) applyState(data.state);
    return data;
  }

  async function action(path, body, opts) {
    try {
      const data = await api(path, body);
      if (data && data.ok === false && data.error) toast(data.error);
      if (opts && opts.after) opts.after(data);
      return data;
    } catch (_) {
      toast('Connection to Afterglow was lost.');
      return null;
    }
  }

  async function writeBrowserClipboard(text) {
    if (!text) return false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) {}
    try {
      const box = $('link-box');
      box.hidden = false;
      box.focus();
      box.select();
      return document.execCommand('copy');
    } catch (_) { return false; }
  }

  function flashCopiedButton() {
    const btn = $('btn-copy');
    if (!btn.dataset.origHtml) btn.dataset.origHtml = btn.innerHTML;
    btn.textContent = 'Copied ✓';
    setTimeout(() => {
      btn.innerHTML = btn.dataset.origHtml || 'Copy room link';
    }, 1800);
  }

  function setDisabled(id, disabled) {
    const el = $(id);
    if (el.disabled !== disabled) el.disabled = disabled;
  }

  function applyState(s) {
    if (!s || typeof s !== 'object') return;
    lastState = s;
    $('badge-text').textContent = s.badge || '';
    $('badge').className = 'badge kind-' + (s.badge_kind || 'idle');

    let title = 'Private and off air';
    if (s.needs_setup) title = 'Welcome to Afterglow Host';
    else if (s.stopping) title = 'Stopping your cast…';
    else if (s.phase === 'live') title = 'Live in the room';
    else if (s.phase === 'ready') title = 'Silent waiting card on air';
    else if (s.phase === 'recovering') title = 'Reconnecting to the relay…';
    else if (s.phase === 'ended') title = 'Your session ended';
    else if (s.busy) title = 'Starting your cast…';
    $('hero-title').textContent = title;
    $('hero').classList.toggle('live', s.phase === 'live');
    $('hint').textContent = s.hint || '';
    $('detail').textContent = s.message || '';

    const hasLink = !!(s.link || s.has_link);
    $('link-wrap').hidden = !hasLink;
    if (s.link) {
      if ($('link-box').value !== s.link) $('link-box').value = s.link;
    } else if (!hasLink) {
      $('link-box').value = '';
    }
    const linkCopied = !!s.link_copied;
    const handoff = $('handoff-note');
    if (handoff) handoff.hidden = !(hasLink && linkCopied);
    setDisabled('btn-copy', !(s.enabled.copy || s.link));
    setDisabled('btn-go-live', !s.enabled.go_live);
    setDisabled('btn-share', !s.enabled.share);
    setDisabled('btn-pause', !s.enabled.pause);
    setDisabled('btn-resume', !s.enabled.resume);
    setDisabled('btn-stop', !s.enabled.stop);
    setDisabled('btn-open', !s.enabled.open);
    setDisabled('btn-preview', !s.enabled.preview);
    setDisabled('btn-refresh', !s.enabled.list);

    $('perm').setAttribute('aria-checked', String(!!s.permission));
    setDisabled('perm', !s.enabled.perm);

    const sourceReady = !!s.source_ready;
    const started = s.phase === 'live' || s.phase === 'ready';
    const step1Done = sourceReady || started;
    const step2Done = started || (sourceReady && !!s.permission);
    const step3Done = started && linkCopied;
    setStep('step1', step1Done, !step1Done);
    setStep('step2', step2Done, sourceReady && !started && !s.permission);
    setStep('step3', step3Done, started && !linkCopied);

    const bStatus = $('browser-status');
    if (bStatus) {
      const bState = s.browser_state || (s.ready_browser ? 'open' : 'idle');
      let bText = 'Website not opened';
      if (bState === 'opening') bText = 'Opening website…';
      else if (bState === 'open') bText = 'Website open · Start playback in Chromium';
      else if (bState === 'starting') bText = 'Checking video and audio…';
      else if (bState === 'live') bText = 'Website video is being shared';
      else if (bState === 'failed') bText = s.browser_error || 'Website capture could not start.';
      bStatus.textContent = bText;
      bStatus.className = 'browser-status state-' + bState;
    }

    // Library list: rebuild only when contents or selection actually change.
    const lib = s.library || [];
    const signature = lib.map((it) => it.label + '\u0000' + it.size + '\u0000' + it.selected).join('\u0001');
    const list = $('list');
    if (signature !== lastListSignature) {
      lastListSignature = signature;
      list.replaceChildren();
      lib.forEach((it, index) => {
        const row = document.createElement('button');
        row.type = 'button';
        row.className = 'lib-row' + (it.selected ? ' selected' : '');
        row.setAttribute('role', 'option');
        row.setAttribute('aria-selected', String(!!it.selected));
        row.dataset.row = String(index);
        row.disabled = !s.enabled.list;
        const titleSpan = document.createElement('span');
        titleSpan.className = 'row-title';
        titleSpan.textContent = it.label;
        titleSpan.title = it.label;
        const sizeSpan = document.createElement('span');
        sizeSpan.className = 'row-size';
        sizeSpan.textContent = it.size || '';
        row.append(titleSpan, sizeSpan);
        row.addEventListener('click', () => action('/api/select', { index }));
        list.appendChild(row);
      });
    } else {
      list.querySelectorAll('.lib-row').forEach((row) => { row.disabled = !s.enabled.list; });
    }
    const empty = $('empty-label');
    if (lib.length === 0) {
      list.hidden = false;
      empty.hidden = false;
      empty.textContent = s.filter
        ? 'No videos match this filter.\nClear the filter to see your folder.'
        : 'Your library is empty.\nDrop a video above or click Add videos.';
    } else {
      empty.hidden = true;
    }
    if (s.source_mode === 'file' && s.selected_label) {
      $('selection-label').textContent = 'Active source: ' + s.selected_label + (s.selected_size ? ' · ' + s.selected_size : '');
    } else if (s.source_mode === 'browser') {
      $('selection-label').textContent = s.ready_browser
        ? 'Active source: Chromium website (select a file above to switch back).'
        : 'Opening website in Chromium…';
    } else {
      $('selection-label').textContent = 'Choose a video file or open a website to begin.';
    }
    const filter = $('filter');
    if (document.activeElement !== filter && filter.value !== s.filter) filter.value = s.filter || '';

    $('setup-overlay').hidden = !s.needs_setup;
    if (s.needs_setup && !window._agPreflightLoaded) {
      window._agPreflightLoaded = true;
      fetch('/api/preflight', { headers: { 'X-Afterglow-Token': token }, credentials: 'omit' })
        .then((r) => r.json())
        .then((pf) => {
          const box = $('preflight-box');
          if (!box || !pf || !pf.checks) return;
          const items = Object.entries(pf.checks).map(([k, v]) => (v.ok ? '✓ ' : '✗ ') + k + ': ' + v.detail);
          box.textContent = items.join(' · ');
          box.className = 'browser-status ' + (pf.ok ? 'state-live' : 'state-failed');
        })
        .catch(() => {});
    }
    const err = $('setup-error');
    err.hidden = !s.setup_error;
    err.textContent = s.setup_error || '';

  }

  function setStep(id, done, active) {
    const el = $(id);
    el.classList.toggle('done', !!done);
    el.classList.toggle('active', !!active && !done);
    const num = el.querySelector('.num');
    if (num) {
      if (!el.dataset.num) el.dataset.num = num.textContent;
      num.textContent = done ? '✓' : el.dataset.num;
    }
  }

  // Wire controls.
  $('btn-refresh').addEventListener('click', () => action('/api/refresh'));
  $('btn-go-live').addEventListener('click', () => action('/api/start', { mode: 'file' }));
  $('btn-share').addEventListener('click', () => action('/api/start', { mode: 'browser' }));
  $('btn-pause').addEventListener('click', () => action('/api/pause'));
  $('btn-resume').addEventListener('click', () => action('/api/resume'));
  $('btn-stop').addEventListener('click', () => action('/api/stop'));
  $('btn-quit').addEventListener('click', () => {
    action('/api/close');
    document.body.innerHTML = '<main class="shell"><div class="hero"><h1>Closing Afterglow…</h1><p class="hint">Stopping any cast and revoking its link.</p></div></main>';
  });
  $('btn-preview').addEventListener('click', () => action('/api/preview'));
  $('btn-open').addEventListener('click', () => {
    const url = $('address').value.trim();
    if (!url) { toast('Paste a website address first.'); return; }
    action('/api/open', { url });
  });
  $('address').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); $('btn-open').click(); }
  });
  $('btn-copy').addEventListener('click', () => {
    const local = lastState && lastState.link;
    const pendingCall = api('/api/copy');
    if (local) writeBrowserClipboard(local);
    pendingCall.then(async (data) => {
      if (data && data.ok && data.link) {
        $('link-box').value = data.link;
        if (lastState) lastState.link = data.link;
        $('link-wrap').hidden = false;
        const ok = data.link === local ? true : await writeBrowserClipboard(data.link);
        flashCopiedButton();
        toast(ok
          ? 'Link copied — paste into VRChat → Media & Cast → Play in room'
          : 'Link is in the box — press Ctrl+C to copy.');
      } else if (data && data.error) toast(data.error);
    });
  });
  $('perm').addEventListener('click', () => {
    action('/api/permission', { value: $('perm').getAttribute('aria-checked') !== 'true' });
  });
  $('perm-label').addEventListener('click', () => { if (!$('perm').disabled) $('perm').click(); });

  let filterTimer = null;
  $('filter').addEventListener('input', () => {
    clearTimeout(filterTimer);
    filterTimer = setTimeout(() => action('/api/filter', { filter: $('filter').value }), 160);
  });

  // Drag and drop + native file picker upload with progress.
  const input = $('file-input');
  $('btn-add').addEventListener('click', () => input.click());
  input.addEventListener('change', () => { uploadFiles(input.files); input.value = ''; });
  window.addEventListener('dragover', (e) => { e.preventDefault(); $('dropzone').classList.add('drag'); });
  window.addEventListener('dragleave', (e) => {
    if (e.relatedTarget === null) $('dropzone').classList.remove('drag');
  });
  window.addEventListener('drop', (e) => {
    e.preventDefault();
    $('dropzone').classList.remove('drag');
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
  });

  function uploadFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const allowed = /\.(mp4|mkv|webm|mov|m4v)$/i;
    const good = files.filter((f) => allowed.test(f.name));
    if (!good.length) { toast('Choose a video file (.mp4, .mkv, .webm, .mov, .m4v).'); return; }
    let done = 0;
    $('upload-wrap').hidden = false;
    const next = (i) => {
      if (i >= good.length) {
        $('upload-label').textContent = 'Added ' + good.length + (good.length === 1 ? ' video' : ' videos');
        $('upload-pct').textContent = 'Done';
        $('upload-bar').style.width = '100%';
        setTimeout(() => { $('upload-wrap').hidden = true; $('upload-bar').style.width = '0%'; }, 1200);
        poll();
        return;
      }
      const f = good[i];
      $('upload-label').textContent = f.name;
      $('upload-pct').textContent = '0%';
      $('upload-bar').style.width = '0%';
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/upload?filename=' + encodeURIComponent(f.name));
      xhr.setRequestHeader('X-Afterglow-Token', token);
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');
      xhr.upload.onprogress = (ev) => {
        if (!ev.lengthComputable) return;
        const pct = Math.round((ev.loaded / ev.total) * 100);
        $('upload-pct').textContent = pct + '%';
        $('upload-bar').style.width = pct + '%';
      };
      xhr.onload = () => {
        done++;
        let ok = false;
        try { ok = JSON.parse(xhr.responseText).ok === true; } catch (_) {}
        if (!ok) toast('Could not add ' + f.name + '.');
        next(i + 1);
      };
      xhr.onerror = () => { toast('Upload failed for ' + f.name + '.'); next(i + 1); };
      xhr.send(f);
    };
    next(0);
  }

  // Setup form.
  $('tab-remote').addEventListener('click', () => {
    $('tab-remote').classList.add('active');
    $('tab-remote').setAttribute('aria-selected', 'true');
    $('tab-local').classList.remove('active');
    $('tab-local').setAttribute('aria-selected', 'false');
    $('form-remote').hidden = false;
    $('pane-local').hidden = true;
  });
  $('tab-local').addEventListener('click', () => {
    $('tab-local').classList.add('active');
    $('tab-local').setAttribute('aria-selected', 'true');
    $('tab-remote').classList.remove('active');
    $('tab-remote').setAttribute('aria-selected', 'false');
    $('form-remote').hidden = true;
    $('pane-local').hidden = false;
  });
  $('form-remote').addEventListener('submit', async (e) => {
    e.preventDefault();
    const data = await api('/api/setup', {
      mode: 'remote',
      view: $('s-view').value,
      publish: $('s-publish').value,
      revoke: $('s-revoke').value,
      publish_secret: $('s-pub-sec').value,
      revoke_secret: $('s-rev-sec').value,
      affirm: {
        distinct_privileges: $('a-dist').checked,
        encrypted_ingestion: $('a-crypt').checked,
        documented_adapter: $('a-doc').checked,
        read_only_view: $('a-view').checked,
      },
    });
    if (data && data.ok === false) toast(data.error || 'Setup failed.');
    else if (data && data.ok) toast('Relay connected. You are ready to go live.');
  });
  $('btn-local-setup').addEventListener('click', async () => {
    const data = await api('/api/setup', { mode: 'local' });
    if (data && data.ok) toast('Local test relay configured.');
    else if (data) toast(data.error || 'Local test relay is unavailable.');
  });

  // Keyboard shortcuts matching the desktop console.
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !(lastState && lastState.needs_setup)) {
      if (lastState && (lastState.phase === 'live' || lastState.phase === 'ready' || lastState.busy)) {
        action('/api/stop');
      }
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'q') {
      e.preventDefault();
      action('/api/close');
    }
  });

  // Report live DOM geometry for the read-only IPC layout channel.
  const GEOMETRY_NAMES = {
    list: 'list', perm: 'perm', go_live: 'btn-go-live', share: 'btn-share', pause: 'btn-pause',
    resume: 'btn-resume', copy: 'btn-copy', stop: 'btn-stop', preview: 'btn-preview', open: 'btn-open',
  };
  let geomTimer = null;
  function postGeometry() {
    clearTimeout(geomTimer);
    geomTimer = setTimeout(() => {
      const widgets = {};
      Object.entries(GEOMETRY_NAMES).forEach(([key, id]) => {
        const el = $(id);
        if (!el) return;
        const r = el.getBoundingClientRect();
        const rect = {
          x: Math.round(r.left), y: Math.round(r.top),
          w: Math.round(r.width), h: Math.round(r.height),
          state: el.disabled ? 'disabled' : 'normal',
        };
        if (key === 'list') {
          rect.rows = {};
          const listRect = $('list').getBoundingClientRect();
          $('list').querySelectorAll('.lib-row').forEach((row, i) => {
            const rr = row.getBoundingClientRect();
            rect.rows[String(i)] = [
              Math.round(rr.left - listRect.left), Math.round(rr.top - listRect.top),
              Math.round(rr.width), Math.round(rr.height),
            ];
          });
        }
        widgets[key] = rect;
      });
      api('/api/geometry', {
        width: window.innerWidth, height: window.innerHeight, widgets,
      }).catch(() => {});
    }, 120);
  }
  window.addEventListener('resize', postGeometry);

  async function poll() {
    try {
      const res = await fetch('/api/state', {
        headers: { 'X-Afterglow-Token': token }, credentials: 'omit', cache: 'no-store',
      });
      if (res.ok) applyState(await res.json());
    } catch (_) {}
  }

  poll().then(() => {
    postGeometry();
    setTimeout(postGeometry, 500);
  });
  setInterval(poll, 350);
  setInterval(postGeometry, 2000);
})();
