cmake_minimum_required(VERSION 3.16)

project(WearCoreDevices VERSION 0.1.0 LANGUAGES C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

add_library(wearcore_devices STATIC
    src/wearcore_device.c
)
target_include_directories(wearcore_devices PUBLIC include)

add_library(wearcore_goldfish STATIC
    android/goldfish/goldfish_fb.c
    android/goldfish/goldfish_interrupt.c
    android/goldfish/goldfish_bus.c
    android/goldfish/goldfish_legacy_board.c
    android/goldfish/goldfish_timer.c
)
target_include_directories(wearcore_goldfish PUBLIC android/goldfish)

if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(wearcore_devices PRIVATE -Wall -Wextra -Werror -pedantic)
    target_compile_options(wearcore_goldfish PRIVATE -Wall -Wextra -Werror -pedantic)
endif()

include(CTest)

# Release builds define NDEBUG, which would compile the assert-based test
# checks away. Keep assertions enabled for every test executable regardless
# of the selected library build type.
function(wearcore_enable_test_assertions target)
    if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
        target_compile_options(${target} PRIVATE -UNDEBUG)
    endif()
endfunction()

if(BUILD_TESTING)
    add_executable(test_wearcore_devices tests/test_devices.c)
    target_link_libraries(test_wearcore_devices PRIVATE wearcore_devices)
    wearcore_enable_test_assertions(test_wearcore_devices)
    add_test(NAME wearcore_devices COMMAND test_wearcore_devices)

    add_executable(test_goldfish_framebuffer android/goldfish/test_goldfish_fb.c)
    target_link_libraries(test_goldfish_framebuffer PRIVATE wearcore_goldfish)
    wearcore_enable_test_assertions(test_goldfish_framebuffer)
    add_test(NAME goldfish_framebuffer COMMAND test_goldfish_framebuffer)

    add_executable(test_goldfish_interrupt android/goldfish/test_goldfish_interrupt.c)
    target_link_libraries(test_goldfish_interrupt PRIVATE wearcore_goldfish)
    wearcore_enable_test_assertions(test_goldfish_interrupt)
    add_test(NAME goldfish_interrupt COMMAND test_goldfish_interrupt)

    add_executable(test_goldfish_bus android/goldfish/test_goldfish_bus.c)
    target_link_libraries(test_goldfish_bus PRIVATE wearcore_goldfish)
    wearcore_enable_test_assertions(test_goldfish_bus)
    add_test(NAME goldfish_bus COMMAND test_goldfish_bus)

    add_executable(test_goldfish_legacy_board android/goldfish/test_goldfish_legacy_board.c)
    target_link_libraries(test_goldfish_legacy_board PRIVATE wearcore_goldfish)
    wearcore_enable_test_assertions(test_goldfish_legacy_board)
    add_test(NAME goldfish_legacy_board COMMAND test_goldfish_legacy_board)

    add_executable(test_goldfish_timer android/goldfish/test_goldfish_timer.c)
    target_link_libraries(test_goldfish_timer PRIVATE wearcore_goldfish)
    wearcore_enable_test_assertions(test_goldfish_timer)
    add_test(NAME goldfish_timer COMMAND test_goldfish_timer)
endif()
