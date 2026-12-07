"""Stage 3 tests: the deployed routers. Needs `python -m pipeline deploy` first."""
import json
import subprocess
import time

import pytest

from pipeline import deploy, model

NET = model.load()


def running():
    r = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True)
    return all(f"netdevops-{n}-1" in r.stdout for n in NET["routers"])


pytestmark = pytest.mark.skipif(not running(), reason="lab not deployed")


def vtysh_json(node, cmd):
    return json.loads(deploy.dexec(node, f"vtysh -c '{cmd} json' 2>/dev/null").stdout)


def wait(fn, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(1)
    return False


@pytest.mark.parametrize("node", list(NET["routers"]))
def test_all_bgp_sessions_established(node):
    def ok():
        peers = vtysh_json(node, "show bgp ipv4 unicast summary").get("peers", {})
        return len(peers) == 2 and all(p["state"] == "Established" for p in peers.values())
    assert wait(ok), f"{node}: not all eBGP sessions are Established"


@pytest.mark.parametrize("node", list(NET["routers"]))
def test_only_loopbacks_in_bgp(node):
    routes = vtysh_json(node, "show bgp ipv4 unicast")["routes"]
    assert set(routes) == {f"{r['loopback']}/32" for r in NET["routers"].values()}


def test_loopback_to_loopback_ping_all_pairs():
    for src, rs in NET["routers"].items():
        for dst, rd in NET["routers"].items():
            if src != dst:
                r = deploy.dexec(src, f"ping -c1 -W1 -I {rs['loopback']} {rd['loopback']}", check=False)
                assert r.returncode == 0, f"{src} cannot reach {dst}"


def test_no_drift_after_deploy():
    for name in NET["routers"]:
        assert deploy.drift(name, f"build/configs/{name}.conf") == [], f"{name} drifted"


def test_manual_change_is_detected_and_reverted():
    deploy.dexec("r2", "vtysh -c 'conf t' -c 'router bgp 65002' -c 'neighbor 10.1.23.3 shutdown'")
    try:
        d = deploy.drift("r2", "build/configs/r2.conf")
        assert any("neighbor 10.1.23.3 shutdown" in l for l in d), d
    finally:
        deploy.push("r2", "build/configs/r2.conf")
    assert deploy.drift("r2", "build/configs/r2.conf") == []
