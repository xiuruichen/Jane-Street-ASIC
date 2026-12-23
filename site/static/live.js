/* Live reload page: shows site/live_reload.json and repeats the run on the model (worker.js, playground.py). */
(async function () {
  const $ = (id) => document.getElementById(id);
  const LABEL = { flexray: "FlexRay", ethernet: "10BASE-T Ethernet", ws2812: "WS2812 pixels", dmx512: "DMX512 lighting", usbpd: "USB Power Delivery" };
  const NETS = { bclk: "P0 bclk", ws: "P1 ws", sd: "P2 data", p: "P13", n: "P14" };
  const data = await (await fetch("live_reload.json")).json();

  // -- the recording: per net the first level, then the clocks from each edge to the next ----------
  const packed = Uint8Array.from(atob(data.nets), (c) => c.charCodeAt(0));
  const gaps = await new Response(new Blob([packed]).stream().pipeThrough(new DecompressionStream("deflate"))).json();
  const recorded = {};
  for (const [name, [first, ...d]] of Object.entries(gaps)) {
    let t = 0, v = first;
    recorded[name] = [0, v];
    for (const g of d) { t += g; v ^= 1; recorded[name].push(t, v); }
  }
  const wave = new Wave($("wave"), $("readout"));
  function show(run, src) {
    const ann = run.swaps.flatMap(({ name, span: [halt, begin, end] }) => [
      { net: NETS.n, t0: halt, t1: begin, text: "reload", err: false }, { net: NETS.n, t0: begin, t1: end, text: LABEL[name], err: false }]);
    wave.setData({ end: run.end, nets: Object.keys(NETS).map((k) => ({ name: NETS[k], ch: run.nets[k] })), ann });
    $("wave-src").textContent = src;
    $("jump").replaceChildren(...run.swaps.map(({ name, span: [halt, , end] }) => {
      const b = document.createElement("button");
      b.className = "btn"; b.textContent = LABEL[name]; b.dataset.jump = name;
      const pad = (end - halt) * 0.03;
      b.addEventListener("click", () => wave.setView(halt - pad, end + pad));
      return b;
    }));
  }
  show({ end: data.end, nets: recorded, swaps: data.swaps }, "Shown: the recording.");
  $("z-in").addEventListener("click", () => wave.zoom(0.5));
  $("z-out").addEventListener("click", () => wave.zoom(2));
  $("z-fit").addEventListener("click", () => wave.fit());

  // -- the same run on the model -------------------------------------------------------------------
  const status = (state, msg) => { $("pg-status").dataset.state = state; $("pg-msg").textContent = msg; };
  let worker = null, nextId = 1;
  const pending = new Map();
  const rpc = (msg) => new Promise((res, rej) => { const id = nextId++; pending.set(id, { res, rej }); worker.postMessage({ ...msg, id }); });
  async function boot() {
    const cfg = await (await fetch("config.json")).json();
    worker = new Worker("worker.js");
    worker.onmessage = ({ data: m }) => {
      if (m.type === "status") status("loading", m.msg);
      else if (m.type === "progress") $("bar").style.width = (100 * m.frac).toFixed(0) + "%";
      else if (m.type === "reply") { const p = pending.get(m.id); pending.delete(m.id); m.ok ? p.res(m.result) : p.rej(new Error(m.error)); }
    };
    worker.onerror = (e) => status("error", "Worker error: " + (e.message || "failed to start"));
    await rpc({ type: "init", base: cfg.pyodide_base, bundle: "lyrebird-bundle.zip", glue: "playground.py" });
  }
  const buttons = data.swaps.map(({ name, words }) => {
    const b = document.createElement("button");
    b.className = "btn"; b.textContent = LABEL[name]; b.dataset.load = name; b.disabled = true;
    b.addEventListener("click", () => load(name, words, b));
    return b;
  });
  $("load").append(...buttons);
  const used = new Set();
  let swaps = [];
  const enable = (on) => { $("start").disabled = !on; buttons.forEach((b) => { b.disabled = !on || used.has(b.dataset.load); }); };

  $("start").addEventListener("click", async () => {
    $("start").disabled = true; $("starve").disabled = true;
    try {
      if (!worker) await boot();
      status("busy", "Starting the sound engine...");
      await rpc({ type: "live_start", depth: $("starve").checked ? 4 : 0 });
      used.clear(); swaps = [];
      $("log").tBodies[0].replaceChildren();
      $("start").textContent = "Start over";
      status("ready", "Engine 0 is playing. Load something into engine 1.");
      enable(true);
    } catch (e) { status("error", e.message); $("start").disabled = false; }
    $("starve").disabled = false;
  });

  async function load(name, words, button) {
    enable(false); used.add(name);
    status("busy", `Loading ${LABEL[name]} into engine 1 while engine 0 plays...`);
    try {
      const { span: [halt, , end] } = data.swaps.find((s) => s.name === name);
      const r = await rpc({ type: "live_swap", name, words, clks: end - halt });
      swaps.push({ name, span: r.span });
      const row = $("log").tBodies[0].insertRow();
      row.dataset.name = name; row.dataset.moved = r.moved; row.dataset.same = r.same;
      const cell = (s, ok) => { const c = row.insertCell(); c.textContent = s; if (ok !== undefined) c.style.color = ok ? "var(--ok)" : "var(--err)"; };
      cell(LABEL[name]); cell((r.span[2] - r.span[0]).toLocaleString()); cell(r.compared.toLocaleString());
      cell(r.moved ? `${r.moved.toLocaleString()} moved or missing` : "none", !r.moved);
      cell(r.same ? `all ${r.pulses.toLocaleString()} edges as recorded` : "differ", r.same);
      show({ end: r.end, nets: r.nets, swaps }, "Shown: your run.");
      wave.setView(r.span[0], r.span[2]);
      status("ready", used.size < buttons.length ? "Engine 0 is still playing. Load the next one." : "All five loaded. Start over to try another order.");
    } catch (e) { status("error", e.message); }
    $("bar").style.width = "0";
    enable(true);
  }
  document.body.dataset.live = "ready";
})();
