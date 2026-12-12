"""Real TLS handshake over an anonymous stream pair. No public listener."""
import asyncio
import json
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import unittest

from reflow.server import Gateway, endpoint


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL command needed to generate a test certificate")
class ProtectedRemote(unittest.IsolatedAsyncioTestCase):
    async def test_tls_client_still_needs_authentication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cert, key = root / "cert.pem", root / "server.pem"
            config = root / "test.cnf"
            config.write_text("[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
                              "[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\n"
                              "basicConstraints=critical,CA:TRUE\n")
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", str(key), "-out", str(cert), "-config", str(config),
                            "-days", "1", "-sha256"], check=True, capture_output=True)
            with self.assertRaises(ValueError):
                endpoint("0.0.0.0", 9527)
            tls = endpoint("0.0.0.0", 9527, cert, key)
            client = ssl.create_default_context(cafile=str(cert))
            self.assertGreaterEqual(tls.minimum_version, ssl.TLSVersion.TLSv1_2)
            gateway = Gateway("local", "magnitude", "1"*64, "2"*64, 9999, 1,
                              identity={"model": "local"})
            for header, expected in [
                ("",401), ("Authorization: Bearer wrong\r\n",401),
                ("Authorization: Bearer "+"1"*64+"\r\n",200), ("x-api-key: "+"1"*64+"\r\n",200),
            ]:
                a,b = socket.socketpair()
                a.setblocking(False)
                b.setblocking(False)
                loop = asyncio.get_running_loop()
                server = asyncio.StreamReaderProtocol(asyncio.StreamReader(), gateway.handle)
                task = loop.create_task(loop.connect_accepted_socket(lambda: server, a, ssl=tls))
                reader, writer = await asyncio.open_connection(sock=b, ssl=client, server_hostname="localhost")
                transport, _ = await task
                try:
                    writer.write(("GET /reflow/status HTTP/1.1\r\nHost: localhost\r\n"+header+"\r\n").encode())
                    await writer.drain()
                    response = await asyncio.wait_for(reader.read(), timeout=20)
                    self.assertEqual(int(response.split()[1]), expected)
                    if expected == 200:
                        self.assertEqual(json.loads(response.split(b"\r\n\r\n")[1])["model"], "local")
                    self.assertNotIn(b"1"*64, response)
                    self.assertNotIn(b"2"*64, response)
                finally:
                    writer.close()
                    transport.close()
                    await writer.wait_closed()
