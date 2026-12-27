/* The Clips tab: open a long video, get its shots as pictures, choose and save. */
const ClipsView = (() => {
  let root, tools, ui = {}, item = null, clips = [], now = -1, timer, sound = localStorage.getItem('clip-sound') !== 'no', visible = false;
  let cuts = [], added = new Set(), removed = new Set(), chosen = new Set(), level = 5, shortest = 0.5, cards = new Map(), frame = 0;
  // "auto" finds the shots, "hand" lets you mark each clip yourself. Each keeps its own clips.
  let mode = localStorage.getItem('clip-mode') === 'hand' ? 'hand' : 'auto', other = {clips: [], chosen: new Set()};
  let from = null, picked = null, until = null, count = 0, loop = 0;
  // How sure a cut must be at each step from "fewer" to "more"
  const SURE = [0.6, 0.5, 0.4, 0.3, 0.25, 0.2, 0.15, 0.12, 0.09, 0.05];
  const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  const btn = (text, run, cls = '') => el('button', {type: 'button', className: 'btn ' + cls, textContent: text, onclick: () => Promise.resolve().then(run).catch(e => tools.toast(e.message))});
  const clock = t => { const m = Math.floor(t / 60), h = Math.floor(m / 60); return (h ? h + ':' + String(m % 60).padStart(2, '0') : m) + ':' + String(Math.floor(t % 60)).padStart(2, '0'); };
  const long = t => t < 10 ? t.toFixed(1) + ' s' : t < 60 ? Math.round(t) + ' s' : clock(t);
  const exact = t => clock(t) + '.' + String(Math.floor(t % 1 * 100 + 1e-6)).padStart(2, '0');
  const key = c => c.start + '-' + c.end;
  const plural = (n, w) => n + ' ' + w + (n === 1 ? '' : 's');

  /** Turn the possible cuts into clips, following the two sliders and any cuts made by hand. */
  function work(all, total, {sure, least, plus = new Set(), minus = new Set()}) {
    const marks = [[0, Infinity], ...all.filter(([t, v]) => v >= sure && !minus.has(t) && !plus.has(t) && t > 0 && t < total), ...[...plus].map(t => [t, Infinity]), [total, Infinity]].sort((a, b) => a[0] - b[0]);
    for (;;) { // a clip that's too short joins whichever neighbour it is least clearly cut from
      let at = -1, size = least;
      for (let i = 0; i < marks.length - 1; i++) {
        const d = marks[i + 1][0] - marks[i][0];
        if (d < size - 1e-6 && Math.min(marks[i][1], marks[i + 1][1]) < Infinity) { size = d; at = i; }
      }
      if (at < 0) break;
      marks.splice(marks[at][1] < marks[at + 1][1] ? at : at + 1, 1);
    }
    return marks.slice(0, -1).map((m, i) => ({n: i + 1, start: m[0], end: marks[i + 1][0]}));
  }

  function rebuild() {
    if (mode !== 'auto') return; // switching back works the clips out again
    const kept = clips.filter(c => chosen.has(key(c))).map(c => (c.start + c.end) / 2);
    clips = work(cuts, item.seconds, {sure: SURE[level], least: shortest, plus: added, minus: removed});
    chosen = new Set(clips.filter(c => kept.some(t => t >= c.start && t < c.end)).map(key));
    draw();
  }
  function card(c) {
    const tick = el('input', {type: 'checkbox'}), img = el('img', {loading: 'lazy', alt: '', src: `/still/${item.id}/${((c.start + c.end) / 2).toFixed(3)}`});
    const pic = el('button', {type: 'button', className: 'cl-pic', onclick: () => { const i = clips.findIndex(x => key(x) === key(c)); if (mode === 'hand') take(clips[i]); else show(i); }}, img, el('span', {className: 'cl-long', textContent: long(c.end - c.start)}));
    const label = el('span'), r = {root: el('div', {className: 'cl-card'}, pic, el('label', {}, tick, label)), tick, label, pic};
    tick.onchange = () => { choose(c, tick.checked); };
    return r;
  }
  function choose(c, on) { chosen[on ? 'add' : 'delete'](key(c)); mark(); }
  function mark() {
    for (const c of clips) { const r = cards.get(key(c)), on = chosen.has(key(c)); r.tick.checked = on; r.root.classList.toggle('on', on); r.root.classList.toggle('now', c === picked); }
    ui.tune.hidden = !item?.ready || mode === 'hand' && !clips.length;
    const n = chosen.size, length = clips.reduce((s, c) => s + (chosen.has(key(c)) ? c.end - c.start : 0), 0);
    ui.count.textContent = plural(clips.length, 'clip') + (mode === 'auto' ? ' found' : '') + (n ? `, ${n} chosen (${long(length)})` : '');
    ui.save.textContent = n ? 'Save ' + plural(n, 'clip') : clips.length || mode === 'auto' ? 'Tick the clips you want' : 'No clips yet';
    ui.save.disabled = !n || !!item.saving?.busy;
    if (now >= 0) ui.pick.textContent = chosen.has(key(clips[now])) ? 'Chosen ✓' : 'Choose this clip', ui.pick.setAttribute('aria-pressed', chosen.has(key(clips[now])));
  }
  function draw() {
    const want = new Set(clips.map(key));
    for (const [k, r] of cards) if (!want.has(k)) { r.root.remove(); cards.delete(k); }
    clips.forEach((c, i) => {
      if (!cards.has(key(c))) cards.set(key(c), card(c));
      const r = cards.get(key(c)), text = `${c.n}. ${clock(c.start)}`;
      if (r.label.textContent !== text) { r.label.textContent = text; r.pic.setAttribute('aria-label', `Play clip ${c.n}, ${long(c.end - c.start)}`); }
      if (ui.grid.children[i] !== r.root) ui.grid.insertBefore(r.root, ui.grid.children[i] || null);
    });
    mark();
  }

  // --- looking at one clip ---
  function show(i) {
    if (i < 0 || i >= clips.length) return;
    now = i; const c = clips[i];
    if (!ui.dialog.open) ui.dialog.showModal();
    ui.which.textContent = `Clip ${c.n} of ${clips.length}`; ui.when.textContent = `${clock(c.start)} to ${clock(c.end)}, ${long(c.end - c.start)}`;
    ui.back.disabled = !i; ui.next.disabled = ui.join.disabled = i === clips.length - 1;
    ui.seek.max = c.end - c.start; seek(0); ui.video.play().catch(() => {}); mark(); cancelAnimationFrame(frame); follow();
  }
  // The small copy holds the whole video, so a clip is played by staying between its two ends
  function seek(t) { const c = clips[now], half = 0.5 / item.rate; ui.video.currentTime = Math.min(c.start + t + half, c.end - half); place(t); }
  function place(t) { const c = clips[now]; if (document.activeElement !== ui.seek || !ui.video.paused) ui.seek.value = t; ui.at.textContent = `${t.toFixed(1)} / ${(c.end - c.start).toFixed(1)} s`; ui.play.textContent = ui.video.paused ? 'Play' : 'Pause'; }
  function follow() {
    if (now < 0) return;
    const c = clips[now], t = ui.video.currentTime;
    if (!ui.video.seeking) { if (t >= c.end - 0.75 / item.rate && !ui.video.paused || ui.video.ended) { seek(0); ui.video.play().catch(() => {}); } else place(Math.max(0, t - c.start)); }
    frame = requestAnimationFrame(follow);
  }
  function nudge(n) { ui.video.pause(); const c = clips[now]; seek(Math.max(0, (Math.floor(ui.video.currentTime * item.rate) + n) / item.rate - c.start)); }
  function split() {
    const c = clips[now], t = Math.floor(ui.video.currentTime * item.rate) / item.rate, at = Math.round(t * 1e4) / 1e4, edge = 1.5 / item.rate;
    if (at < c.start + edge || at > c.end - edge) return tools.toast('Pause where you want the cut first, away from the very start or end.');
    const on = chosen.has(key(c));
    // The clip's own ends are kept too, so short halves can't slip into a neighbour
    for (const t of [c.start, at, c.end]) if (t > 0 && t < item.seconds) { removed.delete(t); added.add(t); }
    rebuild();
    if (on) for (const x of clips) if (x.start === c.start || x.end === c.end) chosen.add(key(x));
    draw(); show(clips.findIndex(x => x.start === at)); tools.toast('Split into two clips.');
  }
  function join() {
    const c = clips[now], t = c.end; added.delete(t);
    // Everything between the two pictures goes, so a weaker cut nearby doesn't take its place
    for (const [x] of cuts) if (x > c.start && x < clips[now + 1].end) removed.add(x);
    rebuild(); show(clips.findIndex(x => x.start <= c.start && x.end > c.start));
  }

  // --- cutting by hand ---
  function setMode(m) {
    if (m !== mode) {
      [other, clips, chosen] = [{clips, chosen}, other.clips, other.chosen];
      mode = m; localStorage.setItem('clip-mode', m); from = picked = until = null; ui.film.pause();
    }
    for (const [k, b] of Object.entries(ui.modes)) b.setAttribute('aria-pressed', k === mode);
    ui.sliders.hidden = mode === 'hand'; ui.hand.hidden = mode === 'auto' || !item?.ready; ui.foot.classList.toggle('flat', mode === 'hand');
    if (!item?.ready) return;
    if (mode === 'auto') return rebuild();
    const src = new URL(item.film, location).href;
    if (ui.film.src !== src) ui.film.src = src;
    draw(); hand();
  }
  const step = () => 1 / item.rate;
  const here = () => Math.min(Math.floor(ui.film.currentTime * item.rate + 1e-3), Math.ceil(item.seconds * item.rate - 1e-3) - 1) / item.rate;
  function go(t, keep) { if (!keep) until = null; ui.film.currentTime = Math.max(0, Math.min(t, item.seconds - step())) + step() / 2; }
  /** Bring the player, the strip and the buttons up to date. */
  function hand() {
    if (mode !== 'hand' || !item?.ready) return;
    const t = Math.min(ui.film.currentTime, item.seconds), pc = x => x / item.seconds * 100 + '%';
    if (until !== null && !ui.film.seeking && t >= until - step() * 0.75) { until = null; ui.film.pause(); }
    ui.needle.style.left = pc(t); ui.clock.textContent = `${exact(t)} / ${clock(item.seconds)}`; ui.run.textContent = ui.film.paused ? 'Play' : 'Pause';
    ui.track.setAttribute('aria-valuenow', t.toFixed(2)); ui.track.setAttribute('aria-valuetext', exact(t));
    const open = from !== null && !picked; ui.draft.hidden = !open;
    if (open) { ui.draft.style.left = pc(Math.min(from, t)); ui.draft.style.width = pc(Math.max(0, t - from)); }
    ui.say.textContent = picked ? `Changing clip ${picked.n}: ${exact(picked.start)} to ${exact(picked.end)}, ${long(picked.end - picked.start)}`
      : open ? `Clip starts at ${exact(from)}. Go to where it should end, then press End here.` : 'Go to where a clip should start, then press Start here.';
    ui.from.textContent = picked ? 'Move start here' : 'Start here'; ui.to.textContent = picked ? 'Move end here' : 'End here';
    ui.from.classList.toggle('primary', !picked && !open); ui.to.classList.toggle('primary', open); ui.to.disabled = !picked && !open;
    ui.again.hidden = ui.drop.hidden = ui.done.hidden = !picked; ui.undo.hidden = !open;
    cancelAnimationFrame(loop); if (!ui.film.paused) loop = requestAnimationFrame(hand);
  }
  function blocks() {
    ui.blocks.replaceChildren(...clips.map(c => { const b = el('i', {className: c === picked ? 'now' : ''}); b.style.left = c.start / item.seconds * 100 + '%'; b.style.width = (c.end - c.start) / item.seconds * 100 + '%'; return b; }));
  }
  function changed() { draw(); blocks(); hand(); }
  const taken = (a, b, but) => clips.some(c => c !== but && c.start === a && c.end === b);
  /** The frame on screen is the clip's first frame, or its last one. */
  function markStart() {
    const t = here(); if (!picked) { from = t; return hand(); }
    alter(t, picked.end);
  }
  function markEnd() {
    const t = Math.min(here() + step(), item.seconds);
    if (picked) return alter(picked.start, t);
    if (from === null) return tools.toast('Press Start here first.');
    if (t <= from) return tools.toast('The end has to be after the start.');
    if (taken(from, t)) return tools.toast('You already have that clip.');
    const c = {n: ++count, start: from, end: t}; clips.push(c); chosen.add(key(c)); from = null; changed(); tools.toast(`Clip ${c.n} added.`);
  }
  function alter(a, b) {
    if (b <= a) return tools.toast('The end has to be after the start.');
    if (taken(a, b, picked)) return tools.toast('You already have that clip.');
    const on = chosen.delete(key(picked)); picked.start = a; picked.end = b; if (on) chosen.add(key(picked)); changed();
  }
  function take(c) { picked = c; from = null; changed(); replay(); ui.hand.scrollIntoView({block: 'nearest'}); }
  function replay() { go(picked.start); until = picked.end; ui.film.play().catch(() => {}); }
  function drop() { chosen.delete(key(picked)); clips.splice(clips.indexOf(picked), 1); picked = until = null; changed(); }
  function toggle() { if (ui.film.paused) ui.film.play().catch(() => {}); else ui.film.pause(); }
  function hop(t) { go(here() + t); }
  function frames(n) { ui.film.pause(); hop(n * step()); }
  function keys(e) {
    if (mode !== 'hand' || !item?.ready || !root.offsetParent || e.ctrlKey || e.metaKey || e.altKey) return;
    const inside = ui.hand.contains(e.target); // elsewhere, buttons and boxes keep their own keys
    if (!inside && e.target.closest?.('input,select,textarea,button,a,dialog')) return;
    const f = {i: markStart, o: markEnd, ' ': toggle, ',': () => frames(-1), '.': () => frames(1), ArrowLeft: () => hop(-1), ArrowRight: () => hop(1)}[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (f) { e.preventDefault(); f(); }
  }
  function buildHand() {
    ui.film = el('video', {playsInline: true, preload: 'auto', onclick: toggle}); ui.film.disablePictureInPicture = true;
    for (const e of ['play', 'pause', 'seeked', 'timeupdate', 'loadeddata']) ui.film.addEventListener(e, hand);
    ui.blocks = el('div'); ui.draft = el('i', {className: 'draft', hidden: true}); ui.needle = el('b');
    ui.track = el('div', {className: 'cl-track', tabIndex: 0}, ui.blocks, ui.draft, ui.needle);
    for (const [k, v] of Object.entries({role: 'slider', 'aria-label': 'Position in the video', 'aria-valuemin': 0})) ui.track.setAttribute(k, v);
    const drag = e => { const b = ui.track.getBoundingClientRect(); go((e.clientX - b.left) / b.width * item.seconds); };
    ui.track.onpointerdown = e => { ui.track.setPointerCapture(e.pointerId); drag(e); };
    ui.track.onpointermove = e => { if (ui.track.hasPointerCapture(e.pointerId)) drag(e); };
    ui.run = btn('Play', toggle); ui.clock = el('span', {className: 'cl-clock'}); ui.say = el('p'); ui.say.setAttribute('role', 'status');
    ui.from = btn('Start here', markStart); ui.to = btn('End here', markEnd);
    ui.undo = btn('Cancel', () => { from = null; hand(); }, 'quiet'); ui.again = btn('Play clip', replay); ui.drop = btn('Remove clip', drop); ui.done = btn('Done', () => { picked = until = null; changed(); }, 'primary');
    ui.hand = el('section', {className: 'cl-panel cl-hand', hidden: true}, ui.film, ui.track,
      el('div', {className: 'where'}, ui.from, ui.to, ui.undo, ui.again, ui.drop, ui.done), ui.say,
      el('div', {className: 'line'}, el('div', {className: 'where'}, ui.run, btn('−5 s', () => hop(-5)), btn('−1 frame', () => frames(-1)), btn('+1 frame', () => frames(1)), btn('+5 s', () => hop(5))), ui.clock),
      el('p', {className: 'muted', textContent: 'Keys: I starts a clip, O ends it, Space plays. Arrows move one second, comma and full stop move one frame.'}));
    document.addEventListener('keydown', keys);
  }

  // --- opening and saving ---
  async function open(path) {
    if (item) tools.api('clips/stop', {id: item.id}).catch(() => {});
    const got = await tools.api('clips/open', {path});
    item = {...got, path}; cuts = []; clips = []; added = new Set(); removed = new Set(); chosen = new Set(); now = -1;
    other = {clips: [], chosen: new Set()}; from = picked = until = null; count = 0; ui.film.pause(); ui.film.removeAttribute('src'); ui.blocks.replaceChildren(); ui.hand.hidden = true;
    for (const r of cards.values()) r.root.remove(); cards.clear();
    ui.name.textContent = got.name; ui.about.textContent = `${clock(got.seconds)}, ${got.size}, ${Math.round(got.rate)} fps`;
    ui.intro.hidden = true; ui.head.hidden = false; ui.busy.hidden = false; ui.tune.hidden = ui.grid.hidden = ui.foot.hidden = true; ui.saved.hidden = true;
    clearTimeout(timer); watch(got.id);
  }
  async function watch(id) {
    let s;
    try { s = await tools.api('clips/state', {id}); } catch { if (item?.id === id) timer = setTimeout(() => watch(id), 1000); return; }
    if (item?.id !== id) return;
    if (s.status === 'looking') { const p = Math.floor(s.progress * 100); ui.percent.textContent = `${mode === 'hand' ? 'Getting the video ready' : 'Finding the cuts'}, ${p}%`; ui.fill.style.width = p + '%'; }
    else if (!item.ready) {
      if (s.status !== 'ready') { ui.busy.hidden = ui.head.hidden = true; ui.intro.hidden = false; item = null; ui.hand.hidden = true; if (s.error) tools.toast(s.error); return; }
      item.ready = true; cuts = s.cuts; ui.video.src = s.film; ui.busy.hidden = true; ui.grid.hidden = ui.foot.hidden = false;
      item.film = s.film; ui.track.setAttribute('aria-valuemax', item.seconds); setMode(mode);
    }
    const was = item.saving; item.saving = s.saving;
    if (s.saving) {
      const v = s.saving, stopped = !v.busy && !v.error && v.done < v.total;
      ui.saved.hidden = false; ui.halt.hidden = !v.busy; ui.reveal.hidden = !v.done;
      ui.savedText.textContent = v.busy ? `Saving ${v.done} of ${v.total}…` : v.error ? `Saved ${v.done} of ${v.total}. ${v.error}` : stopped ? `Stopped. ${plural(v.done, 'clip')} saved.` : `${plural(v.done, 'clip')} saved.`;
      if (was?.busy && !v.busy) mark();
    }
    if (s.status === 'looking' || s.saving?.busy) timer = setTimeout(() => watch(id), 400);
  }
  async function save() {
    ui.save.disabled = true;
    try { await tools.api('clips/save', {id: item.id, sound, clips: clips.filter(c => chosen.has(key(c))).map(c => [c.n, c.start, c.end])}); item.saving = {busy: true}; clearTimeout(timer); watch(item.id); }
    catch (e) { mark(); throw e; }
  }
  const start = m => { setMode(m); return pickFile(); };
  const pickFile = async () => { const p = await tools.api('pick_video'); if (p) await open(p); };

  function build() {
    ui.intro = el('section', {className: 'cl-intro'}, el('h2', {textContent: 'Split a long video into clips'}),
      el('p', {className: 'muted', textContent: 'Automatic finds every shot for you. By hand, you play the video and mark where each clip starts and ends. You can switch at any time.'}),
      el('div', {className: 'where'}, btn('Split automatically', () => start('auto'), 'primary'), btn('Cut by hand', () => start('hand'))));
    buildHand();
    ui.modes = {auto: btn('Automatic', () => setMode('auto')), hand: btn('By hand', () => setMode('hand'))};
    const pick = el('div', {className: 'cl-modes'}, ui.modes.auto, ui.modes.hand); pick.setAttribute('role', 'group'); pick.setAttribute('aria-label', 'How to split');
    ui.name = el('h1'); ui.about = el('p', {className: 'muted'});
    ui.head = el('div', {className: 'line cl-head', hidden: true}, el('div', {}, ui.name, ui.about), el('div', {className: 'where'}, pick, btn('Open another video', pickFile)));
    ui.percent = el('span', {textContent: 'Finding the cuts'}); ui.fill = el('i');
    ui.busy = el('section', {className: 'cl-panel', hidden: true}, el('div', {className: 'line'}, ui.percent, btn('Cancel', () => tools.api('clips/stop', {id: item.id}), 'quiet')), el('div', {className: 'cl-bar'}, ui.fill));
    ui.count = el('span'); ui.count.setAttribute('role', 'status');
    const slider = (label, props, say, set) => { const out = el('output', {textContent: say(props.value)}), i = el('input', {type: 'range', ...props}); i.setAttribute('aria-label', label);
      i.oninput = () => { set(+i.value); out.textContent = say(+i.value); clearTimeout(slider.t); slider.t = setTimeout(rebuild, 60); }; return el('label', {className: 'cl-slide'}, el('span', {textContent: label}), i, out); };
    const names = v => v < 3 ? 'Only clear cuts' : v < 5 ? 'Fewer' : v === 5 ? 'Normal' : v < 8 ? 'More' : 'Every small change';
    ui.tune = el('section', {className: 'cl-panel', hidden: true},
      ui.sliders = el('div', {className: 'cl-sliders'}, slider('Cuts', {min: 0, max: 9, step: 1, value: level}, v => names(+v), v => { level = v; }), slider('Shortest clip', {min: 0, max: 5, step: 0.1, value: shortest}, v => (+v).toFixed(1) + ' s', v => { shortest = v; })),
      el('div', {className: 'line'}, ui.count, el('div', {className: 'where'}, btn('Choose all', () => { chosen = new Set(clips.map(key)); mark(); }, 'quiet'), btn('Choose none', () => { chosen.clear(); mark(); }, 'quiet'))));
    ui.grid = el('div', {className: 'cl-grid', hidden: true});
    ui.savedText = el('span'); ui.savedText.setAttribute('role', 'status');
    ui.reveal = btn('Show folder', () => tools.api('reveal', {path: item.saving.folder})); ui.halt = btn('Stop', () => tools.api('clips/stop', {id: item.id}), 'quiet');
    ui.saved = el('div', {className: 'where', hidden: true}, ui.savedText, ui.reveal, ui.halt);
    const keep = el('input', {type: 'checkbox', checked: sound, onchange: () => { sound = keep.checked; localStorage.setItem('clip-sound', sound ? 'yes' : 'no'); }});
    ui.save = btn('', save, 'primary');
    ui.foot = el('div', {className: 'cl-foot', hidden: true}, ui.saved, el('div', {className: 'where cl-go'}, el('label', {className: 'cl-sound'}, keep, 'Keep the sound'), ui.save));

    ui.video = el('video', {playsInline: true, preload: 'auto', onclick: () => ui.play.click()}); ui.video.disablePictureInPicture = true;
    ui.play = btn('Pause', () => ui.video.paused ? ui.video.play() : ui.video.pause()); ui.at = el('span', {className: 'muted'});
    ui.seek = el('input', {type: 'range', min: 0, step: 'any', oninput: () => { ui.video.pause(); seek(+ui.seek.value); }}); ui.seek.setAttribute('aria-label', 'Position in the clip');
    ui.which = el('h2'); ui.when = el('p', {className: 'muted'});
    ui.back = btn('Previous', () => show(now - 1)); ui.next = btn('Next', () => show(now + 1)); ui.pick = btn('', () => choose(clips[now], !chosen.has(key(clips[now]))), 'primary');
    ui.split = btn('Split here', split); ui.join = btn('Join with next', join);
    ui.dialog = el('dialog', {className: 'cl-dialog'}, el('div', {className: 'line'}, el('div', {}, ui.which, ui.when), btn('Close', () => ui.dialog.close(), 'quiet')), ui.video, el('div', {className: 'cl-play'}, ui.play, ui.seek, ui.at),
      el('div', {className: 'line'}, el('div', {className: 'where'}, ui.back, ui.next), el('div', {className: 'where'}, ui.split, ui.join, ui.pick)),
      el('p', {className: 'muted', textContent: 'Left and right arrows move between clips. Enter chooses. S splits where the video is. Comma and full stop move one frame.'}));
    ui.dialog.setAttribute('aria-label', 'Look at a clip');
    ui.dialog.onclose = () => { cancelAnimationFrame(frame); ui.video.pause(); const c = clips[now]; now = -1; if (c) { const p = cards.get(key(c))?.pic; p?.focus({preventScroll: true}); p?.scrollIntoView({block: 'nearest'}); } };
    ui.dialog.onclick = e => { if (e.target === ui.dialog) ui.dialog.close(); };
    ui.dialog.addEventListener('keydown', e => {
      const f = {ArrowLeft: () => ui.back.click(), ArrowRight: () => ui.next.click(), Enter: () => ui.pick.click(), s: () => ui.split.click(), ' ': () => ui.play.click(), ',': () => nudge(-1), '.': () => nudge(1)}[e.key.length === 1 ? e.key.toLowerCase() : e.key];
      if (f && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); e.stopPropagation(); f(); }
    }, true);
    root.replaceChildren(ui.intro, ui.head, ui.busy, ui.hand, ui.tune, ui.grid, ui.foot, ui.dialog); setMode(mode);
  }
  return {mount(node, t) { root = node; tools = t; build(); }, open, work, pause() { ui.film?.pause(); if (ui.dialog?.open) ui.dialog.close(); }};
})();
