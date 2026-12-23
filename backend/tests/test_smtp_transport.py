from datetime import UTC, datetime, timedelta
from pathlib import Path
from socketserver import StreamRequestHandler, TCPServer
from ssl import PROTOCOL_TLS_SERVER, SSLContext
from threading import Thread

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from novapryx.workflows.lead_actions import smtp


def test_smtp_over_tls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "certificate.pem", tmp_path / "key.pem"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = SSLContext(PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    received: list[bytes] = []

    class Handler(StreamRequestHandler):
        def handle(self) -> None:
            self.wfile.write(b"220 localhost SMTP fixture\r\n")
            for line in self.rfile:
                upper = line.upper()
                if upper.startswith(b"QUIT"):
                    self.wfile.write(b"221 Closing\r\n")
                    return
                if upper.startswith(b"DATA"):
                    self.wfile.write(b"354 Send body\r\n")
                    for item in self.rfile:
                        if item == b".\r\n":
                            break
                        received.append(item)
                elif upper.startswith(b"RCPT"):
                    received.append(line)
                self.wfile.write(b"250 Accepted\r\n")

    class Server(TCPServer):
        def get_request(self):
            socket, address = super().get_request()
            socket.settimeout(5)
            return context.wrap_socket(socket, server_side=True), address

    with Server(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setenv("SSL_CERT_FILE", str(cert_file))
        monkeypatch.setenv("NOVAPRYX_SMTP_HOST", "localhost")
        monkeypatch.setenv("NOVAPRYX_SMTP_PORT", str(server.server_address[1]))
        monkeypatch.setenv("NOVAPRYX_SMTP_FROM", "sender@example.org")
        monkeypatch.delenv("NOVAPRYX_SMTP_USER", raising=False)
        try:
            result = smtp(
                {
                    "sender": "sender@example.org",
                    "recipient": "lead@example.org",
                    "subject": "Approved note",
                    "body": "Exact approved message.",
                }
            )
        finally:
            server.shutdown()
            thread.join(timeout=5)
    assert result == "applied"
    assert b"rcpt TO:<lead@example.org>\r\n" in received
    assert b"Exact approved message.\r\n" in received
