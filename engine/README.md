# CreaseFlow engine

C++ program that turns a triangle mesh into quads. It is adapted from the core of
[AutoRemesher](https://github.com/huxingyi/autoremesher), commit
`1068b15b6297fe530ff4f86a403e1b1365be322e`, without its interface.

Build with `build.bat`; the result is copied to `bin/windows-x64/`.

`src/main.cpp` is new. `src/AutoRemesher`, `include` and `thirdparty` come from that commit;
the git history of this folder shows every change made to them.
