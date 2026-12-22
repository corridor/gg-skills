# Sandbox image

`docker build -t ggskills-sandbox:dev sandbox/` builds the image a repo round's tests run in: Python with pytest, and
Node. Create the network once with `uv run ggskills sandbox setup` (run from `server/`).

## Isolation of the local Docker provider

- The `ggskills_sandbox` network is `--internal` (no internet) and created with
  `com.docker.network.bridge.inhibit_ipv4=true`, so the bridge has no host IP and sandboxes cannot
  reach host services through a gateway address. Tests check this.
- Accepted limitation: sandboxes on the same network can reach each other. Production will use
  per-sandbox VMs, so this only affects local development.
