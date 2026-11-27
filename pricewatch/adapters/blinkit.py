"""Blinkit (blinkit.com) - quick commerce, prices and stock vary by dark store.

Location: browser GPS position + Blinkit's location cookies as a hint + the
"Detect my location" button. Adjust the lists below if the popup changes.
"""

from __future__ import annotations

from ..config import Location
from .base import QuickCommerceAdapter


class BlinkitAdapter(QuickCommerceAdapter):
    name = "blinkit"
    base_url = "https://blinkit.com"
    home_url = "https://blinkit.com"
    search_url = "https://blinkit.com/s/?q={q}"
    location_buttons = ["Detect my location", "Use current location", "Use my current location"]
    pincode_placeholders = ["search delivery location", "search for area", "pincode"]

    def prepare(self, ctx, location: Location):
        ctx.add_cookies([
            {"name": "gr_1_lat", "value": str(location.lat), "domain": ".blinkit.com", "path": "/"},
            {"name": "gr_1_lon", "value": str(location.lon), "domain": ".blinkit.com", "path": "/"},
        ])
