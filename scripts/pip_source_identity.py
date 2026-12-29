"""Static evidence only. Never execute PHP, follow includes or publish live hashes."""
import hashlib
from pathlib import PurePosixPath

from atlas_host_readback import CANDIDATE, PIP, main, metadata, require, verify_directory
from pip_host_readback import ROOT_LF

# Exact SHA-256 comparisons only. Add recovered references only after independent review.
TARGETS = {
    "root": (".htaccess", ROOT_LF),
    "guard": ("config/.htaccess", CANDIDATE["services/pip_api/config/.htaccess"]),
    "health": ("health.php", CANDIDATE["services/pip_api/public/api/v1/pip/health.php"]),
    "fixture": ("fixture.php", CANDIDATE[
        "services/pip_api/public/api/v1/probability/football/fixture.php"]),
}

# Literal signals may occur in comments or unused branches. Absence is inconclusive.
MARKERS = {
    "mock": b"pip-football-v1.0.0-phase2-mock",
    "scaffold": b"pip-football-v1.1.0-scaffold",
    "local_config": b"pip_config.local.php",
    "auth_helper": b"includes/auth.php",
    "response_helper": b"includes/response_helpers.php",
    "mock_helper": b"pip_mock_endpoint.php",
}


def read_fixed(client, label):
    path = PIP + "/" + TARGETS[label][0]
    parent = str(PurePosixPath(path).parent)
    verify_directory(client, parent)
    before = metadata(client.lstat(path))
    require(client.normalize(path) == path)
    with client.open(path, "rb", bufsize=0) as handle:
        require(metadata(handle.stat()) == before)
        data = handle.read(before[1] + 1)
        require(len(data) == before[1] and metadata(handle.stat()) == before)
    verify_directory(client, parent)
    require(client.normalize(path) == path and metadata(client.lstat(path)) == before)
    return data


def guard_pattern(data):
    lines = tuple(line.strip(b" \t").lower() for line in
                  data.replace(b"\r\n", b"\n").split(b"\n") if line.strip(b" \t"))
    if lines == (b"require all denied",):
        return "modern_deny_pattern"
    if lines == (b"order allow,deny", b"deny from all"):
        return "legacy_deny_pattern"
    return "unverified"


def inspect_identity(client):
    rows = []
    for label, (_, reference) in TARGETS.items():
        data = read_fixed(client, label)
        match = hashlib.sha256(data).hexdigest() == reference
        rows.append((label, "reference_exact" if match else "reference_different"))
        if label == "guard":
            rows.append(("static_guard", guard_pattern(data)))
        if label in ("health", "fixture"):
            for name, literal in MARKERS.items():
                rows.append((label, name, "literal_found" if literal in data else "unknown"))
    for row in rows:
        print(*row, flush=True)
    print("static_evidence_only runtime_unverified HOLD")
    return True  # Collection succeeded. No release decision.


if __name__ == "__main__":
    raise SystemExit(main(inspect_identity))
