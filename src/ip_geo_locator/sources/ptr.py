"""Reverse DNS (PTR) lookup; host name tokens are searched for place names."""

from __future__ import annotations

import concurrent.futures
import socket
from typing import Callable, Optional

from ip_geo_locator.models import PTR, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source
from ip_geo_locator.sources.whois_text import text_vote

Resolver = Callable[[str], str]


def system_resolver(ip: str) -> str:
    """Resolve a PTR record with the operating system resolver."""
    return socket.gethostbyaddr(ip)[0]


class PtrSource(Source):
    """Runs ``gethostbyaddr`` in a worker thread so a slow resolver cannot block."""

    name = PTR
    can_give_up = False

    def __init__(self, *args, resolver: Optional[Resolver] = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.resolver: Resolver = resolver or system_resolver

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = pool.submit(self.resolver, ctx.ip)
        try:
            hostname = future.result(timeout=self.settings.timeout_seconds)
        except concurrent.futures.TimeoutError:
            result.notes.append("PTR: таймаут")
            result.error = "таймаут"
            result.summary = "помилка"
            return
        except (socket.herror, socket.gaierror, OSError):
            result.summary = "—"
            return
        finally:
            pool.shutdown(wait=False)
        result.info["hostname"] = hostname
        tokens = hostname.replace("-", " ").replace(".", " ")
        vote = text_vote(self.gazetteer, [tokens])
        if vote is None:
            result.summary = "—"
            return
        city_key = vote["city"]
        label = self.gazetteer.city_name(city_key) if city_key else None
        result.observations.append(self.observation(
            vote["oblast"], city_key, details=hostname, city_label=label))
        result.summary = label or self.gazetteer.region_name(vote["oblast"])
