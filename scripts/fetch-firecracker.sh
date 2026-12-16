#!/usr/bin/env sh
# Download firecracker + jailer and a guest kernel into ./.fc (or $1). Linux x86_64.
set -eu
DEST="${1:-.fc}"
FC_VERSION="${FC_VERSION:-v1.15.1}"
KERNEL_URL="${KERNEL_URL:-https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/v1.15/x86_64/vmlinux-6.1.155}"
mkdir -p "$DEST"
curl -fsSL "https://github.com/firecracker-microvm/firecracker/releases/download/${FC_VERSION}/firecracker-${FC_VERSION}-x86_64.tgz" | tar -xz -C "$DEST"
cp "$DEST/release-${FC_VERSION}-x86_64/firecracker-${FC_VERSION}-x86_64" "$DEST/firecracker"
cp "$DEST/release-${FC_VERSION}-x86_64/jailer-${FC_VERSION}-x86_64" "$DEST/jailer"
curl -fsSL -o "$DEST/vmlinux" "$KERNEL_URL"
D="$(cd "$DEST" && pwd)"
echo "export SKILLAB_FC_FIRECRACKER=$D/firecracker SKILLAB_FC_JAILER=$D/jailer SKILLAB_FC_KERNEL=$D/vmlinux"
