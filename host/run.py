"""Root-owned entry point; isolated Python ignores caller PYTHONPATH/user site."""

import sys

sys.path.insert(0, "/usr/local/lib/plpower-host")
from plpower.host_service import main

raise SystemExit(main())
