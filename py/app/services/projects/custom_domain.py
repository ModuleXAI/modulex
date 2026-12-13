"""Check the DNS records configured by the installation operator.

Projects accept a direct CNAME and an ownership TXT record. The operator
separately binds the hostname, configures TLS and activates the project.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

# Short: an admin is watching, and a stuck resolver should report "could not
# check" quickly rather than hold the request open.
_DNS_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class RecordCheck:
    """One DNS record the customer was asked to publish."""

    record_type: str
    name: str
    expected: str
    found: tuple[str, ...]
    ok: bool
    detail: Optional[str] = None


@dataclass(frozen=True, slots=True)
class DomainCheck:
    domain: str
    is_apex: bool
    records: tuple[RecordCheck, ...]
    # Which mechanism actually satisfied the check, once one did. Worth
    # reporting: an admin who published an A record and is reading CNAME
    # instructions needs to see that what they did was accepted.
    matched_via: Optional[str] = None

    @property
    def ok(self) -> bool:
        return bool(self.records) and all(record.ok for record in self.records)


def looks_like_apex(domain: str) -> bool:
    """A HINT for which records to suggest — never a gate on what we accept.

    Label counting cannot answer this: "acme.co.uk" has three labels and is an
    apex, and there is no way to know that without a public-suffix list. Guessing
    wrong is not cosmetic — it would ask a .co.uk or .com.tr customer for a CNAME
    at their apex, which DNS forbids, leaving them with no way to pass a check we
    told them to pass.

    So verification does NOT branch on this. It accepts either mechanism and
    looks for the token at either location, and this function only decides which
    pair to SUGGEST first.
    """
    return len([label for label in domain.strip(".").split(".") if label]) <= 2


def ownership_record_name(domain: str) -> str:
    """The ownership TXT name we SUGGEST, relative to the zone.

    `asuid` at an apex, `asuid.<first-label>` for a subdomain. Only a
    suggestion — check_domain accepts the token at either location, because we
    cannot reliably tell which one the customer's zone actually is.
    """
    return "asuid" if looks_like_apex(domain) else f"asuid.{domain.split('.')[0]}"


async def _resolve(name: str, record_type: str) -> tuple[str, ...]:
    """Answers for one record, or an empty tuple. Never raises for absence.

    NXDOMAIN and NoAnswer are ordinary results here — the customer simply has
    not published it yet — so they must not read as errors. A genuine resolver
    failure is logged and also returns empty, because from the admin's side
    "cannot see it" and "not there" lead to the same next action: wait and press
    Verify again.
    """
    import dns.asyncresolver
    import dns.resolver

    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = _DNS_TIMEOUT_SECONDS
    resolver.timeout = _DNS_TIMEOUT_SECONDS
    try:
        answer = await resolver.resolve(name, record_type)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return ()
    except Exception as exc:  # noqa: BLE001 - resolver failures are not our bug
        logger.info("Project DNS %s lookup failed (%s)", record_type, type(exc).__name__)
        return ()
    return tuple(str(item).strip().rstrip(".").lower() for item in answer)


async def check_domain(
    domain: str, *, cname_target: str, verification_id: str
) -> DomainCheck:
    """Require a matching record pair. Apex detection only informs the hints."""
    domain = domain.strip().rstrip(".").lower()
    target = cname_target.strip().rstrip(".").lower()
    labels = domain.split(".")
    apex_hint = looks_like_apex(domain)

    # --- ownership -------------------------------------------------------
    # ONE name, always: `asuid.<domain>`. The apex/subdomain distinction is about
    # how the record is TYPED at a registrar — relative `asuid` at an apex,
    # `asuid.<label>` inside the parent zone — and both resolve to the same
    # FQDN. An earlier version queried "both locations" and was querying the same
    # name twice; mutation testing found it by deleting one and changing nothing.
    txt_found = tuple(v.strip('"') for v in await _resolve(f"asuid.{domain}", "TXT"))
    token = verification_id.lower()
    txt_ok = token in {v.lower() for v in txt_found}
    txt = RecordCheck(
        record_type="TXT",
        # The RELATIVE name, which is what a registrar's form asks for.
        name=ownership_record_name(domain),
        expected=verification_id,
        found=txt_found,
        ok=txt_ok,
        detail=(
            None
            if txt_ok
            else "No ownership TXT record found yet."
            if not txt_found
            else "The TXT record does not match the configured verification value."
        ),
    )

    # --- address ---------------------------------------------------------
    # A or flattened ALIAS records do not prove the configured CNAME.
    cname_found = await _resolve(domain, "CNAME")
    cname_ok = target in cname_found

    if cname_ok:
        address = RecordCheck(
            record_type="CNAME", name=labels[0], expected=target,
            found=cname_found, ok=True,
        )
        matched = "CNAME"
    else:
        # Diagnose what they DID publish. "Add a CNAME" is useless to someone who
        # believes they already did, and the two ways to end up here — an apex,
        # or a proxy that hides the CNAME behind its own A records — are both
        # invisible from the customer's side of the DNS panel.
        a_theirs = await _resolve(domain, "A")
        a_ours = await _resolve(target, "A") if a_theirs else ()
        # An unresolvable ingress cannot make this true vacuously: if `a_ours` is
        # empty the intersection is empty too.
        points_at_us = bool(set(a_theirs) & set(a_ours))

        publish_at = labels[0]

        if a_theirs and points_at_us:
            if apex_hint:
                publish_at = "api"
                detail = (
                    "This check requires a direct CNAME. Use a subdomain such as "
                    "api." + domain + " and point it at the configured target."
                )
            else:
                detail = (
                    "This name uses an A record. This check requires a direct "
                    "CNAME to the configured target."
                )
        elif a_theirs:
            detail = (
                "This name returns A records. A DNS proxy such as Cloudflare "
                "can hide the direct CNAME required for verification."
            )
        elif cname_found:
            detail = (
                "This CNAME points somewhere else. Point it directly at the configured target."
            )
        else:
            detail = "No CNAME record found at this name yet."

        address = RecordCheck(
            record_type="CNAME",
            name=publish_at,
            expected=target,
            found=cname_found or a_theirs,
            ok=False,
            detail=detail,
        )
        matched = None

    return DomainCheck(
        domain=domain,
        is_apex=apex_hint,
        records=(address, txt),
        matched_via=matched if (matched and txt_ok) else None,
    )
