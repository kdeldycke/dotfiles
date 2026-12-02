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

# Enable ctrl+option+cmd to drag windows.
defaults write com.apple.universalaccess NSWindowShouldDragOnGesture -string "YES"

# Enable auto dark mode
defaults write NSGlobalDomain AppleInterfaceStyle -string "Dark"
defaults write NSGlobalDomain AppleInterfaceStyleSwitchesAutomatically -bool true

# Set highlight color to green
#defaults write NSGlobalDomain AppleHighlightColor -string "0.764700 0.976500 0.568600"

# Enable graphite appearance.
#defaults write NSGlobalDomain AppleAquaColorVariant -int 6

# Set sidebar icon size to medium
defaults write NSGlobalDomain NSTableViewDefaultSizeMode -int 2

# Always show scrollbars
defaults write NSGlobalDomain AppleShowScrollBars -string "Always"
# Possible values: `WhenScrolling`, `Automatic` and `Always`

# Disable the over-the-top focus ring animation
defaults write NSGlobalDomain NSUseAnimatedFocusRing -bool false

# Adjust toolbar title rollover delay
defaults write NSGlobalDomain NSToolbarTitleViewRolloverDelay -float 0

# Disable smooth scrolling
# (Uncomment if you’re on an older Mac that messes up the animation)
#defaults write NSGlobalDomain NSScrollAnimationEnabled -bool false

# Increase window resize speed for Cocoa applications
defaults write NSGlobalDomain NSWindowResizeTime -float 0.001

# Ask to keep changes when closing documents
defaults write NSGlobalDomain NSCloseAlwaysConfirmsChanges -bool true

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

# Expand save panel by default
defaults write NSGlobalDomain NSNavPanelExpandedStateForSaveMode -bool true

# Expand print panel by default
defaults write NSGlobalDomain PMPrintingExpandedStateForPrint -bool true

# Automatically quit printer app once the print jobs complete
defaults write com.apple.print.PrintingPrefs "Quit When Finished" -bool true

# Disable the “Are you sure you want to open this application?” dialog
defaults write com.apple.LaunchServices LSQuarantine -bool false

# Remove duplicates in the “Open With” menu.
# The old `-kill -r -domain local -domain system -domain user` incantation no
# longer works: `lsregister` answers "-kill option has been removed because it
# was dangerous and no longer useful" and exits non-zero, which aborts this
# script. `-domain` is gone from the usage too, replaced by `-all` taking a
# comma-separated domain list. `-gc` now covers what `-kill` was wanted for:
# it garbage-collects the stale entries that produce the duplicates.
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -gc -r -all local,system,user

# Display ASCII control characters using caret notation in standard text views
# Try e.g. `cd /tmp; unidecode "\x{0000}" > cc.txt; open -e cc.txt`
defaults write NSGlobalDomain NSTextShowsControlCharacters -bool true

# Keep all windows open from previous session.
defaults write com.apple.systempreferences NSQuitAlwaysKeepsWindows -bool true

# Disable automatic termination of inactive apps
defaults write NSGlobalDomain NSDisableAutomaticTermination -bool true

# Disable the crash reporter
defaults write com.apple.CrashReporter DialogType -string "none"

# Set Help Viewer windows to non-floating mode
defaults write com.apple.helpviewer DevMode -bool true

# Reveal IP address, hostname, OS version, etc. when clicking the clock
# in the login window
sudo defaults write /Library/Preferences/com.apple.loginwindow AdminHostInfo -string "HostName"

# Disable automatic capitalization as it’s annoying when typing code
defaults write NSGlobalDomain NSAutomaticCapitalizationEnabled -bool false

# Disable smart dashes as they’re annoying when typing code
defaults write NSGlobalDomain NSAutomaticDashSubstitutionEnabled -bool false

# Disable automatic period substitution as it’s annoying when typing code
defaults write NSGlobalDomain NSAutomaticPeriodSubstitutionEnabled -bool false

# Disable smart quotes as they’re annoying when typing code
defaults write NSGlobalDomain NSAutomaticQuoteSubstitutionEnabled -bool false

# Disable auto-correct
defaults write NSGlobalDomain NSAutomaticSpellingCorrectionEnabled -bool false

# Set a custom wallpaper image. `DefaultDesktop.jpg` is already a symlink, and
# all wallpapers are in `/Library/Desktop Pictures/`. The default is `Wave.jpg`.
#rm -rf "${HOME}/Library/Application Support/Dock/desktoppicture.db"
#sudo rm -rf /System/Library/CoreServices/DefaultDesktop.jpg
#sudo ln -s /path/to/your/image /System/Library/CoreServices/DefaultDesktop.jpg

# Play user interface sound effects
defaults write -globalDomain "com.apple.sound.uiaudio.enabled" -int 0

# Play feedback when volume is changed
defaults write -globalDomain "com.apple.sound.beep.feedback" -int 0


##############################################################################
# Menubar                                                                    #
##############################################################################

# Disable transparency in the menu bar and elsewhere on Yosemite
#defaults write com.apple.universalaccess reduceTransparency -bool true

# Enable input menu in menu bar.
defaults write com.apple.TextInputMenu visible -bool true

# One keyboard layout, ABC, and the emoji and symbol viewer. With a second
# layout, like the U.S. one that Setup Assistant adds, the input menu shows the
# current layout's name instead of the viewer icon. Takes effect at next login.
abc_layout='<dict><key>InputSourceKind</key><string>Keyboard Layout</string><key>KeyboardLayout ID</key><integer>252</integer><key>KeyboardLayout Name</key><string>ABC</string></dict>'
defaults write com.apple.HIToolbox AppleEnabledInputSources -array \
    "${abc_layout}" \
    '<dict><key>Bundle ID</key><string>com.apple.CharacterPaletteIM</string><key>InputSourceKind</key><string>Non Keyboard Input Method</string></dict>'
defaults write com.apple.HIToolbox AppleSelectedInputSources -array "${abc_layout}"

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

# Menu bar.
defaults -currentHost write com.apple.controlcenter Sound -int 18
defaults -currentHost write com.apple.controlcenter UserSwitcher -int 18
defaults -currentHost write com.apple.controlcenter WiFi -int 18

# Control Center only.
defaults -currentHost write com.apple.controlcenter AccessibilityShortcuts -int 8
defaults -currentHost write com.apple.controlcenter AirDrop -int 8
defaults -currentHost write com.apple.controlcenter Battery -int 8
defaults -currentHost write com.apple.controlcenter Bluetooth -int 8
defaults -currentHost write com.apple.controlcenter Display -int 8
defaults -currentHost write com.apple.controlcenter FocusModes -int 8
defaults -currentHost write com.apple.controlcenter Hearing -int 8
defaults -currentHost write com.apple.controlcenter KeyboardBrightness -int 8
defaults -currentHost write com.apple.controlcenter MusicRecognition -int 8
defaults -currentHost write com.apple.controlcenter NowPlaying -int 8
defaults -currentHost write com.apple.controlcenter StageManager -int 8
defaults -currentHost write com.apple.controlcenter VoiceControl -int 8
defaults -currentHost write com.apple.controlcenter Weather -int 8

# Hidden everywhere.
defaults -currentHost write com.apple.controlcenter ScreenMirroring -int 2

# Items with no module code of their own are plain status items, keyed by the
# name AppKit files them under.
defaults write com.apple.controlcenter "NSStatusItem Visible BentoBox" -bool true
defaults write com.apple.controlcenter "NSStatusItem Visible FaceTime" -bool false

# Mirror the Live Activities of a nearby iPhone into the menu bar.
defaults write com.apple.controlcenter RemoteLiveActivitiesEnabled -bool true

# Spotlight and Siri each keep their menu bar icon in their own domain.
defaults -currentHost write com.apple.Spotlight MenuItemHidden -bool true
defaults write com.apple.Siri StatusMenuVisible -bool false

# Three keys macOS still stores here and no menu bar process reads any more,
# left behind by earlier releases. `Spotlight` and `VPN` were module codes
# before those two moved out of Control Center, and `AirplayRecieverEnabled` is
# the misspelling Apple shipped for a while alongside the corrected key set in
# the Security section. A `defaults delete` on an already absent key fails, so
# these have to tolerate their own success.
defaults -currentHost delete com.apple.controlcenter Spotlight || true
defaults -currentHost delete com.apple.controlcenter VPN || true
defaults -currentHost delete com.apple.controlcenter AirplayRecieverEnabled || true

# Menu bar clock. `ShowDate` is a three-state enum, not a boolean: 0 shows the
# date when the menu bar has room for it, 1 always, 2 never.
defaults write com.apple.menuextra.clock FlashDateSeparators -bool false
defaults write com.apple.menuextra.clock IsAnalog -bool false
defaults write com.apple.menuextra.clock Show24Hour -bool true
defaults write com.apple.menuextra.clock ShowDate -int 0
defaults write com.apple.menuextra.clock ShowDayOfWeek -bool true
defaults write com.apple.menuextra.clock ShowSeconds -bool false
defaults write com.apple.menuextra.clock TimeAnnouncementsEnabled -bool false

# Order of the menu bar icons, left to right. macOS 27 keeps it in the group
# container of its menu bar agent, one number per icon: the distance from the
# right edge of the screen. To change the order, drag the icons with Command
# held, then copy the new numbers from `defaults read` of the same path.
menu_bar_prefs="${HOME}/Library/Group Containers/com.apple.MenuBar/Library/Preferences/com.apple.MenuBar"
menu_bar_order=(
    # CodexBar has one item for all its providers, and one for each alone.
    status:com.steipete.codexbar::codexbar-merged 701.5
    status:com.apple.systemuiserver::com.apple.menuextra.TimeMachine 663.5
    status:eu.exelban.Stats::CPU_line_chart 615.5
    status:eu.exelban.Stats::Disk_memory 537.5
    status:eu.exelban.Stats::Network_speed 466.5
    status:com.steipete.codexbar::codexbar-claude 426.5
    status:eu.exelban.Stats::Battery_battery 424.5
    status:app.monitorcontrol.MonitorControl::Item-0 388.5
    status:com.amethyst.Amethyst::Item-0 371
    status:ch.protonvpn.mac::Item-0 354.5
    status:me.proton.pass.electron::Item-0 322.5
    status:ch.protonmail.drive::Item-0 284.5
    status:com.adguard.mac.adguard::Item-0 244.5
    status:com.apple.TextInputMenuAgent::Item-0 200.5
    module:Battery 191
    module:WiFi 178.5
    module:Sound 156.5
    module:UserSwitcher 140
    status:com.apple.campo::Item-0 137
    module:BentoBox-0 114
    module:Clock 0
)
# SwiftBar names the meta-package-manager plugin by its full path, which holds
# the versions of mpm and Python: take the newest one installed.
mpm_plugin=(/opt/homebrew/Cellar/meta-package-manager/*/libexec/lib/python*/site-packages/meta_package_manager/bar_plugin.py(Nn[-1]))
if (( ${#mpm_plugin} )); then
    menu_bar_order+=("status:com.ameba.SwiftBar::${mpm_plugin[1]}" 281.5)
fi
# Absent before macOS 27, as on the CI runners.
if [[ -d "${menu_bar_prefs:h}" ]]; then
    for item position in "${menu_bar_order[@]}"; do
        defaults write "${menu_bar_prefs}" TrailingItemPreferredPositions -dict-add "${item}" -float "${position}"
    done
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

# Disable wifi captive portal
sudo defaults write /Library/Preferences/SystemConfiguration/com.apple.captive.control Active -bool false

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

# Disable Internet Sharing. Off by default, this pins it; only a
# configuration profile can prevent re-enablement
# (mSCP: system_settings_internet_sharing_disable).
sudo defaults write /Library/Preferences/SystemConfiguration/com.apple.nat NAT -dict Enabled -int 0

# Disable Bluetooth sharing (mSCP: system_settings_bluetooth_sharing_disable).
defaults -currentHost write com.apple.Bluetooth PrefKeyServicesEnabled -bool false

# Disable AirPlay receiver. Apple shipped a misspelled key for a while and both
# spellings had to be pinned: only the correct one is left in ControlCenter now
# (mSCP: system_settings_airplay_receiver_disable).
defaults -currentHost write com.apple.controlcenter AirplayReceiverEnabled -bool false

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

# Display login window as name and password
sudo defaults write /Library/Preferences/com.apple.loginwindow SHOWFULLNAME -bool true

# Do not show password hints
sudo defaults write /Library/Preferences/com.apple.loginwindow RetriesUntilHint -int 0

# Remove password hints already stored on user records
# (mSCP: os_password_hint_remove).
for u ($(dscl . -list /Users UniqueID | awk '$2 > 500 {print $1}')); do
    sudo dscl . -delete "/Users/${u}" hint &> /dev/null || true
done

# Disable guest account login
sudo defaults write /Library/Preferences/com.apple.loginwindow GuestEnabled -bool false

# Remove the Guest home folder (mSCP: os_guest_folder_removed).
sudo rm -rf /Users/Guest

# Disable automatic login
sudo defaults delete /Library/Preferences/com.apple.loginwindow autoLoginUser || true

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
sudo defaults write /Library/Preferences/.GlobalPreferences AppleICUForce24HourTime -bool true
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

# Disable Bonjour multicast advertisements (mSCP: os_bonjour_disable)
sudo defaults write /Library/Preferences/com.apple.mDNSResponder.plist NoMulticastAdvertisements -bool true

# Show location icon in menu bar when System Services request your location.
sudo defaults write /Library/Preferences/com.apple.locationmenu.plist ShowSystemServices -bool true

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
# Privacy: telemetry and data sharing                                         #
###############################################################################

# Do not auto-submit diagnostics and usage data to Apple, nor share crash
# data with app developers. This is the plist behind System Settings →
# Privacy & Security → Analytics & Improvements
# (mSCP: system_settings_diagnostics_reports_disable).
sudo defaults write "/Library/Application Support/CrashReporter/DiagnosticMessagesHistory.plist" AutoSubmit -bool false
sudo defaults write "/Library/Application Support/CrashReporter/DiagnosticMessagesHistory.plist" ThirdPartyDataSubmit -bool false

# Opt out of sharing Siri and dictation recordings with Apple, and of search
# queries data sharing (mSCP: system_settings_improve_siri_dictation_disable
# / system_settings_improve_search_disable).
defaults write com.apple.assistant.support 'Siri Data Sharing Opt-In Status' -int 2
defaults write com.apple.assistant.support 'Search Queries Data Sharing Status' -int 2

# Do not donate audio recordings to improve accessibility voice features
# (mSCP: system_settings_improve_assistive_voice_disable).
defaults write com.apple.Accessibility AXSAudioDonationSiriImprovementEnabled -bool false

# Disable Siri. Only the allowAssistant configuration profile key can
# prevent re-enablement (mSCP: system_settings_siri_disable).
defaults write com.apple.assistant.support 'Assistant Enabled' -bool false

# Opt out of Apple personalized advertising
# (mSCP: system_settings_personalized_advertising_disable).
defaults write com.apple.AdLib allowApplePersonalizedAdvertising -bool false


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

# Set mouse and scrolling speed.
defaults write NSGlobalDomain com.apple.mouse.scaling -int 3
defaults write NSGlobalDomain com.apple.trackpad.scaling -int 3
defaults write NSGlobalDomain com.apple.scrollwheel.scaling -float 0.6875

# Trackpad: enable tap to click for this user and for the login screen
defaults write com.apple.driver.AppleBluetoothMultitouch.trackpad Clicking -bool true
defaults write com.apple.AppleMultitouchTrackpad Clicking -bool true
defaults -currentHost write NSGlobalDomain com.apple.mouse.tapBehavior -int 1
defaults write NSGlobalDomain com.apple.mouse.tapBehavior -int 1

# Trackpad: right-click by tapping with two fingers
defaults write com.apple.driver.AppleBluetoothMultitouch.trackpad TrackpadCornerSecondaryClick -int 2
defaults write com.apple.driver.AppleBluetoothMultitouch.trackpad TrackpadRightClick -bool true
defaults -currentHost write NSGlobalDomain com.apple.trackpad.trackpadCornerClickBehavior -int 1
defaults -currentHost write NSGlobalDomain com.apple.trackpad.enableSecondaryClick -bool true

# Trackpad: swipe between pages with three fingers
defaults write NSGlobalDomain AppleEnableSwipeNavigateWithScrolls -bool true
defaults -currentHost write NSGlobalDomain com.apple.trackpad.threeFingerHorizSwipeGesture -int 1
defaults write com.apple.driver.AppleBluetoothMultitouch.trackpad TrackpadThreeFingerHorizSwipeGesture -int 1

# Keep the macOS default, “natural” scrolling: the content follows the fingers,
# as on a touch screen. The delete undoes an older override of this script, and
# fails when the key is already absent.
defaults delete NSGlobalDomain com.apple.swipescrolldirection || true

# Enable full keyboard access for all controls
# (e.g. enable Tab in modal dialogs)
defaults write NSGlobalDomain AppleKeyboardUIMode -int 3

# Use scroll gesture with the Ctrl (^) modifier key to zoom
defaults write com.apple.universalaccess closeViewScrollWheelToggle -bool true
defaults write com.apple.universalaccess HIDScrollZoomModifierMask -int 262144
# Follow the keyboard focus while zoomed in
defaults write com.apple.universalaccess closeViewZoomFollowsFocus -bool true

# Disable press-and-hold for keys in favor of key repeat
defaults write NSGlobalDomain ApplePressAndHoldEnabled -bool false

# Set a blazingly fast keyboard repeat rate
defaults write NSGlobalDomain KeyRepeat -int 1
defaults write NSGlobalDomain InitialKeyRepeat -int 10

# Set language and text formats
# Note: if you’re in the US, replace `EUR` with `USD`, `Centimeters` with
# `Inches`, `en_GB` with `en_US`, and `true` with `false`.
defaults write NSGlobalDomain AppleLanguages -array "en" "fr"
defaults write NSGlobalDomain AppleLocale -string "en_GB@currency=EUR"
defaults write NSGlobalDomain AppleMeasurementUnits -string "Centimeters"
defaults write NSGlobalDomain AppleMetricUnits -bool true

# Show language menu in the top right corner of the boot screen
sudo defaults write /Library/Preferences/com.apple.loginwindow showInputMenu -bool true

# Keep the time zone that Setup Assistant chose, or that was set by hand: this
# script runs on Macs in different countries. Set the clock from Apple's global
# time server, the macOS default.
sudo systemsetup -setnetworktimeserver "time.apple.com"
sudo systemsetup -setusingnetworktime on

# Do not set timezone automatticaly depending on location.
sudo defaults write /Library/Preferences/com.apple.timezone.auto.plist Active -bool false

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
# Screen                                                                      #
###############################################################################

# Save screenshots and screen recordings to the Downloads folder. On macOS
# 27.2.1, `location` alone left new screenshots on the Desktop: write the keys
# and the `~` path that the Options menu of Cmd+Shift+5 writes for a location.
defaults write com.apple.screencapture location -string '~/Downloads'
defaults write com.apple.screencapture location-last -string '~/Downloads'
defaults write com.apple.screencapture location-screenshot -string '~/Downloads'
defaults write com.apple.screencapture location-screenrecording -string '~/Downloads'
defaults write com.apple.screencapture target -string "file"

# Save screenshots in PNG format (other options: BMP, GIF, JPG, PDF, TIFF)
defaults write com.apple.screencapture type -string "png"

# Disable shadow in screenshots
defaults write com.apple.screencapture disable-shadow -bool true



###############################################################################
# GnuPG                                                                       #
###############################################################################

# pinentry-touchid owns the Keychain entry holding the GPG passphrase. Leaving
# pinentry-mac's own "Save in Keychain" enabled makes the two write competing
# entries, and the Touch ID prompt then stops finding the one it wrote.
defaults write org.gpgtools.common DisableKeychain -bool yes

# pinentry-touchid asks pinentry-mac for a passphrase it has not stored yet,
# through the `pinentry` link of Homebrew's pinentry formula. That link points
# to pinentry-curses, which has no terminal behind gpg-agent, so the first
# signature on a new Mac fails with `Operation cancelled`. `-fix` points the
# link to pinentry-mac. A `brew upgrade` of pinentry restores the old link,
# which is why every run applies it again.
PINENTRY_TOUCHID="$(brew --prefix)/opt/pinentry-touchid/bin/pinentry-touchid"
if [[ -x "${PINENTRY_TOUCHID}" ]]; then
    "${PINENTRY_TOUCHID}" -fix
fi


###############################################################################
# MonitorControl.app                                                          #
###############################################################################

# No contrast slider.
defaults write app.monitorcontrol.MonitorControl showContrast -bool false

# The brightness keys act on the screen under the mouse, not on all screens:
# 0 is the mouse, 1 is all screens, 2 is the focused screen.
defaults write app.monitorcontrol.MonitorControl multiKeyboardBrightness -int 0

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

# Start screen saver after 10 minutes
# (mSCP: system_settings_screensaver_timeout_enforce)
defaults -currentHost write com.apple.screensaver idleTime -int 600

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

# Hide all desktop icons (useful when presenting)
defaults write com.apple.finder CreateDesktop -bool false

# Finder: allow quitting via ⌘ + Q; doing so will also hide desktop icons
defaults write com.apple.finder QuitMenuItem -bool true

# Finder: disable window animations and Get Info animations
defaults write com.apple.finder DisableAllAnimations -bool true

# Set ${HOME} as the default location for new Finder windows
# Computer     : `PfCm`
# Volume       : `PfVo`
# $HOME        : `PfHm`
# Desktop      : `PfDe`
# Documents    : `PfDo`
# All My Files : `PfAF`
# Other…       : `PfLo`
defaults write com.apple.finder NewWindowTarget -string "PfHm"
defaults write com.apple.finder NewWindowTargetPath -string "file://${HOME}/"

# Don't show icons for hard drives, servers, and removable media on the desktop
defaults write com.apple.finder ShowExternalHardDrivesOnDesktop -bool false
defaults write com.apple.finder ShowHardDrivesOnDesktop -bool false
defaults write com.apple.finder ShowMountedServersOnDesktop -bool false
defaults write com.apple.finder ShowRemovableMediaOnDesktop -bool false

# Finder: show hidden files by default
defaults write com.apple.finder AppleShowAllFiles -bool true

# Finder: show all filename extensions
defaults write NSGlobalDomain AppleShowAllExtensions -bool true

# Finder: show status bar
defaults write com.apple.finder ShowStatusBar -bool true

# Finder: hide path bar. With it shown, Quick Look reloads the preview of a file
# in a File Provider folder (Proton Drive, Dropbox) about every second, and a
# scrolled PDF jumps back to page 1 (macOS 26.0 to at least 27.2.1):
# https://community.dropbox.com/discussions/101001017/quick-look-flickering-on-macos-26-2/855393
defaults write com.apple.finder ShowPathbar -bool false

# Display full POSIX path as Finder window title
defaults write com.apple.finder _FXShowPosixPathInTitle -bool true

# Customize toolbar
defaults write com.apple.finder "NSToolbar Configuration Browser" '{ "TB Item Identifiers" = ( "com.apple.finder.BACK", "com.apple.finder.PATH", "com.apple.finder.SWCH", "com.apple.finder.ARNG", "NSToolbarFlexibleSpaceItem", "com.apple.finder.SRCH", "com.apple.finder.ACTN" ); "TB Display Mode" = 2; }'

# Keep folders on top when sorting by name
defaults write com.apple.finder _FXSortFoldersFirst -bool true

# When performing a search, search the current folder by default
defaults write com.apple.finder FXDefaultSearchScope -string "SCcf"

# Disable the warning when changing a file extension
defaults write com.apple.finder FXEnableExtensionChangeWarning -bool false

# Enable spring loading for directories
defaults write NSGlobalDomain com.apple.springing.enabled -bool true

# Remove the spring loading delay for directories
defaults write NSGlobalDomain com.apple.springing.delay -float 0

# Avoid creating .DS_Store files on network or USB volumes
defaults write com.apple.desktopservices DSDontWriteNetworkStores -bool true
defaults write com.apple.desktopservices DSDontWriteUSBStores -bool true

# Disable disk image verification
#defaults write com.apple.frameworks.diskimages skip-verify -bool true
#defaults write com.apple.frameworks.diskimages skip-verify-locked -bool true
#defaults write com.apple.frameworks.diskimages skip-verify-remote -bool true

# Automatically open a new Finder window when a volume is mounted
defaults write com.apple.frameworks.diskimages auto-open-ro-root -bool false
defaults write com.apple.frameworks.diskimages auto-open-rw-root -bool false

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

# Use list view in all Finder windows by default
# Four-letter codes for the other view modes:
# Icon View   : `icnv`
# List View   : `Nlsv`
# Column View : `clmv`
# Gallery View: `glyv`
defaults write com.apple.finder FXPreferredViewStyle -string "Nlsv"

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

# Disable the warning before emptying the Trash
defaults write com.apple.finder WarnOnEmptyTrash -bool false

# Enable AirDrop over Ethernet and on unsupported Macs running Lion
defaults write com.apple.NetworkBrowser BrowseAllInterfaces -bool true

# Enable the MacBook Air SuperDrive on any Mac
#sudo nvram boot-args="mbasd=1"

# Show the ~/Library folder
chflags nohidden "${HOME}/Library" && xattr -d com.apple.FinderInfo "${HOME}/Library" 2> /dev/null || true

# Show the /Volumes folder
sudo chflags nohidden /Volumes

# Expand the following File Info panes:
# “General”, “Open with”, and “Sharing & Permissions”
defaults write com.apple.finder FXInfoPanesExpanded -dict \
    General -bool true \
    OpenWith -bool true \
    Privileges -bool true

# Prefer tabs when opening documents
defaults write -globalDomain "AppleWindowTabbingMode" -string "always"

# Copy window location: top right (as if it is a notification)
defaults write com.apple.finder CopyProgressWindowLocation -string "{2160, 23}"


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

# Save to disk (not to iCloud) by default
defaults write NSGlobalDomain NSDocumentSaveNewDocumentsToCloud -bool false

# Show warning before removing from iCloud Drive
defaults write com.apple.finder FXEnableRemoveFromICloudDriveWarning -bool false

# Allow Handoff between this Mac and your iCloud devices
defaults -currentHost write com.apple.coreservices.useractivityd "ActivityAdvertisingAllowed" -bool true
defaults -currentHost write com.apple.coreservices.useractivityd "ActivityReceivingAllowed" -bool true

# Do not show iPhone notifications on this Mac. System Settings path:
# Notifications > Notifications from iPhone > Allow notifications from iPhone.
defaults write com.apple.usernotificationsd RemoteNotifications.isEnabled -bool false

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
defaults write com.apple.finder ShowRecentTags -bool false
uv run --script ./tools/finder_sidebar.py

###############################################################################
# Dock and hot corners                                                        #
###############################################################################

# Enable highlight hover effect for the grid view of a stack (Dock)
defaults write com.apple.dock mouse-over-hilite-stack -bool true

# Set the icon size of Dock items to 36 pixels
defaults write com.apple.dock tilesize -int 52

# Enable magnification
defaults write com.apple.dock "magnification" -bool true
defaults write com.apple.dock "largesize" -int 90

# Change minimize/maximize window effect ("scale" or "genie")
defaults write com.apple.dock mineffect -string "genie"

# Minimize windows into their application’s icon
defaults write com.apple.dock minimize-to-application -bool true

# Enable spring loading for all Dock items
defaults write com.apple.dock enable-spring-load-actions-on-all-items -bool true

# Show indicator lights for open applications in the Dock
defaults write com.apple.dock show-process-indicators -bool true

# Wipe all (default) app icons from the Dock
# This is only really useful when setting up a new Mac, or if you don’t use
# the Dock to launch apps.
#defaults write com.apple.dock persistent-apps -array

# Do not only show open applications in the Dock
defaults write com.apple.dock static-only -bool false

# Don't show recent applications in the dock
defaults write com.apple.dock show-recents -bool true

# Don’t animate opening applications from the Dock
defaults write com.apple.dock launchanim -bool true

# Don’t group windows by application in Mission Control
# (i.e. use the old Exposé behavior instead)
#defaults write com.apple.dock expose-group-by-app -bool false

# Remove the auto-hiding Dock delay
defaults write com.apple.dock autohide-delay -int 0
# Remove the animation when hiding/showing the Dock
defaults write com.apple.dock autohide-time-modifier -int 0

# Automatically hide and show the Dock
defaults write com.apple.dock autohide -bool true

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

# Hot corners
# Possible values:
#  0: no-op
#  2: Mission Control
#  3: Show application windows
#  4: Desktop
#  5: Start screen saver
#  6: Disable screen saver
# 10: Put display to sleep
# 11: Launchpad
# 12: Notification Center
# Top left screen corner → Start screen saver
defaults write com.apple.dock wvous-tl-corner -int 5
defaults write com.apple.dock wvous-tl-modifier -int 0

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
# Safari & WebKit                                                             #
###############################################################################

# Privacy: don’t send search queries to Apple
defaults write com.apple.Safari UniversalSearchEnabled -bool false
defaults write com.apple.Safari SuppressSearchSuggestions -bool true

# Configure DuckDuckGo as main search engine
defaults write com.apple.Safari SearchProviderIdentifier -string "com.duckduckgo"
defaults write NSGlobalDomain NSProviderIdentifier -string "com.duckduckgo"

# Press Tab to highlight each item on a web page
defaults write com.apple.Safari WebKitPreferences.tabFocusesLinks -bool true

# Show the full URL in the address bar (note: this still hides the scheme)
defaults write com.apple.Safari ShowFullURLInSmartSearchField -bool true

# Safari > General > Safari opens with:
# false,false: A new window
# false,true: A new private window
# true, false: All windows from last session
defaults write com.apple.Safari AlwaysRestoreSessionAtLaunch -bool true
defaults write com.apple.Safari OpenPrivateWindowWhenNotRestoringSessionAtLaunch -bool false

# Setup new window and tab behavior
# 0: Homepage
# 1: Empty Page
# 2: Same Page
# 4: Start Page
defaults write com.apple.Safari NewTabBehavior -int 4
defaults write com.apple.Safari NewWindowBehavior -int 4

# Open pages in tabs instead of windows:
# 0: Never
# 1: Automatically
# 2: Always
defaults write com.apple.Safari TabCreationPolicy -int 2

# Set tab bar visibility
defaults write com.apple.Safari AlwaysShowTabBar -bool false

# cmd+click opens a link in a new tab
defaults write com.apple.Safari CommandClickMakesTabs -bool true

# When a new tab or window opens, make it active
defaults write com.apple.Safari OpenNewTabsInFront -bool false

# Use cmd+1 through cmd+9 to switch tabs
defaults write com.apple.Safari Command1Through9SwitchesTabs -bool true

# Set Safari’s home page to `about:blank` for faster loading
defaults write com.apple.Safari HomePage -string ""

# Save downloaded files to
defaults write com.apple.Safari DownloadsPath -string '~/Downloads'

# Prevent Safari from opening ‘safe’ files automatically after downloading
defaults write com.apple.Safari AutoOpenSafeDownloads -bool false

# Save format
# 0: Page Source
# 1: Web Archive
defaults write com.apple.Safari SavePanelFileFormat -int 0

# Hide Safari’s bookmarks bar by default
defaults write com.apple.Safari ShowFavoritesBar -bool false
defaults write com.apple.Safari ShowFavoritesBar-v2 -bool false

# Show status bar
defaults write com.apple.Safari ShowStatusBar -bool true
defaults write com.apple.Safari ShowOverlayStatusBar -bool true
defaults write com.apple.Safari ShowStatusBarInFullScreen -bool true

# Always show toolbar in full screen
defaults write com.apple.Safari AutoShowToolbarInFullScreen -bool false

# Compact tab bar, with these toolbar buttons: back, the tabs, downloads, website
# settings, uBlock Origin Lite, AdGuard, Proton Pass and a new tab. A running
# Safari writes its own toolbar back when it quits, so quit it first.
safari_toolbar=(
    SidebarSeparatorToolbarItemIdentifier
    BackForwardToolbarIdentifier
    UnifiedTabBarToolbarIdentifier
    ShowDownloadsToolbarIdentifier
    PerSitePreferencesToolbarIdentifier
    "WebExtension-net.raymondhill.uBlock-Origin-Lite.Extension (WY4R6PNRF6)"
    "com.adguard.mac.adguard.safari-assistant (TC3Q7MAJXF) Button"
    "WebExtension-me.proton.pass.catalyst.safari-extension (2SB5Z68H26)"
    NewTabToolbarIdentifier
)
defaults write com.apple.Safari ShowStandaloneTabBar -bool false
defaults write com.apple.Safari "NSToolbar Configuration BrowserToolbarIdentifier-v6" "<dict>
<key>TB Display Mode</key><integer>2</integer>
<key>TB Icon Size Mode</key><integer>1</integer>
<key>TB Is Shown</key><true/>
<key>TB Item Identifiers</key><array>$(printf '<string>%s</string>' "${safari_toolbar[@]}")</array>
<key>TB Size Mode</key><integer>1</integer>
</dict>"
# Consent-O-Matic runs without a button.
defaults write com.apple.Safari "ExtensionsToolbarConfiguration BrowserToolbarIdentifier" \
    "<dict><key>UserRemovedToolbarItemIdentifiers</key><array><string>WebExtension-com.github.Consent-O-Matic.Extension (QP7836JDJP)</string></array></dict>"

# Show Favorites under Smart Search field
defaults write com.apple.Safari ShowFavoritesUnderSmartSearchField -bool false

# Start page: the Reading List, Favorites and iCloud Tabs over a background
# image. The sections and their order live in an archive, kept readable in
# ./assets. After a change on the start page, save it again with:
#   defaults export com.apple.Safari - | plutil -extract StartPageSections raw -o - - |
#       base64 -D | plutil -convert xml1 -o assets/safari-start-page-sections.plist -
# A running Safari writes its own archive back, so quit it first.
defaults write com.apple.Safari ShowBackgroundImageInFavorites -bool true
defaults write com.apple.Safari StartPageSections -data \
    "$(plutil -convert binary1 -o - ./assets/safari-start-page-sections.plist | xxd -p | tr -d '\n')"

# Keep Safari’s sidebar closed in new windows
defaults write com.apple.Safari ShowSidebarInNewWindows -bool false

# Show Safari’s sidebar in Top Sites
defaults write com.apple.Safari ShowSidebarInTopSites -bool true

# Show Sidebar Mode
# Values: "Bookmarks", "Reading List"
defaults write com.apple.Safari SidebarViewModeIdentifier -string  "Bookmarks"

# Preload Top Hit in the background
defaults write com.apple.Safari PreloadTopHit -bool false

# Make Safari’s search banners default to Contains instead of Starts With
defaults write com.apple.Safari FindOnPageMatchesWordStartsOnly -bool false

# Save article for offline reading automatically.
defaults write com.apple.Safari ReadingListSaveArticlesOfflineAutomatically -bool true

# Enable the Develop menu and the Web Inspector in Safari.
# Source: https://apple.stackexchange.com/a/429820
defaults write com.apple.Safari.SandboxBroker ShowDevelopMenu -bool true
defaults write com.apple.Safari IncludeDevelopMenu -bool true
defaults write com.apple.Safari WebKitDeveloperExtrasEnabledPreferenceKey -bool true

# Add a context menu item for showing the Web Inspector in web views.
# Source: https://blog.jim-nielsen.com/2022/inspecting-web-views-in-macos/
defaults write NSGlobalDomain WebKitDeveloperExtras -bool true
defaults write -g WebKitDeveloperExtras -bool YES
# Enable Safari’s debug menu
defaults write com.apple.Safari IncludeInternalDebugMenu -bool true

# Set default encoding
defaults write com.apple.Safari WebKitDefaultTextEncodingName -string 'utf-8'
defaults write com.apple.Safari WebKitPreferences.defaultTextEncodingName -string 'utf-8'

# Enable continuous spellchecking
defaults write com.apple.Safari WebContinuousSpellCheckingEnabled -bool true
# Disable auto-correct
defaults write com.apple.Safari WebAutomaticSpellingCorrectionEnabled -bool false

# Disable AutoFill
defaults write com.apple.Safari AutoFillPasswords -bool false
# `System Settings` writes this one when `AutoFill from` > `Passwords` goes off.
defaults write com.apple.Safari AutoFillFromiCloudKeychain -bool false
defaults write com.apple.Safari AutoFillFromAddressBook -bool false
defaults write com.apple.Safari AutoFillCreditCardData -bool false
defaults write com.apple.Safari AutoFillMiscellaneousForms -bool false

# Warn about fraudulent websites
defaults write com.apple.Safari WarnAboutFraudulentWebsites -bool true

# Enable JavaScript
# defaults write com.apple.Safari WebKitJavaScriptEnabled -bool true
# defaults write com.apple.Safari com.apple.Safari.ContentPageGroupIdentifier.WebKit2JavaScriptEnabled -bool true

# Block pop-up windows
defaults write com.apple.Safari WebKitJavaScriptCanOpenWindowsAutomatically -bool false
defaults write com.apple.Safari com.apple.Safari.ContentPageGroupIdentifier.WebKit2JavaScriptCanOpenWindowsAutomatically -bool false

# Disable auto-playing video
defaults write com.apple.Safari WebKitMediaPlaybackAllowsInline -bool false
defaults write com.apple.Safari com.apple.Safari.ContentPageGroupIdentifier.WebKit2AllowsInlineMediaPlayback -bool false

# Allow WebGL
# defaults write com.apple.Safari com.apple.Safari.ContentPageGroupIdentifier.WebKit2WebGLEnabled -bool true

# Enable extensions
defaults write com.apple.Safari ExtensionsEnabled -bool true

# Cookies and website data:
# 0,2,2: Always block
# 3,1,1: Allow from current website only
# 2,1,1: Allow from websites I visit
# 1,0,0: Always allow
defaults write com.apple.Safari BlockStoragePolicy -int 2
defaults write com.apple.Safari WebKitStorageBlockingPolicy -int 1
defaults write com.apple.Safari com.apple.Safari.ContentPageGroupIdentifier.WebKit2StorageBlockingPolicy -int 1

# Prevent cross-site tracking, completing the legacy pair above with the
# modern WebKit key (mSCP: os_safari_prevent_cross-site_tracking_enable).
defaults write com.apple.Safari WebKitPreferences.storageBlockingPolicy -int 1

# Use privacy-preserving click measurement instead of ad tracking
# (mSCP: os_safari_advertising_privacy_protection_enable).
defaults write com.apple.Safari WebKitPreferences.privateClickMeasurementEnabled -bool true

# Allow websites to ask for permission to send push notifications
defaults write com.apple.Safari CanPromptForPushNotifications -bool false

# Remove downloads list items
# 0: Manually
# 1: When Safari Quits
# 2: Upon Successful Download
defaults write com.apple.Safari DownloadsClearingPolicy -int 2

# Clear history:
# 1 = after one day
# 7 = after one week
# 14 = after two weeks
# 31 = after one month
# 365 = after one year
# 365000 = never (after 1000 years)
defaults write com.apple.Safari HistoryAgeInDaysLimit -int 14

# Don't allow apple pay checking.
defaults write com.apple.Safari com.apple.Safari.ContentPageGroupIdentifier.WebKit2ApplePayCapabilityDisclosureAllowed -bool false

# Disable website specific search.
defaults write com.apple.Safari WebsiteSpecificSearchEnabled -bool false

# Never use font sizes smaller than
defaults write com.apple.Safari WebKitMinimumFontSize -int 9
defaults write com.apple.Safari WebKitPreferences.minimumFontSize -int 9

# Print headers and footers
defaults write com.apple.Safari PrintHeadersAndFooters -bool false

# Print backgrounds
defaults write com.apple.Safari WebKitShouldPrintBackgroundsPreferenceKey -bool false
defaults write com.apple.Safari "com.apple.Safari.ContentPageGroupIdentifier.WebKit2ShouldPrintBackgrounds" -bool false


###############################################################################
# Mail                                                                        #
###############################################################################

# Add the keyboard shortcut ⌘ + Enter to send an email in Mail.app
defaults write com.apple.mail NSUserKeyEquivalents -dict-add "Send" "@\U21a9"

# Display emails in threaded mode, sorted by date (oldest at the top)
defaults write com.apple.mail DraftsViewerAttributes -dict-add "DisplayInThreadedMode" -string "yes"
defaults write com.apple.mail DraftsViewerAttributes -dict-add "SortedDescending" -string "yes"
defaults write com.apple.mail DraftsViewerAttributes -dict-add "SortOrder" -string "received-date"

# Disable inline attachments (just show the icons)
defaults write com.apple.mail DisableInlineAttachmentViewing -bool true

# Disable automatic spell checking
defaults write com.apple.mail SpellCheckingBehavior -string "NoSpellCheckingEnabled"

# Show To/Cc label in message list
defaults write com.apple.mail EnableToCcInMessageList -bool true


###############################################################################
# iWork                                                                       #
###############################################################################

# Keynote and Numbers read com.apple.Keynote and com.apple.Numbers, which is
# what their bundle identifiers are. The com.apple.iWork.* domains targeted
# before are leftovers from the iWork '09 era: they still hold old app state,
# but nothing has written to them since early 2023.
#
# Pages has no section: it is not installed, and the apps stage of install.sh
# uninstalls it on every run.

## Keynote

#defaults write com.apple.Keynote 'ShowStartingPointsForNewDocument' -bool false
defaults write com.apple.Keynote 'dontShowWhatsNew' -bool true
defaults write com.apple.Keynote 'FirstRunFlag' -bool true

## Numbers

#defaults write com.apple.Numbers 'ShowStartingPointsForNewDocument' -bool false
defaults write com.apple.Numbers 'dontShowWhatsNew' -bool true
defaults write com.apple.Numbers 'FirstRunFlag' -bool true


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

# Change indexing order and disable some search results
# Yosemite-specific search results (remove them if you are using macOS 10.9 or older):
#     MENU_DEFINITION
#     MENU_CONVERSION
#     MENU_EXPRESSION
#     MENU_SPOTLIGHT_SUGGESTIONS (send search queries to Apple)
#     MENU_WEBSEARCH             (send search queries to Apple)
#     MENU_OTHER
defaults write com.apple.spotlight orderedItems -array \
    '{"enabled" = 1;"name" = "APPLICATIONS";}' \
    '{"enabled" = 1;"name" = "SYSTEM_PREFS";}' \
    '{"enabled" = 1;"name" = "DIRECTORIES";}' \
    '{"enabled" = 1;"name" = "PDF";}' \
    '{"enabled" = 1;"name" = "FONTS";}' \
    '{"enabled" = 0;"name" = "DOCUMENTS";}' \
    '{"enabled" = 0;"name" = "MESSAGES";}' \
    '{"enabled" = 0;"name" = "CONTACT";}' \
    '{"enabled" = 0;"name" = "EVENT_TODO";}' \
    '{"enabled" = 0;"name" = "IMAGES";}' \
    '{"enabled" = 0;"name" = "BOOKMARKS";}' \
    '{"enabled" = 0;"name" = "MUSIC";}' \
    '{"enabled" = 0;"name" = "MOVIES";}' \
    '{"enabled" = 0;"name" = "PRESENTATIONS";}' \
    '{"enabled" = 0;"name" = "SPREADSHEETS";}' \
    '{"enabled" = 1;"name" = "SOURCE";}' \
    '{"enabled" = 0;"name" = "MENU_DEFINITION";}' \
    '{"enabled" = 0;"name" = "MENU_OTHER";}' \
    '{"enabled" = 1;"name" = "MENU_CONVERSION";}' \
    '{"enabled" = 1;"name" = "MENU_EXPRESSION";}' \
    '{"enabled" = 0;"name" = "MENU_WEBSEARCH";}' \
    '{"enabled" = 0;"name" = "MENU_SPOTLIGHT_SUGGESTIONS";}'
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

# Only use UTF-8 in Terminal.app
defaults write com.apple.terminal StringEncodings -array "4"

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

# Enable “focus follows mouse” for Terminal.app
# i.e. hover over a window and start typing in it without clicking first
defaults write com.apple.terminal FocusFollowsMouse -bool true

# Enable Secure Keyboard Entry in Terminal.app
# See: https://security.stackexchange.com/a/47786/8918
defaults write com.apple.terminal SecureKeyboardEntry -bool true

# Disable the annoying line marks
defaults write com.apple.Terminal ShowLineMarks -int 0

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

# Prevent Time Machine from prompting to use new hard drives as backup volume
defaults write com.apple.TimeMachine DoNotOfferNewDisksForBackup -bool true

# Keep the big video cache of the Aerial screen saver out of the backups. A
# fixed-path exclusion also covers the folder before Aerial creates it.
sudo tmutil addexclusion -p /Users/Shared/Aerial/Cache

# Activate Time Machine backups (including local snapshots).
sudo tmutil enable

###############################################################################
# Activity Monitor                                                            #
###############################################################################

# Show the main window when launching Activity Monitor
defaults write com.apple.ActivityMonitor OpenMainWindow -bool true

# Show processes in Activity Monitor
# 100: All Processes
# 101: All Processes, Hierarchally
# 102: My Processes
# 103: System Processes
# 104: Other User Processes
# 105: Active Processes
# 106: Inactive Processes
# 106: Inactive Processes
# 107: Windowed Processes
defaults write com.apple.ActivityMonitor ShowCategory -int 100

# Sort Activity Monitor results by CPU usage
defaults write com.apple.ActivityMonitor SortColumn -string "CPUUsage"
defaults write com.apple.ActivityMonitor SortDirection -int 0

# Sort columns in each tab
defaults write com.apple.ActivityMonitor UserColumnSortPerTab -dict \
    '0' '{ direction = 0; sort = CPUUsage; }' \
    '1' '{ direction = 0; sort = ResidentSize; }' \
    '2' '{ direction = 0; sort = 12HRPower; }' \
    '3' '{ direction = 0; sort = bytesWritten; }' \
    '4' '{ direction = 0; sort = txBytes; }'

# Update Frequency (in seconds)
# 1: Very often (1 sec)
# 2: Often (2 sec)
# 5: Normally (5 sec)
defaults write com.apple.ActivityMonitor UpdatePeriod -int 2

# Show Data in the Disk graph (instead of IO)
defaults write com.apple.ActivityMonitor DiskGraphType -int 1

# Show Data in the Network graph (instead of packets)
defaults write com.apple.ActivityMonitor NetworkGraphType -int 1

# Visualize CPU usage in the Activity Monitor Dock icon
# 0: Application Icon
# 2: Network Usage
# 3: Disk Activity
# 5: CPU Usage
# 6: CPU History
defaults write com.apple.ActivityMonitor IconType -int 5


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

# Enable the debug menu in Address Book
defaults write "${CONTACTS_PREFS}" ABShowDebugMenu -bool true

# Show first name
# false : Before last name
# true  : Following last name
defaults write "${CONTACTS_PREFS}" ABNameDisplay -bool false

# Sort by
defaults write "${CONTACTS_PREFS}" ABNameSortingFormat -string "sortingLastName sortingFirstName"

# Short name format
# 0: Full Name
# 1: First Name & Last Initial
# 2: First Initial & Last Name
# 3: First Name Only
# 4: Last Name Only
defaults write "${CONTACTS_PREFS}" ABShortNameStyle -int 2

# Prefer nicknames
defaults write "${CONTACTS_PREFS}" ABShortNamePrefersNickname -bool true

# Address format
defaults write "${CONTACTS_PREFS}" ABDefaultAddressCountryCode -string "us"

# vCard Format
# falsec: 3.0
# true  : 2.1
defaults write "${CONTACTS_PREFS}" ABUse21vCardFormat -bool false

# Enable private me card
defaults write "${CONTACTS_PREFS}" ABPrivateVCardFieldsEnabled -bool false

# Export notes in vCards
defaults write "${CONTACTS_PREFS}" ABIncludeNotesInVCard -bool false

# Export photos in vCards
defaults write "${CONTACTS_PREFS}" ABIncludePhotosInVCard -bool false

# Show first name:
# 1: Before last name
# 2: Following last name
defaults write NSGlobalDomain NSPersonNameDefaultDisplayNameOrder -int 1

# Prefer nicknames
defaults write NSGlobalDomain NSPersonNameDefaultShouldPreferNicknamesPreference -bool true


###############################################################################
# Calendar                                                                    #
###############################################################################

# Days per week
defaults write com.apple.iCal "n days of week" -int 7

# Start week on: 1 is Sunday, 2 is Monday.
defaults write com.apple.iCal "first day of week" -int 2

# Scroll in week view by:
# 0: Day
# 1: Week
# 2: Week, Stop on Today
defaults write com.apple.iCal "scroll by weeks in week view" -int 1

# Day starts at:
defaults write com.apple.iCal "first minute of work hours" -int 480

# Day ends at:
defaults write com.apple.iCal "last minute of work hours" -int 1080

# Show X hours at a time
defaults write com.apple.iCal "number of hours displayed" -int 16

# Turn on timezone support
defaults write com.apple.iCal "TimeZone support enabled" -bool true

# Show events in year view
defaults write com.apple.iCal "Show heat map in Year View" -bool true

# Show week numbers
defaults write com.apple.iCal "Show Week Numbers" -bool true

# Open events in separate windows
# defaults write com.apple.iCal OpenEventsInWindowType -bool true

# Ask before sending changes to events
defaults write com.apple.iCal WarnBeforeSendingInvitations -bool true


###############################################################################
# TextEdit and Disk Utility                                                   #
###############################################################################

# Use plain text mode for new TextEdit documents
defaults write com.apple.TextEdit RichText -int 0
# Open and save files as UTF-8 in TextEdit
defaults write com.apple.TextEdit PlainTextEncoding -int 4
defaults write com.apple.TextEdit PlainTextEncodingForWrite -int 4

# Show All Devices
defaults write com.apple.DiskUtility SidebarShowAllDevices -bool true


###############################################################################
# QuickTime
###############################################################################

# Set recording quality
# High:    MGCompressionPresetHighQuality
# Maximum: MGCompressionPresetMaximumQuality
defaults write com.apple.QuickTimePlayerX MGRecordingCompressionPresetIdentifier -string 'MGCompressionPresetMaximumQuality'


###############################################################################
# Mac App Store                                                               #
###############################################################################

# Enable the WebKit Developer Tools in the Mac App Store
defaults write com.apple.appstore WebKitDeveloperExtras -bool true

# Enable Debug Menu in the Mac App Store
defaults write com.apple.appstore ShowDebugMenu -bool true

# Turn on automatic checking for updates
sudo softwareupdate --schedule on

# softwareupdated reads its settings from the system domain: user-domain
# writes to com.apple.SoftwareUpdate are ignored.
# Enable the automatic update check
sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate AutomaticCheckEnabled -bool true

# Download newly available updates in background
# (mSCP: system_settings_software_update_download_enforce)
sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate AutomaticDownload -bool true

# Install security responses and system data files (mSCP:
# system_settings_critical_update_install_enforce / os_config_data_install_enforce)
sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate CriticalUpdateInstall -bool true
sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate ConfigDataInstall -bool true

# Install macOS updates automatically
# (mSCP: system_settings_install_macos_updates_enforce)
sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate AutomaticallyInstallMacOSUpdates -bool true

# Turn on App Store app auto-update (mSCP: os_software_update_app_update_enforce)
sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate AutomaticallyInstallAppUpdates -bool true
sudo defaults write /Library/Preferences/com.apple.commerce AutoUpdate -bool true

# Turn off video autoplay.
defaults write com.apple.AppStore AutoPlayVideoSetting -string "off"
defaults write com.apple.AppStore UserSetAutoPlayVideoSetting -int 1


###############################################################################
# Photos                                                                      #
###############################################################################

# Prevent Photos from opening automatically when devices are plugged in
defaults -currentHost write com.apple.ImageCapture disableHotPlug -bool true


###############################################################################
# Messages                                                                    #
###############################################################################

# Disable automatic emoji substitution (i.e. use plain text smileys)
defaults write com.apple.messageshelper.MessageController SOInputLineSettings -dict-add "automaticEmojiSubstitutionEnablediMessage" -bool false

# Disable smart quotes as it’s annoying for messages that contain code
defaults write com.apple.messageshelper.MessageController SOInputLineSettings -dict-add "automaticQuoteSubstitutionEnabled" -bool false

# Disable continuous spell checking
defaults write com.apple.messageshelper.MessageController SOInputLineSettings -dict-add "continuousSpellCheckingEnabled" -bool false

# Play sound effects
defaults write com.apple.messageshelper.AlertsController PlaySoundsKey -bool false

# Notify me when my name is mentioned
defaults write com.apple.messageshelper.AlertsController SOAlertsAddressMeKey -bool false

# Notify me about messages form unknown contacts
defaults write com.apple.messageshelper.AlertsController NotifyAboutKnockKnockKey -bool false


###############################################################################
# Stats                                                                       #
###############################################################################

# Activate custom config.
defaults write eu.exelban.Stats version -string "3.1.1"

# Install updates without asking, and send no telemetry.
defaults write eu.exelban.Stats update-interval -string "Silent"
defaults write eu.exelban.Stats telemetry -bool false

# CPU widget:
# - line chart display
# - display line chart and hide all others
# - show value
# - colorize value
# - colorize based on utilization
defaults write eu.exelban.Stats CPU_widget -string "line_chart"
defaults write eu.exelban.Stats CPU_line_chart_box -bool true
defaults write eu.exelban.Stats CPU_line_chart_frame -bool false
defaults write eu.exelban.Stats CPU_line_chart_value -bool true
defaults write eu.exelban.Stats CPU_line_chart_valueColor -bool true
defaults write eu.exelban.Stats CPU_line_chart_color -string "utilization"

# Deactivate RAM widget.
defaults write eu.exelban.Stats RAM_state -bool false

# Disk widget:
# - hide removable disks
defaults write eu.exelban.Stats Disk_state -bool true
defaults write eu.exelban.Stats Disk_widget -string "memory"
defaults write eu.exelban.Stats Disk_removable -bool false

# Sensors widget, off. Turned on, it shows the temperatures of the first
# efficiency and performance cores in the small widget.
defaults write eu.exelban.Stats Sensors_state -bool false
defaults write eu.exelban.Stats Sensors_widget -string "mini"
defaults write eu.exelban.Stats sensor_Tp01 -bool true
defaults write eu.exelban.Stats sensor_Tp09 -bool true

# Network widget:
# - arrows pictogram
defaults write eu.exelban.Stats Network_speed_icon -string "arrows"

# Battery widget:
# - low level notification at 10%
# - display percentage and time
# - colorize
defaults write eu.exelban.Stats Battery_battery_additional -string "percentageAndTime"
defaults write eu.exelban.Stats Battery_notifications_low -string "0.1"
defaults write eu.exelban.Stats Battery_battery_color -bool true
defaults write eu.exelban.Stats Battery_color -bool true


###############################################################################
# AdGuard                                                                     #
###############################################################################

# Do not block search ads and websites' self-promotion
defaults write com.adguard.mac.adguard UsefulAdsEnabled -bool false

# Activate language-specific filters automaticcaly
defaults write com.adguard.mac.adguard ActivateFiltersAutomaticEnabled -bool true

# Launch AdGuard at Login
defaults write com.adguard.mac.adguard StartAtLogin -bool true

# Hide menu bar icon
defaults write com.adguard.mac.adguard HideMenubarIcon -bool false

# Enable filters
defaults write com.adguard.mac.adguard FilteringEnabled -bool true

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

# DNS protection. The server choice stays local: it lives in a binary
# NSKeyedArchiver blob (DnsProxyCustomProviders) keyed by a machine-specific UUID.
defaults write com.adguard.mac.adguard DnsProxyEnabled -bool true

# Send anonymized app usage data
defaults write com.adguard.mac.adguard SendTelemetry -bool false

# Advanced tracking protection
defaults write com.adguard.mac.adguard StealthEnabled -bool true

# Block trackers and analytics systems
defaults write com.adguard.mac.adguard StealthBlockTrackers -bool true

# Hide your search queries
defaults write com.adguard.mac.adguard StealthHideSearchQueries -bool true

# Send Do-Not-Track header
defaults write com.adguard.mac.adguard StealthSendDoNotTrackHeader -bool false

# Strip tracking parameters
defaults write com.adguard.mac.adguard StealthStripUrl -bool true

# Self-destruction of third-party cookies after a 10 minutes TTL
defaults write com.adguard.mac.adguard StealthBlockThirdPartyCookiesMin -int 10

# Self-destruction of first-party cookies
defaults write com.adguard.mac.adguard StealthBlockFirstPartyCookies -bool true

# Disable cache for third-party requests
defaults write com.adguard.mac.adguard StealthDisableThirdPartyCache -bool true

# Block third-party Authorization header
defaults write com.adguard.mac.adguard StealthBlockThirdPartyAuthorization -bool true

# Block WebRTC
defaults write com.adguard.mac.adguard StealthBlockWebRtc -bool true

# Block Push API
defaults write com.adguard.mac.adguard StealthBlockBrowserPushApi -bool true

# Block Location API
defaults write com.adguard.mac.adguard StealthBlockBrowserLocationApi -bool true

# Block Java
defaults write com.adguard.mac.adguard StealthBlockBrowserJava -bool true

# Hide Referrer from third-parties
defaults write com.adguard.mac.adguard StealthRemoveReferrerFromThirdPartyRequests -bool true

# Hide your User-Agent
defaults write com.adguard.mac.adguard StealthHideUserAgent -bool true

# Mask your IP address
defaults write com.adguard.mac.adguard StealthHideIp -bool true

# Hide your TLS SNI. AdGuard cannot rewrite the SNI of a QUIC handshake it does
# not proxy, so it drops UDP 443 instead. A host advertising `alpn=h3` in its
# HTTPS DNS record then stalls until the browser retries over TCP, and Safari
# can turn a long enough stall into its "does not support connecting securely
# over HTTPS" page. Exempt such a host with a `$stealth` rule in
# ./adguard-user-rules.txt: an allowlist entry alone never reaches Stealth Mode.
defaults write com.adguard.mac.adguard StealthHideTlsSni -bool true

# Remove X-Client-Data header
defaults write com.adguard.mac.adguard StealthRemoveXClientDataHeader -bool true

# Phishing and malware protection
defaults write com.adguard.mac.adguard SafebrowsingEnabled -bool true

# Help us with Browsing security filters development
defaults write com.adguard.mac.adguard SafebrowsingHelpEnabled -bool false

# Extensions
defaults write com.adguard.mac.adguard UserscriptsEnabled -bool true

# AdGuard Extra
defaults write com.adguard.mac.adguard ExtraEnabled -bool true

# Automaticcally filter applications
defaults write com.adguard.mac.adguard NetworkFilterEnabled -bool true

# Filter HTTPS protocol
defaults write com.adguard.mac.adguard FilterHttps -bool true

# Do not filter websites with EV certificates
defaults write com.adguard.mac.adguard IgnoreEvSslCertificates -bool false


###############################################################################
# ProtonVPN                                                                   #
###############################################################################

# Sign in first: approve the VPN configuration and the system extensions when
# macOS asks, connect once, then run the config stage again. Restart the app
# afterwards, since it reads its settings when it starts. The app is sandboxed,
# so its preferences live in its container, which appears at its first start.
#
# Make the profiles by hand, since the app stores each one under an ID it
# generates, then point Auto Connect and Quick Connect at one of them. Give each
# profile a country where Proton hosts servers. Smart Routing serves the other
# countries from a server in another country, and the app marks them with a
# globe icon. IPinfo found that the measured exits of VPN providers often
# differ from the countries they advertise.
#   https://protonvpn.com/support/how-smart-routing-works
#   https://ipinfo.io/blog/vpn-location-mismatch-report
#   https://news.ycombinator.com/item?id=46257339
#
# Secure Core, split tunneling and custom DNS servers stay off, as the app
# ships them. Custom DNS servers would turn NetShield off.
PROTONVPN_PREFS="${HOME}/Library/Containers/ch.protonvpn.mac/Data/Library/Preferences/ch.protonvpn.mac.plist"

# Some settings are JSON text in a data blob. Hex-encode the JSON the way
# `defaults write -data` takes it.
protonvpn_json() {
    printf '%s' "$1" | xxd -plain -cols 256
}

if [[ -e "${PROTONVPN_PREFS}" ]]; then
    # Kill switch off: Allow LAN connections needs it off. Version 6.5 reads
    # `Firewall`. The next version reads `KillSwitchMode` instead (0 off,
    # 1 standard, 2 advanced), and copies `Firewall` into it only while that key
    # is missing, so write both.
    #   https://github.com/ProtonVPN/ios-mac-app/blob/d851e0fd1bad01a103d65bf816f2acc99115ff35/libraries/Core/NEHelper/Sources/VPNAppCore/Migration/MigrationManager%2BKillSwitch.swift
    # XXX Revisit once Proton's 7.0.0 ships: its source lets Allow LAN
    # connections work with the kill switch on.
    defaults write "${PROTONVPN_PREFS}" Firewall -bool false
    defaults write "${PROTONVPN_PREFS}" KillSwitchMode -int 0

    # Strict NAT, not Moderate NAT.
    defaults write "${PROTONVPN_PREFS}" NATType -int 0

    # Stealth, which is WireGuard over TLS, instead of Smart Protocol. Stealth
    # hides the VPN connection to get past network blocks. Smart Protocol picks
    # a protocol for each connection, among those that Proton's API allows, so a
    # change on Proton's side can bring back a protocol that a network can spot
    # as a VPN. It has nothing to do with virtual locations, which depend on the
    # server's country: see above.
    #   https://protonvpn.com/support/how-to-change-vpn-protocols
    #   https://protonvpn.com/blog/smart-protocol
    defaults write "${PROTONVPN_PREFS}" smartProtocol -bool false
    defaults write "${PROTONVPN_PREFS}" VpnProtocol -data "$(protonvpn_json '{"transportProtocol":"tls","rawValue":2}')"

    # Alternative routing on.
    defaults write "${PROTONVPN_PREFS}" alternativeRouting -bool true

    # Start on boot, minimized. The app syncs its login item with this key. The
    # com.kdeldycke.protonvpn-relaunch LaunchAgent relaunches the app when it
    # started before the network and its sign-in failed.
    defaults write "${PROTONVPN_PREFS}" StartOnBoot -bool true
    defaults write "${PROTONVPN_PREFS}" StartMinimized -bool true

    # System notifications on, unprotected networks included.
    defaults write "${PROTONVPN_PREFS}" SystemNotifications -bool true
    defaults write "${PROTONVPN_PREFS}" UnprotectedNetwork -bool true

    # Share no crash reports and no usage statistics.
    defaults write "${PROTONVPN_PREFS}" TelemetryCrashReports -string false
    defaults write "${PROTONVPN_PREFS}" TelemetryUsageData -string false

    # The other settings are stored per account: each key is the setting's name
    # followed by the account's username, which the app takes from its keychain.
    # Read the username back from the key names instead of hard-coding it. It is
    # the suffix that at least two of these settings share, so a longer key that
    # only starts with one of their names does not pass for an account.
    PROTONVPN_KEYS=(${(f)"$(plutil -p "${PROTONVPN_PREFS}" | awk -F '"' '/^  "/ { print $2 }')"})
    typeset -A PROTONVPN_SUFFIXES
    PROTONVPN_SUFFIXES=()
    for PROTONVPN_KEY (${PROTONVPN_KEYS}); do
        for PROTONVPN_SETTING (excludeLocalNetworks NetShield TelemetryCrashReports TelemetryUsageData VpnAcceleratorEnabled); do
            [[ "${PROTONVPN_KEY}" == ${PROTONVPN_SETTING}?* ]] || continue
            PROTONVPN_SUFFIX="${PROTONVPN_KEY#${PROTONVPN_SETTING}}"
            PROTONVPN_SUFFIXES[${PROTONVPN_SUFFIX}]=$(( ${PROTONVPN_SUFFIXES[${PROTONVPN_SUFFIX}]:-0} + 1 ))
        done
    done
    PROTONVPN_ACCOUNTS=()
    for PROTONVPN_SUFFIX PROTONVPN_COUNT (${(kv)PROTONVPN_SUFFIXES}); do
        if (( PROTONVPN_COUNT >= 2 )); then
            PROTONVPN_ACCOUNTS+=("${PROTONVPN_SUFFIX}")
        fi
    done
    if (( ! ${#PROTONVPN_ACCOUNTS} )); then
        echo "ProtonVPN: no signed-in account found. Sign in, connect once, then run the config stage again."
    fi

    for PROTONVPN_ACCOUNT (${PROTONVPN_ACCOUNTS}); do
        # Allow LAN connections on.
        defaults write "${PROTONVPN_PREFS}" "excludeLocalNetworks${PROTONVPN_ACCOUNT}" -data "$(protonvpn_json '"on"')"

        # NetShield level 3: block ads, trackers, malware and adult content.
        defaults write "${PROTONVPN_PREFS}" "NetShield${PROTONVPN_ACCOUNT}" -int 3

        # VPN Accelerator on.
        defaults write "${PROTONVPN_PREFS}" "VpnAcceleratorEnabled${PROTONVPN_ACCOUNT}" -data "$(protonvpn_json '"on"')"

        # Port forwarding off. It only helps an app that listens on the port
        # Proton forwards, and Transmission takes a random port at each start.
        defaults write "${PROTONVPN_PREFS}" "PortForwarding_${PROTONVPN_ACCOUNT}" -bool false

        # Share no crash reports and no usage statistics.
        defaults write "${PROTONVPN_PREFS}" "TelemetryCrashReports${PROTONVPN_ACCOUNT}" -string false
        defaults write "${PROTONVPN_PREFS}" "TelemetryUsageData${PROTONVPN_ACCOUNT}" -string false
    done
fi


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
# Transmission.app                                                            #
###############################################################################

# Automatically size window to fit all transfers
defaults write org.m0k.transmission AutoSize -bool true

# Download & Upload Badges
defaults write org.m0k.transmission BadgeDownloadRate -bool false
defaults write org.m0k.transmission BadgeUploadRate -bool false

# Default download location
defaults write org.m0k.transmission DownloadLocationConstant -bool true
defaults write org.m0k.transmission DownloadChoice -string "Constant"
defaults write org.m0k.transmission DownloadFolder -string "${HOME}/Downloads"

# Use `${HOME}/Torrents` to store incomplete downloads
defaults write org.m0k.transmission UseIncompleteDownloadFolder -bool true
defaults write org.m0k.transmission IncompleteDownloadFolder -string "${HOME}/Torrents"

# Use `${HOME}/Downloads` to store completed downloads
defaults write org.m0k.transmission DownloadLocationConstant -bool true

# Don’t prompt for confirmation before downloading
defaults write org.m0k.transmission DownloadAsk -bool false
defaults write org.m0k.transmission MagnetOpenAsk -bool false

# Display window when opening a torrent file
defaults write org.m0k.transmission DownloadAskMulti -bool true
defaults write org.m0k.transmission DownloadAskManual -bool true

# Automatic Import
defaults write org.m0k.transmission AutoImport -bool true
defaults write org.m0k.transmission AutoImportDirectory -string "${HOME}/Downloads/"

# Prompt user for removal of active transfers only when downloading
defaults write org.m0k.transmission CheckRemoveDownloading -bool true

# Do not prompt user for quit, whether there is an active transfer or download.
defaults write org.m0k.transmission CheckQuit -bool false
defaults write org.m0k.transmission CheckQuitDownloading -bool false

# Trash original torrent files
defaults write org.m0k.transmission DeleteOriginalTorrent -bool true

# Hide the donate message
defaults write org.m0k.transmission WarningDonate -bool false
# Hide the legal disclaimer
defaults write org.m0k.transmission WarningLegal -bool false

# Don't play a download sound
defaults write org.m0k.transmission PlayDownloadSound -bool false

# IP block list.
# Source: https://giuliomac.wordpress.com/2014/02/19/best-blocklist-for-transmission/
defaults write org.m0k.transmission BlocklistNew -bool true
defaults write org.m0k.transmission BlocklistURL -string "https://github.com/Naunter/BT_BlockLists/raw/master/bt_blocklists.gz"
defaults write org.m0k.transmission BlocklistAutoUpdate -bool true

# Randomize port on launch
defaults write org.m0k.transmission RandomPort -bool true

# Require encryption
defaults write org.m0k.transmission EncryptionRequire -bool true

# Do not prevent computer from sleeping with active transfer
defaults write org.m0k.transmission SleepPrevent -bool false

# Status bar
defaults write org.m0k.transmission StatusBar -bool true

# Small view
defaults write org.m0k.transmission SmallView -bool true

# Pieces bar
defaults write org.m0k.transmission PiecesBar -bool false

# Pieces bar
defaults write org.m0k.transmission FilterBar -bool true

# Availability
defaults write org.m0k.transmission DisplayProgressBarAvailable -bool false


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
    # Icon, usage percent and reset time, in a small tight item.
    codexbar_layout='{"lines":[[{"icon":{}},{"percent":{"window":"automatic"}},{"separatorDot":{}},{"resetAbsolute":{}}]]}'
    defaults write com.steipete.codexbar menuBarLayoutV7 -data "$(print -rn -- "${codexbar_layout}" | xxd -p | tr -d '\n')"
    defaults write com.steipete.codexbar menuBarLayoutGap -string "tight"
    defaults write com.steipete.codexbar menuBarLayoutSize -string "small"
    defaults write com.steipete.codexbar menuBarShowsBrandIconWithPercent -bool true
fi


###############################################################################
# Fork                                                                        #
###############################################################################

# Check stable update every week.
defaults write com.DanPristupov.Fork SUAutomaticallyUpdate -int 1
defaults write com.DanPristupov.Fork applicationUpdateChannel -int 1
defaults write com.DanPristupov.Fork SUScheduledCheckInterval -int 604800

# Default repository source.
defaults write com.DanPristupov.Fork defaultSourceFolder -string "~"

# Set font.
defaults write com.DanPristupov.Fork diffFontName -string "SauceCodeProNerdFontComplete-Regular"
defaults write com.DanPristupov.Fork diffFontSize -int 11

# Wrap long lines in the diff view.
defaults write com.DanPristupov.Fork diffWordWrapKey -bool true

# Disable telemetry.
defaults write com.DanPristupov.Fork disableAnonymousUsageReports -int 1

# Use latest git from brew.
defaults write com.DanPristupov.Fork gitInstanceType -int 3


###############################################################################
# NetNewsWire                                                                 #
###############################################################################

# Check for stable updates.
defaults write com.ranchero.NetNewsWire-Evergreen SUAutomaticallyUpdate -int 1
defaults write com.ranchero.NetNewsWire-Evergreen SUEnableAutomaticChecks -int 1
defaults write com.ranchero.NetNewsWire-Evergreen SUHasLaunchedBefore -int 1

# Refresh every 4 hours.
defaults write com.ranchero.NetNewsWire-Evergreen refreshInterval -int 6

# Hide Read Feeds lives in an archived window state, `secureWindowState`, which
# no `defaults` key reaches: the readme has the menu item.

# Turn off the On My Mac account, which NetNewsWire fills with its own default
# feeds: mine live in the iCloud account.
defaults write com.ranchero.NetNewsWire-Evergreen OnMyMac-isActive -bool false

# Hide the Today smart feed. In the timeline, show large icons and up to three
# lines per article.
defaults write com.ranchero.NetNewsWire-Evergreen showTodayFeed -bool false
defaults write com.ranchero.NetNewsWire-Evergreen timelineIconSize -int 3
defaults write com.ranchero.NetNewsWire-Evergreen timelineNumberOfLines -int 3


###############################################################################
# UTM                                                                         #
###############################################################################

# Quit UTM, or close the window of a running guest, without confirmation. On
# quit, this also skips the suspend snapshot UTM otherwise saves of each
# running guest: the guests stop at once, without a clean shutdown.
defaults write com.utmapp.UTM NoQuitConfirmation -bool true

# Send the sound of QEMU guests to CoreAudio, which is output only. With the
# default SPICE backend, UTM opens the host microphone whenever a guest opens
# its capture device. UTM reads the key each time it starts a guest, so a
# guest already running keeps its old backend until it restarts.
#
# Values, as defined in
# https://github.com/utmapp/UTM/blob/v4.7.5/Services/UTMQemuSystemBackends.h:
#   0   default, which resolves to SPICE
#   1   SPICE with GStreamer, for input and output
#   2   CoreAudio, for output only
defaults write com.utmapp.UTM QEMUSoundBackend -int 2

# Give a clone new MAC addresses. A clone otherwise keeps the MAC of its
# source, so the two cannot run at the same time, and `~/.ssh/utm-host.py`,
# which finds a guest by its MAC, cannot tell them apart.
defaults write com.utmapp.UTM IsRegenerateMACOnClone -bool true


###############################################################################
# ClamAV                                                                      #
###############################################################################

# Both tools ship their configuration as a sample whose first directive is a
# bare "Example" line, present precisely to make them refuse to start until
# someone has read the file. Seed each once, with that line commented out.
# `DatabaseMirror` needs no appending: the sample already sets it.
CLAMAV_ETC="$(brew --prefix)/etc/clamav"
for conf ('freshclam' 'clamd'); do
    if [[ ! -e "${CLAMAV_ETC}/${conf}.conf" ]]; then
        sed "s/^Example/#Example/" "${CLAMAV_ETC}/${conf}.conf.sample" \
            > "${CLAMAV_ETC}/${conf}.conf"
    fi
done

# clamd accepts no connection until it has a socket to listen on, and the
# sample leaves every socket directive commented out. Without this `clamdscan`
# has nothing to talk to.
CLAMAV_SOCKET="$(brew --prefix)/var/run/clamav/clamd.sock"
mkdir -p "${CLAMAV_SOCKET:h}"
grep --quiet "^LocalSocket" "${CLAMAV_ETC}/clamd.conf" \
    || echo "LocalSocket ${CLAMAV_SOCKET}" >> "${CLAMAV_ETC}/clamd.conf"

# Fetch the signatures, then leave the daemon running. Skipped on GitHub
# runners: the image is discarded at the end of the job, so neither a ~250 MB
# database download nor a resident daemon says anything about this machine.
# They share one guard because clamd will not start without a database.
#
# No scan here any more. Scanning is recurring work, not configuration, and it
# now runs from the com.kdeldycke.clamdscan LaunchAgent: daily, niced, against
# ${HOME}. That also swaps `clamscan`, which is single-threaded and reloads the
# whole database per run, for `clamdscan` against this resident daemon.
#
# clamd runs as this user, from a LaunchAgent. `clamdscan --fdpass` hands it
# each file already open, so it needs no root access. clamd parses untrusted
# files, so it runs with the least access that works. `brew services` warns that
# clamav "must be run as root to start at system startup!": the daemon starts at
# login instead, before the 03:00 scan. A root daemon from an earlier run stops
# first, as the two would claim the same socket.
if (( ! ${+GITHUB_WORKFLOW} )); then
    freshclam
    if [[ -e /Library/LaunchDaemons/sh.brew.clamav.plist ]]; then
        sudo brew services stop clamav
    fi
    brew services start clamav
fi


###############################################################################
# Amethyst                                                                    #
###############################################################################

# The layouts that Shift+Opt+Space cycles through, in this order. Every other
# setting keeps the default of the app. Amethyst writes a default only for a key
# with no value, so this list also holds when written before the first launch.
defaults write com.amethyst.Amethyst layouts -array \
    "tall" \
    "wide" \
    "column" \
    "row" \
    "widescreen-tall" \
    "widescreen-tall-right"

# Check for updates and install them, without the first-launch question.
defaults write com.amethyst.Amethyst SUAutomaticallyUpdate -int 1
defaults write com.amethyst.Amethyst SUEnableAutomaticChecks -int 1
defaults write com.amethyst.Amethyst SUHasLaunchedBefore -int 1


###############################################################################
# Login items                                                                 #
###############################################################################

# These apps keep their own flag for opening at login, which their settings
# window shows. CodexBar adds its login item from the flag when it starts.
defaults write com.objective-see.KnockKnock startAtLogin -bool true
# Skip the welcome screens KnockKnock shows until it has run once.
defaults write com.objective-see.KnockKnock notFirstTime -bool true
# Query VirusTotal, check for updates, keep no output, hide trusted items.
defaults write com.objective-see.KnockKnock disableVTQueries -bool false
defaults write com.objective-see.KnockKnock noUpdateCheck -bool false
defaults write com.objective-see.KnockKnock saveOutput -bool false
defaults write com.objective-see.KnockKnock showTrustedItems -bool false
defaults write com.objective-see.oversight startAtLogin -bool true
defaults write com.steipete.codexbar launchAtLogin -bool true

# Open the others at login. LuLu adds its own login item when it starts, and
# ProtonVPN follows its StartOnBoot key above. The count keeps a second run from
# adding an item twice. MonitorControl's Start at Login box stays off: it shows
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
