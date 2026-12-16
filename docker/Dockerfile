# Host tooling: firecracker + jailer, a guest kernel, nftables/iproute2/e2fsprogs, the docker CLI (for rootfs builds)
# and skillab-firecracker with skillab-router. Run privileged with /dev/kvm (see compose.yaml).
FROM python:3.12-slim
ARG FC_VERSION=v1.15.1
ARG KERNEL_URL=https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/v1.15/x86_64/vmlinux-6.1.155
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git iproute2 nftables e2fsprogs \
      docker.io sudo && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL "https://github.com/firecracker-microvm/firecracker/releases/download/${FC_VERSION}/firecracker-${FC_VERSION}-x86_64.tgz" \
      | tar -xz -C /tmp \
 && install /tmp/release-${FC_VERSION}-x86_64/firecracker-${FC_VERSION}-x86_64 /usr/local/bin/firecracker \
 && install /tmp/release-${FC_VERSION}-x86_64/jailer-${FC_VERSION}-x86_64 /usr/local/bin/jailer \
 && rm -rf /tmp/release-* \
 && mkdir -p /opt/skillab-fc && curl -fsSL -o /opt/skillab-fc/vmlinux "$KERNEL_URL"
COPY . /src
RUN pip install --no-cache-dir "/src[router]"
ENV SKILLAB_FC_KERNEL=/opt/skillab-fc/vmlinux \
    SKILLAB_FC_ROOTFS=/opt/skillab-fc/rootfs.ext4 \
    SKILLAB_FC_JAILER=/usr/local/bin/jailer \
    SKILLAB_FC_FIRECRACKER=/usr/local/bin/firecracker
WORKDIR /src
ENTRYPOINT ["skillab-firecracker"]
CMD ["doctor"]
