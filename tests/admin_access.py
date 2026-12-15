"""Exercise private installation access on an empty, offline Docker test volume."""
import asyncio
from pathlib import Path
import secrets
import sys
from uuid import UUID

import httpx

ORIGIN = "http://localhost:8080"


def client():
    return httpx.Client(base_url=ORIGIN + "/backend", headers={"Origin": ORIGIN}, trust_env=False, timeout=30)


def call(c, method, path, status=200, **kwargs):
    r = c.request(method, path, **kwargs)
    assert r.status_code == status, (method, path.split("/")[1], status, r.status_code)
    return r.json() if r.content else {}


def identify(c):
    c.headers["Authorization"] = "Bearer " + call(c, "POST", "/local/token")["token"]
    return call(c, "GET", "/auth/bootstrap")


def check():
    sys.path.insert(0, "/opt/modulex/deploy")
    from admin import provision
    data = Path("/data")
    owner = dict(email="owner@example.org", password=secrets.token_urlsafe(32))
    user = dict(email="team@example.org", password=secrets.token_urlsafe(32))
    a, b, outside = client(), client(), client()
    assert call(a, "GET", "/local/status")["needsSetup"]
    marker = (data / "private/SETUP_TOKEN").read_text().strip()
    call(a, "POST", "/local/register", 403, json={**owner, "code": marker})
    assert asyncio.run(provision(data, **owner)) == "created"
    assert asyncio.run(provision(data, **user)) == "existing"
    call(a, "POST", "/local/login", json=owner)
    bootstrap = identify(a)
    assert bootstrap["user"]["role"] == "INSTANCE_ADMIN"
    first = bootstrap["organizations"][0]["id"]
    second = call(a, "POST", "/organizations", json={"name": "Second team"})["organization"]["id"]
    call(outside, "GET", "/local/users", 401)
    admin_key = call(a, "POST", "/api-keys", 201, json={"name": "Automation"})["key"]
    automation = client()
    automation.headers["Authorization"] = "Bearer " + admin_key
    call(automation, "GET", "/local/users", 403)
    call(automation, "POST", "/organizations", 403, json={"name": "Programmatic workspace"})
    spaces = [first, second]
    invite = {"email": user["email"], "workspaces": spaces}
    previous = call(a, "POST", "/local/invitations", json=invite)
    pending = call(a, "GET", "/local/users")["pending"]
    call(a, "DELETE", "/local/invitations/" + pending[0]["id"])
    call(b, "POST", "/local/register", 403, json={**user, "code": previous["token"]})
    token = call(a, "POST", "/local/invitations", json=invite)["token"]
    assert token not in str(call(a, "GET", "/local/users"))
    request = {**user, "code": token}
    call(b, "POST", "/local/register", 403, json={**request, "email": "else@example.org"})
    call(b, "POST", "/local/register", json=request)
    call(outside, "POST", "/local/register", 403, json=request)
    joined = identify(b)
    assert {x["id"] for x in joined["organizations"]} == set(spaces)
    print("Host-only admin, cancellation and single-use two-workspace invitation passed", flush=True)
    uid = joined["user"]["id"]
    change = "/local/users/" + uid
    b.headers["X-Organization-ID"] = first
    call(b, "GET", "/local/users", 403)
    call(b, "POST", "/organizations", 403, json={"name": "Another team"})
    call(b, "POST", "/organizations/invite", 403, json={"invited_email": "third@example.org"})
    call(b, "POST", "/local/invitations", 403, json=invite)
    call(b, "PUT", change, 403, json={"active": True, "workspaces": []})
    call(a, "PUT", "/local/users/" + bootstrap["user"]["id"], 403, json={"active": False, "workspaces": []})
    call(b, "GET", "/organizations/llms")
    key = call(b, "POST", "/api-keys", 201, json={"name": "Scoped", "organization_id": first})["key"]
    scoped = client()
    scoped.headers.update({"Authorization": "Bearer " + key, "X-Organization-ID": first})
    call(scoped, "GET", "/organizations/llms")
    call(a, "PUT", change, json={"active": True, "workspaces": [second]})
    call(scoped, "GET", "/auth/me", 401)
    call(b, "GET", "/organizations/llms", 403)
    b.headers["X-Organization-ID"] = second
    call(b, "GET", "/organizations/llms")
    assert [x["id"] for x in call(b, "GET", "/auth/bootstrap")["organizations"]] == [second]
    call(a, "PUT", change, json={"active": True, "workspaces": []})
    call(b, "GET", "/auth/me", 401)
    call(outside, "POST", "/local/login", 401, json=user)
    assert len(call(a, "GET", "/local/users")["workspaces"]) == 2
    print("Admin-only controls, live reassignment and last-workspace removal passed", flush=True)
    call(a, "PUT", change, json={"active": True, "workspaces": [first]})
    call(outside, "POST", "/local/login", json=user)
    assert [x["id"] for x in identify(outside)["organizations"]] == [first]
    key = call(outside, "POST", "/api-keys", 201, json={"name": "Access test"})["key"]
    key_client = client()
    key_client.headers["Authorization"] = "Bearer " + key
    call(key_client, "GET", "/auth/me")
    call(a, "PUT", change, json={"active": False, "workspaces": [first]})
    call(outside, "POST", "/local/token", 401)
    call(key_client, "GET", "/auth/me", 401)
    call(a, "PUT", change, json={"active": True, "workspaces": [first]})
    call(key_client, "GET", "/auth/me", 401)
    call(outside, "GET", "/auth/me", 401)
    print("Disabling and re-enabling preserves revocation of cookies and API keys", flush=True)

    # Reproduce old installations in this disposable fixture. No current session
    # or API key may bypass a pending choice between multiple existing owners.
    from operator_db import connect
    from argon2.exceptions import VerifyMismatchError

    async def legacy(multiple):
        db = await connect(data)
        try:
            async with db.transaction():
                await db.execute("UPDATE users SET role='USER' WHERE role='INSTANCE_ADMIN'")
                await db.execute("UPDATE organization_members SET role=$2 WHERE user_id=$1",
                                 UUID(uid), "owner" if multiple else "admin")
        finally:
            await db.close()

    member = client()
    call(member, "POST", "/local/login", json=user)
    identify(member)
    key = call(member, "POST", "/api-keys", 201, json={"name": "Upgrade test"})["key"]
    key_client.headers["Authorization"] = "Bearer " + key
    call(key_client, "GET", "/auth/me")
    pending = call(a, "POST", "/local/invitations", json={**invite, "email": "pending@example.org"})
    asyncio.run(legacy(True))
    assert asyncio.run(provision(data, **user, startup=True)) == "pending"
    call(member, "GET", "/auth/me", 401)
    call(key_client, "GET", "/auth/me", 401)
    call(outside, "POST", "/local/login", 401, json=owner)
    try:
        asyncio.run(provision(data, owner["email"], user["password"]))
    except VerifyMismatchError:
        pass
    else:
        raise AssertionError("Owner credentials must match")
    assert asyncio.run(provision(data, **owner)) == "upgraded"
    call(a, "GET", "/local/users", 401)
    call(member, "GET", "/local/users", 403)
    call(outside, "POST", "/local/register", 403, json={
        **user, "email": "pending@example.org", "code": pending["token"]
    })
    asyncio.run(legacy(False))
    assert asyncio.run(provision(data, **user, startup=True)) == "upgraded"
    call(a, "POST", "/local/login", json=owner)
    assert identify(a)["user"]["role"] == "INSTANCE_ADMIN"
    assert len(call(a, "GET", "/local/users")["workspaces"]) == 2
    print("Legacy single-owner migration and multi-owner selection passed", flush=True)


if __name__ == "__main__":
    check()
