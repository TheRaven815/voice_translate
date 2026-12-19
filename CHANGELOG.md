# Sürüm Notları / Changelog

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
