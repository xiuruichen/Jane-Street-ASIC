/* Pyodide worker. Loads the pinned Pyodide from jsDelivr, unpacks the repo bundle
   (sw/lyrebird, two files of sw/tests, sw/firmware, the live reload recording) and drives playground.py. */
let py = null, g = null, cancel = false;
const send = (m) => postMessage(m);

async function init({ base, bundle, glue }) {
  send({ type: "status", msg: "Loading Python runtime..." });
  importScripts(base + "pyodide.js");
  py = await loadPyodide({ indexURL: base });
  send({ type: "status", msg: "Unpacking the Lyrebird model..." });
  const buf = await (await fetch(bundle)).arrayBuffer();
  py.unpackArchive(buf, "zip", { extractDir: "/repo" });
  py.FS.writeFile("/repo/sw/playground.py", await (await fetch(glue)).text());
  py.runPython("import sys; sys.path.insert(0, '/repo/sw'); import playground as g");
  g = py.globals.get("g");
  const info = py.runPython("import sys; sys.version.split()[0]");
  return { python: info };
}

const tick = () => new Promise((r) => setTimeout(r, 0));

async function run(p) {
  cancel = false;
  const start = JSON.parse(g.sim_start(JSON.stringify(p.params)));
  if (!start.ok) return { start };
  const total = p.params.clks, step = 20000;
  let done = 0;
  while (done < total && !cancel) {
    const n = Math.min(step, total - done);
    g.sim_step(n);
    done += n;
    send({ type: "progress", frac: done / total });
    await tick();
  }
  const res = JSON.parse(g.sim_finish());
  res.stopped = cancel && done < total;
  res.ran = done;
  return { start, res };
}

onmessage = async (ev) => {
  const m = ev.data;
  if (m.type === "cancel") { cancel = true; return; }
  try {
    let result;
    if (m.type === "init") result = await init(m);
    else if (m.type === "assemble") result = JSON.parse(g.assemble_src(m.src, JSON.stringify(m.defines || {})));
    else if (m.type === "run") result = await run(m);
    else if (m.type === "decode") result = JSON.parse(g.decode(JSON.stringify(m.specs)));
    else if (m.type === "live_start") result = g.live_start(m.depth);
    else if (m.type === "live_swap") result = JSON.parse(g.live_reload(m.name, JSON.stringify(m.words), m.clks, (frac) => send({ type: "progress", frac })));
    else if (m.type === "vcd") result = g.make_vcd(JSON.stringify(m.names));
    send({ type: "reply", id: m.id, ok: true, result });
  } catch (e) {
    send({ type: "reply", id: m.id, ok: false, error: String(e && e.message || e) });
  }
};
