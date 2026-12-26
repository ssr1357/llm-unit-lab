"""Static analysis only: never import the user's module in the controller."""
import ast
import hashlib
import json
import tokenize
from pathlib import Path


def analyze(path: Path, function: str, requirements: str = "", existing_tests: str = "",
            token_budget: int = 12000) -> dict:
    path = Path(path).resolve()
    with tokenize.open(path) as stream:
        source = stream.read()
    tree = ast.parse(source, filename=str(path))
    functions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if function not in functions:
        raise ValueError(f"未找到顶层函数 {function}；可选：{', '.join(functions)}")
    target = functions[function]
    if isinstance(target, ast.AsyncFunctionDef):
        raise ValueError("当前版本支持同步顶层函数，不支持 async 函数")
    definitions = {}
    imports = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.append(ast.get_source_segment(source, node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definitions[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for child in ast.walk(node):
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                    definitions[child.id] = node
    seen = {function}
    pending = [target]
    dependencies = []
    while pending:
        node = pending.pop()
        for name in sorted({n.id for n in ast.walk(node) if isinstance(n, ast.Name)}):
            if name in definitions and name not in seen:
                seen.add(name)
                dependency = definitions[name]
                pending.append(dependency)
                text = ast.get_source_segment(source, dependency)
                if text not in dependencies:
                    dependencies.append(text)
    branches = []
    for node in ast.walk(target):
        if isinstance(node, (ast.If, ast.While, ast.IfExp, ast.For, ast.Try, ast.Match)):
            condition = getattr(node, "test", getattr(node, "iter", getattr(node, "subject", None)))
            branches.append({"line": node.lineno, "kind": type(node).__name__,
                             "condition": ast.unparse(condition) if condition else "exception handlers",
                             "variables": sorted({n.id for n in ast.walk(condition or node) if isinstance(n, ast.Name)})})
    context = {"path": str(path), "sha256": hashlib.sha256(source.encode()).hexdigest(),
               "function": function, "signature": f"{function}({ast.unparse(target.args)})",
               "return_annotation": ast.unparse(target.returns) if target.returns else None,
               "docstring": ast.get_docstring(target) or "", "requirements": requirements,
               "existing_tests": existing_tests, "source": ast.get_source_segment(source, target),
               "start_line": target.lineno, "end_line": target.end_lineno,
               "imports": imports, "dependencies": dependencies, "branches": branches,
               "omitted_dependencies": 0, "budget_note": "Conservative UTF-8 byte budget; not a model tokenizer."}
    # UTF-8 bytes conservatively bound common byte-based tokenizers. Never silently truncate evidence.
    while len(json.dumps(context, ensure_ascii=False).encode()) > token_budget and context["dependencies"]:
        context["dependencies"].pop()
        context["omitted_dependencies"] += 1
    if len(json.dumps(context, ensure_ascii=False).encode()) > token_budget:
        raise ValueError("目标函数与行为依据超过上下文预算，请增加 --context-budget")
    return context
