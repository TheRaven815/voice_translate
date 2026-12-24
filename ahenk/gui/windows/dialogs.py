"""Ana pencerenin açtığı yan pencereleri bir araya getirir."""

from __future__ import annotations

from ahenk.core.logger import log_ignored
from ahenk.gui.windows.about import AboutMixin
from ahenk.gui.windows.app_picker import AppPickerMixin
from ahenk.gui.windows.history import HistoryMixin
from ahenk.gui.windows.release_notes import ReleaseNotesMixin
from ahenk.gui.windows.updates import UpdatesMixin


class DialogsMixin(AppPickerMixin, UpdatesMixin, ReleaseNotesMixin, AboutMixin, HistoryMixin):
    """App sınıfının yan pencereleri ve hepsine ortak işlemler."""

    def _drain_window_events(self) -> None:
        """Ebeveyn penceredeki bekleyen Unmap/Map olaylarını transient öncesinde boşaltır."""
        try:
            import _tkinter

            flags = _tkinter.DONT_WAIT | _tkinter.WINDOW_EVENTS
            while self.tk.dooneevent(flags):
                pass
        except Exception as exc:
            log_ignored(exc, "drain window events")

    def _refresh_dialog_themes(self) -> None:
        self._refresh_picker_theme()
        self._refresh_about_theme()
        self._refresh_history_theme()
        self._refresh_release_notes_theme()
