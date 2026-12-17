"""Extract protocol declarations and inspect Python dispatch without importing a checkout."""
import ast
from collections import defaultdict
from importlib.util import resolve_name
import json
from pathlib import PurePosixPath
import re
import tomllib


KINDS = {
    "baselines": set("baseline baselines candidate_pool candidates methods comparators mv_comparators ablations variants controls ablation_methods multivariate_methods source_methods cpu_methods gpu_methods".split()),
    "models": set("model_list models forecasters backbones main_models transfer_model proxy_backbone evaluation_backbones native_models pretrained_models".split()),
    "datasets": set("datasets dataset_ids diagnostic_datasets natural_missing_datasets".split()),
}
IDENT = re.compile(r"^[\w][\w .+:/-]{0,100}$")


def names(value):
    if isinstance(value, dict):
        if "model_key" in value:
            return [value["model_key"]]
        if value and all(isinstance(v, list) for v in value.values()):
            return [name for v in value.values() for name in names(v)]
        return value.keys()
    if isinstance(value, str):
        return [value]
    result = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            item = next((item[k] for k in ("method", "model_key", "dataset_id", "id", "name", "model_id")
                         if isinstance(item.get(k), str)), None)
        if isinstance(item, list) and item:
            item = item[0]
        if isinstance(item, str):
            result.append(item)
    return result


def declarations(value, output, path):
    if isinstance(value, list):
        for child in value:
            declarations(child, output, path)
    elif isinstance(value, dict):
        for key, child in value.items():
            if key == "views" and isinstance(child, dict):
                for view, ids in child.items():
                    if isinstance(view, str) and view.lower() in {"uv", "mv", "mv-target", "mv-sync"} and isinstance(ids, list):
                        for dataset in ids:
                            if isinstance(dataset, str) and IDENT.fullmatch(dataset):
                                output["datasets"][dataset].add(path)
            for kind, fields in KINDS.items():
                if key in fields:
                    for name in names(child):
                        if isinstance(name, str) and IDENT.fullmatch(name):
                            output[kind][name].add(path)
            if key not in {"variants", "baselines", "models", "ablations", "datasets"}:
                declarations(child, output, path)


def yaml_lists(text):
    # Dependency-free fallback for common block and flow protocol lists.
    # Inform the caller that ambiguous YAML still needs the full parser.
    values = defaultdict(list)
    current = None
    for line in text.splitlines():
        stripped = line.strip().split("#")[0].strip()
        if not stripped:
            continue
        match = re.fullmatch(r"([\w-]+):\s*(.*)", stripped)
        if match:
            key, value = match.groups()
            if current and len(line) - len(line.lstrip()) > depth and key not in fields_all:
                continue
            depth = len(line) - len(line.lstrip())
            current = key if key in fields_all else None
            if current and value:
                values[key].extend(v.strip(" '\"") for v in value.strip("[]").split(","))
                current = None
        elif current and stripped.startswith("- "):
            value = stripped[2:].strip()
            if ": " in value:
                field, value = value.split(": ", 1)
                if field not in {"name", "id", "method", "dataset_id", "model_key"}:
                    continue
            values[current].append(value.strip(" '\""))
        else:
            current = None
    return dict(values)


fields_all = set.union(*KINDS.values())


def config_inventory(texts, finding):
    found = {k: defaultdict(set) for k in KINDS}
    explicit, model_rows = {}, defaultdict(dict)
    partial = []
    for path, text in texts.items():
        if not path.startswith("configs/") or path.endswith(".local.json"):
            continue
        try:
            if path.endswith(".json"):
                obj = json.loads(text)
            elif path.endswith(".toml"):
                obj = tomllib.loads(text)
            elif path.endswith((".yaml", ".yml")):
                try:
                    import yaml
                except ImportError:
                    obj = yaml_lists(text)
                    partial.append(path)
                else:
                    try:
                        obj = yaml.safe_load(text)
                    except yaml.YAMLError as exc:
                        raise ValueError("invalid YAML") from exc
            else:
                continue
        except (ValueError, RecursionError) as exc:
            finding("error", "config.parse", str(exc), [path])
            continue
        if isinstance(obj, dict):
            # Conventional protocol/checkpoint configs often split model IDs
            # and fixed revisions into parallel dictionaries.
            for key in KINDS["models"]:
                value = obj.get(key)
                if key == "proxy_backbone" and isinstance(value, dict) and "model_key" in value:
                    value = [value]
                if isinstance(value, list):
                    for row in value:
                        if isinstance(row, dict):
                            label = row.get("model_key", row.get("name", row.get("id")))
                            if isinstance(label, str):
                                model_rows[label].update(row)
                elif isinstance(value, dict):
                    for label, row in value.items():
                        if isinstance(row, str) and "/" in row and not row.startswith(("http", "./")):
                            model_rows[label]["repo_id"] = row
                        elif isinstance(row, dict):
                            model_rows[label].update(row)
            if isinstance(obj.get("revisions"), dict):
                for label, rev in obj["revisions"].items():
                    model_rows[label]["revision"] = rev
        if path == "configs/release_inventory.json":
            if not isinstance(obj, dict):
                finding("error", "config.inventory", "Expected a JSON object", [path])
                continue
            for section in ("baselines", "ablations", "models"):
                values = obj.get(section, {})
                if not isinstance(values, dict):
                    finding("error", "config.inventory", f"Expected a mapping for {section}", [path])
                    continue
                for name, row in values.items():
                    kind = "models" if section == "models" else "baselines"
                    target = row.get("target") if isinstance(row, dict) else row
                    explicit[kind, name] = target
                    if section == "models" and isinstance(row, dict):
                        model_rows[name].update(row)
        if PurePosixPath(path).name == "models.json" and isinstance(obj, dict) and "models" not in obj:
            obj = {"models": obj}
        declarations(obj, found, path)
    if partial:
        finding("warning", "config.yaml.partial", "Simple YAML lists inspected; use PyYAML or cross-check complex structures", partial)
    return found, explicit, model_rows


def norm(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def substantive(node):
    if isinstance(node, ast.ClassDef):
        return any(substantive(method) for method in node.body if isinstance(method, DEFS))
    body = [line for line in node.body if not isinstance(line, (ast.Pass, ast.Expr)) or
            isinstance(line, ast.Expr) and not isinstance(line.value, ast.Constant)]
    if not body or all(isinstance(line, ast.Raise) for line in body):
        return False
    return any(isinstance(i, (ast.BinOp, ast.Call, ast.Subscript, ast.ListComp, ast.Compare,
                              ast.UnaryOp, ast.IfExp, ast.For, ast.AugAssign)) for line in body
               if not isinstance(line, ast.Raise) for i in ast.walk(line))


def node_name(node):
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def inference_signals(node):
    calls = {node_name(n.func).lower() for n in ast.walk(node) if isinstance(n, ast.Call)}
    load = any(re.search(r"pretrained|checkpoint|load_state_dict|load_weights|^torch_load$|^jit_load$", n) for n in calls)
    predict = any(re.search(r"predict|forecast|forward|generate|pipeline|^model$|inference|^module$", n) for n in calls)
    return load, predict


def selector(test):
    return re.search(r"(?:method|model|key|name|variant|baseline|imputer|candidate|strategy|backbone|kind|algorithm|forecaster|action)",
                     node_name(test.left), re.I) is not None


def replay_reader(node):
    """Recognize positive evidence of prediction-file replay without model inference."""
    calls = {node_name(n.func).lower() for n in ast.walk(node) if isinstance(n, ast.Call)}
    return bool(calls & {"load", "loadtxt", "read_csv", "read_parquet", "read_feather", "genfromtxt",
                         "read_pickle", "load_npz", "load_predictions"}) and not any(inference_signals(node))


def python_index(texts, finding):
    modules, definitions, imports, constants = {}, {}, {}, {}
    for path, text in texts.items():
        if not (path.startswith("src/") and path.endswith(".py")):
            continue
        if any(p in PurePosixPath(path).parts for p in ("_third_party", "vendor", "source")):
            continue  # Vendored classes must be invoked by a public adapter.
        module = path[4:-3].replace("/", ".").removesuffix(".__init__")
        package = module if path.endswith("/__init__.py") else module.rpartition(".")[0]
        try:
            tree = ast.parse(text, path)
        except (SyntaxError, ValueError, RecursionError) as exc:
            finding("error", "source.parse", str(exc), [path])
            continue
        modules[module] = (path, tree)
        for node in tree.body:
            if isinstance(node, DEFS):
                definitions[module, node.name] = node
            elif isinstance(node, ast.ImportFrom):
                try:
                    origin = resolve_name("." * node.level + (node.module or ""), package)
                except (ImportError, ValueError):
                    continue
                for alias in node.names:
                    imports[module, alias.asname or alias.name] = (origin, alias.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if isinstance(node.value, (ast.Tuple, ast.List, ast.Set, ast.Dict)):
                    elements = node.value.keys if isinstance(node.value, ast.Dict) else node.value.elts
                    for target in targets:
                        constants[module, node_name(target)] = [s.value for s in elements
                                                                 if isinstance(s, ast.Constant) and isinstance(s.value, str)]
    return modules, definitions, imports, constants


def code_evidence(texts, declared, explicit, finding):
    modules, defs, imports, constants = python_index(texts, finding)
    folded_vendor = {p.lower() for p in texts if p.endswith(".py") and
                     any(i in PurePosixPath(p).parts for i in ("vendor", "_third_party", "source"))}
    bindings = defaultdict(set)
    adapters = defaultdict(set)
    readers = defaultdict(set)
    replay_dispatch = defaultdict(set)
    named = defaultdict(set)
    for (module, symbol), node in defs.items():
        path, _ = modules[module]
        if not substantive(node):
            continue
        name = norm(symbol)
        named[name].add(f"{path}:{node.lineno}")
        if replay_reader(node):
            readers[name].add(f"{path}:{node.lineno}")
        by_key = defaultdict(set)
        domain = set()
        defaults = []
        for item in ast.walk(node):
            if isinstance(item, ast.Call) and "checkpoint" in node_name(item.func).lower():
                for arg in item.args[:1]:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and all(inference_signals(node)):
                        adapters[norm(arg.value)].add(f"{path}:{item.lineno}")
            # Some control variants switch a flag or objective term rather
            # than construct another class. Count use inside executable code.
            if isinstance(item, ast.Assign):
                for cmp in (x for x in ast.walk(item.value) if isinstance(x, ast.Compare) and selector(x)):
                    for expr in cmp.comparators:
                        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
                            bindings[norm(expr.value)].add(f"{path}:{item.lineno}")
            if not isinstance(item, ast.If) or not isinstance(item.test, ast.Compare):
                if isinstance(item, ast.If) and isinstance(item.test, ast.BoolOp) and any(
                    isinstance(x, ast.Call) for stmt in item.body if not isinstance(stmt, ast.Raise) for x in ast.walk(stmt)
                ):
                    for cmp in (x for x in item.test.values if isinstance(x, ast.Compare) and selector(x)):
                        for expr in cmp.comparators:
                            for v in ast.walk(expr):
                                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                                    bindings[norm(v.value)].add(f"{path}:{item.lineno}")
                continue
            test = item.test
            if not selector(test):
                continue
            if any(isinstance(op, ast.NotIn) for op in test.ops) and any(isinstance(s, ast.Raise) for s in item.body):
                for expr in test.comparators:
                    if isinstance(expr, ast.Name):
                        key = (module, expr.id)
                        domain.update(norm(k) for k in constants.get(imports.get(key, key), []))
            if not any(isinstance(op, (ast.Eq, ast.In)) for op in test.ops):
                continue
            # A validation list followed only by raise/pass is not dispatch.
            if not any(isinstance(x, (ast.Return, ast.Call, ast.Assign)) for s in item.body
                       if not isinstance(s, ast.Raise) for x in ast.walk(s)):
                continue
            for expr in test.comparators:
                keys = [x.value for x in ast.walk(expr) if isinstance(x, ast.Constant) and isinstance(x.value, str)]
                if isinstance(expr, ast.Name):
                    key = (module, expr.id)
                    keys += constants.get(imports.get(key, key), [])
                for key in keys:
                    ref = f"{path}:{item.lineno}"
                    label = norm(key)
                    bindings[label].add(ref)
                    branch = ast.Module(body=item.body, type_ignores=[])
                    by_key[label].update(i for i, ok in enumerate(inference_signals(branch)) if ok)
                    if replay_reader(branch):
                        replay_dispatch[label].add(ref)
                if item.orelse and not isinstance(item.orelse[0], ast.If):
                    defaults.append(ast.Module(body=item.orelse, type_ignores=[]))
        if isinstance(node, ast.ClassDef):
            load, infer = inference_signals(node)
            if load and infer:
                adapters[name].add(f"{path}:{node.lineno}")
            # Finite allowed-name guards plus an actual default branch explain
            # factories whose last model is implemented in the final else block.
            rest = domain - by_key.keys()
            if len(rest) == 1 and defaults:
                label = next(iter(rest))
                for branch in defaults:
                    by_key[label].update(i for i, ok in enumerate(inference_signals(branch)) if ok)
                    if replay_reader(branch):
                        replay_dispatch[label].add(f"{path}:{node.lineno}")
        for label, signals in by_key.items():
            if signals == {0, 1}:
                adapters[label].add(f"{path}:{node.lineno}")
        # String-valued vendored module maps only count when code uses the map
        # for a loader call and a matching implementation file is present.
        for call in (x for x in ast.walk(node) if isinstance(x, ast.Call) and
                     re.search(r"load.*class|import_module", node_name(x.func), re.I)):
            for sub in (x for x in ast.walk(call) if isinstance(x, ast.Subscript) and isinstance(x.value, ast.Name)):
                for key in constants.get((module, sub.value.id), []):
                    if any(p.endswith("/" + key.lower() + ".py") for p in folded_vendor):
                        bindings[norm(key)].add(f"{path}:{call.lineno}")
    for module, (path, tree) in modules.items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for k, v in zip(node.keys, node.values):
                if not isinstance(k, ast.Constant) or not isinstance(k.value, str) or not isinstance(v, ast.Name):
                    continue
                target = (module, v.id)
                actual = defs.get(imports.get(target, target))
                if actual and substantive(actual):
                    bindings[norm(k.value)].add(f"{path}:{v.lineno}")
                    if all(inference_signals(actual)):
                        adapters[norm(k.value)].add(f"{path}:{v.lineno}")
                    elif replay_reader(actual):
                        readers[norm(k.value)].add(f"{path}:{v.lineno}")
    result = {}
    for kind in ("baselines", "models"):
        rows = {}
        for label, sources in sorted(declared[kind].items()):
            k = norm(label)
            ref = explicit.get((kind, label))
            locations = set(bindings[k])
            inference = set(adapters[k])
            replay = set(readers[k])
            if (kind, label) in explicit:
                module, _, symbol = str(ref).partition(":")
                actual = defs.get((module, symbol))
                if not actual or not substantive(actual):
                    finding("error", "implementation.target", f"{label}: absent or stub target {ref}", sorted(sources))
                    rows[label] = {"status":"missing-target", "declared_in":sorted(sources)}
                    continue
                target = f"{modules[module][0]}:{actual.lineno}"
                locations.add(target)
                if all(inference_signals(actual)):
                    inference.add(target)
                elif replay_reader(actual):
                    replay.add(target)
            for suffix in ("", "adapter", "forecaster", "imputer", "baseline", "impute", "1d", "backbone"):
                locations.update(named[k + suffix])
                inference.update(adapters[k + suffix])
                replay.update(readers[k + suffix])
            refs = sorted(locations | inference)
            status = "source-candidate" if refs else "unresolved"
            if kind == "models" and replay_dispatch[k] and not inference:
                replay.update(replay_dispatch[k])
            if kind == "models" and inference and not replay_dispatch[k]:
                status = "load-and-inference-candidate"
            elif kind == "models" and (replay or replay_dispatch[k]):
                status = "file-reader-without-inference"
                finding("error", "model.replay", f"{label}: adapter reads stored arrays/tables; "
                        "verify the inference path for this dispatch branch", sorted(replay | replay_dispatch[k]))
            rows[label] = {"status": status, "declared_in":sorted(sources), "locations":refs[:8],
                           "dispatch_locations": sorted(bindings[k])[:5]}
        result[kind] = rows
        missing = [name for name, row in rows.items() if row["status"] == "unresolved"]
        if missing:
            finding("error", f"{kind}.unresolved", "No statically resolved implementation for " + ", ".join(missing) +
                    ". Prove dynamic dispatch with an explicit tracked target and an isolated call.",
                    sorted({p for name in missing for p in declared[kind][name]}))
        unlinked = [name for name, row in rows.items() if row["status"] == "source-candidate"
                    and not row.get("dispatch_locations")]
        if unlinked:
            finding("warning", f"{kind}.registration", "Callable source located; confirm factory or direct protocol "
                    "invocation for " + ", ".join(unlinked), sorted({p for name in unlinked for p in declared[kind][name]}))
    return result
