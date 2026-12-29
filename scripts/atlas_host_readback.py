"""Fixed-scope, read-only evidence for CONTA-MCP-98 and FEA-PIP-3.

Counts only. Never execute remote code, list unrelated files, or inspect
customer records, runtime configuration, credentials or ledger contents.
"""
import base64
import hashlib
import logging
import os
import socket
import stat
from collections import Counter
from contextlib import closing
from pathlib import PurePosixPath

HOST = "sftp.domeneshop.no"
# SFTP-specific ECDSA SHA256, https://domene.shop/faq?id=64 (2026-12-29).
PIN = "M2gRi/UErYL3/ZW8oumpdZ08qx/5Do9eH5iVHwCM7KA"
LIMIT = 4 * 1024 * 1024
CM = "/www/cm"
APP = "/Custom Models/conta-mcp"
PIP = "/www/atlas_pip2"

# Conta-MCP 19d8b9fd3e7aec7fec7405df2ffec0e72839c9ac operational v1.
# Only app code from validate_conta_operational_v1.py. No config/ reads.
CONTA = {
    "app/ApprovalEnvelopeVerifier.php": "15be802a1fcdf5608d58ac187d0c783f36b70ba7ef764a69f23da8e5e1ebcd51",
    "app/AuditLogger.php": "7be47f4d66b9e0bea5a94a436dbbb343ca9bf394705db17a16750f40da4c12fb",
    "app/Config.php": "698f8679831e85ed16b0df1c50dd51edef746dcc5329307ce8ca9d4b59f30503",
    "app/ContaClient.php": "4a5e165bda9cbaca36a1a732ac6008c57387290adc755261506cca362edc1797",
    "app/ContaTools.php": "5626cc5b4374e510cdc989df59b11c4fd3fe04d54fac3735a6e5464619f7cd18",
    "app/HttpClient.php": "e088dcb506d6b670a6103828f3cf2344dcbfb56b2b8f9dbf85e96509cdac0dd9",
    "app/InvoiceDraftPreview.php": "8a8d3ea88691951e884fd2f72b4f8163b452b5edf67e2850bca04bc52b85bb46",
    "app/InvoiceDraftReadbackVerifier.php": "04aea42187834c5f692e4ef85b337aaf5a8b9af043259971ec4d557aa06e138d",
    "app/McpServer.php": "6b12f5fb849e4055aef8342117f5efdd3a59433c1a9e6541440033ef9e1ca54a",
    "app/ProductionAuthorizationGate.php": "c2cb0193fac4852876b0f215a70e3b48b414e99131515aa1682f979c7bff92ba",
    "app/ReleaseManifestGuard.php": "35989dd9678769b02c33c235a751c7dfea98139a5befb0568b27c37d5bc3a63f",
    "app/SandboxAuthorizationGate.php": "0c62c37e2fafb0a518be6b6dc4f7682cc9999a601dbad05d3cfbee4dfd469c71",
    "app/Security.php": "f7c3ba277387c01a0a41d15af5136c19eca59cb90cd966dae55c25a7d5b394d0",
    "app/WriteDispatchPermit.php": "1bbf1dee22de280f8902dd65359b218f5e2f7aee4eae8e1d41af7293b90e5fcf",
    "app/WriteExecutionLedger.php": "86639a2eb588b4c4d9402027f2f957da462f665b306408a8fed1b51e6332b008",
    "app/WriteKillSwitch.php": "27df547e9330a8342e41fc665f58caed3b19b53bae2ed2d3635ec5bf291bd373",
    "app/WritePolicy.php": "1a5a333d55b6666d8aacf67f29af4a49568d07346ef76d2c5cd26cf30bcd68ce",
    "app/bootstrap.php": "ef752fcfe37a6ec93558fa545728b3753fd0f275d0145c26ae7f59bbc34f2a74",
}
# Probability_Intelligence_Platform issue 3, comment 7193705267.
# Candidate 4884b6e59b4ef44b9f999e9407b4192fcc1ef003, not a release authorization.
CANDIDATE = {
    "contracts/fea_pip_shadow_contract_v2.schema.json": "a2fa4bda60c4742ea353024f2e4d4bcd854345a1e6185d892c5a40c282958349",
    "services/pip_api/config/.htaccess": "35af4bf76a642506e6c0b38fe62288143de2092d21d6e07d53f0b279b4d6246d",
    "services/pip_api/config/pip_config.example.php": "b3df2797de80afa12fa1575b21865204bc880452b19bd6d1de8e874013698cff",
    "services/pip_api/includes/auth.php": "e5905d1db730894f4ad221aa66d49a510b24b4d78eaf4f6b0b21e8a56d685c2d",
    "services/pip_api/includes/response_helpers.php": "f50f48b3eeb5d7d4b17b8889d9e8b300f716553e9208fc3423236448c1676a5e",
    "services/pip_api/pip_mock_endpoint.php": "d10542eb868aad0b53b403208db0c720cee823df7718e420c0fa10a764732033",
    "services/pip_api/public/.htaccess": "d3f65d6bca3094de4a3959949cc028e98fb97ff7b621b450403b9ea28b582ea2",
    "services/pip_api/public/api/v1/pip/health.php": "1a7577ba7edd059a9ef8de34eb60820c6ed3e3e7d658737bc8b901158fd3c637",
    "services/pip_api/public/api/v1/probability/football/fixture.php": "991d1362a91495a8d35e696190f9f976b804a873a3bd1972646c99655a2437bb",
}
# Historical bridge and root protection references, not an approved release.
BRIDGE = {
    ".htaccess": "6462faa6ce243f472509f7f2465719a995bde35d33cc25a7b80283fcdb842a1b",
    "index.php": "80b779188debb156ce099a98ad724b575b77588e0cac44d0aed08f26522ae3eb",
    "health.php": "fb3153021dd53e05c92fe76db5b3990e12e88225cda0118520d63948813dace5",
}
ROOT_RULE = {".htaccess": "69066a0a0b84f1ae8c7806d33422c03b88b4616347cc4361c9e89f36349fe1a8"}


def require(ok):
    if not ok:
        raise ValueError("inspection gate")


def verify_directory(client, path):
    for part in reversed(PurePosixPath(path).parents):
        if part != PurePosixPath("/"):
            require(stat.S_ISDIR(client.lstat(str(part)).st_mode))
    require(stat.S_ISDIR(client.lstat(path).st_mode))
    require(client.normalize(path) == path)


def metadata(info):
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= LIMIT)
    require(info.st_mtime is not None)
    return info.st_mode, info.st_size, info.st_mtime


def compare(client, root, relative, expected):
    path = PurePosixPath(relative)
    require(not path.is_absolute() and ".." not in path.parts)
    target = str(PurePosixPath(root) / path)
    try:
        verify_directory(client, str(PurePosixPath(target).parent))
        before = metadata(client.lstat(target))
        require(client.normalize(target) == target)
        digest = hashlib.sha256()
        remaining = before[1]
        with client.open(target, "rb", bufsize=0) as handle:
            require(metadata(handle.stat()) == before)
            while remaining:
                chunk = handle.read(min(32768, remaining))
                require(0 < len(chunk) <= remaining)
                digest.update(chunk)
                remaining -= len(chunk)
            require(not handle.read(1) and metadata(handle.stat()) == before)
        require(metadata(client.lstat(target)) == before)
        return "match" if digest.hexdigest() == expected else "different"
    except (FileNotFoundError, PermissionError):
        return "unverified"


def inspect(client):
    for root in (CM, APP, PIP):
        verify_directory(client, root)
    # The release builder optionally wraps all nine members in pip-runtime/.
    # Do not infer a flattened layout or pick a winner between two copies.
    options = []
    for base in (PIP, PIP + "/pip-runtime"):
        try:
            verify_directory(client, base + "/services/pip_api")
        except FileNotFoundError:
            continue
        options.append(base)
    groups = [
        ("bridge", CM, BRIDGE), ("application", APP, CONTA),
        ("root_rule", PIP, ROOT_RULE),
        ("candidate", options[0] if len(options) == 1 else None, CANDIDATE),
    ]
    complete = True
    for label, root, reference in groups:
        counts = Counter(compare(client, root, p, d) for p, d in reference.items()) if root else Counter(unverified=len(reference))
        print(label, "match", counts["match"], "different", counts["different"],
              "unverified", counts["unverified"], flush=True)
        complete &= counts["match"] == len(reference)
    return complete


def connect(transport, paramiko, inspector=inspect):
    transport.get_security_options().key_types = ("ecdsa-sha2-nistp256",)
    transport.start_client(timeout=15)
    key = transport.get_remote_server_key()
    fingerprint = base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
    require(key.get_name() == "ecdsa-sha2-nistp256" and fingerprint == PIN)
    transport.auth_timeout = 15
    transport.auth_password(os.environ["DS_SFTP_USER"], os.environ["DS_SFTP_VALUE"], fallback=False)
    require(transport.is_authenticated())
    with closing(paramiko.SFTPClient.from_transport(transport)) as client:
        client.get_channel().settimeout(15)
        return inspector(client)


def main(inspector=inspect):
    logging.disable(logging.CRITICAL)
    try:
        for name, expected in {
            "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
            "GITHUB_REPOSITORY": "nanotech-solutions-norway/Domeneshop---MCP-",
            "GITHUB_RUN_ATTEMPT": "1", "WRITE_TOOLS_ENABLED": "false",
            "DRY_RUN_DEFAULT": "true", "REQUIRE_OPERATOR_APPROVAL": "true",
            "REQUIRE_BACKUP_EVIDENCE": "true", "REQUIRE_PREFLIGHT_REPORT": "true",
        }.items():
            require(os.environ.get(name) == expected)
        require(os.environ["GITHUB_SHA"] == os.environ["REVIEWED_SHA"])
        require(os.environ["DS_SFTP_USER"].strip() and os.environ["DS_SFTP_VALUE"].strip())
        import paramiko
        with socket.create_connection((HOST, 22), timeout=15) as sock:
            with closing(paramiko.Transport(sock)) as transport:
                return 0 if connect(transport, paramiko, inspector) else 1
    except Exception:
        print("STOP: precondition, identity, transport, layout or file validation failed.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
