"""Stage 1 tests: the source of truth and the templates. No Docker, no Batfish."""
import pytest
import yaml

from pipeline import model, render


def net(change=None):
    return model.load(change=change)


def test_source_of_truth_is_valid():
    assert model.validate(net())


@pytest.mark.parametrize("change,message", [
    ({"routers": {"r3": {"loopback": "10.255.0.1"}}}, "already used by r1"),
    ({"routers": {"r3": {"loopback": "192.168.1.1"}}}, "outside 10.255.0.0/24"),
    ({"routers": {"r2": {"asn": 65001}}}, "ASN 65001 already used"),
    ({"routers": {"r2": {"asn": 3356}}}, "not a private 2-byte ASN"),
    ({"links": [{"a": "r1", "b": "r9", "subnet": "10.1.19.0/29"}]}, "unknown router r9"),
    ({"links": [{"a": "r1", "b": "r2", "subnet": "10.1.12.0/29"},
                {"a": "r2", "b": "r3", "subnet": "10.1.12.0/28"}]}, "overlaps"),
    ({"links": [{"a": "r1", "b": "r2", "subnet": "10.1.12.0/30"},
                {"a": "r2", "b": "r3", "subnet": "10.1.23.0/29"},
                {"a": "r1", "b": "r3", "subnet": "10.1.13.0/29"}]}, "needs /29"),
    ({"routers": {"r2": {"shutdown": ["r1", "r3"]}}}, "r2: this change shuts down every BGP session"),
])
def test_bad_changes_are_rejected(change, message):
    with pytest.raises(model.ValidationError, match=message):
        model.validate(model.deep_merge(net(), change))


def test_one_shutdown_is_allowed():
    assert model.validate(model.deep_merge(net(), {"routers": {"r2": {"shutdown": ["r1"]}}}))


def test_render_builds_every_artifact(tmp_path):
    out = render.render(net(), tmp_path / "build")
    for r in ("r1", "r2", "r3"):
        conf = (out / "configs" / f"{r}.conf").read_text()
        assert conf.count("remote-as") == 2, f"{r} should have 2 eBGP neighbours"
        assert "route-map EBGP-IN in" in conf and "route-map EBGP-OUT out" in conf
        assert (out / "batfish" / "configs" / f"{r}.cfg").exists()
    compose = (out / "lab" / "docker-compose.yml").read_text()
    assert "10.1.12.2" in compose and "10.1.23.3" in compose


def test_peer_asn_comes_from_the_model(tmp_path):
    # If r3 changes ASN, both of its neighbours must follow without anyone editing them.
    out = render.render(model.deep_merge(net(), {"routers": {"r3": {"asn": 65033}}}), tmp_path / "b")
    assert "remote-as 65033" in (out / "configs" / "r1.conf").read_text()
    assert "remote-as 65033" in (out / "configs" / "r2.conf").read_text()
