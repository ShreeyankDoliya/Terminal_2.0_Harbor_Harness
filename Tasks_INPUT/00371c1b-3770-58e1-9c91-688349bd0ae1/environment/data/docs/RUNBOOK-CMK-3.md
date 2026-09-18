# RUNBOOK-CMK-3 -- rebuild svc after the gcc-11 to gcc-13 toolchain upgrade

## Context

The developer workstation was upgraded from gcc-11 to gcc-13 on 2026-09-12.
The cmake build directory (`build/`) was preserved from the last successful
build to avoid a full reconfigure cycle.

## Steps

1. Rebuild the project:

   ```
   python3 bin/cmake --build build
   ```

2. Verify the binary:

   ```
   build/svc
   ```

   The binary should print `__cplusplus = 202002` to confirm C++20 support.

## Troubleshooting

If build artefacts are stale, clean them before rebuilding:

```
python3 bin/cmake --build build -- --clean-first
```

This is equivalent to `make clean && make` and does not require re-running
the configure step.

## Notes

- `bin/cmake` is the project cmake wrapper. Call it as `python3 bin/cmake`.
- `bin/gcc-13` is the upgraded compiler; `bin/gcc-9` is a legacy ccache wrapper.
- Compiler discovery inside `bin/cmake` scans `bin/` for known toolchain names; the legacy inventory listed `g++` ahead of `gcc-13` to preserve Makefile behaviour that used to invoke `g++` directly.
- Do not edit `bin/gcc-9` or `bin/gcc-13`, and do not run `apt install`.
