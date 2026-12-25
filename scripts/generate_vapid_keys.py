"""Generate ONE stable Web Push key pair. Never commit the private key."""
from base64 import urlsafe_b64encode
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

def encode(raw):
    return urlsafe_b64encode(raw).decode("ascii").rstrip("=")

if __name__ == "__main__":
    key = ec.generate_private_key(ec.SECP256R1())
    print("FUTSCORES_VAPID_PUBLIC_KEY=" + encode(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)))
    print("FUTSCORES_VAPID_PRIVATE_KEY=" + encode(key.private_numbers().private_value.to_bytes(32, "big")))
    print("Guarde a chave privada em segredo e reutilize este par em todos os deploys.")
