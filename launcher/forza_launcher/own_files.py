"""Removing the launcher's own files and folders in a data folder (a copy cut short, a leftover) when they may
hold hard links to the player's files.

On NTFS the hard links of a file share its attributes: clearing the read-only flag of our link (which is what
shutil.rmtree's usual Windows fix does) would clear it on the player's original too. So a file that cannot be
unlinked is first deleted with POSIX semantics that ignore the read-only flag (Windows 10 1809 and later), which
changes nothing of the file's other links; only a file with no other link is ever made writable."""
import os
import shutil
import sys

from . import paths

IS_WIN = os.name == "nt"     # the running system (tests that play another system do not change it)


def _is_link(p) -> bool:
    isjunction = getattr(os.path, "isjunction", None)   # Python 3.12
    return os.path.islink(p) or bool(isjunction and isjunction(p))


def delete_keeping_attributes(path) -> bool:
    """Windows: deletes the file `path` even when it is read-only, without clearing its read-only flag (a delete
    with POSIX semantics that ignores the flag, Windows 10 1809 and later). A hard link to the player's file
    shares its attributes, so clearing the flag to delete the link would change the player's file. False when that
    is not possible here (elsewhere, on an older Windows, or a file system without it)."""
    if not IS_WIN:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = ctypes.c_void_p
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        k32.SetFileInformationByHandle.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetFileInformationByHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.CreateFileW(str(paths.long_path(path)), 0x00010000,        # DELETE
                            0x1 | 0x2 | 0x4, None, 3,                       # share all, OPEN_EXISTING
                            0x00200000 | 0x02000000, None)                  # OPEN_REPARSE_POINT, BACKUP_SEMANTICS
        if not h or h == ctypes.c_void_p(-1).value:
            return False
        try:
            # FileDispositionInfoEx (21): DELETE | POSIX_SEMANTICS | IGNORE_READONLY_ATTRIBUTE
            flags = wintypes.DWORD(0x1 | 0x2 | 0x10)
            return bool(k32.SetFileInformationByHandle(h, 21, ctypes.byref(flags), ctypes.sizeof(flags)))
        finally:
            k32.CloseHandle(h)
    except (OSError, AttributeError):
        return False


def _on_remove_error(delete, func, name, *_exc):
    """shutil.rmtree's error handler for remove_own. A file that cannot be unlinked is deleted by `delete`
    (delete_keeping_attributes) when it can be. Else, on Windows, the file is made writable and removed only when
    it has no other hard link (its flag is the player's file's too otherwise: it stays, and remove_own says so);
    elsewhere a read-only file never blocks an unlink, so its folder (ours) is allowed again instead."""
    if func in (os.unlink, os.remove):
        if delete(name):
            return
        if IS_WIN:
            try:
                if os.lstat(name).st_nlink != 1:
                    return
            except OSError:
                return
            target = name
        else:
            target = os.path.dirname(name)
    else:
        target = name
    try:
        os.chmod(target, 0o700)
        func(name)
    except OSError:
        pass


def remove_own(path, delete=None) -> bool:
    """Removes our own folder or file `path`. A link or junction is unlinked, never followed. Files in it may be
    hard links to the player's files: they are only unlinked, the player's files keep their contents and attributes
    (see _on_remove_error). True when `path` is gone afterwards."""
    p = str(path)
    if not os.path.lexists(p):
        return True
    handler = lambda *a: _on_remove_error(delete or delete_keeping_attributes, *a)   # noqa: E731
    if _is_link(p):
        try:
            os.unlink(p)
        except OSError:
            try:
                os.rmdir(p)        # a junction, or a Windows link to a folder
            except OSError:
                pass
    elif not os.path.isdir(p):
        try:
            os.unlink(p)
        except OSError as e:
            handler(os.unlink, p, e)
    elif sys.version_info >= (3, 12):
        shutil.rmtree(p, onexc=handler)
    else:
        shutil.rmtree(p, onerror=handler)
    return not os.path.lexists(p)
