#!/usr/bin/env python3
"""Nav2 global/local costmap 静态检查（在 termite-nav2 容器里运行）。

假设同容器内 map_server + planner_server + controller_server 已 active，
并且 map_server 发布 /map_saved；不发导航目标、不产生 /cmd_vel。
输出 footprint/膨胀/live scan 标记/地图对齐指标，达标返回 0。
"""
import json
import math
import os
import sys
import time

import rclpy
import yaml
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from geometry_msgs.msg import PolygonStamped, Twist
from sensor_msgs.msg import LaserScan
from nav_msgs.msg import OccupancyGrid
from rcl_interfaces.srv import GetParameters
from tf2_ros import Buffer, TransformListener


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def grid_stats(grid):
    counts = {"free0": 0, "inflated1_98": 0, "inscribed99": 0, "lethal100": 0, "unknown_neg1": 0, "other": 0}
    for v in grid.data:
        if v == 0:
            counts["free0"] += 1
        elif v == -1:
            counts["unknown_neg1"] += 1
        elif 1 <= v <= 98:
            counts["inflated1_98"] += 1
        elif v == 99:
            counts["inscribed99"] += 1
        elif v == 100:
            counts["lethal100"] += 1
        else:
            counts["other"] += 1
    return counts


def world_to_index(grid, x, y):
    info = grid.info
    c = int(math.floor((x - info.origin.position.x) / info.resolution))
    r = int(math.floor((y - info.origin.position.y) / info.resolution))
    if 0 <= c < info.width and 0 <= r < info.height:
        return r * info.width + c
    return None


def grid_value(grid, x, y):
    idx = world_to_index(grid, x, y)
    return None if idx is None else int(grid.data[idx])


def occupied_points(grid):
    pts = []
    info = grid.info
    for r in range(info.height):
        for c in range(info.width):
            if grid.data[r * info.width + c] == 100:
                pts.append((info.origin.position.x + (c + 0.5) * info.resolution,
                            info.origin.position.y + (r + 0.5) * info.resolution))
    return pts


def nearest_dist(x, y, pts):
    if not pts:
        return float("inf")
    return min(math.hypot(x - px, y - py) for px, py in pts)


def pct(vals, p):
    if not vals:
        return float("nan")
    return vals[min(len(vals) - 1, int(round((len(vals) - 1) * p)))]


def param_to_py(v):
    if v.type == 1:
        return v.bool_value
    if v.type == 2:
        return v.integer_value
    if v.type == 3:
        return v.double_value
    if v.type == 4:
        return v.string_value
    if v.type == 7:
        return list(v.integer_array_value)
    if v.type == 8:
        return list(v.double_array_value)
    if v.type == 9:
        return list(v.string_array_value)
    return "type%d" % v.type


def get_params(node, target, names):
    srv = "/%s/get_parameters" % target.lstrip("/")
    cli = node.create_client(GetParameters, srv)
    deadline = time.time() + 8.0
    while time.time() < deadline and not cli.wait_for_service(timeout_sec=0.5):
        rclpy.spin_once(node, timeout_sec=0.05)
    if not cli.service_is_ready():
        return None
    req = GetParameters.Request()
    req.names = names
    fut = cli.call_async(req)
    deadline = time.time() + 5.0
    while not fut.done() and time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.05)
    if not fut.done() or fut.result() is None:
        return None
    return {n: param_to_py(v) for n, v in zip(names, fut.result().values)}


class Probe(Node):
    def __init__(self):
        super().__init__("nav2_offline_costmap_probe")
        self.global_cm = None
        self.local_cm = None
        self.map_saved = None
        self.scan = None
        self.footprint = None
        self.cmd_vel_count = 0
        tq = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                        durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(OccupancyGrid, "/global_costmap/costmap", self.on_global, tq)
        self.create_subscription(OccupancyGrid, "/local_costmap/costmap", self.on_local, tq)
        self.create_subscription(OccupancyGrid, "/map_saved", self.on_map, tq)
        self.create_subscription(PolygonStamped, "/local_costmap/published_footprint", self.on_fp, tq)
        bq = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT,
                        durability=DurabilityPolicy.VOLATILE)
        self.create_subscription(LaserScan, "/scan", self.on_scan, bq)
        self.create_subscription(Twist, "/cmd_vel", self.on_cmd, 10)
        self.create_subscription(Twist, "/cmd_vel_nav", self.on_cmd, 10)
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)

    def on_global(self, msg):
        self.global_cm = msg

    def on_local(self, msg):
        self.local_cm = msg

    def on_map(self, msg):
        self.map_saved = msg

    def on_fp(self, msg):
        self.footprint = msg

    def on_scan(self, msg):
        self.scan = msg

    def on_cmd(self, msg):
        self.cmd_vel_count += 1


def footprint_extents(text):
    pts = json.loads(text)
    xs = [float(p[0]) for p in pts]
    ys = [float(p[1]) for p in pts]
    return xs, ys


def approx(a, b, tol=1e-4):
    return abs(float(a) - float(b)) <= tol


def cfg_get(cfg, dotted):
    """配置 YAML 里是嵌套字典，运行时参数名是点分形式。"""
    if dotted in cfg:
        return cfg[dotted]
    cur = cfg
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def main():
    config_path = os.environ.get("NAV2_CONFIG",
                                  "/root/ros2_ws/src/termite_bringup/config/nav2_params.yaml")
    with open(config_path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    g_cfg = cfg["global_costmap"]["global_costmap"]["ros__parameters"]
    l_cfg = cfg["local_costmap"]["local_costmap"]["ros__parameters"]

    rclpy.init()
    node = Probe()
    deadline = time.time() + 45.0
    while time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.05)
        if (node.global_cm is not None and node.local_cm is not None and
                node.map_saved is not None and node.scan is not None and
                node.footprint is not None):
            break
    missing = [name for name, val in [
        ("global_costmap", node.global_cm), ("local_costmap", node.local_cm),
        ("map_saved", node.map_saved), ("scan", node.scan), ("footprint", node.footprint)] if val is None]
    if missing:
        print("FAIL: missing messages: %s" % ", ".join(missing))
        node.destroy_node()
        rclpy.shutdown()
        return 1

    # global costmap 1Hz，多等 4s 让 obstacle_layer 处理 live /scan
    t_end = time.time() + 4.0
    while time.time() < t_end:
        rclpy.spin_once(node, timeout_sec=0.05)

    failures = []
    g = node.global_cm
    lc = node.local_cm
    ms = node.map_saved
    print("GLOBAL frame=%s %dx%d res=%.3f origin=(%.3f,%.3f) stats=%s" % (
        g.header.frame_id, g.info.width, g.info.height, g.info.resolution,
        g.info.origin.position.x, g.info.origin.position.y, grid_stats(g)))
    print("LOCAL frame=%s %dx%d res=%.3f origin=(%.3f,%.3f) stats=%s" % (
        lc.header.frame_id, lc.info.width, lc.info.height, lc.info.resolution,
        lc.info.origin.position.x, lc.info.origin.position.y, grid_stats(lc)))
    fp_xs = [p.x for p in node.footprint.polygon.points]
    fp_ys = [p.y for p in node.footprint.polygon.points]
    print("PUBLISHED_FOOTPRINT frame=%s n=%d x=[%.3f,%.3f] y=[%.3f,%.3f] size=%.3fx%.3f" % (
        node.footprint.header.frame_id, len(fp_xs), min(fp_xs), max(fp_xs), min(fp_ys), max(fp_ys),
        max(fp_xs) - min(fp_xs), max(fp_ys) - min(fp_ys)))
    print("SAVED_MAP frame=%s %dx%d res=%.3f origin=(%.3f,%.3f) occupied=%d" % (
        ms.header.frame_id, ms.info.width, ms.info.height, ms.info.resolution,
        ms.info.origin.position.x, ms.info.origin.position.y,
        len(occupied_points(ms))))

    gparams = get_params(node, "global_costmap/global_costmap", [
        "footprint", "footprint_padding", "resolution", "track_unknown_space",
        "inflation_layer.inflation_radius", "inflation_layer.cost_scaling_factor",
        "obstacle_layer.scan.topic", "obstacle_layer.scan.obstacle_max_range",
        "obstacle_layer.scan.raytrace_max_range", "static_layer.map_subscribe_transient_local",
    ])
    lparams = get_params(node, "local_costmap/local_costmap", [
        "footprint", "footprint_padding", "resolution", "global_frame", "robot_base_frame",
        "rolling_window", "width", "height",
        "inflation_layer.inflation_radius", "inflation_layer.cost_scaling_factor",
        "obstacle_layer.scan.topic", "obstacle_layer.scan.obstacle_max_range",
        "obstacle_layer.scan.raytrace_max_range",
    ])
    print("GLOBAL_PARAMS %s" % gparams)
    print("LOCAL_PARAMS %s" % lparams)
    if gparams is None or lparams is None:
        failures.append("could not query costmap parameters")
    else:
        exp_ext_x, exp_ext_y = footprint_extents(g_cfg["footprint"])
        for label, params, exp in [("global", gparams, g_cfg), ("local", lparams, l_cfg)]:
            got_x, got_y = footprint_extents(params["footprint"])
            if not (approx(min(got_x), min(exp_ext_x)) and approx(max(got_x), max(exp_ext_x)) and
                    approx(min(got_y), min(exp_ext_y)) and approx(max(got_y), max(exp_ext_y))):
                failures.append("%s footprint differs from config" % label)
            for key in [
                "footprint_padding", "resolution",
                "inflation_layer.inflation_radius", "inflation_layer.cost_scaling_factor",
                "obstacle_layer.scan.obstacle_max_range", "obstacle_layer.scan.raytrace_max_range",
            ]:
                expected = cfg_get(exp, key)
                if expected is None or not approx(params.get(key), expected):
                    failures.append("%s %s mismatch: %r != %r" % (
                        label, key, params.get(key), expected))
            expected_topic = cfg_get(exp, "obstacle_layer.scan.topic")
            if params.get("obstacle_layer.scan.topic") != expected_topic:
                failures.append("%s scan topic mismatch" % label)
        for key in ["global_frame", "robot_base_frame", "rolling_window", "width", "height"]:
            if lparams.get(key) != l_cfg.get(key):
                failures.append("local %s mismatch: %r != %r" % (key, lparams.get(key), l_cfg.get(key)))
        size_x = max(exp_ext_x) - min(exp_ext_x)
        size_y = max(exp_ext_y) - min(exp_ext_y)
        pad = float(g_cfg["footprint_padding"])
        if not (approx(size_x, 0.304, 0.002) and approx(size_y, 0.268, 0.002)):
            failures.append("configured footprint size %.4fx%.4f is not 0.304x0.268" % (size_x, size_y))
        pub_x = max(fp_xs) - min(fp_xs)
        pub_y = max(fp_ys) - min(fp_ys)
        if not (approx(pub_x, size_x + 2 * pad, 0.01) and approx(pub_y, size_y + 2 * pad, 0.01)):
            failures.append("published footprint %.3fx%.3f != footprint+2*padding" % (pub_x, pub_y))
        if g.header.frame_id != "map" or lc.header.frame_id != l_cfg["global_frame"]:
            failures.append("costmap frames unexpected: global=%s local=%s" % (
                g.header.frame_id, lc.header.frame_id))

    scan = node.scan
    stamp = rclpy.time.Time.from_msg(scan.header.stamp)
    t_map = node.tf_buffer.lookup_transform("map", scan.header.frame_id, stamp,
                                            rclpy.duration.Duration(seconds=0.5))
    tyaw = yaw_of(t_map.transform.rotation)
    tx = t_map.transform.translation.x
    ty = t_map.transform.translation.y
    pts_map = []
    for i, r in enumerate(scan.ranges):
        if not math.isfinite(r) or r < scan.range_min or r > min(scan.range_max, 6.0):
            continue
        a = scan.angle_min + i * scan.angle_increment
        pts_map.append((tx + r * math.cos(a + tyaw), ty + r * math.sin(a + tyaw)))
    saved_occ = occupied_points(ms)
    global_lethal = occupied_points(g)
    dists = sorted(nearest_dist(x, y, saved_occ) for x, y in pts_map)
    g_cat = {"lethal": 0, "inscribed": 0, "inflated": 0, "free": 0, "unknown": 0, "out": 0}
    for x, y in pts_map:
        gv = grid_value(g, x, y)
        if gv is None:
            g_cat["out"] += 1
        elif gv == 100:
            g_cat["lethal"] += 1
        elif gv == 99:
            g_cat["inscribed"] += 1
        elif gv > 0:
            g_cat["inflated"] += 1
        elif gv == 0:
            g_cat["free"] += 1
        else:
            g_cat["unknown"] += 1
    covered = 0
    for x, y in saved_occ:
        gv = grid_value(g, x, y)
        if gv is not None and gv > 0:
            covered += 1
    close_01 = sum(1 for d in dists if d <= 0.10)
    print("SCAN_TO_MAP points=%d nearest_saved_occ_m median=%.3f p90=%.3f max=%.3f close<=0.1m=%d/%d" % (
        len(pts_map), pct(dists, 0.5), pct(dists, 0.9), dists[-1] if dists else float("nan"),
        close_01, len(pts_map)))
    print("SCAN_TO_GLOBAL %s" % g_cat)
    print("SAVED_OCCUPIED_COVERED %d/%d GLOBAL_LETHAL=%d SAVED_OCCUPIED=%d" % (
        covered, len(saved_occ), len(global_lethal), len(saved_occ)))
    if not saved_occ or covered != len(saved_occ):
        failures.append("saved map occupied cells not all covered by global costmap")
    if g_cat["lethal"] + g_cat["inscribed"] <= 0:
        failures.append("live scan not marked in global costmap")
    if pct(dists, 0.5) > 0.10:
        failures.append("scan/map near-wall median distance %.3f m > 0.10 m" % pct(dists, 0.5))

    t_odom = node.tf_buffer.lookup_transform("odom", scan.header.frame_id, stamp,
                                             rclpy.duration.Duration(seconds=0.5))
    oyaw = yaw_of(t_odom.transform.rotation)
    ox = t_odom.transform.translation.x
    oy = t_odom.transform.translation.y
    local_lethal = occupied_points(lc)
    local_cats = {"lethal": 0, "inscribed": 0, "other": 0}
    local_dists = []
    lx0 = lc.info.origin.position.x
    ly0 = lc.info.origin.position.y
    lx1 = lx0 + lc.info.width * lc.info.resolution
    ly1 = ly0 + lc.info.height * lc.info.resolution
    for i, r in enumerate(scan.ranges):
        if not math.isfinite(r) or r < scan.range_min or r > min(scan.range_max, 3.0):
            continue
        a = scan.angle_min + i * scan.angle_increment
        x = ox + r * math.cos(a + oyaw)
        y = oy + r * math.sin(a + oyaw)
        if not (lx0 <= x <= lx1 and ly0 <= y <= ly1):
            continue
        gv = grid_value(lc, x, y)
        if gv == 100:
            local_cats["lethal"] += 1
        elif gv == 99:
            local_cats["inscribed"] += 1
        else:
            local_cats["other"] += 1
        local_dists.append(nearest_dist(x, y, local_lethal))
    local_dists.sort()
    total_local = sum(local_cats.values())
    good_local = local_cats["lethal"] + local_cats["inscribed"]
    print("SCAN_TO_LOCAL points_in_window=%d cats=%s nearest_lethal_m median=%.3f p90=%.3f" % (
        total_local, local_cats, pct(local_dists, 0.5), pct(local_dists, 0.9)))
    if total_local < 20 or good_local < 0.8 * total_local:
        failures.append("local obstacle layer weak marking: %s" % local_cats)
    if pct(local_dists, 0.5) > 0.05:
        failures.append("local scan->lethal median %.3f > 0.05" % pct(local_dists, 0.5))

    for _ in range(3):
        rclpy.spin_once(node, timeout_sec=0.05)
    print("CMD_VEL messages=%d" % node.cmd_vel_count)
    if node.cmd_vel_count != 0:
        failures.append("cmd_vel messages observed: %d" % node.cmd_vel_count)

    if failures:
        for f in failures:
            print("FAIL:", f)
        rc = 1
    else:
        print("PASS: costmap footprint/inflation/obstacle/scan-map checks")
        rc = 0
    node.destroy_node()
    rclpy.shutdown()
    return rc


if __name__ == "__main__":
    sys.exit(main())
