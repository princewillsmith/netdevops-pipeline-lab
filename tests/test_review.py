"""Stage 1 tests for the pull request review report (no Batfish needed)."""
import yaml

from pipeline import model, review


def write(tmp_path, name, net):
    p = tmp_path / name
    p.write_text(yaml.safe_dump(net, sort_keys=False))
    return str(p)


def report(tmp_path, change=None, net=None):
    head = net if net is not None else model.load(change=change)
    return review.build_report("network.yml", write(tmp_path, "head.yml", head), tmp_path / "w", run_batfish=False)


def test_no_change_means_no_config_impact(tmp_path):
    text, ok = report(tmp_path, net=model.load())
    assert ok and "0 router(s) change: none" in text


def test_route_leak_shows_in_the_config_diff(tmp_path):
    text, _ = report(tmp_path, "changes/bad-route-leak.yml")
    assert "3 router(s) change: r1, r2, r3" in text
    assert "+ip prefix-list LOOPBACKS seq 10 permit 0.0.0.0/0 ge 0 le 0" in text
    assert "+ip route 0.0.0.0/0 Null0" in text


def test_new_router_is_labelled(tmp_path):
    text, _ = report(tmp_path, "changes/good-add-r4.yml")
    assert "r4 (new)" in text


def test_invalid_source_of_truth_blocks_the_merge(tmp_path):
    text, ok = report(tmp_path, "changes/bad-duplicate-loopback.yml")
    assert ok is False
    assert "BLOCKED" in text


def test_report_has_marker_and_checklist(tmp_path):
    text, _ = report(tmp_path, net=model.load())
    assert text.startswith(review.MARKER)
    assert "Reviewer checklist" in text
