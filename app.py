"""L4D2 模组管理器 — a local web UI for the Left 4 Dead 2 addons folder.

Run:  python app.py            (opens http://127.0.0.1:8765)
      python app.py --no-browser
"""
from __future__ import annotations

import argparse
import ctypes
import http.client
import json
import mimetypes
import os
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import importer
import winutil
from addonlist import AddonListError
from scanner import KIND_LABEL, Library

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATA_DIR = os.path.join(BASE_DIR, "data")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DEFAULT_PORT = 8765
MAX_BODY = 1 << 20

_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


# ---------------------------------------------------------------------------
# configuration and app state
# ---------------------------------------------------------------------------
def load_config() -> dict:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fp:
            cfg = json.load(fp)
            return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as fp:
            json.dump(cfg, fp, ensure_ascii=False, indent=2)
    except OSError:
        pass


class App:
    """Owns the library and serialises every mutating operation."""

    def __init__(self, addons_dir: str) -> None:
        self.library = Library(addons_dir, DATA_DIR)
        self._op_lock = threading.Lock()
        self._state = self.library.scan(force=True)

    # -- reads -----------------------------------------------------------
    def state(self, force: bool = False) -> dict:
        with self._op_lock:
            if force:
                self._state = self.library.scan(force=True)
            else:
                self._state = self.library.scan(force=False)
            data = dict(self._state)
        data["game_running"] = winutil.is_game_running()
        data["kind_labels"] = KIND_LABEL
        data["version"] = "1.0"
        return data

    def addon_detail(self, addon_id: str) -> dict:
        with self._op_lock:
            state = self._state
            addon = next((a for a in state["addons"] if a["id"] == addon_id), None)
            if addon is None:
                raise KeyError("模组不存在")
            rec = self.library._cache.get(addon_id, {})
            by_id = {a["id"]: a for a in state["addons"]}
            related = []
            for pair in state["conflicts"]:
                if pair["a"] == addon_id:
                    other = pair["b"]
                elif pair["b"] == addon_id:
                    other = pair["a"]
                else:
                    continue
                related.append({
                    "id": other,
                    "name": by_id[other]["name"] if other in by_id else other,
                    "n": pair["n"],
                    "ratio": pair["ratio"],
                    "samples": pair["samples"],
                })
            related.sort(key=lambda r: -r["n"])
            groups: dict[str, int] = {}
            for path in rec.get("paths", []):
                top = path.split("/", 1)[0] if "/" in path else "(根目录)"
                groups[top] = groups.get(top, 0) + 1
        detail = dict(addon)
        detail["groups"] = sorted(
            ({"name": k, "count": v} for k, v in groups.items()),
            key=lambda g: -g["count"])
        detail["conflict_list"] = related[:80]
        detail["sample_paths"] = sorted(rec.get("paths", []))[:300]
        detail["workshop_url"] = (
            f"https://steamcommunity.com/sharedfiles/filedetails/?id={addon['workshop_id']}"
            if addon.get("workshop_id") else None)
        return detail

    # -- writes ----------------------------------------------------------
    def toggle(self, ids: list[str], enabled: bool) -> dict:
        if not ids:
            raise ValueError("未选择模组")
        with self._op_lock:
            addonlist = self.library.load_addonlist()
            changed = addonlist.set_many(ids, enabled)
            if changed:
                addonlist.save(self.library.backup_dir)
            self._state = self.library.scan(force=False)
        return {"changed": changed,
                "message": f"已{'启用' if enabled else '禁用'} {changed} 个模组",
                "game_running": winutil.is_game_running()}

    def restart_game(self) -> dict:
        """Quit a running game gracefully and relaunch it through Steam.

        `addonlist.txt` is snapshotted first: if the game rewrites the file
        while shutting down, our freshly written state is restored so the
        restart actually applies it.
        """
        addonlist_path = os.path.normpath(self.library.addonlist_path())
        snapshot = None
        try:
            with open(addonlist_path, "rb") as fp:
                snapshot = fp.read()
        except OSError:
            snapshot = None

        was_running = winutil.is_game_running(0)
        if was_running and not winutil.close_game():
            raise RuntimeError("游戏没有自动退出（可能停在确认框），请手动关闭后再试")

        restored = False
        if snapshot is not None:
            try:
                with open(addonlist_path, "rb") as fp:
                    current = fp.read()
                if current != snapshot:
                    with open(addonlist_path, "wb") as fp:
                        fp.write(snapshot)
                    restored = True
            except OSError:
                pass
        try:
            winutil.launch_game()
        except OSError as exc:
            raise RuntimeError(f"无法通过 Steam 启动游戏：{exc}") from exc
        return {
            "message": "已重启游戏，加载完成后修改生效" if was_running else "已启动游戏",
            "restored": restored,
        }

    def delete(self, ids: list[str]) -> dict:
        if not ids:
            raise ValueError("未选择模组")
        victims: list[str] = []
        for addon_id in ids:
            path = os.path.join(self.library.root, addon_id.replace("/", os.sep))
            if os.path.isfile(path):
                victims.append(path)
            sidecar = self.library._sidecar_image(path)
            if sidecar and sidecar.lower().endswith((".jpg", ".jpeg", ".png")):
                victims.append(sidecar)
        if not victims:
            raise ValueError("文件不存在")
        if winutil.is_game_running():
            raise RuntimeError("游戏正在运行，无法删除文件，请先退出游戏")
        winutil.send_to_recycle_bin(victims)
        with self._op_lock:
            addonlist = self.library.load_addonlist()
            if addonlist.remove(ids):
                addonlist.save(self.library.backup_dir)
            self._state = self.library.scan(force=False)
        return {"deleted": len(victims), "message": f"已将 {len(victims)} 个文件移入回收站"}

    def rename(self, addon_id: str, new_name: str) -> dict:
        new_name = (new_name or "").strip()
        if not new_name:
            raise ValueError("名称不能为空")
        for bad in '\\/:*?"<>|':
            if bad in new_name:
                raise ValueError(f"名称不能包含 {bad}")
        if not new_name.lower().endswith(".vpk"):
            new_name += ".vpk"
        src = os.path.join(self.library.root, addon_id.replace("/", os.sep))
        if not os.path.isfile(src):
            raise ValueError("文件不存在")
        folder = os.path.dirname(src)
        dst = os.path.join(folder, new_name)
        if os.path.normcase(os.path.abspath(dst)) == os.path.normcase(os.path.abspath(src)):
            raise ValueError("名称没有变化")
        if os.path.exists(dst):
            raise ValueError("同名文件已存在")
        try:
            os.rename(src, dst)
        except OSError as exc:
            raise RuntimeError(f"重命名失败: {exc}") from exc
        new_rel = os.path.relpath(dst, self.library.root).replace("\\", "/")
        try:
            with self._op_lock:
                addonlist = self.library.load_addonlist()
                if addonlist.update_key(addon_id, new_rel):
                    addonlist.save(self.library.backup_dir)
                self._state = self.library.scan(force=False)
        except (AddonListError, OSError):
            os.rename(dst, src)  # roll back so list and disk stay consistent
            raise
        return {"id": new_rel, "message": f"已重命名为 {new_name}"}

    def reveal(self, addon_id: str) -> dict:
        path = os.path.join(self.library.root, addon_id.replace("/", os.sep))
        if not os.path.isfile(path):
            raise ValueError("文件不存在")
        winutil.reveal_in_explorer(path)
        return {"message": "已在资源管理器中打开"}

    def open_root(self) -> dict:
        winutil.open_folder(self.library.root)
        return {"message": "已打开 addons 文件夹"}

    # -- import ----------------------------------------------------------
    def import_pick(self) -> dict:
        paths = winutil.pick_files()
        return {"paths": paths}

    def import_pick_folder(self) -> dict:
        path = winutil.pick_folder()
        return {"path": path}

    def import_inspect(self, paths: list[str]) -> dict:
        engine = importer.Importer(self.library.root)
        engine.library = self.library
        items: list[dict] = []
        for path in paths[:20]:
            try:
                for item in engine.inspect_many(path):
                    if len(items) >= 200:
                        break
                    items.append(item)
            except Exception as exc:  # noqa: BLE001 - report per file
                items.append({
                    "path": path, "name": os.path.basename(path), "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                })
        return {"items": items}

    @staticmethod
    def _apply_target_name(ops: list[dict], name: str,
                           reserved: set[str] | None = None) -> None:
        if not ops:
            return
        first = ops[0]
        parent = os.path.dirname(first["dest"])
        if first["dest"].lower().endswith(".vpk") and not name.lower().endswith(".vpk"):
            name += ".vpk"
        first["dest"] = importer._dedupe_path(
            os.path.join(parent, importer.safe_name(name)), reserved)
        if reserved is not None:
            reserved.add(first["dest"].lower())

    def import_run(self, specs: list[dict], move: bool = False,
                   enable: bool = True) -> dict:
        if not specs:
            raise ValueError("没有要导入的文件")
        engine = importer.Importer(self.library.root)
        engine.library = self.library
        results: list[dict] = []
        written_all: list[str] = []
        with self._op_lock:
            for spec in specs:
                path = str(spec.get("path") or "")
                name = str(spec.get("name") or "").strip()
                try:
                    info = engine.inspect(path)
                    if not info.get("ok"):
                        raise importer.ImportError_(info.get("error") or "无法识别该文件")
                    ops = info["ops"]
                    if name:
                        self._apply_target_name(ops, name, engine._reserved)
                    written = engine.execute(ops, move=move)
                    written_all.extend(written)
                    results.append({
                        "path": path,
                        "name": info.get("name") or os.path.basename(path),
                        "ok": True,
                        "written": [os.path.relpath(p, self.library.root)
                                    if importer._is_under(p, self.library.root) else p
                                    for p in written],
                    })
                except Exception as exc:  # noqa: BLE001 - per item result
                    results.append({"path": path, "name": os.path.basename(path),
                                    "ok": False, "error": str(exc)})
            rels = [os.path.relpath(p, self.library.root).replace("\\", "/")
                    for p in written_all
                    if p.lower().endswith(".vpk") and importer._is_under(p, self.library.root)]
            if rels:
                addonlist = self.library.load_addonlist()
                if addonlist.set_many(rels, bool(enable)):
                    addonlist.save(self.library.backup_dir)
            self._state = self.library.scan(force=False)
        ok = sum(1 for r in results if r["ok"])
        failed = len(results) - ok
        return {
            "results": results,
            "imported": ok,
            "failed": failed,
            "message": f"已导入 {ok} 个模组" + (f"，{failed} 个失败" if failed else ""),
        }


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "L4D2AddonManager/1.0"
    app: App = None  # type: ignore[assignment]

    # -- helpers ---------------------------------------------------------
    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400) -> None:
        self._json({"error": message}, status)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError("请求格式错误") from exc
        return data if isinstance(data, dict) else {}

    def _static(self, name: str) -> None:
        safe = os.path.basename(name)
        path = os.path.join(STATIC_DIR, safe)
        if not os.path.isfile(path):
            self._error("not found", 404)
            return
        ext = os.path.splitext(safe)[1].lower()
        with open(path, "rb") as fp:
            data = fp.read()
        self.send_response(200)
        self.send_header("Content-Type", _MIME.get(ext, mimetypes.guess_type(safe)[0] or "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _thumb(self, query: dict) -> None:
        addon_id = (query.get("id") or [""])[0]
        data = self.app.library.thumbnail(addon_id) if addon_id else None
        if not data:
            self._error("no image", 404)
            return
        ctype = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(data)

    def _guard(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1")

    # -- routing ---------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        if not self._guard():
            self._error("forbidden", 403)
            return
        parsed = urlparse(self.path)
        route = parsed.path
        query = parse_qs(parsed.query)
        try:
            if route == "/api/ping":
                self._json({"ok": True, "app": "l4d2-addon-manager"})
            elif route == "/api/state":
                self._json(self.app.state(force=query.get("fresh", ["0"])[0] == "1"))
            elif route == "/api/addon":
                addon_id = (query.get("id") or [""])[0]
                try:
                    self._json(self.app.addon_detail(addon_id))
                except KeyError as exc:
                    self._error(str(exc), 404)
            elif route == "/api/thumb":
                self._thumb(query)
            elif route in ("/", "/index.html"):
                self._static("index.html")
            elif route in ("/app.js", "/style.css", "/favicon.ico"):
                self._static(route.lstrip("/"))
            else:
                self._error("not found", 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            self._error(f"{type(exc).__name__}: {exc}", 500)

    def do_POST(self) -> None:  # noqa: N802
        if not self._guard():
            self._error("forbidden", 403)
            return
        route = urlparse(self.path).path
        try:
            body = self._body()
        except ValueError as exc:
            self._error(str(exc))
            return
        try:
            if route == "/api/toggle":
                ids = body.get("ids") or []
                self._json(self.app.toggle([str(i) for i in ids], bool(body.get("enabled"))))
            elif route == "/api/delete":
                ids = body.get("ids") or []
                self._json(self.app.delete([str(i) for i in ids]))
            elif route == "/api/rename":
                addon_id = body.get("id") or ""
                self._json(self.app.rename(str(addon_id), str(body.get("name") or "")))
            elif route == "/api/reveal":
                self._json(self.app.reveal(str(body.get("id") or "")))
            elif route == "/api/open-root":
                self._json(self.app.open_root())
            elif route == "/api/rescan":
                self._json(self.app.state(force=True))
            elif route == "/api/import/pick":
                self._json(self.app.import_pick())
            elif route == "/api/import/pick-folder":
                self._json(self.app.import_pick_folder())
            elif route == "/api/game/restart":
                self._json(self.app.restart_game())
            elif route == "/api/import/inspect":
                paths = body.get("paths") or []
                self._json(self.app.import_inspect([str(p) for p in paths]))
            elif route == "/api/import/run":
                items = body.get("items") or []
                self._json(self.app.import_run(
                    [i for i in items if isinstance(i, dict)],
                    bool(body.get("move")),
                    bool(body.get("enable", True)),
                ))
            else:
                self._error("not found", 404)
        except (ValueError, RuntimeError, KeyError, AddonListError,
                importer.ImportError_, OSError) as exc:
            self._error(str(exc))
        except Exception as exc:  # noqa: BLE001
            self._error(f"{type(exc).__name__}: {exc}", 500)

    def log_message(self, fmt: str, *args) -> None:
        if "/api/thumb" in str(args[0] if args else ""):
            return
        sys.stdout.write("  [%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))


def pick_port(start: int, host: str = "127.0.0.1", tries: int = 20) -> tuple[ThreadingHTTPServer, int]:
    """Return a bound server, reusing the running instance when possible.

    Windows permits double-binding a port with SO_REUSEADDR, so probe the
    port with an HTTP ping *before* binding instead of relying on OSError.
    """
    last_error: Exception | None = None
    for offset in range(tries):
        port = start + offset
        if _already_running(port):
            if offset == 0:
                raise SystemExit(f"__ALREADY_RUNNING__{port}")
            continue
        try:
            server = ThreadingHTTPServer((host, port), Handler)
            server.daemon_threads = True
            return server, port
        except OSError as exc:
            last_error = exc
    raise SystemExit(f"无法监听端口 {start}..{start + tries - 1}: {last_error}")


def _already_running(port: int) -> bool:
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.8)
        conn.request("GET", "/api/ping")
        resp = conn.getresponse()
        data = json.loads(resp.read(4096).decode("utf-8", "replace"))
        conn.close()
        return resp.status == 200 and data.get("app") == "l4d2-addon-manager"
    except (OSError, ValueError, http.client.HTTPException):
        return False


def enable_utf8_console(title: str) -> None:
    try:
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
        ctypes.windll.kernel32.SetConsoleTitleW(title)
    except Exception:  # noqa: BLE001
        pass
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# locating the addons folder
# ---------------------------------------------------------------------------
_GAME_TAILS = (
    (),
    ("left4dead2", "addons"),
    ("addons",),
    ("Left 4 Dead 2", "left4dead2", "addons"),
)


def normalize_addons_dir(raw: str | None) -> str | None:
    """Turn whatever the user pasted or dropped into a usable addons folder.

    Accepts the `addons` folder itself, the `left4dead2` folder, the game
    folder, a dropped `.vpk`, `addons\\workshop`, or any folder that directly
    contains `.vpk` files.
    """
    if not raw:
        return None
    text = str(raw).strip().strip('"').strip("'").strip()
    if not text:
        return None
    text = os.path.expandvars(os.path.expanduser(text))
    if os.path.isfile(text):  # a dropped .vpk or addonlist.txt
        text = os.path.dirname(text)
    if not os.path.isdir(text):
        return None
    text = os.path.abspath(text)
    if (os.path.basename(text).lower() == "workshop"
            and os.path.basename(os.path.dirname(text)).lower() == "addons"):
        return os.path.dirname(text)
    for tail in _GAME_TAILS:
        probe = os.path.join(text, *tail)
        if not os.path.isdir(probe):
            continue
        if not tail:
            if os.path.basename(probe).lower() == "addons":
                return probe
            continue
        return probe
    try:  # custom-named folder that holds VPKs directly
        if any(name.lower().endswith(".vpk") for name in os.listdir(text)):
            return text
    except OSError:
        pass
    return None


def locate_addons(cli_path: str | None, cfg: dict) -> str | None:
    """Resolve the addons folder: CLI, config.json, env var, then Steam probe."""
    if cli_path:
        return normalize_addons_dir(cli_path)
    for label, value in (("config.json", cfg.get("addons_dir")),
                         ("环境变量 L4D2_ADDONS_DIR",
                          os.environ.get("L4D2_ADDONS_DIR"))):
        if not value:
            continue
        found = normalize_addons_dir(str(value))
        if found:
            return found
        print(f"  {label} 里的路径已失效，改为自动探测: {value}")
    found = winutil.find_l4d2_addons()
    if found:
        print(f"  自动探测到: {found}")
    return found


def prompt_addons_dir() -> str | None:
    """Ask for the folder in the console when detection found nothing."""
    print()
    print("  没能自动找到 Left 4 Dead 2 的 addons 文件夹。")
    print("  可以把下面这个文件夹直接拖进本窗口再回车：")
    print(r"      ...\steamapps\common\Left 4 Dead 2\left4dead2")
    print("  输入 ? 打开文件夹选择框；直接回车退出。")
    for _ in range(3):
        try:
            reply = input("  路径: ").strip()
        except (EOFError, KeyboardInterrupt, RuntimeError):  # no console / Ctrl+C
            print()
            return None
        if not reply:
            return None
        if reply == "?":
            picked = winutil.pick_folder("选择 left4dead2 或 addons 文件夹")
            if not picked:
                continue
            reply = picked
        found = normalize_addons_dir(reply)
        if found:
            return found
        print("  这个路径里没有 left4dead2\\addons，换一个试试。")
    return None


def check_writable(folder: str) -> str | None:
    """The app keeps config.json and data\\ next to itself; verify it can."""
    try:
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, ".write-test")
        with open(probe, "w", encoding="utf-8") as fp:
            fp.write("ok")
        os.remove(probe)
        return None
    except OSError as exc:
        return str(exc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="L4D2 模组管理器")
    parser.add_argument("--addons", help="addons 文件夹路径")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--test", action="store_true", help="只扫描并打印统计")
    args = parser.parse_args(argv)
    enable_utf8_console("L4D2 模组管理器")

    cfg = load_config()
    if args.addons and not normalize_addons_dir(args.addons):
        print(f"  --addons 指定的路径不可用: {args.addons}")
        print("  需要 addons 文件夹，或包含 left4dead2\\addons 的游戏文件夹。")
        return 2
    root = locate_addons(args.addons, cfg)
    if not root:
        root = prompt_addons_dir()
    if not root:
        print("找不到 addons 文件夹。三种指定方式任选其一：")
        print('  1. python app.py --addons "D:\\...\\left4dead2\\addons"')
        print('  2. 编辑 config.json 写入 {"addons_dir": "D:\\\\...\\\\addons"}')
        print("  3. 直接双击 启动管理器.bat，按提示把文件夹拖进窗口")
        return 2
    root = os.path.abspath(root)

    problem = check_writable(DATA_DIR)
    if problem:
        print(f"  程序目录不可写: {problem}")
        print("  请把整个 l4d2-addon-manager 文件夹解压到桌面或 D 盘等可写位置后重试。")
        return 2

    if cfg.get("addons_dir") != root:
        cfg["addons_dir"] = root
        save_config(cfg)

    print("=" * 62)
    print("  L4D2 模组管理器")
    print(f"  目录: {root}")
    print("=" * 62)
    t0 = time.time()
    app = App(root)
    Handler.app = app
    stats = app.state()["stats"]
    print(f"  已扫描 {stats['total']} 个模组 | 启用 {stats['enabled']} / 禁用 {stats['disabled']}"
          f" | 共 {stats['size'] / 1024 ** 3:.2f} GB | {time.time() - t0:.2f}s")
    if stats["total"] == 0:
        print("  提示：这个目录里没有 .vpk 文件，确认路径是否指到了 addons 文件夹。")

    if args.test:
        state = app.state()
        print(json.dumps({"stats": state["stats"], "conflicts": len(state["conflicts"])},
                         ensure_ascii=False, indent=2))
        return 0

    port = args.port or int(cfg.get("port") or DEFAULT_PORT)
    try:
        server, port = pick_port(port)
    except SystemExit as exc:
        msg = str(exc)
        if msg.startswith("__ALREADY_RUNNING__"):
            port = int(msg.split("__")[2])
            url = f"http://127.0.0.1:{port}/"
            print(f"  管理器已在运行: {url}")
            if not args.no_browser:
                webbrowser.open(url)
            return 0
        print(msg)
        return 1

    if cfg.get("port") != port:
        cfg["port"] = port
        save_config(cfg)
    url = f"http://127.0.0.1:{port}/"
    print(f"  界面地址: {url}")
    print("  关闭此窗口即可停止。\n")
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
