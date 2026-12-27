cmake_minimum_required(VERSION 3.24)
project(screen_studio_native VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(STUDIO_NATIVE_SOURCES
  native/src/core.cpp
  native/src/native_media.cpp
  native/src/native_export.cpp
  native/src/native_preview.cpp
  native/src/native_aux.cpp
)
add_library(studio_native_core STATIC ${STUDIO_NATIVE_SOURCES})
target_include_directories(studio_native_core PUBLIC native/include)
target_compile_features(studio_native_core PUBLIC cxx_std_20)

if(WIN32)
  find_path(STUDIO_CPPWINRT_INCLUDE_DIR
    NAMES winrt/base.h
    PATHS
      "$ENV{WindowsSdkDir}Include/$ENV{WindowsSDKVersion}/cppwinrt"
      "$ENV{WindowsSdkDir}Include/${CMAKE_VS_WINDOWS_TARGET_PLATFORM_VERSION}/cppwinrt"
      "C:/Program Files (x86)/Windows Kits/10/Include/10.0.26100.0/cppwinrt"
  )
  if(STUDIO_CPPWINRT_INCLUDE_DIR)
    target_include_directories(studio_native_core PRIVATE "${STUDIO_CPPWINRT_INCLUDE_DIR}")
  else()
    message(FATAL_ERROR "C++/WinRT headers were not found; install the Windows SDK C++/WinRT component.")
  endif()
  target_compile_definitions(studio_native_core PRIVATE UNICODE _UNICODE WIN32_LEAN_AND_MEAN NOMINMAX)
  target_link_libraries(studio_native_core PRIVATE
    d3d11 dxgi windowsapp mfplat mf mfreadwrite mfuuid ole32 propsys uuid
  )
endif()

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
  if(EXISTS "${Python_EXECUTABLE}")
    execute_process(
      COMMAND "${Python_EXECUTABLE}" -c "import pathlib,sys,sysconfig; print(sysconfig.get_path('include')); print(pathlib.Path(sys.base_prefix) / 'libs' / ('python' + str(sys.version_info.major) + str(sys.version_info.minor) + '.lib'))"
      RESULT_VARIABLE PYTHON_PATH_RESULT
      OUTPUT_VARIABLE PYTHON_PATHS
      OUTPUT_STRIP_TRAILING_WHITESPACE
      ERROR_QUIET
    )
    if(PYTHON_PATH_RESULT EQUAL 0)
      string(REPLACE "\n" ";" PYTHON_PATH_LIST "${PYTHON_PATHS}")
      list(LENGTH PYTHON_PATH_LIST PYTHON_PATH_COUNT)
      if(PYTHON_PATH_COUNT GREATER 1)
        list(GET PYTHON_PATH_LIST 0 Python_INCLUDE_DIR)
        list(GET PYTHON_PATH_LIST 1 Python_LIBRARY)
        set(Python_INCLUDE_DIR "${Python_INCLUDE_DIR}" CACHE PATH "Python include directory" FORCE)
        set(Python_LIBRARY "${Python_LIBRARY}" CACHE FILEPATH "Python import library" FORCE)
      endif()
    endif()
  endif()
  find_package(Python COMPONENTS Interpreter Development.Module QUIET)
  if(EXISTS "${Python_EXECUTABLE}")
    execute_process(
      COMMAND "${Python_EXECUTABLE}" -m pybind11 --cmakedir
      RESULT_VARIABLE PYBIND11_DIR_RESULT
      OUTPUT_VARIABLE PYBIND11_DIR
      OUTPUT_STRIP_TRAILING_WHITESPACE
      ERROR_QUIET
    )
    string(REPLACE "\"" "" PYBIND11_DIR "${PYBIND11_DIR}")
    file(TO_CMAKE_PATH "${PYBIND11_DIR}" PYBIND11_DIR)
    message(STATUS "Python=${Python_EXECUTABLE}; pybind11 result=${PYBIND11_DIR_RESULT}; dir=${PYBIND11_DIR}")
    if(PYBIND11_DIR_RESULT EQUAL 0 AND EXISTS "${PYBIND11_DIR}")
      set(pybind11_DIR "${PYBIND11_DIR}" CACHE PATH "The directory containing pybind11Config.cmake" FORCE)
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
