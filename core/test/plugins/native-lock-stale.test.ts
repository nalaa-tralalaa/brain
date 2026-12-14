// The native playbook lock is shared with bin/act, and its staleness rules
// must read the same way bin/act's lock_stale does: a dead owner's reused
// pid is not a live owner, a corrupt pid ages out instead of wedging the
// lock, and two runs racing to clear a stale lock cannot both clear it.
import { mkdirSync, mkdtempSync, readFileSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { NativeState } from "../../plugins/teeny-guardrails/native.js";
import type { NativePolicy } from "../../plugins/teeny-guardrails/policy.js";

const NOW = Date.parse("2026-11-27T12:00:00Z");
const POLICY: NativePolicy = {
  playbook: "demo",
  maxPerDay: 10,
  maxPerRun: 10,
  inputs: [],
  hand: null,
  helpers: [],
};

/** The start time NativeState records for a pid: /proc/<pid>/stat field 22. */
function startOf(pid: number): string {
  try {
    const stat = readFileSync(`/proc/${pid}/stat`, "utf8");
    return stat.slice(stat.lastIndexOf(")") + 2).split(" ")[19] ?? "-";
  } catch {
    return "-";
  }
}

function fixture() {
  const stateDir = mkdtempSync(join(tmpdir(), "native-lock-"));
  const state = new NativeState(stateDir, () => NOW, process.pid, "testhost");
  const lockDir = join(stateDir, "locks", "act-demo");
  const plant = (owner: string) => {
    mkdirSync(lockDir, { recursive: true });
    writeFileSync(join(lockDir, "owner"), owner);
  };
  return { state, lockDir, plant };
}

describe("native lock staleness", () => {
  it("takes over a lock whose pid was reused after the owner died", () => {
    const { state, plant } = fixture();
    plant("1 testhost 999999999 old-run\n");
    expect(state.begin(POLICY, "new-run")).toBeUndefined();
  });

  it("refuses while the recorded owner is alive with the same start time", () => {
    const { state, plant } = fixture();
    plant(`1 testhost ${startOf(1)} old-run\n`);
    expect(state.begin(POLICY, "new-run")).toMatch(/already running/);
  });

  it("ages out a lock with a corrupt pid once it is old enough", () => {
    const { state, lockDir, plant } = fixture();
    plant("0 testhost 111 old-run\n");
    const old = new Date(NOW - 2 * 60 * 60 * 1000);
    utimesSync(lockDir, old, old);
    expect(state.begin(POLICY, "new-run")).toBeUndefined();
  });

  it("does not clear a stale lock while another run holds the takeover guard", () => {
    const { state, lockDir, plant } = fixture();
    plant("4194303 testhost 111 old-run\n");
    mkdirSync(`${lockDir}.takeover`);
    expect(state.begin(POLICY, "new-run")).toMatch(/already running/);
    expect(readFileSync(join(lockDir, "owner"), "utf8")).toContain("old-run");
  });

  it("clears a takeover guard left as debris and takes the stale lock", () => {
    const { state, lockDir, plant } = fixture();
    plant("4194303 testhost 111 old-run\n");
    mkdirSync(`${lockDir}.takeover`);
    const old = new Date(NOW - 2 * 60 * 1000);
    utimesSync(`${lockDir}.takeover`, old, old);
    expect(state.begin(POLICY, "new-run")).toBeUndefined();
  });

  it("does not treat a guard with a fresh holder token as debris", () => {
    const { state, lockDir, plant } = fixture();
    plant("4194303 testhost 111 old-run\n");
    mkdirSync(`${lockDir}.takeover`);
    writeFileSync(join(`${lockDir}.takeover`, "owner"), "4242:now:token");
    const old = new Date(NOW - 2 * 60 * 1000);
    utimesSync(`${lockDir}.takeover`, old, old);
    expect(state.begin(POLICY, "new-run")).toMatch(/already running/);
    expect(readFileSync(join(lockDir, "owner"), "utf8")).toContain("old-run");
  });
});
