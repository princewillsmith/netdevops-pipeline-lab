"""Render FRR configs, the Batfish snapshot and the Docker topology from the model."""
import shutil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from pipeline.model import addressing

ENV = Environment(loader=FileSystemLoader("templates"), undefined=StrictUndefined,
                  trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)


def render(net, out="build"):
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    (out / "configs").mkdir(parents=True)
    (out / "batfish" / "configs").mkdir(parents=True)
    addr = addressing(net)
    for name, r in net["routers"].items():
        frr = ENV.get_template("frr.conf.j2").render(
            name=name, r=r, links=addr[name], peers=net["routers"], policy=net["policy"])
        (out / "configs" / f"{name}.conf").write_text(frr)
        bf = ENV.get_template("batfish.cfg.j2").render(name=name, r=r, links=addr[name], frr=frr)
        (out / "batfish" / "configs" / f"{name}.cfg").write_text(bf)
    nets, compose_addr = [], {r: [] for r in net["routers"]}
    for link in net["links"]:
        nname = f"{link['a']}{link['b']}"
        nets.append({"name": nname, "subnet": link["subnet"]})
    for name, ifs in addr.items():
        for l in ifs:
            pair = sorted([name, l["peer"]], key=lambda x: [k for k in net["routers"]].index(x))
            nname = next(n["name"] for n in nets if n["name"] in (pair[0] + pair[1], pair[1] + pair[0]))
            compose_addr[name].append({"net": nname, "ip": l["ip"]})
    (out / "lab").mkdir()
    (out / "lab" / "docker-compose.yml").write_text(
        ENV.get_template("docker-compose.yml.j2").render(addr=compose_addr, nets=nets))
    return out
