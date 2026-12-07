"""Push rendered configs to the routers with frr-reload.py and check for drift."""
import subprocess
from pathlib import Path

PROJECT = "netdevops"
# Lines FRR writes on its own (platform defaults). They are not part of our intent.
IGNORE = {"ipv6 forwarding"}
RELOAD = "python3 /usr/lib/frr/frr-reload.py"


def dexec(node, cmd, check=True):
    r = subprocess.run(["docker", "exec", f"{PROJECT}-{node}-1", "sh", "-c", cmd],
                       capture_output=True, text=True, timeout=120)
    if check and r.returncode != 0:
        raise RuntimeError(f"{node}: {cmd}\n{r.stdout}{r.stderr}")
    return r


def push(node, conf_path):
    subprocess.run(["docker", "cp", str(conf_path), f"{PROJECT}-{node}-1:/tmp/candidate.conf"],
                   check=True, capture_output=True)
    dexec(node, f"{RELOAD} --reload /tmp/candidate.conf && cp /tmp/candidate.conf /etc/frr/frr.conf")


def drift(node, conf_path):
    """Lines frr-reload would change to make the router match the source of truth. Empty = no drift."""
    subprocess.run(["docker", "cp", str(conf_path), f"{PROJECT}-{node}-1:/tmp/intended.conf"],
                   check=True, capture_output=True)
    out = dexec(node, f"{RELOAD} --test /tmp/intended.conf 2>/dev/null").stdout
    # frr-reload prints "Lines To Delete" / "Lines To Add" sections; keep only real lines
    body, keep = [], False
    for l in out.splitlines():
        if l.startswith("Lines To Delete") or l.startswith("Lines To Add"):
            keep = True
            body.append(l)
            continue
        if keep and l.strip() and not l.startswith("="):
            body.append(l)
    return [l for l in body if not l.startswith("Lines To") and l.strip() not in IGNORE]


def deploy_all(net, build="build"):
    for name in net["routers"]:
        push(name, Path(build) / "configs" / f"{name}.conf")
