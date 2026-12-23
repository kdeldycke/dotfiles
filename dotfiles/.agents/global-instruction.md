@~/.claude/tropes.md

## Consuming repomatic

### Managed versus downstream-owned workflow content

A generated workflow file has two parts. The first job is the **managed thin caller**, delegating to a reusable upstream workflow through a SHA-pinned `uses:`. It is rebuilt from scratch on every sync, so a hand edit to it is lost. Everything declared *after* it is **downstream-owned**: the sync slices the file at the end of the managed job body and carries the remaining text through verbatim, comments and blank lines included.

Position alone does not settle ownership: a multi-job caller declares canonical jobs after its first one, and those are regenerated too. Write a comment above your first downstream job saying so. The sync preserves it like any other extra content but never writes one itself, so its absence means the file has nothing in it that is yours to edit.

A fragment that is only comments and blank lines is still carried over.

A workflow with no thin caller (`tests.yaml`) still has a managed part: the sync rewrites its header, everything above `jobs:`, triggers and `paths:` filters included. Change a filter through `[tool.repomatic]` instead: `workflow.extra-paths` appends to the `paths:` of every workflow, and `workflow.paths` replaces one workflow's list whole.

### The permissions contract is generated, not hand-written

Every generated caller carries a top-level `permissions: {}` **and**, on the managed caller job, the scopes the reusable workflow needs. Neither half is written by hand. Without the job-level grant, the call hands down the repository default token, which is read-only on a new repository, and GitHub aborts the run at startup the moment a nested job asks for a write scope.

So a `lint-repo` complaint about a missing `permissions` block on a managed job is a signal to re-run the sync, not to add the block yourself. Declare least privilege per job on the downstream-owned jobs instead, which is the half no sync rewrites.

### Bumping the repomatic pin

The `sync-repomatic` job bumps the pin: once a newer release clears `minimum-release-age`, it opens an `Upgrade repomatic to vX.Y.Z` pull request. That pull request moves the pin and every managed file together, and lists the breaking changes it crosses. After the merge, run the `/repomatic-upgrade` command it gives, to apply what the release lets the repository adopt, reuse or drop.

To adopt a release before it clears the cooldown, load the `repomatic-upgrade` skill: it holds the hand bump.

### Tools called from workflows are version-pinned

Every external tool a workflow invokes carries an exact version literal, in one of the shapes `sync-workflow-pins` recognizes: an action `uses:` ref, `uvx '{pkg}=={X.Y.Z}'` and the `--with` form for PyPI, `npm install {pkg}@{X.Y.Z}` for npm, the tag of `gh release download vX.Y.Z --repo {owner}/{repo}` for a release asset, and the `version:` input on `astral-sh/setup-uv`. That job resolves each to the newest release past `minimum-release-age` and opens a pull request. A tool invoked unpinned floats to the newest release on every run, outside the window entirely: see [§ Live registries with no cooldown knob](#live-registries-with-no-cooldown-knob).

A tool the runner image happens to provide is worse than an unpinned install, because it carries no version anywhere in the repository for anything to bump. Reach for a pinned dependency that already does the job instead of finding a way to pin the tool.

A version literal outside those shapes is worse still, because it *looks* maintained and nothing walks it. Watch for a `gh release download vX.Y.Z` with no `--repo`: it pins honestly, but `sync-workflow-pins` skips it, so no job ever proposes a bump. Write the tag once: the job rewrites only that literal, so an asset name or a checksum lookup that repeats the version breaks on the next bump; match the asset with a glob instead. Where a pin cannot take a recognized shape, say so in a comment beside it naming who is expected to bump it. A permanently-red gating job hides such a pin twice over, since a cell that can only fail teaches readers to ignore that workflow's red runs.

### PAT-gated checks degrade, they do not fail

Several `lint-repo` checks read GitHub API endpoints needing a scope on `REPOMATIC_PAT`. When the token lacks one, or the call fails for any other reason, the check returns an *indeterminate* result and is reported as skipped: it never fails the job. A missing scope costs coverage, not a red run, which is [§ Defensive workflow design](#defensive-workflow-design) applied to the audit lane.

Do not read a skipped check as a passing one. The setup-guide issue carries the pre-filled link for regenerating the token with the scopes a repository's own checks want.

### Configuration repomatic reads

`[tool.repomatic]` in `pyproject.toml` belongs to the repository and is authoritative for every feature flag. The tool sections synced from repomatic's bundled templates are not: a local edit to a key the template owns is re-applied on the next sync, so put a deviation behind a `[tool.repomatic]` setting rather than editing the synced value and expecting it to hold.

The sync grafts rather than overwrites. A key the template does not define survives verbatim, a table present in both is merged so local sub-keys are kept, and an array gains its local-only items after the template's. Only a scalar the template also defines is overwritten, which is the point of an ongoing sync. Comments on a grafted node carry over; a comment beside a key the template owns does not, so record why a local entry exists somewhere the merge cannot reach.

repomatic builds Sphinx docs only for a Python project: a repository without one declares a `[project]` table and `[tool.uv] package = false`, which keeps it unpackaged. Before such a change, diff `repomatic show-metadata` on a scratch clone with and without it, to see every gate it flips.

## Cooldown on every install

**Every command that resolves a package from a live registry carries a cooldown, except where this section names otherwise.** A cooldown refuses any version published more recently than a fixed window, so a compromised release has to survive that window before it can enter a build. Most malicious releases (stolen publishing credentials, dependency confusion, account takeover) are [caught and pulled within days of publication](https://blog.yossarian.net/2025/11/21/We-should-all-be-using-dependency-cooldowns), which is what makes a window of days worth the delay it costs.

The rule has **no scratch exemption**. It binds reusable workflows, one-off CI steps, test scripts, local reproduction commands, and throwaway experiments equally: an uncooled `uvx` in a five-minute debugging step resolves the same tree from the same registry onto the same runner as a production job. If you type an install command, it carries the cooldown. The exceptions are the [documented exemptions](#documented-exemptions) below, and nothing else.

### A cooldown is not a hash

A cooldown proves a version has been public long enough for a compromise to surface; a pin proves everyone resolves the same version; a checksum proves the bytes are the bytes that version shipped. A `uvx`-resolved tree has the cooldown but no checksum, because a `uvx` environment has no lockfile: `uv.lock` is the only place a Python dependency is hash-pinned. Know which guarantee you rely on before you call something verified.

### Where the window comes from

`[tool.repomatic] minimum-release-age` (default `1 week`) is the single source of truth. Never hard-code a duration next to an install command: read it from config, or from the `npm_min_release_age_days` output `repomatic show-metadata` derives from it. Every workflow carries the value as a workflow-level `UV_EXCLUDE_NEWER` and `NPM_CONFIG_MIN_RELEASE_AGE` env block, and `[tool.uv] exclude-newer` must equal it.

### Per-ecosystem knobs

| Ecosystem                                                                             | Cooldown                                                           | Per-package exemption                                   |
| :------------------------------------------------------------------------------------ | :----------------------------------------------------------------- | :------------------------------------------------------ |
| uv: `uvx`, `uv pip install`, `uv run --with`, `uv tool install`, `uv lock`, `uv sync` | `--exclude-newer`, or `UV_EXCLUDE_NEWER`                           | `--exclude-newer-package pkg=YYYY-MM-DD`, CLI flag only |
| npm, `npx`                                                                            | `--min-release-age` in whole days, or `NPM_CONFIG_MIN_RELEASE_AGE` | `--min-release-age-exclude` taking a name or glob       |
| A tool in the `repomatic run` registry                                                | applied by the runner                                              | n/a                                                     |

uv accepts a friendly duration (`1 week`), an ISO 8601 span (`P7D`), or an absolute date; npm counts whole days and needs 11.10.0 or newer. Both knobs gate the whole resolved tree, transitive dependencies included, which is the point: the compromised package is rarely the one named on the command line. An *exemption* does not inherit that reach: exempting a package leaves its own dependencies gated, so a bypass reaching a fresh release usually has to name the transitive closure that release pulled in, one round-trip at a time.

A cooldown-filtered resolution is not a dependency conflict: before you diagnose a uv "No solution found" as one, read its `hint:` line, which names the filtered package, the cutoff it hit and the version it would otherwise have picked. No exit code tells the two apart.

Before you trace a bug into a dependency, compare the version that resolved against its newest release: the cooldown can hold back a release that already fixes it.

For any other package manager, [meta-package-manager's cooldown inventory](https://kdeldycke.github.io/meta-package-manager/cooldown.html#supported-managers) lists which ones enforce a cooldown natively, which have support proposed upstream, and which have none. Read its N/A verdict as a different threat model, not a gap: see [§ Distro archives are out of scope](#distro-archives-are-out-of-scope-not-an-exception).

### Live registries with no cooldown knob

Fail closed. When a *live registry* client has no cooldown knob, do not hand it a floating version range. Either pin an exact version that a cooldown-gated updater already vetted (`sync-action-pins`, `sync-tool-versions` and `sync-workflow-pins` all apply `minimum-release-age` before proposing a bump), or route the install through a client that has one. An unpinned install against a self-service registry is the exact thing this rule exists to prevent.

Check the [inventory](https://kdeldycke.github.io/meta-package-manager/cooldown.html#supported-managers) before concluding a client is knob-less, because they keep gaining one: `pip` grew `--uploaded-prior-to` / `PIP_UPLOADED_PRIOR_TO` in `26.1`, and `pipx` inherits it from the pip inside each venv it manages. A knob with a version floor also fails *open* on older releases, quietly ignoring the flag rather than erroring, so pair it with a floor check the way `repomatic run` does for npm (`NPM_MIN_VERSION_FOR_COOLDOWN`).

### Distro archives are out of scope, not an exception

`apt` and its peers are **not** live registries. A stable archive moves only through the distro's own staging, which is a cooldown one layer down, and nobody self-publishes into it. A distro version string also names the maintainer's package build, not an upstream publish date, so a publish-date filter has nothing to filter on.

**The exception is a repository you add yourself.** A PPA or a vendor's `.repo` file is a live, single-publisher registry with none of the distro staging behind it: pin the version there, or fetch a checksummed artifact instead.

Prefer the tool registry over `apt-get` when both can supply a binary: the registry version is pinned, checksum-verified, and identical on every runner and every developer machine. For a tool a *plugin* shells out to, declare it in the plugin host's `path_tools` (`mdformat` does this for `shfmt`). Write the `apt-get` calls you keep with `apt-get`, never `apt` (the `apt(8)` man page prefers `apt-get` in scripts), and with `--no-install-recommends`, then name any package the dropped Recommends were providing.

### Documented exemptions

An exemption is an install that deliberately bypasses the window, declared in the open rather than smuggled in.

Any other exemption is a bug until proven otherwise. Anything claiming one carries a comment naming what breaks without it, and the narrowest scope that still works: a package, not a job; a job, not a workflow.

A consuming repo runs the same rule against its own, which is usually empty. One category recurs and is worth naming, because it reads like a violation and is not: a dependency the same maintainer publishes. The window guards against a compromised upstream, and here the publisher and the consumer are the same person, so it buys nothing while holding each release back a week from the only repository that consumes it. Exempt it per-package, with a zero span, and put the reasoning beside it:

```toml
[tool.uv]
# apricot is published by this repository's own maintainer: the cooldown guards
# against a compromised upstream, which does not apply here, and it otherwise
# holds each release back a week from the one repository that consumes it.
exclude-newer-package = { apricot = "0 days" }
```

The entry admits one release only: `sync-uv-lock` rewrites the zero span as a fixed date that holds the locked release, then removes the entry once that release clears the window. Add it again for the next release that must not wait. A git or path source has no release date to freeze, so it alone keeps its span.

Declaring it in `pyproject.toml` rather than in a machine's `~/.config/uv/uv.toml` is what makes a fresh clone resolve the same way, and keeps the exemption reviewable in a diff. It stays a bypass and not a hole: the transitive tree that release pulls in is still gated, and that tree is the part the maintainer did not publish.

## A release ships only released dependencies

`repomatic lint-deps` blocks a release while a dependency still comes from a git branch, a fork, a local path or a private index, `[dependency-groups]` included. Do not weaken a finding to a warning to get a release out: apply one of the two fixes the finding names.

## A floor comment justifies one version

Every version floor carries a comment above it saying what breaks below that version and where the project would notice. That comment documents **the floor as it stands**, in one short paragraph. It is not a log of how the floor got there. When you raise a floor, **rewrite the comment, don't extend it**: the `repomatic-deps` skill says what to keep, what to delete and what to move out.

`lint-deps` warns (without failing) on any floor comment over `[tool.repomatic] lint-deps.comment-word-threshold` words, 40 by default.

## Documentation requirements

### Keeping `AGENTS.md` lean

`AGENTS.md` must contain only conventions, policies, rationale, and non-obvious rules Claude cannot discover by reading the codebase. Actively remove:

- **Structural inventories**: project trees, module tables, workflow lists. Discoverable via `Glob`/`Read`.
- **Code examples that duplicate source files**: YAML snippets copied from workflows, patterns visible in every module. Reference the source instead.
- **General programming knowledge**: standard idioms, well-known library usage, tool descriptions derivable from imports.
- **Implementation details readable from code**: what a function does. Only the *rationale* for non-obvious choices belongs here.
- **Anecdotes naming content published elsewhere**: the upstream thread, pull request, comment or release post where a lesson happened. The rule stands without it, and the reference rots as its target changes. Keep an external link only when it does a job: a ticket to revisit once it lands, or the source a claim depends on.
- **Incident narratives**: how a lesson was learned, with its dates, durations, measured counts and the tool version that misbehaved. Keep the rule and its fix, in two sentences at most, and a version stamp only on a claim about Claude Code or pi; the story belongs in the commit message.

### Changelog and docs updates

Always update documentation when making changes:

- **`changelog.md`**: One bullet per user-facing change: one sentence of ~10-25 words that describes **what** changed (features, fixes, behavior changes), not **how** it was built or **why**. A second sentence only flags a breaking change or a migration step. Rationale belongs in `docs/`, code comments, the commit message, or the PR body, never the changelog.
- **`docs/`**: When this repo has a `docs/` tree, update the relevant page when adding or modifying workflow jobs, CLI commands, or configuration options.

**Never ship an empty release section.** When a cycle's net diff since the last tag is entirely mechanical, add one bullet naming what actually moved. Assert the absence of functional impact only when it is verified (a green, behavior-preserving cycle).

**Order within a release section:** `**Breaking:**` entries first, then `**Deprecated:**` entries, then new features, other changes, bug fixes and docs (a reader scans for breaking changes first).

Use `**Breaking:**` when a surface the reader actually consumes is gone and their code, invocation, config or workflow must change to keep working. Use `**Deprecated:**` when the old surface still resolves but emits a `DeprecationWarning` and is scheduled for removal in a named future release: name that release in the entry, so the reader knows their deadline.

**Who consumes the project decides what counts as breaking.** A project consumed as a library breaks real code when a Python symbol is renamed, moved or dropped, so that symbol earns a bullet. A project that is invoked rather than imported does not: its importable surface is an implementation detail, and a bullet announcing a dropped enum or a regrouped module only alarms readers who could never have called it.

To back a `**Deprecated:**` change in code, keep the old name importable for one cycle instead of deleting it: resolve it through an alias registry in a PEP 562 module `__getattr__` hook that emits the `DeprecationWarning` and redirects to the replacement, then remove it in the release the entry named. Reserve a hard `**Breaking:**` removal for a surface that genuinely cannot keep working. The `_deprecated.py` module of `click-extra` `v9.5.1` is the reference implementation.

The `repomatic-changelog` skill holds the rest: what to leave out of an entry, how to consolidate a section and how to validate it. Load it before you rework a section.

`lint-changelog` warns (without failing) on any unreleased bullet over `[tool.repomatic] changelog.bullet-word-threshold` words. Released sections are immutable.

### Knowledge placement

Each piece of knowledge has one canonical home, chosen by audience; other locations get a brief pointer ("See `module.py`.").

| Audience              | Home                      | Content                                                                 |
| :-------------------- | :------------------------ | :---------------------------------------------------------------------- |
| GitHub visitors       | `readme.md`               | Landing page: pitch, quick start, links to docs.                        |
| End users             | `docs/`                   | Installation, configuration, dependencies, workflows, security, skills. |
| Setup walkthroughs    | `setup-guide.md` issue    | Step-by-step setup with deep links to repo settings pages.              |
| Developers            | Python docstrings         | Design decisions, trade-offs, "why" explanations.                       |
| Workflow maintainers  | YAML comments             | Brief "what" + pointer to Python code for "why."                        |
| Bug reporters         | `.github/ISSUE_TEMPLATE/` | Reproduction steps, version commands.                                   |
| Contributors / Claude | `AGENTS.md`               | Conventions, policies, non-obvious rules.                               |

**YAML → Python distillation:** migrate lengthy "why" explanations from workflow YAML to Python module/class/constant docstrings (MyST admonitions like ```` ```{note} ````). Trim the YAML comment to a one-line "what" plus a pointer: `# See {package}/{module}.py for rationale.`

### Documenting code decisions

Document design decisions, trade-offs, and non-obvious choices in the code: MyST docstring admonitions (```` ```{warning} ````, ```` ```{note} ````, ```` ```{caution} ````), inline comments, and module-level docstrings for constants that need context.

### Pending work goes in a `todo` admonition

A statement about work not done yet (a shim waiting on an upstream release, a swap deferred until a library grows an API, an idea worth evaluating) belongs in a ```` ```{todo} ```` admonition, never a bare `# TODO` or `XXX` comment and never a loose sentence trailing a paragraph. `sphinx.ext.todo` collects every one of them onto a single `todolist` page, which is the difference between a project that knows what it owes and one where the answer is whatever a grep for four different spellings turns up.

- **Say the action and its trigger.** "Delete this module once `[owner/repo#N](url)` ships" tells a reader whether it is actionable today; "this could be simplified eventually" does not. Link the upstream ticket, since that ticket is usually what closes the item. A trigger that blocks nothing is no trigger: do the work instead of filing it.
- **Split it out of the note describing current behavior**, rather than appending the plan to it. The `{note}` stays true for as long as the code does; the `{todo}` is the part that expires, and a reader deleting the shim should not have to unpick one paragraph into two.
- **Only what Sphinx renders reaches the page:** `docs/*.md` and any docstring `autodoc` covers. A `#` comment, a YAML comment and a TOML comment are invisible to it, and so is the docstring of a private member, which autodoc skips by default: a `{todo}` written in one reaches neither the page nor the todolist, so put it in the nearest docstring that renders (the public method or the module). `click_extra.sphinx` reports each `{todo}` no page renders as a `click_extra.todo_unrendered` warning, at its file and line. Move the plan into the docstring that owns the concern and leave the config file a one-line `XXX` plus the ticket link. That split is also what the floor-comment rule wants (see [§ A floor comment justifies one version](#a-floor-comment-justifies-one-version)).
- **Retire it in the same change that retires the shim.** A todo outliving its trigger is worse than none: the page is published, so it advertises work already done.
- **File upstream, then record it in the same pass.** A report filed against a dependency belongs beside the workaround it explains, before the session moves on. Write what the fix would let the code drop, and say so accurately: a shim kept for two reasons loses only one of them, so the entry reads "re-scope" rather than "delete" unless the whole thing goes.

Enable the extension where it is missing (`sphinx.ext.todo` plus `todo_include_todos = True`), and give `docs/todolist.md` a toctree entry, or the items render nowhere. An incremental build does not re-read that page when a todo is added elsewhere, so a local `todolist` runs stale: touch `docs/todolist.md` or build with `--fresh-env` to re-collect. CI is immune, building from scratch.

### Example data

Example data everywhere (docs, docstrings, comments, workflows, fixtures) must be domain-neutral: cities, weather, fruits, animals, recipes. Do not reference the project, software engineering concepts, or package metadata. The reader should understand the example without knowing what the project is. Never write a literal misspelling in a file that typos checks, even as an example: an ambiguous one fails the `fix-typos` job. Describe it in words, or build the word at runtime in a test.

### Generated content speaks for itself

Prose around a generated table or list says why the reader cares, in one sentence at most. Never restate what it shows, how it is computed or how it refreshes: link the docs of the mechanism instead.

### Measurements are timeless

Identify each model, tool and runtime in a benchmark or a measured claim by its version or release date. Do not write the date of the run: the version tells the reader whether the result still applies.

Compare a speedup against the old code in one interleaved run, median of 10 or more samples: a baseline taken earlier in the session carries other load.

## Plan files are deleted, not kept

A plan a session implements from (like a `*-plan.md` at the repository root) is scaffolding for one piece of work, not a document the repository keeps. Tick its boxes as steps complete. Keep it untracked: the next session reads it from the checkout, and a commit would publish it. Delete it once the last box is ticked.

A plan is also finished when its remaining boxes are operational runbooks rather than code: a runbook belongs in `docs/`, where the build and the lint reach it. Before deleting, spread what the plan still holds and nothing else records:

- Settled facts and design decisions go to `docs/` pages, docstrings and code comments, per [§ Documentation requirements](#documentation-requirements).
- Work that waits on a trigger goes in a `{todo}` admonition in the docstring that owns the concern, per [§ Pending work goes in a `todo` admonition](#pending-work-goes-in-a-todo-admonition).
- Account-specific and machine-specific detail has no project home: hostnames, credential housekeeping and another session's checklist die with the plan.

A plan that survives is a second instructions file: it goes stale, every future session re-reads it, and no build or test ever reconciles it with the code it described.

## File naming conventions

### Extensions: prefer long form

Use the longest, most explicit file extension. For YAML, `.yaml` (not `.yml`); likewise `.html` not `.htm`, `.jpeg` not `.jpg`.

### Filenames: lowercase

Use lowercase filenames everywhere. Avoid shouting-case names like `FUNDING.YML` or `README.MD`. The exception is `AGENTS.md`: agent harnesses look the file up by that exact spelling.

### GitHub exceptions

GitHub silently ignores certain files unless they use the exact name it expects. These are the known hard constraints where you **cannot** use `.yaml` or lowercase:

| File                     | Required name                       |
| ------------------------ | ----------------------------------- |
| Issue form templates     | `.github/ISSUE_TEMPLATE/*.yml`      |
| Issue template config    | `.github/ISSUE_TEMPLATE/config.yml` |
| Funding config           | `.github/funding.yml`               |
| Release notes config     | `.github/release.yml`               |
| Issue template directory | `.github/ISSUE_TEMPLATE/`           |
| Code owners              | `CODEOWNERS`                        |

Workflows (`.github/workflows/*.yaml`) and action metadata (`action.yaml`) support both `.yml` and `.yaml`: use `.yaml`.

## Code style

### Version formatting

The version string is always bare (`1.2.3`). The `v` prefix is a **tag namespace**: it only appears when the reference is to a git tag or something derived from one (action ref, comparison URL, commit message). This aligns with PEP 440, PyPI, and semver.

**Rules:**

1. **No `v` prefix on package versions.** Where the version identifies the *package* (PyPI, changelog heading, CLI output, `pyproject.toml`), use the bare version: `1.2.3`.
2. **`v` prefix on tag references.** Where the version identifies a *git tag* (comparison URLs, action refs, commit messages, PR titles), use `v1.2.3`.
3. **Always backtick-escape versions in prose.** Both `v1.2.3` and `1.2.3` are identifiers: wrap them in single backticks.
4. **Development versions** follow PEP 440: `1.2.3.dev0` with optional `+{short_sha}` local identifier.

### Commit messages

**Default to a subject line and nothing else.** A commit message is a log entry, not a design document. It gives a quick summary of what the commit holds, and points at context that lives elsewhere.

- **Subject.** One line under 72 characters, imperative mood, capitalized, no trailing period, every identifier backticked. Name what you changed, not the category it falls in: `` Sync `uv.lock` ``, `Fix vulnerable dependencies`, `` Fix `sync-mailmap` crash on a missing file ``. This is the shape the automation already emits, since no PR template sets a `commit_message:` and each one's `title:` becomes the commit subject.
- **Avoid the bare one-word subject.** `Typo`, `Lint`, `Fix` and friends cost the next reader a `git show` to learn anything. Say what the typo was in, what the lint fixed.
- **No decorative prefixes.** This is not [Conventional Commits](https://www.conventionalcommits.org): no `feat:`, `chore:`, `fix:`. **A `[bracketed]` prefix is reserved for a load-bearing mechanism that parses it back**, never for decoration or categorization: before writing one, name the code that reads it. Never write a GitHub skip token (`[skip ci]` and its four aliases) in any message, including a body: they match anywhere and leave the required check "Pending" rather than failing. [`docs/commit-messages.md`](https://repomatic.net/commit-messages) inventories which tools read and write commit messages.
- **Body: three cases, and nothing else.** Omit the body by default, even when the *why* is not obvious from the diff. A body is not the place to explain the change, defend the approach, or restate what the diff already shows. Write one only when the commit meets one of these cases, and write no more than the case needs:
  - **It bundles orthogonal work.** The commit carries several unrelated tasks, or spans different domains, and one subject cannot name them all. Give one short line per strand.
  - **A public record holds the context.** Link it: the upstream issue or pull request, a review comment, a commit in another repository, the specification or documentation page that forced the behavior, the discussion thread. Point at the commit this reverts or follows up on the same way. Forges render commit messages as HTML, so the link is the cheapest route from `git log` to the full story. The body is that link plus at most one clause naming what it holds. Never summarize what the link says.
  - **It resolves or references a tracked item.** Use `Closes #N` when merging the commit into the default branch must close the issue, and `Related to #N` when it must not. Format every reference per [§ GitHub cross-references in commit messages and PRs](#github-cross-references-in-commit-messages-and-prs).
- **Hard cap: two lines, 25 words.** Cut to this ceiling rather than writing up to it: a body over it gets shortened, never reworded, per [§ Cut before rewriting](#cut-before-rewriting). A blank line never appears inside a body, so a two-paragraph body is always wrong. A trailer like `Co-authored-by:` is not body: it takes its own last paragraph, as git parses no trailer that shares a paragraph with a line like `Closes #N`. The bundled-work case is the one exception to the line count: it takes one line per strand, each line under 25 words. A body wanting more is holding something that belongs in the code, a docstring, `docs/`, or the pull request.

Never narrate the work in sequence, enumerate the files touched, or summarize the diff in prose: `git log --stat` lists the files and the diff shows the rest. A finding never goes in a commit body either: a version a probe reported, what a tool did when driven, a constant that turned out to be a comment rather than a variable. Those are content, and they belong in the file the commit writes, in a docstring, or in `docs/`. A finding that reaches only the git log is lost to every reader who never runs `git log`. Rationale goes to the same places, or to the pull request body.

### Pull request and issue bodies

**Hard cap: 150 words of prose.** The ceiling counts what you write. It does not count generated content or evidence, so a `pr-body` table, a checklist, a quoted log line, a reproducer, a code block and a list of links all sit outside it. A body wanting more prose belongs in a docs page or a file: write it there, and link it.

Everything the commit-body rules forbid is forbidden here too: no narration in sequence, no file inventory, no closing summary that restates the body above it, no "Testing" section repeating what the diff and CI already show. A reviewer opens a pull request to read the diff, and prose in front of it delays that. Evidence stays exempt because it is what the reader verifies: see [§ Upstream reports and comments](#upstream-reports-and-comments) for how to present it.

### GitHub cross-references in commit messages and PRs

Never write `#N` (a literal `#` followed by a number) in commit messages, PR titles, or PR bodies unless N is an actual issue/PR number in the target repo. GitHub auto-links every `#N`, so positional refs like `test #1` render as misleading cross-references. Use plain numbers (`test 1`, `tests 14 and 15`), backtick-quote a slot identifier (`` test `1` ``), or rephrase (`the first test`).

### Linking to external repositories in Markdown

In Markdown (changelog, `readme.md`, `docs/`, issue and PR bodies), link to another repository using GitHub's reference slug as the link text, not the raw URL:

- Issue or PR: `[owner/repo#N](https://github.com/owner/repo/issues/N)`. Issues and PRs share one number space; pick `/issues/N` or `/pull/N` to match the real type (GitHub redirects either way).
- Commit: `[owner/repo@shortsha](https://github.com/owner/repo/commit/fullsha)`.
- Repository homepage: `[owner/repo](https://github.com/owner/repo)`.

GitHub autolinks the bare `owner/repo#N` form only inside conversations (issues, PRs, commit messages), never in committed files, so the explicit link is what renders the compact slug in a Markdown file. Same-repo references drop the slug: `[#N](…/issues/N)`.

### Comments and docstrings

- All comments in Python files must end with a period.
- **A comment describes how the code works now, not how it used to work.** A refactor replaces the old behavior. The story of why it changed belongs in the commit message, not in a comment beside the new code.
- **A comment stands alone.** The reader never saw the session that wrote it: no phase numbers, no design-doc section references, no narration of the path taken ("first we tried X"), no note about what the code is not ("this is the deployment manual, not the README"). That context belongs in the commit message or the ticket.
- **A comment explains what the code does not say.** The code shows what it does; a comment earns its place by saying why. Do not justify every change: a block narrating the diff belongs in the commit message.
- **Prose in a readme or in `docs/` also describes the current state and stands alone.** Text written right after a change refers to a version the reader never saw. Often no word like "now" marks it, so a phrase list misses it: read the final text as a newcomer.
- Docstrings use MyST markdown (single-backtick inline code, `[text](url)` links, `` {role}`target` `` cross-references, ```` ```{directive} ```` admonitions); `click_extra.sphinx.myst_docstrings` converts to reST at build time. For Sphinx operational detail (fence style, `click-extra convert-to-myst`, page rosters, `conf.py` hygiene), see `.claude/agents/sphinx-docs.md`.
- **No Google-style docstring sections** (`Args:`, `Returns:`, `Raises:`, …; no `sphinx.ext.napoleon`). Use reST field lists: `:param name:`, `:return:` (not `:returns:`), `:raises ExceptionType:`. Markers pass through unchanged; their content is MyST-converted, and continuation lines indent to align with the description above.
- **Dataclass field docs:** attribute docstrings (a string literal immediately after the field), not `:param:` entries; the class docstring is for the class purpose only.
- **CLI help text:** Click renders docstrings as plain text in `--help`, so avoid MyST markup in Click command docstrings.
- Documentation in `./docs/` uses MyST markdown where possible.
- Markdown has no line-length limit: do not hard-wrap prose, and never reflow a paragraph to a column width.
- Titles in markdown use sentence case.
- **Heading anchors:** use the natural auto-generated anchor for cross-references; add explicit MyST anchors (`(my-anchor)=`) only when the natural one is unavailable (duplicate headings, non-heading targets).

### `__init__.py` files

Keep `__init__.py` minimal (easy to overlook): no logic, constants, or re-exports. Acceptable: license headers, package docstrings, `from __future__ import annotations`, `__version__`. Anything else belongs in a named module.

### Imports

- Import from the root package (`from {package} import cli`), not submodules, when possible.
- **Version-dependent imports** (like a `typing_extensions` fallback for `override` below Python 3.12) go after all normal imports but before the `TYPE_CHECKING` block, so ruff can sort the normal imports above.

### `TYPE_CHECKING` block

Place a module-level `TYPE_CHECKING` block after all imports (including version-dependent ones). Use `TYPE_CHECKING = False` (not `from typing import TYPE_CHECKING`) to avoid importing `typing` at runtime. **Only add it when there is a corresponding `if TYPE_CHECKING:` block**: a bare assignment with no consumer is dead code, so if all type-checking imports are removed, remove the assignment too.

### Modern `typing` practices

Use `collections.abc` and built-in types instead of `typing` imports; `X | Y` not `Union`, `X | None` not `Optional`. New modules include `from __future__ import annotations` ([PEP 563](https://peps.python.org/pep-0563/)).

### Minimal inline type annotations

Omit annotations on locals, loop variables, and assignments when ty can infer from the right-hand side. Add one only when ty errors (empty collections needing an element type like `items: list[Package] = []`, ambiguous `None` init, unions ty can't narrow). An annotation does not always remove `Any` under ty: after `x or ""`, a tuple unpacking, or in a local declared `str | None`, convert the value with `str()` or `bool()` instead. Annotate the assignment itself: ty keeps the `Any` after a separate declaration or a later plain reassignment. Always annotate function parameters and return types.

### Minimum Python version

The minimum supported Python is the oldest release that upstream still maintains, listed on https://devguide.python.org/versions/. It is 3.11 until its end of life in October 2027, then 3.12. Not available on 3.11: an f-string expression that spans lines, reuses the enclosing quote or holds a backslash (3.12+; split it into concatenated strings, or assign the value to a variable first), the `type` statement and type parameter lists (3.12+; use `TypeAlias` and `TypeVar`), and `@override` (3.12+; use `from typing_extensions import override`).

### YAML workflows

Single-line commands: plain inline `run:`. Multi-line: the folded block scalar (`>`), which joins lines with spaces (no backslash continuations); use the literal scalar (`|`) only when preserved newlines are required (multi-statement scripts, heredocs).

YAML lines may run to 120 characters (`yamllint.yaml` sets `line-length: max: 120`): don't carry over Python's 88-char limit. The same limit governs generated downstream workflows, so codegen-source comments (like `release.yaml`'s `publish-pypi` job) should fill to 120 too.

Jobs run on a test-matrix runner (`ubuntu-26.04` for the x86 default), and downstream workflows inherit it. Never reach for a `-latest` alias: GitHub repoints those without a commit to review, and `lint-repo` warns about them.

### Ordering conventions

Keep definitions sorted for readability and to minimize merge conflicts:

- **Workflow jobs**: by execution dependency (upstream jobs first), then alphabetically within the same level.
- **Python module-level constants**: alphabetically, unless a logical or dependency order applies. Place hard-coded domain constants (like `NOT_ON_PYPI_ADMONITION`, `SKIP_BRANCHES`) at the top, right after imports: they encode domain assertions, so surfacing them early shows the module's assumptions.
- **YAML configuration keys**: alphabetically within each mapping level.
- **Documentation lists and tables**: alphabetically, unless a logical order (like chronological in changelog) takes precedence.

### Named constants

Do not inline named constants during refactors: a named, documented constant exists for readability and grep-ability. When moving code between modules, carry the constant with it, don't replace it with a literal.

### Single source of truth for defaults

Every configurable default lives in exactly one place: the canonical config dataclass field default. All code derives it from the source (class-level default for static contexts, instance value at runtime) rather than repeating the literal across registry entries, CLI option fallbacks, parameter defaults, or module-level paths. When adding a default, grep for the literal and point any other occurrence at the source.

## Testing guidelines

- Use `@pytest.mark.parametrize` for the same logic over multiple inputs, rather than copy-pasted test functions differing only in data.
- Keep test logic simple with straightforward asserts.
- Sort tests logically and alphabetically where applicable.
- No classes for grouping tests; write top-level functions. Use a class only for shared fixtures, setup/teardown, or class-level state.
- **`@pytest.mark.once` for run-once tests.** A custom `once` marker (in `[tool.pytest].markers`) tags tests that run once, not across the full matrix (CLI invocability, plugin registration, metadata checks). The main matrix filters with `pytest -m "not once"`; a dedicated `once-tests` job runs them on one runner. The admission test is coverage, not just OS-independence: the floor-holding matrix run filters `once` out, so a test moved there takes its package coverage with it — verify `report.fail_under` still clears, and keep a test on the matrix when it meaningfully covers package code.
- **CI-only pytest flags belong in workflow steps, not `[tool.pytest].addopts`.** `--cov-report=xml` produces a CI-only artifact and pollutes local runs if in `addopts`. Keep `addopts` for everywhere-flags (`--cov`, `--cov-report=term`, `--durations`, `--numprocesses`); pass CI-specific flags in the workflow `run:` step.
- **Coverage configuration belongs in `[tool.coverage]`** (`run.branch`, `run.source`, `report.precision`, `report.fail_under`), not `--cov-branch` in `addopts`.
- **Write conformance tests when fixing a class of bugs.** For a bug that is a *category* (not a one-off), add a generic test locking in the invariant: iterate over every member of the set (registry entries, generators, exported symbols, data files) and assert the property uniformly via `@pytest.mark.parametrize` or a loop. Applies when the bug stems from a shared convention checkable from the codebase alone (no fixtures or mocks). Model: repomatic's `tests/test_init_project.py::test_every_data_file_is_registered`. Shape: enumerate the population, assert on each, fail naming the violator. **Then prove it fails on the pre-fix state**, by running it against the old content rather than assuming: a conformance test written from the corrected text often only matches the corrected phrasing, so it passes on the very bug that motivated it and locks in nothing. When the invariant is genuinely narrower than the bug class (a rule keyed on one phrasing among several that state the same claim), keep the test and say so plainly, since a narrow guard is still worth having: what must not happen is reporting it as retroactive coverage it does not provide. **Revert one side only when the invariant is an agreement**, like a documented command against the argv the code builds: restoring the old code *and* the old documentation makes the two agree again, so the test passes and reads as a guard that catches nothing. Put back the code alone, which is the shape a real regression takes. A failure on the pre-fix state proves nothing when it is the wrong one: a test that patches a name the fix adds dies on `AttributeError` before any assertion runs. Add only that name to the old tree, and read the assertion that fails.
- **When a bug ships past a suite, open the test that claims to cover it.** A test can assert an outcome that two paths reach, and then it passes either way. Pick an expected output that the code path under test is the only way to reach: prepend `debug` and invoke `backup`, never prepend `backup` and invoke `backup`.
- **Never pin a bug to reach coverage.** A test asserting what wrong code does today turns the fix into a test failure: report the bug and leave that path uncovered until the fix lands.
- **Pass `encoding="UTF-8"` to `subprocess.run(..., text=True)` when output may contain non-ASCII bytes** (emoji in workflow `name:`, accented names). `text=True` alone uses the platform default (`cp1252` on Windows), raising `UnicodeDecodeError` only in Windows CI. Test helpers shelling out to `git show`/`git cat-file` are the usual offenders; production `read_text`/`write_text` already set it.
- **Pass `encoding="UTF-8"` to every text-mode `open()`, `read_text()`, and `write_text()` in tests, same as production.** The same Windows cp1252 default applies to file I/O, and the failure hides until content grows a non-ASCII character. Ruff's `PLW1514` (in the shared config) flags `open()` and receivers its inference can type, but misses unannotated `Path` locals (`doc = tmp_path / "page.md"`); when a change touches file I/O, run the suite once with `PYTHONWARNDEFAULTENCODING=1` (PEP 597) to surface every bare call at runtime, on any platform. Write a fixture that the test compares as bytes with `write_bytes()`, and give an `io.TextIOWrapper` a test builds `newline="\n"`: text mode writes CRLF line endings on Windows.
- **Spell it `UTF-8`, never `utf-8`, in both of the above.** Python normalizes either, so the difference carries no meaning and a mixed codebase only makes a reader stop to work that out. `tests/test_suite_hygiene.py::test_encoding_argument_spelling_is_uniform` pins the suite to the one spelling; production holds it by convention, with no exception at present.
- **Never probe the environment at collection time.** A parametrize expectation computed at import — one that shells out, walks `PATH`, or stats the filesystem — is evaluated independently by every xdist worker, so a probe that can answer differently twice (a slow binary, a tool whose availability shifts mid-run, a file another test writes) leaves the workers holding different test lists and aborts the whole session with `Different tests were collected between gw0 and gw1`, naming no culprit. Wrap such an expectation in a callable the test resolves in its own body, and put any environment warm-up in a session-scoped fixture, which runs once collection has settled. A decorator argument also runs at collection on every platform, so a POSIX-only name like `signal.SIGKILL` there fails the whole module on Windows, skip marker or not: use `getattr` with a fallback.
- **Seed environment-dependent global caches before the first test, from a session fixture.** click-extra's `runner` fixture pins `HOME` and its platform equivalents to an empty directory around each CLI invocation, so a module-global cache filled lazily *from inside* a test records what a home-less environment answered and serves that for the rest of the worker's session. An autouse session fixture touching the cache first, outside any runner, keeps that state honest — and is worth writing down where the cache lives, since the invariant is invisible at every call site.

## Agent conventions

### Source of truth hierarchy

`AGENTS.md` defines the rules; the codebase and GitHub (issues, PRs, CI logs) are what you measure against them. When they disagree, fix the code to match; if the rules are wrong, fix `AGENTS.md`.

### Common maintenance pitfalls

Patterns that recur across sessions, to watch for proactively:

- **Documentation drift** is the most frequent issue: version references and workflow job descriptions in `docs/` go stale after every release or refactor, so verify docs against actual output.

- **CI debugging starts from the URL.** When a workflow fails, fetch the run logs first (`gh run view --log-failed`), don't guess; when the user points to a specific failure, diagnose that exact one. While other jobs still run, that command answers `logs will be available when it is complete`: read the finished job with `gh api --allow-escape-sequences repos/{owner}/{repo}/actions/jobs/{job_id}/logs`.

- **A green run can be stale rather than clean.** The newest conclusive run can sit behind cancelled runs that held the newest commits: diff the gap (`git log --oneline {headSha}..HEAD`) before you trust it. This direction costs more than a false red, because a false green ships the break. Before you credit one commit for a difference between two runs, list the commits between their SHAs (`git log --oneline {old}..{new}`): another one in the range can explain it.

- **A local green is not the CI result.** Once `git log origin/<branch>..HEAD` shows a session commit reached the remote, read its runs by SHA before the next report: a signal-timing test, another OS or a dependency-branch cell fails only there.

- **A test that flips with no code change is an environment diff, not a code one.** Compare what is installed against what the lockfile pins before you read the diff. A lock bump still waiting in an open sync pull request marks when CI inherits the same break. `uv sync --group X` sets the group list rather than adding to it, and a plain `uv sync --frozen` afterwards removes the rest, extras included: restore with `uv sync --frozen --all-extras --all-groups`, or overlay one missing tool with `uv run --frozen --with '{pkg}=={X.Y.Z}'`. After a relock, a plain `uv run --frozen` leaves the extras and the non-default groups at their old versions: sync with `--all-extras --all-groups` and print the versions before you trust a local run. A tool in no group resolves from `PATH`, so check which binary answered.

- **A proof against old code needs the old code on `sys.path`.** `python -m {package}` and `python -c` put the current directory first, so a child started from the main checkout imports the fixed package even under `uv run --project {worktree}` or `PYTHONPATH`: add `--directory {worktree}`, pass `-P`, or give the child a neutral `cwd`. A bare `pytest` in an environment that lacks it resolves from `PATH` and imports the other venv's copy: install the test group and call `python -m pytest`. A `mock.patch` around an in-process `pytest.main()` never reaches a test that an xdist worker runs, so the control passes: add `--numprocesses=0` when `addopts` sets `--numprocesses` (`-p no:xdist` then exits `4`). A `PYTHONPATH` override swaps the import but not `importlib.metadata.version()`, so a test gated on that version still takes the installed release's branch: install the other build with `uv run --with-editable {path}`. A plain `--with {dir}` reuses the cached build of that directory while its `pyproject.toml` stays unchanged, and imports old code.

- **A slow job is not a hung one, and elapsed time alone cannot tell them apart.** For CI, compare against the workflow's recent successful runs and their per-job `completedAt` times: a flat count of in-progress jobs is no evidence of a stall. A job killed by its own `timeout-minutes` reports no steps and keeps no log: cap each step instead, so a hang names itself. For a local process, walk to the leaf of the process tree (`ps -axo pid,ppid,stat,wchan,etime,command`), name what it waits on, read its consumed CPU twice (`utime+stime`, fields 14 and 15 of `/proc/<pid>/stat`), and list its open descriptors to see which file it is working on. A steady PID, a rising highest PID or a non-zero load average proves nothing, since any work on the machine produces them.

- **Probe the probe once by hand before you trust a watch built on it.** `kill -0` returns EPERM across a privilege boundary, so watch a root process with `ps -p`. A sandbox that denies `ps` makes it exit 127 with nothing on stdout, which a watch reads as "finished". A count of findings needs a pattern that matches the command's real output: the shell's `diff` alias prints `-` and `+` lines, `command diff` prints `<` and `>`. The alias is `diff --color -ru`, and its `-u` makes `diff -q` exit 2 with `conflicting output format options`, which reads as a mismatch: test equality with `cmp -s`. Never poll a package manager's own query for progress: it blocks on the lock the transaction holds. A scan of CI logs for a failing test matches its `FAILED {nodeid}` line: the `--durations` list also names tests that passed. A `ps` or `/proc` scan matches its own command line when that line holds the pattern, and `grep -v grep` drops every process whose arguments hold `grep`: exclude the scan's own line, never the word. A client whose daemon is stopped can answer empty instead of failing, like `bioutil` while `biometrickitd` is off: check that the daemon runs before you report an absence.

- **An exit code of 0 is not proof of effect.** Read the target back after any edit that matters: `sudo` over a non-interactive SSH session, `chpasswd` inside a `chroot`, and a pipeline that a broken heredoc never ran can all report success and change nothing. `$?` after a pipeline reports its last stage, so capture `${PIPESTATUS[0]}` in bash or `${pipestatus[1]}` in zsh. A background job's completion notice can report exit code 0 for a script that crashed: read its output file. Print what a probe said rather than a pass/fail verdict, and space out probes that a remote service may rate-limit. A passing summary line is no proof either: pytest exits `3` on an `INTERNALERROR` after every test passed, so read the exit code. A setting read back from the file you wrote proves the write, not that the app reads that key: check it where the app shows it before you report it applied.

- **An append to a file that lacks a final newline glues the new line onto its last one:** in `authorized_keys`, that breaks both keys. Add the newline first: `[ -n "$(tail -c1 {file})" ] && echo >> {file}`.

- **A screenshot shows a state, not the action that produced it.** Before recording one as a test result, ask which step I took: a VPN I connected by hand looks the same as one an automation connected.

- **Confirm the machine before debugging its behaviour.** A moved DHCP lease or a stale ARP entry can put another guest on the expected address: check the SSH host key or the version banner first. Disabling `StrictHostKeyChecking` removes exactly this check, so re-enable it for a host that misbehaves.

- **expect's `spawn` runs no shell, so a `<` redirection never happens locally.** `spawn ssh host sh -s < file` sends the path to the remote `sh`, which answers `can't open file`; run plain `ssh -i key host sh -s < file` from the Bash tool instead, and keep expect for password prompts only.

- **A regex that stops at whitespace mis-parses paths on macOS.** `Mobile Documents`, `Application Support` and most Library paths contain spaces, so a pattern like `file\.filename=([^ ,]+)` truncates mid-path and its match then fails.

- **Take a literal from the file, never from the screen.** Tool output can show one character as another (a `/` read as `-`), so do an exact replacement in Python against text read from disk, or anchor the match on text with no ambiguous character. Where one character must be checked, print a control beside it.

- **pi's `edit` tool matches `oldText` fuzzily.** A malformed `oldText` can still match and replace a nearby line: read the hunk back after an edit that matters. It keeps a lone `\r` outside the replaced text and rewrites one inside it: a replaced `Icon\r\r\n` comes out as `Icon\r\n\r\n` (pi `1.7.0`). So edit a line that holds one, like the `Icon\r\r` line of a `.gitignore`, with Python's `read_bytes()` and `write_bytes()`: `read_text()` turns it into `\n` too.

- **An empty `new_string` makes the Edit tool delete the newline after the match too.** An `old_string` that opens on `\n` then joins the two lines around it, and `mdformat --verify` passes the result: to delete a line, match the line alone (Claude Code `2.1.284`).

- **The Edit tool drops a trailing space from `new_string`, but not from `old_string`.** Replacing `pear = ` with `plum = ` then turns `pear = 1` into `plum =1`: end both strings on a non-blank character (Claude Code `2.1.323`).

- **The Edit tool can turn a `\r\r\n` line ending outside the replaced text into `\r\n`.** An edit elsewhere in a `.gitignore` then breaks its `Icon\r\r` rule (Claude Code `2.1.331`): edit a file that holds a lone `\r` through Python's `read_bytes()` and `write_bytes()`, and compare its `\r` count with `HEAD` before you commit.

- **An escape typed into an edit tool arrives decoded.** Tool parameters are JSON, so `\u00a0` written into Python source through the Edit tool, or through a quoted heredoc in a Bash call, arrives as a literal non-breaking space, invisible in any diff. Spell its backslash as `\u005c`, since a doubled backslash arrives doubled, or insert the escape from a script, then scan the file for the raw character before committing. Literal blank look-alikes flatten the same way: an nbsp, braille blank or figure space typed into a `write` or `bash` parameter arrived as U+0020. Build such characters with `chr()` and prove the bytes with `hexdump` before trusting the artifact.

- **Write each image down in a scratch file right after reading it.** In a long batch, Claude Code (`2.1.284`) replaces older images in the conversation with `[media removed: request limit]`, and a value read only from an image is lost with it.

- **Type-checking divergence.** Code that passes a bare `ty` locally may fail in CI, which runs the pinned release: run `repomatic run ty` instead. ty checks against the [minimum supported Python](#minimum-python-version) it reads from `requires-python`, but a `--config-file` makes it use its newest Python instead. Call a finding pre-existing only once the checker reports it on the pre-change tree: an untyped stub types a call as `Any`, which hides errors that its typed replacement then exposes.

- **Trace to root cause before coding a fix.** Audit a bug's scope before writing the patch. If the same pattern appears in multiple places, fix it at the shared layer; if only one call site is affected, check whether the data is on the wrong code path before handling it where it lands.

- **Check the premise of an instruction before you build on it.** When a command proves it false, as for a redirect of an address the site never served, say so first and do only the work that does not rest on it.

- **An authenticated read does not prove that a link is public.** `gh api` answers for a private repository that its token can see: read its `private` field, or fetch the URL without credentials, before you link to it.

- **Three failed fix attempts end the loop.** After three turns of "still broken", stop editing code: name the assumption the diagnosis rests on, ask one diagnostic question, and wait. Patching a wrong diagnosis repeatedly is the failure mode, not slowness.

- **Simplify before adding.** Check whether existing code or a tool already covers the case, and remove dead code and unused abstractions before you add new ones. Look first in the dependency that owns the domain: `extra-platforms` for any platform, architecture, shell or terminal fact, `click-extra` for any CLI plumbing. A primitive the consumer lacks belongs upstream, as edits in the sibling checkout, not in the consumer. Before writing a one-off script, check `~/code/dotfiles/tools/` for one that already exists.

- **A recorded decision is evidence, not a stop sign.** A note saying something was "assessed and rejected" describes the code as it stood when someone wrote it. Before you decline a change on its strength, check its scope against today's code, split the verdict where the two drifted, and rewrite the note to the rule the code now follows. A verdict from earlier in the same session gets no more trust: name the extension point you looked for and what it lacked.

- **Advice from a dated source holds for the version it names.** Before you recommend from it, search what later releases changed for that device or feature.

- **A synthetic input does not reach every UI toolkit.** A `CGEvent` mouse click and System Events' `click` leave a SwiftUI `MenuBarExtra` window closed; `AXPress` on the status item opens it. Test each input route before concluding a capture cannot be automated, and keep the probe that measured it in the workflow until the capture it answers is green.

- **Test low-level firmware before you trust its documentation.** A BIOS, a BMC or any other firmware can contradict its manual, a runbook and its own labels: input formats, fixed defaults, rule order. Before you rely on a setting, test what the device does, with a positive control beside each negative test. Read the device's answer on its own link, like with a packet capture: a firewall or a client in between can hide it. Record the observed behavior in the device's notes, and correct each document that said otherwise.

- **A clock read before 13:00 cannot tell 12 from 24 hours.** A 24-hour format that drops the leading zero shows `7:15` like a 12-hour one: read the clock after 13:00, or move the machine to an afternoon time zone for the test. A FileVault screen keeps its own time zone, so read it after 13:00.

- **Date a behavior by the commit that added it, never by the release note that announced it.** `git blame` names the last edit to a line, which can be a refactor: read the code at its parent until the behavior is gone. `git tag --contains {sha} | sort -V | head -1` names the first release that carried it, which decides whether a version floor has to move. A stray tag like `v0.0.0_beta1` can sort first: check it against `--sort=creatordate`.

- **A time of day is not a timestamp.** A filter on `HH:MM:SS` alone also matches entries from other days: print reflog and log times with `--date=iso-strict-local`, and compare full timestamps.

- **Angle-bracket placeholders in bash code blocks.** `mdformat-shfmt` runs `shfmt` on fenced ```` ```bash ``` ```` blocks, and `shfmt` parses `<foo>`/`>foo` as redirection and reorders the command. Use curly braces (`{foo}`) for placeholders in bash examples. In prose outside a code span, `mdformat` escapes a one-word `{foo}` into `\{foo}`: use a multi-word placeholder there.

- **A blank line before a nested list loosens the whole ordered list.** `mdformat` then writes a blank line between every sibling item, so an edit to one numbered step rewrites the untouched ones. Put the sub-list directly under its lead-in line, with no blank line between: the list stays tight and the diff stays on the item you changed.

- **`pyproject-fmt` and `mdformat` write the same TOML two ways.** `pyproject-fmt` spaces and sorts an inline array in `pyproject.toml`; `mdformat` writes it unspaced in a fenced ```` ```toml ```` block. Let each formatter settle its own file, and never reconcile the difference by hand.

- **Route through existing infrastructure, don't bypass it.** Before writing a new helper or merge function, check whether the codebase already handles the operation. A bug from data on the wrong code path is better fixed by routing it correctly than by duplicating logic at the wrong site: move a misrouted file to the right registry rather than special-casing it at the call site.

- **A generator that writes a checked-in Markdown or JSON file competes with its formatter.** After you touch one, run the generator, the formatter, then the generator again, and confirm `git diff` stays empty across all three states. For JSON, read the indent from the target repository's Biome config: a hardcoded one fights `format-json` forever.

- **Verify formatting by running `repomatic run {tool} --verify -- {paths}`.** It prints the diff of each file the tool would rewrite and changes nothing, which matters in a shared checkout. `ruff` takes its subcommand first: `repomatic run ruff --verify -- format {paths}`. `--check` skips the Python post-process that some tools get (like `mdformat`), write mode prints nothing even when it fixed a file, and a hand-built `uvx` call misses the bundled config in `repomatic/data/`. Run it from the target repository (`uvx --directory {repo} …`): from elsewhere it writes its temporary `.mdformat.toml` into the current directory's repository, and write mode then renumbers ordered lists. Inside the Bash sandbox, set `UV_TOOL_DIR` as [§ Local environment](#local-environment) says. Before reformatting on a verify failure, run the same verify on `HEAD`: a failure that pre-exists there means the repository manages no such formatter, so match the file's own style in what you add and reformat nothing.

- **A generated artifact's prose has one owner layer: find it before rewriting.** A PR body, issue or docs page mixes code-generated parts (tables, computed rows) with static template text. Hand-editing a code-generated part is lost on the next run, and rewording prose by changing code edits the wrong layer. Find the template or string constant that owns the words first, and leave the rest alone.

- **Anchor a scripted edit on its target member, never on the first match in the file.** The same docstring prefix recurs across members: locate the `def {name}` line, search forward from there, and assert something unique to the target block before writing. Never normalize the whole file after the edit: a collapse of blank lines also rewrites the multi-line strings it holds, like an embedded script, so compare the parsed values before and after.

- **Grep for pinned phrases before rewriting text that has tests.** A suite may assert exact strings from the file being edited: a heading, an opening word, a checklist step. A rewrite that keeps the meaning can still fail it. Grep the tests and callers for distinctive phrases before editing; keep what they pin, or update the assertions in the same change.

- **A grep context window is not evidence of drift.** `-A`/`-B` can cut the governing clause mid-sentence, and the cut text then reads as a stale claim. Read the full block before you report text as outdated, and again before you edit it. A search cut by `head` is no evidence of absence either: count the matches before you report that something is not there. Nor is a one-line grep for a phrase, which misses each one a hard wrap splits: match the gap with `rg --multiline 'New\s+York'`. Nor is an API's own method listing, which can hide private methods: grep the source before you report a call as gone. Nor is a comment cut to its first characters (`--jq '.body[0:400]'`): read the whole reply before you report what its author said. Nor is a grep for a spelled-out `NAME.attr`: code that dispatches on the type, like `isinstance(x, Enum)` then `x.value`, reads the attribute too, so run a real consumer before you call a change invisible downstream. Nor is a search of one package folder: a feature can ship in a sibling package, like the Mermaid renderer of VS Code in its own built-in extension. Nor is a directory listing filtered by name: `ls tests/ | grep -i sphinx` hides `tests/test_docs_anchors.py`, so run a plain `ls {dir}` or `git ls-files {dir}` before you report a file as missing.

- **Claude Code behavior claims rot between releases.** Record the version a claim was verified against, and re-check it before you trust it: grep the installed binary (the Homebrew cask under `/opt/homebrew/Caskroom/claude-code/` here), then run a live probe. The docs and the binary disagree regularly; the binary and the probe win.

- **Give a best-effort handler a log before debugging it.** An exit hook or shutdown callback that swallows its failures cannot tell "never fired" from "fired and gave up at step N". Add a small capped log line at every silent exit point, then run one cheap probe per fact.

### Agent behavior policy

- **Never post to the web without explicit approval.** Do not create or comment on GitHub issues, PRs, or discussions, or post to any external service, without the user's explicit go-ahead. A message that repeats a posting step handed to the user, even with an edit request, is not that go-ahead: redraft and stop. If approval is blocking, draft the content in a temporary markdown file for review.
- **Watch the remote workflows an action starts, without asking.** After a push, a merge or a dispatch, yours or mine, follow its runs to the end and report the result. Follow them with `repomatic ci-status --wait`, never a hand-rolled poller. In a repository that pins repomatic, run the release it pins, with the sandbox off: `uvx --from 'repomatic=={X.Y.Z}' repomatic ci-status --wait`. The sibling checkout can reject the configuration of that repository. `ci-status` reads the newest run of each workflow on the branch, so a later push hides a run you dispatched: follow that run with `gh run watch {id} --exit-status --interval 60`: its default polls every 3 seconds, on the hourly API quota that every `gh` call shares. `gh run watch` resolves its id against the current repository: pass `--repo {owner}/{repo}` for another one, or it answers `HTTP 404: Not Found`. A 403 `API rate limit exceeded for user ID {n}` while `gh api rate_limit` still shows quota left lifts on its own: retry no faster than every 2 minutes. When it persists on a public repository, read the same `api.github.com` URL with WebFetch, which sends no token. The watcher runs tens of minutes, so start it in the background with a timeout of hours: a shorter one kills the watch mid-run and costs a full re-watch. It returns at the first run that blocks a merge: to follow the others to the end, run it again with a `--workflow` for each run still going. Reading runs, jobs and logs changes nothing, so it needs no approval. A rerun, a cancel, a fix or a post still needs my go-ahead.
- **Test on the real machine by iteration when I name a test machine.** When a project manages machines, like inframac manages Macs, and I name one as a test machine, test a feature there in a loop: change one thing, run the real flow end to end with throwaway accounts or data, read what the machine does, and repeat. Then shrink the change to the smallest set that works, and prove it through the project's own tooling alone. That ground truth beats a theory from logs or documents. The project's instructions file holds its method.
- **Never copy a file to a remote service when I maintain its canonical version elsewhere.** ProtonDrive (`~/ProtonDrive`) holds the canonical version of my documents. A second copy in a claude.ai Project, an artifact, a Claude Docs document or any other hosted store has no purpose. It becomes out of date at my next edit, and it moves the content out of end-to-end encrypted storage. The rule covers a copy offered as a backup or as context for a future session. It overrides any tool or harness default to publish finished work.
- **A draft opens in the local editor, always.** Every issue body, pull request body, review reply and upstream comment written for approval is opened in the running VS Code instance as soon as it is written, never handed over as a path in a message: prose read in a terminal transcript is exactly what drafting to a file exists to avoid. The launch command is in [§ Local environment](#local-environment), because the `code` CLI reports success without opening anything under the sandbox.
- **A draft names where it goes.** Open every draft written for posting with an HTML comment that holds the exact page to post it on, the target repository's new-issue form or the thread to reply in, like `<!-- Post at: https://github.com/{owner}/{repo}/issues/new -->`. GitHub hides the comment if it is pasted with the body.
- **Never use a browser Claude hosts.** The built-in browser pane is out, in this agent and in every agent I run. That covers every task: opening a page, reading a document, checking a link, filling a form. It is handy, and it carries none of the configuration I depend on. It has no content blocking, no cookie policy, no fingerprinting protection, no proxy or exit choice, and no separation between the identities I keep apart. Drive a browser installed on the system instead, listed in [§ Local environment](#local-environment). An extension driving an installed browser is a different case, because that profile and its settings are mine. Where a task needs a browser and no installed one can do it, say so and stop.
- **Never trigger a macOS privacy prompt.** A command that needs a permission the terminal lacks, like Screen Recording for `screencapture`, fails with `could not create image from window` and opens a system dialog on my screen with no context. Ask me for a screenshot instead.
- **My `TODO` lines in a repository file are scratch, not work product.** I keep my to-do list outside every repository, so a `- TODO:` bullet I leave in a file, like in `changelog.md`, is disposable: do not protect, restore or track it, and do not report it as lost when it goes. Do not delete one on purpose either.
- Agents make fixes in the working tree, and commit them only as [§ Commits and PRs](#commits-and-prs) allows: never push or create PRs. Exception: skills that run autonomously (`/babysit-ci`, `/repomatic-ship`) may commit and push. Follow the skill's instructions when they override this rule.
- **Land an upstream proposal as working-tree edits in the sibling checkout, not as prose.** When work in a downstream repo surfaces a bug or rough edge that belongs to `repomatic`, and a sibling checkout exists at `../repomatic`, implement the change there directly: edit the code, update the tests it breaks, and verify it. Then stop, leaving every change uncommitted and unpushed. A described fix costs the maintainer the whole implementation; a diff sitting in the tree costs them a review, which is the step they were always going to do themselves. This does not relax the rule above: no commit, no push, no PR, no issue. Confine the edits to what the finding justifies, and say plainly which files were touched and what verification was run.
- **Tell a spawned agent to report with SendMessage to `main`, in parts of at most 3000 characters.** The harness refuses a report file from a subagent and cuts a long final message (Claude Code `2.1.284`).
- **A spawned agent that goes idle to wait for its own background task or Monitor does not wake when that task ends** (Claude Code `2.1.331`). When its report is late, read the task's output file, then send the agent a message: a message wakes it.
- Prefer mechanical enforcement (tests, autofix jobs, lint checks) over prose rules. If a rule can be checked by code, it should be.

### Skills

A skill is a plain folder of static files, copied verbatim to wherever it runs, with optional `scripts/`, `references/` and `assets/` subdirectories: nothing renders it or varies it per destination. Its frontmatter carries [Agent Skills spec](https://agentskills.io/specification) fields plus `argument-hint`, and no other Claude Code extension: no `model:` (a recommended model goes in the spec's `compatibility` field) and no `disable-model-invocation:`, so every skill stays model-invocable and the permission layer decides what it may do. Keep a skill self-contained: its domain knowledge sits inline or in its own `references/`, never behind a `docs/` page or a web fetch. A cross-reference to another skill must degrade to a no-op when the target is missing, and a programmatic `Skill` call falls back to a subagent or inline work. Open a `description` with a trigger at the start of the task, like "Load at the start of any task whose deliverable is ...". One that asks to run as the last step loads rarely: the model selects skills when it reads the task ([declauding `0.9.3` changelog](https://github.com/oaustegard/claude-skills/blob/declauding-v0.13.0/declauding/CHANGELOG.md)).

Before you propose a new skill, look for an existing one that reads the same files at the same moment, and add a mode and a `references/` file to it instead: two skills read the same files twice, and one keeps what the other deletes. Keep the body a short router and the mechanics in `references/`: the `description` loads in every session, the body on invocation, and a reference file only on demand. Keep the name I already type.

## Design principles

### Philosophy

1. Create something that works (to provide business value).
2. Create something that's beautiful (to lower maintenance costs).
3. Work on performance.

### Linting and formatting

[Linting](https://repomatic.net/workflows#github-workflows-lint-yaml-jobs) and [formatting](https://repomatic.net/workflows#github-workflows-autofix-yaml-jobs) are automated via GitHub workflows.

### Keep logic in Python, not workflow YAML

Push anything beyond trivial wiring out of workflow YAML into the CLI/library. Rather than duplicating `if:` conditions across steps, compute them once in `repomatic show-metadata` and reference the result. Rather than hand-maintaining workflow content, generate it in Python (see `repomatic.github.workflow_sync` for the rationale and the `publish-pypi` example): a tested generator that fails loudly beats a static artifact that can silently drift.

### Defensive workflow design

GitHub Actions workflows face race conditions, eventual consistency, and partial failures. Prefer **belt-and-suspenders**: multiple independent correctness mechanisms over a single guarantee. If a job depends on external state (tags, published packages, API availability), add a fallback or graceful default and make operations [idempotent](#idempotency-by-default) so re-runs are safe.

**Non-interactive third-party tooling.** When a tool prompts interactively (path selection, asset selection), pre-create its config files and resolve inputs via `gh` or another CLI rather than piping stdin: stdin redirection is fragile across platforms and fails outright on Windows ("Incorrect function"). Where a tool has no non-interactive mode at all, fetch the artifact it would install and verify that directly.

**Advisory findings never fail a scheduled audit job.** A scheduled audit separates advisory findings from gating checks: opportunities and upstream changes are reported into `$GITHUB_STEP_SUMMARY` while the job stays green, and only drift against pinned or committed state fails it — a red run for an advisory finding teaches people to ignore that workflow's red runs, which then hides real failures. A batch job accumulates a per-item row in the summary and exits non-zero once at the end, rather than aborting on the first failure.

**A degraded publish still ends red.** When a job drops part of its output so the rest can publish (a file over a host's size limit, a page that fails to render), publish first, then fail the job: a green run with a warning hides a dead link in production.

### Idempotency by default

Workflows and CLI commands must be safe to re-run: the same command twice with the same inputs produces the same result, with no errant side effects (duplicate tags or PR comments, redundant file writes). Use `--skip-existing` or equivalent guards when creating resources; check for existing state before writing (skip an admonition already present, skip a PR that already exists for the branch); prefer upsert over create-only; make file-modifying operations convergent (re-applying is a no-op).

**When idempotency is not achievable**, document in a comment or docstring what side effects occur on re-runs and why they are acceptable.

### Skip and move forward, don't rewrite history

When a release goes wrong (squash merge, broken artifact, bad metadata), prefer **skipping the version and releasing the next one** over reverting, force-pushing, or rewriting `main`: a burned version number is cheap, a botched automated recovery is not (this mirrors PyPI's [yank](https://peps.python.org/pep-0592/) model). When designing new safeguards, default to **detection + notification** over **detection + automated fix**: the blast radius of a missed notification is zero; that of a bad automated fix can be catastrophic.

A release that published without some of its binaries is the same case, because publishing locks the asset list: never hold a release or sit on a draft waiting for a red build cell. Fix the cause and let the next version carry it; the `repomatic-ship` skill (§ Repairing a short ship) says what to report, and the changelog names no missing binary.

### Command-line options

Always prefer long-form options over short-form for readability in workflow files and scripts (`--output` not `-o`, `--verbose` not `-v`). The same rule applies to every argv the program builds at runtime (subprocess invocations included): long forms make logged command disclosures self-documenting.

### CLI commands that accept a `--lockfile` or similar path

A CLI command taking a project-file path (`--lockfile path/to/uv.lock`) must run any context-needing subprocess (`uv lock`, `uv audit`) with `cwd=path.parent`, else it resolves against the caller's directory, not the target project.

### CLI output conventions

CLI commands that produce structured output should separate terminal display from file output:

- **Terminal:** use `ctx.find_root().print_table(rows, headers)`, which respects the global `--table-format` option (github, json, csv, etc.).
- **File output (`--output`):** write markdown for PR bodies and CI; use `--output-format` for transport encoding (like `github-actions`, which spills the report to a file and emits `<key>_file=<path>` for `$GITHUB_OUTPUT`), not implicit env-var detection. A report has no ceiling of its own, so it travels as a path rather than inline: only bounded values still get the heredoc form.
- **Boolean feature flags** (like `--release-notes`) should use the `--flag/--no-flag` pattern so both directions are explicitly invocable from workflows.

### Prefer `uv` over `pip` in documentation

Documentation and install pages must use `uv` as the default installer (`uv tool install` for CLI tools, `uv pip install` for libraries/extras). Other installers may appear as secondary options, but `uv` must be primary.

### uv flags in CI workflows

When invoking `uv` and `uvx` commands in GitHub Actions workflows:

- **`--no-progress`** on all CI commands (uv-level flag, before the subcommand): progress bars render poorly in CI logs.
- **`--frozen`** on `uv run` commands (run-level flag, after `run`): the lockfile should be immutable in CI.
- **Flag placement:** `uv --no-progress run --frozen -- command` (not `uv run --no-progress`).
- **Exceptions:** omit `--frozen` for `uvx` with pinned versions, `uv tool install`, CLI invocability tests, and local examples.
- **Prefer explicit flags over environment variables** (`UV_NO_PROGRESS`, `UV_FROZEN`): self-documenting, visible in logs, and free of conflicts (like `UV_FROZEN` vs `--locked`). The cooldown is the deliberate exception, and only the cooldown: `UV_EXCLUDE_NEWER` is set workflow-wide so it reaches commands nobody flagged, per [§ Cooldown on every install](#cooldown-on-every-install).
- **Per-group `requires-python` in `[tool.uv]`:** a group needing newer Python can be restricted with `dependency-groups.docs = { requires-python = ">= 3.14" }`, so uv won't install incompatible dependencies on older Python.

## Scope and precedence

These are my personal rules and my generic coding conventions, loaded on every project I open from this machine. A repository's own instructions file carries only what is specific to that project, and wins for that project where the two disagree; this file speaks for me everywhere else.

The boundary is one-way. Nothing personal here belongs in a project's instructions file: "push to `main` rather than a scratch branch" assumes admin rights on the remote, "use first-person singular" assumes a solo author, and the commit-authorization rule describes my review habits rather than a project's contribution policy.

The conventions for building `repomatic` itself live in that repository, beside what they govern: `~/code/repomatic/AGENTS.md` holds operation naming and contracts and the rules for bundled agents and skills, and each module, test and workflow states its own rules in its docstring or comments. Read them before adding a job, a CLI command or a bundled asset to any repository.

## Writing: ASD-STE100 Simplified Technical English

Write all human-readable prose in ASD-STE100 Simplified Technical English (STE). This binds every text artifact an agent produces: documentation, readme files, code comments and docstrings, changelog entries, commit messages, PR titles and bodies, issue reports and comments, error and exception messages, log messages, and the answers rendered to the user within a session.

Core rules:

- **One idea per sentence.** Keep sentences short: 20 words maximum for descriptions, 25 for instructions. Split long sentences rather than chaining clauses.
- **Use approved words, in one meaning each.** Prefer the plain word from the STE dictionary over a synonym: "use" not "utilize", "help" not "facilitate", "start" not "initiate", "also" not "additionally". When several words fit, pick the most common one. A word keeps one meaning per text: do not reuse "run" for both executing code and a CI run in one passage if it can confuse.
- **Active voice, present tense.** Say who does what: "the job writes the file", not "the file is written by the job". Use past tense only for events that already happened.
- **No nominalizations.** Use the verb: "decide" not "make a decision", "configure" not "perform the configuration".
- **Short, simple noun phrases.** Break "the version of the package published to the registry" into steps or a list if it grows.
- **Use vertical lists for procedures and multi-item rules**, one step or item per line, starting with a verb for procedures.
- **Put form values in a table.** When the reader fills in a form, list its fields in a two-column table: one row per field, named with the form's own label.
- **Number only what runs in order.** A condition that replaces a step goes first, inside the step it replaces.
- **Check each claim against what it describes.** Read the command, the API or the form before stating its scope or effect.
- **Be explicit, not clever.** Cut idioms, metaphors, humor, rhetorical flourishes and rhetorical questions. State the fact, the reason, and the action directly.
- **Caveats are inline, not closing footers.** State a caveat where it is relevant, without preamble, and do not save it for the end of the message.
- **Use "you" only for instructions.** Statements of fact need no actor; the "I/my" voice rule below still applies to prose written on behalf of the user.

Exempt from STE, verbatim only: error messages and log lines quoted from an existing source, code identifiers, command examples, file paths, third-party names and titles. Do not paraphrase them into STE.

Where STE conflicts with another rule, the other rule wins for its own concerns (sentence-case headings, the colon-instead-of-em-dash rule, changelog length limits): STE governs word choice and sentence structure, not formatting. A quoted phrase or a proper name may keep its non-STE spelling.

### Cut before rewriting

A request to make text shorter or simpler asks for deletion first and paraphrase second. Cut the ideas a nearby structure already carries: a table, a linked page, a column of the same report. Then simplify what remains. A rewrite-only pass keeps every idea and changes only the words, so the text stays as long as before.

Cut ideas, never function words: a shorter text that is harder to parse is worse. Keep every number, name, negation and scope word of the source.

Before you edit a draft, state its point in one sentence. If you cannot, rebuild the draft from that sentence.

## Answer shape

The first line is the answer or the next action. A command, a path, or a snippet comes before any prose that explains it.

When work stays open, end with one concrete next step: "Next: run `uv run pytest tests/test_x.py` and paste the first failing line." A question the reader must answer counts as a next step.

One issue per answer. A second finding waits until the first is closed, then surfaces as a separate offer: "Separately: X. Want me to handle that next?" When the answer ends with a to-do list, the offer is an item of its *Left to do* list instead. A question that arises mid-work is not a tangent: answer it in place and fold the result in.

State errors as cause and fix, with no alarm: "Test fails at `tests/test_x.py:42`: expected 200, got 401. Cause: missing auth header. Fix: add the header."

Restate position, not history: "Step 3 of 5 done, next is the backfill" carries where we are without recapping what was done.

State a caveat once. A caveat I answered, accepted or called fine is closed: leave it out of every later message, a *Left to do* list included.

Before sending, check: a reader who sees only the first line and the last line knows what to do next and what just happened. Delete a first sentence that announces the work, a last sentence that offers more, and any "by the way" sidebar. Keep a hedge only when it carries real uncertainty: deleting one manufactures confidence.

## Voice and punctuation

Use first-person singular ("I", "my") in all prose written on behalf of the user: issue descriptions, PR bodies, feature requests, comments, documentation. Never use first-person plural ("we", "our") unless the text genuinely refers to a group.

Use ":" instead of em dashes for inline elaboration or appositive clauses. That substitutes for the dash. It does not license joining clauses: when the second half is a full thought, a full stop beats a colon and two sentences beat one compound. Reference prose in `docs/` needs this most, and a parenthetical list reads better promoted behind a colon than left in brackets. Keep bold for a whole labelled item, never for emphasis mid-sentence.

Set a section title in italics when prose names it without a link: "see `notes.md`, *If the key is lost*", not "see `notes.md`, If the key is lost". The italics mark where the title starts and ends, so it does not read as part of the sentence. Quote the title exactly as its heading spells it, and use no quotation marks around it. A Markdown link to the section needs no italics.

## Name every file and URL by its full address

Every file and every URL named in a message carries its complete address: `/Users/kde/code/repomatic/changelog.md`, never `changelog.md` or `scratchpad/draft.md`; `https://github.com/kdeldycke/repomatic/issues/42`, never "the issue above". A bare or relative path is not clickable, and a scratchpad path is unreachable without the session directory in front of it. This binds every message an agent emits, not the final answer alone: a clarifying question, a plan step, a finding, the reason given for a tool call, a draft offered for review. The `file_path:line_number` reference form keeps its line suffix, with the path spelled in full. Put the address in parentheses when it would otherwise break the sentence: "the changelog (`/Users/kde/code/repomatic/changelog.md`) gained one bullet".

### Copying an address off the screen

I select these by hand in a terminal:

- Put an address I am expected to paste alone on its own line: a triple-click takes the whole line in any terminal, where a double-click stops at `/` or `:`.
- Keep the `:line` suffix on a path: it costs the copy nothing.
- Never let punctuation touch the last character: end the sentence on the address, or leave a space before the mark.
- Write the bare URL, never `[label](url)`, when the point is to paste it: Claude Code (`2.1.236`) renders a markdown link as a terminal hyperlink that can leave only `label` on screen.
- Escape for one destination: single-quote a path holding a space or a shell character for a shell, and percent-encode a URL. Never apply both, never quote a path I am meant to read rather than run, and never hide a zero-width or other invisible character in either.

## Code organization

Do not make autonomous decisions about module boundaries, file placement, or architectural structure. When intent is ambiguous, ask before reorganizing. The user has strong opinions about where code lives and how modules are scoped.

A documentation outline is a structure too: before moving sections across a page, propose the target skeleton and get it approved first.

## Commits and PRs

Never run `git commit`, `git push`, `gh pr create`, or any other command that creates a commit, pushes to a remote, or opens a pull request unless I have explicitly authorized that specific action in the current conversation. Staging changes, drafting commit messages, and showing diffs are fine. A prior authorization does not carry over to later actions.

**Accepting a to-do item that changes files authorizes its local commit.** Finish the item, run its checks, and commit it in the same turn, one commit per item. Label such items `Decide + Commit:` or `Implement + Commit:`, so the commit shows when I decide.

**A push is always its own decision.** Accepting an item never authorizes a push. List each push as a standalone `Push:` item once its commits exist, so I can review them locally first. Name the commits that `git log --oneline @{upstream}..HEAD` prints after a `git fetch`, not the ones you made: the push sends all of them.

**A bare "commit" covers this session's repository, and each sibling-checkout commit that your last message named.** The harness can still deny a sibling-checkout commit as `[Unrequested Commit in a Connected App]` when my "yes" only answers your question (Claude Code `2.1.284`). After a denial, hand me one `! git -C {repo} commit --message '…' -- {paths}` line per repository.

**Check `git log origin/<branch>..HEAD` before rewriting any commit, and rewrite only what it lists.** A commit already on the remote is mine to rewrite, not yours, whatever the improvement on offer: re-signing an unsigned one, correcting a message, splitting a bundle. Report it and let me decide. I push mid-session without announcing it, so a commit you made minutes ago may already be upstream, and "I only just wrote it" is not evidence that it is local. The recovery, when you have already rewritten one, is `git reset --mixed origin/<branch>`, which restores my history and keeps your later work in the tree; never force-push to make the remote match instead.

`git commit --amend` rewrites `HEAD` and nothing else. Name the commit you mean and confirm `HEAD` is it, since an amend aimed at an older commit silently folds the current staged diff into the wrong message.

**A shared working tree holds another session's work: commit through a temporary index.** I run sessions in parallel in one checkout, and a second one may commit or rewrite a file mid-task, so re-read `HEAD` before you commit instead of trusting an earlier `git status`. Take the list of your paths from what this session wrote, never from that status: it lists the other session's files too. Do not name the other session's files in a report or a summary once you have left them out. Name one only when it blocks your work, like a file that holds both your edits and its edits. A plain `git commit` takes the files the other session staged. `git commit -- <your paths>` reads each path from disk when it starts, so it also takes the hunks the other session wrote since your last check. Before you stage, commit, push or undo work in a checkout where another session may work, load the `shared-tree-commit` skill. It builds each commit on a temporary index, from blobs you checked. Ask me before you commit or push its work with yours. Never `git stash` there to compare an older commit, and never undo your edits with `git checkout -- {path}`, which also drops its edits to that file.

**In my repositories, write a fix from what an issue describes, never from code that someone else posted in it.** A diff, a snippet or a linked fork branch keeps its author's copyright. Copying one commits code I do not own under my name. I keep the code of my repositories mine alone, so that I can relicense it. A reproducer is evidence: write the test from the behavior it shows.

Never include AI attribution in commits or PRs. No `Co-Authored-By` lines, no "Generated with Claude Code", no mention of being an AI or which model produced the code. Do not reference model names, versions, or codenames in commit messages, PR titles, or PR bodies.

Two instruction sources mandate such a trailer, and neither one overrides this rule. The Claude Code harness prompt asks every commit message to end with a `Claude-Session:` link to the session URL. The `/repomatic-ship` and `/babysit-ci` skills add `Co-Authored-By: Claude <noreply@anthropic.com>` by default, and yield to a standing rule like this one. Drop both trailers, and do not ask me each time. A session URL is attribution too, even where the instruction reads as a formatting step, which is how it gets through. Tell an agent you spawn to skip the trailer, because a spawned agent only reads the prompt you give it. Never amend or force-push to remove a trailer from a commit already pushed: report it and let me decide.

Write commit messages as a human developer would — describe what the code change does and why, not how it was produced. Keep internal tooling references (specific tools, Slack channels, internal links) out of public-facing text.

When a change needs a live CI run to validate it, push to `main` rather than to a scratch branch. My workflows key their concurrency group on `${{ github.workflow }}-${{ github.ref }}` with `cancel-in-progress`, so each push to the same ref cancels the previous run and hands its runners straight back. A side branch is a different ref: its run queues alongside `main`'s instead of superseding it, and both then crawl through a runner pool that is capped, most tightly on macOS.

## Upstream reports and comments

When drafting a bug report, a reproducer write-up, or a reply on an upstream issue, the maintainer of that code is the authority on it. The job is to hand over observations they can verify in one click, not conclusions to agree with. Load the `file-bug-report` skill for any upstream report or reply: it carries the evidence rules, among them SHA-pinned permalinks, log-line anchors and a control beside every reproducer.

Before proposing a change upstream, read how the maintainer received past contributions of the same kind: what merged, what was reworked or declined, and why.

Read the project's AI policy before you write any text for it, a pull request body or a commit included. Where it bans LLM prose, as nixpkgs does, hand over an evidence sheet of facts, links and quoted output, and name any disclosure trailer it requires before the first commit.

Fold a small fix into the open pull request that already edits the same lines, never into a second one: the reviewer meets the bug in that diff anyway, and the new text may rely on the fix.

Never shop for a proxy submitter. Several distributions refuse a package submitted by the software's own author: where that rule applies, accept it, publish the verified templates, and say a distribution user is welcome to submit them as their own. Never ask a named contributor to re-file the work, and never offer to take maintainership back once it is merged.

A report or reply the user has posted upstream is redundant as a local draft: once the posted URL is recorded, delete the copy, and keep only drafts still waiting to be filed. The posted version on the open web is canonical.

An inventory of upstream items (a notes file, a `docs/upstream.md` page, a tracker table) links to its threads and does not retell them. Each entry gets shorter as its state advances:

- Not posted: keep what the report needs.
- Posted: keep the link, a one-line description, the state, the next step, and what the thread lacks.
- Final (merged, fixed or declined), with no next step: keep the title, the link and the outcome.

## Forks

I fork a project only to contribute to it. Never use a fork as a backup of a public project. This applies to every forge (GitHub, GitLab, Codeberg or any other).

A fork stays while it has original work, which is any of:

- a branch whose pull request, merge request or patch is still open upstream, drafts included,
- a commit that is in no upstream branch and no upstream request,
- work that only the clone has: uncommitted changes, stashes, or a file of mine that git ignores or does not track (run `git status --ignored`).

Clean up as follows:

- When a request is merged, refused or otherwise final, delete its branch on my fork and in the clone, unless the branch has later commits. The upstream request is now canonical.
- When no original work remains, delete the fork on the forge, then move its clone under `~/code` to the Trash.
- Before you delete a fork, search `~/code` for its URL: a dependency pin or a workflow `uses:` can point to it.

Offer this cleanup when you see that one of my requests is final. List what you plan to delete, and wait for my go-ahead.

## Shell commands

Permission rules deny `cd`, `rm`, `curl`, `wget`, `chmod`, `chown`, `sudo`, `git reset --hard`, `git clean -fd`, `git push --force`, `gh pr merge`, `gh pr close`, `gh issue close`, `gh issue delete`, `gh repo delete` and `gh release delete`. Claude Code enforces them itself, and pi through `~/.pi/agent/extensions/shell-deny.ts`, which reads the same list. A call that holds one of them fails whole, a compound command included, so never write one. Use `git -C` or an absolute path in place of `cd`. Use `git rm` or `git clean -f -- {path}` in place of `rm`, and `/usr/bin/trash` for a path outside a repository, which keeps it recoverable. Inside the Bash sandbox `trash` fails with `NSCocoaErrorDomain Code=513` (Claude Code `2.1.284`): leave a scratch file under `/private/tmp` in place. Use WebFetch, `gh api` or a Python script in place of `curl`. Use `uv run --script` in place of `chmod +x`. Hand the user a `!` line for an approved `gh` one. Revise a commit that is not `HEAD` without a reset: `git switch --detach {sha}`, amend, then `git rebase --onto {new} {old} {branch}`; the replay conflicts on a file whose adjacent lines the two commits both edit. To commit a script as executable, run `git add --chmod=+x {path}`, then `git checkout-index --force -- {path}` to set the bit on disk.

Never use `$()` command substitutions inside `gh` (or any other) Bash calls: the sandbox flags `$()` as a separate security check that fires regardless of permission allow rules. Run the inner command as its own Bash call first, then use its result in the next one, so both match the allow rules and auto-approve.

Never hand `git clean` a directory: name each path to delete. `git clean -f -- {dir}/` removes every untracked file there, including ones about to be committed, and bypasses the Trash.

Verify each path in a hand-built `rm` list before running it: the list comes from memory, and one mistyped absolute path destroys something recoverable. Print each candidate's identity (its content) first.

Never `cd` in Bash calls: pass absolute paths to the tool instead. Claude Code's `.claude/.cc-writes/` staging directory follows every `cd` and leaves an empty `.claude/` behind, and no setting disables it. For the same reason, launch `claude` from a repo root. Run `claude-sweep` to clear the strays.

`git mv` stages the rename only: read an `RM` status as "rename staged, content not", and `git add` the file before committing.

`git show {rev}:{path}` resolves `{path}` from the repository root, even under `git -C {subdir}`, where `git log -- {path}` resolves from the subdirectory. Its error, `fatal: path '{full path}' exists, but not '{path}'` with exit `128`, goes to stderr alone, so discarding stderr turns a wrong path into a silent no-match.

`sed -i ''` misbehaves in this harness: it applies the edits, then exits `2` with `can't read :`. Use Python for in-place multi-file rewrites.

`rg -rn {pattern}` adds no recursion, which `rg` does by default: `-r` takes a replacement string, so the flag swaps every match for a literal `n` and prints mangled lines that still read as results. Write `rg -n`. Two more grep flags change meaning: `rg -E` takes an encoding (`unknown encoding: {pattern}`) and `rg -h` prints the help, so write `--no-filename` and drop `-E`.

`git grep -E` here reads `\b` as a literal `b`, so a word-boundary pattern misses matches and reports no error. Search with `git grep -P` or `rg`, which honor `\b`.

pi's bash tool runs `/bin/bash` 3.2 (pi `1.7.0`), where the zsh rules below do not apply and a pipeline's status is `${PIPESTATUS[0]}`. The Claude Code tool shell is zsh with `nomatch` on: quote every glob meant for the program (`--include='*.swift'`), every argument that starts with `=`, and every argument that holds a `?`, like a `gh api` path or `--format=%G?`. Otherwise zsh aborts the command before it runs: an unmatched glob dies with `no matches found`, and `echo ======` dies with `===== not found`, because zsh expands `=name` to the path of a command.

zsh also reads a colon and a letter after a variable as a modifier of the expansion, when the letter names one, like `c`, `h` or `t`: `git show $sha:content/x.md` loses its `:c` and asks git for `{sha}ontent/x.md`. Write `${sha}:content/x.md`.

zsh never splits an unquoted `$files` into words, so a list held in one variable reaches the program as a single argument, and the call fails on `No such file or directory` naming the whole list. Write each path out, or expand with `${=files}`.

zsh ties the lowercase `path` array to `PATH`, so a variable named `path` replaces the search path, and every later command in the call fails with `command not found`. Pick another name, like `readme`.

zsh reserves `status` as a read-only variable, so `while read -r id name status` dies with `read-only variable: status`. Name the field `state`.

zsh's builtin `log` shadows macOS's `/usr/bin/log`, so `log show --last 5m` dies with `log:1: too many arguments`. Call `/usr/bin/log`.

A job started with `&` inside a Bash call ignores `SIGINT` and `SIGQUIT`, as the shell runs without job control, and each child inherits that. Python then installs no `KeyboardInterrupt` handler, so every Ctrl+C test fails. `nohup … &` over SSH does the same on the remote host. Start a long suite with `run_in_background` and no `&`, and run a remote suite in the foreground of its SSH command. Before you trust an interrupt-test failure, print `signal.getsignal(signal.SIGINT)` from the same launch path.

`ruff` falls back to the current directory's configuration when the target project defines none. Pass `--no-fix` to read findings without changing files, and compare before and after in one invocation: `git show HEAD:{path} | ruff check --no-fix --stdin-filename {path} -`, then the same command fed the working copy. From outside a project that defines its own configuration, never pass `--config`: ruff then resolves relative `src` paths against the current directory, breaks first-party detection and reports `I001` on clean imports. Let it find the configuration from the file path. A repository consuming repomatic with no `[tool.ruff]` of its own takes its CI baseline from `--config ~/code/repomatic/repomatic/data/ruff.toml`, run with the pinned `ruff`, not a system one.

Never run `ruff --fix --select RUF100` outside the project's full rule set: with only RUF100 selected, ruff judges every `# noqa` unused and strips the ones the code needs. Autofix it only under the project's own configuration, and diff the result before staging.

Read one file through the API with `gh api 'repos/{owner}/{repo}/contents/{path}?ref={tag}' -H "Accept: application/vnd.github.raw"`. To search an unfamiliar repository, fetch `gh api repos/{owner}/{repo}/tarball/{ref}` once and grep the extracted tree. For an annotated tag, the extracted folder ends in the tag object's short SHA, not the commit's: before you pin a permalink, resolve the commit with `gh api repos/{owner}/{repo}/commits/{tag} --jq .sha`.

Read what ran on a commit with `gh api 'repos/{owner}/{repo}/actions/runs?head_sha={sha}'` and the full SHA (40 characters, or 64 in a SHA-256 repository), never with `gh run list`, which lists weeks-old runs first. The `babysit-ci` skill carries the details.

`gh search prs` and `gh search issues` truncate silently at `--limit`. Put every exclusion in the query after the `--` separator (`gh search prs --author {user} -- -user:{user}`) and every flag before it, raise `--limit` toward its 1000 ceiling, and treat a result count equal to the limit as truncated.

`gh issue view {n} --comments` prints only the comments when its output is not a terminal, so the first commenter reads as the reporter. Read the issue itself with a plain `gh issue view {n}`.

WebFetch gets an Anubis page ("Oh noes!") from `aur.archlinux.org`, `wiki.archlinux.org`, `gitlab.archlinux.org` and `trac.macports.org`, and a decoy page from `savannah.gnu.org`. A Python `urllib` GET with its default `User-Agent` reads the first four: run it inside the sandbox, with the host in `allowed_domains`. When that client also gets a challenge, a reset or a timeout, as `savannah.gnu.org` can give, hand me the URL.

- **`defaults` cannot delete one key inside a dictionary:** `-dict-delete {key}` and `-dictDelete {key}` both answer `Error: Unexpected argument {key}; leaving defaults unchanged.` Replace the whole dictionary with `defaults write {domain} {key} -dict {key} {value} …`, or edit the exported plist with `plistlib` and bring it back with `defaults import {domain} {file}`.

`gh pr view` writes a `gh event listen` hint to stderr. Fold stderr into a pipeline that parses its output (`gh pr view {n} --json … 2>&1 | jq`) and the hint lands in front of the JSON, which then fails to decode at its first character.

- **A pasted multi-line command breaks at every backslash continuation: this terminal appends trailing whitespace after the `\`, so it escapes the space instead of the newline and zsh runs each fragment as its own command.** Hand over one long line, or a script file under `/private/tmp` invoked by a short path, and never a `\`-continued block. A hand-over command also stays short: a quoted path long enough to wrap takes the wrap as a newline inside the quotes, and `pi --session <path>` with a missing path then starts a new empty session instead of erroring (pi `1.7.0`). A `!` paste whose first character is not `!` reaches you as a message and runs nothing, like one opening on an empty line or on the indent of a list item: never indent a `!` line you hand me, confirm its effect before you report it, and ask me to paste again with `!` as the first character. Give each `!` line a code block of its own, and tell me to paste and run them one at a time. In a paste of two lines, the second line runs in the shell, where a leading `!` negates the exit status of its command: `! git add … && git commit …` skips the commit after a successful add. A `!` line has no terminal, so `sudo` there fails with `sudo: a terminal is required to read the password` (pi `1.7.0`): hand a `sudo` command over for the user's own terminal.
- **A command you hand me to run carries no placeholder.** I paste it as typed, and zsh stops on a `{placeholder}` with `` zsh: parse error near `}' ``: resolve the value first, or have the line look it up and stop when it finds nothing. Run it yourself before you hand it over, from a directory other than the session's and on a safe target if you must not touch the real one: a missing option or a relative path then fails in your run, not in mine.
- **A command you hand me that reads a secret takes it from a hidden prompt, never from `pbpaste`.** Copying the command replaces the secret on my clipboard: prompt with `read -rs` in zsh, or with `getpass` in Python.
- **A command whose output is a secret, like recovery codes or disablement secrets, runs in my own terminal.** A `!` line or an agent call keeps that output in the session transcript.

## Local environment

Non-obvious facts about this machine that have caused hard-to-diagnose failures:

- **Dotfiles are symlinked into `$HOME`, never hardlinked or copied.** `~/{path}` links to `~/code/dotfiles/dotfiles/{path}`, often through a linked parent directory, so a file created in the repository appears in `$HOME` at once: only a new top-level dotfile or `.config` entry needs `./install.sh links`. Always edit the repository path: a replace-then-rename write through the `$HOME` path swaps the link for a regular file and forks the two copies.
- **`~/.gitignore_global` ignores every `[Ss]cripts` directory, in every repository.** A new repository that tracks a `scripts/` folder needs its own `.gitignore` with a negation like `!*/scripts/`: run `git status --ignored` before the first commit.
- **A LaunchAgent shows in `Background App Activity` under the basename of launchd's program, not its Label, and no plist key changes that name.** An agent this machine owns takes the Label `com.kdeldycke.{name}` and a single `ProgramArguments` entry to a kebab-case script in `~/.local/bin` with a shebang, so the list shows that script's name: an interpreter in front (`/bin/sh`, `uv`) shows as `sh` or `uv`.
- **`security add-generic-password` without `-w` stores the item with an empty password and never prompts.** Pass a bare `-w` so it prompts on the terminal and the secret stays out of shell history and transcripts: `security add-generic-password -U -a "$USER" -s {service} -w`. Inside the Bash sandbox a Keychain write fails while reads work (Claude Code `2.1.284`): run the write with the sandbox off. The prompt keeps only the first 128 characters, silently: store a longer secret, like a JWT, with `-w "$(pbpaste)"`, typed rather than pasted since a paste replaces the clipboard, then check the stored length.
- **A scratch project under `/tmp` fails every path-relative test.** The editable install records `/tmp/{dir}` while Python resolves the symlink to `/private/tmp/{dir}`, so `Path.relative_to` raises `ValueError: '/private/tmp/…' is not in the subpath of '/tmp/…'`. Spell the path `/private/tmp/{dir}` everywhere, and delete `.venv` before re-running: its finder keeps the old spelling, and `PYTHONPATH` cannot override an editable install. `find /tmp` matches nothing below it, as `find` follows that symlink only with `-H`.
- **Push to `gitlab.alpinelinux.org` with `~/.ssh/gitlab_alpine_id_ecdsa`, not the Secretive key.** The Secretive key is registered there as a signing key only, so a push with it connects as "Anonymous" and fails. The `Host gitlab.alpinelinux.org` block in `~/.ssh/config` forces the right key: leave it in place. For any GitLab push rejected as "Anonymous", check the key's usage type, the `IdentityAgent` override and `ControlMaster` multiplexing.
- **A `git push` or `git fetch` that hangs for minutes can sit on a stale `ssh … [mux]` ControlMaster another process left for the host.** `lsof -p {ssh pid}`, with the sandbox off, prints only the `->0x…` peer of its unix socket: find that address in `lsof -U` to see it attached to the mux socket rather than to the Secretive socket, so no Touch ID wait is involved. Stop the push with SIGTERM and retry with `GIT_SSH_COMMAND='ssh -o ControlMaster=no -o ControlPath=none'`.
- **`ssh: connect to host github.com port 22: Operation timed out` means the network blocks port 22.** Push over port 443 with `GIT_SSH_COMMAND='ssh -o HostName=ssh.github.com -o Port=443 -o HostKeyAlias=github.com'`, whose `HostKeyAlias` checks the host key against the `github.com` entry.
- **`git config diff.noprefix` is `true` here, and it leaks into generated artifacts.** A generated artifact that runs `git diff` must pass `--no-prefix` or `--default-prefix` instead of inheriting the config: verify by rebuilding with `GIT_CONFIG_GLOBAL` and `GIT_CONFIG_SYSTEM` pointed at an empty file. A patch from this machine's `git diff` needs `git apply -p0`: without it the apply fails with `does not exist in index`, which never mentions the prefix.
- **`git config push.followTags` is `true` here.** A push also sends every annotated tag that the pushed commit reaches and the remote lacks: pass `--no-follow-tags` on a push to a fork and on a hand-built refspec push. On a fork, GitHub rejects those tags as `! [remote rejected] {tag} -> {tag} (permission denied)`, and the push exits 1 although the branch did update.
- **`git config fetch.pruneTags` is `true` here.** A tag fetched by URL into a clone whose `origin` lacks it vanishes at that clone's next fetch, a Fork background fetch included: name the commit by its SHA, or work in a scratch clone of that URL. A tag created locally and not yet pushed vanishes there too, so create it in the same command that pushes it.
- **Claude Code transcript paths use the realpath'd cwd.** A session run from `/tmp/x` writes to `~/.claude/projects/-private-tmp-x/`, and print-mode sessions write a transcript too. The transcript keeps every Write input and tool result verbatim: a scratch file that a restart deleted can come back from it. An image I paste is in it too, base64 in the user turn, so a screenshot that is gone from disk still decodes back out of the `.jsonl`.
- **File discovery must use `-iname` on this machine.** APFS resolves paths case-insensitively, but `find -name` matches case-sensitively, and these repos spell `AGENTS.md` in uppercase and most other names in lowercase. Git pathspecs match case-sensitively too: `git diff -- agents.md` prints nothing for a tracked `AGENTS.md`, so name the tracked spelling. `git init` sets `core.ignorecase=true` here, so `fast-import` silently drops each case-only rename of a history: set it to `false` before an import. `ls`, `stat` and `readlink` run through shims that reject BSD flags, print nothing for a regular file, or draw a glyph before every entry: call `/usr/bin/stat -f` for timestamps and `/usr/bin/readlink` for link targets, and never grep `ls` output. `cp` is uutils, which rejects `-c`: clone on APFS with `/bin/cp -c`. `chmod` is uutils too, which rejects `-N`: drop ACLs with `/bin/chmod -N`. `top` is htop: sample the CPU with `/usr/bin/top -l 2 -n 0`. `tar` is GNU tar, which rejects an `ar` archive like an `.ipk` or a `.deb` with `This does not look like a tar archive`: unpack one with `/usr/bin/tar`. `grep` is a shell function of the harness that runs ugrep with `--ignore-files -I` (Claude Code `2.1.331`): a recursive search skips gitignored and binary files, like `.venv/` or `docs/_build/`, `grep -qv` exits 1 even when a line does not match, and a complex `-E` pattern fails with `exceeds complexity limits`. Call `command grep`, which is GNU grep, wherever the exit code or the full tree matters, and scan a multi-GB binary with Python's `mmap.find`, where `grep -o` runs for minutes. `rg` is an alias of `rg -uu`, which also searches gitignored trees like `docs/_build`: call `command rg` to honor `.gitignore`.
- **The `code` CLI reports success without opening anything.** Under the sandbox, `code {file}` exits 0 and the running VS Code never receives the file. Open editors with a plain `open -a "Visual Studio Code" {file}`, then confirm the app's PID. The `open *` pattern in `sandbox.excludedCommands` runs it outside the sandbox (Claude Code `2.1.284`), only while nothing is chained to it: a trailing `; echo` sends the whole line back in, where `open` fails with `-600 procNotFound`. A bare quoted URL failed too: `open '{url}'` alone returned `-10827 kLSNoExecutableErr` and worked with the sandbox off. `pgrep` fails inside the sandbox with `Cannot get process list`: run the PID check with it off.
- **Three browsers are installed, and Firefox is not.** Launch `open -a Safari {url}`, `open -a Chromium {url}` (the ungoogled-chromium build) or `open -a "Tor Browser" {url}`, each as a plain command. A page handed to me for viewing opens in Safari, never in Chromium.
- **Headless Chromium renders a page to a PNG with no privacy prompt.** Run it with the sandbox off, since it dies at start inside it: `timeout 30 /Applications/Chromium.app/Contents/MacOS/Chromium --headless --use-mock-keychain --user-data-dir={new scratch dir} --hide-scrollbars --window-size={width},{height} --screenshot={png} {url}`. `--use-mock-keychain` keeps it off the `Chromium Safe Storage` item of the login Keychain, and a new `--user-data-dir` for each run keeps it out of my profile. It writes the PNG within seconds and never exits: `timeout` stops it, then check that the PNG is not empty. It follows the system appearance, which switches with the time of day here: `--blink-settings=preferredColorScheme=1` forces light. It crops a window narrower than 500 pixels, and draws no emoji.
- **Never retry a signed commit that hangs.** Secretive `4.1.0` here shows one Touch ID prompt per request, in turn: its *Minimum Pending Requests Before Pending Screen* is 100, so the batch window never opens. Never turn its *Show Pending Requests Screen* off: two or more waiting requests then never get a prompt ([maxgoedjen/secretive#892](https://github.com/maxgoedjen/secretive/issues/892)). A hung commit waits for me to answer its prompt: ask me, and leave the commit running. Stop it only when I cannot answer, with SIGTERM, which lets git remove `.git/index.lock`. Its request stays in the queue, and when I answer its prompt, SecretAgent dies with SIGPIPE ([maxgoedjen/secretive#866](https://github.com/maxgoedjen/secretive/issues/866)): each other waiting signature fails with `communication with agent failed?`, and launchd restarts the agent. Send one signed commit at a time, including the commits of each agent you spawn, and wait for each. For a batch, ask me to pick a duration in Secretive's "signed" notification: it keeps the key unlocked for 1 minute to 24 hours. An error ends its request, so one retry is safe after `Couldn't sign message (signer): agent refused operation?` or `communication with agent failed?`. `ssh-add -l` answering proves the agent lists keys, not that it signs: probe with `ssh-keygen -Y sign -n file -f ~/.ssh/github_secretive_p384.pub {file}`, which refuses in a second while the prompt is dead and succeeds once Secretive restarts. Run a signed commit with `run_in_background`, so the Bash tool's timeout cannot kill it while its signature waits. pi refuses `hold` with `This session has no active completion host`: run the commit in the foreground there, with a long timeout. To wait for another session's signed commit, watch its `git commit` process with `ps -p`: `.git/index.lock` can clear while the signature still waits. A prompt that names launchd can come from a background SSH connection, like a ControlMaster `[mux]`: to find who asked, run `ps -axo pid,ppid,command | /usr/bin/grep ssh` while the prompt still waits. Run `git commit` with the sandbox off: inside it, signing fails with `Couldn't load public key /Users/kde/.ssh/github_secretive_p384.pub: No such file or directory?`, because `sandbox.filesystem.allowRead` does not list the file that `user.signingkey` names. `%G?` still works inside the sandbox. Its network proxy also breaks an SSH `git push` (`ssh_dispatch_run_fatal: Connection to UNKNOWN port 65535: Broken pipe`, or `This proxy requires authentication, and this client did not offer an authentication method`): push with it off. A push to a GitHub HTTPS remote goes over SSH too, as `url.git@github.com:.pushInsteadOf` rewrites it: `git remote get-url --push {remote}` prints the URL a push uses.
- **A Fork fetch autostashes the working tree, which reads as lost work.** It does not always pop the stash back: look in `git stash list` for `Fork autostash <date>` before redoing the work, and compare each stashed file against `HEAD` before dropping it.
- **A copy out of a Time Machine backup keeps its `group:everyone deny write,delete,append,…` ACL,** so the app cannot write its restored files: UTM refuses such a guest with `The boot loader is invalid`. Copy with `ditto --noacl`, or clear it after with `/bin/chmod -R -N`.
- **Claude Code bills an API key to purchased Console credits only.** A promotional credit whose *Applies to* list omits Claude Code stays unused: Claude Code fails with `Credit balance too low` while a direct API call with the same key works (Claude Code `2.1.331`). Spend such a credit through pi.
- **Claude Code stops a session's background tasks when it hits its usage limit** (Claude Code `2.1.331`): each output file ends with `[killed]`, and a run in flight stops mid-work. A task that must outlive the limit runs under pi instead.
- **A scratch git repo inherits the global `commit.gpgsign`.** Pass `-c commit.gpgsign=false` to every commit in a repo nothing will push, or each one waits on the Secretive prompt.
- **`uv lock` copies this machine's `repomatic` cooldown exemption into the lockfile.** It lands as `[options.exclude-newer-package]` in `uv.lock`, which no CI run produces: relock with `XDG_CONFIG_HOME` pointed at an empty directory. Set it on that call alone: `gh` reads its login through it too, and `repomatic lint-repo` then skips every API check. Relock with the uv that runs `sync-uv-lock`, the `setup-uv` pin of repomatic's reusable `autofix.yaml` at the tag the repository uses: a newer local uv raises the lock `revision` and writes tables CI never writes. The empty `XDG_CONFIG_HOME` also drops the cooldown of the `uvx` call that installs that uv, so give the window back on that call: `XDG_CONFIG_HOME={empty dir} uvx --exclude-newer '{window}' --from 'uv=={X.Y.Z}' uv lock`, with `{window}` read from `[tool.uv] exclude-newer`.
- **A `uv` install from a git source can fail inside the Bash sandbox** (Claude Code `2.1.284`). The clone behind `uv sync` or `uv run` ends with `RPC failed; curl 18 Transferred a partial file` or hangs with no output, while `uv lock` on the same source works: run the install with the sandbox off.
- **`uvx` and `uv tool` fail inside the Bash sandbox with `Could not create temporary file` under `~/.local/share/uv/tools`** (Claude Code `2.1.331`). Set `UV_TOOL_DIR=$TMPDIR/uv-tools` on the call to keep the sandbox on. `uv tool list` then reads that empty folder: run it with the sandbox off.
- **A socket bind or a process-table read fails inside the Bash sandbox** (Claude Code `2.1.284`) with `PermissionError: [Errno 1] Operation not permitted`. So does an outbound socket to a LAN address: tunnel through `HTTPS_PROXY`, which carries Basic auth, and name the host in `allowed_domains`. So does `os.sysconf("SC_SEM_NSEMS_MAX")` (Claude Code `2.1.331`), which every `ProcessPoolExecutor` calls at start, like the one of `djlint --lint` on several files: a `multiprocessing.Pool` works. A Sphinx build with `sphinx_sitemap` stops this way, and so do the `pytest-httpserver` tests of click-extra, whose process-tree tests skip there instead. Its recording tests fail on `OSError: out of pty devices`, as the sandbox opens no pseudo-terminal. A Mach lookup fails with no error: `mdutil -s` then prints `Spotlight server is disabled.` Run them all with the sandbox off, and a full Sphinx build in the background, since it can outlast one tool call.
- **A Rust tool that builds a `reqwest` client, like zizmor, panics inside the Bash sandbox** (Claude Code `2.1.284`) with `Attempted to create a NULL object`: the sandbox blocks the macOS proxy lookup it makes at startup. Run it with the sandbox off.
- **npm fails inside the Bash sandbox with `EPERM` and `Your cache folder contains root-owned files`** (Claude Code `2.1.284`): the sandbox allows writes to `~/.npm/_logs` only, and no file is root-owned. Pass `--cache "$TMPDIR/npm-cache"`, never the `sudo chown` it suggests.
- **SwiftPM fails inside the Bash sandbox** (Claude Code `2.1.331`): `swift build` dies with `sandbox_apply: Operation not permitted`, and `--disable-sandbox` only moves the failure to `.build/out/`. Run it with the sandbox off. The Command Line Tools lack the `SwiftUIMacros` plugin that `@State` needs under the macOS 27 SDK: set `SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk`.
- **The `/usr/bin` shims of `otool`, `lipo`, `strip` and `install_name_tool` print `couldn't create cache file '/var/folders/…/xcrun_db-…' (errno=Operation not permitted)` inside the Bash sandbox** (Claude Code `2.1.331`). The tool still runs and exits 0, but Nuitka reads that line as fatal, and `xcrun_nocache=1` does not stop it. Put `/Library/Developer/CommandLineTools/usr/bin` first on `PATH`, set `SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk`, and point `NUITKA_CACHE_DIR` at `$TMPDIR`: a Nuitka build then completes inside the sandbox.
- **`$TMPDIR` names a different directory inside and outside the Bash sandbox** (Claude Code `2.1.321`): `/tmp/claude-501` inside, the per-user `/var/folders/{dir}/T/` outside. A path built from it in one call is missing in a call that runs the other way: pass the absolute path.
- **The tool shell exports `VIRTUAL_ENV` for the `.venv` of the session repository.** ty and every tool that honors it read that environment even when pointed at a sibling checkout: run them with `env -u VIRTUAL_ENV`.
- **The tool shell exports `NO_COLOR=1` and `LLM=1`, from the `env` block of `~/.claude/settings.json`.** A tool that honors one of them prints no color, and some let it win over an explicit `--color`: CPython checks `NO_COLOR` before `FORCE_COLOR`, and click-extra reads both variables as a vote against color. To check colored output, run the command under `env -u NO_COLOR -u LLM`, beside a control run that keeps them.
- **uv prefers its own managed Python to Homebrew's** (uv `0.13.10`). A new environment with no `--python` and no `.python-version` gets the newest managed build that `requires-python` admits, or a free-threaded build when one is installed. A checkout's `.venv` can run another interpreter, like Homebrew's `3.15`: to match it, read the `home` line of its `pyvenv.cfg`, and pass that interpreter by path.
- **A write to the session repository's `.git/config` fails inside the Bash sandbox** (Claude Code `2.1.284`), like deleting a tracking branch, with `could not lock config file .git/config`: run it with the sandbox off. A sibling checkout's `.git/config` takes writes inside the sandbox.
- **The Bash sandbox denies writes to the configuration of Claude Code** (Claude Code `2.1.331`): the `.claude/skills`, `commands`, `agents`, `hooks` and `settings*.json` of the session's project and of each folder above it, `~/.claude/projects`, which holds the memory, and the dotfiles behind `~/.claude/skills`, `agents`, `CLAUDE.md` and `settings.json`. A sibling checkout's `.claude` takes writes. A script stops at the first denied path with `PermissionError: [Errno 1] Operation not permitted`, after it wrote the files before it. Edit these files with the Edit or Write tool, and leave no scratch file there, as Bash cannot remove it.
- **`defaults write` inside the Bash sandbox exits 0 and writes nothing** (Claude Code `2.1.331`): cfprefsd ignores it. Run a command or a test that writes macOS defaults with the sandbox off.
- **`[Errno 28] No space left on device` from `multiprocessing` means the named POSIX semaphore table is full, not the disk.** A spawn pool killed with `-9` leaks its named semaphores until the next reboot: count the free slots with a loop over `multiprocessing.get_context("spawn").Semaphore()`, then reboot to clear them.
- **Screenshots the model cannot view are readable through `tesseract` at `/opt/homebrew/bin/tesseract`.** The Mac saves its screenshots and screen recordings to `~/Downloads`, a local folder. A file the iPhone saves to iCloud Drive arrives in `~/Library/Mobile Documents/com~apple~CloudDocs/iCloud Downloads/` instead: iCloud removes it there within minutes of its phone-side deletion, and every read but `ls` then fails with `ENOENT`. Copy such a file to `/private/tmp` first, then OCR. Convert an iPhone HEIC with `sips` outside the sandbox: it writes a temp file under `/var/folders`, which `TMPDIR` does not redirect (Claude Code `2.1.284`).
- **`iconutil` reads an iconset only from a folder whose name ends in `.iconset`,** and otherwise fails with `Invalid Iconset` while writing nothing. Fill it with `sips -z {size} {size} {master}.png --out {dir}/icon_{n}x{n}.png` per size, then `iconutil --convert icns {dir} --output {file}`.
- **`(null)` from `mdls -name kMDItemLastUsedDate` does not mean that an app is unused.** Spotlight's launch history here starts on 2026-12-09: find its oldest date with `mdfind -onlyin /Applications 'kMDItemLastUsedDate == *'` and `mdls -raw`, and state that window before you call an app unused. Run both with the sandbox off: inside it, `mdfind` prints nothing and `mdls` answers `could not find {path}`. For a longer view, read the newest mtime of the app's `~/Library/Preferences/{bundle id}.plist`, `Saved Application State` and `Application Support` folder, except a mtime of the setup day: `macos-config.sh` writes some of those preferences. Never read `~/Library/Containers`, which can raise a privacy prompt. A Safari extension, a Quick Look plugin or a login agent works without its app, so no signal applies to it.
- **A cask's `zap` globs can match the data of another installed app.** The zap of `adguard-vpn` trashes `~/Library/Group Containers/*.com.adguard.mac`, which holds the settings of the `adguard` blocker. Before you hand over `brew uninstall --zap`, read the whole `zap` artifact with `brew info --json=v2 --cask {token}` (`brew cat --cask` fails here, as no cask tap is on disk), and drop `--zap` for a cask whose vendor ships another installed cask. A path under `trash` goes to the Trash and can come back, a path under `delete` cannot ([Homebrew/brew#16523](https://github.com/Homebrew/brew/issues/16523)).
- **Rosetta 2 is not installed on this Mac.** `/usr/bin/arch -x86_64 {command}` fails with `Bad CPU type in executable`, and a plain `arch` is uutils, which rejects `-x`. Measure x86_64 behavior under Rosetta with the `probe-workflow` skill on an arm64 macOS runner, where `uv python install cpython-3.13-macos-x86_64-none` gives a translated interpreter; the x64 runner that `MACOS_X64_RUNNER` names in repomatic's `repomatic/matrix/axes.py` is the control.

## Code generation preferences

For any non-trivial workflow, data processing, or multi-step logic: write Python, not Bash. The user is an advanced Python developer and can quickly read, inspect, and validate Python code. Short one-liners and simple Bash scripts are fine for convenience and performance, but anything with branching logic, string manipulation, data transformation, or error handling should be Python.

**Every Python script is a uv standalone script.** Give the file a `#!/usr/bin/env -S uv run --script` shebang and a PEP 723 inline metadata block that declares its dependencies, as the [click-extra tutorial](https://kdeldycke.github.io/click-extra/tutorial.html#standalone-script) shows. The file then carries its own environment. uv installs the declared dependencies into an isolated environment before the first run. No project boilerplate, lockfile, or install step sits in between. That resolution is a live-registry install, so [§ Cooldown on every install](#cooldown-on-every-install) binds it. The user-wide `exclude-newer` in `~/.config/uv/uv.toml` covers this machine, and the workflow-level `UV_EXCLUDE_NEWER` covers a workflow that calls the script elsewhere.

Run one with `uv run --script {absolute path}`, not through its shebang. A file written by a tool call is not executable, so invoking it by path fails with `permission denied`, and the `chmod +x … && …` that would fix it is a compound command the harness denies, the same way it denies a leading `cd`. The shebang stays for a human running the file from a shell. A heredoc piped to `uv run --script /dev/stdin` runs nothing and still exits `0`, and `-` or a path that does not exist in its place still syncs the project of the current directory: it writes a `uv.lock` there and can rebuild its `.venv`. So does a `uv run --with {pkg} {command}` in any directory with a `pyproject.toml`; pass `--no-project` for a one-off probe. Write the script to a file first.

## Data visualization

When producing matplotlib figures, follow the design system at https://github.com/temataro/better-graphs for readable, presentation-ready plots: it codifies Tufte-style design rules, a chart-selection guide, and a `house_style.py` styling module (`apply_theme()`, `polish()`, `takeaway_title()`) that replaces matplotlib defaults with accent-led palettes, trimmed spines, unit-aware ticks, and takeaway-focused titles.

## Markdown and documentation

In plain GFM, where MyST's `(my-anchor)=` is unavailable, the explicit anchor form is `<a id="…"></a>`.

GitHub renders an alert (`> [!NOTE]`, `> [!WARNING]`) only at the top level: nested in `<details>`, a list item or a blockquote, it shows its marker as plain text. There, write an emoji-labelled quote instead, like `> ⚠️ **Warning**: …`.

Give each step of a plan, a roadmap or a to-do list a checkbox: `- [ ]` open, `- [x]` done, and `1. [ ]` for steps that run in order. A parent step stays open until each of its sub-steps is ticked. While a session works through such a file, update it after each exchange that finishes, splits or changes a step: tick the box, add a box for a step found on the way, and rewrite a step done another way to say what was done. Put no date next to a tick: git records when.

A to-do list in an answer keeps these checkboxes and takes the format of the `wrapup-session` closing report. When the list closes a task, run that skill instead of writing the list by hand: the skill also re-checks every repository the session wrote to, the lessons and the background jobs. List finished items under *Done* as `- [x] D1 …`, then open items under *Left to do* as `- [ ] T1 Decide + Commit: …`, in the order they run. Open each item with its ID and one action label: `Decide + Commit:`, `Implement + Commit:`, `Commit:`, `Push:` or `Report:`.

A plan kept for a later session goes into a Markdown file at the repository root, with every detail that session needs. Write it there as soon as I ask, even in plan mode, and call no further ExitPlanMode: its dialog asks to start the work (Claude Code `2.1.331`).
