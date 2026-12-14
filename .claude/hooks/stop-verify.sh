#!/usr/bin/env bash
# Stop hook: run ./verify; block the turn from ending while it fails. Cap: 3 consecutive blocks, then allow + warn.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
[ -x ./verify ] || [ -f ./verify ] || exit 0
GITDIR=$(git rev-parse --git-dir 2>/dev/null || echo .)
CNT="$GITDIR/verify-stop-count"
out=$(bash ./verify 2>&1); rc=$?
if [ $rc -eq 0 ]; then rm -f "$CNT"; exit 0; fi
n=$(( $(cat "$CNT" 2>/dev/null || echo 0) + 1 )); echo $n > "$CNT"
if [ $n -ge 3 ]; then rm -f "$CNT"; echo "verify failed 3 times in a row; allowing stop. Report the failure to the user." >&2; echo "$out" | tail -20 >&2; exit 0; fi
echo "./verify FAILED (attempt $n of 3). Fix it before finishing; do not edit tests to make it pass. If tests and spec conflict, stop and report CONFLICT:" >&2
echo "$out" | tail -40 >&2
exit 2
