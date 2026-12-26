from __future__ import annotations

import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Literal

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from ..model import Provider

DEFAULT_URL_CHECK_TIMEOUT = 10
URL_CHECK_MAX_WORKERS = 8
_URL_CHECK_USER_AGENT = (
    "Mozilla/5.0 (compatible; tarifas-carregamento-ve-link-checker/1.0)"
)
_HEAD_FALLBACK_STATUSES = (400, 403, 405, 501)
_BOT_BLOCK_STATUSES = (403, 429)


@dataclass(frozen=True)
class UrlCheckResult:
    status: Literal["ok", "blocked", "error"]
    reason: str | None = None


def _is_missing_local_issuer_error(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, ssl.SSLCertVerificationError) and (
        "unable to get local issuer certificate" in str(reason).lower()
    )


def _load_certificate_bytes(data: bytes) -> x509.Certificate:
    if data.lstrip().startswith(b"-----BEGIN"):
        return x509.load_pem_x509_certificate(data)
    return x509.load_der_x509_certificate(data)


def _build_aia_ssl_context(
    url: str, timeout: float = DEFAULT_URL_CHECK_TIMEOUT, max_depth: int = 2
) -> ssl.SSLContext | None:
    """Build a verified SSLContext augmented with intermediate CAs fetched via AIA."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return None
    port = parsed.port or 443

    # Retrieve only the peer leaf certificate to read its AIA caIssuers extension.
    probe_ctx = ssl.create_default_context()
    probe_ctx.check_hostname = False
    probe_ctx.verify_mode = ssl.CERT_NONE
    with (
        socket.create_connection((parsed.hostname, port), timeout=timeout) as sock,
        probe_ctx.wrap_socket(sock, server_hostname=parsed.hostname) as ssock,
    ):
        der = ssock.getpeercert(binary_form=True)
    if not der:
        return None

    cert = x509.load_der_x509_certificate(der)
    pem_parts: list[str] = []
    seen_urls: set[str] = set()

    for _ in range(max_depth):
        try:
            aia = cert.extensions.get_extension_for_oid(
                x509.oid.ExtensionOID.AUTHORITY_INFORMATION_ACCESS
            ).value
        except x509.ExtensionNotFound:
            break
        ca_urls = [
            desc.access_location.value
            for desc in aia
            if desc.access_method == x509.oid.AuthorityInformationAccessOID.CA_ISSUERS
            and isinstance(desc.access_location, x509.UniformResourceIdentifier)
            and desc.access_location.value not in seen_urls
        ]
        if not ca_urls:
            break
        ca_url = ca_urls[0]
        seen_urls.add(ca_url)
        with urllib.request.urlopen(ca_url, timeout=timeout) as resp:
            ca_bytes = resp.read()
        ca_cert = _load_certificate_bytes(ca_bytes)
        pem_parts.append(
            ca_cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
        )
        cert = ca_cert

    if not pem_parts:
        return None

    ctx = ssl.create_default_context()
    ctx.load_verify_locations(cadata="\n".join(pem_parts))
    return ctx


def check_single_url(
    url: str, timeout: float = DEFAULT_URL_CHECK_TIMEOUT
) -> UrlCheckResult:
    """Check whether a URL is reachable without bypassing access controls."""
    headers = {"User-Agent": _URL_CHECK_USER_AGENT}
    ssl_ctx: ssl.SSLContext | None = None
    tried_aia = False
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, headers=headers, method=method)
        while True:
            try:
                with urllib.request.urlopen(
                    req, timeout=timeout, context=ssl_ctx
                ) as resp:
                    status = getattr(resp, "status", None) or resp.getcode()
                    if status is not None and status >= 400:
                        if method == "HEAD" and status in _HEAD_FALLBACK_STATUSES:
                            break
                        if status in _BOT_BLOCK_STATUSES:
                            return UrlCheckResult("blocked", f"HTTP {status}")
                        return UrlCheckResult("error", f"HTTP {status}")
                    return UrlCheckResult("ok")
            except urllib.error.HTTPError as e:
                if method == "HEAD" and e.code in _HEAD_FALLBACK_STATUSES:
                    break
                reason = f"HTTP {e.code} {e.reason}".strip()
                if e.code in _BOT_BLOCK_STATUSES:
                    return UrlCheckResult("blocked", reason)
                return UrlCheckResult("error", reason)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                if not tried_aia and _is_missing_local_issuer_error(e):
                    tried_aia = True
                    try:
                        ssl_ctx = _build_aia_ssl_context(url, timeout=timeout)
                    except (
                        urllib.error.URLError,
                        TimeoutError,
                        OSError,
                        ValueError,
                    ):
                        return UrlCheckResult("error", str(e))
                    if ssl_ctx is not None:
                        continue
                return UrlCheckResult("error", str(e))
    return UrlCheckResult("error", "Inaccessible")


def collect_provider_urls(providers: list[Provider]) -> list[tuple[str, str, str]]:
    """Collect (provider_name, field_name, url) tuples for all URL fields on providers."""
    entries: list[tuple[str, str, str]] = []
    for prov in providers:
        if prov.url:
            entries.append((prov.name, "url", prov.url))
        if prov.app_url:
            for platform in ("web", "android", "ios"):
                val = getattr(prov.app_url, platform, None)
                if val:
                    entries.append((prov.name, f"app_url.{platform}", val))
        if prov.source and prov.source.urls:
            for idx, val in enumerate(prov.source.urls):
                if val:
                    field = (
                        "source.urls"
                        if len(prov.source.urls) == 1
                        else f"source.urls[{idx}]"
                    )
                    entries.append((prov.name, field, val))
    return entries


def check_provider_urls(
    providers: list[Provider],
    timeout: float = DEFAULT_URL_CHECK_TIMEOUT,
    max_workers: int = URL_CHECK_MAX_WORKERS,
) -> list[tuple[str, str, str, str]]:
    """Check all provider URLs concurrently, print warnings for failures, and return warning tuples."""
    entries = collect_provider_urls(providers)
    unique_urls = list(dict.fromkeys(url for _, _, url in entries))
    if not unique_urls:
        return []

    print(f"\nChecking {len(unique_urls)} unique URL(s)...")
    results: dict[str, UrlCheckResult] = {}
    with ThreadPoolExecutor(
        max_workers=min(max_workers, len(unique_urls))
    ) as executor:
        future_to_url = {
            executor.submit(check_single_url, url, timeout): url for url in unique_urls
        }
        for future in as_completed(future_to_url):
            url = future_to_url[future]
            try:
                results[url] = future.result()
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                results[url] = UrlCheckResult("error", str(e))

    warnings: list[tuple[str, str, str, str]] = []
    blocked_count = 0
    for prov_name, field, url in entries:
        result = results.get(url)
        if result is None or result.status == "ok":
            continue
        reason = result.reason or "Inaccessible"
        if result.status == "blocked":
            print(
                f"[SKIP] Could not verify URL for '{prov_name}' ({field}) "
                f"(blocked/rate-limited — verify in browser): {url} ({reason})"
            )
            blocked_count += 1
        else:
            print(
                f"[WARN] Broken/inaccessible URL for '{prov_name}' ({field}): "
                f"{url} ({reason})"
            )
            warnings.append((prov_name, field, url, reason))

    if not warnings and not blocked_count:
        print(f"[OK] All {len(unique_urls)} URL(s) are accessible.")
    else:
        parts = []
        if warnings:
            parts.append(f"{len(warnings)} warning(s)")
        if blocked_count:
            parts.append(f"{blocked_count} blocked/unverified")
        print(f"[WARN] URL check finished with {', '.join(parts)}. Continuing compilation.")
    return warnings
