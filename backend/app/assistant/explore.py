"""Bounded static explanations. No evaluation of repository expressions."""
import ast
from collections import defaultdict, deque
import re
from textwrap import dedent

RELATIONS = {"CALLS","DEPENDS_ON","IMPORTS","INHERITS"}


def paths(index, root, reverse=False):
    adjacency = defaultdict(list)
    for edge in index["edges"]:
        if edge["type"] not in RELATIONS:
            continue
        a,b = edge["source"],edge["target"]
        adjacency[b if reverse else a].append((a if reverse else b,edge))
    queue = deque([(root,[])])
    visited = {root}
    while queue and len(visited)<100:
        node,trail = queue.popleft()
        if len(trail)>=3:
            continue
        for dest,edge in adjacency[node]:
            if dest in visited:
                continue
            visited.add(dest)
            yield dest,trail+[edge]
            queue.append((dest,trail+[edge]))


def architecture(index, hits):
    by_id = {n["id"]:n for n in index["nodes"]}
    lines = ["Static architecture · selected source locations"]
    for rank,p in enumerate(hits,1):
        outward = [by_id[e["target"]]["name"] for e in p["relationships"]
                   if e["type"] in RELATIONS and e["source"]==p["node"]]
        incoming = [by_id[e["source"]]["name"] for e in p["relationships"]
                    if e["type"] in RELATIONS and e["target"]==p["node"]]
        text = f"{p['path']} · {p['kind']} {p['symbol']} [{rank}]"
        if outward:
            text += "\nDirect dependencies include " + ", ".join(dict.fromkeys(outward[:6]))
        if incoming:
            text += "\nReferenced by " + ", ".join(dict.fromkeys(incoming[:6]))
        lines.append(text)
    return "\n\n".join(lines+["This partial graph does not establish runtime order or dynamic dispatch."])


def test_plan(part,rank):
    try:
        node = ast.parse(dedent(part["text"])).body[0]
    except (ValueError,IndexError,SyntaxError,RecursionError):
        return None
    if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
        return None
    cases = []
    for stmt in node.body:
        if isinstance(stmt,ast.If) and stmt.body:
            branch = stmt.body[0]
            if isinstance(branch,ast.Raise) and isinstance(branch.exc,ast.Call):
                expect = "raises " + ast.unparse(branch.exc.func)
            elif isinstance(branch,ast.Return) and branch.value:
                expect = "returns " + ast.unparse(branch.value)
            else:
                continue
            cases.append(f"Exercise {ast.unparse(stmt.test)[:160]} and verify it {expect[:160]}.")
    if isinstance(node.body[-1],ast.Return) and node.body[-1].value:
        cases.append("On the final return path verify "+ast.unparse(node.body[-1].value)[:160]+".")
    calls = sorted({n.func.id for n in ast.walk(node)
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                    and n.func.id not in {"len","str","range","int","float","bool","print"}})
    if calls:
        cases.append("Integration check: verify the interaction with "+", ".join(calls[:3])+
                     ". Cover a normal result and review the expected error path.")
    if not cases:
        return None
    return f"Review these test cases for {part['symbol']} [{rank}].\n"+"\n".join(cases[:6])+"\nCheck both sides of each boundary. These suggestions have not been run."
