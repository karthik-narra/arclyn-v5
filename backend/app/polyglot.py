"""Workspace adapter. The parser supplies syntax; name binding remains conservative."""
from collections import Counter,defaultdict
from pathlib import PurePosixPath
from posixpath import normpath
from types import SimpleNamespace
import re

import networkx as nx
from fastapi import HTTPException

from .assistant.chunks import clean,digest
from .assistant.languages import GRAMMARS,KINDS,adapter
from .redaction import redact_sensitive_text
from .repository import RepositoryResourceError

TYPES = dict(KINDS,namespace_definition="Namespace",type_alias_declaration="Type")
CODE = {"Function","Constructor","Method"}
RULES = {
    "debugger_statement":("JS01","Debugger statement remains in source.","Remove the breakpoint before release."),
    "empty_catch":("EX01","Empty catch block discards errors.","Document intentional suppression or handle the error."),
    "goto_statement":("CF01","Explicit goto in control flow.","Review cleanup paths and document the jump."),
    "empty_loop":("LOOP01","Loop body is an empty statement.","Check for an unintended trailing semicolon."),
}


def extract(root,raw,language):
    def text(node):
        return raw[node.start_byte:node.end_byte].decode()[:300] if node else ""
    declarations,refs,issues = [],[],[]
    stack = [(root,-1)]
    visited = 0
    while stack:
        n,parent = stack.pop()
        visited += 1
        if visited>100000 or len(declarations)>1000 or len(refs)>3000:
            raise RepositoryResourceError
        t = n.type
        line = n.start_point.row+1
        kind = TYPES.get(t)
        name = n.child_by_field_name("name")
        if t=="variable_declarator":
            value = n.child_by_field_name("value")
            if value and value.type in ("arrow_function","function_expression"):
                kind = "Function"
        if t=="function_definition":
            name = n.child_by_field_name("declarator")
            while name and name.child_by_field_name("declarator"):
                name = name.child_by_field_name("declarator")
            if parent>=0 and declarations[parent]["type"] in ("Class","Struct"):
                kind = "Method"
        if kind and name:
            label = text(name)
            prefix = declarations[parent]["name"]+"." if parent>=0 else ""
            declarations.append(dict(name=(prefix+label)[:400],short=label.split("::")[-1],type=kind,
                line=line,end=n.end_point.row+1,parent=parent,exported=n.parent.type=="export_statement" or
                bool(n.parent.parent and n.parent.parent.type=="export_statement")))
            parent = len(declarations)-1
        if t in ("import_statement","import_declaration","preproc_include","export_statement"):
            source = n.child_by_field_name("source") or n.child_by_field_name("path")
            if language=="java":
                label = text(n).removeprefix("import ").removeprefix("static ").rstrip(";")
            else:
                label = text(source).strip("\"'<>")
            if label:
                refs.append((-1,"DEPENDS_ON",label,line))
        if t=="package_declaration":
            refs.append((-1,"PACKAGE",text(n).removeprefix("package ").rstrip(";"),line))
        if t in ("call_expression","method_invocation","object_creation_expression","new_expression"):
            callee = name or n.child_by_field_name("function") or n.child_by_field_name("constructor") or n.child_by_field_name("type")
            label = text(callee)
            if label and len(label)<180:
                refs.append((parent,"CALLS",label,line))
        if t in ("extends_clause","superclass","base_class_clause","class_heritage","super_interfaces","implements_clause"):
            if not any(c.type in ("extends_clause","implements_clause") for c in n.named_children):
                for label in re.split(",",re.sub(r"\b(extends|implements|public|protected|private|virtual)\b","",text(n)).lstrip(":")):
                    if label.strip():
                        refs.append((parent,"INHERITS",label.strip(),line))
        rule = t
        if t=="catch_clause":
            body = n.child_by_field_name("body")
            if body and not body.named_child_count:
                rule="empty_catch"
        if t in ("for_statement","while_statement") and n.child_by_field_name("body") and n.child_by_field_name("body").type=="empty_statement":
            rule="empty_loop"
        if rule in RULES:
            issues.append((line,rule,parent))
        stack.extend((child,parent) for child in reversed(n.named_children))
    return declarations,refs,issues


class LanguagePass:
    def __init__(self,collector,show_source):
        self.collector,self.show_source = collector,show_source
        self.nodes,self.edges,self.files,self.refs,self.issues = [],[],[],[],[]
        self.sources,self.modules = {},{}
        self.names = defaultdict(list)
        self.success = 0

    def read(self,path,source):
        language = GRAMMARS[PurePosixPath(path).suffix[1:].lower()]
        path = redact_sensitive_text(path)
        f = dict(path=path,hash=digest(source) if source else None,kind="source",language=language,status="success",statistics={},error=None,
                 candidate_internal_imports=[],candidate_external_imports=[])
        self.files.append(f)
        try:
            decls,refs,issues = adapter.parse(SimpleNamespace(path=path,source=source),workspace=True)
        except HTTPException as e:
            if e.status_code!=422:
                raise
            f.update(status="failed",error={"message":e.detail})
            return
        if not source:
            f.update(status="failed",error={"message":"Empty or unreadable file"})
            return
        if len(self.nodes)+len(decls)+2>6000 or len(self.refs)+len(refs)>15000:
            raise RepositoryResourceError
        self.success+=1
        lines = clean(source)
        if self.show_source:
            self.sources[path] = "\n".join(lines)
        stem = PurePosixPath(path).stem
        file_id = digest("file/"+path)[:24]
        module = digest("module/"+path)[:24]
        self.modules[path] = module
        for uid,kind,name in ((file_id,"File",path),(module,"Module",stem)):
            self.nodes.append(dict(id=uid,name=name,type=kind,path=path,line=1,end=len(lines),language=language))
        self.edge(file_id,module,"CONTAINS",1)
        occurrence=Counter()
        ids=[]
        for d in decls:
            identity=(path,d["type"],d["name"])
            occurrence[identity]+=1
            ids.append(digest(repr((identity,occurrence[identity])))[:24])
        def owner(i):
            return ids[i] if i>=0 else module
        def chunk(start,end,label,kind,uid):
            if self.collector:
                before=len(self.collector.parts)
                self.collector.add(path,lines,start,end,label,kind,language)
                for p in self.collector.parts[before:]:
                    p["node"]=uid
        first = 1
        for i,d in enumerate(decls):
            parent = d.pop("parent")
            short = d.pop("short")
            d["name"]=redact_sensitive_text(d["name"])
            d.update(path=path,language=language,id=ids[i])
            self.nodes.append(d)
            self.names[(language,short)].append(d)
            self.edge(owner(parent),ids[i],"DEFINES",d["line"])
            if parent<0:
                chunk(first,d["line"]-1,stem,"Module",module)
                first=d["end"]+1
            chunk(d["line"],d["end"],d["name"],d["type"],ids[i])
        chunk(first,len(lines),stem,"Module",module)
        if self.collector and not any(p.get("node")==module for p in self.collector.parts):
            chunk(1,1,stem,"Module",module)
        for i,kind,label,line in refs:
            self.refs.append((f,owner(i),kind,redact_sensitive_text(label),line))
        self.issues.extend((path,line,rule,decls[i]["name"] if i>=0 else None) for line,rule,i in issues)
        counts=Counter(d["type"] for d in decls)
        f["statistics"]=dict(code_lines=sum(bool(s.strip()) for s in lines),functions=counts["Function"],
            methods=counts["Method"]+counts["Constructor"],classes=counts["Class"],
            import_statements=sum(t=="DEPENDS_ON" for _,t,_,_ in refs),calls=sum(t=="CALLS" for _,t,_,_ in refs))

    def edge(self,a,b,t,line,confidence="syntax"):
        self.edges.append(dict(source=a,target=b,type=t,line=line,confidence=confidence))

    def resolve(self):
        unresolved=[]
        imports=defaultdict(set)
        packages={}
        labels = defaultdict(set)
        for path in self.modules:
            labels[PurePosixPath(path).stem].add(path)
        for f,src,t,label,line in sorted(self.refs,key=lambda item:item[2]!="DEPENDS_ON"):
            path,lang=f["path"],f["language"]
            if t=="PACKAGE":
                if label not in packages:
                    packages[label]=digest("java/"+label)[:24]
                    self.nodes.append(dict(id=packages[label],type="Package",language=lang,name=label,path=None,line=None))
                self.edge(packages[label],src,"CONTAINS",line)
                continue
            if t=="DEPENDS_ON":
                base = normpath(str(PurePosixPath(path).parent / label))
                if lang=="java":
                    options = [p for p in labels[label.split(".")[-1]] if p.endswith(label.replace(".","/")+".java")]
                elif lang in ("javascript","typescript") and not label.startswith("."):
                    options = []
                else:
                    options = [p for p in (base,*[base+s for s in (".js",".ts",".jsx",".tsx","/index.js","/index.ts")]) if p in self.modules]
                if len(options)==1:
                    dest=options[0]
                    self.edge(src,self.modules[dest],t,line,"inferred")
                    imports[path].add(dest)
                    f["candidate_internal_imports"].append(label)
                    continue
                f["candidate_external_imports"].append(label)
            else:
                short=re.split(r"\.|::|->",label)[-1]
                options=[d for d in self.names[lang,short] if
                         d["type"] in (CODE|{"Class","Struct"} if t=="CALLS" else {"Class","Struct","Interface"})]
                visible=[d for d in options if d["path"] in imports[path] or d["path"]==path]
                if len(visible)==1 and label==short and len(options)==1:
                    self.edge(src,visible[0]["id"],t,line,"inferred")
                    continue
            unresolved.append(dict(path=path,source=src,type=t,name=label,line=line,
                                   status="ambiguous" if len(options)>1 else "unresolved"))
        return unresolved

    def merge(self,payload):
        m=payload["metrics"]
        for f in payload["files"]:
            f["language"]="python"
        for n in payload["nodes"]:
            n["language"]="python"
        payload["languages"]=dict(Counter(f["language"] for f in payload["files"]+self.files))
        if not self.files:
            return
        refs=self.resolve()
        if len(payload["nodes"])+len(self.nodes)>6000 or len(payload["edges"])+len(self.edges)>15000:
            raise RepositoryResourceError
        payload["sources"].update(self.sources)
        payload["nodes"].extend(self.nodes)
        payload["edges"].extend(self.edges)
        payload["files"].extend(self.files)
        payload["references"]=refs
        payload["resolutions"]["unresolved"]=payload["resolutions"].get("unresolved",0)+len(refs)
        m["successful_files"]+=self.success
        m["failed_files"]+=len(self.files)-self.success
        for key,field in (("functions","functions"),("methods","methods"),("classes","classes"),
                          ("imports","import_statements"),("function_calls","calls"),("total_lines_of_code","code_lines")):
            m[key]+=sum(f["statistics"].get(field,0) for f in self.files)
        q=payload["quality"]
        graph=nx.DiGraph()
        graph.add_edges_from((e["source"],e["target"]) for e in self.edges if e["type"]=="DEPENDS_ON")
        paths={v:k for k,v in self.modules.items()}
        gm=q["graph_metrics"]
        gm["internal_dependency_edges"]+=graph.number_of_edges()
        gm["circular_dependency_groups"].extend(sorted(paths[i] for i in group)
            for group in nx.strongly_connected_components(graph) if len(group)>1)
        metrics=q["metrics"]
        for position,(path,line,rule,symbol) in enumerate(self.issues):
            code,reason,fix=RULES[rule]
            metrics["total_findings"]+=1
            metrics["findings_by_severity"]["Medium"]+=1
            category=metrics["findings_by_category"]
            category["maintainability"]=category.get("maintainability",0)+1
            if len(q["findings"])<500:
                q["findings"].append(dict(issue_id=digest(f"{path}/{code}/{line}/{position}")[:20],rule_id=code,
                    file_path=path,start_line=line,end_line=line,category="maintainability",severity="Medium",
                    confidence="Medium",related_symbol=symbol,explanation=reason,remediation=fix,evidence=rule,
                    cwe=None,detection_method="Tree-sitter",provenance=["syntax"]))
        metrics["returned_findings"]=len(q["findings"])
        metrics["findings_truncated"]=metrics["total_findings"]>len(q["findings"])
