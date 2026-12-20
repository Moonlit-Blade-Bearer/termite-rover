#!/usr/bin/env python3
"""CSI 场景实验一键管线（PC 端运行，SSH 到 Jetson）。

流程：
  1) （未给 --bag 时）SSH 到 Jetson 用 scripts/csi_scene_record.sh 录一段场景 bag
  2) 在容器内跑 csi_export / csi_radar_align / csi_radar_features
  3) 把结果打包拉回 PC 的 out/csi_scenes/<label>/
  4) PC 上跑 csi_analyze.py / csi_feature_analyze.py，写 meta.json
  5) 自动跑 csi_scene_compare.py 更新 out/csi_scene_compare/ 对比表/图

用法：
  python scripts/csi_scene_pipeline.py --label empty --duration 90
  python scripts/csi_scene_pipeline.py --label wood_block --duration 90 --note "木板遮挡"
  python scripts/csi_scene_pipeline.py --label baseline --bag map_20261218_014853
"""
import argparse
import json
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'scripts'
REMOTE_WS_HOST = '/home/chl/ros2_ws'
REMOTE_WS_CONTAINER = '/root/ros2_ws'
LABEL_RE = re.compile(r'^[A-Za-z0-9_-]+$')


def _log(msg):
    print(msg, flush=True)


def _run(cmd, timeout, check=True, desc=''):
    """运行本地子进程；失败抛 RuntimeError。"""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              encoding='utf-8', errors='replace')
    except subprocess.TimeoutExpired:
        raise RuntimeError('%s 超时（%ss）：%s' % (desc or 'command', timeout, cmd))
    if check and proc.returncode != 0:
        tail = '\n'.join((proc.stdout + '\n' + proc.stderr).splitlines()[-25:])
        raise RuntimeError('%s 失败（rc=%d）：\n%s' % (desc or 'command', proc.returncode, tail))
    return proc


def _ssh(jetson, remote_cmd, timeout=60, check=True, desc=''):
    return _run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
                 jetson, remote_cmd], timeout, check=check, desc=desc or remote_cmd)


def _ssh_capture(jetson, remote_cmd, timeout=60, desc=''):
    proc = _ssh(jetson, remote_cmd, timeout=timeout, desc=desc)
    return proc.stdout


def _docker_exec(jetson, inner, timeout=300, desc='', check=True):
    """在 termite_ros2 容器里跑 bash 命令（inner 中不要含单引号）。"""
    if "'" in inner:
        raise ValueError('inner command 不能包含单引号')
    remote = "docker exec termite_ros2 bash -lc '%s'" % inner
    return _ssh(jetson, remote, timeout=timeout, check=check, desc=desc or inner)


def _normalize_bag_path(jetson, bag):
    if bag.startswith('/root/ros2_ws/'):
        return bag
    if bag.startswith('/home/chl/ros2_ws/'):
        return bag.replace('/home/chl/ros2_ws/', '/root/ros2_ws/', 1)
    if bag.startswith('/'):
        return bag
    return '%s/bags/%s' % (REMOTE_WS_CONTAINER, bag)


def _check_bag(jetson, bag_container):
    _docker_exec(jetson, 'test -d %s && test -f %s/metadata.yaml' % (
        bag_container, bag_container), timeout=30,
        desc='检查 bag 存在: %s' % bag_container)


def _record_scene(jetson, label, duration):
    cmd = 'bash ~/termite-rover/scripts/csi_scene_record.sh %s %d' % (
        shlex.quote(label), duration)
    _log('[1/5] Jetson 录包 label=%s duration=%ds ...' % (label, duration))
    proc = _run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
                 jetson, cmd], timeout=duration + 120, check=False,
                desc='录包')
    out = (proc.stdout or '') + (proc.stderr or '')
    if proc.returncode != 0:
        raise RuntimeError('录包失败（rc=%d）：\n%s' % (
            proc.returncode, '\n'.join(out.splitlines()[-25:])))
    bag_host = None
    for line in out.splitlines():
        if line.startswith('BAG='):
            bag_host = line[4:].strip()
    if not bag_host:
        raise RuntimeError('录包输出里没有 BAG=：\n%s' % out[-1000:])
    _log('      bag: %s' % bag_host)
    return bag_host.replace('/home/chl/ros2_ws/', '/root/ros2_ws/', 1)


def _process_remote(jetson, bag_container, remote_dir, export_rate=1.0):
    _log('[2/5] 容器内导出/对齐/特征：%s' % bag_container)
    _docker_exec(jetson, 'mkdir -p %s' % remote_dir, timeout=30)
    # csi_export 用 ros2 bag play 回放，耗时约 bag 时长 / export_rate
    _docker_exec(
        jetson,
        'source /opt/ros/humble/install/setup.bash && '
        'source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=43 && '
        'ros2 run termite_bringup csi_export %s --out %s/csi_export.csv '
        '--rate %s' % (bag_container, remote_dir, export_rate),
        timeout=900, desc='csi_export')
    _docker_exec(
        jetson,
        'source /opt/ros/humble/install/setup.bash && '
        'source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=43 && '
        'ros2 run termite_bringup csi_radar_align %s --out-dir %s/csi_radar_align' % (
            bag_container, remote_dir),
        timeout=300, desc='csi_radar_align')
    _docker_exec(
        jetson,
        'source /opt/ros/humble/install/setup.bash && '
        'source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=43 && '
        'ros2 run termite_bringup csi_radar_features %s --out-dir %s/csi_radar_features' % (
            bag_container, remote_dir),
        timeout=300, desc='csi_radar_features')
    # 确认 csi_export.csv 非空
    out = _docker_exec(jetson, 'wc -l %s/csi_export.csv' % remote_dir,
                       timeout=30, desc='检查导出 CSV')
    _log('      %s' % (out.stdout or '').strip())


def _pull_remote(jetson, remote_dir, scene_dir):
    _log('[3/5] 拉取分析中间结果到 PC：%s' % scene_dir)
    parent_host = remote_dir.rsplit('/', 1)[0]
    base = remote_dir.rsplit('/', 1)[1]
    stamp = time.strftime('%Y%m%d_%H%M%S')
    remote_tgz = '/tmp/csi_scene_%s.tgz' % stamp
    _ssh(jetson, 'tar -czf %s -C %s %s' % (
        remote_tgz, parent_host.replace('/root/ros2_ws', REMOTE_WS_HOST, 1), base),
        timeout=120, desc='远端打包')
    local_tgz = Path(tempfile.gettempdir()) / ('csi_scene_%s.tgz' % stamp)
    try:
        _run(['scp', '-o', 'BatchMode=yes', '%s:%s' % (jetson, remote_tgz),
              str(local_tgz)], timeout=180, desc='scp 拉取')
        with tarfile.open(str(local_tgz), 'r:gz') as tf:
            try:
                tf.extractall(str(scene_dir.parent), filter='data')
            except TypeError:  # Python < 3.12 不支持 filter 参数
                tf.extractall(str(scene_dir.parent))
        extracted = scene_dir.parent / base
        if not extracted.is_dir():
            raise RuntimeError('解包后未找到目录：%s' % extracted)
        if scene_dir.exists():
            # 调用方已处理旧目录（--force 会提前清理）；这里再兜底合并
            for item in extracted.iterdir():
                dst = scene_dir / item.name
                if item.is_dir():
                    if dst.exists():
                        for sub in item.rglob('*'):
                            if sub.is_file():
                                rel = sub.relative_to(item)
                                (dst / rel).parent.mkdir(parents=True, exist_ok=True)
                                (dst / rel).write_bytes(sub.read_bytes())
                    else:
                        item.rename(dst)
                else:
                    item.replace(dst)
            extracted.rmdir()
        else:
            extracted.rename(scene_dir)
    finally:
        local_tgz.unlink(missing_ok=True)
        _ssh(jetson, 'rm -f %s' % remote_tgz, timeout=30, check=False)


def _cleanup_remote(jetson, remote_dir, keep_remote):
    if keep_remote:
        _log('      保留远端中间目录：%s（容器路径）' % remote_dir)
        return
    _docker_exec(jetson, 'rm -rf %s' % remote_dir, timeout=30, check=False)


def _pc_analyze(scene_dir):
    _log('[4/5] PC 离线分析：%s' % scene_dir)
    csv_path = scene_dir / 'csi_export.csv'
    if not csv_path.is_file() or csv_path.stat().st_size == 0:
        raise RuntimeError('csi_export.csv 不存在或为空：%s' % csv_path)
    _run([sys.executable, str(SCRIPTS / 'csi_analyze.py'), str(csv_path),
          '--out-dir', str(scene_dir / 'csi_analysis')], timeout=300,
         desc='csi_analyze.py')
    npz_path = scene_dir / 'csi_radar_features' / 'csi_radar_features.npz'
    if npz_path.is_file():
        proc = _run([sys.executable, str(SCRIPTS / 'csi_feature_analyze.py'),
                     str(npz_path), '--out-dir',
                     str(scene_dir / 'csi_feature_analysis')],
                    timeout=300, check=False, desc='csi_feature_analyze.py')
        if proc.returncode != 0:
            _log('      WARN: csi_feature_analyze 失败（可能无雷达窗口），跳过特征分析：')
            _log('      ' + '\n      '.join(
                (proc.stdout + proc.stderr).splitlines()[-8:]))
    else:
        _log('      WARN: 没有 csi_radar_features.npz（无 /termite/detection 消息？），跳过特征分析')


def _write_meta(scene_dir, label, bag, requested_duration, note):
    duration = None
    summary = scene_dir / 'csi_analysis' / 'summary.json'
    if summary.is_file():
        try:
            duration = json.loads(summary.read_text(encoding='utf-8')).get('duration_s')
        except Exception:  # noqa: BLE001
            duration = None
    meta = {
        'label': label,
        'bag': bag,
        'recorded_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'requested_duration_s': requested_duration,
        'duration_s': duration,
        'note': note or '',
    }
    (scene_dir / 'meta.json').write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')


def _run_compare(out_root):
    _log('[5/5] 更新场景对比：%s' % (out_root.parent / 'csi_scene_compare'))
    _run([sys.executable, str(SCRIPTS / 'csi_scene_compare.py'),
          '--root', str(out_root), '--out-dir',
          str(out_root.parent / 'csi_scene_compare')], timeout=180,
         desc='csi_scene_compare.py')


def main():
    ap = argparse.ArgumentParser(description='CSI 场景实验一键管线（录制/分析/对比）')
    ap.add_argument('--label', required=True,
                    help='场景标签（仅字母/数字/下划线/横线，如 empty、wood_block）')
    ap.add_argument('--duration', type=int, default=90,
                    help='录制秒数（默认 90；--bag 模式忽略）')
    ap.add_argument('--bag', default=None,
                    help='已有 bag（名称或 Jetson 路径）；给了就不再录制')
    ap.add_argument('--note', default='', help='备注（写入 meta.json）')
    ap.add_argument('--jetson', default='chl@chl-desktop.local')
    ap.add_argument('--out-root', default=str(ROOT / 'out' / 'csi_scenes'))
    ap.add_argument('--force', action='store_true',
                    help='覆盖已存在的同名场景目录')
    ap.add_argument('--no-compare', action='store_true', help='不自动跑对比')
    ap.add_argument('--keep-remote', action='store_true',
                    help='保留 Jetson 上的临时分析目录')
    ap.add_argument('--keep-csv', action='store_true',
                    help='保留 csi_export.csv（默认分析后删除，原始 bag 仍在 Jetson）')
    ap.add_argument('--export-rate', type=float, default=1.0,
                    help='csi_export 回放倍速（默认 1.0；bag 回放耗时≈时长/倍速）')
    args = ap.parse_args()

    if not LABEL_RE.match(args.label):
        ap.error('--label 只能包含字母/数字/下划线/横线')
    out_root = Path(args.out_root).resolve()
    scene_dir = out_root / args.label
    if scene_dir.exists():
        if not args.force:
            ap.error('场景目录已存在：%s（加 --force 覆盖）' % scene_dir)
        old = out_root / ('.%s.bak_%s' % (args.label, time.strftime('%Y%m%d_%H%M%S')))
        scene_dir.rename(old)
        _log('旧场景目录已移到：%s' % old)
    scene_dir.mkdir(parents=True, exist_ok=True)

    stamp = time.strftime('%Y%m%d_%H%M%S')
    remote_dir = '%s/csi_scenes_tmp/%s_%s' % (REMOTE_WS_CONTAINER, args.label, stamp)
    try:
        if args.bag:
            bag_container = _normalize_bag_path(args.jetson, args.bag)
            _check_bag(args.jetson, bag_container)
            _log('[1/5] 使用已有 bag：%s' % bag_container)
        else:
            bag_container = _record_scene(args.jetson, args.label, args.duration)
        _process_remote(args.jetson, bag_container, remote_dir,
                        export_rate=args.export_rate)
        _pull_remote(args.jetson, remote_dir, scene_dir)
    finally:
        _cleanup_remote(args.jetson, remote_dir, args.keep_remote)
        if scene_dir.exists() and not any(scene_dir.iterdir()):
            scene_dir.rmdir()

    _pc_analyze(scene_dir)
    if not args.keep_csv:
        csv_path = scene_dir / 'csi_export.csv'
        if csv_path.is_file():
            csv_path.unlink()
    _write_meta(scene_dir, args.label, bag_container, args.duration, args.note)
    if not args.no_compare:
        _run_compare(out_root)
    _log('完成：%s' % scene_dir)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print('FAIL: %s' % exc, file=sys.stderr)
        sys.exit(1)
