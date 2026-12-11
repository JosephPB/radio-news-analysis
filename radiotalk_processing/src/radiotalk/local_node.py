"""Connection details and status for the optional native development node."""
import json
import os
from pathlib import Path
import urllib.request

STATE = Path(os.environ.get("RADIOTALK_NODE_HOME", Path.home() / "Library/Application Support/RadioTalk/opensearch"))
URL = "http://127.0.0.1:9200"


def info():
    with urllib.request.urlopen(URL, timeout=2) as response:
        return json.load(response)
