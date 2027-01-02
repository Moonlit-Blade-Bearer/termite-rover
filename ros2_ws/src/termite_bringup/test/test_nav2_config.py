#!/usr/bin/env python3
"""Nav2 配置 / 行为树 / 地图快照的静态校验（不需要 ROS/Jetson）。

跑法：
    PYTHONPATH=ros2_ws/src/termite_bringup python -m pytest \
        ros2_ws/src/termite_bringup/test/test_nav2_config.py -q
"""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from termite_bringup import ackermann_core as ack

REPO = Path(__file__).resolve().parents[4]
PARAMS_PATH = REPO / "ros2_ws" / "src" / "termite_bringup" / "config" / "nav2_params.yaml"
OFFLINE_DIR = REPO / "scripts" / "nav2_offline"
ROOT_PREFIX = "/root/ros2_ws/"


def _load_params():
    with open(PARAMS_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _parse_footprint(text):
    pts = json.loads(text)
    xs = [float(p[0]) for p in pts]
    ys = [float(p[1]) for p in pts]
    return xs, ys


def _pgm_header(path):
    data = path.read_bytes()
    tokens = []
    i = 0
    while len(tokens) < 4 and i < len(data):
        while i < len(data) and data[i:i + 1].isspace():
            i += 1
        if data[i:i + 1] == b"#":
            while i < len(data) and data[i:i + 1] != b"\n":
                i += 1
            continue
        j = i
        while j < len(data) and not data[j:j + 1].isspace():
            j += 1
        tokens.append(data[i:j])
        i = j
    assert tokens[0] == b"P5"
    return int(tokens[1]), int(tokens[2]), int(tokens[3])


def _root_map_path(container_path):
    assert container_path.startswith(ROOT_PREFIX), container_path
    rel = container_path[len(ROOT_PREFIX):]
    if rel.startswith("maps/"):
        return REPO / rel
    return REPO / "ros2_ws" / rel


def test_rpp_ackermann_flags_and_limits():
    data = _load_params()
    cs = data["controller_server"]["ros__parameters"]
    fp = cs["FollowPath"]
    assert fp["plugin"] == (
        "nav2_regulated_pure_pursuit_controller::RegulatedPurePursuitController"
    )
    assert fp["use_rotate_to_heading"] is False
    assert fp["allow_reversing"] is False
    assert 0.0 < fp["desired_linear_vel"] <= 0.40
    assert fp["regulated_linear_scaling_min_speed"] <= fp["desired_linear_vel"]
    assert fp["regulated_linear_scaling_min_radius"] >= 0.45
    assert fp["min_lookahead_dist"] <= fp["max_lookahead_dist"]
    assert fp["lookahead_time"] > 0.0
    # 2026-12-15 离线 RPP 仿真调参结果，防止无意回退
    assert fp["lookahead_dist"] == pytest.approx(0.45)
    assert fp["min_lookahead_dist"] == pytest.approx(0.25)
    assert fp["max_lookahead_dist"] == pytest.approx(0.75)
    assert fp["lookahead_time"] == pytest.approx(1.2)
    assert cs["min_x_velocity_threshold"] > 0.0
    assert cs["general_goal_checker"]["xy_goal_tolerance"] > 0.0

    # 2026-12-15 统一：与 odom_publisher 对 /cmd_vel 的 0.20 m/s / 0.50 rad/s 限幅一致
    assert fp["desired_linear_vel"] == pytest.approx(0.20)
    vs = data["velocity_smoother"]["ros__parameters"]
    assert vs["max_velocity"][0] == pytest.approx(0.20)
    assert vs["max_velocity"][2] == pytest.approx(0.50)
    assert vs["min_velocity"][0] == pytest.approx(-0.20)
    assert vs["min_velocity"][2] == pytest.approx(-0.50)
    assert vs["max_accel"][0] > 0.0
    assert vs["max_accel"][2] > 0.0
    assert data["behavior_server"]["ros__parameters"]["max_rotational_vel"] == pytest.approx(0.50)


def test_planner_smac_dubin_min_radius_and_no_smoothing():
    data = _load_params()
    planner = data["planner_server"]["ros__parameters"]["GridBased"]
    assert planner["plugin"] == "nav2_smac_planner/SmacPlannerHybrid"
    assert planner["motion_model_for_search"] == "DUBIN"
    assert planner["smooth_path"] is False
    assert planner["minimum_turning_radius"] == pytest.approx(0.45)
    assert planner["minimum_turning_radius"] >= ack.R_MIN
    assert planner["angle_quantization_bins"] > 0
    assert planner["max_planning_time"] > 0.0


def test_costmaps_footprint_and_inflation():
    data = _load_params()
    min_turn = data["planner_server"]["ros__parameters"]["GridBased"][
        "minimum_turning_radius"
    ]
    for key in ("global_costmap", "local_costmap"):
        cfg = data[key][key]["ros__parameters"]
        xs, ys = _parse_footprint(cfg["footprint"])
        assert max(xs) - min(xs) == pytest.approx(0.304, abs=0.002)
        assert max(ys) - min(ys) == pytest.approx(0.268, abs=0.002)
        assert (max(xs) + min(xs)) == pytest.approx(0.0, abs=1e-6)
        assert (max(ys) + min(ys)) == pytest.approx(0.0, abs=1e-6)
        assert cfg["footprint_padding"] == pytest.approx(0.02)
        assert cfg["resolution"] == pytest.approx(0.05)
        assert cfg["inflation_layer"]["inflation_radius"] >= min_turn * 1.2 - 1e-9
        assert cfg["inflation_layer"]["cost_scaling_factor"] > 0.0
        assert cfg["obstacle_layer"]["scan"]["topic"] == "/scan"
        assert cfg["obstacle_layer"]["scan"]["obstacle_max_range"] <= 3.0
        assert cfg["obstacle_layer"]["scan"]["raytrace_max_range"] >= 3.0
        expected_plugins = (
            ["obstacle_layer", "inflation_layer"]
            if key == "local_costmap"
            else ["static_layer", "obstacle_layer", "inflation_layer"]
        )
        assert cfg["plugins"] == expected_plugins

    local = data["local_costmap"]["local_costmap"]["ros__parameters"]
    assert isinstance(local["width"], int) and not isinstance(local["width"], bool)
    assert isinstance(local["height"], int) and not isinstance(local["height"], bool)
    assert local["rolling_window"] is True
    assert local["global_frame"] == "odom"
    assert local["robot_base_frame"] == "base_footprint"

    global_cm = data["global_costmap"]["global_costmap"]["ros__parameters"]
    assert global_cm["global_frame"] == "map"
    assert global_cm["robot_base_frame"] == "base_footprint"
    assert global_cm["track_unknown_space"] is True
    assert global_cm["static_layer"]["map_subscribe_transient_local"] is True


def test_behavior_tree_has_no_spin_and_files_exist():
    data = _load_params()
    behavior = data["behavior_server"]["ros__parameters"]
    assert "spin" not in behavior["behavior_plugins"]
    assert behavior["behavior_plugins"] == ["backup", "drive_on_heading", "wait", "assisted_teleop"]
    for key, value in behavior.items():
        if isinstance(value, dict):
            assert "/Spin" not in str(value.get("plugin", ""))

    bt = data["bt_navigator"]["ros__parameters"]
    for key, expected_node in [
        ("default_nav_to_pose_bt_xml", "ComputePathToPose"),
        ("default_nav_through_poses_bt_xml", "ComputePathThroughPoses"),
    ]:
        path = _root_map_path(bt[key])
        assert path.is_file(), path
        root = ET.parse(path).getroot()
        tags = [el.tag for el in root.iter()]
        assert expected_node in tags
        assert "FollowPath" in tags
        assert "BackUp" in tags
        assert not any("Spin" in tag for tag in tags), path
    for plugin in (
        "nav2_compute_path_to_pose_action_bt_node",
        "nav2_follow_path_action_bt_node",
        "nav2_back_up_action_bt_node",
        "nav2_clear_costmap_service_bt_node",
    ):
        assert plugin in bt["plugin_lib_names"]


def test_amcl_frames_and_topics():
    data = _load_params()
    amcl = data["amcl"]["ros__parameters"]
    assert amcl["base_frame_id"] == "base_footprint"
    assert amcl["global_frame_id"] == "map"
    assert amcl["odom_frame_id"] == "odom"
    assert amcl["scan_topic"] == "/scan"
    assert "DifferentialMotionModel" in amcl["robot_model_type"]
    assert amcl["tf_broadcast"] is True


def test_saved_map_and_map_server_path():
    data = _load_params()
    ms = data["map_server"]["ros__parameters"]
    assert ms["yaml_filename"].startswith(ROOT_PREFIX)
    map_yaml = _root_map_path(ms["yaml_filename"])
    assert map_yaml.is_file(), map_yaml
    with open(map_yaml, encoding="utf-8") as f:
        meta = yaml.safe_load(f)
    assert meta["mode"] == "trinary"
    assert meta["resolution"] == pytest.approx(0.05)
    assert meta["origin"][0] == pytest.approx(-0.525)
    assert meta["origin"][1] == pytest.approx(-0.636)
    image = map_yaml.parent / meta["image"]
    assert image.is_file(), image
    width, height, maxval = _pgm_header(image)
    assert (width, height, maxval) == (67, 79, 255)
    assert image.stat().st_size > width * height


def test_cmd_vel_mux_config_and_single_owner():
    base = REPO / "ros2_ws" / "src" / "termite_bringup"
    with open(base / "config" / "cmd_vel_mux.yaml", encoding="utf-8") as f:
        mux = yaml.safe_load(f)["cmd_vel_mux"]["ros__parameters"]
    assert mux["manual_topic"] == "/cmd_vel_manual"
    assert mux["auto_topic"] == "/cmd_vel_nav_smoothed"
    assert mux["output_topic"] == "/cmd_vel"
    assert mux["max_linear"] == pytest.approx(0.20)
    assert mux["max_angular"] == pytest.approx(0.50)
    assert mux["manual_hold"] == pytest.approx(1.0)
    assert mux["manual_timeout"] == pytest.approx(0.5)
    assert mux["auto_timeout"] == pytest.approx(0.5)

    # /cmd_vel 唯一发布者：基础栈常驻 mux（respawn）
    robot_launch = (base / "launch" / "robot.launch.py").read_text(encoding="utf-8")
    assert "cmd_vel_mux" in robot_launch
    assert "cmd_vel_mux.yaml" in robot_launch
    assert "respawn=True" in robot_launch

    # 手柄走 mux 的 manual 输入，不能直接写 /cmd_vel
    with open(base / "config" / "teleop.yaml", encoding="utf-8") as f:
        teleop = yaml.safe_load(f)["joy_teleop"]["ros__parameters"]
    assert teleop["cmd_vel_topic"] == "/cmd_vel_manual"
    joy_src = (base / "termite_bringup" / "joy_teleop.py").read_text(encoding="utf-8")
    assert "'cmd_vel_topic', '/cmd_vel_manual'" in joy_src

    # 节点默认 auto_topic 与配置一致（离线脚本不传 yaml 也不会错位）
    mux_src = (base / "termite_bringup" / "cmd_vel_mux.py").read_text(encoding="utf-8")
    assert "'auto_topic', '/cmd_vel_nav_smoothed'" in mux_src
    offline_mux = (OFFLINE_DIR / "check_cmd_vel_mux.py").read_text(encoding="utf-8")
    assert "/cmd_vel_nav_smoothed" in offline_mux

    # Nav2 默认不再起第二个 mux；隔离离线测试仍可显式 use_mux:=true
    launch_path = base / "launch" / "nav2_auto.launch.py"
    assert launch_path.is_file(), launch_path
    text = launch_path.read_text(encoding="utf-8")
    assert "cmd_vel_nav_smoothed" in text
    assert "termite_bringup.cmd_vel_mux" in text
    assert "'use_mux', default_value='false'" in text
    assert (REPO / "scripts" / "nav2_auto.sh").is_file()


def test_linux_joy_resets_on_disconnect():
    src = (
        REPO / "ros2_ws" / "src" / "termite_bringup" / "termite_bringup" / "linux_joy.py"
    ).read_text(encoding="utf-8")
    assert "reset_state(self.axes, self.buttons)" in src
    assert "if self.fd is None:" in src
    # 非阻塞 read 返回 0（EOF）与读错误分支都要复位，避免旧摇杆值一直重发
    assert src.count("reset_state(self.axes, self.buttons)") >= 4


def test_waypoint_patrol_config_and_scripts():
    from termite_bringup.waypoint_core import parse_waypoints

    wp_path = REPO / "ros2_ws" / "src" / "termite_bringup" / "config" / "waypoints_patrol.yaml"
    with open(wp_path, encoding="utf-8") as f:
        frame, waypoints = parse_waypoints(yaml.safe_load(f))
    assert frame == "map"
    assert len(waypoints) == 5
    patrol_py = (
        REPO / "ros2_ws" / "src" / "termite_bringup" / "termite_bringup" / "waypoint_patrol.py"
    )
    assert patrol_py.is_file()
    text = patrol_py.read_text(encoding="utf-8")
    assert "NavigateToPose" in text
    assert "cancel_goal_async" in text
    assert (REPO / "scripts" / "nav2_patrol.sh").is_file()


def test_foxglove_bridge_and_layout():
    layout_path = REPO / "foxglove" / "termite_layout.json"
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    config_ids = set(layout["configById"])
    assert config_ids == {
        "3D!termite",
        "Plot!speed",
        "Plot!battery",
        "Plot!imu",
        "Plot!csi",
        "RawMessages!radar",
        "RawMessages!vision",
        "RosOut!logs",
    }
    assert layout["configById"]["3D!termite"]["followTf"] == "base_footprint"
    assert layout["configById"]["3D!termite"]["topics"]["/scan"]["visible"] is True
    assert layout["configById"]["3D!termite"]["topics"]["/map"]["visible"] is True
    speed_paths = {p["value"] for p in layout["configById"]["Plot!speed"]["paths"]}
    assert "/cmd_vel.linear.x" in speed_paths
    assert "/odometry/filtered.twist.twist.linear.x" in speed_paths
    assert "/cmd_vel.angular.z" in speed_paths
    battery_paths = {p["value"] for p in layout["configById"]["Plot!battery"]["paths"]}
    assert battery_paths == {"/ros_robot_controller/battery.data"}
    imu_paths = {p["value"] for p in layout["configById"]["Plot!imu"]["paths"]}
    assert "/ros_robot_controller/imu_raw.linear_acceleration.x" in imu_paths
    assert "/ros_robot_controller/imu_raw.angular_velocity.z" in imu_paths
    csi_paths = {p["value"] for p in layout["configById"]["Plot!csi"]["paths"]}
    assert csi_paths == {
        "/wifi/csi/rssi.data",
        "/wifi/csi/amp_mean.data",
        "/wifi/csi/rate_hz.data",
    }

    used_ids = set()

    def _collect(node):
        if isinstance(node, str):
            used_ids.add(node)
        elif isinstance(node, dict):
            _collect(node["first"])
            _collect(node["second"])

    _collect(layout["layout"])
    assert used_ids == config_ids

    script = (REPO / "scripts" / "foxglove_bridge.sh").read_text(encoding="utf-8")
    assert "termite-foxglove:humble" in script
    assert 'capabilities:="[connectionGraph]"' in script
    assert "clientPublish" not in script
    assert "--stop" in script and "--detach" in script
    dockerfile = (REPO / "docker" / "foxglove.Dockerfile").read_text(encoding="utf-8")
    assert "ros-humble-foxglove-bridge_0.8.5" in dockerfile
    assert "ros-humble-vision-msgs" in dockerfile
    assert "154d3fdf18ad00f2e448a44427507cd7ec11ee59564791fd214cfa53e4fa4187" in dockerfile
    deploy_text = (REPO / "scripts" / "deploy.ps1").read_text(encoding="utf-8")
    assert "foxglove.Dockerfile" in deploy_text
    assert "rrc_guard.py" in deploy_text
    assert (REPO / "docs" / "Foxglove与RemoteSSH.md").is_file()


def test_rrc_guard_and_health_script():
    guard = (REPO / "docker" / "rrc_guard.py").read_text(encoding="utf-8")
    assert "/ros_robot_controller/imu_raw" in guard
    assert "/ros_robot_controller/battery" in guard
    assert "ros_robot_controller/ros_robot_controller --ros-args" in guard
    assert "pkill" in guard and "-TERM" in guard
    assert "max-attempts" in guard and "dry-run" in guard
    entry = (REPO / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
    assert "rrc_guard.py" in entry
    assert "exec ros2 launch termite_bringup mapping.launch.py" in entry
    health = (REPO / "scripts" / "health.sh").read_text(encoding="utf-8")
    assert "health_probe" in health
    assert "ros2 node list" not in health
    assert "ros2 topic hz" not in health
    assert "/ros_robot_controller/battery" in health
    assert "/detections" in health
    assert "'/cmd_vel'" in health


def test_deploy_ps1_has_utf8_bom_for_windows_powershell():
    # Windows PowerShell 5.1 需要 BOM 才能按 UTF-8 解析中文脚本
    data = (REPO / "scripts" / "deploy.ps1").read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")


def test_offline_scripts_present():
    for name in [
        "run_checks.sh",
        "run_on_jetson.ps1",
        "check_amcl.py",
        "check_planner.py",
        "check_costmap.py",
        "check_cmd_vel_mux.py",
        "fake_base_tf.py",
        "probe_auto_launch.py",
        "smoke_amcl_launch.sh",
        "smoke_bag_replay.sh",
        "mock_patrol_server.py",
        "smoke_patrol_mock.sh",
        "rpp_sim.py",
        "README.md",
    ]:
        assert (OFFLINE_DIR / name).is_file(), name
    runner = (OFFLINE_DIR / "run_on_jetson.ps1").read_text(encoding="utf-8")
    assert "'patrol'" in runner
    assert "smoke_patrol_mock.sh" in runner
    assert (REPO / "scripts" / "mapping_session.sh").is_file()
