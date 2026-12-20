"""Opt-in local syntax graph. No repository imports or build tools."""
from importlib import import_module
from pathlib import PurePosixPath
from typing import Protocol
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from ..redaction import redact_sensitive_text
from ..workspace import SourceFile

GRAMMARS = {"js":"javascript","ts":"typescript","java":"java","c":"c","cpp":"cpp"}
GRAMMARS.update(jsx="javascript",tsx="typescript",h="c",cc="cpp",hpp="cpp",cxx="cpp")
KINDS = {"function_declaration":"Function","function_definition":"Function",
         "method_definition":"Method","method_declaration":"Method",
         "constructor_declaration":"Constructor","class_declaration":"Class",
         "class_specifier":"Class","struct_specifier":"Struct",
         "interface_declaration":"Interface","enum_declaration":"Enum"}


class Snippet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=3,max_length=240)
    source: str = Field(min_length=1,max_length=24000)

    @field_validator("path")
    @classmethod
    def relative(cls,path):
        SourceFile.relative_python(path+".py")
        if PurePosixPath(path).suffix[1:] not in GRAMMARS:
            raise ValueError("Choose .js, .ts, .java, .c or .cpp")
        return path


class ParserAdapter(Protocol):
    def parse(self, snippet: Snippet) -> dict: ...


class TreeSitter:
    def parse(self, snippet, *, workspace=False):
        suffix = PurePosixPath(snippet.path).suffix[1:].lower()
        language = GRAMMARS[suffix]
        try:
            from tree_sitter import Language, Parser
            grammar = import_module("tree_sitter_"+language)
            capsule = (grammar.language_tsx() if suffix=="tsx" else
                       grammar.language_typescript() if language=="typescript" else grammar.language())
            parser = Parser(Language(capsule))
        except (ImportError,AttributeError,ValueError,TypeError):
            raise HTTPException(503,"Install requirements-languages.txt to enable syntax inspection.") from None
        raw = snippet.source.encode()
        if not workspace and len(raw)>24000:
            raise HTTPException(413,"Snippet exceeds 24 KB.")
        root = parser.parse(raw).root_node
        if root.has_error:
            # Walk only erroneous branches and expose a location, never source text.
            bad = root
            while not (bad.is_error or bad.is_missing):
                child = next((node for node in bad.children if node.has_error), None)
                if child is None:
                    break
                bad = child
            line, col = bad.start_point
            detail = f"The selected grammar reported a syntax error at line {line+1}, column {col+1}."
            if language in {"c", "cpp"} and raw[bad.start_byte:bad.start_byte+16].lstrip().startswith(b"#"):
                detail += " Preprocessor directive at this position. Conditional compilation is unsupported."
            raise HTTPException(422,detail)
        if workspace:
            from ..polyglot import extract
            return extract(root,raw,language)
        nodes = [dict(id=0,type="File",name=redact_sensitive_text(snippet.path),line=1,end=root.end_point.row+1)]
        edges = []
        pending = [(root,0)]
        while pending:
            n,parent = pending.pop()
            kind = KINDS.get(n.type)
            name = n.child_by_field_name("name")
            if n.type=="variable_declarator":
                value = n.child_by_field_name("value")
                if value and value.type in {"arrow_function","function_expression"}:
                    kind = "Function"
            if n.type=="function_definition":
                name = n.child_by_field_name("declarator")
                while name and name.child_by_field_name("declarator"):
                    name = name.child_by_field_name("declarator")
            if kind and name:
                uid = len(nodes)
                if uid>500:
                    raise HTTPException(413,"Too many declarations.")
                text = raw[name.start_byte:name.end_byte].decode()
                nodes.append(dict(id=uid,type=kind,name=redact_sensitive_text(text[:180]),
                                  line=n.start_point.row+1,end=n.end_point.row+1))
                edges.append(dict(source=parent,target=uid,type="CONTAINS"))
                parent = uid
            pending.extend((child,parent) for child in reversed(n.named_children))
        return dict(language=language,nodes=nodes,edges=edges,scope="Syntax declarations and containment only")


adapter: ParserAdapter = TreeSitter()
