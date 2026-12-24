"""Arayüz testleri: pencereler görünmez ve ekran dışında açılır."""

import tkinter as tk

import pytest

from ahenk.gui.app import App

# Tk pencereyi ekran boyutunda sınırlar; testler küçük ekranda da aynı sonucu versin.
MAX_SIZE = (4000, 3000)


@pytest.fixture(autouse=True)
def hide_test_windows(tmp_path, monkeypatch):
    monkeypatch.setenv("AHENK_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setattr("ahenk.core.logger.config_dir", lambda: tmp_path)
    monkeypatch.setattr("ahenk.core.config.load_dotenv", lambda: None)
    tk_init = tk.Tk.__init__
    app_init = App.__init__
    toplevel_init = tk.Toplevel.__init__

    def hidden_tk_init(self, *args, **kwargs):
        for attempt in range(3):
            try:
                tk_init(self, *args, **kwargs)
                break
            except tk.TclError:
                if attempt == 2:
                    raise
                import time
                time.sleep(0.05)
        try:
            self.attributes("-toolwindow", True)
            self.attributes("-alpha", 0.0)
            self.geometry("+25000+25000")
        except tk.TclError:
            pass

    def hidden_app_init(self, *args, **kwargs):
        app_init(self, *args, **kwargs)
        self.maxsize(*MAX_SIZE)
        try:
            self.attributes("-toolwindow", True)
            self.attributes("-alpha", 0.0)
            self.geometry("+25000+25000")
        except tk.TclError:
            pass
        self.deiconify()

    def hidden_toplevel_init(self, *args, **kwargs):
        toplevel_init(self, *args, **kwargs)
        self.maxsize(*MAX_SIZE)
        try:
            self.attributes("-toolwindow", True)
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.withdraw()
        self.deiconify()
    monkeypatch.setattr(tk.Tk, "__init__", hidden_tk_init)
    monkeypatch.setattr(App, "__init__", hidden_app_init)
    monkeypatch.setattr(tk.Toplevel, "__init__", hidden_toplevel_init)


@pytest.fixture
def full_hd(monkeypatch):
    """Pencere sığdırma, testin çalıştığı ekrana bağlı olmasın."""
    monkeypatch.setattr("ahenk.gui.win32._monitor_work_area", lambda x, y: (0, 0, 1920, 1040))
