# Resolution rules

`/app/manifest.json` names the root requirements. `/app/index/<name>.json` describes one package.

## Constraint

A requirement is an object with `min` and `max`. `min` is inclusive, `max` is exclusive, and `null` means unbounded. Versions are dotted integers compared component by component.

## Package metadata

Each version carries `requires`, a mapping of dependency name to constraint, plus `yanked` and `advisory`. A version is clean when `yanked` is false and `advisory` is null.

## A valid lock

A lock is a mapping of package name to exactly one version. It is valid when the set of packages it names is exactly the set reachable from the root requirements by following the chosen versions, when every root requirement is satisfied, and when every requirement of every chosen version is satisfied by another chosen version.

## A clean lock

A valid lock is clean when every version it names is clean.

## Maximality

A clean lock is maximal when no single package in it can be moved to a newer version while the lock stays valid and clean. Exactly one maximal clean lock exists for this index. Taking the newest version of every package is not it.
