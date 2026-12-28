# Local Chat

1、先参考backend\wheels\llama-cpp-python CUDA 13.2 源码编译.md，看一下自己的环境是否符合,n卡驱动支持cuda=13.2

2、先去下载模型:下载地址

[Hugging Face — Qwen3.5-9B-GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/main?utm_source=chatgpt.com)

放到"backend\models\Qwen3.5-9B-Q4_K_M.gguf"

3、可以编写你想要的系统提示词到：`backend/memory/system_prompt.txt`。该目录和文件会在首次启动时自动创建；程序只读取这个文件里的内容，不在代码中保存或覆盖默认提示词。文件为空时系统提示词也就是空字符串。

网页会话保存在 `backend/memory/session.json`，后端启动时也会自动创建缺失的目录和文件。

4、如果模型运行加载不成功可以参考"backend\wheels\llama-cpp-python CUDA 13.2 源码编译.md"，需要重新编译本机对应的环境，我没有找到我对应的llama_cpp_python这个是我重新编译出来的。（文档里有我本机相关的编译配置）

5、可以在网页设置中直接上传其他 GGUF 模型，也可以把文件放入 `backend\models`（便携版放入 `models\`）后选择并热切换。上传完成前会校验 GGUF 结构、元数据、聊天模板、量化类型、对齐方式和每个张量的完整数据范围，并用 llama.cpp 的轻量词表模式确认当前运行库可以加载该架构。分片模型可一次选择全部分片自动依次上传；只有全部分片齐全后才允许切换。支持不同模型架构和量化版本，但文件必须真正能被当前 llama.cpp 加载，`.safetensors`、`.bin` 等格式不能只改扩展名后使用。



在 Windows 上双击 start-chat.cmd，等模型加载完成后打开 http://127.0.0.1:19357 。按 Ctrl+C 结束服务并释放显存。若服务已经在运行，直接打开网址即可。

脚本优先使用本机 models_cu132 环境，找不到时使用 PATH 中的 Python。需要安装 llama-cpp-python，模型文件为 backend/models/Qwen3.5-9B-Q4_K_M.gguf。前端首次构建需要 Node.js 和 npm。命令行聊天仍可用 python backend/main.py 启动，避免同时加载两份模型。

## 使用

- Enter 发送，Shift + Enter 换行。点击方形按钮停止输出。
- 设置可修改温度和最大输出长度，下一次生成时生效。
- 设置中的“系统提示词”会直接读取并保存到 `backend/memory/system_prompt.txt`，保存后下一条消息立即使用新提示词，不需要重启服务；留空保存表示不发送系统提示词。
- 同时只处理一个推理请求。默认上下文窗口为 32,768 tokens，K/V 缓存使用 Q8_0。显存不足时可在网页设置或 `config.json` 中调低上下文窗口，重启后生效。
- 网页和命令行都会按模型聊天模板计算输入长度，为回复预留空间。放不下时保留尽量多的近期完整原文，并把较早的完整消息段整理成结构化记忆卡。每张卡分别记录摘要、事实、偏好、承诺、约束、未解决事项和不宜改写的短原文；新段只生成新卡，不重写已有卡。历史记忆总预算由 `memory_tokens` 控制，默认 2048；超过预算时优先合并相邻的同层旧卡。单张卡的生成上限由 `summary_tokens` 控制，默认 768。模型生成的卡片仍可能遗漏细节；单条消息过长时仍需拆分。
- 第一次超出窗口时不会等待模型整理历史：程序先立即生成一张不调用模型的抽取式临时卡，让本轮回答马上开始；回答释放推理锁后，后台任务再把临时卡细化成正式结构卡。下一次请求会校验前缀并自动命中细化结果，替换会话里保存的临时卡。后台任务只在没有前台生成时运行；如果新消息遇到正在流式生成的后台卡，会通知后台取消，后台在下一个 token 边界关闭生成器并释放推理锁，前台随即接管。未写完的半张卡不会保存，原临时卡仍然有效，并会在本轮回答结束后重新排队。服务重启后，尚未细化的临时卡也会在下一次请求时重新进入后台整理队列。
- 临时摘录卡也严格遵守 MEMORY_TOKENS：空间不足时会先确定性地合并相邻旧卡或临时卡，不会因为连续打断后台任务而让记忆工作集无限增长。后台每完成一张卡或一次有效的预算合并，就会更新缓存并原子写回对应会话文件；即使浏览器稍后保存了旧的待细化状态，后端也会用缓存中的新卡覆盖回来。尚未合并的中间卡如果暂时超出预算，会保存在独立的 `checkpoint_cards` 续跑字段中，正常提示仍只使用预算内的安全卡。会话写入使用 `count → finalized → pending → revision` 的单调新旧检查，旧任务或旧页面不能再用更小的覆盖范围、更晚的中间状态或更多的待细化卡覆盖新记忆；同一对话出现更长的历史前缀时，旧后台任务也会被取消。删除网页会话或执行命令行 `/clear` 会取消对应后台任务、立即释放排队任务保存的原文和派生卡副本，并清除缓存。前台抢占或服务重启后，已经完成并落盘的卡片都会保留，后续只需继续整理尚未完成的部分。
- 网页把结构化记忆卡与原始消息一起保存在对应会话中。每张卡都保存原始消息范围和 SHA-256 摘要，只有原始消息前缀完全一致时才会复用；旧版单段滚动摘要会自动迁移为一张兼容卡。命令行的记忆卡只保留到退出或 /clear。
- 所有会话以明文保存在 backend/memory/session.json。连接同一后端的浏览器共享记录，刷新页面可同步。删除对话也会从后端删除。备份时请妥善保管此文件。
- 新版首次加载时自动导入当前浏览器、当前地址下的旧记录，成功后清除旧的 local-chats。主题和生成参数仍保存在浏览器中。

## 路径与端口

运行参数只保存在开发环境的 `backend/config/config.json` 或便携版的 `data/config.json`，包括 `host`、`port`、`frontend_port`、`model`、`context_size`、`summary_tokens` 和 `memory_tokens`。配置定义与加载逻辑位于 `backend/config/config.py`。文件缺失、字段不全、未知字段、空文件或非法取值都会在启动时直接报错；这些参数可以在前端设置中修改。模型切换和记忆参数即时生效，网络、上下文窗口等需要重启的配置会显示提示。

默认情况下后端提供 `/api`，并在 Vite 未运行且缺少依赖时自动执行一次 `npm ci`，然后拉起 Vite；端口就绪后访问 19357 会跳转到 http://localhost:5173。设置 `LOCAL_CHAT_SERVE_FRONTEND=1` 后，后端直接提供 `frontend/dist` 页面，不再启动 Vite。如果前端启动失败，后端终端会打印原因，根路径返回 503 而不会跳转到不可用的地址。结束后端时会同时关闭它启动的前端进程树。

## 开发

在项目根目录下用现有 Python 环境执行 python backend/server.py。需要单独调试前端并使用热更新时，可另开终端执行以下命令，使用 Vite 的本地开发地址；`/api` 请求会转发到 19357 端口。未设置 `LOCAL_CHAT_SERVE_FRONTEND` 时，后端通常已经自动启动了同一个开发服务器，会直接复用它，不需要重复执行。

```powershell
cd frontend
npm ci
npm run dev
```

修改前端后有三种让页面更新的方式：开发时打开 http://localhost:5173（改源码保存即热更新，/api 自动转发）；执行 npm run build 生成一次静态文件；或执行 npm run watch 让它在你保存时自动重建 dist，19357 刷新即可看到。

设置 `LOCAL_CHAT_SERVE_FRONTEND=1` 并由后端直接提供静态页面时，修改前端后需要先执行 `npm run build`；便携包在打包阶段已经完成构建。

[桌面预览](docs/desktop.png) · [移动端预览](docs/mobile.png)

## Windows 便携打包

在已配置好 Python 环境、npm 和 CUDA Toolkit 的 Windows 构建机上执行：

```powershell
.\pack-windows.ps1
```

脚本会用 Vite 构建前端、用 Nuitka `--standalone` 将后端编译为原生 `LocalChat.exe`，并在 `release\LocalChat-Windows-x64` 生成完整便携目录。默认使用 `models_cu132` 环境和 CUDA 13.2；路径不同时可通过 `-PythonEnv`、`-CudaBin` 指定：

```powershell
.\pack-windows.ps1 -PythonEnv "D:\envs\models" -CudaBin "C:\CUDA\v13.2\bin\x64"
```

生成目录把编译程序、静态前端、可写数据和模型分开存放：

```text
release\LocalChat-Windows-x64\
├─ app\           Nuitka 编译后的 LocalChat.exe 和运行库
├─ frontend\dist  Vite 构建后的静态前端
├─ data\          session.json 与 system_prompt.txt
├─ models\        GGUF 模型
├─ runtime\cuda   CUDA 运行库
└─ start-chat.cmd
```

`app\` 中不会附带后端 `.py` 源文件。目标电脑不需要安装 Python、Node.js、Visual Studio 或 CUDA Toolkit，但 NVIDIA 版本仍需要兼容 CUDA 13 的显卡和驱动。打包不会复制当前用户的会话或提示词；首次运行会在 `data\` 中创建空的 `system_prompt.txt` 和 `session.json`。

可通过环境变量覆盖运行时配置：

- `LOCAL_CHAT_MODEL_PATH`：使用其他位置的 GGUF 模型。
- `LOCAL_CHAT_DATA_DIR`：把会话和提示词保存到其他可写目录。
- `LOCAL_CHAT_ROOT`：指定便携包的资源根目录，启动脚本会自动设置。
- `LOCAL_CHAT_SERVE_FRONTEND=1`：由后端直接提供 `frontend/dist`，不启动 Vite。
- `LOCAL_CHAT_OPEN_BROWSER=1`：服务就绪后自动打开浏览器。
