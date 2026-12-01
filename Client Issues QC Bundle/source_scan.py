"""AST helpers over tests/test_output.py used by every item checker.

Run: imported by bundle_model and the item<N>_qc.py scripts; not run directly.
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import ast
from collections.abc import Iterator, Mapping


def dotted(node: ast.AST) -> str:
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):  # noqa: IF_VARIANT_OK - filtering walk
        parts.append(current.id)
    elif isinstance(current, ast.Call):  # noqa: IF_VARIANT_OK - filtering walk
        parts.append(dotted(current.func) or "")
    parts.reverse()
    return ".".join(part for part in parts if part)


def tail(node: ast.AST) -> str:
    chain = dotted(node)
    return chain.rsplit(".", 1)[-1] if chain else ""


def docstring_ids(tree: ast.Module) -> frozenset[int]:
    ids: set[int] = set()
    for owner in ast.walk(tree):
        body = getattr(owner, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            if isinstance(first.value.value, str):
                ids.add(id(first.value))
    return frozenset(ids)


def string_constants(tree: ast.Module) -> list[tuple[int, str]]:
    skip = docstring_ids(tree)
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in skip:
                continue
            out.append((getattr(node, "lineno", 0), node.value))
    return out


def module_constants(tree: ast.Module) -> Mapping[str, ast.expr]:
    assignments: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                assignments[target.id] = node.value
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.value is not None:
                assignments[node.target.id] = node.value
    return assignments


def literal_strings(
    node: ast.expr, constants: Mapping[str, ast.expr]
) -> Iterator[tuple[int, str]]:
    resolved: ast.expr = node
    if isinstance(resolved, ast.Name) and resolved.id in constants:
        resolved = constants[resolved.id]
    if isinstance(resolved, ast.Constant) and isinstance(resolved.value, str):
        yield (getattr(resolved, "lineno", 0), resolved.value)
        return
    if isinstance(resolved, ast.Tuple | ast.List | ast.Set):
        for elt in resolved.elts:
            yield from literal_strings(elt, constants)


def number_value(node: ast.expr, constants: Mapping[str, ast.expr]) -> float | None:
    resolved: ast.expr = node
    if isinstance(resolved, ast.Name) and resolved.id in constants:
        resolved = constants[resolved.id]
    if isinstance(resolved, ast.UnaryOp) and isinstance(resolved.op, ast.USub):
        inner = number_value(resolved.operand, constants)
        return -inner if inner is not None else None
    if isinstance(resolved, ast.Constant) and isinstance(resolved.value, bool):
        return None
    if isinstance(resolved, ast.Constant) and isinstance(resolved.value, int | float):
        return float(resolved.value)
    return None


def keyword_value(call: ast.Call, name: str) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def timeout_handler_ids(tree: ast.Module) -> frozenset[int]:
    out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            try:
                label = ast.unparse(node.type)
            except (AttributeError, ValueError):
                label = ""
            if "TimeoutExpired" in label:
                for child in ast.walk(node):
                    out.add(id(child))
            continue
        if isinstance(node, ast.Try):
            for handler in node.handlers:
                if handler.type is None:
                    continue
                try:
                    label = ast.unparse(handler.type)
                except (AttributeError, ValueError):
                    continue
                if "TimeoutExpired" in label:
                    for stmt in node.body + node.orelse + node.finalbody:
                        for child in ast.walk(stmt):
                            out.add(id(child))
                    break
    return frozenset(out)


def function_owners(tree: ast.Module) -> Mapping[int, ast.FunctionDef | ast.AsyncFunctionDef]:
    owners: dict[int, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for top in tree.body:
        if isinstance(top, ast.FunctionDef | ast.AsyncFunctionDef):
            for child in ast.walk(top):
                owners.setdefault(id(child), top)
    return owners


def criterion_call(function: ast.FunctionDef) -> ast.Call | None:
    for decorator in function.decorator_list:
        candidate = decorator.func if isinstance(decorator, ast.Call) else decorator
        if tail(candidate) == "criterion":
            if isinstance(decorator, ast.Call):
                return decorator
            return ast.Call(func=decorator, args=[], keywords=[])
    return None


def criterion_description(decorator: ast.Call) -> str:
    bound = keyword_value(decorator, "description")
    if isinstance(bound, ast.Constant) and isinstance(bound.value, str):
        return bound.value
    if decorator.args:
        first = decorator.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    return ""


def except_classes(func: ast.FunctionDef | ast.AsyncFunctionDef) -> frozenset[str]:
    names: set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            handler_type = node.type
            items = (
                handler_type.elts
                if isinstance(handler_type, ast.Tuple)
                else [handler_type]
            )
            for item in items:
                name = tail(item) if isinstance(item, ast.Attribute | ast.Name) else ""
                if name:
                    names.add(name)
    return frozenset(names)
