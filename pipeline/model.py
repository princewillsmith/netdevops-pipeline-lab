"""Load network.yml, apply an optional change file, and validate the result."""
import copy
import ipaddress
from pathlib import Path

import yaml


class ValidationError(Exception):
    pass


def deep_merge(base, change):
    out = copy.deepcopy(base)
    for k, v in (change or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load(path="network.yml", change=None):
    data = yaml.safe_load(Path(path).read_text())
    if change:
        data = deep_merge(data, yaml.safe_load(Path(change).read_text()))
    return data


def validate(net):
    """Fast checks that need no simulator. Raises ValidationError with every problem found."""
    errors = []
    routers = net.get("routers", {})
    pool = ipaddress.ip_network(net["loopback_pool"])
    seen_asn, seen_lo = {}, {}
    for name, r in routers.items():
        asn, lo = r.get("asn"), r.get("loopback")
        if not isinstance(asn, int) or not 64512 <= asn <= 65534:
            errors.append(f"{name}: ASN {asn} is not a private 2-byte ASN (64512-65534)")
        if asn in seen_asn:
            errors.append(f"{name}: ASN {asn} already used by {seen_asn[asn]}")
        seen_asn[asn] = name
        try:
            ip = ipaddress.ip_address(lo)
            if ip not in pool:
                errors.append(f"{name}: loopback {lo} is outside {pool}")
            if lo in seen_lo:
                errors.append(f"{name}: loopback {lo} already used by {seen_lo[lo]}")
            seen_lo[lo] = name
        except ValueError:
            errors.append(f"{name}: loopback {lo!r} is not an IP address")
    subnets = []
    for link in net.get("links", []):
        for end in ("a", "b"):
            if link[end] not in routers:
                errors.append(f"link {link}: unknown router {link[end]}")
        if link["a"] == link["b"]:
            errors.append(f"link {link}: a router cannot link to itself")
        try:
            sn = ipaddress.ip_network(link["subnet"])
            if sn.prefixlen > 29:
                errors.append(f"link {link['subnet']}: needs /29 or larger (Docker uses .1)")
            for other in subnets:
                if sn.overlaps(other):
                    errors.append(f"link {sn} overlaps {other}")
            subnets.append(sn)
        except ValueError:
            errors.append(f"link {link}: bad subnet")
    # Intent: a change may take sessions down, but never all of a router's sessions.
    # (Batfish's FRR parser does not model "neighbor shutdown", so this rule lives here.)
    for name, r in routers.items():
        live = 0
        for link in net.get("links", []):
            if name not in (link["a"], link["b"]):
                continue
            peer = link["b"] if link["a"] == name else link["a"]
            if peer not in r.get("shutdown", []) and name not in routers.get(peer, {}).get("shutdown", []):
                live += 1
        if live == 0:
            errors.append(f"{name}: this change shuts down every BGP session, the router would be isolated")
    if errors:
        raise ValidationError("\n".join(errors))
    return True


def addressing(net):
    """Per-router list of (peer, local_ip, peer_ip, prefixlen, subnet). .2 = side a, .3 = side b."""
    out = {r: [] for r in net["routers"]}
    for link in net["links"]:
        sn = ipaddress.ip_network(link["subnet"])
        ip_a, ip_b = str(sn.network_address + 2), str(sn.network_address + 3)
        out[link["a"]].append({"peer": link["b"], "ip": ip_a, "peer_ip": ip_b,
                               "plen": sn.prefixlen, "subnet": str(sn)})
        out[link["b"]].append({"peer": link["a"], "ip": ip_b, "peer_ip": ip_a,
                               "plen": sn.prefixlen, "subnet": str(sn)})
    return out
