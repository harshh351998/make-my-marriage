"""Trusted-proxy-aware client IP extraction for rate limiting and diagnostics."""

from fastapi import Request

from app.core.config import canonicalize_ip_address


def _parse_canonical_ip(value: str) -> str | None:
    candidate = value.strip()
    if not candidate:
        return None
    try:
        return canonicalize_ip_address(candidate)
    except ValueError:
        return None


def extract_client_ip(
    request: Request,
    *,
    trusted_proxy_hops: int,
    trusted_proxy_ips: frozenset[str],
) -> str:
    """Resolve client IP strictly without trusting spoofed X-Forwarded-For headers.

    Rules:
    - Consults `X-Forwarded-For` ONLY when the canonicalized direct peer IP is in
      the canonicalized `trusted_proxy_ips` set AND `trusted_proxy_hops >= 1`.
    - Never discards malformed entries before counting hops.
    - Fails closed to the direct peer IP if any chain entry is invalid or if fewer
      entries exist than `trusted_proxy_hops` (never falls back to leftmost entry).
    """
    direct_host = request.client.host if request.client is not None else ""
    direct_ip = _parse_canonical_ip(direct_host)
    canonical_trusted = {
        norm for raw in trusted_proxy_ips if (norm := _parse_canonical_ip(raw)) is not None
    }

    if trusted_proxy_hops <= 0 or direct_ip is None or direct_ip not in canonical_trusted:
        return direct_ip or "unknown"

    xff_headers = request.headers.getlist("x-forwarded-for")
    if len(xff_headers) != 1:
        return direct_ip

    raw_entries = xff_headers[0].split(",")
    if len(raw_entries) < trusted_proxy_hops:
        return direct_ip

    parsed_chain: list[str] = []
    for entry in raw_entries:
        canonical = _parse_canonical_ip(entry)
        if canonical is None:
            return direct_ip
        parsed_chain.append(canonical)

    index = len(parsed_chain) - trusted_proxy_hops
    if index < 0:
        return direct_ip
    return parsed_chain[index]
