"""Transkript bölmeleri, cümle ayırma, geçmiş kaydı ve dışa aktarma."""

from __future__ import annotations

import contextlib
import re
import tempfile
import threading
import time
import tkinter as tk
from functools import partial
from pathlib import Path

from ahenk.core.i18n import t
from ahenk.core.languages import LANGS, canonical_name, is_rtl, source_code
from ahenk.core.logger import append_history, clear_history, load_recent_history, log_exception, log_ignored
from ahenk.gui.paint import steadily
from ahenk.gui.theme import C, px
from ahenk.gui.widgets.controls import FlatButton, make_text_readonly
from ahenk.gui.widgets.search_bar import TranscriptSearchBar
from ahenk.translation.export import (
    TranscriptItem,
    export_bilingual_srt,
    export_jsonl,
    export_srt,
    export_txt,
    export_vtt,
    read_items,
    write_items,
)


def _history_worker(jobs, results):
    # Okuma ve temizleme, daha önce sıraya giren yazmaları geçemez.
    while True:
        job = jobs.get()
        try:
            if job is None:
                return
            action, *args = job
            if action == "load":
                request, limit = args
                results.put(("history_loaded", request, load_recent_history(limit=limit)))
            elif action == "clear":
                results.put(("history_cleared", clear_history()))
            else:
                heard, trans, src, dst, timestamp = args
                append_history(heard, trans, src=src, dst=dst, timestamp=timestamp)
        except Exception as exc:
            log_exception(exc, "History error")
            if action == "clear":
                results.put(("history_cleared", False))
            elif action == "load":
                results.put(("history_loaded", request, None))
        finally:
            jobs.task_done()


class TranscriptMixin:
    """App sınıfının parçası."""

    MAX_PANE_LINES = 2000
    PANE_TRIM_BATCH = 200
    MAX_TRANSCRIPT_ITEMS = 5000
    TRANSCRIPT_SPILL_BATCH = 1000
    TRANSCRIPT_IDLE_S = 2.0
    TRANSCRIPT_SEGMENT_S = 6.0
    TRANSCRIPT_SEGMENT_CHARS = 160
    HISTORY_PAIR_WAIT_S = 3.0
    _TRANSCRIPT_EVENTS = frozenset({"heard", "trans", "heard_end", "trans_end", "transcript_boundary"})
    _SENTENCE_END = re.compile(r"[.!?…。！？]+[\"'”’»)]*(?=\s)|[。！？]+|\n+")

    def _pane(self, parent: tk.Frame) -> tk.Text:
        text = tk.Text(
            parent,
            wrap=tk.WORD,
            font=self.font_body,
            bg=C.bg,
            fg=C.text,
            insertbackground=C.text,
            selectbackground=C.select,
            selectforeground=C.text,
            inactiveselectbackground=C.select,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=px(16),
            pady=px(4),
            spacing1=1,
            spacing3=px(8),
            cursor="arrow",
            takefocus=0,
        )
        text.grid(row=0, column=0, sticky="nsew")
        text._follows, text._seen_size = True, None  # Canlı akışın sonunda mı; son yerleşen boyut.
        text.configure(yscrollcommand=lambda first, last, w=text: self._on_pane_yscroll(w, first, last))
        text.bind("<Configure>", lambda event, w=text: self._on_pane_configure(w, event))
        text.tag_configure("body", foreground=C.text)
        text.tag_configure("rtl", justify="right")
        text.tag_configure("ltr", justify="left")
        TranscriptSearchBar.style_text_tags(text)
        make_text_readonly(text)
        self._bind_zoom(text)

        pill_edge = tk.Frame(parent, bg=C.accent, bd=0, highlightthickness=0)
        pill_btn = FlatButton(
            pill_edge,
            text=t("jump_to_live"),
            command=lambda w=text: self._jump_to_live(w),
            font=self.font_ui,
            bg=C.panel,
            fg=C.accent,
            activebackground=C.hover,
            activeforeground=C.text,
            padx=px(10),
            pady=px(3),
            cursor="hand2",
            takefocus=1,
        )
        pill_btn.pack(padx=1, pady=1)
        pill_btn.bind("<Enter>", lambda _e, b=pill_btn: b.configure(bg=C.hover, fg=C.text))
        pill_btn.bind("<Leave>", lambda _e, b=pill_btn: b.configure(bg=C.panel, fg=C.accent))
        pill_btn._edge = pill_edge
        self._jump_pills[text] = pill_btn
        return text

    @steadily
    def _toggle_find_bar(self, _event=None):
        if self._find_bar is None:
            return None
        return self._find_bar.toggle()

    @steadily
    def _on_main_find_hide(self) -> None:
        if self._find_bar is not None and self._find_bar.winfo_exists():
            self._find_bar.grid_remove()
            with contextlib.suppress(tk.TclError):
                self.focus_set()

    @staticmethod
    def _is_pane_pinned(widget: tk.Text) -> bool:
        try:
            if widget.winfo_height() <= 1:
                return widget._follows
            return float(widget.yview()[1]) >= 0.98
        except (tk.TclError, IndexError, TypeError, ValueError):
            return True

    def _on_pane_configure(self, widget: tk.Text, event) -> None:
        """Pencere boyutlanınca canlı akışın sonu görünür kalır."""
        if event.height <= 1:
            return
        widget._seen_size = (event.width, event.height)
        if widget._follows:
            with contextlib.suppress(tk.TclError):
                widget.see(tk.END)

    def _on_pane_yscroll(self, widget: tk.Text, _first, last) -> None:
        try:
            at_end = float(last) >= 0.98
            # Boyut değiştiği için oluşan kayma, kullanıcının kaydırması sayılmaz.
            if widget._seen_size == (widget.winfo_width(), widget.winfo_height()):
                widget._follows = at_end
            if at_end:
                self._hide_jump_pill(widget)
        except (TypeError, ValueError):
            pass

    def _show_jump_pill(self, widget: tk.Text) -> None:
        pill = self._jump_pills.get(widget)
        if pill is None:
            return
        edge = getattr(pill, "_edge", None)
        if edge is not None and edge.winfo_exists() and not edge.place_info():
            edge.place(relx=1.0, rely=1.0, x=-px(14), y=-px(10), anchor="se")
            edge.lift()

    def _hide_jump_pill(self, widget: tk.Text) -> None:
        pill = self._jump_pills.get(widget)
        if pill is None:
            return
        edge = getattr(pill, "_edge", None)
        if edge is not None and edge.winfo_exists() and edge.place_info():
            edge.place_forget()

    def _jump_to_live(self, widget: tk.Text) -> None:
        with contextlib.suppress(tk.TclError):
            widget.see(tk.END)
        self._hide_jump_pill(widget)

    def _queue_history(self, *job) -> None:
        self._history_write_q.put(job)
        if self._history_writer is None or not self._history_writer.is_alive():
            self._history_writer = threading.Thread(
                target=_history_worker, args=(self._history_write_q, self.log_queue),
                name="ahenk-history", daemon=True,
            )
            self._history_writer.start()

    def _finish_history(self) -> None:
        if self.save_history:
            self._flush_history(time.time(), force=True)
        if self._history_writer is not None:
            self._history_write_q.put(None)
            self._history_writer.join(timeout=2.0)
            self._history_writer = None

    def _flush_history(self, now: float, *, force: bool = False) -> None:
        while self._history_trans:
            item, src, dst = self._history_trans[0]
            start = item.timestamp
            while self._history_heard and (
                self._history_heard[0].timestamp + self._history_heard[0].duration_s < start - 15.0
            ):
                self._history_heard.popleft()
            heard = self._history_heard[0] if self._history_heard else None
            if heard is not None and heard.timestamp <= start + item.duration_s + self.HISTORY_PAIR_WAIT_S:
                if len(self._history_trans) >= 2:
                    next_start = self._history_trans[1][0].timestamp
                    if heard.timestamp >= next_start - 1.0 and abs(heard.timestamp - next_start) < abs(
                        heard.timestamp - start
                    ):
                        heard = None
                if heard is not None:
                    self._history_heard.popleft()
            else:
                if not force and now < start + item.duration_s + self.HISTORY_PAIR_WAIT_S:
                    break
                heard = None
            if heard is not None and force and len(self._history_trans) == 1:
                heard_parts = [heard.text.strip()]
                while self._history_heard and (
                    self._history_heard[0].timestamp <= start + item.duration_s + self.HISTORY_PAIR_WAIT_S
                ):
                    extra = self._history_heard.popleft().text.strip()
                    if extra:
                        heard_parts.append(extra)
                heard_text = " ".join(part for part in heard_parts if part)
            else:
                heard_text = heard.text if heard else ""
            self._history_trans.popleft()
            self._queue_history("write", heard_text, item.text, src, dst, start)

    def _write_pane(self, widget, text: str):
        pinned = self._is_pane_pinned(widget)
        # Akış en alttayken eski seçim gri blok gibi görünmesin diye kaldır;
        # yukarı kaydırıp metin seçen kullanıcının seçimini ise koru.
        if pinned and widget.tag_ranges("sel"):
            widget.tag_remove("sel", "1.0", tk.END)
        lang = self.src_var.get() if widget is self.heard else self.dst_var.get()
        tag = "rtl" if is_rtl(lang) else "ltr"
        widget.insert(tk.END, text, ("body", tag))
        line_count = int(widget.index("end-1c").split(".")[0])
        if line_count > self.MAX_PANE_LINES:
            trim = max(1, line_count - self.MAX_PANE_LINES + self.PANE_TRIM_BATCH)
            if not pinned:
                top_line = int(widget.index("@0,0").split(".")[0])
                widget.delete("1.0", f"{trim + 1}.0")
                widget.yview(f"{max(1, top_line - trim)}.0")
            else:
                widget.delete("1.0", f"{trim + 1}.0")
        if pinned:
            widget.see(tk.END)
            self._hide_jump_pill(widget)
        elif text.strip():
            self._show_jump_pill(widget)
        if self._find_bar is not None and self._find_bar.is_open:
            self._find_bar.schedule_refresh()
        if widget is self.trans:
            self._extend_overlay(text)

    def _append_transcript_item(self, item: TranscriptItem) -> None:
        self.transcript_items.append(item)
        if len(self.transcript_items) <= self.MAX_TRANSCRIPT_ITEMS:
            return
        batch = min(self.TRANSCRIPT_SPILL_BATCH, max(1, self.MAX_TRANSCRIPT_ITEMS // 2))
        spill_count = max(1, len(self.transcript_items) - self.MAX_TRANSCRIPT_ITEMS + batch)
        spill_count = min(spill_count, len(self.transcript_items))
        to_spill = self.transcript_items[:spill_count]
        del self.transcript_items[:spill_count]
        if self._transcript_spill_path is None:
            with tempfile.NamedTemporaryFile(prefix="ahenk_spill_", suffix=".jsonl", delete=False) as tmp:
                self._transcript_spill_path = Path(tmp.name)
        write_items(self._transcript_spill_path, to_spill, append=True)

    def _queue_loop_message(self, msg) -> None:
        # Arayüz kuyruğu boşalırken değil, parça geldiğinde zaman damgası koy.
        if isinstance(msg, tuple) and msg and msg[0] in self._TRANSCRIPT_EVENTS:
            self.log_queue.put((msg[0], msg[1] if len(msg) > 1 else "", time.time()))
        else:
            self.log_queue.put(msg)

    def _flush_panes(self) -> None:
        batch, self._pane_batch = self._pane_batch, None
        if batch:
            for widget, parts in batch.items():
                self._write_pane(widget, "".join(parts))

    def _handle_transcript_message(self, msg) -> bool:
        if not isinstance(msg, tuple) or not msg:
            return False
        kind = msg[0]
        if kind not in self._TRANSCRIPT_EVENTS:
            return False
        if self._pane_batch is None:
            self._pane_batch = {}
        timestamp = msg[2] if len(msg) > 2 else time.time()
        if kind == "transcript_boundary":
            self._finish_transcripts(timestamp)
            self._detected_source_code = None
        elif kind.endswith("_end"):
            self._finish_transcript(kind.removesuffix("_end"), timestamp)
        else:
            self._append_live_transcript(kind, msg[1], timestamp)
        return True

    def _pending_transcript_item(self, stream: str, now: float) -> TranscriptItem | None:
        text = getattr(self, f"_curr_{stream}_buf").strip()
        if not text:
            return None
        start = getattr(self, f"_curr_{stream}_start")
        if start is None:
            start = now
        end = self._transcript_last.get(stream, start)
        return TranscriptItem(start, stream, text, max(1.2, end - start))

    def _finish_transcript(self, stream: str, now: float, *, flush: bool = True) -> None:
        item = self._pending_transcript_item(stream, now)
        setattr(self, f"_curr_{stream}_buf", "")
        setattr(self, f"_curr_{stream}_start", None)
        self._transcript_last.pop(stream, None)
        if item is None:
            return
        self._append_transcript_item(item)
        self._emit_pane_text(stream, "\n")
        if not self.save_history or item.timestamp < self._history_cutoff:
            return
        if stream == "heard":
            self._history_heard.append(item)
        else:
            loop_kwargs = getattr(self, "_loop_kwargs", {})
            src = loop_kwargs.get("src") or self._detected_source_code or source_code(canonical_name(self.src_var.get())) or "auto"
            dst = loop_kwargs.get("dst") or LANGS.get(canonical_name(self.dst_var.get()), self.dst_var.get())
            self._history_trans.append((item, src, dst))
        if flush:
            self._flush_history(now)

    def _emit_pane_text(self, stream: str, text: str) -> None:
        widget = getattr(self, stream)
        if self._pane_batch is not None:
            self._pane_batch.setdefault(widget, []).append(text)
        else:
            self._write_pane(widget, text)

    def _append_live_transcript(self, stream: str, text: str, timestamp: float) -> None:
        buf_attr, start_attr = f"_curr_{stream}_buf", f"_curr_{stream}_start"
        last = self._transcript_last.get(stream)
        start = getattr(self, start_attr)
        if (last is not None and timestamp - last >= self.TRANSCRIPT_IDLE_S) or (
            start is not None and timestamp - start >= self.TRANSCRIPT_SEGMENT_S
        ):
            self._finish_transcript(stream, timestamp)
        while text:
            buf = getattr(self, buf_attr)
            if not buf:
                text = text.lstrip()
                if not text:
                    break
                setattr(self, start_attr, timestamp)
            combined = buf + text
            boundary = self._SENTENCE_END.search(combined, len(buf.rstrip(".!?…\"'”’»)。！？")))
            cut = boundary.end() if boundary else len(combined)
            if cut > self.TRANSCRIPT_SEGMENT_CHARS:
                # Uzunluk sınırında mümkünse kelimeyi bölme.
                space = combined.rfind(" ", len(buf), self.TRANSCRIPT_SEGMENT_CHARS + 1)
                cut = space if space > 0 else self.TRANSCRIPT_SEGMENT_CHARS
            take = max(0, cut - len(buf))
            if take:
                setattr(self, buf_attr, combined[:cut])
                self._transcript_last[stream] = timestamp
                self._emit_pane_text(stream, text[:take].rstrip("\r\n"))
            if boundary or cut < len(combined):
                self._finish_transcript(stream, timestamp)
            text = text[take:]

    def _finish_idle_transcripts(self, now: float) -> None:
        for stream in ("heard", "trans"):
            last = self._transcript_last.get(stream)
            if last is not None and now - last >= self.TRANSCRIPT_IDLE_S:
                self._finish_transcript(stream, now)

    def _finish_transcripts(self, now: float) -> None:
        self._finish_transcript("heard", now, flush=False)
        self._finish_transcript("trans", now, flush=False)
        self._flush_history(now, force=True)
        self._history_heard.clear()

    def _load_spilled_transcript_items(self) -> list[TranscriptItem]:
        if self._transcript_spill_path is None or not self._transcript_spill_path.is_file():
            return []
        try:
            return read_items(self._transcript_spill_path)
        except (OSError, ValueError) as exc:
            log_ignored(exc, "read transcript overflow")
            return []

    def _remove_transcript_spill(self) -> None:
        path, self._transcript_spill_path = self._transcript_spill_path, None
        if path is not None:
            path.unlink(missing_ok=True)

    def _color_detected_label(self) -> None:
        """Sığmayan etiketi yarım harf göstermek yerine görünmez yapar."""
        label = self.detected_lbl
        label.configure(fg=C.dim if label.winfo_width() >= label.winfo_reqwidth() else C.bg)

    def _clear_pane(self, widget):
        widget.delete("1.0", tk.END)
        self._hide_jump_pill(widget)
        target_stream = None
        if widget is self.heard:
            target_stream = "heard"
            self.detected_lbl.configure(text="")
            self._curr_heard_buf = ""
            self._curr_heard_start = None
            self._history_heard.clear()
            self.transcript_items = [it for it in self.transcript_items if it.stream != "heard"]
        elif widget is self.trans:
            target_stream = "trans"
            self._curr_trans_buf = ""
            self._curr_trans_start = None
            if self._overlay is not None and self._overlay.winfo_exists():
                self._overlay_text = ""
                self._overlay_widths = None
                self.overlay_label.configure(text="...")
            self.transcript_items = [it for it in self.transcript_items if it.stream != "trans"]
        if target_stream is not None:
            self._transcript_last.pop(target_stream, None)
        spill_path = self._transcript_spill_path
        if target_stream is not None and spill_path is not None and spill_path.is_file():
            kept = [
                it for it in self._load_spilled_transcript_items()
                if it.stream != target_stream
            ]
            if kept:
                write_items(spill_path, kept)
            else:
                with contextlib.suppress(OSError):
                    spill_path.unlink(missing_ok=True)
                self._transcript_spill_path = None
        if self._find_bar is not None and self._find_bar.is_open:
            self._find_bar.refresh(scroll=False)
        if (
            not self.transcript_items
            and not self._load_spilled_transcript_items()
            and (self.worker is None or not self.worker.is_alive())
        ):
            self._timeline_start_time = None

    def _copy_pane(self, pane: tk.Text):
        content = pane.get("1.0", "end-1c").strip()
        if content:
            self.clipboard_clear()
            self.clipboard_append(content)
            self._append(f"[bilgi] {t('copied')}\n")

    def _get_export_items(self) -> list[TranscriptItem]:
        items = self._load_spilled_transcript_items() + list(getattr(self, "transcript_items", []))
        now = time.time()
        for stream in ("heard", "trans"):
            item = self._pending_transcript_item(stream, now)
            if item is not None:
                items.append(item)
        if not items:
            base = self._timeline_start_time or self.session_start_time or now
            for stream in ("heard", "trans"):
                lines = getattr(self, stream).get("1.0", "end-1c").splitlines()
                for idx, line in enumerate(line.strip() for line in lines if line.strip()):
                    items.append(TranscriptItem(base + 3.0 * idx, stream, line))
        return sorted(items, key=lambda item: item.timestamp)

    def _export_transcripts(self) -> None:
        from tkinter import filedialog
        items = self._get_export_items()
        if not items:
            self._append(f"[bilgi] {t('export_empty')}\n")
            return

        selected_type = tk.StringVar(master=self, value="")
        try:
            file_path = filedialog.asksaveasfilename(
                parent=self,
                title=t("export_dialog_title"),
                defaultextension=".txt",
                typevariable=selected_type,
                filetypes=[
                    (t("filetype_txt"), "*.txt"),
                    (t("filetype_srt"), "*.srt"),
                    (t("filetype_bilingual_srt"), "*.bilingual.srt"),
                    (t("filetype_vtt"), "*.vtt"),
                    (t("filetype_jsonl"), "*.jsonl"),
                ],
            )
            chosen_filter = selected_type.get()
        finally:
            selected_type = None  # type: ignore[assignment]
        if not file_path:
            return
        session_base = self._timeline_start_time or self.session_start_time
        lower = file_path.lower()
        if lower.endswith(".bilingual.srt") or (
            lower.endswith(".srt") and chosen_filter == t("filetype_bilingual_srt")
        ):
            render = partial(export_bilingual_srt, items, session_start=session_base)
        elif lower.endswith(".srt"):
            render = partial(export_srt, items, session_start=session_base)
        elif lower.endswith(".vtt"):
            render = partial(
                export_vtt, items, session_start=session_base, bilingual=lower.endswith(".bilingual.vtt"),
            )
        elif lower.endswith(".jsonl"):
            render = partial(export_jsonl, items)
        else:
            render = partial(export_txt, items)
        results = self.log_queue

        def _write() -> None:
            try:
                Path(file_path).write_text(render(), encoding="utf-8")
                results.put(f"[bilgi] {t('exported')} {file_path}\n")
            except Exception as exc:
                results.put(f"[hata] {t('export_failed').format(error=exc)}\n")

        # Daemon değil: pencere hemen kapatılsa da dosya yarım kalmaz.
        self._export_thread = threading.Thread(target=_write, name="export")
        self._export_thread.start()

    def _bind_zoom(self, widget: tk.Text) -> None:
        def _on_wheel(e):
            if getattr(e, "state", 0) & 0x4:
                if e.delta > 0:
                    self._adjust_font_size(1)
                elif e.delta < 0:
                    self._adjust_font_size(-1)
                return "break"
        widget.bind("<MouseWheel>", _on_wheel)

    def _adjust_font_size(self, delta: int) -> None:
        self._set_font_size(max(8, min(32, self.font_body[1] + delta)))
        self._save_user_prefs()

    def _set_font_size(self, size: int) -> None:
        self.font_body = (self.font_body[0], size)
        self.heard.configure(font=self.font_body)
        self.trans.configure(font=self.font_body)
