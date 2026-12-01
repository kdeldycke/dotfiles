#!/usr/bin/env zsh
set -Eeuxo pipefail


######### Survey mode #########

# `set -e` stops at the first failing command, so a CI run reports exactly one
# problem however many it holds. That is affordable for a short script and not
# for this one: macos-config.sh alone is over 2200 lines, had never executed
# past its first few hundred on a runner, and every macOS deprecation hiding in
# the rest costs a full 30-to-50-minute workflow to reach. `lsregister -kill`
# and `systemsetup -setremoteappleevents` each burned one that way.
#
# With SURVEY=1 the run keeps going and records every command that would have
# aborted it, so one pass enumerates the lot. Nothing is forgiven: the report
# at the end returns non-zero while any failure was recorded, and the run stays
# red. Off by default, since a real install must still stop at the first sign
# of trouble rather than plough on through a broken state.
# Record the file and line of the command that just failed, given the `LINENO`
# the trap read. That number restarts at 1 inside a function, and every stage
# is a function, so it is added to the line where the function starts.
# `funcsourcetrace` holds that start as `file:line`, and as `file:0` for a
# sourced file, which keeps a failure in macos-config.sh on its own line there.
# Entry 1 is this function, so entry 2 is the code that failed.
survey_record() {
    local frame="${funcsourcetrace[2]:-}"
    # A file, not an array: the trap fires inside loops and command
    # substitutions, and a subshell's array append dies with the subshell.
    if [[ -n "${frame}" ]]; then
        print -r -- "${frame%:*}:$(( ${frame##*:} + $1 ))" >> "${SURVEY_LOG}"
    else
        # No calling frame: the command is at the top level of this script.
        print -r -- "${(%):-%x}:$1" >> "${SURVEY_LOG}"
    fi
}

if (( ${SURVEY:-0} )); then
    set +e
    : ${SURVEY_LOG:="${TMPDIR:-/tmp}/dotfiles-survey.log"}
    export SURVEY_LOG
    : > "${SURVEY_LOG}"
    trap 'survey_record "${LINENO}"' ERR
fi

# Print every command the survey caught, then fail if there was any.
survey_report() {
    (( ${SURVEY:-0} )) || return 0
    # Stop recording first. This function ends on a deliberate non-zero return,
    # which the trap would otherwise append to the very log it just printed.
    trap - ERR
    if [[ ! -s "${SURVEY_LOG}" ]]; then
        echo "=== Survey: no command failed ==="
        return 0
    fi
    echo "=== Survey: commands that would have aborted the run ==="
    local count entry file line
    # Collapsed by line: a failure inside a loop fires once per iteration, and
    # the same line listed forty times is still one thing to fix.
    sort "${SURVEY_LOG}" | uniq -c | sort -k2,2 | while read -r count entry; do
        file="${entry%:*}"
        line="${entry##*:}"
        printf '%s:%s (x%s)\n    %s\n' \
            "${file:t}" "${line}" "${count}" "$(sed -n "${line}p" "${file}")"
    done
    echo "=== $(sort -u "${SURVEY_LOG}" | wc -l | tr -d ' ') distinct failures ==="
    return 1
}


######### Stage selection #########

# The install procedure is decomposed into stages, each runnable on its own:
#   ./install.sh                    Full run: every stage, in the order below.
#   ./install.sh links              A single stage.
#   ./install.sh cleanup snapshot   Several stages, in the order given.
#   ./install.sh --list             Print available stage names.
STAGES=(links packages shell apps cleanup snapshot config)

if [[ "${1:-}" == "--list" ]]; then
    print -l "${STAGES[@]}"
    exit 0
fi

# Reject unknown stage names before any check or side effect below.
for stage ("$@"); do
    if (( ! ${STAGES[(Ie)${stage}]} )); then
        echo "Unknown stage: ${stage}. Available stages: ${STAGES[*]}" >&2
        exit 2
    fi
done

run_stages=("$@")
(( ${#run_stages} )) || run_stages=("${STAGES[@]}")


######### Pre-checks #########

# Every stage reads its files relative to the repository, like
# `dotfiles/.ssh/config` or `./packages.toml`, so run from there whatever the
# caller's current directory.
cd "${0:A:h}"

# The terminal running this script needs Full Disk Access: `macos-config.sh`
# writes into the containers of sandboxed apps, like Safari. No script can
# grant it, so open its pane and stop before any change. Reading the system
# TCC database works only with that access. GitHub runners skip the check.
if (( ! ${+GITHUB_WORKFLOW} )) && ! /bin/cat "/Library/Application Support/com.apple.TCC/TCC.db" > /dev/null 2>&1; then
    open "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"
    echo "Give Full Disk Access to ${TERM_PROGRAM:-this terminal}, restart it, then run this script again." >&2
    exit 1
fi

# Detect platform.
if [ "$(uname -s)" != "Darwin" ]; then
    echo "These dotfiles only targets macOS."
    exit 1
fi

# Check current shell interpreter. A standalone pipeline + $? check would be
# aborted by set -e before reaching the test: keep the pipeline in the condition.
if ! ps -p $$ | grep --quiet "zsh"; then
    echo "These dotfiles were tested with Zsh shell only."
    exit 1
fi

# Check if SIP is going to let us mess with some part of the system.
if csrutil status 2>/dev/null | grep --quiet "enabled"; then
    SIP_DISABLED=0
    echo "System Integrity Protection (SIP) is enabled."
else
    SIP_DISABLED=1
    echo "System Integrity Protection (SIP) is disabled."
fi

# Use system, BSD find command. Shared by the links and apps stages.
FIND_CLI="/usr/bin/find"


######### Sudo keep-alive #########
# Source: https://gist.github.com/cowboy/3118588

# Ask for the administrator password upfront.
# Ignore the following error returns within GitHub actions workflows:
#   sudo: a terminal is required to read the password; either use the -S option to
#   read from standard input or configure an askpass helper
sudo --validate || true

# Update existing `sudo` time stamp until script has finished.
while true; do sleep 60; sudo --non-interactive true; kill -0 "$$" || exit; done 2> /dev/null &


######### Stage: links #########

# Symlink dotfiles in user's home.
stage_links() {
    # Collect all entries within the "dotfiles" sub-folder, but the "Library",
    # ".config", ".pi", ".claude", ".agents", ".gnupg" and ".ssh".
    #
    # ".claude" and ".agents" are excluded for the same reason as LaunchAgents
    # below: ~/.claude is a real directory Claude Code writes its own runtime
    # state into (sessions, history.jsonl, projects, telemetry). Linking the
    # folder would move all of that aside into a backup and drop the live state
    # inside this git repository, so its contents are linked entry by entry.
    #
    # ".gnupg" and ".ssh" are excluded for the same reason, and the stakes are
    # higher: both hold private keys. gpg writes its keys into
    # ~/.gnupg/private-keys-v1.d and opens its agent sockets there, and ssh
    # keeps its id_* keys, known_hosts files and agent sockets in ~/.ssh.
    # Linking either folder puts that material inside this git working tree,
    # where only ignore rules keep it out of a commit, and where an agent
    # sandbox that opens ~/code can read and overwrite it. Only their tracked
    # files are linked, by name, below.
    DOT_FILES=$($FIND_CLI dotfiles -depth 1 -not -name '\.DS_Store' -not -name 'Library' -not -name '.config' -not -name '.pi' -not -name '.claude' -not -name '.agents' -not -name '.gnupg' -not -name '.ssh')
    # Collect all ".config" content, but "osc": linking that folder would put
    # whatever `osc` writes beside its configuration in this repository.
    DOT_FILES+="
$($FIND_CLI dotfiles/.config -depth 1 -not -name '\.DS_Store' -not -name 'osc')"
    # Collect all "Library" subfolders but "Application Support", "Preferences"
    # and "LaunchAgents" folders. LaunchAgents is excluded for the same reason
    # as the others: ~/Library/LaunchAgents is a real directory holding agents
    # this repository does not own (Google Updater, anything
    # `brew services` installs). Linking the folder would move all of them
    # aside into a backup and silently stop them, so its contents are linked
    # file by file below.
    DOT_FILES+="
$($FIND_CLI dotfiles/Library -depth 1 -not -name '\.DS_Store' -not -name 'Application Support' -not -name 'Preferences' -not -name 'LaunchAgents')"
    # Collect all "Preferences" subfolders.
    DOT_FILES+="
$($FIND_CLI dotfiles/Library/Preferences -depth 1 -not -name '\.DS_Store')"
    # Collect all "Application Support" subfolders but "Code" folder.
    DOT_FILES+="
$($FIND_CLI 'dotfiles/Library/Application Support' -depth 1 -not -name '\.DS_Store' -not -name 'Code')"
    # Manually add Code, Pi, LaunchAgents, agent-tooling, GnuPG and SSH files.
    #
    # The ".claude" and ".agents" entries are what keeps ~/.claude a real
    # directory: each lands beside the state Claude Code owns instead of
    # replacing the folder holding it. The loop always names a link after its
    # source, so it leaves out the links named otherwise: ~/.claude/CLAUDE.md,
    # ~/.pi/agent/AGENTS.md and ~/.claude/skills (a second link to
    # .agents/skills, already linked into ~/.agents/skills below), all created
    # after the loop.
    #
    # .pi/agent/APPEND_SYSTEM.md is a link inside this repository, to
    # .claude/tropes.md. pi expands no "@" import in AGENTS.md, so the tropes
    # reach it as an appended system prompt instead.
    DOT_FILES+="
dotfiles/Library/Application Support/Code/User/settings.json
dotfiles/Library/LaunchAgents/com.kdeldycke.clamdscan.plist
dotfiles/Library/LaunchAgents/com.kdeldycke.protonvpn-relaunch.plist
dotfiles/.pi/agent/APPEND_SYSTEM.md
dotfiles/.pi/agent/models.json
dotfiles/.pi/agent/settings.json
dotfiles/.pi/agent/extensions
dotfiles/.pi/agent/themes
dotfiles/.agents/skills
dotfiles/.claude/agents
dotfiles/.claude/output-styles
dotfiles/.claude/settings.json
dotfiles/.claude/tropes.md
dotfiles/.config/osc/oscrc
dotfiles/.gnupg/dirmngr.conf
dotfiles/.gnupg/gpg-agent.conf
dotfiles/.ssh/allowed_signers
dotfiles/.ssh/config
dotfiles/.ssh/ssh-keygen-secretive
dotfiles/.ssh/utm-host.py"

    echo "Collected dotfiles:"
    echo "${DOT_FILES}" | sort

    for FILEPATH (${(f)DOT_FILES}); do
        DESTINATION="${PWD}/${FILEPATH}"
        LINK="${HOME}/${FILEPATH#*/}"
        CURRENT_LINK="$(readlink "${LINK}" || true)"
        if [[ "${CURRENT_LINK}" != "${DESTINATION}" ]]; then
            # When the parent folder links into this repository, ${LINK} is
            # the source file itself: the backup below would move it aside and
            # ln would link it onto itself. Stop instead of converting the
            # folder here, since it can hold private keys to move by hand.
            if [[ "${LINK:h:A}" == "${DESTINATION:h:A}" ]]; then
                echo "${LINK:h} links into this repository: replace it with a real directory holding its untracked files, then re-run." >&2
                exit 1
            fi
            # Something (a link, a file, a directory...) already exists. Back it up.
            if [[ -e "${LINK}" ]]; then
                EXT=".dotfiles.bak"
                INC=0
                BACKUP="${LINK}${EXT}${INC}"
                # -e, not -f: backed-up entries can be directories (~/.gnupg,
                # ~/.claude, ...). -f never matches a directory, so the counter
                # would stall and mv would drop the next backup inside the previous
                # one instead of beside it.
                while [ -e "${BACKUP}" ]; do
                    # += instead of ++: a post-increment from 0 evaluates to 0,
                    # whose non-zero exit status trips set -e.
                    (( INC += 1 ))
                    BACKUP="${LINK}${EXT}${INC}"
                done
                echo "Backup: ${LINK} -> ${BACKUP}"
                mv "${LINK}" "${BACKUP}"
            fi
            echo "Create link: ${LINK} -> ${DESTINATION}"
            # Create missing directory structure if missing.
            LINK_FOLDER="$(dirname "${LINK}")"
            mkdir -p "${LINK_FOLDER}"
            # Force symbolic link (re-)creation. It either doesn't exist or point to the wrong place.
            ln -sf "${DESTINATION}" "${LINK_FOLDER}"
        fi
    done

    # The global instructions, which the loop above cannot link: Claude Code
    # reads them as ~/.claude/CLAUDE.md and pi as ~/.pi/agent/AGENTS.md, and
    # neither name is the source's. A link that already resolves to the source
    # stays as it is, relative or absolute. A regular file is never replaced: an
    # editor writing through the home path forks the file that way, and the
    # fork may hold edits the source lacks.
    GLOBAL_INSTRUCTION="${PWD}/dotfiles/.agents/global-instruction.md"
    if [[ ! -f "${GLOBAL_INSTRUCTION}" ]]; then
        echo "Missing source: ${GLOBAL_INSTRUCTION}" >&2
        exit 1
    fi
    for LINK in "${HOME}/.claude/CLAUDE.md" "${HOME}/.pi/agent/AGENTS.md"; do
        if [[ -L "${LINK}" && "${LINK:A}" == "${GLOBAL_INSTRUCTION:A}" ]]; then
            continue
        fi
        if [[ -e "${LINK}" && ! -L "${LINK}" ]]; then
            echo "${LINK} is a regular file: merge it into ${GLOBAL_INSTRUCTION}, remove it, then re-run." >&2
            exit 1
        fi
        echo "Create link: ${LINK} -> ${GLOBAL_INSTRUCTION}"
        mkdir -p "${LINK:h}"
        ln -sfn "${GLOBAL_INSTRUCTION}" "${LINK}"
    done

    # Claude Code reads the skills at ~/.claude/skills. When it starts before
    # that link exists, it makes a folder there for the skills synced from the
    # Claude app. The app syncs them again, so a folder holding nothing else is
    # moved aside.
    SKILLS="${PWD}/dotfiles/.agents/skills"
    LINK="${HOME}/.claude/skills"
    if [[ ! -L "${LINK}" || "${LINK:A}" != "${SKILLS:A}" ]]; then
        if [[ -d "${LINK}" && ! -L "${LINK}" ]]; then
            OWN_ENTRIES=("${LINK}"/*(DN:t))
            if (( ${#OWN_ENTRIES:#synced} )); then
                echo "${LINK} holds more than synced skills: move them into ${SKILLS}, then re-run." >&2
                exit 1
            fi
            mv "${LINK}" "${LINK}.dotfiles.bak.$(date +%s)"
        fi
        echo "Create link: ${LINK} -> ${SKILLS}"
        mkdir -p "${LINK:h}"
        ln -sfn "${SKILLS}" "${LINK}"
    fi

    # Private skills live in ~/code/private-skills, a repository with no remote.
    # Each is linked beside the others, and the link is excluded in this clone
    # alone, so the public repository never names it.
    EXCLUDE="${PWD}/.git/info/exclude"
    for SKILL ("${HOME}"/code/private-skills/*(N/)); do
        [[ -f "${SKILL}/SKILL.md" ]] || continue
        LINK="${SKILLS}/${SKILL:t}"
        if [[ -d "${LINK}" && ! -L "${LINK}" ]]; then
            echo "${LINK} is a folder of this repository: rename the private skill ${SKILL}." >&2
            exit 1
        fi
        [[ "${LINK:A}" == "${SKILL:A}" ]] || ln -sfn "${SKILL}" "${LINK}"
        ENTRY="dotfiles/.agents/skills/${SKILL:t}"
        grep -qxF "${ENTRY}" "${EXCLUDE}" 2> /dev/null || print -r -- "${ENTRY}" >> "${EXCLUDE}"
    done

    # On a machine with no ~/.gnupg or ~/.ssh yet, the loop above creates them
    # with the default umask while linking files into them. gpg then
    # warns on every run that its home directory is readable by others, and
    # both hold private keys, so tighten them here rather than leaving each new
    # machine to be fixed by hand.
    chmod 700 "${HOME}/.gnupg" "${HOME}/.ssh"
}


######### Stage: packages #########

# OS updates, Homebrew bootstrap and the full package restore via mpm.
stage_packages() {
    # Command line tools provides a copy of git.
    xcode-select --install || true

    # Install recommended macOS updates only: --all can also stage a
    # reboot-wanting OS upgrade in the middle of the bootstrap.
    #
    # Skipped on GitHub runners. The image is discarded at the end of the job,
    # so patching it buys nothing, and --recommended still pulls whole
    # multi-gigabyte point releases ("Downloading macOS Tahoe 26.6.1"): that
    # download was both the longest step of the run and, since softwareupdate
    # has no verbosity flag and prints one line per progress tick off a TTY,
    # the bulk of the log.
    if (( ! ${+GITHUB_WORKFLOW} )); then
        sudo softwareupdate --install --recommended
    fi

    # Check if homebrew is already installed. See: https://unhexium.net/zsh/how-to-check-variables-in-zsh/
    # This also install xcode command line tools.
    if (( ! ${+commands[brew]} )); then
        # Install Homebrew without prompting for user confirmation.
        NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
        # The installer puts brew on the PATH of later shells only, through
        # /etc/paths.d/homebrew. Without this line, every brew and mpm call
        # below fails with `command not found`.
        eval "$(/opt/homebrew/bin/brew shellenv)"
    fi

    # Activate brew analytics in GitHub actions, to prevent overzealous maintainers for
    # removing perfectly working packages on the pretense nobody uses them.
    if (( ! ${+GITHUB_WORKFLOW} )); then
        brew analytics on
    else
        brew analytics off
    fi

    # Refresh our local copy of package index.
    brew update

    # Fetch latest packages.
    brew upgrade

    # Add taps.
    brew tap jorgelbg/tap

    # Trust the specific third-party formulae I install from untrusted taps.
    # pinentry-touchid is not in homebrew-core: it clears the notability bar on
    # stars but not the "actively maintained upstream" one, its last release
    # being v0.0.3 in 2022. It is what releases the GPG passphrase behind Touch
    # ID, so signing falls back to typing it by hand without this.
    brew trust --formula jorgelbg/tap/pinentry-touchid

    brew install "python@3.14"

    # Install mpm.
    brew install meta-package-manager

    # Refresh all package managers.
    mpm --verbosity INFO sync

    # Install all my packages but skip [mas] section (there is a circular
    # dependency as mas needs to be install by brew first).
    # XXX This edge-case should be taken care of upstream by mpm.
    # The release-age cooldown of the mpm configuration skips each manager that
    # cannot enforce it, like brew, cask and vscode. best-effort installs their
    # packages anyway, and the other managers still enforce it.
    mpm --cooldown best-effort --verbosity INFO --no-mas restore ./packages.toml
}


######### Stage: shell #########

# Zsh plugins and completions.
stage_shell() {
    # Install zinit. NO_EDIT keeps the installer from appending its loader and
    # annexes to ~/.zshrc, a link into this repository that already loads zinit.
    # NO_TUTORIAL skips the usage text it prints at the end.
    NO_EDIT=1 NO_TUTORIAL=1 sh -c "$(curl -fsSL https://raw.githubusercontent.com/zdharma-continuum/zinit/HEAD/scripts/install.sh)"

    # Fix "zsh compinit: insecure directories" error.
    sudo chown -R $(whoami) "$(brew --prefix)/share/zsh" "$(brew --prefix)/share/zsh/site-functions"
    chmod u+w "$(brew --prefix)/share/zsh" "$(brew --prefix)/share/zsh/site-functions"

    # Generate pip and mpm completion. macOS ships no unversioned python binary.
    python3 -m pip completion --zsh > ~/.zfunc/_pip
    _MPM_COMPLETE=zsh_source mpm > ~/.zfunc/_mpm

    # Force zinit self-upgrade. Run in an interactive child shell, where .zshrc
    # defines the zinit function.
    zsh -ic "zinit self-update && zinit delete --clean --yes && zinit update"
}


######### Stage: apps #########

# Mac App Store packages and per-application setup.
stage_apps() {
    # htop-osx requires root privileges to correctly display all running processes.
    sudo chown root:wheel "$(brew --prefix)/bin/htop"
    sudo chmod u+s "$(brew --prefix)/bin/htop"

    # Upgrade all desktop apps. Skipped on GitHub runners: mas needs an Apple ID
    # interactively signed into the App Store app, which hosted runners don't
    # have, so every install hangs until mpm's per-package timeout and fails.
    if (( ! ${+GITHUB_WORKFLOW} )); then
        mpm --mas --verbosity INFO restore ./packages.toml
    fi

    # Remove unused apps. Two things make this fail quietly, and the `|| true`
    # that covers an already-removed app swallows both:
    #   - `mas uninstall` needs root to delete a bundle out of /Applications.
    #     The sudo keep-alive above keeps this non-interactive.
    #   - mas resolves installed apps through Spotlight, so a bundle that is
    #     present but unindexed fails as "No installed apps with ADAM ID". That
    #     is how GarageBand survived every pass. mas indexes what it finds as it
    #     runs, but the index lands too late for that same invocation.
    sudo mas uninstall 682658836 || true  # GarageBand
    sudo mas uninstall 361309726 || true  # Pages

    # Open apps so I'll not forget to login. Skipped on GitHub runners: there is
    # nobody there to log in, and an app that stops on a first-launch system
    # prompt (ProtonVPN asks to approve its VPN configuration) never finishes
    # launching, so `open -a` blocks until the job hits its timeout. The
    # trailing `|| true` only covers a missing app, not a hang.
    if (( ! ${+GITHUB_WORKFLOW} )); then
        APP_NAMES="
adguard
ProtonVPN
"
        for APP_NAME (${(f)APP_NAMES})
        do
            # Do not fail on missing app
            open -a "${APP_NAME}" || true
        done
    fi

    # Clear plugin cache
    qlmanage -r
    qlmanage -r cache

    # Configure SwiftBar. The plugin folder is kept out of ~/Library/Application
    # Support/SwiftBar, which is SwiftBar's own data directory: it writes its
    # diagnostics reports there and gives every plugin a state folder under
    # Plugins/. Scanning that tree makes SwiftBar load its own output as
    # plugins, which is how a system report ended up in the menu bar.
    # ~/.swiftbar is the alternative SwiftBar itself looks for, and it keeps the
    # app's state out of this repository.
    BAR_PLUGINS_FOLDER="${HOME}/.swiftbar"
    mkdir -p "${BAR_PLUGINS_FOLDER}"
    ln -sf "$(mpm --bar-plugin-path)" "${BAR_PLUGINS_FOLDER}/meta_package_manager.7h.py"
    chmod +x "${BAR_PLUGINS_FOLDER}/"*.(sh|py|rb)
    # One flat list with every outdated package in view, in place of one folded
    # section per manager. SwiftBar passes this file to the plugin as variables.
    print -r -- '{"VAR_GROUP_BY_MANAGER":"false"}' >"${BAR_PLUGINS_FOLDER}/meta_package_manager.7h.vars.json"
    # A running app rewrites its preferences from memory when it quits, so the
    # write below has to land while SwiftBar is stopped. The `open -a` further
    # down brings it back. `|| true` covers a SwiftBar that was never started,
    # which is the case on a fresh machine and on a GitHub runner.
    killall SwiftBar || true
    defaults write com.ameba.SwiftBar PluginDirectory -string "${BAR_PLUGINS_FOLDER}"
    # The rest of this stage seeds an app's profile by launching it, so it needs
    # a real login session and is skipped on GitHub runners. Without a session
    # the apps never come up and every step below takes the script down with it
    # under `set -e`: `killall` exits non-zero when its target never started,
    # and the `find` for the Tor profile exits non-zero when the directory that
    # launch was supposed to create is missing, which also leaves TB_CONFIG_DIR
    # empty and points the writes below at the filesystem root.
    if (( ! ${+GITHUB_WORKFLOW} )); then
        open -a SwiftBar

        # Open Tor Browser once in the background to create its default profile,
        # then close it. A first launch can wait on the Gatekeeper dialog for an
        # app downloaded from the Internet, so wait up to 2 minutes for the
        # profile folder. Without it, TB_CONFIG_DIR stays empty and every write
        # below would go to the filesystem root: skip them instead.
        open -g -a "Tor Browser"
        TB_CONFIG_DIR=""
        for _ in {1..24}; do
            TB_CONFIG_DIR=$($FIND_CLI "${HOME}/Library/Application Support/TorBrowser-Data/Browser" -maxdepth 1 -iname "*.default" 2> /dev/null || true)
            [[ -n "${TB_CONFIG_DIR}" ]] && break
            sleep 5
        done
        # Let the first start finish writing the profile before closing it.
        sleep 10
        killall "firefox" || true
        if [[ -z "${TB_CONFIG_DIR}" ]]; then
            echo "Tor Browser created no profile: open it once by hand, then run './install.sh apps' again." >&2
        else
            # Show TorBrowser bookmark toolbar.
            # Heredoc body and its EOF stay unindented: `<<-` strips leading tabs
            # only, so an indented terminator would never close the document.
            tee -a "$TB_CONFIG_DIR/xulstore.json" <<-EOF
{"chrome://browser/content/browser.xhtml": {
    "PersonalToolbar": {"collapsed": "false"}
}}
EOF
            # Set TorBrowser bookmarks in toolbar.
            # Source: https://yro.slashdot.org/story/16/06/08/151245/kickasstorrents-enters-the-dark-web-adds-official-tor-address
            # Entries stay unindented: leading blanks would end up in the values.
            BOOKMARKS="
https://protonmailrmez3lotccipshtkleegetolb73fuirgj7r4o4vfu7ozyd.onion,ProtonMail,ehmwyurmkort,eqeiuuEyivna
http://piratebayo3klnzokct3wt5yyxb2vpebbuyjl7m623iaxmqhsd52coid.onion,PirateBay,nnypemktnpya,dvzeeooowsgx
"
            TB_BOOKMARK_DB="$TB_CONFIG_DIR/places.sqlite"
            # Remove all bookmarks from the toolbar.
            sqlite3 -echo -header -column "$TB_BOOKMARK_DB" "DELETE FROM moz_bookmarks WHERE parent=(SELECT id FROM moz_bookmarks WHERE guid='toolbar_____'); SELECT * FROM moz_bookmarks;"
            # Add bookmarks one by one.
            for BM_INFO (${(f)BOOKMARKS})
            do
                BM_URL=$(echo $BM_INFO | cut -d',' -f1)
                BM_TITLE=$(echo $BM_INFO | cut -d',' -f2)
                BM_GUID1=$(echo $BM_INFO | cut -d',' -f3)
                BM_GUID2=$(echo $BM_INFO | cut -d',' -f4)
                sqlite3 -echo -header -column "$TB_BOOKMARK_DB" "INSERT OR REPLACE INTO moz_places(url, hidden, guid, foreign_count) VALUES('$BM_URL', 0, '$BM_GUID1', 1); INSERT OR REPLACE INTO moz_bookmarks(type, fk, parent, title, guid) VALUES(1, (SELECT id FROM moz_places WHERE guid='$BM_GUID1'), (SELECT id FROM moz_bookmarks WHERE guid='toolbar_____'), '$BM_TITLE', '$BM_GUID2');"
            done
            sqlite3 -echo -header -column "$TB_BOOKMARK_DB" "SELECT * FROM moz_bookmarks; SELECT * FROM moz_places;"

            # Force installation of Firefox plugins.
            # For privacy extensions, see: https://github.com/arkenfox/user.js/wiki/4.1-Extensions
            # Tor Browser serves testing here, not anonymity: the extra extensions
            # and their full filter sets are intentional, although the Tor Project
            # advises against add-ons.
            # uBlock Origin 1.76.6, published on 20 November 2026: a first
            # install takes a release older than the cooldown, then Tor Browser
            # updates the add-on itself. Bump the URL and the hash together by
            # hand. An installed copy stays, so a later run never downgrades it.
            UBO_XPI="$TB_CONFIG_DIR/extensions/uBlock0@raymondhill.net.xpi"
            if [[ ! -e "${UBO_XPI}" ]]; then
                wget "https://addons.mozilla.org/firefox/downloads/file/5282683/ublock_origin-1.76.6.xpi" -O "${UBO_XPI}.part"
                echo "debffadf7d5117bd2d4e9218e27bfdf3112544fd2e87f14882d274a11dc95375  ${UBO_XPI}.part" | shasum -a 256 --check
                mv "${UBO_XPI}.part" "${UBO_XPI}"
            fi
            # ClearURLs 1.28.0, published on 21 November 2026, pinned the same
            # way. It strips hundreds of tracking parameters that uBlock Origin's
            # lists leave, and skips redirect pages that no list handles.
            CLEARURLS_XPI="$TB_CONFIG_DIR/extensions/{74145f27-f039-47ce-a470-a662b129930a}.xpi"
            if [[ ! -e "${CLEARURLS_XPI}" ]]; then
                wget "https://addons.mozilla.org/firefox/downloads/file/5286652/clearurls-1.28.0.xpi" -O "${CLEARURLS_XPI}.part"
                echo "693601ba1f21c6940374f76acc2dd4bd3201869b0fe10ab1b927b593ee2508d1  ${CLEARURLS_XPI}.part" | shasum -a 256 --check
                mv "${CLEARURLS_XPI}.part" "${CLEARURLS_XPI}"
            fi
        fi

        # Open IINA at least once in the background to let it register its Safari extension.
        # Then close it after a while to not block script execution.
        # This also pop-up a persistent, but non-blocking dialog:
        # "XXX.app is an app downloaded from the Internet. Are you sure you want to open it?"
        open --wait-apps -g -a "IINA" & sleep 20s; killall "IINA" || true
    fi

    # Force Neovim plugin upgrades. vim.pack.update() opens a confirmation
    # buffer for review, so force=true is required to apply them unattended.
    nvim --headless -c "lua vim.pack.update(nil, { force = true })" -c "qall!"
}


######### Stage: cleanup #########

# Package caches, orphans, trash and DNS cache.
stage_cleanup() {
    mpm --verbosity INFO cleanup
    brew services cleanup

    # Empty the Trash on the startup disk and all mounted volumes.
    trash=(~/.Trash/*(N) /Volumes/*/.Trashes/*(N))
    (( ${#trash} )) && rm -rf "${trash[@]}" || true

    # Flush the DNS resolver cache.
    sudo dscacheutil -flushcache
    sudo killall -HUP mDNSResponder
}


######### Stage: snapshot #########

# Record the versions of currently installed packages into packages.toml.
stage_snapshot() {
    mpm --verbosity INFO snapshot --update-version ./packages.toml
}


######### Stage: config #########

# Apply the full macOS configuration. Warning: kills Terminal at the end.
stage_config() {
    export SIP_DISABLED
    source ./macos-config.sh
    unset SIP_DISABLED
}


######### Stage driver #########

for stage ("${run_stages[@]}"); do
    echo "=== Stage: ${stage} ==="
    "stage_${stage}"
done

# Last command on purpose: its status becomes the script's, so a survey run
# that recorded anything exits non-zero. A no-op outside survey mode.
survey_report
