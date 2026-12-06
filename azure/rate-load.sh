#!/usr/bin/env bash
# Builder VM, detached: offered load in phases, real code of one SHA. Each candidate = <shards> full-tier shard jobs.
# Usage: rate-load.sh <sa> <client-id> <sha> <shards> <rate>:<minutes> [<rate>:<minutes> ...]
# Uses the VM's managed identity (queue data role); no other credential. Log: /var/log/wae-rate-load.log
set -u
SA=$1; CID=$2; SHA=$3; N=$4; shift 4
case "$SHA" in *[!0-9a-f]*) echo bad sha; exit 2;; esac
tok() { curl -s -H Metadata:true "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https://storage.azure.com/&client_id=$CID" | python3 -c "import json,sys;print(json.load(sys.stdin)['access_token'])"; }
put() { curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $T" -H "x-ms-version: 2021-08-06" -H "Content-Type: application/xml" \
  --data "<QueueMessage><MessageText>$(echo -n "$1" | base64 -w0)</MessageText></QueueMessage>" "https://$SA.queue.core.windows.net/jobs/messages?messagettl=21600"; }
for ph in "$@"; do
  R=${ph%%:*}; M=${ph##*:}; t0=$(date +%s.%N); end=$(( $(date +%s) + M * 60 )); k=0
  echo "$(date -u +%T) phase rate=$R/h minutes=$M" >> /var/log/wae-rate-load.log
  while [ $(date +%s) -lt $end ]; do
    T=$(tok); k=$((k+1)); job="rate$R-$k"; bad=0
    for i in $(seq 1 $N); do c=$(put "{\"job\":\"$job\",\"sha\":\"$SHA\",\"shard\":\"$i/$N\",\"enq\":$(date +%s.%N),\"conc\":2}"); [ "$c" = 201 ] || bad=$((bad+1)); done
    [ $bad = 0 ] || echo "$(date -u +%T) $job put failures=$bad" >> /var/log/wae-rate-load.log
    sleep $(python3 -c "import time;print(max(0.0, $t0 + $k*3600/$R - time.time()))")      # absolute schedule, no drift
  done
  echo "$(date -u +%T) phase rate=$R/h done candidates=$k" >> /var/log/wae-rate-load.log
done
