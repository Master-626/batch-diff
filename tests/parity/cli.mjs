// Run a fresh copy of the reference CLI. Keep both basenames, even when equal.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export function cli(baseline, candidate, rules, exit) {
  const temp = mkdtempSync(join(tmpdir(), "batch-diff-"));
  const out = join(temp, "out");
  function write(side, file) {
    mkdirSync(join(temp, side));
    const path = join(temp, side, file.name);
    writeFileSync(path, file.data);
    return path;
  }
  try {
    const args = ["-B", "-m", "batch_diff", write("a", baseline), write("b", candidate), "--out", out];
    if (rules) args.push("--rules", write("rules", rules));
    const result = spawnSync("python3", args, { encoding: "utf8", timeout: 10000 });
    if (result.error) throw result.error;
    assert.equal(result.status, exit, result.stderr || result.stdout);
    if (exit === 2) {
      assert.match(result.stderr, /^batch-diff: /);
      assert.equal(result.stdout, "");
      assert.ok(!existsSync(out), "invalid input produced a report");
      return null;
    }
    assert.equal(result.stderr, "");
    return readFileSync(join(out, "report.json"), "utf8");
  } finally {
    rmSync(temp, { recursive: true, force: true });
  }
}
