# 把 scripts/nav2_offline 下的检查脚本拷到 Jetson，并在独立 termite-nav2 容器里跑一遍。
# 不修改 termite_ros2 容器，不启动真实底盘，不发 /cmd_vel。
# 用法（仓库根目录）：powershell -ExecutionPolicy Bypass -File scripts\nav2_offline\run_on_jetson.ps1
param(
    [string]$Jetson = 'chl@chl-desktop.local',
    [string]$Config = '/root/ros2_ws/src/termite_bringup/config/nav2_params.yaml',
    [string]$MapYaml = '/root/ros2_ws/maps/termite_map.yaml',
    [string]$Phases = 'amcl,planner,costmap'
)

$ErrorActionPreference = 'Stop'
$dir = $PSScriptRoot
$remoteDir = '/tmp/nav2_offline'
$stage = Join-Path ([System.IO.Path]::GetTempPath()) ("nav2_offline_" + $PID)

try {
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    $files = Get-ChildItem $dir -File | Where-Object { $_.Extension -in @('.sh', '.py') }
    if (-not $files) { throw "no scripts found in $dir" }
    # 本地统一成 LF 无 BOM，避免 Windows CRLF 带进容器
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    foreach ($f in $files) {
        $text = [System.IO.File]::ReadAllText($f.FullName)
        $text = $text.Replace("`r`n", "`n").Replace("`r", "`n")
        [System.IO.File]::WriteAllBytes((Join-Path $stage $f.Name), $utf8.GetBytes($text))
    }

    Write-Host '[1/2] copy scripts to Jetson'
    ssh -o BatchMode=yes $Jetson "rm -rf $remoteDir /tmp/nav2_offline_logs && mkdir -p $remoteDir /tmp/nav2_offline_logs"
    if ($LASTEXITCODE -ne 0) { throw 'ssh mkdir failed' }
    $staged = Get-ChildItem $stage -File
    scp -o BatchMode=yes $staged.FullName "${Jetson}:${remoteDir}/"
    if ($LASTEXITCODE -ne 0) { throw 'scp failed' }

    Write-Host '[2/2] run checks in termite-nav2:humble'
    $dockerCmd = "docker run --rm --net host --ipc host --cpus=2 " +
        "-e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0 " +
        "-e CONFIG=$Config -e MAP_YAML=$MapYaml -e PHASES=$Phases " +
        "-v /home/chl/ros2_ws:/root/ros2_ws -v /tmp/nav2_offline:/opt/nav2_offline:ro " +
        "-v /tmp/nav2_offline_logs:/tmp/nav2_offline_logs " +
        "termite-nav2:humble bash /opt/nav2_offline/run_checks.sh"
    ssh -o BatchMode=yes $Jetson $dockerCmd
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
}
