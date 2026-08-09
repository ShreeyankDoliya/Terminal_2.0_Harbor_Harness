`/app/manifest.json` names the root requirements of a project. `/app/index` is a vendored package index describing every available version, its own requirements, and whether it was yanked or carries a security advisory.

Resolve the dependency graph and write the result to `/app/out/lock.json` as a single JSON object mapping each package name to exactly one version string.

The rules for a valid lock, a clean lock, and maximality are in `/app/src/RESOLVER.md`. Read it before you start.

Your lock must be valid, clean, and maximal. Taking the newest version of every package satisfies none of those three at once, so resolving this needs backtracking rather than a single greedy pass.

There is no network. The index in `/app/index` is complete and is the only source of package metadata.

You may read anything under `/app`. Do not modify anything under `/app/index`, `/app/src`, or `/app/manifest.json`.
