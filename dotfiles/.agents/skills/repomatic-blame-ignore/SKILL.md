---
name: repomatic-blame-ignore
description: Write the first .git-blame-ignore-revs of a repository, so git blame skips the commits that only reformat files. List the commits of the merged formatter pull requests, then review the other reformatting commits of the history. Run once per repository, before the sync-blame-ignore-revs job keeps the file current.
compatibility: 'Designed for Claude Code. Recommended model: Opus.'
allowed-tools: Bash Read Grep Glob Edit Write
---

## Context

!`[ -f repomatic/__init__.py ] && echo "CANONICAL_REPO" || echo "DOWNSTREAM"`

!`grep -rhoE 'kdeldycke/repomatic/[^@ ]+@([0-9a-f]{40}|[0-9a-f]{64}) # v[0-9.]+' .github/workflows 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+$' | sort -u | sed 's/^/WORKFLOW_PIN=/'`

!`if [ -f .git-blame-ignore-revs ]; then echo "FILE_EXISTS"; else echo "NO_FILE"; fi`

!`git rev-parse --is-shallow-repository 2>/dev/null | sed 's/^/SHALLOW=/'`

## Instructions

You write the first version of `.git-blame-ignore-revs`. It lists the commits that only reformat files: `git blame` skips each one and credits its lines to the commit before. After this pass, the `autofix.yaml` workflow's `sync-blame-ignore-revs` job appends the commit of each formatter pull request merged later.

The list must hold layout changes only. Each entry hides the author of every line its commit touched, so a commit that also changes content stays out.

### Determine invocation method

- If the context above shows `CANONICAL_REPO`, use `uv run --frozen repomatic`.
- Otherwise, use `uvx --exclude-newer '{window}' --exclude-newer-package repomatic=P0D --from 'repomatic==X.Y.Z' -- repomatic`, with `X.Y.Z` the `WORKFLOW_PIN` the context shows. Read `{window}` from the workflow-level `UV_EXCLUDE_NEWER` of `.github/workflows/tests.yaml` or `release.yaml`, which `repomatic init` renders from `[tool.repomatic] minimum-release-age`. `--exclude-newer-package` exempts repomatic itself, so a fresh release stays installable while its dependency tree stays gated. Drop the `--from` clause only when the context shows no `WORKFLOW_PIN`.

References to `<cmd>` below resolve to it.

### Check the prerequisites

- **Fetch the whole history when the context shows `SHALLOW=true`.** Run `git fetch --unshallow`: the review walks every commit.
- **Stop when `<cmd> sync-blame-ignore-revs --help` fails.** The pinned release predates the command: tell the user to upgrade repomatic first.
- **Read the file first when the context shows `FILE_EXISTS`.** Keep each line it holds: the command and this pass only append.

### Step 1: list the formatter pull requests

Run `<cmd> --verbosity INFO sync-blame-ignore-revs`. It creates the file with its header when it is missing. Then it appends the commit that each merged `format-*` pull request put on the default branch. Those commits are formatter output by construction, so they need no review.

- **Record each pull request the command reports as skipped.** It skips a pull request with more than one commit, and one whose merge commit belongs to another pull request. Step 2 reviews them.

### Step 2: review the other reformatting commits

Build the list of candidates from three sources:

1. **The skipped pull requests.** Read each one with `gh pr view {number} --json commits,mergeCommit`. A rebase merge put each of its commits on the default branch, ending at the merge commit: find them with `git log --max-count={count} {merge commit}`. A squash merge left the merge commit alone.
2. **The commits whose subject names a formatter.** Run `git log --format='%H %ad %an %s' --date=short --regexp-ignore-case --grep=format --grep=lint --grep=style --grep=whitespace --grep=indent`. Add the names of the formatters the repository uses, like `--grep=ruff`.
3. **The commits that only change whitespace.** Find them with `git diff --quiet --ignore-all-space --ignore-blank-lines {sha}^ {sha}`, which exits `0` for such a commit. Write a short script for the loop over the history.

Skip each candidate that the file already mentions. Then review each remaining one:

- **Sort a long candidate list with parsers first.** A layout-only change leaves each file parsing to the same value: compare the Python AST and comments, the JSON, YAML or TOML data and comments, and the HTML of Markdown. Read the diffs that no parser covers, and a sample of the proven ones.
- **Read the diff of each candidate.** Use `git show --stat {sha}`, then `git show {sha}`. For a large diff, read `git show --ignore-all-space {sha}` first: what remains is what a reader must check.
- **Read a whitespace-only diff too.** Whitespace is content in a `.gitignore` pattern, like the trailing carriage returns of its `Icon` rule, in a Python, YAML or Markdown indent, and inside a string.
- **Keep a commit whose changes are all layout.** Whitespace, line wraps, quote style, import order, trailing commas and sorted keys qualify.
- **Leave out a commit that changes anything else.** A value, a name, a word of prose, a dependency or a configuration key disqualifies the whole commit.
- **Leave out a commit when you cannot decide.** A missing entry costs a noisier blame. A wrong entry hides the real author of a line.

### Step 3: write the entries

- **Append each kept commit after a blank line.** Write a comment with its date and subject, then its full SHA on the next line, like the entries of step 1.
- **Use the SHA the commit has on the default branch.** Check it with `git merge-base --is-ancestor {sha} HEAD`, which exits `0` for a commit of the history. Git skips any other SHA without an error.
- **Never edit or reorder the lines that were already there.**
- **Run `<cmd> lint-repo`, and read its `blame-ignore-revs` line.** It fails on an entry that is not a full SHA, or that names no commit of the history.

### Step 4: hand over

- **Leave the file uncommitted.** Report the number of entries from each step, and list each step 2 entry with its subject and the reason you kept it.
- **List the step 2 candidates you left out.** Give each one a short reason, so the user can review the decision.
- **Close with the `wrapup-session` skill when the session has it.** Its report lists each step below that still applies. Without that skill, give them to the user yourself.

Next steps for the user:

1. Commit `.git-blame-ignore-revs`. From the next push, the `sync-blame-ignore-revs` job appends each new formatter commit, unless `[tool.repomatic] blame-ignore-revs.sync` is `false`.
2. Set `blame.ignoreRevsFile` to `:(optional).git-blame-ignore-revs` in the global git configuration, for a local `git blame` in every clone. Git `2.52.0` and later skip the setting in a repository without the file.
3. To keep a commit out for good, leave its SHA in a comment: the job never adds a SHA that the file mentions.
