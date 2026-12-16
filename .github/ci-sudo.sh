#!/usr/bin/env sh
# Run a command as root keeping PATH and the SKILLAB_FC_* settings (sudo -E is ignored on GitHub runners).
exec sudo env PATH="$PATH" SKILLAB_FC_FIRECRACKER="$SKILLAB_FC_FIRECRACKER" SKILLAB_FC_KERNEL="$SKILLAB_FC_KERNEL" \
  SKILLAB_FC_ROOTFS="$SKILLAB_FC_ROOTFS" SKILLAB_FC_JAILER="${SKILLAB_FC_JAILER:-}" "$@"
