import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test, { after, before } from "node:test";
import { pathToFileURL } from "node:url";
import { cli } from "./parity/cli.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");
const { version } = require("playwright-core/package.json");
const oracle = JSON.parse(readFileSync("samples/expected.json"));
const sample = name => ({ name, data: readFileSync("samples/" + name) });
const a = sample("baseline.csv"), b = sample("candidate.csv"), rules = sample("rules.json");
const assets = {
  "index.html": "text/html",
  "style.css": "text/css",
  "engine.js": "text/javascript",
  "app.js": "text/javascript",
};
const violations = [];
const server = createServer((req, res) => {
  const name = req.url.slice(1);
  if (req.method !== "GET" || !Object.hasOwn(assets, name)) {
    violations.push(`Unexpected server request: ${req.method} ${req.url}`);
    res.writeHead(404).end();
    return;
  }
  res.setHeader("Content-Type", assets[name] + "; charset=utf-8");
  res.end(readFileSync("demo/" + name));
});
let browser, origin, home;
before(async () => {
  home = mkdtempSync(join(tmpdir(), "batch-diff-browser-"));
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  origin = `http://127.0.0.1:${server.address().port}/`;
  browser = await chromium.launch({
    channel: "chrome",
    headless: true,
    timeout: 15000,
    env: { ...process.env, HOME: home, XDG_CONFIG_HOME: home, XDG_CACHE_HOME: home, XDG_DATA_HOME: home },
    args: ["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
  });
  console.log(`playwright-core ${version}, Chrome ${browser.version()} (headless)`);
});
after(async () => {
  try {
    await browser?.close();
  } finally {
    await new Promise(resolve => server.close(resolve));
    if (home) rmSync(home, { recursive: true, force: true });
  }
  assert.equal(server.listening, false);
  assert.deepEqual(violations, []);
  console.log("Loopback server stopped. No console errors, page errors, uploads or unexpected requests.");
});

async function openDemo(t, direct = false) {
  const root = direct ? pathToFileURL("demo/").href : origin;
  const allowed = new Set(Object.keys(assets).map(name => root + name));
  const page = await browser.newPage({
    viewport: { width: direct ? 390 : 1280, height: 850 }, serviceWorkers: "block",
  });
  t.after(() => page.close());
  page.setDefaultTimeout(5000);
  page.on("console", msg => { if (msg.type() === "error") violations.push(msg.text()); });
  page.on("pageerror", error => violations.push(error.message));
  page.on("websocket", socket => violations.push(socket.url()));
  // Only the initial four static GETs are permitted, including for file: launch.
  await page.route("**/*", route => {
    const req = route.request();
    if (req.method() === "GET" && !req.postDataBuffer() && allowed.delete(req.url())) {
      return route.continue();
    }
    violations.push(`${req.method()} ${req.url()}`);
    return route.abort();
  });
  await page.goto(root + "index.html");
  assert.equal(await page.textContent("h1"), "Batch comparison");
  assert.ok(await page.isVisible("#results"));
  assert.ok(await page.isEnabled("#download"));
  assert.equal(allowed.size, 0);
  return page;
}

async function checkSummary(page, summary) {
  await page.waitForSelector("#results");
  for (const [key, count] of Object.entries(summary)) {
    if (key !== "by_code") assert.equal(await page.textContent("#" + key), String(count), key);
  }
  for (const [code, count] of Object.entries(summary.by_code)) {
    assert.equal(await page.textContent(`#filters [data-code="${code}"] span`), String(count), code);
  }
}

async function checkDownload(page, expected) {
  const [download] = await Promise.all([page.waitForEvent("download"), page.click("#download")]);
  assert.equal(download.suggestedFilename(), "report.json");
  assert.equal(readFileSync(await download.path(), "utf8"), expected);
}

test("built-in pair, oracle counts, filters, descending IDs and full canonical download", async t => {
  const page = await openDemo(t);
  await page.click("#load-sample");
  await checkSummary(page, oracle.summary);
  const ids = page.locator("#rows .device");
  assert.deepEqual(await ids.allTextContents(), oracle.findings.map(f => f.device_id));
  await page.click('#filters [data-code="value_shift"]');
  assert.deepEqual(await ids.allTextContents(), ["007", "008"]);
  await page.click('[data-sort="device_id"]');
  assert.deepEqual(await ids.allTextContents(), ["008", "007"]);
  await checkDownload(page, cli(a, b, rules, 1));
  await page.fill("#query", "current");
  assert.deepEqual(await ids.allTextContents(), ["007"]);
  await page.click("#clear");
  assert.equal(await ids.count(), oracle.findings.length);
  await page.click('[data-sort="device_id"]');
  assert.deepEqual(await ids.allTextContents(), oracle.findings.map(f => f.device_id));
});

test("every finding shows both complete source lists, including lines 6 and 7 on 010/time", async t => {
  const page = await openDemo(t);
  for (const [i, finding] of oracle.findings.entries()) {
    await page.locator("#rows tr").nth(i).click();
    assert.ok(await page.isVisible("#details"));
    assert.equal(await page.textContent("#decision code"), finding.code);
    const basis = await page.textContent("#decision p");
    if (finding.delta === null) assert.match(basis, /Blocked/);
    else {
      assert.ok(basis.includes(finding.delta + " " + finding.canonical_unit));
      assert.ok(basis.includes(finding.threshold + " " + finding.canonical_unit));
    }
    for (const side of ["baseline", "candidate"]) {
      const list = page.locator(`#sources [data-side="${side}"]`);
      assert.equal(await list.locator("p").first().textContent(), side + ".csv");
      const expected = finding[side];
      assert.deepEqual(await list.locator("h4").allTextContents(), expected.map(row => "Line " + row.line));
      if (!expected.length) assert.match(await list.textContent(), /No matching rows/);
      for (const [index, row] of expected.entries()) {
        const fields = [row.raw_device_id, row.raw_test_item, row.raw_value, row.raw_unit].map(v => JSON.stringify(v));
        if (row.unit_error) fields.push("Unavailable", row.unit_error);
        else fields.push(row.normalized_value + " " + finding.canonical_unit);
        assert.deepEqual(await list.locator("article").nth(index).locator("dd").allTextContents(), fields);
      }
    }
    await page.keyboard.press("Escape");
  }
});

function choose(page, id, { name, data }) {
  const mimeType = id === "rules" ? "application/json" : "text/csv";
  return page.setInputFiles("#" + id, { name, mimeType, buffer: Buffer.from(data) });
}

test("local CSV and JSON pickers, relative and absolute edits, then restore the sample", async t => {
  const page = await openDemo(t);
  await page.setInputFiles("#baseline", "samples/baseline.csv");
  assert.ok(await page.isHidden("#results"));
  await page.setInputFiles("#candidate", "samples/candidate.csv");
  await page.click("#toggle-rules");
  const values = JSON.parse(rules.data);
  values.rel_tol = "0";
  const overrides = () => ({ name: "custom.json", data: "\uFEFF" + JSON.stringify(values) });
  await choose(page, "rules", overrides());
  await page.waitForSelector("#run:enabled");
  assert.equal(await page.inputValue("#rel_tol"), values.rel_tol);
  for (const [field, value] of [[null, null], ["rel_tol", "0.05"], ["voltage", "0.06"]]) {
    if (field) {
      if (field === "rel_tol") values.rel_tol = value;
      else values.abs_tol[field] = value;
      await page.fill("#" + field, value);
      assert.ok(await page.isDisabled("#download"));
    }
    const expected = cli(a, b, overrides(), 1);
    await page.click("#run");
    await checkSummary(page, JSON.parse(expected).summary);
    await checkDownload(page, expected);
  }
  await page.click("#load-sample");
  await checkSummary(page, oracle.summary);
  assert.equal(await page.inputValue("#voltage"), oracle.findings[1].threshold);
});

const header = "device_id,test_item,value,unit\n";
test("quoted multiline text and equal filenames stay inert, including in the evidence", async t => {
  const page = await openDemo(t);
  const left = {
    name: "pair.csv",
    data: '\uFEFFdevice_id,note,unit,test_item,value\r\n"007, ""D""",extra,V,voltage,0\r\n' +
      '"<img src=x>\r\nD",note,mA,current," 1.00 "',
  };
  const right = { name: left.name, data: header };
  await choose(page, "baseline", left);
  await choose(page, "candidate", right);
  await page.click("#run");
  const expected = cli(left, right, null, 1);
  await checkSummary(page, JSON.parse(expected).summary);
  await page.locator("#rows tr").last().click();
  assert.equal(await page.locator("img").count(), 0);
  assert.equal(await page.textContent("#sources h4"), "Line 3");
  assert.deepEqual(await page.locator("#sources dd").allTextContents(),
    ['"<img src=x>\\r\\nD"', '"current"', '" 1.00 "', '"mA"', "0.001 A"]);
  await page.locator("#details .close").click();
  await checkDownload(page, expected);
});

test("CSV, UTF-8 and rules failures remove stale results and disable download", async t => {
  const page = await openDemo(t);
  async function checkError(pattern) {
    await page.waitForSelector("#notice.error");
    assert.match(await page.textContent("#notice"), pattern);
    assert.ok(await page.isHidden("#results"));
    assert.equal(await page.textContent("#keys"), "");
    assert.equal(await page.textContent("#filters"), "");
    assert.equal(await page.locator("#rows tr").count(), 0);
    assert.equal(await page.textContent("#sources"), "");
    assert.ok(await page.isDisabled("#download"));
  }
  await page.click("#toggle-rules");
  await page.fill("#rel_tol", "-0.01");
  await page.click("#run");
  await checkError(/rel_tol.*negative/);
  await choose(page, "rules", { name: "bad.json", data: '{"version":"1"}' });
  await checkError(/rules bad.json.*abs_tol/);
  assert.ok(await page.isDisabled("#run"));
  await page.click("#reset");
  await page.click("#run");
  await checkSummary(page, oracle.summary);
  await choose(page, "baseline", a);
  for (const [data, error] of [
    [header + 'D,voltage,"12"x,V', /candidate bad.csv line 2 column 3 \("value"\).*closing quote/],
    [header + 'D,time,NaN,s', /candidate bad.csv line 2.*NaN/],
    [Buffer.of(255), /candidate bad.csv.*invalid UTF-8.*offset 0/],
  ]) {
    await choose(page, "candidate", { name: "bad.csv", data });
    await page.click("#run");
    await checkError(error);
  }
  const clean = { name: "clean.csv", data: header + "007,time,1,ms\n" };
  for (const side of ["baseline", "candidate"]) await choose(page, side, clean);
  await page.click("#run");
  await page.waitForSelector("#empty");
  assert.match(await page.textContent("#empty"), /No findings/);
  await checkDownload(page, cli(clean, clean, null, 0));
});

test("paging and search keep long identifiers and extreme decimals intact", async t => {
  const page = await openDemo(t);
  const ids = Array.from({ length: 55 }, (_, i) => "D" + String(i).padStart(2, "0"));
  ids[0] += "-segment".repeat(24);
  const batch = value => header + ids.map((id, i) => `${id},voltage,${value(i)},V\n`).join("");
  const left = { name: "left.csv", data: batch(() => "0") };
  const right = { name: "right.csv", data: batch(i => i ? "1" : "1e999") };
  const expected = cli(left, right, null, 1);
  const report = JSON.parse(expected);
  await choose(page, "baseline", left);
  await choose(page, "candidate", right);
  await page.click("#run");
  await checkSummary(page, report.summary);
  const rows = page.locator("#rows tr");
  const firstPage = await page.locator("#rows .device").allTextContents();
  assert.ok((await rows.first().boundingBox()).height <= 2 * (await rows.nth(1).boundingBox()).height);
  await page.click("#next");
  const secondPage = await page.locator("#rows .device").allTextContents();
  assert.deepEqual(firstPage.concat(secondPage), ids);
  await page.fill("#query", "segment");
  assert.equal(await rows.count(), 1);
  await rows.first().click();
  assert.equal(await page.textContent("#decision h3"), ids[0] + " / voltage");
  assert.ok((await page.textContent("#decision p")).includes(report.findings[0].delta + " V"));
  await page.keyboard.press("Escape");
  await checkDownload(page, expected);
});

test("direct file launch at phone width, sample, keyboard inspection and local files", async t => {
  const page = await openDemo(t, true);
  await page.click("#load-sample");
  await checkSummary(page, oracle.summary);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.locator("#rows .device").first().press("Enter");
  assert.ok(await page.isVisible("#details"));
  await page.keyboard.press("Escape");
  await choose(page, "baseline", a);
  await choose(page, "candidate", b);
  await page.click("#run");
  await checkSummary(page, oracle.summary);
  await checkDownload(page, cli(a, b, null, 1));
});
