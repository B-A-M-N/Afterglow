"""The host's window and its controller.

`controller` holds the decisions and is tested without a display. `web` is the
local browser host console over them; it runs only on 127.0.0.1.
"""
from .controller import (  # noqa: F401
    LibraryItem, Wizard, WizardError, WizardState, VIDEO_EXTENSIONS)