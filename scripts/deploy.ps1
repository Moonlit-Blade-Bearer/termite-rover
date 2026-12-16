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
ssh -o BatchMode=yes $Jetson 'mkdir -p ~/termite-rover/docker ~/termite-rover/scripts ~/ros2_ws/vendor'

$dockerFiles = Get-ChildItem "$Repo\docker" -File | Where-Object { $_.Name -in @('entrypoint.sh', 'fixes.sh', 'compose.yaml', 'Dockerfile', 'nav2.Dockerfile', 'foxglove.Dockerfile', 'rrc_guard.py') }
scp -o BatchMode=yes $dockerFiles.FullName "${Jetson}:~/termite-rover/docker/"

$scriptFiles = Get-ChildItem "$Repo\scripts" -File | Where-Object { $_.Extension -in @('.sh', '.service', '.timer', '.rules') }
scp -o BatchMode=yes $scriptFiles.FullName "${Jetson}:~/termite-rover/scripts/"

$wheels = Get-ChildItem "$Repo\.cache" -Filter '*.whl' -File -ErrorAction SilentlyContinue
if ($wheels) {
    scp -o BatchMode=yes $wheels.FullName "${Jetson}:~/ros2_ws/vendor/"
} else {
    Write-Host '  (no wheel in .cache, skip offline packages)'
}

ssh -o BatchMode=yes $Jetson 'sed -i "s/\r$//" ~/termite-rover/docker/*.sh ~/termite-rover/scripts/*.sh; chmod +x ~/termite-rover/docker/*.sh ~/termite-rover/scripts/*.sh'

if (-not $SkipBuild) {
    Write-Host '[3/4] colcon build termite_bringup'
    $buildCmd = "docker exec termite_ros2 bash -lc 'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && cd /root/ros2_ws && colcon build --packages-select termite_bringup --symlink-install'"
    ssh -o BatchMode=yes $Jetson $buildCmd
} else {
    Write-Host '[3/4] build skipped'
}

Write-Host '[4/4] done'
