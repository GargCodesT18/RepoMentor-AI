"""Resolve syntactic relationships against the local module and binding index."""

from collections import defaultdict
from importlib.util import resolve_name
from pathlib import PurePosixPath
from typing import Literal

from repomentor.analysis.parsing import Binding, ParsedModule, Scope
from repomentor.core.models import Reference, Relationship, Resolution

Outcome = tuple[set[str], str]


def _result(targets: set[str], reason: str) -> Resolution:
    status: Literal["resolved", "unresolved", "ambiguous"] = (
        "ambiguous"
        if len(targets) > 1 or reason.startswith("multiple")
        else "resolved"
        if targets
        else "unresolved"
    )
    return Resolution(status=status, targets=tuple(sorted(targets)), reason=reason)


class Resolver:
    def __init__(self, modules: list[ParsedModule]) -> None:
        self.modules = {module.root.symbol.id: module for module in modules}
        self.by_name: dict[str, list[ParsedModule]] = defaultdict(list)
        self.scopes: dict[str, Scope] = {}
        for module in modules:
            for name in module.names:
                self.by_name[name].append(module)
            self.scopes.update(module.scopes)

    def resolve(self) -> tuple[Relationship, ...]:
        results = []
        for module in self.modules.values():
            for reference in module.references:
                result = _result(*self._targets(module, reference))
                member = None
                if reference.kind == "from_import":
                    member = _result(*self._imported_member(module, reference))
                results.append(
                    Relationship(
                        reference=reference,
                        status=result.status,
                        targets=result.targets,
                        reason=result.reason,
                        imported_member=member,
                    )
                )
        return tuple(
            sorted(
                results,
                key=lambda item: (
                    item.reference.location.path,
                    item.reference.location.line,
                    item.reference.location.column,
                    item.reference.kind,
                    item.reference.expression,
                ),
            )
        )

    def _targets(self, module: ParsedModule, reference: Reference) -> Outcome:
        if reference.kind in {"import", "from_import"}:
            return self._import_targets(module, reference)
        if reference.name is None:
            return set(), "dynamic expression"
        head, *attributes = reference.name.split(".")
        binding, reason = self._lookup(reference, head)
        if binding is None:
            return set(), reason
        if binding.symbol_id:
            targets = self._attributes({binding.symbol_id}, attributes)
        elif binding.reference:
            targets, reason = self._callable_import(module, binding.reference, head, attributes)
            if not targets or reason.startswith("multiple"):
                return targets, reason
        else:
            return set(), "assignment or parameter"
        if reference.kind == "inheritance":
            targets = {target for target in targets if self.scopes[target].symbol.kind == "class"}
        else:
            targets = {
                target
                for target in targets
                if self.scopes[target].symbol.kind in {"function", "method", "class"}
            }
        return (targets, "static local binding") if targets else (set(), "unknown callable member")

    def _lookup(self, reference: Reference, name: str) -> tuple[Binding | None, str]:
        owner = self.scopes[reference.owner_id]
        scope: Scope | None = owner
        eager = True
        while scope is not None:
            if scope is owner or scope.symbol.kind != "class":
                if name in scope.redirected or "*" in scope.bindings:
                    return None, "global, nonlocal, or wildcard binding"
                candidates = scope.bindings.get(name, [])
                if candidates:
                    if len(candidates) > 1:
                        return None, "multiple bindings"
                    binding = candidates[0]
                    if binding.conditional:
                        return None, "conditional binding"
                    if eager and (binding.location.line, binding.location.column) >= (
                        reference.location.line,
                        reference.location.column,
                    ):
                        return None, "binding occurs at or after reference"
                    return binding, "lexical binding"
            if scope.symbol.kind in {"function", "method", "lambda", "comprehension"}:
                eager = False
            parent = scope.symbol.parent_id
            scope = self.scopes[parent] if parent else None
        return None, "no local binding"

    def _module_ids(self, name: str) -> set[str]:
        prefix, _, _ = name.rpartition(".")
        while prefix:
            if any(not module.package for module in self.by_name.get(prefix, [])):
                return set()
            prefix, _, _ = prefix.rpartition(".")
        return {module.root.symbol.id for module in self.by_name.get(name, [])}

    def _base_module(self, module: ParsedModule, reference: Reference) -> str | None:
        if reference.level == 0:
            return reference.expression
        if not module.name:
            return None
        package = module.name if module.package else module.name.rpartition(".")[0]
        if not package or reference.level > len(package.split(".")):
            return None
        return resolve_name("." * reference.level + reference.expression, package)

    def _import_targets(self, module: ParsedModule, reference: Reference) -> Outcome:
        base = self._base_module(module, reference)
        if not base:
            return set(), "relative import outside known package"
        parents = self._module_ids(base)
        if reference.kind == "import" or reference.name is None or reference.name == "*":
            return (parents, "local module") if parents else (set(), "external or unknown module")
        candidates = self._module_ids(f"{base}.{reference.name}")
        if candidates:
            if self._has_binding(parents, reference.name):
                return candidates | parents, "multiple module or package-member candidates"
            return candidates, "local submodule"
        if parents:
            return parents, "local import source module"
        return set(), "external or unknown module"

    def _callable_import(
        self,
        module: ParsedModule,
        ref: Reference,
        head: str,
        attributes: list[str],
    ) -> Outcome:
        base = self._base_module(module, ref)
        if not base:
            return set(), "unknown import source"
        parents = self._module_ids(base)
        if ref.kind == "import":
            if ref.alias is None:
                loaded_suffix = base.split(".")[1:]
                if loaded_suffix and attributes[: len(loaded_suffix)] != loaded_suffix:
                    return set(), "attribute outside imported module"
                if base.split(".")[0] != head:
                    return set(), "unknown import binding"
                attributes = attributes[len(loaded_suffix) :]
            if len(parents) > 1:
                return parents, "multiple local modules"
            return self._attributes(parents, attributes), "local module member"

        members, reason = self._imported_member(module, ref)
        if reason.startswith("multiple"):
            return members, reason
        return self._attributes(members, attributes), "local imported member"

    def _imported_member(self, module: ParsedModule, ref: Reference) -> Outcome:
        if ref.name is None or ref.name == "*":
            return set(), "wildcard or unspecified member"
        base = self._base_module(module, ref)
        if not base:
            return set(), "unknown import source"
        parents = self._module_ids(base)
        submodules = self._module_ids(f"{base}.{ref.name}")
        if len(parents) > 1 or len(submodules) > 1:
            return parents | submodules, "multiple local modules"
        if submodules and self._has_binding(parents, ref.name):
            return parents | submodules, "multiple module or package-member candidates"
        if submodules:
            return submodules, "local submodule member"
        members = self._attributes(parents, [ref.name])
        if members:
            return members, "local imported member"
        return set(), "no supported local member binding"

    def _has_binding(self, candidates: set[str], name: str) -> bool:
        return any(
            name in self.scopes[symbol_id].bindings or "*" in self.scopes[symbol_id].bindings
            for symbol_id in candidates
        )

    def _attributes(self, targets: set[str], attributes: list[str]) -> set[str]:
        for name in attributes:
            found = set()
            for symbol_id in sorted(targets):
                scope = self.scopes[symbol_id]
                if scope.symbol.kind not in {"class", "module"} or "*" in scope.bindings:
                    continue
                bindings = scope.bindings.get(name, [])
                if len(bindings) == 1 and not bindings[0].conditional and bindings[0].symbol_id:
                    found.add(bindings[0].symbol_id)
            targets = found
        return targets


def validate_source_roots(roots: tuple[str, ...]) -> bool:
    return bool(roots) and all(
        root
        and not PurePosixPath(root).is_absolute()
        and ".." not in PurePosixPath(root).parts
        and "\\" not in root
        and ":" not in root
        for root in roots
    )
