"""Test helpers: load the extension-less ARK scripts as modules with temp state dirs."""
import importlib.machinery
import importlib.util
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
INC = ROOT / "core/config/includes.chroot"
LIB = INC / "usr/local/lib/ark"
BIN = INC / "usr/local/bin"
ROLES = INC / "etc/ark/roles.json"

sys.path.insert(0, str(LIB))
import ark_common as C  # noqa: E402


def sandbox():
    """Point ark_common at a fresh temp tree and return (tmpdir, run, state)."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ark-test-"))
    run, state = tmp / "run", tmp / "state"
    run.mkdir()
    state.mkdir()
    C.RUN_DIR, C.STATE_DIR = run, state
    C.STAGING, C.PERSISTENT = run / "provision.json", state / "provision.json"
    C.PASSFILE = run / "data.pass"
    return tmp, run, state


def load_script(name):
    """Import core/.../bin/<name> as a module (re-executed, so it sees the sandbox paths)."""
    path = BIN / name
    loader = importlib.machinery.SourceFileLoader("ark_" + name.replace("-", "_"), str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module
