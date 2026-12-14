cmake_minimum_required(VERSION 3.20)
project(orderflow CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

option(ORDERFLOW_SANITIZE "Build with AddressSanitizer and UndefinedBehaviorSanitizer" OFF)
option(ORDERFLOW_WERROR "Treat warnings as errors" OFF)

find_package(ZLIB REQUIRED)

add_library(orderflow_warnings INTERFACE)
target_compile_options(orderflow_warnings INTERFACE -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wno-sign-conversion)
if(ORDERFLOW_WERROR)
  target_compile_options(orderflow_warnings INTERFACE -Werror)
endif()
if(ORDERFLOW_SANITIZE)
  add_compile_options(-fsanitize=address,undefined -fno-omit-frame-pointer)
  add_link_options(-fsanitize=address,undefined)
endif()

add_library(orderflow_core INTERFACE)
target_include_directories(orderflow_core INTERFACE cpp/include)
target_link_libraries(orderflow_core INTERFACE ZLIB::ZLIB orderflow_warnings)

add_executable(orderflow_cpp cpp/src/main.cpp)
target_link_libraries(orderflow_cpp PRIVATE orderflow_core)

add_executable(orderflow_tests cpp/tests/tests.cpp)
target_link_libraries(orderflow_tests PRIVATE orderflow_core)
enable_testing()
add_test(NAME unit COMMAND orderflow_tests)
