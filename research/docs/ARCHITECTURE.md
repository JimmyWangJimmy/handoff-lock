# StillRef / design record 001

**Decision** · Name a selection by its run ID. Retain its member revisions. Resolve verified replicas and grants at the time of use. Issue another run when the request calls for new data.

## What changes independently?

| Object | Stable reference | Mutable state | Invariant |
|---|---|---|---|
| Asset | opaque random ID | labels, newer versions | equal bytes can have different owners |
| Revision | asset ID and counter | verified location | digest fixed by host API |
| Term | caller-managed key | display label | rename leaves membership intact |
| Classification | asset and term | presence | many-to-many, no ACL effect |
| Run | opaque random ID | audience | one recorded revision per selected asset |
| Grant | reader, asset and revision | presence | no implicit access to other revisions |
| Audit | sequence | append via API | local history, no tamper protection |

Terms can represent independent dimensions. The core does not enumerate media types, domains or schema properties. JSON attributes belong to a revision. The asset row also keeps the original registration attributes. Labels and metadata never trigger executable handlers. A term whose meaning changes should get a new ID. Two localized names for the same concept require an external vocabulary in this release. The query language currently accepts one exact term.

## A small interface

```mermaid
flowchart TD
  A[Trusted task host] --> B{What should be preserved?}
  B -->|Refresh| C[Select today's visible heads]
  C --> D[New immutable member list]
  B -->|Replay| E[Existing member list]
  D --> F[Verify audience]
  E --> F
  F --> G[Check today's per-revision grant]
  G --> H[Resolve location and verify bytes]
  H --> I[Return receipts and optional payload]
```

- Register and classify are owner operations. Registration fingerprints in chunks. It leaves bytes in place. Owners must retain old bytes independently before overwriting sources.
- Freeze records the heads authorized for the selector in one SQLite transaction. It skips unauthorized heads. It never selects an older version to conceal an unavailable head.
- The owner may share a run and may grant an individual revision. These decisions are independent. To refresh, select again with the intended selector. A frozen run cannot be silently refreshed.
- Replay opens a single write transaction before looking up the audience. A reader without audience access receives one generic refusal. An admitted reader may see membership. For each revision the host checks its grant, loads the current path, hashes exactly the bytes returned, then logs the result. A receipt is a record of that read, never a permit for the next one.
- Relocate updates a mapping after checking the proposed replica. Copying and deletion remain outside the API. Concurrently modified files may fail validation. An unreadable target produces unavailable.
- There is no category inheritance, wildcard grant, implicit translation or automatic data migration. The host supplies opaque IDs as strings. Protect the owner interface.

## Trust and failure

This proof of concept assumes trusted catalog code, local storage paths managed by the owner, an intact registry and a caller identity authenticated outside the library. It models logical grants. It does not secure files from other processes under the same OS user. No remote listener is included. Never run an unrestricted owner CLI in an agent sandbox.

| Condition | Expected host behavior |
|---|---|
| Missing or revoked audience | Refuse the run without listing members |
| Audience admitted, grant missing | Return denied for the revision, omit digest and bytes |
| Path missing or cannot open | Return unavailable, never substitute the current head |
| Bytes differ | Return integrity, withhold bytes |
| Some results withheld | Receiver must decide whether the analysis is still meaningful |
| Grant revoked while replay holds the transaction | Revocation is ordered after this replay, effective for the next one |
| Another tool previously copied output | No retroactive erasure is possible |

Readers must treat returned content as untrusted input. The resolver never interprets it. Host permissions, logs, and any subsequent aggregation or publication need separate review. Even a digest or membership count may be sensitive. A user authorized for membership can retain previous receipts.

## Limits and evolution

The implementation buffers one file per receipt-only read and up to the sum of the successful inputs in payload mode. The SQLite write lock covers I/O. This is intentionally simple and inappropriate for large video libraries or a multi-tenant service. The next adapter should stream to an isolated staging area, release only verified content and recheck authorization when issuing a delivery handle. Define the exact boundary for revocation before splitting transactions.

A production architecture can replace explicit member rows with immutable table snapshots, add a versioned schema registry, and attach provenance for transformations. Keep identity independent of storage. A location adapter should resolve a revision, validate digest and size, report cost and explain failure. Treat remote compute placement, export controls and spend authorization as policy decisions. An extensible taxonomy must never grant access implicitly.

Portable references would require a catalog namespace, an export format with verified revision records and a destination authority for policy decisions. Run IDs in v0.1 are local to one registry. The examples hand off between connections to that registry.
