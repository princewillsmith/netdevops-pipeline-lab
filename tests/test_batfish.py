"""Stage 2 tests: Batfish pre-deploy checks. Needs the Batfish container on localhost."""
import socket

import pytest

from pipeline import model, render, verify


def batfish_up():
    try:
        socket.create_connection(("localhost", 9996), timeout=2).close()
        return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(not batfish_up(), reason="Batfish is not running on localhost:9996")


def checks(tmp_path, change=None):
    n = model.load(change=change)
    out = render.render(n, tmp_path / "build")
    return {name: ok for name, ok, _ in verify.run_checks(n, str(out / "batfish"))}


def test_current_network_passes_every_check(tmp_path):
    res = checks(tmp_path)
    assert all(res.values()), [k for k, v in res.items() if not v]


def test_good_change_adding_r4_passes(tmp_path):
    res = checks(tmp_path, "changes/good-add-r4.yml")
    assert all(res.values()), [k for k, v in res.items() if not v]
    assert "all 10 BGP sessions would establish" in res


def test_route_leak_is_caught(tmp_path):
    res = checks(tmp_path, "changes/bad-route-leak.yml")
    assert res["no prefixes outside the loopback policy"] is False
    assert res["loopback-to-loopback traffic is delivered (all pairs)"] is False


def test_unknown_syntax_fails_closed(tmp_path):
    # Batfish cannot model "neighbor shutdown" on FRR. The parse check must still block it.
    n = model.deep_merge(model.load(), {"routers": {"r2": {"shutdown": ["r1"]}}})
    out = render.render(n, tmp_path / "build")
    res = {name: ok for name, ok, _ in verify.run_checks(n, str(out / "batfish"))}
    assert res["configs parse cleanly"] is False
