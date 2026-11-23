#!/usr/bin/env node
/**
 * Renders an indexlab result as a single-file HTML report.
 *
 * Usage: node --experimental-strip-types src/report.ts --result results.json --out report.html
 */

import { readFileSync, writeFileSync } from "node:fs";

type Candidate = {
  table: string;
  column: string;
  reason: string;
  gain_ms: number;
  accepted: boolean;
  rejection: string;
};
type Result = {
  queries: number;
  baseline_total_ms: number;
  final_total_ms: number;
  speedup: number;
  original_unchanged: boolean;
  size_before: number;
  size_after: number;
  baseline: Record<string, number>;
  final: Record<string, number>;
  accepted: { table: string; column: string; gain_ms: number }[];
  candidates: Candidate[];
};

const args = process.argv.slice(2);
const value = (name: string, fallback: string): string => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 && args[index + 1] ? args[index + 1] : fallback;
};
const result: Result = JSON.parse(readFileSync(value("result", "results.json"), "utf8"));
const out = value("out", "report.html");

const rows = Object.keys(result.baseline)
  .sort()
  .map((id) => {
    const before = result.baseline[id];
    const after = result.final[id];
    const width = Math.max(2, Math.round((after / Math.max(before, 0.01)) * 100));
    return `<tr><td>${id}</td><td>${before.toFixed(2)}</td><td>${after.toFixed(2)}</td>
      <td><div class="bar"><span style="width:${Math.min(100, width)}%"></span></div></td></tr>`;
  })
  .join("");

const accepted = result.accepted.length
  ? result.accepted
      .map((item) => `<tr><td>${item.table}</td><td>${item.column}</td><td>+${item.gain_ms.toFixed(0)} ms</td></tr>`)
      .join("")
  : "<tr><td colspan=3>none</td></tr>";

const rejected = result.candidates
  .filter((item) => !item.accepted)
  .map(
    (item) =>
      `<tr><td>${item.table}</td><td>${item.column}</td><td>${item.gain_ms.toFixed(0)}</td><td>${item.rejection}</td></tr>`,
  )
  .join("");

writeFileSync(
  out,
  `<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>indexlab report</title>
<style>
 body{margin:0;background:#0b1020;color:#e6ecf6;font:15px/1.6 ui-sans-serif,system-ui,sans-serif}
 header{padding:28px 24px;border-bottom:1px solid #26314a}
 h1{margin:0 0 6px;font-size:20px} h2{font-size:13px;color:#8fa0b8;text-transform:uppercase;letter-spacing:.06em;margin:26px 0 8px}
 .sub{color:#8fa0b8;font-size:13px}
 .stats{display:flex;gap:26px;margin-top:16px;flex-wrap:wrap}
 .stat b{display:block;font-size:22px} .stat span{color:#8fa0b8;font-size:12px}
 main{padding:20px 24px;max-width:960px}
 table{border-collapse:collapse;width:100%;margin-bottom:8px}
 th,td{padding:7px 10px;border-bottom:1px solid #26314a;text-align:left}
 th{color:#8fa0b8;font-weight:500}
 .bar{background:#1b2440;border-radius:999px;height:8px;width:140px;overflow:hidden}
 .bar span{display:block;height:100%;background:linear-gradient(90deg,#3b82f6,#22c55e)}
 .ok{color:#4ade80}.bad{color:#f87171}
</style></head><body>
<header><h1>indexlab</h1>
<div class="sub">${result.queries} queries · original database unchanged: ${result.original_unchanged ? "yes" : "NO"}</div>
<div class="stats">
 <div class="stat"><b>${result.baseline_total_ms.toFixed(0)} ms</b><span>before</span></div>
 <div class="stat"><b>${result.final_total_ms.toFixed(0)} ms</b><span>after</span></div>
 <div class="stat"><b>${result.speedup.toFixed(2)}×</b><span>workload speedup</span></div>
 <div class="stat"><b>${result.accepted.length}</b><span>indexes kept</span></div>
 <div class="stat"><b>${((result.size_after - result.size_before) / 1e6).toFixed(1)} MB</b><span>storage added</span></div>
</div></header>
<main>
<h2>Accepted indexes</h2>
<table><thead><tr><th>table</th><th>column</th><th>gain</th></tr></thead><tbody>${accepted}</tbody></table>
<h2>Rejected candidates</h2>
<table><thead><tr><th>table</th><th>column</th><th>gain (ms)</th><th>reason</th></tr></thead><tbody>${rejected}</tbody></table>
<h2>Per query</h2>
<table><thead><tr><th>query</th><th>before (ms)</th><th>after (ms)</th><th>ratio</th></tr></thead><tbody>${rows}</tbody></table>
</main></body></html>
`,
  "utf8",
);
console.log(`wrote ${out}`);
