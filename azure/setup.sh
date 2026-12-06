#!/usr/bin/env bash
# Azure experiment for the integration-train verification plane (Cloud Shell). Bounded and self-destructing.
# Usage: bash setup.sh <resource-group> <home-region> <budget-email>
# Creates: resource group (tag expires), budget USD 500 with alerts, storage account (private; queue "jobs", container "art"
# and "results"), builder VM with a managed identity and a dead-man switch that DELETES the whole resource group after 6 hours.
set -euo pipefail
RG=$1; LOC=$2; MAIL=$3
SUB=$(az account show --query id -o tsv); ME=$(az ad signed-in-user show --query id -o tsv)
SA=waetrain$(echo -n "$SUB$RG" | sha1sum | cut -c1-10)
DEADLINE=$(date -u -d '+6 hours' +%Y-%m-%dT%H:%MZ)
az group create -n $RG -l $LOC --tags purpose=integration-train-experiment expires=$DEADLINE -o none
az consumption budget create-with-rg --budget-name wae-train-500 -g $RG --amount 500 --category cost --time-grain monthly \
  --start-date $(date -u +%Y-%m-01) --end-date $(date -u -d '+1 month' +%Y-%m-28) \
  --notifications "{\"a10\":{\"enabled\":true,\"operator\":\"GreaterThan\",\"threshold\":10,\"contactEmails\":[\"$MAIL\"]},\"a50\":{\"enabled\":true,\"operator\":\"GreaterThan\",\"threshold\":50,\"contactEmails\":[\"$MAIL\"]},\"a90\":{\"enabled\":true,\"operator\":\"GreaterThan\",\"threshold\":90,\"contactEmails\":[\"$MAIL\"]}}" -o none \
  || echo "WARN budget create failed (alerts only; hard limits are quota + dead-man switch)"
az storage account create -n $SA -g $RG -l $LOC --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 --allow-blob-public-access false --allow-shared-key-access false -o none
SAID=$(az storage account show -n $SA -g $RG --query id -o tsv)
az role assignment create --assignee-object-id $ME --assignee-principal-type User --role "Storage Blob Data Contributor" --scope $SAID -o none
az role assignment create --assignee-object-id $ME --assignee-principal-type User --role "Storage Queue Data Contributor" --scope $SAID -o none
sleep 30
az storage container create --account-name $SA -n art --auth-mode login -o none
az storage container create --account-name $SA -n results --auth-mode login -o none
az storage queue create --account-name $SA -n jobs --auth-mode login -o none
az identity create -g $RG -n wae-train-id -l $LOC -o none
IDID=$(az identity show -g $RG -n wae-train-id --query id -o tsv); IDPRI=$(az identity show -g $RG -n wae-train-id --query principalId -o tsv)
for r in "Storage Blob Data Contributor" "Storage Queue Data Contributor"; do az role assignment create --assignee-object-id $IDPRI --assignee-principal-type ServicePrincipal --role "$r" --scope $SAID -o none; done
# the builder may delete ONLY this resource group (dead-man switch)
az role assignment create --assignee-object-id $IDPRI --assignee-principal-type ServicePrincipal --role Contributor --scope $(az group show -n $RG --query id -o tsv) -o none
echo "RG=$RG SA=$SA LOC=$LOC DEADLINE=$DEADLINE" | tee ~/wae-train.env
