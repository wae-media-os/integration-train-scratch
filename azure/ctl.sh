#!/usr/bin/env bash
# Cloud Shell controller. JSHA=<40-hex> runs real code of that commit (its warm image must exist); default synthetic.
# capacity <jobs> <shards> <conc>: enqueue <jobs> full-tier candidates at once.
#                         rate <per-hour> <minutes> <shards> <conc>: enqueue one candidate every 3600/<per-hour> seconds.
set -euo pipefail
source ~/wae-train.env
TOK=$(az account get-access-token --resource https://storage.azure.com/ --query accessToken -o tsv)
put() { curl -s -o /dev/null -w '%{http_code}\n' -X POST -H "Authorization: Bearer $TOK" -H "x-ms-version: 2021-08-06" -H "Content-Type: application/xml" \
  --data "<QueueMessage><MessageText>$(echo -n "$1" | base64 -w0)</MessageText></QueueMessage>" "https://$SA.queue.core.windows.net/${QUEUE:-jobs}/messages?messagettl=21600" | grep -qx 201 || echo "put failed" >&2; }
# synthetic durations per shard index (seconds), measured on real WAE code, 12 shards, 2 vCPU each (local sandbox, 6 Dec)
DURS=(${DURS:-258 206 234 224 207 225 225 225 225 225 225 225})
cand() { local job=$1 n=$2 c=$3; for i in $(seq 1 $n); do d=${DURS[$((i-1))]:-225}; d=$(python3 -c "import random;print(round($d*random.uniform(0.95,1.05)))"); put "{\"job\":\"$job\",\"sha\":\"${JSHA:-synthetic}\",\"shard\":\"$i/$n\",\"enq\":$(date +%s.%N),\"conc\":$c,\"dur\":$d}" & done; wait; }
case $1 in
  capacity) for j in $(seq 1 $2); do cand "${PFX:-cap}-$(date +%H%M%S)-$j" $3 $4; done ;;
  rate) end=$(( $(date +%s) + $3 * 60 )); gap=$(python3 -c "print(3600/$2)"); k=0
        while [ $(date +%s) -lt $end ]; do k=$((k+1)); cand "rate$2-$k" $4 $5; sleep $gap; done ;;
esac
echo enqueued
