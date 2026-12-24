"""Extract source-backed declarations and references from Tree-sitter grammars."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from repomentor.analysis.languages import ECMASCRIPT, NATIVE
from repomentor.core.models import Location, ParseIssue, Reference, ReferenceKind, Symbol

if TYPE_CHECKING:
    from tree_sitter import Language, Node

CLASSES = frozenset(
    {
        "class_declaration",
        "abstract_class_declaration",
        "interface_declaration",
        "class_specifier",
        "struct_specifier",
        "union_specifier",
        "enum_specifier",
        "record_declaration",
        "enum_declaration",
        "annotation_type_declaration",
    }
)
SCRIPT_FUNCTIONS = frozenset(
    {
        "function_declaration",
        "generator_function_declaration",
        "arrow_function",
        "function_expression",
        "function",
        "generator_function",
    }
)
VARIABLES = frozenset({"lexical_declaration", "variable_declaration"})
JAVA_NAMES = frozenset({"identifier", "scoped_identifier"})
DECISION_NODES = frozenset(
    {
        "if_statement",
        "for_statement",
        "for_in_statement",
        "for_range_loop",
        "enhanced_for_statement",
        "while_statement",
        "do_statement",
        "catch_clause",
        "conditional_expression",
        "ternary_expression",
        "case_statement",
        "switch_case",
    }
)
NATIVE_CONDITIONS = frozenset({"preproc_if", "preproc_ifdef", "preproc_elif", "preproc_else"})
SymbolKind = Literal[
    "module", "class", "function", "method", "namespace", "constructor", "declaration"
]


def spelling(node: Node | None) -> str:
    return node.text.decode("utf-8") if node is not None else ""


def field_text(node: Node, name: str) -> str:
    return spelling(node.child_by_field_name(name))


def literal(node: Node | None) -> str | None:
    if node is None or node.type not in {"string", "string_literal", "system_lib_string"}:
        return None
    value = spelling(node)
    if not 2 <= len(value) <= 4096 or "\\" in value or any(ord(char) < 32 for char in value):
        return None
    return value[1:-1] if value[0] in "'\"<" and value[-1] in "'\">" else None


@dataclass
class SyntaxFile:
    dialect: str
    symbols: list[Symbol]
    references: list[Reference] = field(default_factory=list)
    uses: Counter[str] = field(default_factory=Counter)
    imports: dict[str, tuple[Reference, str]] = field(default_factory=dict)
    exports: dict[str, str] = field(default_factory=dict)
    exported_from: dict[str, tuple[Reference, str]] = field(default_factory=dict)
    package: str = ""
    partial: bool = False
    macros: set[str] = field(default_factory=set)
    dynamic_scope: bool = False


@lru_cache(maxsize=8)
def language_for(dialect: str) -> Language:
    from tree_sitter_languages import get_language

    language: Language = get_language(dialect)
    return language


def location(path: str, node: Node) -> Location:
    row, column = node.start_point
    end_row, end_column = node.end_point
    # A parser end at column zero is an exclusive boundary on the following line.
    end_line = end_row + int(bool(end_column) or end_row == row)
    return Location(
        path=path, line=row + 1, column=column, end_line=end_line, end_column=end_column
    )


def java_name(node: Node) -> str:
    parts = []
    cursor: Node | None = node
    while cursor is not None and cursor.type == "scoped_identifier":
        parts.append(field_text(cursor, "name"))
        cursor = cursor.child_by_field_name("scope")
    return ".".join(reversed([*parts, spelling(cursor)]))


def native_declarator(node: Node) -> Node | None:
    # Follow the principal declarator, never a parameter or function-pointer variable.
    cursor = node.child_by_field_name("declarator")
    while cursor is not None and cursor.type in {"pointer_declarator", "reference_declarator"}:
        cursor = cursor.child_by_field_name("declarator") or next(iter(cursor.named_children), None)
    if cursor is None or cursor.type != "function_declarator":
        return None
    name = cursor.child_by_field_name("declarator")
    if name is not None and name.type in {
        "identifier",
        "field_identifier",
        "qualified_identifier",
        "destructor_name",
        "operator_name",
    }:
        return name
    return None


def declaration(node: Node, owner: Symbol, dialect: str) -> tuple[str, SymbolKind] | None:
    kind = node.type
    if kind in CLASSES and node.child_by_field_name("body") is not None:
        return field_text(node, "name"), "class"
    if kind in {"namespace_definition", "internal_module"}:
        return "".join(field_text(node, "name").split()), "namespace"
    if kind in {
        "method_declaration",
        "method_definition",
        "constructor_declaration",
        "compact_constructor_declaration",
    }:
        name = field_text(node, "name")
        return name, "constructor" if "constructor" in kind or name == "constructor" else "method"
    if dialect in ECMASCRIPT:
        if kind in SCRIPT_FUNCTIONS - {"arrow_function", "function_expression", "function"}:
            return field_text(node, "name"), "function"
        if kind == "variable_declarator":
            variable = node.child_by_field_name("name")
            if variable is not None and variable.type == "identifier":
                value = node.child_by_field_name("value")
                return spelling(variable), (
                    "function"
                    if value is not None and value.type in SCRIPT_FUNCTIONS
                    else "declaration"
                )
        if kind in {"type_alias_declaration", "enum_declaration", "function_signature"}:
            return field_text(node, "name"), "declaration"
    if dialect in NATIVE and kind in {"function_definition", "declaration", "field_declaration"}:
        declarator = native_declarator(node)
        if declarator is not None:
            name = "".join(spelling(declarator).split())
            names = name.split("::")
            enclosing = names[-2] if len(names) > 1 else owner.qualified_name.rsplit("::", 1)[-1]
            if names[-1] == enclosing and (len(names) > 1 or owner.kind == "class"):
                return name, "constructor"
            if kind != "function_definition":
                return name, "declaration"
            return name, "method" if owner.kind == "class" or len(names) > 1 else "function"
    return None


class Extractor:
    def __init__(self, path: str, dialect: str, root: Node, lines: int) -> None:
        self.path = path
        self.dialect = dialect
        self.root = root
        module = Symbol(
            id=f"{path}::<module>",
            qualified_name=path,
            kind="module",
            parent_id=None,
            location=Location(path=path, line=1, column=0, end_line=max(1, lines), end_column=0),
        )
        self.file = SyntaxFile(dialect, [module], partial=root.has_error)
        self.error_line: int | None = None

    def reference(
        self,
        kind: ReferenceKind,
        node: Node,
        owner: Symbol,
        expression: str,
        name: str | None = None,
        *,
        alias: str | None = None,
        conditional: bool = False,
    ) -> Reference:
        info = Reference(
            kind=kind,
            location=location(self.path, node),
            owner_id=owner.id,
            expression=expression[:512],
            name=name,
            alias=alias,
            conditional=conditional,
        )
        self.file.references.append(info)
        return info

    def script_reference(self, node: Node, owner: Symbol) -> None:
        if node.type in {"import_statement", "export_statement"}:
            source = node.child_by_field_name("source")
            require = next(
                (n for n in node.named_children if n.type == "import_require_clause"), None
            )
            if require is not None:
                source = require.child_by_field_name("source")
            info = None
            if source is not None:
                info = self.reference(
                    "import" if node.type == "import_statement" else "export",
                    source,
                    owner,
                    spelling(source),
                    literal(source),
                )
            for clause in node.named_children:
                if (
                    clause.type == "import_clause"
                    and info is not None
                    and not any(t.type == "type" for t in node.children)
                ):
                    for child in clause.named_children:
                        if child.type == "identifier":
                            self.file.imports[spelling(child)] = (info, "default")
                        if child.type == "named_imports":
                            for item in child.named_children:
                                name = field_text(item, "name")
                                alias = field_text(item, "alias") or name
                                if name and not any(t.type == "type" for t in item.children):
                                    self.file.imports[alias] = (info, name)
                if clause.type == "export_clause":
                    for item in clause.named_children:
                        name = field_text(item, "name")
                        exported = field_text(item, "alias") or name
                        if name and info is not None:
                            self.file.exported_from[exported] = (info, name)
                        elif name:
                            self.file.exports[exported] = name
            return
        if node.type not in {"call_expression", "new_expression"}:
            return
        callee = node.child_by_field_name("function") or node.child_by_field_name("constructor")
        if callee is None:
            return
        value = spelling(callee)
        if value == "eval" and callee.type == "identifier":
            self.file.dynamic_scope = True
        args = node.child_by_field_name("arguments")
        parts = [child for child in args.named_children if child.type != "comment"] if args else []
        if callee.type == "import":
            specifier = literal(parts[0]) if parts else None
            self.reference(
                "import",
                parts[0] if parts else callee,
                owner,
                spelling(parts[0]) if specifier else "import(…)",
                specifier,
            )
        elif (
            callee.type == "identifier"
            and value == "require"
            and len(parts) == 1
            and literal(parts[0])
        ):
            self.reference(
                "import", parts[0], owner, spelling(parts[0]), literal(parts[0]), alias="require"
            )
        else:
            self.reference(
                "call", callee, owner, value, value if callee.type == "identifier" else None
            )

    def extract(self) -> SyntaxFile:
        java = self.dialect == "java"
        native = self.dialect in NATIVE
        script = self.dialect in ECMASCRIPT
        if java:
            for node in self.root.named_children:
                if node.type == "package_declaration":
                    match = next((n for n in node.named_children if n.type in JAVA_NAMES), None)
                    if match is not None:
                        self.file.package = java_name(match)
                    break
        pending: list[tuple[Node, Symbol, str | None, bool]] = [
            (self.root, self.file.symbols[0], None, False)
        ]
        decisions: Counter[str] = Counter()
        while pending:
            node, owner, exported, conditional = pending.pop()
            if node.is_missing or node.type == "ERROR":
                if self.error_line is None:
                    self.error_line = node.start_point[0] + 1
                continue
            label = declaration(node, owner, self.dialect)
            if label and 0 < len(label[0]) <= 512:
                name, kind = label
                loc = location(self.path, node)
                separator = "::" if native else "."
                prefix = (
                    self.file.package if java and owner.kind == "module" else owner.qualified_name
                )
                if java and owner.kind == "module" and not self.file.package:
                    prefix = ""
                symbol = Symbol(
                    id=f"{self.path}::{kind}:{loc.line}:{loc.column}",
                    qualified_name=f"{prefix}{separator}{name}" if prefix else name,
                    kind=kind,
                    parent_id=owner.id,
                    location=loc,
                    is_async=script and any(child.type == "async" for child in node.children),
                )
                self.file.symbols.append(symbol)
                if kind != "declaration":
                    owner = symbol
                if exported:
                    self.file.exports[name if exported == "named" else "default"] = name
                exported = None
            if script:
                if node.type == "with_statement":
                    self.file.dynamic_scope = True
                self.script_reference(node, owner)
                if node.type in {
                    "identifier",
                    "shorthand_property_identifier_pattern",
                    "shorthand_property_identifier",
                }:
                    parent = node.parent
                    if parent is None or (
                        parent.type not in {"export_specifier", "import_specifier", "import_clause"}
                        and not (
                            parent.type in {"call_expression", "new_expression"}
                            and node
                            in (
                                parent.child_by_field_name("function"),
                                parent.child_by_field_name("constructor"),
                            )
                        )
                    ):
                        self.file.uses[spelling(node)] += 1
            elif native and node.type == "preproc_include":
                source = node.child_by_field_name("path")
                self.reference(
                    "include",
                    source or node,
                    owner,
                    spelling(source),
                    literal(source),
                    conditional=conditional,
                )
            elif native and node.type in {"preproc_def", "preproc_function_def"}:
                self.file.macros.add(field_text(node, "name"))
            elif native and node.type == "identifier":
                parent = node.parent
                if parent is None or parent.type != "call_expression":
                    self.file.uses[spelling(node)] += 1
            elif native and node.type == "call_expression":
                callee = node.child_by_field_name("function")
                if callee is not None:
                    value = spelling(callee)
                    target = (
                        "".join(value.split())
                        if callee.type in {"identifier", "qualified_identifier"}
                        else None
                    )
                    self.reference("call", callee, owner, value, target, conditional=conditional)
            elif java and node.type == "import_declaration":
                match = next((n for n in node.named_children if n.type in JAVA_NAMES), None)
                if match is not None:
                    name = java_name(match)
                    static = any(n.type == "static" for n in node.children)
                    wildcard = any(n.type == "asterisk" for n in node.named_children)
                    if static and not wildcard:
                        name = name.rpartition(".")[0]
                    self.reference(
                        "import",
                        node,
                        owner,
                        spelling(node),
                        None if wildcard and not static else name,
                    )
            if node.type in DECISION_NODES:
                decisions[owner.id] += 1
            if native and node.type in NATIVE_CONDITIONS:
                conditional = True
            for child in reversed(node.children if node.has_error else node.named_children):
                mode = exported if node.type in VARIABLES else None
                if node.type == "export_statement" and child == node.child_by_field_name(
                    "declaration"
                ):
                    mode = "default" if any(n.type == "default" for n in node.children) else "named"
                if child.is_named or child.is_missing:
                    pending.append((child, owner, mode, conditional))
        self.file.symbols = [
            symbol.model_copy(update={"decision_points": decisions[symbol.id]})
            if decisions[symbol.id]
            else symbol
            for symbol in self.file.symbols
        ]
        return self.file


def parse_source(
    path: str, data: bytes, dialect: str
) -> tuple[SyntaxFile | None, ParseIssue | None]:
    try:
        from tree_sitter import Parser

        data = data.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        # Ambiguous .h files use the C++ grammar, which also recognizes common C syntax.
        parser = Parser()
        parser.set_language(language_for("cpp" if dialect == "header" else dialect))
        tree = parser.parse(data)
        extractor = Extractor(path, dialect, tree.root_node, len(data.splitlines()))
        result = extractor.extract()
    except (ImportError, OSError, ValueError, TypeError, AttributeError, RecursionError) as error:
        return None, ParseIssue(
            path=path, line=None, reason=f"{dialect} parser unavailable: {type(error).__name__}"
        )
    issue = None
    if result.partial:
        issue = ParseIssue(
            path=path, line=extractor.error_line, reason=f"{dialect} syntax recovered partially"
        )
    return result, issue
