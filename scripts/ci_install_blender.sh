#!/usr/bin/env bash
# Install a pinned Blender release on a GitHub Actions runner and export BLENDER.
#
# download.blender.org sometimes answers hosted runners with 403, so this falls
# back to mirrors and retries. Every archive, cached or downloaded, must match
# scripts/blender_checksums.txt, which holds Blender's published SHA-256 values.

set -euo pipefail

version="${1:?Usage: $0 VERSION DOWNLOAD_DIRECTORY INSTALL_DIRECTORY}"
downloads="${2:?Missing download directory}"
install="${3:?Missing install directory}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
hosts=(
    "https://download.blender.org"
    "https://mirrors.dotsrc.org/blender"
    "https://mirror.clarkson.edu/blender"
)
attempts=3

case "${RUNNER_OS:?RUNNER_OS is not set}" in
    Linux) platform="linux-x64.tar.xz" ;;
    macOS) platform="macos-arm64.dmg" ;;
    Windows) platform="windows-x64.zip" ;;
    *) echo "Unsupported runner: $RUNNER_OS" >&2; exit 2 ;;
esac

if [[ "$RUNNER_OS" == "Windows" ]]; then
    downloads="$(cygpath -u "$downloads")"
    install="$(cygpath -u "$install")"
fi

name="blender-$version-$platform"
archive="$downloads/$name"
expected="$(tr -d '\r' < "$root/scripts/blender_checksums.txt" | awk -v name="$name" '$2 == name { print $1 }')"
if [[ -z "$expected" ]]; then
    echo "No checksum for $name in scripts/blender_checksums.txt" >&2
    exit 1
fi

archive_is_valid() {
    [[ -f "$archive" ]] || return 1
    local actual
    if command -v sha256sum >/dev/null; then
        actual="$(sha256sum < "$archive" | cut -d ' ' -f 1)"
    else
        actual="$(shasum -a 256 < "$archive" | cut -d ' ' -f 1)"
    fi
    [[ "$actual" == "$expected" ]]
}

download() {
    local attempt host
    for ((attempt = 1; attempt <= attempts; attempt++)); do
        for host in "${hosts[@]}"; do
            echo "Downloading $name from $host (attempt $attempt)"
            if curl --fail --location --silent --show-error --connect-timeout 20 \
                --speed-limit 100000 --speed-time 30 --output "$archive" \
                "$host/release/Blender${version%.*}/$name"; then
                archive_is_valid && return 0
                echo "Checksum mismatch for $name from $host" >&2
            fi
            rm -f "$archive"
        done
        if ((attempt < attempts)); then
            sleep $((attempt * 15))
        fi
    done
    return 1
}

mkdir -p "$downloads" "$install"
if archive_is_valid; then
    echo "Using cached $name"
elif ! download; then
    echo "Could not download $name from any host" >&2
    exit 1
fi

case "$RUNNER_OS" in
    Linux)
        tar -xf "$archive" -C "$install" --strip-components=1
        blender="$install/blender"
        ;;
    macOS)
        mount_point="$(mktemp -d)"
        hdiutil attach "$archive" -mountpoint "$mount_point" -nobrowse -readonly
        cp -R "$mount_point/Blender.app" "$install/"
        hdiutil detach "$mount_point"
        blender="$install/Blender.app/Contents/MacOS/Blender"
        ;;
    Windows)
        # Windows' own tar reads ZIP archives; Git Bash's does not.
        "$(cygpath -u "$SYSTEMROOT")/System32/tar.exe" -xf "$(cygpath -w "$archive")" -C "$(cygpath -w "$install")" --strip-components=1
        blender="$(cygpath -w "$install/blender.exe")"
        ;;
esac

echo "BLENDER=$blender" >> "${GITHUB_ENV:?GITHUB_ENV is not set}"
