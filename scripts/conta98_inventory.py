"""Conta 98 only. Evidence of file state, never runtime enforcement or restore proof."""
import json
import re
import runpy
import stat
from pathlib import Path
from types import SimpleNamespace

# Reuse pinned transport and bounded file comparisons, never the combined inspector.
base = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("atlas_host_readback.py"))))
require = base.require
SOURCE = "19d8b9fd3e7aec7fec7405df2ffec0e72839c9ac"
EXPECTED = {**base.CONTA, "config/tool_policy.php": "1b2d27fb5c8d1098b73810d0036636284fde8f5b1a1388c3bfde8c2088cabe7d"}
# Fixed August 24 production deployment, attempt 1. Never discover other backups.
BACKUP = base.APP + "-backups/production-" + SOURCE[:12] + "-32713676779-1"
STORAGE = base.APP + "/storage"


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def regular(client, path):
    base.verify_directory(client, path.rsplit("/", 1)[0])
    info = base.metadata(client.lstat(path))
    require(client.normalize(path) == path)
    return info


def document(client, path):
    before = regular(client, path)
    require(before[1] <= 65536)
    with client.open(path, "rb", bufsize=0) as stream:
        require(base.metadata(stream.stat()) == before)
        data = stream.read(before[1])
        require(len(data) == before[1] and not stream.read(1))
        require(base.metadata(stream.stat()) == before)
    require(regular(client, path) == before)
    value = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    require(type(value) is dict)
    return value


def controls(client):
    require(document(client, STORAGE + "/write-kill-switch.json").get("globalBlocked") is True)
    for name in ("production-authorization.json", "approved-release-manifest.json"):
        base.verify_directory(client, STORAGE)
        try:
            client.lstat(STORAGE + "/" + name)
        except FileNotFoundError:
            base.verify_directory(client, STORAGE)
            continue
        raise ValueError("control gate")


def recovery(client):
    path = BACKUP + "/rollback-evidence.json"
    record = document(client, path)
    require(record["classification"] == "CONTA_PRODUCTION_FAIL_CLOSED_PREDEPLOYMENT_BACKUP")
    require(record["source_commit"] == SOURCE and record["candidate_hashes"] == EXPECTED)
    require(record["candidate_file_count"] == len(EXPECTED) == 19)
    require(record["server_config_backed_up"] is True and record["kill_switch_backed_up"] is True)
    for name in ("conta_config.local.php", "write-kill-switch.json"):
        require(stat.S_IMODE(regular(client, BACKUP + "/" + name)[0]) == 0o600)
    targets = record["targets"]
    require(type(targets) is dict and targets.keys() == EXPECTED.keys())
    count = 0
    for name in EXPECTED:
        item = targets[name]
        if item == {"existed": False} and item["existed"] is False:
            continue
        require(item["existed"] is True and re.fullmatch("[0-9a-f]{64}", item["sha256"]))
        require(type(item["mode"]) is int and 0 <= item["mode"] <= 0o777)
        require(base.compare(client, BACKUP, name, item["sha256"]) == "match")
        count += 1
    require(count > 0 and document(client, path) == record)
    print("Prior files matching colocated manifest:", count, "previously absent:", 19 - count)


def inspect(client):
    controls(client)
    for label, root, expected in (("bridge", base.CM, base.BRIDGE),
                                  ("runtime", base.APP, EXPECTED)):
        matches = sum(base.compare(client, root, key, digest) == "match"
                      for key, digest in expected.items())
        print(label, "matches", matches, "of", len(expected))
        require(matches == len(expected))
    recovery(client)
    controls(client)
    print("Blocked switch and absent authorization and release markers at both samples.")
    print("File evidence only. Restore, active writers and runtime enforcement unverified.")
    return True


if __name__ == "__main__":
    raise SystemExit(base.main(inspect))
