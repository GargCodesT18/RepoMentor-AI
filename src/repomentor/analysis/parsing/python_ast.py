"""Extract Python syntax, lexical scopes, and bindings from source bytes."""

import ast
import sys
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal

from repomentor.core.models import Location, Parameter, ParseIssue, Reference, Symbol

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
ComprehensionNode = ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp

DECISIONS = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.Match)


@dataclass(frozen=True)
class Binding:
    kind: Literal["symbol", "import", "unknown"]
    location: Location
    symbol_id: str | None = None
    reference: Reference | None = None
    conditional: bool = False


@dataclass
class Scope:
    symbol: Symbol
    bindings: dict[str, list[Binding]] = field(default_factory=dict)
    redirected: set[str] = field(default_factory=set)
    decision_points: int = 0


@dataclass
class ParsedModule:
    names: tuple[str, ...]
    package: bool
    scopes: dict[str, Scope]
    references: list[Reference]

    @property
    def root(self) -> Scope:
        return next(iter(self.scopes.values()))

    @property
    def name(self) -> str | None:
        return self.names[0] if self.names else None


def module_names(path: str, roots: tuple[str, ...]) -> tuple[str, ...]:
    file = PurePosixPath(path)
    candidates = sorted(map(PurePosixPath, roots), key=lambda root: -len(root.parts))
    names = []
    for root in candidates:
        if file.is_relative_to(root):
            parts = list(file.relative_to(root).with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts.pop()
            if parts and all(part.isidentifier() for part in parts):
                names.append(".".join(parts))
    return tuple(dict.fromkeys(names))


def dotted_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = dotted_name(node.value)
        if parent:
            return f"{parent}.{node.attr}"
    return None


def expression_label(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        return f"{expression_label(node.func)}()"
    if isinstance(node, ast.Subscript):
        return f"{expression_label(node.value)}[...]"
    return dotted_name(node) or f"<{type(node).__name__}>"


def parameters(args: ast.arguments) -> tuple[Parameter, ...]:
    positional = args.posonlyargs + args.args
    first_default = len(positional) - len(args.defaults)
    records = [
        Parameter(
            name=arg.arg,
            kind="positional_only" if i < len(args.posonlyargs) else "positional",
            has_default=i >= first_default,
            has_annotation=arg.annotation is not None,
        )
        for i, arg in enumerate(positional)
    ]
    if args.vararg:
        records.append(
            Parameter(
                name=args.vararg.arg,
                kind="vararg",
                has_annotation=args.vararg.annotation is not None,
            )
        )
    records.extend(
        Parameter(
            name=arg.arg,
            kind="keyword_only",
            has_default=default is not None,
            has_annotation=arg.annotation is not None,
        )
        for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True)
    )
    if args.kwarg:
        records.append(
            Parameter(
                name=args.kwarg.arg,
                kind="kwarg",
                has_annotation=args.kwarg.annotation is not None,
            )
        )
    return tuple(records)


class Extractor(ast.NodeVisitor):
    def __init__(self, path: str, names: tuple[str, ...], end_line: int) -> None:
        self.path = path
        module = Symbol(
            id=f"{path}::<module>",
            qualified_name=names[0] if names else path,
            kind="module",
            parent_id=None,
            location=Location(path=path, line=1, column=0, end_line=end_line, end_column=0),
        )
        self.scope = Scope(module)
        self.result = ParsedModule(
            names,
            PurePosixPath(path).stem == "__init__",
            {module.id: self.scope},
            [],
        )
        self.conditional_depth = 0

    def location(self, node: ast.AST) -> Location:
        line = int(getattr(node, "lineno", 1))
        column = int(getattr(node, "col_offset", 0))
        return Location(
            path=self.path,
            line=line,
            column=column,
            end_line=getattr(node, "end_lineno", None) or line,
            end_column=getattr(node, "end_col_offset", None) or column,
        )

    def bind(
        self,
        name: str,
        node: ast.AST,
        *,
        symbol: Symbol | None = None,
        reference: Reference | None = None,
    ) -> None:
        binding = Binding(
            kind="symbol" if symbol else "import" if reference else "unknown",
            location=self.location(node),
            symbol_id=symbol.id if symbol else None,
            reference=reference,
            conditional=self.conditional_depth > 0,
        )
        self.scope.bindings.setdefault(name, []).append(binding)

    def reference(
        self,
        kind: Literal["import", "from_import", "call", "inheritance"],
        node: ast.AST,
        expression: str,
        *,
        name: str | None = None,
        alias: str | None = None,
        level: int = 0,
    ) -> Reference:
        ref = Reference(
            kind=kind,
            conditional=self.conditional_depth > 0,
            owner_id=self.scope.symbol.id,
            location=self.location(node),
            expression=expression,
            name=name,
            alias=alias,
            level=level,
        )
        self.result.references.append(ref)
        return ref

    def symbol(
        self,
        node: ast.AST,
        name: str,
        kind: Literal["class", "function", "method", "lambda", "comprehension"],
        *,
        params: tuple[Parameter, ...] = (),
        decorators: tuple[str, ...] = (),
        bases: tuple[str, ...] = (),
    ) -> Symbol:
        loc = self.location(node)
        parent = self.scope.symbol
        return Symbol(
            id=f"{parent.id}/{name}:{loc.line}:{loc.column}",
            parent_id=parent.id,
            qualified_name=f"{parent.qualified_name}.{name}",
            kind=kind,
            location=loc,
            is_async=isinstance(node, ast.AsyncFunctionDef),
            parameters=params,
            decorators=decorators,
            bases=bases,
        )

    def visit_body(self, symbol: Symbol, body: list[ast.AST]) -> None:
        parent, depth = self.scope, self.conditional_depth
        self.scope = Scope(symbol)
        self.result.scopes[symbol.id] = self.scope
        self.conditional_depth = 0
        for param in symbol.parameters:
            self.scope.bindings[param.name] = [Binding("unknown", symbol.location)]
        for child in body:
            self.visit(child)
        self.scope, self.conditional_depth = parent, depth

    def visit_FunctionDef(self, node: FunctionNode) -> None:
        symbol = self.symbol(
            node,
            node.name,
            "method" if self.scope.symbol.kind == "class" else "function",
            params=parameters(node.args),
            decorators=tuple(expression_label(item) for item in node.decorator_list),
        )
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.visit(node.args)
        if node.returns:
            self.visit(node.returns)
        self.bind(node.name, node, symbol=symbol)
        self.visit_body(symbol, list(node.body))

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        bases = tuple(expression_label(base) for base in node.bases)
        symbol = self.symbol(
            node,
            node.name,
            "class",
            bases=bases,
            decorators=tuple(expression_label(item) for item in node.decorator_list),
        )
        for decorator in node.decorator_list:
            self.visit(decorator)
        for base in node.bases:
            target = dotted_name(base.value if isinstance(base, ast.Subscript) else base)
            self.reference("inheritance", base, expression_label(base), name=target)
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword)
        self.bind(node.name, node, symbol=symbol)
        self.visit_body(symbol, list(node.body))

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.visit(node.args)
        symbol = self.symbol(node, "<lambda>", "lambda", params=parameters(node.args))
        self.visit_body(symbol, [node.body])

    def visit_ListComp(self, node: ComprehensionNode) -> None:
        # Python evaluates the first iterable in the enclosing scope.
        first, *rest = node.generators
        self.visit(first.iter)
        body: list[ast.AST] = [first.target, *first.ifs, *rest]
        body.extend([node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt])
        symbol = self.symbol(node, "<comprehension>", "comprehension")
        self.visit_body(symbol, body)

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        scope = self.scope
        while self.scope.symbol.kind == "comprehension":
            parent = self.scope.symbol.parent_id
            assert parent is not None
            self.scope = self.result.scopes[parent]
        self.visit(node.target)
        self.scope = scope

    def visit_Import(self, node: ast.Import) -> None:
        for item in node.names:
            ref = self.reference("import", item, item.name, alias=item.asname)
            self.bind(item.asname or item.name.partition(".")[0], item, reference=ref)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for item in node.names:
            ref = self.reference(
                "from_import",
                item,
                node.module or "",
                name=item.name,
                alias=item.asname,
                level=node.level,
            )
            self.bind(item.asname or item.name, item, reference=ref)

    def visit_Call(self, node: ast.Call) -> None:
        self.reference("call", node, expression_label(node.func), name=dotted_name(node.func))
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id, node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.bind(node.name, node)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        if node.name:
            self.bind(node.name, node)
        self.generic_visit(node)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        if node.name:
            self.bind(node.name, node)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest:
            self.bind(node.rest, node)
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global | ast.Nonlocal) -> None:
        self.scope.redirected.update(node.names)

    visit_Nonlocal = visit_Global

    def visit_If(self, node: ast.If | ast.While | ast.IfExp) -> None:
        self.visit(node.test)
        self.conditional_depth += 1
        if isinstance(node, ast.IfExp):
            self.visit(node.body)
            self.visit(node.orelse)
        else:
            for statement in (*node.body, *node.orelse):
                self.visit(statement)
        self.conditional_depth -= 1

    visit_While = visit_If
    visit_IfExp = visit_If

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.visit(node.values[0])
        self.conditional_depth += 1
        for value in node.values[1:]:
            self.visit(value)
        self.conditional_depth -= 1

    def visit(self, node: ast.AST) -> None:
        if isinstance(node, DECISIONS):
            self.scope.decision_points += 1
        elif isinstance(node, ast.BoolOp):
            self.scope.decision_points += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            self.scope.decision_points += 1 + len(node.ifs)
        branched = isinstance(node, (ast.Try, ast.Match, ast.For, ast.AsyncFor))
        self.conditional_depth += int(branched)
        super().visit(node)
        self.conditional_depth -= int(branched)


def parse(
    path: str,
    source: bytes,
    roots: tuple[str, ...],
) -> tuple[ParsedModule | None, ParseIssue | None]:
    try:
        tree = ast.parse(source, filename=path)
        extractor = Extractor(path, module_names(path, roots), max(1, len(source.splitlines())))
        extractor.visit(tree)
    except SyntaxError as error:
        return None, ParseIssue(
            path=path,
            line=error.lineno,
            reason=f"Syntax unsupported by the Python {sys.version_info.major}.{sys.version_info.minor} parser",
        )
    except (RecursionError, ValueError, UnicodeError):
        return None, ParseIssue(path=path, line=None, reason="Unsupported Python source")
    for scope in extractor.result.scopes.values():
        scope.symbol = scope.symbol.model_copy(update={"decision_points": scope.decision_points})
    return extractor.result, None
