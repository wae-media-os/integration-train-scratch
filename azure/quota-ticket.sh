#!/usr/bin/env bash
# Files the vCPU quota support ticket (Service and subscription limits / Compute-VM cores). Prints errors in full.
set -uo pipefail
MAIL=$(az account show --query user.name -o tsv | sed 's/^live.com#//')
az extension add -n support -y -o none 2>&1 | tail -1; az support in-subscription tickets create --help >/dev/null 2>&1 || echo "support extension missing"
az support in-subscription tickets create \
  --ticket-name "wae-quota-750-$(date +%s)" \
  --title "Increase vCPU quota to 750 (DASv5) in Sweden Central; enable D4as_v5/D4s_v5 in other EU regions" \
  --description "CI verification workload: 2-vCPU test-shard containers on elastic VM scale sets that scale to zero when idle. Requested: Sweden Central total regional vCPUs and Standard DASv5 Family vCPUs = 750. Also requested: Standard_D4as_v5 / Standard_D4s_v5 availability (currently SkuNotAvailable) in North Europe, Germany West Central and France Central with 250 vCPUs each. Budget alerts and automatic teardown are in place." \
  --problem-classification "/providers/Microsoft.Support/services/06bfd9d3-516b-d5c6-5802-169c800dec89/problemClassifications/599a339a-a959-d783-24fc-81a42d3fd5fb" \
  --severity minimal --advanced-diagnostic-consent Yes \
  --contact-first-name Omar --contact-last-name Sherif --contact-method email --contact-email "$MAIL" \
  --contact-timezone "Egypt Standard Time" --contact-country EGY --contact-language en-us \
  --quota-ticket-details '{"quota-change-request-version":"1.0","quota-change-requests":[{"region":"swedencentral","payload":"{\"SKU\":\"DASv5 Series\",\"NewLimit\":750}"}]}' \
  --query "{name:name,status:properties.status,id:properties.supportTicketId}" -o tsv 2>&1 | grep -v '^WARNING' | head -6 | cut -c1-300
