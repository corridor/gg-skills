import subprocess

DEFAULT_NETWORK = "ggskills_sandbox"


def ensure_sandbox_network(name: str = DEFAULT_NETWORK) -> bool:
    """Create the sandbox network if missing. Returns True when it was created.

    The network is internal (no internet) and has no host IP on the bridge, so sandboxes cannot reach
    the host through a gateway address.
    """
    if subprocess.run(["docker", "network", "inspect", name], capture_output=True).returncode == 0:
        return False
    result = subprocess.run(
        ["docker", "network", "create", "--internal", "-o", "com.docker.network.bridge.inhibit_ipv4=true", name],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker network create failed: {result.stderr.strip()}")
    return True
