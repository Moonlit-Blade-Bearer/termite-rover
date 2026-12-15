#!/usr/bin/env python3
"""Regulated Pure Pursuit + Ackermann 运动学离线仿真。

目的：在不连接真车/不启动底盘的前提下，用纯 Python 比较 RPP 跟踪参数：
- 路径：1m 直线、R=0.45m 90° 左弯、R=0.45m 270° 连续弯、R=0.45m S 弯；
- 模型：pure pursuit 曲率 + RPP 曲率降速/接近降速 + 速度/角速度加速度限幅
  + Ackermann 30° 限幅 + 可选转向一阶滞后（默认 0.08s）；
- 指标：是否到达 (0.15m / 0.20rad)、用时、横向误差 RMS/P95/最大、
  最大转向角、饱和比例、最大曲率。

用法（仓库根目录，PC 即可）：
    python scripts/nav2_offline/rpp_sim.py
    python scripts/nav2_offline/rpp_sim.py --sweep
"""
import argparse
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "ros2_ws" / "src" / "termite_bringup"))
from termite_bringup import ackermann_core as ack  # noqa: E402

DT = 0.02
TWO_PI = 2.0 * math.pi


def wrap(angle):
    while angle > math.pi:
        angle -= TWO_PI
    while angle < -math.pi:
        angle += TWO_PI
    return angle


def build_segments(segments, ds=0.05):
    """segments: [(curvature, length_m), ...] -> [(x, y, yaw), ...] 等弧长采样。"""
    pts = [(0.0, 0.0, 0.0)]
    x = y = theta = 0.0
    for kappa, length in segments:
        n = max(1, int(round(length / ds)))
        step = length / n
        for _ in range(n):
            # 中点积分，弧线更准
            theta_mid = theta + 0.5 * kappa * step
            x += math.cos(theta_mid) * step
            y += math.sin(theta_mid) * step
            theta += kappa * step
            pts.append((x, y, wrap(theta)))
    return pts


def make_paths():
    r = 0.45
    return {
        "straight_1m": build_segments([(0.0, 1.0)]),
        "arc90_r045": build_segments([(1.0 / r, r * math.pi / 2.0)]),
        "arc270_r045": build_segments([(1.0 / r, r * 3.0 * math.pi / 2.0)]),
        "s_curve_r045": build_segments([(1.0 / r, r * math.pi / 2.0),
                                        (-1.0 / r, r * math.pi / 2.0)]),
        "arc90_r060": build_segments([(1.0 / 0.60, 0.60 * math.pi / 2.0)]),
    }


BASE_PARAMS = {
    "desired_linear_vel": 0.20,
    "lookahead_dist": 0.45,
    "min_lookahead_dist": 0.25,
    "max_lookahead_dist": 0.75,
    "lookahead_time": 1.2,
    "use_velocity_scaled_lookahead_dist": True,
    "min_approach_linear_velocity": 0.05,
    "approach_velocity_scaling_dist": 0.6,
    "use_regulated_linear_velocity_scaling": True,
    "regulated_linear_scaling_min_radius": 0.9,
    "regulated_linear_scaling_min_speed": 0.15,
    "xy_goal_tolerance": 0.15,
    "yaw_goal_tolerance": 0.20,
    # 来自 velocity_smoother 参数
    "max_accel": 0.50,
    "max_decel": 0.50,
    "max_angular_accel": 1.00,
}

CONFIG_PATH = REPO / "ros2_ws" / "src" / "termite_bringup" / "config" / "nav2_params.yaml"


def load_config_params(path=CONFIG_PATH):
    """从 nav2_params.yaml 读取当前 RPP / goal checker / smoother 参数。"""
    params = dict(BASE_PARAMS)
    try:
        import yaml
    except ImportError:
        return params
    if not path.exists():
        return params
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    cs = data.get("controller_server", {}).get("ros__parameters", {})
    fp = cs.get("FollowPath", {})
    for key in [
        "desired_linear_vel", "lookahead_dist", "min_lookahead_dist",
        "max_lookahead_dist", "lookahead_time", "use_velocity_scaled_lookahead_dist",
        "min_approach_linear_velocity", "approach_velocity_scaling_dist",
        "use_regulated_linear_velocity_scaling", "regulated_linear_scaling_min_radius",
        "regulated_linear_scaling_min_speed",
    ]:
        if key in fp:
            params[key] = fp[key]
    gc = cs.get("general_goal_checker", {})
    if "xy_goal_tolerance" in gc:
        params["xy_goal_tolerance"] = gc["xy_goal_tolerance"]
    if "yaw_goal_tolerance" in gc:
        params["yaw_goal_tolerance"] = gc["yaw_goal_tolerance"]
    vs = data.get("velocity_smoother", {}).get("ros__parameters", {})
    if "max_accel" in vs and len(vs["max_accel"]) >= 3:
        params["max_accel"] = abs(vs["max_accel"][0])
        params["max_angular_accel"] = abs(vs["max_accel"][2])
    if "max_decel" in vs and len(vs["max_decel"]) >= 1:
        params["max_decel"] = abs(vs["max_decel"][0])
    return params


def project_to_path(path, x, y):
    """返回最近投影的 (s, qx, qy, tangent_yaw, signed_cross)。"""
    best = None
    s_acc = 0.0
    for i in range(len(path) - 1):
        x0, y0, _ = path[i]
        x1, y1, _ = path[i + 1]
        dx, dy = x1 - x0, y1 - y0
        seg_len = math.hypot(dx, dy)
        if seg_len < 1e-9:
            continue
        t = ((x - x0) * dx + (y - y0) * dy) / (seg_len * seg_len)
        t = max(0.0, min(1.0, t))
        qx, qy = x0 + t * dx, y0 + t * dy
        dist = math.hypot(x - qx, y - qy)
        if best is None or dist < best[0]:
            tangent_yaw = math.atan2(dy, dx)
            # cross > 0 表示车在路径左侧
            cross = (dx * (y - qy) - dy * (x - qx)) / seg_len
            best = (dist, s_acc + t * seg_len, qx, qy, tangent_yaw, cross)
        s_acc += seg_len
    return best[1:]  # s, qx, qy, yaw, cross


def point_at_s(path, s):
    total = 0.0
    for i in range(len(path) - 1):
        x0, y0, _ = path[i]
        x1, y1, _ = path[i + 1]
        seg_len = math.hypot(x1 - x0, y1 - y0)
        if seg_len < 1e-9:
            continue
        if s <= total + seg_len or i == len(path) - 2:
            t = max(0.0, min(1.0, (s - total) / seg_len))
            return x0 + t * (x1 - x0), y0 + t * (y1 - y0), math.atan2(y1 - y0, x1 - x0)
        total += seg_len
    return path[-1][0], path[-1][1], path[-1][2]


def path_length(path):
    return sum(math.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])
               for i in range(len(path) - 1))


def simulate(path, params, start_offset=(0.0, 0.0, 0.0), steer_tau=0.08, max_time=40.0):
    """start_offset=(dx,dy,dyaw) 相对路径起点；返回指标字典。"""
    x = path[0][0] + start_offset[0]
    y = path[0][1] + start_offset[1]
    theta = path[0][2] + start_offset[2]
    total_len = path_length(path)
    goal_x, goal_y, goal_yaw = path[-1]
    v_prev = 0.0
    omega_prev = 0.0
    delta_actual = 0.0
    t = 0.0
    cte = []
    steer_max = 0.0
    sat_steps = 0
    moving_steps = 0
    max_curvature = 0.0
    success = False
    path_used = 0.0
    last_x, last_y = x, y
    while t < max_time:
        s, qx, qy, tangent_yaw, cross = project_to_path(path, x, y)
        if t > 0.3:
            cte.append(abs(cross))
        goal_dist = math.hypot(goal_x - x, goal_y - y)
        yaw_err = abs(wrap(goal_yaw - theta))
        if goal_dist <= params["xy_goal_tolerance"] and yaw_err <= params["yaw_goal_tolerance"]:
            success = True
            break

        # 用上一拍线速度决定 lookahead（RPP 的速度缩放模式）
        if params["use_velocity_scaled_lookahead_dist"]:
            lookahead = v_prev * params["lookahead_time"]
            lookahead = max(params["min_lookahead_dist"], min(params["max_lookahead_dist"], lookahead))
        else:
            lookahead = params["lookahead_dist"]
        s_carrot = min(total_len, s + lookahead)
        cx, cy, _ = point_at_s(path, s_carrot)
        dx_w, dy_w = cx - x, cy - y
        local_x = math.cos(theta) * dx_w + math.sin(theta) * dy_w
        local_y = -math.sin(theta) * dx_w + math.cos(theta) * dy_w
        d2 = local_x * local_x + local_y * local_y
        if d2 < 1e-8:
            curvature = 0.0
        else:
            curvature = 2.0 * local_y / d2

        v_cmd = params["desired_linear_vel"]
        if (params["use_regulated_linear_velocity_scaling"] and
                abs(curvature) > 1.0 / params["regulated_linear_scaling_min_radius"]):
            ratio = (1.0 / params["regulated_linear_scaling_min_radius"]) / abs(curvature)
            v_cmd = max(params["regulated_linear_scaling_min_speed"],
                        params["desired_linear_vel"] * ratio)
        # 接近目标降速
        if goal_dist < params["approach_velocity_scaling_dist"]:
            v_cmd = min(v_cmd, max(params["min_approach_linear_velocity"],
                                   params["desired_linear_vel"] * goal_dist /
                                   params["approach_velocity_scaling_dist"]))

        # 速度/Smoother 加速度限幅
        v_step = params["max_accel"] * DT
        v_cmd = max(v_prev - v_step, min(v_prev + v_step, v_cmd))
        omega_cmd = curvature * v_cmd
        w_step = params["max_angular_accel"] * DT
        omega_cmd = max(omega_prev - w_step, min(omega_prev + w_step, omega_cmd))

        cmd = ack.twist_to_ackermann(v_cmd, omega_cmd)
        if cmd.in_place_blocked:
            break
        if cmd.saturated:
            sat_steps += 1
        if abs(v_cmd) > 1e-4:
            moving_steps += 1
        steer_max = max(steer_max, abs(cmd.steer_rad))
        # 转向执行器一阶滞后（舵机 ≈100ms 动作）
        if steer_tau > 1e-6:
            delta_actual += (cmd.steer_rad - delta_actual) * min(1.0, DT / steer_tau)
        else:
            delta_actual = cmd.steer_rad
        kappa_actual = math.tan(delta_actual) / ack.WHEELBASE
        omega_actual = v_cmd * kappa_actual
        max_curvature = max(max_curvature, abs(kappa_actual))

        x += v_cmd * math.cos(theta) * DT
        y += v_cmd * math.sin(theta) * DT
        theta = wrap(theta + omega_actual * DT)
        path_used += math.hypot(x - last_x, y - last_y)
        last_x, last_y = x, y
        v_prev, omega_prev = v_cmd, omega_cmd
        t += DT

    def pct(vals, p):
        if not vals:
            return float("nan")
        s_vals = sorted(vals)
        return s_vals[min(len(s_vals) - 1, int(round((len(s_vals) - 1) * p)))]

    return {
        "success": success,
        "time": t,
        "path_len": path_used,
        "cte_rms": (sum(v * v for v in cte) / len(cte)) ** 0.5 if cte else 0.0,
        "cte_p95": pct(cte, 0.95),
        "cte_max": max(cte) if cte else 0.0,
        "steer_max_deg": math.degrees(steer_max),
        "sat_ratio": sat_steps / moving_steps if moving_steps else 0.0,
        "final_goal_dist": math.hypot(goal_x - x, goal_y - y),
        "final_yaw_err_deg": math.degrees(abs(wrap(goal_yaw - theta))),
        "min_turn_radius": 1.0 / max_curvature if max_curvature > 1e-9 else float("inf"),
        "max_linear_vel": params["desired_linear_vel"],
    }


def scenarios():
    paths = make_paths()
    return [
        ("straight_1m", paths["straight_1m"], (0.0, 0.0, 0.0)),
        ("arc90_r045", paths["arc90_r045"], (0.0, 0.0, 0.0)),
        ("arc270_r045", paths["arc270_r045"], (0.0, 0.0, 0.0)),
        ("s_curve_r045", paths["s_curve_r045"], (0.0, 0.0, 0.0)),
        ("arc90_offset", paths["arc90_r045"], (0.0, 0.05, math.radians(5.0))),
        ("arc90_r060", paths["arc90_r060"], (0.0, 0.0, 0.0)),
    ]


def evaluate(params, label):
    rows = []
    for name, path, offset in scenarios():
        r = simulate(path, params, start_offset=offset)
        rows.append((name, r))
    ok = all(r["success"] for _, r in rows)
    worst_cte = max(r["cte_p95"] for _, r in rows)
    max_t = max(r["time"] for _, r in rows)
    print("%-26s all_ok=%-5s worst_cte_p95=%.3f max_time=%.1fs" % (label, ok, worst_cte, max_t))
    for name, r in rows:
        print("  %-14s ok=%-5s t=%5.2fs cte_rms=%.3f p95=%.3f max=%.3f steer=%.1fdeg sat=%.0f%% final=(%.3f,%.1fdeg)" % (
            name, r["success"], r["time"], r["cte_rms"], r["cte_p95"], r["cte_max"],
            r["steer_max_deg"], 100.0 * r["sat_ratio"], r["final_goal_dist"], r["final_yaw_err_deg"]))
    return ok, worst_cte, max_t, rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sweep", action="store_true", help="跑一组候选 RPP 参数对比")
    args = parser.parse_args()

    base = load_config_params()
    evaluate(base, "current config")

    if args.sweep:
        candidates = {
            "old_look_min030_t1.5": {
                "lookahead_dist": 0.60, "min_lookahead_dist": 0.30, "max_lookahead_dist": 0.90,
                "lookahead_time": 1.5,
            },
            "short_look_min020_t1.0": {
                "lookahead_dist": 0.40, "min_lookahead_dist": 0.20, "max_lookahead_dist": 0.65,
                "lookahead_time": 1.0,
            },
            "mid_look_min025_t1.5": {
                "lookahead_dist": 0.50, "min_lookahead_dist": 0.25, "max_lookahead_dist": 0.80,
                "lookahead_time": 1.5,
            },
            "slow_022": {
                "desired_linear_vel": 0.22, "regulated_linear_scaling_min_speed": 0.12,
            },
            "fast_035": {
                "desired_linear_vel": 0.35, "regulated_linear_scaling_min_speed": 0.15,
            },
            "reg_radius_070": {
                "regulated_linear_scaling_min_radius": 0.70,
            },
            "reg_radius_120": {
                "regulated_linear_scaling_min_radius": 1.20,
            },
        }
        print()
        for label, overrides in candidates.items():
            p = dict(base)
            p.update(overrides)
            evaluate(p, label)
    return 0


if __name__ == "__main__":
    sys.exit(main())
