from pathlib import Path


def read(root, key):
    return Path(root, key).read_text()
