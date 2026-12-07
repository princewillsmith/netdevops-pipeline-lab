"""Pre-deploy checks with Batfish: catch the mistake before it reaches a router."""
import logging
import time

logging.getLogger("pybatfish").setLevel(logging.ERROR)


def session(host="localhost", tries=30):
    from pybatfish.client.session import Session
    for i in range(tries):
        try:
            bf = Session(host=host)
            bf.set_network("netdevops-lab")
            return bf
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2)


def run_checks(net, snapshot_dir="build/batfish", host="localhost"):
    """Return a list of (check, passed, detail). Every check runs, so one report shows all problems."""
    bf = session(host)
    bf.init_snapshot(snapshot_dir, name="candidate", overwrite=True)
    q = bf.q
    results = []

    parse = q.fileParseStatus().answer().frame()
    bad = parse[parse["Status"] != "PASSED"]
    results.append(("configs parse cleanly", bad.empty,
                    "" if bad.empty else bad[["File_Name", "Status"]].to_string(index=False)))

    refs = q.undefinedReferences().answer().frame()
    results.append(("no undefined references (route-maps, prefix-lists)", refs.empty,
                    "" if refs.empty else refs[["File_Name", "Struct_Type", "Ref_Name"]].to_string(index=False)))

    comp = q.bgpSessionCompatibility().answer().frame()
    bad = comp[comp["Configured_Status"] != "UNIQUE_MATCH"]
    results.append(("every BGP neighbour has a matching peer (ASN, IP)", bad.empty,
                    "" if bad.empty else bad[["Node", "Remote_IP", "Configured_Status"]].to_string(index=False)))

    expected = 2 * len(net["links"])
    status = q.bgpSessionStatus().answer().frame()
    up = int((status["Established_Status"] == "ESTABLISHED").sum())
    results.append((f"all {expected} BGP sessions would establish", up == expected,
                    f"{up} of {expected} established"))

    # Every router must learn every other router's loopback, and nothing else.
    routes = q.routes(protocols="bgp").answer().frame()
    missing, extra = [], []
    for name in net["routers"]:
        have = set(routes[routes["Node"] == name]["Network"])
        want = {f"{r['loopback']}/32" for n, r in net["routers"].items() if n != name}
        missing += [f"{name} lacks {p}" for p in sorted(want - have)]
        extra += [f"{name} has unexpected {p}" for p in sorted(have - want)]
    results.append(("every loopback reaches every router via BGP", not missing, "; ".join(missing)))
    results.append(("no prefixes outside the loopback policy", not extra, "; ".join(extra)))

    # Data plane: loopback to loopback, all pairs
    failed = []
    for src, rs in net["routers"].items():
        for dst, rd in net["routers"].items():
            if src == dst:
                continue
            ans = q.traceroute(startLocation=f"{src}", headers={"srcIps": rs["loopback"],
                               "dstIps": rd["loopback"]}).answer().frame()
            dispo = {t.disposition for t in ans.iloc[0]["Traces"]}
            if dispo != {"ACCEPTED"}:
                failed.append(f"{src}->{dst}: {sorted(dispo)}")
    results.append(("loopback-to-loopback traffic is delivered (all pairs)", not failed, "; ".join(failed)))
    return results
