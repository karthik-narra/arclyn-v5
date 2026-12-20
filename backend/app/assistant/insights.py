"""Read-only snapshot graph projections and content-aware comparisons."""
from collections import Counter, defaultdict
import networkx as nx
from fastapi import HTTPException
from ..repository import _is_test_file
from .explore import RELATIONS,test_plan


def summary(index):
    if "summary" not in index:
        raise HTTPException(409,"Legacy snapshot. Rebuild to access full reports.")
    return index["summary"]


def graph(index,root=None,target=None,depth=3,kinds=None):
    nodes={n["id"]:n for n in index["nodes"]}
    net=nx.DiGraph()
    net.add_nodes_from(nodes)
    selected=set(kinds or RELATIONS)
    edges=[e for e in index["edges"] if e["type"] in selected]
    net.add_edges_from((e["source"],e["target"]) for e in edges)
    central=nx.degree_centrality(net)
    result=dict(snapshot=index["snapshot"],relationships=sorted(selected),
        components=sorted((sorted(group) for group in nx.weakly_connected_components(net)),key=len,reverse=True),
        isolated=sorted(nx.isolates(net)), cycles=[sorted(c) for c in nx.strongly_connected_components(net)
            if len(c)>1 or net.has_edge(next(iter(c)),next(iter(c)))],
        metrics=[dict(id=i,fan_in=net.in_degree(i),fan_out=net.out_degree(i),
                      centrality=central[i]) for i in nodes],
        limitations="Static edges only. Isolated in this projection does not imply unused. Test paths do not prove coverage.")
    if root:
        if root not in net or (target and target not in net):
            raise HTTPException(404,"Unknown graph node.")
        upstream=nx.single_source_shortest_path_length(net.reverse(copy=False),root,cutoff=depth)
        upstream.pop(root)
        paths=nx.single_source_shortest_path(net,root,cutoff=depth) if target else {}
        result.update(root=root,depth=depth,impact=upstream,blast_radius=len(upstream),
                      affected_files=sorted({nodes[i]["path"] for i in upstream if nodes[i].get("path")}),
                      related_tests=sorted({nodes[i]["path"] for i in upstream if nodes[i].get("path") and _is_test_file(nodes[i]["path"])}),
                      incoming=[e for e in edges if e["target"]==root],
                      outgoing=[e for e in edges if e["source"]==root],
                      path=paths.get(target) if target else None)
    return result


def delta(a,b):
    return dict(added=sorted(b.keys()-a.keys()),removed=sorted(a.keys()-b.keys()),
                modified={k:[a[k],b[k]] for k in sorted(a.keys()&b.keys()) if a[k]!=b[k]})


def _uncertain(report, other):
    skipped = {f["path"].rstrip("/") for f in report["quality"]["skipped_files"]}
    paths = {f["path"] for f in report["files"]}
    uncertain = {f["path"] for f in report["files"] if f["status"] != "success" or not f.get("hash")}
    for path in other - paths:
        if report["quality"].get("skipped_files_truncated") or any(
                path == prefix or path.startswith(prefix + "/") for prefix in skipped):
            uncertain.add(path)
    return uncertain


def _describe(index, unknown):
    report = summary(index)
    names = {n["id"]: (n.get("path") or "", n["type"], n["name"]) for n in index["nodes"]
             if n.get("path") not in unknown}
    refs = defaultdict(list)
    edges = Counter()
    for edge in index["edges"]:
        source, target = names.get(edge["source"]), names.get(edge["target"])
        if not source or not target:
            continue
        if target[1] == "Unresolved symbol":
            refs[target[0], target[2], source[2], edge["type"]].append(edge.get("line"))
        else:
            edges[(*source, edge["type"], *target)] += 1
    for ref in report.get("references", []):
        if ref["path"] not in unknown:
            owner = names.get(ref["source"], ("", "", ""))[2]
            refs[ref["path"], ref["name"], owner, ref["type"]].append(ref.get("line"))
    symbols = Counter(n for n in names.values() if n[1] != "Unresolved symbol")
    findings = Counter((f["file_path"], f["rule_id"], f["start_line"], f["severity"])
                       for f in report["quality"]["findings"] if f["file_path"] not in unknown)
    return symbols, edges, findings, refs


def _counts(before, after):
    return dict(added=sorted((after-before).elements()), removed=sorted((before-after).elements()))


def _reference_changes(before, after):
    # Preserve all locations, including multiple references on the same source line.
    def group(key, mapping):
        path, name, caller, kind = key
        return dict(path=path, name=name, caller=caller, kind=kind,
                    lines=sorted(mapping[key], key=lambda n: n or 0))
    return dict(added=[group(k, after) for k in sorted(after.keys()-before.keys())],
                removed=[group(k, before) for k in sorted(before.keys()-after.keys())],
                modified=[dict(group(k, after), previous_lines=group(k, before)["lines"])
                          for k in sorted(before.keys() & after.keys()) if Counter(before[k]) != Counter(after[k])])


def compare(previous, current):
    a, b = summary(previous), summary(current)
    fa, fb = ({f["path"]: f.get("hash") for f in r["files"]} for r in (a, b))
    unknown = _uncertain(a, fb.keys()) | _uncertain(b, fa.keys())
    changes = {kind: sorted(set(rows)-unknown) for kind, rows in delta(fa, fb).items()}
    changes["unknown"] = sorted(unknown)
    sa, ea, qa, ua = _describe(previous, unknown)
    sb, eb, qb, ub = _describe(current, unknown)
    ma, mb = ({f["file_path"]: f.get("maintainability_index") for f in r["quality"]["file_metrics"]
               if f["file_path"] not in unknown} for r in (a, b))
    ra, rb = ({f["path"]: f["score"] for f in r["ml"].get("rows", [])} for r in (a, b))
    shared = (ra.keys() & rb.keys()) - unknown
    comparable = shared and a["ml"].get("version") and a["ml"]["version"] == b["ml"].get("version")
    return dict(previous=previous["snapshot"], snapshot=current["snapshot"], files=changes,
                symbols=_counts(sa, sb), relationships=_counts(ea, eb), findings=_counts(qa, qb),
                unresolved=_reference_changes(ua, ub), languages=delta(a["languages"], b["languages"]),
                complexity=delta(a["quality"]["complexity"], b["quality"]["complexity"]),
                maintainability=delta(ma, mb),
                quality=delta(a["quality"]["metrics"]["findings_by_severity"], b["quality"]["metrics"]["findings_by_severity"]),
                risk={k: [ra[k], rb[k]] for k in sorted(shared) if ra[k] != rb[k]} if comparable else None,
                limitations="Static comparison. Unknown paths lack comparable coverage. Renames and moved findings can appear as additions and removals. Scores require a matching model.",
                truncated=any(i["truncated"] or summary(i)["quality"]["metrics"].get("findings_truncated")
                              for i in (previous, current)))


def suggestions(index):
    rows=[]
    for p in index["parts"]:
        if p["kind"] not in ("Function","Method") or p.get("definition")!=p["start"]:
            continue
        if p["language"]=="python":
            try:
                suggestion=test_plan(p,1)
            except (RecursionError,ValueError):
                suggestion=None
        else:
            suggestion=f"Review {p['symbol']} in {p['path']}. Specify expected output and an invalid-input case from the source contract."
        if suggestion:
            rows.append(dict(part=p["id"],path=p["path"],line=p["start"],symbol=p["symbol"],
                             suggestion=suggestion.replace(" [1]",""),executed=False))
        if len(rows)>=200:
            break
    return rows
