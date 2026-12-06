#!/usr/bin/env bash
# cloud-init for a worker VM (VM scale set instance). Trusted step (network on): load the warm image from private blob
# storage with the managed identity. Candidate step (network NONE, empty env): run one test-chain shard per queue message.
set -eux
SA=__SA__; SHA=__SHA__; CID=__CLIENT_ID__; SLOTS=__SLOTS__
apt-get update -q && apt-get install -yq docker.io zstd jq curl
curl -sL https://aka.ms/downloadazcopy-v10-linux | tar xz -C /tmp && cp /tmp/azcopy_linux_amd64_*/azcopy /usr/local/bin/
T0=$(date +%s.%N)
azcopy login --identity --identity-client-id $CID >/dev/null
azcopy copy "https://$SA.blob.core.windows.net/art/warm-$SHA.tar.zst" /tmp/warm.tar.zst --log-level ERROR >/dev/null
zstd -dc /tmp/warm.tar.zst | docker load -q && rm -f /tmp/warm.tar.zst
READY=$(date +%s.%N); HOST=$(hostname)
cat > /usr/local/bin/wae-worker.sh <<EOS
#!/bin/bash
SA=$SA; SHA=$SHA; CID=$CID; HOST=$HOST; SLOT=\$1
tok() { curl -s -H Metadata:true "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https://storage.azure.com/&client_id=\$CID" | jq -r .access_token; }
Q="https://\$SA.queue.core.windows.net/jobs/messages"
while true; do
  T=\$(tok)
  X=\$(curl -s -H "Authorization: Bearer \$T" -H "x-ms-version: 2021-08-06" "\$Q?numofmessages=1&visibilitytimeout=2400")
  MID=\$(echo "\$X" | sed -n 's:.*<MessageId>\(.*\)</MessageId>.*:\1:p'); POP=\$(echo "\$X" | sed -n 's:.*<PopReceipt>\(.*\)</PopReceipt>.*:\1:p')
  BODY=\$(echo "\$X" | sed -n 's:.*<MessageText>\(.*\)</MessageText>.*:\1:p' | base64 -d 2>/dev/null)
  if [ -z "\$MID" ]; then sleep 5; continue; fi
  JOB=\$(echo "\$BODY" | jq -r .job); SH=\$(echo "\$BODY" | jq -r .shard); ENQ=\$(echo "\$BODY" | jq -r .enq); CONC=\$(echo "\$BODY" | jq -r '.conc // 2')
  S=\$(date +%s.%N)
  docker run --rm --network none --cpus 2 --memory 7g --env-file /dev/null -e WAE_TEST_CHAIN_SHARD=\$SH -e WAE_TEST_CHAIN_CONCURRENCY=\$CONC -w /work wae-warm:\$SHA \
    sh -c 'n=\$(env | grep -ciE "token|secret|key|password"); echo CREDENV=\$n; sed -i "s/export const MAX_SHARDS = 8;/export const MAX_SHARDS = 16;/" api/scripts/run-test-chain-pool.mjs && npm test' > /tmp/out.\$SLOT.log 2>&1
  RC=\$?; E=\$(date +%s.%N)
  STEPS=\$(grep -oE 'all [0-9]+ steps passed' /tmp/out.\$SLOT.log | grep -oE '[0-9]+'); CRED=\$(grep -oE 'CREDENV=[0-9]+' /tmp/out.\$SLOT.log | head -1 | cut -d= -f2)
  FAIL=\$(grep -oE 'failed: [^ ]+' /tmp/out.\$SLOT.log | head -3 | tr '\n' ' ')
  R="{\"job\":\"\$JOB\",\"shard\":\"\$SH\",\"host\":\"\$HOST\",\"slot\":\$SLOT,\"enq\":\$ENQ,\"start\":\$S,\"end\":\$E,\"rc\":\$RC,\"steps\":\"\$STEPS\",\"credenv\":\"\$CRED\",\"fail\":\"\$FAIL\"}"
  T=\$(tok)
  curl -s -X PUT -H "Authorization: Bearer \$T" -H "x-ms-version: 2021-08-06" -H "x-ms-blob-type: BlockBlob" -H "Content-Type: application/json" \
    --data "\$R" "https://\$SA.blob.core.windows.net/results/\$JOB/\${SH/\//of}.json" >/dev/null
  curl -s -X DELETE -H "Authorization: Bearer \$T" -H "x-ms-version: 2021-08-06" "\$Q/\$MID?popreceipt=\$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1]))" "\$POP")" >/dev/null
done
EOS
chmod +x /usr/local/bin/wae-worker.sh
T=$(curl -s -H Metadata:true "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https://storage.azure.com/&client_id=$CID" | jq -r .access_token)
curl -s -X PUT -H "Authorization: Bearer $T" -H "x-ms-version: 2021-08-06" -H "x-ms-blob-type: BlockBlob" --data "{\"host\":\"$HOST\",\"boot_to_ready_s\":$(python3 -c "print(round($READY-$T0,1))"),\"ready\":$READY}" \
  "https://$SA.blob.core.windows.net/results/_ready/$HOST.json" >/dev/null
for i in $(seq 1 $SLOTS); do systemd-run --unit wae-worker-$i /usr/local/bin/wae-worker.sh $i; done
