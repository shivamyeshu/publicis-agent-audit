"""BigBasket (bigbasket.com) - grocery, prices and stock vary by city / pincode.

BigBasket asks for a delivery location; we try the location buttons first, then
type the pincode. Adjust the lists below if the popup changes.
"""

from __future__ import annotations

from .base import QuickCommerceAdapter


class BigBasketAdapter(QuickCommerceAdapter):
    name = "bigbasket"
    base_url = "https://www.bigbasket.com"
    home_url = "https://www.bigbasket.com"
    search_url = "https://www.bigbasket.com/ps/?q={q}&nc=as"
    location_openers = ["Select Location", "Delivery in", "Change"]
    location_buttons = ["Use my current location", "Detect my location", "Use current location"]
    confirm_buttons = ["Continue", "Confirm"]
    pincode_placeholders = ["search for area or street name", "enter pincode", "pincode", "search for area"]
