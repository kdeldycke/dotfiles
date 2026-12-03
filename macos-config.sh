#!/usr/bin/env zsh
set -Eeuxo pipefail

# This file is sourced by install.sh, and the line above re-enables errexit in
# the caller's shell. That silently defeated survey mode: the ERR trap recorded
# a failure and the run aborted on it anyway, one line at a time, which is the
# behaviour the survey exists to avoid. See the rationale in install.sh.
if (( ${SURVEY:-0} )); then
    set +e
fi

# This script calls the BSD tools of macOS with flags that only they know, like
# `chmod -N`. The shell profile puts the uutils and GNU replacements first on
# the PATH, which reject such flags or prompt where the BSD tools do not: put
# the system folders back in front.
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:${PATH}"

# Record when this run started, for `tools/audit_defaults.py --menubar`. A
# declaration older than this stamp has been applied at least once, which is
# what separates a key macOS refused from one the script has never reached: a
# plist timestamp cannot say, since it covers a whole domain and moves whenever
# anything else in that domain is touched.
#
# A file rather than a `defaults` key, on two counts. The audit parses this
# script for `defaults` calls, so a stamp written that way would come back as
# one more declaration to check, under a domain no system binary reads. And the
# killall block at the foot of this file takes cfprefsd down, which can discard
# a write it has not flushed yet.
mkdir -p "${HOME}/.local/state"
date +%s > "${HOME}/.local/state/macos-config-last-run"

###############################################################################
# Plist and preferences                                                       #
###############################################################################
# There is a couple of plist editing tools:
#
#  * defaults
#    Triggers update notification update to running process, but usage is
#    tedious.
#
#  * /usr/libexec/PlistBuddy
#    Great for big update, can create non-existing files.
#
#  * plutil
#    Can manipulate arrays and dictionaries with key paths.
#
# Sources:
#   * https://scriptingosx.com/2016/11/editing-property-lists/
#   * https://scriptingosx.com/2018/02/defaults-the-plist-killer/
#   * https://apps.tempel.org/PrefsEditor/index.php
#
# Some of these changes still require a logout/restart to take effect.

# Close any open System Settings panes, to prevent them from overriding
# settings we’re about to change
osascript -e 'tell application "System Settings" to quit'

###############################################################################
# Permissions and Access                                                      #
###############################################################################
# CLI to open the automation preference panel:
#   ❯ open "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"
#
# Raw list of permission names:
#   ❯ strings /System/Library/PrivateFrameworks/TCC.framework/Versions/Current/Resources/tccd | grep "^kTCCService[A-Z a-z]" | sort | uniq

# Ask for the administrator password upfront
sudo --validate

# Update existing `sudo` time stamp until script has finished, so a standalone
# run does not re-prompt every 5 minutes (the timeout pinned further below).
# Harmless duplicate of install.sh's keep-alive when sourced from there.
while true; do sleep 60; sudo --non-interactive true; kill -0 "$$" || exit; done 2> /dev/null &

# tccutil commands below only works if SIP is disabled.
if (( ${SIP_DISABLED:-0} )); then
    echo "System Integrity Protection (SIP) is disabled."

    # Homebrew's tccutil, not Apple's /usr/bin/tccutil, which only knows
    # `reset` and comes first on the PATH this script sets.
    TCCUTIL="/opt/homebrew/bin/tccutil"

    # List existing entries for debug.
    sudo "${TCCUTIL}" --list

    # Add Terminal as a developer tool. Any app referenced in the hidden Developer
    # Tools category will be able to bypass GateKeeper.
    # Source: an Apple Xcode engineer at:
    #   https://news.ycombinator.com/item?id=23278629
    #   https://news.ycombinator.com/item?id=23273867
    sudo spctl developer-mode enable-terminal
    sudo "${TCCUTIL}" --service "kTCCServiceDeveloperTool" --insert "com.apple.Terminal"
    sudo "${TCCUTIL}" --service "kTCCServiceDeveloperTool" --enable "com.apple.Terminal"

    # Since 10.15, BSD-userland processes now also deal with sandboxing, since the
    # BSD syscall ABI is now reimplemented in terms of macOS security capabilities.
    # Source: https://news.ycombinator.com/item?id=23274213
    #
    # Also, some plist preferences files are not readable either by the user or root
    # unless the Terminal.app gets Full Disk Access permission.
    #
    #   ❯ cat /Users/kde/Library/Preferences/com.apple.AddressBook.plist
    #   cat: /Users/kde/Library/Preferences/com.apple.AddressBook.plist: Operation not permitted
    #
    #   ❯ sudo cat /Users/kde/Library/Preferences/com.apple.AddressBook.plist
    #   Password:
    #   cat: /Users/kde/Library/Preferences/com.apple.AddressBook.plist: Operation not permitted

    # Grant Full Disk Access permission
    for app (
        "com.apple.Terminal"
        "/Applications/BlockBlock.app"
        "/Applications/KnockKnock.app"
    ); do
        sudo "${TCCUTIL}" --service "kTCCServiceSystemPolicyAllFiles" --insert "${app}"
        sudo "${TCCUTIL}" --service "kTCCServiceSystemPolicyAllFiles" --enable "${app}"
    done

    # Grant Accessibility permission.
    #
    # The Logitech entry is the daemon nested at
    # `Logi Options.app/Contents/Support/LogiMgrDaemon.app`, not the GUI. The
    # daemon is what launchd runs, and it is what posts the synthetic keystrokes
    # and triggers the system actions the trackball buttons are bound to in the
    # Logi Options section below, so without this the button map is inert.
    # Referenced by bundle ID because the path is nested inside another bundle.
    for app (
        "com.logitech.manager.daemon"
        "/Applications/Amethyst.app"
        "/Applications/MonitorControl.app"
    ); do
        sudo "${TCCUTIL}" --insert "${app}"
        sudo "${TCCUTIL}" --enable "${app}"
    done

fi


###############################################################################
# General UI/UX                                                               #
###############################################################################

# Name the computer after the user, the model and the chip generation, like
# "kde-MBP-M5". The model takes the capitals of each word of the Model Name, or
# its first letter when it has none: "MacBook Pro" gives "MBP", "Mac Studio"
# gives "MS" and "Mac mini" gives "MM". The model identifier does not work: on
# Macs since 2023 it reads like "Mac15,3", whose capitals give a bare "M". An
# Intel Mac reports no chip, and gets no suffix.
COMPUTER_MODEL_SHORTHAND=$(system_profiler SPHardwareDataType -json | python3 -c "
import json, re, sys
hardware = json.load(sys.stdin)['SPHardwareDataType'][0]
model = ''.join(''.join(c for c in w if c.isupper()) or w[0].upper() for w in hardware['machine_name'].split())
chip = re.search(r'\bM\d+', hardware.get('chip_type', ''))
print(f'{model}-{chip[0]}' if chip else model)
")
COMPUTER_NAME="$(whoami)-${COMPUTER_MODEL_SHORTHAND}"
# Set computer name (as done via System Settings → General → About)
sudo scutil --set ComputerName "${COMPUTER_NAME}"
sudo scutil --set HostName "${COMPUTER_NAME}"
sudo scutil --set LocalHostName "${COMPUTER_NAME}"
sudo defaults write /Library/Preferences/SystemConfiguration/com.apple.smb.server NetBIOSName -string "${COMPUTER_NAME}"

# Remove default content
sudo rm -rf "${HOME}/Public/Drop Box"
rm -rf "${HOME}/Public/.com.apple.timemachine.supported"

# Disable the sound effects on boot
sudo nvram SystemAudioVolume=" "


# Set highlight color to green
#defaults write NSGlobalDomain AppleHighlightColor -string "0.764700 0.976500 0.568600"

# Enable graphite appearance.
#defaults write NSGlobalDomain AppleAquaColorVariant -int 6




# Disable smooth scrolling
# (Uncomment if you’re on an older Mac that messes up the animation)
#defaults write NSGlobalDomain NSScrollAnimationEnabled -bool false


# Don't keep recent items for Documents, Apps and Servers.
osascript << EOF
  tell application "System Events"
    tell appearance preferences
      set recent documents limit to 5
      set recent applications limit to 5
      set recent servers limit to 5
    end tell
  end tell
EOF


# Remove duplicates in the “Open With” menu.
# The old `-kill -r -domain local -domain system -domain user` incantation no
# longer works: `lsregister` answers "-kill option has been removed because it
# was dangerous and no longer useful" and exits non-zero, which aborts this
# script. `-domain` is gone from the usage too, replaced by `-all` taking a
# comma-separated domain list. `-gc` now covers what `-kill` was wanted for:
# it garbage-collects the stale entries that produce the duplicates.
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -gc -r -all local,system,user


# Set a custom wallpaper image. `DefaultDesktop.jpg` is already a symlink, and
# all wallpapers are in `/Library/Desktop Pictures/`. The default is `Wave.jpg`.
#rm -rf "${HOME}/Library/Application Support/Dock/desktoppicture.db"
#sudo rm -rf /System/Library/CoreServices/DefaultDesktop.jpg
#sudo ln -s /path/to/your/image /System/Library/CoreServices/DefaultDesktop.jpg


##############################################################################
# Menubar                                                                    #
##############################################################################

# Disable transparency in the menu bar and elsewhere on Yosemite
#defaults write com.apple.universalaccess reduceTransparency -bool true


# Control Center owns the menu bar since Big Sur. The SystemUIServer
# menuExtras/dontAutoLoad arrays that used to live here were inert: five of the
# seven "Menu Extras/*.menu" bundles they named no longer ship, and
# SystemUIServer silently drops every entry whose bundle it cannot load.
#
# A module is placed with a single per-host integer. The three states below are
# read back from a menu bar arranged by hand, each one matched against what the
# bar actually shows: Sound at 18 puts the output device icon up, UserSwitcher
# at 18 the account icon, while Battery at 8 and ScreenMirroring at 2 are both
# absent from it.
#
#   2   hidden from the menu bar and from Control Center
#   8   in Control Center only
#   18  in the menu bar and in Control Center
#
# Run `python3 ./tools/audit_defaults.py --menubar ./macos-config.sh` to diff
# this block against the live system, so a change made in the UI can be
# replayed here.


# The SwiftBar plugin of meta-package-manager in the menu bar: inframatic places
# the other icons. macOS 27 keeps their order in the group container of its menu
# bar agent, one number per icon: the distance from the right edge of the
# screen. SwiftBar names the plugin by its full path, which holds the versions of
# mpm and Python: take the newest one installed. The folder is absent before
# macOS 27, as on the CI runners.
menu_bar_prefs="${HOME}/Library/Group Containers/com.apple.MenuBar/Library/Preferences/com.apple.MenuBar"
mpm_plugin=(/opt/homebrew/Cellar/meta-package-manager/*/libexec/lib/python*/site-packages/meta_package_manager/bar_plugin.py(Nn[-1]))
if (( ${#mpm_plugin} )) && [[ -d "${menu_bar_prefs:h}" ]]; then
    defaults write "${menu_bar_prefs}" TrailingItemPreferredPositions \
        -dict-add "status:com.ameba.SwiftBar::${mpm_plugin[1]}" -float 281.5
fi

# Autohide dock and menubar.
#defaults write NSGlobalDomain _HIHideMenuBar -bool true


##############################################################################
# Security                                                                   #
##############################################################################
# Also see: https://github.com/drduh/macOS-Security-and-Privacy-Guide

# The application firewall configuration moved out of
# /Library/Preferences/com.apple.alf in macOS 15: defaults writes there are
# silently ignored. socketfilterfw is the supported CLI. Firewall events now
# land in the unified log, and the old logging toggle is gone.
# Enable firewall (mSCP: system_settings_firewall_enable).
sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setglobalstate on

# Enable stealth mode (mSCP: system_settings_firewall_stealth_mode_enable).
sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setstealthmode on

# Do not automatically allow built-in and downloaded signed software to
# receive incoming connections.
sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setallowsigned off
sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setallowsignedapp off

# Apply configuration on all network interfaces.
#   $ networksetup -listallnetworkservices
#   An asterisk (*) denotes that a network service is disabled.
#   Thunderbolt Ethernet Slot 1, Port 1
#   *Thunderbolt Ethernet Slot 1, Port 2
#   Wi-Fi
#   iPhone USB
#   Bluetooth PAN
#   Thunderbolt Bridge
net_interfaces=$(networksetup -listallnetworkservices | awk '{gsub(/^*/,""); if(NR>1)print}')
for net_service (${(f)net_interfaces}); do
    # Use the DNS servers the network hands out. ProtonVPN answers the lookups
    # itself while it is connected.
    # Some services, like `Thunderbolt Bridge`, take the change from an
    # administrator only.
    sudo networksetup -setdnsservers "${net_service}" "Empty"
    # Clear out all search domains.
    sudo networksetup -setsearchdomains "${net_service}" "Empty"
done

# Order the services: wired links first, then Wi-Fi, then a tethered iPhone, then the rest in their
# current order. macOS moves down this list only when a service loses its link or its address, not
# when the internet behind it fails. So the iPhone sits after Wi-Fi: plugged in to charge with
# Personal Hotspot on, it never takes the Mac's traffic. The order takes an administrator.
net_services=(${(f)net_interfaces})
net_order=(${(M)net_services:#*(Ethernet|LAN)*} ${(M)net_services:#Wi-Fi} ${(M)net_services:#iPhone*})
net_order+=(${net_services:|net_order})
sudo networksetup -ordernetworkservices "${net_order[@]}"


# Both remote-access toggles below go through `systemsetup`, which needs Full
# Disk Access on its parent process and exits non-zero without it. Unguarded
# they abort the whole script under `set -e`, taking every hardening step that
# follows down with them: that is why only `com.apple.smbd`, disabled back when
# this block was still reachable, is pinned off on this machine. mSCP hits the
# same wall ("Requires supervision") and checks nothing but the `launchctl
# disable` state, so the guard belongs on the `systemsetup` call, which is a
# convenience for a host that has granted the access, and never on the
# `launchctl` line that carries the compliance and must still fail loudly.

# Disable remote apple events (mSCP: system_settings_rae_disable).
sudo systemsetup -setremoteappleevents off || true
sudo launchctl disable system/com.apple.AEServer

# Disable remote login (SSH) and pin the service off across upgrades
# (mSCP: system_settings_ssh_disable). `-f` skips the confirmation prompt.
sudo systemsetup -f -setremotelogin off || true
sudo launchctl disable system/com.openssh.sshd

# Explicitly disable the remaining sharing services. Most are already off by
# default, but pinning them keeps a known-good state across macOS upgrades.
# Screen sharing (CIS 2.4.3)
sudo launchctl disable system/com.apple.screensharing
# Remote management / Apple Remote Desktop (CIS 2.4.9)
sudo /System/Library/CoreServices/RemoteManagement/ARDAgent.app/Contents/Resources/kickstart -deactivate -stop
# File sharing over SMB (CIS 2.4.8)
sudo launchctl disable system/com.apple.smbd
# Printer sharing (CIS 2.4.4)
sudo cupsctl --no-share-printers
# DVD or CD sharing (CIS 2.4.6)
sudo launchctl disable system/com.apple.ODSAgent
# NFS server (CIS 4.5)
sudo launchctl disable system/com.apple.nfsd
# Apache HTTP server (CIS 4.4)
sudo launchctl disable system/org.apache.httpd


# Disable SMB guest access (mSCP: system_settings_guest_access_smb_disable).
sudo sysadminctl -smbGuestAccess off

# Disable the root account by pointing its shell at /usr/bin/false (CIS 5.6).
sudo dscl . -create /Users/root UserShell /usr/bin/false

# Disable Power Nap, so the machine stays asleep instead of waking to sync
# mail and updates (CIS 2.9).
sudo pmset -a powernap 0

# Disable wake-on modem
# XXX setwakeonmodem returns "Wake On Modem: Not supported on this machine." for now.
#sudo systemsetup -setwakeonmodem off
sudo pmset -a ring 0

# Disable wake-on LAN. Not every machine has the hardware: a VM answers "Wake
# On Network Access: Not supported on this machine" and exits non-zero, which
# is a statement about the hardware rather than a failure to act on.
sudo systemsetup -setwakeonnetworkaccess off || true
sudo pmset -a womp 0


# Remove password hints already stored on user records
# (mSCP: os_password_hint_remove).
for u ($(dscl . -list /Users UniqueID | awk '$2 > 500 {print $1}')); do
    sudo dscl . -delete "/Users/${u}" hint &> /dev/null || true
done


# Remove the Guest home folder (mSCP: os_guest_folder_removed).
sudo rm -rf /Users/Guest


# Keep the default rule for unlocking the screen. The mSCP rule
# os_unlock_active_user_session_disable sets `authenticate-session-owner`, which
# sends each unlock through SecurityAgent: Touch ID no longer unlocks the
# screen, and the data protection keychain stays locked after the password.
# Every item stored there then fails with "keychain is locked" (-25308), like
# a Secretive key at Notify. Writing the default also repairs a Mac that took
# the mSCP rule, from its next login: loginwindow reads the rule when it starts.
# On a Mac with one account, no other user can unlock anyway.
sudo security -q authorizationdb write system.login.screensaver "use-login-window-ui"

# Require an administrator password for the system-wide preference panes,
# and do not share their unlocked state between panes
# (mSCP: system_settings_system_wide_preferences_configure).
for section (
    system.preferences
    system.preferences.energysaver
    system.preferences.network
    system.preferences.printing
    system.preferences.sharing
    system.preferences.softwareupdate
    system.preferences.startupdisk
    system.preferences.timemachine
); do
    authdb_plist="/tmp/${section}.plist"
    sudo security -q authorizationdb read "${section}" > "${authdb_plist}"
    for key_type_value (
        "class string user"
        "shared bool false"
        "authenticate-user bool true"
        "session-owner bool false"
        "group string admin"
    ); do
        parts=(${=key_type_value})
        /usr/libexec/PlistBuddy -c "Set :${parts[1]} ${parts[3]}" "${authdb_plist}" 2> /dev/null \
            || /usr/libexec/PlistBuddy -c "Add :${parts[1]} ${parts[2]} ${parts[3]}" "${authdb_plist}"
    done
    sudo security -q authorizationdb write "${section}" < "${authdb_plist}"
    rm -f "${authdb_plist}"
done

# A lost machine might be lucky and stumble upon a Good Samaritan.
sudo defaults write /Library/Preferences/com.apple.loginwindow LoginwindowText \
    "Found this computer? Please contact me at lost@deldycke.net"

# A 24-hour clock before and at login. Those screens read the system-wide
# settings, not mine, and the Preboot volume keeps a copy for the start-up one.
sudo diskutil apfs updatePreboot / > /dev/null \
    || echo "updatePreboot failed: the start-up screen keeps its old clock." >&2

# Automatically lock the login keychain for inactivity after 6 hours.
security set-keychain-settings -t 21600 -l "${HOME}/Library/Keychains/login.keychain"

# Destroy FileVault key when going into standby mode, forcing a re-auth.
# Source: https://web.archive.org/web/20160114141929/https://training.apple.com/pdf/WP_FileVault2.pdf
sudo pmset destroyfvkeyonstandby 1

# Add sudo 2FA based on Touch ID. Source: https://twitter.com/cabel/status/931292107372838912
# sudo tee -a "/etc/pam.d/sudo" <<-EOF
# auth       sufficient     pam_tid.so
# EOF

# Enable FileVault (if not already enabled)
# This requires a user password, and outputs a recovery key that should be
# copied to a secure location. Both want someone at the keyboard, so the
# attempt is skipped without a terminal on stdin: unattended it can only fail,
# and it would take the rest of this script down with it.
if [[ -t 0 ]] && [[ $(sudo fdesetup status | head -1) == "FileVault is Off." ]]; then
  sudo fdesetup enable -user $(whoami)
fi

# Disable automatic login when FileVault is enabled
#sudo defaults write /Library/Preferences/com.apple.loginwindow DisableFDEAutoLogin -bool true


# Secure home folders from other local users, non-recursively as mSCP does
# (mSCP: os_home_folders_secure).
for home_dir (/Users/*(N/)); do
    [[ "${home_dir:t}" == "Shared" ]] && continue
    sudo chmod og-rwx "${home_dir}"
done

# Strip world-write from system support folders and system-wide apps
# (mSCP: os_world_writable_system_folder_configure /
# os_system_wide_applications_configure).
sudo command find /System/Volumes/Data/System -type d -perm -2 ! -path '*downloadDir*' ! -path '*locks*' -exec chmod o-w '{}' + 2> /dev/null || true
sudo command find /Applications -iname '*.app' -type d -perm -2 -exec chmod -R o-w '{}' + 2> /dev/null || true

# Keep system.log for 90 days. The application firewall now logs to the
# unified log: there is no appfirewall.log rotation to configure anymore.
sudo perl -p -i -e 's/rotate=seq compress file_max=5M all_max=50M/rotate=utc compress file_max=5M ttl=90/g' "/etc/asl.conf"

# Log authentication events for 90 days.
sudo perl -p -i -e 's/rotate=seq file_max=5M all_max=20M/rotate=utc file_max=5M ttl=90/g' "/etc/asl/com.apple.authd"

# Log installation events for a year (mSCP: os_install_log_retention_configure).
# The old format=bsd anchor is gone from the macOS 26 config, so replace the
# whole install.log line, mSCP-style, which also drops the all_max cap. Pin
# the BSD sed: Homebrew's GNU sed shadows it in PATH and parses -i differently.
sudo /usr/bin/sed -i '' "s/\* file \/var\/log\/install.log.*/\* file \/var\/log\/install.log format='\$\(\(Time\)\(JZ\)\) \$Host \$\(Sender\)\[\$\(PID\\)\]: \$Message' rotate=utc compress file_max=50M size_only ttl=365/g" /etc/asl/com.apple.install

# auditd is deprecated by Apple and ships disabled since macOS 14, without
# even a stub config: seed /etc/security/audit_control from the example and
# turn the service back on (mSCP: audit_auditd_enabled).
if [[ ! -e /etc/security/audit_control && -e /etc/security/audit_control.example ]]; then
    sudo cp /etc/security/audit_control.example /etc/security/audit_control
fi
# Audit authentication, administrative, file deletion and permission change
# events on top of the login/logout defaults (mSCP: audit_flags_*).
sudo perl -p -i -e 's|^flags:.*|flags:lo,aa,ad,fd,fm,-all,^-fa,^-fc,^-cl|' /etc/security/audit_control
# Rotate audit trails at 10M and keep 30 days of them
# (mSCP: audit_retention_configure).
sudo perl -p -i -e 's|^filesz:.*|filesz:10M|' /etc/security/audit_control
sudo perl -p -i -e 's|^expire-after:.*|expire-after:30d|' /etc/security/audit_control
sudo launchctl enable system/com.apple.auditd
sudo launchctl bootstrap system /System/Library/LaunchDaemons/com.apple.auditd.plist || true
sudo audit -i || true
# Tighten audit config and trail ownership, modes and ACLs
# (mSCP: audit_control_* / audit_files_* / audit_folder*_configure /
# audit_acls_*).
sudo chown root:wheel /etc/security/audit_control
sudo chmod 440 /etc/security/audit_control
sudo chmod -N /etc/security/audit_control
if [[ -d /var/audit ]]; then
    sudo chown root:wheel /var/audit
    sudo chmod 700 /var/audit
    sudo zsh -c 'chmod -RN /var/audit && chown root:wheel /var/audit/* && chmod 440 /var/audit/*' 2> /dev/null || true
fi

# Cap sudo credential caching at 5 minutes (the macOS default, pinned: CIS
# prefers 0 but that would prompt on every sudo line of this very script),
# keep per-tty timestamps and log allowed commands
# (mSCP: os_sudo_timeout_configure / os_sudoers_timestamp_type_configure /
# os_sudo_log_enforce).
sudo command find /etc/sudoers* -type f -exec /usr/bin/sed -i '' '/timestamp_timeout/d; /timestamp_type/d; /!tty_tickets/d; /!log_allowed/d' '{}' \;
sudo tee /etc/sudoers.d/mscp.tmp > /dev/null <<EOF
Defaults timestamp_timeout=5
Defaults log_allowed
EOF
sudo chmod 440 /etc/sudoers.d/mscp.tmp
# Validate before install: a broken sudoers.d file locks sudo out. The .tmp
# name is skipped by sudo (names with a dot are ignored) until the rename.
sudo visudo -c -f /etc/sudoers.d/mscp.tmp
# -f: a rerun replaces the read-only file of the previous run without a prompt.
sudo mv -f /etc/sudoers.d/mscp.tmp /etc/sudoers.d/mscp

# Activates Touch ID for sudo and make it persistent.
# See: https://sixcolors.com/post/2023/08/in-macos-sonoma-touch-id-for-sudo-can-survive-updates/
sudo cp /etc/pam.d/sudo_local.template /etc/pam.d/sudo_local
# Pin the BSD sed, like the asl edits above: with bare sed and no gnubin on
# PATH yet (fresh machine), BSD sed would eat the script as its -i suffix.
sudo /usr/bin/sed -i '' "s/#auth/auth/" /etc/pam.d/sudo_local


###############################################################################
# Privacy: metadata cache cleanup                                             #
###############################################################################
# Wipe the local caches macOS keeps about what I type, preview and download.
# Adapted from the drduh guide and alichtman/stronghold, made idempotent and
# safe under `set -e`. Caches only: nothing is frozen, so macOS stays free to
# rebuild them as normal.

# Clear the keyboard / spelling / suggestion language models. macOS will
# repopulate them from future typing.
for dir (
    "${HOME}/Library/LanguageModeling"
    "${HOME}/Library/Spelling"
    "${HOME}/Library/Suggestions"
); do
    [[ -d "${dir}" ]] || continue
    sudo find "${dir}" -mindepth 1 -delete || true
done

# Flush the QuickLook thumbnail cache, which retains previews (and their
# metadata) of files even from removed or encrypted volumes.
qlmanage -r cache &> /dev/null || true
ql_dir="${HOME}/Library/Application Support/Quick Look"
[[ -d "${ql_dir}" ]] && sudo find "${ql_dir}" -mindepth 1 -delete || true

# Clear Siri's local analytics database.
rm -fv "${HOME}/Library/Assistant/SiriAnalytics.db" || true

# Wipe the LaunchServices quarantine log (per-download source URLs and
# timestamps). LaunchServices repopulates it on the next download.
quarantine_db="${HOME}/Library/Preferences/com.apple.LaunchServices.QuarantineEventsV2"
[[ -f "${quarantine_db}" ]] && : > "${quarantine_db}" || true


###############################################################################
# Trackpad, mouse, keyboard, Bluetooth accessories and input                  #
###############################################################################


# Keep the time zone that Setup Assistant chose, or that was set by hand: this
# script runs on Macs in different countries. Set the clock from Apple's global
# time server, the macOS default.
sudo systemsetup -setnetworktimeserver "time.apple.com"
sudo systemsetup -setusingnetworktime on


# The menu bar clock is configured in the Menubar section above. `DateFormat`
# used to be set here: macOS dropped it for a set of per-component keys, and a
# format string written to it is now ignored.


###############################################################################
# Logi Options                                                                #
###############################################################################
# `Logi Options.app` is end-of-life upstream, but its daemon still drives both
# MX Ergo trackballs, so the settings below are what keeps them identical.
#
# TODO: replace this whole stack with OpenLogi, which speaks HID++ directly,
# needs no account or telemetry, and keeps its config in a single TOML file that
# belongs in this repo instead of the reverse-engineered plists below:
#   https://github.com/AprilNEA/OpenLogi
#
# Blocked on two upstream gaps, as of 2026-11-17 against `v0.9.0`. Re-evaluate
# when they close:
#   - No Smart zoom action, and no keystroke can stand in for it, so page-up
#     has no equivalent. `SmartZoom` is only an HID++ task ID (0x9F) in
#     `crates/openlogi-hidpp/src/feature/reprog_controls/task_ids.rs`, with no
#     entry in `binding/action.rs`. Two open PRs add it as a button action.
#     This one waits for a maintainer decision, and two testers report that it
#     works on macOS 27:
#     https://github.com/AprilNEA/OpenLogi/pull/2089
#     This older one has had no activity since 2026-09-25:
#     https://github.com/AprilNEA/OpenLogi/pull/1119
#     Thumb-wheel zoom PRs do not close this gap: their zoom in and zoom out
#     actions cannot toggle Smart zoom, and the MX Ergo has no thumb wheel.
#   - Device not detected, this exact model on Unifying. A user reports that
#     it works on Linux. `LogiMgrDaemon` holds the HID++ channel, so the gap
#     stays unverifiable on macOS until Logi Options goes:
#     https://github.com/AprilNEA/OpenLogi/issues/367
#
# The other five assignments map today: wheel click to MissionControl, wheel
# tilt left/right to PreviousDesktop/NextDesktop, and the two keystroke buttons
# to CustomShortcut entries.
#
# Two domains are in play. `ffff` is app-global: mouse feel, update and
# telemetry behaviour, and no button assignments at all. The button map lives
# in a per-*model* domain named after the product ID.
#
# That model-level scoping is why the two physical trackballs behave the same
# without any per-device work: both units report the same pair of product IDs
# (`0006b01d` over Bluetooth, `406f` over the Unifying receiver) and Logi
# Options normalises on the Bluetooth one, so one button map covers both
# whatever the transport. Only pairing and Flow state is per-unit, kept under
# `unitIdSettings` keyed by unit ID and not reproducible from a script.
LOGI_DEVICE="com.logitech.manager.setting.0006b01d"

# The daemon holds these keys in memory and writes them back when it exits or
# when the device reconnects, so writing underneath a live daemon gets silently
# reverted. Stop it, write, then let launchd start it again.
launchctl bootout "gui/${UID}/com.logitech.manager.daemon" || true

defaults write com.logitech.manager.daemon com.logitech.trackpad.EnableHotKeys -bool true

defaults write com.logitech.manager.setting.ffff SSOOnboardingHasRun -bool true
defaults write com.logitech.manager.setting.ffff SSOAutobackups -bool false
defaults write com.logitech.manager.setting.ffff automaticCheckUpdates -bool true
defaults write com.logitech.manager.setting.ffff logCollectionEnabled -bool false
defaults write com.logitech.manager.setting.ffff lowBatteryOsd -bool true
defaults write com.logitech.manager.setting.ffff mouseDoubleClickSpeed -int 80
defaults write com.logitech.manager.setting.ffff mouseScrolling -bool true
defaults write com.logitech.manager.setting.ffff mouseScrollingInertia -int 1

# Pointer and scroll feel, per device rather than app-global.
defaults write "${LOGI_DEVICE}" deviceName -string "MX Ergo"
defaults write "${LOGI_DEVICE}" trackingSpeed -int 50
defaults write "${LOGI_DEVICE}" scrollingSpeed -int 61
# Natural scrolling, like the trackpad and the touch screen, which keep the
# macOS default.
defaults write "${LOGI_DEVICE}" scrollDirectionNatural -bool true
defaults write "${LOGI_DEVICE}" smoothScrolling -bool true
defaults write "${LOGI_DEVICE}" secondaryClick -bool true
defaults write "${LOGI_DEVICE}" secondaryClickValue -int 5
defaults write "${LOGI_DEVICE}" specialKeyGestures -bool true
defaults write "${LOGI_DEVICE}" DPISwitchPrecisionMode -bool false

# Button assignments, mirroring the screenshots in `assets/logitech-mx-ergo-*`.
#
# These MUST be written as XML plist literals. `defaults` parses an old-style
# literal (`{ currentAssignment = 150; }`) into a *string*, which the daemon
# ignores. `defaults read` prints that string exactly like the integer, so the
# breakage is invisible unless inspected with `plutil -p`.
#
# Keys are HID++ control IDs. `currentAssignment` is a task ID, except 73
# (`0x49`) which means "send a keystroke" and reads its key and modifiers from
# `assignmentData`. Both are HID usage codes: 224 Ctrl, 225 Shift, 226 Opt,
# 13 `j`, 44 Space.

# Wheel click: Mission Control.
defaults write "${LOGI_DEVICE}" controlIDPreferences -dict-add "0x52" '<dict>
    <key>name</key><string>MiddleButton</string>
    <key>assignmentList</key><string>6b01d_MiddleButtonAssignmentList</string>
    <key>currentAssignment</key><integer>150</integer>
</dict>'

# Page-down: Shift + Opt + Ctrl + J, the Amethyst window command.
defaults write "${LOGI_DEVICE}" controlIDPreferences -dict-add "0x53" '<dict>
    <key>name</key><string>BackAsButton4</string>
    <key>assignmentList</key><string>6b01d_BackButtonAssignmentList</string>
    <key>currentAssignment</key><integer>73</integer>
    <key>assignmentData</key><dict>
        <key>0x49</key><dict>
            <key>name</key><string>keystroke</string>
            <key>keystroke</key><integer>13</integer>
            <key>modifiers</key><array>
                <integer>225</integer>
                <integer>226</integer>
                <integer>224</integer>
            </array>
        </dict>
    </dict>
</dict>'

# Page-up: Smart zoom.
defaults write "${LOGI_DEVICE}" controlIDPreferences -dict-add "0x56" '<dict>
    <key>name</key><string>ForwardAsButton5</string>
    <key>assignmentList</key><string>6b01d_ForwardButtonAssignmentList</string>
    <key>currentAssignment</key><integer>159</integer>
</dict>'

# Wheel tilt left: Desktop (left).
defaults write "${LOGI_DEVICE}" controlIDPreferences -dict-add "0x5b" '<dict>
    <key>name</key><string>LeftScrollAsAcPan</string>
    <key>assignmentList</key><string>6b01d_LeftScrollAssignmentList</string>
    <key>currentAssignment</key><integer>602</integer>
</dict>'

# Wheel tilt right: Desktop (right).
defaults write "${LOGI_DEVICE}" controlIDPreferences -dict-add "0x5d" '<dict>
    <key>name</key><string>RightScrollAsAcPan</string>
    <key>assignmentList</key><string>6b01d_RightScrollAssignmentList</string>
    <key>currentAssignment</key><integer>603</integer>
</dict>'

# Side thumb button: Shift + Opt + Space. Logi Options still calls this control
# `DPIChange` after its factory precision-mode role.
defaults write "${LOGI_DEVICE}" controlIDPreferences -dict-add "0xed" '<dict>
    <key>name</key><string>DPIChange</string>
    <key>assignmentList</key><string>DPIChangeButtonAssignmentList</string>
    <key>currentAssignment</key><integer>73</integer>
    <key>assignmentData</key><dict>
        <key>0x49</key><dict>
            <key>name</key><string>keystroke</string>
            <key>keystroke</key><integer>44</integer>
            <key>modifiers</key><array>
                <integer>225</integer>
                <integer>226</integer>
            </array>
        </dict>
    </dict>
</dict>'

# Virtual gesture button. Not exposed in the screenshots, pinned to whatever
# the live config carries so a re-run does not silently drop it.
defaults write "${LOGI_DEVICE}" controlIDPreferences -dict-add "0xd7" '<dict>
    <key>name</key><string>VirtualGestureButton</string>
    <key>currentAssignment</key><integer>156</integer>
</dict>'

launchctl bootstrap "gui/${UID}" \
    /Library/LaunchAgents/com.logitech.manager.daemon.plist || true


###############################################################################
# Energy saving                                                               #
###############################################################################

# Turns on lid wakeup
sudo pmset -a lidwake 1

# Automatic restart on power loss
sudo pmset -a autorestart 1

# Restart automatically if the computer freezes
sudo systemsetup -setrestartfreeze on

# Sets displaysleep to 10 minutes
sudo pmset -a displaysleep 10

# Do not allow machine to sleep on charger
sudo pmset -c sleep 0

# Set machine sleep to 5 minutes on battery
sudo pmset -b sleep 5

# Set standby delay to default 1 hour
# See: https://www.ewal.net/2012/09/09/slow-wake-for-macbook-pro-retina/
sudo pmset -a standbydelay 3600

# Never go into computer sleep mode
#sudo systemsetup -setcomputersleep Off > /dev/null

# Hibernation mode
# 0: Disable hibernation (speeds up entering sleep mode)
# 3: Copy RAM to disk so the system state can still be restored in case of a
#    power failure.
sudo pmset -a hibernatemode 3

# Remove the sleep image file to save disk space
#sudo rm /private/var/vm/sleepimage
# Create a zero-byte file instead…
#sudo touch /private/var/vm/sleepimage
# …and make sure it can’t be rewritten
#sudo chflags uchg /private/var/vm/sleepimage


###############################################################################
# GnuPG                                                                       #
###############################################################################


# pinentry-touchid asks pinentry-mac for a passphrase it has not stored yet,
# through the `pinentry` program that gpgconf names: the link of Homebrew's
# pinentry formula. That link points to pinentry-curses, which has no terminal
# behind gpg-agent, so the first signature on a new Mac fails with `Operation
# cancelled`. Point the link to pinentry-mac, as `pinentry-touchid -fix` does.
# `-fix` itself works only on a Mac with a Touch ID sensor: elsewhere, like a
# CI runner, it serves the pinentry protocol on stdin and exits on `EOF`. A
# `brew upgrade` of pinentry restores the old link, which is why every run
# applies it again.
PINENTRY_TOUCHID="$(brew --prefix)/opt/pinentry-touchid/bin/pinentry-touchid"
PINENTRY_MAC="$(brew --prefix)/bin/pinentry-mac"
if [[ -x "${PINENTRY_TOUCHID}" && -x "${PINENTRY_MAC}" ]] && (( ${+commands[gpgconf]} )); then
    PINENTRY_LINK="$(gpgconf | awk -F: '$1 == "pinentry" {print $3}')"
    if [[ -n "${PINENTRY_LINK}" ]]; then
        ln -sfn "${PINENTRY_MAC}" "${PINENTRY_LINK}"
    fi
fi


###############################################################################
# MonitorControl.app                                                          #
###############################################################################


# MonitorControl caps the brightness range it detects over DDC at 100, so a
# display that takes higher values stops at a fraction of its range. The private
# file ~/.config/monitorcontrol/ddc-max lists each such display, one per line, as
# the name MonitorControl files it under and its real maximum, like `MODEL 400`:
# this public script names no display. The app adds a number to the name, which
# can change, so each line covers every copy of the display it has seen. It
# reads the value when it starts.
ddc_max_file="${HOME}/.config/monitorcontrol/ddc-max"
if [[ -r "${ddc_max_file}" ]]; then
    while read -r display_name ddc_max; do
        [[ -n "${display_name}" && "${display_name}" != \#* ]] || continue
        for monitor_key in $(defaults read app.monitorcontrol.MonitorControl 2>/dev/null | grep -o "value16(${display_name}[0-9]*@[0-9]*)" || true); do
            defaults write app.monitorcontrol.MonitorControl "maxDDCOverride16${monitor_key#value16}" -int "${ddc_max}"
        done
    done < "${ddc_max_file}"
fi


###############################################################################
# Screen Saver                                                                #
###############################################################################


# Require password immediately after sleep or screen saver begins. The old
# com.apple.screensaver askForPassword keys are ignored since Big Sur:
# sysadminctl is the supported CLI, and prompts for the user's password
# (mSCP: system_settings_screensaver_password_enforce).
sysadminctl -screenLock immediate -password -


###############################################################################
# Aerial                                                                      #
###############################################################################

# Aerial 4 keeps its settings in JSON files that no `defaults` key reaches: see
# ./tools/aerial_settings.py, which also makes Aerial the wallpaper and screen
# saver. Aerial writes its settings back, so stop it first. It ignores a plain
# quit signal, and saves each setting as it changes, so kill it.
killall -KILL "Aerial" &> /dev/null || true
uv run --script ./tools/aerial_settings.py


###############################################################################
# Finder                                                                      #
###############################################################################


# Disable disk image verification
#defaults write com.apple.frameworks.diskimages skip-verify -bool true
#defaults write com.apple.frameworks.diskimages skip-verify-locked -bool true
#defaults write com.apple.frameworks.diskimages skip-verify-remote -bool true


# Set icon view settings on desktop and in icon views
for view ('Desktop' 'FK_Standard' 'Standard'); do
    # Show item info near icons on the desktop and in other icon views
    # Show item info to the right of the icons on the desktop
    # Enable snap-to-grid for icons on the desktop and in other icon views
    # Increase grid spacing for icons on the desktop and in other icon views
    # Increase the size of icons on the desktop and in other icon views
    # `Set` only assigns to a key that is already there, and Finder writes
    # these the first time someone changes a view option. On a machine where
    # that has never happened the whole invocation fails on the first missing
    # key, so the settings are best-effort rather than an abort.
    /usr/libexec/PlistBuddy \
        -c "Set :${view}ViewSettings:IconViewSettings:showItemInfo  true"  \
        -c "Set :${view}ViewSettings:IconViewSettings:labelOnBottom false" \
        -c "Set :${view}ViewSettings:IconViewSettings:arrangeBy     grid"  \
        -c "Set :${view}ViewSettings:IconViewSettings:gridSpacing   100"   \
        -c "Set :${view}ViewSettings:IconViewSettings:iconSize      32"    \
        ~/Library/Preferences/com.apple.finder.plist || true
done


# View Options
# ColumnShowIcons    : Show preview column
# ShowPreview        : Show icons
# ShowIconThumbnails : Show icon preview
# ArrangeBy          : Sort by
#   dnam : Name
#   kipl : Kind
#   ludt : Date Last Opened
#   pAdd : Date Added
#   modd : Date Modified
#   ascd : Date Created
#   logs : Size
#   labl : Tags
/usr/libexec/PlistBuddy \
    -c "Delete :StandardViewOptions:ColumnViewOptions:ColumnShowIcons"    \
    -c "Delete :StandardViewOptions:ColumnViewOptions:FontSize"           \
    -c "Delete :StandardViewOptions:ColumnViewOptions:ShowPreview"        \
    -c "Delete :StandardViewOptions:ColumnViewOptions:ShowIconThumbnails" \
    -c "Delete :StandardViewOptions:ColumnViewOptions:ArrangeBy"          \
    ~/Library/Preferences/com.apple.finder.plist || true
/usr/libexec/PlistBuddy \
    -c "Add :StandardViewOptions:ColumnViewOptions:ColumnShowIcons    bool    true" \
    -c "Add :StandardViewOptions:ColumnViewOptions:FontSize           integer 11"   \
    -c "Add :StandardViewOptions:ColumnViewOptions:ShowPreview        bool    true" \
    -c "Add :StandardViewOptions:ColumnViewOptions:ShowIconThumbnails bool    true" \
    -c "Add :StandardViewOptions:ColumnViewOptions:ArrangeBy          string  dnam" \
    ~/Library/Preferences/com.apple.finder.plist


# Enable the MacBook Air SuperDrive on any Mac
#sudo nvram boot-args="mbasd=1"

# Show the ~/Library folder
chflags nohidden "${HOME}/Library" && xattr -d com.apple.FinderInfo "${HOME}/Library" 2> /dev/null || true

# Show the /Volumes folder
sudo chflags nohidden /Volumes


###############################################################################
# Sets applications as default handlers for file types and URL schemes        #
###############################################################################
# Associations live in ~/.config/infat/config.toml (symlinked from this repo by
# install.sh) and are applied here through LaunchServices by infat:
#   https://github.com/philocalyst/infat
#
# On recent macOS (26.4+) LaunchServices may prompt to confirm each change, and
# the default browser prompts on every version. A missing app or a declined
# prompt must not abort the script, hence the "|| true".
if command -v infat &> /dev/null; then
    infat --config "${HOME}/.config/infat/config.toml" || true
fi


###############################################################################
# iCloud                                                                      #
###############################################################################


# Add an iCloud shortcut in home root. -n replaces an existing link instead of
# writing a new one inside the folder it points to.
ln -f -s -n ~/Library/Mobile\ Documents/com~apple~CloudDocs ~/iCloud

# Reach the iPhone's download folder in iCloud Drive from the local Downloads
# folder. The Finder sidebar shows each folder's own name, so this folder is not
# named Downloads. Pick it on each iPhone and iPad in Settings > Apps > Safari >
# Downloads > Other. -n replaces an existing link instead of writing a new one
# inside the folder it points to.
ln -f -s -n ~/Library/Mobile\ Documents/com~apple~CloudDocs/iCloud\ Downloads ~/Downloads/iCloud\ Downloads

# Add a Proton Drive shortcut in home root. The app names its folder after the
# account, and the name differs between Macs, so match it by glob: `(N/)` keeps
# directories only, and expands to nothing before the first sync.
proton_drive=(~/Library/CloudStorage/ProtonDrive-*(N/))
if (( ${#proton_drive} == 1 )) && [[ ! -e ~/ProtonDrive || -L ~/ProtonDrive ]]; then
    ln -f -s -n "${proton_drive[1]}" ~/ProtonDrive
else
    echo "Proton Drive: no single synced folder found. Sign in, wait for the sync, then run the config stage again."
fi

# Finder sidebar: a fixed list of favorites, no internal disk, home folder,
# Proton Drive or tags. It runs after the two links above, which it adds.
# `ShowRecentTags` hides the recently used tags, and the script the others.
uv run --script ./tools/finder_sidebar.py

###############################################################################
# Dock and hot corners                                                        #
###############################################################################


# Wipe all (default) app icons from the Dock
# This is only really useful when setting up a new Mac, or if you don’t use
# the Dock to launch apps.
#defaults write com.apple.dock persistent-apps -array


# Don’t group windows by application in Mission Control
# (i.e. use the old Exposé behavior instead)
#defaults write com.apple.dock expose-group-by-app -bool false


# Disable the Launchpad gesture (pinch with thumb and three fingers)
#defaults write com.apple.dock showLaunchpadGestureEnabled -int 0

# Make the cmd-tab app switcher show up on all monitors.
#defaults write com.apple.Dock appswitcher-all-displays -bool true

# Reset Launchpad, but keep the desktop wallpaper intact. The folder only
# exists once Dock has written to it, so `find` errors out on a machine where
# it never has.
if [[ -d "${HOME}/Library/Application Support/Dock" ]]; then
    command find "${HOME}/Library/Application Support/Dock" -maxdepth 1 -name "*-*.db" -delete
fi

# Add iOS & Watch Simulator to Launchpad
#sudo ln -sf "/Applications/Xcode.app/Contents/Developer/Applications/Simulator.app" "/Applications/Simulator.app"
#sudo ln -sf "/Applications/Xcode.app/Contents/Developer/Applications/Simulator (Watch).app" "/Applications/Simulator (Watch).app"

# Add a spacer to the left side of the Dock (where the applications are)
#defaults write com.apple.dock persistent-apps -array-add '{tile-data={}; tile-type="spacer-tile";}'
# Add a spacer to the right side of the Dock (where the Trash is)
#defaults write com.apple.dock persistent-others -array-add '{tile-data={}; tile-type="spacer-tile";}'


# Remove apps I don't use from the dock.
for shortcut_label (
    "App Store"
    "Apps"
    "Contacts"
    "FaceTime"
    "Games"
    "Home"
    "Keynote"
    "Launchpad"
    "LibreOffice"
    "Mail"
    "Maps"
    "Numbers"
    "Pages"
    "Photos"
    "Podcasts"
    "Reminders"
    "TV"
); do
    # An app that is not in the dock cannot be removed from it, and `dockutil`
    # says so with a non-zero exit. That is the expected outcome on any machine
    # whose dock does not carry Apple's full default set.
    dockutil --remove "${shortcut_label}" --allhomes --no-restart || true
done

# Add new app shortcuts to the dock.
for app (
    "Proton Pass"
    "Fork"
    "NetNewsWire"
    "Signal"
    "Tor Browser"
    "Transmission"
    "Visual Studio Code"
); do
    if [[ $(dockutil --find "${app}" > /dev/null; echo $?) -ne 0 ]]; then
        dockutil --add "/Applications/${app}.app" --replacing "${app}" --no-restart
    fi
done


###############################################################################
# Spotlight                                                                   #
###############################################################################

# Hide Spotlight tray-icon (and subsequent helper)
sudo chmod 600 /System/Library/CoreServices/Search.bundle/Contents/MacOS/Search || true

# Disable Spotlight indexing for any volume that gets mounted and has not yet
# been indexed before. The Exclusions entry below is what achieves this.
#
# There used to be a `mdutil -i off "/Volumes"` here as well, which did real
# damage: mdutil resolves its argument to the volume *containing* that path,
# and /Volumes is an ordinary directory living on the data volume. So the call
# turned indexing off for /System/Volumes/Data, taking every user file and
# every app in /Applications with it. That is what left `mas` unable to resolve
# a single installed App Store app: it looks them up through Spotlight.
# Source: https://mattprice.me/2020/programmatically-modify-spotlight-ignore/
sudo /usr/libexec/PlistBuddy -c "Add :Exclusions: string /Volumes" \
    /System/Volumes/Data/.Spotlight-V100/VolumeConfiguration.plist

# Load new settings before rebuilding the index
killall mds &> /dev/null || true
# Make sure indexing is enabled on the read-only system volume and on the data
# volume both. `/` alone only covers the former, which holds next to nothing:
# /Applications and every user file sit on /System/Volumes/Data.
sudo mdutil -i on / > /dev/null
sudo mdutil -i on /System/Volumes/Data > /dev/null
# Rebuild the index from scratch
sudo mdutil -E / > /dev/null
sudo mdutil -E /System/Volumes/Data > /dev/null


###############################################################################
# Terminal                                                                    #
###############################################################################

# Set Zsh as default shell
sudo chsh -s /bin/zsh $USERNAME


# Use specific color scheme and settings in Terminal.app
(
osascript <<EOF
tell application "Terminal"

    local allOpenedWindows
    local initialOpenedWindows
    local windowID
    set themeName to "Monokai Soda"

    (* Store the IDs of all the open terminal windows. *)
    set initialOpenedWindows to id of every window

    (* Open the custom theme so that it gets added to the list
       of available terminal themes (note: this will open two
       additional terminal windows). Opening it again adds a copy, like
       "Monokai Soda 1", so only a missing theme is opened. *)
    if not (exists settings set themeName) then
        do shell script "open './assets/" & themeName & ".terminal'"

        (* Wait a little bit to ensure that the custom theme is added. *)
        delay 1
    end if

    (* Set the custom theme as the default terminal theme. *)
    set default settings to settings set themeName

    (* A theme added before its font is installed keeps the default font. *)
    set font name of settings set themeName to "SauceCodeProNF"
    set font size of settings set themeName to 13

    (* Get the IDs of all the currently opened terminal windows. *)
    set allOpenedWindows to id of every window

    repeat with windowID in allOpenedWindows

        (* Close the additional windows that were opened in order
           to add the custom theme to the list of terminal themes. *)
        if initialOpenedWindows does not contain windowID then
            close (every window whose id is windowID)

        (* Change the theme for the initial opened terminal windows
           to remove the need to close them in order for the custom
           theme to be applied. *)
        else
            set current settings of tabs of (every window whose id is windowID) to settings set themeName
        end if

    end repeat

end tell
EOF
) || true


# Audible and Visual Bells
/usr/libexec/PlistBuddy \
    -c "Delete :WindowSettings:Basic:Bell"       \
    -c "Delete :WindowSettings:Basic:VisualBell" \
    ~/Library/Preferences/com.apple.terminal.plist || true
/usr/libexec/PlistBuddy \
    -c "Add    :WindowSettings:Basic:Bell       bool false" \
    -c "Add    :WindowSettings:Basic:VisualBell bool true"  \
    ~/Library/Preferences/com.apple.terminal.plist


###############################################################################
# Time Machine                                                                #
###############################################################################

# Source: https://krypted.com/mac-os-x/ins-outs-using-tmutil-backup-restore-review-time-machine-backups/


# Keep the big video cache of the Aerial screen saver out of the backups. A
# fixed-path exclusion also covers the folder before Aerial creates it.
sudo tmutil addexclusion -p /Users/Shared/Aerial/Cache

# Activate Time Machine backups (including local snapshots).
sudo tmutil enable

###############################################################################
# Contacts                                                                    #
###############################################################################

# Contacts is sandboxed. While its preferences file does not exist, `defaults`
# refuses the `com.apple.AddressBook` domain with "Could not write domain", but
# it creates the file when given its path inside the app's container. Open
# Contacts once in the background so that macOS creates that container, then
# close it. GitHub runners take the domain name, and have no session to open
# an app in.
CONTACTS_CONTAINER="${HOME}/Library/Containers/com.apple.AddressBook"
if (( ${+GITHUB_WORKFLOW} )); then
    CONTACTS_PREFS="com.apple.AddressBook"
else
    if [[ ! -d "${CONTACTS_CONTAINER}" ]]; then
        open -g -a Contacts
        for _ in {1..12}; do
            [[ -d "${CONTACTS_CONTAINER}/Data/Library" ]] && break
            sleep 5
        done
        killall Contacts || true
    fi
    CONTACTS_PREFS="${CONTACTS_CONTAINER}/Data/Library/Preferences/com.apple.AddressBook.plist"
    # A new container can lack its Preferences folder.
    mkdir -p "${CONTACTS_PREFS:h}"
fi


###############################################################################
# Mac App Store                                                               #
###############################################################################


# Turn on automatic checking for updates
sudo softwareupdate --schedule on


###############################################################################
# AdGuard                                                                     #
###############################################################################


# TODO: activate all filters. Both the subscribed lists and the User rules live
# in the SQLite database named below, and every row of its `filter` table carries
# an `integrity_signature`, so neither `defaults write` nor a hand-written UPDATE
# reaches them. Ticking the registry filters stays manual: see ./readme.md.
ADGUARD_FILTER_DB="${HOME}/Library/Group Containers/TC3Q7MAJXF.com.adguard.mac/Library/Application Support/com.adguard.mac.adguard/filters/agflm_standard.db"

# Custom filter lists, the ones the app's own registry does not offer. The `abp:`
# URL scheme is the single scripted path into that database, and each call opens a
# confirmation dialog: these are the only steps of this script needing a click.
#
# No `title=` parameter. AdGuard reads the `! Title:` header of each list, which
# keeps the displayed name in sync with upstream instead of freezing a copy here.
#
# AdGuard shows one dialog at a time and drops the lists opened meanwhile, so the
# script waits for each list to land before it opens the next one. A key press
# skips a list. A later run asks again for the lists still missing.
ADGUARD_CUSTOM_FILTERS=(
    # This repository's public exception rules. See ./adguard-user-rules.txt.
    "https://raw.githubusercontent.com/kdeldycke/dotfiles/main/adguard-user-rules.txt"
    # CERT Polska's warning list of phishing and scam domains.
    "https://hole.cert.pl/domains/v2/domains_adblock.txt"
    # https://github.com/i5heu/ublock-hide-yt-shorts strips YouTube shorts,
    # comments and playables. One list each.
    "https://raw.githubusercontent.com/i5heu/ublock-hide-yt-shorts/master/list.txt"
    "https://raw.githubusercontent.com/i5heu/ublock-hide-yt-shorts/master/comments.txt"
    "https://raw.githubusercontent.com/i5heu/ublock-hide-yt-shorts/master/playables.txt"
    # The videos YouTube recommends beside the one playing.
    # See ./youtube-related-videos.txt.
    "https://raw.githubusercontent.com/kdeldycke/dotfiles/main/youtube-related-videos.txt"
)
# A list added by the URL scheme records a `subscription_url`; one added by hand
# through the `+` button records only a `download_url`. Match either, so a list
# already there by either route is left alone. A missing database means AdGuard
# has never started, which leaves nothing to match.
adguard_has_filter() {
    [[ -e "${ADGUARD_FILTER_DB}" ]] && [[ -n "$(sqlite3 -readonly "${ADGUARD_FILTER_DB}" "SELECT 1 FROM filter WHERE subscription_url = '$1' OR download_url = '$1' LIMIT 1;" 2>/dev/null)" ]]
}
# No `xtrace` here: the trace of each one-second turn would bury the prompt.
adguard_wait_for_filter() {
    setopt local_options no_xtrace
    # Drop the keys typed earlier, so none of them skips this list.
    while read -t 0 -k 1 -s; do :; done
    print -r -- "AdGuard: click Subscribe, or press a key here to skip $1"
    until adguard_has_filter "$1" || read -t 1 -k 1 -s; do :; done
}
for ADGUARD_FILTER_URL in "${ADGUARD_CUSTOM_FILTERS[@]}"; do
    adguard_has_filter "${ADGUARD_FILTER_URL}" && continue
    open "abp://subscribe?location=${ADGUARD_FILTER_URL}"
    # Nobody can click in a run without a terminal on stdin.
    if [[ -t 0 ]]; then
        adguard_wait_for_filter "${ADGUARD_FILTER_URL}"
    fi
done


###############################################################################
# iiNA                                                                        #
###############################################################################

# XXX PlistBuddy seems to overflow with too much commands. Split in two to manage it.
/usr/libexec/PlistBuddy \
    -c "Clear dict" \
    -c "Add :SUAutomaticallyUpdate          integer 1" \
    -c "Add :SUEnableAutomaticChecks        integer 1" \
    -c "Add :SUScheduledCheckInterval       integer 604800" \
    -c "Add :receiveBetaUpdate              integer 0" \
    -c "Add :SUHasLaunchedBefore            integer 1" \
    -c "Add :SUSendProfileInfo              integer 0" \
    -c "Add :enableAdvancedSettings         integer 1" \
    -c "Add :enableLogging                  integer 0" \
    -c "Add :quitWhenNoOpenedWindow         integer 1" \
    -c "Add :keepOpenOnFileEnd              integer 0" \
    -c "Add :resumeLastPosition             integer 0" \
    ~/Library/Preferences/com.colliderli.iina.plist

/usr/libexec/PlistBuddy \
    -c "Add :recordRecentFiles              integer 0" \
    -c "Add :recordPlaybackHistory          integer 0" \
    -c "Add :trackAllFilesInRecentOpenMenu  integer 0" \
    -c "Add :playlistAutoAdd                integer 0" \
    -c "Add :playlistAutoPlayNext           integer 0" \
    -c "Add :screenShotFolder               string  '~/Downloads'" \
    -c "Add :themeMaterial                  integer 4" \
    -c "Add :resizeWindowTiming             integer 0" \
    ~/Library/Preferences/com.colliderli.iina.plist

/usr/libexec/PlistBuddy \
    -c "Add :controlBarToolbarButtons       array" \
    -c "Add :controlBarToolbarButtons:0     integer 2" \
    -c "Add :controlBarToolbarButtons:0     integer 1" \
    -c "Add :controlBarToolbarButtons:0     integer 5" \
    -c "Add :controlBarToolbarButtons:0     integer 0" \
    -c "Add :showChapterPos                 integer 1" \
    -c "Add :autoSearchOnlineSub            integer 1" \
    -c "Add :ytdlSearchPath                 string  ''" \
    ~/Library/Preferences/com.colliderli.iina.plist


###############################################################################
# Claude Code                                                                 #
###############################################################################

# Claude Code keeps its state and a few preferences in ~/.claude.json, which it
# rewrites at every start, so the file cannot be a link into this repository.
# Set the keys that skip the first-run onboarding, with its theme picker, and
# the hints and callouts that an earlier Mac already dismissed. Every other key
# stays as Claude Code wrote it: the account, the machine IDs and the state of
# each project come back at the first login. Claude Code writes the whole file
# when it quits, so quit it before this runs.
python3 - <<'PYTHON'
import json
from pathlib import Path

path = Path.home() / ".claude.json"
config = json.loads(path.read_text(encoding="UTF-8")) if path.exists() else {}
config.update({
    # Claude Code skips the onboarding while this version is recent enough:
    # 2.0.71 is the version of the last onboarding on the previous Mac.
    "hasCompletedOnboarding": True,
    "lastOnboardingVersion": "2.0.71",
    # Homebrew updates the claude-code cask.
    "autoUpdates": False,
    "claudeInChromeDefaultEnabled": False,
    "companionMuted": True,
    "diffSidebarOpen": False,
    "showSpinnerTree": False,
    "effortCalloutDismissed": True,
    "effortCalloutV2Dismissed": True,
    "hasSeenStashHint": True,
    "hasSeenTasksHint": True,
    "hasUsedBackslashReturn": True,
    "resumeReturnDismissed": True,
    "transcriptShareDismissed": True,
})
path.write_text(json.dumps(config, indent=2) + "\n", encoding="UTF-8")
PYTHON


###############################################################################
# Claude Desktop                                                              #
###############################################################################

# Claude Desktop keeps its preferences in claude_desktop_config.json, beside
# its state, so the file cannot be a link into this repository. Set the
# preferences that differ from the app's defaults, and leave every other key as
# the app wrote it: the trusted folders, the folder grants and the browser
# pairing belong to one Mac. Claude may write the file while it runs, so this
# waits until it quits.
if pgrep -xq Claude; then
    echo "Claude is running: quit it, then run this section again."
else
    python3 - <<'PYTHON'
import json
from pathlib import Path

path = Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
config = json.loads(path.read_text(encoding="UTF-8")) if path.exists() else {}
config.update({
    # Desktop extensions update by hand only.
    "isDxtAutoUpdatesEnabled": False,
    # MCP servers run on the system Node.js, not on the app's own.
    "isUsingBuiltInNodeForMcp": False,
})
config.setdefault("preferences", {}).update({
    # No icon in the menu bar.
    "menuBarEnabled": False,
    # Code sessions start no dev server and open no built-in browser.
    "launchEnabled": False,
    # Cowork's browser tools act without asking before each action.
    "allowAllBrowserActions": True,
    # Claude Code does not drive the iOS Simulator.
    "claudeIosSimulatorAccessEnabled": False,
    # The prompt to import Chrome's data stays dismissed.
    "launchChromeImportPrompt": "dismissed",
})
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(config, indent=2) + "\n", encoding="UTF-8")
PYTHON
fi


###############################################################################
# CodexBar                                                                    #
###############################################################################

# The usage of each AI subscription and key, in the menu bar. CodexBar's command
# line imports the settings it can transfer, which leave out the menu bar layout.
# The credentials stay out of this repository: see the readme.
if (( ${+commands[codexbar]} )); then
    codexbar config preferences import --file ./assets/codexbar-preferences.json
    for provider in claude claudeplatform copilot openrouter; do
        codexbar config enable --provider "${provider}"
    done
    # Read Claude's quotas from the `claude` command line. With the OAuth source,
    # each rotation of Claude Code's Keychain item cuts CodexBar's access to it,
    # and it asks again: https://github.com/steipete/CodexBar/blob/v0.85.0/docs/claude.md
    codexbar config set-source --provider claude --source cli
fi


###############################################################################
# ClamAV                                                                      #
###############################################################################

# freshclam ships its configuration as a sample whose first directive is a bare
# "Example" line, present precisely to make it refuse to start until someone
# has read the file. Seed it once, with that line commented out.
# `DatabaseMirror` needs no appending: the sample already sets it.
CLAMAV_ETC="$(brew --prefix)/etc/clamav"
if [[ ! -e "${CLAMAV_ETC}/freshclam.conf" ]]; then
    sed "s/^Example/#Example/" "${CLAMAV_ETC}/freshclam.conf.sample" \
        > "${CLAMAV_ETC}/freshclam.conf"
fi

# Fetch the signatures. Skipped on GitHub runners: the image is discarded at the
# end of the job, so a ~250 MB database download says nothing about this
# machine.
#
# Scanning is recurring work, not configuration: the com.kdeldycke.clamdscan
# LaunchAgent runs `clamscan` once a week, on AC power, and pauses it while the
# Mac is in use. No clamd daemon stays in memory, as `clamscan` loads the
# signatures in a few seconds. Stop a clamd
# service left from an older setup, whether it runs as root or as this user.
if (( ! ${+GITHUB_WORKFLOW} )); then
    freshclam
    if [[ -e /Library/LaunchDaemons/sh.brew.clamav.plist ]]; then
        sudo brew services stop clamav
    fi
    if [[ -e "${HOME}/Library/LaunchAgents/sh.brew.clamav.plist" ]]; then
        brew services stop clamav
    fi
fi


###############################################################################
# Login items                                                                 #
###############################################################################


# Open the others at login. LuLu adds its own login item when it starts, and
# ProtonVPN follows its StartOnBoot key, which an inframatic record sets. The
# count keeps a second run from adding an item twice. MonitorControl's Start at Login box stays off: it shows
# the state of a helper app that only MonitorControl can register.
for app (
    "Aerial"
    "Amethyst"
    "KnockKnock"
    "MonitorControl"
    "OverSight"
    "Stats"
    "SwiftBar"
); do
    osascript <<EOF
tell application "System Events"
    if (count of (login items whose path is "/Applications/${app}.app")) is 0 then
        make login item at end with properties {path:"/Applications/${app}.app", hidden:false}
    end if
end tell
EOF
done


###############################################################################
# Kill affected applications                                                  #
###############################################################################

for app (
    "Activity Monitor"
    "Address Book"
    "Calendar"
    "cfprefsd"
    "Contacts"
    "Dock"
    "Finder"
    "iCal"
    "Mail"
    "MenuBarAgent"
    "Messages"
    "Photos"
    "Safari"
    "SystemUIServer"
    "Transmission"
); do
    killall "${app}" &> /dev/null || true
done

# Quit Terminal last, so it loads its new settings, unless this script runs in
# it: that ends the run before its last lines reach the screen, the survey
# report of install.sh included, and the restored window does not show them.
if [[ "${TERM_PROGRAM:-}" == "Apple_Terminal" ]]; then
    echo "Quit and reopen Terminal to load its new settings."
else
    killall Terminal &> /dev/null || true
fi
