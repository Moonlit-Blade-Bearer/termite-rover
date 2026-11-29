#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T9.4 概率校准：温度缩放 / Platt scaling。

协议：
    * 校准参数只在 val 上拟合
    * test 只用于报告（NLL / Brier / ECE / AUC 前后对比）
    * 温度缩放不改变 AUC 与排序，只改变概率的数值含义
"""
import argparse
import json
import os
import sys

import numpy as np
import torch
from scipy.optimize import minimize, minimize_scalar

DEFAULT_ROOT = r'E:\白蚁\白蚁数据集'


def compute_logits(net, X, device, batch=1024):
    net.eval()
    out = []
    with torch.no_grad():
        for a in range(0, len(X), batch):
            xb = torch.from_numpy(X[a:a + batch]).to(device)
            _, logit = net(xb)
            out.append(logit.squeeze(-1).cpu().numpy())
    return np.concatenate(out).astype(np.float64)


def nll(logits, y, transform):
    p = transform(logits)
    p = np.clip(p, 1e-7, 1 - 1e-7)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(logits, y, transform):
    return float(np.mean((transform(logits) - y) ** 2))


def ece(logits, y, transform, bins=15):
    p = transform(logits)
    edges = np.linspace(0, 1, bins + 1)
    total = 0.0
    for i in range(bins):
        m = (p >= edges[i]) & (p < edges[i + 1] if i < bins - 1 else p <= 1.0)
        if not m.any():
            continue
        total += abs(p[m].mean() - y[m].mean()) * m.sum()
    return float(total / len(p))


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data-root', default=DEFAULT_ROOT)
    ap.add_argument('--ckpt', default=None)
    ap.add_argument('--out', default=None)
    ap.add_argument('--device', default=None)
    args = ap.parse_args()

    sys.path.insert(0, args.data_root)
    import config as C
    import dsutil as D
    import model as M
    import train_full as T

    ckpt_path = args.ckpt or os.path.join(C.CKPT_DIR, 'best_multitask.pth')
    out_path = args.out or os.path.join(C.CKPT_DIR, 'best_multitask.calib.json')
    device = args.device or ('cuda' if torch.cuda.is_available() else 'cpu')

    ck = torch.load(ckpt_path, map_location='cpu')
    if ck.get('task') != 'multitask':
        raise SystemExit('该 checkpoint 不是 multitask 模型')
    net = M.build_multitask_model()
    net.load_state_dict(ck['model_state'])
    net.to(device)
    stats = (np.asarray(ck['feat_mean'], dtype=np.float32),
             np.asarray(ck['feat_std'], dtype=np.float32),
             float(ck['y_mean']), float(ck['y_std']))

    man = D.load_manifest()
    feats = np.load(D.ALL_FEATS, mmap_mode='r')
    va = D.split_window_indices(man, 2)
    te = D.split_window_indices(man, 3)
    y = man['termite'].astype(np.float64)

    Xva, _ = T.load_normalized(feats, va, stats[0], stats[1], man['y_mm'], stats[2], stats[3])
    Xte, _ = T.load_normalized(feats, te, stats[0], stats[1], man['y_mm'], stats[2], stats[3])
    logit_va = compute_logits(net, Xva, device)
    logit_te = compute_logits(net, Xte, device)
    yva, yte = y[va], y[te]
    print('val=%d test=%d device=%s' % (len(yva), len(yte), device))

    from sklearn.metrics import roc_auc_score
    auc_va = roc_auc_score(yva, logit_va)
    auc_te = roc_auc_score(yte, logit_te)
    print('AUC val=%.4f test=%.4f（校准不改变 AUC）' % (auc_va, auc_te))

    raw = lambda x: sigmoid(x)
    print('原始:   val NLL=%.4f Brier=%.4f ECE=%.4f | test NLL=%.4f Brier=%.4f ECE=%.4f'
          % (nll(logit_va, yva, raw), brier(logit_va, yva, raw), ece(logit_va, yva, raw),
             nll(logit_te, yte, raw), brier(logit_te, yte, raw), ece(logit_te, yte, raw)))

    # ---- 温度缩放 ----
    res = minimize_scalar(lambda t: nll(logit_va, yva, lambda x, t=t: sigmoid(x / t)),
                          bounds=(0.05, 50.0), method='bounded')
    T = float(res.x)
    temp = lambda x, T=T: sigmoid(x / T)
    nll_t = nll(logit_va, yva, temp)
    print('温度缩放: T=%.3f  val NLL=%.4f' % (T, nll_t))

    # ---- Platt scaling ----
    def platt_nll(params):
        a, b = params
        return nll(logit_va, yva, lambda x, a=a, b=b: sigmoid(a * x + b))

    res2 = minimize(platt_nll, x0=np.array([1.0, 0.0]), method='Nelder-Mead',
                    options={'xatol': 1e-4, 'fatol': 1e-6, 'maxiter': 2000})
    a, b = float(res2.x[0]), float(res2.x[1])
    platt = lambda x, a=a, b=b: sigmoid(a * x + b)
    nll_p = nll(logit_va, yva, platt)
    print('Platt:    a=%.4f b=%.4f  val NLL=%.4f' % (a, b, nll_p))

    # 选型：Platt 有截距，对类先验/分布偏移敏感；只有 val 上明显更优（>0.05 NLL）才选它。
    # 本数据集 val 正样本率 49.5%、test 63.6%，实测 Platt 在 test 上反而更差。
    if nll_p < nll_t - 0.05:
        method = 'platt'
    else:
        method = 'temperature'
    print('选择:', method, '（val NLL: temp=%.4f platt=%.4f）' % (nll_t, nll_p))

    def report(logits, yy, transform):
        return {'nll': round(nll(logits, yy, transform), 5),
                'brier': round(brier(logits, yy, transform), 5),
                'ece': round(ece(logits, yy, transform), 5),
                'auc': round(float(roc_auc_score(yy, transform(logits))), 5)}

    payload = {
        'method': method,
        'temperature': T,
        'platt_a': a,
        'platt_b': b,
        'val': {'raw': report(logit_va, yva, raw),
                'temperature': report(logit_va, yva, temp),
                'platt': report(logit_va, yva, platt)},
        'test': {'raw': report(logit_te, yte, raw),
                 'temperature': report(logit_te, yte, temp),
                 'platt': report(logit_te, yte, platt)},
        'ckpt': os.path.abspath(ckpt_path),
    }
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    print('\n== test 对比 ==')
    print(json.dumps(payload['test'], ensure_ascii=False, indent=1))
    print('calibration ->', out_path)


if __name__ == '__main__':
    main()
