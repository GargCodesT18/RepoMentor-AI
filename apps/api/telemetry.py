"""Emit structured operational events without request or repository content."""

import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger("repomentor.events")
logger.setLevel(logging.INFO)
logger.propagate = False
logger.addHandler(logging.StreamHandler())


def event(enabled: bool, name: str, **fields: object) -> None:
    if enabled:
        logger.info(
            json.dumps({"at": datetime.now(timezone.utc).isoformat(), "event": name, **fields})
        )
