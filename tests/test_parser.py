import pytest

from backend.app.analyzer.parser import analyze_source


def test_analyze_source_extracts_structures_and_qualified_names() -> None:
    source = '''"""Module documentation."""
import os as operating_system
from pathlib import Path


class Greeter:
    """A friendly helper."""

    def greet(self, name: str = "world", /, loud: bool = False) -> str:
        """Return a greeting."""
        message = make_message(name)
        return message.upper() if loud else message


def make_message(name: str) -> str:
    return f"Hello, {name}"
'''

    result = analyze_source(source, "greetings.py")

    assert result["filename"] == "greetings.py"
    assert result["classes"] == [
        {
            "name": "Greeter",
            "qualified_name": "Greeter",
            "docstring": "A friendly helper.",
            "line": 6,
            "end_line": 12,
            "bases": [],
        }
    ]
    assert [function["qualified_name"] for function in result["functions"]] == [
        "Greeter.greet",
        "make_message",
    ]
    method = result["functions"][0]
    assert method["kind"] == "method"
    assert method["docstring"] == "Return a greeting."
    assert method["line"] == 9
    assert method["parameters"] == [
        {"name": "self", "kind": "positional_only", "annotation": None, "default": None},
        {"name": "name", "kind": "positional_only", "annotation": "str", "default": "'world'"},
        {"name": "loud", "kind": "positional_or_keyword", "annotation": "bool", "default": "False"},
    ]
    assert result["imports"] == [
        {
            "kind": "import",
            "module": None,
            "level": 0,
            "names": [{"name": "os", "alias": "operating_system"}],
            "line": 2,
        },
        {
            "kind": "from",
            "module": "pathlib",
            "level": 0,
            "names": [{"name": "Path", "alias": None}],
            "line": 3,
        },
    ]
    assert result["calls"] == [
        {"name": "make_message", "enclosing_scope": "Greeter.greet", "line": 11},
        {"name": "message.upper", "enclosing_scope": "Greeter.greet", "line": 12},
    ]


def test_analyze_source_counts_async_nested_functions_and_line_statistics() -> None:
    source = (
        "# module comment\n"
        "\n"
        "class Outer:\n"
        "    async def run(self, value, *args, enabled=True, **kwargs):\n"
        "        def nested(item):\n"
        "            return item\n"
        "        return await nested(value)  # inline comment\n"
    )

    result = analyze_source(source)

    assert result["functions"][0]["is_async"] is True
    assert result["functions"][0]["qualified_name"] == "Outer.run"
    assert result["functions"][0]["parameters"] == [
        {"name": "self", "kind": "positional_or_keyword", "annotation": None, "default": None},
        {"name": "value", "kind": "positional_or_keyword", "annotation": None, "default": None},
        {"name": "args", "kind": "var_positional", "annotation": None, "default": None},
        {"name": "enabled", "kind": "keyword_only", "annotation": None, "default": "True"},
        {"name": "kwargs", "kind": "var_keyword", "annotation": None, "default": None},
    ]
    assert result["functions"][1]["qualified_name"] == "Outer.run.nested"
    assert result["functions"][1]["kind"] == "function"
    assert result["calls"] == [
        {"name": "nested", "enclosing_scope": "Outer.run", "line": 7}
    ]
    assert result["statistics"] == {
        "total_lines": 7,
        "blank_lines": 1,
        "comment_lines": 1,
        "code_lines": 5,
        "functions": 1,
        "methods": 1,
        "classes": 1,
        "import_statements": 0,
        "calls": 1,
        "parameters": 6,
    }


def test_analyze_source_does_not_execute_analyzed_code(tmp_path) -> None:
    marker = tmp_path / "must_not_exist.txt"
    source = (
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('executed')\n"
    )

    result = analyze_source(source)

    assert "Path" in [call["name"] for call in result["calls"]]
    assert not marker.exists()


def test_analyze_source_raises_syntax_error_for_invalid_source() -> None:
    with pytest.raises(SyntaxError):
        analyze_source("def broken(:\n    pass\n", "broken.py")


def test_analyze_source_handles_empty_ast_content() -> None:
    result = analyze_source("# just a comment\n\n")

    assert result["functions"] == []
    assert result["classes"] == []
    assert result["statistics"]["comment_lines"] == 1
    assert result["statistics"]["blank_lines"] == 1
