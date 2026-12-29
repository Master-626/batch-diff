"use strict";

const $ = id => document.getElementById(id);
const sides = ["baseline", "candidate"];
const items = Object.keys(BatchDiff.units);
const totals = ["keys", "ok", "ok_changed", "shift", "blocked", "findings"];
const types = {
  value_shift: ["Value shift", "shift"],
  missing_in_baseline: ["Missing in A", "missing"],
  missing_in_candidate: ["Missing in B", "missing"],
  duplicate_in_baseline: ["Duplicate in A", "duplicate"],
  duplicate_in_candidate: ["Duplicate in B", "duplicate"],
  unit_conflict: ["Unit conflict", "conflict"],
};
const pageSize = 50;
let report, sample, revision = 0;
let filter, sortKey, direction, page;

function element(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + name);
  svg.append(use);
  svg.classList.add("icon");
  svg.setAttribute("aria-hidden", "true");
  return svg;
}

function badge(code) {
  const [title, kind] = types[code];
  const tag = element("span", title, "badge " + kind);
  tag.prepend(icon(kind === "shift" ? "icon-shift" : kind));
  tag.title = code;
  return tag;
}

function readFile(file, side) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({ name: file.name, data: reader.result });
    reader.onerror = () => reject(new Error(`Cannot read ${side} ${file.name}. Choose the file again.`));
    reader.readAsArrayBuffer(file);
  });
}

function invalidate(message, error = false) {
  revision++;
  report = null;
  $("results").hidden = $("download").disabled = true;
  for (const key of totals) $(key).textContent = "";
  $("filters").replaceChildren();
  $("query").value = "";
  $("shown").textContent = "";
  $("rows").replaceChildren();
  $("decision").replaceChildren();
  $("sources").replaceChildren();
  for (const side of sides) {
    const input = sample ? BatchDiff.samples[side] : $(side).files[0];
    $(side).title = input?.name ?? "Choose CSV";
    $(side + "-name").textContent = input?.name ?? "Choose CSV";
    $(side + "-count").textContent = "";
  }
  $("sample-label").hidden = !sample;
  $("notice").hidden = false;
  $("notice").classList.toggle("error", error);
  $("notice").textContent = message;
}

async function run() {
  if (!sample && sides.some(side => !$(side).files.length)) {
    invalidate("Choose both a baseline CSV and a candidate CSV to compare.", true);
    return;
  }
  invalidate("Comparing files…");
  const current = revision;
  try {
    const [a, b] = sample ? [BatchDiff.samples.baseline, BatchDiff.samples.candidate] :
      await Promise.all(sides.map(side => readFile($(side).files[0], side)));
    // Ignore a slow read if another input changed while it was in flight.
    if (current !== revision) return;
    const rules = {
      version: "1", rel_tol: $("rel_tol").value,
      abs_tol: Object.fromEntries(items.map(item => [item, $(item).value])),
    };
    report = BatchDiff.compare(a, b, rules);
    showReport();
  } catch (error) {
    if (current === revision) invalidate(error.message, true);
  }
}

function setRules(rules, name) {
  $("rules-name").textContent = name;
  $("rel_tol").value = rules.rel_tol;
  for (const item of items) $(item).value = rules.abs_tol[item];
  $("run").disabled = false;
}

function defaults() {
  $("rules").value = "";
  setRules(BatchDiff.parseRules(BatchDiff.samples.rules), "Default rules");
}

function loadSample() {
  sample = true;
  for (const side of sides) $(side).value = "";
  defaults();
  run();
}

for (const side of sides) {
  $(side).onchange = () => {
    sample = false;
    const missing = sides.find(id => !$(id).files.length);
    if ($("run").disabled) invalidate("Choose valid rules or reset defaults.");
    else if (missing) invalidate(`Choose the ${missing} CSV to complete the pair.`);
    else invalidate("Both files are ready. Select Run comparison to compare them.");
  };
}

for (const item of items) {
  const units = Object.keys(BatchDiff.units[item]);
  $("unit-list").append(element("dt", item), element("dd", units.join(", ")));
  const label = element("label", `${item} (${BatchDiff.canonicalUnits[item]})`);
  const input = element("input");
  input.id = item;
  input.type = "text";
  input.autocomplete = "off";
  input.spellcheck = false;
  label.append(input);
  $("tolerances").append(label);
}

$("toggle-rules").onclick = () => {
  const panel = $("rules-panel");
  panel.hidden = !panel.hidden;
  $("toggle-rules").setAttribute("aria-expanded", String(!panel.hidden));
};

$("rules").onchange = async () => {
  const file = $("rules").files[0];
  if (!file) return;
  $("run").disabled = true;
  $("rules-name").textContent = file.name;
  invalidate("Reading rules…");
  try {
    const input = await readFile(file, "rules");
    if (file !== $("rules").files[0]) return;
    setRules(BatchDiff.parseRules(input), file.name);
    invalidate("Rules loaded. Run the comparison to apply them.");
  } catch (error) {
    if (file === $("rules").files[0]) {
      invalidate(error.message + ". Choose another rules file or reset defaults.", true);
    }
  }
};

$("reset").onclick = () => {
  defaults();
  invalidate("Default tolerances restored. Run the comparison to apply them.");
};
$("tolerances").oninput = () => {
  $("rules").value = "";
  $("rules-name").textContent = "Edited rules";
  $("run").disabled = false;
  invalidate("Tolerances changed. Run the comparison to apply them.");
};
$("run").onclick = run;
$("load-sample").onclick = loadSample;
$("download").onclick = () => {
  const blob = new Blob([BatchDiff.serialize(report)], { type: "application/json" });
  const link = element("a");
  link.href = URL.createObjectURL(blob);
  link.download = "report.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};

function showReport() {
  const { summary, inputs } = report;
  $("results").hidden = $("download").disabled = false;
  $("notice").hidden = true;
  for (const side of sides) {
    const count = inputs[side].rows;
    $(side + "-count").textContent = ` · ${count} ${count === 1 ? "row" : "rows"}`;
  }
  for (const key of totals) $(key).textContent = summary[key];
  const ring = document.querySelector(".ring");
  ring.style.setProperty("--ok", summary.ok / summary.keys * 100 + "%");
  ring.style.setProperty("--review", (summary.ok + summary.shift) / summary.keys * 100 + "%");

  $("filters").replaceChildren();
  for (const code of ["", ...Object.keys(types)]) {
    const button = element("button", code ? types[code][0] : "All");
    button.dataset.code = code;
    button.append(element("span", code ? summary.by_code[code] : summary.findings));
    button.onclick = () => {
      filter = code;
      drawTable();
    };
    $("filters").append(button);
  }
  sortKey = "device_id";
  direction = 1;
  clearFilters();
}

function measurement(rows) {
  if (!rows.length) return "—";
  if (rows.length > 1) return rows.length + " rows";
  return rows[0].raw_value + " " + rows[0].raw_unit;
}

function findingRow(finding) {
  const row = element("tr");
  row.dataset.code = finding.code;
  const device = element("button", finding.device_id, "device");
  device.title = finding.device_id;
  device.setAttribute("aria-label", `Inspect ${finding.device_id} ${finding.test_item}, ${types[finding.code][0]}`);
  row.onclick = () => inspect(finding);
  const metric = value => value === null ? "—" : value + " " + finding.canonical_unit;
  const cells = [
    device, finding.test_item, badge(finding.code),
    measurement(finding.baseline), measurement(finding.candidate),
    metric(finding.delta), metric(finding.threshold), icon("down"),
  ];
  for (const value of cells) {
    const cell = element("td");
    if (value === "—") cell.className = "muted";
    else if (typeof value === "string") cell.title = value;
    cell.append(value);
    row.append(cell);
  }
  return row;
}

function drawTable(index = 0) {
  page = index;
  for (const button of $("filters").children) {
    button.setAttribute("aria-pressed", String(button.dataset.code === filter));
  }
  for (const button of document.querySelectorAll("[data-sort]")) {
    const th = button.parentNode;
    if (sortKey === button.dataset.sort) th.setAttribute("aria-sort", direction > 0 ? "ascending" : "descending");
    else th.removeAttribute("aria-sort");
  }
  const query = $("query").value.toLowerCase();
  const matches = report.findings.filter(f => (!filter || f.code === filter) &&
    (f.device_id.toLowerCase().includes(query) || f.test_item.includes(query)));
  const key = f => sortKey === "code" ? types[f.code][0] : f[sortKey];
  matches.sort((a, b) => direction * BatchDiff.compareText(key(a), key(b)));
  const start = page * pageSize;
  const visible = matches.slice(start, start + pageSize);
  $("rows").replaceChildren(...visible.map(findingRow));
  $("empty").hidden = matches.length > 0;
  $("empty").textContent = report.findings.length ? "No findings match these filters." : "No findings. All keys are OK.";
  $("pages").hidden = matches.length <= pageSize;
  $("prev").disabled = !page;
  $("next").disabled = start + visible.length >= matches.length;
  const range = matches.length > pageSize ? `${start + 1}–${start + visible.length} of ` : "";
  $("shown").textContent = `Showing ${range}${matches.length} ${matches.length === 1 ? "finding" : "findings"}`;
  $("clear").hidden = !query && !filter;
}

function clearFilters() {
  filter = $("query").value = "";
  drawTable();
}

$("query").oninput = () => drawTable();
$("clear").onclick = clearFilters;
$("prev").onclick = () => drawTable(page - 1);
$("next").onclick = () => drawTable(page + 1);
for (const button of document.querySelectorAll("[data-sort]")) {
  button.onclick = () => {
    direction = sortKey === button.dataset.sort ? -direction : 1;
    sortKey = button.dataset.sort;
    drawTable();
  };
}

function sourceList(finding, side) {
  const panel = element("section");
  panel.dataset.side = side;
  const title = element("h3", side === "baseline" ? "A · Baseline" : "B · Candidate");
  panel.append(title, element("p", report.inputs[side].file));
  if (!finding[side].length) panel.append(element("p", "No matching rows."));
  for (const row of finding[side]) {
    const block = element("article");
    const fields = element("dl");
    for (const field of ["device_id", "test_item", "value", "unit"]) {
      fields.append(element("dt", field), element("dd", JSON.stringify(row["raw_" + field])));
    }
    const normalized = row.normalized_value === null ? "Unavailable" :
      row.normalized_value + " " + finding.canonical_unit;
    fields.append(element("dt", "Normalized"), element("dd", normalized));
    if (row.unit_error) fields.append(element("dt", "Unit error"), element("dd", row.unit_error, "error"));
    block.append(element("h4", "Line " + row.line), fields);
    panel.append(block);
  }
  return panel;
}

function inspect(finding) {
  const { device_id, test_item, code, delta, threshold, canonical_unit: unit } = finding;
  const { abs_tol, rel_tol } = report.rules;
  const basis = delta === null ?
    "Blocked. Comparison requires one row per side with valid units. Delta and threshold are unavailable." :
    `Delta (B − A) is ${delta} ${unit}. Its magnitude exceeds the threshold of ${threshold} ${unit}, ` +
    `the larger of ${abs_tol[test_item]} ${unit} and ${rel_tol} × the baseline magnitude.`;
  $("decision").replaceChildren(
    element("h3", device_id + " / " + test_item), badge(code), element("code", code), element("p", basis),
  );
  $("sources").replaceChildren(...sides.map(side => sourceList(finding, side)));
  $("details").showModal();
  $("details").scrollTop = 0;
}

$("guide-button").onclick = () => $("guide").showModal();
for (const dialog of document.querySelectorAll("dialog")) {
  dialog.querySelector(".close").onclick = () => dialog.close();
  dialog.addEventListener("click", event => {
    if (event.target === dialog && !dialog.matches(":hover")) dialog.close();
  });
}

loadSample();
