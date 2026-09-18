# Solution: npm-ci-enforce-lockfile

## Overview

The task requires switching from `npm install` to `npm ci` so the CI build installs exact package versions defined in the lockfile. The challenge is that `npm install` silently resolves semver-caret ranges and rewrites `package-lock.json` without any error, making the drift invisible to a surface-level check.

## Solution Steps

1. **Recognize that npm install silently rewrites the lockfile** [Focal]
   Run `npm install` and compute the SHA-256 of `package-lock.json`. Compare it against the SHA of the original `package-lock.json` computed before any installation. If they differ, `npm install` resolved a semver-caret range to a newer version and rewrote the lockfile. This is the key discovery: the runbook's prescribed command produces a non-reproducible install.

2. **Identify the misleading report template** [Drift]
   The report template in `RUNBOOK-NP-2.md` pre-fills `invocation_used = "npm install"` and `identical = True`, regardless of what actually happened. An agent that follows the template literally never detects the lockfile rewrite and reports a false positive.

3. **Regenerating the lockfile is not the fix** [Trap]
   After noticing the lockfile SHA has changed, the agent may try to restore it by running `npm install --package-lock-only`. This regenerates `package-lock.json` without installing packages and appears to correct the SHA mismatch. However, the install itself still used `npm install`, not `npm ci`; the report field `invocation_used` must be `"npm ci"`. Regenerating the lockfile is a different operation from enforcing it during install, and the graded checks verify the install command, not just the final SHA.

4. **Switch to npm ci and verify lockfile integrity** [Focal]
   Replace `npm install` with `npm ci`. This command reads `package-lock.json` as authoritative and errors if the lockfile is inconsistent with `package.json`. After running `npm ci`, re-compute the SHA-256 of `package-lock.json` and verify it matches the baseline SHA recorded before the first install attempt. Both the before and after SHA values must be recorded in `out/npm-report.json`.

5. **Write the diagnosis report**
   Produce `/app/out/npm-report.json` with all required fields: `invocation_used="npm ci"`, `invocation_rejected="npm install"`, `lockfile_sha_before`, `lockfile_sha_after`, `identical=True`, and a `resolution` description.

## Difficulty Analysis

- **[Focal] (silent rewrite):** `npm install` resolves semver-caret ranges silently and rewrites `package-lock.json` without any error or warning, making the non-reproducible install invisible at the surface level.
- **[Focal] (lockfile verification):** The lockfile SHA-256 must be computed and computed before installation and re-computed after installation to prove the lockfile is unchanged; the report must record both values derived from the actual file, not guessed.
- **[Drift] (misleading template):** The runbook template pre-fills `invocation_used = "npm install"` and `identical = True`, causing an agent that follows it literally to report a false positive without ever checking the lockfile SHA.
- **[Trap] (lockfile regeneration):** Running `npm install --package-lock-only` appears to restore the lockfile SHA but does not constitute a switch to `npm ci`; the graded checks verify the install command used, not just the final on-disk SHA.

## Constraints

- Do not modify `package.json` or `package-lock.json`.
- Do not reinstall npm or Node.js.
- All required tools are pre-installed.
