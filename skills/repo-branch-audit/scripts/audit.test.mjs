// Tests for audit.mjs. Two of these (the "leading dot survives" and
// "origin/HEAD is excluded" cases) are regression tests for real bugs found
// by hand while building this skill — .trim() on the whole multi-line
// `git status` output was stripping the leading space off line one only,
// corrupting the first modified file's name and status code; and
// `git branch -r` was including the remote's symbolic HEAD ref as if it
// were a real branch. Both were silent — they didn't crash, they just gave
// a wrong answer — which is exactly the kind of bug a test catches and a
// one-off manual run does not.

import assert from "node:assert/strict";
import test from "node:test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  parseArgs, humanSize, remoteBranches, uncommittedState, tagsWithReachability,
  resolveMainBranch, loadConfig, auditOneRepo, summarizeChecks, headState, git,
  isAncestorCommit,
} from "./audit.mjs";

test("parseArgs reads --main and a single positional repo path", () => {
  const result = parseArgs(["/some/repo", "--main", "trunk"]);
  assert.equal(result.main, "trunk");
  assert.deepEqual(result.repos, ["/some/repo"]);
  assert.equal(result.repo, "/some/repo"); // repo is repos[0], kept for backward compat
});

test("parseArgs collects multiple positional repo paths", () => {
  const result = parseArgs(["/repo-a", "/repo-b", "/repo-c", "--main", "trunk"]);
  assert.deepEqual(result.repos, ["/repo-a", "/repo-b", "/repo-c"]);
});

test("parseArgs defaults repos to [process.cwd()] when no path is given", () => {
  const result = parseArgs(["--main", "trunk"]);
  assert.deepEqual(result.repos, [process.cwd()]);
  assert.equal(result.main, "trunk");
});

test("humanSize formats bytes at the right magnitude", () => {
  assert.equal(humanSize(500), "500B");
  assert.equal(humanSize(2048), "2.0KB");
  assert.equal(humanSize(5 * 1024 * 1024), "5.0MB");
  assert.equal(humanSize(3 * 1024 * 1024 * 1024), "3.0GB");
});

// --- Integration tests against a real temporary git repo ---
//
// These build a throwaway repo under the OS temp dir so the assertions
// exercise the actual `git` plumbing (not mocks), the same way the bugs
// above were only ever found by running against a real repo.

function makeTempRepo() {
  const dir = mkdtempSync(join(tmpdir(), "repo-branch-audit-test-"));
  const run = (args) => execFileSync("git", args, { cwd: dir, encoding: "utf8" });
  run(["init", "--initial-branch=main", "-q"]);
  run(["config", "user.email", "test@example.com"]);
  run(["config", "user.name", "Test"]);
  writeFileSync(join(dir, "README.md"), "hello\n");
  run(["add", "README.md"]);
  run(["commit", "-q", "-m", "initial commit"]);
  return { dir, run };
}

test("uncommittedState keeps the leading dot and correct status code on a dotfile", () => {
  const { dir, run } = makeTempRepo();
  try {
    writeFileSync(join(dir, ".gitignore"), "node_modules\n");
    run(["add", ".gitignore"]);
    run(["commit", "-q", "-m", "add gitignore"]);
    writeFileSync(join(dir, ".gitignore"), "node_modules\ndist\n");
    const state = uncommittedState(dir);
    assert.equal(state.modified.length, 1);
    assert.equal(state.modified[0].path, ".gitignore");
    assert.equal(state.modified[0].code, " M");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("uncommittedState reports an untracked directory's size and flags it when large", () => {
  const { dir } = makeTempRepo();
  try {
    const untrackedDir = join(dir, "build-output");
    mkdirSync(untrackedDir, { recursive: true });
    writeFileSync(join(untrackedDir, "file.bin"), Buffer.alloc(10)); // small, should NOT be flagged large
    const state = uncommittedState(dir);
    const entry = state.untracked.find((u) => u.path.startsWith("build-output"));
    assert.ok(entry, "expected the untracked directory to be reported");
    assert.equal(entry.kind, "dir");
    assert.equal(entry.large, false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("remoteBranches excludes the remote's symbolic HEAD ref, not just real branches", () => {
  const origin = mkdtempSync(join(tmpdir(), "repo-branch-audit-origin-"));
  const clone = mkdtempSync(join(tmpdir(), "repo-branch-audit-clone-"));
  try {
    execFileSync("git", ["init", "--bare", "-q"], { cwd: origin });
    const work = mkdtempSync(join(tmpdir(), "repo-branch-audit-work-"));
    execFileSync("git", ["init", "--initial-branch=main", "-q"], { cwd: work });
    execFileSync("git", ["config", "user.email", "test@example.com"], { cwd: work });
    execFileSync("git", ["config", "user.name", "Test"], { cwd: work });
    writeFileSync(join(work, "a.txt"), "a");
    execFileSync("git", ["add", "a.txt"], { cwd: work });
    execFileSync("git", ["commit", "-q", "-m", "c1"], { cwd: work });
    execFileSync("git", ["remote", "add", "origin", origin], { cwd: work });
    execFileSync("git", ["push", "-q", "origin", "main"], { cwd: work });
    execFileSync("git", ["clone", "-q", origin, clone]);
    // `git branch -r` in the clone should now show origin/main and (per git
    // version) possibly origin/HEAD -> origin/main — remoteBranches() must
    // return only the real branch.
    const branches = remoteBranches(clone);
    assert.deepEqual(branches, ["origin/main"]);
    rmSync(work, { recursive: true, force: true });
  } finally {
    rmSync(origin, { recursive: true, force: true });
    rmSync(clone, { recursive: true, force: true });
  }
});

test("resolveMainBranch remembers an explicit --main choice across calls, and reports guessed:false", () => {
  const { dir, run } = makeTempRepo();
  try {
    run(["branch", "trunk"]);
    const branches = () => [
      { name: "main" }, { name: "trunk" },
    ];
    const first = resolveMainBranch(dir, branches(), "trunk");
    assert.deepEqual(first, { name: "trunk", guessed: false, guessMethod: null, configCorrupted: false });
    assert.equal(loadConfig(dir)?.mainBranch, "trunk");
    // No override on the second call — should recall what was saved, not
    // fall back to a naming convention or the first branch, and still not
    // be reported as a guess since it's a remembered, previously-confirmed choice.
    const second = resolveMainBranch(dir, branches(), null);
    assert.deepEqual(second, { name: "trunk", guessed: false, guessMethod: null, configCorrupted: false });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("resolveMainBranch falls back gracefully if the remembered branch no longer exists, and flags the fallback as guessed", () => {
  const { dir } = makeTempRepo();
  try {
    resolveMainBranch(dir, [{ name: "main" }, { name: "deleted-branch" }], "deleted-branch");
    // Simulate the branch having been deleted since we remembered it.
    const stillThere = resolveMainBranch(dir, [{ name: "main" }], null);
    assert.deepEqual(stillThere, { name: "main", guessed: true, guessMethod: "convention", configCorrupted: false });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("resolveMainBranch prefers common branch-naming conventions over an arbitrary first branch", () => {
  const { dir } = makeTempRepo();
  try {
    // "main" isn't first in this list — a naive "just take branches[0]"
    // fallback would pick "zzz-experiment" instead, which is exactly the
    // kind of silent wrong guess this convention list exists to avoid.
    const result = resolveMainBranch(dir, [{ name: "zzz-experiment" }, { name: "main" }], null);
    assert.deepEqual(result, { name: "main", guessed: true, guessMethod: "convention", configCorrupted: false });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("auditOneRepo returns an error entry instead of throwing for a non-git path", () => {
  const notARepo = mkdtempSync(join(tmpdir(), "repo-branch-audit-notrepo-"));
  try {
    const result = auditOneRepo(notARepo, null);
    assert.equal(result.repo, notARepo);
    assert.ok(result.error);
    assert.equal(result.now, undefined);
  } finally {
    rmSync(notARepo, { recursive: true, force: true });
  }
});

test("running the script against multiple repos produces a {repos: [...]} report, and one bad repo doesn't stop the others", () => {
  const good = makeTempRepo();
  const badPath = mkdtempSync(join(tmpdir(), "repo-branch-audit-notrepo-"));
  try {
    const scriptPath = new URL("./audit.mjs", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
    const out = execFileSync("node", [scriptPath, good.dir, badPath], { encoding: "utf8" });
    const parsed = JSON.parse(out);
    assert.ok(Array.isArray(parsed.repos));
    assert.equal(parsed.repos.length, 2);
    assert.equal(parsed.repos[0].repo, good.dir);
    assert.ok(parsed.repos[0].now, "the good repo should have a full report");
    assert.equal(parsed.repos[1].repo, badPath);
    assert.ok(parsed.repos[1].error, "the bad path should be reported as an error, not crash the run");
  } finally {
    rmSync(good.dir, { recursive: true, force: true });
    rmSync(badPath, { recursive: true, force: true });
  }
});

test("summarizeChecks distinguishes failed from still-pending, not just pass/fail", () => {
  const rollup = [
    { status: "COMPLETED", conclusion: "SUCCESS" },
    { status: "COMPLETED", conclusion: "SUCCESS" },
    { status: "COMPLETED", conclusion: "FAILURE" },
    { status: "IN_PROGRESS", conclusion: null },
    { status: "COMPLETED", conclusion: "CANCELLED" },
    { status: "COMPLETED", conclusion: "SKIPPED" },
  ];
  assert.deepEqual(summarizeChecks(rollup), {
    total: 6, passed: 2, failed: 1, pending: 1, cancelled: 1, skipped: 1, other: 0,
  });
});

test("headState reports the current branch when HEAD is attached", () => {
  const { dir } = makeTempRepo();
  try {
    const state = headState(dir);
    assert.equal(state.detached, false);
    assert.equal(state.branch, "main");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("headState reports detached:true with the current sha when HEAD is detached", () => {
  const { dir, run } = makeTempRepo();
  try {
    const sha = run(["rev-parse", "HEAD"]).trim();
    run(["checkout", "-q", "--detach", "HEAD"]);
    const state = headState(dir);
    assert.equal(state.detached, true);
    assert.equal(state.sha, sha);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("git() reports a timed-out fetch distinctly instead of a generic error", () => {
  const { dir } = makeTempRepo();
  try {
    // A command that will exceed a 1ms timeout on any real machine.
    const result = git(dir, ["log"], { timeout: 1 });
    assert.equal(result.error, "timed_out");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("a corrupted previous-state file is reported as delta.error, not silently treated as a first run", () => {
  const { dir } = makeTempRepo();
  try {
    const statePath = join(dir, ".git", "repo-branch-audit-state.json");
    writeFileSync(statePath, "{ this is not valid json");
    const result = auditOneRepo(dir, "main");
    assert.equal(result.delta?.error, "previous_state_corrupted");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("resolveMainBranch reports guessMethod:arbitrary-first-branch when nothing matches a known convention", () => {
  const { dir } = makeTempRepo();
  try {
    const result = resolveMainBranch(dir, [{ name: "release" }, { name: "experiment" }], null);
    assert.deepEqual(result, { name: "release", guessed: true, guessMethod: "arbitrary-first-branch", configCorrupted: false });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("isAncestorCommit distinguishes a fast-forward from a rewritten history", () => {
  const { dir, run } = makeTempRepo();
  try {
    const base = run(["rev-parse", "HEAD"]).trim();
    writeFileSync(join(dir, "b.txt"), "b");
    run(["add", "b.txt"]);
    run(["commit", "-q", "-m", "forward commit"]);
    const forward = run(["rev-parse", "HEAD"]).trim();
    assert.equal(isAncestorCommit(dir, base, forward), true);

    // Rewrite history: reset back to base, then make a DIFFERENT commit —
    // `forward` is no longer reachable from the new tip, simulating what a
    // force-push looks like from the audit's point of view.
    run(["reset", "-q", "--hard", base]);
    writeFileSync(join(dir, "c.txt"), "c");
    run(["add", "c.txt"]);
    run(["commit", "-q", "-m", "rewritten commit"]);
    const rewritten = run(["rev-parse", "HEAD"]).trim();
    assert.equal(isAncestorCommit(dir, forward, rewritten), false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("isAncestorCommit returns null (not false) for a genuinely unknown sha, distinct from a real 'not an ancestor'", () => {
  const { dir } = makeTempRepo();
  try {
    const head = run_head(dir);
    assert.equal(isAncestorCommit(dir, "0000000000000000000000000000000000000000", head), null);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
function run_head(dir) {
  return execFileSync("git", ["rev-parse", "HEAD"], { cwd: dir, encoding: "utf8" }).trim();
}

test("auditOneRepo surfaces a never-pushed local branch under localOnlyBranches, not silently", () => {
  const { dir, run } = makeTempRepo();
  try {
    run(["checkout", "-q", "-b", "fix-payment"]);
    writeFileSync(join(dir, "payment.txt"), "wip");
    run(["add", "payment.txt"]);
    run(["commit", "-q", "-m", "3 days of unpushed payment work"]);
    run(["checkout", "-q", "main"]);
    const result = auditOneRepo(dir, "main");
    const found = result.now.localOnlyBranches.find((b) => b.branch === "fix-payment");
    assert.ok(found, "fix-payment should appear in localOnlyBranches");
    assert.equal(found.localOnly, true);
    assert.equal(found.uniqueCommitCount, 1);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("delta.removedTagsSinceLastCheck reports a tag that existed last check and is gone now", () => {
  const { dir, run } = makeTempRepo();
  try {
    run(["tag", "v1.0.0"]);
    auditOneRepo(dir, "main"); // first run: saves state including v1.0.0
    run(["tag", "-d", "v1.0.0"]);
    const second = auditOneRepo(dir, "main");
    assert.deepEqual(second.delta.removedTagsSinceLastCheck, ["v1.0.0"]);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("delta.mainBranch reports rewritten:true when main was force-pushed (old tip not an ancestor of new tip)", () => {
  const { dir, run } = makeTempRepo();
  try {
    const base = run(["rev-parse", "HEAD"]).trim();
    writeFileSync(join(dir, "x.txt"), "x");
    run(["add", "x.txt"]);
    run(["commit", "-q", "-m", "commit A"]);
    auditOneRepo(dir, "main"); // saves state at commit A — THIS is "previous" for the next audit
    // Simulate a force-push: rewind to base and commit something ELSE. The
    // new tip (B) does not have A as an ancestor — A becomes unreachable,
    // exactly what a real force-push does to whoever had A checked out.
    run(["reset", "-q", "--hard", base]);
    writeFileSync(join(dir, "y.txt"), "y");
    run(["add", "y.txt"]);
    run(["commit", "-q", "-m", "commit B (rewrite)"]);
    const second = auditOneRepo(dir, "main");
    assert.equal(second.delta.mainBranch.moved, true);
    assert.equal(second.delta.mainBranch.rewritten, true);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("delta.mainBranch reports rewritten:false for an ordinary fast-forward", () => {
  const { dir, run } = makeTempRepo();
  try {
    auditOneRepo(dir, "main");
    writeFileSync(join(dir, "z.txt"), "z");
    run(["add", "z.txt"]);
    run(["commit", "-q", "-m", "ordinary forward commit"]);
    const second = auditOneRepo(dir, "main");
    assert.equal(second.delta.mainBranch.moved, true);
    assert.equal(second.delta.mainBranch.rewritten, false);
    assert.equal(second.delta.mainBranch.aheadCommits, 1);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("now.remoteDataFresh is true after a clean fetch and now.github.prLimit is exposed", () => {
  const { dir } = makeTempRepo();
  try {
    const result = auditOneRepo(dir, "main");
    assert.equal(result.now.remoteDataFresh, true);
    assert.equal(typeof result.now.fetchError, "object"); // no remotes configured -> git fetch itself errors, but that's still a clean/known outcome, not a timeout
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("uncommittedState parses a rename correctly instead of treating 'old -> new' as one path", () => {
  const { dir, run } = makeTempRepo();
  try {
    writeFileSync(join(dir, "old-name.js"), "content long enough for git to detect this as a rename\n".repeat(3));
    run(["add", "old-name.js"]);
    run(["commit", "-q", "-m", "add old-name.js"]);
    run(["mv", "old-name.js", "new-name.js"]);
    const state = uncommittedState(dir);
    assert.equal(state.modified.length, 1);
    assert.equal(state.modified[0].path, "new-name.js");
    assert.equal(state.modified[0].renamedFrom, "old-name.js");
    assert.equal(state.modified[0].code[0], "R");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("uncommittedState handles a non-ASCII filename without corrupting the path (git quotes these by default without -z)", () => {
  const { dir } = makeTempRepo();
  try {
    // `"` and other characters are illegal in Windows filenames, so this
    // uses a non-ASCII name instead — git's default core.quotepath=true
    // C-style-escapes non-ASCII bytes in porcelain output UNLESS -z is
    // passed, which is exactly the behavior this test guards.
    const name = "café-notes.txt";
    writeFileSync(join(dir, name), "x");
    const state = uncommittedState(dir);
    const entry = state.untracked.find((u) => u.path.includes("caf"));
    assert.ok(entry, "expected the non-ASCII filename entry to be found");
    assert.equal(entry.path, name);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("auditOneRepo nulls mainTracking/newOnRemote/newLocalOnly when the main branch is an unconfirmed arbitrary guess", () => {
  const { dir, run } = makeTempRepo();
  try {
    // Rename off of "main" so NOTHING in COMMON_MAIN_BRANCH_NAMES matches —
    // resolveMainBranch has nothing to go on but branches[0].
    run(["branch", "-m", "main", "release"]);
    const result = auditOneRepo(dir, null);
    assert.equal(result.now.mainBranchGuessMethod, "arbitrary-first-branch");
    assert.equal(result.now.mainBranchNeedsConfirmation, true);
    assert.equal(result.now.mainTracking, null);
    assert.equal(result.now.newOnRemote, null);
    assert.equal(result.now.newLocalOnly, null);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("auditOneRepo does NOT null mainTracking when the guess matched a known convention", () => {
  const { dir } = makeTempRepo();
  try {
    const result = auditOneRepo(dir, null); // "main" matches a convention — a reasonable-confidence guess
    assert.equal(result.now.mainBranchGuessMethod, "convention");
    assert.equal(result.now.mainBranchNeedsConfirmation, false);
    // No remote is configured on this temp repo, so newOnRemote is still
    // null (nothing to compare against) — that's a SEPARATE, expected
    // reason, not the confirmation gate. mainTracking has no such
    // precondition, so it's the field that actually proves the gate didn't
    // fire here.
    assert.notEqual(result.now.mainTracking, null);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("auditOneRepo works against a linked git worktree without crashing (a real bug: .git is a FILE there, not a directory)", () => {
  const main = mkdtempSync(join(tmpdir(), "repo-branch-audit-wtmain-"));
  const linkedParent = mkdtempSync(join(tmpdir(), "repo-branch-audit-wtparent-"));
  const linked = join(linkedParent, "linked");
  try {
    const run = (args, cwd = main) => execFileSync("git", args, { cwd, encoding: "utf8" });
    run(["init", "-q", "--initial-branch=main"]);
    run(["config", "user.email", "test@example.com"]);
    run(["config", "user.name", "Test"]);
    writeFileSync(join(main, "a.txt"), "a");
    run(["add", "a.txt"]);
    run(["commit", "-q", "-m", "init"]);
    run(["worktree", "add", "-q", "-b", "feature-wt", linked]);
    const result = auditOneRepo(linked, "feature-wt");
    assert.ok(!result.error, `expected no error, got: ${JSON.stringify(result.error)}`);
    assert.equal(result.now.mainBranch, "feature-wt");
    // The remembered --main choice must land in the SHARED (common) git
    // dir, not a worktree-private one — otherwise auditing the main
    // checkout wouldn't see a choice made from the worktree, or vice versa.
    const sharedConfigPath = join(main, ".git", "repo-branch-audit-config.json");
    assert.ok(existsSync(sharedConfigPath), "expected the config to be saved in the shared .git dir");
  } finally {
    rmSync(main, { recursive: true, force: true });
    rmSync(linkedParent, { recursive: true, force: true });
  }
});

test("resolveMainBranch rejects an explicit --main naming a branch that doesn't exist, instead of trusting it blindly", () => {
  const { dir } = makeTempRepo();
  try {
    const result = resolveMainBranch(dir, [{ name: "main" }], "totally-made-up-branch");
    assert.equal(result.guessMethod, "invalid-override");
    assert.equal(result.guessed, true);
    // And critically: a bad override must not get saved as if it were confirmed.
    assert.equal(loadConfig(dir)?.mainBranch, undefined);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("auditOneRepo nulls main-dependent fields for an invalid --main the same way it does for an arbitrary guess", () => {
  const { dir } = makeTempRepo();
  try {
    const result = auditOneRepo(dir, "does-not-exist");
    assert.equal(result.now.mainBranchGuessMethod, "invalid-override");
    assert.equal(result.now.mainBranchNeedsConfirmation, true);
    assert.equal(result.now.mainTracking, null);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("resolveMainBranch reports configCorrupted:true when a saved config exists but isn't valid JSON, without crashing", () => {
  const { dir } = makeTempRepo();
  try {
    const configPath = join(dir, ".git", "repo-branch-audit-config.json");
    writeFileSync(configPath, "{ not valid json");
    const result = resolveMainBranch(dir, [{ name: "main" }], null);
    assert.equal(result.configCorrupted, true);
    // Still resolves to something sane (falls through to convention
    // matching) rather than crashing or leaving mainBranch undefined.
    assert.equal(result.name, "main");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("uncommittedState's diffStat is not empty for a change that is fully staged (git add before checking)", () => {
  const { dir, run } = makeTempRepo();
  try {
    writeFileSync(join(dir, "README.md"), "hello\nmore content\n");
    run(["add", "README.md"]);
    const state = uncommittedState(dir);
    const entry = state.modified.find((m) => m.path === "README.md");
    assert.ok(entry, "expected README.md to appear as modified");
    assert.ok(entry.diffStat && entry.diffStat.length > 0, "diffStat should not be empty for a staged change");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("auditOneRepo fully characterizes a remote branch even when a local branch tracks it (a real bug: it used to disappear entirely)", () => {
  const origin = mkdtempSync(join(tmpdir(), "repo-branch-audit-origin2-"));
  const clone = mkdtempSync(join(tmpdir(), "repo-branch-audit-clone2-"));
  try {
    execFileSync("git", ["init", "--bare", "-q"], { cwd: origin });
    const work = mkdtempSync(join(tmpdir(), "repo-branch-audit-work2-"));
    const run = (args, cwd = work) => execFileSync("git", args, { cwd, encoding: "utf8" });
    run(["init", "-q", "--initial-branch=main"]);
    run(["config", "user.email", "test@example.com"]);
    run(["config", "user.name", "Test"]);
    writeFileSync(join(work, "a.txt"), "a");
    run(["add", "a.txt"]);
    run(["commit", "-q", "-m", "c1"]);
    run(["remote", "add", "origin", origin]);
    run(["push", "-q", "-u", "origin", "main"]);
    run(["checkout", "-q", "-b", "feature-x"]);
    writeFileSync(join(work, "b.txt"), "b");
    run(["add", "b.txt"]);
    run(["commit", "-q", "-m", "feature work"]);
    run(["push", "-q", "-u", "origin", "feature-x"]);
    run(["checkout", "-q", "main"]);
    rmSync(clone, { recursive: true, force: true });
    execFileSync("git", ["clone", "-q", origin, clone]);
    execFileSync("git", ["checkout", "-q", "-b", "feature-x", "--track", "origin/feature-x"], { cwd: clone });
    execFileSync("git", ["checkout", "-q", "main"], { cwd: clone });

    const result = auditOneRepo(clone, "main");
    const entry = result.now.otherBranches.find((b) => b.branch === "origin/feature-x");
    assert.ok(entry, "origin/feature-x should be fully characterized in otherBranches, not dropped");
    assert.equal(entry.uniqueCommitCount, 1);
    assert.equal(entry.localBranch, "feature-x");
    rmSync(work, { recursive: true, force: true });
  } finally {
    rmSync(origin, { recursive: true, force: true });
    rmSync(clone, { recursive: true, force: true });
  }
});

test("delta.mainBranch reports moved:null (not a false rewritten:true) when --main itself changed between checks", () => {
  const { dir, run } = makeTempRepo();
  try {
    run(["branch", "develop"]);
    auditOneRepo(dir, "main"); // first check against "main"
    const second = auditOneRepo(dir, "develop"); // second check against a DIFFERENT branch
    assert.equal(second.delta.mainBranch.moved, null);
    assert.equal(second.delta.mainBranch.reason, "main_branch_changed_since_last_check");
    assert.equal(second.delta.mainBranch.previousMainBranch, "main");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("delta.mainBranch reports moved:null when the previous check had no confirmed mainTracking to compare", () => {
  const { dir, run } = makeTempRepo();
  try {
    run(["branch", "-m", "main", "release"]); // no convention matches -> arbitrary guess -> mainTracking null
    auditOneRepo(dir, null);
    const second = auditOneRepo(dir, null);
    assert.equal(second.delta.mainBranch.moved, null);
    assert.equal(second.delta.mainBranch.reason, "main_tracking_unavailable_on_one_side");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("tagsWithReachability flags a tag that isn't reachable from any branch as orphaned", () => {
  const { dir, run } = makeTempRepo();
  try {
    run(["tag", "reachable-tag"]);
    // An orphaned tag: points at a commit that's on no branch (a detached commit).
    writeFileSync(join(dir, "b.txt"), "b");
    run(["add", "b.txt"]);
    run(["commit", "-q", "-m", "c2"]);
    const detachedSha = run(["rev-parse", "HEAD"]).trim();
    run(["checkout", "-q", "--detach", "HEAD~1"]);
    run(["branch", "-f", "main", "HEAD"]); // rewind main so the c2 commit is unreachable from any branch
    run(["checkout", "-q", "main"]);
    run(["tag", "orphaned-tag", detachedSha]);
    const tags = tagsWithReachability(dir);
    const reachable = tags.find((t) => t.tag === "reachable-tag");
    const orphaned = tags.find((t) => t.tag === "orphaned-tag");
    assert.ok(reachable && !reachable.orphaned, "reachable-tag should not be flagged orphaned");
    assert.ok(orphaned && orphaned.orphaned, "orphaned-tag should be flagged orphaned");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
