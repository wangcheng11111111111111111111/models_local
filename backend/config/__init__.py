"""Local Chat backend configuration package."""
import os
import sys
from pathlib import Path

# 源码运行时保持 DLL 搜索目录句柄存活，直到进程退出。
_dll_search_handles = []
if os.name == "nt" and "LOCAL_CHAT_ROOT" not in os.environ:
    dll_directories = [Path(sys.prefix) / "Library" / "bin"]
    if os.environ.get("CUDA_PATH"):
        dll_directories.append(Path(os.environ["CUDA_PATH"]) / "bin" / "x64")
    for directory in dll_directories:
        if directory.is_absolute() and directory.is_dir():
            _dll_search_handles.append(os.add_dll_directory(str(directory)))

# DLL 搜索路径必须在首次加载 llama_cpp 前注册。
from llama_cpp import GGML_TYPE_Q8_0, Llama
from llama_cpp.llama_chat_format import Jinja2ChatFormatter

__all__ = ["GGML_TYPE_Q8_0", "Jinja2ChatFormatter", "Llama"]
