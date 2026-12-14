# NetDevOps Pipeline Lab: Batfish Pre-Deploy Checks for FRR

[![netdevops-pipeline](https://github.com/princewillsmith/netdevops-pipeline-lab/actions/workflows/pipeline.yml/badge.svg)](https://github.com/princewillsmith/netdevops-pipeline-lab/actions/workflows/pipeline.yml)

Network changes handled like code. One YAML file describes the network. A pipeline renders the router configs, checks them in Batfish before anything is deployed, pushes them with `frr-reload.py`, tests the live routers, and flags any router whose config has drifted from the source of truth.

A bad change is stopped before it reaches a router. That is the whole point.

## Topology

```
        r1  AS 65001  10.255.0.1
       /  \
      /    \         eBGP on every link (RFC 7938 style)
     r2----r3        only /32 loopbacks allowed in or out
 AS 65002  AS 65003
10.255.0.2 10.255.0.3
```

## Pipeline

| Stage | What runs | Catches |
|---|---|---|
| 1. Validate | `pipeline/model.py` | Duplicate loopbacks or ASNs, public ASNs, overlapping subnets, unknown routers, a change that would isolate a router |
| 2. Render | Jinja2 templates | Every config comes from `network.yml`, including the Docker topology. Nobody types a neighbour ASN by hand |
| 3. Verify | Batfish (pybatfish) | Parse errors, undefined route-maps or prefix-lists, BGP peers that do not match, sessions that would not come up, missing or leaked routes, and a traceroute between every pair of loopbacks |
| 4. Deploy | `frr-reload.py --reload` | Applies only the difference, the way NVIDIA Cumulus Linux reloads FRR |
| 5. Live tests | pytest | BGP Established, only loopbacks in the table, ping between every pair of loopbacks |
| 6. Drift | `frr-reload.py --test` | Any line on a router that is not in the source of truth |

## Run it

Needs Docker and Python 3.

```sh
make setup                                  # venv + Batfish on localhost:9996
make plan                                   # validate, render, Batfish checks
make plan CHANGE=changes/bad-route-leak.yml # try a bad change: it gets blocked
make deploy                                 # plan, then push only if every check passed
make test                                   # 30 tests across all stages
make drift                                  # are the routers still what the YAML says?
make down
```

## The change files

| File | What it does | Result |
|---|---|---|
| `changes/good-add-r4.yml` | Adds r4, dual-homed to r2 and r3 | Passes. Batfish expects 10 sessions and all 10 come up |
| `changes/bad-route-leak.yml` | Originates a default route on r2 and opens the policy to let it through | Blocked at stage 3 |
| `changes/bad-isolate-r2.yml` | Maintenance that shuts down both of r2's sessions | Blocked at stage 1 |
| `changes/bad-duplicate-loopback.yml` | Gives r3 the loopback of r1 | Blocked at stage 1 |

Real output for the route leak:

```
[1/3] validate source of truth
  ok
[2/3] render configs
  ok: 3 router configs in build/configs
[3/3] Batfish pre-deploy checks
  PASS  configs parse cleanly
  PASS  no undefined references (route-maps, prefix-lists)
  PASS  every BGP neighbour has a matching peer (ASN, IP)
  PASS  all 6 BGP sessions would establish
  FAIL  every loopback reaches every router via BGP
        r1 lacks 10.255.0.2/32; r1 lacks 10.255.0.3/32; r2 lacks 10.255.0.1/32; r2 lacks 10.255.0.3/32; r3 lacks 10.255.0.1/32; r3 lacks 10.255.0.2/32
  FAIL  no prefixes outside the loopback policy
        r1 has unexpected 0.0.0.0/0; r3 has unexpected 0.0.0.0/0
  FAIL  loopback-to-loopback traffic is delivered (all pairs)
        r1->r3: ['NULL_ROUTED']; r2->r1: ['NULL_ROUTED']; r2->r3: ['NULL_ROUTED']; r3->r1: ['NULL_ROUTED']

BLOCKED: change rejected before deploy. Routers were not touched.
```

The policy edit that was meant to let one default route through (`0.0.0.0/0 ge 0 le 0`) also filters every loopback. Batfish shows both problems, and where the traffic would die, before any router is touched.

## Code review gate

No change reaches `main` without a pull request and a passing review.

| Piece | What it does |
|---|---|
| `pipeline/review.py` | Renders the configs for `main` and for the PR, diffs them router by router, validates the source of truth and runs Batfish |
| `.github/workflows/pr-review.yml` | Runs on every PR and posts the report as one PR comment (updated on each push). A failed check fails the job |
| Branch protection on `main` | Pull request required, `review` and `pipeline` checks must pass, applies to admins too |
| `.github/CODEOWNERS` | `network.yml`, the templates and the pipeline need the network owner's review |
| `.github/pull_request_template.md` | What changes, risk, rollback, and a checklist for the author |

The reviewer reads the rendered config impact, not just the YAML edit. A
one-line policy change in `network.yml` shows up as three routers opening
their prefix-lists to `0.0.0.0/0`, and Batfish marks it BLOCKED.

## Tests

30 tests: the original 25, plus 5 for the pull request review report.

| File | Stage | Tests |
|---|---|---|
| `tests/test_model.py` | validate and render | 12: the network is valid, 8 kinds of bad change are rejected with the right message, one shutdown is allowed, every artifact renders, peer ASNs follow the model |
| `tests/test_batfish.py` | Batfish | 4: current network passes, adding r4 passes, the route leak is caught, unknown syntax fails closed |
| `tests/test_live.py` | live routers | 9: BGP Established on each router, only loopbacks in BGP, ping all pairs, no drift, a manual change is detected and reverted |

## Troubleshooting log

**1. Batfish marked every config PARTIALLY_UNRECOGNIZED.** `parseWarning` showed one line: `exit`. FRR 10 writes `exit` to close blocks, but Batfish's FRR grammar does not know it. FRR accepts the classic `!` separators, so the template uses those.

**2. Batfish does not understand `neighbor X shutdown` on FRR.** It skipped the line and modelled the session as up, so the BGP checks passed on a change that isolates a router. The change was still blocked, because the parse check fails on any line Batfish cannot read. Lesson: a validator has gaps, so keep the parse check strict and put the missing rule somewhere you control. Stage 1 now has an intent rule: no change may take down every session of a router.

**3. The drift check reported drift on a router that matched.** `frr-reload.py --test` listed `frr version`, `service integrated-vtysh-config` and `ipv6 forwarding`. The first two came from the template and FRR does not keep them in the running config, so they were removed from the template (Batfish still gets `frr version` in its own copy). The third is an FRR platform default, so the drift check ignores it and says why in the code.

## Limits

- The routers are FRR in Docker, not vendor hardware. The workflow (source of truth, pre-deploy model, diff-based deploy, drift) is the same one used with Arista, Cisco or Cumulus.
- No streaming telemetry (gNMI). The laptop has 8 GB of RAM, and a vendor NOS image that speaks gNMI needs more than Docker has here.

## Files

```
network.yml                 source of truth
changes/                    one good and three bad change files
templates/                  FRR config, Batfish snapshot and Docker Compose templates
pipeline/model.py           load, merge a change, validate
pipeline/render.py          render everything into build/
pipeline/verify.py          the Batfish checks
pipeline/deploy.py          frr-reload.py push and drift check
pipeline/__main__.py        CLI: plan, deploy, drift
tests/                      pytest, one file per stage
lab/                        FRR daemons file and container start script
.github/workflows/pipeline.yml   CI: every stage on every push
docs/LAB_REPORT.pdf         full lab report
```
