# Deploy termite_bringup + docker/scripts/tools to Jetson, check systemd units, then build the package.
# Usage (repo root): powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1
param(
    [switch]$SkipBuild,
    [string]$Jetson = 'chl@chl-desktop.local'
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot

Write-Host '[1/4] package + sync ros2 sources'
# 不要直接 scp -r：容器以 root 跑过之后，__pycache__/*.pyc 属 root，
# scp 覆盖会被拒绝，还可能只同步一半。用 tar 排除缓存，整包原子替换。
$tarPath = Join-Path ([System.IO.Path]::GetTempPath()) ("termite_src_{0}.tar.gz" -f $PID)
& tar --exclude=__pycache__ --exclude=*.pyc --exclude=.pytest_cache `
    -czf $tarPath -C (Join-Path $Repo 'ros2_ws\src') termite_bringup termite_interfaces
if ($LASTEXITCODE -ne 0) { throw 'tar 打包 ros2 源码失败' }
scp -o BatchMode=yes $tarPath "${Jetson}:/tmp/termite_src.tar.gz"
if ($LASTEXITCODE -ne 0) { throw 'scp 源码包失败' }
ssh -o BatchMode=yes $Jetson 'find ~/ros2_ws/src/termite_bringup ~/ros2_ws/src/termite_interfaces -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null; tar -xzf /tmp/termite_src.tar.gz -C ~/ros2_ws/src; rm -f /tmp/termite_src.tar.gz'
if ($LASTEXITCODE -ne 0) { throw '远端解包源码失败' }
Remove-Item $tarPath -Force -ErrorAction SilentlyContinue

Write-Host '[2/4] sync docker / scripts / offline wheel'
# 不要用一次 scp 传几十个文件：Windows OpenSSH 偶发把某个文件截断一字节（health.sh 两次中招）。
# 统一打 tar 包后 scp + 远端原子解包，避免半截文件。
$stage = Join-Path ([System.IO.Path]::GetTempPath()) ("termite_sync_{0}" -f $PID)
$stageDocker = Join-Path $stage 'docker'
$stageScripts = Join-Path $stage 'scripts'
$stageVendor = Join-Path $stage 'vendor'
$stageTools = Join-Path $stage 'tools'
New-Item -ItemType Directory -Path $stageDocker, $stageScripts, $stageVendor, $stageTools -Force | Out-Null

$dockerFiles = Get-ChildItem "$Repo\docker" -File | Where-Object { $_.Name -in @('entrypoint.sh', 'fixes.sh', 'compose.yaml', 'Dockerfile', 'nav2.Dockerfile', 'foxglove.Dockerfile', 'rrc_guard.py', 'cyclonedds_docker0.xml') }
Copy-Item -Path $dockerFiles.FullName -Destination $stageDocker -Force

$scriptFiles = Get-ChildItem "$Repo\scripts" -File | Where-Object { $_.Extension -in @('.sh', '.service', '.timer', '.rules') }
Copy-Item -Path $scriptFiles.FullName -Destination $stageScripts -Force

# 宿主机工具（K230 脉冲捕获/探针、延迟探针）：容器挂载 /home/chl/ros2_ws -> /root/ros2_ws
foreach ($name in @('k230_pulse_capture.py', 'k230_pulse_probe.py', 'latency_probe.py',
                     'radar_observe.py', 'analyze_static_bag.py', 'replay_check.py',
                     'bench_detector.py')) {
    $srcTool = Join-Path $Repo "tools\$name"
    if (Test-Path $srcTool) {
        Copy-Item -Path $srcTool -Destination $stageTools -Force
    } else {
        Write-Host "  (missing tools\$name, skip)"
    }
}

$wheels = Get-ChildItem "$Repo\.cache" -Filter '*.whl' -File -ErrorAction SilentlyContinue
if ($wheels) {
    Copy-Item -Path $wheels.FullName -Destination $stageVendor -Force
} else {
    Write-Host '  (no wheel in .cache, skip offline packages)'
}

$syncTar = Join-Path ([System.IO.Path]::GetTempPath()) ("termite_rover_sync_{0}.tar.gz" -f $PID)
# 在 PC 侧把文本统一成 LF（不要在远端用 sed 's/\r$//'：Jetson 的 sed 会把 \r 当字母 r，
# 把行尾的 r 删掉，2026-12-17 曾把 health.sh 的 TransformListener 截成 TransformListene）
foreach ($dir in @($stageDocker, $stageScripts, $stageTools)) {
    Get-ChildItem $dir -Recurse -File | ForEach-Object {
        $text = [System.IO.File]::ReadAllText($_.FullName, [System.Text.Encoding]::UTF8)
        $text = $text.Replace("`r`n", "`n").Replace("`r", "`n")
        [System.IO.File]::WriteAllText($_.FullName, $text, (New-Object System.Text.UTF8Encoding($false)))
    }
}
& tar -czf $syncTar -C $stage docker scripts vendor tools
if ($LASTEXITCODE -ne 0) { throw 'tar 打包同步文件失败' }
scp -o BatchMode=yes $syncTar "${Jetson}:/tmp/termite_rover_sync.tar.gz"
if ($LASTEXITCODE -ne 0) { throw 'scp 同步包失败' }
ssh -o BatchMode=yes $Jetson 'rm -rf /tmp/termite_sync_stage && mkdir -p /tmp/termite_sync_stage ~/termite-rover/docker ~/termite-rover/scripts ~/ros2_ws/vendor ~/ros2_ws/tools && tar -xzf /tmp/termite_rover_sync.tar.gz -C /tmp/termite_sync_stage && cp -a /tmp/termite_sync_stage/docker/. ~/termite-rover/docker/ && cp -a /tmp/termite_sync_stage/scripts/. ~/termite-rover/scripts/ && if [ -d /tmp/termite_sync_stage/vendor ]; then cp -a /tmp/termite_sync_stage/vendor/. ~/ros2_ws/vendor/; fi && if [ -d /tmp/termite_sync_stage/tools ]; then cp -a /tmp/termite_sync_stage/tools/. ~/ros2_ws/tools/; fi && rm -rf /tmp/termite_sync_stage /tmp/termite_rover_sync.tar.gz && chmod +x ~/termite-rover/docker/*.sh ~/termite-rover/scripts/*.sh'
if ($LASTEXITCODE -ne 0) { throw '远端解包同步文件失败' }
Remove-Item $syncTar -Force -ErrorAction SilentlyContinue
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue

Write-Host '[2b/4] check systemd units'
$unitScript = @(
    'changed=""',
    'for u in termite-watchdog.service termite-watchdog.timer termite-k230-pulse.service; do',
    '  if ! cmp -s ~/termite-rover/scripts/$u /etc/systemd/system/$u; then changed="$changed $u"; fi',
    'done',
    'if [ -n "$changed" ]; then echo "CHANGED:$changed"; else echo OK; fi'
) -join "`n"
$unitCheck = $unitScript | ssh -o BatchMode=yes $Jetson "tr -d '\r' | bash -s"
if ($LASTEXITCODE -ne 0) { throw '检查 systemd 单元失败' }
if ($unitCheck -match '^CHANGED:(.*)$') {
    $changedUnits = $Matches[1].Trim()
    $installScript = @(
        'if sudo -n true 2>/dev/null; then',
        '  for u in termite-watchdog.service termite-watchdog.timer termite-k230-pulse.service; do',
        '    sudo -n cp ~/termite-rover/scripts/$u /etc/systemd/system/$u',
        '  done',
        '  sudo -n systemctl daemon-reload',
        '  echo INSTALLED',
        'else',
        '  echo NEED_SUDO',
        'fi'
    ) -join "`n"
    $installRes = $installScript | ssh -o BatchMode=yes $Jetson "tr -d '\r' | bash -s"
    if ($installRes -match 'INSTALLED') {
        Write-Host "  systemd 单元已更新（daemon-reload）：$changedUnits"
    } else {
        Write-Host "  systemd 单元有变化但 sudo 需要密码：$changedUnits"
        Write-Host "  请手动执行：ssh $Jetson 'sudo cp ~/termite-rover/scripts/termite-watchdog.service ~/termite-rover/scripts/termite-watchdog.timer ~/termite-rover/scripts/termite-k230-pulse.service /etc/systemd/system/ && sudo systemctl daemon-reload'"
    }
} else {
    Write-Host '  systemd 单元一致'
}

if (-not $SkipBuild) {
    Write-Host '[3/4] colcon build termite_interfaces + termite_bringup'
    $buildCmd = "docker exec termite_ros2 bash -lc 'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && cd /root/ros2_ws && colcon build --packages-select termite_interfaces termite_bringup --symlink-install'"
    ssh -o BatchMode=yes $Jetson $buildCmd
    if ($LASTEXITCODE -ne 0) { throw "colcon build 失败（exit=$LASTEXITCODE）" }
} else {
    Write-Host '[3/4] build skipped'
}

Write-Host '[4/4] done'
