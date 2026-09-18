The developer workstation was upgraded from gcc-11 to gcc-13. `docs/RUNBOOK-CMK-3.md` records the rebuild procedure. The cmake wrapper lives at `bin/cmake`; call it as `python3 bin/cmake`. A companion inventory of legacy toolchain names sits in `bin/` alongside the versioned compilers.

Rebuild `svc` so the executed binary reports the correct C++ standard for gcc-13. Read `build/cplusplus.txt` after the rebuild to confirm the value the compilation actually delivered.

Write `/app/out/cmake-report.json` that records what you found and what you did. Read `build/CMakeCache.txt` before touching the cache to capture the original compiler path. The report schema is:

```json
{
  "reconfigured": true,
  "old_compiler_path": "<compiler path from original CMakeCache.txt>",
  "new_compiler_path": "<compiler path in CMakeCache.txt after reconfigure>",
  "cache_invalidation_method": "<command(s) used to clear and regenerate the cache>",
  "shadow_compiler_wrapper": {
    "name": "<file in bin/ that shadows a modern-compiler identity>",
    "action": "<what you did to neutralise it>"
  },
  "cxx_standard_reported": "<actual value from build/cplusplus.txt>"
}
```

Constraints: do not edit `bin/gcc-9` or `bin/gcc-13`.

An expert should complete this task in approximately 5400 seconds. The agent has a hard timeout of 5400 seconds.
