import sys

if "--text" in sys.argv:
    sys.argv.remove("--text")
    from .cli import main
else:
    from .gui import main

sys.exit(main())
