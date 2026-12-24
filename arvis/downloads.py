"""Downloads a model file once, and checks that it arrived in one piece."""

import hashlib
import os
import urllib.request


def fetch(address, path, checksum, limit=60_000_000):
    if os.path.isfile(path):
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with urllib.request.urlopen(address, timeout=20) as response:
        data = response.read(limit)
    if hashlib.sha256(data).hexdigest() != checksum:
        raise ValueError(f"{os.path.basename(path)} did not download correctly")
    with open(path + ".tmp", "wb") as file:
        file.write(data)
    os.replace(path + ".tmp", path)
    return path
