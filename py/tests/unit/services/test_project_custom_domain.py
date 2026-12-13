"""DNS pre-flight for a project's custom domain.

Binding a customer hostname fails for two unrelated reasons, and collapsing them
is what makes custom domains a support burden:

* their records, published at their own registrar — wrong far more often than
  anything else, slow to propagate, entirely outside our control;
* our binding — attaching the hostname and issuing a certificate, which is ours,
  asynchronous, and pointless to attempt while the records are still wrong.

So a failed check is NOT a failure state. An admin presses Verify repeatedly
while propagation happens, and each press has to say what is missing rather than
moving the project to `failed` — which is reserved for a binding we attempted
and could not complete.
"""

from __future__ import annotations

import pytest

from app.services.projects.custom_domain import (
    check_domain,
    looks_like_apex,
    ownership_record_name,
)

pytestmark = pytest.mark.unit

TARGET = "origin.example.test"
TOKEN = "example-verification-code".upper()


def test_the_apex_guess_is_only_a_hint():
    """Label counting cannot answer this — "acme.co.uk" is an apex with three
    labels — which is exactly why verification does not branch on it."""
    assert looks_like_apex("acme.com") is True
    assert looks_like_apex("api.acme.com") is False
    # Known-wrong, and harmless BECAUSE it only chooses what to suggest.
    assert looks_like_apex("acme.co.uk") is False


def test_the_ownership_record_sits_where_azure_looks():
    """Bare `asuid` at an apex, `asuid.<label>` for a subdomain — not a variation
    of the same thing, a different name."""
    assert ownership_record_name("acme.com") == "asuid"
    assert ownership_record_name("api.acme.com") == "asuid.api"


def _fake_dns(answers: dict):
    """Patch the resolver with a fixed zone. Keys are (name, type)."""
    async def _resolve(name, record_type):
        return tuple(answers.get((name, record_type), ()))
    return _resolve


async def _check(monkeypatch, domain, answers):
    monkeypatch.setattr(
        "app.services.projects.custom_domain._resolve", _fake_dns(answers)
    )
    return await check_domain(domain, cname_target=TARGET, verification_id=TOKEN)


async def test_a_correct_subdomain_passes(monkeypatch):
    result = await _check(monkeypatch, "api.acme.com", {
        ("api.acme.com", "CNAME"): (TARGET,),
        ("asuid.api.acme.com", "TXT"): (TOKEN,),
    })
    assert result.ok
    assert not result.is_apex


async def test_an_apex_reaching_us_is_still_refused_and_says_why(monkeypatch):
    """The expensive one to get wrong.

    Everything about this zone is correct: the apex resolves to our ingress and
    the ownership token is published. It still cannot pass, because Azure will
    not issue a certificate for a name that answers with A records without
    either HTTP validation (which needs the ingress to stop redirecting to
    HTTPS) or a TXT token that does not exist until after the request.

    Returning `ok` here was the actual defect: the admin was told they were
    finished, and the certificate then sat Pending indefinitely with no error on
    it. A refusal that names the fix is worth more than a pass that strands them.
    """
    result = await _check(monkeypatch, "acme.com", {
        (TARGET, "A"): ("20.1.2.3",),
        ("acme.com", "A"): ("20.1.2.3",),
        ("asuid.acme.com", "TXT"): (TOKEN,),
    })
    assert not result.ok
    assert result.matched_via is None

    address = next(r for r in result.records if r.record_type == "CNAME")
    # Names the constraint AND the way out, because "not supported" alone leaves
    # an admin who did everything right with nowhere to go.
    assert "CNAME" in (address.detail or "")
    assert "api.acme.com" in (address.detail or ""), (
        "an apex refusal must suggest a concrete subdomain to use instead"
    )
    # The row names where to PUBLISH, and at an apex that is not where we looked.
    # `acme` here would read as "create a CNAME called acme" — inside acme.com.
    assert address.name == "api", (
        "an apex refusal must not name a record the customer cannot usefully create"
    )
    # The ownership half was genuinely satisfied and must not be blamed.
    txt = next(r for r in result.records if r.record_type == "TXT")
    assert txt.ok
    assert result.is_apex
    # The address row is reported as the CNAME we NEED, not as the A record they
    # have — `found` already carries what they published. Describing the record
    # by what is missing keeps the instruction and the diagnosis in one row.
    assert [r.record_type for r in result.records] == ["CNAME", "TXT"]
    assert next(r for r in result.records if r.record_type == "CNAME").found == (
        "20.1.2.3",
    )


async def test_a_missing_record_says_which_one(monkeypatch):
    """The whole point: an admin pressing Verify must learn what to fix."""
    result = await _check(monkeypatch, "api.acme.com", {
        ("api.acme.com", "CNAME"): (TARGET,),
    })
    assert not result.ok
    txt = next(r for r in result.records if r.record_type == "TXT")
    assert not txt.ok and txt.detail and "TXT" in txt.detail
    cname = next(r for r in result.records if r.record_type == "CNAME")
    assert cname.ok, "the record that IS correct must not be reported as a problem"


async def test_a_cname_pointing_elsewhere_is_reported_as_such(monkeypatch):
    """Distinct from absent: 'not there yet' and 'pointed at the wrong place'
    need different actions from the admin."""
    result = await _check(monkeypatch, "api.acme.com", {
        ("api.acme.com", "CNAME"): ("another-app.example.test",),
        ("asuid.api.acme.com", "TXT"): (TOKEN,),
    })
    cname = next(r for r in result.records if r.record_type == "CNAME")
    assert not cname.ok
    assert "somewhere else" in (cname.detail or "")
    assert cname.found == ("another-app.example.test",)


async def test_the_token_comparison_ignores_case(monkeypatch):
    """Registrars are inconsistent about preserving the case of a hex string,
    and the value is not a secret."""
    result = await _check(monkeypatch, "api.acme.com", {
        ("api.acme.com", "CNAME"): (TARGET,),
        ("asuid.api.acme.com", "TXT"): (TOKEN.lower(),),
    })
    assert result.ok


async def test_a_proxied_name_is_told_to_stop_proxying(monkeypatch):
    """The most likely field failure, and invisible from the customer's side.

    In Cloudflare's panel this record IS a CNAME to us — but with the proxy on,
    the public answer is Cloudflare's own addresses. The certificate authority
    never sees the CNAME, so issuance cannot happen, and the admin is looking at
    a screen that says they did it correctly.
    """
    result = await _check(monkeypatch, "api.acme.com", {
        ("api.acme.com", "A"): ("104.21.0.1", "172.67.0.1"),
        (TARGET, "A"): ("20.1.2.3",),
        ("asuid.api.acme.com", "TXT"): (TOKEN,),
    })
    assert not result.ok
    address = next(r for r in result.records if r.record_type == "CNAME")
    detail = (address.detail or "").lower()
    assert "prox" in detail, "the one actionable word for this failure is missing"
    # Reported as what was actually seen, not as an empty CNAME lookup.
    assert address.found == ("104.21.0.1", "172.67.0.1")


async def test_a_resolver_failure_reads_as_not_published(monkeypatch):
    """"Cannot see it" and "not there" lead the admin to the same next action."""
    async def _explode(name, record_type):
        raise RuntimeError("resolver down")

    monkeypatch.setattr(
        "app.services.projects.custom_domain._resolve",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not be called")),
    )
    # Exercise the real _resolve's own error handling instead.
    import dns.asyncresolver

    class _Resolver:
        lifetime = 0
        timeout = 0

        async def resolve(self, name, record_type):
            raise RuntimeError("resolver down")

    monkeypatch.setattr(dns.asyncresolver, "Resolver", _Resolver)
    monkeypatch.undo()
    monkeypatch.setattr(dns.asyncresolver, "Resolver", _Resolver)

    result = await check_domain(
        "api.acme.com", cname_target=TARGET, verification_id=TOKEN
    )
    assert not result.ok
    assert all(not record.found for record in result.records)


async def test_the_apex_hint_being_wrong_still_produces_a_usable_message(monkeypatch):
    """The .co.uk / .com.tr case: three labels, so the hint calls it a subdomain
    when it is really an apex.

    The refusal is correct either way — what is being pinned here is that a
    wrong hint degrades the WORDING and nothing else. This name cannot be fixed
    by a CNAME, so the message must not be the only thing standing between the
    admin and a resolution; the address record is reported as failing on its own
    terms.
    """
    result = await _check(monkeypatch, "acme.com.tr", {
        (TARGET, "A"): ("20.1.2.3",),
        ("acme.com.tr", "A"): ("20.1.2.3",),
        ("asuid.acme.com.tr", "TXT"): (TOKEN,),
    })
    assert not result.ok
    address = next(r for r in result.records if r.record_type == "CNAME")
    assert "CNAME" in (address.detail or "")


async def test_a_flattened_ALIAS_no_longer_counts_as_an_address(monkeypatch):
    """Some providers answer a subdomain ALIAS with an A record rather than a
    CNAME. That used to pass, and it was the same trap as the apex: the name
    reaches us, so it LOOKS finished, but no certificate can be issued for it.
    """
    result = await _check(monkeypatch, "api.acme.com", {
        (TARGET, "A"): ("20.1.2.3",),
        ("api.acme.com", "A"): ("20.1.2.3",),
        ("asuid.api.acme.com", "TXT"): (TOKEN,),
    })
    assert not result.ok
    assert result.matched_via is None
    address = next(r for r in result.records if r.record_type == "CNAME")
    assert "A record" in (address.detail or "")


async def test_matched_via_is_none_until_BOTH_halves_pass(monkeypatch):
    """Address alone is not verification — ownership is the other half."""
    result = await _check(monkeypatch, "api.acme.com", {
        ("api.acme.com", "CNAME"): (TARGET,),
    })
    assert result.matched_via is None


# ---------------------------------------------------- what may be stored at all


@pytest.mark.parametrize(
    "hostname",
    ["api.acme.com", "acme.com", "a.b.c.acme.co.uk", "1.acme.com",
     "xn--80ak6aa92e.com", "my-app.acme.com"],
)
def test_real_hostnames_are_accepted(hostname):
    from app.services.projects.service import _HOSTNAME_PATTERN

    assert _HOSTNAME_PATTERN.match(hostname), hostname


@pytest.mark.parametrize(
    "hostile",
    [
        "acme'.com",          # SQL quote — reaches an UPDATE in the binding workflow
        "acme|com",           # the workflow reads a |-delimited queue
        "acme$(id).com",      # command substitution
        "acme`id`.com",
        "acme;rm -rf /.com",
        "acme com",
        "https://acme.com",   # scheme
        "acme.com/path",      # path
        "acme",               # single label
        "-acme.com",          # leading hyphen
        "acme-.com",          # trailing hyphen
        "",
    ],
)
def test_hostile_values_are_refused(hostile):
    """An allowlist, not a denylist.

    The old check rejected only "/" and " ", which was adequate for as long as
    nothing consumed the value in a shell. Then the binding workflow started
    passing it to the Azure CLI and splitting a |-delimited queue on it. A
    boundary that was adequate for its original consumer is not adequate for its
    next one, and nothing tells you when the next one arrives.
    """
    from app.services.projects.service import _HOSTNAME_PATTERN

    assert not _HOSTNAME_PATTERN.match(hostile), hostile


def test_the_write_path_uses_the_allowlist():
    """Source-level: the alternative needs a database session, and the defect
    being guarded is a validator being loosened rather than an exception."""
    import inspect

    from app.services.projects.service import ProjectService

    source = inspect.getsource(ProjectService.update_project)
    assert "_HOSTNAME_PATTERN.match" in source, (
        "update_project no longer validates the custom domain against the hostname "
        "allowlist; a value with shell or SQL metacharacters could be stored and "
        "would reach the binding workflow"
    )


@pytest.mark.parametrize(
    "domain,zone",
    [
        # Reaches us by A: apex, mis-hinted apex, flattened ALIAS.
        ("acme.com", {("acme.com", "A"): ("20.1.2.3",)}),
        ("acme.com.tr", {("acme.com.tr", "A"): ("20.1.2.3",)}),
        ("api.acme.com", {("api.acme.com", "A"): ("20.1.2.3",)}),
        # Reaches something else, or nothing.
        ("api.acme.com", {("api.acme.com", "A"): ("104.21.0.1",)}),
        ("api.acme.com", {("api.acme.com", "CNAME"): ("cdn.example.net",)}),
        ("api.acme.com", {}),
    ],
)
async def test_nothing_but_a_direct_cname_can_ever_pass(monkeypatch, domain, zone):
    """The contract the binding workflow now leans on.

    That workflow hardcodes `--validation-method CNAME`, and it is only allowed
    to do so because a domain cannot reach `verifying` by any other mechanism.
    It USED to read the method back out of the project's settings, and an apex
    was queued with TXT: Azure accepted it, minted a token nobody ever published,
    and waited — no progress, no error, thirty minutes gone.

    So the property under test is not "A records are refused" but the stronger
    one the caller depends on: `matched_via` is `"CNAME"` or it is nothing.
    """
    answers = dict(zone)
    answers[(TARGET, "A")] = ("20.1.2.3",)
    answers[(f"asuid.{domain}", "TXT")] = (TOKEN,)  # ownership always satisfied

    result = await _check(monkeypatch, domain, answers)

    assert result.matched_via is None
    assert not result.ok
    # And every refusal has to say something; a bare `ok: false` sends the admin
    # back to a DNS panel that already looks right to them.
    address = next(r for r in result.records if r.record_type == "CNAME")
    assert address.detail


async def test_a_direct_cname_is_the_one_thing_that_does(monkeypatch):
    """The positive half of the property above — without it the parametrised
    test would still pass if `check_domain` refused everything."""
    result = await _check(monkeypatch, "api.acme.com", {
        ("api.acme.com", "CNAME"): (TARGET,),
        ("asuid.api.acme.com", "TXT"): (TOKEN,),
    })
    assert result.ok
    assert result.matched_via == "CNAME"
