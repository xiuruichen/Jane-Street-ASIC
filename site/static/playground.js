/* Lyrebird playground UI. Heavy lifting happens in worker.js (Pyodide) and playground.py. */
(async function () {
  const $ = (id) => document.getElementById(id);
  const statusEl = $("pg-status"), msgEl = $("pg-msg");
  const setStatus = (state, msg) => { statusEl.dataset.state = state; msgEl.textContent = msg; };
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // -- data ------------------------------------------------------------------
  const cfg = await (await fetch("config.json")).json();
  const FW = await (await fetch("firmware.json")).json();
  const byName = Object.fromEntries(FW.firmware.map((f) => [f.name, f]));

  // -- service worker first, so that Pyodide downloads land in the cache --------
  if ("serviceWorker" in navigator) {
    try {
      await navigator.serviceWorker.ready;
      if (!navigator.serviceWorker.controller) {
        await Promise.race([new Promise((r) => navigator.serviceWorker.addEventListener("controllerchange", r, { once: true })), new Promise((r) => setTimeout(r, 2500))]);
      }
    } catch (e) { /* run without offline support */ }
  }

  // -- worker RPC --------------------------------------------------------------
  const worker = new Worker("worker.js");
  let nextId = 1;
  const pending = new Map();
  let onProgress = null;
  worker.onmessage = (ev) => {
    const m = ev.data;
    if (m.type === "status") setStatus("loading", m.msg);
    else if (m.type === "progress") onProgress && onProgress(m.frac);
    else if (m.type === "reply") {
      const p = pending.get(m.id); pending.delete(m.id);
      m.ok ? p.res(m.result) : p.rej(new Error(m.error));
    }
  };
  worker.onerror = (e) => setStatus("error", "Worker error: " + (e.message || "failed to start"));
  const rpc = (msg) => new Promise((res, rej) => { const id = nextId++; pending.set(id, { res, rej }); worker.postMessage({ ...msg, id }); });

  // -- editor ------------------------------------------------------------------
  const src = $("src"), gutter = $("gutter");
  let errLines = new Set();
  function drawGutter() {
    const n = src.value.split("\n").length;
    let h = "";
    for (let i = 1; i <= n; i++) h += errLines.has(i) ? `<span class="errline">${i}</span>` : `${i}\n`;
    gutter.innerHTML = h;
    gutter.scrollTop = src.scrollTop;
  }
  src.addEventListener("input", () => { errLines = new Set(); drawGutter(); });
  src.addEventListener("scroll", () => { gutter.scrollTop = src.scrollTop; });
  src.addEventListener("keydown", (e) => {
    if (e.key === "Tab") { e.preventDefault(); const s = src.selectionStart; src.setRangeText("    ", s, src.selectionEnd, "end"); src.dispatchEvent(new Event("input")); }
  });
  function gotoLine(n) {
    const lines = src.value.split("\n"); let pos = 0;
    for (let i = 0; i < n - 1; i++) pos += lines[i].length + 1;
    src.focus(); src.setSelectionRange(pos, pos + (lines[n - 1] || "").length);
    src.scrollTop = Math.max(0, (n - 5) * 17);
  }

  // -- examples ----------------------------------------------------------------
  const sel = $("example");
  const recipes = FW.firmware.filter((f) => f.recipe).map((f) => f.name);
  sel.innerHTML = `<optgroup label="With a ready-made run">${recipes.map((n) => `<option value="${n}">${n}.pasm</option>`).join("")}</optgroup>` +
    `<optgroup label="All firmware (assemble, then pick pins to run)">${FW.firmware.filter((f) => !f.recipe).map((f) => `<option value="${f.name}">${f.name}.pasm</option>`).join("")}</optgroup>`;

  const pinsEl = $("pins");
  for (let p = 0; p < 16; p++) {
    const isIn = p >= 8 && p <= 12;
    pinsEl.insertAdjacentHTML("beforeend", `<label class="${isIn ? "in" : ""}" title="${isIn ? "input only" : p >= 13 ? "output only" : "bidirectional"}"><input type="checkbox" data-pin="${p}">P${p}</label>`);
  }
  const pinBoxes = [...pinsEl.querySelectorAll("input")];
  const getPins = () => pinBoxes.filter((b) => b.checked).map((b) => +b.dataset.pin);

  function loadExample(name) {
    const f = byName[name]; if (!f) return;
    const r = Object.assign({}, FW.default, f.recipe || {});
    src.value = f.source; errLines = new Set(); drawGutter();
    $("example-info").textContent = [f.meta["Spec"], f.meta["Instructions"] && ("Instructions: " + f.meta["Instructions"])].filter(Boolean).join(" | ");
    const d = Object.assign({}, Object.fromEntries(f.defines.filter(([k]) => k === "BAUD")), r.defines || {});
    $("defines").value = Object.entries(d).map(([k, v]) => `${k}=${v}`).join(" ");
    $("tx-mode").value = (r.tx || {}).mode || "words"; $("tx-data").value = (r.tx || {}).data || "";
    $("clks").value = r.clks;
    pinBoxes.forEach((b) => { b.checked = r.pins.includes(+b.dataset.pin); });
    const st = r.stim;
    $("stim-on").checked = !!st;
    if (st) { $("stim-pin").value = st.pin; $("stim-baud").value = st.baud; $("stim-text").value = st.text; }
    decoders = (r.decoders || []).map((x) => ({ ...x })); drawDecoders();
    $("asm-out").innerHTML = ""; $("asm-out").removeAttribute("data-words");
    $("res-body").dataset.state = "idle"; $("res-body").innerHTML = '<span class="muted">Nothing run yet.</span>';
    lastRun = null; wave.setData({ end: 1, nets: [], ann: [] }); $("btn-vcd").disabled = true;
    timeHint();
    history.replaceState(null, "", "#" + name);
  }
  sel.addEventListener("change", () => loadExample(sel.value));

  // -- decoders ----------------------------------------------------------------
  let decoders = [];
  const DEC_DEFAULT = { uart: { kind: "uart", pin: 14 }, spi: { kind: "spi", sck: 0, mosi: 1, cs: 2, mode: 0, bits: 8 }, ws2812: { kind: "ws2812", pin: 14 } };
  function drawDecoders() {
    const box = $("decoders"); box.innerHTML = "";
    decoders.forEach((d, i) => {
      const row = document.createElement("div"); row.className = "dec-row";
      const n = (k, label, w) => `<label>${label} <input type="number" class="pin" data-k="${k}" value="${d[k] ?? ""}" min="0" max="15" ${w || ""}></label>`;
      let h = `<select data-k="kind"><option value="uart">UART</option><option value="spi">SPI</option><option value="ws2812">WS2812</option></select>`;
      if (d.kind === "uart") h += n("pin", "pin P") + `<label>baud <input type="number" data-k="baud" value="${d.baud ?? ""}" placeholder="BAUD define"></label>`;
      if (d.kind === "ws2812") h += n("pin", "pin P");
      if (d.kind === "spi") h += n("sck", "SCK P") + n("mosi", "MOSI P") + n("miso", "MISO P") + n("cs", "CS P") +
        `<label>mode <input type="number" class="pin" data-k="mode" value="${d.mode ?? 0}" min="0" max="3"></label><label>bits <input type="number" class="pin" data-k="bits" value="${d.bits ?? 8}" min="1" max="32"></label>`;
      h += `<button class="btn" data-del style="padding:.1rem .5rem" aria-label="Remove decoder">x</button>`;
      row.innerHTML = h;
      row.querySelector('[data-k="kind"]').value = d.kind;
      row.addEventListener("change", (e) => {
        const k = e.target.dataset.k; if (!k) return;
        if (k === "kind") decoders[i] = { ...DEC_DEFAULT[e.target.value] };
        else decoders[i][k] = e.target.value === "" ? undefined : (e.target.type === "number" ? +e.target.value : e.target.value);
        drawDecoders(); applyDecoders();
      });
      row.querySelector("[data-del]").addEventListener("click", () => { decoders.splice(i, 1); drawDecoders(); applyDecoders(); });
      box.appendChild(row);
    });
  }
  $("dec-add").addEventListener("click", () => { decoders.push({ ...DEC_DEFAULT.uart }); drawDecoders(); applyDecoders(); });

  function parseDefines() {
    const d = {};
    for (const tok of $("defines").value.split(/[\s,]+/).filter(Boolean)) {
      const m = tok.match(/^(\w+)=(-?(?:0[xX][0-9a-fA-F]+|\d+))$/);
      if (!m) throw new Error(`bad define "${tok}" (use NAME=INT)`);
      d[m[1]] = Number(m[2]);
    }
    return d;
  }
  function parseTx() {
    const t = $("tx-data").value;
    if ($("tx-mode").value === "text") return [...new TextEncoder().encode(t)];
    return t.split(/[\s,]+/).filter(Boolean).map((x) => {
      if (!/^(0[xX][0-9a-fA-F]+|\d+)$/.test(x)) throw new Error(`bad TX word "${x}"`);
      return Number(x) >>> 0;
    });
  }

  // -- assemble ----------------------------------------------------------------
  const asmOut = $("asm-out");
  async function assemble() {
    let defs;
    try { defs = parseDefines(); } catch (e) { asmOut.innerHTML = `<span class="err">${esc(e.message)}</span>`; return null; }
    const r = await rpc({ type: "assemble", src: src.value, defines: defs });
    errLines = new Set();
    if (!r.ok) {
      r.errors.forEach((e) => errLines.add(e.line));
      asmOut.innerHTML = r.errors.map((e) => `<span class="err" data-line="${e.line}">line ${e.line}${e.col ? ", col " + e.col : ""}: ${esc(e.msg)}</span>`).join("");
      asmOut.querySelectorAll("[data-line]").forEach((el) => el.addEventListener("click", () => gotoLine(+el.dataset.line)));
      asmOut.removeAttribute("data-words");
      drawGutter(); gotoLine(r.errors[0].line);
      return null;
    }
    drawGutter();
    const wordsTxt = r.words.map((w, i) => `${String(i).padStart(3, " ")}  ${w}`).join("\n");
    asmOut.dataset.words = r.words.length;
    asmOut.innerHTML = `<div class="ok">Assembled: ${r.words.length} words (of 256), divider ${r.div} clks/tick.</div>
      <div class="tabs" role="tablist"><button role="tab" aria-selected="true" data-t="w">Words</button><button role="tab" aria-selected="false" data-t="d">Disassembly</button></div>
      <div class="words" id="asm-view"></div>`;
    const view = $("asm-view"); view.textContent = wordsTxt;
    asmOut.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
      asmOut.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", x === b));
      view.textContent = b.dataset.t === "w" ? wordsTxt : r.listing;
    }));
    return r;
  }
  $("btn-assemble").addEventListener("click", () => assemble().catch((e) => setStatus("error", e.message)));

  // -- run ---------------------------------------------------------------------
  const wave = new Wave($("wave"), $("readout"));
  let lastRun = null;
  const clksEl = $("clks");
  function timeHint() { $("clks-time").textContent = `= ${(+clksEl.value / 60).toLocaleString(undefined, { maximumFractionDigits: 1 })} µs at 60 MHz`; }
  clksEl.addEventListener("input", timeHint);

  function specs(defs) {
    return decoders.map((d) => {
      const s = { ...d };
      if (s.kind === "uart" && !s.baud) s.baud = defs.BAUD || 115200;
      for (const k of ["miso", "mosi", "cs"]) if (s[k] === undefined || s[k] === null || s[k] === "") delete s[k];
      return s;
    });
  }
  function netsFor(run) {
    return Object.keys(run.nets).sort((a, b) => +a.slice(1) - +b.slice(1)).map((name) => ({ name, ch: run.nets[name] }));
  }
  async function applyDecoders() {
    if (!lastRun) return;
    let defs = {}; try { defs = parseDefines(); } catch (e) { /* reported at run */ }
    const d = await rpc({ type: "decode", specs: specs(defs) });
    lastRun.dec = d;
    wave.setAnn(d.ann);
    showResults();
  }
  function showResults() {
    const r = lastRun.res, d = lastRun.dec || { lines: [], text: "" };
    const rows = [];
    rows.push(["Ran", `${r.ran.toLocaleString()} clks (${(r.ran / 60).toFixed(1)} µs of chip time) in ${r.wall.toFixed(2)} s${r.stopped ? ", stopped early" : ""}`]);
    if (d.text) rows.push(["Decoded text", `<span class="decoded" id="decoded-text">${esc(d.text)}</span>`]);
    d.lines.forEach((l) => rows.push(["Decoder", esc(l)]));
    if (r.rx.length) {
      rows.push(["RX words", `<span class="mono">${r.rx.map((w) => "0x" + (w >>> 0).toString(16)).join(" ")}</span>`]);
      rows.push(["RX low bytes as text", `<span class="decoded" id="rx-text">${esc(r.rx.map((w) => { const c = w & 0xff; return c >= 32 && c < 127 ? String.fromCharCode(c) : "."; }).join(""))}</span>`]);
    }
    if (r.wr_err) rows.push(["Warning", "chip flagged a write error (a ring overflowed)"]);
    (r.notes || []).forEach((n) => rows.push(["Note", esc(n)]));
    $("res-body").innerHTML = rows.map(([k, v]) => `<div class="kv"><div class="k">${k}</div><div>${v}</div></div>`).join("");
    $("res-body").dataset.state = "done";
  }

  async function run() {
    let defs, tx;
    try { defs = parseDefines(); tx = parseTx(); } catch (e) { asmOut.innerHTML = `<span class="err">${esc(e.message)}</span>`; return; }
    const pins = getPins();
    if (!pins.length) { asmOut.innerHTML = `<span class="err">Tick at least one pin to record.</span>`; return; }
    const clks = Math.max(100, Math.min(4e6, Math.round(+clksEl.value) || 0));
    const stim = $("stim-on").checked ? { kind: "uart", pin: +$("stim-pin").value, baud: +$("stim-baud").value, bytes: [...new TextEncoder().encode($("stim-text").value)] } : null;
    if (stim && !pins.includes(stim.pin)) pins.push(stim.pin);
    const params = { src: src.value, defines: defs, pins, clks, tx_words: tx, stim, engine: 0, tx_ring: [0, 256], rx_ring: [256, 256] };
    $("btn-run").disabled = true; $("btn-assemble").disabled = true; $("btn-stop").disabled = false;
    $("res-body").dataset.state = "running";
    setStatus("busy", `Running ${clks.toLocaleString()} clks on the model...`);
    $("bar").style.width = "0";
    onProgress = (f) => { $("bar").style.width = (f * 100).toFixed(0) + "%"; };
    try {
      const out = await rpc({ type: "run", params });
      if (!out.start.ok) {
        const e = out.start.errors; errLines = new Set(e.map((x) => x.line));
        asmOut.innerHTML = e.map((x) => `<span class="err" data-line="${x.line}">line ${x.line}: ${esc(x.msg)}</span>`).join("");
        drawGutter(); gotoLine(e[0].line);
        $("res-body").dataset.state = "error";
        $("res-body").innerHTML = '<span class="muted">Assembly failed, nothing run.</span>';
        setStatus("ready", "Ready");
        return;
      }
      out.res.notes = (out.start.notes || []).concat(out.res.notes || []);
      lastRun = { res: out.res, params };
      wave.setData({ end: out.res.ran, nets: netsFor(out.res), ann: [] });
      $("btn-vcd").disabled = false;
      await applyDecoders();
      setStatus("ready", "Ready");
    } catch (e) {
      $("res-body").dataset.state = "error";
      $("res-body").innerHTML = `<span class="err">${esc(e.message)}</span>`;
      setStatus("error", e.message);
    } finally {
      $("btn-run").disabled = false; $("btn-assemble").disabled = false; $("btn-stop").disabled = true;
      $("bar").style.width = "0";
    }
  }
  $("btn-run").addEventListener("click", run);
  $("btn-stop").addEventListener("click", () => worker.postMessage({ type: "cancel" }));

  // -- wave tools + VCD -----------------------------------------------------------
  $("z-in").addEventListener("click", () => wave.zoom(0.5));
  $("z-out").addEventListener("click", () => wave.zoom(2));
  $("z-fit").addEventListener("click", () => wave.fit());
  $("btn-vcd").addEventListener("click", async () => {
    const names = Object.keys(lastRun.res.nets);
    const vcd = await rpc({ type: "vcd", names });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([vcd], { type: "text/plain" }));
    a.download = `lyrebird-${sel.value}.vcd`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  });

  // -- boot ----------------------------------------------------------------------
  const start = (location.hash || "#" + FW.default_name).slice(1);
  const first = byName[start] ? start : "uart_tx_line";
  sel.value = first; loadExample(first);
  if (navigator.serviceWorker && navigator.serviceWorker.controller) $("pg-offline").textContent = "offline-ready after this load";
  try {
    const info = await rpc({ type: "init", base: cfg.pyodide_base, bundle: "polyglot-bundle.zip", glue: "playground.py" });
    $("btn-assemble").disabled = false; $("btn-run").disabled = false;
    setStatus("ready", `Ready. Python ${info.python} (Pyodide ${cfg.pyodide}) with the Lyrebird model from commit ${cfg.built_from.slice(0, 7)}.`);
    window.__lyrebird = { ready: true };
  } catch (e) { setStatus("error", "Could not start Python: " + e.message); }
})();
