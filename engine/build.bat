@echo off
rem Builds bin\windows-x64\creaseflow_engine.exe. Needs Visual Studio 2022 Build Tools with C++ and CMake.
setlocal
set "VS=C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools"
call "%VS%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "P=%VS%\Common7\IDE\CommonExtensions\Microsoft\CMake"
cd /d "%~dp0"
"%P%\CMake\bin\cmake.exe" -G Ninja -DCMAKE_MAKE_PROGRAM="%P%\Ninja\ninja.exe" -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_POLICY_DEFAULT_CMP0091=NEW -DCMAKE_BUILD_TYPE=Release -S . -B build || exit /b 1
"%P%\Ninja\ninja.exe" -C build creaseflow_engine || exit /b 1
copy /y build\creaseflow_engine.exe ..\bin\windows-x64\ >nul
