param(
    [string]$RunId = $env:DBAGENT_DIAG_RUN_ID,
    [string]$PythonPath = '.venv-v12\Scripts\python.exe',
    [ValidateRange(1, 65535)][int]$ApiPort = 8003,
    [ValidateRange(1, 65535)][int]$UiPort = 8501
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = if ([System.IO.Path]::IsPathRooted($PythonPath)) { $PythonPath } else { Join-Path $root $PythonPath }

function Wait-WebService($process, [string]$url) {
    $deadline = (Get-Date).AddSeconds(35)
    while ((Get-Date) -lt $deadline) {
        $process.Refresh()
        if ($process.HasExited) { throw "服务提前退出，请检查启动输出。$url" }
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
            if ($response.StatusCode -eq 200) { return $response }
        } catch {
            Start-Sleep -Milliseconds 400
        }
    }
    throw "等待服务启动超时。$url"
}

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw '找不到 V1.2 的 Python，请先按 README 创建环境，或传入 -PythonPath。' }
if (-not $env:DEEPSEEK_API_KEY) { throw '请先在这个 PowerShell 窗口设置 DEEPSEEK_API_KEY。' }
if ($ApiPort -eq $UiPort) { throw 'API 与界面需要不同端口。' }
if ($RunId -cnotmatch '^[0-9]{8}T[0-9]{12}Z$') { throw '请用 -RunId 传入已完成的实验运行编号。' }

$run = Join-Path $root "db_perf_v10\runs\$RunId"
$needed = @(
    'api_v10\main.py', 'graph_v06\rag_agent_v10.py', 'graph_v06\extra_tools.py',
    'experiments_db.py', 'add_tool.py'
) | ForEach-Object { Join-Path $root $_ }
$needed = @($needed) + @(
    (Join-Path $run 'benchmark.json'),
    (Join-Path $run 'data\1000000\without_index.sqlite3'),
    (Join-Path $run 'data\1000000\with_index.sqlite3')
)
foreach ($path in $needed) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "缺少项目或实验文件：$path" }
}

foreach ($port in @($ApiPort, $UiPort)) {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
    try { $listener.Start() }
    catch { throw "本机端口 $port 已占用。请关闭旧服务，或指定其他端口。" }
    finally { $listener.Stop() }
}

$api = $null
$ui = $null
$key = $env:DEEPSEEK_API_KEY
$previousRunId = $env:DBAGENT_DIAG_RUN_ID
$previousTrace = $env:DBAGENT_TRACE_FILE
$previousUrl = $env:DBAGENT_API_URL
try {
    $env:DBAGENT_DIAG_RUN_ID = $RunId
    $env:DBAGENT_TRACE_FILE = Join-Path $root 'logs\traces_v12.jsonl'
    $env:DBAGENT_API_URL = "http://127.0.0.1:$ApiPort"
    $api = Start-Process -FilePath $python -WorkingDirectory $root -PassThru -NoNewWindow -ArgumentList @(
        '-m', 'uvicorn', 'api_v12.main:app', '--host', '127.0.0.1', '--port', "$ApiPort", '--no-proxy-headers'
    )
    $health = Wait-WebService $api "$env:DBAGENT_API_URL/health"
    if (-not ($health.Content | ConvertFrom-Json).chat_ready) { throw 'API 已启动，但对话模型尚未就绪。' }

    $env:DEEPSEEK_API_KEY = $null
    try {
        $ui = Start-Process -FilePath $python -WorkingDirectory $root -PassThru -NoNewWindow -ArgumentList @(
            '-m', 'streamlit', 'run', 'streamlit_app.py', '--server.address', '127.0.0.1',
            '--server.port', "$UiPort", '--server.headless', 'true', '--browser.gatherUsageStats', 'false'
        )
    } finally {
        $env:DEEPSEEK_API_KEY = $key
    }
    $null = Wait-WebService $ui "http://127.0.0.1:$UiPort/_stcore/health"
    Write-Host "DBAgent 界面 http://127.0.0.1:$UiPort"
    Write-Host '按 Ctrl+C 停止两个进程。'
    while ($true) {
        $api.Refresh()
        $ui.Refresh()
        if ($api.HasExited -or $ui.HasExited) { throw '有进程退出，请检查启动输出。' }
        Start-Sleep -Seconds 1
    }
} finally {
    foreach ($process in @($ui, $api)) {
        if ($null -ne $process -and -not $process.HasExited) {
            try { $process.Kill() } catch { Write-Warning '进程已退出或无法停止。' }
        }
    }
    $env:DEEPSEEK_API_KEY = $key
    $env:DBAGENT_DIAG_RUN_ID = $previousRunId
    $env:DBAGENT_TRACE_FILE = $previousTrace
    $env:DBAGENT_API_URL = $previousUrl
}
