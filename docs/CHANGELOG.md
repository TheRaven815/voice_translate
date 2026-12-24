# Sürüm Notları / Changelog

## v1.0.0 — 2026-12-24

### Türkçe

- Çeviri dinlenen hoparlörde çalarken konuşulanlar artık kaybolmuyor (Windows derleme 20348 ve üzeri). Eski sürümlerde günlükte uyarı gösteriliyor.
- Ayar dosyası geçici olarak okunamadığında kayıtlı ayarlar ve API anahtarı silinmiyor.
- API anahtarı yalnız **Kaydet** ile yazılıyor; `GEMINI_API_KEY` değeri kayıtlı anahtarın üzerine geçmiyor.
- Dublaj sırasında Ahenk çökerse veya kısılan uygulama kapanırsa ses düzeyi sonradan geri yükleniyor.
- Ahenk açıkken yeniden başlatılınca mevcut pencere öne geliyor.
- Takılı olmayan aygıt, kayıtlı tercihten silinmiyor; geri gelince listeyi yenileyince yeniden seçiliyor.
- Ana pencere ekran dışında açılmıyor; konumu, boyutu ve ekranı kaplama durumu kapanışta kaydediliyor. Ayarlar, Geçmiş, Hakkında ve uygulama seçici ana pencerenin bulunduğu monitörde açılıyor. Altyazı kapatıldığı yerde yeniden açılıyor.
- Transkript ve günlük alanları klavyeyle değiştirilemiyor; Ctrl+O gibi uygulama kısayolları bu alanlardayken de çalışıyor.
- Varsayılan duraklatma kısayolu `Ctrl+Space` yerine `Ctrl+Shift+F8` oldu ve yalnız çeviri sürerken etkin. Kaydedilmiş kısayollar değişmez.
- `Shift+A` gibi yazı yazmayı bozan genel kısayollar kabul edilmiyor; yaygın kısayollarda ve AltGr çakışmasında uyarı gösteriliyor.
- Ayarlar kapatılırken kaydedilmemiş anahtar, kısayol veya sözlük değişikliği varsa soruluyor.
- Bağlantı kopunca artan aralıklarla yaklaşık 4 dakika yeniden deneniyor; geri sayım ve **Şimdi dene** düğmesi gösteriliyor. Yeniden bağlanınca konuşma bağlamı korunuyor.
- Çalışırken seçilen aygıt açılamazsa oturum önceki aygıtla sürüyor.
- Arayüzün tamamı ekran ölçeğine uyuyor; %150 ve %200'de düğme yazıları kırpılmıyor. Pencere farklı ölçekli bir monitöre taşınınca yeniden boyutlanıyor.
- Altyazı penceresinin açık olup olmadığı hatırlanıyor. Ayarlar'a **Gösterilen satır** (1–3) ve **Konuşma bitince gizle** (5/10/30 sn) eklendi.
- Altyazı satır satır akıyor: kısa çeviriler aynı satırda birikiyor, satır dolunca alta geçiliyor ve pencere dolunca yalnız en üstteki satır kayıyor. Pencere büyütülünce daha çok satır gösteriliyor.
- Tüm düğmelere klavyeyle ulaşılıyor, odaktaki denetim çerçeveyle gösteriliyor. Açılır kutularda ok tuşları listeyi açıyor, seçim **Enter** ile uygulanıyor.
- Açılır listeler daha hızlı açılıyor ve ikinci monitörde kutunun altında duruyor. Kaydırma çubukları temaya uyuyor.
- Ayarlar'ın uzun sekmesi gerektiğinde kaydırılıyor ve pencere dikey boyutlandırılabiliyor. Ayarlar açıkken sıfırlama ayraç çizgilerini silmiyor.
- İngilizce arayüzdeki Türkçe iletiler çevrildi. Uyarılar ayrı renkte gösteriliyor.
- Transkript yazı boyutu kaydediliyor, süre sayacı saati de gösteriyor, aynı adlı ses aygıtları numaralanıyor.
- Çeviri kapalıyken mikrofon artık açık tutulmuyor; düzeyini görmek için Ayarlar'daki **Mikrofon düzeyini çeviri kapalıyken de göster** seçeneği açılabiliyor. Pencere simge durumundayken hiçbir giriş dinlenmiyor.
- Uzun çevirilerin başı artık kesilmiyor: çeviri birikince oynatma perde bozulmadan en çok 1,25 kat hızlanıyor. Yine de ses atlanırsa süresi günlüğe yazılıyor.
- Ses aygıtı takılınca veya çıkarılınca listeler kendiliğinden yenileniyor. Aygıt seçilmemişse Windows'un varsayılan aygıtı çeviri sürerken de izleniyor.
- Yanıt vermeyen ses aygıtı gerçekten yeniden açılıyor.
- Dublaj, uygulama simgeleri ve dışa aktarma arayüzü bekletmiyor. Sesi kısılamayan tek bir uygulama dublajı iptal etmiyor.
- Gecikme her cümlede, konuşmanın başından çevirisinin başına kadar ölçülüyor ve son beş ölçümün ortancası gösteriliyor; 20 saniye yeni ölçüm gelmezse sayı kaldırılıyor. Ses düzeyi göstergesi daha akıcı.
- Ağ dalgalanınca çeviri sesi daha az kesiliyor: oynatma, geç gelen paketlere göre kısa bir pay (80–300 ms) bırakıyor ve bağlantı düzelince payı küçültüyor. Her oturumun sonunda günlüğe gecikme özeti yazılıyor.
- Pencereler artık parça parça çizilmiyor: Ayarlar, Geçmiş, Hakkında, uygulama seçici, açılır listeler ve ana pencere tamamı hazır olunca tek karede görünüyor. Sekme, tema, arayüz dili ve arama çubuğu değişimleri de tek karede oluyor.
- Pencere küçültülünce transkript canlı akıştan kopmuyor.
- Pencere farklı ölçekli bir monitöre taşınınca oluşabilen hata giderildi.
- Ayarlar'da sekme değiştirince pencere büyümüyor.
- Boştayken daha az işlemci kullanılıyor; ses, 20 yerine 40 ms'lik parçalarla gönderiliyor.
- Transkript arama düğmelerinde ipucu gösteriliyor. Arka planda oluşan hatalar günlüğe yazılıyor.
- Komut satırında `--log` eksik klasörü oluşturuyor ve konuşmayı cümle cümle yazıyor; `--volume` (0–2) ile `--vad` (0–1) aralık dışı değerleri reddediyor.
- Güncelleme penceresi, kurulumdan önce neler değiştiğini gösteriyor; atlanan sürümlerin notları da listede. Kurulu sürümün notları **Hakkında → Yenilikler** altında.
- Kod `ahenk` paketinde konularına göre klasörlere ayrıldı. Kaynaktan çalıştırma komutları `python -m ahenk` ve `python -m ahenk.cli` oldu.
- Kaynaktan çalıştırmak ve derlemek için artık Python 3.14 gerekiyor. Yayımlanan exe'yi kullananlar etkilenmiyor.

### English

- Speech is no longer lost while the translation plays on the captured speaker (Windows build 20348 or newer). Older versions show a warning in the log.
- A temporarily unreadable settings file no longer wipes saved settings and the API key.
- The API key is written only on **Save**; `GEMINI_API_KEY` no longer overwrites the saved key.
- If Ahenk crashes while dubbing, or a ducked app closes, its volume is restored later.
- Launching Ahenk again brings the open window to the front.
- An unplugged device stays saved as your choice and is selected again after a refresh once it returns.
- The main window no longer opens off-screen; its position, size and maximized state are saved on exit. Settings, History, About and the app picker open on the main window's monitor. Subtitles reopen where they were closed.
- Transcript and log panes can no longer be edited with the keyboard, and app shortcuts such as Ctrl+O work while they have focus.
- The default pause shortcut is now `Ctrl+Shift+F8` instead of `Ctrl+Space`, and it is active only while translating. Saved shortcuts are unchanged.
- Global shortcuts that would break typing, such as `Shift+A`, are rejected; common shortcuts and AltGr conflicts show a warning.
- Closing Settings asks about unsaved key, shortcut or glossary changes.
- After a connection drop, Ahenk retries for about 4 minutes with growing delays, showing a countdown and a **Retry now** button. The conversation context is kept after reconnecting.
- If a device selected while running cannot be opened, the session continues with the previous one.
- The whole interface follows the display scale, so button text is no longer cut off at 150% or 200%. Moving the window to a monitor with another scale resizes it.
- Whether the subtitle window is open is remembered. Settings now offer **Lines shown** (1–3) and **Hide after speech** (5/10/30 s).
- Subtitles now flow line by line: short translations share a line, text moves down when the line is full, and only the top line scrolls away once the window is full. A taller window shows more lines.
- Every button can be reached with the keyboard, and the focused control is outlined. In dropdowns, arrow keys open the list and **Enter** applies the choice.
- Dropdown lists open faster and stay under their box on a second monitor. Scrollbars follow the theme.
- The longer Settings tab scrolls when needed, and the window can be resized vertically. Resetting with Settings open no longer erases separator lines.
- Turkish messages in the English interface were translated. Warnings have their own colour.
- The transcript font size is saved, the timer shows hours, and audio devices with the same name are numbered.
- The microphone is no longer kept open while translation is off. To see its level, turn on **Show the microphone level while translation is off** in Settings. No input is listened to while the window is minimized.
- The start of long translations is no longer cut off: when translated audio piles up, playback speeds up by at most 1.25× without changing pitch. If audio is still skipped, its length is logged.
- Device lists refresh by themselves when an audio device is connected or removed. If no device was chosen, the Windows default is followed, even during translation.
- An audio device that stops responding is now actually reopened.
- Dubbing, application icons and exporting no longer hold up the window. One application whose volume cannot be changed no longer cancels dubbing.
- Latency is measured for every sentence, from the start of the speech to the start of its translation, and the median of the last five measurements is shown. The number is removed after 20 seconds without a new measurement. The level meter moves more smoothly.
- Translated speech is cut less often on an unsteady network: playback keeps a short reserve (80–300 ms) based on late packets and shrinks it again once the connection settles. A delay summary is written to the log after each session.
- Windows are no longer drawn piece by piece: Settings, History, About, the app picker, dropdown lists and the main window appear in a single frame once they are complete. Switching tabs, theme or interface language and toggling the search bar also happen in one frame.
- Shrinking the window no longer detaches the transcript from the live text.
- Fixed an error that could occur when moving the window to a monitor with another scale.
- Switching tabs in Settings no longer resizes the window.
- Less CPU is used while idle, and audio is sent in 40 ms instead of 20 ms chunks.
- Transcript search buttons have tooltips. Errors that happen in the background are written to the log.
- On the command line, `--log` creates a missing folder and writes speech sentence by sentence; `--volume` (0–2) and `--vad` (0–1) reject out-of-range values.
- The update window shows what changed before you install, including the notes of skipped versions. Notes for the installed version are under **About → What's new**.
- The code is organized by topic in the `ahenk` package. Run it from source with `python -m ahenk` and `python -m ahenk.cli`.
- Running or building from source now requires Python 3.14. The released exe is not affected.

## v0.8.1 — 2026-12-19

### Türkçe

- Gemini Live erişim testinde ve canlı çeviri başlatılırken `1007` hatasına yol açan geçersiz bağlam sıkıştırma ayarları kaldırıldı.
- Ses ve çeviri bileşenleri ihtiyaç anında yüklenerek ana pencerenin açılışı hızlandırıldı.
- Canlı metin güncellemeleri toplu işleniyor. Arama, uygulama seçimi, tema animasyonu ve altyazı çizimi hızlandırıldı.
- Ses aygıtı taramaları ve konuşma geçmişi işlemleri arka planda yürütülerek arayüzdeki beklemeler azaltıldı.

### English

- Removed invalid context compression settings that caused error `1007` during Gemini Live access checks and translation startup.
- Deferred audio and translation dependencies to speed up the initial window display.
- Batched live transcript updates and sped up search, app selection, theme animation, and subtitle rendering.
- Reduced UI stalls by running audio device scans and conversation history operations in the background.

## v0.8.0 — 2026-12-19

### Türkçe

- Varsayılan canlı çeviri modeli `models/gemini-4-live-translate` sürümüne yükseltildi (60 dakikaya kadar kesintisiz akış desteği).
- Dil desteği Google Gemini Live Translate'in resmi 78 dil listesinin tamamını kapsayacak şekilde 20'den 78'e genişletildi; tam Türkçe/İngilizce adlandırma, bölgesel Portekizce (`pt-BR` / `pt-PT`) ve geriye dönük BCP-47 kod/ad takma adları (`zh-Hans`, `zh-Hant`, `pt`, `nb`, `tl`, `iw`, `jw`, `in`) eklendi.
- RTL metin yönü algılaması Sintçe (`sd`) ve İngilizce arayüz dil adları (`Arabic`, `Persian`, `Hebrew`, `Sindhi`, `Urdu`) için genişletildi.
- `Select` açılır listesine kaydırma çubuğu, 10 satırlık görünür alan ve Türkçe `İ/I` uyumlu çok karakterli klavyeyle arama/otomatik kaydırma eklendi.

### English

- Upgraded the default live translation model to `models/gemini-4-live-translate` (supporting continuous streaming sessions up to 60 minutes).
- Expanded language support from 20 to all 78 official Google Gemini Live Translate languages with full Turkish/English display names, regional Portuguese (`pt-BR` / `pt-PT`), and backwards-compatible BCP-47 code/name aliases (`zh-Hans`, `zh-Hant`, `pt`, `nb`, `tl`, `iw`, `jw`, `in`).
- Extended RTL detection to Sindhi (`sd`) and English display language names (`Arabic`, `Persian`, `Hebrew`, `Sindhi`, `Urdu`).
- Added a scrollbar, 10-row viewport, and Turkish-aware multi-character type-ahead scrolling to the `Select` dropdown.

## v0.7.8 — 2026-11-25

### Türkçe

- Kenar yumuşatmalı SDF `CheckToggle` ve `LevelSlider` çizimi eklendi; tik hizalaması ve kaydırıcı topuzu pürüzsüzleştirildi.
- Konuşma geçmişi kaydı varsayılan olarak kapatıldı (`save_history=False`); iş parçacığı güvenli dosya kilitleme, atomik devir, geliştirilmiş eşleştirme ve otomatik boşaltma eklendi.
- Bölgesel BCP-47 dil kodları (`en-US`, `tr-TR` vb.) geçmiş görüntüleyici ve canlı başlıkta ana dil adına çözümlendi.
- Oturum denetimleri dar/kaydırılan yan panelde sabit tutuldu ve duraklatmada dublaj kapatıldı.
- Canlı transkript bölümleme, altyazı zaman aralığı hesaplama ve `Ctrl+Space` varsayılan duraklatma kısayolu iyileştirildi; arayüz çeviri kazancı %100 olarak sabitlendi.

### English

- Added SDF anti-aliased rendering for `CheckToggle` and `LevelSlider` with centered checkmarks and smooth slider tracks/knobs.
- Disabled conversation history recording by default (`save_history=False`) and hardened persistence with thread-safe locking, atomic rotation, improved pairing, and automatic flushing.
- Resolved regional BCP-47 language codes (`en-US`, `tr-TR`, etc.) to display language names in the live header and history viewer.
- Kept session controls pinned in the sidebar and stopped dubbing immediately on pause.
- Improved live transcript segmentation, subtitle cue timestamp spacing, default `Ctrl+Space` pause shortcut, and fixed 100% GUI translation gain.

## v0.7.7 — 2026-11-18

### Türkçe

- Arayüz modülerleştirildi (`gui/app.py` küçültüldü; dialogs, overlay, preview, settings_dialog, widgets, win32 ayrıldı).
- Ayar penceresi sadeleştirildi; uygulama seçiciye simgeler eklendi.
- Canlı duraklat/devam, `Ctrl+P` ve bas-konuş (PTT) eklendi.
- Transkriptte `Ctrl+F` arama ve akıllı kaydırma kilidi ("canlıya dön") eklendi.
- Dinamik dublaj ses kısma, özel sözlük, çeviri ses düzeyi ve altyazı opaklığı eklendi.
- İki dilli SRT ve WebVTT dışa aktarma ile konuşma geçmişi görüntüleyici eklendi.
- CLI: `--glossary`, `--prompt` ve otomatik yeniden bağlanma; ses örnekleme hızı/kanal yedeği.
- CI, testler ve belgeler güncellendi.

### English

- Modularized the GUI (trimmed `gui/app.py`; split dialogs, overlay, preview, settings_dialog, widgets, win32).
- Simplified the settings dialog and added icons to the app picker.
- Added live pause/resume, `Ctrl+P`, and push-to-talk.
- Added `Ctrl+F` transcript search and smart scroll lock with jump-to-live.
- Added dynamic dub ducking, custom glossary, translation volume, and subtitle opacity.
- Added bilingual SRT and WebVTT export plus a conversation history viewer.
- CLI: `--glossary`, `--prompt`, auto-reconnect, and capture rate/channel fallback.
- Updated CI, tests, and docs.
