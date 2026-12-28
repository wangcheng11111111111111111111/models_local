import os
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
MODEL_PATH = Path(os.environ.get(
    "LOCAL_CHAT_MODEL_PATH", str(BACKEND / "models/Qwen3.5-9B-Q4_K_M.gguf")
))
SESSION_PATH = BACKEND / "memory/session.json"
DIST = BACKEND.parent / "frontend/dist"

# 单次上下文窗口、单张记忆卡生成上限与历史记忆卡总预算（单位为 token）
CONTEXT_SIZE = 32768
SUMMARY_TOKENS = 768
MEMORY_TOKENS = 2048

def env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


# 是否由后端提供 frontend/dist 页面。关掉后只提供 /api，并自动拉起 Vite 开发服务器
SERVE_FRONTEND = env_flag("LOCAL_CHAT_SERVE_FRONTEND")

# SERVE_FRONTEND 为 False 时自动启动并跳转的前端开发地址
FRONTEND_PORT = 5173

HOST = "127.0.0.1"
PORT = 19357
ALLOWED_HOSTS = {f"{HOST}:{PORT}", f"localhost:{PORT}"}
SYSTEM_PROMPT_PATH = BACKEND / "memory/system_prompt.txt"
def load_system_prompt(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    return path.read_text(encoding="utf-8-sig").strip()
SYSTEM_PROMPT = load_system_prompt(SYSTEM_PROMPT_PATH)
