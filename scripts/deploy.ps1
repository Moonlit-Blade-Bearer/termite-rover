# Deploy termite_bringup + docker scripts to Jetson, then build the package.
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
New-Item -ItemType Directory -Path $stageDocker, $stageScripts, $stageVendor -Force | Out-Null

$dockerFiles = Get-ChildItem "$Repo\docker" -File | Where-Object { $_.Name -in @('entrypoint.sh', 'fixes.sh', 'compose.yaml', 'Dockerfile', 'nav2.Dockerfile', 'foxglove.Dockerfile', 'rrc_guard.py', 'cyclonedds_docker0.xml') }
Copy-Item -Path $dockerFiles.FullName -Destination $stageDocker -Force

$scriptFiles = Get-ChildItem "$Repo\scripts" -File | Where-Object { $_.Extension -in @('.sh', '.service', '.timer', '.rules') }
Copy-Item -Path $scriptFiles.FullName -Destination $stageScripts -Force

$wheels = Get-ChildItem "$Repo\.cache" -Filter '*.whl' -File -ErrorAction SilentlyContinue
if ($wheels) {
    Copy-Item -Path $wheels.FullName -Destination $stageVendor -Force
} else {
    Write-Host '  (no wheel in .cache, skip offline packages)'
}

$syncTar = Join-Path ([System.IO.Path]::GetTempPath()) ("termite_rover_sync_{0}.tar.gz" -f $PID)
# 在 PC 侧把文本统一成 LF（不要在远端用 sed 's/\r$//'：Jetson 的 sed 会把 \r 当字母 r，
# 把行尾的 r 删掉，2026-12-17 曾把 health.sh 的 TransformListener 截成 TransformListene）
foreach ($dir in @($stageDocker, $stageScripts)) {
    Get-ChildItem $dir -Recurse -File | ForEach-Object {
        $text = [System.IO.File]::ReadAllText($_.FullName, [System.Text.Encoding]::UTF8)
        $text = $text.Replace("`r`n", "`n").Replace("`r", "`n")
        [System.IO.File]::WriteAllText($_.FullName, $text, (New-Object System.Text.UTF8Encoding($false)))
    }
}
& tar -czf $syncTar -C $stage docker scripts vendor
if ($LASTEXITCODE -ne 0) { throw 'tar 打包同步文件失败' }
scp -o BatchMode=yes $syncTar "${Jetson}:/tmp/termite_rover_sync.tar.gz"
if ($LASTEXITCODE -ne 0) { throw 'scp 同步包失败' }
ssh -o BatchMode=yes $Jetson 'rm -rf /tmp/termite_sync_stage && mkdir -p /tmp/termite_sync_stage ~/termite-rover/docker ~/termite-rover/scripts ~/ros2_ws/vendor && tar -xzf /tmp/termite_rover_sync.tar.gz -C /tmp/termite_sync_stage && cp -a /tmp/termite_sync_stage/docker/. ~/termite-rover/docker/ && cp -a /tmp/termite_sync_stage/scripts/. ~/termite-rover/scripts/ && if [ -d /tmp/termite_sync_stage/vendor ]; then cp -a /tmp/termite_sync_stage/vendor/. ~/ros2_ws/vendor/; fi && rm -rf /tmp/termite_sync_stage /tmp/termite_rover_sync.tar.gz && chmod +x ~/termite-rover/docker/*.sh ~/termite-rover/scripts/*.sh'
if ($LASTEXITCODE -ne 0) { throw '远端解包同步文件失败' }
Remove-Item $syncTar -Force -ErrorAction SilentlyContinue
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue

if (-not $SkipBuild) {
    Write-Host '[3/4] colcon build termite_interfaces + termite_bringup'
    $buildCmd = "docker exec termite_ros2 bash -lc 'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && cd /root/ros2_ws && colcon build --packages-select termite_interfaces termite_bringup --symlink-install'"
    ssh -o BatchMode=yes $Jetson $buildCmd
    if ($LASTEXITCODE -ne 0) { throw "colcon build 失败（exit=$LASTEXITCODE）" }
} else {
    Write-Host '[3/4] build skipped'
}

Write-Host '[4/4] done'
