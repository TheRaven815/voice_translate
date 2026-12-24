# Katkı Kılavuzu / Contributing Guide

Ahenk projesine katkıda bulunmak istediğiniz için teşekkürler!

## Geliştirme Ortamı Kurulumu

1. Python 3.14 veya üzerinin kurulu olduğundan emin olun (`python --version`).
2. Depoyu klonlayın:
   ```bash
   git clone https://github.com/TheRaven815/voice_translate.git
   cd voice_translate
   ```
3. Sanal ortamı oluşturun ve bağımlılıkları yükleyin:
   ```cmd
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements/dev.txt
   ```
   *Veya Windows üzerinde doğrudan `ahenk.bat` çalıştırarak geliştirici menüsünü kullanabilirsiniz.*

## Testleri Çalıştırma

Tüm birim ve entegrasyon testlerini çalıştırmak için:
```cmd
pytest
```

## Kod Standartları

- Kodlar Python 3.14 ile çalışmalı ve `ruff check .` denetiminden geçmelidir.
- CI ve yayın derlemesi `requirements/lock.txt` sürümlerini kullanır. `requirements/app.txt` veya `requirements/dev.txt` değişince dosyanın başındaki `uv pip compile` komutuyla yeniden üretin.
- GUI değişiklikleri `ahenk/gui/theme.py` tasarım sistemine sadık kalmalıdır.
- Yeni pencere `deiconify()` yerine `ahenk/gui/paint.py` içindeki `reveal()` ile açılır, `destroy()` öncesinde `conceal()` çağrılır. Aynı anda birçok denetimi değiştiren işlemler `steady()` içinde yapılır; yoksa denetimler ekranda tek tek belirir.
- Yeni bir özellik veya hata düzeltmesi eklerken `tests/` altındaki aynı adlı klasörde (arayüz için `tests/ui/`) test eklemeyi unutmayın.
- Kod `ahenk/` altında konusuna göre bir klasöre girer. Bağımlılık yönü `gui` → `translation` → `audio` → `system` → `core` şeklindedir; `tests/test_structure.py` bunu denetler.
- Kullanıcının göreceği her değişikliği `docs/CHANGELOG.md` dosyasına Türkçe ve İngilizce yazın. Güncelleme penceresi bu notları gösterir.
- Commit mesajlarında Conventional Commits formatı tercih edilir.
