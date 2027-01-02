"""Deterministic generator for a data-source API module (TS).

Emits a single file per data source at ``src/dataSources/{Sanitized}.ts``
containing both the response type and an async function that calls the
FLAPI run endpoint. The function's signature uses a named-parameters object
with each param typed according to its FLAPI type.
"""

from __future__ import annotations

import re
from typing import assert_never

from flow44.ai.codegen.ts_types import _redundant_display_name, generate_ts_interfaces
from flow44.logic.models import DataSourceParamsInfo, DataSourceQuerySchema, ParamDefinition

PACKAGE_UPDATED_HEADER = "// Package updated: "

_TYPE_DEFS: dict[str, str] = {
    "geographic": "type WKT = string;",
}

# Param names that would clip a JS/TS reserved word when used as a parameter
# or property identifier. A trailing underscore is appended to avoid the clash
# without mangling the body key (which stays the original FLAPI name).
# fmt: off
_TS_RESERVED: frozenset[str] = frozenset(
    {
        "break", "case", "catch", "class", "const", "continue", "debugger",
        "default", "delete", "do", "else", "enum", "export", "extends", "false",
        "finally", "for", "function", "if", "import", "in", "instanceof", "new",
        "null", "return", "super", "switch", "this", "throw", "true", "try",
        "typeof", "var", "void", "while", "with", "yield",
        # Strict-mode / contextual that still trip TS in param position:
        "let", "static", "implements", "interface", "package", "private",
        "protected", "public", "await", "async", "from", "as", "of",
    }
)
# fmt: on


def generate_data_source_module(
    *,
    data_source_id: str,
    sanitized_name: str,
    params_info: DataSourceParamsInfo,
    queries: list[DataSourceQuerySchema] | None = None,
    package_updated_date: str = "",
) -> str:
    """Build the full .ts content for a data source."""
    results_type = results_type_name(sanitized_name)
    types_block = generate_ts_interfaces(_ts_ident(sanitized_name), queries=queries).rstrip()

    function_name = _function_name(sanitized_name)
    required = [p for p in params_info.parameters if p.is_required]
    optional = [p for p in params_info.parameters if not p.is_required]
    require_any = [p for p in optional if p.is_require_any]

    signature = _build_signature(function_name, required, optional, require_any, results_type)
    body = _build_body(data_source_id, required, optional, results_type, queries)

    used_types = {p.type for p in params_info.parameters}
    type_defs = "\n".join(v for k, v in _TYPE_DEFS.items() if k in used_types)

    imports = "convertDateFields, fetchDataSource" if _has_datetime_fields(queries) else "fetchDataSource"
    parts = [f"import {{ {imports} }} from '../api/client';"]
    if type_defs:
        parts.append(type_defs)
    parts.append(types_block)
    parts.append(f"{signature} {{\n{body}}}")
    date = " ".join(package_updated_date.split())  # Sanitize string
    header = f"{PACKAGE_UPDATED_HEADER}{date}\n" if date else ""
    return header + "\n\n".join(parts) + "\n"


def results_type_name(sanitized_name: str) -> str:
    return f"{_ts_ident(sanitized_name)}Results"


def _function_name(sanitized_name: str) -> str:
    return "dataSource" + sanitized_name


def _ts_type(p: ParamDefinition) -> str:
    match p.type:
        case "int" | "double":
            base = "number"
        case "string":
            base = "string"
        case "bool":
            base = "boolean"
        case "datetime":
            base = "{ From: Date; To: Date }"
        case "timestamp":
            base = "Date"
        case "geographic":
            base = "WKT"
        case _ as unreachable:
            assert_never(unreachable)
    if not p.is_single_value and p.type != "datetime":
        return f"{base} | {base}[]"
    return base


def _unique_idents(params: list[ParamDefinition]) -> dict[int, str]:
    """Return a TS identifier for each param, prefixing with camelCase cube_id on collision."""
    base = {id(p): _ts_ident(p.name) for p in params}
    counts: dict[str, int] = {}
    for ident in base.values():
        counts[ident] = counts.get(ident, 0) + 1
    result: dict[int, str] = {}
    for p in params:
        ident = base[id(p)]
        if counts[ident] > 1:
            ident = _ts_ident(p.cube_id) + "_" + ident
        result[id(p)] = ident
    return result


def _build_signature(
    function_name: str,
    required: list[ParamDefinition],
    optional: list[ParamDefinition],
    require_any: list[ParamDefinition],
    response_type: str,
) -> str:
    all_params = required + optional
    if not all_params:
        return f"export async function {function_name}(): Promise<{response_type}>"

    idents = _unique_idents(all_params)
    param_names = "".join(f"\n  {idents[id(p)]}," for p in all_params)
    fields: list[str] = []
    for p in required:
        fields.append(f"\n  {idents[id(p)]}: {_ts_type(p)};{_quick_param_comment(p)}")
    for p in optional:
        fields.append(f"\n  {idents[id(p)]}?: {_ts_type(p)};{_quick_param_comment(p)}")
    type_body = "".join(fields)

    sig = f"export async function {function_name}({{{param_names}\n}}: {{{type_body}\n}}): Promise<{response_type}>"
    if require_any:
        names = ", ".join(p.name for p in require_any)
        return f"/** At least one of the following must be provided: {names}. */\n{sig}"
    return sig


def _quick_param_comment(p: ParamDefinition) -> str:
    info = p.quick_info
    label = _parameter_label(p)
    description = (info and info.description) or p.description
    parts: list[str] = []
    if label:
        parts.append(label)
    if description:
        parts.append(description)
    text = " ".join(" — ".join(parts).split())
    return f" // {text}" if text else ""


def _parameter_label(p: ParamDefinition) -> str:
    display_name = (p.quick_info and p.quick_info.display_name) or p.display_name
    parts: list[str] = []
    if display_name and not _redundant_display_name(p.name, display_name):
        parts.append(display_name)
    if p.query_display_name:
        parts.append(f"({p.query_display_name})")
    return " ".join(parts)


def _build_body(
    data_source_id: str,
    required: list[ParamDefinition],
    optional: list[ParamDefinition],
    results_type: str,
    queries: list[DataSourceQuerySchema] | None = None,
) -> str:
    lines: list[str] = []
    path = f"/api/data-source/{data_source_id}/run"

    if not required and not optional:
        lines.append(f"  const res = await fetchDataSource('{path}');\n")
    else:
        all_params = required + optional
        idents = _unique_idents(all_params)
        cube_ids = sorted({p.cube_id for p in all_params})
        lines.append("  const body: Record<string, Record<string, unknown>> = {};\n")
        for cube_id in cube_ids:
            lines.append(f"  body[{_js_string(cube_id)}] = {{}};\n")
        for p in required:
            lines.append(f"  body[{_js_string(p.cube_id)}][{_js_string(p.name)}] = {idents[id(p)]};\n")
        for p in optional:
            ident = idents[id(p)]
            lines.append(
                f"  if ({ident} !== undefined) {{\n"
                f"    body[{_js_string(p.cube_id)}][{_js_string(p.name)}] = {ident};\n"
                f"  }}\n"
            )
        lines.append(f"  const res = await fetchDataSource('{path}', body);\n")

    lines.append(f"  const envelope = (await res.json()) as {{ data: {results_type} }};\n")
    if queries:
        lines.extend(_build_date_conversions(queries))
    lines.append("  return envelope.data;\n")
    return "".join(lines)


def _has_datetime_fields(queries: list[DataSourceQuerySchema] | None) -> bool:
    return any(f.type == "datetime" for q in queries or [] for f in q.fields)


def _build_date_conversions(queries: list[DataSourceQuerySchema]) -> list[str]:
    lines: list[str] = []
    for query in queries:
        datetime_fields = [_js_string(f.name) for f in query.fields if f.type == "datetime"]
        if not datetime_fields:
            continue
        rows = f"envelope.data[{_js_string(query.display_name)}]"
        lines.append(f"  convertDateFields({rows}, [{', '.join(datetime_fields)}]);\n")
    return lines


def _ts_ident(name: str) -> str:
    """Turn a FLAPI param name into a safe TS identifier.

    Snake-case is camel-cased; any characters invalid in an identifier are
    replaced with underscores; reserved words get a trailing underscore so the
    emitted signature stays valid TS. The FLAPI wire name used for the body
    key is handled separately and always uses the original string.
    """
    parts = re.split(r"_+", name)
    head, *rest = parts
    ident = head + "".join(p[:1].upper() + p[1:] for p in rest if p)
    ident = re.sub(r"\W", "_", ident)
    if not ident or ident[:1].isdigit():
        ident = "_" + ident
    if ident in _TS_RESERVED:
        return f"{ident}_"
    return ident


def _js_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"
