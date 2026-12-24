<div align="center">

<img src="ahenk/assets/ahenk.png" alt="Ahenk logosu" width="120" />

# Ahenk

**PC'de çalan sesi anlık çeviren canlı çeviri uygulaması**

Sistem sesi · Mikrofon · Tek uygulama sesi → **metin + sesli çeviri**

**[Türkçe](#ahenk)** · [English](docs/README.en.md)

[![Version](https://img.shields.io/badge/version-1.0.0-blue?style=flat-square)](docs/CHANGELOG.md)
[![Python](https://img.shields.io/badge/python-3.14%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows&logoColor=white)](#gereksinimler)
[![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC?style=flat-square)](tests/)

</div>

> **Kısaca:** Ahenk, seçili ses kaynağını dinler, [Gemini Live Translate](https://ai.google.dev/) oturumuna gönderir ve çeviriyi hem **yazılı transkript** hem de **sesli anlatım** olarak verir. Film, toplantı, ders veya yayın — yabancı dil, hoparlörünüzden Türkçe (veya seçtiğiniz dil) olarak çıkar.

---

## İçindekiler

- [Öne çıkanlar](#öne-çıkanlar)
- [Özellikler](#özellikler)
- [Nasıl çalışır](#nasıl-çalışır)
- [Teknoloji kartı](#teknoloji-kartı)
- [Gereksinimler](#gereksinimler)
- [Kurulum](#kurulum)
- [Masaüstü arayüzü](#masaüstü-arayüzü)
- [Konsol (CLI)](#konsol-cli)
- [Diller](#diller)
- [API anahtarı](#api-anahtarı)
- [Yerel ayarlar ve dosyalar](#yerel-ayarlar-ve-dosyalar)
- [Gizlilik ve güvenlik](#gizlilik-ve-güvenlik)
- [Proje yapısı](#proje-yapısı)
- [Tek dosyalık derleme](#tek-dosyalık-derleme)
- [Otomatik güncelleme](#otomatik-güncelleme)
- [Test](#test)
- [Sorun giderme](#sorun-giderme)
- [Lisans](#lisans)

---

## ✨ Öne çıkanlar

| | |
|---|---|
| 🎧 **3 giriş kaynağı** | Sistem sesi (WASAPI loopback), mikrofon veya tek bir masaüstü uygulamasının sesi (işlem ağacı yakalama; dost uygulama adları ve 16×16 simgelerle) |
| 🔄 **Kesintisiz hot-swap** | Çalışan çeviri oturumunu öldürmeden giriş/çıkış aygıtını değiştirme |
| 📺 **Altyazı overlay'i** | Her zaman üstte, sürüklenebilir, opaklığı (`20%–100%`) ve yazı boyutu ayarlanabilen, tıklama-geçirgen yapılabilen canlı altyazı penceresi |
| ⌨️ **Genel kısayollar & Bas-Konuş** | Arka planda sesi susturma, oturumu başlatma/durdurma ve **duraklat/devam et** (`Ctrl+Shift+F8`, yalnız çeviri sürerken) + bas-konuş modu |
| 🌗 **Çift tema + çift arayüz dili** | Koyu / açık tema; Türkçe / İngilizce arayüz |
| 📝 **Dışa aktarma ve arama** | Transkriptleri **TXT**, **SRT**, **İki Dilli SRT** (`.bilingual.srt`), **WebVTT** (`.vtt`) ve **JSONL** kaydetme; panel içi **`Ctrl+F` arama** ve akıllı kaydırma kilidi |
| 🔇 **Dinamik dublaj ve yankı koruması** | Çeviri konuşurken kaynak uygulamayı/ucu dinamik kısma (ducking); aynı hoparlörde çeviri sesi yakalamadan ayrılır, konuşma kesilmeden çevrilir |
| 🔁 **Akıllı yeniden bağlanma** | GUI ve CLI'da geçici ağ/API kopmalarında artan aralıklarla yaklaşık 4 dakika yeniden bağlanma, arayüzde geri sayım ve **Şimdi dene**; kalıcı hatalarda gereksiz deneme yok |
| 📦 **Tek dosya dağıtım** | Kurulumsuz `Ahenk.exe` + Tkinter içermeyen konsol sürümü `Ahenk-cli.exe`; değişiklikleri gösteren, SHA-256 doğrulamalı otomatik güncelleme |

---

## 🚀 Özellikler

### Ses yakalama ve oynatma

- **Sistem sesi (loopback):** varsayılan hoparlörün `[Sistem]` kaydı üzerinden PC'de çalan her şey
- **Mikrofon:** `[Mikrofon]` girişleri için otomatik örnekleme hızı ve kanal yedeklemesi (`48000 → 44100 → 32000 → 24000 → 16000 Hz`, stereo → mono)
- **Tek uygulama:** listedeki **Masaüstü uygulaması seç…** ile statik PE `FileDescription` adları ve 16×16 uygulama ikonlarıyla seçim; yalnızca o program + alt işlemleri yakalanır (Windows build 20348+)
- **Dinamik dublaj (Audio Ducking):** çeviri konuşurken kaynak sesi otomatik susturma veya arka plan düzeyine çekme
- **Çıkış:** hoparlör seçimi veya **Hiçbiri** (yalnızca metin modu)
- **Canlı VU metre:** oturum kapalıyken bile seçili girişi gösteren bağımsız önizleme izleyicisi (mikrofonda isteğe bağlı, simge durumunda kapalı)
- **Ses kontrolleri:** arayüzde çeviri kazancı %100; CLI'da `--volume` ve sessizlik kapısı (`--vad`, örn. `0.01`)

### Çeviri deneyimi

- **Kaynak dil:** `Otomatik` (model algılar) veya sabit BCP-47 kodu
- **Hedef dil:** 78 dil (Google Gemini Live Translate resmi listesi — aşağıda)
- **Canlı duraklatma ve bas-konuş:** ses yakalamayı oturumu kesmeden duraklat/devam ettir (`Ctrl+P` / global kısayol) veya bas-konuş modunu kullan
- **Özel sözlük (Glossary):** özel isimleri ve teknik terimleri doğru çevirtmek için iki sekmeli Ayarlar'da veya `--glossary` ile terim listesi tanımla
- **İki panel:** **Duyulan** ve **Çeviri** — yukarı kaydırınca otomatik kaydırma kilitlenir (**En alta in** hapıyla dönülür), **`Ctrl+F`** ile canlı ve geçmiş transkriptlerde arama yapılır
- Panel başına **Kopyala**, **Temizle**, **Dışa Aktar** (`TXT`, `SRT`, `İki Dilli SRT`, `WebVTT`, `JSONL`) + uzun oturumlarda diske taşan tam dışa aktarma desteği
- Dil okuna tıklayınca kaynak ↔ hedef takası (kaynak Otomatik iken kapalı)
- Gecikme ölçümü: konuşma→çeviri süresi (ms) her cümlede yenilenir, son beş ölçümün ortancası gösterilir

### Arayüz ve konfor

- 960×580 koyu/açık temalı modüler arayüz: sol kontrol rayı + iki sınırlı transkript paneli + alt durum şeridi
- Durum noktası: Hazır / Bağlanıyor / Çalışıyor / Duraklatıldı / Durdu
- **Altyazı penceresi:** son 1–3 çeviri satırı, konuşma bitince otomatik gizleme, yazı tipi boyutu + opaklık kaydırıcısı (`20%–100%` / `Ctrl+Tekerlek`), tıklama-geçirgen mod
- **İki sekmeli Ayarlar & Konuşma Geçmişi:** *Genel* ve *Ses, Sözlük & Geçmiş* sekmeleri, off-thread geçmiş yazımı + aranabilir geçmiş penceresi (`history.jsonl`, 2 MB devir)
- Türkçe / İngilizce arayüz dili, pencere ve overlay konumu hatırlanır
- Aygıt listesini **Yenile**, bağlantı ve aygıt hatalarında Türkçe yönlendirmeli mesajlar
- Dönen dosya günlüğü (`logs/ahenk.log`)

---

## ⚙️ Nasıl çalışır

```
Giriş aygıtı ── 48→16 kHz otomatik hız, 20 ms ──► mono + 16 kHz PCM16 (3:1/2:1 FIR)
                                                        │
                                                        ▼
                                         Gemini Live (v1beta)
                              models/gemini-4-live-translate
                                                        │
                    ┌───────────────────┴───────────────────┐
                    ▼                                       ▼
        Hoparlör (24 kHz PCM16, ~80 ms           Duyulan / Çeviri panelleri
        ön tampon + 8 ms kosinüs fade)           (delta + kümülatif birleştirme)
```

- **Yakalama tek daemon thread'dedir:** `soundcard` COM nesneleri thread'ler arası paylaşılamaz; `open_capture_recorder` otomatik hız/kanal yedeği ve hot-swap kararları ses thread'inin içinde uygulanır.
- **Sınırlı bellek ve ön bellekli DSP:** `AudioConverter` tam sayılı hızlarda (`48000→16000` = `3:1`, `32000→16000` = `2:1`) ön bellekli FIR + doğrudan indirme uygular; UI panelleri ve günlük penceresi sınırlı tutulup uzun oturumlar geçici `.jsonl` dosyasına taşınır.
- **Kuyruklar geride kalmayı yutar:** gönderim kuyruğu (50) ve oynatma kuyruğu (200) dolunca en eski parçayı düşürür. Cümle bitiminde oynatma kuyruğu **temizlenmez** (yoksa ses kesik kesik olur).
- **Transkript birleştirme:** model parça parça hem delta hem kümülatif gönderebilir; `merge_transcript` ikisini de doğru birleştirir.
- **Yankı koruması:** giriş ve çıkış aynı uçtaysa, Ahenk kendi sesi dışındaki uygulamaları yakalar; çeviri çalarken de kaynak kesilmez. Windows derleme 20348 öncesinde bunun yerine çeviri çalarken aynı süreli sessizlik gönderilir; bağlantının ses akışı kesilmez. Sessiz çıkış paketleri bu korumayı uzatmaz.
- **Dayanıklılık:** yakalama/oynatma heartbeat ile izlenir; kopan aygıt oturumu öldürmeden yeniden denenir. Aygıt Stall başına tek satır uyarı verilir.

---

## 🧰 Teknoloji kartı

| Katman | Kullanılan teknoloji | Açıklama |
|---|---|---|
| 🐍 **Dil** | Python 3.14+ (`asyncio.TaskGroup`) | Eşzamanlı yakala / gönder / al / çal hattı |
| 🖥️ **Arayüz** | `tkinter` (standart kütüphane) | Ana pencere, yan pencereler ve denetimler ayrı modüllerde (`ahenk/gui/`) |
| 🔊 **Ses G/Ç** | `soundcard` ≥ 0.4.3 (WASAPI) | Loopback + mikrofon + hoparlör listeleme ve akış |
| ➗ **Sinyal işleme** | `numpy` ≥ 1.26, < 3.0 | Ön bellekli FIR + `3:1`/`2:1` hızlı indirme / lineer resample, RMS/VU, 24 kHz PCM16 ↔ float |
| 🤖 **Çeviri motoru** | `google-genai` ≥ 2.0, < 3.0 (`v1beta` Live API) | Canlı ses + çift transkript akışı, özel sözlük ve ek talimat desteği |
| 🔑 **Yapılandırma** | `python-dotenv` ≥ 1.0 | `.env` / ortam değişkeni → `GEMINI_API_KEY` okuma |
| 🧪 **Test & Kalite** | `pytest` ≥ 8 + `ruff` ≥ 0.8 | Ağsız sahte oturum testleri + sıfır-Tkinter CLI denetimi (Windows CI 3.14) |
| 📦 **Dağıtım** | `pyinstaller` ≥ 6.10 + `packaging/Ahenk.spec` | Onefile `Ahenk.exe` (penceresiz) + sıfır-Tkinter `Ahenk-cli.exe` (konsol), SHA-256 + opsiyonel Authenticode |
| 🔄 **Güncelleme** | Standart kütüphane (`urllib`) | GitHub Releases denetimi, boyut + SHA-256 doğrulama, atomik exe değişimi + geri alma |

> Sürümler `requirements/app.txt` / `requirements/dev.txt` içinde aralık olarak, CI ve yayın için `requirements/lock.txt` içinde birebir sabittir. Model adı `GEMINI_LIVE_MODEL` ortam değişkeni veya `--model` bayrağı ile ezilebilir (varsayılan: `models/gemini-4-live-translate`).

---

## 💻 Gereksinimler

| | |
|---|---|
| **İşletim sistemi** | Windows 10/11 (loopback ve tek-uygulama yakalama için). Mikrofon yolu Linux/macOS'ta da denenebilir |
| **Python** | 3.14 veya üzeri ([python.org](https://www.python.org/downloads/) — kurulumda PATH işaretli olsun) |
| **Ağ** | Gemini API erişimi |
| **API anahtarı** | Ücretsiz [Google AI Studio anahtarı](https://aistudio.google.com/apikey) |
| **Ses** | WASAPI uyumlu hoparlör (çoğu PC'de varsayılan aygıtın `[Sistem]` kaydı) |

---

## 📥 Kurulum

En kısa yol — sanal ortam, bağımlılıklar ve menü tek komutta:

```bat
ahenk.bat
```

| Seçim | İşlem |
|---|---|
| `1` | Arayüzü çalıştır (`python -m ahenk`) |
| `2` | Konsolu çalıştır (`python -m ahenk.cli`) |
| `3` | Tek dosyalık derle (`packaging\build.bat` → `dist\Ahenk.exe`) |
| `4` | Bağımlılıkları yenile |
| `5` | Çıkış |

Elle kurulum:

```bat
py -3.14 -m venv .venv
.venv\Scripts\pip install -r requirements/app.txt
.venv\Scripts\python -m ahenk
```

Linux / macOS (mikrofon; loopback garanti değil):

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements/app.txt
.venv/bin/python -m ahenk
```

> Tkinter resmi Windows Python kurulumuyla birlikte gelir; ayrıca kurmanıza gerek yok.

---

## 🖥️ Masaüstü arayüzü

`python -m ahenk` — 960×580 pencere, sol kontrol rayı + iki transkript paneli.

**Sol ray:**

1. Başlık, sürüm rozeti, güncelleme düğmesi (yeni sürüm varsa), **Altyazı** düğmesi, hakkında (`ⓘ`), tema düğmesi
2. Durum noktası + canlı VU metre
3. **Giriş / Çıkış** — `[Sistem]` loopback, `[Mikrofon]` veya **Masaüstü uygulaması seç…**; çıkışta **Hiçbiri** = yalnızca metin
4. **Dil** — kaynak (Otomatik + 78 dil) → hedef; ok düğmesi takas eder
5. **API anahtarı** — `•` ile maskeli; yalnız **Kaydet** ile yazılır (**Test** düğmesi doğrular), **Kapat** yazılanı atar
6. **Başlat / Durdur / Duraklat (`Ctrl+P`)** — çalışırken aygıt, dil ve anahtar alanları kilitlenir; aygıt değişimi hot-swap ile oturuma yansır, **Duraklat** ses gönderimini kesmeden bekletir
7. **İki sekmeli Ayarlar:** *Genel* (arayüz dili, API anahtarı, Dinamik Dublaj / Ducking düzeyi, Global Kısayollar + Bas-Konuş) ve *Ses, Sözlük & Geçmiş* (altyazı opaklığı %20–%100, satır sayısı ve gizleme süresi, Özel Sözlük, Konuşma Geçmişi Görüntüleyici)

**Paneller:** Duyulan | Çeviri — her birinde Kopyala / Temizle / Dışa Aktar (`TXT`, `SRT`, `İki Dilli SRT`, `WebVTT`, `JSONL`); yukarı kaydırmada otomatik kaydırma kilidi (**En alta in**) ve **`Ctrl+F`** arama çubuğu. Alt şerit `[bilgi]` / `[uyarı]` / `[hata]` loglarını gösterir.

**Altyazı penceresi:** küçük, her zaman üstte ve sürüklenebilir; fare üzerine gelince yazı boyutu (`Ctrl+Tekerlek` ile opaklık), tıklama-geçirgenlik, kapatma ve sağ alt boyutlandırma araçları görünür. Yüksekliğine sığan son altyazı satırlarını gösterir.

**Tek uygulama sesi:** hedef programı önce açın → giriş listesinden **Masaüstü uygulaması seç…** → küçük pencerede dost ad (`FileDescription`) ve 16×16 simgeyle programı seçin. Yalnızca o işlem ağacı dinlenir (Chrome'da aynı ağaçtaki tüm sekmeler dahildir). Uygulama kapanır/yeniden başlarsa sessizce sistem sesine dönülmez; yeniden seçmeniz istenir. Görünür penceresi olmayan arka plan işlemleri ve pencere başlıkları okunmaz.

> **İpucu — yankı önleme:** Çeviri, dinlenen hoparlörde çalıyorsa Ahenk kendi sesi dışındaki tüm uygulamaları yakalar; çeviri çalarken konuşulanlar da çevrilir. Bu yöntem başka hoparlörlerde çalan sesleri de duyar. Windows derleme 20348 öncesinde (Windows 10 dahil) kullanılamaz: orada çeviri çalarken giriş sessizlikle doldurulur ve o sıradaki konuşma çevrilmez. Bu durumda günlükte uyarı görünür; çıkışı kulaklığa alın veya **Hiçbiri** seçin.

---

## ⌨️ Konsol (CLI)

```bat
.venv\Scripts\python -m ahenk.cli --help
.venv\Scripts\python -m ahenk.cli --list-devices
.venv\Scripts\python -m ahenk.cli --dst tr
.venv\Scripts\python -m ahenk.cli --mic --src en --dst tr
.venv\Scripts\python -m ahenk.cli --device Kulaklik --src auto --dst de
```

| Bayrak | Varsayılan | Açıklama |
|---|---|---|
| `--src` | `auto` | Kaynak BCP-47 kodu veya `auto` |
| `--dst` | `tr` | Hedef BCP-47 kodu |
| `--device` | yok | Giriş/loopback aygıt adı filtresi (alt dize) |
| `--output` | yok | Çıkış hoparlör adı filtresi (alt dize) |
| `--mic` | kapalı | Sistem sesi yerine mikrofon yakala |
| `--text-only` | kapalı | Hoparlör çıkışı olmadan yalnızca metin |
| `--no-interactive` | kapalı | Konsoldan metin okumadan yalnız Ctrl+C ile çalış |
| `--list-devices` | — | Hoparlör / loopback / mikrofon listele, çık |
| `--list-langs` | — | Desteklenen dilleri ve kodlarını listele, çık |
| `--version` | — | Sürümü yazdır, çık |
| `--json` | kapalı | Betikleme için satır satır JSON akışı (JSONL) |
| `--log` | yok | Konsol çıktısını dosyaya kaydet; konuşma cümle cümle yazılır, eksik klasör oluşturulur |
| `--vad` | `0.0` | RMS sessizlik kapısı eşiği (`0.0`–`1.0`, örn. `0.01`); eşik altı ses sessizlikle doldurulur, paket akışı korunur |
| `--volume` | `1.0` | Çeviri sesi kazancı (`0.0`–`2.0`) |
| `--glossary` | yok | Özel sözlük terimleri (satır / `;` ayrılmış veya `@dosya.txt`) |
| `--prompt` | yok | Ek çeviri talimatı (`system instruction`) |
| `--model` | varsayılan | Gemini Live model adı |
| `--api-key` | yok | Kabuk geçmişinde ve süreç listesinde görünür; `GEMINI_API_KEY`, `.env` veya arayüzü tercih edin |

Durdurmak için `q` + Enter veya Ctrl+C (`--no-interactive` modunda doğrudan Ctrl+C). `ahenk.cli` / `Ahenk-cli.exe` hiçbir `tkinter` veya `gui` modülünü yüklemez ve geçici ağ kopmalarında otomatik yeniden bağlanır. `--json` modunda `heard / trans / latency / detected_src / log` türlerinde satırlar üretilir.

---

## 🌍 Diller

Kaynak: **Otomatik + 78 dil**. Hedef: **78 dil** — Google Gemini Live Translate'in resmi olarak desteklediği tüm diller ([languages.py](ahenk/core/languages.py); CLI'da tam liste için `python -m ahenk.cli --list-langs`).

Sık kullanılan diller listenin başında yer alır:

| Arayüz adı | Kod | Arayüz adı | Kod |
|---|---|---|---|
| İngilizce | `en` | Japonca | `ja` |
| Türkçe | `tr` | Çince (Basitleştirilmiş) | `zh-CN` (`zh-Hans`) |
| Almanca | `de` | Çince (Geleneksel) | `zh-TW` (`zh-Hant`) |
| Fransızca | `fr` | Korece | `ko` |
| İspanyolca | `es` | Hintçe | `hi` |
| İtalyanca | `it` | Lehçe | `pl` |
| Portekizce (Brezilya / Portekiz) | `pt-BR` / `pt-PT` | Ukraynaca | `uk` |
| Rusça | `ru` | Endonezce | `id` |
| Arapça | `ar` | Vietnamca | `vi` |
| Felemenkçe | `nl` | İsveççe | `sv` |

<details>
<summary>Diğer 57 desteklenen dil</summary>

Afrikaanca (`af`), Akanca (`ak`), Amharca (`am`), Arnavutça (`sq`), Azerbaycanca (`az`), Baskça (`eu`), Belarusça (`be`), Bengalce (`bn`), Birmanca (`my`), Bulgarca (`bg`), Cavaca (`jv`), Çekçe (`cs`), Danca (`da`), Ermenice (`hy`), Estonca (`et`), Farsça (`fa`), Filipince (`fil`), Fince (`fi`), Galiçyaca (`gl`), Guceratça (`gu`), Gürcüce (`ka`), Hausaca (`ha`), Hırvatça (`hr`), İbranice (`he`), İzlandaca (`is`), Kannadaca (`kn`), Katalanca (`ca`), Kazakça (`kk`), Kinyarvandaca (`rw`), Kmerce (`km`), Laoca (`lo`), Letonca (`lv`), Litvanca (`lt`), Macarca (`hu`), Makedonca (`mk`), Malayalamca (`ml`), Malayca (`ms`), Marathice (`mr`), Moğolca (`mn`), Nepalce (`ne`), Norveççe (`no`, `nb`), Özbekçe (`uz`), Pencapça (`pa`), Rumence (`ro`), Sırpça (`sr`), Sinhalaca (`si`), Sintçe (`sd`), Slovakça (`sk`), Slovence (`sl`), Sundaca (`su`), Svahilice (`sw`), Tamilce (`ta`), Tayca (`th`), Teluguca (`te`), Urduca (`ur`), Yunanca (`el`), Zuluca (`zu`).

</details>

Kaynak **Otomatik** (`auto`) iken `language_codes` boş bırakılır, dili model algılar; hedefte Otomatik yoktur. Arapça, Farsça, İbranice, Sintçe ve Urduca çıktılarında sağdan-sola (RTL) metin yönü desteklenir.

---

## 🔑 API anahtarı

Depoda anahtar yoktur. [AI Studio](https://aistudio.google.com/apikey) üzerinden ücretsiz oluşturun.

Öncelik sırası (`config.resolve_api_key`):

1. CLI `--api-key` (kabuk geçmişine yazar — kaçının)
2. `GEMINI_API_KEY` — ortam değişkeni veya proje kökündeki `.env` (`python-dotenv`)
3. Kayıtlı `config.json` → `api_key` (arayüzde Kaydet; ortam değişkeni varken o kullanılır ve diske yazılmaz; arayüzdeki **Test** düğmesi anahtarı gerçek Live modeline karşı doğrular)

`.env` örneği — **commit etmeyin** (`.gitignore` içinde):

```
GEMINI_API_KEY=buraya-anahtariniz
```

> Sızan anahtarı AI Studio'dan iptal edin. Ekran görüntüsü, issue, PR veya `--api-key` ile paylaşmayın. Testlerdeki `sk-test` / `sk-live-1` değerleri sahtedir.

---

## 📁 Yerel ayarlar ve dosyalar

Git'e düşmez. Testlerde `VOICE_TRANSLATE_CONFIG` (veya `AHENK_CONFIG`) ile yol değiştirilebilir.

| İşletim sistemi | Yapılandırma dosyası |
|---|---|
| Windows | `%APPDATA%\Ahenk\config.json` |
| Linux / macOS | `$XDG_CONFIG_HOME/Ahenk/config.json` veya `~/.config/Ahenk/config.json` |

Aynı klasörde: `logs/ahenk.log` (dönen günlük, 1 MB × 2 yedek) ve `history.jsonl` (oturum geçmişi, 2 MB'ta devir). Dublaj sırasında ayrıca `dub_restore.json` oluşur: kısılan seslerin önceki düzeyini tutar, Ahenk çökerse sonraki açılışta geri yükler ve kendini siler.

| Konu | Davranış |
|---|---|
| 🔒 **Anahtar saklama** | Windows'ta DPAPI (`CryptProtectData`, kullanıcı oturumuna bağlı) ile şifreli; Unix'te dosya `0600` izinli |
| 🧾 **Saklanan alanlar** | `api_key`, `input_device`, `input_application`, `output_device`, `src_lang`, `dst_lang`, `theme`, `ui_lang`, pencere/overlay geometrisi, `overlay_alpha`, `overlay_open`, `overlay_lines`, `overlay_hide_s`, `transcript_font_size`, `glossary`, `dub_mute_source`, `dub_background`, `dub_ducking`, kısayollar + `push_to_talk`, `save_history` |
| 🛡️ **Bozuk dosya** | JSON bozulursa her bozuk içerik `.bak` olarak yedeklenir ve kurtarılabilen alanlar geri yüklenir; bilinmeyen alanlar korunur |
| 🔒 **Okunamayan dosya** | Kısa süre yeniden denenir; açılışta yine okunamazsa varsayılanlarla çalışılır ve dosyanın üzerine yazılmaz |

---

## 🔐 Gizlilik ve güvenlik

- Yakalanan ses ve üretilen çeviri Google'a gönderilir. Model: `models/gemini-4-live-translate`. Ücret ve kota [Gemini API](https://ai.google.dev/) şartlarına bağlıdır.
- Anahtar ve tercihler yalnızca bu makinedeki `config.json`'da durur.
- Depoda gerçek anahtar, `.env` veya `config.json` yoktur. Yok sayılanlar: `.env`, `.env.*`, `config.json`, `.venv/`, `dist/`, `build/`, `*.spec`, `*.exe`.
- Git geçmişi taranmıştır; gerçek anahtar yoktur. Commit e-postası GitHub noreply'dir.

> Bu uygulama sesinizi üçüncü taraf bir API'ye gönderir. Hassas içerikte kullanmadan önce bunu kabul edin.

---

## 🗂️ Proje yapısı

```
ahenk.bat             venv + menü + derleme başlatıcısı
ahenk/                uygulama paketi
├─ main.py            masaüstü giriş noktası (python -m ahenk)
├─ cli.py             konsol arayüzü (python -m ahenk.cli); Tkinter içermez
├─ core/              her katmanın kullandığı temel
│  ├─ config.py       ayar dosyası, DPAPI şifreleme, anahtar önceliği
│  ├─ i18n.py         arayüz metinleri (tr/en)
│  ├─ languages.py    dil adı → BCP-47, RTL desteği
│  ├─ logger.py       dosya günlüğü ve konuşma geçmişi (history.jsonl)
│  ├─ errors.py       katmanlar arasında paylaşılan hata türleri
│  └─ meta.py         sürüm, başlık, yazar
├─ audio/             ses
│  ├─ devices.py      aygıt listesi, hız/kanal yedeği, eşleme
│  ├─ device_watch.py aygıt takma/çıkarma ve varsayılan değişimi
│  ├─ capture.py      yakalama hattı, yankı koruması, sessizlik kapısı
│  ├─ playback.py     çeviri oynatma, birikince hızlanma
│  ├─ dsp.py          yeniden örnekleme, PCM16 ↔ float, yumuşak geçiş
│  ├─ applications.py görünür masaüstü uygulamaları ve adları
│  ├─ process_audio.py tek uygulamanın sesini yakalama
│  └─ source_mute.py  dinamik dublaj: kaynak sesini kısma ve geri yükleme
├─ translation/       çeviri
│  ├─ loop.py         Gemini oturumu: bağlantı, gönder → al, aygıt değişimi
│  ├─ reconnect.py    yeniden deneme kuralları (arayüz + konsol)
│  ├─ latency.py      konuşma → çeviri süresi ölçümü
│  └─ export.py       TXT, SRT, iki dilli SRT, WebVTT, JSONL
├─ system/            Windows hizmetleri: kısayollar, bildirimler, tek örnek, COM
├─ update/            güncelleme
│  ├─ updater.py      sürüm denetimi, SHA-256, exe değişimi ve geri alma
│  └─ changelog.py    sürüm notlarını okuma
├─ gui/               Tkinter arayüzü
│  ├─ app.py          ana pencere, ileti kuyruğu, kapanış
│  ├─ theme.py        palet, ölçek, yazı tipleri
│  ├─ paint.py        pencereleri ve toplu değişiklikleri tek karede gösterme
│  ├─ win32.py, png.py Win32 ve PNG yardımcıları
│  ├─ panels/         ana pencerenin parçaları: oturum, aygıtlar, transkript, dublaj, tema
│  ├─ windows/        ayarlar, geçmiş, altyazı, uygulama seçici, hakkında, güncelleme, sürüm notları
│  └─ widgets/        düğmeler, açılır liste, kaydırıcı, arama çubuğu, uygulama listesi
└─ assets/            simge ve logolar
docs/                 sürüm notları, katkı ve güvenlik belgeleri, yapılacaklar, İngilizce README
packaging/            Ahenk.spec, build.bat, exe giriş betikleri, exe sürüm bilgisi
requirements/         app.txt (uygulama), dev.txt (geliştirme), lock.txt (CI ve yayın için sabit sürümler)
tests/                ahenk/ ile aynı klasörler + ui/ (ağ yok; aygıt testi atlanabilir)
```

Bağımlılık yönü tektir: `gui` → `translation` → `audio` → `system` → `core`. `update` yalnız `core` kullanır. Alt katman üsttekini içe aktarmaz; `tests/test_structure.py` bunu denetler.

---

## 📦 Tek dosyalık derleme

`ahenk.bat` → `3`, veya doğrudan:

```bat
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\python -m PyInstaller --noconfirm --clean packaging/Ahenk.spec
```

Çıktılar: `dist\Ahenk.exe` (arayüz), `dist\Ahenk.exe.sha256` ve `dist\Ahenk-cli.exe` (konsol). `dist/`, `build/` ve `*.exe` git'te yoktur. Exe, Gemini anahtarınızı sizden ister; anahtar gömülü değildir.

---

## 🔄 Otomatik güncelleme

Yalnızca Windows onefile `Ahenk.exe` dağıtımında etkindir. Uygulama açılışta son kararlı GitHub Release'i denetler; **Hakkında → Güncellemeleri denetle** ile elle de bakılabilir.

**Neler değişti?** Yeni sürüm bulununca ana pencerede **v… hazır** düğmesi çıkar. Düğme, kurulu sürümünüzden sonraki bütün sürümlerin notlarını arayüz dilinde gösteren pencereyi açar; **Şimdi güncelle** kurulumu başlatır, **Sonra** pencereyi kapatır. Kurulu sürümün notları **Hakkında → Yenilikler** altındadır. Notlar alınamazsa güncelleme yine yapılabilir.

Güncelleme onaylanınca:

1. Yalnız `TheRaven815/voice_translate` deposundaki `Ahenk.exe` indirilir (izin verilen GitHub host'ları + URL şeması denetimiyle).
2. Dosya boyutu ve GitHub asset digest'i veya `Ahenk.exe.sha256` içindeki SHA-256 doğrulanır.
3. Çalışan uygulama kapatılır, exe aynı dizinde atomik olarak değiştirilir ve yeni sürüm başlatılır.
4. Yeni sürümün açılışı doğrulanamazsa önceki exe otomatik geri yüklenir.

İstemciler GitHub API'ye anahtarsız eriştiği için depo **public** olmalıdır. Yayın için `ahenk/core/meta.py`, `pyproject.toml` ve `packaging/version_info.txt` sürümlerini eşitleyin, `docs/CHANGELOG.md` dosyasına `## vX.Y.Z — tarih` başlığı altında `### Türkçe` ve `### English` notlarını yazıp `vMAJOR.MINOR.PATCH` etiketi gönderin:

```bat
git tag v1.0.0
git push origin v1.0.0
```

`.github/workflows/release.yml` testleri çalıştırır, onefile exe'leri derler, sertifika secret'ı (`WINDOWS_CERT_PFX_BASE64`) tanımlıysa `signtool` ile Authenticode imzalar, SHA-256 dosyasını üretir ve GitHub Release'e yükler. Sürüm sayfasının metni `docs/CHANGELOG.md` dosyasından alınır; güncelleme penceresi de bu metni gösterir. Sürüm numaraları uyuşmazsa veya notlardan biri eksikse yayın durur. Taslak ve ön sürümler istemcilere sunulmaz.

> SHA-256 aktarım bozulmasını ve yanlış dosyayı engeller; `WINDOWS_CERT_PFX_BASE64` ve `WINDOWS_CERT_PASSWORD` repository secret'ları eklendiğinde Authenticode imzası otomatik uygulanır.

---

## 🧪 Test

Ağ çağrısı yok — istemci taklit edilir.

```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
```

| Dosya | Kapsam |
|---|---|
| `tests/core/test_config.py` | Kayıt, anahtar önceliği, bozuk JSON kurtarma |
| `tests/ui/` | Başlat, paneller, duraklatma, arama, dışa aktarma, uygulama simgeleri, sınırlı bellek |
| `tests/test_structure.py` | Katmanların bağımlılık yönü |
| `tests/test_cli.py` | Konsol bayrakları, JSONL akışı, sıfır-Tkinter ve yeniden bağlanma |
| `tests/core/test_logger_i18n.py` | Günlük, geçmiş, yerelleştirme tamlığı |
| `tests/update/` | Sürüm seçimi, SHA-256, atomik değişim, geri alma, sürüm notları |
| `tests/translation/test_live_translate.py` | Resample/FIR doğruluğu, transkript birleştirme, hız yedeği, sahte oturum |
| `tests/audio/test_source_mute.py` | Dinamik dublaj, ducking, süreç ağacı önbellekleme |
| `tests/translation/test_connection_recovery.py` | Akıllı yeniden bağlanma ve bildirim eşikleri |

`test_duplex_with_real_devices_stays_alive` gerçek ses aygıtı ister; yoksa atlanır (`-m "not device"` ile CI'da atlanır).

---

## 🛠️ Sorun giderme

| Belirti | Çözüm |
|---|---|
| `GEMINI_API_KEY bulunamadı` | AI Studio'dan anahtar alın; `.env`, ortam değişkeni veya arayüzde Kaydet / Test |
| `Loopback cihaz bulunamadı` | Windows hoparlör aygıtını denetleyin; listeyi **Yenile**; başka çıkış deneyin |
| Uygulama seçim penceresi boş | Programı açın, penceredeki **Yenile** düğmesine basın; görünür penceresi ve masaüstü işlemi olmalı |
| Seçili uygulama kapandı | Programı yeniden açın, **Masaüstü uygulaması seç…** üzerinden yeniden seçin |
| Ses kesik / gecikmeli | Çıkışı **Hiçbiri** yapıp metni izleyin; ağı ve API kotasını denetleyin |
| Çeviri yok, Duyulan var | Hedef dili ve model erişimini (`gemini-4-live-translate`) denetleyin |
| Mikrofon 48 kHz açılmıyor | Ahenk `48000 → 44100 → 32000 → 24000 → 16000 Hz` ve stereo → mono yedeklerini otomatik dener; hâlâ açılmazsa Windows Kayıt ayarlarından sürücüyü/biçimi denetleyin |
| Kısa kesinti uyarısı | Kablosuz aygıtlarda yaygındır, akış sürer; sürerse aygıtı/sürücüyü gözden geçirin |
| Python bulunamadı | [python.org](https://www.python.org/downloads/) — kurulumda PATH seçeneği |
| Tk penceresi açılmıyor | `python -m ahenk` — tkinter resmi Windows kurulumuyla gelir |
| Derleme hatası | `ahenk.bat` → `4` sonra `3`; antivirüsün `dist\` klasörünü kilitlemediğinden emin olun |

---

## 📄 Lisans

Bu proje [MIT Lisansı](LICENSE) ile lisanslanmıştır.

Diğer belgeler: [Sürüm notları](docs/CHANGELOG.md) · [Katkı](docs/CONTRIBUTING.md) · [Güvenlik](docs/SECURITY.md) · [Yapılacaklar](docs/YAPILACAKLAR.md)

<div align="center">

**Ahenk 1.0.0** · Enes Eliağır · [Sorun bildir](https://github.com/TheRaven815/voice_translate/issues) · [Sürümler](https://github.com/TheRaven815/voice_translate/releases)

</div>
