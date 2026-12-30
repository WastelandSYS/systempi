#!/bin/bash

set -euo pipefail

SYSTEMPI_BIN="/usr/local/bin/systempi"
SYSTEMPI_LIB_DIR="/usr/local/lib/systempi"
SYSTEMPI_INSTALLED_SCRIPT="$SYSTEMPI_LIB_DIR/systempi.py"
SYSTEMPI_PACKAGE_STATE="$SYSTEMPI_LIB_DIR/installed-packages"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SYSTEMPI_SCRIPT="$REPO_DIR/systempi.py"
BASE_PACKAGES=(python3 python3-psutil)

show_help() {
    cat <<HELP
SystemPi installer

Usage:
  sudo ./install.sh

This installer targets Debian-family systems including Raspberry Pi OS and
Kali Linux ARM. It installs Python runtime dependencies and sets up a global
'systempi' command in /usr/local/bin.
HELP
}

for arg in "$@"; do
    case "$arg" in
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            echo "Unknown option: $arg"
            echo "Run './install.sh --help' for usage."
            exit 1
            ;;
    esac
done

if [ "$EUID" -ne 0 ]; then
    echo "Please run as root:"
    echo "sudo ./install.sh"
    exit 1
fi

if [[ -L $SYSTEMPI_SCRIPT || ! -f $SYSTEMPI_SCRIPT ]]; then
    echo "Error: systempi.py not found in: $REPO_DIR"
    echo "Run this installer from the SystemPi repository folder."
    exit 1
fi

if [[ -L $REPO_DIR/requirements.txt || ! -f $REPO_DIR/requirements.txt ]]; then
    echo "Error: requirements.txt not found in: $REPO_DIR"
    exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
    echo "Error: apt-get not found. install.sh supports Raspberry Pi OS / Debian / Kali ARM style systems."
    exit 1
fi

detect_os_codename() {
    local codename="unknown"

    if [ -r /etc/os-release ]; then
        . /etc/os-release
        codename="${VERSION_CODENAME:-unknown}"
    fi

    printf '%s\n' "$codename"
}

package_installable() {
    local package="$1"
    local candidate

    candidate="$(apt-cache policy "$package" 2>/dev/null | awk '/^[[:space:]]*Candidate:/ {print $2; exit}' || true)"
    [ -n "$candidate" ] && [ "$candidate" != "(none)" ]
}

die() {
    echo "Error: $*" >&2
    exit 1
}

check_path() {
    local path="$1" kind="$2" mode
    [[ ! -L $path && -O $path ]] || die "Unsafe path: $path"
    mode=$(stat -c %a -- "$path")
    (( (8#$mode & 022) == 0 )) || die "Unsafe permissions: $path"
    if [[ $kind == directory ]]; then
        [[ -d $path ]] || die "Expected directory: $path"
    else
        [[ -f $path && $(stat -c %h -- "$path") == 1 ]] || die "Expected private regular file: $path"
    fi
}

check_parents() {
    local path
    for path in /usr/local /usr/local/bin /usr/local/lib; do
        check_path "$path" directory
    done
}

# Serialize both scripts on the same trusted parent, even on first install.
lock_installation() {
    check_parents
    exec 9< /usr/local/lib
    flock -n 9 || die "Another SystemPi installation or removal is running."
    check_destinations
}

check_destinations() {
    check_parents
    if [[ -L $SYSTEMPI_LIB_DIR || -e $SYSTEMPI_LIB_DIR ]]; then
        check_path "$SYSTEMPI_LIB_DIR" directory
    fi
    if [[ -L $SYSTEMPI_PACKAGE_STATE || -e $SYSTEMPI_PACKAGE_STATE ]]; then
        check_path "$SYSTEMPI_PACKAGE_STATE" file
    fi
    if [[ -L $SYSTEMPI_INSTALLED_SCRIPT || -e $SYSTEMPI_INSTALLED_SCRIPT ]]; then
        check_path "$SYSTEMPI_INSTALLED_SCRIPT" file
        if ! grep -qx '# systempi' "$SYSTEMPI_INSTALLED_SCRIPT" ||
           ! grep -q '^SYSTEMPI_VERSION = "' "$SYSTEMPI_INSTALLED_SCRIPT"; then
            die "Unrecognized installed script: $SYSTEMPI_INSTALLED_SCRIPT"
        fi
    fi
}

# The old format is one direct package per line. Reject the whole record
# before acting on any entry, including embedded NULs and incomplete lines.
OWNED_PACKAGES=()
load_record() {
    local package size bytes=0
    local -A seen=()
    [[ -L $SYSTEMPI_PACKAGE_STATE || -e $SYSTEMPI_PACKAGE_STATE ]] || return 0
    size=$(stat -c %s -- "$SYSTEMPI_PACKAGE_STATE")
    (( size <= 4096 )) || die "Oversized package record"
    while IFS= read -r package; do
        bytes=$((bytes + ${#package} + 1))
        case "$package" in
            python3|python3-psutil|raspi-utils-core|raspi-utils-dt|raspberrypi-utils|libraspberrypi-bin)
                if [[ ! ${seen[$package]+yes} ]]; then
                    OWNED_PACKAGES+=("$package")
                    seen[$package]=1
                fi
                ;;
            *) die "Invalid package record: $SYSTEMPI_PACKAGE_STATE" ;;
        esac
    done < "$SYSTEMPI_PACKAGE_STATE"
    (( bytes == size )) || die "Incomplete or binary package record"
}

record_tmp=""
trap 'if [[ -n $record_tmp ]]; then rm -f -- "$record_tmp"; fi' EXIT
save_record() {
    check_destinations
    record_tmp=$(mktemp "$SYSTEMPI_LIB_DIR/.installed-packages.XXXXXXXX")
    if (( $# )); then
        printf '%s\n' "$@" | LC_ALL=C sort -u > "$record_tmp"
    fi
    mv -T -- "$record_tmp" "$SYSTEMPI_PACKAGE_STATE" || die "Could not replace package record"
    record_tmp=""
}

# dpkg-query exits 1 for an unknown package. Other failures and partial
# package states must never be interpreted as absence.
package_status() {
    local status
    if status=$(dpkg-query -W -f='${Status}' "$1" 2>/dev/null); then
        case "$status" in
            'install ok installed'|'hold ok installed') echo installed ;;
            'unknown ok not-installed'|'purge ok not-installed'|'deinstall ok not-installed'|'deinstall ok config-files') echo absent ;;
            *) return 1 ;;
        esac
    elif [[ $? == 1 && -z $status ]]; then
        echo absent
    else
        return 1
    fi
}

check_launcher() {
    local target
    if [[ -L $SYSTEMPI_BIN ]]; then
        # A sentinel preserves trailing newlines in ambiguous link targets.
        target=$(readlink -n -- "$SYSTEMPI_BIN" && printf .)
        if [[ $target == "$SYSTEMPI_INSTALLED_SCRIPT." && -f $SYSTEMPI_INSTALLED_SCRIPT ]]; then
            launcher=current
        elif [[ $target == "$SYSTEMPI_SCRIPT." && -f $SYSTEMPI_SCRIPT ]]; then
            launcher=legacy
        else
            die "Unrecognized or broken launcher: $SYSTEMPI_BIN"
        fi
    elif [[ -e $SYSTEMPI_BIN ]]; then
        die "Refusing to replace existing launcher: $SYSTEMPI_BIN"
    else
        launcher=absent
    fi
}

install_packages() {
    local package status
    local absent=()
    for package in "$@"; do
        status=$(package_status "$package") || die "Cannot verify prior state of $package"
        if [[ $status == absent ]]; then
            absent+=("$package")
        fi
    done

    apt-get install -y --no-remove "$@"

    for package in "$@"; do
        status=$(package_status "$package") || die "Cannot verify installation of $package"
        [[ $status == installed ]] || die "Package was not installed: $package"
    done
    # Persist each verified transaction before a later, independent one can fail.
    OWNED_PACKAGES+=("${absent[@]}")
    save_record "${OWNED_PACKAGES[@]}"
}

install_raspberry_pi_tools() {
    local codename
    local packages=()

    codename="$(detect_os_codename)"

    if package_installable raspi-utils-core; then
        packages=(raspi-utils-core)
        if package_installable raspi-utils-dt; then
            packages+=(raspi-utils-dt)
        fi
    elif package_installable raspberrypi-utils; then
        packages=(raspberrypi-utils)
    elif package_installable libraspberrypi-bin; then
        packages=(libraspberrypi-bin)
    fi

    if [ "${#packages[@]}" -gt 0 ]; then
        echo "Installing Raspberry Pi utilities for ${codename}: ${packages[*]}"
        install_packages "${packages[@]}"
    else
        echo "Info: No installable Raspberry Pi vcgencmd package found in apt repositories on this system."
        echo "      SystemPi will still run; Pi-specific telemetry may show as unavailable."
    fi
}

install_python_requirements() {
    if python3 -c "import psutil" >/dev/null 2>&1; then
        echo "Python requirements verified."
        return
    fi

    echo "Error: python3-psutil was installed, but psutil is not importable."
    echo "Try running:"
    echo "  sudo apt-get install --reinstall python3-psutil"
    exit 1
}

lock_installation
check_launcher
load_record
if [[ ! -d $SYSTEMPI_LIB_DIR ]]; then
    install -d -m 755 "$SYSTEMPI_LIB_DIR"
fi

apt-get update
install_packages "${BASE_PACKAGES[@]}"

install_raspberry_pi_tools

if ! command -v vcgencmd >/dev/null 2>&1; then
    echo "Warning: vcgencmd is unavailable. Pi-specific telemetry will show as unavailable."
fi

install_python_requirements

check_destinations
check_launcher
install -T -m 755 "$SYSTEMPI_SCRIPT" "$SYSTEMPI_INSTALLED_SCRIPT"
check_launcher
case "$launcher" in
    current) ;;  # Leave a valid launcher untouched.
    legacy) ln -sTf -- "$SYSTEMPI_INSTALLED_SCRIPT" "$SYSTEMPI_BIN" ;;
    absent) ln -sT -- "$SYSTEMPI_INSTALLED_SCRIPT" "$SYSTEMPI_BIN" ;;
esac

echo
echo "Installation complete!"
echo "Command installed at: $SYSTEMPI_BIN"
echo "Run from anywhere with:"
echo "  systempi"
