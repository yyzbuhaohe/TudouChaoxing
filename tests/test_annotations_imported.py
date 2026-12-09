# -*- coding: utf-8 -*-
"""注解里用到的名字必须在本文件导入了 —— 否则云端 Python 3.10 直接 import 失败。

2026-12-09 云端真的挂了：
    api/base.py:801: def _best_option_index(...) -> Optional[int]:
    NameError: name 'Optional' is not defined

本地 3.14 全绿（PEP 649 延迟求值 + 我们根本没在本地 import 那个分支），
所以在本地怎么点都点不出来。这里用 AST 静态检查，跟 Python 版本无关：
把每个文件注解里出现的名字收集起来，逐个核对"本文件导入过 / 本文件定义过 / 是内置名"。
"""
import ast
import builtins
import os

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["main.py"] + [
    os.path.join("api", f) for f in sorted(os.listdir(os.path.join(REPO, "api"))) if f.endswith(".py")
]

BUILTINS = set(dir(builtins)) | {"True", "False", "None"}


def _annotation_names(node):
    """把注解子树里所有 Name 节点抠出来（List[int] -> List, int）"""
    names = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            base = sub
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                names.add(base.id)
    return names


def _star_exports(modname):
    """解析 `from X import *` 到底带进来哪些名字（静态地看对方的 import + 顶层定义）。"""
    rel = modname.replace(".", os.sep) + ".py"
    path = os.path.join(REPO, rel)
    if not os.path.exists(path):
        return set()
    tree = ast.parse(open(path, encoding="utf-8").read())
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                names.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                if a.name != "*":
                    names.add(a.asname or a.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
    return names


def _defined_and_imported(tree):
    imported, defined = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imported.add((a.asname or a.name.split(".")[0]))
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                if a.name == "*":
                    imported |= _star_exports(node.module or "")
                    continue
                imported.add(a.asname or a.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            defined.add(node.id)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
    return imported, defined


@pytest.mark.parametrize("relpath", FILES)
def test_annotations_only_use_imported_names(relpath):
    path = os.path.join(REPO, relpath)
    tree = ast.parse(open(path, encoding="utf-8").read())
    imported, defined = _defined_and_imported(tree)

    used = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for a in list(node.args.args) + list(node.args.kwonlyargs) + list(node.args.posonlyargs):
                if a.annotation is not None:
                    used |= _annotation_names(a.annotation)
            for a in (node.args.vararg, node.args.kwarg):
                if a is not None and a.annotation is not None:
                    used |= _annotation_names(a.annotation)
            if node.returns is not None:
                used |= _annotation_names(node.returns)
        elif isinstance(node, ast.AnnAssign) and node.annotation is not None:
            used |= _annotation_names(node.annotation)

    missing = sorted(n for n in used if n not in imported and n not in defined and n not in BUILTINS)
    assert not missing, "%s 的注解里用了没导入的名字 %s —— 云端 3.10 会 import 失败" % (relpath, missing)
