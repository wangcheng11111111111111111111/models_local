"""Local chat server, with an optional Vite dev server for frontend development."""
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Timer

from config import (ALLOWED_HOSTS, BACKEND, DIST, FRONTEND_PORT, HOST, MODEL_PATH, PORT,
                    SERVE_FRONTEND, SESSION_PATH, SYSTEM_PROMPT_PATH,
                    env_flag, load_system_prompt)
from main import generate, load_model
from chat_context import (prepare_context, ContextError, InferenceGate,
                          cancel_chat_refinements, refresh_memory)

gate = InferenceGate()
session_lock = Lock()
prompt_lock = Lock()
FRONTEND_DIR = BACKEND.parent / "frontend"
FRONTEND_START_TIMEOUT = 20
SYSTEM_PROMPT_LIMIT = 256 * 1024
SYSTEM_PROMPT_TOKEN_RESERVE = 4096


class PromptConflictError(RuntimeError):
    def __init__(self, content, revision):
        super().__init__("system prompt was changed")
        self.content = content
        self.revision = revision


def port_open(port):
    try:
        with socket.create_connection(("localhost", port), timeout=0.25):
            return True
    except OSError:
        return False


def npm_command(npm, *args):
    if os.name == "nt":
        return ["cmd", "/d", "/c", npm, *args]
    return [npm, *args]


def stop_frontend(child):
    if child is None or child.poll() is not None:
        return
    if os.name == "nt":
        # npm starts Vite in another process. Kill the whole tree so the port
        # is released when the backend exits.
        try:
            subprocess.run(
                ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"关闭前端进程树失败：{exc}", file=sys.stderr, flush=True)
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
        return
    try:
        os.killpg(child.pid, signal.SIGTERM)
        child.wait(timeout=5)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.wait(timeout=5)


def start_frontend():
    url = f"http://localhost:{FRONTEND_PORT}"
    if port_open(FRONTEND_PORT):
        print(f"前端已在运行：{url}", flush=True)
        return None
    npm = shutil.which("npm")
    if not npm:
        print("未找到 npm，请在 frontend 目录手动运行 npm run dev", flush=True)
        return None
    vite = FRONTEND_DIR / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite.is_file():
        print("前端依赖未安装，正在执行 npm ci…", flush=True)
        try:
            install = subprocess.run(npm_command(npm, "ci"), cwd=str(FRONTEND_DIR))
        except OSError as exc:
            print(f"前端依赖安装失败：{exc}", flush=True)
            return None
        if install.returncode != 0:
            print(f"前端依赖安装失败，退出码 {install.returncode}", flush=True)
            return None
    options = {
        "cwd": str(FRONTEND_DIR),
    }
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    try:
        child = subprocess.Popen(
            npm_command(npm, "run", "dev", "--", "--port", str(FRONTEND_PORT), "--strictPort"),
            **options,
        )
    except OSError as exc:
        print(f"前端启动失败：{exc}", flush=True)
        return None
    print(f"前端启动中：{url}", flush=True)
    deadline = time.monotonic() + FRONTEND_START_TIMEOUT
    while time.monotonic() < deadline:
        if port_open(FRONTEND_PORT):
            print(f"前端已就绪：{url}", flush=True)
            return child
        code = child.poll()
        if code is not None:
            print(f"前端启动失败，退出码 {code}；请在 frontend 目录检查 npm run dev", flush=True)
            return None
        time.sleep(0.2)
    print("前端启动超时；请在 frontend 目录检查 npm run dev", flush=True)
    stop_frontend(child)
    return None


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        # Windows may otherwise allow two model processes on the same port.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def valid_chat(chat):
    return (isinstance(chat, dict) and isinstance(chat.get("id"), str)
            and 0 < len(chat["id"]) <= 128
            and isinstance(chat.get("messages"), list) and bool(chat["messages"])
            and all(isinstance(m, dict) and m.get("role") in ("user", "assistant")
                    and isinstance(m.get("content"), str) for m in chat["messages"]))


def memory_history(chat):
    return [{"role": message["role"], "content": message["content"]}
            for message in chat["messages"] if message.get("content")]


def write_sessions(chats):
    temp = SESSION_PATH.with_name(SESSION_PATH.name + ".tmp")
    with temp.open("w", encoding="utf-8") as f:
        json.dump(chats, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(SESSION_PATH)


def prompt_revision(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def get_system_prompt_state():
    with prompt_lock:
        content = load_system_prompt(SYSTEM_PROMPT_PATH)
        return content, prompt_revision(content)


def get_system_prompt():
    content, _ = get_system_prompt_state()
    return content


def save_system_prompt(content, expected_revision=None):
    text = content.strip()
    with prompt_lock:
        current = load_system_prompt(SYSTEM_PROMPT_PATH)
        current_revision = prompt_revision(current)
        if (expected_revision is not None
                and expected_revision != current_revision):
            raise PromptConflictError(current, current_revision)
        SYSTEM_PROMPT_PATH.parent.mkdir(parents=True, exist_ok=True)
        temp = SYSTEM_PROMPT_PATH.with_name(SYSTEM_PROMPT_PATH.name + ".tmp")
        with temp.open("w", encoding="utf-8", newline="\n") as file:
            file.write(text + ("\n" if text else ""))
            file.flush()
            os.fsync(file.fileno())
        temp.replace(SYSTEM_PROMPT_PATH)
    return text, prompt_revision(text)


def memory_rank(memory):
    if not isinstance(memory, dict) or type(memory.get("count")) is not int:
        return -1, 0
    pending_counts = []
    for field in ("cards", "checkpoint_cards"):
        cards = memory.get(field)
        if isinstance(cards, list):
            pending_counts.append(sum(
                bool(card.get("pending")) for card in cards
                if isinstance(card, dict)
            ))
    pending = min(pending_counts) if pending_counts else 0
    revision = memory.get("revision", 0)
    if type(revision) is not int:
        revision = 0
    finalized = memory.get("finalized")
    if type(finalized) is not bool:
        cards = memory.get("cards")
        finalized = (
            isinstance(cards, list)
            and not any(card.get("pending") for card in cards
                        if isinstance(card, dict))
            and "checkpoint_cards" not in memory
        )
    return memory["count"], int(finalized), -pending, revision


def sessions(action="read", data=None):
    with session_lock:
        SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
        chats = json.loads(SESSION_PATH.read_text("utf-8-sig")) if SESSION_PATH.exists() else []
        if not isinstance(chats, list) or not all(map(valid_chat, chats)):
            raise ValueError(f"Invalid session data in {SESSION_PATH}")
        if action == "import":
            ids = {c["id"] for c in chats}
            for chat in data:
                if chat["id"] not in ids:
                    chats.append(chat)
                    ids.add(chat["id"])
        elif action in ("save", "delete"):
            previous = next((chat for chat in chats if chat["id"] == data["id"]), None)
            chats = [c for c in chats if c["id"] != data["id"]]
            if action == "save":
                history = memory_history(data)
                candidate = refresh_memory(history, data.get("memory"), data["id"])
                if previous is not None:
                    prior = refresh_memory(
                        history, previous.get("memory"), data["id"]
                    )
                    if memory_rank(prior) > memory_rank(candidate):
                        candidate = prior
                data["memory"] = candidate
                chats.insert(0, data)
        if action != "read" or not SESSION_PATH.exists():
            write_sessions(chats)
        result = chats
    if action == "delete":
        cancel_chat_refinements(data["id"])
    return result


def persist_refined_memory(chat_id, memory):
    with session_lock:
        if not SESSION_PATH.exists():
            return
        chats = json.loads(SESSION_PATH.read_text("utf-8-sig"))
        if not isinstance(chats, list) or not all(map(valid_chat, chats)):
            return
        target = next((chat for chat in chats if chat["id"] == chat_id), None)
        if target is None:
            return
        history = memory_history(target)
        refreshed = refresh_memory(history, memory, chat_id)
        if refreshed.get("version") != 2:
            return
        prior = refresh_memory(history, target.get("memory"), chat_id)
        if memory_rank(prior) > memory_rank(refreshed):
            return
        target["memory"] = refreshed
        write_sessions(chats)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args):
        super().__init__(*args, directory=str(DIST))

    def list_directory(self, path):
        self.send_error(404)

    def event(self, **data):
        self.wfile.write((json.dumps(data, ensure_ascii=False) + "\n").encode())
        self.wfile.flush()

    def log_message(self, fmt, *args):
        # HTTP 访问记录走 stdout，避免普通 4xx 被终端标成错误。
        sys.stdout.write("%s - - [%s] %s\n"
                         % (self.address_string(), self.log_date_time_string(), fmt % args))
        sys.stdout.flush()

    def log_error(self, fmt, *args):
        # send_error 会通过 log_error 记录 4xx；这些属于正常访问结果。
        if fmt == "code %d, message %s" and args and isinstance(args[0], int) and args[0] < 500:
            return
        sys.stderr.write("%s - - [%s] %s\n"
                         % (self.address_string(), self.log_date_time_string(), fmt % args))
        sys.stderr.flush()

    def do_GET(self):
        if not SERVE_FRONTEND and not self.path.startswith("/api/"):
            if self.path == "/":
                if not port_open(FRONTEND_PORT):
                    return self.send_error(
                        503, "Frontend unavailable",
                        "前端开发服务器未运行，请查看后端终端输出并手动执行 npm run dev。")
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{FRONTEND_PORT}")
                self.end_headers()
                return
            return self.send_error(404, "Frontend disabled",
                                   "SERVE_FRONTEND 已关闭，请打开前端开发服务器地址。")
        if self.path == "/api/sessions":
            return self.handle_sessions()
        if self.path == "/api/system-prompt":
            return self.handle_system_prompt()
        if self.path != "/api/model":
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.event(name=MODEL_PATH.stem, context=self.server.model.n_ctx(),
                   session=SESSION_PATH.relative_to(BACKEND.parent).as_posix()
                   if SESSION_PATH.is_relative_to(BACKEND.parent) else SESSION_PATH.name)

    def handle_system_prompt(self):
        if self.headers.get("Host") not in ALLOWED_HOSTS:
            return self.send_error(403)
        try:
            content, revision = get_system_prompt_state()
        except OSError as exc:
            self.log_error("System prompt: %s", exc)
            return self.send_error(500)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.event(content=content, revision=revision)

    def send_json(self, status, **payload):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.event(**payload)

    def handle_sessions(self, action="read", data=None):
        if self.headers.get("Host") not in ALLOWED_HOSTS:
            return self.send_error(403)
        try:
            chats = sessions(action, data)
        except (OSError, ValueError) as exc:
            self.log_error("Session storage: %s", exc)
            return self.send_error(500)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.event(chats=chats if action in ("read", "import") else None)

    def do_POST(self):
        if self.path not in ("/api/chat", "/api/sessions", "/api/system-prompt"):
            return self.send_error(404)
        if self.headers.get_content_type() != "application/json" or self.headers.get("Host") not in ALLOWED_HOSTS:
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            request_limit = (SYSTEM_PROMPT_LIMIT + 4096
                             if self.path == "/api/system-prompt"
                             else 32 * 1024 * 1024)
            if self.path == "/api/system-prompt":
                # JSON escaping can expand quotes, newlines and control
                # characters. Leave twice the content budget plus overhead.
                request_limit = SYSTEM_PROMPT_LIMIT * 2 + 8192
            if not 0 < size <= request_limit:
                if self.path == "/api/system-prompt":
                    return self.send_json(
                        413, error="系统提示词请求体过大，无法解析。"
                    )
                return self.send_error(413)
            data = json.loads(self.rfile.read(size))
            if self.path == "/api/system-prompt":
                content = data["content"]
                if not isinstance(content, str):
                    raise ValueError
                expected_revision = data.get("revision")
                if (expected_revision is not None
                        and not isinstance(expected_revision, str)):
                    raise ValueError
                normalized = content.strip()
                if len(normalized.encode("utf-8")) > SYSTEM_PROMPT_LIMIT:
                    return self.send_json(
                        413, error="系统提示词超过 256 KB 文件大小限制。"
                    )
                model = getattr(self.server, "model", None)
                if model is not None:
                    if not gate.acquire_foreground():
                        return self.send_json(
                            409, code="model_busy",
                            error="模型正在生成，请稍后再保存。",
                        )
                    try:
                        tokens = len(model.tokenize(
                            normalized.encode("utf-8"), add_bos=False
                        ))
                    except Exception as exc:
                        self.log_error("System prompt tokenizer: %s", exc)
                        return self.send_json(500, error="无法校验系统提示词长度。")
                    finally:
                        gate.release_foreground()
                    max_tokens = max(
                        0, model.n_ctx() - 32 - SYSTEM_PROMPT_TOKEN_RESERVE
                    )
                    if tokens > max_tokens:
                        return self.send_json(
                            413,
                            error=(f"系统提示词约 {tokens} tokens，最多允许 "
                                   f"{max_tokens} tokens；请至少预留 "
                                   f"{SYSTEM_PROMPT_TOKEN_RESERVE} tokens "
                                   "给用户消息和模型回复。"),
                        )
                try:
                    saved, revision = save_system_prompt(
                        normalized, expected_revision
                    )
                except PromptConflictError as exc:
                    return self.send_json(
                        409,
                        code="prompt_conflict",
                        error=("提示词文件已被其他页面或外部编辑器修改，"
                               "请重新加载后再保存。"),
                        content=exc.content,
                        revision=exc.revision,
                    )
                return self.send_json(
                    200, content=saved, revision=revision
                )
            if self.path == "/api/sessions":
                action = data["action"]
                payload = data["data"]
                if action == "import" and isinstance(payload, list) and all(map(valid_chat, payload)):
                    return self.handle_sessions(action, payload)
                if action == "save" and valid_chat(payload):
                    return self.handle_sessions(action, payload)
                if action == "delete" and isinstance(payload["id"], str):
                    return self.handle_sessions(action, payload)
                return self.send_error(400)
            history = data["messages"]
            chat_id = data.get("id")
            if chat_id is not None and not (isinstance(chat_id, str) and
                                            0 < len(chat_id) <= 128):
                raise ValueError
            temperature = float(data.get("temperature", 0.7))
            limit = int(data.get("limit", 2048))
            if not (0 <= temperature <= 2 and 1 <= limit <= 4096 and
                    isinstance(history, list) and history and history[-1]["role"] == "user"):
                raise ValueError
            messages = [{"role": "system", "content": get_system_prompt()}]
            for item in history:
                if item["role"] not in ("user", "assistant") or not isinstance(item["content"], str):
                    raise ValueError
                messages.append({"role": item["role"], "content": item["content"]})
        except OSError as exc:
            self.log_error("System prompt: %s", exc)
            return self.send_error(500)
        except (KeyError, ValueError, TypeError, OverflowError):
            return self.send_error(400)
        if not gate.acquire_foreground():
            return self.send_error(409)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                messages, limit, memory, used = prepare_context(
                    self.server.model, messages, limit, data.get("memory"),
                    lambda: self.event(status="正在压缩早期对话…"), gate,
                    chat_id, persist_refined_memory if chat_id is not None else None
                )
                self.event(memory=memory, used=used, limit=limit, status="正在生成…")
                for token in generate(self.server.model, messages, temperature, limit):
                    self.event(text=token)
                self.event(done=True)
            except ConnectionError:
                pass
            except ContextError as exc:
                self.event(error=str(exc))
            except Exception as exc:
                self.log_error("%s", exc)
                self.event(error="上下文过长，请缩短消息或新建对话。" if "context" in str(exc).lower()
                           else "模型推理失败，请查看服务端日志。")
        finally:
            gate.release_foreground()


if __name__ == "__main__":
    with LocalServer((HOST, PORT), Handler) as server:
        sessions()
        server.model = load_model()
        frontend = None
        if SERVE_FRONTEND:
            print(f"页面：http://{HOST}:{PORT}（由后端提供 dist）", flush=True)
        else:
            print(f"接口：http://{HOST}:{PORT}/api（页面跳转到 http://localhost:{FRONTEND_PORT}）", flush=True)
            frontend = start_frontend()
        if env_flag("LOCAL_CHAT_OPEN_BROWSER"):
            url = (f"http://{HOST}:{PORT}" if SERVE_FRONTEND
                   else f"http://localhost:{FRONTEND_PORT}")
            Timer(0.5, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop_frontend(frontend)

