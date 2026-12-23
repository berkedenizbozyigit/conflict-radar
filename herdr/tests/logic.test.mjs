// Tests for the pure part of the Herdr panel: node --test herdr/tests/logic.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  stateFromRun, counts, rows, statusColor, orderRows, ignoredNote, finishedNote, diffPaths, diffArgv,
  agentsIn, notifyMessage, hiddenIn, dialogProps, notifyView, SETUP_COMMAND,
} from "../mods/conflict-radar/logic.js";

const wt = (name, path, files = []) => ({ name, path, branch: name, status: "ok", error: null, files });
const mod = (path, extra = {}) => ({ path, change: "M", source: "committed", ranges: [[1, 1]], ...extra });

// The shape `radar --json` prints for /tmp/radar-demo (tests/make_fixture.sh).
const DEMO = {
  schema_version: 1,
  repo: "/private/tmp/radar-demo",
  worktrees: [
    wt("main", "/private/tmp/radar-demo"),
    wt("agent/auth", "/private/tmp/radar-demo/.worktrees/auth", [mod("package.json"), mod("src/routes.ts")]),
    wt("agent/export", "/private/tmp/radar-demo/.worktrees/export", [mod("package.json"), mod("src/routes.ts")]),
  ],
  pairs: [{
    a: "agent/auth", b: "agent/export", merge: "conflict", ranges_approx: false,
    files: [
      { path: "src/routes.ts", status: "conflict", overlap: [[40, 52]], reason: "lines 40-52 overlap; merge-tree CONFLICT (contents)" },
      { path: "package.json", status: "risk", overlap: [], reason: "lines 3 vs 16; merged cleanly" },
      { path: "README.md", status: "safe", overlap: [], reason: "" },
    ],
  }],
  merge_order: [
    { rank: 1, branch: "agent/auth", conflicts: 1, risks: 1, unknowns: 0, diff_lines: 28, blocked_by: [] },
    { rank: 2, branch: "agent/export", conflicts: 1, risks: 1, unknowns: 0, diff_lines: 28,
      blocked_by: [{ branch: "agent/auth", paths: ["src/routes.ts"] }] },
  ],
  summary: { conflict: 1, risk: 1, safe: 1, unknown: 0 },
};
const json = (r) => JSON.stringify(r);

test("a folder outside git is a calm empty state, not an error", () => {
  const s = stateFromRun({ isRepo: false });
  assert.equal(s.kind, "quiet");
  assert.match(s.text, /No parallel agents to watch/);
});

test("radar missing asks for setup, not an error", () => {
  const s = stateFromRun({ isRepo: true, missing: true });
  assert.equal(s.kind, "setup");
  assert.ok(s.text.includes(SETUP_COMMAND));
});

test("exit 64 asks for setup and keeps radar's own line", () => {
  const s = stateFromRun({ isRepo: true, code: 64, stdout: "", stderr: "radar: git 2.30 is older than 2.38\nmore\n" });
  assert.equal(s.kind, "setup");
  assert.equal(s.detail, "radar: git 2.30 is older than 2.38");
});

test("exit 0, 1 and 2 with JSON give a report", () => {
  for (const code of [0, 1, 2]) {
    const s = stateFromRun({ isRepo: true, code, stdout: json(DEMO), stderr: "" });
    assert.equal(s.kind, "report", `exit ${code}`);
    assert.equal(s.report.repo, "/private/tmp/radar-demo");
  }
});

test("a single worktree is a calm empty state", () => {
  const one = { ...DEMO, worktrees: [DEMO.worktrees[0]], pairs: [], merge_order: [] };
  const s = stateFromRun({ isRepo: true, code: 0, stdout: json(one), stderr: "" });
  assert.equal(s.kind, "quiet");
  assert.match(s.text, /No parallel agents to watch/);
});

test("unreadable output or an unexpected exit is an error with the reason", () => {
  assert.equal(stateFromRun({ isRepo: true, code: 0, stdout: "not json", stderr: "" }).kind, "error");
  const s = stateFromRun({ isRepo: true, code: 3, stdout: "", stderr: "boom\n" });
  assert.equal(s.kind, "error");
  assert.match(s.text, /exit 3/);
  assert.match(s.text, /boom/);
});

test("counts come from the summary", () => {
  assert.deepEqual(counts(DEMO), { conflict: 1, risk: 1, unknown: 0 });
});

test("rows are per pair, worst first, without safe files", () => {
  const r = rows(DEMO);
  assert.deepEqual(r.map((x) => [x.path, x.status]), [["src/routes.ts", "conflict"], ["package.json", "risk"]]);
  assert.deepEqual([r[0].a, r[0].b], ["agent/auth", "agent/export"]);
  assert.equal(r[0].reason, "lines 40-52 overlap; merge-tree CONFLICT (contents)");
  assert.equal(r[0].label, "src/routes.ts");
});

test("unknown rows sort between conflict and risk", () => {
  const report = structuredClone(DEMO);
  report.pairs[0].files.push({ path: "a.bin", status: "unknown", overlap: null, reason: "unreadable" });
  assert.deepEqual(rows(report).map((x) => x.status), ["conflict", "unknown", "risk"]);
});

test("status colors: conflict red, risk amber, unknown grey and never green", () => {
  const theme = new Proxy({}, { get: (_t, k) => `<${String(k)}>` });
  assert.equal(statusColor("conflict", theme), "<ansi1>");
  assert.equal(statusColor("risk", theme), "<ansi3>");
  assert.equal(statusColor("unknown", theme), "<muted>");
  assert.equal(statusColor("safe", theme), "<dim>");
  const green = ["<ansi2>", "<ansi10>", "<working>", "<done>"];
  assert.ok(!green.includes(statusColor("unknown", theme)));
});

test("merge order says what each branch waits for", () => {
  assert.deepEqual(orderRows(DEMO), [
    { rank: 1, branch: "agent/auth", after: "" },
    { rank: 2, branch: "agent/export", after: "after #1: src/routes.ts" },
  ]);
});

test("diff compares the two working trees at the same path", () => {
  const [row] = rows(DEMO);
  assert.deepEqual(diffPaths(DEMO, row), {
    a: "/private/tmp/radar-demo/.worktrees/auth/src/routes.ts",
    b: "/private/tmp/radar-demo/.worktrees/export/src/routes.ts",
  });
});

test("a rename diffs the old name on one side against the new name on the other", () => {
  const report = structuredClone(DEMO);
  report.worktrees[1].files = [mod("src/routes.ts", { change: "R", renamed_to: "src/router.ts" })];
  report.pairs[0].files = [{ path: "src/routes.ts", status: "risk", overlap: [], reason: "renamed to src/router.ts in agent/auth; lines 1 vs 1; merged cleanly", renamed_to: "src/router.ts" }];
  const [row] = rows(report);
  assert.equal(row.label, "src/routes.ts → src/router.ts");
  assert.deepEqual(diffPaths(report, row), {
    a: "/private/tmp/radar-demo/.worktrees/auth/src/router.ts",
    b: "/private/tmp/radar-demo/.worktrees/export/src/routes.ts",
  });
});

test("a deleted side diffs against /dev/null", () => {
  const report = structuredClone(DEMO);
  report.worktrees[2].files = [mod("src/routes.ts", { change: "D", ranges: [] })];
  const [row] = rows(report);
  assert.equal(diffPaths(report, row).b, "/dev/null");
});

const DIFF_SCRIPT = 'git --no-pager diff --no-index --color=always -- "$1" "$2" | LESS= less -R; exit 0';

test("diff runs through sh, pipes colour into less -R and always exits 0", () => {
  // git diff --no-index exits 1 when the files differ; Herdr treats a quick non-zero exit as a failed start.
  const argv = diffArgv({ a: "/x/-a", b: "/y/b" });
  assert.deepEqual(argv, ["sh", "-c", DIFF_SCRIPT, "conflict-radar-diff", "/x/-a", "/y/b"]);
});

test("diff paths are arguments, never part of the shell script", () => {
  const evil = '/tmp/a"; rm -rf ~; echo "$(id)';
  const argv = diffArgv({ a: evil, b: "/dev/null" });
  assert.equal(argv[2], DIFF_SCRIPT);
  assert.deepEqual(argv.slice(4), [evil, "/dev/null"]);
});

test("a renamed file's diff argv compares the new name with the old name", () => {
  const report = structuredClone(DEMO);
  report.worktrees[1].files = [mod("src/routes.ts", { change: "R", renamed_to: "src/router.ts" })];
  report.pairs[0].files = [{ path: "src/routes.ts", status: "risk", overlap: [], reason: "renamed", renamed_to: "src/router.ts" }];
  const argv = diffArgv(diffPaths(report, rows(report)[0]));
  assert.deepEqual(argv.slice(0, 4), ["sh", "-c", DIFF_SCRIPT, "conflict-radar-diff"]);
  assert.deepEqual(argv.slice(4), [
    "/private/tmp/radar-demo/.worktrees/auth/src/router.ts",
    "/private/tmp/radar-demo/.worktrees/export/src/routes.ts",
  ]);
});

test("agents belong to the deepest worktree that holds their folder", () => {
  const panes = [
    { pane: "p1", cwd: "/tmp/radar-demo/.worktrees/auth/src" },
    { pane: "p2", cwd: "/private/tmp/radar-demo" },
    { pane: "p3", cwd: "/tmp/radar-demo/.worktrees/authz" },
    { pane: "p4", cwd: null },
  ];
  const agents = [
    { address: "t1", pane: "p1", title: "claude" },
    { address: "t2", pane: "p2", title: "codex" },
    { address: "t3", pane: "p3", title: "pi" },
    { address: "t4", pane: "p4", title: "x" },
  ];
  assert.deepEqual(agentsIn(DEMO, "agent/auth", agents, panes).map((a) => a.address), ["t1"]);
  assert.deepEqual(agentsIn(DEMO, "main", agents, panes).map((a) => a.address), ["t2", "t3"]);
});

test("the notify message names the file, the other branch, the reason and the order", () => {
  const [row] = rows(DEMO);
  const text = notifyMessage(DEMO, row, "agent/export");
  assert.match(text, /src\/routes\.ts/);
  assert.match(text, /agent\/auth/);
  assert.match(text, /lines 40-52 overlap/);
  assert.match(text, /merge after agent\/auth/);
});

test("hiddenIn follows hidden ancestors and inactive stack children", () => {
  const block = { id: "radar", type: "block", content: { mod: "conflict-radar" } };
  const tree = (panelHidden, active) => ({ type: "row", children: [
    { id: "panel", type: "column", hidden: panelHidden, children: [
      { id: "panel-body", type: "stack", active, children: [{ id: "files", type: "block" }, block] },
    ] },
  ] });
  assert.equal(hiddenIn(tree(false, "radar"), "conflict-radar"), false);
  assert.equal(hiddenIn(tree(true, "radar"), "conflict-radar"), true);
  assert.equal(hiddenIn(tree(false, "files"), "conflict-radar"), true);
  assert.equal(hiddenIn({ type: "row", children: [] }, "conflict-radar"), false);
  assert.equal(hiddenIn(null, "conflict-radar"), false);
});

// Herdr calls init(undefined, cx); a dialog's props arrive only through props() (seen in Herdr 2026-12).
test("the notify dialog is chosen from props(), not from init's argument", () => {
  const host = { kind: "notify", target: "agent/auth", agents: [], message: "m", path: "/p", overlay: "o1" };
  assert.equal(dialogProps(undefined, host), host);
  assert.equal(dialogProps(undefined, { overlay: "o2" }), null);
  assert.equal(dialogProps({ kind: "notify" }, null), null);
  assert.equal(dialogProps(undefined, undefined), null);
});

test("notify dialog: no agent means the explanation and a disabled Send", () => {
  const v = notifyView({ kind: "notify", target: "agent/auth", path: "/w/auth", agents: [], message: "hi" }, null, false);
  assert.equal(v.empty, "No agent is running in /w/auth. Start one there, then try again.");
  assert.equal(v.canSend, false);
  assert.deepEqual(v.buttons, ["Cancel", "Send"]);
});

test("notify dialog: agents give a list, the editable message, Send and Cancel", () => {
  const p = { kind: "notify", target: "agent/auth", path: "/w/auth", agents: [{ address: "t7", name: "claude" }], message: "hi" };
  const v = notifyView(p, "t7", false);
  assert.equal(v.empty, null);
  assert.deepEqual(v.agents, [{ address: "t7", name: "claude", picked: true }]);
  assert.equal(v.message, "hi");
  assert.equal(v.canSend, true);
  assert.deepEqual(v.buttons, ["Cancel", "Send"]);
  assert.equal(notifyView(p, "t7", true).canSend, false, "not while sending");
  assert.equal(notifyView(p, null, false).canSend, false, "not without a pick");
});

test("ignoredNote lists the worktrees with ignored paths, or null", () => {
  const r = structuredClone(DEMO);
  assert.equal(ignoredNote(r), null); // older radar: no "ignored" field
  r.worktrees.forEach((w) => { w.ignored = 0; });
  assert.equal(ignoredNote(r), null);
  r.worktrees[1].ignored = 1;
  r.worktrees[2].ignored = 3;
  assert.equal(ignoredNote(r), "Ignored by .radarignore: agent/auth 1, agent/export 3");
});

test("orderRows: conflicts with the base come first, long lists are cut", () => {
  const r = structuredClone(DEMO);
  r.base = { ...r.base, ref: "dev" };
  r.merge_order[0].base_conflicts = ["a", "b", "c", "d", "e"];
  r.merge_order[0].blocked_by = [];
  assert.equal(orderRows(r)[0].after, "now, with dev: a, b, c +2 more");
});

test("finishedNote lists only complete matches", () => {
  const r = structuredClone(DEMO);
  assert.equal(finishedNote(r), null);
  r.base = { ...r.base, ref: "dev" };
  r.worktrees[1].landed = 1;
  r.worktrees[2].landed = 0.98;
  assert.equal(finishedNote(r), "Already in dev: agent/auth");
});
