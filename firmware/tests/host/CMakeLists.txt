cmake_minimum_required(VERSION 3.16)
project(termite_firmware_host LANGUAGES C CXX)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_CXX_STANDARD 14)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

option(FIRMWARE_HOST_ANALYZE "用 gcc/g++ -fanalyzer 编译（有 warning 即失败）" OFF)
option(FIRMWARE_HOST_SANITIZE "用 ASan/UBSan 编译运行" OFF)

find_package(Python3 COMPONENTS Interpreter REQUIRED)

# configure 阶段从 0003 补丁提取自研模块源码（gamepad_ctrl / host_watchdog / xinput_parse）
set(EXTRACT_DIR ${CMAKE_BINARY_DIR}/extracted)
execute_process(
    COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/extract_sources.py --dest ${EXTRACT_DIR}
    WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
    RESULT_VARIABLE _extract_rc
    OUTPUT_VARIABLE _extract_out
    ERROR_VARIABLE _extract_err
)
if(NOT _extract_rc EQUAL 0)
    message(FATAL_ERROR "源码提取失败：${_extract_out} ${_extract_err}")
endif()

include(CTest)

if(BUILD_TESTING)
    add_compile_options(-Wall -Wextra)
    if(FIRMWARE_HOST_ANALYZE)
        add_compile_options(-fanalyzer -O0)
    endif()
    if(FIRMWARE_HOST_SANITIZE)
        add_compile_options(-fsanitize=address,undefined -fno-sanitize=alignment -fno-omit-frame-pointer)
        add_link_options(-fsanitize=address,undefined)
    endif()

    set(HERE ${CMAKE_CURRENT_SOURCE_DIR})

    # ---------------- C++ 目标（自研模块 + 对应测试） ----------------
    add_executable(gamepad_ctrl_test
        ${HERE}/test_gamepad_ctrl.cpp
        ${EXTRACT_DIR}/Hiwonder/System/gamepad_ctrl.cpp)
    target_include_directories(gamepad_ctrl_test PRIVATE
        ${HERE}/stubs
        ${EXTRACT_DIR}/Hiwonder/System)

    add_executable(xinput_parse_test
        ${HERE}/test_xinput_parse.cpp
        ${EXTRACT_DIR}/Hiwonder/USB_HOST/xinput_parse.hpp)
    target_include_directories(xinput_parse_test PRIVATE
        ${HERE}/stubs
        ${EXTRACT_DIR}/Hiwonder/USB_HOST)

    add_executable(host_watchdog_test
        ${HERE}/test_host_watchdog.cpp
        ${EXTRACT_DIR}/Hiwonder/System/host_watchdog.cpp)
    target_include_directories(host_watchdog_test PRIVATE
        ${EXTRACT_DIR}/Hiwonder/System)

    # ---------------- C 目标（厂商文件 / CAN 编解码） ----------------
    add_executable(packet_handle_test
        ${HERE}/test_packet_handle.c
        ${HERE}/fixtures/packet_handle.c)
    target_include_directories(packet_handle_test PRIVATE ${HERE}/stubs/packet)

    add_executable(ackermann_chassis_test
        ${HERE}/test_ackermann_chassis.c
        ${HERE}/fixtures/ackermann_chassis.c)
    target_include_directories(ackermann_chassis_test PRIVATE ${HERE}/stubs/ackermann)
    target_compile_options(ackermann_chassis_test PRIVATE -Wno-unused-parameter)
    target_link_libraries(ackermann_chassis_test PRIVATE m)

    add_executable(can_protocol_test
        ${HERE}/test_can_protocol.c
        ${HERE}/can_codec/can_protocol.c)
    target_include_directories(can_protocol_test PRIVATE ${HERE}/can_codec)

    add_executable(can_node_test
        ${HERE}/test_can_node.c
        ${HERE}/can_codec/can_node.c
        ${HERE}/can_codec/can_protocol.c)
    target_include_directories(can_node_test PRIVATE ${HERE}/can_codec)

    add_executable(can_bxcan_test
        ${HERE}/test_can_bxcan.c
        ${HERE}/can_codec/can_bxcan.c
        ${HERE}/can_codec/can_protocol.c)
    target_include_directories(can_bxcan_test PRIVATE ${HERE}/can_codec)

    # ---------------- ctest 注册 ----------------
    foreach(case IN ITEMS no_frames forward backward turn_left turn_right
                          diag_b diag_h diag_d diag_f deadzone deadman
                          release_timeout link_loss usb_disconnect speed_set
                          speed_down_clamp speed_up_clamp)
        add_test(NAME gamepad_${case} COMMAND gamepad_ctrl_test ${case})
    endforeach()

    add_test(NAME xinput_groups COMMAND xinput_parse_test)
    add_test(NAME xinput_fuzz COMMAND xinput_parse_test fuzz 200000)
    add_test(NAME watchdog_cases COMMAND host_watchdog_test)
    add_test(NAME packet_bounds COMMAND packet_handle_test)
    add_test(NAME packet_fuzz COMMAND packet_handle_test fuzz 200000)
    add_test(NAME ackermann_chassis COMMAND ackermann_chassis_test)
    add_test(NAME can_protocol_groups COMMAND can_protocol_test)
    add_test(NAME can_protocol_fuzz COMMAND can_protocol_test fuzz 200000)
    add_test(NAME can_node_groups COMMAND can_node_test)
    add_test(NAME can_bxcan_groups COMMAND can_bxcan_test)
endif()
