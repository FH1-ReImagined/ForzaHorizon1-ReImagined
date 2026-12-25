#!/bin/sh
# Run the installed copy of uninstall.sh. Never guess a default installation.
# Close this script before moving its directory, including on a Windows-mounted drive.
exec /bin/sh -seu -- "$0" "$@" <<'REMOVE'
die() { printf '%s\n' "uninstall.sh: $*" >&2; exit 1; }
[ "$#" -eq 1 ] || die "Run uninstall.sh inside the installation you want to remove, without arguments."
[ "$(realpath -ms -- "$1")" = "$(realpath -e -- "$1")" ] || die "Run the installed script directly."
dest=$(CDPATH= cd -P -- "$(dirname -- "$1")" && pwd -P)
[ -f "$dest/.forza-reimagined-install" ] || die "No receipt in $dest. Run the installed uninstaller."
. "$dest/install_files.sh"
data=$(realpath -m -- "${XDG_DATA_HOME:-$HOME/.local/share}")
desktop="$data/applications/forza-reimagined.desktop"

cd -P -- "$dest/.."
work=$(mktemp -d "$PWD/.forza-uninstall-XXXXXXXX")
cleanup() {
    if [ -e "$work/app" ] || [ -L "$work/app" ]; then
        mv -T -- "$work/app" "$dest" || return 1
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

verify_app "$dest"
mv -T -- "$dest" "$work/app"
verify_app "$work/app"   # check the exact tree we are about to remove
# Until the desktop operation succeeds, cleanup can restore the intact app.
# Once removal starts, never put partially deleted files back at the live path.
trap '' HUP INT TERM
if [ -f "$desktop" ] && [ ! -L "$desktop" ] && cmp -s "$desktop" "$work/app/$menu_copy"; then
    rm -f -- "$desktop"
fi
trap - EXIT HUP INT TERM
rm -rf -- "$work" || die "Launcher removed from $dest. Could not finish cleaning up $work."
echo "Launcher removed from $dest. Game data is kept."
# These siblings may belong to another installation in the same parent directory.
for leftover in "$PWD"/.forza-update-*/previous "$PWD/.forza-updater.lock"; do
    if [ -e "$leftover" ] || [ -L "$leftover" ]; then printf 'Left in place: %s\n' "$leftover"; fi
done
REMOVE
