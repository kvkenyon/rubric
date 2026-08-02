#!/usr/bin/env bash
set -euo pipefail

RUBRIC_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEMO_REPO="$(mktemp -d "${TMPDIR:-/tmp}/rubric-demo.XXXXXX")"
cp -R "$RUBRIC_ROOT/demo/template/." "$DEMO_REPO/"
cd "$DEMO_REPO"
git init --quiet

run_rubric() {
  uv run --quiet --project "$RUBRIC_ROOT" rubric "$@"
}

section() {
  echo
  echo "== $1 =="
}

section "Initialize a local workspace"
run_rubric init . \
  --provider-command python3 \
  --provider-arg "$RUBRIC_ROOT/demo/scripted_provider.py"

section "Discover AGENTS.md with exact provenance"
run_rubric discover
DISCOVERY_ID="$(python3 -c 'import json; print(json.load(open(".rubric/discoveries.json"))["items"][0]["id"])')"

section "Review and accept the discovered sentence for authoring"
run_rubric rules review "$DISCOVERY_ID"
run_rubric rules approve "$DISCOVERY_ID"

section "Compile through the real provider contract and repair loop"
run_rubric author \
  --discovery "$DISCOVERY_ID" \
  --id require-requests-timeout \
  --examples examples/http-timeouts.yml

section "Review and activate the tested candidate"
run_rubric rules review require-requests-timeout
run_rubric rules approve require-requests-timeout

section "Check a real violation (exit 1 is expected)"
set +e
run_rubric check app.py
CHECK_STATUS=$?
set -e
if [[ "$CHECK_STATUS" -ne 1 ]]; then
  echo "Demo expected Rubric exit 1, received $CHECK_STATUS" >&2
  exit 1
fi

section "Fix the code and check again"
perl -0pi -e 's/requests\.get\(url\)/requests.get(url, timeout=10)/' app.py
sed -n '1,20p' app.py
run_rubric check app.py

section "Preview pre-commit and GitHub Actions integration"
run_rubric integrate all

section "Demo complete"
echo "Inspect the generated, reviewable repository at: $DEMO_REPO"
