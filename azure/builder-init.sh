#!/usr/bin/env bash
# cloud-init for the builder VM: docker, azcopy, a deploy-key-only SSH key, and the dead-man switch.
set -eux
RG=__RG__; DEADLINE_EPOCH=__DEADLINE_EPOCH__; CID=__CLIENT_ID__
apt-get update -q && apt-get install -yq docker.io zstd git jq curl
curl -sL https://aka.ms/downloadazcopy-v10-linux | tar xz -C /tmp && cp /tmp/azcopy_linux_amd64_*/azcopy /usr/local/bin/
curl -sL https://aka.ms/InstallAzureCLIDeb | bash
cat > /usr/local/bin/deadman.sh <<EOS
#!/bin/sh
az login --identity --client-id $CID -o none && az group delete -n $RG --yes --no-wait
EOS
chmod +x /usr/local/bin/deadman.sh
systemd-run --on-calendar="\$(date -u -d @$DEADLINE_EPOCH '+%Y-%m-%d %H:%M:%S') UTC" --unit wae-deadman /usr/local/bin/deadman.sh
sudo -u azureuser ssh-keygen -t ed25519 -N '' -C wae-train-builder-readonly -f /home/azureuser/.ssh/wae_deploy
