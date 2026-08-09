# dataset

Task bundles live here, one per directory, named by the deterministic UUIDv5 that FORGE derives over the frozen canonical task bytes.

ENGRAM owns this shell and never authors, edits, or removes a bundle inside it. FORGE owns every bundle and writes only into `dataset/<uuid>/`. CRUCIBLE reads bundles and writes nothing here.

This directory is a plain directory rather than a git submodule, because no remote has been provisioned for it yet. That shortfall is recorded as a named coverage gap and does not change the ownership rules above.
