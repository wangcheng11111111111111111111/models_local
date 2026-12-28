#!/usr/bin/env python3
"""Build a self-contained Windows package from the current Local Chat tree."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import uuid
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
BACKEND = PROJECT / "backend"
FRONTEND = PROJECT / "frontend"
RELEASE = PROJECT / "release"
CACHE = PROJECT / "build" / "portable-cache"
NUITKA_ROOT = PROJECT / "build" / "nuitka-portable"
NUITKA_DIST = NUITKA_ROOT / "main.dist"

PYTHON_VERSION = "3.12.10"
PYTHON_ARCHIVE = f"python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{PYTHON_ARCHIVE}"
PYTHON_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"

CUDA_DLLS = (
    "cublas64_13.dll",
    "cublasLt64_13.dll",
    "cudart64_13.dll",
    "nvrtc64_130_0.dll",
    "nvrtc-builtins64_132.dll",
)
RUNTIME_DISTRIBUTIONS = (
    "certifi",
    "diskcache",
    "jinja2",
    "llama_cpp_python",
    "markupsafe",
    "numpy",
    "onnxruntime",
    "pypdf",
    "qdrant-client",
    "tokenizers",
    "typing_extensions",
)

LAUNCHER = r"""@echo off
setlocal
cd /d "%~dp0"
title Local Chat
set "LOCAL_CHAT_ROOT=%~dp0"
set "LOCAL_CHAT_SERVE_FRONTEND=1"
set "LOCAL_CHAT_OPEN_BROWSER=1"
set "HF_HUB_OFFLINE=1"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PATH=%~dp0app;%~dp0runtime;%~dp0runtime\Lib\site-packages\llama_cpp\lib;%SystemRoot%\System32;%SystemRoot%"
"%~dp0app\LocalChat.exe"
if errorlevel 1 pause
endlocal
"""

README = """Local Chat Windows x64
======================

运行：双击 Start-LocalChat.cmd。模型加载完成后会自动打开浏览器。
默认地址：http://127.0.0.1:19357

目录：
  app/              当前版本后端（Nuitka 编译，不含后端源码）
  frontend/         当前前端构建产物
  runtime/          内置 Python 与依赖，不需要安装 Python 或 Node.js
  data/             会话、知识库和 config.json
  models/LLM/       当前配置的 GGUF 模型
  models/embedding/ 离线中文向量模型

需要 Windows 10/11 x64、支持 CUDA 13 的 NVIDIA 显卡及驱动。
升级或迁移前请退出程序，并备份整个 data 目录。
"""


def run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def runtime_archive() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    archive = CACHE / PYTHON_ARCHIVE
    if not archive.is_file():
        temporary = archive.with_suffix(".download")
        urllib.request.urlretrieve(PYTHON_URL, temporary)
        temporary.replace(archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != PYTHON_SHA256:
        raise RuntimeError(f"嵌入式 Python 校验失败：{digest}")
    return archive


def copy_dependencies(destination: Path) -> dict[str, str]:
    from packaging.requirements import Requirement

    site = Path(sys.prefix) / "Lib" / "site-packages"
    pending = list(RUNTIME_DISTRIBUTIONS)
    found: dict[str, importlib.metadata.Distribution] = {}
    while pending:
        name = pending.pop()
        distribution = importlib.metadata.distribution(name)
        key = distribution.metadata["Name"].lower()
        if key in found:
            continue
        found[key] = distribution
        for text in distribution.requires or ():
            requirement = Requirement(text)
            if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
                continue
            pending.append(requirement.name)

    versions = {}
    for key, distribution in sorted(found.items()):
        versions[distribution.metadata["Name"]] = distribution.version
        for item in distribution.files or ():
            relative = Path(*item.parts)
            if relative.is_absolute() or ".." in relative.parts:
                continue
            source = site / relative
            if not source.is_file():
                continue
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    return versions


def configured_models(model_dir: Path, configured: str) -> list[Path]:
    first = model_dir / configured
    if not first.is_file():
        raise FileNotFoundError(f"config.json 指定的模型不存在：{first}")
    import re

    match = re.match(r"^(.+)-(\d{5})-of-(\d{5})\.gguf$", configured, re.IGNORECASE)
    if not match:
        return [first]
    prefix, count = match.group(1), int(match.group(3))
    parts = [model_dir / f"{prefix}-{index:05d}-of-{count:05d}.gguf"
             for index in range(1, count + 1)]
    missing = [path for path in parts if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"分片模型不完整：{missing[0]}")
    return parts


def compile_backend() -> Path:
    site_packages = Path(sys.prefix) / "Lib" / "site-packages"
    command = [
        sys.executable, "-m", "nuitka",
        "--standalone",
        "--assume-yes-for-downloads",
        "--remove-output",
        f"--output-dir={NUITKA_ROOT}",
        "--output-filename=LocalChat.exe",
        "--include-package=llama_cpp",
        "--include-package-data=llama_cpp",
        (f"--include-data-dir={site_packages / 'llama_cpp' / 'lib'}"
         "=llama_cpp\\lib"),
        "--include-package=numpy",
        "--include-distribution-metadata=qdrant-client",
        "--include-package-data=onnxruntime",
        "--include-package-data=certifi",
        "--include-package=jinja2",
        "--include-package=markupsafe",
        "--include-package=diskcache",
        "--include-package=typing_extensions",
        str(BACKEND / "main.py"),
    ]
    print("正在使用 Nuitka 编译后端，这一步需要几分钟……", flush=True)
    run(command, cwd=PROJECT)
    executable = NUITKA_DIST / "LocalChat.exe"
    if not executable.is_file():
        raise FileNotFoundError(f"Nuitka 未生成入口程序：{executable}")
    return NUITKA_DIST


def ensure_replaceable_output(output: Path) -> None:
    """Never delete sessions or knowledge created by someone using the release."""
    data = output / "data"
    if not data.is_dir():
        return
    user_files = [
        path for path in data.iterdir()
        if path.name.casefold() != "config.json"
    ]
    if user_files:
        raise RuntimeError(
            f"发布目录包含用户数据，已拒绝覆盖：{data}。"
            "请先关闭程序并把该 data 目录移到备份位置。"
        )


def build(output: Path, cuda_bin: Path, skip_frontend: bool) -> None:
    config = json.loads((BACKEND / "config" / "config.json").read_text(encoding="utf-8-sig"))
    embedding = BACKEND / "models" / "Embedding"
    for required in (embedding / "model_quantized.onnx", embedding / "tokenizer.json"):
        if not required.is_file():
            raise FileNotFoundError(f"缺少向量模型文件：{required}")
    models = configured_models(BACKEND / "models" / "LLM", config["model"])
    for dll in CUDA_DLLS:
        if not (cuda_bin / dll).is_file():
            raise FileNotFoundError(f"缺少 CUDA 运行库：{cuda_bin / dll}")

    if not skip_frontend:
        run(["npm.cmd", "run", "build"], cwd=FRONTEND)
    if not (FRONTEND / "dist" / "index.html").is_file():
        raise FileNotFoundError("缺少 frontend/dist/index.html")
    output = output.resolve()
    release = RELEASE.resolve()
    if output.parent != release:
        raise ValueError(f"输出目录必须直接位于 {release} 下：{output}")
    if output.exists():
        ensure_replaceable_output(output)
    compiled_app = compile_backend()

    staging = PROJECT / "build" / f"portable-stage-{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        runtime = staging / "runtime"
        runtime.mkdir()
        with zipfile.ZipFile(runtime_archive()) as archive:
            archive.extractall(runtime)
        pth = runtime / "python312._pth"
        pth.write_text(
            "python312.zip\n.\nLib\\site-packages\nimport site\n",
            encoding="utf-8",
        )
        site_packages = runtime / "Lib" / "site-packages"
        versions = copy_dependencies(site_packages)
        for dll in CUDA_DLLS:
            shutil.copy2(cuda_bin / dll, runtime / dll)
        msvcp = Path(sys.prefix) / "Library" / "bin" / "msvcp140.dll"
        if not msvcp.is_file():
            msvcp = Path(sys.prefix) / "msvcp140.dll"
        if msvcp.is_file():
            shutil.copy2(msvcp, runtime / "msvcp140.dll")

        shutil.copytree(compiled_app, staging / "app")
        backend_sources = list((staging / "app").rglob("*.py"))
        if backend_sources:
            raise RuntimeError(f"app 中仍包含 Python 源文件：{backend_sources[0]}")
        shutil.copytree(FRONTEND / "dist", staging / "frontend" / "dist")
        shutil.copytree(embedding, staging / "models" / "embedding")
        (staging / "models" / "LLM").mkdir(parents=True)
        for model in models:
            shutil.copy2(model, staging / "models" / "LLM" / model.name)
        (staging / "data").mkdir()
        shutil.copy2(BACKEND / "config" / "config.json", staging / "data" / "config.json")
        (staging / "runtime" / "manifest.json").write_text(
            json.dumps({"python": PYTHON_VERSION, "packages": versions}, indent=2),
            encoding="utf-8",
        )
        (staging / "Start-LocalChat.cmd").write_text(LAUNCHER, encoding="ascii", newline="\r\n")
        (staging / "README.txt").write_text(README, encoding="utf-8-sig", newline="\r\n")

        env = os.environ.copy()
        env.update({
            "LOCAL_CHAT_ROOT": str(staging),
            "HF_HUB_OFFLINE": "1",
            "PYTHONNOUSERSITE": "1",
            "PATH": os.pathsep.join((
                str(runtime),
                str(site_packages / "llama_cpp" / "lib"),
                str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"),
            )),
        })
        for name in ("PYTHONHOME", "PYTHONPATH"):
            env.pop(name, None)
        run([str(staging / "app" / "LocalChat.exe"), "--check-knowledge"],
            cwd=staging, env=env)

        release.mkdir(parents=True, exist_ok=True)
        if output.exists():
            shutil.rmtree(output)
        staging.replace(output)
        print(f"\n打包完成：{output}", flush=True)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RELEASE / "LocalChat-Portable-x64")
    parser.add_argument("--cuda-bin", type=Path,
                        default=Path(os.environ.get(
                            "CUDA_PATH", r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.2"
                        )) / "bin" / "x64")
    parser.add_argument("--skip-frontend", action="store_true")
    args = parser.parse_args()
    build(args.output, args.cuda_bin, args.skip_frontend)


if __name__ == "__main__":
    main()
