"""Make the Ed25519 key pair that signs pack manifests. Run once, on your own computer.

usage: python pipeline/keygen.py
Prints the private key: paste it into the repo secret ZIA_MAP_SIGNING_KEY, then delete it.
Writes the public key to keys/manifest-public.pem: commit that file; the app ships with it.
"""
from cryptography.hazmat.primitives import serialization as s
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

k = Ed25519PrivateKey.generate()
open("keys/manifest-public.pem", "wb").write(
    k.public_key().public_bytes(s.Encoding.PEM, s.PublicFormat.SubjectPublicKeyInfo))
print(k.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode())
