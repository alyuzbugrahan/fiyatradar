"""What every source returns after a fetch."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Fetched:
    content: bytes                          #exactly what the source gave us
    ext: str                                #file extention for the landing key
    delivered_at: datetime | None           #when the source made it acailable (UTC), if known