// Smoke test for the built site: node site/test/smoke.mjs <dist-dir> [--no-offline]
// Serves dist/, opens the playground in headless Chromium, assembles
// uart_tx_line.pasm, runs it on the model, and asserts the decoded UART text.
// The first navigation of a fresh browser is straight to the playground (no warm-up
// page), then it reloads with the network cut to prove the offline path.
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const dist = path.resolve(process.argv[2] || "site/dist");
const offline = !process.argv.includes("--no-offline");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".zip": "application/zip", ".py": "text/plain" };
const server = http.createServer((req, res) => {
  const u = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const f = path.join(dist, u === "/" ? "index.html" : u);
  if (!f.startsWith(dist) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { res.writeHead(404); res.end("nf"); return; }
  res.writeHead(200, { "content-type": TYPES[path.extname(f)] || "application/octet-stream" });
  fs.createReadStream(f).pipe(res);
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;

const expect = (c, m) => { if (!c) throw new Error(m); };
const browser = await chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
try {
  const ctx = await browser.newContext({ acceptDownloads: true });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));

  // 2. playground: assemble + run + decode
  const runOnce = async (label) => {
    await page.waitForSelector('#pg-status[data-state="ready"]', { timeout: 240_000 });
    await page.click("#btn-assemble");
    await page.waitForSelector("#asm-out[data-words]", { timeout: 30_000 });
    const words = await page.getAttribute("#asm-out", "data-words");
    expect(words === "16", `${label}: expected 16 words, got ${words}`);
    await page.click("#btn-run");
    await page.waitForSelector('#res-body[data-state="done"]', { timeout: 240_000 });
    const text = await page.textContent("#decoded-text");
    expect(text === "Hello, Lyrebird!", `${label}: decoded text was ${JSON.stringify(text)}`);
    console.log(`${label}: assembled ${words} words, decoded ${JSON.stringify(text)}`);
  };
  await page.goto(`${base}/playground.html#uart_tx_line`);
  const t0 = Date.now();
  await runOnce("online");
  console.log(`first load + run: ${((Date.now() - t0) / 1000).toFixed(1)} s`);

  // 3. VCD download
  const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#btn-vcd")]);
  const vcd = fs.readFileSync(await dl.path(), "utf8");
  expect(vcd.startsWith("$timescale") && vcd.includes("P14"), "VCD content");

  // 4. assemble error reports a line number
  await page.fill("#src", ".define X 1\n    bogus_op 1\n");
  await page.click("#btn-assemble");
  await page.waitForSelector("#asm-out .err");
  expect(/line 2/.test(await page.textContent("#asm-out")), "error should name line 2");

  // 5. offline reload (service worker + cached Pyodide)
  if (offline) {
    expect(await page.evaluate(() => !!navigator.serviceWorker.controller), "page is not controlled by the service worker");
    await ctx.setOffline(true);
    await page.reload();
    const t1 = Date.now();
    await runOnce("offline");
    console.log(`offline load + run: ${((Date.now() - t1) / 1000).toFixed(1)} s`);
    await ctx.setOffline(false);
  }
  // 6. live reload: the recording is drawn, a reload moves no sound edge, and a starved queue is reported
  await page.goto(`${base}/live.html`);
  await page.waitForSelector('body[data-live="ready"]');
  expect((await page.locator("[data-jump]").count()) === 5, "live reload: five protocols in the recording");
  const reload = async (name) => {
    await page.click("#start");
    await page.waitForSelector(`[data-load="${name}"]:enabled`, { timeout: 240_000 });
    await page.click(`[data-load="${name}"]`);
    const row = page.locator(`#log tr[data-name="${name}"]`);
    await row.waitFor({ timeout: 240_000 });
    console.log("live reload: " + (await row.locator("td").allTextContents()).join(" | "));
    return [await row.getAttribute("data-moved"), await row.getAttribute("data-same")];
  };
  let [moved, same] = await reload("ws2812");
  expect(moved === "0" && same === "true", `live reload: ${moved} sound edges moved, pulses same: ${same}`);
  await page.check("#starve");
  [moved, same] = await reload("flexray");
  expect(+moved > 0 && same === "true", `starved live reload: ${moved} sound edges moved, pulses same: ${same}`);

  // 7. static pages render and are generated, not hand-copied
  await page.goto(`${base}/index.html`);
  expect((await page.locator("#status-at-a-glance table tr").count()) >= 8, "home status table missing");
  expect((await page.textContent("#status-at-a-glance")).includes("Chip layout"), "home status table has no chip layout row");
  expect((await page.textContent("h1")).trim() === "Lyrebird", "home h1");
  await page.goto(`${base}/protocols.html`);
  expect((await page.locator("#ptable tbody tr").count()) >= 10, "protocol table rows");

  expect(errors.length === 0, "page errors: " + errors.join(" | "));
  console.log("SMOKE OK");
} catch (e) {
  console.error("SMOKE FAIL: " + e.message);
  process.exitCode = 1;
} finally {
  await browser.close();
  server.close();
}
