#!/bin/bash
# Create the lab RPM/repository signing key once. The private key lives only in
# keys/gnupg (0700 dir, 0600 files) on this build host; only the public key and
# its fingerprint are exported.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
K=$L/keys
if [ -e "$K/gnupg/pubring.kbx" ]; then echo "key already exists" >&2; exit 1; fi
install -d -m 0700 "$K" "$K/gnupg"
cat > "$K/keyparams" <<'EOF'
%no-protection
Key-Type: RSA
Key-Length: 4096
Key-Usage: sign
Name-Real: Qubes virtio-GPU lab packages
Name-Email: lab@invalid
Expire-Date: 0
%commit
EOF
chmod 0600 "$K/keyparams"
prun --network=none -v "$K:/keys" -e GNUPGHOME=/keys/gnupg "$IMG" sh -euc '
  gpg --batch --quiet --generate-key /keys/keyparams
  fpr=$(gpg --batch --with-colons --list-keys "lab@invalid" | awk -F: "/^fpr:/{print \$10; exit}")
  gpg --batch --armor --export "$fpr" > /keys/RPM-GPG-KEY-virtgpu-lab
  gpg --batch --fingerprint --with-subkey-fingerprints "$fpr" > /keys/RPM-GPG-KEY-virtgpu-lab.fingerprint
  echo "$fpr" > /keys/fingerprint
  gpgconf --kill all'
rm -f "$K/keyparams"
chmod 0644 "$K/RPM-GPG-KEY-virtgpu-lab" "$K/RPM-GPG-KEY-virtgpu-lab.fingerprint" "$K/fingerprint"
cat "$K/RPM-GPG-KEY-virtgpu-lab.fingerprint"
