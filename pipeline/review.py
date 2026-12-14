"""Pull request review report: what this change does to every router, and is it safe.

    python -m pipeline.review --base base_network.yml --head network.yml --out review.md

Renders the configs for the base branch and for the pull request, diffs them
router by router, validates the new source of truth and runs the Batfish checks.
The markdown report is posted on the pull request so the reviewer reads the
real config impact, not just the YAML edit. Exit code 1 blocks the merge.
"""
from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

from pipeline import model, render

MARKER = "<!-- netdevops-review -->"

CHECKLIST = """### Reviewer checklist
- [ ] Every changed line in the config diff is expected for this change
- [ ] Peer ASNs and neighbor IPs match the intended design
- [ ] Prefix policy still allows only loopbacks (no default route, no leaks)
- [ ] Blast radius: which routers change, and is a maintenance window needed?
- [ ] Rollback is a revert of this PR (the pipeline re-renders and re-deploys)
"""


def render_configs(net: dict, out: Path) -> dict[str, list[str]]:
    path = render.render(net, out)
    return {p.stem: p.read_text().splitlines() for p in sorted((Path(path) / "configs").glob("*.conf"))}


def config_diff(base: dict[str, list[str]], head: dict[str, list[str]]) -> tuple[list[str], str]:
    changed, chunks = [], []
    for name in sorted(set(base) | set(head)):
        a, b = base.get(name, []), head.get(name, [])
        if a == b:
            continue
        changed.append(name if name in base and name in head else f"{name} ({'new' if name in head else 'removed'})")
        diff = difflib.unified_diff(a, b, f"{name} (main)", f"{name} (this PR)", lineterm="", n=1)
        chunks.append("\n".join(diff))
    return changed, "\n".join(chunks)


def batfish(net: dict, out: Path) -> list[tuple[str, bool, str]]:
    from pipeline import verify   # imported here so the report still works without pybatfish installed
    return verify.run_checks(net, str(out / "batfish"))


def build_report(base_path: str, head_path: str, workdir: Path, run_batfish: bool = True) -> tuple[str, bool]:
    base_net, head_net = model.load(base_path), model.load(head_path)
    lines = [MARKER, "## Network change review", ""]
    ok = True

    try:
        model.validate(head_net)
        lines.append("**1. Source of truth:** valid")
    except model.ValidationError as e:
        ok = False
        lines += ["**1. Source of truth:** :x: invalid", "", "```", str(e), "```"]

    base_cfg = render_configs(base_net, workdir / "base")
    head_cfg = render_configs(head_net, workdir / "head")
    changed, diff = config_diff(base_cfg, head_cfg)
    added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))
    lines += ["", f"**2. Config impact:** {len(changed)} router(s) change: {', '.join(changed) or 'none'} "
                  f"(+{added} / -{removed} lines)"]
    if diff:
        lines += ["", "<details><summary>Rendered config diff</summary>", "", "```diff", diff, "```", "", "</details>"]

    if run_batfish and ok:
        lines += ["", "**3. Batfish pre-deploy checks**", "", "| Check | Result |", "|---|---|"]
        for name, passed, detail in batfish(head_net, workdir / "head"):
            ok &= passed
            lines.append(f"| {name} | {'PASS' if passed else 'FAIL: ' + detail.replace('|', '/')[:300]} |")
    elif not run_batfish:
        lines += ["", "**3. Batfish pre-deploy checks:** skipped"]

    lines += ["", f"### Verdict: {'ready for review' if ok else ':no_entry: BLOCKED, do not merge'}", "", CHECKLIST]
    return "\n".join(lines), ok


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", default="network.yml")
    ap.add_argument("--out", default="review.md")
    ap.add_argument("--workdir", default="build/review")
    ap.add_argument("--no-batfish", action="store_true")
    a = ap.parse_args()
    report, ok = build_report(a.base, a.head, Path(a.workdir), run_batfish=not a.no_batfish)
    Path(a.out).write_text(report)
    print(report)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
