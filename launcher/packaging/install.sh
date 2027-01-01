#!/bin/sh
# Install the launcher for this user: copies it to ~/.local/share/forza-reimagined/app, adds
# an application-menu entry and an icon. No root needed. Run from the extracted folder.
#   ./install.sh [--prefix DIR]
set -eu
die() { printf '%s\n' "install.sh: $*" >&2; exit 1; }

here=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
data=$(realpath -m -- "${XDG_DATA_HOME:-$HOME/.local/share}")
apps="$data/applications"
dest="$data/forza-reimagined/app"
if [ "$#" -ne 0 ]; then
    [ "$#" -eq 2 ] && [ "$1" = --prefix ] && [ -n "$2" ] || die "Usage: ./install.sh [--prefix DIR]"
    dest=$2
fi
# Double quotes protect spaces and shell metacharacters in Exec, but these
# characters require further escaping or have a special meaning in desktop files.
path=$(realpath -m -- "$dest")
case "$dest$path" in
    *[[:cntrl:]]*|*'"'*|*'\'*|*'$'*|*'`'*|*'%'*|*'='*) die "Choose a folder suitable for a desktop shortcut." ;;
esac
[ "$path" = "$(realpath -ms -- "$dest")" ] || die "Choose a folder without symbolic links: $dest"
dest=$path
for keep in / "$here" "$apps" "$(pwd -P)" "$(realpath -m -- "$HOME")"; do
    case "$keep/" in "$dest/"*) die "Choose a separate launcher folder: $dest" ;; esac
done
case "$dest/" in "$here/"*) die "Choose a folder outside the extracted package." ;; esac

. "$here/install_files.sh"

parent=$(dirname -- "$dest")
mkdir -p -- "$parent"
work=$(mktemp -d "$parent/.forza-install-XXXXXXXX")
old="$work/old"
backup=
entry=
switching=false
cleanup() {
    # If either rename fails, put the old folder back. Never clean up the backup
    # when restoration itself fails.
    if "$switching"; then
        if [ ! -d "$work/new" ]; then mv -T -- "$dest" "$work/new" || return 1; fi
        if [ -e "$old" ] || [ -L "$old" ]; then
            mv -T -- "$old" "$dest" || return 1
        fi
    fi
    if [ -n "$backup" ] && [ ! -e "$old" ]; then rmdir -- "$backup"; fi
    if [ -n "$entry" ]; then rm -f -- "$entry"; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

check_folder() {
    [ -d "$1" ] && [ ! -L "$1" ] || die "Not a directory: $dest"
    occupied=$(find "$1" -mindepth 1 -printf x -quit)
    if [ -n "$occupied" ]; then verify_app "$1"; fi
}
legacy_app() {
    [ -d "$1" ] && [ ! -L "$1" ] && [ -f "$1/forza-launcher" ] && [ ! -L "$1/forza-launcher" ] || return 1
    for marker in "$receipt" portable.txt recompdata; do
        [ ! -e "$1/$marker" ] && [ ! -L "$1/$marker" ] || return 1
    done
}
if [ "$#" -eq 0 ] && legacy_app "$dest"; then
    # Without a receipt, never put the old tree inside the disposable staging area.
    backup=$(mktemp -d "$parent/forza-backup-XXXXXXXX")
    old="$backup/app"
elif [ -e "$dest" ]; then
    check_folder "$dest"
fi

cp -a -- "$here" "$work/new"
# A read-only package can be copied, but we must be able to clean up our copy.
find "$work/new" -type d ! -writable -exec chmod u+w -- {} +
check_removable "$work/new"
[ -f "$work/new/forza-launcher" ] && [ -x "$work/new/forza-launcher" ] || die "Missing launcher executable."
mkdir -p -- "$apps"
entry=$(mktemp "$apps/.forza-desktop-XXXXXXXX")
escaped=$(printf '%s' "$dest" | sed 's/[\\&|]/\\&/g')
sed -e "/^Exec=/s|@EXEC@|\"$escaped/forza-launcher\"|" -e "/^Icon=/s|@ICON@|$escaped/forza-reimagined.png|" \
    "$here/forza-reimagined.desktop" > "$entry"
chmod 644 "$entry"
finish_install "$work/new" "$entry"

switching=true
if [ -n "$backup" ]; then
    mv -T -- "$dest" "$old"
    legacy_app "$old" || die "The installation changed. Leaving $dest in place."
elif [ -d "$dest" ]; then
    mv -T -- "$dest" "$old"
    check_folder "$old"   # a file may have arrived during the copy
fi
mv -T -- "$work/new" "$dest"
# Commit the desktop entry and launcher together. A signal between the rename
# and clearing switching would otherwise restore just the old launcher.
trap '' HUP INT TERM
mv -T -- "$entry" "$apps/forza-reimagined.desktop"
switching=false
trap 'exit 1' HUP INT TERM
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" >/dev/null 2>&1 || true
echo "Installed to $dest"
if [ -n "$backup" ]; then echo "Previous launcher kept at $old"; fi
echo "Start it from your application menu (Forza Horizon 1: ReImagined) or run $dest/forza-launcher"
echo "If the window does not open on X11, install your distribution's libxcb-cursor package."
