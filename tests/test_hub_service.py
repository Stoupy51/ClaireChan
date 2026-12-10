""" The hub the PC app serves, as a real process answering over TLS on this machine. """
# Imports
import ipaddress
import socket
import ssl
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from PySide6.QtWidgets import QApplication
from waiting import eventually

from clairechan.app import hub_service
from clairechan.hub_protocol.settings import HubSettings

# Constants
APP: str = """
import sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from clairechan.app.hub_service import HubService
app = QCoreApplication([])
HubService(app, Path(sys.argv[1]))
input()
"""
""" Stands in for the app, serving the hub until it is killed. """


# Functions
@pytest.fixture
def url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
	""" Where a hub served from a data folder in `tmp_path` answers. """
	with socket.socket() as free:
		free.bind(("127.0.0.1", 0))
		url = f"https://127.0.0.1:{free.getsockname()[1]}"
	folder = tmp_path / "ClaireChan"
	folder.mkdir()
	(folder / "hub.toml").write_text(HubSettings(url, ("127.0.0.1",), ("127.0.0.0/8",), tmp_path).text(), encoding="utf-8")
	monkeypatch.setenv("APPDATA", str(tmp_path))
	monkeypatch.setattr(hub_service, "LOG_FILE", folder / "hub.log")
	return url


def test_the_hub_starts_once_it_has_a_certificate_and_again_once_it_stopped(app: QApplication, tmp_path: Path, url: str) -> None:
	hub = hub_service.HubService(app, tmp_path)
	assert hub.process is None

	write_certificate(tmp_path)
	hub.keep_running()
	assert hub.process
	wait_until(url, tmp_path, answering=True)

	hub.process.kill()
	hub.process.wait()
	hub.keep_running()
	wait_until(url, tmp_path, answering=True)
	hub.process.kill()
	hub.process.wait()


def test_the_hub_ends_once_the_app_has_however_it_ended(tmp_path: Path, url: str) -> None:
	write_certificate(tmp_path)
	with subprocess.Popen([sys.executable, "-c", APP, str(tmp_path)], stdin=subprocess.PIPE) as stand_in:
		wait_until(url, tmp_path, answering=True)
		stand_in.kill()
	wait_until(url, tmp_path, answering=False)


def wait_until(url: str, folder: Path, *, answering: bool) -> None:
	context = ssl.create_default_context(cafile=folder / "fullchain.pem")
	context.verify_flags &= ~ssl.VERIFY_X509_STRICT
	log = folder / "ClaireChan" / "hub.log"
	what = f"the hub to {'answer' if answering else 'stop'} (its log is {log})"
	eventually(lambda: answers(url, context) == answering, what, timeout=40)


def answers(url: str, context: ssl.SSLContext) -> bool:
	try:
		return httpx.get(url, verify=context, timeout=2).status_code == 200
	except httpx.TransportError:
		return False


def write_certificate(folder: Path) -> None:
	""" A certificate for 127.0.0.1 signed by its own key. """
	key = ec.generate_private_key(ec.SECP256R1())
	name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
	now = datetime.now(UTC)
	certificate = (
		x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
		.serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=1))
		.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
		.sign(key, hashes.SHA256())
	)
	(folder / "fullchain.pem").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
	(folder / "privkey.pem").write_bytes(key.private_bytes(
		serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
	))

