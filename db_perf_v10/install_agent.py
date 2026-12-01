"""Generate V1.0 agent and FastAPI entry points from the local V0.9 service."""

import ast
from pathlib import Path
from tempfile import TemporaryDirectory

from rag_v09.install_service import replace_nodes


ROOT = Path(__file__).resolve().parents[1]
GRAPH_V09 = "graph_v06.rag_agent_v09"
GRAPH_V10 = "graph_v06.rag_agent_v10"


def assignment(tree, name):
    targets = [
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(item, ast.Name) and item.id == name for item in node.targets)
    ]
    if len(targets) != 1:
        raise ValueError(f"V0.9 LangGraph 需要能唯一定位的 {name} 赋值。")
    return targets[0]


def update_graph(source):
    tree = ast.parse(source)
    registry = assignment(tree, "tool_functions")
    instructions = assignment(tree, "INSTRUCTIONS")
    response_tools = assignment(tree, "response_tools")
    if registry.lineno >= response_tools.lineno:
        raise ValueError("V0.9 工具映射需要先于 response_tools 构建。")
    traces = [
        node for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module == "tracing_v08.trace"
    ]
    if not traces:
        raise ValueError("找不到 V0.9 使用的追踪导入。")
    trace_import = ast.get_source_segment(source, traces[0])
    registry_code = ast.get_source_segment(source, registry)
    instruction_code = ast.get_source_segment(source, instructions)
    return replace_nodes(source, [
        (traces[0], trace_import + "\nfrom db_perf_v10.agent_tools import DIAGNOSIS_INSTRUCTIONS, DIAGNOSIS_TOOLS"),
        (registry, registry_code + "\ntool_functions.update(DIAGNOSIS_TOOLS)"),
        (instructions, instruction_code + "\nINSTRUCTIONS += DIAGNOSIS_INSTRUCTIONS"),
    ])


def update_api(source):
    tree = ast.parse(source)
    imports = [
        node for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == GRAPH_V09
    ]
    if len(imports) != 1:
        raise ValueError("找不到唯一的 V0.9 API 到图模块导入。")
    original = imports[0]
    old_import = ast.get_source_segment(source, original)
    edits = [(original, old_import.replace(GRAPH_V09, GRAPH_V10, 1))]
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "version":
            if isinstance(node.value, ast.Constant) and node.value.value == "0.9":
                edits.append((node.value, '"1.0"'))
        if isinstance(node, ast.Dict):
            edits.extend(
                (value, '"1.0"')
                for key, value in zip(node.keys, node.values)
                if isinstance(key, ast.Constant) and key.value == "version"
                and isinstance(value, ast.Constant) and value.value == "0.9"
            )
    return replace_nodes(source, edits)


def install(root=ROOT):
    specs = (
        ("graph_v06/rag_agent_v09.py", "graph_v06/rag_agent_v10.py", update_graph),
        ("api_v09/main.py", "api_v10/main.py", update_api),
    )
    outputs = {}
    for original, relative, transform in specs:
        target = root / relative
        updated = transform((root / original).read_text(encoding="utf-8-sig"))
        compile(updated, str(target), "exec")
        if target.exists() and target.read_text(encoding="utf-8-sig") != updated:
            raise FileExistsError(f"{relative} 已存在且内容不同。")
        outputs[target] = updated

    with TemporaryDirectory(prefix="v10-agent-", dir=root) as temp:
        for target, updated in outputs.items():
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                staged = Path(temp) / target.name
                staged.write_text(updated, encoding="utf-8")
                staged.replace(target)
    return outputs


if __name__ == "__main__":
    try:
        for path in install():
            print(f"V1.0 入口 {path.relative_to(ROOT)}")
    except (OSError, SyntaxError, ValueError) as error:
        raise SystemExit(f"V1.0 安装检查未通过：{error}") from None
