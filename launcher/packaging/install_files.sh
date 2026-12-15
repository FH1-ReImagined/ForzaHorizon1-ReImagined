# Sourced by install.sh and uninstall.sh. Bind the receipt to this location, the
# exact file set (including hidden files) and file contents. Never follow symlinks.
receipt=.forza-reimagined-install
menu_copy=.forza-reimagined.desktop
write_receipt() (
    cd -P -- "$1"
    find . -printf '%y %m %P\0' -type l -fprintf "$work/links" '%p\0' > "$work/files"
    find . -type f ! -path "./$receipt" -exec sha256sum -z -- {} + >> "$work/files"
    # Keep each target paired with its link by path order. Both can contain
    # spaces and newlines, so use NUL separators all the way through.
    LC_ALL=C sort -z "$work/links" > "$work/sorted-links"
    printf '%s\0' "$dest"
    LC_ALL=C sort -z "$work/files"
    printf '\0'
    xargs -0 -r readlink -z -- < "$work/sorted-links"
)

check_removable() {
    # Mode bits alone cannot tell whether this user can remove the contents.
    blocked=$(find "$1" -type d \( ! -readable -o ! -writable -o ! -executable \) -printf x -quit)
    [ -z "$blocked" ] || die "Cannot remove files from every folder in $dest. Check permissions."
}

verify_app() {
    [ -d "$1" ] && [ ! -L "$1" ] && [ -f "$1/$receipt" ] && [ ! -L "$1/$receipt" ] &&
        [ -f "$1/forza-launcher" ] && [ -f "$1/$menu_copy" ] && [ ! -L "$1/$menu_copy" ] ||
        die "No installation receipt for $dest. Keep the folder and install into an empty one."
    check_removable "$1"
    write_receipt "$1" > "$work/check"
    cmp -s "$work/check" "$1/$receipt" || die "The installation changed. Leaving $dest in place."
}
