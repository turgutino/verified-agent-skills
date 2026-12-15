#!/usr/bin/env node
"use strict";

// Deterministic data-collection for the repo-branch-audit skill. Doing the
// git plumbing here (instead of Claude issuing a dozen ad-hoc bash commands
// per run) makes the output consistent run-to-run and lets us persist a
// small "what did the repo look like last time" snapshot, so the report can
// show a real delta instead of restating the same static facts every time.
//
// Usage: node audit.mjs <repo-path> [<repo-path> ...] [--main <branch-name>]
//
// One repo path -> prints { "now": {...}, "delta": {...} }.
// Multiple repo paths -> prints { "repos": [ { repo, now, delta }, ... ] },
// one entry per path, in the order given; a repo that fails to audit (e.g.
// not a git repo) gets { repo, error } instead of { repo, now, delta } and
// does not stop the others from running.
//
// --main sets and REMEMBERS which branch is "the real one" for whichever
// repo(s) are being audited (saved per-repo, see resolveMainBranch) — pass
// it once, omit it on later runs against the same repo.
//
// The "now" snapshot is stored at <repo>/.git/repo-branch-audit-state.json,
// and the remembered --main choice at <repo>/.git/repo-branch-audit-config.json
// — both inside .git/ so neither is ever accidentally tracked or pushed,
// and both travel with the clone (not the skill install).

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync, statSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const SECURITY_KEYWORDS = /auth|licens|credential|secur|payment|token|password|keychain|secret/i;
// A record separator for parsing multi-field `git log`/`for-each-ref` output.
// Built via String.fromCharCode instead of a literal escape so the source
// file never needs to carry a raw control byte (which is fragile to edit
// and easy to corrupt by accident) — U+0001 essentially never appears in a
// real commit subject/author/date, so it is safe as a delimiter.
const REC_SEP = String.fromCharCode(1);
const LARGE_DIR_BYTES = 50 * 1024 * 1024; // 50MB — matches SKILL.md Step 3 threshold
const GH_TIMEOUT_MS = 8000; // one slow/hung `gh` call must never stall the whole audit
const GH_PR_LIMIT = 5; // `mainBranchPRs`/`prs` are the 5 most recent PRs for that head branch, not
                        // "all PRs" — exposed as now.github.prLimit so a reader never mistakes a
                        // short list for the complete history.
const FETCH_TIMEOUT_MS = 25000; // git fetch is the one git() call that touches the network — everything
                                 // else (log, branch, status) is local and effectively instant, so only
                                 // this needs a generous-but-bounded timeout. Without it, a hung remote
                                 // could freeze the whole audit (and whatever agent turn is waiting on it)
                                 // indefinitely — a real reliability bug found by manual review, not
                                 // something worth risking for the rare case a legitimate fetch takes
                                 // longer than 25s (which itself usually means the network is bad enough
                                 // that "continue with local state" is the right call anyway).

// GitHub PR/CI enrichment is optional and best-effort by design: `gh` may be
// missing, unauthenticated, expired, rate-limited, or just slow on a bad
// connection. None of those are audit failures — the git-level picture this
// script already produces is still complete and correct on its own. Every
// gh* call below is wrapped so a problem here degrades to "no PR data" with
// a reason, never an exception that kills the run.
function ghAvailability() {
  try {
    execFileSync("gh", ["--version"], { encoding: "utf8", timeout: GH_TIMEOUT_MS });
  } catch {
    return { available: false, authenticated: false, reason: "gh_not_installed" };
  }
  try {
    execFileSync("gh", ["auth", "status"], { encoding: "utf8", timeout: GH_TIMEOUT_MS, stdio: ["ignore", "pipe", "pipe"] });
  } catch (error) {
    // Covers "never logged in" and "token expired/revoked" alike — gh auth
    // status exits non-zero for both, which is exactly the "not usable right
    // now" signal we want, without needing to distinguish the reason.
    return { available: true, authenticated: false, reason: "gh_not_authenticated" };
  }
  return { available: true, authenticated: true, reason: null };
}

// "1 failing check" and "1 pending check" call for completely different
// reactions (report a real problem vs. just wait), and both look identical
// as a single `failing` count would show them. GitHub's rollup gives each
// check a `status` (QUEUED/IN_PROGRESS/COMPLETED) and, once completed, a
// `conclusion` (SUCCESS/FAILURE/CANCELLED/SKIPPED/NEUTRAL/...) — bucket by
// both so "still running" and "actually failed" never collapse together.
function summarizeChecks(rollup) {
  const counts = { total: rollup.length, passed: 0, failed: 0, pending: 0, cancelled: 0, skipped: 0, other: 0 };
  for (const check of rollup) {
    if (check.status && check.status !== "COMPLETED") { counts.pending += 1; continue; }
    switch (check.conclusion) {
      case "SUCCESS": counts.passed += 1; break;
      case "FAILURE": case "TIMED_OUT": case "STARTUP_FAILURE": case "ACTION_REQUIRED": counts.failed += 1; break;
      case "CANCELLED": counts.cancelled += 1; break;
      case "SKIPPED": counts.skipped += 1; break;
      case null: case undefined: counts.pending += 1; break;
      default: counts.other += 1;
    }
  }
  return counts;
}

function prInfoForBranch(repo, headBranch) {
  try {
    const raw = execFileSync("gh", [
      "pr", "list", "--head", headBranch, "--state", "all",
      "--json", "number,state,isDraft,url,reviewDecision,statusCheckRollup,updatedAt",
      "--limit", String(GH_PR_LIMIT),
    ], { cwd: repo, encoding: "utf8", timeout: GH_TIMEOUT_MS });
    const prs = JSON.parse(raw);
    return prs.map((pr) => ({
      number: pr.number, state: pr.state, isDraft: pr.isDraft, url: pr.url,
      reviewDecision: pr.reviewDecision ?? null, updatedAt: pr.updatedAt,
      checks: Array.isArray(pr.statusCheckRollup) ? summarizeChecks(pr.statusCheckRollup) : null,
    }));
  } catch {
    return { error: "gh_pr_lookup_failed" };
  }
}

function parseArgs(argv) {
  // `repos` (plural) always holds the full list, even for the common single-
  // repo case — callers that only care about one repo use repos[0]. `repo`
  // (singular) is kept as an alias to repos[0] so existing callers/tests
  // that read `.repo` don't need to change.
  const args = { repos: [], main: null };
  const rest = [];
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === "--main") { args.main = argv[++i]; continue; }
    rest.push(argv[i]);
  }
  args.repos = rest.length ? rest : [process.cwd()];
  args.repo = args.repos[0];
  return args;
}

// Deliberately does NOT trim() the raw output: git porcelain output (status,
// log with a custom format) is line-oriented and its FIRST line commonly
// starts with a meaningful leading space (e.g. " M path" for an unstaged
// modification). A blanket .trim() on the whole multi-line blob strips that
// leading space only off line one, silently shifting every column in that
// one line by a character (a real bug this had: ".gitignore" became
// "gitignore" and its status code came out wrong). Callers that want a
// single trimmed value (a SHA, a count) trim explicitly at the call site.
function git(repo, args, { timeout } = {}) {
  try {
    const options = { cwd: repo, encoding: "utf8", maxBuffer: 32 * 1024 * 1024 };
    if (timeout) options.timeout = timeout;
    return execFileSync("git", args, options);
  } catch (error) {
    // execFileSync signals a `timeout` kill differently per platform: POSIX
    // sets error.killed (with a SIGTERM/SIGKILL signal), Windows instead
    // surfaces error.code === "ETIMEDOUT" (error.killed stays falsy there).
    // Check both so a network-hang timeout is never mistaken for git itself
    // rejecting the command.
    if (error.killed || error.code === "ETIMEDOUT") {
      return { error: "timed_out", stderr: error.stderr?.toString?.() ?? "" };
    }
    return { error: error.message, stderr: error.stderr?.toString?.() ?? "" };
  }
}

function gitLines(repo, args) {
  const out = git(repo, args);
  if (typeof out !== "string") return [];
  const lines = out.split("\n");
  if (lines[lines.length - 1] === "") lines.pop(); // drop the trailing blank from the final newline only
  return lines;
}

// In a normal clone, `<repo>/.git` is a directory and a naive join(repo,
// ".git", ...) works. In a LINKED WORKTREE (`git worktree add`), `.git` is
// instead a FILE containing "gitdir: <path-to-the-real-admin-dir>" — trying
// to write a file "inside" that path (treating it as a directory) throws
// ENOENT/ENOTDIR and crashes the whole run. `git rev-parse --git-dir` /
// `--git-common-dir` resolve correctly in every case (normal repo, linked
// worktree, bare repo) without needing to know which kind of repo this is.
// --git-dir: the PER-WORKTREE admin dir (state.json goes here — the
//   "what does this worktree currently look like" snapshot is naturally
//   per-worktree, since different worktrees can have different branches
//   checked out).
// --git-common-dir: the SHARED main repo dir (config.json goes here — which
//   branch counts as "main" is a property of the repository, the same
//   answer regardless of which worktree asks).
function gitDirPath(repo, { common = false } = {}) {
  const raw = git(repo, ["rev-parse", common ? "--git-common-dir" : "--git-dir"]);
  if (typeof raw !== "string") return null;
  return resolve(repo, raw.trim());
}

// Best-effort directory size. Prefers the native `du` (fast, genuinely
// recursive, available on macOS/Linux and inside Git Bash on Windows) and
// falls back to a JS directory walk when `du` isn't on PATH at all (e.g. a
// plain Windows cmd/PowerShell invocation with no Git Bash in PATH). The JS
// fallback caps how many directories it will descend into so a pathological
// tree (millions of nested folders) can't hang the audit — but that cap
// means its result can be a real UNDERCOUNT on a huge tree, not just slow.
// Returns { bytes, truncated } rather than a bare number so a caller (and,
// ultimately, the report) can tell "this is the true size" apart from
// "this is a lower bound, the real number is at least this big."
const DIR_WALK_LIMIT = 20000;

function dirSizeBytes(path) {
  try {
    const du = execFileSync("du", ["-sb", path], { encoding: "utf8" }).trim();
    const bytes = Number(du.split(/\s+/)[0]);
    if (Number.isFinite(bytes)) return { bytes, truncated: false };
  } catch { /* fall through to JS walk */ }
  let total = 0;
  const stack = [path];
  let visited = 0;
  while (stack.length && visited < DIR_WALK_LIMIT) {
    const current = stack.pop();
    visited += 1;
    let entries;
    try { entries = readdirSync(current, { withFileTypes: true }); } catch { continue; }
    for (const entry of entries) {
      const full = join(current, entry.name);
      if (entry.isDirectory()) { stack.push(full); continue; }
      try { total += statSync(full).size; } catch { /* skip unreadable */ }
    }
  }
  // Truncated only if the cap was actually hit with more work left queued —
  // finishing the walk naturally (stack empties before the cap) is a real,
  // complete count even though it went through the JS path.
  return { bytes: total, truncated: stack.length > 0 };
}

function humanSize(bytes) {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)}GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)}MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)}KB`;
  return `${bytes}B`;
}

const MAX_SECURITY_CANDIDATE_BODIES = 8; // cap how many full commit bodies commitList() pulls per call —
                                          // a range with many keyword-matching commits would otherwise
                                          // dump many full bodies into the report, bloating context for
                                          // marginal benefit. Commits past the cap still get
                                          // securityCandidate: true (nothing is hidden), just without the
                                          // expensive fullBody fetch.

function commitList(repo, range, { withSecurityBodies = true } = {}) {
  const lines = gitLines(repo, ["log", "--format=%H" + REC_SEP + "%s" + REC_SEP + "%an" + REC_SEP + "%ai", range]);
  let bodiesFetched = 0;
  return lines.filter(Boolean).map((line) => {
    const [sha, subject, author, date] = line.split(REC_SEP);
    const entry = { sha, subject, author, date };
    // A keyword match on the subject is a cheap, deliberately over-eager
    // SIGNAL, not a verdict — "update payment docs" matches and isn't a
    // security change, "fix config" doesn't match and might be. The field
    // name says "candidate" for exactly that reason: it tells the reader
    // (see SKILL.md Step 2) to go read fullBody and judge, not treat every
    // match as confirmed security-relevant.
    if (withSecurityBodies && SECURITY_KEYWORDS.test(subject)) {
      entry.securityCandidate = true;
      if (bodiesFetched < MAX_SECURITY_CANDIDATE_BODIES) {
        bodiesFetched += 1;
        const body = git(repo, ["log", "-1", "--format=%B", sha]);
        entry.fullBody = typeof body === "string" ? body.trim() : body;
      }
    }
    return entry;
  });
}

// A detached HEAD (mid-rebase, a deliberate `git checkout <sha>`, or a CI
// checkout) means "the branch the user is actually on" and "the branch
// resolveMainBranch() reports" can be two different things — worth saying
// explicitly rather than only implying it through mainTracking.
function headState(repo) {
  const symbolic = git(repo, ["symbolic-ref", "-q", "--short", "HEAD"]);
  if (typeof symbolic === "string" && symbolic.trim()) {
    return { detached: false, branch: symbolic.trim() };
  }
  const sha = git(repo, ["rev-parse", "HEAD"]);
  return { detached: true, sha: typeof sha === "string" ? sha.trim() : null };
}

function localBranches(repo) {
  const lines = gitLines(repo, [
    "for-each-ref", "--format=%(refname:short)" + REC_SEP + "%(upstream:short)" + REC_SEP + "%(objectname)",
    "refs/heads/",
  ]);
  return lines.filter(Boolean).map((line) => {
    const [name, upstream, sha] = line.split(REC_SEP);
    if (!upstream) return { name, upstream: null, sha };
    const [ahead, behind] = gitLines(repo, [
      "rev-list", "--left-right", "--count", `${upstream}...${name}`,
    ])[0]?.split(/\s+/).map(Number) ?? [0, 0];
    // rev-list --left-right with upstream...name gives "behind ahead" order
    return { name, upstream, sha, behind: ahead, ahead: behind };
  });
}

function remoteBranches(repo) {
  // A remote's symbolic HEAD (refs/remotes/<remote>/HEAD) shortens to just
  // the bare remote name ("origin") with --format=%(refname:short) on some
  // git versions, instead of the "<remote>/HEAD -> <remote>/<branch>" form
  // `git branch -r` prints without --format. Either way it's not a real
  // branch, so drop anything without a "/" (a bare remote name) too.
  return gitLines(repo, ["branch", "-r", "--format=%(refname:short)"])
    .filter((name) => name && !name.includes(" -> ") && name.includes("/"));
}

// `git merge-base --is-ancestor A B` uses its EXIT CODE as the actual
// answer (0 = A is an ancestor of B, 1 = it is not — both are valid,
// successful outcomes of the check), not stdout. execFileSync throws on any
// non-zero exit, so a plain git() call can't tell "not an ancestor" apart
// from "git itself failed" (bad sha, corrupted object, etc.) — this wrapper
// checks the actual exit status instead of treating every non-zero exit as
// an error.
function isAncestorCommit(repo, ancestorSha, descendantSha) {
  try {
    execFileSync("git", ["merge-base", "--is-ancestor", ancestorSha, descendantSha], { cwd: repo, encoding: "utf8" });
    return true;
  } catch (error) {
    if (error.status === 1) return false;
    return null; // a genuine error (bad/unknown sha) — "can't tell", not "false"
  }
}

function characterizeOtherBranch(repo, branchRef, mainRef) {
  if (!mainRef) return null;
  const mergeBaseRaw = git(repo, ["merge-base", mainRef, branchRef]);
  const mergeBase = typeof mergeBaseRaw === "string" ? mergeBaseRaw.trim() : mergeBaseRaw;
  if (typeof mergeBase !== "string" || !mergeBase) return null;
  const uniqueCommits = Number(git(repo, ["rev-list", "--count", `${mergeBase}..${branchRef}`]));
  const mainAheadCount = Number(git(repo, ["rev-list", "--count", `${branchRef}..${mainRef}`]));
  const tipLine = git(repo, ["log", "-1", "--format=%H" + REC_SEP + "%an" + REC_SEP + "%ae" + REC_SEP + "%ai", branchRef]);
  const [tipSha, tipAuthor, tipEmail, tipDate] = typeof tipLine === "string" ? tipLine.trim().split(REC_SEP) : [];
  const containingTags = gitLines(repo, ["tag", "--contains", tipSha]).filter(Boolean);
  return {
    branch: branchRef, mergeBase, uniqueCommitCount: uniqueCommits,
    behindMain: mainAheadCount, tipSha, tipAuthor, tipEmail, tipDate, tagsAtTip: containingTags,
  };
}

function uncommittedState(repo) {
  // Deliberately -unormal (git's default), NOT -uall: -uall expands every
  // untracked directory into one line per file inside it, which for
  // something like a 250MB build-output directory means thousands of lines
  // and — worse — means the directory itself never appears as a path, so
  // the large-directory size check below would never trigger on exactly
  // the case it exists to catch. -unormal reports an untracked directory
  // as a single "path/" entry, which is what we want to size-check.
  //
  // -z, NOT plain newline-delimited output: without it, a rename is one
  // line shaped "R  old.js -> new.js" — naive `line.slice(3)` would then
  // treat "old.js -> new.js" as a single (wrong) path, and any filename
  // containing a quote or non-ASCII character gets C-style-quoted by git,
  // which slice-based parsing doesn't undo either. `-z` NUL-terminates
  // every record instead, turns off that quoting, and — specifically for
  // renames/copies — emits the record as TWO NUL-terminated fields (new
  // path, then old path) rather than one line with " -> " glued in the
  // middle. Parsing that shape correctly is the whole reason this function
  // walks records with a manual index instead of a simple .map().
  const raw = git(repo, ["status", "--porcelain=v1", "-unormal", "-z"]);
  const records = typeof raw === "string" ? raw.split("\0").filter((r) => r.length > 0) : [];
  const modified = [];
  const untracked = [];
  for (let i = 0; i < records.length; i += 1) {
    const record = records[i];
    const code = record.slice(0, 2);
    const path = record.slice(3);
    if (code === "??") { untracked.push(path); continue; }
    // A rename/copy status carries the OLD path as a second, separate
    // NUL-terminated record immediately after this one — consume it here
    // rather than letting the next loop iteration misinterpret it as its
    // own status line.
    let renamedFrom = null;
    if (code[0] === "R" || code[0] === "C") {
      i += 1;
      renamedFrom = records[i] ?? null;
    }
    // "diff --stat" alone only compares the working tree against the
    // INDEX — for a fully staged change (the common `git add`-then-check
    // case) that comparison is empty, silently reporting no diff for a
    // real change. "diff --stat HEAD" compares the working tree against
    // the last commit instead, which covers staged and unstaged changes
    // together — the combination that actually matches what `path`'s
    // status code (staged, unstaged, or both) is describing.
    const diffStat = git(repo, ["diff", "--stat", "HEAD", "--", path]);
    modified.push({
      path, code, ...(renamedFrom ? { renamedFrom } : {}),
      diffStat: typeof diffStat === "string" ? diffStat.trim() : diffStat,
    });
  }
  const untrackedReport = untracked.map((path) => {
    const full = join(repo, path.replace(/\/$/, ""));
    let isDir = false;
    try { isDir = statSync(full).isDirectory(); } catch { /* file that vanished mid-scan */ }
    if (!isDir) return { path, kind: "file" };
    const { bytes, truncated } = dirSizeBytes(full);
    return {
      path, kind: "dir", bytes, humanSize: humanSize(bytes), large: bytes > LARGE_DIR_BYTES,
      ...(truncated ? { sizeTruncated: true } : {}),
    };
  });
  return { modified, untracked: untrackedReport };
}

function tagsWithReachability(repo) {
  const tags = gitLines(repo, ["tag", "--sort=-creatordate"]);
  return tags.slice(0, 30).map((tag) => {
    // --all, not -r: a tag on a local-only branch that was never pushed is
    // still reachable, not orphaned. Checking only remote branches would
    // misflag exactly that case.
    const containingBranches = gitLines(repo, ["branch", "--all", "--contains", tag]).map((s) => s.trim()).filter(Boolean);
    return { tag, orphaned: containingBranches.length === 0, containingBranches };
  });
}

const CONFIG_FILENAME = "repo-branch-audit-config.json";

function configPath(repo) {
  const dir = gitDirPath(repo, { common: true }); // shared across worktrees — see gitDirPath's comment
  return dir ? join(dir, CONFIG_FILENAME) : null;
}

function loadConfig(repo) {
  const path = configPath(repo);
  if (!path || !existsSync(path)) return null;
  try { return JSON.parse(readFileSync(path, "utf8")); } catch { return null; }
}

// Distinguishes "no config file yet" (loadConfig() -> null, totally normal
// on a first run) from "there WAS a saved --main choice and it's
// unreadable" (also loadConfig() -> null, but silently re-guessing here is
// exactly the "config corruption regresses the branch choice without
// telling anyone" gap found in review — the user said --main once already;
// losing that silently is worse than losing an unset preference).
function isConfigCorrupted(repo) {
  const path = configPath(repo);
  if (!path || !existsSync(path)) return false;
  try {
    const parsed = JSON.parse(readFileSync(path, "utf8"));
    // Valid JSON but the wrong shape (e.g. {"mainBranch": 123}) is just as
    // untrustworthy as unparseable JSON — `remembered && branches.some(b =>
    // b.name === remembered)` downstream would already safely fail to
    // match a non-string value and fall through to a fresh guess, but that
    // silent fallback deserves the same "a previously-confirmed choice was
    // just lost" signal as outright corruption, not a quiet re-guess.
    if (parsed && "mainBranch" in parsed && typeof parsed.mainBranch !== "string") return true;
    return false;
  } catch { return true; }
}

function saveConfig(repo, config) {
  const path = configPath(repo);
  if (!path) return; // not a git repo (or `git rev-parse` failed) — nothing sane to write
  writeFileSync(path, JSON.stringify(config, null, 2));
}

// Resolving which branch is "the real one" the same way every run matters —
// guessing wrong silently changes what the whole audit is about. An
// explicit --main always wins and is remembered for next time (so the user
// only has to say it once per repo); otherwise fall back to a remembered
// choice, then to the "stellarflow" convention this skill was built for,
// then to whatever the first local branch happens to be.
// Checked in order — common conventions first, "stellarflow" last since
// that's this skill's own origin project, not a universal convention. This
// list is a last-resort tiebreaker for when nobody has said which branch is
// "the real one" yet, not a substitute for asking: `resolveMainBranch`
// reports `guessed: true` whenever it lands here (see SKILL.md Step 1 — a
// guessed choice should prompt Claude to confirm with the user on a repo's
// first audit, rather than silently proceeding).
const COMMON_MAIN_BRANCH_NAMES = ["main", "master", "trunk", "develop", "stellarflow"];

function resolveMainBranch(repo, branches, override) {
  // Checked once and attached to every return path: a corrupted config
  // file means a previously-confirmed --main choice was just silently lost
  // (see the block comment on isConfigCorrupted). That's worth surfacing
  // even when this call ends up with a fine answer some other way (e.g. an
  // override was passed this time) — the corruption happened regardless.
  const configCorrupted = isConfigCorrupted(repo);
  if (override) {
    // An override naming a branch that doesn't exist (typo, stale --main
    // from a script, whatever) must NOT be trusted as "confirmed" just
    // because it was explicit — passing --main doesn't make a nonexistent
    // branch real. Equally important: don't SAVE it to config either, or
    // every future run silently inherits the bad value and stops asking.
    if (!branches.some((b) => b.name === override)) {
      return { name: override, guessed: true, guessMethod: "invalid-override", configCorrupted };
    }
    saveConfig(repo, { ...loadConfig(repo), mainBranch: override });
    return { name: override, guessed: false, guessMethod: null, configCorrupted };
  }
  const remembered = loadConfig(repo)?.mainBranch;
  if (remembered && branches.some((b) => b.name === remembered)) {
    return { name: remembered, guessed: false, guessMethod: null, configCorrupted };
  }
  const conventional = COMMON_MAIN_BRANCH_NAMES.find((name) => branches.some((b) => b.name === name));
  // Two very different confidence levels hide behind guessed:true if not
  // distinguished: matching a real naming convention (main/master/...) is a
  // reasonable bet; falling all the way through to "whichever branch
  // happened to be first" is close to arbitrary — e.g. a repo with only
  // `release`, `experiment`, `feature-x` gives no signal at all about which
  // one is "the real branch," and picking branches[0] is a coin flip that
  // then shapes the rest of the audit (mainTracking, newOnRemote/
  // newLocalOnly). Report which kind of guess this was so SKILL.md's "ask
  // if unclear" instruction can weigh an arbitrary-first-branch guess much
  // more skeptically than a conventional-name match.
  if (conventional) return { name: conventional, guessed: true, guessMethod: "convention", configCorrupted };
  return { name: branches[0]?.name, guessed: true, guessMethod: "arbitrary-first-branch", configCorrupted };
}

// ghInfo is optional: passed in by main() so a multi-repo run checks `gh
// --version`/`gh auth status` ONCE for the whole invocation instead of once
// per repo (those checks aren't repo-specific — the same `gh` binary and
// login state applies everywhere). Falls back to checking it locally so
// auditOneRepo still works standalone (e.g. called directly from a test).
function auditOneRepo(repo, mainOverride, ghInfo) {
  // Ask git itself rather than checking for a ".git" directory by hand —
  // that naive check is wrong for a linked worktree (.git is a FILE there,
  // pointing elsewhere) and for a bare repo (no ".git" subdir at all, the
  // repo root itself IS the git dir). `rev-parse --git-dir` handles all of
  // these correctly in one call.
  const worktreeGitDir = gitDirPath(repo);
  if (!worktreeGitDir) {
    return { repo, error: `Not a git repo (or not readable by git): ${repo}` };
  }

  const fetchResult = git(repo, ["fetch", "--all", "--prune", "--tags"], { timeout: FETCH_TIMEOUT_MS });
  const fetchError = typeof fetchResult !== "string" ? fetchResult : null;

  const branches = localBranches(repo);
  const {
    name: mainBranch, guessed: mainBranchGuessed, guessMethod: mainBranchGuessMethod,
    configCorrupted: mainBranchConfigCorrupted,
  } = resolveMainBranch(repo, branches, mainOverride);
  const mainInfo = branches.find((b) => b.name === mainBranch);

  // guessMethod:"arbitrary-first-branch" means NOTHING pointed at this
  // branch being "the real one" — no --main, nothing remembered, no
  // main/master/trunk/develop/stellarflow match — it's whichever branch
  // happened to be first, essentially a coin flip. "invalid-override" means
  // an explicit --main was given but names a branch that doesn't exist in
  // this repo — being explicit doesn't make it real. Computing
  // mainTracking/newOnRemote/newLocalOnly from either anyway would present
  // a guess (or a mistake) as if it were the confirmed "here's what's new
  // on main" answer. Leave those null rather than assert something built on
  // an unconfirmed/invalid branch choice — otherBranches/localOnlyBranches
  // still use it as a comparison reference below (some reference branch is
  // needed for relative "how far behind" numbers to mean anything at all),
  // but nothing states those numbers are relative to a CONFIRMED main branch.
  const mainBranchNeedsConfirmation = mainBranchGuessMethod === "arbitrary-first-branch"
    || mainBranchGuessMethod === "invalid-override";
  const newOnRemote = !mainBranchNeedsConfirmation && mainInfo?.upstream
    ? commitList(repo, `${mainBranch}..${mainInfo.upstream}`) : null;
  const newLocalOnly = !mainBranchNeedsConfirmation && mainInfo?.upstream
    ? commitList(repo, `${mainInfo.upstream}..${mainBranch}`) : null;

  const remotes = remoteBranches(repo);
  // Every remote branch except main's own gets full characterization here
  // — a remote branch is NOT skipped just because a local branch happens to
  // track it. An earlier version excluded locally-tracked remotes on the
  // (wrong) assumption that "you have it checked out, you don't need the
  // audit view" — but a checked-out feature branch is exactly the kind of
  // active, real work an audit should describe fully (unique commits vs
  // main, tip author, tags, PR/CI state), and it was getting NONE of that,
  // only the bare {name, upstream, sha, ahead, behind} in allLocalBranches.
  // Where a local branch does track one of these, annotate it rather than
  // hide the remote branch entirely.
  const localTrackingByUpstream = new Map(branches.filter((b) => b.upstream).map((b) => [b.upstream, b]));
  const otherBranches = remotes
    .filter((r) => r !== mainInfo?.upstream)
    .map((r) => {
      const characterized = characterizeOtherBranch(repo, r, mainInfo?.upstream ?? mainBranch);
      if (!characterized) return null;
      const localTracking = localTrackingByUpstream.get(r);
      if (localTracking) {
        characterized.localBranch = localTracking.name;
        characterized.localAheadOfUpstream = localTracking.ahead;
        characterized.localBehindUpstream = localTracking.behind;
      }
      return characterized;
    })
    .filter(Boolean);

  // Branches that exist ONLY locally (never pushed, upstream: null) were
  // previously invisible to this audit entirely — otherBranches only comes
  // from remoteBranches(). That's a real blind spot: a branch with days of
  // uncommitted-to-anywhere-but-here work is exactly the kind of thing an
  // audit like this exists to surface (nothing protects it if the machine
  // is lost), and it was silently skipped. Characterize it the same way as
  // a remote branch (unique commits vs main, how stale) — just without a
  // `prs` lookup, since there's no remote branch for GitHub to have a PR
  // against.
  const localOnlyBranches = branches
    .filter((b) => !b.upstream && b.name !== mainBranch)
    .map((b) => characterizeOtherBranch(repo, b.name, mainInfo?.upstream ?? mainBranch))
    .filter(Boolean)
    .map(({ branch, ...rest }) => ({ branch, localOnly: true, ...rest }));

  const tags = tagsWithReachability(repo);
  const uncommitted = uncommittedState(repo);

  // Copy rather than reuse the (possibly shared-across-repos) ghInfo object
  // directly — this function adds repo-specific fields (prLimit,
  // mainBranchPRs) onto it below, and mutating a shared object would leak
  // one repo's PR data into every other repo's report in a multi-repo run.
  const github = { ...(ghInfo ?? ghAvailability()) };
  if (github.authenticated) {
    github.prLimit = GH_PR_LIMIT; // see prInfoForBranch — every PR lookup is capped, not "all PRs"
    if (mainInfo) github.mainBranchPRs = prInfoForBranch(repo, mainBranch);
    for (const branch of otherBranches) {
      // otherBranches entries are remote refs like "origin/feat/x" — gh
      // wants the bare branch name for --head.
      const headName = branch.branch.includes("/") ? branch.branch.slice(branch.branch.indexOf("/") + 1) : branch.branch;
      branch.prs = prInfoForBranch(repo, headName);
    }
    // Deliberately NOT looked up for localOnlyBranches: a branch that has
    // never been pushed cannot have a PR against it — skipping the (always
    // empty) lookup saves a `gh` round-trip per local-only branch.
  }

  const now = {
    checkedAt: new Date().toISOString(),
    fetchError,
    remoteDataFresh: fetchError === null, // false means everything below reflects the LAST successful
                                           // fetch, not necessarily what's on the remote right now — say
                                           // so explicitly rather than let "I checked the remote" be
                                           // implied when the fetch actually failed/timed out.
    head: headState(repo),
    mainBranch,
    mainBranchGuessed,
    mainBranchGuessMethod,
    mainBranchConfigCorrupted,
    mainBranchNeedsConfirmation,
    mainTracking: (!mainBranchNeedsConfirmation && mainInfo)
      ? { sha: mainInfo.sha, upstream: mainInfo.upstream, ahead: mainInfo.ahead, behind: mainInfo.behind } : null,
    newOnRemote, newLocalOnly,
    allLocalBranches: branches,
    otherBranches,
    localOnlyBranches,
    tags,
    uncommitted,
    github,
  };

  const statePath = join(worktreeGitDir, "repo-branch-audit-state.json");
  let previous = null;
  let previousStateCorrupted = false;
  if (existsSync(statePath)) {
    try { previous = JSON.parse(readFileSync(statePath, "utf8")); }
    catch { previous = null; previousStateCorrupted = true; }
  }

  let delta = null;
  if (previousStateCorrupted) {
    // Distinct from "first run" (previous === null with no file at all) —
    // there WAS a prior snapshot and it's unreadable, so silently treating
    // this as a fresh first run would hide that "what changed since last
    // time" for this run cannot be trusted. Surface it instead of guessing.
    delta = { error: "previous_state_corrupted", statePath };
  } else if (previous) {
    // A SHA comparison only means something if it's the SAME branch on
    // both sides. If the remembered --main changed between runs (main ->
    // develop), previous.mainTracking.sha and now.mainTracking.sha belong
    // to two unrelated branches — comparing them (and worse, running
    // isAncestorCommit on them) can produce a confident-looking but
    // meaningless "rewritten: true", implying a force-push that never
    // happened. Require branch identity to match before treating the SHA
    // difference as "moved" at all.
    const sameBranchAsLastCheck = previous.mainBranch === now.mainBranch;
    const prevMainSha = sameBranchAsLastCheck ? previous.mainTracking?.sha : undefined;
    const nowMainSha = now.mainTracking?.sha;
    let mainBranchDelta;
    if (!sameBranchAsLastCheck) {
      mainBranchDelta = { moved: null, reason: "main_branch_changed_since_last_check",
        previousMainBranch: previous.mainBranch ?? null };
    } else if (!prevMainSha || !nowMainSha) {
      // Same branch NAME both times, but one side has no confirmed
      // mainTracking to compare (e.g. last check's guess needed
      // confirmation and was left null, or this run's does) — there's
      // nothing to diff, and reporting moved:true here would just be
      // "undefined !== <sha>" masquerading as a real observation.
      mainBranchDelta = { moved: null, reason: "main_tracking_unavailable_on_one_side" };
    } else {
      mainBranchDelta = { moved: prevMainSha !== nowMainSha };
    }
    const mainMoved = mainBranchDelta.moved === true;
    if (mainMoved && prevMainSha && nowMainSha) {
      // A plain "the sha changed" doesn't say whether that's ordinary
      // forward progress or someone force-pushed a rewritten history —
      // those call for very different reactions (nothing to do, vs. "your
      // local commits on top of the old tip may now be orphaned/conflict").
      // ancestor === true: fast-forward, normal. false: NOT a fast-forward
      // — the old tip isn't in the new history, i.e. it was rewritten.
      // null: couldn't tell (e.g. the old sha is gone from a shallow fetch).
      const ancestor = isAncestorCommit(repo, prevMainSha, nowMainSha);
      const aheadCountRaw = git(repo, ["rev-list", "--count", `${prevMainSha}..${nowMainSha}`]);
      mainBranchDelta = {
        moved: true,
        aheadCommits: typeof aheadCountRaw === "string" ? Number(aheadCountRaw.trim()) : null,
        rewritten: ancestor === null ? null : !ancestor,
      };
    }
    delta = {
      lastCheckedAt: previous.checkedAt,
      // A snapshot gets saved even when its own fetch failed/timed out
      // (local branch/uncommitted-state tracking still needs to work on a
      // flaky connection) — which means the "previous" state this delta is
      // built against might itself not have reflected the true remote at
      // the time. Surface that rather than let the comparison imply both
      // sides were confirmed-fresh observations.
      previousCheckHadFreshRemoteData: previous.remoteDataFresh ?? null,
      mainBranch: mainBranchDelta,
      newTagsSinceLastCheck: tags.filter((t) => !previous.tags?.some((pt) => pt.tag === t.tag)).map((t) => t.tag),
      removedTagsSinceLastCheck: (previous.tags ?? []).filter((pt) => !tags.some((t) => t.tag === pt.tag)).map((pt) => pt.tag),
      otherBranchesChanged: otherBranches
        .filter((b) => {
          const prevBranch = previous.otherBranches?.find((pb) => pb.branch === b.branch);
          return !prevBranch || prevBranch.tipSha !== b.tipSha;
        })
        .map((b) => b.branch),
      otherBranchesGone: (previous.otherBranches ?? [])
        .filter((pb) => !otherBranches.some((b) => b.branch === pb.branch))
        .map((pb) => pb.branch),
      localOnlyBranchesChanged: localOnlyBranches
        .filter((b) => {
          const prevBranch = previous.localOnlyBranches?.find((pb) => pb.branch === b.branch);
          return !prevBranch || prevBranch.tipSha !== b.tipSha;
        })
        .map((b) => b.branch),
      localOnlyBranchesGone: (previous.localOnlyBranches ?? [])
        .filter((pb) => !localOnlyBranches.some((b) => b.branch === pb.branch))
        .map((pb) => pb.branch),
    };
  }

  writeFileSync(statePath, JSON.stringify(now, null, 2));

  return { repo, now, delta };
}

function main() {
  const { repos, main: mainOverride } = parseArgs(process.argv.slice(2));
  // `gh --version` / `gh auth status` are checked once for the whole
  // invocation, not per repo — they test the local `gh` install and login
  // state, neither of which is repo-specific, so repeating the check for
  // every repo in a multi-repo run would just be wasted `gh` round-trips.
  const ghInfo = ghAvailability();
  const results = repos.map((repo) => auditOneRepo(repo, mainOverride, ghInfo));

  // Single repo (the common case) keeps the original flat {now, delta}
  // shape so nothing that already consumes this script's output needs to
  // change. Multiple repos get a {repos: [...]} wrapper instead of trying
  // to force multiple audits into that same flat shape.
  if (results.length === 1) {
    const [result] = results;
    if (result.error) {
      console.error(result.error);
      process.exit(1);
    }
    console.log(JSON.stringify({ now: result.now, delta: result.delta }, null, 2));
    return;
  }

  const anyOk = results.some((r) => !r.error);
  console.log(JSON.stringify({ repos: results }, null, 2));
  if (!anyOk) process.exit(1);
}

export {
  parseArgs, git, gitLines, dirSizeBytes, humanSize, commitList, localBranches,
  remoteBranches, characterizeOtherBranch, uncommittedState, tagsWithReachability,
  ghAvailability, prInfoForBranch, summarizeChecks, headState, loadConfig, saveConfig,
  resolveMainBranch, isAncestorCommit, auditOneRepo, main,
};

// Only auto-run when executed directly (`node audit.mjs ...`), not when a
// test file imports these functions — importing must never have the side
// effect of running a real audit against argv/cwd.
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main();
}
