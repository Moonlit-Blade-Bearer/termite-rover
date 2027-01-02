"""Nav2 自动导航启动（在 termite-nav2:humble 容器里跑）。

包含：planner/controller/smoother/behavior/bt/waypoint/velocity_smoother +
lifecycle_manager，可选 map_server + AMCL。
/cmd_vel 的仲裁由 termite_ros2 基础栈 robot.launch.py 常驻的 cmd_vel_mux
独占负责；本 launch 默认 use_mux:=false，只有隔离离线测试时才显式开。

命令链（车上生产）：
  controller_server ── cmd_vel_nav ─┐
  behavior_server  ── cmd_vel_nav ──┼─> velocity_smoother ─ cmd_vel_nav_smoothed
                                     └─> (robot.launch) cmd_vel_mux ─> /cmd_vel

两种定位方式：
  use_amcl:=false（默认）：用现有 slam_toolbox 发布的 /map 和 map->odom
      （建图容器还在跑时直接可用；也对应 slam_toolbox localization 模式）。
  use_amcl:=true：由 map_server 加载保存地图 + AMCL 广播 map->odom；
      使用前必须先停掉 slam_toolbox（否则 /map 和 map->odom 抢发布）。

用法（Jetson 上）：
  docker run --rm -it --net host --ipc host --cpus=2 \
    -e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0 \
    -v /home/chl/ros2_ws:/root/ros2_ws \
    termite-nav2:humble bash -lc '
      source /opt/ros/humble/setup.bash
      ros2 launch /root/ros2_ws/src/termite_bringup/launch/nav2_auto.launch.py \
        params_file:=/root/ros2_ws/src/termite_bringup/config/nav2_params.yaml \
        mux_params:=/root/ros2_ws/src/termite_bringup/config/cmd_vel_mux.yaml'
"""
import os

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.descriptions import ParameterFile
from nav2_common.launch import RewrittenYaml

LIFECYCLE_BASE = [
    'controller_server',
    'smoother_server',
    'planner_server',
    'behavior_server',
    'bt_navigator',
    'waypoint_follower',
    'velocity_smoother',
]

REMAP_TF = [('/tf', 'tf'), ('/tf_static', 'tf_static')]


def _is_on(value):
    return str(value).lower() in ('true', '1', 'on', 'yes')


def generate_launch_description():
    params_file = LaunchConfiguration('params_file')
    mux_params = LaunchConfiguration('mux_params')
    termite_src = LaunchConfiguration('termite_src')
    use_sim_time = LaunchConfiguration('use_sim_time')
    autostart = LaunchConfiguration('autostart')
    use_amcl = LaunchConfiguration('use_amcl')
    use_mux = LaunchConfiguration('use_mux')
    initial_pose_x = LaunchConfiguration('initial_pose_x')
    initial_pose_y = LaunchConfiguration('initial_pose_y')
    initial_pose_z = LaunchConfiguration('initial_pose_z')
    initial_pose_yaw = LaunchConfiguration('initial_pose_yaw')

    configured_params = ParameterFile(
        RewrittenYaml(
            source_file=params_file,
            root_key='',
            param_rewrites={'use_sim_time': use_sim_time},
            convert_types=True),
        allow_substs=True)

    declare_params = DeclareLaunchArgument(
        'params_file',
        default_value='/root/ros2_ws/src/termite_bringup/config/nav2_params.yaml')
    declare_mux_params = DeclareLaunchArgument(
        'mux_params',
        default_value='/root/ros2_ws/src/termite_bringup/config/cmd_vel_mux.yaml')
    declare_termite_src = DeclareLaunchArgument(
        # PYTHONPATH 要指到包含 termite_bringup/ 包目录的父目录
        'termite_src', default_value='/root/ros2_ws/src/termite_bringup')
    declare_use_sim_time = DeclareLaunchArgument('use_sim_time', default_value='false')
    declare_autostart = DeclareLaunchArgument('autostart', default_value='true')
    declare_use_amcl = DeclareLaunchArgument(
        'use_amcl', default_value='false',
        description='true=map_server+AMCL（先停 slam_toolbox）；false=外部 /map+map->odom')
    declare_use_mux = DeclareLaunchArgument(
        'use_mux', default_value='false',
        description='仅隔离离线测试时设 true；车上 /cmd_vel 由基础栈 cmd_vel_mux 独占')
    declare_ipx = DeclareLaunchArgument('initial_pose_x', default_value='0.0')
    declare_ipy = DeclareLaunchArgument('initial_pose_y', default_value='0.0')
    declare_ipz = DeclareLaunchArgument('initial_pose_z', default_value='0.0')
    declare_ipyaw = DeclareLaunchArgument('initial_pose_yaw', default_value='0.0')

    def _extra_nodes(context):
        if not _is_on(context.perform_substitution(use_amcl)):
            return []
        return [
            Node(
                package='nav2_map_server',
                executable='map_server',
                name='map_server',
                output='screen',
                parameters=[configured_params],
                remappings=REMAP_TF),
            Node(
                package='nav2_amcl',
                executable='amcl',
                name='amcl',
                output='screen',
                parameters=[configured_params, {
                    'set_initial_pose': True,
                    'initial_pose.x': initial_pose_x,
                    'initial_pose.y': initial_pose_y,
                    'initial_pose.z': initial_pose_z,
                    'initial_pose.yaw': initial_pose_yaw,
                }],
                remappings=REMAP_TF),
        ]

    def _lifecycle_manager(context):
        nodes = list(LIFECYCLE_BASE)
        if _is_on(context.perform_substitution(use_amcl)):
            nodes = ['map_server', 'amcl'] + nodes
        return [
            Node(
                package='nav2_lifecycle_manager',
                executable='lifecycle_manager',
                name='lifecycle_manager_navigation',
                output='screen',
                parameters=[{
                    'use_sim_time': use_sim_time,
                    'autostart': autostart,
                    'node_names': nodes,
                    'bond_timeout': 4.0,
                    'attempt_respawn_reconnection': True,
                    'node_respawn_delay': 0.0,
                }],
            ),
        ]

    def _mux_process(context):
        if not _is_on(context.perform_substitution(use_mux)):
            return []
        src = context.perform_substitution(termite_src)
        mux_yaml = context.perform_substitution(mux_params)
        env = dict(os.environ)
        env['PYTHONPATH'] = src + ':' + env.get('PYTHONPATH', '')
        return [ExecuteProcess(
            cmd=['python3', '-m', 'termite_bringup.cmd_vel_mux',
                 '--ros-args', '--params-file', mux_yaml],
            additional_env={'PYTHONPATH': env['PYTHONPATH']},
            output='screen',
        )]

    controller = Node(
        package='nav2_controller',
        executable='controller_server',
        name='controller_server',
        output='screen',
        parameters=[configured_params],
        remappings=REMAP_TF + [('cmd_vel', 'cmd_vel_nav')])
    smoother = Node(
        package='nav2_smoother',
        executable='smoother_server',
        name='smoother_server',
        output='screen',
        parameters=[configured_params],
        remappings=REMAP_TF)
    planner = Node(
        package='nav2_planner',
        executable='planner_server',
        name='planner_server',
        output='screen',
        parameters=[configured_params],
        remappings=REMAP_TF)
    behavior = Node(
        package='nav2_behaviors',
        executable='behavior_server',
        name='behavior_server',
        output='screen',
        parameters=[configured_params],
        # 行为（backup 等）也过 velocity_smoother + mux，避免和 /cmd_vel 直发打架
        remappings=REMAP_TF + [('cmd_vel', 'cmd_vel_nav')])
    bt_navigator = Node(
        package='nav2_bt_navigator',
        executable='bt_navigator',
        name='bt_navigator',
        output='screen',
        parameters=[configured_params],
        remappings=REMAP_TF)
    waypoint_follower = Node(
        package='nav2_waypoint_follower',
        executable='waypoint_follower',
        name='waypoint_follower',
        output='screen',
        parameters=[configured_params],
        remappings=REMAP_TF)
    velocity_smoother = Node(
        package='nav2_velocity_smoother',
        executable='velocity_smoother',
        name='velocity_smoother',
        output='screen',
        parameters=[configured_params],
        remappings=REMAP_TF + [
            ('cmd_vel', 'cmd_vel_nav'),
            ('cmd_vel_smoothed', 'cmd_vel_nav_smoothed'),
        ])

    ld = LaunchDescription()
    ld.add_action(declare_params)
    ld.add_action(declare_mux_params)
    ld.add_action(declare_termite_src)
    ld.add_action(declare_use_sim_time)
    ld.add_action(declare_autostart)
    ld.add_action(declare_use_amcl)
    ld.add_action(declare_use_mux)
    ld.add_action(declare_ipx)
    ld.add_action(declare_ipy)
    ld.add_action(declare_ipz)
    ld.add_action(declare_ipyaw)
    ld.add_action(controller)
    ld.add_action(smoother)
    ld.add_action(planner)
    ld.add_action(behavior)
    ld.add_action(bt_navigator)
    ld.add_action(waypoint_follower)
    ld.add_action(velocity_smoother)
    ld.add_action(OpaqueFunction(function=_extra_nodes))
    ld.add_action(OpaqueFunction(function=_lifecycle_manager))
    ld.add_action(OpaqueFunction(function=_mux_process))
    return ld
