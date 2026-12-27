// Runs in the audio thread: plays the pieces the engine makes, and keeps the volume safe.
// The page loads this file too, so saving uses the same spin() as playing.
const SPIN_SECONDS = 8;

/** 8D: move the sound around the head. t is seconds into the selection. */
function spin(l, r, t, amount, out) {
  const p = Math.sin(2 * Math.PI * t / SPIN_SECONDS) * amount;
  const a = (p <= 0 ? p + 1 : p) * Math.PI / 2, c = Math.cos(a), s = Math.sin(a);
  if (p <= 0) { out[0] = l + r * c; out[1] = r * s; } else { out[0] = l * c; out[1] = r + l * s; }
}

if (globalThis.registerProcessor) {
  registerProcessor("player", class extends AudioWorkletProcessor {
    constructor() {
      super();
      this.cur = this.old = null;
      this.queue = []; // sounds to change to, each at its own moment
      this.playing = this.loop = false;
      this.level = this.fade = this.tick = this.spinNow = 0;
      this.start = 0; this.end = Infinity;
      this.spins = [];
      this.a = [0, 0];
      this.port.onmessage = ({ data: m }) => {
        if (m.type === "piece") {
          const run = [this.cur, ...this.queue].find(r => r?.id === m.run.id);
          if (run) this.add(run, m);
          else if (!m.run.more) {
            if (m.run.replace) this.queue = [];
            const fresh = { ...m.run, pieces: [], path: [], ready: 0, i: 0, off: 0 };
            this.add(fresh, m); this.queue.push(fresh);
          }
        } else if (m.type === "drop") { this.queue = []; this.port.postMessage({ dropped: true, run: this.cur?.id }); }
        else if (m.type === "clear") { this.cur = this.old = null; this.queue = []; }
        else Object.assign(this, m.set);
      };
    }
    /** path says which second of the song each stretch of samples begins at, and how fast it moves. */
    add(run, m) {
      let i = run.ready;
      for (const [n, t, tempo] of m.path) { run.path.push({ i, t, tempo }); i += n; }
      run.pieces.push(m.sound); run.ready += m.sound[0].length;
    }
    at(run) {
      while (run.path.length > 1 && run.i >= run.path[1].i) run.path.shift();
      const p = run.path[0];
      return p.t + (run.i - p.i) / sampleRate * p.tempo;
    }
    skip(run, n) {
      run.i += n; run.off += n;
      while (run.pieces.length && run.off >= run.pieces[0][0].length) run.off -= run.pieces.shift()[0].length;
    }
    /** Change to the next sound once this one reaches the moment `when`. */
    swap() {
      const n = this.queue[0];
      if (this.cur && !n.jump) {
        const now = this.at(this.cur);
        if (now < n.when - 1e-4 && (this.playing || !n.replace)) return;
        if (n.replace) { // catch up with where the song has got to
          for (let left; (left = now - this.at(n)) > 1e-4;) {
            const step = Math.ceil(Math.min(256, left / n.path[0].tempo * sampleRate));
            if (n.i + step + 256 > n.ready) return;
            this.skip(n, step);
          }
        } else {
          const late = Math.round((now - n.when) / this.cur.path[0].tempo * sampleRate);
          if (late + 256 > n.ready) return;
          if (late > 0) this.skip(n, late);
        }
      }
      this.old = this.playing && this.level > 0 ? this.cur : null;
      this.cur = n; this.queue.shift(); this.fade = this.old ? 0 : 1;
    }
    process(_, [out]) {
      const [L, R] = out, step = 1 / (0.008 * sampleRate), blend = 1 / (0.025 * sampleRate);
      if (this.queue.length) this.swap();
      const run = this.cur;
      if (run && (this.playing || this.level > 0)) {
        const here = this.at(run), turn = this.spins.find(x => here < x.end)?.spin || 0;
        for (let i = 0; i < L.length; i++) {
          if (run.i >= run.ready) break;
          const t = this.at(run);
          if (this.playing && !this.loop && t >= this.end) { this.playing = false; this.level = 0; this.port.postMessage({ ended: true }); break; }
          this.level = Math.min(1, Math.max(0, this.level + (this.playing ? step : -step)));
          if (!this.playing && !this.level) break;
          let l = run.pieces[0][0][run.off], r = run.pieces[0][1][run.off];
          this.skip(run, 1);
          if (this.old) {
            const o = this.old;
            if (this.fade >= 1 || o.i >= o.ready) this.old = null;
            else {
              const w = Math.sin(this.fade * Math.PI / 2) ** 2;
              l = l * w + o.pieces[0][0][o.off] * (1 - w); r = r * w + o.pieces[0][1][o.off] * (1 - w);
              this.skip(o, 1); this.fade += blend;
            }
          }
          this.spinNow += (turn - this.spinNow) * 0.0005;
          if (this.spinNow > 0.001) { spin(l, r, t - this.start, this.spinNow, this.a); [l, r] = this.a; }
          L[i] = l * this.level; R[i] = r * this.level;
        }
      }
      if (++this.tick % 6 === 0 && run) this.port.postMessage({ run: run.id, t: this.at(run), played: run.i / sampleRate, time: currentTime + L.length / sampleRate });
      return true;
    }
  });

  // Looks 4 ms ahead, so peaks are turned down smoothly before they arrive.
  registerProcessor("limiter", class extends AudioWorkletProcessor {
    constructor() {
      super();
      const n = this.n = Math.round(0.004 * sampleRate);
      this.buf = [new Float32Array(n), new Float32Array(n)];
      this.need = new Float64Array(n).fill(1); this.mins = new Float64Array(n).fill(1);
      this.sum = n; this.i = 0; this.gain = 1; this.release = 1 - Math.exp(-1 / (0.12 * sampleRate));
    }
    process([input], [out]) {
      const [L, R] = out, l = input[0], r = input[1] || input[0], n = this.n;
      for (let i = 0; i < L.length; i++) {
        const a = l ? l[i] : 0, b = r ? r[i] : 0, k = this.i;
        this.need[k] = Math.min(1, 0.94 / Math.max(1e-9, Math.abs(a), Math.abs(b)));
        if (this.need[k] <= this.low) { this.low = this.need[k]; this.lowAt = k; }
        else if (this.lowAt === undefined || k === this.lowAt) {
          this.low = 1; for (let j = 0; j < n; j++) if (this.need[j] <= this.low) { this.low = this.need[j]; this.lowAt = j; }
        }
        this.gain = this.low < this.gain ? this.low : this.gain + (this.low - this.gain) * this.release;
        this.sum += this.gain - this.mins[k]; this.mins[k] = this.gain;
        const g = this.sum / n;
        const x = this.buf[0][k], y = this.buf[1][k];
        this.buf[0][k] = a; this.buf[1][k] = b;
        L[i] = x * g; R[i] = y * g;
        this.i = (k + 1) % n;
      }
      return true;
    }
  });
}
