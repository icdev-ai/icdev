"""Node and edge builders for the Network canvas seed data.

Imported by ``init_db``, which is the entry point; do not import this directly.
"""

import uuid


def _node(nid, label, ntype, x, y, extra=None):
    n = {"id": nid, "label": label, "type": ntype, "x": x, "y": y}
    if extra:
        n.update(extra)
    return n


def _edge(src, dst, label="", protocol=""):
    return {"id": str(uuid.uuid4())[:8], "source": src, "target": dst, "label": label, "protocol": protocol}
