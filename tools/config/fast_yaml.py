#!/usr/bin/env python3
"""``yaml.safe_load`` through libyaml when it is available (tokopt-hyg-01).

Same safe schema, about 12x faster. Use it for configuration read at startup or
per request; ``component_registry.yaml`` alone cost 0.4s of every startup.
"""

from __future__ import annotations

from typing import Any

import yaml

_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def safe_load(stream: Any) -> Any:
    return yaml.load(stream, Loader=_LOADER)  # nosec B506 -- a SafeLoader either way
