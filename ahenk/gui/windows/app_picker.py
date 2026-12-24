"""Uygulama seçici: tek bir masaüstü uygulamasının sesini seçtirir."""

from __future__ import annotations

import contextlib
import threading
import tkinter as tk

from ahenk.audio.devices import device_key, display_input_label
from ahenk.core.i18n import t
from ahenk.gui.paint import conceal, reveal
from ahenk.gui.theme import C, dark_titlebar, px
from ahenk.gui.widgets.app_list import AppPickerList
from ahenk.gui.widgets.controls import FlatButton
from ahenk.gui.win32 import extract_exe_icon_png, place_dialog


class AppPickerMixin:
    """App sınıfının uygulama seçici penceresi."""

    def _open_application_picker(self) -> None:
        if self._application_picker is not None and self._application_picker.winfo_exists():
            self._application_picker.deiconify()
            self._application_picker.lift()
            self._application_picker.focus_set()
            return
        self._drain_window_events()
        pop = tk.Toplevel(self)
        pop.withdraw()
        self._application_picker = pop
        pop.title(t("application_picker_title"))
        pop.configure(bg=C.panel)
        pop.resizable(False, False)
        pop.transient(self)
        dark_titlebar(pop, dark=(self._theme != "light"))
        pop.protocol("WM_DELETE_WINDOW", self._close_application_picker)
        pop.bind("<Escape>", lambda _e: self._close_application_picker())

        main = tk.Frame(pop, bg=C.panel, padx=px(18), pady=px(16))
        main.pack(fill=tk.BOTH, expand=True)
        tk.Label(
            main, text=t("application_picker_title"),
            font=(self.font_ui[0], self.font_ui[1] + 1, "bold"),
            fg=C.text, bg=C.panel, anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            main, text=t("application_picker_description"), font=self.font_ui,
            fg=C.dim, bg=C.panel, anchor="w", justify=tk.LEFT,
        ).pack(fill=tk.X, pady=px((4, 10)))

        list_edge = tk.Frame(main, bg=C.line, bd=0, highlightthickness=0)
        list_edge.pack(fill=tk.BOTH, expand=True)
        self._application_list = AppPickerList(
            list_edge,
            height=min(8, max(4, len(self._applications))),
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
            selectbackground=C.select,
            selectforeground=C.text,
            cursor="hand2",
        )
        self._application_list.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
        self._application_list.bind("<Double-Button-1>", lambda _e: self._select_application())
        self._application_list.bind("<Return>", lambda _e: self._select_application())
        self._application_list.bind("<<ListboxSelect>>", lambda _e: self._update_application_select_state())
        self._fill_application_picker(self._applications)

        actions = tk.Frame(main, bg=C.panel)
        actions.pack(fill=tk.X, pady=px((12, 0)))
        refresh = FlatButton(
            actions, text=t("refresh"), command=self._refresh_application_picker,
            font=self.font_ui, bg=C.panel, fg=C.text,
            activebackground=C.hover, activeforeground=C.text,padx=px(8), pady=px(5),
            cursor="hand2", takefocus=1,
        )
        refresh.pack(side=tk.LEFT)
        cancel = FlatButton(
            actions, text=t("cancel"), command=self._close_application_picker,
            font=self.font_ui, bg=C.panel, fg=C.text,
            activebackground=C.hover, activeforeground=C.text,padx=px(12), pady=px(5),
            cursor="hand2", takefocus=1,
        )
        cancel.pack(side=tk.RIGHT, padx=px((8, 0)))
        self._application_select_btn = FlatButton(
            actions, text=t("application_picker_select"), command=self._select_application,
            font=self.font_ui, bg=C.disabled_bg, fg=C.dim,
            activebackground=C.disabled_bg, activeforeground=C.dim,
            disabledforeground=C.dim,
            padx=px(14), pady=px(5), cursor="arrow", takefocus=1, state=tk.DISABLED,
        )
        self._application_select_btn.pack(side=tk.RIGHT)

        pop.update_idletasks()
        w, h = max(px(360), pop.winfo_reqwidth()), pop.winfo_reqheight()
        place_dialog(pop, self, w, h)
        reveal(pop)
        if self._application_picker is not pop:
            return
        with contextlib.suppress(tk.TclError):
            pop.grab_set()
        if self._application_list.size() and self._application_picker_sources:
            current = self._resolve_input_device()
            index = next(
                (i for i, source in enumerate(self._application_picker_sources)
                 if device_key(source) == device_key(current)), 0,
            )
            self._application_list.selection_set(index)
            self._application_list.activate(index)
            self._application_list.see(index)
            self._update_application_select_state()
            self._application_list.focus_set()
        else:
            cancel.focus_set()

    def _fill_application_picker(self, sources) -> None:
        if self._application_list is None:
            return
        self._application_picker_sources = list(sources)
        rows = [
            (str(source.name), self._app_icons.get(getattr(source, "executable", "") or ""))
            for source in self._application_picker_sources
        ]
        paths = {getattr(source, "executable", "") or "" for source in self._application_picker_sources} - {""}
        self._application_list.replace_items(
            rows or [(t("application_picker_empty"), None)], enabled=bool(rows), icon_space=bool(paths),
        )
        self._update_application_select_state()
        missing = sorted(paths - self._app_icons.keys())
        if missing:
            # Ağ sürücüsündeki veya virüs taramasına takılan bir exe listeyi bekletmesin.
            results = self.log_queue

            def load() -> None:
                for path in missing:
                    results.put(("app_icon", path, extract_exe_icon_png(path)))

            threading.Thread(target=load, name="app-icons", daemon=True).start()

    def _show_application_icon(self, path: str, png_bytes: bytes | None) -> None:
        self._app_icons[path] = png_bytes
        if self._application_list is None or png_bytes is None:
            return
        for index, source in enumerate(self._application_picker_sources):
            if getattr(source, "executable", "") == path:
                self._application_list.set_icon(index, png_bytes)

    def _refresh_application_picker(self) -> None:
        self.refresh_devices(async_scan=True)

    def _update_application_select_state(self) -> None:
        if self._application_select_btn is None:
            return
        selected = bool(
            self._application_list is not None
            and self._application_list.curselection()
            and self._application_picker_sources
        )
        self._application_select_btn.configure(
            state=tk.NORMAL if selected else tk.DISABLED,
            bg=C.fill if selected else C.disabled_bg,
            fg=C.fill_fg if selected else C.dim,
            activebackground=C.fill_hover if selected else C.disabled_bg,
            activeforeground=C.fill_fg if selected else C.dim,
            cursor="hand2" if selected else "arrow",
        )

    def _select_application(self) -> None:
        if self._application_list is None or not self._application_list.curselection():
            return
        index = self._application_list.curselection()[0]
        if index >= len(self._application_picker_sources):
            return
        source = self._application_picker_sources[index]
        self.in_box["values"] = self._visible_input_values(source)
        self.in_var.set(display_input_label(source))
        self._close_application_picker()

    def _close_application_picker(self) -> None:
        pop, self._application_picker = self._application_picker, None
        self._application_list = None
        self._application_select_btn = None
        self._application_picker_sources = []
        if pop is None:
            return
        conceal(pop)
        with contextlib.suppress(tk.TclError):
            pop.grab_release()
        with contextlib.suppress(tk.TclError):
            pop.destroy()

    def _refresh_picker_theme(self) -> None:
        if self._application_picker is not None and self._application_picker.winfo_exists():
            self._application_picker.configure(bg=C.panel)
            dark_titlebar(self._application_picker, dark=(C.current != "light"))
            for child in self._application_picker.winfo_children():
                self._retint_frame(child, bg=C.panel)
            if self._application_list is not None and self._application_list.winfo_exists():
                self._application_list.update_theme()
            self._update_application_select_state()
