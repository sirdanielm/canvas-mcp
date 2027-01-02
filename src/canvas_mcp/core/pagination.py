"""Fail-closed Canvas Link header parsing shared by collection readers."""

import re

import httpx


class PaginationError(ValueError):
    """A continuation is ambiguous or malformed; discard partial data."""


# Parse each field before a relation-keyed mapping can discard duplicate links.
# A comma can occur inside the target or a quoted parameter.
_LINK_TARGET = re.compile(r"[ \t]*<([^<>\x00-\x20\x7f]+)>[ \t]*")
_TOKEN = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"
_LINK_PARAMETER = re.compile(
    rf';[ \t]*({_TOKEN})[ \t]*=[ \t]*({_TOKEN}|"(?:[^"\\\r\n]|\\.)*")[ \t]*'
)
_RELATIONS = re.compile(r"[a-z][a-z0-9.-]*(?: +[a-z][a-z0-9.-]*)*", re.ASCII | re.IGNORECASE)


def pagination_links(response: httpx.Response) -> dict[str, str]:
    """Return unambiguous Canvas page directions or hold the entire read."""
    links: dict[str, str] = {}
    invalid = "Canvas pagination link is malformed or unsupported."
    for field in response.headers.get_list("link"):
        offset = 0
        while True:
            target = _LINK_TARGET.match(field, offset)
            if not target:
                raise PaginationError(invalid)
            offset = target.end()
            relations = None
            while parameter := _LINK_PARAMETER.match(field, offset):
                offset = parameter.end()
                name, value = parameter.groups()
                if name.lower() == "anchor":
                    # A different link context cannot establish this page's successor.
                    raise PaginationError(invalid)
                if name.lower() == "rel":
                    value = value.removeprefix('"').removesuffix('"')
                    if relations is not None or not _RELATIONS.fullmatch(value):
                        raise PaginationError(invalid)
                    relations = value.lower().split()
            if not relations:
                raise PaginationError(invalid)
            for relation in relations:
                if relation == "previous":
                    relation = "prev"
                if relation in {"next", "prev"}:
                    if relation in links:
                        raise PaginationError("Canvas pagination direction is ambiguous.")
                    links[relation] = target[1]
            if offset == len(field):
                break
            if field[offset] != ",":
                raise PaginationError(invalid)
            offset += 1
    return links
