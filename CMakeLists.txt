cmake_minimum_required(VERSION 3.24)
project(screen_studio_native VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_library(studio_native_core STATIC native/src/core.cpp)
target_include_directories(studio_native_core PUBLIC native/include)
target_compile_features(studio_native_core PUBLIC cxx_std_20)

if(MSVC)
  target_compile_options(studio_native_core PRIVATE /W4 /permissive-)
else()
  target_compile_options(studio_native_core PRIVATE -Wall -Wextra -Wpedantic)
endif()

option(STUDIO_BUILD_NATIVE_TESTS "Build standalone C++ tests" ON)
option(STUDIO_BUILD_PYTHON "Build capture_engine.pyd when pybind11 is available" ON)

if(STUDIO_BUILD_NATIVE_TESTS)
  enable_testing()
  add_executable(studio_native_tests native/tests/core_tests.cpp)
  target_link_libraries(studio_native_tests PRIVATE studio_native_core)
  add_test(NAME studio_native_tests COMMAND studio_native_tests)
endif()

if(STUDIO_BUILD_PYTHON)
  if(NOT Python_EXECUTABLE AND EXISTS "${CMAKE_SOURCE_DIR}/.venv/Scripts/python.exe")
    set(Python_EXECUTABLE "${CMAKE_SOURCE_DIR}/.venv/Scripts/python.exe" CACHE FILEPATH "Python interpreter used for the extension")
  endif()
  find_package(Python COMPONENTS Interpreter Development.Module QUIET)
  if(Python_Interpreter_FOUND)
    execute_process(
      COMMAND "${Python_EXECUTABLE}" -m pybind11 --cmakedir
      RESULT_VARIABLE PYBIND11_DIR_RESULT
      OUTPUT_VARIABLE PYBIND11_DIR
      OUTPUT_STRIP_TRAILING_WHITESPACE
      ERROR_QUIET
    )
    if(PYBIND11_DIR_RESULT EQUAL 0 AND EXISTS "${PYBIND11_DIR}")
      list(APPEND CMAKE_PREFIX_PATH "${PYBIND11_DIR}")
    endif()
  endif()
  find_package(pybind11 CONFIG QUIET)
  if(Python_FOUND AND pybind11_FOUND)
    pybind11_add_module(capture_engine native/bindings/module.cpp)
    target_link_libraries(capture_engine PRIVATE studio_native_core)
    target_include_directories(capture_engine PRIVATE native/include)
    set_target_properties(capture_engine PROPERTIES
      RUNTIME_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/screen_studio"
      LIBRARY_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/screen_studio"
    )
  else()
    message(STATUS "pybind11/Python development headers not found; skipping capture_engine module")
  endif()
endif()
