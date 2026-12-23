/* Canvas waveform viewer: wheel zoom, drag pan, annotations. Time unit is clks (60 MHz). */
class Wave {
  constructor(canvas, readout, fclk = 60e6) {
    this.c = canvas; this.ctx = canvas.getContext("2d"); this.readout = readout; this.fclk = fclk;
    this.end = 1; this.nets = []; this.ann = [];
    this.t0 = 0; this.t1 = 1;
    this.label = 78; this.rowH = 46; this.axisH = 26;
    const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    this.css = css;
    canvas.addEventListener("wheel", (e) => { e.preventDefault(); this.zoomAt(e.offsetX, e.deltaY < 0 ? 0.8 : 1.25); }, { passive: false });
    let drag = null;
    canvas.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, t0: this.t0, t1: this.t1 }; canvas.setPointerCapture(e.pointerId); canvas.classList.add("drag"); });
    canvas.addEventListener("pointerup", () => { drag = null; canvas.classList.remove("drag"); });
    canvas.addEventListener("pointermove", (e) => {
      if (drag) {
        const dt = (e.clientX - drag.x) * (drag.t1 - drag.t0) / this.plotW();
        this.setView(drag.t0 - dt, drag.t1 - dt, true);
      }
      this.hover(e.offsetX, e.offsetY);
    });
    canvas.addEventListener("pointerleave", () => { if (this.readout) this.readout.textContent = ""; });
    new ResizeObserver(() => this.render()).observe(canvas);
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => this.render());
  }
  plotW() { return Math.max(10, this.c.clientWidth - this.label - 8); }
  setData({ end, nets, ann }) {
    this.end = Math.max(1, end); this.nets = nets; this.ann = ann || [];
    this.c.style.height = (this.axisH + Math.max(1, nets.length) * this.rowH + 10) + "px";
    this.fit();
  }
  setAnn(ann) { this.ann = ann; this.render(); }
  fit() { this.setView(-this.end * 0.01, this.end * 1.01); }
  zoom(f) { const m = this.label + this.plotW() / 2; this.zoomAt(m, f); }
  zoomAt(px, f) {
    const t = this.xToT(px), w = (this.t1 - this.t0) * f;
    const frac = (t - this.t0) / (this.t1 - this.t0);
    this.setView(t - frac * w, t + (1 - frac) * w);
  }
  setView(a, b, keepWidth) {
    const span = Math.max(8, b - a), max = this.end * 1.2 + 20;
    if (!keepWidth && span > max) { a = -this.end * 0.01; b = a + max; }
    this.t0 = a; this.t1 = a + span; this.render();
  }
  xToT(px) { return this.t0 + (px - this.label) * (this.t1 - this.t0) / this.plotW(); }
  tToX(t) { return this.label + (t - this.t0) * this.plotW() / (this.t1 - this.t0); }
  fmt(clk) {
    const ns = clk * 1e9 / this.fclk, a = Math.abs(ns);
    if (a >= 1e6) return (ns / 1e6).toFixed(3) + " ms";
    if (a >= 1e3) return (ns / 1e3).toFixed(2) + " µs";
    return ns.toFixed(1) + " ns";
  }
  levelAt(ch, t) {           // ch = flat [t,v,t,v...], first entry at t=0
    let lo = 0, hi = ch.length / 2 - 1, r = 0;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (ch[2 * m] <= t) { r = ch[2 * m + 1]; lo = m + 1; } else hi = m - 1; }
    return r;
  }
  hover(x, y) {
    if (!this.readout) return;
    const t = Math.round(this.xToT(x));
    const row = Math.floor((y - this.axisH) / this.rowH);
    let s = `${this.fmt(t)}  (clk ${t})`;
    if (row >= 0 && row < this.nets.length && x >= this.label) s += `  ${this.nets[row].name} = ${this.levelAt(this.nets[row].ch, t)}`;
    this.readout.textContent = s;
  }
  firstIdx(ch, t) {           // first index i with ch[2i] > t, minus one (state at t)
    let lo = 0, hi = ch.length / 2 - 1, r = 0;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (ch[2 * m] <= t) { r = m; lo = m + 1; } else hi = m - 1; }
    return r;
  }
  render() {
    const c = this.c, dpr = devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
    if (!W || !H) return;
    if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
    const x = this.ctx; x.setTransform(dpr, 0, 0, dpr, 0, 0);
    const css = this.css, hi = css("--w-hi"), lo = css("--w-lo"), grid = css("--w-grid"), fg = css("--fg"), muted = css("--muted"), annc = css("--w-ann"), err = css("--err");
    x.fillStyle = css("--w-bg"); x.fillRect(0, 0, W, H);
    // axis
    const span = this.t1 - this.t0, pw = this.plotW();
    const nsPerPx = span * (1e9 / this.fclk) / pw;
    const want = nsPerPx * 110, pow = Math.pow(10, Math.floor(Math.log10(want)));
    const step_ns = [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= want) || pow * 10;
    const step = step_ns * this.fclk / 1e9;
    x.font = "11px ui-monospace, Menlo, Consolas, monospace"; x.textBaseline = "middle";
    x.strokeStyle = grid; x.fillStyle = muted; x.lineWidth = 1;
    const bodyB = this.axisH + this.nets.length * this.rowH;
    for (let t = Math.ceil(this.t0 / step) * step; t < this.t1; t += step) {
      const px = Math.round(this.tToX(t)) + .5;
      if (px < this.label) continue;
      x.beginPath(); x.moveTo(px, this.axisH - 5); x.lineTo(px, bodyB); x.stroke();
      x.fillText(this.fmt(t), px + 3, 11);
    }
    // rows
    this.nets.forEach((n, i) => {
      const top = this.axisH + i * this.rowH, yH = top + 8, yL = top + 24;
      x.fillStyle = fg; x.font = "12px ui-monospace, Menlo, Consolas, monospace"; x.textAlign = "left";
      x.fillText(n.name, 8, top + this.rowH / 2);
      x.strokeStyle = grid; x.beginPath(); x.moveTo(0, top + this.rowH - .5); x.lineTo(W, top + this.rowH - .5); x.stroke();
      x.save(); x.beginPath(); x.rect(this.label, top, pw + 8, this.rowH); x.clip();
      const ch = n.ch, i0 = this.firstIdx(ch, this.t0);
      let prevY = null;
      x.lineWidth = 1.6; x.strokeStyle = hi; x.beginPath();
      let dense = 0;
      for (let k = i0; k < ch.length / 2; k++) {
        const t = ch[2 * k], v = ch[2 * k + 1];
        if (t > this.t1 && k > i0) { if (prevY !== null) x.lineTo(this.tToX(this.t1) + 4, prevY); prevY = null; break; }
        const px = Math.max(this.label - 2, this.tToX(t)), y = v ? yH : yL;
        if (prevY === null) x.moveTo(px, y); else { x.lineTo(px, prevY); x.lineTo(px, y); }
        prevY = y;
        if (k > i0 && (t - ch[2 * (k - 1)]) / span * pw < 1) dense++;
      }
      if (prevY !== null) x.lineTo(this.label + pw + 8, prevY);
      x.stroke();
      x.restore();
      if (dense > 40 && !this.ann.some((a) => a.net === n.name)) { x.fillStyle = lo; x.font = "10px system-ui"; x.fillText("zoom in: edges closer than 1 px", this.label + 6, top + this.rowH - 3); }
    });
    // annotations
    x.font = "11px ui-monospace, Menlo, Consolas, monospace";
    for (const a of this.ann) {
      const row = this.nets.findIndex((n) => n.name === a.net);
      if (row < 0) continue;
      const x0 = this.tToX(a.t0), x1 = this.tToX(a.t1);
      if (x1 < this.label || x0 > W || x1 - x0 < 3) continue;
      const top = this.axisH + row * this.rowH + 28;
      const l = Math.max(x0, this.label), w = x1 - l;
      x.fillStyle = a.err ? err + "55" : annc; x.fillRect(l, top - 1, w, 15);
      x.strokeStyle = a.err ? err : hi; x.lineWidth = 1; x.strokeRect(l + .5, top - .5, w, 14);
      if (w > 28) { x.save(); x.beginPath(); x.rect(l, top, w, 14); x.clip(); x.fillStyle = fg; x.textAlign = "left"; x.fillText(a.text, l + 4, top + 7); x.restore(); }
    }
    // label separator
    x.strokeStyle = grid; x.beginPath(); x.moveTo(this.label - .5, 0); x.lineTo(this.label - .5, H); x.stroke();
    x.textAlign = "left";
  }
}
window.Wave = Wave;
