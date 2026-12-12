# Sourced by install.sh and uninstall.sh. Bind the receipt to this location, the
# exact file set (including hidden files) and file contents. Never follow symlinks.
receipt=.forza-reimagined-install
menu_copy=.forza-reimagined.desktop
write_receipt() (
    cd -P -- "$1"
    find . -mindepth 1 -printf '%y %P\0' > "$work/files"
    find . -type f ! -path "./$receipt" -exec sha256sum -z -- {} + >> "$work/files"
    printf '%s\0' "$dest"
    LC_ALL=C sort -z "$work/files"
)

verify_app() {
    [ -d "$1" ] && [ ! -L "$1" ] && [ -f "$1/$receipt" ] && [ ! -L "$1/$receipt" ] &&
        [ -f "$1/forza-launcher" ] && [ -f "$1/$menu_copy" ] && [ ! -L "$1/$menu_copy" ] ||
        die "No installation receipt for $dest. Keep the folder and install into an empty one."
    write_receipt "$1" > "$work/check"
    cmp -s "$work/check" "$1/$receipt" || die "The installation changed. Leaving $dest in place."
}
