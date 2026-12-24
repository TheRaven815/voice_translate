"""Transkript, dışa aktarma ve geçmiş."""


import pytest

from ahenk.core import config
from ahenk.gui.app import App
from ahenk.gui.theme import C
from support import drain_messages, wait_for_history


def test_live_batch_preserves_order_and_coalesces_paint_and_find(monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        app.PUMP_BATCH = 4
        app.PUMP_BUDGET_S = 5
        app._toggle_find_bar()
        bar = app._find_bar
        bar.query_var.set("-test")
        paint = Mock(wraps=app._write_pane)
        search = Mock(wraps=bar.refresh)
        monkeypatch.setattr(app, "_write_pane", paint)
        monkeypatch.setattr(bar, "refresh", search)
        for part in ["-te", "st ", "-te", "st", " -test"]:
            app.log_queue.put(("trans", part))
        app.log_queue.put(("trans_end",))
        app._pump_log()
        assert app.log_queue.qsize() == 2
        assert paint.call_count == 1
        timer = bar._refresh_id
        assert timer is not None
        app._pump_log()
        assert paint.call_count == 2
        assert app.trans.get("1.0", "end-1c") == "-test -test -test\n"
        assert app.transcript_items[-1].text == "-test -test -test"
        assert bar._refresh_id == timer and not search.called
        bar.next_match()
        assert search.call_count == 1 and bar._refresh_id is None
        assert bar.count_lbl.cget("text") == "2/3"
        app._write_pane(app.trans, "-test")
        bar.close()
        assert bar._refresh_id is None
    finally:
        app.destroy()


def test_transcript_chunks_become_plain_text():
    app = App()
    try:
        app.log_queue.put(("heard", "Onlar da dedi ki, gördüğün gibi"))
        app.log_queue.put(("heard", " başka bir sorun kalmış mıydı?"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "They also asked if anything else remained."))
        app._pump_log()
        heard = app.heard.get("1.0", "end")
        trans = app.trans.get("1.0", "end")
        assert "Onlar da dedi ki, gördüğün gibi başka bir sorun kalmış mıydı?" in heard
        assert "[duyulan]" not in heard
        assert "They also asked if anything else remained." in trans
        assert "[çeviri]" not in trans
    finally:
        app.destroy()


def test_pane_copy_and_clear():
    app = App()
    try:
        app._write_pane(app.heard, "Test heard audio")
        app._write_pane(app.trans, "Test çeviri metni")
        assert "Test heard audio" in app.heard.get("1.0", "end")
        assert "Test çeviri metni" in app.trans.get("1.0", "end")

        app._copy_pane(app.trans)
        assert app.clipboard_get() == "Test çeviri metni"

        app._clear_pane(app.trans)
        assert app.trans.get("1.0", "end").strip() == ""
    finally:
        app.destroy()


def test_export_includes_pending_buffer_and_flushes_on_stop(tmp_path, monkeypatch):
    """H06: Tamamlanmamış tampon metni dışa aktarmada kaybolmamalı, stopta aktarılmalı."""
    app = App()
    try:
        from ahenk.translation.export import TranscriptItem
        app.transcript_items = [
            TranscriptItem(timestamp=100.0, stream="heard", text="Birinci cümle"),
            TranscriptItem(timestamp=101.0, stream="trans", text="First sentence"),
        ]
        app._curr_heard_buf = "İkinci tamamlanmamış cümle"
        app._curr_trans_buf = "Second incomplete sentence"

        # Canlı oturum sırasında dışa aktarma kontrolü
        items = app._get_export_items()
        texts = [it.text for it in items]
        assert "Birinci cümle" in texts
        assert "First sentence" in texts
        assert "İkinci tamamlanmamış cümle" in texts
        assert "Second incomplete sentence" in texts

        # Dosyaya dışa aktarımı test et
        out_file = tmp_path / "export_test_h06.txt"
        monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", lambda **kw: str(out_file))
        app._export_transcripts()
        app._export_thread.join()
        content = out_file.read_text(encoding="utf-8")
        assert "Birinci cümle" in content
        assert "İkinci tamamlanmamış cümle" in content

        # Oturum durduğunda tampon transcript_items'a flush edilmeli ve tampon temizlenmeli
        app._session_id = 1
        app.log_queue.put(("__stopped__", 1))
        while not app.log_queue.empty():  # Dışa aktarma iletisi de kuyrukta.
            app._pump_log()

        assert app._curr_heard_buf == ""
        assert app._curr_trans_buf == ""
        saved_texts = [it.text for it in app.transcript_items]
        assert "İkinci tamamlanmamış cümle" in saved_texts
        assert "Second incomplete sentence" in saved_texts

        # Stop sonrası dışa aktarımda tekrar (duplikasyon) olmamalı
        items_after_stop = app._get_export_items()
        assert len(items_after_stop) == 4
    finally:
        app.destroy()


def test_continuous_stream_exports_separate_timed_subtitles(tmp_path, monkeypatch):
    app = App()
    try:
        app.save_history = False
        app._timeline_start_time = 100.0
        # Arayüz tek seferde boşaltsa da worker'ın zaman damgaları korunur.
        app.log_queue.put(("trans", "İlk", 101.0))
        app.log_queue.put(("trans", " cümle. İkinci cümle!", 102.3))
        app.log_queue.put(("trans", "Noktasız son bölüm", 109.0))
        app._pump_log()
        for suffix in ("srt", "bilingual.srt", "vtt"):
            path = tmp_path / f"akış.{suffix}"
            monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", lambda *, _path=path, **kw: str(_path))
            app._export_transcripts()
            app._export_thread.join()
            content = path.read_text(encoding="utf-8").replace(",", ".")
            assert "00:00:01.000 --> 00:00:02.300\nİlk cümle." in content
            assert "00:00:02.300 --> 00:00:03.500\nİkinci cümle!" in content
            assert "00:00:09.000 --> 00:00:10.200\nNoktasız son bölüm" in content
    finally:
        app.destroy()


def test_continuous_stream_breaks_long_unpunctuated_speech():
    app = App()
    try:
        app.save_history = False
        for i in range(8):
            app.log_queue.put(("trans", " Kelime", 101.0 + i))
        app.log_queue.put(("trans", " sözcük" * 50, 108.2))
        app._pump_log()
        items = app._get_export_items()
        assert items[0].timestamp == 101.0
        assert items[0].duration_s == 5.0
        assert items[1].timestamp == 107.0
        assert all(len(item.text) <= app.TRANSCRIPT_SEGMENT_CHARS for item in items)
        assert " ".join(item.text for item in items).split() == ["Kelime"] * 8 + ["sözcük"] * 50
    finally:
        app.destroy()


def test_h08_srt_export_preserves_timeline_base_after_stop():
    """H08: Durdurma sonrasında SRT zaman tabanı sıfırlanmamalı; oturum başı referans kalmalı."""
    app = App()
    try:
        from ahenk.translation.export import TranscriptItem, export_srt
        # Oturum t0 = 100.0'da başladı
        app._timeline_start_time = 100.0
        app.session_start_time = 100.0
        # t0 + 10 saniye sonra çeviri geldi
        app.transcript_items.append(TranscriptItem(timestamp=110.0, stream="trans", text="Zaman testi"))

        # Kullanıcı durdurdu
        app.stop()
        assert app.session_start_time is None
        assert app._timeline_start_time == 100.0

        # Dışa aktarılan SRT başlangıcı 00:00:10 olmalı, 00:00:00'a kaymamalı
        items = app._get_export_items()
        srt = export_srt(items, session_start=app._timeline_start_time)
        assert "00:00:10,000 --> 00:00:13,000" in srt
    finally:
        app.destroy()


def test_h10_clear_pane_clears_transcript_items_and_buffers():
    """H10: Temizle butonu hem Text widget'ını hem de ilgili kayıt ve tamponları silmeli."""
    app = App()
    try:
        from ahenk.translation.export import TranscriptItem
        app.transcript_items = [
            TranscriptItem(timestamp=1.0, stream="heard", text="Duyulan 1"),
            TranscriptItem(timestamp=2.0, stream="trans", text="Çeviri 1"),
        ]
        app._curr_heard_buf = "Bekleyen duyulan"
        app._curr_trans_buf = "Bekleyen çeviri"
        app.heard.insert("end", "Duyulan 1\n")
        app.trans.insert("end", "Çeviri 1\n")

        # Heard temizle
        app._clear_pane(app.heard)
        assert app.heard.get("1.0", "end-1c") == ""
        assert app._curr_heard_buf == ""
        assert len(app.transcript_items) == 1
        assert app.transcript_items[0].stream == "trans"

        # Trans temizle
        app._clear_pane(app.trans)
        assert app.trans.get("1.0", "end-1c") == ""
        assert app._curr_trans_buf == ""
        assert len(app.transcript_items) == 0
    finally:
        app.destroy()


def test_h11_lock_text_allows_navigation_and_shortcuts():
    """H11: Transkript gezinme, seçme, kopyalama ve uygulama kısayollarını geçirir, düzenlenemez."""
    app = App()
    try:
        fired = []
        for sequence in ("<Control-o>", "<Control-t>", "<Control-Return>", "<F5>"):
            app.bind(sequence, lambda _e, s=sequence: fired.append(s))
        for w in (app.trans, app.heard, app.log):
            fired.clear()
            w.delete("1.0", "end")
            w.insert("1.0", "bir iki\nüç dört")
            w.focus_force()
            app.update()
            w.mark_set("insert", "1.3")
            w.tag_add("sel", "1.0", "1.3")
            before = w.get("1.0", "end")
            for key in (
                "a", "Return", "BackSpace", "Delete", "Insert", "Control-o", "Control-t", "Control-d", "Control-k",
                "Control-h", "Control-i", "Control-v", "Control-x", "Control-y", "Control-z", "Control-BackSpace",
                "Control-Delete", "Control-Return", "Shift-Insert", "Shift-Delete", "F5",
            ):
                w.event_generate(f"<{key}>")
            for virtual in ("Cut", "Paste", "PasteSelection", "Clear", "Undo", "Redo"):
                w.event_generate(f"<<{virtual}>>")
            app.update()
            assert w.get("1.0", "end") == before
            assert fired == ["<Control-o>", "<Control-t>", "<Control-Return>", "<F5>"]

            w.focus_force()
            w.event_generate("<Control-Home>")
            w.event_generate("<Right>")
            assert w.index("insert") == "1.1"
            w.event_generate("<<SelectAll>>")
            app.clipboard_clear()
            w.event_generate("<<Copy>>")
            assert app.clipboard_get().strip() == "bir iki\nüç dört"
    finally:
        app.destroy()


def test_history_pairing_viewer_toggle_and_clear(tmp_path, monkeypatch):
    from ahenk.core import logger

    monkeypatch.setattr(logger, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    monkeypatch.setattr(App, "PUMP_BATCH", 2)
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *_a, **_k: True)

    app = App()
    try:
        # Varsayılan olarak geçmiş kaydı kapalı gelmeli ve diske yazmamalı
        assert app.save_history is False
        app.log_queue.put(("heard", "Should not save"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "Kaydedilmemeli"))
        app.log_queue.put(("__stopped__", app._session_id))
        drain_messages(app)
        app._history_write_q.join()
        assert logger.load_recent_history(limit=10) == []

        # Ayarlardan konuşma geçmişi kaydını aç
        app._open_settings()
        app._switch_settings_tab("translation")
        assert app._save_history_var.get() is False
        app._save_history_toggle.invoke()
        assert app.save_history is True
        assert config.load().save_history is True

        # Ardışık cümleler: heard+trans, trans-önce+bölgesel dil kodu, trans-yalnız, çoklu heard
        app.log_queue.put(("heard", "First English sentence"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "İlk Türkçe cümle"))
        app.log_queue.put(("trans_end",))

        app.log_queue.put(("detected_src", "en-US"))
        app.log_queue.put(("trans", "İkinci Türkçe cümle"))
        app.log_queue.put(("trans_end",))
        # Çeviri önce gelirse kaynak metni bekle.
        drain_messages(app)
        app.log_queue.put(("heard", "Second English sentence"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "Kaynak metni olmayan kayıt"))
        app.log_queue.put(("__stopped__", app._session_id))
        drain_messages(app)

        # Çok parçalı duyulan metin tek çeviri ile kapatıldığında birleşmeli
        app.log_queue.put(("heard", "Part one."))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("heard", "Part two."))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "Birleşik çeviri"))
        app.log_queue.put(("__stopped__", app._session_id))
        drain_messages(app)

        # Manuel _history_write_q.join() olmadan _open_history bekleyen kayıtları boşaltıp göstermeli
        app._open_history()
        wait_for_history(app, "Birleşik çeviri")

        records = logger.load_recent_history(limit=10)
        assert len(records) == 4
        assert records[0]["heard"] == "First English sentence"
        assert records[0]["trans"] == "İlk Türkçe cümle"
        assert records[1]["heard"] == "Second English sentence"
        assert records[1]["trans"] == "İkinci Türkçe cümle"
        assert records[1]["src"] == "en-US"
        assert records[2]["heard"] == ""
        assert records[2]["trans"] == "Kaynak metni olmayan kayıt"
        assert records[3]["heard"] == "Part one. Part two."
        assert records[3]["trans"] == "Birleşik çeviri"

        shown = app._history_text.get("1.0", "end")
        assert "Duyulan: First English sentence" in shown
        assert "Çeviri: İkinci Türkçe cümle" in shown
        assert "İngilizce → Türkçe" in shown
        assert "Bu kayıt için kaynak metin yok." in shown
        assert "Duyulan: Part one. Part two." in shown
        assert app._history_close_btn.winfo_viewable()

        # Eşleşmeyi bekleyen çeviri varken kaydı kapatmak bekleyen kaydı düşürmemeli
        app.log_queue.put(("trans", "Kapatmadan önce bekleyen"))
        app.log_queue.put(("trans_end",))
        drain_messages(app)
        app._save_history_toggle.invoke()
        assert app.save_history is False
        assert config.load().save_history is False
        app._history_write_q.join()
        assert len(logger.load_recent_history(limit=10)) == 5

        # Kayıt kapalıyken yeni cümleler yazılmamalı
        app.log_queue.put(("heard", "Ignored sentence"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "Kaydedilmeyecek çeviri"))
        app.log_queue.put(("trans_end",))
        drain_messages(app)
        app._history_write_q.join()
        assert len(logger.load_recent_history(limit=10)) == 5

        # Geçmişi temizle hem dosyayı siler hem açık pencereyi yeniler
        app._clear_history_action()
        wait_for_history(app, "Henüz kayıtlı")
        assert logger.load_recent_history(limit=10) == []
        assert "Henüz kayıtlı" in app._history_text.get("1.0", "end")
    finally:
        app.destroy()


def test_srt_export_real_durations_no_overlap_and_en_errors():
    from ahenk.core.i18n import set_ui_lang
    from ahenk.translation.export import TranscriptItem, export_srt, export_txt
    from ahenk.translation.reconnect import format_user_error

    items = [
        TranscriptItem(timestamp=100.0, stream="trans", text="First cue", duration_s=5.0),
        TranscriptItem(timestamp=102.0, stream="trans", text="Second cue", duration_s=2.5),
    ]
    srt = export_srt(items, session_start=100.0)
    lines = srt.splitlines()
    # İlk altyazı 105.0 yerine ikinci altyazının başlangıcı (102.0) öncesinde kesilmeli
    assert lines[1] == "00:00:00,000 --> 00:00:01,960"
    assert lines[5] == "00:00:02,000 --> 00:00:04,500"

    try:
        set_ui_lang("en")
        txt = export_txt([TranscriptItem(timestamp=100.0, stream="heard", text="Hello")])
        assert "Heard: Hello" in txt
        msg = format_user_error(ConnectionError("API_KEY_INVALID"))
        assert "Invalid API key" in msg
    finally:
        set_ui_lang("tr")


def test_r04_auto_scroll_lock_and_jump_to_live_pill(monkeypatch):
    from ahenk.core.i18n import set_ui_lang

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        app.geometry("960x480")
        for i in range(60):
            app._write_pane(app.trans, f"Satır {i}: Başlangıç çeviri metni.\n")
        app.update_idletasks()
        app.update()
        assert app.trans.yview()[1] >= 0.98
        assert not app.trans_jump_btn._edge.place_info()

        # Yukarı kaydır -> yeni gelen parça görünümü aşağı çekmemeli, hap görünmeli
        app.trans.yview_moveto(0.0)
        app.update_idletasks()
        assert app.trans.yview()[1] < 0.98

        app.log_queue.put(("trans", "Yeni canlı cümle parçası."))
        app.log_queue.put(("trans_end",))
        app._pump_log()
        app.update_idletasks()

        assert app.trans.yview()[0] == pytest.approx(0.0)
        assert app.trans_jump_btn._edge.place_info()
        assert app.trans_jump_btn.cget("text") == "↓ Canlı akışa dön"

        app._set_ui_language("en")
        assert app.trans_jump_btn.cget("text") == "↓ Jump to live"
        app._set_ui_language("tr")

        # Hap düğmesine tıklayınca en alta inmeli ve gizlenmeli
        app.trans_jump_btn.invoke()
        app.update_idletasks()
        assert app.trans.yview()[1] == pytest.approx(1.0)
        assert not app.trans_jump_btn._edge.place_info()

        # Manuel en alta kaydırma da hapı otomatik gizlemeli
        app.trans.yview_moveto(0.0)
        app.update_idletasks()
        app._write_pane(app.trans, "Başka bir yeni satır.\n")
        assert app.trans_jump_btn._edge.place_info()
        app.trans.yview_moveto(1.0)
        app.update_idletasks()
        app._on_pane_yscroll(app.trans, *app.trans.yview())
        assert not app.trans_jump_btn._edge.place_info()
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_r04_ctrl_f_find_bar_in_main_and_history(tmp_path, monkeypatch):
    from ahenk.core import logger

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    monkeypatch.setattr("ahenk.core.logger.config_dir", lambda: tmp_path)
    logger.clear_history()
    logger.append_history("Alpha beta", "Alfa beta çeviri", src="en", dst="tr")
    logger.append_history("Gamma", "BETA ikinci kayıt", src="en", dst="tr")

    app = App()
    try:
        app._write_pane(app.heard, "Hello Keyword one and KEYWORD two.\n")
        app._write_pane(app.trans, "Çeviri içinde keyword üç.\n")
        assert app._find_bar.is_open is False

        # Ctrl+F açar ve eşleşmeleri sayar
        app._toggle_find_bar()
        assert app._find_bar.is_open is True
        assert app._find_bar.winfo_manager() == "grid"

        app._find_bar.query_var.set("keyword")
        assert app._find_bar.count_lbl.cget("text") == "1/3"
        assert len(app.heard.tag_ranges("search_hit")) == 4  # 2 eşleşme -> 4 indeks
        assert len(app.trans.tag_ranges("search_hit")) == 2  # 1 eşleşme -> 2 indeks
        assert len(app.heard.tag_ranges("search_current")) == 2
        assert app.heard.tag_cget("search_current", "background") == C.accent

        # Enter -> sonraki, Shift+Enter -> önceki
        app._find_bar.next_match()
        assert app._find_bar.count_lbl.cget("text") == "2/3"
        app._find_bar.next_match()
        assert app._find_bar.count_lbl.cget("text") == "3/3"
        assert len(app.trans.tag_ranges("search_current")) == 2
        app._find_bar.prev_match()
        assert app._find_bar.count_lbl.cget("text") == "2/3"

        # Eşleşme yoksa 0/0
        app._find_bar.query_var.set("bulunmayan_kelime")
        assert app._find_bar.count_lbl.cget("text") == "0/0"
        assert len(app.heard.tag_ranges("search_hit")) == 0

        # Escape arama çubuğunu kapatır ve vurguları temizler
        app._find_bar.query_var.set("keyword")
        assert len(app.heard.tag_ranges("search_hit")) == 4
        app._on_root_escape()
        assert app._find_bar.is_open is False
        assert app._find_bar.winfo_manager() == ""
        assert len(app.heard.tag_ranges("search_hit")) == 0
        assert len(app.trans.tag_ranges("search_current")) == 0

        # Konuşma Geçmişi penceresinde Ctrl+F ve iki aşamalı Escape
        app._open_history()
        assert app._history_win is not None
        app._toggle_history_find_bar()
        assert app._history_find_bar.is_open is True
        app._history_find_bar.query_var.set("beta")
        wait_for_history(app, "Alpha beta")
        assert app._history_find_bar.count_lbl.cget("text") == "1/3"
        assert len(app._history_text.tag_ranges("search_hit")) == 6

        # İlk Escape yalnız arama çubuğunu kapatır, geçmiş penceresi açık kalır
        app._on_history_escape()
        assert app._history_find_bar.is_open is False
        assert app._history_win is not None and app._history_win.winfo_exists()
        assert len(app._history_text.tag_ranges("search_hit")) == 0

        # İkinci Escape geçmiş penceresini kapatır
        app._on_history_escape()
        assert app._history_win is None
    finally:
        app.destroy()


def test_r06_gui_export_bilingual_srt_and_vtt(tmp_path, monkeypatch):
    from ahenk.translation.export import TranscriptItem

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        app._timeline_start_time = 200.0
        app.transcript_items = [
            TranscriptItem(timestamp=201.0, stream="heard", text="Original line", duration_s=2.0),
            TranscriptItem(timestamp=201.5, stream="trans", text="Çeviri satırı", duration_s=2.5),
        ]

        seen_filetypes = []
        bi_path = tmp_path / "out.bilingual.srt"

        def fake_save_bi(**kw):
            seen_filetypes.extend(kw.get("filetypes", []))
            return str(bi_path)

        monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", fake_save_bi)
        app._export_transcripts()
        app._export_thread.join()
        patterns = [pat for _lbl, pat in seen_filetypes]
        assert "*.bilingual.srt" in patterns
        assert "*.vtt" in patterns
        bi_text = bi_path.read_text(encoding="utf-8")
        assert "00:00:01,500 --> 00:00:04,000" in bi_text
        assert "Original line\nÇeviri satırı" in bi_text

        vtt_path = tmp_path / "out.vtt"
        monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", lambda **kw: str(vtt_path))
        app._export_transcripts()
        app._export_thread.join()
        vtt_text = vtt_path.read_text(encoding="utf-8")
        assert vtt_text.startswith("WEBVTT\n\n")
        assert "00:00:01.500 --> 00:00:04.000" in vtt_text
        assert "Çeviri satırı" in vtt_text
    finally:
        app.destroy()


def test_r11_bounded_transcript_panes_log_and_spillover_export(monkeypatch):
    from ahenk.translation.export import TranscriptItem

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    spill_path = None
    try:
        app.MAX_PANE_LINES = 20
        app.PANE_TRIM_BATCH = 5
        app.MAX_LOG_LINES = 15
        app.LOG_TRIM_BATCH = 5
        app.MAX_TRANSCRIPT_ITEMS = 10
        app.TRANSCRIPT_SPILL_BATCH = 4

        for i in range(30):
            app._write_pane(app.heard, f"heard line {i}\n")
        heard_lines = int(app.heard.index("end-1c").split(".")[0])
        assert heard_lines <= 21

        for i in range(25):
            app._append(f"[bilgi] log {i}\n")
        log_lines = int(app.log.index("end-1c").split(".")[0])
        assert log_lines <= 16

        for i in range(18):
            stream = "heard" if i % 2 == 0 else "trans"
            app._append_transcript_item(
                TranscriptItem(timestamp=1000.0 + i, stream=stream, text=f"item {i}", duration_s=1.0)
            )
        assert len(app.transcript_items) <= 10
        spill_path = app._transcript_spill_path
        assert spill_path is not None and spill_path.is_file()

        exported = app._get_export_items()
        assert len(exported) == 18
        assert [it.text for it in exported] == [f"item {i}" for i in range(18)]

        app._clear_pane(app.heard)
        remaining = app._get_export_items()
        assert len(remaining) == 9
        assert all(it.stream == "trans" for it in remaining)
    finally:
        if spill_path is None:
            spill_path = getattr(app, "_transcript_spill_path", None)
        app.destroy()
        if spill_path is not None:
            assert not spill_path.exists()


def test_transcript_font_size_is_remembered():
    config.save_preferences(transcript_font_size=15)
    app = App()
    try:
        assert app.font_body[1] == 15
        app._set_font_size(12)
        app._do_save_user_prefs()
    finally:
        app.destroy()
    assert config.load().transcript_font_size == 12
