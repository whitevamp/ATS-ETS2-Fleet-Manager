import sys

if "--text" in sys.argv or "--version" in sys.argv or "--diagnose" in sys.argv:
    if "--text" in sys.argv:
        sys.argv.remove("--text")
    from .cli import main     # --version and --diagnose print and quit, no window
else:
    from .gui import main

sys.exit(main())
