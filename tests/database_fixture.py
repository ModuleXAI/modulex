"""A disposable TLS PostgreSQL server. Run inside the isolated test network as postgres."""
import datetime as dt
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import json
import psycopg
from psycopg import sql


WORK = Path("/tmp/installation-pg")
PG = WORK / "db"
CERTS = Path("/tmp/fixture")
HOST = "test-database"


def make_cert(name, public, private, issuer=None):
    label = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(label)
               .issuer_name(issuer.subject if issuer else label)
               .public_key(public).serial_number(x509.random_serial_number())
               .not_valid_before(now - dt.timedelta(minutes=5))
               .not_valid_after(now + dt.timedelta(days=1))
               .add_extension(x509.BasicConstraints(ca=issuer is None, path_length=None), True))
    if issuer:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False)
    return builder.sign(private, hashes.SHA256())


def main():
    sys.path.insert(0, "/opt/modulex/deploy")
    from postgres_config import generate

    os.umask(0o077)
    WORK.mkdir()
    CERTS.mkdir()
    os.chdir(WORK)
    root = ec.generate_private_key(ec.SECP256R1())
    ca = make_cert("Installation test CA", root.public_key(), root)
    key = ec.generate_private_key(ec.SECP256R1())
    server = make_cert(HOST, key.public_key(), root, ca)
    (CERTS / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    Path("server.crt").write_bytes(server.public_bytes(serialization.Encoding.PEM))
    Path("server.key").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    password = secrets.token_urlsafe(48) + "@/+#?"
    subprocess.run(["initdb", "-D", str(PG), "--auth-local=peer", "--auth-host=scram-sha-256",
                    "--encoding=UTF8", "--locale=C.UTF-8"], check=True, capture_output=True)
    (PG / "pg_hba.conf").write_text(
        "local all all peer\nhostssl modulex modulex 0.0.0.0/0 scram-sha-256\n"
    )
    with (PG / "postgresql.conf").open("a") as conf:
        conf.write(f"""
unix_socket_directories = '{WORK}'
listen_addresses = '*'
max_connections = 160
ssl = on
ssl_cert_file = '{WORK}/server.crt'
ssl_key_file = '{WORK}/server.key'
log_statement = 'none'
log_min_error_statement = 'panic'
""")
    subprocess.run(["pg_ctl", "-w", "start", "-D", str(PG), "-l", "/dev/null"],
                   check=True, capture_output=True)
    with psycopg.connect(host=str(WORK), dbname="postgres", autocommit=True) as db:
        db.execute(sql.SQL("CREATE ROLE modulex LOGIN PASSWORD {}").format(sql.Literal(password)))
        db.execute("CREATE DATABASE modulex OWNER modulex")
    with psycopg.connect(host=str(WORK), dbname="modulex", autocommit=True) as db:
        db.execute("CREATE EXTENSION vector")
        db.execute("CREATE EXTENSION pg_trgm")
    for name in ("settings", "unrelated"):
        config = generate(HOST, 5432, "modulex", password, "modulex")
        (CERTS / f"{name}.json").write_text(json.dumps(config))
    Path("/tmp/db-ready").touch()
    signal.pause()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Fixture setup failed", type(exc).__name__, file=sys.stderr)
        raise SystemExit(1) from None
