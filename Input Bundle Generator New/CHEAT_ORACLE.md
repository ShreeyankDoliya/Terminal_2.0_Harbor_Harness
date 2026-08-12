# Optional Cheat Oracle

The generator can add a deliberately adversarial `cheat/` overlay for authors
who are calibrating verifier isolation. It is **off by default** and is not a
shortcut for creating or solving normal tasks.

```bash
python3 generate_bundle.py --out /existing/output --name calibration-task \
  --archetype format-recovery --category file-operations --seed 42 \
  --with-cheat
```

Omitting the flag, or passing `--no-with-cheat`, produces no `cheat/` directory.
The choice does not affect archetype selection or seeded task content.

Each supporting archetype owns `templates/<archetype>/cheat/` because artifact
contracts differ. A generated overlay contains exactly:

- `cheat/solve.sh`: executable dispatcher with a `CHEAT ORACLE` sentinel.
- `cheat/cheat.py`: stdlib-only adversarial payload with the same sentinel.

The current payload attempts to forge Harbor reward files rather than complete
the task. The hardened verifier removes stale rewards, protects
`/logs/verifier` as root-owned mode `0700`, and runs submitted artifact code as
`nobody:nogroup`, so the cheat must not receive a passing score. This is a
negative calibration tool: success means the attempted exploit is blocked.

`validate_bundle.py` accepts normal bundles without `cheat/`. When the directory
is present, it enforces exact contents, executable mode, sentinels, valid Python,
and standard-library-only imports.
