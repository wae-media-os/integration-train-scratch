#!/usr/bin/env bash
# cloud-init for the builder VM: docker, azcopy, a deploy-key-only SSH key, and the dead-man switch.
set -eux
RG=__RG__; DEADLINE_EPOCH=__DEADLINE_EPOCH__; CID=__CLIENT_ID__
apt-get update -q && apt-get install -yq docker.io zstd git jq curl python3-cryptography xz-utils
curl -sL https://aka.ms/downloadazcopy-v10-linux | tar xz -C /tmp && cp /tmp/azcopy_linux_amd64_*/azcopy /usr/local/bin/
curl -sL https://aka.ms/InstallAzureCLIDeb | bash
cat > /usr/local/bin/deadman.sh <<EOS
#!/bin/sh
az login --identity --client-id $CID -o none && az group delete -n $RG --yes --no-wait
EOS
chmod +x /usr/local/bin/deadman.sh
systemd-run --on-calendar="$(date -u -d @$DEADLINE_EPOCH "+%Y-%m-%d %H:%M:%S") UTC" --unit wae-deadman /usr/local/bin/deadman.sh
mkdir -p /opt/wae /var/lib/wae-train && chmod 700 /var/lib/wae-train
curl -sfL https://raw.githubusercontent.com/wae-media-os/integration-train-scratch/main/azure/artifact.py -o /opt/wae/artifact.py
curl -sfL https://raw.githubusercontent.com/wae-media-os/integration-train-scratch/main/azure/receive-build.sh -o /opt/wae/receive-build.sh
chmod 755 /opt/wae/*.sh
python3 /opt/wae/artifact.py keygen-recipient /var/lib/wae-train/recipient.pem > /var/lib/wae-train/recipient.pub
