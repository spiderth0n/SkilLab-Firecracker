# Default guest image for SkilLab-Firecracker. Any Dockerfile works as long as it has python3;
# build it into an ext4 rootfs with: skillab-firecracker build-rootfs --dockerfile guest/Dockerfile --context .
FROM python:3.12-slim
ARG ROUTER_REF=main
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir "skillab-router @ git+https://github.com/spiderth0n/SkilLab-Router@${ROUTER_REF}" \
 && apt-get purge -y git && apt-get autoremove -y
COPY pyproject.toml README.md /opt/skillab-firecracker/
COPY src /opt/skillab-firecracker/src
RUN pip install --no-cache-dir --no-deps /opt/skillab-firecracker
