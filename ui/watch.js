/* Watch a post without saving it. Some sites send picture and sound separately, so the sound follows the picture. */
const WatchView = (() => {
  let tools, ui = {}, url = '', number = 0, count = 1, two = false, tried = false, mine = 0, timer, volume = +(localStorage.getItem('watch-volume') ?? 1);
  const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  const btn = (text, run, cls = '') => el('button', {type: 'button', className: 'btn ' + cls, textContent: text, onclick: run});
  const clock = t => { t = Math.floor(t || 0); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60); return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(t % 60).padStart(2, '0'); };

  async function load(fresh) {
    const me = ++mine, at = fresh ? ui.video.currentTime : 0;
    stop(); ui.wait.hidden = false; ui.wait.textContent = 'Getting the video…';
    try {
      const got = await tools.api('watch', {url, number, fresh: !!fresh});
      if (me !== mine || !ui.dialog.open) return;
      count = got.count; two = !!got.sound; tried = !!fresh;
      ui.title.textContent = got.title; ui.which.textContent = count > 1 ? `Video ${number + 1} of ${count}` : '';
      ui.back.hidden = ui.next.hidden = count < 2; ui.back.disabled = !number; ui.next.disabled = number >= count - 1;
      if (two) ui.sound.src = got.sound;
      ui.video.src = got.video; if (at) ui.video.currentTime = at;
      await ui.video.play();
    } catch (e) { if (me === mine && e.name !== 'AbortError' && !ui.video.error) { ui.wait.hidden = false; ui.wait.textContent = e.name === 'NotAllowedError' ? 'Press Play to start.' : e.message; } }
  }
  function stop() { for (const m of [ui.video, ui.sound]) { m.pause(); m.removeAttribute('src'); m.load(); } show(); }
  function failed() {
    if (!ui.video.getAttribute('src')) return;
    if (!tried) return load(true); // the site's address may have run out, so ask for a new one once
    ui.wait.hidden = false; ui.wait.textContent = "This one can't be played here. You can still download it.";
  }
  /** Keep the separate sound in step with the picture. */
  function match() {
    if (!two) return;
    const v = ui.video, s = ui.sound, run = !v.paused && !v.seeking && !v.ended && v.readyState > 2;
    const off = s.currentTime - v.currentTime;
    if (Math.abs(off) > (run ? 0.15 : 0.01) && !s.seeking) s.currentTime = v.currentTime;
    // Small gaps close by playing a touch faster or slower, which can't be heard
    s.playbackRate = run && Math.abs(off) > 0.015 ? 1 - Math.max(-0.03, Math.min(0.03, off)) : 1;
    if (run && s.paused) s.play().catch(() => {}); else if (!run && !s.paused) s.pause();
  }
  function show() {
    const v = ui.video, long = v.duration || 0;
    ui.play.textContent = v.paused ? 'Play' : 'Pause'; ui.seek.max = long; ui.seek.value = v.currentTime; ui.seek.disabled = !long;
    ui.at.textContent = `${clock(v.currentTime)} / ${clock(long)}`;
    if (v.readyState > 2) ui.wait.hidden = true; else if (v.getAttribute('src') && !v.paused && !v.error) { ui.wait.hidden = false; ui.wait.textContent = 'Loading…'; }
  }
  const toggle = () => { if (ui.video.paused) ui.video.play().catch(() => {}); else ui.video.pause(); };
  const hop = t => { ui.video.currentTime = Math.max(0, Math.min(ui.video.duration || 0, ui.video.currentTime + t)); };
  const full = () => document.fullscreenElement ? document.exitFullscreen() : ui.dialog.requestFullscreen();
  const loud = v => { volume = v; ui.video.volume = ui.sound.volume = v; localStorage.setItem('watch-volume', v); };
  const go = n => { number += n; load(); };

  function build() {
    ui.video = el('video', {playsInline: true, onclick: toggle}); ui.video.disablePictureInPicture = true; ui.sound = el('audio');
    for (const e of ['play', 'playing', 'pause', 'seeking', 'seeked', 'waiting', 'canplay', 'timeupdate', 'ended', 'loadedmetadata']) ui.video.addEventListener(e, () => { match(); show(); });
    ui.video.onerror = failed;
    ui.title = el('h2'); ui.which = el('p', {className: 'muted'}); ui.wait = el('p', {className: 'w-wait', hidden: true}); ui.wait.setAttribute('role', 'status');
    ui.play = btn('Play', toggle); ui.at = el('span', {className: 'muted'});
    ui.seek = el('input', {type: 'range', min: 0, step: 'any', oninput: () => { ui.video.currentTime = +ui.seek.value; }}); ui.seek.setAttribute('aria-label', 'Position');
    const vol = el('input', {type: 'range', min: 0, max: 1, step: 0.05, value: volume, className: 'w-vol', oninput: () => loud(+vol.value)}); vol.setAttribute('aria-label', 'Volume');
    ui.back = btn('Previous', () => go(-1)); ui.next = btn('Next', () => go(1));
    ui.dialog = el('dialog', {className: 'w-dialog'}, el('div', {className: 'line'}, el('div', {}, ui.title, ui.which), btn('Close', () => ui.dialog.close(), 'quiet')),
      el('div', {className: 'w-screen'}, ui.video, ui.wait), el('div', {className: 'cl-play'}, ui.play, ui.seek, ui.at),
      el('div', {className: 'line'}, el('div', {className: 'where'}, ui.back, ui.next), el('div', {className: 'where'}, el('label', {className: 'w-loud'}, 'Volume', vol), btn('Full screen', full))));
    ui.dialog.setAttribute('aria-label', 'Watch');
    ui.dialog.onclose = () => { mine++; clearInterval(timer); if (document.fullscreenElement) document.exitFullscreen(); stop(); };
    ui.dialog.onclick = e => { if (e.target === ui.dialog && !document.fullscreenElement) ui.dialog.close(); };
    ui.dialog.addEventListener('keydown', e => {
      const f = {' ': toggle, ArrowLeft: () => hop(-5), ArrowRight: () => hop(5), f: full}[e.key.length === 1 ? e.key.toLowerCase() : e.key];
      if (f && !e.ctrlKey && !e.metaKey && !e.altKey && !(e.target === vol && e.key !== ' ')) { e.preventDefault(); e.stopPropagation(); f(); }
    }, true);
    document.body.append(ui.dialog); ui.dialog.append(ui.sound); loud(volume);
  }
  return {mount(t) { tools = t; build(); }, open(link) { url = link; number = 0; count = 1; ui.title.textContent = ui.which.textContent = ''; ui.back.hidden = ui.next.hidden = true; ui.dialog.showModal(); ui.play.focus(); timer = setInterval(match, 500); return load(); }};
})();
