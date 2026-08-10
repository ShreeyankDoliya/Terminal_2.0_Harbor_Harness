#!/bin/bash
# Reward-file contract: the verifier must WRITE /logs/verifier/reward.txt (1 or 0) at
# verify time, and the reward file must NOT be pre-created/committed in the task.
set -u
FAILED=0
for task_dir in "$@"; do
  tests="$task_dir/tests"
  if [ -d "$tests" ]; then
    if ! grep -rqE '/logs/verifier/reward' "$tests" 2>/dev/null; then
      echo "FAIL $tests: nothing writes /logs/verifier/reward.txt — the verifier must write 1 (pass) or 0 (fail) there"
      FAILED=1
    fi
  fi
  # reward must be produced at runtime, never shipped in the task package
  if find "$task_dir" -name 'reward.txt' 2>/dev/null | grep -q .; then
    echo "FAIL $task_dir: a reward.txt is committed — it must be written by the verifier at runtime, not pre-created"
    find "$task_dir" -name 'reward.txt' | sed 's/^/    /'
    FAILED=1
  fi
done
exit $FAILED
