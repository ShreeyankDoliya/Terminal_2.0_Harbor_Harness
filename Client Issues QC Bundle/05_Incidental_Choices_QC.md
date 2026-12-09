# Gate 05 - Incidental choices QC

Read `instruction.md`, every named contract the instruction references, `environment/Dockerfile` together with its shipped data, and `tests/test_output.py`. This gate closes CL-5 (exact conventions are stated in the instruction or named contracts, or the comparison accepts every permitted alternative) and CL-14 (exact messages, exception classes, ordering, exit codes, and keys are enforced only when stated). Use `python3 "Client Issues QC Bundle/run_qc.py" <bundle>` with `item5_qc.py` to collect check-level results, then read [Final_checklist.md](Final_checklist.md) for the release model. Static matching cannot establish that a stated phrase actually licenses the exact fact a test compares; open the sentence in context and confirm the convention it licenses before clearing a finding.

## Grounding rule

The instruction together with every agent-visible named contract defines the exact conventions a solution must satisfy. Data values supplied under those contracts determine the answers a correct solution computes, but data cannot impose an output convention the agent was never told to follow. A graded test may compare against a value computed nowhere verbatim in the corpus, yet it may not require a specific message, exception class, exit code, container order, or whole-output byte match unless the exactness is stated. Checks that demand an incidental choice of the reference implementation are the Item 5 defect.

The rule applies to both scoring channels and to positive and negative weights together. A valid alternate solution that respects every stated convention must earn full credit; a check that penalises a correct run because it chose a different message, class name, exit code or key order is a defect regardless of how small the weight is. No percentage allowance for incidental choices forgives a mismatch: one unstated exact string, one undocumented exception class, one surprise exit code is enough to establish the defect.

## Messages and literals

- **I5-1 Message-like literals:** Every string literal used as the right side of an `==`, `!=`, `in`, `not in`, `startswith`, or `endswith` comparison in `tests/test_output.py` must appear in the visible corpus (instruction plus shipped files) when it looks like a message rather than a value: two alphabetic words or more, twelve characters or more, and at least one whitespace run. The checker already exempts paths beginning with `/`, the exact literals `application/json`, `utf-8`, `#!/usr/bin/env python3`, `#!/bin/bash`, `nobody`, `nogroup`, and purely numeric, hexadecimal, or date-shaped values. If the literal survives those filters and the normalised form is not in the corpus, the check emits FAIL with the literal and the test line. Open the test and the referenced wording to confirm the phrase is actually stated, not paraphrased somewhere unrelated; if the phrase is genuine agent output defined by a contract, that contract must appear in the corpus for the test to be legitimate.

## Reference tokens

- **I5-2 Reference-implementation tokens:** Identifiers that match the stricter `SOURCE_TOKEN_RE` pattern and are either at least eight characters long or contain a `.` or `=` character carry solution-side intent rather than ordinary English. The checker skips tokens whose first dotted part is in `sys.stdlib_module_names`, pure uppercase names, the fixed set `{'__main__', '__init__', '__pycache__', 'read_text', 'read_bytes', 'endswith', 'startswith', 'setdefault'}`, and anything that looks like a filesystem path. A surviving token not found in the corpus is FAIL and almost always names a helper, constant, or option drawn from the reference solution that the agent was never told to reproduce.

## Exception classes

- **I5-3 Exception-class dependencies:** `pytest.raises(X)`, `assertRaises(X)`, and `assertRaisesRegex(X)` all require the class `X` to appear in the corpus; the checker skips the universal classes `Exception` and `BaseException`. Independently, `type(x).__name__` and `x.__class__.__name__` references outside f-strings fail when the enclosing function's `except (...)` handlers list any class not in the corpus. Both forms let a test demand a specific Python exception class that the instruction never nominates. The client confirmed this on 5e503abd, where `type(exc).__name__` chose TypeError over ValueError and cost 41 of 61 points, capping reward at roughly 0.336 of the task's attainable value.

## Exit codes

- **I5-4 Unstated exit codes:** `returncode == N` comparisons for any integer `N != 0`, including `!=`, `in (N, ...)`, and tuple patterns, must be accompanied in the corpus by language that assigns the specific status to the described situation. The checker compiles an exit-code regex per `N` (`\b(?:exit|exits|exiting|status|code)\b[^.\n]{0,40}\bN\b`) and emits FAIL for any comparison it cannot ground. A test that insists on exit 2 or exit 3 while the instruction says only "fail" or "return an error" penalises a correct solution that chose any other non-zero status.

## Whole-output comparisons

- **I5-5 Whole-output byte and text equality:** Equality on calls such as `.read_bytes()`, `.read_text()`, `.hexdigest()`, or `open(...).read()`, and on names assigned from any of those calls (including inside `all(... == ...)` generators), implies the agent must produce a byte-for-byte or character-for-character copy of a reference artefact. The gate collapses every such assertion in the bundle into a single aggregated FAIL unless the corpus contains an exactness phrase from the `EXACT` set (`byte for byte`, `byte-identical`, `bytewise`, `exactly as shown`, `verbatim`, `character for character`, `to the letter`, `exact bytes`, `match(es) exactly`, `exactly match`). Where the instruction is open, score each independent fact separately; CL-4 covers the partial-credit treatment.

## Key order

- **I5-6 Dictionary and list key order:** `list(x.keys()) == [str, ...]` and `list(x) == [str, ...]` comparisons insist on a particular ordering of structured data. The checker WARNs when the compared sequence is a list of string constants and the corpus contains no ordering phrase from the `ORDER` set (`in this order`, `ordered by`, `sorted by`, `in order of`, `key/column/field order`, and related phrasings). Check whether the instruction actually fixes the order; if it does not, the test must accept any permutation.

## ASCII escaping

- **I5-7 json.dumps ensure_ascii default:** every `json.dumps(...)` call in `tests/test_output.py` that is compared byte-for-byte against agent output is inspected for an `ensure_ascii=False` keyword. A missing keyword or an explicit `ensure_ascii=True` is FAIL when the enclosing function also touches a byte-comparison context (a read of `.read_bytes`, `.read_text`, `.hexdigest`, or `.digest`, or a call into `hashlib`, `zlib`, `hmac`, or `binascii`) and the corpus contains no `ASCII_ESCAPE` phrase (`ASCII-escape(d)`, `\u-escape`, `ensure-ascii`, `ASCII-only output`, `non-ASCII escaped`, `escape non-ASCII`, `JSON escape sequences`) and no `EXACT`-set exactness phrase. Without a byte-comparison context the finding becomes a WARN so the reviewer can confirm the test does not constrain how non-ASCII is serialised. Client case `b625f36e` used `json.dumps` with the default `ensure_ascii=True` at `tests/test_output.py:3069`, rejecting valid UTF-8 output like U+00C5; the agent's raw bytes were correct but the test only accepted `\u00c5`.

## Checklist

- [ ] Every message-like string literal compared in a test appears in the visible corpus, or is exempted for a documented reason (I5-1).
- [ ] Every solution-side token compared in a test exists in the corpus or is drawn from the standard-library/dunder exemption set (I5-2).
- [ ] Every `pytest.raises`/`assertRaises(Regex)` class and every enclosing-handler class named by `type(x).__name__` appears in the corpus (I5-3).
- [ ] Every non-zero `returncode` comparison is backed by instruction language assigning that status to the tested condition (I5-4).
- [ ] Every whole-output byte or text equality is licensed by an `EXACT`-set phrase in the corpus; otherwise the facts are scored independently (I5-5).
- [ ] Every ordered key or column assertion is licensed by an `ORDER`-set phrase; otherwise the order must be accepted in any permutation (I5-6).
- [ ] Every `json.dumps(...)` whose result is compared against agent output passes `ensure_ascii=False`, or the corpus explicitly states ASCII escaping (I5-7).

Report established mismatches as defects and missing evidence as unverified or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model. Do not downgrade a finding because the wrong exception class, unstated exit code, or incidental key order carries a small weight: the client's 5e503abd finding shows how a single incidental choice can cap reward well below the attainable maximum of a compliant run.
