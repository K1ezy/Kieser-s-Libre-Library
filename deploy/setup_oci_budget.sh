#!/usr/bin/env bash
# ==============================================================================
# Configurable Oracle Cloud (OCI) Monthly Spend Budget & Alert Guardrail Script
#
# Creates or updates a root-tenancy monthly budget named `libre-library-monthly-cap`
# with email alerts at:
#   - 50% ACTUAL   (early warning — e.g., $0.50 on a $1 cap, $1.50 on a $3 cap)
#   - 100% FORECAST (projected overage warning before billing cycle closes)
#   - 100% ACTUAL  (cap reached alert)
#
# Usage:
#   ./deploy/setup_oci_budget.sh 1 you@example.com    # Set $1/month cap (default)
#   ./deploy/setup_oci_budget.sh 3 you@example.com    # Adjust cap to $3/month anytime
# ==============================================================================

set -euo pipefail

BUDGET_NAME="libre-library-monthly-cap"
BUDGET_AMOUNT="${1:-1}"
ALERT_EMAIL="${2:-}"

if ! [[ "$BUDGET_AMOUNT" =~ ^[0-9]+([.][0-9]+)?$ ]] || awk "BEGIN { exit !($BUDGET_AMOUNT <= 0) }"; then
  echo "[ERROR] Budget amount must be a positive number (e.g., 1 or 3). Got: '$BUDGET_AMOUNT'" >&2
  exit 1
fi

if [[ -z "$ALERT_EMAIL" || "$ALERT_EMAIL" != *@*.* || "$ALERT_EMAIL" == "your-email@example.com" ]]; then
  echo "[ERROR] Please provide your real email address so Oracle can deliver budget alerts." >&2
  echo "Usage:   $0 <monthly_usd_limit> <your_real_email>" >&2
  echo "Example: $0 1 kieser@gmail.com   # \$1/month cap" >&2
  echo "Example: $0 3 kieser@gmail.com   # \$3/month cap" >&2
  exit 1
fi

if ! command -v oci >/dev/null 2>&1; then
  echo "[ERROR] Oracle Cloud CLI ('oci') is not installed or not in PATH." >&2
  echo "        Run this inside OCI Cloud Shell (https://cloud.oracle.com -> Cloud Shell icon)" >&2
  echo "        or install OCI CLI locally, or set the budget in OCI Console GUI (see deploy/OCI_DEPLOY.md)." >&2
  exit 1
fi

# Resolve root tenancy OCID (works in OCI Cloud Shell and local ~/.oci/config)
TENANCY_OCID="${OCI_TENANCY:-}"
if [[ -z "$TENANCY_OCID" ]]; then
  TENANCY_OCID="$(oci iam compartment list --query 'data[0]."compartment-id"' --raw-output 2>/dev/null || true)"
fi
if [[ -z "$TENANCY_OCID" || "$TENANCY_OCID" == "null" ]]; then
  echo "[ERROR] Could not determine OCI Tenancy OCID. Export OCI_TENANCY=<your-tenancy-ocid> and retry." >&2
  exit 1
fi

echo "[*] Tenancy OCID : $TENANCY_OCID"
echo "[*] Budget Name  : $BUDGET_NAME"
echo "[*] Monthly Cap  : \$$BUDGET_AMOUNT USD"
echo "[*] Alert Email  : $ALERT_EMAIL"

EXISTING_ID="$(oci budgets budget budget list \
  --compartment-id "$TENANCY_OCID" \
  --query "data[?\"display-name\"=='${BUDGET_NAME}' && \"lifecycle-state\"=='ACTIVE'].id | [0]" \
  --raw-output 2>/dev/null || true)"

if [[ "$EXISTING_ID" == ocid1.budget.* ]]; then
  echo "[*] Updating existing budget ($EXISTING_ID) to \$$BUDGET_AMOUNT USD/month..."
  oci budgets budget budget update \
    --budget-id "$EXISTING_ID" \
    --amount "$BUDGET_AMOUNT" \
    --description "Libre-Library Always-Free monthly spend guardrail (\$$BUDGET_AMOUNT USD cap)" \
    >/dev/null
  BUDGET_ID="$EXISTING_ID"
else
  echo "[*] Creating new root-tenancy monthly budget (\$$BUDGET_AMOUNT USD)..."
  BUDGET_ID="$(oci budgets budget budget create \
    --compartment-id "$TENANCY_OCID" \
    --target-type COMPARTMENT \
    --targets "[\"${TENANCY_OCID}\"]" \
    --display-name "$BUDGET_NAME" \
    --description "Libre-Library Always-Free monthly spend guardrail (\$$BUDGET_AMOUNT USD cap)" \
    --amount "$BUDGET_AMOUNT" \
    --reset-period MONTHLY \
    --query 'data.id' \
    --raw-output)"

  echo "[*] Adding 3 alert rules (50% ACTUAL, 100% FORECAST, 100% ACTUAL)..."
  oci budgets budget alert-rule create \
    --budget-id "$BUDGET_ID" \
    --display-name "libre-early-warning-50pct" \
    --type ACTUAL \
    --threshold 50 \
    --threshold-type PERCENTAGE \
    --recipients "$ALERT_EMAIL" \
    --message "Libre-Library OCI alert: Actual monthly spend reached 50% of your \$$BUDGET_AMOUNT USD cap." \
    >/dev/null

  oci budgets budget alert-rule create \
    --budget-id "$BUDGET_ID" \
    --display-name "libre-forecast-100pct" \
    --type FORECAST \
    --threshold 100 \
    --threshold-type PERCENTAGE \
    --recipients "$ALERT_EMAIL" \
    --message "Libre-Library OCI alert: Forecasted monthly spend is projected to reach 100% of your \$$BUDGET_AMOUNT USD cap." \
    >/dev/null

  oci budgets budget alert-rule create \
    --budget-id "$BUDGET_ID" \
    --display-name "libre-actual-100pct" \
    --type ACTUAL \
    --threshold 100 \
    --threshold-type PERCENTAGE \
    --recipients "$ALERT_EMAIL" \
    --message "Libre-Library OCI alert: Actual monthly spend reached 100% of your \$$BUDGET_AMOUNT USD cap. Inspect OCI Cost Analysis immediately." \
    >/dev/null
fi

HALF_USD="$(awk "BEGIN { printf \"%.2f\", $BUDGET_AMOUNT * 0.5 }")"
echo ""
echo "[OK] OCI Budget Guardrail Active!"
echo "     Budget ID       : $BUDGET_ID"
echo "     Monthly Limit   : \$$BUDGET_AMOUNT USD"
echo "     Early Warning   : \$$HALF_USD USD (50% ACTUAL)"
echo "     Forecast Alert  : \$$BUDGET_AMOUNT USD (100% FORECAST)"
echo "     Hard Cap Alert  : \$$BUDGET_AMOUNT USD (100% ACTUAL)"
echo "     To raise/change later, re-run: $0 3 $ALERT_EMAIL"
