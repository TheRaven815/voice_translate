# Ahenk: Yapılacaklar

Yalnız açık maddeler. Biten bir madde silinir, değişikliği `CHANGELOG.md` dosyasına yazılır.

## Düşük çaba

- [ ] **Çeviri sesi düzeyi kaydırıcısı.** Altyapı hazır (`volume`), arayüz sabit `1.0` gönderiyor.
- [ ] **Sessizlik eşiği ve ek çeviri talimatı ayarları.** `ahenk/translation/loop.py` ikisini de alıyor (`vad_threshold`, `system_instruction`), CLI'da `--vad` ve `--prompt` var, arayüzde yok.
  - `ahenk/core/config.py` içinde sakla: eşik 0,0–0,05 aralığında, talimat metin olarak.
  - Eşik kaydırıcısı oturum yeniden başlamadan uygulansın ve giriş göstergesiyle birlikte görünsün. Talimat değişince oturum ayarı yenilensin.

## Orta çaba

- [ ] **Sistem tepsisi.** `ahenk/system/notifications.py` simge eklemeyi ve bildirimi zaten yapıyor.
  - Menü: göster/gizle, başlat/durdur, duraklat, altyazı, çeviri sesini kapat, çıkış.
  - "Kapatınca tepside kal" ayarı varsayılan olarak kapalı olsun; açıkken pencere kapansa da çeviri ve altyazı sürsün, ilk seferde bilgi verilsin.
  - Bildirim simgesine tıklanınca pencere açılsın, çıkışta simge silinsin.
- [ ] **Ses karakteri seçimi.** Önce modelin `speech_config` / `voice_name` desteklediğini doğrula. Destekliyorsa ayar, `--voice` bayrağı ve Ayarlar'da liste ekle; model reddederse varsayılan sesle yeniden dene.
- [ ] **Dil listesinde arama kutusu ve son kullanılan diller.** 78 dilde seçimi hızlandırır.
- [ ] **Geçmişi dışa aktarma ve tarihe göre süzme.** Pencere şu an yalnız son kayıtları gösteriyor.
- [ ] **Tanılama paketi.** Sürüm, aygıtlar, günlük ve anahtarsız ayarları tek dosyada toplayan düğme.

## Yüksek çaba

- [ ] **CLI'da uygulama yakalama ve dublaj, iki yönlü toplantı modu.**
  - CLI: `--list-apps`, `--app <exe veya PID>` ve dublaj bayrakları. Kapanışta kısılan ses düzeyleri geri yüklenmeli.
  - Toplantı modu: ters dil çiftleriyle iki bağımsız `SystemAudioLoop`. Giden çevirinin sanal çıkışı, gelen taraf tarafından yakalanmamalı.
