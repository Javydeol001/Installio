(() => {
  const $ = id => document.getElementById(id);
  const token = document.querySelector('meta[name=token]').content;
  const SITES = {youtube: 'YouTube', tiktok: 'TikTok', instagram: 'Instagram', spotify: 'Spotify', x: 'X', facebook: 'Facebook', pinterest: 'Pinterest', reddit: 'Reddit'};
  const WAV = 192000, MP3 = 40000;
  let drawn = false, info = null, res = 1080, match = null, looking = 0, free = Infinity;
  const saved = JSON.parse(localStorage.getItem('choices') || '{}');
  let folder = saved.folder ?? '', folderId = saved.folderId, folders = [], liked = saved.res === undefined ? 1080 : saved.res;

  async function api(method, args = {}) {
    const r = await fetch('/api/' + method, {method: 'POST', headers: {'X-Token': token, 'Content-Type': 'application/json'}, body: JSON.stringify(args)});
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || 'Something went wrong.');
    return data;
  }
  let timer;
  function toast(text) { $('toast').textContent = text; $('toast').classList.add('on'); clearTimeout(timer); timer = setTimeout(() => $('toast').classList.remove('on'), 3500); }
  const guard = f => async (...a) => { try { return await f(...a); } catch (e) { toast(e.message); } };
  function el(tag, props = {}, ...kids) { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; }
  function size(b) { if (b == null) return ''; if (b < 1e6) return Math.max(1, Math.round(b / 1024)) + ' KB'; const mb = b / 1048576; return mb < 10 ? mb.toFixed(1) + ' MB' : mb < 1000 ? Math.round(mb) + ' MB' : (mb / 1024).toFixed(1) + ' GB'; }
  function clock(s) { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s % 60).padStart(2, '0'); }
  function seconds(t) { if (!/^\s*\d+(:\d{1,2}){0,2}(\.\d+)?\s*$/.test(t)) return NaN; return t.split(':').reduce((a, b) => a * 60 + parseFloat(b), 0); }
  function name(r) { return r === 2160 ? '4K' : r + 'p'; }

  // --- looking a link up ---
  function note(text, bad) { $('note').hidden = !text; $('note').textContent = text || ''; $('note').classList.toggle('bad', !!bad); $('paste-form').classList.toggle('bad', !!bad); }
  async function look(text) {
    const mine = ++looking;
    if (!text.trim()) { note(''); return; }
    if (!/https?:\/\//.test(text)) { note("That isn't a link yet. Copy one from a post or video first.", true); return; }
    $('card').hidden = true; info = null; note('Looking it up…');
    try {
      const got = await api('lookup', {text});
      if (mine !== looking) return;
      if (got.links) {
        for (const l of got.links) await api('add', {url: l.url, res: l.site === 'spotify' ? null : liked ?? null, audio: $('opt-audio').checked, audio_format: $('format').value, folder});
        $('link').value = ''; note(got.links.length + ' links added to the queue with your last choices.'); refresh(); return;
      }
      note(got.already ? 'You already downloaded this one. You can download it again.' : got.count > 1 ? 'This post has ' + got.count + ' videos. All of them will be saved; sizes are for the first.' : '');
      show(got);
    } catch (e) { if (mine === looking) note(e.message, true); }
  }
  function show(got) {
    info = got; match = got.matches.find(m => m.sure) || null;
    const all = got.choices.map(c => c.res);
    res = !all.length || liked === null ? null : all.find(r => r <= liked) ?? all[all.length - 1];
    for (const i of ['art', 'art-back']) { $(i).hidden = !got.thumb; if (got.thumb) $(i).src = got.thumb; }
    $('title').textContent = got.title;
    const top = got.choices[0];
    $('about').textContent = [SITES[got.site], got.by, got.seconds && clock(got.seconds), top?.fps && top.fps + ' fps'].filter(Boolean).join(', ');
    $('opt-trim').checked = false; $('from').value = '0:00'; $('to').value = got.seconds ? clock(got.seconds) : '';
    $('card').hidden = false; draw();
  }

  // --- choices and sizes ---
  function part() {
    if (!$('opt-trim').checked) return null;
    const a = seconds($('from').value), b = seconds($('to').value);
    return a >= 0 && b > a && (!info.seconds || b <= info.seconds + 1) ? [a, b] : undefined;
  }
  function draw() {
    if (!info) return;
    const spotify = info.site === 'spotify', cut = part(), long = cut ? cut[1] - cut[0] : info.seconds;
    const rate = $('format').value === 'wav' ? WAV : MP3, sound = long ? long * rate : null, pair = long ? long * 176400 * 2 : null;
    const pick = info.choices.find(c => c.res === res);
    $('matches').replaceChildren(...info.matches.map(m => { const b = el('button', {type: 'button', onclick: () => { match = m; draw(); }}, el('span', {textContent: m.title + ' by ' + m.by}), el('span', {textContent: clock(m.seconds)})); b.setAttribute('aria-pressed', m === match); return b; }));
    $('qualities').hidden = spotify;
    $('qualities').replaceChildren(...[...info.choices, {res: null, bytes: info.seconds ? info.seconds * rate : null}].map(c => {
      const b = el('button', {type: 'button', onclick: () => { res = liked = c.res; draw(); }}, el('b', {textContent: c.res === null ? 'Audio' : name(c.res)}), el('span', {textContent: size(c.bytes) || 'Size unknown'}));
      b.setAttribute('aria-pressed', c.res === res); return b; }));
    $('row-audio').hidden = res === null; $('row-h264').hidden = !pick || pick.ready;
    $('size-audio').textContent = [$('format').value.toUpperCase(), size(sound)].filter(Boolean).join(', ');
    $('size-split').textContent = '2 WAV files' + (pair ? ', ' + size(pair) : '');
    $('trim').hidden = !$('opt-trim').checked;
    $('trim-length').textContent = cut ? long.toFixed(long % 1 ? 1 : 0) + ' s long' : cut === undefined ? 'Check the times' : '';
    let video = pick ? pick.bytes : 0, about = !!cut;
    if (pick && cut) video = video && info.seconds ? video * long / info.seconds : null;
    if (pick && !pick.ready && $('opt-h264').checked) about = true;
    const withSound = res === null || $('opt-audio').checked;
    const parts = [video, withSound ? sound : 0, $('opt-split').checked ? pair : 0];
    const known = parts.every(p => p != null), total = known ? parts.reduce((a, b) => a + b, 0) : null;
    $('total').textContent = known ? (about ? 'About ' : '') + size(total) : '';
    $('watch').disabled = spotify && !match;
    $('go').disabled = cut === undefined || (spotify && !match);
    $('go').firstElementChild.textContent = spotify && !match ? 'Choose the right song first' : total > free ? 'Not enough free space' : 'Download';
    if (total > free) $('go').disabled = true;
    $('folders').replaceChildren(...[...folders, {name: ''}].map(f => { const b = el('button', {type: 'button', textContent: f.name || 'No folder', onclick: () => { folder = f.name; folderId = f.id; draw(); }}); b.setAttribute('aria-pressed', f.name === folder); return b; }));
    remember();
  }
  function remember() {
    localStorage.setItem('choices', JSON.stringify({folder, folderId, res: liked, format: $('format').value, audio: $('opt-audio').checked}));
  }
  const add = guard(async () => {
    const pick = info.choices.find(c => c.res === res);
    await api('add', {url: match ? match.url : info.url, site: info.site, title: info.title, thumb: info.thumb, res, audio: $('opt-audio').checked, audio_format: $('format').value, split: $('opt-split').checked, trim: part(), h264: $('opt-h264').checked, folder, total: pick?.bytes ?? null});
    $('link').value = ''; $('card').hidden = true; info = null; note(''); $('link').focus(); refresh();
  });

  /** Show the real folders, and stay on the chosen one if it was renamed. */
  function setFolders(list) {
    if (!list || drawn && JSON.stringify(list) === JSON.stringify(folders)) return;
    folders = list; drawn = true;
    const at = folder && (list.find(f => f.id === folderId) || list.find(f => f.name === folder));
    folder = at ? at.name : ''; folderId = at ? at.id : undefined; remember(); draw();
  }

  // --- queue ---
  const rows = new Map();
  function makeRow(j) {
    const r = {root: el('div', {className: 'job'}), title: el('b'), meta: el('small'), text: el('span'), fill: el('i'), acts: el('div', {className: 'acts'})};
    r.bar = el('div', {className: 'bar'}, r.fill);
    r.root.append(j.thumb ? el('img', {src: j.thumb, alt: ''}) : el('span', {className: 'blank'}), el('div', {className: 'name'}, r.title, r.meta), el('div', {className: 'state'}, r.text, r.bar), r.acts);
    return r;
  }
  function act(label, f, aria) { const b = el('button', {type: 'button', className: 'btn', textContent: label, onclick: guard(async () => { await f(); refresh(); })}); b.setAttribute('aria-label', aria); return b; }
  function drawJobs(jobs) {
    for (const [id, r] of rows) if (!jobs.some(j => j.id === id)) { r.root.remove(); rows.delete(id); }
    jobs.forEach((j, i) => {
      if (rows.has(j.id) && rows.get(j.id).thumb !== j.thumb) { rows.get(j.id).root.remove(); rows.delete(j.id); } // its picture arrived
      if (!rows.has(j.id)) rows.set(j.id, Object.assign(makeRow(j), {thumb: j.thumb}));
      const r = rows.get(j.id), box = $('jobs');
      if (box.children[i] !== r.root) box.insertBefore(r.root, box.children[i] || null);
      r.root.className = 'job ' + j.status; r.title.textContent = r.title.title = j.title;
      r.meta.textContent = [SITES[j.site], j.res ? name(j.res) : j.audio_format.toUpperCase(), j.folder, j.phone && 'from phone'].filter(Boolean).join(', ');
      const share = j.total && j.got ? Math.min(1, j.got / j.total) : 0, busy = j.status === 'running';
      let text = {waiting: 'Waiting', done: 'Done, ' + size(j.bytes), failed: j.error}[j.status];
      if (busy) { text = j.stage; if (j.stage === 'Downloading') { text = size(j.got) + (j.total ? ' of ' + size(j.total) : ''); if (j.total > j.got && j.speed) text += ', ' + clock((j.total - j.got) / j.speed) + ' left'; } }
      if (r.text.textContent !== text) r.text.textContent = text;
      r.bar.hidden = !busy; r.fill.style.width = (j.stage && !['Downloading', 'Starting'].includes(j.stage) ? 100 : share * 100) + '%';
      if (r.status !== j.status) {
        r.status = j.status; const t = j.title, a = [];
        if (j.status === 'done') {
          a.push(act('Show file', () => api('reveal', {path: j.files[0]}), 'Show ' + t + ' in its folder'));
          a.push(act('Edit audio', async () => { tab('audio'); AudioView.open(j.files.find(f => /\.(wav|mp3)$/i.test(f)) || j.files[0]); }, 'Edit the audio of ' + t));
          const film = j.files.find(f => /\.(mp4|mkv|mov|webm)$/i.test(f));
          if (film) a.push(act('Split clips', async () => { tab('clips'); await ClipsView.open(film); }, 'Split ' + t + ' into clips'));
        } else {
          if (j.status === 'failed' && j.site === 'spotify') a.push(act('Choose song', async () => { $('link').value = j.url; look(j.url); scrollTo(0, 0); }, 'Choose the right song for ' + t));
          if (j.status === 'failed') a.push(act('Try again', () => api('retry', {id: j.id}), 'Try ' + t + ' again'));
          a.push(act(busy ? 'Cancel' : 'Remove', () => api('cancel', {id: j.id}), (busy ? 'Cancel ' : 'Remove ') + t));
        }
        r.acts.replaceChildren(...a);
      }
    });
    $('empty').hidden = jobs.length > 0; $('clear').hidden = !jobs.some(j => ['done', 'failed'].includes(j.status));
  }
  async function refresh() {
    try { const s = await api('state'); free = s.free; $('free').textContent = size(s.free) + ' free'; $('open-base').title = s.base; setFolders(s.folders); drawJobs(s.jobs); return s; } catch { return null; }
  }
  (async function loop() { const s = await refresh(); setTimeout(loop, s?.jobs.some(j => j.status === 'running') ? 700 : 2000); })();

  // --- wiring ---
  function tab(which) { if (which !== 'audio') AudioView.pause(); PhoneView.show(which === 'phone'); if (which !== 'clips') ClipsView.pause(); for (const v of ['download', 'audio', 'clips', 'phone']) { $('view-' + v).hidden = v !== which; $('tab-' + v).setAttribute('aria-pressed', v === which); } }
  $('tab-download').onclick = () => tab('download'); $('tab-audio').onclick = () => tab('audio'); $('tab-phone').onclick = () => tab('phone');
  $('tab-clips').onclick = () => tab('clips'); ClipsView.mount($('view-clips'), {api, toast});
  WatchView.mount({api, toast}); $('watch').onclick = guard(() => WatchView.open(match ? match.url : info.url));
  PhoneView.mount($('view-phone'), {api, toast});
  let typing;
  $('link').oninput = () => { clearTimeout(typing); typing = setTimeout(() => look($('link').value), 350); };
  $('paste-form').onsubmit = e => { e.preventDefault(); clearTimeout(typing); look($('link').value); };
  $('paste').onclick = guard(async () => { $('link').value = (await api('clipboard') || '').trim(); if (!$('link').value) return toast('Nothing copied yet.'); look($('link').value); });
  $('open-base').onclick = guard(() => api('open_base')); $('pick-base').onclick = guard(async () => { await api('pick_folder'); refresh(); });
  $('clear').onclick = guard(async () => { await api('clear'); refresh(); });
  $('go').onclick = add;
  if (saved.format) $('format').value = saved.format; if (saved.audio === false) $('opt-audio').checked = false;
  for (const id of ['opt-audio', 'opt-split', 'opt-h264', 'opt-trim', 'format', 'from', 'to']) $(id).addEventListener(id === 'from' || id === 'to' ? 'input' : 'change', draw);
  AudioView.mount($('view-audio'), {api, token, toast, pickFile: () => api('pick_file'), reveal: path => api('reveal', {path})});
})();
