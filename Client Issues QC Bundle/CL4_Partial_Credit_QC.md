# Partial credit QC

Review `tests/test_output.py` for whole-object equality gates that collapse many
independent facts into one comparison. Read this gate alongside
[Final_checklist.md](Final_checklist.md); the checks here close CL-4 from the
client feedback list. Run `python3 "Client Issues QC Bundle/run_qc.py"` to drive
`partial_credit_qc.py` and use the findings as review leads. Static matching
cannot establish that a collapsed equality was intended: open the test in
context and confirm whether the reviewer meant to gate every element at once or
expected the suite to credit each piece independently.

## Grounding rule

CL-4 keeps near-correct answers scorable. A whole-object gate collapses many
independent facts into one equality; a single wrong element zeroes every other
element that would have been correct. The reviewer's job is to split the gate
into per-element checks, or to accept a correct subset through a membership
view such as `set(...)`, `frozenset(...)`, `sorted(...)`, or `.keys()`. The
instruction and named contracts decide which facts belong together: a gate that
compares many distinct outputs in one `==` is a partial-credit risk unless the
contract explicitly treats them as one unit.

Both weight signs and both scoring channels are in scope. A negative check that
fires only when every element differs is just as brittle as a positive check
that passes only when every element matches. CL-4 is a warning class, not a
hard failure: a flagged comparison is a scoring risk the reviewer records and
either splits before release or accepts after reading the contract. If a
membership view is already in use, or the gate compares at most three facts,
`partial_credit_qc.py` keeps quiet. The goal is to preserve independent credit
for independent work, not to outlaw equality.

## Whole-object equality

- **CL4-1 Container equality:** `partial_credit_qc.py` walks every `Compare`
  node in `tests/test_output.py` that uses `==` or `!=`. When one side is a
  `List`, `Tuple`, `Set`, or `Dict` literal with more than three elements and
  the other side is not a membership view (`set(...)`, `frozenset(...)`,
  `sorted(...)`, or an attribute access ending in `.keys()`), the checker
  reports `CL4-1 WARN` for that line. The warning names the container size and
  reminds the reviewer that one wrong element zeroes all N: either split the
  comparison into element-wise checks or convert it to a membership view that
  credits the elements that match.

## Universal generators

- **CL4-2 Any-fail collapse:** `partial_credit_qc.py` walks every `Call` to
  `all(...)` whose single argument is a generator, list comprehension, or set
  comprehension whose element expression contains an `==` or `!=` comparison.
  Every such call outside a dedicated helper is reported as `CL4-2 WARN`. The
  comparison may name only three values, but a generator typically iterates
  many objects, and `all(...)` collapses the whole iteration into one boolean.
  The reviewer must confirm that the suite scores each iterated object on its
  own weighted check rather than tying them all to one aggregate pass.

## Checklist

- [ ] CL4-1 For every `Compare` with `==` or `!=` involving a container literal
      of more than three elements, record whether the comparison is intended as
      a single unit by the contract; if not, split it into per-element checks
      or compare through a membership view.
- [ ] CL4-2 For every `all(<generator with ==>)` outside a dedicated helper,
      record whether the suite also scores each iterated object on its own
      weighted check; if not, add per-object checks so a single wrong element
      cannot erase the rest.

Report established partial-credit gates as findings and record the independent
score in review notes. Use the [Final_checklist.md](Final_checklist.md) verdict
model. A `WARN` here is a scoring risk, not a hard failure, but it must be
reviewed before release because an isolated wrong fact in a shipped solution
would still collapse the entire gate and erase credit for every other correct
element.
