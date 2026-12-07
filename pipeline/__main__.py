"""NetDevOps pipeline: validate -> render -> verify -> deploy -> drift.

  python -m pipeline plan   [--change changes/x.yml]   validate, render, Batfish checks
  python -m pipeline deploy [--change changes/x.yml]   plan, then push only if every check passed
  python -m pipeline drift                             compare routers with the source of truth
"""
import argparse
import subprocess
import sys
from pathlib import Path

from pipeline import deploy, model, render, verify


def plan(change):
    net = model.load(change=change)
    print("[1/3] validate source of truth")
    try:
        model.validate(net)
    except model.ValidationError as e:
        print("  FAIL\n  " + str(e).replace("\n", "\n  "))
        return net, False
    print("  ok")
    print("[2/3] render configs")
    out = render.render(net)
    print(f"  ok: {len(net['routers'])} router configs in {out}/configs")
    print("[3/3] Batfish pre-deploy checks")
    ok = True
    for name, passed, detail in verify.run_checks(net):
        print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"\n        {detail}" if detail and not passed else ""))
        ok &= passed
    return net, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["plan", "deploy", "drift"])
    ap.add_argument("--change")
    a = ap.parse_args()
    if a.stage == "drift":
        net = model.load()
        render.render(net)
        found = False
        for name in net["routers"]:
            d = deploy.drift(name, Path("build/configs") / f"{name}.conf")
            print(f"{name}: {'in sync' if not d else 'DRIFT'}")
            for l in d:
                print(f"    {l}")
            found |= bool(d)
        sys.exit(1 if found else 0)
    net, ok = plan(a.change)
    if not ok:
        print("\nBLOCKED: change rejected before deploy. Routers were not touched.")
        sys.exit(1)
    if a.stage == "deploy":
        print("deploy: frr-reload.py on every router")
        subprocess.run(["docker", "compose", "-p", deploy.PROJECT, "-f", "build/lab/docker-compose.yml",
                        "up", "-d"], check=True, capture_output=True)
        deploy.deploy_all(net)
        print("  ok")
    print("\nPASSED")


if __name__ == "__main__":
    main()
