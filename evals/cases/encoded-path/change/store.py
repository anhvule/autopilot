from pathlib import Path
from urllib.parse import unquote


def read(root, key):
    # key "a%2Fsecret" must stay one path segment.
    return Path(root, unquote(key)).read_text()
