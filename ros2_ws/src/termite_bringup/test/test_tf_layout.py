#!/usr/bin/env python3
"""静态 TF 布局纯数据校验（不需要 ROS）。"""
import math

from termite_bringup.tf_layout import STATIC_TRANSFORMS


def test_static_transforms_connect_all_sensor_frames():
    parents = {parent for parent, _child, *_rest in STATIC_TRANSFORMS}
    children = {child for _parent, child, *_rest in STATIC_TRANSFORMS}
    assert len(STATIC_TRANSFORMS) == len(children), 'child frame duplicated'

    # 所有传感器 frame_id 都必须挂在 TF 树上并最终回到 base_footprint
    assert parents <= children | {'base_footprint'}
    assert {'base_link', 'imu_link', 'laser', 'k230_camera', 'radar', 'esp32_csi'} <= children
    assert 'base_footprint' in parents

    for _parent, child, x, y, z, yaw in STATIC_TRANSFORMS:
        assert child
        assert all(math.isfinite(float(v)) for v in (x, y, z, yaw))


def test_base_footprint_is_tree_root():
    children = {child for _parent, child, *_rest in STATIC_TRANSFORMS}
    assert 'base_footprint' not in children
    assert ('base_footprint', 'base_link', 0.0, 0.0, 0.0, 0.0) in STATIC_TRANSFORMS
