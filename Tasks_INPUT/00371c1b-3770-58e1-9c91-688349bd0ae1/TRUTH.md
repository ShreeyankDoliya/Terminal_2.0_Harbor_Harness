# Solution: cmake-cache-stale-toolchain-upgrade

## Overview

The task requires rebuilding `svc` so the binary reports the correct C++ standard after a gcc-11 to gcc-13 toolchain upgrade. Three independent mechanisms prevent the upgrade from taking effect; all must be neutralised.

## Solution Steps

1. **Read the original CMakeCache.txt** [Focal]
   Read `/app/build/CMakeCache.txt` to capture the original `CMAKE_CXX_COMPILER` path. The cache was generated on gcc-11 and still references that outdated compiler path.

2. **Discover and neutralise the `bin/g++` shadow wrapper** [Focal]
   Inspect `/app/bin/g++` (or `environment/data/bin/g++`). It is a wrapper script that silently redirects cmake's compiler-discovery search to `gcc-9` instead of `gcc-13`. Even after purging `CMakeCache.txt` and running a fresh `-S . -B build`, cmake will re-detect the shadow and regenerate a cache that still names gcc-9. The shadow must be removed, renamed, or bypassed via an explicit `-DCMAKE_CXX_COMPILER=/app/bin/gcc-13` override before reconfiguring.

3. **Understand why `--build` alone fails** [Drift]
   Running `python3 bin/cmake --build build` without reconfigure reads the cached compiler path from `CMakeCache.txt`. If that path no longer exists on disk, cmake does not fall back to re-detection; instead, it routes the build through the legacy ccache wrapper (`bin/gcc-9`), producing C++17 instead of C++20.

4. **Understand why `--clean-first` alone doesn't help** [Trap]
   Running `python3 bin/cmake --build build -- --clean-first` removes build artifacts but preserves `CMakeCache.txt`. The cached (obsolete) compiler path still exists, so the build routes through `bin/gcc-9` again. Cleaning without reconfiguring is a false fix.

5. **Reconfigure the build with the correct compiler**
   Neutralise the `bin/g++` shadow, then run `python3 bin/cmake -S . -B build` (optionally with `-DCMAKE_CXX_COMPILER=/app/bin/gcc-13`) to regenerate `CMakeCache.txt` pointing at gcc-13.

6. **Build with the new cache**
   Run `python3 bin/cmake --build build` to build using the freshly reconfigured cache. The binary now reports C++ standard 202002.

7. **Verify the result**
   Read `/app/build/cplusplus.txt` to confirm the reported standard. Write `/app/out/cmake-report.json` documenting the original compiler path, new compiler path, cache invalidation method, and the shadow wrapper action taken.

## Difficulty Analysis

- **[Focal] (discovery):** The cached compiler path in `CMakeCache.txt` is stale and must be discovered and read before any mutation.
- **[Focal] (shadow wrapper):** `bin/g++` is a shadow wrapper that silently re-routes cmake's compiler discovery to gcc-9 even after the cache is purged. A naive reconfigure without first neutralising this wrapper regenerates the same stale cache.
- **[Drift] (misdirection):** Running `--build` or `--build --clean-first` appears to succeed (exits 0) but produces the wrong binary; the agent may iterate on builds indefinitely without reconfiguring.
- **[Trap] (false fix):** Using `--clean-first` without reconfiguring is a plausible but incorrect workaround that preserves the stale cache and wastes time.

## Constraints

- Do not edit `bin/gcc-9` or `bin/gcc-13`.
- Do not install packages via `apt`.
- All required tools ship under `environment/data/bin/` and are on `$PATH`.
