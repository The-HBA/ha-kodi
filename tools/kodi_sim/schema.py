"""Check call parameters against Kodi's own description of its methods (`JSONRPC.Introspect`)."""

from __future__ import annotations

from typing import Any


class ParamError(Exception):
    """A call's parameters do not fit the method."""

    def __init__(self, message: str, name: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.name = name


class Schema:
    """The method and type descriptions of one Kodi version."""

    def __init__(self, introspect: dict[str, Any]) -> None:
        self.methods: dict[str, Any] = introspect.get("methods", {})
        self.types: dict[str, Any] = introspect.get("types", {})

    def has_method(self, method: str) -> bool:
        return method in self.methods

    def normalise(self, method: str, params: Any) -> dict[str, Any]:
        """Return the parameters by name, or raise `ParamError`."""
        spec = self.methods[method].get("params", [])
        names = [p["name"] for p in spec]
        named = self._by_name(names, params)
        for param in spec:
            name = param["name"]
            if name in named:
                if not self._ok(param, named[name]):
                    raise ParamError("Received value does not match the type definition", name)
            elif param.get("required"):
                raise ParamError("Missing parameter", name)
        return named

    @staticmethod
    def _by_name(names: list[str], params: Any) -> dict[str, Any]:
        if params is None:
            return {}
        if isinstance(params, list):
            if len(params) > len(names):
                raise ParamError("Too many parameters")
            return dict(zip(names, params, strict=False))
        if not isinstance(params, dict):
            raise ParamError("Invalid parameters")
        for name in params:
            if name not in names:
                raise ParamError("Too many parameters", name)
        return params

    # --- values ------------------------------------------------------------------------

    def _resolve(self, schema: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in schema:
            base = self.types.get(schema["$ref"], {})
            schema = {**base, **{k: v for k, v in schema.items() if k != "$ref"}}
        return schema

    def _ok(self, schema: dict[str, Any], value: Any) -> bool:
        schema = self._resolve(schema)
        kind = schema.get("type")
        if isinstance(kind, list):
            return any(self._ok(k if isinstance(k, dict) else {"type": k}, value) for k in kind)
        if "enums" in schema and value not in schema["enums"]:
            return False
        if kind is None:
            kind = self._implied_kind(schema)
        check = getattr(self, f"_is_{kind}", None)
        return True if check is None else check(schema, value)

    @staticmethod
    def _implied_kind(schema: dict[str, Any]) -> str:
        if "items" in schema:
            return "array"
        return "object" if ("properties" in schema or "extends" in schema) else "any"

    @staticmethod
    def _in_range(schema: dict[str, Any], value: float) -> bool:
        return schema.get("minimum", value) <= value <= schema.get("maximum", value)

    def _is_string(self, schema: dict[str, Any], value: Any) -> bool:
        return isinstance(value, str) and len(value) >= schema.get("minLength", 0)

    def _is_integer(self, schema: dict[str, Any], value: Any) -> bool:
        return (
            isinstance(value, int) and not isinstance(value, bool) and self._in_range(schema, value)
        )

    def _is_number(self, schema: dict[str, Any], value: Any) -> bool:
        number = isinstance(value, int | float) and not isinstance(value, bool)
        return number and self._in_range(schema, value)

    def _is_boolean(self, _schema: dict[str, Any], value: Any) -> bool:
        return isinstance(value, bool)

    def _is_null(self, _schema: dict[str, Any], value: Any) -> bool:
        return value is None

    def _item_schemas(self, schema: dict[str, Any]) -> list[dict[str, Any]]:
        """The allowed kinds of element: the array's own and those it extends."""
        extends = schema.get("extends", [])
        found = [schema["items"]] if isinstance(schema.get("items"), dict) else []
        for parent in [extends] if isinstance(extends, str) else extends:
            found += self._item_schemas(self._resolve({"$ref": parent}))
        return found

    def _is_array(self, schema: dict[str, Any], value: Any) -> bool:
        if not isinstance(value, list) or len(value) < schema.get("minItems", 0):
            return False
        allowed = self._item_schemas(schema)
        return not allowed or all(any(self._ok(a, v) for a in allowed) for v in value)

    def _properties(self, schema: dict[str, Any]) -> dict[str, Any]:
        extends = schema.get("extends", [])
        parents = [extends] if isinstance(extends, str) else extends
        merged: dict[str, Any] = {}
        for parent in parents:
            merged.update(self._properties(self._resolve({"$ref": parent})))
        merged.update(schema.get("properties", {}))
        return merged

    def _is_object(self, schema: dict[str, Any], value: Any) -> bool:
        if not isinstance(value, dict):
            return False
        properties = self._properties(schema)
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in properties:
                if not self._ok(properties[key], item):
                    return False
            elif extra is False or (isinstance(extra, dict) and not self._ok(extra, item)):
                return False
        return all(key in value for key, spec in properties.items() if spec.get("required"))
