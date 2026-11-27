from __future__ import annotations

from ..config import ClientConfig
from .amazon import AmazonAdapter
from .base import Adapter
from .bigbasket import BigBasketAdapter
from .blinkit import BlinkitAdapter
from .flipkart import FlipkartAdapter
from .instamart import InstamartAdapter
from .zepto import ZeptoAdapter

REGISTRY: dict[str, type[Adapter]] = {
    "blinkit": BlinkitAdapter,
    "zepto": ZeptoAdapter,
    "instamart": InstamartAdapter,
    "bigbasket": BigBasketAdapter,
    "amazon": AmazonAdapter,
    "flipkart": FlipkartAdapter,
}


def get_adapter(name: str, cfg: ClientConfig) -> Adapter:
    try:
        return REGISTRY[name](cfg)
    except KeyError:
        raise ValueError(f"Unknown platform '{name}'. Available: {', '.join(REGISTRY)}") from None
