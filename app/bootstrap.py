"""First-start secrets: API-key encryption key, self-signed TLS, admin login.

Everything is created automatically inside the data volume so a new user
never edits a configuration file. Older installs that mounted a separate
secrets directory keep working: files found there are used first.
"""

import base64
import datetime
import hashlib
import hmac
import ipaddress
import os
import secrets
import socket
from pathlib import Path


def secret_dir(data: Path) -> Path:
    path = data / "secrets"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def find(name: str, data: Path, legacy: Path | None) -> Path:
    """Return the legacy file if it exists, otherwise the data-volume path."""
    if legacy and (legacy / name).is_file():
        return legacy / name
    return secret_dir(data) / name


def write_private(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(content)


def encryption_key(data: Path, legacy: Path | None = None) -> bytes:
    path = find("encryption.key", data, legacy)
    if not path.is_file():
        if (data / "hunter.sqlite").exists() and _has_credential(data):
            raise RuntimeError(
                "secrets/encryption.key is missing but the database holds an "
                "encrypted Wavelog key. Restore the key from a backup, or run "
                "'python -m app.reset --wavelog-key' and re-enter the key in "
                "the setup wizard."
            )
        write_private(path, base64.urlsafe_b64encode(secrets.token_bytes(32)) + b"\n")
    return path.read_bytes().strip()


def _has_credential(data: Path) -> bool:
    import sqlite3

    try:
        db = sqlite3.connect(data / "hunter.sqlite")
        row = db.execute("SELECT 1 FROM state WHERE name='credential'").fetchone()
        db.close()
        return bool(row)
    except sqlite3.Error:
        return False


def legacy_password(data: Path, legacy: Path | None = None) -> str:
    """Password file written by the original installer, if present."""
    path = find("admin.password", data, legacy)
    return path.read_text().strip() if path.is_file() else ""


def hash_password(password: str) -> dict:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return dict(
        scheme="scrypt",
        salt=base64.b64encode(salt).decode(),
        hash=base64.b64encode(digest).decode(),
    )


def verify_password(password: str, record: dict) -> bool:
    if not record or record.get("scheme") != "scrypt":
        return False
    salt = base64.b64decode(record["salt"])
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(digest, base64.b64decode(record["hash"]))


def tls_files(data: Path, legacy: Path | None = None) -> tuple[Path, Path]:
    """Return (key, cert), generating a self-signed pair on first start."""
    key_path = find("tls.key", data, legacy)
    crt_path = find("tls.crt", data, legacy)
    if key_path.is_file() and crt_path.is_file():
        return key_path, crt_path
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    host = socket.gethostname()
    names = [
        x509.DNSName("localhost"),
        x509.DNSName(host),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    extra = os.environ.get("DXH_TLS_NAMES", "")
    for item in filter(None, (i.strip() for i in extra.split(","))):
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(item)))
        except ValueError:
            names.append(x509.DNSName(item))
    now = datetime.datetime.now(datetime.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DX Hunter")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .sign(key, hashes.SHA256())
    )
    folder = secret_dir(data)
    key_path, crt_path = folder / "tls.key", folder / "tls.crt"
    for p in (key_path, crt_path):
        p.unlink(missing_ok=True)
    write_private(
        key_path,
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    write_private(crt_path, cert.public_bytes(serialization.Encoding.PEM))
    return key_path, crt_path


def fingerprint(crt: Path) -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    cert = x509.load_pem_x509_certificate(crt.read_bytes())
    return ":".join(f"{b:02X}" for b in cert.fingerprint(hashes.SHA256()))
