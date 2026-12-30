#!/bin/bash

set -euo pipefail

SYSTEMPI_BIN="/usr/local/bin/systempi"
SYSTEMPI_LIB_DIR="/usr/local/lib/systempi"
SYSTEMPI_INSTALLED_SCRIPT="$SYSTEMPI_LIB_DIR/systempi.py"
SYSTEMPI_PACKAGE_STATE="$SYSTEMPI_LIB_DIR/installed-packages"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LEGACY_REPO_SCRIPT="$REPO_DIR/systempi.py"
REMOVE_DEPS=false

show_help() {
    cat <<HELP
SystemPi uninstaller

Usage:
  sudo ./uninstall.sh [--remove-deps]

Options:
  --remove-deps   Also remove packages install.sh may have installed only when
                  apt can remove them without removing other installed packages.
  -h, --help      Show this help message.

This removes the systempi command shortcut. It does not delete your cloned
SystemPi repository folder.
HELP
}

for arg in "$@"; do
    case "$arg" in
        --remove-deps)
            REMOVE_DEPS=true
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            echo "Unknown option: $arg"
            echo "Run './uninstall.sh --help' for usage."
            exit 1
            ;;
    esac
done

if [ "$EUID" -ne 0 ]; then
    echo "Please run as root:"
    echo "sudo ./uninstall.sh"
    exit 1
fi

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

safe_remove_package() {
    local package="$1" status plan
    local LC_ALL=C
    if ! status=$(package_status "$package"); then
        echo "Failed to verify: $package"
        return 1
    fi
    if [[ $status == absent ]]; then
        echo "Already absent: $package"
        return 0
    fi

    # Quiet simulation should give just the dpkg operation. Reject extra
    # actions, warnings or unfamiliar output even when apt exits successfully.
    if ! plan=$(LC_ALL=C apt-get -s -qq remove "$package" 2>&1); then
        echo "Failed simulation: $package"
        return 1
    fi
    if [[ ! $plan =~ ^Remv\ $package(\ \[[a-zA-Z0-9.+:~-]+\])?$ ]]; then
        echo "Skipped: $package (not an exact single-package removal plan)"
        return 1
    fi
    if apt-get remove -y "$package" && status=$(package_status "$package") && [[ $status == absent ]]; then
        echo "Removed dependency: $package"
        return 0
    fi
    echo "Failed removal or verification: $package"
    return 1
}

remove_shortcut() {
    if [ -L "$SYSTEMPI_BIN" ]; then
        local target

        target=$(readlink -n -- "$SYSTEMPI_BIN" && printf .)
        if [[ $target == "$SYSTEMPI_INSTALLED_SCRIPT." || $target == "$LEGACY_REPO_SCRIPT." ]]; then
            rm -f "$SYSTEMPI_BIN"
            echo "Removed shortcut: $SYSTEMPI_BIN"
        else
            echo "Warning: $SYSTEMPI_BIN is an unrelated symlink."
            echo "Leaving it in place so this script does not remove an unrelated command."
        fi
    elif [ -e "$SYSTEMPI_BIN" ]; then
        echo "Warning: $SYSTEMPI_BIN exists but is not a symlink."
        echo "Leaving it in place so this script does not delete an unrelated file."
    else
        echo "Shortcut not found: $SYSTEMPI_BIN"
    fi
}

remove_installed_files() {
    if [ -f "$SYSTEMPI_INSTALLED_SCRIPT" ]; then
        rm -f "$SYSTEMPI_INSTALLED_SCRIPT"
        echo "Removed installed script: $SYSTEMPI_INSTALLED_SCRIPT"
    fi
}

remove_package_state() {
    if [ -f "$SYSTEMPI_PACKAGE_STATE" ]; then
        rm -f "$SYSTEMPI_PACKAGE_STATE"
    fi
}

remove_optional_dependencies() {
    local package
    local retained=()
    if (( ${#OWNED_PACKAGES[@]} == 0 )); then
        echo "No recorded dependencies to remove."
        return 0
    fi
    for package in "${OWNED_PACKAGES[@]}"; do
        if ! safe_remove_package "$package"; then
            retained+=("$package")
        fi
    done
    if (( ${#retained[@]} )); then
        save_record "${retained[@]}"
        die "Dependency cleanup incomplete. Retained entries in $SYSTEMPI_PACKAGE_STATE"
    fi
}

lock_installation
load_record
remove_dir=false
if [[ -f $SYSTEMPI_INSTALLED_SCRIPT || -f $SYSTEMPI_PACKAGE_STATE ]]; then
    remove_dir=true
fi
remove_shortcut
remove_installed_files

if [ "$REMOVE_DEPS" = true ]; then
    remove_optional_dependencies
fi
remove_package_state

if [[ $remove_dir == true ]]; then
    rmdir "$SYSTEMPI_LIB_DIR" 2>/dev/null || true
fi

echo "SystemPi uninstall complete."
echo "Your cloned repository folder was not deleted. Remove it manually if desired."
