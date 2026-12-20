"""Format 1. Open classifications, explicit links, versioned attribute rules."""
import hashlib
import json
import math
import re


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":"))


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[\w][\w.:-]{0,119}", value):
        raise ValueError("use a short identifier without path separators or @")
    return value


def revision(n):
    if type(n) is not int or not 0 < n <= 2**63 - 1:
        raise ValueError("expected a positive revision number")
    return n


def key(asset, rev):
    return f"{name(asset)}@{revision(rev)}"


def parse(ref):
    asset, sep, version = ref.partition("@")
    if sep and (not version.isascii() or not version.isdecimal()):
        raise ValueError("invalid revision")
    return name(asset), revision(int(version)) if sep else None


def digest(stream, output=None, *, limit=None):
    h, size = hashlib.sha256(), 0
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
        size += len(chunk)
        if limit is not None and size > limit:
            break
        if output is not None:
            output.write(chunk)
    return h.hexdigest(), size


def selection(q):
    if not isinstance(q, dict) or not q or q.keys() - {"kind", "tag"}:
        raise ValueError("select by kind, tag or both")
    for value in q.values():
        name(value)
    return q


def matches(doc, query):
    return all(value in doc[k + "s"] for k, value in query.items())


def normalize(doc):
    if not isinstance(doc, dict) or doc.keys() - {"id", "kinds", "tags", "attrs", "links", "schemas"}:
        raise ValueError("put custom fields under attrs")
    doc = json.loads(encode(doc))
    name(doc.get("id"))
    for field in ("kinds", "tags", "schemas"):
        values = doc.setdefault(field, [])
        if not isinstance(values, list):
            raise ValueError(field + " must be a list")
        doc[field] = sorted(set(name(v) for v in values))
    if not isinstance(doc.setdefault("attrs", {}), dict):
        raise ValueError("attrs must be an object")
    if not isinstance(doc.setdefault("links", []), list):
        raise ValueError("links must be a list")
    for link in doc["links"]:
        if not isinstance(link, dict):
            raise ValueError("expected a link object")
        name(link.get("role"))
        if set(link) == {"role", "ref"} and isinstance(link["ref"], str):
            parse(link["ref"])
        elif set(link) == {"role", "query"}:
            selection(link["query"])
        else:
            raise ValueError("each role needs one ref or query")
    return doc


TYPES = {
    "string": (str,), "integer": (int,), "number": (int, float),
    "boolean": (bool,), "object": (dict,), "array": (list,),
}


def validate_schema(fields):
    if not isinstance(fields, dict) or not fields:
        raise ValueError("schema needs field rules")
    for field, rule in fields.items():
        name(field)
        if (not isinstance(rule, dict) or rule.keys() - {"type", "unit", "required", "min", "max"}
                or not isinstance(rule.get("type"), str) or rule["type"] not in TYPES
                or type(rule.get("required", False)) is not bool):
            raise ValueError("invalid field rule for " + field)
        if "unit" in rule and (not isinstance(rule["unit"], str) or not rule["unit"]):
            raise ValueError("invalid unit")
        for bound in ("min", "max"):
            if bound in rule and (rule["type"] not in ("integer", "number")
                                  or type(rule[bound]) not in (int, float)):
                raise ValueError("invalid numeric rule")
        if rule.get("min", -math.inf) > rule.get("max", math.inf):
            raise ValueError("inverted range")


def check_fields(fields, attrs):
    for field, rule in fields.items():
        if field not in attrs and not rule.get("required"):
            continue
        if field not in attrs or type(attrs[field]) not in TYPES[rule["type"]]:
            raise ValueError("missing field or incorrect type for " + field)
        if ("min" in rule and attrs[field] < rule["min"] or
                "max" in rule and attrs[field] > rule["max"]):
            raise ValueError("outside allowed range for " + field)
