#!/usr/bin/env bash
# End-to-end check of a running deployment through its public address: health, sandbox, invite sign-in, a Python run
# and a C++ run. Used by CI against a fresh stack, and after every deploy:
#
#   deploy/smoke.sh https://codeviz.example.org "$(docker compose exec -T api python -m backend.admin invite create --label smoke | tail -1)"
#
# Pass -k as a third argument to accept a self-signed certificate (local or CI test with CODEVIZ_DOMAIN=localhost).
set -euo pipefail
BASE="${1:?usage: smoke.sh BASE_URL INVITE_CODE [-k]}"
CODE="${2:?usage: smoke.sh BASE_URL INVITE_CODE [-k]}"
INSECURE="${3:-}"
JAR="$(mktemp)"
trap 'rm -f "$JAR"' EXIT
curl_() { curl -sS --fail-with-body $INSECURE -b "$JAR" -c "$JAR" -H "Origin: $BASE" "$@"; }
post() { curl_ -H 'content-type: application/json' -X POST --data "$2" "$BASE$1"; }
# check 'PYTHON EXPRESSION' 'what failed': reads the JSON answer as d; exits non-zero with a message when false.
check() { python3 -c "import json,sys; d=json.load(sys.stdin); ok=($1); sys.exit(0 if ok else 'FAILED: $2. Answer: ' + json.dumps(d)[:600])"; }
step() { printf '%-40s' "$1"; }

step "health and sandbox"
curl_ "$BASE/api/health" | check 'd["status"] == "ok" and d["public"] and d["sandbox"]["active"]' 'not public or sandbox not active'
echo ok

step "security headers"
headers="$(curl -sS $INSECURE -D - -o /dev/null "$BASE/")"
for h in content-security-policy strict-transport-security x-content-type-options; do
  grep -qi "^$h:" <<<"$headers" || { echo "missing $h"; exit 1; }
done
echo ok

step "signed out cannot run"
status="$(curl -sS $INSECURE -o /dev/null -w '%{http_code}' -H "Origin: $BASE" -H 'content-type: application/json' -X POST --data '{"source":"x = 1"}' "$BASE/api/trace")"
[ "$status" = 401 ] || { echo "expected 401, got $status"; exit 1; }
echo ok

step "invite sign-in"
post /api/auth/invite "{\"code\": \"$CODE\"}" | check 'd["user"]["id"] > 0' 'no user in the answer'
echo ok

step "python run"
post /api/trace '{"source": "a = [3, 1, 2]\na.sort()\nprint(a)\n"}' | check 'd["status"] == "ok" and d["stdout"] == "[1, 2, 3]\n"' 'python run'
echo ok

step "python run cannot reach the network"
post /api/trace '{"source": "import socket\nsocket.create_connection((\"1.1.1.1\", 80), timeout=2)\n"}' | check 'd["error"]["type"] == "OSError"' 'network was reachable from a program'
echo ok

step "c++ run with memory check"
# The pointers are thrown away, so the separate AddressSanitizer run must report the leak.
post /api/trace '{"language": "cpp", "source": "#include <cstdio>\nint* make() { return new int(4); }\nint main() {\n  for (int i = 0; i < 3; i++) make();\n  printf(\"%d\\n\", 4);\n  return 0;\n}\n"}' \
  | check 'd["status"] == "ok" and d["stdout"] == "4\n" and any(x["kind"] == "memory-leak" for x in d["diagnostics"])' 'c++ run or its memory check'
echo ok

echo "smoke test passed: $BASE"
