#!/usr/bin/env python3
# SPDX-License-Identifier: EPL-2.0 OR Apache-2.0
"""Makes the keys and certificates that the tests use, with openssl: pki.py DIRECTORY"""
import os
import pathlib
import subprocess
import sys

KINDS = {
    "rsa": ["-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
    "p256": ["-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256"],
    "p384": ["-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-384"],
    "ed25519": ["-algorithm", "ED25519"],
}


def run(*args, **kw):
    subprocess.run(["openssl", *args], check=True, capture_output=True, **kw)


def key(path, kind):
    run("genpkey", *KINDS[kind], "-out", path)


def ca(d, name, signer=None):
    key(f"{d}/{name}.key", "p256")
    ext = "basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n"
    signed(d, name, signer, ext)


def signed(d, name, signer, ext, days=3650):
    with open(f"{d}/{name}.ext", "w") as f:
        f.write(ext)
    run("req", "-new", "-key", f"{d}/{name}.key", "-subj", f"/CN={name}", "-out", f"{d}/{name}.csr")
    by = ["-CA", f"{d}/{signer}.pem", "-CAkey", f"{d}/{signer}.key"] if signer else ["-signkey", f"{d}/{name}.key"]
    run("x509", "-req", "-in", f"{d}/{name}.csr", *by, "-set_serial", str(abs(hash(name)) % 10**9 + 1), "-days", str(days),
        "-extfile", f"{d}/{name}.ext", "-out", f"{d}/{name}.pem")


def leaf(d, name, kind, signer="ca", san="DNS:localhost,IP:127.0.0.1", use="serverAuth,clientAuth", days=3650):
    key(f"{d}/{name}.key", kind)
    names = f"subjectAltName={san}\n" if san else ""
    signed(d, name, signer, f"basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage={use}\n{names}", days)


def rsa_pair(d, name):
    """Keys for Zenoh's `pubkey` authentication, in PKCS #1."""
    key(f"{d}/{name}.pk8", "rsa")
    run("rsa", "-in", f"{d}/{name}.pk8", "-traditional", "-out", f"{d}/{name}.key")
    run("rsa", "-in", f"{d}/{name}.pk8", "-RSAPublicKey_out", "-out", f"{d}/{name}.pub")


def make(d):
    os.makedirs(d, exist_ok=True)
    ca(d, "ca")
    ca(d, "other-ca")
    ca(d, "middle", "ca")
    for kind in KINDS:
        leaf(d, f"server-{kind}", kind)
    leaf(d, "elsewhere", "p256", san="DNS:elsewhere.example")
    leaf(d, "below", "p256", signer="middle")
    chain = pathlib.Path(d, "below.pem").read_text() + pathlib.Path(d, "middle.pem").read_text()
    pathlib.Path(d, "below-chain.pem").write_text(chain)
    leaf(d, "client", "p256", san=None, use="clientAuth")
    leaf(d, "client-rsa", "rsa", san=None, use="clientAuth")
    leaf(d, "only-server", "p256", use="serverAuth")
    leaf(d, "stranger", "p256", signer="other-ca")
    # the older forms of the same keys
    run("ec", "-in", f"{d}/server-p256.key", "-out", f"{d}/server-p256.sec1")
    run("rsa", "-in", f"{d}/server-rsa.key", "-traditional", "-out", f"{d}/server-rsa.pkcs1")
    for name in ("alice", "bob", "mallory"):
        rsa_pair(d, name)


if __name__ == "__main__":
    make(sys.argv[1])
