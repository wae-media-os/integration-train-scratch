#!/usr/bin/env bash
# Cloud Shell controller. capacity <jobs> <shards> <conc>: enqueue <jobs> full-tier candidates at once.
#                         rate <per-hour> <minutes> <shards> <conc>: enqueue one candidate every 3600/<per-hour> seconds.
set -euo pipefail
source ~/wae-train.env
put() { az storage message put --account-name $SA --auth-mode login -q jobs --time-to-live 21600 --content "$(echo -n "$1" | base64 -w0)" -o none; }
cand() { local job=$1 n=$2 c=$3; for i in $(seq 1 $n); do put "{\"job\":\"$job\",\"shard\":\"$i/$n\",\"enq\":$(date +%s.%N),\"conc\":$c}" & done; wait; }
case $1 in
  capacity) for j in $(seq 1 $2); do cand "cap-$(date +%H%M%S)-$j" $3 $4; done ;;
  rate) end=$(( $(date +%s) + $3 * 60 )); gap=$(python3 -c "print(3600/$2)"); k=0
        while [ $(date +%s) -lt $end ]; do k=$((k+1)); cand "rate$2-$k" $4 $5; sleep $gap; done ;;
esac
echo enqueued
