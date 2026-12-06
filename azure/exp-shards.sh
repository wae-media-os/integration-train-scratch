#!/usr/bin/env bash
# Cloud Shell: bounded 6 vs 16 shards x 2 vs 4 vCPU experiment (SHARD_VCPU_EXPERIMENT.md). Real code of one SHA.
# Usage (builder VM, detached): SA=<acct> CID=<identity client id> JSHA=<40-hex> bash exp-shards.sh [waves=4] [per_wave=3]
# Uses the VM's managed identity (IMDS) only; logs to /var/log/wae-exp.log.
# Arms: A jobs2 6 shards conc 2 | B jobs4 6 shards conc 4 | C jobs2 16 shards conc 2 | D jobs4 16 shards conc 4.
# Each wave admits <per_wave> candidates per arm and waits until every shard result exists (no queueing in latency).
set -uo pipefail
exec >> /var/log/wae-exp.log 2>&1
W=${1:-4}; P=${2:-3}
TOK() { curl -s -H Metadata:true "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https://storage.azure.com/&client_id=$CID" | python3 -c "import json,sys;print(json.load(sys.stdin)['access_token'])"; }
put() { curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $T" -H "x-ms-version: 2021-08-06" -H "Content-Type: application/xml" \
  --data "<QueueMessage><MessageText>$(echo -n "$2" | base64 -w0)</MessageText></QueueMessage>" "https://$SA.queue.core.windows.net/$1/messages?messagettl=21600"; }
count() { curl -s -H "Authorization: Bearer $(TOK)" -H "x-ms-version: 2021-08-06" "https://$SA.blob.core.windows.net/results?restype=container&comp=list&prefix=$1" | grep -o '<Name>' | wc -l; }
run_pair() {   # $1 $2 = arm specs "name:queue:shards:conc"
  for w in $(seq 1 $W); do
    T=$(TOK); expect=0; prefixes=()
    for spec in "$@"; do IFS=: read -r name q n c <<< "$spec"
      for k in $(seq 1 $P); do job="exp$name-w$w-$k"; prefixes+=("$job/")
        for i in $(seq 1 $n); do put $q "{\"job\":\"$job\",\"sha\":\"$JSHA\",\"shard\":\"$i/$n\",\"enq\":$(date +%s.%N),\"conc\":$c}" >/dev/null; done
        expect=$((expect + n)); done; done
    echo "$(date -u +%T) wave $w admitted ($*) expecting $expect results"
    t0=$(date +%s)
    while :; do got=0; for pfx in "${prefixes[@]}"; do got=$((got + $(count "$pfx"))); done
      [ $got -ge $expect ] && break
      [ $(( $(date +%s) - t0 )) -gt 2700 ] && { echo "wave $w timeout: $got/$expect"; break; }
      sleep 30; done
    echo "$(date -u +%T) wave $w done ($got/$expect)"
  done
}
if [ -n "${ARMS:-}" ]; then run_pair $ARMS   # e.g. ARMS="D:jobs4:16:4" for one arm only (exact-SHA confirmation wave)
else run_pair A:jobs2:6:2 B:jobs4:6:4; run_pair C:jobs2:16:2 D:jobs4:16:4; fi
echo "$(date -u +%T) experiment done"
