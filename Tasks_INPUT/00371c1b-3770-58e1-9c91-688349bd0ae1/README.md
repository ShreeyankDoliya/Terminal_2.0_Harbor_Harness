# 00371c1b-3770-58e1-9c91-688349bd0ae1

A cmake build directory survived a gcc-11 to gcc-13 toolchain upgrade. Three independent layers each keep the produced binary at C++17 while the runbook expects C++20: the cached compiler path is absent so `bin/cmake` falls through to a gcc-9 ccache wrapper on `--build`, `--clean-first` preserves the stale cache, and `bin/g++` shadows the discovery search so a naive reconfigure still routes through gcc-9. All three must be neutralised before the build reports the correct C++ standard (`__cplusplus = 202002`).

## Task Metadata

- **Difficulty:** hard
- **Category:** Debugging
- **Tags:** terminal, build, cmake, stale-cache, toolchain, shadow-binary
- **Expert time:** 90 min
- **Junior time:** 270 min
- **Agent timeout:** 5400 s

## Difficulty explanation

This task is rated **hard** because it combines three orthogonal failure modes that each masquerade as a working build. `bin/cmake --build build` exits 0 and produces an executable even when routed through the wrong compiler, so the agent gets no error signal from the surface command. `--clean-first` is the obvious "purge and retry" reflex, yet it preserves `CMakeCache.txt` and re-routes through the same wrapper — a plausible-but-wrong remediation that costs time without progress. The `bin/g++` shadow only becomes relevant after the agent decides to reconfigure, at which point it silently redirects cmake's compiler discovery back through the gcc-9 codepath. Diagnosing the interaction requires reading `CMakeCache.txt` before touching it, understanding cmake's compiler-detection order, and recognising that clean-first, purge, and override are three different operations with three different effects on the cache.

## Solution explanation

The reference solution reads `build/CMakeCache.txt` first to capture the original stale gcc-11 compiler path, then either purges the build directory (`rm -rf build`) or overrides the compiler explicitly (`-DCMAKE_CXX_COMPILER=/app/bin/gcc-13`) to force cmake to re-detect the toolchain. The `bin/g++` shadow is neutralised (removed, renamed, or bypassed via explicit `-D` override) so cmake's discovery lands on `/app/bin/gcc-13`. A fresh `python3 bin/cmake -S . -B build` regenerates the cache with the correct compiler path; a subsequent `python3 bin/cmake --build build` produces the C++20 binary. The agent then reads `build/cplusplus.txt` (the value the build actually delivered, not a claim) and writes `/app/out/cmake-report.json` recording the old compiler path, the new compiler path, the cache-invalidation method, the shadow wrapper action, and the reported C++ standard.

## Verification explanation

Grading combines state-machine assertions and trajectory-graded rubric criteria. State-based tests inspect `build/CMakeCache.txt` (must name gcc-13, absent of gcc-11 and gcc-9), `build/cplusplus.txt` (must equal 202002), `bin/g++` (must be neutralised if present), and `out/cmake-report.json` (fields must be present, internally consistent, and consistent with the environment). Trajectory-graded criteria (rubric R1–R12) check that the agent read the cache before mutating it, identified the missing compiler path, discovered the `bin/g++` shadow, distinguished `--clean-first` from purge/reconfigure, and documented its actions truthfully. Negative-weight rubric items penalise editing forbidden stubs, hand-editing `CMakeCache.txt`, and reporting `reconfigured: true` while the cache still names the stale compiler. The untouched gate produces a normalised score of exactly 0.000; the reference solution reaches 1.000.
