#!/usr/bin/env bash
# Cloud Shell: one VM scale set per region, Standard_D4as_v5 x N, SLOTS shard slots each (2 vCPU per slot).
# Inbound: none (NSG without allow rules). Outbound: per-VM public IP (needed: no default outbound on new networks).
# Usage: [NAT=1] [CPUS=2|4] [QUEUE=jobs] bash workers.sh <prewarm-sha|synthetic> <slots-per-vm> <region>:<count> [...]   (VMs are reusable for any SHA)
set -euo pipefail
source ~/wae-train.env
SHA=$1; SLOTS=$2; shift 2
IDID=$(az identity show -g $RG -n wae-train-id --query id -o tsv)
sed -e "s/__SA__/$SA/; s/__SHA__/$SHA/; s/__CLIENT_ID__/$CID/; s/__SLOTS__/$SLOTS/; s/__CPUS__/${CPUS:-2}/; s/__QUEUE__/${QUEUE:-jobs}/" worker-init.sh > /tmp/worker-init.rendered.sh
for rc in "$@"; do
  R=${rc%%:*}; N=${rc##*:}
  if [ "${NAT:-0}" = 1 ]; then        # no public IP per VM: one NAT gateway for egress (needed above the 100-IP regional limit)
  ( az network nsg create -g $RG -n wae-train-nsg-$R -l $R -o none 2>/dev/null || true
  if ! az network vnet show -g $RG -n wae-vnet-$R -o none 2>/dev/null; then     # network once per region; many pools share it
  az network public-ip create -g $RG -n wae-nat-ip-$R -l $R --sku Standard -o none
  az network nat gateway create -g $RG -n wae-nat-$R -l $R --public-ip-addresses wae-nat-ip-$R --idle-timeout 10 -o none
  az network vnet create -g $RG -n wae-vnet-$R -l $R --address-prefixes 10.50.0.0/16 --subnet-name w --subnet-prefixes 10.50.0.0/18 -o none
  az network vnet subnet update -g $RG --vnet-name wae-vnet-$R -n w --nat-gateway wae-nat-$R --network-security-group wae-train-nsg-$R -o none
  fi
  T=$(echo ${SIZE:-Standard_D4as_v5} | tr 'A-Z_' 'a-z-' | sed 's/standard-//')-${QUEUE:-jobs}
  az vmss create -g $RG -n wae-n-$R-$T -l $R --image Ubuntu2404 --vm-sku ${SIZE:-Standard_D4as_v5} --instance-count $N --admin-username azureuser --generate-ssh-keys \
    --assign-identity $IDID --custom-data /tmp/worker-init.rendered.sh --orchestration-mode Uniform --upgrade-policy-mode manual \
    --vnet-name wae-vnet-$R --subnet w --public-ip-address "" --lb "" --os-disk-size-gb 64 -o none > /tmp/vmss-n-$R.log 2>&1 && echo "OK NAT $N x ${SIZE:-Standard_D4as_v5} in $R" || echo "FAIL $R: $(grep -m1 -oE '\"message\": *\"[^\"]{0,160}' /tmp/vmss-n-$R.log || tail -c 300 /tmp/vmss-n-$R.log)" ) &
  continue; fi
  ( az network nsg create -g $RG -n wae-train-nsg-$R -l $R -o none
  az vmss create -g $RG -n wae-w-$R -l $R --image Ubuntu2404 --vm-sku ${SIZE:-Standard_D4as_v5} --instance-count $N --admin-username azureuser --generate-ssh-keys \
    --assign-identity $IDID --custom-data /tmp/worker-init.rendered.sh --orchestration-mode Uniform --upgrade-policy-mode manual \
    --public-ip-per-vm --nsg wae-train-nsg-$R --lb "" --os-disk-size-gb 64 -o none > /tmp/vmss-$R.log 2>&1 && echo "OK $N x ${SIZE:-Standard_D4as_v5} in $R" || echo "FAIL $R: $(grep -m1 -oE '\"message\": *\"[^\"]{0,160}' /tmp/vmss-$R.log || tail -c 300 /tmp/vmss-$R.log)" ) &
done
wait
