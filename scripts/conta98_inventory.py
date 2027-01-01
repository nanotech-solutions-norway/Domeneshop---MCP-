"""Conta 98 only. Evidence of file state, never runtime enforcement or restore proof."""
import hashlib
import json
import runpy
import stat
from contextlib import contextmanager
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
# Corrected August 16 deployment, run 31949481643, control 8248e7f8577f10e9a8afa5c4fd1e756ece71bb8b.
# Conta-MCP source b34e6bc44de297541c49922218b3c2411f64b071.
# Separate from the backup manifest. This is not a signed external checkpoint.
PRIOR = {
    "app/ApprovalEnvelopeVerifier.php": "15be802a1fcdf5608d58ac187d0c783f36b70ba7ef764a69f23da8e5e1ebcd51",
    "app/AuditLogger.php": "7be47f4d66b9e0bea5a94a436dbbb343ca9bf394705db17a16750f40da4c12fb",
    "app/Config.php": "01def2a0254d4c1f7e2a83159aa37ad2d49172de5870022d583a51ff13701bea",
    "app/ContaClient.php": "b4e1b5d1f5766c085c764cf7f5edddaa3111a4645dac3eb79ddd133bce084ab3",
    "app/ContaTools.php": "5626cc5b4374e510cdc989df59b11c4fd3fe04d54fac3735a6e5464619f7cd18",
    "app/HttpClient.php": "e088dcb506d6b670a6103828f3cf2344dcbfb56b2b8f9dbf85e96509cdac0dd9",
    "app/InvoiceDraftPreview.php": "d976b54b1ddc55a5399367ce35b35144d687d462cbf1217a7d5d469572c54fc8",
    "app/InvoiceDraftReadbackVerifier.php": "04aea42187834c5f692e4ef85b337aaf5a8b9af043259971ec4d557aa06e138d",
    "app/McpServer.php": "6b12f5fb849e4055aef8342117f5efdd3a59433c1a9e6541440033ef9e1ca54a",
    "app/ReleaseManifestGuard.php": "35989dd9678769b02c33c235a751c7dfea98139a5befb0568b27c37d5bc3a63f",
    "app/SandboxAuthorizationGate.php": "0c62c37e2fafb0a518be6b6dc4f7682cc9999a601dbad05d3cfbee4dfd469c71",
    "app/Security.php": "f7c3ba277387c01a0a41d15af5136c19eca59cb90cd966dae55c25a7d5b394d0",
    "app/WriteDispatchPermit.php": "1bbf1dee22de280f8902dd65359b218f5e2f7aee4eae8e1d41af7293b90e5fcf",
    "app/WriteExecutionLedger.php": "86639a2eb588b4c4d9402027f2f957da462f665b306408a8fed1b51e6332b008",
    "app/WriteKillSwitch.php": "27df547e9330a8342e41fc665f58caed3b19b53bae2ed2d3635ec5bf291bd373",
    "app/WritePolicy.php": "ba455e6c969541ab9ee96a7318288ce4a5b8addcb1c9f2bcc44849586361e472",
    "app/bootstrap.php": "54d1b4aa442f3529a0b72885aa6f73d6e106c1bae33c01bf43b2b6f04a4297a9",
    "config/tool_policy.php": "1b2d27fb5c8d1098b73810d0036636284fde8f5b1a1388c3bfde8c2088cabe7d"
}
NEW_TARGET = "app/ProductionAuthorizationGate.php"


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def regular(client, path):
    base.verify_directory(client, path.rsplit("/", 1)[0])
    info = base.metadata(client.lstat(path))
    require(client.normalize(path) == path)
    return info


def bounded_read(client, path, limit):
    before = regular(client, path)
    require(before[1] <= limit)
    with client.open(path, "rb", bufsize=0) as stream:
        require(base.metadata(stream.stat()) == before)
        data = stream.read(before[1])
        require(len(data) == before[1] and not stream.read(1))
        require(base.metadata(stream.stat()) == before)
    require(regular(client, path) == before)
    return data


def document(client, path):
    data = bounded_read(client, path, 65536)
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


@contextmanager
def diagnostic(stage):
    """Only caller-supplied constant stages and fixed reason codes reach stdout."""
    try:
        yield
    except Exception as error:
        if isinstance(error, PermissionError):
            reason = "permission_denied"
        elif isinstance(error, FileNotFoundError):
            reason = "missing"
        elif isinstance(error, TimeoutError):
            reason = "timeout"
        elif isinstance(error, (OSError, EOFError)):
            reason = "read_or_transport"
        elif isinstance(error, (json.JSONDecodeError, UnicodeDecodeError)):
            reason = "invalid_document"
        elif isinstance(error, (KeyError, TypeError)):
            reason = "invalid_structure"
        elif isinstance(error, ValueError):
            reason = "validation_failed"
        else:
            reason = "unexpected"
        print("CONTA_STOP", stage, reason, flush=True)
        # Preserve the shared runner's fail-closed exit and error suppression.
        raise


def recovery(client):
    path = BACKUP + "/rollback-evidence.json"
    with diagnostic("manifest_read"):
        record = document(client, path)
    with diagnostic("manifest_identity"):
        require(record["classification"] == "CONTA_PRODUCTION_FAIL_CLOSED_PREDEPLOYMENT_BACKUP")
        require(record["source_commit"] == SOURCE and record["candidate_hashes"] == EXPECTED)
        require(record["candidate_file_count"] == len(EXPECTED) == 19)
        require(record["server_config_backed_up"] is True and record["kill_switch_backed_up"] is True)
    with diagnostic("protected_metadata"):
        for name in ("conta_config.local.php", "write-kill-switch.json"):
            require(stat.S_IMODE(regular(client, BACKUP + "/" + name)[0]) == 0o600)
    with diagnostic("manifest_targets"):
        targets = record["targets"]
        require(type(targets) is dict and targets.keys() == EXPECTED.keys())
        require(len(PRIOR) == 18 and set(EXPECTED) - set(PRIOR) == {NEW_TARGET})
        require(targets[NEW_TARGET] == {"existed": False} and targets[NEW_TARGET]["existed"] is False)
    for name, digest in PRIOR.items():
        with diagnostic("manifest_entry"):
            item = targets[name]
            require(item["existed"] is True)
            pinned = item["sha256"]
        with diagnostic("historical_reference"):
            require(pinned == digest)
        with diagnostic("manifest_mode"):
            require(type(item["mode"]) is int and 0 <= item["mode"] <= 0o777)

    # Materialize only the allowlisted code in memory. No disk, execution or export.
    restored = {}
    for name, digest in PRIOR.items():
        with diagnostic("code_read"):
            data = bounded_read(client, BACKUP + "/" + name, base.LIMIT)
        with diagnostic("code_digest"):
            require(hashlib.sha256(data).hexdigest() == digest)
        restored[name] = data
    with diagnostic("manifest_recheck"):
        require(document(client, path) == record)
    with diagnostic("memory_recheck"):
        require({k: hashlib.sha256(v).hexdigest() for k, v in restored.items()} == PRIOR)
    print("Historical code reconstructed in memory: 18 of 18. One target absent before deployment.")


def inspect(client):
    with diagnostic("initial_controls"):
        controls(client)
    for label, root, expected in (("bridge", base.CM, base.BRIDGE),
                                  ("runtime", base.APP, EXPECTED)):
        matches = sum(base.compare(client, root, key, digest) == "match"
                      for key, digest in expected.items())
        print(label, "matches", matches, "of", len(expected))
        require(matches == len(expected))
    recovery(client)
    with diagnostic("final_controls"):
        controls(client)
    print("Blocked switch and absent authorization and release markers at both samples.")
    print("File evidence only. Restore, active writers and runtime enforcement unverified.")
    return True


if __name__ == "__main__":
    raise SystemExit(base.main(inspect))
