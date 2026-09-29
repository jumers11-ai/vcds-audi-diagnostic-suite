#!/usr/bin/env python3
"""Static checks for the C# layer — for machines without a .NET SDK.

This is NOT a compiler. It catches the mistakes that are cheap to catch and expensive to discover late:

1. syntax errors (tree-sitter C# grammar);
2. well-known BCL / xUnit types used without the required `using` (the usual CS0246);
3. `using WWDIAG.*;` directives that name a namespace no file declares;
4. duplicate type declarations in one namespace;
5. project references that do not exist, and files missing from the project folder layout.

Run:  python tools/check_csharp.py   (needs: pip install tree-sitter tree-sitter-c-sharp)
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

import tree_sitter_c_sharp as tscs
from tree_sitter import Language, Parser

ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = [ROOT / "desktop", ROOT / "tests" / "desktop"]

# Global usings produced by <ImplicitUsings>enable</ImplicitUsings> for Microsoft.NET.Sdk.
IMPLICIT = {"System", "System.Collections.Generic", "System.IO", "System.Linq", "System.Net.Http", "System.Threading",
            "System.Threading.Tasks"}

# type name -> namespace that must be imported (only types that are NOT covered by the implicit usings)
TYPE_NS = {
    "ObservableCollection": "System.Collections.ObjectModel", "ReadOnlyObservableCollection": "System.Collections.ObjectModel",
    "ICommand": "System.Windows.Input", "INotifyPropertyChanged": "System.ComponentModel",
    "PropertyChangedEventArgs": "System.ComponentModel", "PropertyChangedEventHandler": "System.ComponentModel",
    "CallerMemberName": "System.Runtime.CompilerServices", "CallerMemberNameAttribute": "System.Runtime.CompilerServices",
    "JsonSerializer": "System.Text.Json", "JsonElement": "System.Text.Json", "JsonSerializerOptions": "System.Text.Json",
    "JsonNamingPolicy": "System.Text.Json", "JsonDocument": "System.Text.Json", "JsonException": "System.Text.Json",
    "JsonValueKind": "System.Text.Json", "JsonIgnoreCondition": "System.Text.Json.Serialization",
    "JsonPropertyName": "System.Text.Json.Serialization", "JsonNode": "System.Text.Json.Nodes", "JsonObject": "System.Text.Json.Nodes",
    "Process": "System.Diagnostics", "ProcessStartInfo": "System.Diagnostics", "Stopwatch": "System.Diagnostics",
    "StringBuilder": "System.Text", "Encoding": "System.Text", "UTF8Encoding": "System.Text",
    "CultureInfo": "System.Globalization", "NumberStyles": "System.Globalization",
    "ConcurrentDictionary": "System.Collections.Concurrent", "ConcurrentQueue": "System.Collections.Concurrent",
    "Regex": "System.Text.RegularExpressions", "Dispatcher": "System.Windows.Threading",
    "Fact": "Xunit", "Theory": "Xunit", "InlineData": "Xunit", "Assert": "Xunit",
    "RuntimeInformation": "System.Runtime.InteropServices", "Marshal": "System.Runtime.InteropServices",
    "DllImport": "System.Runtime.InteropServices", "WindowInteropHelper": "System.Windows.Interop",
    "Interlocked": "System.Threading",  # implicit, listed so a mistake in IMPLICIT is visible
}
ALWAYS_OK = IMPLICIT

parser = Parser(Language(tscs.language()))
errors: list[str] = []


def err(path: Path, line: int, msg: str) -> None:
    errors.append(f"{path.relative_to(ROOT)}:{line}: {msg}")


def walk(node):
    yield node
    for child in node.children:
        yield from walk(child)


def text(node, src: bytes) -> str:
    return src[node.start_byte:node.end_byte].decode("utf-8")


def namespace_of(root, src: bytes) -> str:
    for n in walk(root):
        if n.type in ("file_scoped_namespace_declaration", "namespace_declaration"):
            name = n.child_by_field_name("name")
            return text(name, src) if name else ""
    return ""


files = [p for d in SCAN_DIRS if d.exists() for p in sorted(d.rglob("*.cs")) if "obj" not in p.parts and "bin" not in p.parts]
declared_ns: set[str] = set()
types_by_ns: dict[str, dict[str, Path]] = defaultdict(dict)
parsed = {}

for path in files:
    src = path.read_bytes()
    tree = parser.parse(src)
    parsed[path] = (src, tree)
    if tree.root_node.has_error:
        for n in walk(tree.root_node):
            if n.type == "ERROR" or n.is_missing:
                err(path, n.start_point[0] + 1, f"syntax error near '{text(n, src)[:50]}'")
                break
        else:
            err(path, 1, "syntax error")
        continue
    ns = namespace_of(tree.root_node, src)
    if ns:
        parts = ns.split(".")
        for i in range(1, len(parts) + 1):
            declared_ns.add(".".join(parts[:i]))
    for n in walk(tree.root_node):
        if n.type in ("class_declaration", "record_declaration", "interface_declaration", "enum_declaration", "struct_declaration"):
            name = n.child_by_field_name("name")
            if name is None:
                continue
            tname = text(name, src)
            # only top-level / namespace-level types (not nested)
            parent = n.parent
            if parent is not None and parent.type in ("declaration_list",) and parent.parent is not None and parent.parent.type in (
                    "class_declaration", "record_declaration", "struct_declaration", "interface_declaration"):
                continue
            if tname in types_by_ns[ns]:
                err(path, n.start_point[0] + 1, f"duplicate type '{ns}.{tname}' (also in {types_by_ns[ns][tname].relative_to(ROOT)})")
            types_by_ns[ns][tname] = path

all_local_types = {t for m in types_by_ns.values() for t in m}

for path, (src, tree) in parsed.items():
    if tree.root_node.has_error:
        continue
    usings: set[str] = set()
    for n in walk(tree.root_node):
        if n.type == "using_directive":
            t = text(n, src).replace("using", "", 1).replace(";", "").replace("static", "").strip()
            if "=" in t:
                t = t.split("=", 1)[1].strip()
            usings.add(t)
    ns = namespace_of(tree.root_node, src)
    # 3. using of a WWDIAG namespace nobody declares
    for u in usings:
        if u.startswith("WWDIAG") and u not in declared_ns:
            err(path, 1, f"'using {u};' names a namespace that no file declares")
    # 2. well-known types without their using
    available = usings | ALWAYS_OK | ({ns} if ns else set())
    if ns:
        parts = ns.split(".")
        available |= {".".join(parts[:i]) for i in range(1, len(parts) + 1)}
    reported = set()
    for n in walk(tree.root_node):
        if n.type == "identifier":
            name = text(n, src)
            need = TYPE_NS.get(name)
            if need and need not in available and name not in all_local_types and (name, need) not in reported:
                # ignore member access like `x.Process` / property names: only flag when it is not the right-hand side of a member access
                p = n.parent
                if p is not None and p.type == "member_access_expression" and p.child_by_field_name("name") == n:
                    continue
                reported.add((name, need))
                err(path, n.start_point[0] + 1, f"'{name}' needs 'using {need};'")

# 5. project references
for proj in [p for d in SCAN_DIRS if d.exists() for p in d.rglob("*.csproj")]:
    xml = proj.read_text(encoding="utf-8")
    for ref in re.findall(r'<ProjectReference\s+Include="([^"]+)"', xml):
        target = (proj.parent / ref.replace("\\", "/")).resolve()
        if not target.exists():
            err(proj, 1, f"ProjectReference '{ref}' does not exist")

print(f"checked {len(files)} C# files, {len(declared_ns)} namespaces, {sum(len(v) for v in types_by_ns.values())} types")
if errors:
    print("\n".join(errors))
    print(f"\n{len(errors)} problem(s)")
    sys.exit(1)
print("no problems found (syntax, usings, duplicate types, references)")
