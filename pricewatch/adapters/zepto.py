"""Zepto (zeptonow.com) - quick commerce, prices and stock vary by store.

Zepto's API may report prices in paise; `price_divisor: auto` in the client
config converts 4000 -> ₹40 (grocery profile only).
"""

from __future__ import annotations

from .base import QuickCommerceAdapter


class ZeptoAdapter(QuickCommerceAdapter):
    name = "zepto"
    base_url = "https://www.zeptonow.com"
    home_url = "https://www.zeptonow.com"
    search_url = "https://www.zeptonow.com/search?query={q}"
    location_openers = ["Select Location", "Location"]
    location_buttons = ["Use my current location", "Use current location", "Detect my location", "Enable"]
    confirm_buttons = ["Confirm & Continue", "Confirm Location", "Confirm", "Continue"]
    pincode_placeholders = ["search a new address", "search for area", "pincode"]
