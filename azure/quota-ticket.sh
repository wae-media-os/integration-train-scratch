#!/usr/bin/env bash
# Files the vCPU quota support ticket through the Support REST API (Service and subscription limits / Compute-VM cores).
set -uo pipefail
SUB=$(az account show --query id -o tsv); MAIL=$(az account show --query user.name -o tsv | sed 's/^live.com#//')
NAME="wae-quota-750-$(date +%s)"
python3 - "$MAIL" > /tmp/ticket.json <<'PY'
import json, sys
svc = "/providers/Microsoft.Support/services/06bfd9d3-516b-d5c6-5802-169c800dec89"
print(json.dumps({"properties": {
  "title": "Increase vCPU quota to 750 (DASv5) in Sweden Central; enable D4as_v5/D4s_v5 in other EU regions",
  "description": "CI verification workload: 2-vCPU test-shard containers on elastic VM scale sets that scale to zero when idle. Requested: Sweden Central total regional vCPUs and Standard DASv5 Family vCPUs = 750. Also requested: Standard_D4as_v5 / Standard_D4s_v5 availability (currently SkuNotAvailable) in North Europe, Germany West Central and France Central with 250 vCPUs each. Budget alerts and automatic teardown are in place.",
  "serviceId": svc, "problemClassificationId": svc + "/problemClassifications/599a339a-a959-d783-24fc-81a42d3fd5fb",
  "severity": "minimal", "advancedDiagnosticConsent": "Yes",
  "contactDetails": {"firstName": "Omar", "lastName": "Sherif", "preferredContactMethod": "email", "primaryEmailAddress": sys.argv[1],
                     "preferredTimeZone": "Egypt Standard Time", "country": "EGY", "preferredSupportLanguage": "en-us"},
  "quotaTicketDetails": {"quotaChangeRequestVersion": "1.0", "quotaChangeRequests": [
      {"region": "swedencentral", "payload": json.dumps({"SKU": "DASv5 Series", "NewLimit": 750})}]}}}))
PY
az rest --method put --url "/subscriptions/$SUB/providers/Microsoft.Support/supportTickets/$NAME?api-version=2024-04-01" --body @/tmp/ticket.json \
  --query "{name:name,status:properties.status,ticket:properties.supportTicketId}" -o tsv 2>&1 | grep -v '^WARNING' | head -6 | cut -c1-300
