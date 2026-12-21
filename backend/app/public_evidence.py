"""Only typed counts, known labels and numbered relationships may leave Arclyn."""
from collections import defaultdict
import json
import re

from .assistant.vectors import ALIASES, Concepts, cosine, words

ACTIONS = {
    "summary": "Summarize the project, main responsibilities and one coverage limit.",
    "architecture": "Explain module responsibilities and the observed dependency structure.",
    "code": "Explain the first symbol's likely role, complexity and interactions. Distinguish inference.",
    "impact": "Explain changes to the first symbol that could affect its callers. Suggest a test to review.",
    "quality": "Explain the reported static warnings, their possible effects and what to inspect.",
    "fix": "Suggest a small correction for the first reported warning and a test. Do not claim a fix.",
    "search": "Find related symbols",
}
RULES = {
    "CQ101": "high cyclomatic complexity", "CQ102": "high cognitive complexity",
    "CQ103": "long function", "CQ104": "many parameters", "CQ105": "deep nesting",
    "CQ201": "duplicate structure", "CQ202": "similar structure",
    "BUG001": "shared mutable default", "BUG002": "bare or BaseException handler",
    "BUG003": "broad silent exception handler", "BUG004": "duplicate dictionary key",
    "BUG006": "unreachable statement", "BUG007": "literal identity comparison",
    "BUG008": "possible unclosed file", "BUG009": "possibly unused import",
}
# Never interpolate arbitrary identifiers, query text, findings, literals or snippets.
VOCAB = frozenset("""
api route endpoint http request response client server auth user session login
validate validation order orders payment checkout customer item cart ship shipping
delivery price pricing subtotal fee cost discount coupon amount total save store storage
persist database record remove delete cancel submit event publish notification test tests
read write open file path parse parser serialize json data model config settings sample
main app core init setup build package version example sampleproject hello world
html markup text escape unescape safe string format render template tag encode decode
error exception handle handler raise retry check compare convert split join process
calculate sum add update create load search find sort filter match query cache index
graph node edge link dependency dependencies caller calls import imports class method
function module helper return output input async task queue worker service message
complexity quality bug warning fix security default mutable argument parameters
""".split()) | frozenset(ALIASES.values())
KINDS = {"Function", "Method", "Module", "Class", "Constructor", "Interface", "File"}
LANGUAGES = {"python", "javascript", "typescript", "java", "c", "cpp", "c++"}
EDGES = {"CALLS", "IMPORTS", "DEPENDS_ON", "INHERITS"}


def topics(text):
    tokens = words(text)
    return sorted(VOCAB.intersection(tokens + [ALIASES.get(w, w) for w in tokens]))[:8]


def project(report):
    """Discard exports and all free text except local display and lookup labels."""
    sections = report["sections"]
    graph, quality = sections["graph"], sections["quality"]
    metrics = sections["architecture"]["metrics"]
    counts = {k: metrics[k] for k in ("successful_files", "failed_files", "functions", "classes")
              if type(metrics.get(k)) is int}
    counts.update(nodes=len(graph["nodes"]), edges=len(graph["edges"]), findings=len(quality["findings"]))
    functions = {(f["file_path"], fn["start_line"]): fn for f in quality["file_metrics"]
                 for fn in f.get("functions", [])}
    nodes = {}
    files = defaultdict(list)
    for n in graph["nodes"]:
        if n["type"] not in KINDS or not n.get("path") or n["path"] == ".":
            continue
        path, line = n["path"], n.get("line")
        facts = {"kind": n["type"], "topics": topics(n["name"] + " " + path)}
        if n.get("language") in LANGUAGES:
            facts["language"] = n["language"]
        fn = functions.get((path, line), {})
        for field in ("cyclomatic_complexity", "parameter_count", "max_nesting_depth"):
            if type(fn.get(field)) is int:
                facts[field] = fn[field]
        nodes[n["id"]] = dict(path=path, line=line, name=n["name"], facts=facts, warnings=[])
        files[path].append(n["id"])
    for finding in quality["findings"]:
        path = finding["file_path"]
        candidates = files.get(path, [])
        if not candidates:
            continue
        symbol = finding.get("related_symbol")
        def match(key):
            row = nodes[key]
            return (bool(symbol and (row["name"] == symbol or row["name"].endswith("." + symbol))),
                    row["line"] == finding["start_line"], row["facts"]["kind"] == "Module")
        target = nodes[max(candidates, key=match)]
        rule = finding["rule_id"]
        target["warnings"].append([rule, finding["start_line"]])
    edges = [(e["source"], e["type"], e["target"]) for e in graph["edges"]
             if e["type"] in EDGES and e["source"] in nodes and e["target"] in nodes]
    return json.dumps([report["snapshot"], counts, nodes, edges], separators=(",", ":")).encode()


def retrieve(context, action, query):
    revision, counts, nodes, edges = json.loads(context)
    incident = defaultdict(list)
    for a, kind, b in edges:
        incident[a].append(b)
        incident[b].append(a)
    labels = {k: f"{v['name']} {v['path']}" for k, v in nodes.items()}
    vectors = Concepts().encode([query, *labels.values()])
    # Prefer an exact definition over a test file that repeats the name.
    identifiers = set(re.findall(r"[\w]+", query.casefold()))
    scores = {}
    for (key, label), vector in zip(labels.items(), vectors[1:]):
        name = nodes[key]["name"].casefold()
        exact = name.rsplit(".", 1)[-1] in identifiers or name == query.casefold()
        scores[key] = (cosine(vectors[0], vector) + 2 * exact
                       + int(bool(query) and query.casefold() in label.casefold()))
    warnings = action in ("quality", "fix")
    ranked = sorted((k for k in nodes if not warnings or nodes[k]["warnings"]),
                    key=lambda k: (scores[k], warnings and any(rule in RULES for rule, _ in nodes[k]["warnings"]),
                                   len(incident[k]), bool(nodes[k]["line"])), reverse=True)
    if not ranked or (query and not scores[ranked[0]] and action != "search"):
        return None
    if action in ("code", "impact"):
        root = ranked[0]
        callers = [a for a, _, b in edges if b == root]
        ranked = list(dict.fromkeys([root, *callers, *incident[root]]))
    selected = ranked[:10 if action == "search" else 4]
    numbers = {k: i for i, k in enumerate(selected, 1)}
    refs, rows = [], []
    for k in selected:
        n = nodes[k]
        facts = dict(n["facts"])
        if n["warnings"]:
            facts["flags"] = [RULES.get(rule, "other static warning") for rule, _ in n["warnings"][:2]]
        facts["incoming"] = sum(b == k for _, _, b in edges)
        facts["outgoing"] = sum(a == k for a, _, _ in edges)
        rows.append(facts)
        refs.append(dict(path=n["path"], line=n["line"], symbol=n["name"], warnings=n["warnings"][:2]))
    links = list(dict.fromkeys((numbers[a], kind, numbers[b]) for a, kind, b in edges
                               if a in numbers and b in numbers))[:10]
    return revision, refs, {"counts": counts, "symbols": rows, "links": links, "focus": topics(query)}
