###############################################################################
# Zinit
###############################################################################

if [[ ! -f $HOME/.local/share/zinit/zinit.git/zinit.zsh ]]; then
    print -P "%F{33} %F{220}Installing %F{33}ZDHARMA-CONTINUUM%F{220} Initiative Plugin Manager (%F{33}zdharma-continuum/zinit%F{220})…%f"
    command mkdir -p "$HOME/.local/share/zinit" && command chmod g-rwX "$HOME/.local/share/zinit"
    command git clone https://github.com/zdharma-continuum/zinit "$HOME/.local/share/zinit/zinit.git" && \
        print -P "%F{33} %F{34}Installation successful.%f%b" || \
        print -P "%F{160} The clone has failed.%f%b"
fi

source "$HOME/.local/share/zinit/zinit.git/zinit.zsh"
autoload -Uz _zinit
(( ${+_comps} )) && _comps[zinit]=_zinit


###############################################################################
# Zsh Parameters
###############################################################################
# Source: http://zsh.sourceforge.net/Doc/Release/Parameters.html#Parameters-Used-By-The-Shell

# Prefer US English and use UTF-8
LANG="en_US.UTF-8"
LC_ALL=$LANG

# Setting history length
HISTSIZE=999999
SAVEHIST=$HISTSIZE

# Make some commands not show up in history
HISTORY_IGNORE='(l|ls|ll|cd|cd ..|pwd|exit|date|history)'

# Binds Up and Down to a history search, backwards and forwards.
# Source: https://unix.stackexchange.com/a/97844
bindkey "^[[A" history-beginning-search-backward
bindkey "^[[B" history-beginning-search-forward


###############################################################################
# Zsh Options
###############################################################################
# Source: http://zsh.sourceforge.net/Doc/Release/Options.html

## Changing Directories
# If a command is issued that can't be executed as a normal command, and the
# command is the name of a directory, perform the cd command to that directory.
setopt auto_cd

## Completion
setopt complete_in_word
# Whenever a command completion is attempted, make sure the entire command path
# is hashed first.
setopt hash_list_all

## Expansion and Globbing
# Make globbing (filename generation) un-sensitive to case.
# Bug: zsh-autosuggestions doesn't respect that parameter: https://github.com/zsh-users/zsh-autosuggestions/issues/239
unsetopt case_glob
# In order to use #, ~ and ^ for filename generation grep word
# *~(*.gz|*.bz|*.bz2|*.zip|*.Z) -> searches for word not in compressed files
# don't forget to quote '^', '~' and '#'!
setopt extended_glob
# Lets files beginning with a . be matched without explicitly specifying the dot.
setopt glob_dots

## History
# Append history list to the history file; this is the default but we make sure
# because it's required for share_history.
setopt append_history
# Save each command's beginning timestamp and the duration to the history file.
setopt extended_history
# Expire duplicate entries first when trimming history.
setopt hist_expire_dups_first
# If a new command line being added to the history list duplicates an older
# one, the older command is removed from the list.
setopt hist_ignore_all_dups
# Remove superfluous blanks before recording entry.
setopt hist_reduce_blanks
# Don't execute immediately upon history expansion.
setopt hist_verify
# Import new commands from the history file also in other zsh-session.
setopt share_history

## Input/Output
# Turns on spelling correction for all arguments.
setopt correct_all
# Turns on interactive comments; comments begin with a #.
setopt interactive_comments

## Job Control
# Display PID when suspending processes as well.
setopt long_list_jobs
# Report the status of backgrounds jobs immediately.
setopt notify

## Shell Emulation
# Use zsh style word splitting.
unsetopt sh_word_split

## Zle
# Avoid beeps and visual bells.
unsetopt beep


###############################################################################
# Environment
###############################################################################
# Disable Pi startup network activity, including update checks.
export PI_OFFLINE=1

# Route SSH agent through Secretive for Touch ID-gated signing.
# Required for git commit signing (gpg.ssh.defaultKeyCommand = ssh-add -L).
# IdentityAgent in ~/.ssh/config handles SSH auth, but ssh-add and ssh-keygen
# still need SSH_AUTH_SOCK to reach the agent.
# https://github.com/maxgoedjen/secretive/issues/194
# https://github.com/maxgoedjen/secretive/issues/402
export SSH_AUTH_SOCK="$HOME/Library/Containers/com.maxgoedjen.Secretive.SecretAgent/Data/socket.ssh"
launchctl setenv SSH_AUTH_SOCK "$SSH_AUTH_SOCK"


###############################################################################
# Zinit Packages & Plugins
###############################################################################

# Invoke first to let it color GCC, Less, Grep, ag and fast-syntax-highlighting.
zinit pack for dircolors-material

# Overrides the LS_COLORS environment variable set above with more up to date and finer details.
zinit pack for ls_colors

zinit light zsh-users/zsh-completions

# Load custom completion.
fpath=( ~/.zfunc "${fpath[@]}" )

# Initialize completion.
# See: https://github.com/Aloxaf/fzf-tab/issues/61
zpcompinit; zpcdreplay

# Default options for fd, a faster find.
# XXX Replace FD_DEFAULTS with proper standard envvar in the future: https://github.com/sharkdp/fd/issues/362
export FD_DEFAULTS="--one-file-system --follow --unrestricted --exclude .git --exclude node_modules"
alias fd="fd $FD_DEFAULTS"

# Configure fzf and its Zsh integration. Sources:
# https://github.com/sharkdp/fd?tab=readme-ov-file#using-fd-with-fzf
# https://github.com/junegunn/fzf?tab=readme-ov-file#respecting-gitignore
export FZF_DEFAULT_COMMAND="fd $FD_DEFAULTS --type file"
export FZF_CTRL_T_COMMAND="$FZF_DEFAULT_COMMAND"
export FZF_ALT_C_COMMAND="fd $FD_DEFAULTS --type directory"
export FZF_DEFAULT_OPTS="--ansi"
zinit light Aloxaf/fzf-tab

zinit light zdharma-continuum/fast-syntax-highlighting

zinit light zsh-users/zsh-history-substring-search

# Autosuggestion plugin config.
ZSH_AUTOSUGGEST_STRATEGY=(history completion)
#ZSH_AUTOSUGGEST_MANUAL_REBIND=1
zinit light zsh-users/zsh-autosuggestions

zinit light MichaelAquilina/zsh-autoswitch-virtualenv


###############################################################################
# Claude Code
###############################################################################

# Always use maximum thinking effort for Claude Code.
export CLAUDE_CODE_EFFORT_LEVEL=max

# claude --resume shows session names. Without --name they all look identical for a
# given directory. Timestamp first, folder last: Terminal.app truncates from the
# left, so the folder path survives in narrow tabs, keeping them visually grouped
# by project. The timestamp differentiates sessions in the --resume picker.
# Claude Code renames a session whose name a live session already holds, with a
# random suffix. Two launches in one folder within one minute collide, so the
# name then gets seconds. ~/.claude/sessions/{pid}.json lists the live names.
# XXX: Ideally the session would be auto-renamed with a conversation summary on
# exit. No hook or CLI mechanism exists yet to automate /rename. Track upstream:
#   https://github.com/anthropics/claude-code/issues/44786
#   https://github.com/anthropics/claude-code/issues/34243
#   https://github.com/anthropics/claude-code/issues/15762
claude() {
    # An agent's tool shell sets `nobareglobqual`, which turns the `(N)` below
    # into a literal and fails the call on `no matches found`: use zsh defaults.
    emulate -L zsh
    local stamp="$(date +%m-%d@%H:%M:%S)" f
    local name="${stamp%:*} ${PWD/#$HOME/~}"
    for f in ~/.claude/sessions/<->.json(N); do
        if command grep -qF "\"name\":\"$name\"" "$f" && kill -0 "${f:t:r}" 2>/dev/null; then
            name="$stamp ${PWD/#$HOME/~}"
            break
        fi
    done
    command claude --name "$name" "$@"
}

# Attach Pi to the local oMLX server, the omlx provider of
# ~/.pi/agent/models.json on http://127.0.0.1:8000/v1. --provider keeps the
# model name from resolving to another provider that lists the same model.
#
# This always runs from the dotfiles repo, so the agent's working
# tree is the machine's config itself and it can read and edit anything
# permanent in place. That is about file access, not context loading: the
# global ~/.pi/agent/AGENTS.md is already a symlink into this repo and loads
# from any directory.
#
# A function rather than an alias: the cd needs a subshell to keep it out of
# the calling shell, and alias text is substituted ahead of the arguments, so
# "pi-local --foo" would strand --foo after the subshell's closing paren.
pi-local() {
    (cd ~/code/dotfiles && \
        command pi --provider omlx --model qwen4-35b-a3b "$@")
}

# Date-prefix and retitle documents (PDFs, images, screenshots) in the directory
# this is called from, via the rename-with-dates skill. The existing Claude
# skill is loaded explicitly via --skill, by absolute path, so it resolves from
# anywhere. Start Pi with an initial /skill:rename-with-dates command so the
# workflow begins immediately. Pass a directory to target it instead of the
# current one.
#
# Pi runs from the dotfiles repo, so it also loads the AGENTS.md at the repo
# root as project context. The global ~/.pi/agent/AGENTS.md is a symlink into
# this repo that loads from any directory. The cd also changes the terminal
# title, hence the explicit --name below.
#
# --name is set explicitly to the actual target (not the launching shell's
# cwd) because the subshell cd's into the dotfiles repo before launching Pi:
# pi core's own terminal-title logic (updateTerminalTitle() in
# interactive-mode.js) always appends the *real* process cwd basename
# ("dotfiles") to the title, so the target folder only ever surfaces via this
# --name, not via the session-title extension's bare-timestamp auto-naming.
rename-with-dates() {
    local target="${1:-$PWD}"
    target="${target:a}"
    local session_name="$(date +%m-%d@%H:%M) ${target/#$HOME/~}"
    (cd ~/code/dotfiles && \
        command pi --name "$session_name" \
                   --skill "$HOME/code/dotfiles/dotfiles/.agents/skills/rename-with-dates" \
                   "/skill:rename-with-dates $target")
}

# Sweep away stray .claude/.cc-writes/ atomic-write staging dirs, which Claude
# Code drops in every directory it is launched from or cd's into and never
# cleans up again. rmdir refuses a non-empty directory, so a .claude/ holding
# settings.local.json or skills/ is left alone: the second pass only collects
# the ones the first pass just emptied. Defaults to $HOME; pass a directory to
# scope it, worth doing since a full sweep walks ProtonDrive. Silent by design,
# as rmdir complains about every directory it correctly refuses to remove.
# --unrestricted is required, not inherited from FD_DEFAULTS: these dirs are
# both hidden and gitignored, so a plain fd finds nothing at all.
claude-sweep() {
    local root="${1:-$HOME}"
    command fd --unrestricted --follow --type directory '^\.cc-writes$' "$root" --exec-batch rmdir 2>/dev/null
    command fd --unrestricted --follow --type directory '^\.claude$' "$root" --exec-batch rmdir 2>/dev/null
    # Claude Code also leaves an empty folder per session in session-env/ and
    # tasks/, and keeps it for cleanupPeriodDays. This pass ignores the root and
    # skips the running sessions. jq gets /dev/null so it never waits on the
    # terminal when no session file exists.
    local live folder id
    live="$(jq --raw-output '.sessionId[:8]' /dev/null ~/.claude/sessions/*.json(N))" || return
    for folder in ~/.claude/{session-env,tasks}/*(N/^F); do
        id="${${folder:t}#session-}"
        [[ "$live" == *"${id[1,8]}"* ]] || rmdir "$folder" 2>/dev/null
    done
    return 0
}


###############################################################################
# Prompt
###############################################################################
# Initialize starship
eval "$(starship init zsh)"

# Redraw the prompt when Enter is pressed, so the starship clock on each prompt
# line in the scrollback shows when its command started, not when the prompt
# appeared. This costs one more starship run per command line, about 25 ms.
# starship 1.28.0 has no option for this in zsh.
__prompt_time_line_finish() {
    if [[ $CONTEXT == start ]]; then
        zle .reset-prompt
    fi
}
autoload -Uz add-zle-hook-widget
add-zle-hook-widget zle-line-finish __prompt_time_line_finish

# Tab title: <process> — <path>
__tab_title_precmd() { print -Pn '\e]1;zsh — %~\a' }
__tab_title_preexec() { print -n "\e]1;${1%% *} — ${(%):-'%~'}\a" }
autoload -Uz add-zsh-hook
add-zsh-hook precmd  __tab_title_precmd
add-zsh-hook preexec __tab_title_preexec


###############################################################################
# Editor
###############################################################################
# Make Neovim the default editor
export EDITOR="nvim"

alias vim='nvim'
alias vi='nvim'
alias v="nvim"


###############################################################################
# Aliases
###############################################################################

alias du='du -csh'
alias df='df -h'
alias grep='grep --color=auto'
alias diff="diff --color -ru"
alias top="htop"
alias gr='grep -RIi --no-messages'
alias rg='rg -uu'
alias g="git"
alias h="history"
alias q='exit'

# Keep the machine awake for 4 hours: -d display, -i idle, -s system (on AC),
# -u declare user activity; -t seconds.
alias stayawake="caffeinate -disu -t 14400"

# eza is a maintained fork of exa (a modern ls).
LS_FLAGS="--all --group-directories-first --time-style=long-iso --sort=name --icons=always"
alias ls="eza ${LS_FLAGS} --across"
alias ll="eza ${LS_FLAGS} --long --group --header --binary --created --modified --git --classify"
alias l="ls"
alias tree="ll --tree"

# Handy aliases for going up in a directory
alias ..="cd .."
alias ...="cd ../.."
alias ....="cd ../../.."
alias .....="cd ../../../.."


###############################################################################
# Tool defaults
###############################################################################

export LESS="-eRX"


###############################################################################
# Utility functions
###############################################################################

cls() {
    # Source: https://stackoverflow.com/a/2198403
    osascript -e 'tell application "System Events" to keystroke "k" using command down'
}
alias c='cls'

# Remove spurious find error messages on access restrictions. Keeps find's
# output clean, tidy and easier to read.
#
# `command find` is uutils-findutils' GNU-compatible find, first in the PATH
# set above. This used to call gfind, from GNU findutils, which stopped being
# installed at some point: every interactive search silently returned nothing.
# uutils words its failures as "Error: {path}: Permission denied (os error 13)",
# so the two patterns below still match as substrings.
#
# Errors are filtered through a process substitution instead of the usual bash
# idiom that swaps stdout and stderr around a pipe. Under zsh that idiom prints
# every result twice, because MULTIOS tees an fd redirected a second time
# rather than overriding it. This form also leaves find's exit status alone.
# Source: https://apple.stackexchange.com/a/353650
find() {
    LC_ALL=C command find "$@" 2> >(
        command grep --invert-match \
            --regexp='Permission denied' \
            --regexp='Operation not permitted' >&2
    )
}

# Extract most know archives with one command
extract() {
    if [ -f "$1" ]; then
        case "$1" in
            *.dmg)   hdiutil mount "$1"                ;;
            *.tar)   tar -xvf "$1"                     ;;
            *.zip)   unzip "$1"                        ;;
            *.ZIP)   unzip "$1"                        ;;
            *.pax)   pax -r < "$1"                     ;;
            *.pax.Z) uncompress "$1" --stdout | pax -r ;;
            *.rar)   unrar x "$1"                      ;;
            *.7z)    7z x "$1"                         ;;
            *.xar)   xar -xvf "$1"                     ;;
            *.pkg)   xar -xvf "$1"                     ;;
            # Rely on GNU's tar autodetection. List of recognized suffixes:
            # https://www.gnu.org/software/tar/manual/html_node/gzip.html#auto_002dcompress
            *)       tar -axvf "$1"                    ;;
        esac
    else
        echo "'$1' is not a valid file"
    fi
}

# Download YouTube playlists as Apple-friendly m4a tracks in iCloud Drive, one
# subfolder per playlist. Tagging, thumbnails and SponsorBlock cuts come from
# ~/.config/yt-dlp.conf. The archive file makes re-runs only fetch new tracks.
yt-music() {
    local music_dir="$HOME/Library/Mobile Documents/com~apple~CloudDocs/Music"
    yt-dlp \
        --extract-audio \
        --audio-format m4a \
        --format 'bestaudio[ext=m4a]/bestaudio/best' \
        --no-embed-subs \
        --paths "$music_dir" \
        --output '%(playlist_title)s/%(title)s [%(id)s].%(ext)s' \
        --download-archive "$music_dir/.yt-dlp-archive.txt" \
        "$@"
}


###############################################################################
# macOS
###############################################################################

# Opens current directory in apps
alias f='open -a Finder ./'

# Replace netstat command on macOS to find ports used by apps
alias netstat="sudo lsof -i -P"

# Lock the screen
alias lock='/System/Library/CoreServices/Menu\ Extras/User.menu/Contents/Resources/CGSession -suspend'


###############################################################################
# File associations, i.e. suffix aliases
###############################################################################
# Source: https://thorsten-hans.com/5-types-of-zsh-aliases#suffix-aliases

alias -s {md,markdown,rst,toml,json}=code
alias -s {ape,avi,flv,m4a,mkv,mov,mp3,mp4,mpeg,mpg,ogg,ogm,wav,webm}=iina

# Paste a repository URL in terminal, and have it cloned.
alias -s git="git clone"

# Added by mpm 8.3.1 on 2026-12-06: driving `cpan` with no CPAN.pm configuration
# started its first-run setup, which bootstrapped local::lib into ~/perl5 and
# appended these exports.
PATH="/Users/kde/perl5/bin${PATH:+:${PATH}}"; export PATH;
PERL5LIB="/Users/kde/perl5/lib/perl5${PERL5LIB:+:${PERL5LIB}}"; export PERL5LIB;
PERL_LOCAL_LIB_ROOT="/Users/kde/perl5${PERL_LOCAL_LIB_ROOT:+:${PERL_LOCAL_LIB_ROOT}}"; export PERL_LOCAL_LIB_ROOT;
PERL_MB_OPT="--install_base \"/Users/kde/perl5\""; export PERL_MB_OPT;
PERL_MM_OPT="INSTALL_BASE=/Users/kde/perl5"; export PERL_MM_OPT;
