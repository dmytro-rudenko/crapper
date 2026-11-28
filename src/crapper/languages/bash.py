"""Bash functions, the `<main>` unit, and cyclomatic complexity.

Each `function_definition` is a unit. Code outside functions is one more unit,
`<main>`, that spans the whole file. Each unit lists as holes the functions
defined directly inside it, at any depth of `if`, `case` or loops but not inside
another function.

Decisions are `if`, `elif`, `for`, `for ((...))`, `while`, `until`, each case
item, `?:`, a `&&` or `||` between commands or inside `[[ ]]`, and `-a` / `-o`
inside `[ ]`. A nested function is scored alone.
"""

from crapper.languages.treesitter import (
    complexity,
    descendants,
    end_line,
    node_text,
    parse,
    start_line,
    strip_root,
)
from crapper.model import Function

_DECISION_NODES = {
    "if_statement",
    "elif_clause",
    "for_statement",
    "c_style_for_statement",
    "while_statement",
    "case_item",
    "ternary_expression",
}
_LOGIC_PARENTS = {"list", "binary_expression"}
_SUFFIXES = (".sh", ".bash")


def _is_decision(node) -> bool:
    if node.type in _DECISION_NODES:
        return True
    if node.type in {"&&", "||"}:
        return node.parent.type in _LOGIC_PARENTS
    if node.type == "test_operator":
        return node.parent.type == "binary_expression" and node.text in {b"-a", b"-o"}
    return False


def _skip(node) -> bool:
    return node.type == "function_definition"


def _holes(unit) -> tuple[tuple[int, int], ...]:
    """Line spans of the functions defined directly inside `unit`, not deeper ones."""

    found = []
    stack = list(reversed(unit.children))
    while stack:
        current = stack.pop()
        if current.type == "function_definition":
            found.append((start_line(current), end_line(current)))
            continue
        stack.extend(reversed(current.children))
    return tuple(found)


def _namespace(path: str, source_root: str | None) -> str:
    relative = strip_root(path.replace("\\", "/"), source_root)
    for suffix in _SUFFIXES:
        if relative.endswith(suffix):
            relative = relative[: -len(suffix)]
            break
    return relative.replace("/", ".")


def functions_in_source(
    source: str, path: str, source_root: str | None = None
) -> list[Function]:
    data, tree = parse(source, "bash")
    root = tree.root_node
    namespace = _namespace(path, source_root)
    units: list[Function] = []
    for node in descendants(root):
        if node.type != "function_definition":
            continue
        body = node.child_by_field_name("body")
        units.append(
            Function(
                name=node_text(data, node.child_by_field_name("name")),
                namespace=namespace,
                complexity=complexity(body, _is_decision, _skip),
                start_line=start_line(node),
                end_line=end_line(node),
                path=path,
                language="bash",
                start_byte=node.start_byte,
                end_byte=node.end_byte,
                holes=_holes(body),
            )
        )
    top_level = root.named_children
    if any(n.type not in {"function_definition", "comment"} for n in top_level):
        newlines = data.count(b"\n")
        units.append(
            Function(
                name="<main>",
                namespace=namespace,
                complexity=complexity(root, _is_decision, _skip),
                start_line=1,
                end_line=newlines if data.endswith(b"\n") else newlines + 1,
                path=path,
                language="bash",
                start_byte=0,
                end_byte=len(data),
                holes=_holes(root),
            )
        )
    return units
