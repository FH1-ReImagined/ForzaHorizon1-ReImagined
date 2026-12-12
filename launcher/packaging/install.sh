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
case "$dest" in *'
'*) die "Choose a folder without line breaks." ;; esac
path=$(realpath -m -- "$dest")
[ "$path" = "$(realpath -ms -- "$dest")" ] || die "Choose a folder without symbolic links: $dest"
dest=$path
for keep in / "$here" "$apps" "$(pwd -P)" "$(realpath -m -- "$HOME")"; do
    case "$keep/" in "$dest/"*) die "Choose a separate launcher folder: $dest" ;; esac
done
case "$dest/" in "$here/"*) die "Choose a folder outside the extracted package." ;; esac

# Only replace a folder installed here by this script. Record names and types, including
# hidden files, so adding saves or other files anywhere in the tree stops replacement.
receipt=.forza-reimagined-install
write_receipt() {
    find "$1" -mindepth 1 -printf '%y %P\0' > "$work/files"
    printf '%s\0' "$dest"
    LC_ALL=C sort -z "$work/files"
}

parent=$(dirname -- "$dest")
mkdir -p -- "$parent"
work=$(mktemp -d "$parent/.forza-install-XXXXXXXX")
entry=
switching=false
cleanup() {
    # If either rename fails, put the old folder back. Never clean up the backup
    # when restoration itself fails.
    if "$switching"; then
        if [ ! -d "$work/new" ]; then mv -T -- "$dest" "$work/new" || return 1; fi
        if [ -e "$work/old" ] || [ -L "$work/old" ]; then
            mv -T -- "$work/old" "$dest" || return 1
        fi
    fi
    if [ -n "$entry" ]; then rm -f -- "$entry"; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

check_folder() {
    [ -d "$1" ] && [ ! -L "$1" ] || die "Not a directory: $dest"
    occupied=$(find "$1" -mindepth 1 -printf x -quit)
    [ -n "$occupied" ] || return 0
    [ -f "$1/$receipt" ] && [ ! -L "$1/$receipt" ] && [ -f "$1/forza-launcher" ] ||
        die "Not an installation made here by install.sh. Choose an empty folder: $dest"
    write_receipt "$1" > "$work/check"
    cmp -s "$work/check" "$1/$receipt" || die "The folder contents changed. Choose an empty folder: $dest"
}
if [ -e "$dest" ]; then check_folder "$dest"; fi

cp -a -- "$here" "$work/new"
[ -f "$work/new/forza-launcher" ] && [ -x "$work/new/forza-launcher" ] || die "Missing launcher executable."
rm -f -- "$work/new/install.sh" "$work/new/forza-reimagined.desktop" "$work/new/$receipt"
write_receipt "$work/new" > "$work/new/$receipt"
mkdir -p -- "$apps"
entry=$(mktemp "$apps/.forza-desktop-XXXXXXXX")
escaped=$(printf '%s' "$dest" | sed 's/[\\&|]/\\&/g')
sed -e "s|@EXEC@|\"$escaped/forza-launcher\"|" -e "s|@ICON@|$escaped/forza-reimagined.png|" \
    "$here/forza-reimagined.desktop" > "$entry"
chmod 644 "$entry"

switching=true
if [ -d "$dest" ]; then
    mv -T -- "$dest" "$work/old"
    check_folder "$work/old"   # a file may have arrived during the copy
fi
mv -T -- "$work/new" "$dest"
mv -T -- "$entry" "$apps/forza-reimagined.desktop"
switching=false
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" >/dev/null 2>&1 || true
echo "Installed to $dest"
echo "Start it from your application menu (Forza Horizon 1: ReImagined) or run $dest/forza-launcher"
echo "If the window does not open on X11, install your distribution's libxcb-cursor package."
