"""Hybrid, directed evidence retrieval. No executable actions or arbitrary file reads."""
from collections import Counter, defaultdict
import math
import re

from .vectors import PROVIDERS, words, ALIASES, cosine
from .explore import architecture, paths as graph_paths, test_plan


def evidence(index, part):
    result = {k: v for k, v in part.items() if k != "vector"}
    node = part["node"]
    result["relationships"] = [e for e in index["edges"] if node in (e["source"], e["target"])][:20]
    return result


def lexical(parts, terms):
    docs = [Counter(words(f"{p['path']} {p['symbol']} {p['symbol']} {p['text']}")) for p in parts]
    freq = Counter(w for d in docs for w in d)
    avg = sum(sum(d.values()) for d in docs)/max(1, len(docs)) or 1
    scores = {}
    for i, doc in enumerate(docs):
        k = 1.2*(.25 + .75*sum(doc.values())/avg)
        scores[i] = sum(math.log((len(docs)+1)/(freq[w]+.5))*doc[w]*2.2/(doc[w]+k)
                        for w in set(terms) if w in doc)
    return scores


def ranked(scores):
    return sorted((i for i, value in scores.items() if value > 0), key=lambda i: (-scores[i], i))


def static_answer(index, question, result):
    """Direction and findings come from the analyzers, never a generated guess."""
    if result["status"] != "found":
        return None
    q = question.casefold()
    hits = result["evidence"]
    if re.search(r"\b(architecture|overview|project structure)\b",q):
        return architecture(index,hits)
    if re.search(r"\b(tests?|edge cases)\b",q) and re.search(r"\b(suggest|write|generate|design)\b",q):
        for i,p in enumerate(hits,1):
            if p["kind"] in {"Function","Method"} and p["symbol"].split(".")[-1].casefold() in q:
                return test_plan(p,i)
    if re.search(r"\b(quality|issues?|findings?|complexity|warnings?)\b", q):
        lines = {}
        for rank, p in enumerate(hits, 1):
            for f in p["findings"]:
                key = p["path"], f["rule_id"], f["start_line"]
                lines.setdefault(key, f"{f['rule_id']} · {f['explanation']} {f['remediation']} [{rank}]")
        if lines:
            return "\n\n".join(lines.values())
    if not re.search(r"\b(impact|changes?|changing|depends?|dependencies|uses?|calls?|callers?|review|break|affected)\b", q):
        return None
    names = {n["id"]: n["name"] for n in index["nodes"]}
    targets = [(i,p) for i,p in enumerate(hits,1) if p["node"] and (
        (p["kind"] == "Module" and p["path"].casefold().split("/")[-1] in q)
        or (p["kind"] != "Module" and p["symbol"].casefold() in set(re.findall(r"[\w.]+",q.rstrip(".")))))]
    if not targets:
        return None
    rank, target = max(targets, key=lambda pair: len(pair[1]["symbol"]))
    forward = bool(re.search(r"\bdependencies of\b|\bdoes\b.*\b(depend on|use|call)\b", q))
    connected = []
    for e in index["edges"]:
        if e["type"] not in {"CALLS","INHERITS","DEPENDS_ON","IMPORTS"}:
            continue
        a,b = e["source"], e["target"]
        if (a if forward else b) != target["node"]:
            continue
        other = b if forward else a
        citation = next((i for i,p in enumerate(hits,1) if p["node"] == other), None)
        if citation:
            connected.append(f"{names[a]} {e['type']} {names[b]} [{citation}]")
    if re.search(r"\b(impact|changes?|affected|break)\b",q):
        for reverse in (True,False):
            for dest,trail in graph_paths(index,target["node"],reverse):
                if len(trail)==1 and reverse:
                    continue
                citation = next((i for i,p in enumerate(hits,1) if p["node"]==dest),None)
                if citation:
                    route = list(reversed(trail)) if reverse else trail
                    connected.append(" → ".join([names[route[0]["source"]]]+
                                     [names[e["target"]] for e in route])+f" [{citation}]")
    if not connected:
        if not forward and re.search(r"\b(impact|changes?|affected|depends?|callers?)\b",q):
            count=sum(e["target"]==target["node"] and e["type"] in {"CALLS","INHERITS","IMPORTS","DEPENDS_ON"} for e in index["edges"])
            return (f"{names[target['node']]} [{rank}] has {count} incoming static relationships in this graph. "
                    "No caller excerpt was selected. Open Graph Insights for the complete projection. Dynamic uses can be missed.")
        return None
    return (f"Review these static relationships for {names[target['node']]} [{rank}].\n" +
            "\n".join(dict.fromkeys(connected)) +
            "\nThese static links indicate possible impact. Dynamic calls and other paths may be missing.")


def concept_definition(parts, question):
    """Only expand a unique, multi-word declaration fully covered by query concepts."""
    terms = {ALIASES.get(w, w) for w in words(question)}
    matches = []
    for p in parts:
        if p["kind"] not in {"Function", "Method"} or p.get("definition") != p["start"]:
            continue
        name = {ALIASES.get(w, w) for w in words(p["symbol"].split(".")[-1])}
        if len(name) >= 2 and name <= terms and name.intersection(ALIASES.values()):
            matches.append(p)
    return matches[0] if len(matches) == 1 else None


def retrieve(index, question, mode="hybrid", limit=5):
    parts = index["parts"]
    q = question.casefold()
    terms = words(question)
    if not parts or not terms:
        return dict(status="insufficient", evidence=[], links=[])
    bare = set(re.findall(r"[\w./]+", q))
    identifiers = {s.strip(".") for s in bare}
    explicit_files = {f for f in identifiers if f.endswith((".py",".js",".ts",".tsx",".jsx",".c",".cpp",".java",".hpp",".h",".cc",".cxx"))}
    symbols, paths, issues = {}, {}, {}
    for p in parts:
        i = p["id"]
        path = p["path"].casefold()
        symbol = p["symbol"].casefold()
        short = symbol.split(".")[-1]
        if path in identifiers or path.split("/")[-1] in identifiers:
            paths[i] = 4 if p["kind"] == "Module" else 1
        if (symbol in identifiers or short in identifiers) and short not in {"in", "is", "as", "if"}:
            symbols[i] = (4 if symbol in identifiers else 2) + (5 if i in paths else 0)
        if p["findings"]:
            issues[i] = len(p["findings"])
    known = {p["path"].casefold() for p in parts}
    if explicit_files - known - {path.split("/")[-1] for path in known}:
        return dict(status="insufficient", evidence=[], links=[])
    impact = bool(re.search(r"\b(impact|changes?|changing|depends?|uses?|callers?|review|break|affected)\b", q))
    overview = bool(re.search(r"\b(architecture|overview|data flow|entry point|project structure)\b", q))
    quality = bool(re.search(r"\b(quality|issues?|findings?|bugs?|warnings?)\b", q))
    if quality and not issues:
        return dict(status="insufficient", evidence=[], links=[])
    if symbols and not paths and not overview:
        best = max(symbols.values())
        exact = [i for i in symbols if symbols[i] == best]
        if len({(parts[i]["path"],parts[i]["node"]) for i in exact if parts[i]["kind"]!="Module"}) > 1 and len({parts[i]["symbol"].split(".")[-1] for i in exact}) == 1:
            return dict(status="ambiguous", evidence=[evidence(index, parts[i]) for i in exact[:limit]], links=[])
    lexical_scores = lexical(parts, terms)
    # Require an identifiable subject before generating answers from a nearest neighbor.
    concepts = {ALIASES.get(t, t) for t in terms}
    has_match = any(lexical_scores.values()) or any(
        concepts.intersection(ALIASES.get(w, w) for w in words(p["text"]+" "+p["path"])) for p in parts)
    if not (has_match or symbols or paths or overview or quality):
        return dict(status="insufficient", evidence=[], links=[])
    if mode != "keyword":
        query = PROVIDERS[index["provider"]].encode([question], query=True)[0]
        scores = {p["id"]: cosine(query, index["vectors"][p["vector"]]) for p in parts}
    if mode == "keyword":
        order = ranked(lexical_scores)
    elif mode == "semantic":
        order = ranked(scores)
    else:
        combined = Counter()
        if not (symbols or paths or overview or quality or impact):
            match = concept_definition(parts, question)
            if match:
                symbols[match["id"]] = 4
        def fuse(order, weight):
            for rank, i in enumerate(order[:40], start=1):
                combined[i] += weight/(20+rank)
        fuse(ranked(lexical_scores), 1)
        fuse(ranked(scores), 1)
        if not overview:
            # Prefer the declaration over continuation chunks of a long symbol.
            fuse(ranked({i: score + (parts[i].get("definition") == parts[i]["start"])
                         for i,score in symbols.items()}), 3)
        fuse(ranked(paths), 2)
        if quality:
            fuse(ranked(issues), 3)
        by_node = defaultdict(list)
        for p in parts:
            if p["node"]:
                by_node[p["node"]].append(p["id"])
        links = [e for e in index["edges"] if e["type"] in {"CALLS","DEPENDS_ON","INHERITS","IMPORTS"}]
        if overview:
            degree = Counter(i for e in links for node in (e["target"],e["source"])
                             for i in by_node[node] if parts[i]["kind"] in {"Module", "Function", "Method"})
            fuse(ranked(degree), 3)
        anchors = ranked(symbols) or ranked(paths) or ranked(combined)
        if anchors:
            current = {parts[anchors[0]]["node"]}
            visited = set(current)
            for depth in range(2):
                neighbors = Counter()
                for e in links:
                    a, b = e["source"], e["target"]
                    if b in current and a not in visited:
                        neighbors[a] += 3 if impact else 1
                    if a in current and b not in visited and not impact:
                        neighbors[b] += 2
                current = set(neighbors)
                visited.update(current)
                fuse([i for node, _ in neighbors.most_common() for i in by_node[node]],
                     (2.1 if impact else .85)/(depth+1))
        order = ranked(combined)
    # A definitions-only module has a one-line navigation anchor. Keep the
    # ranked location but show the actual function or class starting there.
    declarations = {(p["path"], p["start"]): p for p in parts
                    if p["kind"] in {"Function", "Class"} and p["start"] == p.get("definition")}
    selected, seen, locations = [], set(), set()
    for i in order:
        p = parts[i]
        location = (p["path"], p["start"])
        if p["kind"] == "Module" and p["end"] == p["start"] and not (overview or paths or symbols):
            p = declarations.get(location, p)
        identity = (p["path"], p["hash"])
        if identity in seen or location in locations:
            continue
        locations.add(location)
        selected.append(evidence(index, p))
        seen.add(identity)
        if len(selected) == limit:
            break
    ids = {p["node"] for p in selected}
    names = {n["id"]: n["name"] for n in index["nodes"]}
    links = list(dict.fromkeys(f"{names[e['source']]} {e['type']} {names[e['target']]}"
                 for e in index["edges"] if e["source"] in ids and e["target"] in ids))
    return dict(status="found" if selected else "insufficient", evidence=selected, links=links[:20])
