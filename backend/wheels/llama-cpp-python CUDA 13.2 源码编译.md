# llama-cpp-python 0.3.38 · Windows x64 下用 CUDA 13.2 编译 wheel

这份记录对应 `llama_cpp_python-0.3.38-py3-none-win_amd64.whl`。编译对象是 Python 推理库及其 C/C++、CUDA 后端。`Qwen3.5-9B-Q4_K_M.gguf` 是验证推理用的模型文件，编译过程不会改动模型。

| 目的 | 从哪里开始 |
| --- | --- |
| 在这台电脑上恢复环境 | [1. 校验并安装现有 wheel](#reuse)，然后做[推理验证](#verify) |
| 查当时为什么要重编 | [2. 故障经过](#history) |
| 从源码重新生成可保存的 wheel | 按 [3. 工具链](#tools) → [4. 最小测试](#probe) → [5. 构建](#build) → [6. 验证](#verify) 执行 |
| 已经在编译，想中断、改并行度或保留源码 | [7. 中断与重试](#retry)、[8. 其他安装方式](#alternatives) |

> **路径已变更。** 2026-12-28 的编译截图中使用 `D:\projects\qwen_local` 和 `qwen_build`。当前项目的 Python 代码、模型和 wheels 已移到 `D:\projects\models_local\backend`，现用环境为 `models_cu132`。下方命令使用当前路径。历史环境名只在复盘和可选的独立构建方案中出现。

<a id="reuse"></a>
## 1. 校验并安装现有 wheel

### 1.1 对照原始产物

最终构建日志的 `Created wheel` 行与本机保留文件的大小、SHA-256 一致。校验针对这一个文件，重新编译即使使用相同参数也可能产生不同的哈希。

| 项目 | 本机记录 |
| --- | --- |
| 文件位置 | `D:\projects\models_local\backend\wheels\llama_cpp_python-0.3.38-py3-none-win_amd64.whl` |
| 字节数 | `117636282`，约 112.19 MiB |
| SHA-256 | `B247C890E2F9B9D9040EC8A9CCC3E80F6637651649AD4893E3453546BF314E68` |
| wheel 元数据 | `Generator: scikit-build-core 1.2.1`，`Root-Is-Purelib: false`，`Tag: py3-none-win_amd64` |

在 **PowerShell** 中检查安装包。若要重新构建，请先将原包备份到其他目录，或使用第 5 节独立的输出目录。

```powershell
$wheel = 'D:\projects\models_local\backend\wheels\llama_cpp_python-0.3.38-py3-none-win_amd64.whl'
(Get-Item -LiteralPath $wheel).Length
(Get-FileHash -LiteralPath $wheel -Algorithm SHA256).Hash
```

`py3-none` 没有标出 CUDA 版本和 GPU 架构。这个包内含 Windows x64 原生 DLL，文件名相同的 CPU 包和 CUDA 包也可能有不同内容。本机已逐个比对包内 `bin/` 和 `llama_cpp/lib/` 下的 13 个 DLL 文件，内容均与 `models_cu132` 中的安装副本一致。

### 1.2 安装到目标环境

以下命令用 **CMD**。若当前推理已经正常，直接跳到第 6 节。要替换已安装的库时，先退出占用 DLL 的 `main.py`、`../config/server.py` 或交互式 Python 进程。先核对解释器，避免改错环境。

```cmd
call D:\software\Miniconda\Scripts\activate.bat models_cu132
cd /d D:\projects\models_local\backend
where python
python -c "import sys; print(sys.executable); print(sys.version)"
python -m pip --version
```

当前项目解释器应为 `D:\software\Miniconda\envs\models_cu132\python.exe`。如果换机器后尚未创建环境，可先在 Anaconda Prompt 中执行 `conda create -n models_cu132 python=3.12 pip`，再激活。

```cmd
python -m pip install "typing-extensions>=4.5.0" "numpy>=1.20.0" "diskcache>=5.6.1" "jinja2>=2.11.3"
python -m pip install --force-reinstall --no-deps ".\wheels\llama_cpp_python-0.3.38-py3-none-win_amd64.whl"
python -m pip check
```

四项最低版本来自本包的 `METADATA`。新环境也可以直接 `python -m pip install ".\wheels\llama_cpp_python-0.3.38-py3-none-win_amd64.whl"`，让 pip 解析依赖。重新安装本地 wheel 不需要运行 NVCC，但加载 DLL 时仍需可用的驱动、CUDA 运行库和 MSVC x64 运行库。

<a id="history"></a>
## 2. 故障经过

按原始会话《配置本地推理环境》和编译截图整理。这里有两次异常，发生在不同程序、不同阶段。排查时先看报错进程和最后一次成功的操作。

### 2.1 预编译包安装成功，Python 导入失败

早期在 `qwen_local` 安装的预编译版本为 `0.3.37`。pip 已显示安装成功，执行 `import llama_cpp` 时仍报错。

```text
RuntimeError: Failed to load shared library 'llama.dll'
Could not find module ... (or one of its dependencies).
```

当时目录里能找到 `llama.dll` 和 CUDA 后端。补齐 CUDA 运行库后，激活环境的终端能输出 `GPU support: True`。PyCharm 中也出现过同类错误，因此需要分别核对终端和 IDE 使用的解释器、DLL 搜索目录。早期 Conda 环境补过 `cuda-cudart`、`cuda-nvrtc` 和 `libcublas`，不要据此给所有环境重复安装一套运行库。

在已激活的 CMD 中检查以下路径。最后一行需要第 3 节的 MSVC 开发环境。

```cmd
python -c "import sys; print(sys.executable); print(sys.prefix)"
python -m pip show llama-cpp-python
dir "%CONDA_PREFIX%\Lib\site-packages\llama_cpp\lib\*.dll"
where cublas64_13.dll
where cublasLt64_13.dll
dumpbin /dependents "%CONDA_PREFIX%\Lib\site-packages\llama_cpp\lib\ggml-cuda.dll"
```

本机 `dumpbin` 显示 `ggml-cuda.dll` 直接依赖 `ggml-base.dll`、`cublas64_13.dll`、`cublasLt64_13.dll`、`MSVCP140.dll`、`VCRUNTIME140.dll`、`VCRUNTIME140_1.dll` 等。实测 cuBLAS 位于 `C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.2\bin\x64`。`where` 检查当前搜索路径，找不到时还应核对实际安装目录。只在 IDE 失败时，可在对应运行配置中补上已确认存在的 DLL 目录，再重启该解释器。

### 2.2 权重已加载，初始化上下文时出现非法指令

```text
llama_init_from_model()
OSError: [WinError -1073741795] Windows Error 0xc000001d
```

当时有一次日志显示 33/33 层已卸载到 GPU，GPU 模型缓冲区约 4861 MiB，随后在初始化上下文时退出。分别测试了 `n_gpu_layers=-1`、`1`、`0`，也尝试关闭 Flash Attention、重建环境，仍遇到相同异常。

这解释了为什么后来转向源码构建。改变卸载层数未能排除故障，仅看到 `True` 或权重加载完成也不足以验收。最终换成自编译的 `0.3.38` 后通过了实际生成测试。包版本、工具链和编译选项都发生了变化，现有记录无法把根因单独归给 CPU 指令集、某个参数或某个版本。

### 2.3 编译最小 CUDA 程序时，编译器前端崩溃

```text
warning C4819: 该文件包含不能在当前代码页(936)中表示的字符。
nvcc error: 'cudafe++' died with status 0xC0000005 (ACCESS_VIOLATION)
```

| 排查顺序 | 观察到的结果 | 下一步 |
| --- | --- | --- |
| VS 2026 默认工具集 14.52.37025，`cl` 19.52.37032 | 普通 C++ 能编译运行，最小 `.cu` 编译失败 | 将测试范围缩到 NVCC 与宿主编译器 |
| 设置 `CL=/utf-8` | C4819 消失，`cudafe++` 仍然崩溃 | 分开处理字符编码和访问异常 |
| 在同一套 VS 中加装 v143 14.44，打开新 CMD 并显式选择 | `cl` 显示 `19.44.35230 for x64`，最小 CUDA 程序编译和运行返回 0 | 保持这个窗口继续构建 wheel |

这是本机复现出的工具链组合差异。保留 VS 2026、14.52 和 CUDA 13.2 即可，后续构建显式选 14.44。`0xC0000005` 出现在构建阶段，和上节 Python 运行时的 `0xc000001d` 要分开判断。

### 2.4 编译慢、警告刷屏、安装包没留下

1. 第一轮并行度设为 4。进入 `ggml-cuda` 编译后，多次出现 `warning #221-D: floating-point value does not fit in required floating-point type`，日志中涉及 `return -((float)(1e+300));`。后续按第 7 节中断重开，调到 8 并行，并针对 221 号诊断设置屏蔽。此设置只减少诊断输出，不修改源码或数值行为。
2. 直接执行 `pip install` 从源码构建成功后，日志指向 `%TEMP%\pip-ephem-wheel-cache-...\wheels\...`。安装结束再去找，临时 wheel 已不在。此时 `site-packages` 里的安装文件仍可存在。
3. 最后改用 `pip wheel --wheel-dir=...` 保存安装包，再用 `&&` 串联本地安装。即使日志仍打印 `Stored in directory: ...pip-ephem-wheel-cache...`，也要检查指定输出目录。最终截图显示 `Processing .\wheels\llama_cpp_python-0.3.38-py3-none-win_amd64.whl`，随后卸载并重新安装了同版本的 `0.3.38`。

### 2.5 安装完成后缺 Python 依赖

最终截图中 `Successfully installed llama-cpp-python-0.3.38` 后紧接着出现 `ModuleNotFoundError: No module named 'typing_extensions'`。当时指定了 `--no-deps`，需要单独补依赖，执行第 1.2 节第一条安装命令即可，无需再编译。

当时 `pip check` 还报告 Selenium 缺 `certifi`、Playwright 缺 `greenlet`、Trio 缺 `idna`、wsproto 缺 `h11`。它们属于该环境的其他软件。仅在相同缺项出现时按提示补装，当时的处理顺序如下。

```cmd
python -m pip install certifi
python -m pip check
python -m pip install greenlet idna h11
python -m pip check
```

<a id="tools"></a>
## 3. 准备并锁定工具链

### 3.1 本次成功配置

| 组件 | 本机版本或选项 | 复现时看哪里 |
| --- | --- | --- |
| GPU | NVIDIA GeForce RTX 4070 Laptop GPU，8187 MiB，计算能力 8.9 | `nvidia-smi` 与 llama.cpp 启动日志 |
| 驱动 / Toolkit | 617.42 / CUDA 13.2，NVCC V13.2.51 | 驱动和编译工具分别检查，构建版本以 `nvcc --version` 为准 |
| Visual Studio | 2026，开发者命令行 18.13.2 | `D:\software\vs2026` |
| MSVC | v143，工具目录 14.44.35207，编译器 19.44.35230 for x64 | `where cl` 以及 `cl` 的版本行 |
| Python | Conda Python 3.12.16 x64 | 原构建环境 `qwen_build`，当前运行环境 `models_cu132` |
| pip / CMake / Ninja | 26.3.1 / 4.5.2 / 1.13.2 | 这些是环境中查到的版本，pip 隔离构建时仍应关注详细日志 |
| 构建目标 | `llama-cpp-python==0.3.38`，`sm_89`，8 并行 | 构建时使用 Ninja，最终包内含 `ggml-cuda.dll` |

在 Visual Studio Installer 里选择修改现有 VS，检查 C++ 桌面开发组件、Windows SDK，以及单个组件中的 **MSVC v143 - VS 2022 C++ x64/x86 生成工具（v14.44）**。只安装可再发行运行库无法得到 `cl.exe`。只看到显卡驱动信息也不能证明已安装 `nvcc.exe`。

### 3.2 选择 MSVC 14.44

从 **Anaconda PowerShell Prompt** 执行下面这一行。把传给 CMD 的完整命令放在同一对单引号里。此前遇到过 `[ERROR:vcvarsall.bat] Invalid argument found : .44`，修正引号后成功。

```powershell
cmd.exe /k 'D:\software\vs2026\VC\Auxiliary\Build\vcvars64.bat -vcvars_ver=14.44'
```

如果已经在普通 **CMD**，直接执行下面这一行即可，两种入口选一个。

```cmd
call D:\software\vs2026\VC\Auxiliary\Build\vcvars64.bat -vcvars_ver=14.44
```

`vcvars64.bat` 设置当前窗口和子进程的 `PATH`、`INCLUDE`、`LIB`、`LIBPATH`、`VCToolsVersion` 等变量。关闭该窗口后需要重新初始化，也不会自动改变已经打开的 IDE 终端。

### 3.3 激活构建环境并检查版本

**从这里开始均在初始化后的 CMD 窗口执行。** 为避免替换运行环境里的包，建议单独使用 `qwen_build`。先看 `conda env list`，已有环境跳过创建命令。

```cmd
call D:\software\Miniconda\Scripts\activate.bat
conda env list
```

仅在缺少构建环境时创建一次。

```cmd
conda create -n qwen_build python=3.12.16 pip
```

```cmd
call D:\software\Miniconda\Scripts\activate.bat qwen_build
cd /d D:\projects\models_local\backend
where python
python -V
python -m pip --version
where cl
cl
echo %VCToolsVersion%
where nvcc
nvcc --version
nvidia-smi --query-gpu=name,driver_version,compute_cap --format=csv
```

检查 `where cl` 第一项是否为 `D:\software\vs2026\VC\Tools\MSVC\14.44.35207\bin\HostX64\x64\cl.exe`。单独执行 `cl` 可能只打印用法，或在设置 `CL` 后提示 `D8003: missing source filename`。这一步只读版本，实际编译能力由下一节验证。

原记录使用以下升级命令，适合新建环境。

```cmd
python -m pip install -U pip setuptools wheel cmake ninja
```

如需对齐记录中的工具版本，可用下面的安装行替代上面的升级行。两者选一，然后检查版本。

```cmd
python -m pip install "pip==26.3.1" setuptools wheel "cmake==4.5.2" "ninja==1.13.2"
```

```cmd
where cmake
cmake --version
where ninja
ninja --version
```

<a id="probe"></a>
## 4. 先跑两个最小程序

测试在新建的临时目录中进行。每组的 `echo %ERRORLEVEL%` 都要紧跟上一条命令单独执行。如果编译失败，`&&` 会跳过运行阶段，避免误把上一次留下的 EXE 当作新结果。

```cmd
chcp 65001
set "CL=/utf-8"
set "PROBE=%TEMP%\llama-probe-%RANDOM%-%RANDOM%"
mkdir "%PROBE%"
pushd "%PROBE%"
echo int main() { return 0; } > check.cpp
cl /nologo check.cpp /Fe:cpp_test.exe && cpp_test.exe
echo %ERRORLEVEL%
```

第一个返回值应为 `0`。若失败，先查 `where cl`、MSVC 头文件、SDK 和链接器，不必等整个 Python 包构建失败再查。

```cmd
echo int main() { return 0; } > check.cu
nvcc -arch=sm_89 --diag-suppress=221 check.cu -o cuda_test.exe && cuda_test.exe
echo %ERRORLEVEL%
popd
```

第二个返回值也应为 `0`。本次复核中普通 C++ 和 CUDA 最小程序均通过。空 `main` 验证编译、链接和启动，未执行实际 GPU 计算。完整验证见第 6 节。

**本次复核时另遇到 C1083。** 在特殊沙箱临时路径下，`link.stub` 找不到 `*_cuda_test_dlink.reg.c`。使用普通 Windows 临时目录重新运行后返回 0。若也卡在该步骤，可先检查 `echo %TEMP%` 和 `echo %TMP%`，在同一 CMD 临时指定一个有写权限的简单目录，再重新执行本节。此问题和历史上的 `cudafe++` 崩溃发生在不同环节。

```cmd
if not exist "D:\projects\models_local\backend\build-tmp" mkdir "D:\projects\models_local\backend\build-tmp"
set "TEMP=D:\projects\models_local\backend\build-tmp"
set "TMP=%TEMP%"
```

<a id="build"></a>
## 5. 编译、保存并安装 wheel

### 5.1 完整参数

保持第 3 节的 CMD 和激活环境。推荐将新包输出到 `wheels\rebuild`，保护上次已验证的同名包。下方 `OUT`、`WHL`、`LOG` 在后续步骤中复用。

```cmd
cd /d D:\projects\models_local\backend
chcp 65001
set "CL=/utf-8"
set "CMAKE_GENERATOR=Ninja"
set "CMAKE_ARGS=-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=89 -DGGML_NATIVE=OFF -DCMAKE_CUDA_FLAGS=--diag-suppress=221"
set "CMAKE_BUILD_PARALLEL_LEVEL=8"
set "FORCE_CMAKE=1"
set "OUT=%CD%\wheels\rebuild"
if not exist "%OUT%" mkdir "%OUT%"
set "WHL=%OUT%\llama_cpp_python-0.3.38-py3-none-win_amd64.whl"
set "LOG=%OUT%\build-%RANDOM%.log"
```

| 参数 | 为什么这样设置 |
| --- | --- |
| `chcp 65001` | 切换当前控制台代码页，便于读取 UTF-8 日志。编译器读源文件的编码另由 `CL` 控制 |
| `CL=/utf-8` | 给 MSVC 设置 UTF-8 源字符集与执行字符集，处理 C4819。关闭窗口后不再保留 |
| `CMAKE_GENERATOR=Ninja` | 让 CMake 生成 Ninja 构建文件。若日志使用其他生成器，先检查当前窗口和 `where ninja` |
| `-DGGML_CUDA=ON` | 请求构建 ggml CUDA 后端。验收时检查 DLL、GPU 识别和实际卸载日志 |
| `-DCMAKE_CUDA_ARCHITECTURES=89` | 对应本机计算能力 8.9。CMake 写 `89`，NVCC 测试用 `sm_89`，运行信息显示 `ARCHS = 890`。换显卡时重新核对架构 |
| `-DGGML_NATIVE=OFF` | 关闭 ggml 针对当前 CPU 的 native 自动优化。仍可能启用 AVX、AVX2 等，并不保证适配任意 CPU |
| `-DCMAKE_CUDA_FLAGS=--diag-suppress=221` | 向 CUDA 编译器传递 221 号警告屏蔽参数。排查数值问题时可去掉这一项，保留原始警告 |
| `CMAKE_BUILD_PARALLEL_LEVEL=8` | 构建时最多并行执行 8 个任务。影响编译资源占用，与推理线程数、GPU 卸载层数分开设置 |
| `FORCE_CMAKE=1` | 保留当时命令中的兼容设置。未单独验证本版本构建后端是否读取它。强制从源码构建依靠下方的 `--no-binary` 或显式指定源码包 |

### 5.2 推荐流程：先留包，再安装

```cmd
python -m pip --log "%LOG%" wheel llama-cpp-python==0.3.38 --no-binary=llama-cpp-python --no-deps --no-cache-dir --wheel-dir="%OUT%" -v
echo %ERRORLEVEL%
```

退出码应为 `0`，日志应有 `Successfully built llama-cpp-python`。常见阶段依次为下载源码、安装隔离构建依赖、CMake 配置、Ninja 编译、链接 DLL、打包 wheel。构建失败时不要安装输出目录里可能残留的旧包。

```cmd
dir "%WHL%"
certutil -hashfile "%WHL%" SHA256
findstr /i /c:"Created wheel" /c:"Successfully built" /c:"FAILED:" /c:"fatal error" "%LOG%"
```

确认新包的大小和哈希与**这次构建日志**一致。需要在构建环境测试时，继续执行以下命令。要用于项目则先激活 `models_cu132`，再次核对 `where python`，再安装同一份文件。

```cmd
python -m pip install numpy diskcache jinja2 typing-extensions
python -m pip install --force-reinstall --no-deps "%WHL%"
```

### 5.3 原来使用的单行方式

若需要一次完成编译和替换，在第 5.1 节之后直接执行这一条，**与第 5.2 节二选一**。原命令的目标是 `D:\projects\qwen_local\wheels`，这里用 `%OUT%` 适配当前目录。

```cmd
python -m pip wheel llama-cpp-python==0.3.38 --no-binary=llama-cpp-python --no-deps --no-cache-dir --wheel-dir="%OUT%" -v && python -m pip install --force-reinstall --no-deps "%WHL%"
```

`&&` 仅在构建成功后启动安装。左侧失败时现有库不会被这条命令卸载。右侧安装失败则需要检查实际安装状态，必要时用第 1 节的原包恢复。此命令跳过依赖，首次安装后记得执行第 6 节。

| pip 参数 | 作用 |
| --- | --- |
| `python -m pip` | 使用当前 Python 对应的 pip |
| `wheel`、`--wheel-dir` | 构建并把安装包保存到指定目录，不直接替换环境中的包 |
| `--no-binary=llama-cpp-python` | 仅对目标包要求源码，避免直接拿到预编译版本 |
| `--no-cache-dir` | 本次不使用 pip 缓存。重试可能再次下载源码，保留源码见第 8 节 |
| `--no-deps` | 跳过运行依赖的解析或安装。构建隔离环境仍可能下载编译所需的依赖 |
| `--force-reinstall` | 已安装同版本时仍执行替换，适合本次 `0.3.38` 覆盖 `0.3.38` |
| `-v`、`--log` | 终端显示详细过程，另留日志供排查。分享日志前检查本机路径及私有源信息 |

<a id="verify"></a>
## 6. 从 Python 导入验证到实际生成

### 6.1 依赖与后端能力

新开 CMD 验证项目环境时，先执行第 1.2 节的激活和切换目录命令。在独立构建环境中验证时保持该环境即可。

```cmd
python -m pip install numpy diskcache jinja2 typing-extensions
python -m pip check
python -c "import llama_cpp; print(llama_cpp.__version__); print(llama_cpp.llama_supports_gpu_offload())"
python -c "import llama_cpp as l; print(l.llama_print_system_info().decode())"
```

本机复核结果节选，省略了部分 CPU 特性和量化类型。

```text
No broken requirements found.
0.3.38
True
ggml_cuda_init: found 1 CUDA devices (Total VRAM: 8187 MiB)
Device 0: NVIDIA GeForce RTX 4070 Laptop GPU, compute capability 8.9
CUDA : ARCHS = 890 | USE_GRAPHS = 1 | ...
```

当前环境里的四项运行依赖为 `typing-extensions 4.16.0`、`numpy 2.5.5`、`diskcache 5.6.4`、`jinja2 3.1.6`。版本用于比对，最低要求见第 1.2 节。

### 6.2 用实际 GGUF 模型验收

先确认未启动另一个占用显存的服务。当前项目默认模型路径由 `backend\config.py` 的 `MODEL_PATH` 指定。下面用一次独立进程打开详细日志，不用编辑项目中的 `verbose=False`，也不会写入聊天历史。

```cmd
cd /d D:\projects\models_local\backend
python -c "from config import MODEL_PATH; from llama_cpp import Llama; m=Llama(model_path=str(MODEL_PATH),n_gpu_layers=-1,n_ctx=2048,verbose=True); r=m.create_chat_completion(messages=[{'role':'user','content':'Reply with OK.'}],max_tokens=128); print(r['choices'][0]['message']['content'])"
echo %ERRORLEVEL%
```

检查启动日志中是否识别目标设备、有实际层卸载、成功创建上下文，并确认输出了非空回复，进程返回 `0`。测试使用较小的 `n_ctx=2048`。随后运行项目的正常配置，确认同样可以连续回答。

```cmd
python config/server.py
```

输入一条短消息，收到回复后再追问一次，输入 `/exit` 结束。项目当前使用 `n_ctx=32768`（由 `../config/config.py` 的 `CONTEXT_SIZE` 设置，K/V 缓存为 Q8_0）、`n_batch=512`、`n_ubatch=128`、`n_gpu_layers=-1`、`flash_attn=True`。这些是运行参数，通常调整后只需重启进程。若小上下文成功而常规配置显存不足，先用 `nvidia-smi` 检查其他模型进程、上下文与批量大小。

原会话中一次成功生成的记录为提示词处理约 20.28 tokens/s、生成约 8.37 tokens/s、总耗时约 31.16 秒、进程退出码 0。这组数字用于识别当时验证到了生成阶段，不能作为不同提示词和运行参数下的性能门槛。

<a id="retry"></a>
## 7. 中断、改并行度、重新编译

### 7.1 停止当前任务

在编译窗口按 **Ctrl+C**。若询问是否终止批处理，输入 `Y`。等待命令提示符恢复。历史截图中是 `(qwen_build) D:\projects\qwen_local>`，当前按本文执行应位于 `D:\projects\models_local\backend`。

```cmd
tasklist | findstr /i "nvcc cudafe cl.exe ptxas ninja cmake"
```

确认本次构建的子进程已退出。命令也可能列出其他工程正在使用的进程，不要按进程名批量结束，更不要删除仍在使用的临时目录。

### 7.2 恢复参数并确认版本

窗口未关闭时，前面设置的变量通常还在。重新开窗口则先做第 3.2、3.3 节。下面保留完整重设命令，便于在当前 CMD 中直接恢复。

```cmd
cd /d D:\projects\models_local\backend
chcp 65001
set "CL=/utf-8"
set "CMAKE_GENERATOR=Ninja"
set "CMAKE_ARGS=-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=89 -DGGML_NATIVE=OFF -DCMAKE_CUDA_FLAGS=--diag-suppress=221"
set "CMAKE_BUILD_PARALLEL_LEVEL=8"
set "FORCE_CMAKE=1"
where cl
cl
nvcc --version
set CMAKE_
```

确认 `cl` 为 `19.44.35230 for x64`，且 `CMAKE_BUILD_PARALLEL_LEVEL=8`。若又出现 19.52，回到第 3.2 节选工具集。换过编译器后先跑第 4 节。

### 7.3 选择重试方式

- **要保留安装包**，重新执行第 5.1 节初始化输出变量，再走第 5.2 或 5.3 节。
- **只要重装到当前环境**，使用原文的直接重编命令。该路径不保证留下可复用的 wheel。

```cmd
python -m pip install llama-cpp-python==0.3.38 --no-binary=llama-cpp-python --no-cache-dir --force-reinstall --no-deps -v
```

普通 pip 重试可能从头构建。上次编译进行到的百分比不会作为下一次的起点。若耗时主要来自源码下载，使用第 8 节。

原会话按 8 并行估计约 15～30 分钟，也可能更久，未记录精确的完整编译耗时。历史截图中 CPU 温度一度达到 94°C。编译时观察温度、降频和内存，可启用机器的强冷模式。若资源压力持续偏大，终止后将并行度调回 `set "CMAKE_BUILD_PARALLEL_LEVEL=4"`，再执行构建命令，注意不要再次被参数块中的 8 覆盖。

<a id="alternatives"></a>
## 8. 保存源码，避免重试时重复下载

保留原文使用的可选源码目录 `D:\software\llama_source`。执行前先完成第 3 节和第 5.1 节。源码压缩包、编译后的 wheel 和已安装的库是三份不同的文件。

```cmd
if not exist "D:\software\llama_source" mkdir "D:\software\llama_source"
python -m pip download llama-cpp-python==0.3.38 --no-binary=llama-cpp-python --no-deps -d "D:\software\llama_source"
dir "D:\software\llama_source\*.tar.gz"
set "SRC=D:\software\llama_source\llama_cpp_python-0.3.38.tar.gz"
```

按 `dir` 实际显示的文件名核对 `SRC`。如果压缩包已经存在，下次直接设置 `SRC` 使用即可。两种命令选一。

**从本地源码生成并保留 wheel**，随后按第 5.2 节校验、安装。

```cmd
python -m pip --log "%LOG%" wheel "%SRC%" --no-deps --no-cache-dir --wheel-dir="%OUT%" -v
```

**从本地源码直接安装**，保留原来的用法。

```cmd
python -m pip install "D:\software\llama_source\llama_cpp_python-0.3.38.tar.gz" --force-reinstall --no-deps -v
```

构建成功和安装成功是两个阶段。单独执行 `pip wheel` 时只需看到第一行并确认文件存在，执行安装后再检查第二行。

```text
Successfully built llama-cpp-python
Successfully installed llama-cpp-python-0.3.38
```

保存 `.tar.gz` 可以省去重新下载项目源码，但隔离构建仍可能需要联网下载构建依赖。安装后按第 6 节验收，尤其要确认上下文初始化和实际生成通过。

## 9. 下次复现时留存哪些文件

| 留存内容 | 用途 |
| --- | --- |
| `.whl`、字节数、SHA-256 | 在同一环境恢复已验证的库，区分同名构建 |
| `.tar.gz`、对应哈希 | 保留重新构建所需的原始源码 |
| `build-*.log`、`where cl`、`nvcc --version`、`set CMAKE_` | 定位实际工具链、构建选项和首个失败步骤 |
| `pip check`、`llama_print_system_info()`、一次真实生成结果 | 分开证明依赖完整、CUDA 后端可用、模型能够生成 |

记录依据为原编译笔记、2026-12-28《配置本地推理环境》会话及其最终打包截图、现存 wheel 元数据和本机检查结果。此次整理重新检查了文件哈希、DLL、工具版本、最小程序、依赖和 GPU 后端。完整 wheel 构建与历史性能来自原记录，本次未重编或替换项目安装包。

