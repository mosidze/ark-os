"""Shared helpers for ARK services (paths, provision file, join codes, subprocess)."""
import base64
import json
import os
import pathlib
import subprocess
import sys

RUN_DIR = pathlib.Path(os.environ.get("ARK_RUN_DIR", "/run/ark"))
STATE_DIR = pathlib.Path(os.environ.get("ARK_STATE_DIR", "/var/lib/ark"))
STAGING = RUN_DIR / "provision.json"      # written by the wizard
PERSISTENT = STATE_DIR / "provision.json"  # copied here once the data volume is mounted
PASSFILE = RUN_DIR / "data.pass"           # tmpfs only, removed after use
JOIN_PREFIX = "ARK1."
K3S_PORT = 6443


def log(msg):
    print(f"{pathlib.Path(sys.argv[0]).name}: {msg}", flush=True)


def sh(cmd, check=True, capture=False, input_text=None, timeout=None):
    """Run a command. With check=False a missing binary is reported as rc=127, not raised."""
    try:
        res = subprocess.run(
            cmd,
            check=check,
            text=True,
            input=input_text,
            capture_output=capture,
            timeout=timeout,
        )
    except FileNotFoundError:
        if check:
            raise
        res = subprocess.CompletedProcess(cmd, 127, stdout="", stderr="not found")
    return res.stdout if capture else res


def is_mountpoint(path):
    path = str(pathlib.Path(path).resolve())
    try:
        with open("/proc/self/mountinfo") as f:
            return any(line.split()[4] == path for line in f)
    except OSError:
        return False


def load_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def write_json_atomic(path, data, mode=0o600):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def provision_path():
    """Persistent provision file if present, else the staging one, else None."""
    for p in (PERSISTENT, STAGING):
        if p.exists():
            return p
    return None


def load_provision():
    p = provision_path()
    return load_json(p) if p else None


def encode_join_code(servers, token):
    raw = json.dumps({"servers": list(servers), "token": token}, separators=(",", ":")).encode()
    return JOIN_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_join_code(code):
    code = code.strip()
    if not code.startswith(JOIN_PREFIX):
        raise ValueError("join code must start with " + JOIN_PREFIX)
    body = code[len(JOIN_PREFIX):]
    body += "=" * (-len(body) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(body.encode()))
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError("malformed join code") from exc
    servers, token = data.get("servers"), data.get("token")
    if not (isinstance(servers, list) and servers and all(isinstance(s, str) for s in servers)):
        raise ValueError("join code has no servers")
    if not (isinstance(token, str) and token):
        raise ValueError("join code has no token")
    return servers, token
