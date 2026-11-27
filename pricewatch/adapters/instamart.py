"""Swiggy Instamart (swiggy.com/instamart) - quick commerce, varies by dark store.

Location: browser GPS position + Swiggy's "locate me" style buttons, or typing
the pincode into the address search. Adjust the lists if Swiggy changes the flow.
"""

from __future__ import annotations

from .base import QuickCommerceAdapter


class InstamartAdapter(QuickCommerceAdapter):
    name = "instamart"
    base_url = "https://www.swiggy.com"
    home_url = "https://www.swiggy.com/instamart"
    search_url = "https://www.swiggy.com/instamart/search?custom_back=true&query={q}"
    location_openers = ["Setup your precise location", "Other", "Location"]
    location_buttons = ["Use my current location", "Get current location", "Locate Me", "Detect my location"]
    confirm_buttons = ["Confirm Location", "Confirm & Proceed", "Confirm"]
    pincode_placeholders = ["search for area", "enter your delivery location", "pincode"]
