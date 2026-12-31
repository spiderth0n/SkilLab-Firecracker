# SkilLab-Firecracker

> **V2 documentation** for branch `SkilLab-Firecracker-V2`. Stable core is `main`; V2 changes reach it only through pull requests. See [SkilLab branches](https://github.com/spiderth0n/SkilLab/blob/SkilLabV2/docs/BRANCHES.md) and [installation on every OS](https://github.com/spiderth0n/SkilLab/blob/SkilLabV2/docs/INSTALL.md).

I built SkilLab-Firecracker to run a SkilLab skill, or a SkilLab-Router task, inside a throwaway [Firecracker](https://firecracker-microvm.github.io/) microVM.

- **Its own kernel.** I booted a separate guest kernel for every run. It is not a container.
- **Secrets never enter the guest.** I gave the guest only placeholder strings. I put a proxy on the host that swaps in the real credential on requests to that credential's own host.
- **Egress is denied by default.** I let the guest's tap device reach exactly one address: the proxy port. I made the proxy forward only to allowlisted hosts.
- **Destroyed afterwards.** I removed the VM process, tap device, nftables table, rootfs copy and work directory when the run ends, including after errors and timeouts.

It is part of [SkilLab](https://github.com/spiderth0n/SkilLab) and is an optional runtime backend for [SkilLab-Router](https://github.com/spiderth0n/SkilLab-Router).

## Architecture

```mermaid
flowchart LR
  subgraph Host
    R[SkilLab-Router<br/>executor] -->|skill opts in:<br/>runtime: firecracker| FR[FirecrackerRuntime<br/>provider wrapper]
    FR --> VM[MicroVM lifecycle<br/>create / run / destroy]
    VM --> NET[tap + nftables<br/>guest may only reach proxy]
    VM --> PX[Egress proxy<br/>allowlist + secret injection]
    VM --> FC[firecracker / jailer<br/>--no-api --config-file]
    KEYS[(Host secrets<br/>env / keyring)] -.-> PX
  end
  subgraph Guest[microVM: own kernel, fresh rootfs copy]
    INIT[skillab-init<br/>reads task drive] --> CALL[python -m skillab_firecracker.guest.call<br/>provider with placeholder key]
  end
  FC --> Guest
  CALL -->|http:// via HTTP_PROXY| PX
  PX -->|https + real key<br/>allowlisted host only| API[(LLM provider API)]
  INIT -->|result on serial console| VM
```

A run works like this:

1. **Rootfs from a Dockerfile.** I built the rootfs from a Dockerfile, following the pattern from 0xthierry/microvm (see Credits): `skillab-firecracker build-rootfs` runs `docker build` and `docker export`, adds `/sbin/skillab-init`, then runs `mkfs.ext4 -d`. Any image that has `python3` works. The default `guest/Dockerfile` also installs skillab-router.
2. **Create.** A fresh sparse copy of the rootfs is made. The task (argv, stdin, non-secret env) goes on a read-only second drive, and the task is refused if it contains any host secret value. A /30 tap and an nftables table come up, and the proxy starts on the tap address. Firecracker's machine config sets the vCPU, memory and optional NIC bandwidth limits.
3. **Run.** I chose to start Firecracker with `--no-api --config-file`, so there is no control socket. The guest init runs the task, prints the result between markers on the serial console and reboots, which makes Firecracker exit. A wall-clock timeout kills the VM.
4. **Destroy.** I made teardown guaranteed: the VM is killed, the proxy stopped, the nftables table and tap deleted and the work directory removed. Every step runs even if an earlier one failed, and `destroy()` is idempotent.

### Router integration

SkilLab-Router (`skillab_router/runtimes.py`) wraps the provider in a `SandboxedProvider` when a call asks for a runtime. I left the default behaviour unchanged. You opt in with any of these:

- in a skill's `skill.yaml` or manifest entry: `runtime: firecracker` or `sandbox: true`;
- per request: `Router.route(..., runtime="firecracker")`, `skillab-router route --sandbox "..."`, or `"runtime": "firecracker"` in `POST /v1/route` and the `route_request` MCP tool.

The runtime keeps the real provider settings on the host. The guest gets the same settings with service URLs rewritten to `http://` (so the proxy can add the key and upgrade the hop to HTTPS), and a unique placeholder in place of every secret setting. The allowlist is just the provider's own host. A local Ollama (`http://localhost:11434`) is mapped to the host's port. The `fake` provider needs no network at all.

## Threat model

| Threat | Mitigation |
|---|---|
| A skill or prompt-injected model runs code that attacks the host | It runs in a KVM guest with its own kernel. Under the jailer (`SKILLAB_FC_JAILER`) Firecracker is also chrooted and runs as an unprivileged uid/gid. |
| A guest steals API keys | Keys never enter the guest: not in env, files, the kernel cmdline or the task drive. The host refuses to start if a secret value is in the task. The proxy injects a key only for its own host and scrubs secret values from responses. |
| A guest exfiltrates data | nftables drops all guest traffic except to the proxy port (IPv4 and IPv6, input and forward). The proxy only forwards to allowlisted hostnames and logs every allow and deny decision in the run result. |
| State leaks between runs | Each run gets a fresh rootfs copy, tap, table and work directory, all deleted afterwards. |
| Runaway work | vCPU and memory limits, optional NIC bandwidth limits, and a hard timeout that kills the VM. |

**Out of scope:**

- Data the allowlisted provider itself receives: the prompt goes to the model.
- Bugs in KVM or Firecracker.
- CONNECT tunnels to allowlisted hosts, which are passed through without injection.
- Side channels.

Run the host tooling on a machine you trust.

## Setup

You need Linux with KVM (`/dev/kvm`), root (or `SKILLAB_FC_SUDO=1` with passwordless sudo) for tap and nftables, and Docker to build a rootfs. On macOS and Windows the unit tests, the proxy and the Router `fake` runtime work, and `doctor` explains what's missing.

**With Docker** (firecracker, jailer, kernel and tools in one image):

```bash
docker compose build
docker compose run --rm host doctor
docker compose run --rm host build-rootfs --out /opt/skillab-fc/images/rootfs.ext4
docker compose run --rm host run postmortem "Write a postmortem for a 20 minute API outage"
```

**Without Docker for the host tools:**

```bash
pip install "skillab-firecracker[router] @ git+https://github.com/spiderth0n/SkilLab-Firecracker@SkilLab-Firecracker-V2"
eval "$(sh scripts/fetch-firecracker.sh ~/.skillab-fc | tail -1)"     # firecracker, jailer, kernel
sudo -E skillab-firecracker build-rootfs --out ~/.skillab-fc/rootfs.ext4
export SKILLAB_FC_ROOTFS=~/.skillab-fc/rootfs.ext4
sudo -E skillab-firecracker doctor
```

| Variable | Meaning |
|---|---|
| `SKILLAB_FC_KERNEL` / `SKILLAB_FC_ROOTFS` | guest kernel (vmlinux) and ext4 rootfs |
| `SKILLAB_FC_FIRECRACKER` / `SKILLAB_FC_JAILER` | binaries; setting the jailer turns it on |
| `SKILLAB_FC_TIMEOUT` | default timeout in seconds (120) |
| `SKILLAB_FC_SUDO=1` | run `ip` and `nft` through `sudo -n` |

## CLI

```text
skillab-firecracker doctor [--json]                       # /dev/kvm, firecracker, kernel, rootfs, ip/nft, privileges
skillab-firecracker run <skill> "<request>" [-p openai:gpt-4o-mini] [--timeout 120] [--json]
skillab-firecracker exec [--allow api.example.com] [--timeout 60] [--vcpus 1] [--mem 512] -- <command> [args]
skillab-firecracker build-rootfs [--dockerfile guest/Dockerfile] [--context .] [--out rootfs.ext4]
skillab-firecracker serve [--port 8791]                   # HTTP API: GET /v1/doctor, POST /v1/run, POST /v1/exec (SKILLAB_FC_TOKEN)
skillab-firecracker mcp                                   # MCP on stdio: doctor, run_skill, exec_sandboxed
```

Every command ends with **Next options**. From Python:

```python
from skillab_firecracker import Allow, SandboxSpec, run_task
res = run_task(SandboxSpec.from_env(allow=[Allow("api.github.com")]), {"argv": ["python3", "-c", "print('hi')"]})
print(res.ok, res.stdout, res.guest["kernel"], res.egress)
```

## Tests

- `python -m pytest` runs the unit tests on any OS. They use a mocked VMM (`tests/fake_vmm.py`), a real proxy on localhost, and a Router skill run through the mocked VM.
- `sudo -E python -m pytest -m kvm tests/integration` boots real microVMs. It checks that the guest has its own kernel, that egress is denied except for the allowlist, that the secret was injected on the host but is absent from the guest's env, files and disks, that the VM, tap, table and work directory are gone afterwards, that a timeout kills the VM, and that a Router skill call runs inside a VM. CI runs these on GitHub's ubuntu-latest runners with KVM enabled.

- V2 isolation verification is in [tests/test_isolation_verification.py](tests/test_isolation_verification.py).

## Credits

Patterns were studied, not copied. No code from these projects is included.

- [0xthierry/microvm](https://github.com/0xthierry/microvm) (MIT): Firecracker guests built from Dockerfiles. This inspired the `docker export` → `mkfs.ext4 -d` rootfs flow.
- [inoio/agents-sandbox](https://github.com/inoio/agents-sandbox) (GPL-3.0, used as a reference only): a microVM per agent with host-side secret injection. This inspired the placeholder-swapping proxy idea.
- [fishman/awesome-agent-sandbox](https://github.com/fishman/awesome-agent-sandbox) (no license, used as a reference only): a catalog of smolvm, microsandbox and related isolation patterns.

## License

MIT, Copyright (c) 2026 spiderth0n.
