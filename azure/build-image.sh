#!/usr/bin/env bash
# Runs on the builder as azureuser, AFTER the public key was added as a READ-ONLY deploy key. Clones exactly one commit,
# builds the warm image (npm ci, network on, no credentials), saves it to blob storage. The deploy key is then useless here:
# the private key file is deleted.
set -euo pipefail
REPO=$1; SHA=$2; SA=$3; CID=$4
export GIT_SSH_COMMAND="ssh -i $HOME/.ssh/wae_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
rm -rf ~/src && mkdir ~/src && cd ~/src && git init -q && git remote add origin git@github.com:$REPO.git
git fetch -q --depth 1 origin $SHA && git checkout -q FETCH_HEAD
test "$(git rev-parse HEAD)" = "$SHA"
shred -u ~/.ssh/wae_deploy ~/.ssh/wae_deploy.pub
git archive --format=tar HEAD > /tmp/src.tar
sudo docker pull -q node:22-bookworm
sudo docker rm -f prep 2>/dev/null || true
sudo docker run -d --name prep -v /tmp/src.tar:/src.tar:ro node:22-bookworm sleep 3600
sudo docker exec prep sh -c 'mkdir -p /work && tar -xf /src.tar -C /work && cd /work && npm ci --no-audit --no-fund >/tmp/npmci.log 2>&1'
sudo docker commit prep wae-warm:$SHA >/dev/null && sudo docker rm -f prep
sudo docker save wae-warm:$SHA | zstd -T0 -3 > /tmp/warm.tar.zst
rm -f /tmp/src.tar; rm -rf ~/src
azcopy login --identity --identity-client-id $CID >/dev/null
azcopy copy /tmp/warm.tar.zst "https://$SA.blob.core.windows.net/art/warm-$SHA.tar.zst" --log-level ERROR >/dev/null
ls -la /tmp/warm.tar.zst
