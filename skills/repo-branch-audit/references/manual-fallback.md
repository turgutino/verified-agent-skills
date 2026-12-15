# Manual fallback

Use this only if `scripts/audit.mjs` can't run (no `node` on PATH, or the
target path isn't a git repo). It covers the same ground as the script, by
hand. You lose the persisted `delta` (what changed since last time) — note
that explicitly in the report rather than pretending you checked it.

```bash
git fetch --all --prune --tags

# branch picture, including current HEAD state
git branch -vv
git branch -r
git symbolic-ref -q --short HEAD || echo "DETACHED HEAD at $(git rev-parse HEAD)"

# new commits on the main branch's remote, not yet local
git log --oneline <main>..origin/<main>
# and the reverse, for local-only commits
git log --oneline origin/<main>..<main>

# for any OTHER branch worth characterizing (both remote AND local-only —
# see below, don't skip local-only ones)
git merge-base <main> <other-branch>
git log --oneline <merge-base>..<other-branch>   # unique commit count
git log -1 --format="%an <%ae> %ai" <other-branch>  # who, when
git tag --contains <other-branch>                # active-work signal

# LOCAL-ONLY branches — never pushed, invisible to `git branch -r`. Don't
# skip these: a branch with real, never-backed-up work is exactly what this
# audit exists to catch. List branches with no upstream:
git for-each-ref --format='%(refname:short) %(upstream:short)' refs/heads/ | awk '$2 == "" {print $1}'
# then characterize each the same way as any other branch (merge-base, log, etc.)

# uncommitted state — -unormal (git's default), not -uall: -uall would
# expand every untracked directory into one line per file inside it, which
# both hides the directory itself as a single path AND can be extremely
# slow/verbose on something like an accidental 250MB build-output directory.
git status --porcelain=v1 -unormal
git diff --stat HEAD -- <path>  # per modified file — HEAD, not bare `diff`:
                                 # plain `diff --stat` only compares worktree
                                 # against the index, so a FULLY STAGED
                                 # change (git add, nothing left unstaged)
                                 # shows an empty stat. `HEAD` compares
                                 # against the last commit instead, covering
                                 # staged and unstaged together.
du -sh <untracked-dir>          # for any untracked directory

# tags — --all, not -r: a tag on a local-only branch is still reachable,
# not orphaned, and checking only remote branches would misflag exactly
# that case.
git tag --sort=-creatordate
git branch --all --contains <tag>  # empty output = orphaned tag

# force-push / rewritten-history check, if you have a previous known sha
# for a branch to compare against (there's no automated "delta" without the
# script's saved state, but this answers the same question by hand):
git merge-base --is-ancestor <previous-sha> <current-sha> && echo "fast-forward" || echo "rewritten (or unknown — check exit code)"
```

Then still do Steps 5-7 from SKILL.md (citation cross-check, stale-note
verification, decision-oriented summary) exactly as normal — those aren't
script-dependent.
