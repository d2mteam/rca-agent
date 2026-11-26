"""OpenRCA-style cases for the systems envs/ runs on this machine, from the injector's labels (envs/inject.py).

    python -m rca.openrca.selfrun <system> <labels.jsonl> <out dir>     # writes <out>/query.csv and <out>/record.csv

A case's question says only when users had a problem; the component and the reason are the injector's.
"""

import sys
from pathlib import Path

from rca.openrca import oteldemo

# What envs/inject.py does to a container, by the reason it records (tests check the two lists agree).
REASONS = ("service down", "service unresponsive", "network latency", "network packet loss", "CPU limit")

COMPONENTS = {
    "Boutique": ("frontend", "checkoutservice", "productcatalogservice", "currencyservice", "paymentservice",
                 "shippingservice", "emailservice", "recommendationservice", "cartservice", "redis-cart", "adservice"),
    "SockShop": ("front-end", "edge-router", "catalogue", "catalogue-db", "carts", "carts-db", "orders", "orders-db",
                 "shipping", "queue-master", "rabbitmq", "payment", "user", "user-db"),
}


if __name__ == "__main__":
    system, out = sys.argv[1], Path(sys.argv[3])
    if system not in COMPONENTS:
        raise SystemExit(f"unknown system {system!r}; choose from {', '.join(COMPONENTS)}")
    out.mkdir(parents=True, exist_ok=True)
    oteldemo.write_cases(Path(sys.argv[2]), out)
