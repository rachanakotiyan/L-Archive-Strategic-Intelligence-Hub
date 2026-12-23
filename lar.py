"""Cross-platform task runner (works on Windows, macOS, Linux; no `make` needed).

    python lar.py setup | fetch | sample | db | analyze | train | experiment | refresh | adduser | run | demo | test | clean
Extra arguments are passed through, e.g.:  python lar.py fetch --since 2023-01-01 --max-rows 200000
"""
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

MODULES = {
    "fetch": "larchive.data.fetch",
    "sample": "larchive.data.synthetic",
    "db": "larchive.data.build_db",
    "hotspots": "larchive.analysis.hotspots",
    "keywords": "larchive.analysis.keywords",
    "patterns": "larchive.analysis.patterns",
    "train": "larchive.analysis.risk_model",
    "experiment": "larchive.analysis.experiment",
    "refresh": "larchive.refresh",
    "adduser": "larchive.auth",
    "run": "larchive.dashboard.app",
}
ANALYZE = ["hotspots", "keywords", "patterns"]


def mod(name: str, args: list[str]) -> None:
    sys.argv = [name, *args]
    runpy.run_module(MODULES[name], run_name="__main__")


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] in {"-h", "--help", "help"}:
        print(__doc__)
        return
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "setup":
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--default-timeout=120", "--retries=10",
                               "-r", str(ROOT / "requirements-dev.txt")])
    elif cmd == "analyze":
        for m in ANALYZE:
            mod(m, [])
    elif cmd == "demo":
        mod("sample", [])
        mod("db", ["--source", str(ROOT / "data" / "sample" / "chicago_crimes_synthetic.csv")])
        for m in ANALYZE + ["train"]:
            mod(m, [])
    elif cmd == "test":
        sys.exit(subprocess.call([sys.executable, "-m", "pytest", "-q", *args], cwd=ROOT))
    elif cmd == "clean":
        for pat in ("data/db/*.db", "models/*.joblib", "models/*.json"):
            for f in ROOT.glob(pat):
                f.unlink()
        print("Cleaned database and models.")
    elif cmd in MODULES:
        mod(cmd, args)
    else:
        sys.exit(f"Unknown command '{cmd}'. Run: python lar.py help")


if __name__ == "__main__":
    main()
