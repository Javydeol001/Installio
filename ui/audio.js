(() => {
  "use strict";
  let ctx, root, ui = {}, item = null, stems = null, s = null, waiting = null;
  let loadId = 0, busy = false;
  let sound = null; // the live player

  // ---- small helpers
  function make(tag, props = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else if (v === true) n.setAttribute(k, "");
      else if (v !== false && v != null) n.setAttribute(k, v);
    }
    n.append(...kids.filter(Boolean));
    return n;
  }
  const button = (text, onclick, kind = "") => make("button", { type: "button", class: `btn ${kind}`.trim(), text, onclick });
  const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
  const GAP = 0.05;

  function clock(t) {
    const ms = Math.round(t * 1000), m = Math.floor(ms / 60000);
    return `${m}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}.${String(ms % 1000).padStart(3, "0")}`;
  }
  function parseTime(text) {
    const t = text.trim().replace(",", ".");
    if (!/^(\d+:){0,2}\d+(\.\d+)?$/.test(t)) return NaN;
    return t.split(":").reduce((sum, part) => sum * 60 + Number(part), 0);
  }
  const size = b => b < 1e6 ? `${Math.max(1, Math.round(b / 1e3))} KB` : `${(b / 1e6).toFixed(b < 1e7 ? 1 : 0)} MB`;

  function status(text, kind = "") {
    ui.status.className = `au-status ${kind === "error" ? "au-error" : ""}`;
    ui.status.replaceChildren(...(kind === "busy" ? [make("span", { class: "au-spin", "aria-hidden": "true" })] : []), text);
  }
  async function work(text, job) {
    if (busy) return;
    busy = true; status(text, "busy"); lock();
    try { const r = await job(); status(""); return r; }
    catch (e) { status(e.message || String(e), "error"); }
    finally { busy = false; lock(); }
  }
  function lock() {
    ui.jobs.forEach(b => { b.disabled = busy; });
    if (s) refresh();
  }

  // ---- waveform
  function draw(canvas, peaks, colour, chosen) {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const d = window.devicePixelRatio || 1, g = canvas.getContext("2d");
    canvas.width = Math.round(w * d); canvas.height = Math.round(h * d);
    g.scale(d, d);
    const blue = getComputedStyle(root).getPropertyValue("--blue").trim();
    const bars = Math.max(1, Math.floor(w / 5)), top = Math.max(0.05, ...peaks);
    for (let i = 0; i < bars; i++) {
      const a = Math.floor(i * peaks.length / bars), b = Math.max(a + 1, Math.floor((i + 1) * peaks.length / bars));
      const high = Math.max(3, Math.max(...peaks.slice(a, b), 0) / top * h * 0.94), x = i * w / bars;
      const t = (i + 0.5) / bars * item.seconds;
      const part = chosen && s.parts.find(p => t >= p.start && t < p.end);
      g.fillStyle = chosen && (t < s.start || t > s.end) ? "#4b5059" : part ? blue : colour;
      g.beginPath(); g.roundRect(x, (h - high) / 2, 3, high, 1.5); g.fill();
    }
  }
  const colour = name => getComputedStyle(root).getPropertyValue(name).trim();
  function drawAll() {
    if (!item || !root.isConnected) return;
    draw(ui.canvas, item.peaks, colour("--accent"), true);
    if (stems) for (const k of ["voice", "background"])
      draw(ui[k].canvas, stems[k].peaks, s[k] ? colour(k === "voice" ? "--accent" : "--blue") : "#4b5059", false);
  }

  // ---- trim
  function setTrim(which, t) {
    if (Number.isNaN(t)) return;
    t = Math.round(t * 1000) / 1000;
    if (which === "start") s.start = clamp(t, 0, s.end - GAP);
    else s.end = clamp(t, s.start + GAP, item.seconds);
    refresh();
    keepInside();
  }
  function handle(which) {
    const label = which === "start" ? "Trim start" : "Trim end";
    const b = make("button", { type: "button", class: "au-handle", role: "slider", "aria-label": label, "aria-valuemin": "0" });
    b.addEventListener("pointerdown", e => { e.stopPropagation(); b.focus(); b.setPointerCapture(e.pointerId); });
    b.addEventListener("pointermove", e => { if (b.hasPointerCapture(e.pointerId)) { setTrim(which, timeAt(e)); hover(s[which]); } });
    b.addEventListener("keydown", e => {
      const step = e.shiftKey ? 1 : e.altKey ? 0.01 : 0.1;
      const to = { ArrowLeft: s[which] - step, ArrowDown: s[which] - step, ArrowRight: s[which] + step, ArrowUp: s[which] + step,
        Home: which === "start" ? 0 : s.start + GAP, End: which === "end" ? item.seconds : s.end - GAP }[e.key];
      if (to !== undefined) { e.preventDefault(); setTrim(which, to); }
    });
    return b;
  }
  function timeAt(e) {
    const r = ui.wave.getBoundingClientRect();
    return clamp((e.clientX - r.left) / r.width, 0, 1) * item.seconds;
  }
  function hover(t) {
    ui.hover.hidden = t === null;
    if (t === null) return;
    ui.hover.style.left = `${t / item.seconds * 100}%`;
    ui.hoverTime.textContent = clock(t);
    ui.hover.classList.toggle("au-flip", t > item.seconds / 2);
  }
  /** Where a click plays from: anywhere in the selection, and its edges are easy to hit. */
  function clickTime(e) {
    const t = clamp(timeAt(e), s.start, s.end), near = 5 / ui.wave.clientWidth * item.seconds;
    return t - s.start < near ? s.start : t;
  }
  /** What Play covers: the selection, or just the picked part while looping it. */
  function range() {
    const p = loop && picked();
    const from = p ? Math.max(p.start, s.start) : s.start, to = p ? Math.min(p.end, s.end) : s.end;
    return to - from > GAP ? [from, to] : [s.start, s.end];
  }
  function keepInside() { const [from, to] = range(); if (now() < from - 0.001 || now() > to) seek(from); }
  function timeBox(set, text) {
    const input = make("input", { inputmode: "decimal", autocomplete: "off", spellcheck: "false" });
    const commit = () => {
      const t = parseTime(input.value);
      input.setAttribute("aria-invalid", String(Number.isNaN(t)));
      if (Number.isNaN(t)) status("Write times like 1:23.5", "error");
      else { status(""); input.value = clock(set(t)); }
    };
    input.addEventListener("change", commit);
    input.addEventListener("keydown", e => { if (e.key === "Enter") commit(); });
    return { input, field: make("label", { class: "au-field" }, text, input) };
  }

  // ---- sound
  const now = () => sound.at;
  const seek = t => sound.seek(clamp(t, 0, item.seconds));
  function toggle() {
    if (sound.playing) return sound.pause();
    const [from, to] = range();
    if (now() < from || now() >= to - 0.02) seek(from);
    tick(); sound.play();
  }
  function showPlay() { ui.play.textContent = sound.playing ? "Pause" : loop && picked() ? "Play part" : "Play selection"; }
  function tick() {
    if (!item || !root.isConnected) return;
    const t = now();
    let loud = 1;
    if (s.fade_in) loud = Math.min(loud, Sound.lasts(steps, s.start, t) / s.fade_in);
    if (s.fade_out) loud = Math.min(loud, Sound.lasts(steps, t, s.end) / s.fade_out);
    sound.volume(clamp(loud, 0, 1));
    ui.line.style.left = `${clamp(t / item.seconds, 0, 1) * 100}%`;
    ui.clock.textContent = clock(t);
  }

  // ---- key
  const NOTES = ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "B"];
  function keyName(shift) {
    if (!item.key) return "";
    const [tonic, mode] = item.key, note = n => NOTES[((tonic + n) % 12 + 12) % 12], near = Math.round(shift);
    return Math.abs(shift - near) < 0.26 ? `${note(near)} ${mode}` : `${note(Math.floor(shift))} to ${note(Math.ceil(shift))} ${mode}`;
  }

  // ---- ready-made looks
  const PRESETS = [
    ["No effects", {}],
    ["Reverb", { reverb: 0.35, bass: 0.2 }],
    ["Dreamy", { reverb: 0.55, room: "space", echo: 0.25, muffle: 0.12 }],
    ["8D", { spin: 0.85, reverb: 0.2 }],
    ["Bass boosted", { bass: 0.7 }],
    ["Underwater", { muffle: 0.75, reverb: 0.25, tape: 0.3 }],
    ["Next room", { muffle: 0.55, reverb: 0.3, room: "room" }],
    ["Old radio", { radio: 0.8 }],
    ["Phonk", { bass: 0.55, drive: 0.5 }],
  ];
  // Looks only ever set effects. Speed and pitch belong to the person using them.
  const look = p => ({ ...Sound.none(), ...p });
  const looksLike = (x, p) => {
    const want = look(p);
    return Sound.EFFECTS.every(k => x.fx[k] === want[k]) && (!x.fx.reverb || x.fx.room === want.room);
  };

  // ---- parts: stretches of the song with their own speed, pitch and effects
  const SHORTEST = 0.2;
  let loop = false, count = 0;
  const plain = () => ({ tempo: 1, semitones: 0, natural: false, fx: Sound.none() });
  const picked = () => s.parts.find(p => p.id === s.picked);
  /** What the sliders show. A part sounds like the whole song until something in it is changed. */
  const shown = () => picked()?.look || s.base;
  function editing() {
    const p = picked();
    if (!p) return s.base;
    return p.look ||= { ...s.base, fx: { ...s.base.fx } };
  }
  let steps = []; // the whole song as the player needs it, with smooth edges worked out
  function regions() {
    const out = [], add = (start, end, x, edges) => { if (end > start) out.push({ start, end, tempo: x.tempo, semitones: x.semitones, fx: x.fx, ...edges }); };
    let t = 0;
    for (const p of s.parts) { add(t, p.start, s.base); add(p.start, p.end, p.look || s.base, { into: p.into, out: p.out }); t = p.end; }
    add(t, item.seconds, s.base);
    return Sound.blended(out);
  }
  function partName(p) {
    const x = p.look;
    if (!x) return "New part";
    const name = PRESETS.find(([, y]) => looksLike(x, y))?.[0] || "Custom";
    if (name !== "No effects") return name;
    return x.tempo !== 1 ? `${x.tempo.toFixed(2)}x` : x.semitones ? `Pitch ${signed(x.semitones)}` : name;
  }
  function room(p) { // how far a part can reach before it meets its neighbours
    const i = s.parts.indexOf(p);
    return [s.parts[i - 1]?.end ?? 0, s.parts[i + 1]?.start ?? item.seconds];
  }
  const tidy = t => Math.round(t * 1000) / 1000;
  function setPart(p, start, end) {
    const [low, high] = room(p);
    p.start = tidy(clamp(start, low, high - SHORTEST)); p.end = tidy(clamp(end, p.start + SHORTEST, high));
    refresh();
  }
  /** Typing a time past a neighbour moves the part over there, if there's room. */
  function typePart(which, t) {
    const p = picked(), [low, high] = room(p), size = p.end - p.start, start = which === "start" ? t : t - size;
    if (t < low || t > high) {
      const rest = s.parts.filter(x => x !== p);
      const free = [...rest.map(x => x.end), 0].filter(x => x <= t).reduce((a, b) => Math.max(a, b));
      const stop = Math.min(item.seconds, ...rest.map(x => x.start).filter(x => x > free - 1e-9));
      if (stop - free >= SHORTEST && t <= stop) {
        p.start = tidy(clamp(start, free, stop - SHORTEST)); p.end = tidy(Math.min(stop, p.start + size));
        s.parts.sort((x, y) => x.start - y.start); pick(p.id);
      } else { status("Another part is already there", "error"); refresh(); }
    } else if (which === "start") setPart(p, Math.min(t, p.end - SHORTEST), p.end); else setPart(p, p.start, t);
    return p[which];
  }
  function pick(id) {
    s.picked = id; refresh();
    const p = picked();
    if (p && (now() < p.start || now() > p.end)) seek(clamp(p.start, s.start, s.end)); else keepInside();
  }
  /** Fits a new part into free space around t. */
  function addPart(t, length) {
    const edges = [0, ...s.parts.flatMap(p => [p.start, p.end]), item.seconds], gaps = [];
    for (let i = 0; i < edges.length; i += 2) if (edges[i + 1] - edges[i] >= SHORTEST) gaps.push([edges[i], edges[i + 1]]);
    if (!gaps.length) return void status("There's no free space for another part. Make one shorter first", "error");
    const [a, b] = gaps.find(g => t >= g[0] && t < g[1] - SHORTEST) || gaps.reduce((x, y) => y[1] - y[0] > x[1] - x[0] ? y : x);
    const start = tidy(clamp(t, a, b - SHORTEST)), p = { id: ++count, start, end: tidy(Math.min(b, start + length)), look: null, into: 0.8, out: 0.8 };
    s.parts.push(p); s.parts.sort((x, y) => x.start - y.start);
    return p;
  }
  function removePart(p) { s.parts = s.parts.filter(x => x !== p); pick(null); }
  const laneTime = e => { const r = ui.lane.getBoundingClientRect(); return clamp((e.clientX - r.left) / r.width, 0, 1) * item.seconds; };
  /** Drag on free space to make a part, on a part to move it, or on its ends to resize it. */
  function laneDown(e) {
    if (e.button) return;
    const from = laneTime(e), block = e.target.closest(".au-part"), edge = e.target.dataset.edge;
    let p = block && s.parts.find(x => x.id === Number(block.dataset.id)), moved = false;
    const old = p && [p.start, p.end];
    ui.lane.setPointerCapture(e.pointerId);
    const move = m => {
      const t = laneTime(m);
      if (!moved && Math.abs(m.clientX - e.clientX) < 4) return;
      if (!p) { p = addPart(Math.min(from, t), SHORTEST); if (!p) return stop(); s.picked = p.id; }
      moved = true; hover(t);
      if (!old) setPart(p, Math.min(from, t), Math.max(from, t));
      else if (edge === "start") setPart(p, Math.min(t, p.end - SHORTEST), p.end);
      else if (edge === "end") setPart(p, p.start, t);
      else { const [low, high] = room(p), size = old[1] - old[0], start = clamp(old[0] + t - from, low, high - size); setPart(p, start, start + size); }
    };
    const stop = () => {
      for (const [k, f] of [["pointermove", move], ["pointerup", stop], ["pointercancel", stop]]) ui.lane.removeEventListener(k, f);
      hover(null); pick(p ? p.id : null);
    };
    for (const [k, f] of [["pointermove", move], ["pointerup", stop], ["pointercancel", stop]]) ui.lane.addEventListener(k, f);
  }
  function drawLane() {
    const have = new Map([...ui.lane.querySelectorAll(".au-part")].map(b => [Number(b.dataset.id), b]));
    for (const p of s.parts) {
      let b = have.get(p.id);
      if (!b) {
        b = make("button", { type: "button", class: "au-part", "data-id": p.id }, make("i", { "data-edge": "start" }), make("span"), make("i", { "data-edge": "end" }));
        b.addEventListener("click", e => { if (!e.detail) pick(p.id); }); // keyboard; the mouse goes through laneDown
        b.addEventListener("keydown", e => { if (e.key === "Delete") removePart(p); });
        ui.lane.append(b);
      }
      have.delete(p.id);
      b.style.left = `${p.start / item.seconds * 100}%`; b.style.width = `${(p.end - p.start) / item.seconds * 100}%`;
      const edge = n => Math.min(50, n / (p.end - p.start) * 100);
      b.style.setProperty("--into", `${edge(p.into)}%`); b.style.setProperty("--out", `${100 - edge(p.out)}%`);
      b.querySelector("span").textContent = `${s.parts.indexOf(p) + 1} ${partName(p)}`;
      b.title = `Part ${s.parts.indexOf(p) + 1}, ${partName(p)}, ${clock(p.start)} to ${clock(p.end)}`;
      b.setAttribute("aria-label", b.title); b.setAttribute("aria-pressed", String(p.id === s.picked));
    }
    for (const b of have.values()) b.remove();
    ui.laneHint.hidden = s.parts.length > 0;
    const p = picked();
    ui.scope.textContent = p ? `Changing part ${s.parts.indexOf(p) + 1}: ${partName(p)}` : s.parts.length ? "Changing the rest of the song" : "Changing the whole song";
    ui.scopeBox.classList.toggle("au-on", !!p); ui.partTools.hidden = !p;
    if (p) for (const k of ["start", "end"]) {
      const { input } = ui.partTimes[k];
      if (document.activeElement !== input) { input.value = clock(p[k]); input.removeAttribute("aria-invalid"); }
    }
    ui.fadeIn.el.hidden = ui.fadeOut.el.hidden = !!p;
    for (const k of ["into", "out"]) {
      const knob = ui.smooth[k];
      knob.el.hidden = !p;
      if (!p) continue;
      const most = Math.min(3, Math.floor((p.end - p.start) / 2 * 10) / 10);
      knob.input.max = knob.number.max = Math.max(most, 0.1); setKnob(knob, Math.min(p[k], most), 1);
      knob.small.textContent = p[k] ? k === "into" ? "Blends in from before" : "Blends into what follows" : "Changes at once";
    }
    ui.loop.setAttribute("aria-pressed", String(loop));
    ui.loop.title = !loop ? "Loop is off" : p ? "Repeating this part" : "Repeating the selection";
  }

  // ---- state
  function settings() {
    const { start, end, fade_in, fade_out, voice, background, format } = s, { tempo, semitones } = s.base;
    const video = format === "mp4";
    return { start, end, fade_in, fade_out, voice, background, tempo, semitones, format: video ? "wav" : format, as_video: video };
  }
  function resetEffects() {
    Object.assign(s, { fade_in: 0, fade_out: 0, base: plain(), parts: [], picked: null });
  }
  const naturalPitch = x => clamp(Math.round(120 * Math.log2(x.tempo)) / 10, -6, 6);
  const signed = v => `${v > 0 ? "+" : ""}${v.toFixed(1)}`;
  function setKnob(knob, value, digits) {
    knob.input.value = value;
    if (document.activeElement !== knob.number) knob.number.value = value.toFixed(digits);
  }
  function refresh() {
    for (const x of [s.base, ...s.parts.map(p => p.look)]) if (x?.natural) x.semitones = naturalPitch(x);
    const x = shown(), list = steps = regions(), length = Sound.lasts(list, s.start, s.end), most = Math.min(5, Math.floor(length / 2 * 10) / 10);
    const altered = list.some(r => r.tempo !== 1 && r.end > s.start && r.start < s.end);
    s.fade_in = Math.min(s.fade_in, most); s.fade_out = Math.min(s.fade_out, most);
    for (const k of ["start", "end"]) {
      const h = ui[k].handle;
      h.style.left = `${s[k] / item.seconds * 100}%`;
      h.setAttribute("aria-valuemax", item.seconds.toFixed(3));
      h.setAttribute("aria-valuenow", s[k].toFixed(3));
      h.setAttribute("aria-valuetext", clock(s[k]));
      if (document.activeElement !== ui[k].input) { ui[k].input.value = clock(s[k]); ui[k].input.removeAttribute("aria-invalid"); }
    }
    ui.length.textContent = clock(length);
    ui.lengthNote.textContent = altered ? "Saved length" : "Selected";
    setKnob(ui.tempo, x.tempo, 2);
    ui.tempo.small.textContent = !item.bpm ? "Slower or faster" : x.tempo === 1 ? `About ${item.bpm} BPM` : `${item.bpm} BPM becomes ${Math.round(item.bpm * x.tempo)} BPM`;
    setKnob(ui.pitch, x.semitones, 1);
    ui.pitch.small.textContent = keyName(x.semitones) || "Semitones";
    for (const k of Sound.EFFECTS) setKnob(ui.fx[k], Math.round(x.fx[k] * 100), 0);
    for (const k in ui.rooms) { ui.rooms[k].checked = k === x.fx.room; ui.rooms[k].disabled = !x.fx.reverb; }
    for (const [b, p] of ui.presets) b.setAttribute("aria-pressed", String(looksLike(x, p)));
    ui.natural.setAttribute("aria-pressed", String(x.natural));
    ui.natural.textContent = x.tempo === 1 ? "Natural" : `Natural ${signed(naturalPitch(x))}`;
    for (const [k, n] of [["fadeIn", "fade_in"], ["fadeOut", "fade_out"]]) {
      ui[k].input.max = ui[k].number.max = Math.max(most, 0.1); setKnob(ui[k], s[n], 1);
    }
    ui.facts.textContent = [clock(item.seconds).replace(/\.\d+$/, ""), item.bpm && `about ${item.bpm} BPM`].filter(Boolean).join(", ");
    ui.splitBox.hidden = !!stems; ui.tracks.hidden = !stems;
    for (const k of ["voice", "background"]) {
      ui[k].toggle.textContent = s[k] ? "Remove" : "Put back";
      ui[k].toggle.setAttribute("aria-label", `${s[k] ? "Remove" : "Put back"} ${k}`);
    }
    if (s.format === "mp4" && (!item.is_video || altered)) s.format = "wav";
    ui.formats.mp4.label.hidden = !item.is_video;
    ui.formats.mp4.input.disabled = altered;
    ui.formats.mp4.label.title = altered ? "Set the speed to 1.00x to save the video" : "";
    for (const [k, f] of Object.entries(ui.formats)) f.input.checked = k === s.format;
    ui.save.textContent = s.format === "mp4" ? "Save video" : `Save as ${s.format.toUpperCase()}`;
    const silent = !s.voice && !s.background;
    ui.save.disabled = busy || silent;
    ui.play.disabled = silent;
    if (silent) sound.pause();
    else {
      const [from, to] = range();
      sound.update({ settings: settings(), start: s.start, end: s.end, from, to, loop, regions: list });
    }
    drawLane();
    showPlay();
    drawAll(); tick();
  }
  function effect(change) { change(); refresh(); }

  function show(result) {
    item = result; sound.load(item); stems = null;
    s = { start: 0, end: item.seconds, voice: true, background: true, format: "wav" };
    resetEffects();
    ui.empty.hidden = true; ui.matches.hidden = true; ui.editor.hidden = false;
    ui.name.textContent = item.name;
    refresh();
    const mine = item;
    ctx.api("audio/bpm", { id: item.id }).then(r => { if (item === mine) { item.bpm = r.bpm; item.key = r.key; refresh(); } }).catch(() => {});
  }
  function showMatches(list) {
    ui.matches.hidden = false;
    ui.matches.replaceChildren(make("h2", { text: list.length ? "Which one is the right song?" : "No matching song was found" }),
      ...list.map(m => make("button", { type: "button", onclick: () => fetchLink(m.url) },
        make("span", { text: `${m.title}, ${m.artists.join(", ")}` }), make("span", { text: clock(m.seconds).replace(/\.\d+$/, "") }))));
  }
  async function load(text, method, args) {
    const mine = ++loadId;
    const r = await work(text, () => ctx.api(method, args));
    if (!r || mine !== loadId) return;
    if (r.matches) showMatches(r.matches); else show(r);
  }
  const openFile = path => load("Opening the file", "audio/open", { path });
  function fetchLink(url) {
    if (!url.trim()) return status("Paste a link first", "error");
    return load("Getting the sound from that link", "audio/fetch", { url });
  }

  async function save() {
    const r = await work(s.format === "mp4" ? "Saving the video" : "Saving", () => sound.special ? sound.save() : ctx.api("audio/save", { id: item.id, settings: settings() }));
    if (!r) return;
    status("");
    ui.status.replaceChildren(`Saved ${r.path.split(/[\\/]/).pop()}, ${size(r.size)}`, button("Show in folder", () => ctx.reveal(r.path)));
    ctx.toast("Saved");
  }
  async function split() {
    const mine = item;
    const r = await work("Splitting voice and background. This can take a while for long files", () => ctx.api("audio/split", { id: mine.id }));
    if (r && item === mine) { stems = r; refresh(); }
  }

  // ---- page
  function knob(title, range, onInput, note, unit = "") {
    const id = `au-${title.toLowerCase().replaceAll(" ", "-")}`;
    const input = make("input", { id, type: "range", ...range, oninput: e => effect(() => onInput(Number(e.target.value))) });
    const number = make("input", { type: "number", ...range, "aria-label": `${title}, exact value`, class: "au-number" });
    const commit = () => {
      const v = number.value === "" ? NaN : Number(number.value);
      if (!Number.isNaN(v)) effect(() => onInput(clamp(v, Number(number.min), Number(number.max))));
      number.value = Number(input.value).toFixed(range.step < 0.1 ? 2 : range.step < 1 ? 1 : 0);
    };
    number.addEventListener("change", commit);
    number.addEventListener("keydown", e => { if (e.key === "Enter") commit(); });
    const small = make("small", { text: note }), foot = make("div", { class: "au-foot" }, small);
    return { input, number, small, foot, el: make("div", { class: "au-knob" }, make("label", { for: id, text: title }),
      make("div", { class: "au-value" }, number, make("span", { text: unit })), input, foot) };
  }
  function build() {
    const link = make("input", { "aria-label": "Paste a link", placeholder: "Paste a link to get its sound", autocomplete: "off", spellcheck: "false" });
    link.addEventListener("keydown", e => { if (e.key === "Enter") fetchLink(link.value); });
    const get = button("Get audio", () => fetchLink(link.value));
    const browse = button("Open a file", async () => { const p = await ctx.pickFile(); if (p) openFile(p); });

    ui.status = make("div", { class: "au-status", role: "status" });
    ui.matches = make("section", { class: "au-matches", hidden: true });
    ui.empty = make("section", { class: "au-empty" }, make("h1", { text: "Trim or change any sound" }),
      make("p", { text: "Paste a link, or open an audio or video file from your computer." }));

    ui.canvas = make("canvas", { "aria-hidden": "true" });
    ui.line = make("div", { class: "au-head-line" });
    for (const k of ["start", "end"]) ui[k] = { handle: handle(k), ...timeBox(t => { setTrim(k, t); return s[k]; }, k === "start" ? "Start" : "End") };
    ui.hoverTime = make("span");
    ui.hover = make("div", { class: "au-hover", hidden: true, "aria-hidden": "true" }, ui.hoverTime);
    ui.wave = make("div", { class: "au-wave" }, ui.canvas, ui.hover, ui.line, ui.start.handle, ui.end.handle);
    ui.wave.addEventListener("pointerdown", e => {
      const t = clickTime(e), [from, to] = range();
      if (t < from || t >= to) pick(null); // clicked away from the part being looped
      seek(t);
    });
    ui.lane = make("div", { class: "au-lane", onpointerdown: laneDown }, ui.laneHint = make("p", { text: "Drag here to give one part its own effects" }));
    ui.loop = make("button", { type: "button", class: "btn au-loop", "aria-label": "Loop", onclick: () => { loop = !loop; refresh(); keepInside(); } });
    ui.loop.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/></svg>';
    ui.partTimes = {};
    for (const k of ["start", "end"]) ui.partTimes[k] = timeBox(t => typePart(k, t), k === "start" ? "Part start" : "Part end");
    ui.scope = make("h2", { "aria-live": "polite" });
    ui.partTools = make("div", { class: "au-row au-parttools" }, ui.partTimes.start.field, ui.partTimes.end.field,
      button("Remove part", () => removePart(picked()), "quiet"), button("Done", () => pick(null)));
    ui.scopeBox = make("section", { class: "au-scope", "aria-label": "What the settings below change" }, ui.scope, ui.partTools);
    ui.wave.addEventListener("pointermove", e => { if (e.target === ui.canvas) hover(timeAt(e)); else if (!e.buttons) hover(s[e.target === ui.start.handle ? "start" : "end"]); });
    ui.wave.addEventListener("pointerleave", () => hover(null));
    ui.play = button("Play selection", toggle);
    ui.clock = make("span", { class: "au-clock" });
    ui.length = make("b"); ui.lengthNote = make("span");
    const all = button("Select all", () => effect(() => { s.start = 0; s.end = item.seconds; }), "quiet");

    ui.splitBox = make("section", { class: "au-panel au-split" },
      make("div", {}, make("h2", { text: "Voice and background" }), make("p", { text: "Split them to remove one and keep the other." })),
      ui.splitButton = button("Split voice and background", split));
    ui.tracks = make("section", { class: "au-panel", "aria-label": "Voice and background", hidden: true });
    for (const [k, name] of [["voice", "Voice"], ["background", "Background"]]) {
      ui[k] = { canvas: make("canvas", { "aria-hidden": "true" }), toggle: button("Remove", () => effect(() => { s[k] = !s[k]; })) };
      ui.tracks.append(make("div", { class: "au-track" }, make("span", { text: name }), ui[k].canvas, ui[k].toggle));
    }

    ui.tempo = knob("Speed", { min: 0.5, max: 2, step: 0.01 }, v => { editing().tempo = Math.round(v * 100) / 100; }, "", "x");
    ui.pitch = knob("Pitch", { min: -6, max: 6, step: 0.1 }, v => { Object.assign(editing(), { natural: false, semitones: Math.round(v * 10) / 10 }); }, "Semitones");
    ui.natural = button("Natural", () => effect(() => { const x = editing(); x.natural = !x.natural; if (!x.natural) x.semitones = 0; }), "au-natural");
    ui.natural.title = "Pitch follows the speed, like a tape";
    ui.pitch.foot.append(ui.natural);
    ui.fadeIn = knob("Fade in", { min: 0, max: 5, step: 0.1 }, v => { s.fade_in = v; }, "Starts quietly", "s");
    ui.fadeOut = knob("Fade out", { min: 0, max: 5, step: 0.1 }, v => { s.fade_out = v; }, "Ends quietly", "s");

    ui.fx = {}; ui.rooms = {};
    for (const [k, title, note] of [["reverb", "Reverb", ""], ["echo", "Echo", "In time with the beat"], ["bass", "Bass boost", "Deeper and heavier"],
      ["spin", "8D", "Circles your head"], ["muffle", "Muffled", "Behind a wall, underwater"], ["radio", "Radio", "Thin, like a phone"],
      ["tape", "Tape wobble", "Old, drifting tape"], ["drive", "Distortion", "Gritty, for phonk"]]) {
      ui.fx[k] = knob(title, { min: 0, max: 100, step: 1 }, v => { const x = editing(); x.fx = { ...x.fx, [k]: Math.round(v) / 100 }; }, note, "%");
    }
    const rooms = make("div", { class: "au-rooms", role: "radiogroup", "aria-label": "Reverb size" });
    for (const [k, name] of [["room", "Room"], ["hall", "Hall"], ["space", "Space"]]) {
      ui.rooms[k] = make("input", { type: "radio", name: "au-room", value: k, onchange: () => effect(() => { const x = editing(); x.fx = { ...x.fx, room: k }; }) });
      rooms.append(make("label", {}, ui.rooms[k], name));
    }
    ui.fx.reverb.foot.replaceChildren(rooms);
    ui.presets = PRESETS.map(([name, p]) => [button(name, () => effect(() => { editing().fx = look(p); }), "au-preset"), p]);

    ui.smooth = {
      into: knob("Smooth in", { min: 0, max: 3, step: 0.1 }, v => { picked().into = v; }, "", "s"),
      out: knob("Smooth out", { min: 0, max: 3, step: 0.1 }, v => { picked().out = v; }, "", "s"),
    };

    ui.formats = {};
    const format = make("div", { class: "au-format", role: "radiogroup", "aria-label": "Save as" });
    for (const [k, name] of [["wav", "WAV"], ["mp3", "MP3"], ["mp4", "Video"]]) {
      const input = make("input", { type: "radio", name: "au-format", value: k, onchange: () => { s.format = k; refresh(); } });
      ui.formats[k] = { input, label: make("label", {}, input, name) };
      format.append(ui.formats[k].label);
    }
    ui.save = button("Save as WAV", save, "primary");
    ui.name = make("h1"); ui.facts = make("p");
    ui.editor = make("div", { class: "au-editor", hidden: true },
      make("div", { class: "au-head" }, ui.name, ui.facts),
      make("section", { class: "au-panel", "aria-label": "Trim" }, ui.wave, ui.lane,
        make("div", { class: "au-row au-play" }, ui.play, ui.loop, ui.clock,
          button("Start here", () => setTrim("start", now()), "quiet"),
          button("End here", () => setTrim("end", now()), "quiet"), all,
          button("Add part", () => { const p = addPart(now(), 5); if (p) { status(""); pick(p.id); } })),
        make("div", { class: "au-trim" }, ui.start.field, ui.end.field, make("div", { class: "au-length" }, ui.length, ui.lengthNote))),
      ui.splitBox, ui.tracks,
      ui.scopeBox,
      ui.mainGrid = make("div", { class: "au-grid" }, ui.tempo.el, ui.pitch.el, ui.fadeIn.el, ui.fadeOut.el, ui.smooth.into.el, ui.smooth.out.el),
      make("section", { class: "au-effects", "aria-label": "Effects" }, make("h2", { text: "Effects" }),
        make("div", { class: "au-row" }, ...ui.presets.map(([b]) => b)),
        make("div", { class: "au-grid" }, ...Sound.EFFECTS.map(k => ui.fx[k].el))),
      make("div", { class: "au-row" }, format, ui.save,
        button("Reset", () => effect(() => { resetEffects(); s.start = 0; s.end = item.seconds; s.voice = s.background = true; }), "quiet")));
    ui.jobs = [get, browse, ui.splitButton];
    root.replaceChildren(make("div", { class: "au-source" }, link, get, browse), ui.status, ui.matches, ui.empty, ui.editor);
    new ResizeObserver(drawAll).observe(ui.wave);
  }

  window.AudioView = {
    mount(el, context) {
      ctx = context;
      sound ??= Sound.create({ token: ctx.token, onMove: tick, onState: () => { showPlay(); tick(); }, onError: m => status(m, "error") });
      if (!root) { root = make("div", { class: "au-root" }); build(); }
      el.replaceChildren(root);
      if (waiting) { const p = waiting; waiting = null; openFile(p); }
    },
    open(path) { if (root) return openFile(path); waiting = path; },
    pause() { sound?.pause(); },
  };
})();
