#!/usr/bin/env bash
# Cloud Shell: one VM scale set per region, Standard_D4as_v5 x N, SLOTS shard slots each (2 vCPU per slot).
# Inbound: none (NSG without allow rules). Outbound: per-VM public IP (needed: no default outbound on new networks).
# Usage: bash workers.sh <sha> <slots-per-vm> <region>:<count> [<region>:<count> ...]
set -euo pipefail
source ~/wae-train.env
SHA=$1; SLOTS=$2; shift 2
IDID=$(az identity show -g $RG -n wae-train-id --query id -o tsv)
sed -e "s/__SA__/$SA/; s/__SHA__/$SHA/; s/__CLIENT_ID__/$CID/; s/__SLOTS__/$SLOTS/" worker-init.sh > /tmp/worker-init.rendered.sh
for rc in "$@"; do
  R=${rc%%:*}; N=${rc##*:}
  ( az network nsg create -g $RG -n wae-train-nsg-$R -l $R -o none
  az vmss create -g $RG -n wae-w-$R -l $R --image Ubuntu2404 --vm-sku ${SIZE:-Standard_D4as_v5} --instance-count $N --admin-username azureuser --generate-ssh-keys \
    --assign-identity $IDID --custom-data /tmp/worker-init.rendered.sh --orchestration-mode Uniform --upgrade-policy-mode manual \
    --public-ip-per-vm --nsg wae-train-nsg-$R --lb "" --os-disk-size-gb 64 -o none > /tmp/vmss-$R.log 2>&1 && echo "OK $N x ${SIZE:-Standard_D4as_v5} in $R" || echo "FAIL $R: $(grep -m1 -oE '\"message\": *\"[^\"]{0,160}' /tmp/vmss-$R.log || tail -c 300 /tmp/vmss-$R.log)" ) &
done
wait
