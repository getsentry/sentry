from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sentry.types.cell import find_all_cell_names, get_cell_by_name


@dataclass(frozen=True)
class CellTarget:
    name: str
    address: str
    authority: str
    aliases: tuple[str, ...]


def _spread_cell_address(addr: str, count: int) -> list[str]:
    parts = urlsplit(addr)
    return [
        urlunsplit(parts._replace(netloc=f"endpoint{idx}.{parts.netloc}"))
        for idx in range(1, count + 1)
    ]


def build_cells_targets(config: Any) -> dict[str, CellTarget]:
    rv = {}
    for name in find_all_cell_names():
        cell, aliases = get_cell_by_name(name), []
        if config.endpoints.protos.get(cell.name) == "h2" and cell.api_gateway_h2_address:
            addr = cell.api_gateway_h2_address
            if config.cells.topology_spread:
                aliases = _spread_cell_address(addr, config.cells.topology_spread)
        elif config.endpoints.use_cell_gw and cell.api_gateway_address:
            addr = cell.api_gateway_address
        else:
            addr = cell.address
        rv[cell.name] = CellTarget(
            name=cell.name,
            authority=cell.address,
            address=addr,
            aliases=tuple(aliases),
        )
    return rv
