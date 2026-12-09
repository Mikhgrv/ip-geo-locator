"""Read the input file and extract one IPv4/IPv6 address or CIDR network per line."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple, Union

IPNetwork = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

_IPV4_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?(?![\d.])")
_IPV6_RE = re.compile(
    r"(?<![0-9A-Za-z:])((?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4})(?:/(\d{1,3}))?"
    r"(?![0-9A-Za-z:])")


@dataclass
class InputEntry:
    """One meaningful line of the input file."""

    line_no: int
    original: str
    network: Optional[IPNetwork] = None
    error: Optional[str] = None
    is_cidr: bool = False
    duplicates: List[int] = field(default_factory=list)

    @property
    def display(self) -> str:
        """Address (or the whole subnet for CIDR input) as shown in the table."""
        if self.network is None:
            return self.original
        if self.is_cidr:
            return str(self.network)
        return str(self.network.network_address)

    @property
    def address(self) -> Optional[IPAddress]:
        """The address that is actually looked up (the network address for CIDR)."""
        return None if self.network is None else self.network.network_address

    @property
    def is_public(self) -> bool:
        """False for private, reserved, loopback, CGNAT and similar ranges."""
        if self.network is None:
            return False
        addr = self.network.network_address
        if not addr.is_global or addr.is_multicast:
            return False
        if isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT:
            return False
        return True


_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def extract_network(text: str) -> Tuple[Optional[IPNetwork], bool]:
    """Find the first valid address or CIDR in ``text``.

    Returns ``(network, is_cidr)``; ``network`` is None when nothing is found.
    """
    found: List[Tuple[int, IPNetwork, bool]] = []
    for regex in (_IPV4_RE, _IPV6_RE):
        for match in regex.finditer(text):
            addr, plen = match.group(1), match.group(2)
            try:
                if plen is not None:
                    net = ipaddress.ip_network(f"{addr}/{plen}", strict=False)
                    found.append((match.start(), net, True))
                else:
                    ip = ipaddress.ip_address(addr)
                    found.append((match.start(), ipaddress.ip_network(ip), False))
                break
            except ValueError:
                continue
    if not found:
        return None, False
    found.sort(key=lambda item: item[0])
    _, net, is_cidr = found[0]
    if is_cidr and net.num_addresses == 1:
        is_cidr = False
    return net, is_cidr


def parse_lines(lines: List[str], max_addresses: int = 0) -> Tuple[List[InputEntry], List[str]]:
    """Turn raw lines into entries; duplicates are merged into the first occurrence.

    Returns ``(entries, warnings)``. ``max_addresses`` of 0 means no limit.
    """
    entries: List[InputEntry] = []
    warnings: List[str] = []
    seen = {}
    valid = 0
    for idx, raw in enumerate(lines, start=1):
        text = raw.strip().lstrip("﻿")
        if not text or text.startswith("#"):
            continue
        net, is_cidr = extract_network(text)
        if net is None:
            entries.append(InputEntry(idx, text, error=f"рядок {idx}: не знайдено IP-адреси"))
            continue
        entry = InputEntry(idx, text, network=net, is_cidr=is_cidr)
        key = entry.display
        if key in seen:
            seen[key].duplicates.append(idx)
            continue
        if max_addresses and valid >= max_addresses:
            warnings.append(f"Оброблено лише перші {max_addresses} адрес "
                            f"([input] max_addresses); решту пропущено, починаючи з рядка {idx}")
            break
        seen[key] = entry
        entries.append(entry)
        valid += 1
    return entries, warnings


def read_input(path: Path, max_addresses: int = 0) -> Tuple[List[InputEntry], List[str]]:
    """Read ``path`` (UTF-8, with or without BOM; falls back to cp1251)."""
    data = Path(path).read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1251", errors="replace")
    return parse_lines(text.splitlines(), max_addresses)
