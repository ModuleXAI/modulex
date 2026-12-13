"""DNS pre-flight for a project's custom domain.

Binding a customer hostname has two halves that fail for completely different
reasons, and collapsing them is what makes custom domains a support burden:

* **Their DNS** — records the customer publishes at their own registrar. Wrong
  far more often than anything else, slow to propagate, and entirely outside our
  control. Diagnosable, though, and that is what this module does.
* **Our binding** — attaching the hostname to the ingress and issuing its
  certificate. Ours, asynchronous, and pointless to attempt while the records
  are still wrong.

So a check that fails here is NOT a failure state. An admin will press Verify
repeatedly while waiting for propagation, and every press must be able to say
what is missing rather than moving the project to `failed` — `failed` is
reserved for a binding we attempted and could not complete.

Apex domains cannot be served. DNS forbids a CNAME at a zone apex, so an apex
reaches us through an A record (or a provider's ALIAS, which resolves to one) —
and for such a name Azure will only validate a certificate over HTTP or TXT,
neither of which we can complete. That is a hard limit of the platform, not a
gap in this module, so the job here is to SAY so precisely rather than to accept
the records and let the certificate hang.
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
        logger.info("DNS lookup failed for %s %s: %s", record_type, name, type(exc).__name__)
        return ()
    return tuple(str(item).strip().rstrip(".").lower() for item in answer)


async def check_domain(
    domain: str, *, cname_target: str, verification_id: str
) -> DomainCheck:
    """Resolve what the customer actually published and judge it on its merits.

    A direct CNAME to us is the only thing that can pass — see the address
    section below for why an A record cannot be made to work without either
    downgrading TLS for unrelated hostnames or inventing an undocumented second
    round of DNS.

    Note what this does NOT do: it never decides an apex from the shape of the
    name. Label counting cannot — "acme.co.uk" is an apex with three labels —
    and a wrong guess would refuse a perfectly good subdomain. The judgement is
    made on what the customer's DNS actually ANSWERS, which is knowable; the
    apex hint only chooses the wording of the failure.
    """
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
            else "A TXT record exists but does not carry this project's verification id."
        ),
    )

    # --- address ---------------------------------------------------------
    # ONLY a direct CNAME can pass, and that is a statement about what Azure can
    # actually issue rather than a preference of ours. For a name answering with
    # A records it offers two validation methods and both are dead ends here:
    #
    # * HTTP — the validator must reach the name over plain HTTP. Our ingress
    #   redirects to HTTPS, and at that moment no certificate exists for the
    #   name, so the redirect target resets the connection. Allowing insecure
    #   traffic to fix that would downgrade TLS for every OTHER hostname on the
    #   same ingress, production included, for the length of the wait.
    # * TXT — needs a token that only exists AFTER the certificate is requested,
    #   so it cannot be part of the records we hand the customer up front, and
    #   Azure documents neither the record name nor the flow.
    #
    # An A record is therefore reported as a FAILURE. Accepting it was strictly
    # worse than refusing it: verification answered "ok", and the certificate
    # then sat Pending forever with `error: null` — no signal anywhere, and the
    # customer had been told they were finished.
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

        # The name to PUBLISH, which is only the same as the name we looked up
        # while a fix at that name is possible. It is not, for an apex — so the
        # row names the subdomain the message tells them to create instead.
        # Leaving `labels[0]` there invited a CNAME at `articleng` INSIDE
        # articleng.com, which is a plausible reading and a new broken record.
        publish_at = labels[0]

        if a_theirs and points_at_us:
            if apex_hint:
                publish_at = "api"
                detail = (
                    "This name reaches us, but through an A record, and a "
                    "certificate can only be issued for a name that is a CNAME to "
                    "us — which DNS forbids at a domain's root. Use a subdomain "
                    "instead: point api." + domain + " at the target above."
                )
            else:
                detail = (
                    "This name reaches us, but through an A record. A certificate "
                    "can only be issued for a name that is a CNAME to us, so "
                    "replace the A record with the CNAME above."
                )
        elif a_theirs:
            detail = (
                "This name answers with A records that are not this environment's "
                "ingress. If your DNS provider is proxying it — Cloudflare's orange "
                "cloud, for example — turn that off: the CNAME has to be visible to "
                "the certificate authority."
            )
        elif cname_found:
            detail = (
                "This name is a CNAME to somewhere else. It must point straight at "
                "the target above; an intermediate host blocks certificate issuance."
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
