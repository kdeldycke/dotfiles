# Kevin's dotfiles

Dot-files and system configuration for Python developers on **macOS** with Apple Silicon hardware.

![Mac OS X 10.13 High Sierra solarized terminal and vim](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/macos-10.13.jpeg)

## Features

- Aimed at Python programmers using `Neovim` and `VisualStudio Code`.
- Targets `ZSH` shell (now the [default since Catalina](https://support.apple.com/en-gb/HT208050)).
- Produce colored output for most of shell commands.
- All color schemes are based on [Monokai](https://web.archive.org/web/20161107090516/http://www.monokai.nl/blog/2006/07/). The terminal uses the [Monokai Soda](https://github.com/lysyi3m/macos-terminal-themes#monokai-soda-download) variant instead of the [official Monokai Pro terminal themes](https://monokai.pro/terminal): all Pro variants [map orange to the ANSI blue slot](https://github.com/monokai-pro/sublime-text/issues/45), which breaks any tool relying on blue semantically (`ls` directory listings, `git diff` headers, `man` highlights, `dircolors`). Monokai Soda keeps purple in the blue slot and has higher contrast on dark backgrounds.
- Terminal and coding font is [Source Code Pro](https://en.wikipedia.org/wiki/Source_Code_Pro).
- Keeps macOS fast, lean and secure.

## Pre-installation

1. To reinstall a Mac from scratch, download macOS from the `App Store.app`. A new Mac starts at step 3.

2. Plug a USB drive to your machine, format it with the Disk Utility app, double-check it is mounted at `/Volumes/Untitled`, and finally [flash it with the macOS image](https://support.apple.com/en-us/HT201372):

   ```shell-session
   $ sudo /Applications/Install\ macOS\ 27\ Golden\ Gate.app/Contents/Resources/createinstallmedia --volume /Volumes/Untitled --nointeraction
   ```

   Then start the Mac from the USB drive, and reinstall macOS.

3. Create a user, and log in.

4. In `System Settings.app` → `Privacy & Security` → `Full Disk Access`, click the `+` button, go to `Applications` → `Utilities`, and choose `Terminal.app`:

   ![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/terminal-full-disk-access.png)

## Install

1. Install the Command Line Tools, which provide `git`:

   ```shell-session
   $ xcode-select --install
   ```

   Wait until the installer window says the software was installed. On a new Mac, `git` is only a stub: a `git clone` run before this step starts the same installer, clones nothing, and must run again.

2. Clone this repository into `~/code/dotfiles`, the path that the agent instructions and skills name:

   ```shell-session
   $ git clone https://github.com/kdeldycke/dotfiles.git ~/code/dotfiles
   ```

3. Install the dotfiles:

   ```shell-session
   $ cd ~/code/dotfiles
   $ /bin/zsh ./install.sh 2>&1 | tee ./install.log
   ```

### Stages

The install procedure is decomposed into stages, executed in this order on a full run:

| Stage      | What it does                                                                                 |
| :--------- | :------------------------------------------------------------------------------------------- |
| `links`    | Symlink the dotfiles into the home folder.                                                   |
| `packages` | macOS updates, Homebrew bootstrap, and package restore from `packages.toml` via `mpm`.       |
| `shell`    | Zsh plugins (zinit) and shell completions.                                                   |
| `apps`     | Mac App Store packages and per-application setup (QuickLook, Tor Browser, IINA, Neovim).     |
| `cleanup`  | Package caches and orphans, Trash, DNS cache.                                                |
| `snapshot` | Record the versions of installed packages into `packages.toml`.                              |
| `config`   | Apply the whole `macos-config.sh`. Quits `Terminal.app` at the end, unless the run is in it. |

The `config` stage is going away: no machine is set up by `macos-config.sh` anymore. Each of its settings is moving to a record of [kdeldycke/inframac](https://github.com/kdeldycke/inframac), which is generic, documented and actively maintained.

The `workstation` role of inframac installs the apps and tools of my full desktop, the ones of its taps included. `packages.toml` keeps my personal packages.

Each stage can be run on its own, or combined with others in the order given:

```shell-session
$ ./install.sh links
$ ./install.sh cleanup snapshot
```

`./install.sh --list` prints the available stage names.

## Post-installation

Manual setup required to finish up the perfect configuration.

This is a list of manual post-installation steps required to fully configure the system. Haven't found any way to automate them all.

### `System Preferences.app`

01. In `Displays`, set external monitor scale:

    ![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/external-display-scale.png)

02. In `Touch ID` → `Add other fingerprints`.

03. In `System Settings.app` → `Privacy & Security` → `Device Control and Data Access` (the `Accessibility` permission), activate:

    - `Amethyst.app`
    - `MonitorControl.app`
    - `OpenLogi Agent.app`

    Restart Amethyst after you grant it access: a copy started before does not tile.

    ![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/accessibility-preferences.png)

04. In `System Settings.app` → `Privacy & Security` → `Full Disk Access`, turn on the two entries that these apps add, switched off, at their first launch:

    - `BlockBlock.app`, the daemon in `/Library/Objective-See/BlockBlock/`: without it, the daemon logs `Caller lacks TCC authorization for Full Disk Access` and watches nothing.
    - `KnockKnock.app`: without it, a scan skips the `Desktop` and `Downloads` folders and the data of other apps.

05. In `Security & Privacy` → `Privacy` → `Analytics & Improvements`: uncheck all options to disallow analytics sharing.

    ![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/analytics-and-improvements-preferences.png)

06. In `Security & Privacy` → `Privacy` → `Apple Advertising`: uncheck `Personalized Ads` option.

    ![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/apple-advertising-preferences.png)

07. In `System Settings.app` → `Privacy & Security` → `Developer Tools`, turn on `Terminal.app`, then quit and reopen Terminal: the switch has no effect on a Terminal started before it. The programs that Terminal starts then skip Gatekeeper and XProtect. Without it, macOS scans each new program at its first run and looks it up online, which delays that run by about 0.3 s (macOS `27.2.1`).

    ![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/developer-tools-preferences.png)

08. In `General` → `Time Machine`, add each backup disk, with encryption on. For a network share, add it here rather than with `tmutil setdestination`, which fails to save the share's password (error `-50`).

09. In `General` → `AutoFill & Passwords`, under `AutoFill from`, turn off `Passwords`. `pluginkit` lists no extension for it, so no inframac record sets it. The inframac records turn on `Proton Pass` there.

10. In `Displays` → `Night Shift`, set `Schedule` to `Sunset to Sunrise`.

11. In `General` → `Login Items & Extensions` → `Background App Activity`, turn off `Mullvad VPN.app`. This backup VPN never starts, but its root daemon runs while its switch is on. Turn the switch on again before you use the VPN.

`macos-config.sh` stops the firewall from allowing built-in software on its own, so allow `identityservicesd`, which Handoff and Universal Clipboard go through, when the firewall asks.

LuLu, which filters outgoing connections, sets itself up at its first launch. Click `Next`, allow its system extension in `General` → `Login Items & Extensions` → `Endpoint Security Extensions`, then let it filter network content. Keep `Allow Apple Programs` and `Allow DNS Traffic` on, and turn off `Allow Already Installed Programs`. Its setup screens can show no text: those three switches are then, from the top, Apple programs, installed programs and DNS traffic. In its settings, turn on `Disable Update Checks`, as Homebrew updates it. I do not import the rules of an old Mac: answering the alerts as they come builds a tighter set than one gathered over years. With `Rule Scope` on `Process`, an alert's `Block` covers every connection of the program: set it to `Remote Endpoint` to block one host only.

OverSight reports camera and microphone use through notifications. In `System Settings.app` → `Notifications` → `OverSight`, turn on `Allow notifications` and set `Alert Style` to `Persistent`, the style that OverSight calls `Alerts`. Without it, OverSight shows an error at launch and no alert after.

### Apple Account

These choices belong to the account, and I know of no way to script them. In `System Settings` → your name → `iCloud`:

| Setting                                                                                     | Value |
| :------------------------------------------------------------------------------------------ | :---- |
| `Saved to iCloud`: iCloud Mail, Books, Freeform, Image Playground, Journal, News and Stocks | off   |
| `Saved to iCloud`: every other entry, `Find My Mac` included                                | on    |
| `iCloud Drive` → `Desktop & Documents Folders`                                              | off   |

In `Photos` → `Settings` → `iCloud`, choose `Download Originals to this Mac`, so Time Machine backs up every original.

### Calendar

macOS subscribes a holiday calendar on its own, under `Other`. I keep every calendar in iCloud: Control-click that one and choose `Unsubscribe`. A deletion through EventKit or AppleScript lasts only until `dataaccessd` restarts and subscribes it again.

### Control Center

Four of its tiles are controls that macOS keeps in the database of its widget service, which no script can safely edit. In `Control Center` → `Edit Controls`, lay it out top to bottom:

1. `Wi-Fi`, then `Bluetooth` under it, with `Now Playing` in the large size on their right.
2. `AirDrop`, then the small `Home` and `Lock Screen` controls.
3. The small `Dark Mode` and `Night Shift` controls, then `Focus`.
4. `Display` in the medium size, then `Keyboard Brightness`.
5. `Sound` in the large size.

### Desktop widgets

The widget service keeps them in its database too. Control-click the desktop and choose `Edit Widgets`: weather, sunrise and world clocks on the left, a few app widgets in the middle, and the calendar's event list on the right.

### Finder

[`tools/finder_sidebar.py`](tools/finder_sidebar.py) arranges the sidebar. In `Finder` → `Settings` → `Sidebar`, also uncheck `Recents`, `Shared` and the network entries, which no script sets yet.

### Aerial

`macos-config.sh` runs [`tools/aerial_settings.py`](tools/aerial_settings.py), which writes the settings of [`assets/aerial-settings.json`](assets/aerial-settings.json) and makes Aerial the wallpaper and screen saver. The wallpaper stays paused on one still frame, since its moving video gives me nausea. When it reports that Aerial's extension is not ready, open Aerial once and run `./install.sh config` again. If a rotated screen shows a squeezed picture after a sleep or a reconnect, the extension kept that screen's unrotated size: `killall WallpaperAgent` makes it measure the screens again.

### MonitorControl

MonitorControl caps the DDC brightness range of a display at 100. A `defaults` record of the Mac's file in the private inframac inventory raises it, under the key `maxDDCOverride16(NAME@PORT)`, where `NAME` is the name MonitorControl files the display under. For a new display, run `uv run --script tools/ddc_brightness_max.py`, which prints the brightness maximum of each external display. Only a maximum above 100 needs a record.

### NetNewsWire

The inframac records set the view, and turn off the `On My Mac` account, which holds NetNewsWire's default feeds. In `NetNewsWire` → `Settings` → `Accounts`, add `iCloud`, which brings my feeds back. Then choose `View` → `Hide Read Feeds`: the app keeps it in an archived window state that no `defaults` key reaches.

### CodexBar

`macos-config.sh` enables the Claude, Claude Platform, Copilot and OpenRouter providers. Their credentials are not in this repository, so on each new Mac:

1. Sign in to Copilot with `codexbar config login --provider copilot`.
2. Create an OpenRouter API key for CodexBar, with a `$0` credit limit and an expiry date, so it cannot spend. Copy it, and run `pbpaste | codexbar config set-api-key --provider openrouter --stdin`.
3. Sign in to Claude Platform, which shows the API credit of the Claude Console and the expiry date of each grant:
   1. Run `uv run --script tools/codexbar_claude_login.py`. It waits for the Console session cookie.
   2. In Safari, open the [Console billing page](https://platform.claude.com/settings/billing) and press `⌥⌘I`.
   3. In the `Storage` tab, under `Cookies`, select `platform.claude.com`.
   4. Right-click the `sessionKey` row and click `Copy`. Do not double-click the row: Safari then opens an editor, which deletes and rewrites the cookie when it closes.
   5. Paste the row into the script and press Enter.

The Claude Platform cookie is a full login to the Console, and CodexBar keeps it in `~/.config/codexbar/config.json`. When CodexBar reports that the Console session expired, run the script again.

### mpm.app

The `workstation` role of inframac installs [kdeldycke/mpm-app](https://github.com/kdeldycke/mpm-app), the outdated-package reporter of the menu bar. The app lives in its own tap and cask, which inframac adds and trusts before it installs the app.

The app bundles its own `mpm` binary, and reads the configuration of this repository through the `~/Library/Application Support/mpm` link: `cpan = false` and the seven-day `[mpm.cooldown]` apply to it too. It resolves `PATH` through a login shell, so the cached list of `.zprofile` decides which managers it can see. `./install.sh config` places its menu bar icon.

Its build is ad-hoc signed and not notarized, so Gatekeeper blocks the first launch. Open the app, then click `Open Anyway` in `System Settings.app` → `Privacy & Security`, as [the upstream install guide](https://github.com/kdeldycke/mpm-app/blob/main/docs/install.md) describes. The app then opens a review of the macOS permissions it asked for.

### openSUSE Build Service

[`dotfiles/.config/osc/oscrc`](dotfiles/.config/osc/oscrc) reads the password from the macOS Keychain, which `osc` does not offer to choose. On each new Mac:

1. Store the password: `security add-generic-password -U -a kdeldycke -s api.opensuse.org -w`.
2. Run `osc` as `uvx --exclude-newer '1 week' --with keyring osc`.

### What no script or setting changes

- The Dock shows `Relaunch` for Finder only while you hold `Option`. `killall Finder` relaunches it without the menu.
- No command keeps a VS Code extension disabled: `code --disable-extension` lasts for one window.
- After a Secretive update, the old SecretAgent keeps running and answers no request: `ssh-add -L`, each signature and each SSH login wait until it restarts (seen from `4.0.1` to `4.1.0`, [maxgoedjen/secretive#904](https://github.com/maxgoedjen/secretive/issues/904)). Restart it with `launchctl kickstart -k gui/$(id -u)/com.maxgoedjen.Secretive.SecretAgent`. Each switch to the Secretive app also restarts it, until the app quits ([maxgoedjen/secretive#893](https://github.com/maxgoedjen/secretive/issues/893)). Each restart fails the signatures that wait.

### SSH

Secretive keeps its keys in the Secure Enclave, so no backup or copy moves them to another Mac. On each new Mac:

1. In Secretive, create the key for GitHub: an ECDSA P-384 key (*Advanced* > *Key Type*: `ecdsa-384`), at the protection level that asks for Touch ID. Copy its public key from `~/Library/Containers/com.maxgoedjen.Secretive.SecretAgent/Data/PublicKeys/` to `~/.ssh/github_secretive_p384.pub`: `.gitconfig` signs commits with it. The key's comment carries the Mac's host name: after a rename, Secretive's own copy shows the new name and yours keeps the old one, so copy it again.

2. In Secretive's Settings > Agent, set *Minimum Pending Requests Before Pending Screen* to 100, and leave *Show Pending Requests Screen* on: each request then gets its own Touch ID prompt, in turn. With the screen off, Secretive `4.0.1` stops prompting when two or more requests wait ([maxgoedjen/secretive#892](https://github.com/maxgoedjen/secretive/issues/892)). No script can set these values: Secretive keeps them in its own keychain items.

3. Log in to `gh` with the scopes that manage keys, then add that public key to GitHub as a signing key:

   ```shell-session
   $ gh auth login --git-protocol ssh --skip-ssh-key --web --scopes admin:public_key,admin:ssh_signing_key
   $ gh ssh-key add ~/.ssh/github_secretive_p384.pub --type signing --title "MacBook Pro Secure Enclave P-384 (Secretive)"
   ```

   Add it as an authentication key in [GitHub's form](https://github.com/settings/ssh/new), with the same title. An authentication key that `gh` adds belongs to GitHub CLI's authorization, so revoking GitHub CLI, as a Mac's retirement does, deletes it. The signing key stays.

4. Add it to [`dotfiles/.ssh/allowed_signers`](dotfiles/.ssh/allowed_signers). Keep the lines of older keys, so their commits still verify, and give each a `valid-before` option set to the time it stopped signing.

5. Copy `~/.ssh/config.d/` and `~/.ssh/known_hosts` from the old Mac. `config.d/` holds the private host blocks that the shared `config` includes.

`./install.sh links` links only the shared config files into `~/.ssh`. The keys stay out of this repository.

### Proton VPN

Sign in, approve the VPN configuration and the system extensions, and connect once. Then run `inframac apply` again: the app keeps its preferences in a container that appears at its first start. Make the profiles by hand: the comments of inframac's ProtonVPN records say why. From a previous Mac, copy them instead: quit the app, then `defaults write` these keys of the old preferences into the new ones:

- `profiles_{user ID}`, the data key that holds the profiles, named after the account's user ID, which `protoncore.featureflag.userId` holds. Older versions of the app wrote `profiles_{account}` instead.
- `AutoConnect_{account}` and `QuickConnect_{account}`, the IDs of the profiles they use.
- `AutoConnect`, which turns Auto Connect on.

### Safari

In `Preferences...` → `Extensions`, activate:

- `AdGuard Assistant`
- `Archive Page`
- `Consent-O-Matic`
- `SimpleLogin`
- `uBlock Origin Lite`

![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/safari-active-extensions.png)

For each one, tick `Allow in Private Browsing` and click `Always Allow on Every Website...`. With `Share across devices` on, Safari turns on by itself the web extensions that another of my devices has on.

The inframac records lay out the toolbar, with Safari quit.

[`ublock-origin-lite-settings.json`](ublock-origin-lite-settings.json) holds the setup of uBlock Origin Lite, in Safari on the Mac and on the iPhone: the filter lists, kept under Safari's 150,000 rules, and the YouTube rules of [`i5heu/ublock-hide-yt-shorts@5381e07`](https://github.com/i5heu/ublock-hide-yt-shorts/commit/5381e0724b50326e17fd4384ec10ee52d134f9ff) (MIT), which do not update by themselves, plus a copy of [`youtube-related-videos.txt`](youtube-related-videos.txt). Without Lockdown Mode, restore it from the dashboard: click the toolbar button, then `Open the dashboard`, and in `Settings` → `Backup` click `Restore...`.

With Lockdown Mode on, as on my machines, `Restore...` spins forever. It reads the file with `FileReader`, which Lockdown Mode turns off, and the per-website switch does not reach the dashboard. Set the dashboard by hand instead:

1. In `Settings`, pick `Complete` and tick `Developer mode`.
2. In `Filter lists`, tick the 7 `Annoyances` lists, `Block Outsider Intrusion into LAN`, and the Chinese, French, Persian, Hebrew and Korean lists.
3. In `Custom filters` → `Import / Export`, paste the whole of [`list.txt`](https://github.com/i5heu/ublock-hide-yt-shorts/blob/master/list.txt), [`comments.txt`](https://github.com/i5heu/ublock-hide-yt-shorts/blob/master/comments.txt), [`playables.txt`](https://github.com/i5heu/ublock-hide-yt-shorts/blob/master/playables.txt) and [`youtube-related-videos.txt`](youtube-related-videos.txt), then click `Add`. `Import and append…` reads a file, so it hangs the same way.

The file holds no per-site mode: those come back as I browse. After a change in the extension, click `Back up...`, then run `uv run --script tools/blocker_settings.py {export}`, which rewrites the file and leaves out the sites I visit. After a new rule in `youtube-related-videos.txt`, pass the settings file itself as the export.

### AdGuard

On a Mac that replaces another, start from the old Mac's settings export, which lives in Proton Drive and not in this public repository: in the AdGuard menu, `Advanced` → `Import Settings...`, pick the `.adguardsettings` file, then restart AdGuard. The export holds the filter ticks, the custom lists, the user rules and the settings. The export does not include the license: activate it after the import. Run `./install.sh config` after the import, so the settings of `macos-config.sh` apply on top. Write a new export with `Advanced` → `Export Settings...` after a filter change.

Without an export, in `Preferences...` → `Filters`, click the `+` button and subscribe to all filter lists:

![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/adguard-filter-lists-subscription.png)

That first pass is the only manual one. The six custom lists the registry does not offer subscribe themselves: `macos-config.sh` opens an `abp://subscribe` URL for each, which are the only steps of that script asking for a click. They are [`adguard-user-rules.txt`](adguard-user-rules.txt), [CERT Polska's warning list](https://cert.pl/lista-ostrzezen/) of phishing domains, the three [`i5heu/ublock-hide-yt-shorts`](https://github.com/i5heu/ublock-hide-yt-shorts) lists stripping YouTube shorts, comments and playables, and [`youtube-related-videos.txt`](youtube-related-videos.txt), which hides the videos recommended beside the one playing. AdGuard shows one dialog at a time, so the script waits until you click `Subscribe` before it opens the next one; press a key in the terminal to skip a list. Each one already subscribed is skipped, so re-running the script asks only for the lists still missing.

AdGuard keeps its filter state in a SQLite database rather than a file, so `install.sh` cannot symlink `adguard-user-rules.txt` the way it does every other dotfile, and a subscription is the only path that updates itself: a push to `main` deploys each later edit on the next refresh. Never paste the file into the `User rules` screen: that import replaces the whole list, and the two lists have different jobs.

The `User rules` screen holds the private half, and this repository carries none of it. It fills itself during ordinary browsing: the Safari AdGuard extension writes an entry there each time I switch AdGuard off for a site. So the list is disposable. A macOS reinstall starts it empty and rebuilds it site by site over a few sessions, which is why nothing here backs it up. `adguard-user-rules.txt` carries only the rules worth moving between machines, and only the ones safe to publish.

Stealth Mode drops QUIC, because AdGuard cannot rewrite the SNI of a handshake it does not proxy. A host advertising `alpn=h3` in its HTTPS DNS record then stalls on UDP 443 until the browser retries over TCP, and Safari can report that stall as `This website does not support connecting securely over HTTPS`. Exempt such a host with a `$stealth` rule: an allowlist entry alone never reaches Stealth Mode. `Filtering log` names the cause, showing `Stealth mode` in the `Filter` column of a red `quic://` row.

### Tor Browser

Tor Browser here serves testing, not anonymity, so it carries a full uBlock Origin setup that the Tor Project would advise against. `install.sh` adds a pinned version of the extension, which Tor Browser then updates itself, and does the same for ClearURLs: it strips tracking parameters and skips redirect pages that uBlock Origin's lists miss. Tor Browser starts each side-loaded add-on with `Run in Private Windows` at `Don't Allow`: in `about:addons`, set it to `Allow`, and `Allow automatic updates` to `On`. Restore its settings from [`ublock-origin-settings.json`](ublock-origin-settings.json): open the uBlock Origin dashboard, and in `Settings` click `Restore from file...`. After a change, click `Back up to file...` and run `uv run --script tools/blocker_settings.py {backup}`, which leaves out the trusted sites and my own filters.

### Claude Code

`~/.claude/settings.json` is symlinked to this repo and committed. There is no global `settings.local.json`: `~/.claude/settings.local.json` is [not a supported file](https://github.com/anthropics/claude-code/issues/35703#issuecomment-4138622633).

`enableWeakerNetworkIsolation: true` is set in the sandbox config to work around a macOS sandbox limitation: the sandbox blocks `Security.framework` IPC to `trustd`, breaking TLS certificate verification for all CGO-compiled Go binaries (`gh`, `terraform`, `tofu`, etc.) and Keychain access. `SSL_CERT_FILE` does not help because these binaries use `Security.framework` directly and ignore file-based certs ([anthropics/claude-code#34876](https://github.com/anthropics/claude-code/issues/34876)).

Claude Code reads skills and agents from the filesystem (`~/.claude/skills/` and `~/.claude/agents/`, symlinked to this repo), but Cowork and the Desktop chat resolve them from the account-level deployment store and cannot read local files ([anthropics/claude-code#76724](https://github.com/anthropics/claude-code/issues/76724), [anthropics/claude-code#84611](https://github.com/anthropics/claude-code/issues/84611)). A plugin is what reaches those surfaces, and two catalogs cover my skills:

- `kdeldycke/repomatic` carries the 22 skills and 3 agents that repository owns, which is their canonical source.
- `kdeldycke/dotfiles` carries the 8 that live only here: `agent-config-self-tune`, `diagram-design`, `fill-web-form`, `memory-review`, `rename-with-dates`, `session-title`, `shared-tree-commit` and `transcribe-recording`.

Add each in the Claude Desktop app under **Settings** → **Customize** → **Plugins**, through **Add** → **Add marketplace** → **Add from a repository**, then install its plugin from the **Discover** tab. Both verified on 2026-08-29 against Claude Code `2.1.236` and Desktop `1.37937.3`. Every skill then appears once, tagged with the catalog it came from:

![](https://raw.githubusercontent.com/kdeldycke/dotfiles/main/assets/claude-skills-by-plugin.png)

This repository's own plugin declares its eight skills by path, and its root is the repository itself, so an install carries every other file here too: more than 100 of them, assets and workflows included. Scoping that payload would mean moving the plugin root down to `dotfiles/.agents`, where `skills/` sits at the location the spec scans and all 30 skills would likely be discovered, including the repomatic ones this catalog must not republish. The wasted files are the cheaper of the two.

The version of this plugin is the date and the hash of the newest commit that changes one of its skills or its manifest, like `2026.11.6+1a2b3c4`. The page of the plugin in the Desktop app shows that string (Desktop `19.56994.1`), so it shows how old the installed copy is. A commit cannot hold its own hash, so a later commit carries the string: [`tools/plugin_version.py`](tools/plugin_version.py) writes it into both manifests, and the [`plugin-version.yaml`](.github/workflows/plugin-version.yaml) workflow fails on `main` when they hold another one.

Keeping a catalog current on every push needs the GitHub App, which grants read and write on code, workflows, issues and pull requests, so it is worth a thought before installing. Without it a plugin still updates on request, and the app polls every 20 minutes anyway.

Uploading a release archive by hand still works offline and stays the fallback: download the `repomatic-claude-plugin.zip` asset of the [latest `kdeldycke/repomatic` release](https://github.com/kdeldycke/repomatic/releases/latest) and use **Add** → **Upload plugin**. It costs an upload per release, since such a plugin reports its source as `Uploaded from file` and offers no update check. Its page shows the version from the plugin manifest (Desktop `5.1231.2`). Keep that filename version-free: the app derives the plugin name from it, and a versioned name installs a duplicate instead of updating ([anthropics/claude-code#20697](https://github.com/anthropics/claude-code/issues/20697)).

Diagnose any of this from `~/Library/Logs/Claude/main.log`, never the dialog, which reports a bare "Marketplace sync failed" naming no cause. The app keeps its copy of each account plugin in an `rpm` folder under `~/Library/Application Support/Claude/local-agent-mode-sessions/`, and the `manifest.json` there gives the `updatedAt` of each one (Desktop `19.56994.1`). Findings are tracked in [kdeldycke/repomatic#2540](https://github.com/kdeldycke/repomatic/issues/2540).

The [list of writing tropes](dotfiles/.claude/tropes.md) that every session loads draws on [AI writing tropes](https://gist.github.com/ossa-ma/f3baa9d25154c33095e22272c631f5a1), Wikipedia's [Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing), the [declauding](https://github.com/oaustegard/claude-skills/tree/main/declauding) and [deslop](https://github.com/etodanik/deslop) skills, and [load-bearing](https://github.com/louisabraham/load-bearing), a cluster analysis of 461,121 GitHub pull request descriptions.

`/wrapup-session` (the shared [skill](dotfiles/.agents/skills/wrapup-session/SKILL.md)) closes out a session: loose ends, lessons worth persisting, then local commits of the finished work. It never pushes. Claude Code cannot quit after a turn, so run it by hand before exiting; a [`SessionEnd` hook](dotfiles/.claude/hooks/wrapup-session-nudge.py) prints a reminder when an interactive exit skipped it. The hook also names each agent file that the session wrote with a mark of the closing report of the skill, like `Left to do`.

### Pi

`~/.pi/agent/settings.json` is symlinked to this repo and committed. Session logs, auth tokens and model caches stay local to the machine.

pi has no permission layer, so the [`shell-deny.ts` extension](dotfiles/.pi/agent/extensions/shell-deny.ts) applies the `Bash(...)` deny rules of the Claude Code `settings.json` to pi's `bash` tool. One list then stops both agents. The extension also sends each command to the [`bash-traps.py` hook](dotfiles/.claude/hooks/bash-traps.py) of Claude Code. The hook stops a command that holds a known trap of `rg`, `sed` or `git grep`, and gives the rewrite.

`/bye` (from the [`bye.ts` extension](dotfiles/.pi/agent/extensions/bye.ts)) runs the shared [`wrapup-session` skill](dotfiles/.agents/skills/wrapup-session/SKILL.md) as a final turn, then quits once it settles. A plain `/quit` or Ctrl+D prints a one-line reminder instead.

### OpenLogi

[OpenLogi](https://github.com/AprilNEA/OpenLogi) drives the two MX Ergo trackballs. In addition to `Accessibility` (step 03), grant `OpenLogi Agent.app` the `Input Monitoring` permission when macOS asks.

[`dotfiles/.config/openlogi/config.toml`](dotfiles/.config/openlogi/config.toml) binds their buttons to macOS desktop management and to Amethyst window commands. OpenLogi keys each binding to one physical device, not to the model: when it writes a new device key, copy the bindings under it.

OpenLogi `0.9.0` has no Smart zoom action, so the `Forward` button keeps its native function until [AprilNEA/OpenLogi#268](https://github.com/AprilNEA/OpenLogi/issues/268) closes.

### VS Code

The `workstation` role of inframac installs the [Harper](https://github.com/Automattic/harper) grammar checker, which is too noisy for everyday editing. Disable it in the Extensions view, and enable it for a proofreading pass.

## Upgrade

I'm trying to make the install procedure idempotent so you'll just have to call the script again to upgrade your system:

```shell-session
$ ./install.sh 2>&1 | tee ./install.log
```

To refresh only a part of the system, call the corresponding [stage](#stages), like `./install.sh packages` to upgrade packages without touching the rest.

## Maintenance

It mainly consist in refreshing some assets at every macOS major release:

- Regenerate [`Monokai Soda.terminal` profile](https://github.com/kdeldycke/dotfiles/blob/main/assets/Monokai%20Soda.terminal).

- Keep list of packages up-to-date:

  ```shell-session
  $ ./install.sh snapshot
  ```

- Update screenshots. 😖

- Run the [security audit](#security-audit) below.

### Security audit

At every macOS major release, I audit `macos-config.sh` against the [NIST macOS Security Compliance Project](https://github.com/usnistgov/macos_security) (mSCP) to catch security settings that the new release moved, renamed or retired. Security-related lines in the script are tagged with their stable mSCP rule id (like `system_settings_firewall_enable`) so a failing rule maps straight back to the line to update.

1. Clone the mSCP guidance for the macOS release. macOS 27 has no release branch: its guidance is in the `release_27.0` tag. Older releases have a branch named after the release (`tahoe` for macOS 26, `sequoia` for macOS 15, and so on):

   ```shell-session
   $ git clone --branch release_27.0 --depth 1 https://github.com/usnistgov/macos_security.git
   $ cd macos_security
   ```

2. Build a tailored CIS level 1 baseline. The interactive prompts let me exclude the deliberate exemptions listed below and set my own organization-defined values (like the 600 seconds screen saver timeout, the audit retention of `/etc/security/audit_control`, or `time.euro.apple.com` as time server):

   ```shell-session
   $ uv run --with-requirements requirements.txt scripts/generate_baseline.py --keyword cis_lvl1 --tailor
   ```

3. Generate the compliance script from the tailored baseline and run it in check-only mode:

   ```shell-session
   $ uv run --with-requirements requirements.txt scripts/generate_guidance.py --script custom/baselines/cis_lvl1_macos_27.0.yaml
   $ sudo zsh build/cis_lvl1_macos_27.0/cis_lvl1_macos_27.0_compliance.sh --check
   $ sudo zsh build/cis_lvl1_macos_27.0/cis_lvl1_macos_27.0_compliance.sh --stats
   ```

4. Reconcile every failing rule: port the rule's `fix` command into `macos-config.sh` (tagged with its mSCP rule id), or add the rule to the exemption list below. Then re-run `macos-config.sh` and check again: macOS upgrades silently reset some settings (launchd service overrides and `pmset` values in particular), and re-running the script is the intended remedy. Rules marked "implemented by a Configuration Profile" have no CLI equivalent: generate the profiles with `--profiles` (or `--consolidated-profile`) and import them via `System Settings.app` → `Privacy & Security` → `Profiles`.

Deliberate exemptions, to exclude when tailoring the baseline:

- `os_airdrop_disable`: AirDrop stays enabled, on all interfaces.
- `os_gatekeeper_enable`: Gatekeeper assessments stay on, but I disable the `LSQuarantine` prompt, and Terminal bypasses them through Developer Tools, from *Post-installation* step 7 or the `SIP_DISABLED` branch of the script.
- `os_handoff_disable`: Handoff between my devices stays enabled.
- `os_loginwindow_adminhostinfo_disabled`: I show the hostname at the login window on purpose.
- `pwpolicy_*`: no password lockout, history or rotation policy on a personal machine.
- `system_settings_firewall_enable` and `system_settings_firewall_stealth_mode_enable`: enforced with `socketfilterfw` instead of a configuration profile, so the check (which reads the managed preference) can report a false failure while the firewall is actually on.

Rules that stay check-only without an MDM, to carry into the generated configuration profile instead of `macos-config.sh`: `os_mail_summary_disable`, `os_notes_transcription_disable`, `os_notes_transcription_summary_disable`, `os_on_device_dictation_enforce`, `os_software_update_deferral`, `os_writing_tools_disable`, `system_settings_external_intelligence_disable` and `system_settings_external_intelligence_sign_in_disable`. A few others (Siri, AirPlay receiver, Internet Sharing) are set by `macos-config.sh` through their real preference keys, but only the corresponding profile payload prevents re-enablement. `system_settings_time_machine_encrypted_configure` stays manual: encryption is picked when selecting the backup disk.

## Versions

Only the current default `main` branch is supported and actively maintained. Older branches are available for archive.

- [macOS 27 (Golden Gate)](https://github.com/kdeldycke/dotfiles/tree/main) (current)
- [macOS 26 (Tahoe)](https://github.com/kdeldycke/dotfiles/tree/macos-26)
- [macOS 15 (Sequoia)](https://github.com/kdeldycke/dotfiles/tree/macos-15)
- [macOS 14 (Sonoma)](https://github.com/kdeldycke/dotfiles/tree/macos-14)
- [macOS 13 (Ventura)](https://github.com/kdeldycke/dotfiles/tree/macos-13)
- [macOS 12 (Monterey)](https://github.com/kdeldycke/dotfiles/tree/macos-12)
- [macOS 11 (Big Sur)](https://github.com/kdeldycke/dotfiles/tree/macos-11)
- [macOS 10.15 (Catalina)](https://github.com/kdeldycke/dotfiles/tree/macos-10.15)
- [macOS 10.14 (Mojave)](https://github.com/kdeldycke/dotfiles/tree/macos-10.14)
- [macOS 10.13 (High Sierra)](https://github.com/kdeldycke/dotfiles/tree/macos-10.13)
- [macOS 10.12 (Sierra)](https://github.com/kdeldycke/dotfiles/tree/macos-10.12)

Former [support of Kubuntu and Ubuntu Server Linux distributions has been dropped](https://github.com/kdeldycke/dotfiles/commit/e667245f6a4c90c6d41907e392adb74c5acfcf13). You can still find these as dedicated branches, but all are quite ancient (2016).

## Resources

- [`ingrino`'s dotfiles](https://github.com/lingrino/dotfiles)
- [Mathias Bynens `.macos`](https://github.com/mathiasbynens/dotfiles/blob/master/.macos)

## License

For convenience, some third party code and assets are hard-copied in place. These particular items have their own license and copyright:

- [Monokai Soda](https://github.com/lysyi3m/macos-terminal-themes#monokai-soda-download).

The rest of the content is configuration and code I accumulated over years. Some was heavily inspired by other dotfiles repositories. But each time I borrow something, I try to credit the author and/or point to the source. You should be able to trace back the origin of things by looking at the commit history.

If you can't find any clue about an external source, then assume it is original content I produced, which I released under the [BSD 2-Clause License](LICENSE.md).
