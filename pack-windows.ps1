param(
    [string]$PythonEnv = "D:\software\Miniconda\envs\models_cu132",
    [string]$CudaBin = "C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.2\bin\x64",
    [string]$Output = "",
    [switch]$SkipFrontendBuild,
    [switch]$SkipBackendBuild
)

$ErrorActionPreference = "Stop"
$projectRoot = $PSScriptRoot
$releaseRoot = Join-Path $projectRoot "release"
if (-not $Output) {
    $Output = Join-Path $releaseRoot "LocalChat-Windows-x64"
}

$pythonExe = Join-Path $PythonEnv "python.exe"
$configSource = Join-Path $projectRoot "backend\config\config.json"
$modelDirectory = Join-Path $projectRoot "backend\models\LLM"
$embeddingDirectory = Join-Path $projectRoot "backend\models\Embedding"
$frontendDist = Join-Path $projectRoot "frontend\dist"
$nuitkaRoot = Join-Path $projectRoot "build\nuitka"
$nuitkaDist = Join-Path $nuitkaRoot "main.dist"
foreach ($required in @($pythonExe, $configSource,
        (Join-Path $embeddingDirectory "model_quantized.onnx"),
        (Join-Path $embeddingDirectory "tokenizer.json"))) {
    if (-not (Test-Path -LiteralPath $required)) {
        throw "缺少打包源文件：$required"
    }
}
$runtimeConfig = Get-Content -LiteralPath $configSource -Raw -Encoding UTF8 | ConvertFrom-Json
$configuredModel = [string]$runtimeConfig.model
$modelSource = Join-Path $modelDirectory $configuredModel
if (-not $configuredModel -or -not (Test-Path -LiteralPath $modelSource -PathType Leaf)) {
    throw "当前 config.json 指定的模型不存在：$modelSource"
}

$cudaDlls = @(
    "cublas64_13.dll",
    "cublasLt64_13.dll",
    "cudart64_13.dll",
    "nvrtc64_130_0.dll",
    "nvrtc-builtins64_132.dll"
)
foreach ($dll in $cudaDlls) {
    $source = Join-Path $CudaBin $dll
    if (-not (Test-Path -LiteralPath $source)) {
        throw "缺少 CUDA 运行库：$source"
    }
}

if (-not $SkipFrontendBuild) {
    Push-Location (Join-Path $projectRoot "frontend")
    try {
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) {
            throw "前端构建失败"
        }
    }
    finally {
        Pop-Location
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $frontendDist "index.html"))) {
    throw "缺少 frontend/dist/index.html，请先构建前端"
}

if (-not $SkipBackendBuild) {
    & $pythonExe -m nuitka --version
    if ($LASTEXITCODE -ne 0) {
        throw "当前 Python 环境未安装 Nuitka"
    }
    New-Item -ItemType Directory -Path $nuitkaRoot -Force | Out-Null
    $sitePackages = Join-Path $PythonEnv "Lib\site-packages"
    $llamaDataArg = "--include-data-dir=" +
        (Join-Path $sitePackages "llama_cpp\lib") + "=llama_cpp\lib"
    $env:PYTHONUTF8 = "1"
    & $pythonExe -m nuitka `
        --standalone `
        --assume-yes-for-downloads `
        --remove-output `
        --output-dir=$nuitkaRoot `
        --output-filename=LocalChat.exe `
        --include-package=llama_cpp `
        --include-package-data=llama_cpp `
        $llamaDataArg `
        --include-package=numpy `
        --include-distribution-metadata=qdrant-client `
        --include-package-data=onnxruntime `
        --include-package-data=certifi `
        --include-package=jinja2 `
        --include-package=markupsafe `
        --include-package=diskcache `
        --include-package=typing_extensions `
        (Join-Path $projectRoot "backend\main.py")
    if ($LASTEXITCODE -ne 0) {
        throw "后端 Nuitka 编译失败"
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $nuitkaDist "LocalChat.exe"))) {
    throw "缺少编译后的后端：$nuitkaDist\LocalChat.exe"
}

New-Item -ItemType Directory -Path $releaseRoot -Force | Out-Null
$staging = Join-Path $releaseRoot (".building-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $staging -Force | Out-Null

try {
    $app = Join-Path $staging "app"
    $data = Join-Path $staging "data"
    $models = Join-Path $staging "models"
    $frontend = Join-Path $staging "frontend"
    foreach ($dir in @($app, $data, $models, $frontend)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }

    Copy-Item -Path (Join-Path $nuitkaDist "*") -Destination $app -Recurse -Force
    Copy-Item -LiteralPath $frontendDist -Destination $frontend -Recurse -Force
    Copy-Item -LiteralPath $embeddingDirectory -Destination (Join-Path $staging "models-embedding") -Recurse
    foreach ($modelFile in (Get-ChildItem -LiteralPath $modelDirectory -File |
                            Where-Object { $_.Extension -ieq ".gguf" })) {
        Copy-Item -LiteralPath $modelFile.FullName -Destination $models -Force
    }
    Copy-Item -LiteralPath $configSource `
        -Destination (Join-Path $data "config.json") -Force
    foreach ($dll in $cudaDlls) {
        Copy-Item -LiteralPath (Join-Path $CudaBin $dll) `
            -Destination (Join-Path $app $dll) -Force
    }
    Copy-Item -LiteralPath (Join-Path $projectRoot "packaging\start-chat.cmd") `
        -Destination (Join-Path $staging "start-chat.cmd") -Force
    Copy-Item -LiteralPath (Join-Path $projectRoot "packaging\README-Windows.txt") `
        -Destination (Join-Path $staging "使用说明.txt") -Force
    $sourceFiles = @(Get-ChildItem -LiteralPath $app -Recurse -File -Filter "*.py")
    if ($sourceFiles.Count -gt 0) {
        throw "编译产物中仍包含 Python 源文件：$($sourceFiles[0].FullName)"
    }

    $check = [System.Diagnostics.ProcessStartInfo]::new()
    $check.FileName = Join-Path $app "LocalChat.exe"
    $check.Arguments = "--check-knowledge"
    $check.WorkingDirectory = $staging
    $check.UseShellExecute = $false
    $check.CreateNoWindow = $true
    $check.EnvironmentVariables["LOCAL_CHAT_ROOT"] = $staging
    $check.EnvironmentVariables["PATH"] = "$app;$env:SystemRoot\System32;$env:SystemRoot"
    $check.EnvironmentVariables["HF_HUB_OFFLINE"] = "1"
    $process = [System.Diagnostics.Process]::Start($check)
    if (-not $process.WaitForExit(120000) -or $process.ExitCode -ne 0) {
        throw "知识库离线自检失败，停止发布"
    }
    $resolvedOutput = [System.IO.Path]::GetFullPath($Output)
    $resolvedRelease = [System.IO.Path]::GetFullPath($releaseRoot)
    if (Test-Path -LiteralPath $resolvedOutput) {
        if (-not $resolvedOutput.StartsWith(
                $resolvedRelease + [System.IO.Path]::DirectorySeparatorChar,
                [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "拒绝删除发布目录之外的路径：$resolvedOutput"
        }
        Remove-Item -LiteralPath $resolvedOutput -Recurse -Force
    }
    Move-Item -LiteralPath $staging -Destination $resolvedOutput
    Write-Host "打包完成：$resolvedOutput"
}
catch {
    if (Test-Path -LiteralPath $staging) {
        Remove-Item -LiteralPath $staging -Recurse -Force
    }
    throw
}
