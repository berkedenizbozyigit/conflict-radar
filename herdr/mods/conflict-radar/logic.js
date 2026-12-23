// Pure helpers for the panel: no "herdr" import, so node --test can load them.
// The input is `radar --json` (schema_version 1, see src/radar/report.py).

export const SETUP_COMMAND = "uv tool install git+https://github.com/berkedenizbozyigit/conflict-radar";
const QUIET = "No parallel agents to watch here.";
const SEVERITY = { conflict: 3, unknown: 2, risk: 1, safe: 0 };

const firstLine = (text) => (text ?? "").split("\n").find((l) => l.trim()) ?? "";

/** What the panel shows for one run: quiet, setup, error or report. */
export function stateFromRun({ isRepo, missing, code, stdout, stderr }) {
  if (!isRepo) return { kind: "quiet", text: QUIET };
  if (missing) return { kind: "setup", text: `radar is not installed. Install it with: ${SETUP_COMMAND}` };
  if (code === 64) {
    return { kind: "setup", text: `radar could not start a scan. Check the setup (git 2.38 or newer, ${SETUP_COMMAND}).`, detail: firstLine(stderr) };
  }
  if (![0, 1, 2].includes(code)) return { kind: "error", text: `radar failed (exit ${code}): ${firstLine(stderr)}` };
  let report;
  try { report = JSON.parse(stdout); } catch { report = null; }
  if (!Array.isArray(report?.worktrees)) return { kind: "error", text: "radar printed output the panel cannot read." };
  if (report.worktrees.length < 2) return { kind: "quiet", text: QUIET };
  return { kind: "report", report };
}

export function counts(report) {
  const s = report.summary ?? {};
  return { conflict: s.conflict ?? 0, risk: s.risk ?? 0, unknown: s.unknown ?? 0 };
}

/** One row per pair and shared file that is not safe, worst first. */
export function rows(report) {
  return (report.pairs ?? []).flatMap((p) => p.files
    .filter((f) => f.status !== "safe")
    .map((f) => ({
      key: `${p.a}|${p.b}|${f.path}`, a: p.a, b: p.b, path: f.path, renamed_to: f.renamed_to ?? null,
      label: f.renamed_to ? `${f.path} → ${f.renamed_to}` : f.path, status: f.status, reason: f.reason,
    })))
    .sort((x, y) => SEVERITY[y.status] - SEVERITY[x.status] || x.path.localeCompare(y.path)
      || x.a.localeCompare(y.a) || x.b.localeCompare(y.b));
}

/** ANSI red and yellow keep their meaning in every theme; unknown stays grey, never green. */
export function statusColor(status, t) {
  return { conflict: t.ansi1, risk: t.ansi3, unknown: t.muted, safe: t.dim }[status] ?? t.muted;
}

export function orderRows(report) {
  const order = report.merge_order ?? [];
  const rank = (branch) => order.find((o) => o.branch === branch)?.rank ?? "?";
  const some = (paths) => paths.slice(0, 3).join(", ") + (paths.length > 3 ? ` +${paths.length - 3} more` : "");
  return order.map((o) => ({
    rank: o.rank, branch: o.branch,
    after: [
      ...(o.base_conflicts?.length ? [`now, with ${report.base?.ref ?? "base"}: ${some(o.base_conflicts)}`] : []),
      ...o.blocked_by.map((b) => `after #${rank(b.branch)}: ${some(b.paths)}`),
    ].join("; "),
  }));
}

/** Worktrees whose changed paths `.radarignore` left out; null when none (or radar predates it). */
export function ignoredNote(report) {
  const hit = report.worktrees.filter((w) => w.ignored > 0);
  return hit.length ? `Ignored by .radarignore: ${hit.map((w) => `${w.name} ${w.ignored}`).join(", ")}` : null;
}

/** Worktrees whose work the base already has: skipped by radar, safe to clean up after a look. */
export function finishedNote(report) {
  const done = report.worktrees.filter((w) => w.landed === 1).map((w) => w.name);
  return done.length ? `Already in ${report.base?.ref ?? "base"}: ${done.join(", ")}` : null;
}

/** The file on each side, by that worktree's own entry: a rename uses its new name, a delete /dev/null. */
export function diffPaths(report, row) {
  const side = (name) => {
    const wt = report.worktrees.find((w) => w.name === name);
    const entry = wt?.files.find((f) => f.path === row.path);
    if (!wt || entry?.change === "D") return "/dev/null";
    return `${wt.path}/${entry?.renamed_to ?? row.path}`;
  };
  return { a: side(row.a), b: side(row.b) };
}

// git diff --no-index exits 1 when files differ and Herdr reports a quick non-zero exit as a failed
// start, so sh ends with 0. Paths are $1/$2, never spliced into the script. LESS= drops a user's -F,
// so less stays open on short diffs until q.
const DIFF_SCRIPT = 'git --no-pager diff --no-index --color=always -- "$1" "$2" | LESS= less -R; exit 0';
export const diffArgv = ({ a, b }) => ["sh", "-c", DIFF_SCRIPT, "conflict-radar-diff", a, b];

// shortcut: macOS /tmp is /private/tmp; radar prints real paths, panes may not. Other symlinked roots won't match.
const norm = (p) => p.replace(/^\/private(?=\/)/, "");
const within = (dir, root) => dir === root || dir.startsWith(root.endsWith("/") ? root : root + "/");

/** Agents whose pane folder is in this worktree and not in a deeper one. */
export function agentsIn(report, name, agents, panes) {
  return agents.filter((agent) => {
    const cwd = panes.find((p) => p.pane === agent.pane)?.cwd;
    if (!cwd) return false;
    const best = report.worktrees
      .filter((w) => within(norm(cwd), norm(w.path)))
      .sort((x, y) => y.path.length - x.path.length)[0];
    return best?.name === name;
  });
}

/** The message for the agent in `target`, one of row.a and row.b. */
export function notifyMessage(report, row, target) {
  const other = target === row.a ? row.b : row.a;
  const ranks = Object.fromEntries((report.merge_order ?? []).map((o) => [o.branch, o.rank]));
  const order = (ranks[target] ?? 0) > (ranks[other] ?? 0)
    ? `merge after ${other}`
    : `your branch (${target}) merges first`;
  return `conflict-radar: ${other} also changes ${row.label} (${row.status}: ${row.reason}). `
    + `Suggested order: ${order}. Please avoid further edits to this file unless your task needs them, `
    + `and mention this overlap in your summary.`;
}

/** True when the block showing `mod` sits under a hidden node or an inactive stack child. */
export function hiddenIn(tree, mod) {
  const walk = (node, hidden) => {
    if (!node || typeof node !== "object") return null;
    const here = hidden || node.hidden === true;
    if (node.content?.mod === mod) return here;
    for (const child of node.children ?? []) {
      const found = walk(child, here || (node.type === "stack" && node.active !== undefined && node.active !== child.id));
      if (found !== null) return found;
    }
    return null;
  };
  return walk(tree, false) ?? false;
}

/** Herdr calls init(undefined, cx): dialog props come only from props(), so init's argument is ignored. */
export function dialogProps(_initArg, hostProps) {
  return hostProps?.kind === "notify" ? hostProps : null;
}

/** What the notify dialog shows for its props, the picked agent and whether a send is running. */
export function notifyView(p, pick, sending) {
  const agents = p.agents.map((a) => ({ ...a, picked: a.address === pick }));
  return {
    agents, message: p.message, buttons: ["Cancel", "Send"],
    empty: agents.length ? null : `No agent is running in ${p.path}. Start one there, then try again.`,
    canSend: Boolean(pick) && agents.some((a) => a.picked) && !sending,
  };
}
