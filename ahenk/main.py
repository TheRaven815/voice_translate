"""Ahenk masaüstü arayüzü.

Kullanım:
    python -m ahenk
"""

import sys

if sys.version_info < (3, 14):  # noqa: UP036 - pip dışında, kaynaktan çalıştırana açık ileti.
    sys.exit("Ahenk Python 3.14 veya üzerini gerektirir.")

from ahenk.update.updater import HELPER_ARG, cleanup_previous_update, run_update_helper


def main(argv: list[str] | None = None) -> int:
    args = sys.argv if argv is None else argv
    if len(args) == 5 and args[1] == HELPER_ARG:
        # Yardımcının hata iletileri yeni açılan Ahenk'te gösterilir.
        from ahenk.core.config import load
        from ahenk.core.i18n import set_ui_lang

        set_ui_lang(load().ui_lang)
        return run_update_helper(*args[2:])
    from ahenk.system.single_instance import claim_or_activate

    # pytest App() kurar; kilit yalnızca gerçek masaüstü girişi içindir.
    claimed = claim_or_activate()
    if claimed is None:
        return 0
    lock, signal = claimed
    from ahenk.gui.app import App

    app = App(activate_signal=signal)
    app.after_idle(lambda: app.finish_update(cleanup_previous_update()))
    try:
        app.mainloop()
    finally:
        signal.close()
        lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
