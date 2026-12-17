#!/usr/bin/env bash
set -euo pipefail

REQUIRE_DB=0
SKIP_BROWSER=0

for arg in "$@"; do
  case "$arg" in
    --require-db)
      REQUIRE_DB=1
      ;;
    --skip-browser)
      SKIP_BROWSER=1
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 [--require-db] [--skip-browser]" >&2
      exit 2
      ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PYTHON="$REPO_ROOT/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON="$(command -v python3)"
  else
    echo "Python not found at $REPO_ROOT/.venv/bin/python or on PATH." >&2
    exit 1
  fi
fi

if [ "$REQUIRE_DB" -eq 1 ]; then
  export NIYOJAN_REQUIRE_DB=1
  export DYNAMODB_LOCAL_ENDPOINT="${DYNAMODB_LOCAL_ENDPOINT:-http://127.0.0.1:8000}"
  echo "==> NIYOJAN_REQUIRE_DB=1 (endpoint: $DYNAMODB_LOCAL_ENDPOINT)"
fi

echo "==> [1/4] Contracts: generate, lint OpenAPI, validate fixtures"
(cd "$REPO_ROOT/contracts" && npm run check)
if [ -d "$REPO_ROOT/.git" ]; then
  git diff --exit-code -- contracts/generated/api.ts
fi

echo "==> [2/4] Frontend: typecheck, lint, unit tests, build"
(cd "$REPO_ROOT/web" && npm run typecheck && npm run lint && node --test src/i18n/messages.test.ts src/features/export/exportReport.test.ts src/features/export/exportLoader.test.ts && npm run build)

echo "==> [3/4] Backend, contract, and integration pytest suite"
if [ "$REQUIRE_DB" -eq 1 ]; then
  "$PYTHON" -m pytest tests/integration/test_dynamodb_local.py -v
fi

if [ "$SKIP_BROWSER" -eq 1 ]; then
  "$PYTHON" -m pytest -m "not browser" -v
else
  "$PYTHON" -m pytest -v
fi

echo "==> [4/4] Infra template YAML validation"
"$PYTHON" - <<'PY'
import yaml
class CFNLoader(yaml.SafeLoader):
    pass
for t in ["Ref","Sub","GetAtt","If","Not","Equals","And","Or","Join","Select","Split","FindInMap","Base64","GetAZs","ImportValue"]:
    CFNLoader.add_constructor("!" + t, lambda l, n: l.construct_scalar(n) if isinstance(n, yaml.ScalarNode) else l.construct_sequence(n) if isinstance(n, yaml.SequenceNode) else l.construct_mapping(n))
with open("infra/template.yaml", encoding="utf-8") as fh:
    yaml.load(fh, Loader=CFNLoader)
print("infra/template.yaml YAML OK")
PY

echo "==> Verification complete."
