import ast
import re


def validate(test):
    if not isinstance(test, dict):
        raise ValueError("测试必须是对象")
    name, code = test.get("name", ""), test.get("code", "")
    if not isinstance(name, str) or not re.fullmatch(r"test_[A-Za-z0-9_]+", name):
        raise ValueError("测试名称必须以 test_ 开头并仅含英文字母、数字和下划线")
    tree = ast.parse(code)
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError("每个用例必须且只能包含一个测试函数")
    node = tree.body[0]
    if node.name != name or node.decorator_list or node.args.args or node.args.posonlyargs or node.args.kwonlyargs or node.args.vararg or node.args.kwarg:
        raise ValueError("测试名称不匹配，或使用了不支持的参数/装饰器")
    if node.returns:
        raise ValueError("测试函数不应包含返回类型注解")
    if not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "target" for n in ast.walk(node)):
        raise ValueError("测试必须调用 target")
    if not any(isinstance(n, ast.Assert) or (isinstance(n, ast.With) and any(
        isinstance(item.context_expr, ast.Call) and ast.unparse(item.context_expr.func) == "pytest.raises" for item in n.items)) for n in ast.walk(node)):
        raise ValueError("测试缺少 assert 或 pytest.raises")
    # This is a lint guard, NOT a security sandbox. Docker supplies the security boundary.
    banned = {"eval", "exec", "compile", "open", "__import__", "getattr", "setattr", "globals", "locals", "vars", "breakpoint", "input"}
    for child in ast.walk(node):
        if isinstance(child, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.AsyncFunctionDef)):
            raise ValueError("测试含不支持的语句")
        if isinstance(child, ast.Name) and (child.id in banned or child.id.startswith("__")):
            raise ValueError("测试含禁止的动态或外部访问")
        if isinstance(child, ast.Attribute) and (child.attr.startswith("_") or child.attr in {"skip", "xfail", "exit", "main"}):
            raise ValueError("测试含不支持的属性访问")
    return test


def audit(test, context):
    evidence = test.get("evidence") or {}
    if not isinstance(evidence, dict):
        evidence = {}
    source, quote = evidence.get("source"), evidence.get("quote")
    supported = (source in {"docstring", "requirements", "existing_tests"}
                 and isinstance(quote, str) and len(quote.strip()) >= 4
                 and quote in context.get(source, ""))
    return {"name": test["name"], "status": "evidence_linked" if supported else "pending_review",
            "reason": "引用可定位；语义正确性仍需人工审核" if supported else "缺少可定位的行为依据",
            "evidence": evidence, "scenario": test.get("scenario", "")}
