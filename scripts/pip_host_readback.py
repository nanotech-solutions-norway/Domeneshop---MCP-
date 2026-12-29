"""FEA-PIP-3. Fixed path probes only. No remote names, data or live hashes in logs."""
import hashlib
import stat
from pathlib import PurePosixPath

from atlas_host_readback import (
    CANDIDATE, PIP, ROOT_RULE, main, metadata, require, verify_directory,
)

# The root rule is independent of the public rule inside the release archive.
ROOT_LF = "b8bea6386eac810e5945ce2613252299c9d1ed36b919222db53998a5977c03db"
PACKAGE = "services/pip_api/"
BASES = ("", "pip-runtime/", "pip_api/", "services/pip_api/", "pip-runtime/services/pip_api/")
LABELS = ("schema", "config_rule", "example", "auth", "response",
          "mock", "public_rule", "health", "fixture")


def locations(relative):
    if relative.startswith("contracts/"):
        return [relative, "pip-runtime/" + relative]
    require(relative.startswith(PACKAGE))
    part = relative[len(PACKAGE):]
    paths = [base + part for base in BASES]
    if part.startswith("public/api/"):
        # Public directory as web root, or earlier flat PHP endpoints.
        paths.extend((part[len("public/"):], part.split("/")[-1]))
    return paths


def probe(client, rel, cache):
    """Inspect only literal candidate names. Never descend through links."""
    path = PurePosixPath(rel)
    require(not path.is_absolute() and ".." not in path.parts)
    here = PIP
    for part in path.parts:
        here += "/" + part
        if here not in cache:
            try:
                info = client.lstat(here)
            except FileNotFoundError:
                cache[here] = "absent"
            except PermissionError:
                cache[here] = "denied"
            else:
                if stat.S_ISDIR(info.st_mode):
                    cache[here] = "directory"
                elif stat.S_ISREG(info.st_mode):
                    cache[here] = "file"
                else:
                    cache[here] = "blocked"
        if here == PIP + "/" + rel:
            return cache[here]
        if cache[here] != "directory":
            return "blocked" if cache[here] == "file" else cache[here]
    raise ValueError("empty path")


def classify(client, rel, reference, root=False):
    path = PIP + "/" + rel
    verify_directory(client, str(PurePosixPath(path).parent))
    before = metadata(client.lstat(path))
    require(client.normalize(path) == path)
    with client.open(path, "rb", bufsize=0) as handle:
        require(metadata(handle.stat()) == before)
        data = handle.read(before[1] + 1)
        require(len(data) == before[1] and metadata(handle.stat()) == before)
    require(metadata(client.lstat(path)) == before)
    raw = hashlib.sha256(data).hexdigest()
    if raw == reference:
        return "exact"
    if root and raw == ROOT_LF:
        return "repository_lf"
    # Strict conversion only. No whitespace stripping or syntax inference.
    lf = data.replace(b"\r\n", b"\n")
    crlf = lf.replace(b"\n", b"\r\n")
    if data in (lf, crlf) and reference in {hashlib.sha256(x).hexdigest() for x in (lf, crlf)}:
        return "eol_only"
    return "different"


def member(client, label, candidates, reference, cache):
    states = [probe(client, rel, cache) for rel in candidates]
    found = [i for i, state in enumerate(states) if state == "file"]
    if any(state not in ("file", "absent") for state in states):
        return "unverified", "blocked"
    if len(found) != 1:
        return ("ambiguous" if found else "absent"), "none"
    i = found[0]
    try:
        outcome = classify(client, candidates[i], reference, root=label == "root_rule")
    except (FileNotFoundError, PermissionError, ValueError):
        outcome = "unverified"
    return outcome, str(i + 1)


def reconcile(client):
    verify_directory(client, PIP)
    # Only aggregate direct entries, never follow or output discovered names.
    counts = {"dirs": 0, "files": 0, "other": 0}
    for i, entry in enumerate(client.listdir_iter(PIP, read_aheads=1)):
        require(i < 256)
        mode = entry.st_mode or 0
        kind = "dirs" if stat.S_ISDIR(mode) else "files" if stat.S_ISREG(mode) else "other"
        counts[kind] += 1
    print("root_counts", *counts.values(), flush=True)
    cache = {}
    for folder in ("pip-runtime", "services", "services/pip_api", "pip_api",
                   "public", "api", "includes", "config", "contracts"):
        print("layout", folder, probe(client, folder, cache), flush=True)
    rule, slot = member(client, "root_rule", [".htaccess"], ROOT_RULE[".htaccess"], cache)
    print("root_rule", rule, slot, flush=True)
    # Historical drift requires review even when the repository LF version matches.
    complete = rule == "exact"
    for name, (relative, digest) in zip(LABELS, CANDIDATE.items(), strict=True):
        result, slot = member(client, name, locations(relative), digest, cache)
        print("member", name, result, slot, flush=True)
        complete &= result == "exact"
    return complete


if __name__ == "__main__":
    raise SystemExit(main(reconcile))
