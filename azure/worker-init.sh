#!/usr/bin/env bash
# cloud-init for a REUSABLE worker VM (VM scale set instance). The VM is not bound to a commit: every queue message names
# its exact SHA. Trusted step (network on): fetch that SHA's warm image (built by the receiver from the verified artifact)
# from private blob storage with the managed identity, once per VM, cached (LRU, MAXIMG). Candidate step (network NONE,
# empty env): run one test-chain shard of that SHA. __SHA__ only pre-warms one image at boot (optional).
set -eux
SA=__SA__; SHA=__SHA__; CID=__CLIENT_ID__; SLOTS=__SLOTS__; MAXIMG=6; CPUS=__CPUS__; QUEUE=__QUEUE__
apt-get update -q && apt-get install -yq docker.io zstd jq curl
systemctl start docker; for r in "-d 169.254.169.254 -j DROP" "-d 168.63.129.16 -j DROP" "-d 168.63.129.16 -p udp --dport 53 -j ACCEPT" "-d 168.63.129.16 -p tcp --dport 53 -j ACCEPT"; do iptables -I DOCKER-USER $r; done   # no IMDS/wireserver, DNS allowed (shards also run --network none)
curl -sL https://aka.ms/downloadazcopy-v10-linux | tar xz -C /tmp && cp /tmp/azcopy_linux_amd64_*/azcopy /usr/local/bin/
T0=$(date +%s.%N)
if [ "$SHA" = "synthetic" ]; then docker pull -q node:22-bookworm >/dev/null; docker tag node:22-bookworm wae-warm:synthetic
else
azcopy login --identity --identity-client-id $CID >/dev/null
azcopy copy "https://$SA.blob.core.windows.net/art/warm-$SHA.tar.zst" /tmp/warm.tar.zst --log-level ERROR >/dev/null
zstd -dc /tmp/warm.tar.zst | docker load -q && rm -f /tmp/warm.tar.zst
fi
mkdir -p /var/lib/wae-img; [ "$SHA" != synthetic ] && [ -n "$SHA" ] && touch /var/lib/wae-img/$SHA
READY=$(date +%s.%N); HOST=$(hostname)
cat > /usr/local/bin/wae-worker.sh <<EOS
#!/bin/bash
SA=$SA; CID=$CID; HOST=$HOST; SLOT=\$1; MAXIMG=$MAXIMG; CPUS=$CPUS; QUEUE=$QUEUE
ensure() {   # load wae-warm:<sha> once per VM; one loader at a time; evict least-recently-used beyond MAXIMG
  docker image inspect wae-warm:\$1 >/dev/null 2>&1 && { touch /var/lib/wae-img/\$1; return 0; }
  ( flock 9
    docker image inspect wae-warm:\$1 >/dev/null 2>&1 && exit 0
    azcopy login --identity --identity-client-id \$CID >/dev/null && azcopy copy "https://\$SA.blob.core.windows.net/art/warm-\$1.tar.zst" /tmp/w-\$1.tar.zst --log-level ERROR >/dev/null \
      && zstd -dc /tmp/w-\$1.tar.zst | docker load -q >/dev/null; rc=\$?; rm -f /tmp/w-\$1.tar.zst
    [ \$rc = 0 ] && touch /var/lib/wae-img/\$1
    for old in \$(ls -t /var/lib/wae-img | tail -n +\$((MAXIMG+1))); do docker rmi -f wae-warm:\$old >/dev/null 2>&1; rm -f /var/lib/wae-img/\$old; done
    exit \$rc ) 9>/var/lib/wae-img/.lock
}
tok() { curl -s -H Metadata:true "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https://storage.azure.com/&client_id=\$CID" | jq -r .access_token; }
Q="https://\$SA.queue.core.windows.net/\$QUEUE/messages"
while true; do
  T=\$(tok)
  X=\$(curl -s -H "Authorization: Bearer \$T" -H "x-ms-version: 2021-08-06" "\$Q?numofmessages=1&visibilitytimeout=2400")
  MID=\$(echo "\$X" | sed -n 's:.*<MessageId>\(.*\)</MessageId>.*:\1:p'); POP=\$(echo "\$X" | sed -n 's:.*<PopReceipt>\(.*\)</PopReceipt>.*:\1:p')
  BODY=\$(echo "\$X" | sed -n 's:.*<MessageText>\(.*\)</MessageText>.*:\1:p' | base64 -d 2>/dev/null)
  if [ -z "\$MID" ]; then sleep 5; continue; fi
  JOB=\$(echo "\$BODY" | jq -r .job); SH=\$(echo "\$BODY" | jq -r .shard); ENQ=\$(echo "\$BODY" | jq -r .enq); CONC=\$(echo "\$BODY" | jq -r '.conc // 2')
  DUR=\$(echo "\$BODY" | jq -r '.dur // 0'); SHA=\$(echo "\$BODY" | jq -r '.sha // "synthetic"')
  if ! echo "\$SHA" | grep -qxE '[0-9a-f]{40}|synthetic' || ! echo "\$SH" | grep -qxE '[1-9][0-9]?/[1-9][0-9]?'; then SHA=invalid; fi
  if [ "\$SHA" != synthetic ] && [ "\$SHA" != invalid ] && ! ensure \$SHA; then SHA=noimage; fi
  S=\$(date +%s.%N)
  if [ "\$SHA" = invalid ] || [ "\$SHA" = noimage ]; then echo "refused: \$SHA" > /tmp/out.\$SLOT.log; false
  elif [ "\$SHA" = "synthetic" ]; then
  docker run --rm --network none --cpus 2 --memory 2g --env-file /dev/null wae-warm:synthetic \
    node -e 'const n=env=>Object.keys(process.env).filter(k=>/token|secret|key|password/i.test(k)).length; console.log("CREDENV="+n());const {Worker}=require("worker_threads");const d=+process.argv[1]*1000;const code="const e=Date.now()+"+d+";let x=0;while(Date.now()<e){x+=Math.sqrt(x+1)}";for(let i=0;i<2;i++)new Worker(code,{eval:true});setTimeout(()=>{console.log("all 1 steps passed");process.exit(0)},d+200)' \$DUR > /tmp/out.\$SLOT.log 2>&1
  else
  CIB="ci/shard-\${SH%/*}of\${SH#*/}-main-\$(echo \$SHA | cut -c1-12)"      # the CI context Cloudflare gives a main shard (no secret)
  docker run --rm --network none --cpus \$CPUS --memory \$((CPUS * 7 / 2))g --env-file /dev/null -e WAE_TEST_CHAIN_SHARD=\$SH -e WAE_TEST_CHAIN_CONCURRENCY=\$CONC -e WORKERS_CI_BRANCH=\$CIB -w /work wae-warm:\$SHA \
    sh -c 'n=\$(env | grep -ciE "token|secret|key|password"); echo CREDENV=\$n; case "\$WAE_TEST_CHAIN_SHARD" in */9|*/1[0-6]) sed -i "s/export const MAX_SHARDS = 8;/export const MAX_SHARDS = 16;/" api/scripts/run-test-chain-pool.mjs;; esac; npm test' > /tmp/out.\$SLOT.log 2>&1
  fi
  RC=\$?; E=\$(date +%s.%N)
  STEPS=\$(grep -oE 'all [0-9]+ steps passed' /tmp/out.\$SLOT.log | grep -oE '[0-9]+'); CRED=\$(grep -oE 'CREDENV=[0-9]+' /tmp/out.\$SLOT.log | head -1 | cut -d= -f2)
  FAIL=\$(grep -oE 'failed: [^ ]+' /tmp/out.\$SLOT.log | head -3 | tr '\n' ' ')
  if [ "\$RC" != 0 ]; then T=\$(tok); tail -300 /tmp/out.\$SLOT.log | curl -s -o /dev/null -X PUT -H "Authorization: Bearer \$T" -H "x-ms-version: 2021-08-06" \
    -H "x-ms-blob-type: BlockBlob" -H "Content-Type: text/plain" --data-binary @- "https://\$SA.blob.core.windows.net/results/_logs/\$JOB.\${SH/\//of}.\$HOST.log"; fi   # keep failure evidence
  R="{\"job\":\"\$JOB\",\"cpus\":\$CPUS,\"conc\":\$CONC,\"sha\":\"\$SHA\",\"shard\":\"\$SH\",\"host\":\"\$HOST\",\"slot\":\$SLOT,\"enq\":\$ENQ,\"start\":\$S,\"end\":\$E,\"rc\":\$RC,\"steps\":\"\$STEPS\",\"credenv\":\"\$CRED\",\"fail\":\"\$FAIL\"}"
  T=\$(tok)
  # durable, conditional create BEFORE the ACK: 201 = stored; 409 = an earlier delivery already stored it (duplicate, recorded);
  # anything else = keep the message (it becomes visible again and is retried)
  PC=\$(curl -s -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer \$T" -H "x-ms-version: 2021-08-06" -H "x-ms-blob-type: BlockBlob" -H "If-None-Match: *" \
    -H "Content-Type: application/json" --data "\$R" "https://\$SA.blob.core.windows.net/results/\$JOB/\${SH/\//of}.json")
  if [ "\$PC" = 409 ]; then curl -s -o /dev/null -X PUT -H "Authorization: Bearer \$T" -H "x-ms-version: 2021-08-06" -H "x-ms-blob-type: BlockBlob" -H "Content-Type: application/json" \
    --data "\$R" "https://\$SA.blob.core.windows.net/results/_dup/\$JOB.\${SH/\//of}.\$HOST.\$SLOT.\$(date +%s%N).json"; fi
  if [ "\$PC" != 201 ] && [ "\$PC" != 409 ]; then sleep 5; continue; fi
  curl -s -X DELETE -H "Authorization: Bearer \$T" -H "x-ms-version: 2021-08-06" "\$Q/\$MID?popreceipt=\$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1]))" "\$POP")" >/dev/null
done
EOS
chmod +x /usr/local/bin/wae-worker.sh
T=$(curl -s -H Metadata:true "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https://storage.azure.com/&client_id=$CID" | jq -r .access_token)
curl -s -X PUT -H "Authorization: Bearer $T" -H "x-ms-version: 2021-08-06" -H "x-ms-blob-type: BlockBlob" --data "{\"host\":\"$HOST\",\"boot_to_ready_s\":$(python3 -c "print(round($READY-$T0,1))"),\"ready\":$READY}" \
  "https://$SA.blob.core.windows.net/results/_ready/$HOST.json" >/dev/null
for i in $(seq 1 $SLOTS); do systemd-run --unit wae-worker-$i /usr/local/bin/wae-worker.sh $i; done
