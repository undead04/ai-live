"""Zero-AI Python AST architecture mapper: generates an interactive HTML map of the codebase."""

import argparse
import ast
import html
import json
import os
import webbrowser
from typing import Any, Dict, List


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

LAYER_RULES = [
    ("Core & Điều phối", {"src/main.py", "src/config.py", "src/__init__.py"}),
    (
        "Bộ não AI & Deep RL",
        {
            "src/agent.py",
            "src/llm.py",
            "src/knowledge.py",
            "src/tactical_nn.py",
            "src/trace.py",
            "src/persona.py",
            "colab_ai_server.py",
        },
    ),
    (
        "Môi trường Game & Tầng 1",
        {
            "src/game.py",
            "src/showdown_game.py",
            "src/pokedex_knowledge.py",
            "src/battle_scouting.py",
            "src/tactical_engine.py",
        },
    ),
    (
        "Livestream & Giao diện",
        {
            "src/renderer.py",
            "src/preview.py",
            "src/streamer.py",
            "src/subtitles.py",
            "src/web_capture.py",
        },
    ),
    ("Kiểm thử", {"tests/test_core.py", "tests/test_showdown_e2e.py", "tests/test_battle_knowledge.py", "tests/test_tactical_nn.py"}),
]


def _classify_layer(rel_path: str) -> str:
    for layer_name, paths in LAYER_RULES:
        if rel_path in paths:
            return layer_name
    if rel_path.startswith("tests/"):
        return "Kiểm thử"
    return "Khác"


def _collect_python_files(root: str) -> List[str]:
    candidates: List[str] = []
    for base in ("src", "tests"):
        folder = os.path.join(root, base)
        if not os.path.isdir(folder):
            continue
        for dirpath, _, filenames in os.walk(folder):
            if "__pycache__" in dirpath:
                continue
            for fn in sorted(filenames):
                if fn.endswith(".py"):
                    full = os.path.join(dirpath, fn)
                    candidates.append(os.path.relpath(full, root).replace("\\", "/"))
    colab_py = os.path.join(root, "colab_ai_server.py")
    if os.path.isfile(colab_py):
        candidates.append("colab_ai_server.py")
    return sorted(candidates)


def _resolve_internal_imports(tree: ast.AST, known_modules: Dict[str, str]) -> List[str]:
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in known_modules:
                    imports.add(known_modules[alias.name])
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module in known_modules:
                imports.add(known_modules[node.module])
    return sorted(imports)


def _analyze_file(root: str, rel_path: str, known_modules: Dict[str, str]) -> Dict[str, Any]:
    full_path = os.path.join(root, rel_path)
    with open(full_path, "r", encoding="utf-8") as f:
        source = f.read()

    tree = ast.parse(source, filename=rel_path)
    lines = source.splitlines()
    doc = ast.get_docstring(tree) or ""

    classes: List[Dict[str, Any]] = []
    functions: List[Dict[str, Any]] = []

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases = [ast.unparse(b) for b in node.bases] if node.bases else []
            methods: List[Dict[str, Any]] = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.append(
                        {
                            "name": item.name,
                            "line": item.lineno,
                            "endLine": getattr(item, "end_lineno", item.lineno),
                            "doc": (ast.get_docstring(item) or "").splitlines()[0]
                            if ast.get_docstring(item)
                            else "",
                        }
                    )
            classes.append(
                {
                    "name": node.name,
                    "bases": bases,
                    "line": node.lineno,
                    "endLine": getattr(node, "end_lineno", node.lineno),
                    "doc": (ast.get_docstring(node) or "").splitlines()[0]
                    if ast.get_docstring(node)
                    else "",
                    "methods": methods,
                }
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(
                {
                    "name": node.name,
                    "line": node.lineno,
                    "endLine": getattr(node, "end_lineno", node.lineno),
                    "doc": (ast.get_docstring(node) or "").splitlines()[0]
                    if ast.get_docstring(node)
                    else "",
                }
            )

    imports = [p for p in _resolve_internal_imports(tree, known_modules) if p != rel_path]
    return {
        "path": rel_path,
        "layer": _classify_layer(rel_path),
        "lines": len(lines),
        "doc": doc.splitlines()[0] if doc else "",
        "imports": imports,
        "importedBy": [],
        "classes": classes,
        "functions": functions,
    }


def build_project_map(root: str = ROOT) -> Dict[str, Any]:
    files = _collect_python_files(root)
    known_modules: Dict[str, str] = {}
    for rel in files:
        mod = rel[:-3].replace("/", ".")
        if mod.endswith(".__init__"):
            mod = mod[:-9]
        known_modules[mod] = rel

    modules = [_analyze_file(root, rel, known_modules) for rel in files]
    by_path = {m["path"]: m for m in modules}
    for m in modules:
        for dep in m["imports"]:
            if dep in by_path and m["path"] not in by_path[dep]["importedBy"]:
                by_path[dep]["importedBy"].append(m["path"])

    return {
        "project": "ai-live",
        "totalFiles": len(modules),
        "totalLines": sum(m["lines"] for m in modules),
        "modules": modules,
    }


def render_html(data: Dict[str, Any]) -> str:
    data_json = json.dumps(data, ensure_ascii=False)
    title = html.escape(f"{data['project']} — Bản đồ kiến trúc")
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title}</title>
<style>
  :root {{
    --bg: #0b1120; --panel: #111827; --card: #1e293b; --border: #334155;
    --text: #f1f5f9; --muted: #94a3b8; --accent: #38bdf8; --green: #34d399; --purple: #c084fc;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, sans-serif; background: var(--bg); color: var(--text); display: flex; height: 100vh; overflow: hidden; }}
  .sidebar {{ width: 420px; border-right: 1px solid var(--border); display: flex; flex-direction: column; background: var(--panel); }}
  .header {{ padding: 16px; border-bottom: 1px solid var(--border); }}
  .header h1 {{ margin: 0 0 6px; font-size: 18px; color: var(--accent); }}
  .stats {{ font-size: 12px; color: var(--muted); }}
  .search {{ width: 100%; margin-top: 10px; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border); background: var(--bg); color: var(--text); outline: none; }}
  .list {{ flex: 1; overflow-y: auto; padding: 12px; }}
  .layer-title {{ font-size: 11px; text-transform: uppercase; letter-spacing: .08em; color: var(--purple); margin: 14px 4px 6px; font-weight: 700; }}
  .file-item {{ padding: 10px 12px; border-radius: 8px; border: 1px solid transparent; cursor: pointer; margin-bottom: 6px; background: var(--card); }}
  .file-item:hover {{ border-color: var(--accent); }}
  .file-item.active {{ border-color: var(--accent); background: #0f2942; }}
  .file-name {{ font-weight: 600; font-size: 14px; display: flex; justify-content: space-between; }}
  .file-lines {{ font-size: 12px; color: var(--muted); font-weight: 400; }}
  .file-doc {{ font-size: 12px; color: var(--muted); margin-top: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .main {{ flex: 1; overflow-y: auto; padding: 24px 32px; }}
  .card {{ background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 18px 20px; margin-bottom: 16px; }}
  .card h2 {{ margin: 0 0 10px; font-size: 16px; color: var(--accent); }}
  .pill {{ display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 12px; margin: 3px 6px 3px 0; cursor: pointer; border: 1px solid var(--border); background: var(--card); color: var(--text); }}
  .pill:hover {{ border-color: var(--accent); }}
  .pill.in {{ border-color: var(--green); color: var(--green); }}
  .sym {{ padding: 8px 10px; border-left: 3px solid var(--purple); background: var(--card); border-radius: 6px; margin-bottom: 8px; }}
  .sym-head {{ font-family: ui-monospace, Consolas, monospace; font-size: 13px; font-weight: 600; }}
  .sym-doc {{ font-size: 12px; color: var(--muted); margin-top: 3px; }}
  .methods {{ margin-top: 6px; padding-left: 12px; font-family: ui-monospace, Consolas, monospace; font-size: 12px; color: #cbd5e1; }}
  svg {{ width: 100%; height: 260px; background: #070b14; border-radius: 10px; border: 1px solid var(--border); }}
</style>
</head>
<body>
  <div class="sidebar">
    <div class="header">
      <h1>ai-live // Bản đồ kiến trúc (AST)</h1>
      <div class="stats" id="stats"></div>
      <input class="search" id="search" placeholder="Tìm file, class, hàm..." />
    </div>
    <div class="list" id="fileList"></div>
  </div>
  <div class="main" id="detail"></div>
<script>
const DATA = {data_json};
let selectedPath = DATA.modules.find(m => m.path === 'src/main.py')?.path || DATA.modules[0]?.path;

document.getElementById('stats').textContent = `${{DATA.totalFiles}} files • ${{DATA.totalLines}} dòng Python (quét trực tiếp bằng AST, 0 AI)`;

function renderList(filter = '') {{
  const q = filter.trim().toLowerCase();
  const container = document.getElementById('fileList');
  container.innerHTML = '';
  const groups = {{}};
  for (const m of DATA.modules) {{
    const hay = [m.path, m.doc, ...m.classes.map(c => c.name), ...m.functions.map(f => f.name)].join(' ').toLowerCase();
    if (q && !hay.includes(q)) continue;
    (groups[m.layer] ||= []).push(m);
  }}
  for (const [layer, items] of Object.entries(groups)) {{
    const lt = document.createElement('div');
    lt.className = 'layer-title';
    lt.textContent = layer;
    container.appendChild(lt);
    for (const m of items) {{
      const el = document.createElement('div');
      el.className = 'file-item' + (m.path === selectedPath ? ' active' : '');
      el.innerHTML = `<div class="file-name"><span>${{m.path}}</span><span class="file-lines">${{m.lines}}L</span></div>`
        + (m.doc ? `<div class="file-doc">${{m.doc}}</div>` : '');
      el.onclick = () => {{ selectedPath = m.path; renderList(document.getElementById('search').value); renderDetail(); }};
      container.appendChild(el);
    }}
  }}
}}

function renderSvg(mod) {{
  const ins = mod.importedBy;
  const outs = mod.imports;
  const w = 720, h = 240;
  let svg = `<svg viewBox="0 0 ${{w}} ${{h}}">`;
  const drawBox = (x, y, label, color, clickablePath) => {{
    const bw = 190, bh = 30;
    const click = clickablePath ? `style="cursor:pointer" onclick="selectFile('${{clickablePath}}')"` : '';
    svg += `<g ${{click}}><rect x="${{x}}" y="${{y}}" width="${{bw}}" height="${{bh}}" rx="6" fill="#1e293b" stroke="${{color}}" stroke-width="1.5"/>`
      + `<text x="${{x + bw/2}}" y="${{y + 19}}" fill="#f1f5f9" font-size="12" text-anchor="middle" font-family="monospace">${{label}}</text></g>`;
  }};
  const cx = w/2 - 95, cy = h/2 - 15;
  ins.slice(0, 5).forEach((p, i) => {{
    const y = 20 + i * 42;
    svg += `<line x1="205" y1="${{y + 15}}" x2="${{cx}}" y2="${{cy + 15}}" stroke="#34d399" stroke-width="1.5" opacity="0.7"/>`;
    drawBox(15, y, p, '#34d399', p);
  }});
  outs.slice(0, 5).forEach((p, i) => {{
    const y = 20 + i * 42;
    svg += `<line x1="${{cx + 190}}" y1="${{cy + 15}}" x2="515" y2="${{y + 15}}" stroke="#38bdf8" stroke-width="1.5" opacity="0.7"/>`;
    drawBox(515, y, p, '#38bdf8', p);
  }});
  drawBox(cx, cy, mod.path, '#c084fc', null);
  svg += `</svg>`;
  return svg;
}}

window.selectFile = (path) => {{
  selectedPath = path;
  renderList(document.getElementById('search').value);
  renderDetail();
}};

function renderDetail() {{
  const m = DATA.modules.find(x => x.path === selectedPath);
  const el = document.getElementById('detail');
  if (!m) {{ el.innerHTML = ''; return; }}
  const depsOut = m.imports.map(p => `<span class="pill" onclick="selectFile('${{p}}')">→ ${{p}}</span>`).join('') || '<span class="stats">Không import file nội bộ nào</span>';
  const depsIn = m.importedBy.map(p => `<span class="pill in" onclick="selectFile('${{p}}')">← ${{p}}</span>`).join('') || '<span class="stats">Chưa có file nào import</span>';
  const clsHtml = m.classes.map(c => `
    <div class="sym">
      <div class="sym-head">class ${{c.name}}${{c.bases.length ? '(' + c.bases.join(', ') + ')' : ''}} <span class="file-lines">:${{c.line}}-${{c.endLine}}</span></div>
      ${{c.doc ? `<div class="sym-doc">${{c.doc}}</div>` : ''}}
      ${{c.methods.length ? `<div class="methods">${{c.methods.map(mt => `• ${{mt.name}}() :${{mt.line}}`).join('<br/>')}}</div>` : ''}}
    </div>
  `).join('') || '<div class="stats">Không có class</div>';
  const fnHtml = m.functions.map(f => `
    <div class="sym">
      <div class="sym-head">def ${{f.name}}() <span class="file-lines">:${{f.line}}-${{f.endLine}}</span></div>
      ${{f.doc ? `<div class="sym-doc">${{f.doc}}</div>` : ''}}
    </div>
  `).join('') || '<div class="stats">Không có hàm top-level</div>';

  el.innerHTML = `
    <div class="card">
      <h2>${{m.path}} <span class="file-lines">(${{m.layer}} • ${{m.lines}} dòng)</span></h2>
      <div>${{m.doc || 'Chưa có docstring mô tả.'}}</div>
    </div>
    <div class="card">
      <h2>Quan hệ phụ thuộc (bấm vào ô để nhảy tới file)</h2>
      ${{renderSvg(m)}}
      <div style="margin-top:10px"><strong>Import từ:</strong> ${{depsOut}}</div>
      <div style="margin-top:6px"><strong>Được import bởi:</strong> ${{depsIn}}</div>
    </div>
    <div class="card"><h2>Classes (${{m.classes.length}})</h2>${{clsHtml}}</div>
    <div class="card"><h2>Functions (${{m.functions.length}})</h2>${{fnHtml}}</div>
  `;
}}

document.getElementById('search').addEventListener('input', (e) => renderList(e.target.value));
renderList();
renderDetail();
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate interactive HTML architecture map using Python AST.")
    parser.add_argument("--out", default="docs/architecture_map.html", help="Output HTML path")
    parser.add_argument("--open", action="store_true", help="Open generated map in default browser")
    args = parser.parse_args()

    out_path = os.path.join(ROOT, args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    data = build_project_map(ROOT)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(render_html(data))
    print(f"[gen_map] Generated {args.out} ({data['totalFiles']} files, {data['totalLines']} lines)")
    if args.open:
        webbrowser.open(f"file:///{out_path.replace(os.sep, '/')}")


if __name__ == "__main__":
    main()
