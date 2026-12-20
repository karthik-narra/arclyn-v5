"""Intent handling before source retrieval. No repository text is an instruction."""
from collections import Counter, defaultdict
import re

from .explore import RELATIONS, architecture, test_plan
from .retrieval import evidence
from .router import facts, validate


def normalize(question):
    # Only use this copy to classify prose. Search sees the original identifiers.
    q = " ".join(question.casefold().split()).strip(" .!?")
    return re.sub(r"\b(chages|chnages|imporve|imporvements|repositry|architechture)\b",
                  lambda m: {"chages":"changes", "chnages":"changes", "imporve":"improve",
                             "imporvements":"improvements", "repositry":"repository",
                             "architechture":"architecture"}[m[0]], q)


def personal(question):
    q = normalize(question)
    if re.fullmatch(r"(hi+|hello|hey|good (morning|afternoon|evening))( there| arclyn)?", q):
        return "greeting", "Hi! I’m Arclyn. I can map a repository, explain a function or help you decide what to review first. What are you working on?"
    if re.fullmatch(r"(how are you( doing)?|thanks( a lot)?|thank you|bye|ok|okay|nice)", q):
        return "conversation", "I’m here to help with Arclyn. Ask about a project, share a source file or describe a coding task."
    if re.fullmatch(r"(help( me)?|what can (you|arclyn) do( for me)?|how (do|can) i use (you|arclyn)|how (should|do|can) i (get started|start)|who are you|what is arclyn|your capabilities)", q):
        return "help", ("I’m Arclyn, a local code assistant.\n\n1. Analyze a public GitHub URL or choose a trusted folder.\n"
                        "2. Explore the graph, code and findings in Workspace.\n"
                        "3. Save & index to ask about this revision. Try “What should I review first?”\n\n"
                        "Search finds excerpts. Ask interprets them. General coding help uses a local model.")
    if re.fullmatch(r"(clarify|what do you mean|explain|why|what about|can you clarify)( that)?", q):
        return "clarification", "Which part would you like to explore? Name a file or function, or ask for a repository overview."
    return None


def general_intent(q):
    if re.search(r"\b(my|our|this|your|the) (project|repo|repository|codebase|module|file|function|class)\b|\b(in|from) (this|my|our) code\b|\w+\.(py|js|cpp|java|ts|c)\b", q):
        return None
    if re.search(r"\b(traceback|error|debug|typeerror|valueerror|keyerror|syntaxerror|exception)\b", q):
        return "debugging"
    if re.search(r"\b(write|generate|create|implement|give me|show me an example of)\b",q) and re.search(r"\b(class|interface|script|program|example|function|method|unit test|snippet|code|loop|query|component|algorithm)\b",q):
        return "code_generation"
    if re.search(r"\b(python|javascript|typescript|java|c pointer|recursion|closure|promise|asyncio|polymorphism|list comprehension|binary search|decorator|pointers?)\b|c\+\+",q):
        return "code_explanation"
    return None


def broad(q):
    if re.search(r"\b(compare (these |two )?(revisions|versions|snapshots|repositories)|revision comparison)\b",q):
        return "comparison"
    if re.search(r"\b(limitations|analysis limits|parsing coverage|analysis coverage|skipped files)\b",q):
        return "coverage"
    if re.search(r"\b(languages?|language distribution)\b",q):
        return "languages"
    if re.search(r"\b(cycles?|circular dependencies|circular imports|highly connected|most connected|coupling|dependencies|dependency graph|dependency overview)\b",q):
        return "dependencies"
    if re.search(r"\b(complexity|most complex|complex functions|hardest functions)\b", q):
        return "complexity"
    if re.search(r"\b(risk|risky|defect ranking|ml scores?)\b", q):
        return "risk"
    if re.search(r"\b(test suggestions?|(?:recommend|suggest|propose) (?:some )?(?:(?:unit|integration|boundary|regression) )?tests?)\b",q):
        return "tests"
    if re.search(r"\b(refactor|refactoring)\b", q):
        return "refactoring"
    if re.search(r"\b(improve|improving|improvements?|suggestions?|recommendations?|weaknesses|review first|prioriti[sz]e|changes? (should|can|would|do|to)|should i change|could i change|what to change|what should i (do|fix)|make .*better)\b",q):
        return "improvements"
    if re.search(r"\b(tests? (should|can|to|would)|suggest tests?|test suggestions|testing strategy|test cases|tests to add|boundary cases|edge cases|testing priorities)\b",q):
        return "tests"
    if re.search(r"\b(quality|issues|findings|warnings|bugs)\b",q):
        return "quality"
    if re.search(r"\b(architecture|structured?|main components|main modules|entry points|how .*organized|data flow|(?:modules?|components?|services?|files?) (?:interact|communicate|fit together|work together|connect(?:ed)?)|interaction between (?:the )?(?:modules|components))\b",q):
        return "architecture"
    if re.search(r"\b(summarize|summarise|overview|walk me through|explain|describe|what (does|is)|how does)\b",q) and re.search(r"\b(repo|repository|project|codebase|overview|application|app)\b",q):
        return "overview"
    return None


def simple(intent, text, scope="conversation"):
    return dict(intent=intent, static=text, status="found", evidence=[], links=[], scope=scope)


def general(q, routing):
    greeting = personal(q)
    if greeting:
        return simple(*greeting)
    intent = general_intent(normalize(q))
    if not intent:
        return None
    text = None
    if routing=="deterministic":
        text = "This coding task needs a generator. Choose Automatic or Generative and check the selected model in System Status."
    return simple(intent,text,"general")


def summary(index, intent, limit, selected=None):
    report=index["summary"]
    parts=index["parts"]
    by_file=defaultdict(list)
    for p in parts:
        if p["kind"] not in {"Documentation","Config"}:
            by_file[p["path"]].append(p)
    sources=[]
    def cite(p):
        if not p:
            return ""
        if p not in sources:
            if len(sources)>=limit:
                return ""
            sources.append(p)
        return f" [{sources.index(p)+1}]"

    def located(path, line=None, symbol=None):
        candidates=by_file.get(path,[])
        if symbol:
            return next((p for p in candidates if p["symbol"]==symbol),None)
        if line:
            return next((p for p in candidates if p["start"]<=line<=p["end"]),None)
        return next(iter(candidates),None)

    metrics=report["metrics"]
    quality=report["quality"]
    languages=", ".join(f"{k} ({v})" for k,v in report["languages"].items())
    coverage=(f"{metrics['successful_files']} parsed, {index['failed']} failed and {index['skipped']} skipped. "
              f"Graph truncation: {', '.join(index['truncated']) or 'none reported'}.")
    links=[e for e in index["edges"] if e["type"] in RELATIONS]
    degree=Counter(v for e in links for v in (e["source"],e["target"]))
    nodes=sorted((n for n in index["nodes"] if n.get("path") in by_file and degree[n["id"]]),
                 key=lambda n:-degree[n["id"]])
    cycles=quality["graph_metrics"]["circular_dependency_groups"]
    functions=sorted(((fn["cyclomatic_complexity"],row["file_path"],fn["qualified_name"])
                      for row in quality["file_metrics"] for fn in row["functions"]
                      if not selected or row["file_path"]==selected["path"]),reverse=True)
    lines=[]
    if intent in {"overview","architecture","languages","coverage"}:
        lines=[f"**Snapshot {index['snapshot'][:8]}** · {coverage}",
               f"Languages by file: {languages or 'not recorded'}. {metrics['functions']} functions, "
               f"{metrics['methods']} methods and {metrics['classes']} classes. "
               f"{len(index['nodes'])} nodes and {len(index['edges'])} relationships."]
        if intent=="coverage":
            lines.append("Static analysis can miss runtime dispatch, dynamic imports, classpaths and macros. Quality depth varies by language. Inspect Repository for skipped paths.")
        if intent in {"overview","architecture"}:
            doc=next((p for p in parts if p["kind"]=="Documentation"),None)
            if doc and limit>1:
                lines.append("README excerpt (untrusted text)"+cite(doc)+"\n"+doc["text"][:240])
            seen=set()
            for n in nodes:
                if n["path"] not in seen:
                    cite(located(n["path"], n.get("line")))
                    seen.add(n["path"])
                if len(sources)>=limit:
                    break
            if not sources:
                cite(parts[0])
            lines.append(architecture(index,[evidence(index,p) for p in sources]))
        else:
            for group in by_file.values():
                cite(group[0])
            if sources:
                lines.append("Example files: "+", ".join(p["path"]+cite(p) for p in sources))
    elif intent=="file":
        path=selected["path"]
        symbols=[p for p in by_file[path] if p["kind"]!="Module" and p["start"]==p["definition"]]
        lines=[f"**{path}** · {selected['language']} · {len(symbols)} indexed definitions"+cite(selected)]
        for p in symbols[:limit-1]:
            lines.append(f"- {p['kind']} {p['symbol']} · lines {p['start']}–{p['end']}"+cite(p))
        if not symbols:
            lines.append("Indexed excerpt:\n~~~\n"+selected["text"][:500]+"\n~~~")
    elif intent=="comparison":
        lines=["A single snapshot cannot establish changes. Save a second revision of the same repository, open Workspace → Repository Compare and choose the earlier revision. Missing file hashes stay unknown."]
    elif intent=="risk":
        ml=report["ml"]
        lines=["Experimental Risk Assessment estimates Python corrective-edit associations. Scores are uncalibrated and cannot confirm defects. Status: "+ml["status"]+"."]
        if ml["status"]=="experimental":
            for row in ml["rows"][:limit]:
                lines.append(f"- {row['path']} · score {row['score']:.3f}"+cite(located(row["path"])))
    elif intent=="tests":
        for p in parts:
            if p["kind"] not in {"Method","Function"} or p["start"]!=p["definition"] or (selected and p["id"]!=selected["id"]):
                continue
            rank=len(sources)+1
            marker=cite(p)
            case=test_plan(p,rank) if p["language"]=="python" else None
            lines.append(case or f"- {p['symbol']} in {p['path']}{marker}: check one documented normal input and one boundary condition against the contract.")
            if len(lines)>=min(3,limit):
                break
        if not lines:
            lines.append("No callable definition in this selection. Start with a small integration fixture for "+parts[0]["path"]+cite(parts[0])+".")
        lines.append("Suggestions only. No tests were executed and coverage is unknown.")
    else:
        recommend=intent in {"improvements","refactoring"}
        if selected:
            lines.append("Review "+selected["symbol"]+" in "+selected["path"]+cite(selected)+".")
        if recommend and (index["failed"] or index["truncated"]):
            lines.append("**First · Coverage** — "+coverage+" Review parse failures before relying on the rankings.")
        if intent=="dependencies" or recommend:
            lines.append(f"Static dependency cycles: {len(cycles)} groups."+
                         (" Inspect import boundaries in "+"; ".join(", ".join(group[:5]) for group in cycles[:2])+"." if cycles else ""))
        if recommend or intent=="quality":
            findings=[f for f in quality["findings"] if not selected or f["file_path"]==selected["path"]]
            findings.sort(key=lambda f: ["Critical","High","Medium","Low","Info"].index(f["severity"]) if f["severity"] in ("Critical","High","Medium","Low","Info") else 5)
            lines.append(f"**Static review** · {len(findings)} findings in the returned selection.")
            for f in findings[:limit if intent=="quality" else min(2,limit)]:
                marker=cite(located(f["file_path"],f["start_line"]))
                lines.append(f"- {f['severity']} · {f['rule_id']} · {f['file_path']}:{f['start_line']}{marker} — {f['explanation']} {f['remediation']}")
        if recommend or intent=="complexity":
            if not functions:
                lines.append("No comparable function complexity metrics were returned. Check language and parsing coverage.")
            for score,path,name in functions[:1 if recommend else limit]:
                lines.append(f"- {name} in {path} · cyclomatic complexity {score}"+cite(located(path,symbol=name))+
                             (". Review its branches and add boundary tests before extracting helpers." if recommend else "."))
        if recommend or intent=="dependencies":
            ranked=[n for n in nodes if not selected or n["path"]==selected["path"]]
            for n in ranked[:1 if recommend else limit]:
                lines.append(f"- {n['name']} in {n['path']} · {degree[n['id']]} incident static links"+
                             cite(located(n["path"],n.get("line")))+". Inspect callers before changing the interface.")
            if not ranked:
                lines.append("No connected source nodes in this projection. Check unresolved imports and file coverage.")
        if not sources:
            lines.append("Start with "+parts[0]["path"]+cite(parts[0])+" and clarify the expected behavior.")
        lines.append("Review suggestions are inferences. Static links do not establish runtime behavior or test coverage.")
    result=simple(intent,"\n\n".join(lines),"summary")
    result["evidence"]=[evidence(index,p) for p in sources]
    validate(index,result)
    return result


FOLLOW = re.compile(r"\b(it|its|that (?:function|class|file|module)|that further|for that|the function|an example|that again)\b")


def resolve(index, body, previous, scoped):
    """Return a bounded direct answer, or a precise query for the existing retriever."""
    query = " ".join(body.question.split()).replace("\\", "/")
    q = normalize(query)
    if personal(query):
        return general(query, body.routing), query
    parts = index["parts"]
    if not scoped and q in {"what changes should i make","summarize this repository",
                             "list detected languages","explain this repository",
                             "how can i improve this project","show available architecture information",
                             "show the most complex functions"} and "summary" in index:
        return summary(index,broad(q),body.limit),query
    words = set(re.findall(r"[\w./+-]+", q))
    paths = {w.removeprefix("./") for w in words if w.endswith((".py",".js",".ts",".java",".cpp",".c",".hpp",".cc",".tsx",".jsx",".h",".cxx"))}
    files = {p["path"] for p in parts if p["path"].casefold() in paths or p["path"].split("/")[-1].casefold() in paths}
    if paths and (not files or len(paths)>1):
        return None, query
    names = [p for p in parts if p["kind"] not in {"Module","Documentation","Config"} and
             (p["symbol"].casefold() in words or p["symbol"].split(".")[-1].casefold() in words)
             and (not files or p["path"] in files)]
    reference=None
    if scoped:
        reference=scoped[0]
    elif not files and not names and FOLLOW.search(q) and previous and previous.get("sources") and previous["status"]=="found":
        prior=previous["sources"][0]
        reference=next((p for p in parts if p["id"]==prior["id"] and p["path"]==prior["path"]),None)
    if reference:
        query+=f" ({reference['symbol']} in {reference['path']})"
    if not reference and len(files)==1 and not names and re.match(r"(explain|describe|summari[sz]e|show|what does|what is in)",q) and not re.search(r"\b(import|call|depend|return|quality|risk|complexity)\w*\b",q):
        reference=next(p for p in parts if p["path"] in files)
    if reference and not re.search(r"\b(imports?|calls?|depends?|dependencies|impact|changes?|changing|affected|risk|complexity)\b",q):
        if re.search(r"\b(improve|refactor)\b",q):
            return summary(index,"refactoring",body.limit,reference),query
        if re.search(r"\b(tests?|example)\b",q):
            return summary(index,"tests",body.limit,reference),query
        if reference["kind"]=="Module" or (not body.symbol and (body.path or files) and not names):
            return summary(index,"file",body.limit,reference),query
        if re.search(r"\b(explain|show|contains|which file|where|describe)\b",q):
            text=facts(reference,1) or f"{reference['symbol']} in {reference['path']} at line {reference['start']} [1]."
            direct=simple("follow_up",text,"source")
            direct["evidence"]=[evidence(index,reference)]
            validate(index,direct)
            return direct,query
    if not (scoped or files or names or reference):
        direct=general(query,body.routing)
        if direct:
            return direct,query
        intent=broad(q)
        if intent and "summary" in index and not re.search(r"[_/]|\w+\.\w+|\b(oauth|authentication|where|why|who|when)\b",q):
            return summary(index,intent,body.limit),query
        if FOLLOW.search(q) and not re.search(r"[_/]",q):
            return simple("clarification","Select a source file or name the function you mean. I don’t have a previous source in this conversation."),query
    return None,query
