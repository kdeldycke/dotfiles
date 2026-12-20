#!/usr/bin/env bash
#
# Download the installer images for the distributions that meta-package-manager
# cannot exercise anywhere else. Its CI covers Ubuntu, macOS and Windows only,
# so every distribution-native package manager needs a local UTM guest.
#
# Each entry prefers an arm64 image: an arm64 guest runs at native speed on
# Apple Silicon, where an x86_64 guest is emulated and slow. Speed wins over
# size here, so a larger arm64 image beats a small emulated one. Several
# projects publish no arm64 image at all, and fall back to x86_64.
#
# Versions are read from each project's own pointer file or index wherever one
# exists, so this script keeps working after a release.
#
# Usage:
#   fetch-vm-isos.sh [--dry-run] [--only {managers}] [destination]
#
# Options:
#   --dry-run          Resolve and print every URL, download nothing.
#   --only {managers}  Act on these package managers only, comma-separated,
#                      such as `dnf,xbps`, even when UTM already holds them.
#   -h, --help         Print this help.
#
# A guest that UTM already holds is skipped, since its image only served to
# install it. The match uses the alias ~/.ssh/utm-host.py gives each virtual
# machine.
#
# The destination defaults to ~/Downloads/mpm-isos. Downloads resume, and an
# image already complete is left alone, so re-running costs nothing.

set -o errexit -o nounset -o pipefail

dry_run=false
only=""
destination="${HOME}/Downloads/mpm-isos"

while [ "$#" -gt 0 ]; do
	case "$1" in
	--dry-run) dry_run=true ;;
	--only)
		shift
		only="${1:-}"
		[ -n "${only}" ] || {
			printf -- '--only needs a package manager name\n' >&2
			exit 2
		}
		;;
	-h | --help)
		# Print the header comment, up to the first blank line, so the help
		# text cannot drift out of range as the comment grows.
		sed -n '3,/^$/p' "$0" | cut -c 3-
		exit 0
		;;
	-*)
		printf 'Unknown option: %s\n' "$1" >&2
		exit 2
		;;
	*) destination="$1" ;;
	esac
	shift
done

# Fail on an HTTP error rather than saving an error page, follow redirects, and
# never let one slow mirror hang the whole run.
curl_base=(--location --fail --show-error --connect-timeout 20)
curl_meta=("${curl_base[@]}" --silent --max-time 90)
# --retry-all-errors also retries a transfer that the server ends mid-file, like
# an HTTP/2 stream reset: --retry alone does not. From curl 8.17.0 on, a retry
# resumes from the bytes already on disk when the server accepts byte ranges.
curl_get=("${curl_base[@]}" --progress-bar --retry 3 --retry-delay 5
	--retry-all-errors --continue-at - --remote-time)

# dnf. The build suffix moves with every release, so read the current image out
# of the release index instead of pinning one.
resolve_fedora() {
	curl "${curl_meta[@]}" https://fedoraproject.org/releases.json |
		grep -oE 'https://[^"]+Fedora-Server-netinst-aarch64-[0-9]+-[0-9.]+\.iso' |
		sort --version-sort | tail -1
}

# xbps. x86_64 despite the arm64 preference, because `void-installer` is x86
# only: the aarch64 live image boots but cannot install itself, leaving a
# ROOTFS tarball unpacked by hand in a chroot as the only arm64 route. An
# emulated guest beats a manual install here. "base" carries no desktop, and
# the glibc build is the default one; swap "x86_64" for "x86_64-musl" to test
# against musl instead.
resolve_void() {
	local base=https://repo-default.voidlinux.org/live/current
	local file
	file=$(curl "${curl_meta[@]}" "${base}/" |
		grep -oE 'void-live-x86_64-[0-9]{8}-base\.iso' | sort -u | tail -1)
	[ -n "${file}" ] || return 1
	printf '%s/%s\n' "${base}" "${file}"
}

# nix. Each channel redirects to its current build, so only the channel number
# needs walking, newest first.
resolve_nixos() {
	local channel url
	for channel in 27.05 26.11 26.05 25.11; do
		url="https://channels.nixos.org/nixos-${channel}/latest-nixos-minimal-aarch64-linux.iso"
		if curl "${curl_meta[@]}" --head --output /dev/null "${url}" 2>/dev/null; then
			printf '%s\n' "${url}"
			return 0
		fi
	done
	return 1
}

# emerge. distfiles.gentoo.org answers a non-browser client with an empty body,
# so the pointer file has to come from a mirror that serves it.
resolve_gentoo() {
	local base=https://gentoo.osuosl.org/releases/arm64/autobuilds
	local path
	path=$(curl "${curl_meta[@]}" "${base}/latest-install-arm64-minimal.txt" |
		grep -oE '[0-9]{8}T[0-9]{6}Z/install-arm64-minimal-[0-9]{8}T[0-9]{6}Z\.iso' |
		tail -1)
	[ -n "${path}" ] || return 1
	printf '%s/%s\n' "${base}" "${path}"
}

# guix. Release 1.5.0 was the first to ship an arm64 image. ftp.gnu.org and the
# ftpmirror.gnu.org redirector reset the connection, so this reads kernel.org's
# copy of the GNU tree instead.
resolve_guix() {
	local base=https://mirrors.kernel.org/gnu/guix
	local file
	file=$(curl "${curl_meta[@]}" "${base}/" |
		grep -oE 'guix-system-install-[0-9.]+\.aarch64-linux\.iso' |
		sort -u --version-sort | tail -1)
	[ -n "${file}" ] || return 1
	printf '%s/%s\n' "${base}" "${file}"
}

# eopkg. Solus publishes x86_64 only, and only as desktop editions. Xfce is the
# smallest of the four, and the guest runs emulated whichever one is picked.
# It also hosts protonplus: Solus packages Steam, Lutris and Heroic, three of
# the launchers ProtonPlus manages, and ProtonPlus installs from Flathub.
resolve_solus() {
	printf '%s\n' https://downloads.getsol.us/isos/latest/Solus-Latest-Xfce.iso
}

# tazpkg. SliTaz is x86 only, and "core64" is its x86_64 build. At well under
# 100 MB the emulation cost of running it is small.
resolve_slitaz() {
	printf '%s\n' http://mirror.slitaz.org/iso/rolling/slitaz-rolling-core64.iso
}

# rpm-ostree. Every rpm-ostree verb refuses a package-based host like the dnf
# guest, so this one boots Fedora IoT: an ostree image with no desktop, listed in
# the same release index as the Server image. Name the guest "Fedora IoT" in
# UTM: its whole-name alias, fedora-iot, is what marks it as installed, since
# fedora is the dnf guest.
resolve_fedora_iot() {
	curl "${curl_meta[@]}" https://fedoraproject.org/releases.json |
		grep -oE 'https://[^"]+Fedora-IoT-ostree-[0-9]+-[0-9.]+\.aarch64\.iso' |
		sort --version-sort | tail -1
}

# slackpkg. The all-in-one installer carries the whole package set, so the guest
# installs offline, then upgrades with slackpkg itself. Slackware ARM builds it
# to boot inside a virtual machine, under one name for every build of -current,
# which is why it is saved under a name of its own.
resolve_slackware() {
	printf '%s\n' https://slackware.uk/slackwarearm/platform/aarch64/bootware/installer-aio/slackwareaarch64-current/efi_generic.iso
}

# cards. NuTyX offers x86_64 only, as three desktop editions hosted on
# SourceForge, and Xfce is the lightest of them. The downloads.sourceforge.net
# form of the link ends on the file name: the page's own "/download" links would
# save every image as "download".
resolve_nutyx() {
	local file
	file=$(curl "${curl_meta[@]}" https://nutyx.org/en/downloads |
		grep -oE 'NuTyX_x86_64-[0-9.]+-XFCE4\.iso' | sort -u --version-sort | tail -1)
	[ -n "${file}" ] || return 1
	printf 'https://downloads.sourceforge.net/project/nutyx/ISOs/%s\n' "${file}"
}

# netpkg. Zenwalk publishes x86_64 only. Its web site refuses scripted clients,
# but its download server lists every dated build.
resolve_zenwalk() {
	local base=https://download.zenwalk.org/x86_64/current
	local file
	file=$(curl "${curl_meta[@]}" "${base}/" |
		grep -oE 'zenwalk-current-[0-9]{6}\.iso' | sort -u | tail -1)
	[ -n "${file}" ] || return 1
	printf '%s/%s\n' "${base}" "${file}"
}

# upkg. paldo publishes x86_64 only, as a live image under one name per branch.
# It is a UEFI disk image rather than an ISO: attach it to the guest as a drive.
resolve_paldo() {
	printf '%s\n' https://www.paldo.org/paldo-live-x86_64-stable.img
}

# pkgman. Haiku publishes x86 only. Its download page names the current release,
# whose name is part of the CDN path.
resolve_haiku() {
	curl "${curl_meta[@]}" https://www.haiku-os.org/get-haiku/ |
		grep -oE 'https://haiku-release\.cdn\.haiku-os\.org/[^/]+/haiku-[^/]+-x86_64-anyboot\.iso' |
		sort -u | tail -1
}

# pacman and yay, on Omarchy. From Omarchy 4.0.0 on, a pacman hook aborts every
# full system upgrade not started by `omarchy update`, which a plain Arch guest
# cannot reproduce. Omarchy publishes an arm64 image beside its x86 one, and its
# home page links the current release. iso.omarchy.org lists no index.
resolve_omarchy() {
	curl "${curl_meta[@]}" https://omarchy.org/ |
		grep -oE 'https://iso\.omarchy\.org/omarchy-[0-9.]+-aarch64\.iso' |
		sort -u --version-sort | tail -1
}

# oma and apt. oma, the AOSC OS package manager, runs on APT, and every AOSC OS
# install carries both. A virtual machine can boot one AOSC OS image only: the
# offline installer, about 8 GB for arm64. The release manifest lists every
# build of it, for every architecture, by date. Its stock kernel panics under
# Apple's hypervisor: kernel_dcc_patch.py says why, and patches it.
resolve_aosc() {
	local base=https://releases.aosc.io
	local path
	path=$(curl "${curl_meta[@]}" "${base}/manifest/livekit.json" |
		grep -oE 'os-arm64/installer/aosc-os_installer_[0-9]{8}_arm64\.iso' |
		sort -u | tail -1)
	[ -n "${path}" ] || return 1
	printf '%s/%s\n' "${base}" "${path}"
}

# Package managers, image, architecture, resolver, the utm-host.py alias of the
# guest, and an optional file name for an image whose own name does not say
# what it holds. A guest serving several package managers lists them
# comma-separated.
guests=(
	"dnf|Fedora Server netinst|arm64|resolve_fedora|fedora"
	"xbps|Void Linux base|x86_64|resolve_void|void"
	"nix|NixOS minimal|arm64|resolve_nixos|nixos"
	"emerge|Gentoo minimal|arm64|resolve_gentoo|gentoo"
	"guix|Guix System|arm64|resolve_guix|guix"
	"eopkg,protonplus|Solus Xfce|x86_64|resolve_solus|solus"
	"tazpkg|SliTaz core64|x86_64|resolve_slitaz|slitaz"
	"rpm-ostree|Fedora IoT|arm64|resolve_fedora_iot|fedora-iot"
	"slackpkg|Slackware AArch64 all-in-one|arm64|resolve_slackware|slackware|slackwareaarch64-current-aio.iso"
	"cards|NuTyX Xfce|x86_64|resolve_nutyx|nutyx"
	"netpkg|Zenwalk|x86_64|resolve_zenwalk|zenwalk"
	"upkg|paldo live|x86_64|resolve_paldo|paldo"
	"pkgman|Haiku|x86_64|resolve_haiku|haiku"
	"pacman,yay|Omarchy|arm64|resolve_omarchy|omarchy"
	"oma,apt|AOSC OS installer|arm64|resolve_aosc|aosc"
)

# Read the size the server reports, so a complete image is never fetched twice.
# With redirects followed there is one header block per hop, and the last
# Content-Length is the one that describes the file.
remote_size() {
	curl "${curl_meta[@]}" --head "$1" | tr -d '\r' |
		awk 'tolower($1) == "content-length:" { size = $2 } END { print size + 0 }'
}

human_size() {
	awk -v bytes="$1" 'BEGIN { printf "%.0f MB", bytes / 1048576 }'
}

# Print every alias ~/.ssh/utm-host.py can give a UTM virtual machine, one per
# line: the first word of its name, and its whole name, which the helper falls
# back to when two machines share a first word. Both are printed for every
# machine, so the match does not depend on which of two such machines the helper
# reads first.
utm_aliases() {
	local plist name
	for plist in "${HOME}"/Library/Containers/com.utmapp.UTM/Data/Documents/*.utm/config.plist; do
		[ -f "${plist}" ] || continue
		name=$(plutil -extract Information.Name raw -o - "${plist}" 2>/dev/null) ||
			name=$(basename "$(dirname "${plist}")" .utm)
		name=$(printf '%s' "${name}" | tr '[:upper:]' '[:lower:]')
		printf '%s\n' "${name%% *}" | tr -cd 'a-z0-9\n'
		printf '%s\n' "${name}" | sed -E 's/[^a-z0-9]+/-/g; s/^-+//; s/-+$//'
	done
}

# Succeed when a package manager of the comma-separated list $2 appears in the
# comma-separated list $1.
names_overlap() {
	local name names
	IFS=, read -ra names <<<"$2"
	for name in "${names[@]}"; do
		[[ ",$1," == *",${name},"* ]] && return 0
	done
	return 1
}

"${dry_run}" || mkdir -p "${destination}"

installed=$(utm_aliases)

total_bytes=0
handled=0
failed=()

for guest in "${guests[@]}"; do
	IFS='|' read -r managers image arch resolver alias name <<<"${guest}"

	if [ -n "${only}" ]; then
		names_overlap "${managers}" "${only}" || continue
	elif grep -qxF "${alias}" <<<"${installed}"; then
		printf '\n=== %s (%s): installed in UTM as %s, skipped ===\n' \
			"${image}" "${managers//,/ and }" "${alias}"
		continue
	fi
	handled=$((handled + 1))

	printf '\n=== %s (%s, %s) ===\n' "${image}" "${managers//,/ and }" "${arch}"

	if ! url=$("${resolver}"); then
		printf '    could not resolve a URL\n' >&2
		failed+=("${managers}")
		continue
	fi
	printf '    %s\n' "${url}"

	size=$(remote_size "${url}")
	total_bytes=$((total_bytes + size))
	printf '    %s\n' "$(human_size "${size}")"

	"${dry_run}" && continue

	output="${destination}/${name:-${url##*/}}"
	if [ -f "${output}" ] && [ "$(wc -c <"${output}" | tr -d ' ')" = "${size}" ]; then
		printf '    already complete\n'
		continue
	fi

	if ! curl "${curl_get[@]}" --output "${output}" "${url}"; then
		printf '    download failed\n' >&2
		failed+=("${managers}")
	fi
done

if [ -n "${only}" ] && [ "${handled}" -eq 0 ]; then
	printf 'No package manager matches --only %s\n' "${only}" >&2
	exit 2
fi

printf '\n%s across %d images' "$(human_size "${total_bytes}")" "${handled}"
"${dry_run}" && printf ' (resolved only, nothing downloaded)'
printf '\n'
"${dry_run}" || printf 'Saved under %s\n' "${destination}"

if [ "${#failed[@]}" -gt 0 ]; then
	printf 'Failed: %s\n' "${failed[*]}" >&2
	exit 1
fi
