"""Create V0.9 service entry points from this project's V0.8 files."""

import ast
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]


def replace_nodes(source, replacements):
    lines = source.encode("utf-8").splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    edits = [
        (starts[node.lineno - 1] + node.col_offset,
         starts[node.end_lineno - 1] + node.end_col_offset, value.encode("utf-8"))
        for node, value in replacements
    ]
    data = b"".join(lines)
    for start, end, value in sorted(edits, reverse=True):
        data = data[:start] + value + data[end:]
    return data.decode("utf-8")


def update_graph(source):
    tree = ast.parse(source)
    imports = [
        node for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.level == 0
        and node.module in {"rag_v05.rag_retrieve", "rag_retrieve"}
        and len(node.names) == 1 and node.names[0].name == "retrieve"
    ]
    if len(imports) != 1:
        raise ValueError("需要能唯一定位的 V0.8 retrieve 导入。")
    original = imports[0]
    alias = original.names[0].asname
    tool_name = alias or "retrieve"
    import_line = "from rag_v09.service_search import retrieve"
    if alias:
        import_line += f" as {alias}"

    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == tool_name
    ]
    if not calls:
        raise ValueError("找不到 LangGraph 工具对 retrieve 的调用。")
    edits = [(original, import_line)]
    for call in calls:
        top_k = next((kw.value for kw in call.keywords if kw.arg == "top_k"), None)
        if top_k is None and len(call.args) == 2:
            top_k = call.args[1]
        if len(call.args) > 2 or any(kw.arg is None for kw in call.keywords):
            raise ValueError("V0.8 retrieve 调用参数无法核对。")
        if top_k is not None:
            if (
                not isinstance(top_k, ast.Constant) or type(top_k.value) is not int
                or top_k.value not in (2, 3)
            ):
                raise ValueError("V0.8 retrieve 的 top_k 需要是固定的 2 或 3。")
            edits.append((top_k, "3"))
    return replace_nodes(source, edits)


def update_api(source):
    tree = ast.parse(source)
    imports = [
        node for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.level == 0
        and node.module == "graph_v06.rag_agent_v08"
    ]
    if len(imports) != 1:
        raise ValueError("需要能唯一定位的 V0.8 API → graph 导入。")
    original = imports[0]
    import_code = ast.get_source_segment(source, original)
    edits = [(original, import_code.replace("graph_v06.rag_agent_v08", "graph_v06.rag_agent_v09", 1))]
    # Update the advertised version when it uses the V0.8 installer's literal.
    for node in ast.walk(tree):
        if not isinstance(node, ast.keyword) or node.arg != "version":
            continue
        if isinstance(node.value, ast.Constant) and node.value.value == "0.8":
            edits.append((node.value, '"0.9"'))
    for section in tree.body:
        if not isinstance(section, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(
            isinstance(decorator, ast.Call) and decorator.args
            and isinstance(decorator.args[0], ast.Constant)
            and decorator.args[0].value == "/version"
            for decorator in section.decorator_list
        ):
            edits.extend(
                (value, '"0.9"')
                for node in ast.walk(section) if isinstance(node, ast.Dict)
                for key, value in zip(node.keys, node.values)
                if isinstance(key, ast.Constant) and key.value == "version"
                and isinstance(value, ast.Constant) and value.value == "0.8"
            )
    return replace_nodes(source, edits)


def install(root=ROOT):
    specs = (
        ("graph_v06/rag_agent_v08.py", "graph_v06/rag_agent_v09.py", update_graph),
        ("api_v08/main.py", "api_v09/main.py", update_api),
    )
    outputs = {}
    for original, relative, update in specs:
        destination = root / relative
        data = update((root / original).read_text(encoding="utf-8-sig"))
        compile(data, str(destination), "exec")
        if destination.exists() and destination.read_text(encoding="utf-8-sig") != data:
            raise FileExistsError(f"{relative} 已存在且内容不同。")
        outputs[destination] = data

    with TemporaryDirectory(prefix="v09-install-", dir=root) as folder:
        for path, data in outputs.items():
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                staging = Path(folder) / path.name
                staging.write_text(data, encoding="utf-8")
                staging.replace(path)
    return outputs


if __name__ == "__main__":
    try:
        for path in install():
            print(f"V0.9 入口 {path.relative_to(ROOT)}")
    except (OSError, SyntaxError, ValueError) as error:
        raise SystemExit(f"V0.9 安装检查未通过：{error}") from None
