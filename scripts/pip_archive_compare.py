"""One bounded archive comparison. No remote names, hashes or responses logged."""
import hashlib
import http.client
from contextlib import closing

from atlas_host_readback import PIP, main, metadata, require, verify_directory
from pip_source_identity import read_fixed

# Public comparison values bound to a role. No raw archive SHA-256 values.
REFERENCES = {
    "health2": "5353d888c6ce80a149d02bdc7e8fbd45b35e0b4d7454a0a8f052b88dec73c721",
    "fixture2": "a44dabd73b47fb2b7de7358eaadb844bd3322d4c80526ff567dc298299e6ba4f",
    "fixture4": "f80fe1b1e4a2ed4db64f680fa3b5c9d8527520cf87355b97a8cdf3cadf760a04",
    "guard2": "415269371e9ef16d89c63fbf0f7bb883a7b477527e28e4b033b114022eb7f2fe",
    "index2": "3307b46325a4853be72524d06f7805b169022b3faede854b1434a5c0b815f132",
}


def tag(role, data):
    prefix = ("FEA-PIP-3/R5/" + role + "/").encode("ascii")
    return hashlib.sha256(prefix + hashlib.sha256(data).digest()).hexdigest()


def compare(role, data):
    if tag(role, data) == REFERENCES[role]:
        return "exact"
    lf = data.replace(b"\r\n", b"\n")
    crlf = lf.replace(b"\n", b"\r\n")
    if data in (lf, crlf) and any(tag(role, x) == REFERENCES[role] for x in (lf, crlf)):
        return "eol_only"
    return "different"


def check_index(client):
    parent = PIP + "/config"
    path = parent + "/index.php"
    try:
        verify_directory(client, parent)
        before = metadata(client.lstat(path))
        require(before[1] == 280 and client.normalize(path) == path)
        with client.open(path, "rb", bufsize=0) as handle:
            require(metadata(handle.stat()) == before)
            data = handle.read(281)
            require(len(data) == 280 and metadata(handle.stat()) == before)
        verify_directory(client, parent)
        require(metadata(client.lstat(path)) == before and client.normalize(path) == path)
        require(compare("index2", data) == "exact")
    except (OSError, ValueError):
        return "not_probed"
    # The index itself sets 403. Never infer a directory ACL from this response.
    try:
        with closing(http.client.HTTPSConnection("www.atlas-ai.no", timeout=10)) as conn:
            conn.request("HEAD", "/atlas_pip2/config/index.php")
            with closing(conn.getresponse()) as response:
                return "denied_403" if response.status == 403 else "unexpected_status"
    except (OSError, http.client.HTTPException):
        return "transport_unverified"


def inspect_archive(client):
    health = read_fixed(client, "health")
    fixture = read_fixed(client, "fixture")
    guard = read_fixed(client, "guard")
    for role, data in (("health2", health), ("fixture2", fixture),
                       ("fixture4", fixture), ("guard2", guard)):
        print(role, compare(role, data), flush=True)
    print("index", check_index(client), flush=True)
    print("collection_only directory_enforcement_unverified HOLD")
    return True


if __name__ == "__main__":
    raise SystemExit(main(inspect_archive))
