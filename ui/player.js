/* Instant playback. Asks the engine for short pieces from the playhead on, so a change is heard
   straight away, and adds the effects. Saving runs the same pieces through the same effects. */
const Sound = (() => {
  "use strict";
  const EFFECTS = ["reverb", "echo", "bass", "spin", "muffle", "radio", "tape", "drive"];
  const ROOMS = { room: [0.7, 0.008, 6000], hall: [2.4, 0.02, 5000], space: [5.5, 0.035, 3800] };
  const FIRST = 0.4, MORE = 1, AHEAD = 1.6;
  const none = () => ({ ...Object.fromEntries(EFFECTS.map(k => [k, 0])), room: "hall" });
  const active = fx => EFFECTS.some(k => fx[k] > 0);

  // ---- effects
  /** The sound of a room: noise that dies away, treble first. The same every time. */
  function roomSound(ac, name) {
    const [seconds, gap, bright] = ROOMS[name], rate = ac.sampleRate, n = Math.round(seconds * rate);
    const buffer = ac.createBuffer(2, n, rate), before = Math.round(gap * rate);
    let seed = 7;
    for (let ch = 0; ch < 2; ch++) {
      const x = buffer.getChannelData(ch);
      let low = 0, deep = 0;
      for (let i = before; i < n; i++) {
        seed = (Math.imul(seed, 1664525) + 1013904223) | 0;
        const t = (i - before) / (n - before), grow = Math.min(1, (i - before) / (0.012 * rate));
        const soft = 1 - Math.exp(-2 * Math.PI * bright * Math.exp(-2.2 * t) / rate);
        low += (seed / 2147483648 - low) * soft;
        deep += (low - deep) * (1 - Math.exp(-2 * Math.PI * 180 / rate));
        x[i] = (low - deep) * grow * Math.exp(-6.9 * t) * (1 - t);
      }
    }
    return buffer;
  }
  /** Soft clipping up to 8 times louder. How hard it is driven is set by the gains around it. */
  const CLIP = Float32Array.from({ length: 8193 }, (_, i) => Math.tanh(8 * (i / 4096 - 1)));
  const push = amount => 1 + amount * 7;

  function effects(ac) {
    const gain = v => new GainNode(ac, { gain: v });
    const filter = (type, frequency, Q = 0.707) => new BiquadFilterNode(ac, { type, frequency, Q });
    const chain = (...n) => { n.reduce((a, b) => a.connect(b)); return n; };
    const input = gain(1), made = {};
    let last = input;
    /** An effect that replaces the sound while on, and is not in the way at all while off. */
    function insert(name, nodes) {
      const dry = gain(1), wet = gain(0), out = gain(1);
      last.connect(dry).connect(out);
      chain(last, ...nodes, wet, out);
      made[name] = { dry, wet }; last = out;
    }
    const wobble = new DelayNode(ac, { delayTime: 0.008, maxDelayTime: 0.05 }), wow = gain(0), flutter = gain(0);
    const slow = new OscillatorNode(ac, { frequency: 0.55 }), fast = new OscillatorNode(ac, { frequency: 6.3 });
    slow.connect(wow).connect(wobble.delayTime); fast.connect(flutter).connect(wobble.delayTime);
    slow.start(); fast.start();
    const old = filter("lowpass", 9000);
    insert("tape", [wobble, old]);
    const hard = gain(1 / 8), ease = gain(1);
    insert("drive", [hard, new WaveShaperNode(ac, { curve: CLIP, oversample: "4x" }), ease]);
    const make = gain(1), shelf = filter("lowshelf", 110);
    insert("bass", [make, shelf]);
    const high = filter("highpass", 300), high2 = filter("highpass", 300), peak = filter("peaking", 1700, 0.9);
    const low = filter("lowpass", 4000), low2 = filter("lowpass", 4000), into = gain(push(0.35) / 8), grit = new WaveShaperNode(ac, { curve: CLIP, oversample: "2x" }), loud = gain(1.2);
    peak.gain.value = 5;
    insert("radio", [high, high2, peak, into, grit, low, low2, loud]);
    const dull = filter("lowpass", 20000, 0.54), dull2 = filter("lowpass", 20000, 1.31);
    insert("muffle", [dull, dull2]);
    // Echo and reverb are added on top of the sound
    const delay = new DelayNode(ac, { delayTime: 0.35, maxDelayTime: 2 }), back = gain(0), echoWet = gain(0), afterEcho = gain(1);
    last.connect(afterEcho);
    const warm = filter("lowpass", 3500), thin = filter("highpass", 200);
    chain(last, delay, warm, thin, echoWet, afterEcho); thin.connect(back).connect(delay);
    const rooms = {}, dry = gain(1), send = gain(1), end = gain(1);
    afterEcho.connect(dry).connect(end); afterEcho.connect(send);
    const limiter = new AudioWorkletNode(ac, "limiter", { outputChannelCount: [2], channelCount: 2, channelCountMode: "explicit" });
    end.connect(limiter);
    const told = new Map(); // what each control was last told, to skip repeats
    /** Reverbs have to exist before the moment they are needed. */
    function prepare(name) {
      if (rooms[name]) return;
      const wet = rooms[name] = gain(0);
      send.connect(new ConvolverNode(ac, { buffer: roomSound(ac, name) })).connect(wet).connect(end);
    }
    /** when: "start" sets it outright, a time plans it for then, and nothing means now. */
    function set(fx, about, when) {
      // Halfway between two looks, more than one reverb can be sounding, and an effect can be partly in.
      const levels = fx.rooms || { [fx.room]: fx.reverb }, part = k => fx.mix?.[k] ?? (fx[k] > 0 ? 1 : 0);
      for (const k in levels) if (levels[k]) prepare(k);
      const to = (param, v) => {
        if (when !== undefined && told.get(param) === v) return;
        told.set(param, v);
        if (when === "start") return void (param.value = v);
        if (when === undefined) param.cancelScheduledValues(ac.currentTime);
        param.setTargetAtTime(v, when ?? ac.currentTime, 0.02);
      };
      for (const k in made) { to(made[k].wet.gain, part(k)); to(made[k].dry.gain, 1 - part(k)); }
      to(wow.gain, fx.tape * 0.0022); to(flutter.gain, fx.tape * 0.00009); to(old.frequency, 13000 - 8000 * fx.tape);
      to(hard.gain, push(fx.drive) / 8); to(ease.gain, (1 - 0.6 * fx.drive) / Math.tanh(push(fx.drive)));
      to(shelf.gain, fx.bass * 13); to(make.gain, 10 ** (-fx.bass * 4 / 20));
      for (const f of [high, high2]) to(f.frequency, 180 + 320 * fx.radio);
      for (const f of [low, low2]) to(f.frequency, 6500 - 3500 * fx.radio);
      for (const f of [dull, dull2]) to(f.frequency, 16000 * (220 / 16000) ** fx.muffle);
      let beat = about.bpm ? 45 / about.bpm / about.tempo : 0.35; // three quarters of a beat
      while (beat > 0.7) beat /= 2;
      to(delay.delayTime, beat); to(back.gain, fx.echo ? 0.2 + 0.4 * fx.echo : 0); to(echoWet.gain, fx.echo * 0.7);
      to(dry.gain, 1 - 0.4 * fx.reverb);
      for (const k in rooms) to(rooms[k].gain, (levels[k] || 0) * 1.3);
    }
    return { input, output: limiter, set, prepare };
  }

  // ---- parts of the song. A region is { start, end, tempo, semitones, fx }, and they cover it all.
  const regionAt = (list, t) => list.find(r => t < r.end - 1e-6) || list[list.length - 1];
  const sameSound = (a, b) => a.tempo === b.tempo && a.semitones === b.semitones;
  /** Neighbours the engine can make in one go, because only their effects differ. */
  function joined(list) {
    const out = [];
    for (const r of list) {
      const last = out[out.length - 1];
      if (last && sameSound(last, r)) last.end = r.end; else out.push({ ...r });
    }
    return out;
  }
  const STEP = 0.03;
  /** A look that is x of the way from a to b. */
  function between(a, b, x) {
    const mid = (p, q) => p + (q - p) * x, fx = { room: x < 0.5 ? a.fx.room : b.fx.room, mix: {}, rooms: {} };
    for (const k of EFFECTS) {
      const p = a.fx[k], q = b.fx[k];
      fx[k] = mid(p, q);
      // Effects that replace the sound come in early, while they are still weak
      fx.mix[k] = p && q ? 1 : q ? Math.min(1, x * 3) : p ? Math.min(1, (1 - x) * 3) : 0;
    }
    fx.rooms[a.fx.room] = a.fx.reverb * (1 - x);
    fx.rooms[b.fx.room] = (fx.rooms[b.fx.room] || 0) + b.fx.reverb * x;
    return { tempo: 2 ** mid(Math.log2(a.tempo), Math.log2(b.tempo)), semitones: mid(a.semitones, b.semitones), fx };
  }
  /** Turn smooth edges into many small steps. Regions with "into" or "out" blend over that many seconds. */
  function blended(list) {
    const out = [];
    const same = (a, b) => sameSound(a, b) && a.fx === b.fx;
    function glide(from, to, start, end) {
      const n = Math.max(1, Math.round((end - start) / STEP));
      for (let i = 0; i < n; i++) {
        const x = (i + 0.5) / n;
        out.push({ start: start + (end - start) * i / n, end: i === n - 1 ? end : start + (end - start) * (i + 1) / n, ...between(from, to, x * x * (3 - 2 * x)) });
      }
    }
    list.forEach((r, i) => {
      const before = list[i - 1], after = list[i + 1], size = r.end - r.start;
      // Where two parts touch, the first one's way out already leads into the second
      let into = before && !before.out && !same(before, r) ? r.into || 0 : 0, way = after && !same(after, r) ? r.out || 0 : 0;
      if (into + way > size) { const k = size / (into + way); into *= k; way *= k; }
      if (into) glide(before, r, r.start, r.start + into);
      if (size - into - way > 1e-6) out.push({ start: r.start + into, end: r.end - way, tempo: r.tempo, semitones: r.semitones, fx: r.fx });
      if (way) glide(r, after, r.end - way, r.end);
    });
    return out;
  }
  const within = (list, a, b) => list.filter(r => r.end > a + 1e-6 && r.start < b - 1e-6)
    .map(r => ({ ...r, start: Math.max(a, r.start), end: Math.min(b, r.end) }));
  /** How long the song from a to b lasts when played. */
  const lasts = (list, a, b) => within(list, a, b).reduce((sum, r) => sum + (r.end - r.start) / r.tempo, 0);

  // ---- playing
  function create({ token, onMove, onState, onError }) {
    let ac = null, node, fx, volume, item = null, want = null, runs = 0, oldest = 0;
    let line = []; // the sound being played, then the ones that follow it
    let at = 0, playing = false, changed = false, jump = false, busy = false, dropping = false, lead = 0.06, planned = 0;

    async function ask(body) {
      const r = await fetch("/sound/stream", { method: "POST", headers: { "X-Token": token, "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (!r.ok) throw new Error((await r.json()).error);
      const about = JSON.parse(r.headers.get("X-About")), all = new Float32Array(await r.arrayBuffer()), half = all.length / 2;
      return { ...about, sound: [all.slice(0, half), all.slice(half)] };
    }
    async function audio(rate) {
      if (ac?.sampleRate === rate) return;
      if (ac) { node.port.onmessage = null; ac.close(); }
      const mine = new AudioContext({ sampleRate: rate, latencyHint: "interactive" });
      await mine.audioWorklet.addModule("/ui/worklet.js");
      ac = mine;
      node = new AudioWorkletNode(ac, "player", { numberOfInputs: 0, outputChannelCount: [2] });
      fx = effects(ac); volume = new GainNode(ac);
      node.connect(fx.input); fx.output.connect(volume).connect(ac.destination);
      node.port.onmessage = ({ data: m }) => {
        if (m.dropped) return dropped(m.run);
        if (m.ended) { playing = false; onState(); return seek(want.from); }
        if (m.run < oldest) return;
        while (line.length > 1 && line[1].id <= m.run) line.shift();
        if (line[0]?.id === m.run) line[0].played = m.played;
        at = m.t; plan(m.time); onMove(); pump();
      };
      send();
      if (playing) ac.resume();
    }
    const about = r => ({ bpm: item.bpm, tempo: r.tempo });
    function send() {
      if (!ac || !want) return;
      node.port.postMessage({ type: "set", set: { playing, start: want.start, end: want.to, loop: want.loop, spins: want.regions.map(r => ({ end: r.end, spin: r.fx.spin })) } });
      for (const r of want.regions) if (r.fx.reverb && !r.fx.rooms) fx.prepare(r.fx.room);
      const here = regionAt(want.regions, at);
      fx.set(here.fx, about(here)); planned = 0;
    }
    /** Line the coming effects up with the exact moments they begin. */
    function plan(time) {
      if (!playing || !line.length) return;
      const list = want.regions, soon = ac.currentTime + 0.15;
      let i = list.indexOf(regionAt(list, at)), when = time + (Math.min(list[i].end, want.to) - at) / list[i].tempo;
      for (let guard = 0; when < soon && guard < 40; guard++) {
        const here = list[i];
        if (here.end < want.to - 1e-6) i++;
        else if (want.loop) i = list.indexOf(regionAt(list, want.from));
        else return;
        const next = list[i];
        if (when > planned + 0.001) {
          if (next.fx !== here.fx || next.tempo !== here.tempo) fx.set(next.fx, about(next), Math.max(when, ac.currentTime));
          planned = when;
        }
        when += (Math.min(next.end, want.to) - Math.max(next.start, here.end < want.to - 1e-6 ? next.start : want.from)) / next.tempo;
      }
    }
    /** A request for what comes at second r of the song. */
    const body = (r, extra) => ({ id: item.id, settings: { ...want.settings, fade_in: 0, fade_out: 0, tempo: 1, semitones: 0 }, ...extra,
      steps: want.steps.filter(s => s.end > r - 0.01 && s.start < r + 2 * extra.want + 1).map(s => [s.end, s.tempo, s.semitones]) });
    /** Seconds of sound ready after the playhead. */
    function ahead() {
      let sum = -line[0].played;
      line.forEach((r, i) => { sum += i < line.length - 1 ? lasts(want.steps, r.t, r.until) : r.made; });
      return sum;
    }
    async function begin(t, how) {
      const id = ++runs, w = want, got = await ask(body(t, { want: FIRST, at: t }));
      return { got, w, run: { id, t, source: w.source, shape: w.shape, until: w.to, made: got.sound[0].length / got.rate, played: 0, go_on: got.go_on }, how: { when: t, ...how } };
    }
    function post({ got, run, how }) {
      node.port.postMessage({ type: "piece", run: { id: run.id, ...how }, path: got.path, sound: got.sound }, got.sound.map(x => x.buffer));
    }
    /** Keep the sound a little ahead of the playhead. Only one request at a time. */
    async function pump() {
      if (busy || !item || !want) return;
      busy = true;
      try {
        while (!dropping) {
          const mine = item;
          if (changed) {
            const leap = jump || !playing || !line.length;
            changed = jump = false;
            const t = Math.min(leap ? at : at + lead * regionAt(want.regions, at).tempo, want.to - 0.001), began = performance.now();
            if (leap) oldest = runs + 1;
            const next = await begin(t, { jump: leap, replace: true });
            if (mine !== item || jump) continue;
            await audio(next.got.rate);
            lead = Math.min(0.25, lead * 0.6 + 0.4 * ((performance.now() - began) / 1000 + 0.025));
            line = [next.run]; planned = 0; post(next);
            if (want.key !== next.w.key) refit();
            continue;
          }
          const last = line[line.length - 1];
          if (!last || ahead() > AHEAD) break;
          const upTo = last.go_on[0]; // the second of the song it has reached
          if (upTo < last.until + 0.12 * regionAt(want.steps, last.until - 0.001).tempo) {
            const got = await ask(body(upTo, { want: MORE, at: 0, go_on: last.go_on }));
            if (mine !== item || changed || !line.includes(last)) continue;
            last.go_on = got.go_on; last.made += got.sound[0].length / got.rate;
            node.port.postMessage({ type: "piece", run: { id: last.id, more: true }, path: got.path, sound: got.sound }, got.sound.map(x => x.buffer));
          } else {
            if (!want.loop) break;
            const w = want, next = await begin(want.from, { when: last.until });
            if (mine !== item || changed || dropping || w !== want || !line.includes(last)) continue;
            line.push(next.run); post(next);
          }
        }
      } catch (e) { playing = false; send(); onError(e.message); onState(); }
      finally { busy = false; }
    }
    /** The plan after the playhead changed: keep what is playing, and redo what follows. */
    function refit() {
      if (!line.length) return;
      if (!playing || line[0].source !== want.source || line[0].shape !== want.shape) { changed = true; return; }
      dropping = true; node.port.postMessage({ type: "drop" });
    }
    function dropped(id) {
      dropping = false;
      const now = line.find(r => r.id === id);
      if (now && now.source === want.source && now.shape === want.shape) { now.until = want.to; line = [now]; }
      else changed = true;
      pump();
    }
    function seek(t) { at = t; jump = changed = true; oldest = runs + 1; if (ac && want) send(); pump(); onMove(); }

    return {
      get playing() { return playing; },
      get at() { return at; },
      load(next) { item = next; want = null; line = []; playing = changed = dropping = false; at = 0; oldest = runs + 1; if (ac) node.port.postMessage({ type: "clear" }); },
      /** { settings, start, end, from, to, loop, regions }: from and to are what Play covers. */
      update(next) {
        const source = JSON.stringify([next.settings.voice, next.settings.background]);
        const steps = joined(next.regions), shape = JSON.stringify(steps.map(r => [r.end, r.tempo, r.semitones]));
        const key = JSON.stringify([source, shape, next.from, next.to, next.loop]), before = want?.key;
        want = { ...next, source, steps, shape, key }; send();
        if (!before) changed = true;
        else if (before !== key && !dropping) refit();
        pump();
      },
      seek,
      play() { if (!item) return; playing = true; ac?.resume(); send(); pump(); onState(); },
      pause() { if (!playing) return; playing = false; send(); onState(); },
      volume(v) { if (ac) volume.gain.setTargetAtTime(v, ac.currentTime, 0.006); },
      /** The whole selection with every part's changes, as raw stereo floats ready to save. */
      async render() {
        const w = want, seconds = lasts(w.regions, w.start, w.end), made = [];
        let rate = 0, go_on = null, second = w.start;
        for (let done = 0; done < seconds + 0.001;) {
          const n = Math.max(0.05, Math.min(20, seconds + 0.01 - done)), got = await ask(body(second, { want: n, at: w.start, go_on }));
          go_on = got.go_on; second = go_on[0]; rate = got.rate; made.push(got.sound); done += n;
        }
        const total = Math.round(seconds * rate), extra = Math.round(0.004 * rate); // the limiter's look-ahead
        const off = new OfflineAudioContext(2, total + extra, rate);
        await off.audioWorklet.addModule("/ui/worklet.js");
        const buffer = off.createBuffer(2, total, rate), out = [buffer.getChannelData(0), buffer.getChannelData(1)];
        let i = 0;
        for (const sound of made) { const n = Math.min(sound[0].length, total - i); out.forEach((x, ch) => x.set(sound[ch].subarray(0, n), i)); i += n; }
        const looks = within(w.regions, w.start, w.end), begins = [], pair = [0, 0];
        let turn = looks[0].fx.spin, time = 0;
        for (const r of looks) {
          begins.push(time);
          const a = Math.round(time * rate); time += (r.end - r.start) / r.tempo;
          for (let k = a, b = Math.min(total, Math.round(time * rate)); k < b; k++) {
            turn += (r.fx.spin - turn) * 0.0005;
            if (turn < 0.001) continue;
            spin(out[0][k], out[1][k], r.start - w.start + (k - a) / rate * r.tempo, turn, pair);
            out[0][k] = pair[0]; out[1][k] = pair[1];
          }
        }
        const graph = effects(off), source = new AudioBufferSourceNode(off, { buffer });
        looks.forEach((r, i) => { if (!i || r.fx !== looks[i - 1].fx || r.tempo !== looks[i - 1].tempo) graph.set(r.fx, about(r), i ? begins[i] : "start"); });
        source.connect(graph.input); graph.output.connect(off.destination); source.start();
        const done = await off.startRendering(), a = done.getChannelData(0), b = done.getChannelData(1), all = new Float32Array(total * 2);
        for (let k = 0; k < total; k++) { all[2 * k] = a[k + extra]; all[2 * k + 1] = b[k + extra]; }
        return all;
      },
      /** Needed when the engine alone can't make the file: effects, or parts that differ. */
      get special() { const r = within(want.regions, want.start, want.end); return joined(r).length > 1 || r.some(x => active(x.fx)); },
      async save() {
        const sound = await this.render(), list = within(want.regions, want.start, want.end);
        // One speed that gives the same length, which is all the saving side needs to know
        const tempo = list.every(r => r.tempo === list[0].tempo) ? list[0].tempo : (want.end - want.start) / lasts(list, want.start, want.end);
        const settings = { ...want.settings, tempo, semitones: 0 };
        const r = await fetch("/sound/save", { method: "POST", headers: { "X-Token": token, "X-About": JSON.stringify({ id: item.id, settings }), "Content-Type": "application/octet-stream" }, body: sound });
        const got = await r.json();
        if (!r.ok) throw new Error(got.error);
        return got;
      },
    };
  }
  return { create, none, active, lasts, blended, EFFECTS, ROOMS };
})();
