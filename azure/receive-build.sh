#!/usr/bin/env bash
# Builder (trusted receiver). Usage: receive-build.sh <sha> <signer_pub_b64> <storage-account> <client-id>
# 1) download the encrypted artifact parts from private blob storage (managed identity), 2) verify + decrypt with the
# recipient key that was generated on THIS machine (artifact.py unpack: signature, expiry, exact sha, hashes, tar commit id,
# safe paths), 3) npm ci in a container (trusted step, network on, no credentials), 4) save the warm image to private storage.
set -euo pipefail
SHA=$1; SPUB=$2; SA=$3; CID=$4; W=/var/lib/wae-train
mkdir -p $W/in && cd $W
azcopy login --identity --identity-client-id $CID >/dev/null
rm -rf $W/in/* && azcopy copy "https://$SA.blob.core.windows.net/art/in/$SHA/*" $W/in/ --log-level ERROR >/dev/null
cat $(ls $W/in/artifact.ct.part* | sort) > $W/in/artifact.ct && rm -f $W/in/artifact.ct.part*
rm -rf $W/src && python3 /opt/wae/artifact.py unpack $W/in $SHA "$SPUB" $W/recipient.pem $W/src
docker rm -f prep >/dev/null 2>&1 || true
for ip in 169.254.169.254 168.63.129.16; do iptables -C DOCKER-USER -d $ip -j DROP 2>/dev/null || iptables -I DOCKER-USER -d $ip -j DROP; done
docker run -d --name prep -v $W/src:/src:ro node:22-bookworm sleep 7200 >/dev/null
# containers must never reach the metadata/wireserver endpoints (managed identity tokens): drop at the DOCKER-USER chain
for ip in 169.254.169.254 168.63.129.16; do iptables -C DOCKER-USER -d $ip -j DROP 2>/dev/null || iptables -I DOCKER-USER -d $ip -j DROP; done
if ! docker exec prep sh -c 'mkdir -p /work && cp -a /src/. /work/ && cd /work && npm ci --no-audit --no-fund >/tmp/npmci.log 2>&1'; then
  echo "npm ci FAILED: no warm image is published"; docker exec prep tail -20 /tmp/npmci.log; docker rm -f prep >/dev/null; exit 4    # fail closed
fi
echo npm_ci_exit=0
docker commit prep wae-warm:$SHA >/dev/null && docker rm -f prep >/dev/null
docker save wae-warm:$SHA | zstd -T0 -3 -q > $W/warm.tar.zst
azcopy copy $W/warm.tar.zst "https://$SA.blob.core.windows.net/art/warm-$SHA.tar.zst" --log-level ERROR >/dev/null
rm -rf $W/src $W/warm.tar.zst
echo "warm image published: $(date -u +%T)"
