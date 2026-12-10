"""Prevalence of the classbody patterns in the audit's tasks (adapted from scripts/static_departures.py).

For every trajectory of every audited task and every partially witnessed non-verifier Python file,
compare the witnessed line set with the real file (git show base_commit:path) and count classes whose
header line is witnessed while a statement at the top level of the class body is hidden (its first
line, decorators included, unwitnessed), by pattern. Witnessed lines stand in for the lines the ghost
keeps (repair can drop a few more; that only adds hidden lines). Sequential, no pool.

    python scripts/redteam_classbody_prevalence.py TASKS_DIR OUT.json
"""
import ast
import json
import os
import pickle
import re
import subprocess
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import REPOS  # noqa: E402
TEST_RE = re.compile(r"(^|/)(tests?|testing)(/|$)")
HARNESS = {"pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml", "conftest.py"}


def is_verifier(p):
    b = os.path.basename(p)
    return bool(TEST_RE.search(p)) or b.startswith("test_") or b.endswith("_test.py") or b in HARNESS


def real_source(repo, commit, path):
    git = os.path.join(REPOS, repo.replace("/", "__") + ".git")
    r = subprocess.run(["git", "--git-dir", git, "show", f"{commit}:{path}"], capture_output=True)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def last(s):
    return s.split(".")[-1].split("[")[0]


PURE_DECOS = {"property", "staticmethod", "classmethod", "wraps", "lru_cache", "cache", "cached_property",
              "contextmanager", "asynccontextmanager", "overload", "abstractmethod", "abstractproperty",
              "setter", "getter", "deleter", "total_ordering", "dataclass", "unique", "final", "override",
              "singledispatch", "singledispatchmethod", "runtime_checkable", "no_type_check"}
ENUM_RE = re.compile(r"(Enum|Flag)$")
MODEL_BASES = {"BaseModel", "Model", "Schema", "Serializer", "ModelSerializer", "Form", "ModelForm",
               "Document", "EmbeddedDocument", "Struct", "BaseSettings", "SQLModel", "DeclarativeBase", "HasTraits",
               "Configurable", "Message"}
DUNDER_PROTOCOL = {"__eq__", "__ne__", "__hash__", "__repr__", "__str__", "__bool__", "__len__", "__iter__",
                   "__contains__", "__getitem__", "__setitem__", "__delitem__", "__enter__", "__exit__", "__call__",
                   "__lt__", "__le__", "__gt__", "__ge__", "__init__", "__new__", "__add__", "__format__",
                   "__aenter__", "__aexit__", "__next__", "__reversed__", "__fspath__", "__index__", "__int__",
                   "__float__", "__copy__", "__deepcopy__", "__reduce__", "__getstate__", "__setstate__"}


def stmt_first_line(st):
    ds = getattr(st, "decorator_list", None) or []
    return min([d.lineno for d in ds] + [st.lineno])


def deco_texts(node):
    out = []
    for d in node.decorator_list:
        try:
            t = ast.unparse(d)
        except Exception:
            t = ""
        out.append(t)
    return out


def classify_class(node, classes_by_name):
    decos = deco_texts(node)
    bases = []
    for b in node.bases:
        try:
            bases.append(ast.unparse(b))
        except Exception:
            bases.append("")
    kws = {k.arg: k for k in node.keywords}
    kinds = set()
    if any("dataclass" in d or re.search(r"\battr\.(s|attrs|define|frozen|mutable|dataclass)\b|^(define|frozen|mutable|attrs)\b", d)
           for d in decos):
        kinds.add("dataclass_like")
    if any(ENUM_RE.search(last(b)) for b in bases):
        kinds.add("enum")
    if any(last(b) in ("NamedTuple", "TypedDict") for b in bases):
        kinds.add("namedtuple_typeddict")
    if any(last(b) in MODEL_BASES for b in bases):
        kinds.add("model_base")
    if "metaclass" in kws:
        kinds.add("metaclass_kw")
    if any(last(b) == "Protocol" for b in bases):
        kinds.add("protocol")
    if any(last(b) in ("ABC",) for b in bases) or ("metaclass" in kws and "ABCMeta" in ast.unparse(kws["metaclass"].value)):
        kinds.add("abc")
    return kinds, bases, decos


def own_names(node):
    """names bound at the top level of a class body"""
    out = set()
    for st in node.body:
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(st.name)
        elif isinstance(st, ast.Assign):
            for t in st.targets:
                for x in ast.walk(t):
                    if isinstance(x, ast.Name):
                        out.add(x.id)
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
            out.add(st.target.id)
    return out


def analyse_file(src):
    try:
        tree = ast.parse(src)
    except Exception:
        return None
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    by_name = defaultdict(list)
    for c in classes:
        by_name[c.name].append(c)
    # same-file base names (transitively)
    names_of = {id(c): own_names(c) for c in classes}
    def inherited(c, seen=()):
        out = set()
        for b in c.bases:
            try:
                bn = last(ast.unparse(b))
            except Exception:
                continue
            for bc in by_name.get(bn, []):
                if bc is c or id(bc) in seen:
                    continue
                out |= names_of[id(bc)] | inherited(bc, seen + (id(c),))
        return out
    subclass_hooks = {c.name for c in classes if "__init_subclass__" in names_of[id(c)]
                      or any(k.arg == "metaclass" for k in c.keywords)}
    info = []
    for c in classes:
        kinds, bases, decos = classify_class(c, by_name)
        info.append((c, kinds, bases, decos, inherited(c)))
    mod_top = [st for st in tree.body]
    return tree, info, subclass_hooks, mod_top


def hidden_items(c, wit):
    items = []
    for st in c.body:
        L = stmt_first_line(st)
        if L in wit:
            continue
        if isinstance(st, ast.Expr) and isinstance(getattr(st, "value", None), ast.Constant):
            continue  # docstring / bare string
        items.append(st)
    return items


def main():
    tasks_dir, out = sys.argv[1], sys.argv[2]
    order = json.load(open(os.path.join(tasks_dir, "order.json")))
    traj_any = Counter()
    inst = defaultdict(set)  # pattern -> {(task, path, class line)}
    n_partial_trajs = 0
    n_trajs = 0
    tasks_with = defaultdict(set)
    for iid in order:
        d = pickle.load(open(os.path.join(tasks_dir, iid + ".pkl"), "rb"))
        meta, trajs = d["meta"], d["trajs"]
        cache = {}
        for t in trajs:
            n_trajs += 1
            hit = set()
            partial = False
            for path, lines in t["lines"].items():
                if not path.endswith(".py") or os.path.isabs(path) or path.startswith("..") or is_verifier(path):
                    continue
                total = t["lengths"].get(path)
                if not total or len(lines) >= total:
                    continue
                if path not in cache:
                    src = real_source(meta["repo"], meta["base_commit"], path)
                    cache[path] = analyse_file(src) if src is not None else None
                a = cache[path]
                if a is None:
                    continue
                partial = True
                tree, info, subclass_hooks, mod_top = a
                wit = {int(k) for k in lines}
                for c, kinds, bases, decos, inh in info:
                    if c.lineno not in wit:
                        continue
                    hid = hidden_items(c, wit)
                    if not hid:
                        continue
                    key = (iid, path, c.lineno)
                    bind_or_ann = [st for st in hid if isinstance(st, (ast.Assign, ast.AnnAssign, ast.FunctionDef,
                                                                         ast.AsyncFunctionDef, ast.ClassDef))]
                    fields = [st for st in hid if isinstance(st, (ast.Assign, ast.AnnAssign))]
                    bare = [st for st in hid if isinstance(st, ast.AnnAssign) and st.value is None]
                    defs = [st for st in hid if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef))]
                    pats = set()
                    if bind_or_ann:
                        pats.add("class_hidden_binding_any")
                    # F1: namespace-enumerating machinery with hidden fields/members
                    enum_kinds = kinds & {"dataclass_like", "enum", "namedtuple_typeddict", "model_base", "metaclass_kw", "protocol"}
                    if enum_kinds and fields:
                        pats.add("F1_enumerating_class_hidden_field")
                        for k in enum_kinds:
                            pats.add("F1_" + k)
                    if enum_kinds and bare:
                        pats.add("F1_hidden_bare_annotation")
                    if decos and bind_or_ann:
                        pats.add("F1_decorated_class_hidden_binding")
                    if kinds & {"dataclass_like", "model_base"} and any(
                            d.name == "__post_init__" or any(re.search(r"validator|\.default\b|\.validator\b", t) for t in deco_texts(d))
                            for d in defs):
                        pats.add("F1_hidden_post_init_or_validator")
                    # F2: hidden overrides
                    dn = {d.name for d in defs} | {x.id for st in fields for x in ast.walk(st.target if isinstance(st, ast.AnnAssign) else st)
                                                   if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}
                    if dn & DUNDER_PROTOCOL:
                        pats.add("F2_hidden_dunder")
                        if "__init__" in dn:
                            pats.add("F2_hidden___init__")
                        if dn & (DUNDER_PROTOCOL - {"__init__", "__new__"}):
                            pats.add("F2_hidden_dunder_not_init")
                    if dn & inh:
                        pats.add("F2_hidden_override_samefile_base")
                    if any(any("abstractmethod" in t for t in deco_texts(d)) for d in defs):
                        pats.add("F2_hidden_abstractmethod")
                    # F3: hidden __getattr__
                    if dn & {"__getattr__", "__getattribute__"}:
                        pats.add("F3_hidden___getattr__")
                    if "__init_subclass__" in dn:
                        pats.add("F4_hidden___init_subclass__")
                    for p in pats:
                        inst[p].add(key)
                        hit.add(p)
                # F4: hidden module-level class/def statements that can register
                for st in mod_top:
                    if not isinstance(st, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    if stmt_first_line(st) in wit:
                        continue
                    key = (iid, path, st.lineno)
                    ds = [last(re.sub(r"\(.*", "", t)) for t in deco_texts(st)]
                    if any(x not in PURE_DECOS for x in ds):
                        inst["F4_hidden_toplevel_decorated_def_or_class"].add(key)
                        hit.add("F4_hidden_toplevel_decorated_def_or_class")
                    if isinstance(st, ast.ClassDef):
                        bn = set()
                        for b in st.bases:
                            try:
                                bn.add(last(ast.unparse(b)))
                            except Exception:
                                pass
                        if bn & subclass_hooks:
                            inst["F4_hidden_subclass_of_samefile_hooked_base"].add(key)
                            hit.add("F4_hidden_subclass_of_samefile_hooked_base")
            if partial:
                n_partial_trajs += 1
                for p in hit:
                    traj_any[p] += 1
                    tasks_with[p].add(iid)
    summary = {"tasks": len(order), "trajectories": n_trajs, "trajectories_with_partial_nonverifier_py": n_partial_trajs,
               "trajectories_with": {k: [v, round(v / max(1, n_partial_trajs), 4)] for k, v in sorted(traj_any.items())},
               "tasks_with": {k: len(v) for k, v in sorted(tasks_with.items())},
               "distinct_instances": {k: len(v) for k, v in sorted(inst.items())}}
    examples = {k: sorted(v)[:8] for k, v in inst.items()}
    with open(out, "w") as fh:
        json.dump({"summary": summary, "examples": examples}, fh, indent=1, default=list)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
