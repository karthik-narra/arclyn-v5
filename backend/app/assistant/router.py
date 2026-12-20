"""Route factual questions to snapshot evidence before invoking a generator."""
import ast
import re
from textwrap import dedent

from .retrieval import concept_definition, evidence, static_answer
from .chunks import digest

INTENTS = (
    ("statistics",r"\b(statistics|how many (?:python )?(?:files|classes|functions|methods))\b"),
    ("architecture",r"\b(architecture|overview|project structure)\b"),
    ("tests",r"\b(tests?|edge cases)\b.*|\bunit test\b"),
    ("quality",r"\b(issues?|bugs?|fix|quality|warnings?|complexity|findings?)\b"),
    ("graph",r"\b(imports?|calls?|callers?|dependencies|depends?|impact|changes?|changing|affected)\b"),
    ("reason",r"\b(why|explain|compare|tradeoffs?|recommend|design|reason)\b"),
)


def classify(question):
    q = question.casefold()
    if re.search(r"\b(?:what|which fields?) (?:does|do) .+ (change|modify|mutate|update|reset)\b",q):
        return "definition"
    for name,pattern in INTENTS:
        if re.search(pattern,q):
            return name
    return "definition"


def parse(part):
    if part.get("definition",part["start"]) != part["start"]:
        return None
    try:
        return ast.parse(dedent(part["text"]))
    except (ValueError,RecursionError,SyntaxError):
        return None


def outcome(stmt):
    """Explain only unambiguous simple statements. Preserve complex flow verbatim."""
    if isinstance(stmt,ast.Return):
        return "Returns "+(ast.unparse(stmt.value) if stmt.value else "None")+"."
    if isinstance(stmt,ast.Raise):
        return "Raises "+ast.unparse(stmt.exc)+"." if stmt.exc else "Re-raises the current exception."
    if isinstance(stmt,ast.Assign):
        return "Sets "+", ".join(map(ast.unparse,stmt.targets))+" to "+ast.unparse(stmt.value)+"."
    if isinstance(stmt,ast.If) and len(stmt.body)==1 and not stmt.orelse:
        return "When "+ast.unparse(stmt.test)+" → "+outcome(stmt.body[0])
    return ast.unparse(stmt)


def facts(part,rank):
    if part.get("language","python")!="python":
        return (f"Indexed {part['language']} {part['kind']} {part['symbol']} in {part['path']} [{rank}]\n"
                +part["text"][:1050]+("\n… Partial excerpt" if len(part["text"])>1050 else ""))
    tree = parse(part)
    if not tree or not tree.body:
        return ""
    node = tree.body[0]
    if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
        return ""
    if node.name != part["symbol"].split(".")[-1]:
        return ""
    try:
        if isinstance(node,ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            methods = [m.name for m in node.body if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef))]
            text = node.name + (f" inherits from {bases}." if bases else ".")
            if methods:
                text += " Visible methods include " + ", ".join(methods[:12])+"."
        else:
            lines = [f"{part['symbol']}({ast.unparse(node.args)})"]
            for stmt in node.body:
                if isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Constant):
                    continue
                lines.append(outcome(stmt))
            text = "\n".join(lines)
        if len(text)>2000:
            text = text[:2000] + "\n… Partial definition"
        return f"Static {part['kind'].lower()} in {part['path']} [{rank}]\n{text}"
    except (ValueError,RecursionError):
        return ""


def route(index,question,result,limit):
    plan(index,question,result,limit)
    validate(index,result)


def validate(index,result):
    for p in result["evidence"]:
        part_id = p.get("id")
        original = index["parts"][part_id] if type(part_id) is int and 0 <= part_id < len(index["parts"]) else None
        if (not original or p["start"] < 1 or p["end"] != p["start"] + p["text"].count("\n")
                or digest(p["text"]) != original["hash"]
                or any(p[k]!=original[k] for k in ("id","path","symbol","node","start","end","snapshot"))
                or p["snapshot"] != index["snapshot"]):
            result.update(status="insufficient",static=None,evidence=[],links=[])
            result.pop("facts",None)
            break
    # Do not pass relationships from discarded chunks to the generator.
    keep = {p["node"] for p in result["evidence"]}
    names = {n["id"]:n["name"] for n in index["nodes"] if n["id"] in keep}
    result["links"] = list(dict.fromkeys(
        f"{names[e['source']]} {e['type']} {names[e['target']]}" for e in index["edges"]
        if e["source"] in names and e["target"] in names))[:20]


def plan(index,question,result,limit):
    intent = result["intent"] = classify(question)
    result["static"] = None
    q = question.casefold()
    parts = index["parts"]
    if intent=="statistics" and ".py" not in q:
        unique = {}
        for p in parts:
            if p["language"]=="python" or ("python" not in q and p["kind"] not in {"Config","Documentation"}):
                unique.setdefault(p["path"],p)
        if unique:
            result.update(status="found",evidence=[evidence(index,p) for p in list(unique.values())[:limit]],links=[])
            counts = [f"{len(unique)} indexed Python files" if all(p["language"]=="python" for p in unique.values()) else f"{len(unique)} indexed files"]
            for kind,label in (("Function","functions"),("Class","classes"),("Method","methods")):
                keys = {(p["path"],p["node"],p.get("definition",p["start"])) for p in parts if p["kind"]==kind and p["path"] in unique}
                counts.append(f"{len(keys)} {label}")
            result["static"] = "Snapshot totals from indexed definitions only. "+", ".join(counts)+". Sample sources "+ " ".join(f"[{i+1}]" for i in range(len(result["evidence"])))
        return
    if result["status"]!="found":
        return
    hits = result["evidence"]
    tokens = set(re.findall(r"[\w.]+",q.rstrip(".?")))
    file_tokens = set(re.findall(r"[\w./-]+",q.rstrip(".?")))
    names = {p["symbol"].casefold().split(".")[-1] for p in parts}
    if any("_" in word and word not in names and word not in {p["symbol"].casefold() for p in parts}
           and not word.endswith(".py") and not any(word in p["text"].casefold() for p in hits)
           for word in tokens):
        result.update(status="insufficient",evidence=[],links=[])
        return
    exact = [p for p in hits if p["kind"] in {"Function","Method","Class","Struct","Interface","Type","Constructor","Namespace"} and
             (p["symbol"].casefold() in tokens or p["symbol"].split(".")[-1].casefold() in tokens)]
    named_paths = {p["path"] for p in parts if p["path"].casefold() in file_tokens or
                   p["path"].split("/")[-1].casefold() in file_tokens}
    if named_paths:
        exact = [p for p in exact if p["path"] in named_paths]
    if not exact and not named_paths and intent == "definition" and hits:
        match = concept_definition(parts, question)
        if match and hits[0]["id"] == match["id"]:
            explanation = facts(hits[0], 1)
            if explanation:
                result["static"] = "Closest matching definition in this snapshot\n" + explanation
                hits[:] = hits[:1]
                return
    if re.search(r"\b(risk|score|complexity)\b",q):
        report=index.get("summary",{})
        for i,p in enumerate(hits,1):
            if p not in exact and p["path"].casefold().split("/")[-1] not in q:
                continue
            if "complexity" in q:
                for item in report.get("quality",{}).get("file_metrics",[]):
                    if item["file_path"]==p["path"]:
                        for fn in item["functions"]:
                            if fn["qualified_name"]==p["symbol"]:
                                result["static"]=f"{p['symbol']} · cyclomatic {fn['cyclomatic_complexity']}, cognitive {fn['cognitive_complexity']} [{i}]"
                                return
            else:
                for item in report.get("ml",{}).get("rows",[]):
                    if item["path"]==p["path"]:
                        result["static"]=f"{p['path']} · experimental SZZ ranking {item['score']:.4f} [{i}]. Uncalibrated. Cannot confirm a defect."
                        return
        result.update(status="insufficient",evidence=[],links=[])
        return
    if exact and intent=="graph" and not re.search(r"\bimports?\b",q):
        # Reserve slots for the named declaration and distinct direct neighbors.
        # Keyword ranking alone can favor unrelated same-file chunks on follow-up.
        target=exact[0]
        forward=bool(re.search(r"\bdependencies of\b|\bdoes\b.*\b(depend on|use|call)\b",q))
        start,end=("source","target") if forward else ("target","source")
        related={e[end] for e in index["edges"] if e[start]==target["node"] and
                 e["type"] in {"CALLS","INHERITS","DEPENDS_ON","IMPORTS"}}
        neighbors={}
        for part in parts:
            if part["node"] in related and part["node"]!=target["node"]:
                neighbors.setdefault(part["node"],part)
        chosen=[target]+[evidence(index,p) for p in list(neighbors.values())[:limit-1]]
        ids={p["id"] for p in chosen}
        hits[:]=(chosen+[p for p in hits if p["id"] not in ids])[:limit]
    if exact and intent in {"definition","reason","tests"}:
        hits[:] = exact + [p for p in hits if p not in exact]
    if intent=="quality":
        paths = {p["path"] for p in hits if p["path"].split("/")[-1].casefold() in q}
        if paths or exact:
            hits[:] = [p for p in hits if p["path"] in paths] if paths else exact
    if intent=="graph" and re.search(r"\bimports?\b",q):
        imports = []
        for i,p in enumerate(hits,1):
            if p["kind"]!="Module" or (named_paths and p["path"] not in named_paths):
                continue
            if p["language"]!="python":
                for line in p["text"].splitlines():
                    if line.lstrip().startswith(("import ","#include ")):
                        imports.append(f"{p['path']} · {line[:240]} [{i}]")
                continue
            tree = parse(p)
            for n in tree.body if tree else ():
                if isinstance(n,(ast.Import,ast.ImportFrom)):
                    imports.append(f"{p['path']} · {ast.unparse(n)} [{i}]")
        if imports:
            result["static"] = "\n".join(imports)
            return
    if intent=="quality" and not re.search(r"\b(quality|issues?|warnings?|complexity|findings?)\b",q):
        question += " quality findings"
    result["static"] = None if intent=="definition" and exact else static_answer(index,question,result)
    if result["static"]:
        return
    if intent in {"graph","quality","architecture"}:
        result.update(status="insufficient",evidence=[],links=[])
        return
    if exact:
        summary = "\n\n".join(filter(None,(facts(p,i) for i,p in enumerate(exact[:3],1))))
        if summary and intent=="definition":
            result["static"] = summary
        elif summary:
            # Keep directly related evidence and exclude unrelated near matches.
            nodes = {p["node"] for p in exact}
            neighbors = {v for e in index["edges"] if e["source"] in nodes or e["target"] in nodes
                         for v in (e["source"],e["target"])}
            hits[:] = [p for p in hits if p["node"] in nodes | neighbors][:4]
            result["facts"] = "\n\n".join(filter(None,(facts(p,i) for i,p in enumerate(hits,1) if p in exact)))
