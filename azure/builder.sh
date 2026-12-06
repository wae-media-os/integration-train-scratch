#!/usr/bin/env bash
# Cloud Shell: create the builder VM (Standard_D4as_v5) with the experiment identity and the dead-man switch.
set -euo pipefail
source ~/wae-train.env
CID=$(az identity show -g $RG -n wae-train-id --query clientId -o tsv); IDID=$(az identity show -g $RG -n wae-train-id --query id -o tsv)
DE=$(date -u -d "$DEADLINE" +%s)
sed -e "s/__RG__/$RG/; s/__DEADLINE_EPOCH__/$DE/; s/__CLIENT_ID__/$CID/" builder-init.sh > /tmp/builder-init.rendered.sh
az network nsg create -g $RG -n wae-train-nsg-$LOC -l $LOC -o none
az vm create -g $RG -n wae-builder -l $LOC --image Ubuntu2404 --size Standard_D4as_v5 --admin-username azureuser --generate-ssh-keys \
  --assign-identity $IDID --custom-data /tmp/builder-init.rendered.sh --nsg wae-train-nsg-$LOC --public-ip-sku Standard --os-disk-size-gb 64 -o none
echo "CID=$CID" >> ~/wae-train.env
echo builder-created
