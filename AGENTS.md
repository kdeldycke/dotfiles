# Development guide

This file holds only the rules specific to this repository. The generic conventions load from `dotfiles/.agents/global-instruction.md`, which every session on this machine reads.

## Shell startup and packages

- **`.zprofile` caches its `PATH` list for 7 days.** New shells read `~/.path-env-cache`, not `PATH_LIST`, so a new entry reaches them only at the next refresh. To apply one now, append the resolved path to the cache, or delete the cache and let a new shell rebuild it slowly. Edit the list in the repository's `.zprofile`, then seed the cache, never the other way. The list lives in `.zprofile` so that login shells that never read `.zshrc` (mpm.app, pnpm) get it too.
- **`packages.toml` and the installed packages never sync on their own.** `install.sh` runs `mpm snapshot --update-version`, which refreshes only the entries already listed. After installing a tool worth keeping, add its line by hand, alphabetically, with a bare version. `mpm restore` only installs and upgrades, so removing a line uninstalls nothing: uninstall the package by hand, like `brew uninstall --zap --cask {name}`.
- **An agent cannot run an `install.sh` stage.** The script starts with `sudo --validate`, which waits for Touch ID when no terminal is attached. Hand the user the command, or make by hand the change that the stage would make.
- **A `[cask]` version records what is installed, it does not hold it.** `mpm restore` answers `Homebrew.install does not implement version parameter. Let the package manager choose the version.` and then installs what the tap carries today, so an entry below the installed version upgrades the app rather than pinning it back. Keep each cask line at what `mpm --cask snapshot` reports.
- **Test an interactive zsh change on a pty, from a scratch `ZDOTDIR` whose `.zshrc` sources `~/.zshrc`.** `/etc/zshrc` then puts `HISTFILE` in that directory, which keeps test commands out of `~/.zsh_history`. Drop `TERM_PROGRAM` and `TERM_SESSION_ID` from its environment, or its exit writes into the saved session of the Terminal tab they came from. Read the screen as *Re-check a claim without a model call* says.
- **The Bash sandbox denies writes to `dotfiles/.config/starship.toml`, and an Edit `old_string` did not match its Nerd Font glyphs as typed.** An Edit still works when neither `old_string` nor `new_string` holds a glyph, even on a line that holds one. To add, change or remove a glyph, run a script with the sandbox off: anchor it on ASCII text and build each glyph with `chr()`.

## macOS settings

- **A setting that no script can apply goes in `readme.md`, *Post-installation*.** It records the value to set, so a later automation has its target. A behavior that no script or setting changes goes in *What no script or setting changes*.
- **`macos-config.sh` is going away: no machine is set up by it.** New settings go to records of [kdeldycke/inframac](https://github.com/kdeldycke/inframac), which is generic, documented and actively maintained. Never extend the script.

## pi extensions

- **`pi --help` cannot validate an extension edit by exit code** (pi `1.7.0`): it exits 0 on a file that does not parse, and names the error on stderr alone. Probe the compile with `node --experimental-strip-types -e "import('{absolute path}.ts')"`, safe only when the extension's side effects all sit inside its default-exported factory. A value import from a pi package resolves inside pi's loader alone: load a copy beside `node_modules/@earendil-works/{package}`, a symlink to the same path under the pi install. To exercise a widget, call the default export with a fake `pi.on` and render the component a fake `ctx.ui.setWidget` receives. That checks syntax and load, not types: read the option and context shapes off the `.d.ts` files under the pi install. Exercise a handler that fires on one exit path only, like `session_shutdown` with reason `quit`, once, and read its log. Exercise a tool handler with no model and no network: a probe extension that registers `fauxProvider()` from `@earendil-works/pi-ai` replays scripted tool calls, with `PI_CODING_AGENT_DIR` on a scratch directory, `PI_OFFLINE=1` and `--mode json` to read each `tool_execution_end`. A built-in extension is named `builtin:{name}`, and `--no-extensions` disables the built-ins too: a probe that needs one adds `--extension builtin:{name}`.
- **Exercising a TUI exit-path handler needs a real session under a pty.** `{ sleep {seconds}; printf '\004'; } | script -q {log} pi --model {fast-model} '{one-word prompt}'` leaves the exit output in the log. A `/quit` fed while a turn runs queues as a user message and never quits: wait for the turn to settle, then send Ctrl+D.

## pi upgrades

- **The first interactive start of a new pi release rewrites `lastChangelogVersion` in `dotfiles/.pi/agent/settings.json`, so the previous version is the one at `HEAD`.** Read the newer `CHANGELOG.md` sections in `/opt/homebrew/opt/pi-coding-agent/libexec/lib/node_modules/@earendil-works/pi-coding-agent/`, validate the pi config files against the `schemas/` there, and re-check each claim that `git grep -n -E 'pi .?[0-9]+\.[0-9]+\.[0-9]+'` finds stamped with an older version. Keep each stamp on one line, or that grep misses it.
- **Re-check a claim without a model call.** Import `createEditToolDefinition` from the install's `dist/core/tools/edit.js` with `node` and run it on a scratch file. Probe the CLI with `PI_CODING_AGENT_DIR` on a scratch folder and `PI_OFFLINE=1`, which also runs inside the Bash sandbox. Give a model-scope claim fake providers in that folder's `models.json`, with a literal `apiKey` and an unroutable `baseUrl`. To read the exact request body, set a built-in provider's `baseUrl` there to a local server that saves each POST and answers `400`: the request keeps that model's compat flags, and `pi --print` sends it once and exits. Read a TUI claim off a `pyte` screen fed through `pty.fork()`, with the sandbox off: the fork makes the pty the controlling terminal, which `Popen` does not.

## pi auth

- **A running pi session overwrites hand edits to `auth.json`.** It persists its refreshed credential when the token expires and replaces the whole entry, so a credential swap applied mid-session reverts. Quit pi sessions first, or re-apply and confirm with `pi auth check --provider {id}` plus one live probe.

## Instruction files

- **The global file is `dotfiles/.agents/global-instruction.md`, reached by two symlinks: `~/.claude/CLAUDE.md` and `~/.pi/agent/AGENTS.md`.** `./install.sh links` creates and checks both, and refuses to replace a regular file. Claude Code `2.1.284` reads a project's `AGENTS.md` only when no `CLAUDE.md` stands on the walk from the root down to the working directory. It files what it finds as project instructions, never as user scope, so the user-scope link keeps the name `CLAUDE.md`. A repository file named `CLAUDE.md` turns the fallback off for that project.
- **Do not name the global file `AGENTS.md`.** The fallback reads an `AGENTS.md` under `dotfiles/.agents/` as a nested project file, so a Read there can attach the whole global file a second time. This comes from the built-in plugin's source in Claude Code `2.1.284`, not from a live probe.
- **Check which instruction file a project loads without the API:** run `claude --print --debug-file {log}` from the project directory and read the `[agents-md]` lines, like `no CLAUDE.md found; AGENTS.md loaded: {path}`. The lines appear before the first API call, so a blocked network does not hide them. They cover the project fallback only: the `SessionStart` and `InstructionsLoaded` hooks stay silent in `--print` before the API call (Claude Code `2.1.284`), so nothing offline shows whether the user-scope file loads.
- **`Instructions no longer present: /Users/kde/.claude/CLAUDE.md` at a session start means the symlink is gone, and every global rule with it.** Recreate it outside the sandbox with `ln -sfn ../code/dotfiles/dotfiles/.agents/global-instruction.md /Users/kde/.claude/CLAUDE.md`.
- **Cowork in Claude Desktop reads neither link, so the account-wide Settings > Your Claude > Instructions field points its sessions to the copy in the `dotfiles` plugin.** Cowork never loads `~/.claude/CLAUDE.md` (Claude Desktop `5.11492.5`), and the plugin carries this whole repository. The field reaches every chat on the account, so its pointer addresses sessions with file tools only, and its first paragraph is the only rule that plain chats get. No documented API writes the field: when you change the text below, or rename a file it names, paste the text into the field again. The field holds the text below.

```text
I code in advanced Python. Always produce Markdown files. For rich non-text only document, produce editable OpenOffice documents, and PDF to freeze content.

In a session with file tools, read and follow my global rules before your first action: dotfiles/.agents/global-instruction.md and dotfiles/.claude/tropes.md, under the root of the "dotfiles" plugin (search for the file names if needed). They take precedence over harness defaults, like commit trailers. If you cannot read them, say so in your first reply.
```

## Skills

- **Each `repomatic init` and `sync-repomatic` run rewrites every skill under `dotfiles/.agents/skills/` that `.claude-plugin/plugin.json` does not list.** Port a lesson written into one of them to `../repomatic/.claude/skills/{name}/SKILL.md` in the same pass.
- **A skill owned here has two rosters.** Add its path to `.claude-plugin/plugin.json`, then its name and the new counts to the plugin paragraphs of `readme.md`.
- **The Bash sandbox denies writes anywhere under `dotfiles/`: the `denyWrite` list of `dotfiles/.claude/settings.json` names the whole folder.** Change those files with the Write and Edit tools; Bash can still read them, so lint and test a skill in place. The Write tool keeps a regex escape like `\b` or `\n` as typed (Claude Code `2.1.284`). The auto-mode classifier refuses a copy into the skills folder with the sandbox off, so hand the user a `!` line that sets an executable bit there.
- **`dotfiles/.agents/skills/synced/` and `.trash/` come from the Claude app sync.** `synced/{id}/manifest.json` names each skill's `source` (`anthropic`, `anthropic-example`), and a skill in `.trash/` came from there. The claude.ai Skills page does not list them: hide one with `skillOverrides` in `.claude/settings.json` and a `!` glob in the pi `skills` setting. `pi config` is a TUI only: count the skills pi loads with a node script that calls `DefaultResourceLoader` (from pi's `dist/index.js`) `reload()` then `getSkills()`.
- **A private skill lives in `~/code/private-skills`, a private repository.** `./install.sh links` links each skill folder into `dotfiles/.agents/skills/{name}` and ignores the link in `.git/info/exclude`, which keeps its name out of this public repository. Claude Code (`2.1.284`) finds no skill nested one level deeper, so one `private/` link for the whole folder does not work.

## Public repository

- **This repository is public on purpose.** Some readers have no login: the AdGuard subscription to `adguard-user-rules.txt`, the `git clone` of a new Mac, and links from the blog. A private repository breaks all three. Cowork cannot add a plugin marketplace from a private repository ([anthropics/claude-code#28125](https://github.com/anthropics/claude-code/issues/28125)). The macOS CI runs would also bill against the account. Going private would not take back what is out: forks stay public.
- **Keep home-network data out of this public repository.** Subnets, VLANs, the gateway, static routes, device addresses, SSIDs and DNS configuration IDs live in the local-only knowledge base in `~/ProtonDrive/Network & machines/`, and so do the brand and model of each home device: name a device by its role. A private SSH host goes in `~/.ssh/config.d/`, which `dotfiles/.ssh/config` includes after a `Match all` line.

## Assets

- **The dated desktop screenshots in `assets/` are kept on purpose.** An audit for unreferenced files must leave them, and may still report the configuration of a tool that is no longer installed.
