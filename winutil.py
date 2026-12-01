"""Windows integration: recycle bin, Explorer reveal, process probe, Steam lookup."""
from __future__ import annotations

import ctypes
import os
import subprocess
import time
import winreg
from ctypes import wintypes

_NO_WINDOW = 0x08000000
_GAME_EXE = "left4dead2.exe"
_process_cache: tuple[float, bool] = (0.0, False)


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


_FO_DELETE = 3
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400


def send_to_recycle_bin(paths: list[str]) -> None:
    """Move files to the Recycle Bin (undoable).  Raises OSError on failure."""
    existing = [os.path.abspath(p) for p in paths if os.path.exists(p)]
    if not existing:
        return
    from_c = "\0".join(existing) + "\0\0"
    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = _FO_DELETE
    op.pFrom = from_c
    op.pTo = None
    op.fFlags = _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res != 0 or op.fAnyOperationsAborted:
        raise OSError(f"回收站操作失败 (code={res})")


def reveal_in_explorer(path: str) -> None:
    """Open Explorer with the given file selected."""
    subprocess.Popen(["explorer", f"/select,{os.path.abspath(path)}"],
                     creationflags=_NO_WINDOW)


def open_folder(path: str) -> None:
    os.startfile(os.path.abspath(path))  # noqa: S606 - local shell open


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def game_pid() -> int | None:
    """PID of left4dead2.exe, or None when it is not running."""
    try:
        kernel32 = ctypes.windll.kernel32
        snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == -1:
            return None
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        try:
            if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
                while True:
                    if entry.szExeFile.lower() == _GAME_EXE:
                        return int(entry.th32ProcessID)
                    if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                        break
        finally:
            kernel32.CloseHandle(snap)
    except Exception:  # noqa: BLE001 - process probe must never break the app
        return None
    return None


def is_game_running(max_age: float = 10.0) -> bool:
    """True when left4dead2.exe is currently running (cached briefly)."""
    global _process_cache
    now = time.time()
    if now - _process_cache[0] < max_age:
        return _process_cache[1]
    running = game_pid() is not None
    _process_cache = (now, running)
    return running


def _main_window(pid: int) -> int:
    """First visible, titled top-level window owned by `pid`."""
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.GetWindowTextLengthW(hwnd):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(callback, 0)
    return found[0] if found else 0


def close_game(timeout: float = 20.0) -> bool:
    """Ask the game to quit with WM_CLOSE (never force-kill) and wait."""
    pid = game_pid()
    if pid is None:
        return True
    hwnd = _main_window(pid)
    if not hwnd:
        return False
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    deadline = time.time() + timeout
    while time.time() < deadline:
        if game_pid() is None:
            return True
        time.sleep(0.3)
    return game_pid() is None


def launch_game() -> None:
    """Start L4D2 through the Steam URL handler."""
    os.startfile("steam://rungameid/550")  # noqa: S606 - Steam protocol handler


_OFN_ALLOWMULTISELECT = 0x00000200
_OFN_EXPLORER = 0x00080000
_OFN_FILEMUSTEXIST = 0x00001000
_OFN_PATHMUSTEXIST = 0x00000800
_OFN_NOCHANGEDIR = 0x00000008
_OFN_HIDEREADONLY = 0x00000004


class _OPENFILENAMEW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wintypes.DWORD),
        ("hwndOwner", wintypes.HWND),
        ("hInstance", wintypes.HINSTANCE),
        ("lpstrFilter", wintypes.LPCWSTR),
        ("lpstrCustomFilter", wintypes.LPWSTR),
        ("nMaxCustFilter", wintypes.DWORD),
        ("nFilterIndex", wintypes.DWORD),
        ("lpstrFile", ctypes.POINTER(ctypes.c_wchar)),
        ("nMaxFile", wintypes.DWORD),
        ("lpstrFileTitle", wintypes.LPWSTR),
        ("nMaxFileTitle", wintypes.DWORD),
        ("lpstrInitialDir", wintypes.LPCWSTR),
        ("lpstrTitle", wintypes.LPCWSTR),
        ("Flags", wintypes.DWORD),
        ("nFileOffset", wintypes.WORD),
        ("nFileExtension", wintypes.WORD),
        ("lpstrDefExt", wintypes.LPCWSTR),
        ("lCustData", ctypes.c_void_p),
        ("lpfnHook", ctypes.c_void_p),
        ("lpTemplateName", wintypes.LPCWSTR),
        ("pvReserved", ctypes.c_void_p),
        ("dwReserved", wintypes.DWORD),
        ("FlagsEx", wintypes.DWORD),
    ]


def pick_files(title: str = "选择要导入的模组文件") -> list[str]:
    """Show the native multi-select file dialog and return absolute paths.

    The dialog is owned by our console window (when the app was started from
    the .bat) so it appears above the browser.  A foreground window belonging
    to another process cannot be used as an owner: `GetOpenFileNameW` then
    fails with CDERR_DIALOGFAILURE, so a cross-process owner is never passed.
    """
    filters = "模组文件 (*.vpk;*.zip;*.7z)\0*.vpk;*.zip;*.7z\0所有文件 (*.*)\0*.*\0\0"
    try:
        owner = ctypes.windll.kernel32.GetConsoleWindow() or 0
    except Exception:  # noqa: BLE001
        owner = 0
    if owner:
        try:
            ctypes.windll.user32.SetForegroundWindow(owner)
        except Exception:  # noqa: BLE001
            pass

    last_error = 0
    for attempt_owner in ([owner, 0] if owner else [0]):
        buffer = ctypes.create_unicode_buffer(32768)
        ofn = _OPENFILENAMEW()
        ofn.lStructSize = ctypes.sizeof(_OPENFILENAMEW)
        ofn.hwndOwner = attempt_owner
        ofn.lpstrFilter = filters
        ofn.lpstrFile = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_wchar))
        ofn.nMaxFile = len(buffer)
        ofn.lpstrTitle = title
        ofn.Flags = (_OFN_ALLOWMULTISELECT | _OFN_EXPLORER | _OFN_FILEMUSTEXIST
                     | _OFN_PATHMUSTEXIST | _OFN_NOCHANGEDIR | _OFN_HIDEREADONLY)
        if ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
            raw = buffer[:]
            parts = [part for part in raw.split("\x00") if part]
            if not parts:
                return []
            if len(parts) == 1:
                return [parts[0]]
            folder = parts[0]
            return [os.path.join(folder, name) for name in parts[1:]]

        last_error = ctypes.windll.comdlg32.CommDlgExtendedError()
        if last_error != 0xFFFF:  # 0xFFFF = dialog could not be created
            return []             # otherwise the user simply cancelled
    raise OSError(f"文件选择框打开失败 (0x{last_error:04X})，可改用「粘贴路径」")


_STEAM_GUESS_FOLDERS = (
    r"C:\Program Files (x86)\Steam",
    r"C:\Program Files\Steam",
    r"D:\Steam",
    r"D:\SteamLibrary",
    r"E:\Steam",
    r"E:\SteamLibrary",
)

# (hive, key, value name, the value is already a folder)
_REGISTRY_STEAM = (
    (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath", True),
    (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe", False),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath", True),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath", True),
)

_DRIVE_FOLDERS = (
    "Steam",
    "SteamLibrary",
    os.path.join("Games", "SteamLibrary"),
    os.path.join("Program Files (x86)", "Steam"),
    os.path.join("Program Files", "Steam"),
)


def _drive_roots() -> list[str]:
    """Existing drive roots as `X:\\` (one stat per letter)."""
    return [f"{letter}:\\" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            if os.path.isdir(f"{letter}:\\")]


def _dedupe(paths) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for path in paths:
        key = os.path.normcase(os.path.normpath(path))
        if key in seen:
            continue
        seen.add(key)
        out.append(os.path.normpath(path))
    return out


def _registry_steam_roots() -> list[str]:
    roots: list[str] = []
    for hive, key_name, value_name, is_folder in _REGISTRY_STEAM:
        try:
            with winreg.OpenKey(hive, key_name) as key:
                value = str(winreg.QueryValueEx(key, value_name)[0] or "")
        except OSError:
            continue
        if not value.strip():
            continue
        path = os.path.normpath(os.path.expandvars(value.strip()))
        if not is_folder and path.lower().endswith(".exe"):
            path = os.path.dirname(path)
        if os.path.isdir(path):
            roots.append(path)
    return roots


def _library_roots_from_vdf(root: str) -> list[str]:
    """Extra libraries listed in `steamapps\\libraryfolders.vdf`."""
    vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
    if not os.path.isfile(vdf):
        return []
    try:
        with open(vdf, "r", encoding="utf-8", errors="replace") as fp:
            text = fp.read()
    except OSError:
        return []
    out: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.lower().startswith('"path"'):
            continue
        parts = stripped.split('"')
        if len(parts) >= 4 and parts[3].strip():
            out.append(parts[3].replace("\\\\", "\\"))
    return out


def _steam_roots() -> list[str]:
    """Every folder that might contain `steamapps`, best guesses first."""
    candidates: list[str] = _registry_steam_roots()
    candidates.extend(_STEAM_GUESS_FOLDERS)
    for drive in _drive_roots():
        for folder in _DRIVE_FOLDERS:
            candidates.append(os.path.join(drive, folder))
    candidates = [path for path in candidates if os.path.isdir(path)]
    for root in list(candidates):  # each library may list further libraries
        candidates.extend(_library_roots_from_vdf(root))
    return _dedupe(candidates)


_GAME_REL = ("steamapps", "common", "Left 4 Dead 2", "left4dead2", "addons")
_GAME_GUESSES = (
    ("Left 4 Dead 2",),
    ("Games", "Left 4 Dead 2"),
    ("Games", "Steam", "steamapps", "common", "Left 4 Dead 2"),
)


class _BROWSEINFOW(ctypes.Structure):
    _fields_ = [
        ("hwndOwner", wintypes.HWND),
        ("pidlRoot", ctypes.c_void_p),
        ("pszDisplayName", ctypes.POINTER(ctypes.c_wchar)),
        ("lpszTitle", wintypes.LPCWSTR),
        ("ulFlags", wintypes.UINT),
        ("lpfn", ctypes.c_void_p),
        ("lParam", wintypes.LPARAM),
        ("iImage", ctypes.c_int),
    ]


_BIF_RETURNONLYFSDIRS = 0x0001
_BIF_EDITBOX = 0x0010
_BIF_NEWDIALOGSTYLE = 0x0040


def pick_folder(title: str = "选择要导入的模组文件夹") -> str:
    """Native folder picker (SHBrowseForFolder with the modern UI)."""
    ole32 = ctypes.windll.ole32
    hr = ole32.CoInitialize(None)
    try:
        display = ctypes.create_unicode_buffer(1024)
        info = _BROWSEINFOW()
        info.hwndOwner = ctypes.windll.kernel32.GetConsoleWindow() or 0
        info.pszDisplayName = ctypes.cast(display, ctypes.POINTER(ctypes.c_wchar))
        info.lpszTitle = title
        info.ulFlags = _BIF_RETURNONLYFSDIRS | _BIF_EDITBOX | _BIF_NEWDIALOGSTYLE
        shell32 = ctypes.windll.shell32
        shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
        shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
        pidl = shell32.SHBrowseForFolderW(ctypes.byref(info))
        if not pidl:
            return ""
        path_buffer = ctypes.create_unicode_buffer(1024)
        ok = shell32.SHGetPathFromIDListW(pidl, path_buffer)
        ole32.CoTaskMemFree(ctypes.c_void_p(pidl))
        return path_buffer.value if ok else ""
    finally:
        if hr in (0, 1):
            ole32.CoUninitialize()


def find_l4d2_addons() -> str | None:
    """Best-effort lookup of `left4dead2/addons` on this machine.

    Order: Steam registry values (HKCU SteamPath/SteamExe, HKLM InstallPath),
    the usual Steam folders, every drive letter, the libraries listed in each
    `libraryfolders.vdf`; last resort, a game copied outside any library.
    """
    for base in _steam_roots():
        addons = os.path.join(base, *_GAME_REL)
        if os.path.isdir(addons):
            return addons
    for drive in _drive_roots():
        for parts in _GAME_GUESSES:
            addons = os.path.join(drive, *parts, "left4dead2", "addons")
            if os.path.isdir(addons):
                return addons
    return None
