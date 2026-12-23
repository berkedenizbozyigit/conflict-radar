// Conflict radar panel: runs `radar --json` in the focused space's repo and shows
// which files the parallel worktrees will conflict on. Props { kind: "notify", ... }
// open the same mod as the "notify agent" dialog.
import { View, div } from "gpui-kit";
import { v_flex, h_flex, Scrollbar, TextareaState, Textarea } from "gpui-base";
import {
  spaces, panes, focused, agents, exec, hc, home, theme, window, layout, run,
  openOverlay, closeOverlay, notify, checking, nextCommand, props,
} from "herdr";
import {
  stateFromRun, counts, rows, statusColor, orderRows, ignoredNote, finishedNote, diffPaths, diffArgv, agentsIn,
  notifyMessage, hiddenIn, dialogProps, notifyView,
} from "./logic.js";

const MOD = "conflict-radar";
const EVERY = 10000;

// Same folder rule as the shipped Changes panel: the focused pane's folder, else the space's.
function location() {
  const space = spaces().find((s) => s.active), f = focused();
  const pane = f?.pane ? panes().find((p) => p.pane === f.pane) : null;
  return { cwd: pane?.cwd || f?.cwd || space?.folder || null, on: space?.machine ?? null };
}

async function scan(cwd, on) {
  if (!cwd) return stateFromRun({ isRepo: false });
  const top = await exec("git", ["rev-parse", "--show-toplevel"], { cwd, on }).catch(() => null);
  if (top?.code !== 0) return stateFromRun({ isRepo: false });
  const root = top.stdout.trim();
  // shortcut: the ~/.local/bin fallback is this computer's home; remote machines need radar on PATH.
  const candidates = on ? ["radar"] : ["radar", `${home()}/.local/bin/radar`];
  let result = null;
  for (const cmd of candidates) {
    try { result = await exec(cmd, ["--repo", root, "--json"], { cwd: root, on, timeout: 60000 }); break; } catch { /* next */ }
  }
  return { ...stateFromRun({ isRepo: true, missing: !result, ...result }), root, on };
}

const button = (t, id, label, primary, enabled, onClick) =>
  h_flex().id(id).h(26).px(10).items_center().rounded(7).text_size(11.5).border_1()
    .border_color(primary && enabled ? t.solid : t.input)
    .bg(primary && enabled ? t.solid : t.background)
    .text_color(!enabled ? t.dim : primary ? t.solid_foreground : t.foreground)
    .when(enabled, (e) => e.cursor_pointer().hover((s) => s.opacity(0.88)).on_click(onClick))
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .child(label);

export default class Radar extends View {
  init(initArg, cx) {
    // Herdr passes undefined here; the dialog's props come from props().
    this.notifyProps = dialogProps(initArg, props());
    if (this.notifyProps) return this.initNotify(this.notifyProps);
    this.state = { kind: "loading" };
    this.open = null;
    this.running = false;
    this.lastRun = 0;
    this.key = null;
    if (checking()) return;
    // A cheap check every 2 s; radar itself runs every 10 s, or at once when the folder changes.
    cx.timer.every(2000, (cx) => this.tick(cx));
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        if (c === "refresh") this.refresh(cx);
      }
    });
    this.tick(cx);
  }

  shown() { return window()?.visible !== false && !hiddenIn(layout(), MOD); }

  tick(cx) {
    if (this.running || !this.shown()) return;
    if (JSON.stringify(location()) !== this.key || Date.now() - this.lastRun >= EVERY) this.refresh(cx);
  }

  refresh(cx) {
    if (this.running || checking()) return;
    const { cwd, on } = location(), key = JSON.stringify({ cwd, on });
    if (key !== this.key) { this.open = null; this.state = { kind: "loading" }; }
    this.key = key;
    this.running = true;
    cx.notify();
    cx.spawn(async (cx) => {
      let state;
      try { state = await scan(cwd, on); } catch (e) { state = { kind: "error", text: String(e?.message ?? e) }; }
      this.running = false;
      this.lastRun = Date.now();
      if (this.key === key) this.state = state;
      cx.notify();
    });
  }

  openDiff(row) {
    const { report, root } = this.state;
    run("terminal.open", { argv: diffArgv(diffPaths(report, row)), folder: root, place: "right" });
  }

  openNotify(row, target) {
    const { report } = this.state;
    const found = agentsIn(report, target, agents(), panes());
    openOverlay({
      mod: MOD, kind: "dialog", width: 560, height: 380,
      props: {
        kind: "notify", target,
        path: report.worktrees.find((w) => w.name === target)?.path ?? "",
        agents: found.map((a) => ({ address: a.address, name: a.pane_name || a.title || a.program?.name || a.address })),
        message: notifyMessage(report, row, target),
      },
    });
  }

  // --- panel ---

  render(cx) {
    if (this.notifyProps) return this.renderNotify();
    const t = theme(), s = this.state;
    return v_flex().id("radar").size_full().min_h(0).overflow_hidden().text_color(t.foreground).text_size(12.5)
      .child(h_flex().h(32).flex_none().px(14).gap(8).items_center().border_t(1).border_color(t.border)
        .child(div().font_medium().child("Conflict radar"))
        .when(s.kind === "report", (e) => e.child(div().px(5).py(1).rounded(4).border_1().border_color(t.border).text_size(10)
          .text_color(t.muted).child(`${s.report.worktrees.length} worktrees`)))
        .child(div().flex_1())
        .child(h_flex().id("radar-refresh").w(22).h(22).justify_center().items_center().rounded(6).cursor_pointer()
          .text_color(t.muted).hover((st) => st.bg(t.hover)).on_click((_e, cx) => this.refresh(cx))
          .child(this.running ? div().frames(["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"], 90) : div().child("↻"))))
      .child(this.body(t, s));
  }

  body(t, s) {
    const note = (text, color) => div().p(14).text_size(12).text_color(color).child(text);
    if (s.kind === "loading") return note("Scanning…", t.dim);
    if (s.kind === "quiet") return note(s.text, t.dim);
    if (s.kind === "setup") {
      return v_flex().p(14).gap(6).text_size(12)
        .child(div().text_color(t.foreground).child(s.text))
        .when(Boolean(s.detail), (e) => e.child(div().text_size(11).text_color(t.muted).child(s.detail)));
    }
    if (s.kind === "error") return note(s.text, t.muted);
    const c = counts(s.report), list = rows(s.report), order = orderRows(s.report), notes = [ignoredNote(s.report), finishedNote(s.report)].filter(Boolean);
    const tile = (n, label, status) => v_flex().flex_1().px(10).py(6).rounded(8).border_1().border_color(t.border)
      .child(div().text_size(18).font_semibold().text_color(n ? statusColor(status, t) : t.dim).child(String(n)))
      .child(div().text_size(11).text_color(t.dim).child(label));
    return v_flex().flex_1().min_h(0)
      .child(h_flex().flex_none().px(10).pb(8).gap(6)
        .child(tile(c.conflict, "conflict", "conflict")).child(tile(c.risk, "risk", "risk")).child(tile(c.unknown, "unknown", "unknown")))
      .children(notes.map((n) => div().flex_none().px(10).pb(6).text_size(11).text_color(t.dim).truncate().child(n)))
      .child(div().flex_1().min_h(0).relative()
        .child(v_flex().id("radar-body").absolute().inset_0().overflow_y_scroll().px(6).pb(8)
          .children(list.map((row) => this.fileRow(t, row)))
          .when(!list.length, (e) => e.child(div().p(8).text_color(t.dim).child("No conflicts or risks between these worktrees.")))
          .when(order.length > 0, (e) => e
            .child(div().px(8).pt(10).pb(4).text_size(11).font_medium().text_color(t.muted).child("Suggested merge order"))
            .children(order.map((o) => h_flex().px(8).h(22).gap(8).items_center()
              .child(div().w(16).text_color(t.dim).child(`${o.rank}.`))
              .child(div().flex_none().child(o.branch))
              .child(div().flex_1().min_w(0).truncate().text_size(11).text_color(t.dim).child(o.after))))))
        .child(Scrollbar.vertical("radar-body").absolute().inset_0()));
  }

  fileRow(t, row) {
    const open = this.open === row.key, color = statusColor(row.status, t);
    return v_flex().id(`row-${row.key}`).flex_none().px(8).py(5).gap(3).rounded(7).cursor_pointer()
      .when(open, (e) => e.bg(t.selected)).hover((st) => st.bg(t.hover))
      .on_click((_e, cx) => { this.open = open ? null : row.key; cx.notify(); })
      .child(h_flex().gap(8).items_center()
        .child(div().w(8).h(8).flex_none().rounded(4).bg(color))
        .child(div().flex_1().min_w(0).truncate().child(row.label))
        .child(div().flex_none().text_size(11).text_color(color).child(row.status)))
      .child(div().pl(16).text_size(11).text_color(t.dim).truncate().child(`${row.a}  ↔  ${row.b}`))
      .when(open, (e) => e
        .child(div().pl(16).text_size(11).text_color(t.muted).child(row.reason))
        .child(h_flex().pl(16).pt(4).gap(6).flex_wrap()
          .child(button(t, `diff-${row.key}`, "Open diff", true, true, () => this.openDiff(row)))
          .child(button(t, `tell-a-${row.key}`, `Notify ${row.a}`, false, true, () => this.openNotify(row, row.a)))
          .child(button(t, `tell-b-${row.key}`, `Notify ${row.b}`, false, true, () => this.openNotify(row, row.b)))));
  }

  // --- notify dialog ---

  initNotify(p) {
    this.input = TextareaState.new({ value: p.message, rows: 7 });
    this.pick = p.agents[0]?.address ?? null;
    this.sending = false;
    this.note = "";
  }

  send(cx) {
    const p = this.notifyProps, text = this.input.value().trim();
    if (!notifyView(p, this.pick, this.sending).canSend || !text) return;
    this.sending = true;
    this.note = "";
    cx.notify();
    cx.spawn(async (cx) => {
      const r = await hc(["send", this.pick, text]).catch((e) => ({ code: -1, stderr: String(e?.message ?? e) }));
      this.sending = false;
      if (r.code === 0) {
        notify({ title: "Message sent", body: `to ${this.pick} in ${p.target}`, level: "success", timeout: 3000 });
        closeOverlay(p.overlay);
        return;
      }
      this.note = `Not sent: ${(r.stderr || r.stdout || `exit ${r.code}`).trim().split("\n")[0]}`;
      cx.notify();
    });
  }

  close() { this.input?.release(); }

  renderNotify() {
    const t = theme(), p = this.notifyProps, v = notifyView(p, this.pick, this.sending);
    return v_flex().id("radar-notify").size_full().min_h(0).p(18).gap(10).rounded(8).bg(t.popover).text_color(t.foreground).text_size(12.5)
      .child(div().font_semibold().text_size(14).child(`Notify the agent in ${p.target}`))
      .child(!v.empty
        ? v_flex().gap(2).children(v.agents.map((a) => h_flex().id(`agent-${a.address}`).h(26).px(8).gap(8).items_center().rounded(6).cursor_pointer()
          .when(a.picked, (e) => e.bg(t.selected)).hover((st) => st.bg(t.hover))
          .on_click((_e, cx) => { this.pick = a.address; cx.notify(); })
          .child(div().w(10).text_color(t.accent).child(a.picked ? "●" : "○"))
          .child(div().flex_1().min_w(0).truncate().child(a.name))
          .child(div().text_size(11).text_color(t.dim).child(a.address))))
        : div().text_color(t.muted).child(v.empty))
      .child(div().text_size(11).text_color(t.muted).child("Message (you can edit it before sending)"))
      .child(div().flex_1().min_h(0).rounded(8).border_1().border_color(t.input).p(8)
        .child(Textarea.new(this.input).size_full().text_size(12)))
      .when(Boolean(this.note), (e) => e.child(div().text_size(11.5).text_color(t.muted).child(this.note)))
      .child(h_flex().gap(8).justify_end()
        .child(button(t, "cancel", v.buttons[0], false, true, () => closeOverlay(p.overlay)))
        .child(button(t, "send", this.sending ? "Sending…" : v.buttons[1], true, v.canSend, (_e, cx) => this.send(cx))));
  }
}
