#!/usr/bin/env python3
"""检测雷达多线程/单线程推理基准（容器内运行，离线复现 2026-12-22 优化）。

用法（termite_ros2 容器内，按需设置线程数环境变量）：
    source /opt/ros/humble/install/setup.bash
    source /root/ros2_ws/install/setup.bash
    export PYTHONPATH=/root/ros2_ws/vendor/torch_pkgs:$PYTHONPATH
    export LD_LIBRARY_PATH=/root/ros2_ws/vendor/torch_libs:$LD_LIBRARY_PATH
    python3 /root/ros2_ws/tools/bench_detector.py --threads 1 --openblas-threads 1
"""
import argparse
import json
import os
import statistics
import sys
import time


def main():
    ap = argparse.ArgumentParser(description='SVD+特征+小 CNN 推理基准')
    ap.add_argument('--ml-dir', default='/root/ros2_ws/ml')
    ap.add_argument('--threads', type=int, default=4)
    ap.add_argument('--openblas-threads', type=int, default=None)
    ap.add_argument('--runs', type=int, default=8)
    ap.add_argument('--warmup', type=int, default=2)
    args = ap.parse_args()

    # OpenBLAS 线程数必须在 numpy 导入前生效；命令行指定时覆盖当前环境
    if args.openblas_threads is not None:
        for key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
            os.environ[key] = str(args.openblas_threads)

    sys.path.insert(0, args.ml_dir)
    import numpy as np
    import torch
    import model
    import pipeline

    torch.set_num_threads(max(1, args.threads))
    ck = torch.load(os.path.join(args.ml_dir, 'best_multitask.pth'), map_location='cpu')
    net = model.build_multitask_model()
    net.load_state_dict(ck['model_state'])
    net.eval()
    mean = np.asarray(ck['feat_mean'], dtype=np.float32)
    std = np.asarray(ck['feat_std'], dtype=np.float32)
    rng = np.random.RandomState(1)
    win = (rng.randn(256, 160) * 100.0).astype(np.float32)

    ts_svd, ts_feat, ts_cnn, ts_total = [], [], [], []
    for i in range(args.runs):
        t0 = time.perf_counter()
        dyn, st = pipeline.svd_step(win)
        t1 = time.perf_counter()
        feats = pipeline.feature_step(dyn, st, norm=(mean, std))
        t2 = time.perf_counter()
        x = torch.from_numpy(feats).unsqueeze(0)
        with torch.no_grad():
            net(x)
        t3 = time.perf_counter()
        if i >= args.warmup:
            ts_svd.append((t1 - t0) * 1000.0)
            ts_feat.append((t2 - t1) * 1000.0)
            ts_cnn.append((t3 - t2) * 1000.0)
            ts_total.append((t3 - t0) * 1000.0)
    print(json.dumps({
        'torch_threads': torch.get_num_threads(),
        'openblas_threads': os.environ.get('OPENBLAS_NUM_THREADS', ''),
        'svd_ms': round(statistics.median(ts_svd), 2),
        'feature_ms': round(statistics.median(ts_feat), 2),
        'cnn_ms': round(statistics.median(ts_cnn), 2),
        'total_ms': round(statistics.median(ts_total), 2),
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
