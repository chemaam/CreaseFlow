# SPDX-License-Identifier: GPL-3.0-or-later
cmake_minimum_required(VERSION 3.12)
project(creaseflow_engine CXX)
set(CMAKE_CXX_STANDARD 14)
set(CMAKE_MSVC_RUNTIME_LIBRARY MultiThreaded) # no Visual C++ runtime to install
set(TBB_BUILD_SHARED OFF CACHE BOOL "" FORCE)
set(TBB_BUILD_STATIC ON CACHE BOOL "" FORCE)
set(TBB_BUILD_TBBMALLOC OFF CACHE BOOL "" FORCE)
set(TBB_BUILD_TBBMALLOC_PROXY OFF CACHE BOOL "" FORCE)
set(TBB_BUILD_TESTS OFF CACHE BOOL "" FORCE)
# Keep the folders of whoever builds it out of the public .exe.
file(TO_NATIVE_PATH "${CMAKE_CURRENT_SOURCE_DIR}" HERE)
add_compile_options("/d1trimfile:${HERE}")
add_subdirectory(thirdparty/tbb)
file(GLOB CORE src/AutoRemesher/*.cpp thirdparty/isotropicremesher/*.cpp)
add_executable(creaseflow_engine src/main.cpp ${CORE}
    thirdparty/meshoptimizer/src/simplifier.cpp thirdparty/meshoptimizer/src/indexgenerator.cpp)
target_include_directories(creaseflow_engine PRIVATE include src thirdparty/eigen
    thirdparty/isotropicremesher thirdparty/meshoptimizer/src thirdparty/tbb/include)
target_compile_definitions(creaseflow_engine PRIVATE _USE_MATH_DEFINES NOMINMAX __TBB_NO_IMPLICIT_LINKAGE=1)
target_compile_options(creaseflow_engine PRIVATE /bigobj /EHsc /fp:fast)
target_link_libraries(creaseflow_engine PRIVATE tbb_static)
