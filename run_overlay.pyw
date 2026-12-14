"""Start the overlay without a console window (double-click on Windows).

The Python that opens .pyw files needs PySide6 installed. To use the project's
virtual environment instead, run:  .venv\\Scripts\\pythonw.exe run_overlay.pyw
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from btd6_overlay.app import main  # noqa: E402

sys.exit(main())
