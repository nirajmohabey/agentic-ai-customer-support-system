"""Quick setup verification for the deterministic decision system."""
import os
import sys


def check_dependencies():
    print("Checking dependencies...")
    required = [
        "fastapi",
        "pydantic",
        "pandas",
    ]
    missing = []
    for package in required:
        try:
            __import__(package)
            print(f"  [OK] {package}")
        except ImportError:
            print(f"  [X] {package} - MISSING")
            missing.append(package)
    if missing:
        print("\nRun: pip install -r requirements.txt")
        return False
    return True


def check_data_files():
    print("\nChecking data files...")
    ok = True
    for f in ("data/faq.csv", "data/customers.json", "data/orders.json"):
        if os.path.exists(f):
            print(f"  [OK] {f}")
        else:
            print(f"  [X] {f}")
            ok = False
    return ok


def main():
    print("=" * 50)
    print("Agentic AI Customer Support — Setup Check")
    print("=" * 50)
    a = check_dependencies()
    b = check_data_files()
    print("\n" + "=" * 50)
    if a and b:
        print("[OK] Ready. Run: python run_system.py \"your question\"")
        print("     API: python api.py")
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
