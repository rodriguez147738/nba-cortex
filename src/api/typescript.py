"""Tipos TypeScript de la web (`web/src/api/types.gen.ts`) generados desde el contrato de la API.

El contrato son los esquemas Pydantic de `src/api/schemas.py`, que FastAPI publica en `/openapi.json`. Este módulo
traduce esos esquemas a interfaces de TypeScript para que la web no los copie a mano:

    python -m src.api.typescript

`tests/test_api.py` comprueba que el fichero generado está al día: un cambio en la API que no se lleve a la web
hace fallar los tests. Solo cubre lo que usan los esquemas de la API (objetos, listas, nulos, enumerados y `$ref`) y
falla ante cualquier otra cosa. Los esquemas que añade FastAPI (el error 422) no se generan: cambian con su versión y
la web los declara en `client.ts`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

OUTPUT = Path(__file__).resolve().parents[2] / "web" / "src" / "api" / "types.gen.ts"
# Page[GameSummary] → "Page_GameSummary_": se publica como un único genérico Page<T>
GENERIC_PAGE = re.compile(r"^Page_(\w+)_$")
HEADER = ("// Generado por `python -m src.api.typescript` desde src/api/schemas.py (el contrato de la API).\n"
          "// No editar a mano: regenerar tras cambiar la API.\n")
FASTAPI_SCHEMAS = frozenset({"HTTPValidationError", "ValidationError"})
# claves que no cambian el tipo; un esquema sin `type` que solo tenga estas admite cualquier valor
ANNOTATIONS = frozenset({"title", "description"})


def ref_name(ref: str) -> str:
    name = ref.rsplit("/", 1)[1]
    page = GENERIC_PAGE.match(name)
    return f"Page<{page.group(1)}>" if page else name


def ts_type(schema: dict[str, Any]) -> str:
    """Tipo de TypeScript de un esquema JSON de OpenAPI 3.1."""
    if "$ref" in schema:
        return ref_name(schema["$ref"])
    if "anyOf" in schema or "discriminator" in schema:  # un oneOf solo es una unión si un campo dice cuál es
        return " | ".join(dict.fromkeys(ts_type(s) for s in schema.get("anyOf") or schema["oneOf"]))
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " | ".join(json.dumps(v) for v in schema["enum"])
    kind = schema.get("type")
    if kind is None:
        if set(schema) <= ANNOTATIONS:
            return "unknown"  # un campo `Any`: cualquier valor
        raise ValueError(f"Esquema no soportado: {schema}")  # oneOf, allOf, not, prefixItems…
    if kind == "array":
        item = ts_type(schema["items"])
        return f"({item})[]" if " | " in item else f"{item}[]"
    if kind == "object" and "properties" not in schema:
        return "Record<string, unknown>"
    simple = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean", "null": "null"}
    if kind not in simple:
        raise ValueError(f"Esquema no soportado: {schema}")
    return simple[kind]


def interface(name: str, schema: dict[str, Any]) -> str:
    required = set(schema.get("required", []))
    fields = [f"  {field}{'' if field in required else '?'}: {ts_type(prop)};"
              for field, prop in schema["properties"].items()]
    return "\n".join([f"export interface {name} {{", *fields, "}"])


def is_page_of(name: str, schema: dict[str, Any]) -> bool:
    """¿`schema` es exactamente Page[T] (items: T[] y total: entero, los dos obligatorios) con la T de su nombre?"""
    props = schema.get("properties", {})
    items, total = props.get("items", {}), props.get("total", {})
    page = GENERIC_PAGE.match(name)
    return (page is not None and set(props) == {"items", "total"}
            and sorted(schema.get("required", [])) == ["items", "total"]
            and items.get("type") == "array" and "$ref" in items.get("items", {})
            and ref_name(items["items"]["$ref"]) == page.group(1)
            and total.get("type") == "integer")


def render(openapi: dict[str, Any]) -> str:
    """Texto completo de types.gen.ts para un /openapi.json."""
    blocks = []
    schemas = {name: s for name, s in openapi["components"]["schemas"].items() if name not in FASTAPI_SCHEMAS}
    pages = sorted(name for name in schemas if GENERIC_PAGE.match(name))
    for name in pages:  # todas las páginas se publican como un único genérico: tienen que tener su forma exacta
        if not is_page_of(name, schemas[name]):
            raise ValueError(f"{name} no tiene la forma de Page[T]")
    if pages:
        blocks.append("export interface Page<T> {\n  items: T[];\n  total: number;\n}")
    for name in sorted(set(schemas) - set(pages)):
        schema = schemas[name]
        if "enum" in schema or "discriminator" in schema:
            blocks.append(f"export type {name} = {ts_type(schema)};")
        else:
            blocks.append(interface(name, schema))
    return HEADER + "\n" + "\n\n".join(blocks) + "\n"


def main() -> None:
    from src.api.main import create_app  # aquí: importar el módulo no debe crear la aplicación

    OUTPUT.write_text(render(create_app().openapi()), encoding="utf-8", newline="\n")
    print(f"Escrito {OUTPUT}")


if __name__ == "__main__":
    main()
