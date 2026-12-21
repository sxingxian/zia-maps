The app checks every pack manifest against `manifest-public.pem` here.

Make it once with `python pipeline/keygen.py` (see the main README). Commit only the public key.
The private key goes into the repo secret `ZIA_MAP_SIGNING_KEY` and nowhere else.
