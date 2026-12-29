// A classic script also importable from Node. No fetch or module loader on file: URLs.
"use strict";

const BatchDiff = (() => {
  // The parity test compares these literals byte for byte with samples/.
  const samples = {
    baseline: { name: "baseline.csv", data: `device_id,test_item,value,unit
007,voltage,2.00,V
007,current,10,mA
008,voltage,0,V
009,resistance,1,kohm
010,time,1,ms
010,time,1,ms
011,current,1,A
012,frequency,655,kHz
` },
    candidate: { name: "candidate.csv", data: `device_id,test_item,value,unit
012,frequency,655000,Hz
007,voltage,2100,mV
007,current,8,mA
008,voltage,50.1,mV
010,time,1,ms
010,time,2,ms
011,current,1,V
013,resistance,1,Mohm
` },
    rules: { name: "rules.json", data: `{
  "version": "1",
  "rel_tol": "0.05",
  "abs_tol": {
    "voltage": "0.05",
    "current": "0.001",
    "resistance": "1",
    "time": "0.001",
    "frequency": "1"
  }
}
` },
  };

  // Powers of ten relative to the canonical unit (exponent zero).
  const units = {
    voltage: { V: 0, mV: -3, uV: -6 },
    current: { A: 0, mA: -3, uA: -6 },
    resistance: { ohm: 0, kohm: 3, Mohm: 6 },
    time: { s: 0, ms: -3, us: -6 },
    frequency: { Hz: 0, kHz: 3, MHz: 6 },
  };
  const canonicalUnits = Object.fromEntries(Object.entries(units).map(([item, scales]) =>
    [item, Object.keys(scales).find(unit => scales[unit] === 0)]
  ));
  const known = new Set(Object.values(units).flatMap(Object.keys));
  const columns = ["device_id", "test_item", "value", "unit"];
  const codes = [
    "missing_in_baseline", "missing_in_candidate",
    "duplicate_in_baseline", "duplicate_in_candidate", "unit_conflict", "value_shift",
  ];

  // Each number is n * 10^power. Only bounded exponents use Number.
  function decimal(text) {
    const match = typeof text === "string" &&
      /^([+-]?)([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE]([+-]?[0-9]{1,3}))?$/.exec(text);
    if (!match || match[2].replace(".", "").length > 64) {
      throw new Error("expected a decimal string with up to 64 mantissa digits");
    }
    const [, sign, mantissa, exponent = "0"] = match;
    const [integer, fraction = ""] = mantissa.split(".");
    return { n: BigInt(sign + integer + fraction), power: Number(exponent) - fraction.length };
  }

  function abs({ n, power }) {
    return { n: n < 0n ? -n : n, power };
  }

  function subtract(a, b) {
    const power = Math.min(a.power, b.power);
    const scaled = x => x.n * 10n ** BigInt(x.power - power);
    return { n: scaled(a) - scaled(b), power };
  }

  function plain(value) {
    if (value === null) return null;
    if (value.n === 0n) return "0";
    const sign = value.n < 0n ? "-" : "";
    const digits = abs(value).n.toString();
    if (value.power >= 0) return sign + digits + "0".repeat(value.power);
    const padded = digits.padStart(1 - value.power, "0");
    const fraction = padded.slice(value.power).replace(/0+$/, "");
    return sign + padded.slice(0, value.power) + (fraction ? "." + fraction : "");
  }

  function decode({ data }) {
    if (typeof data === "string") return data.replace(/^\uFEFF/, "");
    // TextDecoder consumes exactly one optional initial BOM.
    try {
      return new TextDecoder("utf-8", { fatal: true }).decode(data);
    } catch {
      // On failure only, locate the start of the incomplete or invalid sequence.
      const bytes = new Uint8Array(data);
      const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
      let offset = 0;
      try {
        for (let i = 0; i < bytes.length; i++) {
          if (decoder.decode(bytes.subarray(i, i + 1), { stream: true })) offset = i + 1;
        }
      } catch { /* offset follows the last complete character */ }
      throw new Error(`invalid UTF-8 at byte offset ${offset}`);
    }
  }

  function exactKeys(object, keys) {
    return object && typeof object === "object" && !Array.isArray(object) &&
      Object.keys(object).length === keys.length && keys.every(k => Object.hasOwn(object, k));
  }

  function tolerance(name, text) {
    try {
      const value = decimal(text);
      if (value.n < 0n) throw new Error("negative tolerance");
      return value;
    } catch (error) {
      throw new Error(`${name} ${JSON.stringify(text)}: ${error.message}`);
    }
  }

  function validateRules(rules) {
    if (!exactKeys(rules, ["version", "rel_tol", "abs_tol"])) {
      throw new Error("expected exactly version, rel_tol and abs_tol");
    }
    if (rules.version !== "1") throw new Error('expected version "1"');
    const items = Object.keys(units);
    if (!exactKeys(rules.abs_tol, items)) throw new Error("abs_tol requires " + items.join(", "));
    const relative = tolerance("rel_tol", rules.rel_tol);
    const absolute = {};
    for (const item of items) absolute[item] = tolerance("abs_tol." + item, rules.abs_tol[item]);
    return { relative, absolute };
  }

  function parseRules(file) {
    try {
      const rules = JSON.parse(decode(file));
      validateRules(rules);
      return rules;
    } catch (error) {
      throw new Error(`rules ${file.name}: ${error.message}`);
    }
  }

  function quoteError(fields, message) {
    return Object.assign(new Error(message), { column: fields.length + 1 });
  }

  // Scan logical records, preserving quoted line endings. A delimiter always
  // starts another field, even at EOF. A record terminator does not.
  function* records(text) {
    let line = 1, pos = 0;
    while (pos < text.length) {
      const fields = [];
      const start = pos;
      do {
        let field = "";
        if (text[pos] === '"') {
          pos++;
          while (true) {
            const end = text.indexOf('"', pos);
            if (end < 0) throw quoteError(fields, "unexpected end of quoted field");
            field += text.slice(pos, end);
            pos = end + 1;
            if (text[pos] !== '"') break;
            field += '"';
            pos++;
          }
          if (pos < text.length && !",\r\n".includes(text[pos])) {
            throw quoteError(fields, "expected comma or record end after closing quote");
          }
          line += field.match(/\r\n|[\r\n]/g)?.length ?? 0;
        } else {
          const from = pos;
          while (pos < text.length && !",\r\n".includes(text[pos])) pos++;
          field = text.slice(from, pos);
        }
        if (pos > start || text[pos] === ",") fields.push(field);
        if (text[pos] !== ",") break;
        pos++;
      } while (true);
      if (pos < text.length) {
        if (text[pos++] === "\r" && text[pos] === "\n") pos++;
        line++;
      }
      yield { fields, nextLine: line };
    }
  }

  // Only the four characters allowed by the CSV contract. Scanning from
  // both ends also avoids backtracking on long runs of internal spaces.
  function trim(text) {
    const padding = " \t\r\n";
    let start = 0, end = text.length;
    while (start < end && padding.includes(text[start])) start++;
    while (end > start && padding.includes(text[end - 1])) end--;
    return text.slice(start, end);
  }

  function header(fields) {
    if (!fields.length) throw new Error("missing header");
    const names = fields.map(trim);
    const seen = new Set();
    for (const [index, name] of names.entries()) {
      if (!name) throw new Error(`empty header at column ${index + 1}`);
      if (seen.has(name)) throw new Error(`duplicate header ${JSON.stringify(name)} at column ${index + 1}`);
      seen.add(name);
    }
    for (const name of columns) {
      if (!seen.has(name)) throw new Error(`missing required column "${name}"`);
    }
    return names;
  }

  function addReading(groups, side, file, line, [device, item, value, unit]) {
    const device_id = trim(device), test_item = trim(item);
    if (!device_id) throw new Error(`empty device_id ${JSON.stringify(device)}`);
    if (!Object.hasOwn(units, test_item)) throw new Error(`unknown test_item ${JSON.stringify(item)}`);
    let number;
    try {
      number = decimal(trim(value));
    } catch (error) {
      throw new Error(`invalid value ${JSON.stringify(value)}: ${error.message}`);
    }
    const token = trim(unit);
    let unit_error = null;
    if (Object.hasOwn(units[test_item], token)) {
      number.power += units[test_item][token];
    } else {
      unit_error = !token ? "empty" : known.has(token) ? "incompatible" : "unknown";
      number = null;
    }
    const key = JSON.stringify([device_id, test_item]);
    if (!groups.has(key)) groups.set(key, { device_id, test_item, baseline: [], candidate: [] });
    groups.get(key)[side].push({
      file, line, raw_device_id: device, raw_test_item: item, raw_value: value, raw_unit: unit,
      normalized_value: number, unit_error,
    });
  }

  function readBatch(input, side, groups) {
    let line = 1, rows = 0, names, indices;
    try {
      for (const { fields, nextLine } of records(decode(input))) {
        if (!names) {
          names = header(fields);
          indices = columns.map(name => names.indexOf(name));
        } else {
          if (fields.length !== names.length) {
            throw new Error(`expected ${names.length} columns, got ${fields.length}`);
          }
          addReading(groups, side, input.name, line, indices.map(i => fields[i]));
          rows++;
        }
        line = nextLine;
      }
      if (!names) throw new Error("missing header");
      return { file: input.name, rows, extra_columns: names.filter(name => !columns.includes(name)) };
    } catch (error) {
      let where = error.message.startsWith("invalid UTF-8") ? "" : ` line ${line}`;
      if (error.column) {
        where += ` column ${error.column}`;
        const name = names?.[error.column - 1];
        if (name) where += ` (${JSON.stringify(name)})`;
      }
      throw new Error(`${side} ${input.name}${where}: ${error.message}`);
    }
  }

  // JavaScript's default order uses UTF-16 code units, Python's uses code points.
  function compareText(a, b) {
    for (let i = 0; i < a.length && i < b.length;) {
      const left = a.codePointAt(i), right = b.codePointAt(i);
      if (left !== right) return left - right;
      i += left > 0xffff ? 2 : 1;
    }
    return a.length - b.length;
  }

  function source(row) {
    return { ...row, normalized_value: plain(row.normalized_value) };
  }

  function compare(baseline, candidate, rules = parseRules(samples.rules)) {
    const { relative, absolute } = validateRules(rules);
    const groups = new Map();
    const inputs = {
      baseline: readBatch(baseline, "baseline", groups),
      candidate: readBatch(candidate, "candidate", groups),
    };
    if (!groups.size) {
      throw new Error(`No data rows in baseline ${baseline.name} or candidate ${candidate.name}`);
    }
    const findings = [];
    const summary = {
      keys: groups.size, ok: 0, ok_changed: 0, shift: 0, blocked: 0, findings: 0,
      by_code: Object.fromEntries(codes.map(code => [code, 0])),
    };
    for (const { device_id, test_item, baseline: left, candidate: right } of groups.values()) {
      const issues = [];
      if (!left.length) issues.push("missing_in_baseline");
      if (!right.length) issues.push("missing_in_candidate");
      if (left.length > 1) issues.push("duplicate_in_baseline");
      if (right.length > 1) issues.push("duplicate_in_candidate");
      if (left.some(row => row.unit_error) || right.some(row => row.unit_error)) {
        issues.push("unit_conflict");
      }
      let delta = null, threshold = null;
      if (issues.length) {
        summary.blocked++;
      } else {
        const a = left[0].normalized_value, b = right[0].normalized_value;
        delta = subtract(b, a);
        const scaled = { n: relative.n * abs(a).n, power: relative.power + a.power };
        const floor = absolute[test_item];
        threshold = subtract(scaled, floor).n > 0n ? scaled : floor;
        if (subtract(abs(delta), threshold).n <= 0n) {
          summary.ok++;
          if (delta.n !== 0n) summary.ok_changed++;
          continue;
        }
        summary.shift++;
        issues.push("value_shift");
      }
      const evidence = {
        device_id, test_item, canonical_unit: canonicalUnits[test_item],
        status: delta === null ? "BLOCKED" : "SHIFT",
        severity: delta === null ? "error" : "warning",
        delta: plain(delta), threshold: plain(threshold),
        baseline: left.map(source), candidate: right.map(source),
      };
      for (const code of issues) {
        summary.by_code[code]++;
        findings.push({ code, ...evidence });
      }
    }
    // Stable sort keeps independent blockers in rank order within each key.
    findings.sort((a, b) => compareText(a.device_id, b.device_id) || compareText(a.test_item, b.test_item));
    summary.findings = findings.length;
    return { schema_version: "1", inputs, rules, summary, findings };
  }

  function serialize(report) {
    return JSON.stringify(report, (_, value) => {
      if (!value || typeof value !== "object" || Array.isArray(value)) return value;
      return Object.fromEntries(Object.keys(value).sort().map(k => [k, value[k]]));
    }) + "\n";
  }

  return { samples, units, canonicalUnits, parseRules, compare, compareText, serialize };
})();

if (typeof module !== "undefined") module.exports = BatchDiff;
