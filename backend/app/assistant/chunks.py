"""Collect bounded source spans during the existing AST pass."""
import ast
from collections import defaultdict
from hashlib import sha256
from pathlib import PurePosixPath
import re
from threading import Lock

from ..redaction import redact_sensitive_text
from ..repository import RepositoryResourceError

MAX_CHUNKS = 3500
DOCUMENTS = {"readme.md", "pyproject.toml", "requirements.txt", "setup.cfg", "tox.ini"}


def digest(value):
    return sha256(value.encode()).hexdigest()


def clean(source):
    # Preserve physical line positions when replacing multi-line keys.
    source = re.sub(r"-----BEGIN [^\n]*PRIVATE KEY-----.*?(?:-----END [^\n]*PRIVATE KEY-----|\Z)",
                    lambda m: "[REDACTED]" + "\n"*m[0].count("\n"), source, flags=re.S)
    return [redact_sensitive_text(line) for line in source.split("\n")]


class Collector:
    def __init__(self):
        self.parts = []
        self.size = 0
        self.full = False
        self.lock = Lock()

    def add(self, path, lines, start, end, symbol, kind, language="python"):
        # split("\n") leaves an extra empty item after a terminal newline.
        end = min(end, len(lines) - int(bool(lines) and lines[-1] == ""))
        definition = start
        while start <= end and not self.full:
            last = min(end, start + 59)
            text = "\n".join(lines[start-1:last])
            if text.strip():
                if len(text) > 6000:
                    boundary = text.rfind("\n", 0, 6001)
                    text = text[:boundary if boundary > 0 else 6000]
                    last = start + text.count("\n")
                with self.lock:
                    self.size += len(text)
                    if self.size > 7_000_000 or len(self.parts) >= MAX_CHUNKS:
                        self.full = True
                        return
                    self.parts.append(dict(path=redact_sensitive_text(path), start=start, end=last,
                                           symbol=redact_sensitive_text(symbol), kind=kind, language=language,
                                           definition=definition, text=text, hash=digest(text)))
            start = last + 1

    def document(self, path, source):
        lines = clean(source)
        file = PurePosixPath(path)
        self.add(path, lines, 1, len(lines), file.name, "Documentation" if file.suffix.lower() == ".md"
                 else "Config", file.suffix[1:].lower())

    def python(self, path, source, tree, analysis):
        lines = clean(source)
        module = PurePosixPath(path).stem
        first = 1
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.add(path, lines, first, node.lineno-1, module, "Module")
                first = node.end_lineno+1
        self.add(path, lines, first, len(lines), module, "Module")
        for item in analysis["functions"] + analysis["classes"]:
            kind = {"method": "Method", "function": "Function"}.get(item.get("kind"), "Class")
            self.add(path, lines, item["line"], item["end_line"], item["qualified_name"], kind)
        # A file comprised solely of definitions still needs a module-level target.
        if tree.body and all(isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                             for n in tree.body):
            self.add(path, lines, tree.body[0].lineno, tree.body[0].lineno, module, "Module")

    def finish(self, report):
        if self.full:
            raise RepositoryResourceError
        repo = report["repository"]
        origin = repo["url"] or "local"
        by_location = {(n["path"], n["line"] if n["type"] != "Module" else None): n["id"]
                       for n in report["nodes"] if n["type"] in {"Module","Class","Method","Function"}}
        issues = defaultdict(list)
        for item in report["quality"]["findings"]:
            issues[item["file_path"]].append(item)
        result = []
        for part in sorted(self.parts, key=lambda p: (p["path"], p["start"], p["kind"])):
            path = part["path"]
            line = None if part["kind"] == "Module" else part["definition"]
            node = part.get("node") or by_location.get((path, line)) or by_location.get((path, None))
            matches = [f for f in issues[path] if part["start"] <= f["start_line"] <= part["end"]]
            result.append(dict(part, id=len(result), repository=origin, snapshot=repo["commit_sha"],
                               node=node, findings=[{k: f[k] for k in ("rule_id", "start_line",
                               "explanation", "remediation")} for f in matches[:3]]))
        return result
