import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import engine from "../../demo/engine.js";
import { cli } from "./cli.mjs";

const readJSON = path => JSON.parse(readFileSync(path, "utf8"));
const { samples, compare, parseRules, serialize } = engine;

test("embedded bytes, default and explicit rules, CLI and independent sample oracle", () => {
  for (const { name, data } of Object.values(samples)) {
    assert.deepEqual(Buffer.from(data), readFileSync("samples/" + name));
  }
  const { baseline, candidate, rules } = samples;
  const report = compare(baseline, candidate);
  assert.deepEqual(report, compare(baseline, candidate, parseRules(rules)));
  const expected = cli(baseline, candidate, rules, 1);
  assert.equal(cli(baseline, candidate, null, 1), expected);
  assert.deepEqual(report, JSON.parse(expected));
  assert.equal(serialize(report), expected);
  const { summary, findings } = report;
  assert.deepEqual({ summary, findings }, readJSON("samples/expected.json"));
});

const header = "device_id,test_item,value,unit\n";
const voltage = value => header + `A,voltage,${value},V\n`;
const fraction = "." + "9".repeat(64);
const largeInteger = "1".repeat(4301);
const multiline = header + '"line\r\nbreak",voltage,1,V\r\n';
const cases = readJSON("tests/parity/cases.json");
cases.push(
  {
    name: "superseded large JSON integer",
    baseline: voltage("2"), candidate: voltage("2.10"),
    rules: '{"rel_tol":' + largeInteger + "," + samples.rules.data.slice(1),
    exit: 0, codes: [],
  },
  {
    name: "effective large JSON integer",
    baseline: voltage("2"), candidate: voltage("2.10"),
    rules: samples.rules.data.replace('"0.05"', largeInteger),
    exit: 2, error: /rel_tol.*decimal string/,
  },
  {
    name: "superseded deeply nested member",
    baseline: voltage("2"), candidate: voltage("2.10"),
    rules: '{"rel_tol":' + "[".repeat(2500) + "0" + "]".repeat(2500) + "," + samples.rules.data.slice(1),
    exit: 0, codes: [],
  },
  {
    name: "closing quote error after multiline record",
    baseline: voltage("1"), candidate: multiline + 'D,voltage,"12"x,V',
    exit: 2, error: /candidate b.csv line 4 column 3 \("value"\).*closing quote/,
  },
  {
    name: "unterminated unit after multiline record",
    baseline: voltage("1"), candidate: multiline + 'D,voltage,1,"V',
    exit: 2, error: /candidate b.csv line 4 column 4 \("unit"\).*unexpected end/,
  },
  {
    name: "bad quote in header",
    baseline: 'device_id,"test_item"x,value,unit', candidate: voltage("1"),
    exit: 2, error: /baseline a.csv line 1 column 2:.*closing quote/,
  },
  {
    name: "equal basenames and opposite exponent bounds", sameName: true,
    baseline: header + `A,voltage,-.${"0".repeat(63)}1e-999,uV\n`,
    candidate: voltage("9".repeat(64) + "e999"), exit: 1, codes: ["value_shift"],
  },
  {
    name: "exact product of 64-digit fractions, BOM and last JSON member",
    baseline: voltage(fraction), candidate: voltage("2"),
    rules: "\uFEFF" + samples.rules.data.replace('"rel_tol": "0.05"', `"rel_tol": -1, "rel_tol": "${fraction}"`),
    exit: 1, codes: ["value_shift"],
  },
  {
    name: "invalid UTF-8 after a valid row",
    baseline: voltage("1"), candidate: Buffer.concat([Buffer.from(voltage("2")), Buffer.of(0xc3, 0x28)]),
    exit: 2, error: /candidate b.csv: invalid UTF-8 at byte offset 45/,
  },
  {
    name: "incomplete UTF-8 in a rules file after the BOM",
    baseline: voltage("1"), candidate: voltage("2"),
    rules: Buffer.of(0xef, 0xbb, 0xbf, 0xe2, 0x82),
    exit: 2, error: /rules rules.json: invalid UTF-8 at byte offset 3/,
  },
  {
    name: "numeric tolerance in an otherwise complete rules file",
    baseline: voltage("1"), candidate: voltage("2"),
    rules: samples.rules.data.replace('"0.05"', "0.05"),
    exit: 2, error: /rel_tol.*decimal string/,
  },
  {
    name: "invalid reading on a repeated row",
    baseline: voltage("1") + `A,voltage,${"9".repeat(65)},MV\n`, candidate: header,
    exit: 2, error: /baseline a.csv line 3: invalid value/,
  },
);

for (const fixture of cases) {
  test(fixture.name, () => {
    const a = { name: "a.csv", data: Buffer.from(fixture.baseline) };
    const b = { name: fixture.sameName ? a.name : "b.csv", data: Buffer.from(fixture.candidate) };
    const rules = fixture.rules == null ? null : { name: "rules.json", data: Buffer.from(fixture.rules) };
    const expected = cli(a, b, rules, fixture.exit);
    const run = () => compare(a, b, rules ? parseRules(rules) : undefined);
    if (fixture.exit === 2) {
      assert.equal(expected, null);
      assert.throws(run, fixture.error ?? /^(Error: )?(baseline |candidate |rules |No data rows)/);
      return;
    }
    const report = run();
    assert.deepEqual(report.findings.map(f => f.code), fixture.codes);
    assert.deepEqual(report, JSON.parse(expected));
    assert.equal(serialize(report), expected);
  });
}
