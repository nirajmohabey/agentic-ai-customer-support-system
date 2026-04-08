"""Dry run: project layout and core imports."""
import os
import sys


def test_structure():
    print("Testing project structure...")
    ok = True
    dirs = ["src", "src/agents", "src/tools", "src/orchestration", "src/memory", "src/evaluation", "data", "tests"]
    for d in dirs:
        if os.path.isdir(d):
            print(f"  [OK] {d}/")
        else:
            print(f"  [X] {d}/")
            ok = False
    files = [
        "api.py",
        "run_system.py",
        "config.py",
        "src/orchestration/pipeline.py",
        "src/evaluation/dataset.json",
        "data/faq.csv",
    ]
    for f in files:
        if os.path.isfile(f):
            print(f"  [OK] {f}")
        else:
            print(f"  [X] {f}")
            ok = False
    return ok


def test_imports():
    print("\nTesting imports...")
    root = os.path.dirname(os.path.abspath(__file__))
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        import config
        assert hasattr(config, "settings")
        print("  [OK] config")
        from src.orchestration.pipeline import SupportOrchestrator
        from src.memory.store import SessionMemory

        o = SupportOrchestrator()
        r = o.run("What is your return policy?", SessionMemory())
        assert r.response
        print("  [OK] pipeline end-to-end")
        return True
    except Exception as e:
        print(f"  [X] {e}")
        return False


def main():
    print("=" * 50)
    print("DRY RUN")
    print("=" * 50)
    a = test_structure()
    b = test_imports()
    print("=" * 50)
    return 0 if (a and b) else 1


if __name__ == "__main__":
    sys.exit(main())
