# Local Chat

## 本地 PDF 知识库

本地 PDF 知识库需要 CPython 3.12 或更高版本。它使用独立于聊天推理的依赖集；在源码环境中执行
`python -m pip install -r backend/requirements-knowledge.txt` 安装。运行
`python backend/main.py --check-knowledge` 可在临时目录验证导入、持久化及检索。
源码从 `backend/models/Embedding/` 加载中文 BGE 模型，从 `backend/models/LLM/` 加载聊天模型。发布版分别位于 `models/embedding/` 和 `models/LLM/`。

点击右上角书本图标，新建或选择知识库，上传带文字层的 PDF。单份上限为 20 MB、500 页及 5000 个片段。
可按文件名搜索、预览、重命名、替换或删除文档。新文档保留 PDF 原件，旧文档可查看提取的片段。刷新后重新选择知识库。
Qdrant Local 按库保存向量，SQLite 保存原文片段和 FTS5 索引，两路结果按倒数排名融合，最多返回四段。
退出程序后，备份整个 `knowledge/` 即可保留文档数据库 `documents.db` 和向量目录 `Qdrant_local_store/`。对话记忆另存于 `SQLite_store/memory.db`。源码数据目录为 `backend/memory_knowledge_store`，发布版为 `data`。

新建库用 `POST /api/knowledge`，JSON 请求体为 `{"action":"create","name":"资料"}`。
将返回的 `base` 用于 `POST /api/knowledge/upload?base=<ID>&name=sample.pdf`，请求类型为 `application/pdf`，正文直接传 PDF 二进制。中文文件名需 URL 编码。

1、先参考backend\wheels\llama-cpp-python CUDA 13.2 源码编译.md，看一下自己的环境是否符合,n卡驱动支持cuda=13.2

2、先去下载模型:下载地址

[Hugging Face — Qwen3.5-9B-GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/main?utm_source=chatgpt.com)

放到"backend\models\LLM\Qwen3.5-9B-Q4_K_M.gguf"

3、在「设置 → 对话」中编辑系统提示词，保存后下一条消息生效。

网页会话和记忆统一保存到 `backend/memory_knowledge_store/SQLite_store/memory.db`。首次启动发现旧 `session.json` 时会校验并一次性导入。此后只读写 SQLite，删除会话后重启不会重复导入。

会话列表使用 `sessions`，原文按顺序写入 `messages`，压缩记忆卡及检查点存放在 `memory_cards`。工作记忆与手动长期记忆共用 `notes`，按会话 ID 区分，空范围表示全局。自动记忆使用 `learned`，归档消息检索使用 `lookup`。

4、如果模型运行加载不成功可以参考"backend\wheels\llama-cpp-python CUDA 13.2 源码编译.md"，需要重新编译本机对应的环境，我没有找到我对应的llama_cpp_python这个是我重新编译出来的。（文档里有我本机相关的编译配置）

5、可以在网页设置中直接上传其他 GGUF 模型，也可以把文件放入 `backend\models\LLM`（便携版放入 `models\`）后选择并热切换。上传完成前会校验 GGUF 结构、元数据、聊天模板、量化类型、对齐方式和每个张量的完整数据范围，并用 llama.cpp 的轻量词表模式确认当前运行库可以加载该架构。分片模型可一次选择全部分片自动依次上传；只有全部分片齐全后才允许切换。分片未选全时，已上传的部分仍会显示在列表中，再次选择包含缺失分片的文件即可补齐。支持不同模型架构和量化版本，但文件必须真正能被当前 llama.cpp 加载，`.safetensors`、`.bin` 等格式不能只改扩展名后使用。



在 Windows 上双击 start-chat.cmd，等模型加载完成后打开 http://127.0.0.1:19357 。按 Ctrl+C 结束服务并释放显存。若服务已经在运行，直接打开网址即可。

脚本优先使用本机 models_cu132 环境，找不到时使用 PATH 中的 Python。需要安装 llama-cpp-python，模型文件为 backend/models/LLM/Qwen3.5-9B-Q4_K_M.gguf。前端首次构建需要 Node.js 和 npm。命令行聊天仍可用 python backend/config/server.py 启动，避免同时加载两份模型。

## 使用

- Enter 发送，Shift + Enter 换行。点击方形按钮停止输出。
- 设置可修改温度和最大输出长度，下一次生成时生效。
- 网页与命令行共享 `SQLite_store/memory.db` 中的 `settings` 表的 `system_prompt` 记录。首次初始化时读取旧的 `system_prompt.txt`，此后以数据库为准。留空保存可以清除提示词。
- 同时只处理一个推理请求。默认上下文窗口为 32,768 tokens，K/V 缓存使用 Q8_0。显存不足时可在网页设置或 `config.json` 中调低上下文窗口，重启后生效。
- 网页和命令行都会按模型聊天模板计算输入长度，为回复预留空间。放不下时保留尽量多的近期完整原文，并把较早的完整消息段整理成结构化记忆卡。每张卡分别记录摘要、事实、偏好、承诺、约束、未解决事项和不宜改写的短原文；新段只生成新卡，不重写已有卡。历史记忆总预算由 `memory_tokens` 控制，默认 4096；超过预算时优先合并相邻的同层旧卡。单张卡的生成上限由 `summary_tokens` 控制，默认 768。模型生成的卡片仍可能遗漏细节；单条消息过长时仍需拆分。
- 第一次超出窗口时不会等待模型整理历史：程序先立即生成一张不调用模型的抽取式临时卡，让本轮回答马上开始；回答释放推理锁后，后台任务再把临时卡细化成正式结构卡。下一次请求会校验前缀并自动命中细化结果，替换会话里保存的临时卡。后台任务只在没有前台生成时运行；如果新消息遇到正在流式生成的后台卡，会通知后台取消，后台在下一个 token 边界关闭生成器并释放推理锁，前台随即接管。未写完的半张卡不会保存，原临时卡仍然有效，并会在本轮回答结束后重新排队。服务重启后，尚未细化的临时卡也会在下一次请求时重新进入后台整理队列。
- 临时摘录卡也严格遵守 MEMORY_TOKENS：空间不足时会先确定性地合并相邻旧卡或临时卡，不会因为连续打断后台任务而让记忆工作集无限增长。后台每完成一张卡或一次有效的预算合并，就会更新缓存并原子写回对应会话文件；即使浏览器稍后保存了旧的待细化状态，后端也会用缓存中的新卡覆盖回来。尚未合并的中间卡如果暂时超出预算，会保存在独立的 `checkpoint_cards` 续跑字段中，正常提示仍只使用预算内的安全卡。会话写入使用 `count → finalized → pending → revision` 的单调新旧检查，旧任务或旧页面不能再用更小的覆盖范围、更晚的中间状态或更多的待细化卡覆盖新记忆；同一对话出现更长的历史前缀时，旧后台任务也会被取消。删除网页会话或执行命令行 `/clear` 会取消对应后台任务、立即释放排队任务保存的原文和派生卡副本，并清除缓存。前台抢占或服务重启后，已经完成并落盘的卡片都会保留，后续只需继续整理尚未完成的部分。
- 网页把结构化记忆卡与原始消息一起保存在对应会话中。每张卡都保存原始消息范围和 SHA-256 摘要，只有原始消息前缀完全一致时才会复用；旧版单段滚动摘要会自动迁移为一张兼容卡。命令行的记忆卡只保留到退出或 /clear。
- 所有会话以明文保存在 backend/memory_knowledge_store/SQLite_store/memory.db。连接同一后端的浏览器共享记录，刷新页面可同步。删除对话也会从后端删除。同一对话在多个页面同时写入时使用版本检查，旧页面不会覆盖新内容；发生冲突后刷新页面即可继续。备份时请妥善保管此文件。
- 新版首次加载时自动导入当前浏览器、当前地址下的旧记录，成功后清除旧的 local-chats。主题和生成参数仍保存在浏览器中。

## 路径与端口

运行参数只保存在开发环境的 `backend/config/config.json` 或便携版的 `data/config.json`，包括 `host`、`port`、`frontend_port`、`model`、`context_size`、`summary_tokens` 和 `memory_tokens`。配置定义与加载逻辑位于 `backend/config/config.py`。文件缺失、字段不全、未知字段、空文件或非法取值都会在启动时直接报错；这些参数可以在前端设置中修改。模型切换和记忆参数即时生效，网络、上下文窗口等需要重启的配置会显示提示。

默认情况下后端提供 `/api`，并在 Vite 未运行且缺少依赖时自动执行一次 `npm ci`，然后拉起 Vite；端口就绪后访问 19357 会跳转到 http://localhost:5173。设置 `LOCAL_CHAT_SERVE_FRONTEND=1` 后，后端直接提供 `frontend/dist` 页面，不再启动 Vite。如果前端启动失败，后端终端会打印原因，根路径返回 503 而不会跳转到不可用的地址。结束后端时会同时关闭它启动的前端进程树。

## 开发

在项目根目录下用现有 Python 环境执行 python backend/main.py。需要单独调试前端并使用热更新时，可另开终端执行以下命令，使用 Vite 的本地开发地址；`/api` 请求会转发到 19357 端口。未设置 `LOCAL_CHAT_SERVE_FRONTEND` 时，后端通常已经自动启动了同一个开发服务器，会直接复用它，不需要重复执行。

```powershell
cd frontend
npm ci
npm run dev
```

修改前端后有三种让页面更新的方式：开发时打开 http://localhost:5173（改源码保存即热更新，/api 自动转发）；执行 npm run build 生成一次静态文件；或执行 npm run watch 让它在你保存时自动重建 dist，19357 刷新即可看到。

设置 `LOCAL_CHAT_SERVE_FRONTEND=1` 并由后端直接提供静态页面时，修改前端后需要先执行 `npm run build`；便携包在打包阶段已经完成构建。

[桌面预览](docs/desktop.png) · [移动端预览](docs/mobile.png)

## Windows 便携打包

在已安装当前运行依赖、npm 和 CUDA Toolkit 的 Windows 构建机上，从项目根目录执行：

```powershell
python tools\build_portable.py
```

脚本会构建当前前端，用 Nuitka `--standalone` 将当前后端编译为原生 `app\LocalChat.exe`，并准备经过 SHA-256 校验的嵌入式 CPython 3.12 运行时、依赖和 CUDA 运行库。随后复制 `frontend/dist`、向量模型、`config.json` 和配置指定的 GGUF 模型到 `release\LocalChat-Portable-x64`。CUDA 工具包不在默认位置时可用 `--cuda-bin` 指定：

```powershell
python tools\build_portable.py --cuda-bin "C:\CUDA\v13.2\bin\x64"
```

发布目录结构：

```text
release\LocalChat-Portable-x64\
├─ app\               Nuitka 编译后的原生后端，入口为 LocalChat.exe
├─ frontend\dist\     当前前端构建产物
├─ runtime\           嵌入式 Python、第三方依赖和 CUDA 运行库
├─ data\              config.json、SQLite_store 和 knowledge
├─ models\LLM\        当前配置的 GGUF 模型
├─ models\embedding\  中文 BGE 模型和分词器
└─ Start-LocalChat.cmd
```

`app\` 不包含项目后端的 `.py` 源文件。目标电脑不需要安装 Python、Node.js、Visual Studio 或 CUDA Toolkit，但需要兼容 CUDA 13 的 NVIDIA 显卡和驱动。打包不会复制当前用户的会话、提示词或知识库；首次运行会在 `data\` 中创建 `SQLite_store/memory.db`。构建结束前会用编译后的 EXE 和受限的 `PATH` 执行一次 `--check-knowledge` 离线自检，失败或发现后端源文件时不会替换已有发布目录。

可通过环境变量覆盖运行时配置：

- `LOCAL_CHAT_MODEL_PATH`：使用其他位置的 GGUF 模型。
- `LOCAL_CHAT_DATA_DIR`：把会话和提示词保存到其他可写目录。
- `LOCAL_CHAT_ROOT`：指定便携包的资源根目录，启动脚本会自动设置。
- `LOCAL_CHAT_SERVE_FRONTEND=1`：由后端直接提供 `frontend/dist`，不启动 Vite。
- `LOCAL_CHAT_OPEN_BROWSER=1`：服务就绪后自动打开浏览器。

## 本地记忆管理

网页打开「设置 → 记忆」，选择范围后输入名称和内容。点击已有条目即可编辑，新建时禁止重名，改名会保留该条目的历史版本。修改在下一次请求时生效。

- 工作记忆仅用于当前网页会话，例如“当前任务”和“已确定的约束”。首次发送消息后可用。服务在内存中缓存，重启后从 SQLite 恢复。删除会话时一并删除。
- 长期记忆可由你手动保存或由本地模型自动提取，例如“回答语言”。同一数据目录下的所有网页会话及命令行共享，删除会话或执行命令行 /clear 不会删除它。需要清除时，请在长期记忆列表里删除。删除条目不会改写已有聊天记录和记忆卡。
- 近期对话保留原文。较早对话仍会生成记忆卡。网页在保存会话时为已归档消息建立 SQLite FTS5 索引，启动时也会检查已有会话。检索按中文相邻双字、英文单词和数字匹配，只从当前会话取回相关原文片段。命令行从本次运行的对话内存中匹配。
- 记忆卡优先占用 memory_tokens（当前 4096），剩余预算由工作记忆、长期记忆和检索摘录共用。预算不足时会跳过放不下的条目。关键词检索可能遗漏同义表达。
- memory.db 位于 SQLite_store。数据库包含明文笔记与历史索引，按服务实例共享，没有独立用户隔离，请勿向不受信任的网络开放服务。备份时请关闭程序并复制整个数据目录。数据库不可用时请先检查文件权限和磁盘空间。

### 自动长期记忆

默认开启。在「设置 → 记忆 → 长期记忆」查看来源、分数和到期日。后台完成后点击刷新。关闭「自动学习与调用」会停止新提取并暂停注入已有自动条目，手动条目继续生效。

- 成功回复后，后台只分析本轮用户本人发来的候选消息（3 至 600 字符），不扫描旧聊天、不以助手回复为依据。前台请求可打断提取，后台随后重试。任务队列在内存中，满 32 条时跳过新任务，服务退出时未完成任务可能丢失。
- 仅接受原文中实际出现的短语，主题包括回答语言、回答风格、称呼、显卡、处理器、内存容量、操作系统、编程语言、开发工具、长期项目、职业、兴趣爱好、计量单位。每轮最多三条。临时请求、问题和常见敏感内容会尽量跳过，规则和模型仍可能误判。
- 本地模型给出重要性分数。低于 70 分不保存，70–79 分保留 30 天，80–89 分保留 90 天，90–100 分保留 180 天。按最近一次确认计时，读取列表或召回时清理过期项。重复确认同值按较高评分加 3 分，上限 100。可在「学习类别、保留时间和召回阈值」调整这三档天数，对新学习或重新确认的记忆生效。
- 同一主题只召回当前值。手动保存的同名长期条目优先且不会自动过期。编辑自动条目后以原名保存即可转为手动。多设备、多项目及不同名称的同义项请手动管理。
- 发送单独一句“忘记我的显卡”可在回复成功后删除该主题的自动条目，也可以在列表中删除。删除长期条目或到期不会清除聊天原文、记忆卡、历史检索索引，也不会禁止你在新消息中再次提供该信息。删除来源会话不会清除跨会话长期记忆。

### 长期记忆召回与版本

- 设置 → 记忆 → 长期记忆可额外添加 20 个类别。删除类别只停止该类别后续提取，不删除已有记忆。规则存于 SQLite 的 settings 表。
- SQLite 保存原文。独立的 Qdrant 内存集合 long_term 在首次查询时使用本地 BGE 建立，后续按变化更新，关闭程序后不单独保留。向量不可用时退回关键词匹配。
- 语义相似度结合关键词覆盖率，默认阈值 0.50，最多召回六条。明确提到名称的条目和称呼、回答语言、回答风格、计量单位优先。当前会话工作记忆单独处理。
- 在记忆列表点击「历史 → 使用此版 → 保存修改」，以当前名称恢复旧内容。恢复的自动条目会成为手动记忆。版本从本次更新开始记录，删除或到期会永久清除该条目的全部版本，没有回收站。
