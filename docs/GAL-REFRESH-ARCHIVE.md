# Optional private GAL refresh archive
Existing refresh logical IDs stay the native content-addressed semantic SHA256.
The optional private ".gal-refresh-archive.json" in a single local Store root
pins a bounded JSON index at a separate owner-private archive root. Each index
entry records raw bytes and SHA256, lossless gzip bytes and SHA256. The original
full path is derivable from the explicitly bound Store root and semantic ID;
it is not changed in historical evidence or journal payloads. No student data,
real index, account configuration, keys, or archive bytes belong in source.
The original primary is checked for exact raw bytes whenever present; only
genuine absence can fall back to one pinned gzip object. Other artifact kinds
retain their existing behavior. New refreshes remain normal JSON. If an
explicit native save repeats an archived ID, the exact original bytes may be
rematerialized so the existing path-return contract is preserved; merely
reading never creates files.

The small read-only compatibility dependency _gal_pinned_storage.py was
originally vendored from GAL pinned_storage.py (SHA256
108a5780a331b46470481da9a05c4b739a305683340928a608cdc2182825b1bf).
The source here is the updated shared descriptor-ownership candidate, SHA256
40ad667965bef066db79cf6fb0721f9ee81c981580bcd9795f4a030687e83455.
The paired GAL source update must be independently tested before release;
this does not assert that an installed GAL runtime has been updated.
There is no second compression algorithm, runtime path import, or new external
package. Treat upgrades as a paired, independently tested repin of the shared
contract.

The desktop status reader and native Store use the same adapter; current
native worker, service and GET receipt authority remain unchanged. Conversion
requires offline exact allowlist review, native semantic digest verification,
lossless roundtrip, no duplicate entries or paths, strict private modes, and
known consumer qualification. Do not enable destructive cleanup on installation.
Before retirement, qualify every deployed worker and any direct historical
artifact access. The non-content-addressed completion marker is out of scope.
A change to a present primary, binding, archived bytes, or semantic digest
holds rather than silently downgrading; a missing optional binding retains
legacy behavior. Keep binding and index as durable private state; do not remove
or substitute them after retiring primaries. The archive is storage only, not
new authority to grade, post, retry or interpret a native operation.
