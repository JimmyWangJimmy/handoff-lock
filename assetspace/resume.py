"""Project handoffs from one authorized frozen graph, without reading asset bodies."""
from collections import Counter, defaultdict, deque

from .model import parse


FIELDS = ("title", "goal", "state", "recorded", "claim", "next", "scope", "operation",
          "purpose", "definition", "engine", "version", "status", "checked_at")


def excerpt(attrs):
    """Only pass through short strings. All returned text is untrusted."""
    return {k: v if len(v) <= 400 else v[:399] + "…" for k in FIELDS
            for v in [attrs.get(k)] if isinstance(v, str) and v}


def resume(workspace, snapshot, project="", *, actor="owner", limit=12, offset=0):
    if type(limit) is not int or not 1 <= limit <= 50 or type(offset) is not int or offset < 0:
        raise ValueError("invalid page")
    graph = workspace.replay(snapshot, actor=actor, verify=False)
    docs = graph["documents"]
    root = project or graph["root"]
    if root not in docs or "project" not in docs[root]["kinds"]:
        raise ValueError("select an exact project revision in this snapshot")

    edges = defaultdict(list)
    notes = set()
    for src, _, role, dst in graph["edges"]:
        edges[src].append((role, dst))
        # Desk decisions point back to the exact project they describe.
        if role == "project" and dst == root and "memory" in docs[src]["kinds"]:
            notes.add(src)

    # One shortest explanation per version. Never walk backwards through shared data.
    via = {root: None}
    queue = deque([root])
    while queue:
        current = queue.popleft()
        for role, target in edges[current]:
            if target not in via:
                via[target] = dict(source=current, role=role, direction="out")
                queue.append(target)
        if current == root:
            for target in sorted(notes - via.keys()):
                via[target] = dict(source=root, role="project", direction="in")
                queue.append(target)

    kinds = Counter()
    versions = Counter()
    blobs = {}
    priority = ("memory", "skill", "compute", "environment", "project", "artifact")

    def rank(ref):
        return next((i for i, k in enumerate(priority) if k in docs[ref]["kinds"]), len(priority))

    ordered = sorted((ref for ref in via if ref != root), key=rank)
    for ref in via:
        versions[parse(ref)[0]] += 1
        if ref != root:
            kinds.update(docs[ref]["kinds"])
        blob = graph["nodes"][ref]
        if blob["sha256"] is not None:
            blobs[blob["sha256"]] = blob["size"]

    def describe(ref):
        doc = docs[ref]
        return dict(ref=ref, kinds=doc["kinds"], via=via[ref], fields=excerpt(doc["attrs"]),
                    multiple_revisions=versions[doc["id"]] > 1)

    return dict(snapshot=snapshot, project=describe(root), total=len(ordered),
                by_kind=dict(kinds), offset=offset,
                next_offset=offset + limit if offset + limit < len(ordered) else None,
                items=[describe(ref) for ref in ordered[offset:offset + limit]],
                metadata_only=True, distinct_blobs=len(blobs), stored_bytes=sum(blobs.values()),
                multi_revision_assets=sum(n > 1 for n in versions.values()))
