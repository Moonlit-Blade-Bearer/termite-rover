from glob import glob

from setuptools import setup

package_name = 'termite_bringup'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', glob('launch/*.launch.py')),
        ('share/' + package_name + '/config', glob('config/*.yaml')),
        ('share/' + package_name + '/config/nav2_bt', glob('config/nav2_bt/*.xml')),
    ],
    install_requires=[
        'setuptools',
        'dataclasses; python_version < "3.7"',
    ],
    zip_safe=True,
    maintainer='chl',
    maintainer_email='chl@localhost',
    description='白蚁探测无人车统一启动包',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'static_tf_pub = termite_bringup.static_tf:main',
            'linux_joy = termite_bringup.linux_joy:main',
            'joy_teleop = termite_bringup.joy_teleop:main',
            'vision_receiver = termite_bringup.vision_receiver:main',
            'wifi_csi_receiver = termite_bringup.wifi_csi_receiver:main',
            'csi_export = termite_bringup.csi_export:main',
            'csi_radar_align = termite_bringup.csi_radar_align:main',
            'csi_radar_features = termite_bringup.csi_radar_features:main',
            'termite_detector = termite_bringup.termite_detector:main',
            'time_align_monitor = termite_bringup.time_align_monitor:main',
            'fusion_grid = termite_bringup.fusion_grid:main',
            'cmd_vel_mux = termite_bringup.cmd_vel_mux:main',
        ],
    },
)
