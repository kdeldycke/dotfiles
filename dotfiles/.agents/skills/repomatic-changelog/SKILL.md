---
name: repomatic-changelog
description: Draft, validate, consolidate, fix and archive changelog entries.
compatibility: 'Designed for Claude Code. Recommended model: Sonnet.'
allowed-tools: Bash Read Grep Glob Edit Write
argument-hint: '[add|check|fix|archive|consolidate [VERSION]|VERSION]'
---

## Context

!`head -40 changelog.md 2>/dev/null || echo "No changelog.md found"`

!`git log --oneline -10 2>/dev/null`

!`[ -f repomatic/__init__.py ] && echo "CANONICAL_REPO" || echo "DOWNSTREAM"`

!`grep -rhoE 'kdeldycke/repomatic/[^@ ]+@([0-9a-f]{40}|[0-9a-f]{64}) # v[0-9.]+' .github/workflows 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+$' | sort -u | sed 's/^/WORKFLOW_PIN=/'`

## Instructions

You help users manage their `changelog.md` file. See § Style rules below for how an entry must read.

### Mechanical layer

The `changelog.yaml` workflow's `fix-changelog` job runs `lint-changelog --fix` in CI, checking release dates against PyPI, orphaned versions, over-long unreleased bullets, *released* sections holding no entry, an entry filed out of the Breaking, then Deprecated, then ordinary order, a `#N` naming no thread, an entry the newest released section gained after its tag, and a heading carrying a `v` tag prefix, which `--fix` strips. The `check` and `fix` subcommands below invoke the same tool locally. The `add` subcommand is purely analytical — it reviews git history and drafts entries, which no CI job does.

### Determine invocation method

- If the context above shows `CANONICAL_REPO`, use `uv run --frozen repomatic`: without `--frozen`, an edit to `pyproject.toml` makes the local uv relock `uv.lock`.
- Otherwise, use `uvx --exclude-newer '{window}' --exclude-newer-package repomatic=P0D --from 'repomatic==X.Y.Z' -- repomatic`, with `X.Y.Z` the `WORKFLOW_PIN` the context shows. Read `{window}` from the workflow-level `UV_EXCLUDE_NEWER` of `.github/workflows/tests.yaml` or `release.yaml`, which `repomatic init` renders from `[tool.repomatic] minimum-release-age`. `--exclude-newer-package` exempts repomatic itself, so a fresh release stays installable while its dependency tree stays gated. The pin keeps `lint-changelog` and the bundled `mdformat` identical to the versions CI runs. Drop the `--from` clause only when the context shows no `WORKFLOW_PIN`.

### Argument handling

- (default when `$ARGUMENTS` is empty): Run `add` then `consolidate` on the unreleased section, sequentially.
- `add`: Review recent git commits and draft changelog entries. Place entries under the current unreleased section.
- `check`: Run `<cmd> lint-changelog` and report results. Explain each issue found.
- `fix`: Run `<cmd> lint-changelog --fix` and show what was changed.
- `archive`: Move the release sections of old major series from `changelog.md` to the changelog archive. See § Archive rules below.
- `consolidate [VERSION]`: Consolidate redundant entries in a changelog section. This is analytical work with no CLI equivalent — read the entries, compare against `git log` for the relevant range, and rewrite. See § Consolidation rules below. If `VERSION` is omitted, target the unreleased section. If `VERSION` is given (e.g., `consolidate 6.8.0`), target that released section instead — locate it in `changelog.md` by matching the heading, and use the git range between its tag and the previous tag (e.g., `v6.7.0..v6.8.0`).
- A bare version number (e.g., `6.8.0` or `v6.8.0`) is shorthand for `consolidate VERSION`. Strip the `v` prefix if present.

### Consolidation rules

Entries accumulate during development as features are built incrementally. Before release, they need consolidation. The goal is a changelog that reads as a release summary, not a development diary.

01. **Read the target section** and `git log` for its range. For the unreleased section, use `git log` since the last release tag. When the newest released heading of `changelog.md` names a version with no tag yet, start the range at its freeze commit: `git log --grep='^\[changelog\] Release v' --format=%h -1`. The release run creates that tag some minutes after the merge. For a released version like `6.8.0`, use `git log v6.7.0..v6.8.0` (derive the previous tag from the next heading in `changelog.md`).
02. **Reconcile against the end state, not the commit trail.** The changelog records the net diff from the last release to `HEAD`. `git log` includes work that was later undone or superseded, so verify every entry against the *current* code and docs (open `pyproject.toml`, the source, the docs) instead of trusting commit messages. Collapse a value that a later commit corrected into its final form: an entry bumping a dependency floor to one version, when a subsequent commit moved it higher, should state the higher version. Drop any change introduced and then reverted within the same cycle: a dependency pinned to a branch until a fix ships and unpinned once it did, or a temporary workaround added then deleted. It never reached a release, so it is a no-op for users.
03. **Merge entries that describe the same feature at different stages.** Multiple bullets about adding tools to a registry, then migrating workflows for those tools, then wiring up their version pins — that is one feature ("add unified tool runner with 13 managed tools"), not twelve.
04. **Keep distinct user-facing changes as separate entries.** A breaking config key change and a new CLI command are separate features even if they landed in the same development cycle.
05. **Keep the names users need, shed the rest.** Tool names, config keys, CLI options, and breaking-change notes stay explicit.
06. **Remove implementation details** that don't affect users: internal refactors, helper functions, test additions. Also strip upstream issue commentary: trailing prose that links to upstream tickets and narrates their status. A bare upstream link is acceptable on a direct backport entry; longer rationale belongs in a code comment, docstring, or PR body.
07. **Never leave the section empty.** A heading with no bullets reads as broken to whoever scans the release notes. When rules 02-06 collapse the unreleased section to zero bullets and the net cycle is genuinely mechanical, backfill one generic bullet naming what moved — e.g. "Sync CI tooling, workflow pins and dependency floors with the latest repomatic release." This is a fallback for an empty net cycle, not a substitute for drafting: it fires only after `add` has had its own chance to draft real entries from `git log`. It never fires when `git log` since the last release lists only the post-release bump: nothing moved, and the bullet would cut a release with no change. As the section's sole bullet it needs no category ordering. The `prepare-release` job opens no release pull request while the section is empty, so this bullet is what unblocks a mechanical release.
08. **Order entries by category, breaking changes first:** lead with `**Breaking:**` entries, then `**Deprecated:**` entries, then new features, then broad/global changes, then bug fixes, then documentation and testing. Breaking changes are what a reader scans for before upgrading, so they go at the top of the block. `**Deprecated:**` marks a surface that still resolves but warns and is slated for removal in a named future release.
09. **Apply directly.** Write the consolidated section to `changelog.md` without asking for approval. Summarize what was merged, dropped, or reordered after writing.
10. **Validate after writing.** A bulk rewrite can introduce malformed markup, silently drop structure, or leave entries over-long. Run `<cmd> lint-changelog`, which measures the bullet lengths against `changelog.bullet-word-threshold` — gate on what it reports, not on a delegated agent's self-report of how much it compressed. After a rewrite of the newest released section, it also warns that each rewritten entry is not in the section that its tag released. Expect that warning until the next release. Then run `<cmd> run mdformat --verify -- <file>`, which reports what the write path would change without touching the file; a bare `mdformat`/`mdformat --with mdformat-myst` diverges on MyST directive colon-options like a `{list-table}`'s `:header-rows:`, so gate on the pinned runner. Confirm by eye what neither tool measures: rule 07 (its empty-section check covers *released* sections only, and deliberately skips the unreleased one you just consolidated, which is legitimately empty for most of a cycle), no doubled list markers (a stray `- -`), and the `## [...]` heading count and availability-admonition count unchanged from before the edit.

### Archive rules

The live changelog grows with every release, and its docs page renders every section. The archive gives the old series a page of their own.

1. **Archive in the cycle of a new major.** Move the sections while the unreleased heading names an `X.0.0` version, before its release pull request merges. Cut only at a major boundary, so each file holds whole series.
2. **Keep the three newest series.** Keep the unreleased major and the two majors before it, like `9.x`, `8.x` and `7.x`, and move every older released section. A changelog with three series or fewer has nothing to move.
3. **Move each section as it is.** Released sections are immutable: move each `## [X.Y.Z]` block unchanged, newest first, above the newest section of the archive.
4. **Update the pointers between the two files.** Set the boundary versions that the intro of the archive and the archive link of the changelog name.
5. **Register the archive.** Set `[tool.repomatic] changelog.archive-location` to the archive file, else `lint-changelog` reports each moved version as an orphan, and `--fix` inserts it again. Add a new archive page to the toctree, next to the changelog page.
6. **Remove the config entries the move retires.** Remove each `abandoned-versions` entry that the archive now holds: `lint-changelog` checks that list against the live changelog only.
7. **Repair the links to moved sections.** Grep `docs/`, `readme.md` and `.claude/` for links to the anchor of a moved section, and point them at the archive page.
8. **Validate.** Run `<cmd> lint-changelog`, then `<cmd> run mdformat --verify -- changelog.md {archive}`. Confirm that the two files together hold the same `## [` headings as before the move.

### Style rules

- **One bullet per user-facing change**, one sentence of ~10-25 words, saying what changed rather than how it was built or why. A second sentence only flags a breaking change or a migration step.
- **Cut what the user cannot act on.** Mechanism goes to the commit or PR; rationale goes to a code comment or `docs/`.
- **Mark a change breaking when a surface the reader uses is gone**, so their code, invocation, config or workflow must change to keep working.
- **Warn about the version, never about one of its assets.** A section takes no admonition about a missing binary or another release file: the release page lists the assets that shipped.

### Next steps

Suggest the user run:

- `/repomatic-ship` to reconcile the tree and drive the release to a ready-to-merge PR.
