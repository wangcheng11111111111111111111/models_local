import hashlib
import ipaddress
import json
import os
import re
import threading
from pathlib import Path

CONFIG_DIR = Path(__file__).resolve().parent
BACKEND = CONFIG_DIR.parent
APP_ROOT = (Path(os.environ["LOCAL_CHAT_ROOT"]).resolve()
            if "LOCAL_CHAT_ROOT" in os.environ else BACKEND.parent)
PACKAGED = "LOCAL_CHAT_ROOT" in os.environ
APP_DATA_DIR = APP_ROOT / "data"

DEFAULT_MODEL_DIR = APP_ROOT / "models" / "LLM" if PACKAGED else BACKEND / "models" / "LLM"
MODEL_DIR = DEFAULT_MODEL_DIR
EMBEDDING_DIR = APP_ROOT / "models" / "embedding" if PACKAGED else BACKEND / "models" / "Embedding"
MODEL_ENV_OVERRIDE = os.environ.get("LOCAL_CHAT_MODEL_PATH")
MODEL_PATH = Path(MODEL_ENV_OVERRIDE) if MODEL_ENV_OVERRIDE else None
DATA_DIR = Path(os.environ.get(
    "LOCAL_CHAT_DATA_DIR",
    str(APP_ROOT / "data" if PACKAGED else BACKEND / "memory_knowledge_store")
))
LEGACY_SESSION_PATH = DATA_DIR / "session.json"
SQLITE_DIR = DATA_DIR / "SQLite_store"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"
DIST = APP_ROOT / "frontend/dist"

CONFIG_FIELDS = (
    "host", "port", "frontend_port",
    "context_size", "summary_tokens", "memory_tokens", "model",
)
# llama-cpp-python 只能加载 GGUF 容器。这里集中维护可上传、可选择和可加载的
# 模型格式，避免配置校验、模型列表与前端 accept 规则各自漂移。
MODEL_FORMATS = {
    ".gguf": "GGUF",
}
MODEL_SUFFIXES = tuple(MODEL_FORMATS)
CONFIG_PATH = APP_DATA_DIR / "config.json" if PACKAGED else CONFIG_DIR / "config.json"
_CONFIG_LOCK = threading.Lock()
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
_GGUF_SPLIT_PATTERN = re.compile(
    r"^(?P<prefix>.+)-(?P<index>\d{5})-of-(?P<count>\d{5})\.gguf$",
    re.IGNORECASE,
)


class RuntimeConfigConflictError(RuntimeError):
    def __init__(self, values, revision):
        super().__init__("runtime config was changed")
        self.values = values
        self.revision = revision


def validate_host(host):
    if not isinstance(host, str) or not host or len(host) > 253:
        raise ValueError("host 必须是本机 IPv4 地址或合法主机名")
    try:
        address = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError:
        address = None
    if address is not None:
        if address.is_unspecified:
            raise ValueError("host 不能使用 0.0.0.0，请填写具体的本机 IP 地址或主机名")
        return host
    # 全由数字和句点组成的非法地址不能退化成 DNS 主机名。
    if all(char.isdigit() or char == "." for char in host):
        raise ValueError("host 必须是有效的 IPv4 地址")
    label_pattern = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
    if not host or any(not label_pattern.fullmatch(label) for label in host.split(".")):
        raise ValueError("host 必须是本机 IPv4 地址或合法主机名")
    return host


def normalize_runtime_config(data):
    if not isinstance(data, dict):
        raise ValueError("config.json 必须是 JSON 对象")
    unknown = set(data) - set(CONFIG_FIELDS)
    if unknown:
        raise ValueError(f"config.json 包含未知字段：{', '.join(sorted(unknown))}")
    missing = [name for name in CONFIG_FIELDS if name not in data]
    if missing:
        raise ValueError(f"config.json 缺少字段：{', '.join(missing)}")
    values = dict(data)
    for name, minimum, maximum in (
        ("port", 1024, 65535),
        ("frontend_port", 1024, 65535),
        ("context_size", 1024, 131072),
        ("summary_tokens", 128, 4096),
        ("memory_tokens", 256, 8192),
    ):
        value = values[name]
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{name} 必须是 {minimum}–{maximum} 之间的整数")
    if values["port"] == values["frontend_port"]:
        raise ValueError("port 与 frontend_port 不能相同")
    values["host"] = validate_host(values["host"])
    validate_model_name(values["model"])
    split = gguf_split_info(values["model"])
    if split is not None and split[1] != 1:
        raise ValueError("分片 GGUF 模型必须选择编号为 00001 的首分片")
    if values["summary_tokens"] + values["memory_tokens"] >= values["context_size"]:
        raise ValueError("summary_tokens 与 memory_tokens 之和必须小于 context_size")
    return values


def runtime_config_revision(values):
    raw = json.dumps(values, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def validate_model_name(name):
    """返回受支持的模型格式名称；拒绝路径、控制字符和不可移植文件名。"""
    if not isinstance(name, str) or not name:
        raise ValueError("模型文件名不能为空")
    if len(name) > 200 or name != name.strip() or name.endswith("."):
        raise ValueError("模型文件名过长、首尾含空白或以句点结尾")
    if (Path(name).name != name or "\\" in name
            or any(char in '<>:"/|?*' or ord(char) < 32 for char in name)):
        raise ValueError("模型文件名不能包含路径或特殊字符")
    if name.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        raise ValueError("模型文件名使用了系统保留名称")
    suffix = Path(name).suffix.lower()
    model_format = MODEL_FORMATS.get(suffix)
    if model_format is None:
        supported = "、".join(MODEL_FORMATS)
        raise ValueError(f"不支持的模型格式；当前推理引擎仅支持 {supported}")
    if model_format == "GGUF":
        gguf_split_info(name)
    return model_format


def gguf_split_info(name):
    """Return (prefix, part_index, part_count) for a split GGUF name."""
    match = _GGUF_SPLIT_PATTERN.fullmatch(name)
    if match is None:
        return None
    index = int(match.group("index"))
    count = int(match.group("count"))
    if index < 1 or count < 1 or index > count:
        raise ValueError("GGUF 分片编号或分片总数无效")
    return match.group("prefix"), index, count


def _write_runtime_config(values):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(values, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    temp.replace(CONFIG_PATH)


def load_runtime_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"缺少运行配置文件：{CONFIG_PATH}")
    if not CONFIG_PATH.read_text("utf-8-sig").strip():
        raise ValueError(f"运行配置文件为空：{CONFIG_PATH}")
    return normalize_runtime_config(json.loads(CONFIG_PATH.read_text("utf-8-sig")))


# 由下方 apply_runtime_config 在模块加载及保存配置时赋值。
HOST: str
PORT: int
FRONTEND_PORT: int
ALLOWED_HOSTS: set[str]
CONTEXT_SIZE: int
SUMMARY_TOKENS: int
MEMORY_TOKENS: int


def apply_runtime_config(values):
    global CONTEXT_SIZE, SUMMARY_TOKENS, MEMORY_TOKENS, RUNTIME_CONFIG, MODEL_PATH
    global HOST, PORT, FRONTEND_PORT, ALLOWED_HOSTS
    RUNTIME_CONFIG = normalize_runtime_config(values)
    HOST = RUNTIME_CONFIG["host"]
    PORT = RUNTIME_CONFIG["port"]
    FRONTEND_PORT = RUNTIME_CONFIG["frontend_port"]
    ALLOWED_HOSTS = {
        f"{HOST}:{PORT}", f"localhost:{PORT}", f"127.0.0.1:{PORT}",
    }
    CONTEXT_SIZE = RUNTIME_CONFIG["context_size"]
    SUMMARY_TOKENS = RUNTIME_CONFIG["summary_tokens"]
    MEMORY_TOKENS = RUNTIME_CONFIG["memory_tokens"]
    if not MODEL_ENV_OVERRIDE:
        MODEL_PATH = MODEL_DIR / RUNTIME_CONFIG["model"]


def save_runtime_config(data, expected_revision=None):
    values = normalize_runtime_config(data)
    with _CONFIG_LOCK:
        current = load_runtime_config()
        current_revision = runtime_config_revision(current)
        if expected_revision is not None and expected_revision != current_revision:
            raise RuntimeConfigConflictError(current, current_revision)
        _write_runtime_config(values)
        apply_runtime_config(values)
    return values, runtime_config_revision(values)


RUNTIME_CONFIG = load_runtime_config()
apply_runtime_config(RUNTIME_CONFIG)

def env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


# 是否由后端提供 frontend/dist 页面。关掉后只提供 /api，并自动拉起 Vite 开发服务器
SERVE_FRONTEND = env_flag("LOCAL_CHAT_SERVE_FRONTEND")
LEGACY_PROMPTS = [DATA_DIR / "system_prompt.txt"]
if not PACKAGED and "LOCAL_CHAT_DATA_DIR" not in os.environ:
    LEGACY_PROMPTS.append(CONFIG_DIR / "system_prompt.txt")
