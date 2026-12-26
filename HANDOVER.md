# HANDOVER — NEURO-YKS 2027 OS (Web + Telefon/Tablet APK · Antigravity Otomatik Kurulum Rehberi)

> **Bu dosya, arkadaşının kendi Antigravity (veya başka bir AI kodlama aracı) asistanına verildiğinde sistemi sıfırdan, tamamen ona özel — ister sadece Web, ister 7/24 bulut senkronlu + OTA güncellemeli + üst bildirim kronometreli Android Telefon/Tablet APK'lı — olarak kurması için hazırlanmış eksiksiz devir şartnamesidir.**
>
> **Durum:** Temiz (Fresh) şablon — **sıfır kişisel veri, sıfır anahtar, sıfır keystore, sıfır sabit bulut URL'si**. Her öğrenci kendi yapay zekasıyla kendi yol haritasını, kendi D1 veritabanını ve kendi APK'sını sıfırdan üretir.

---

## 0. Başlangıç — Kendi Antigravity'ne Yapıştıracağın İlk Mesaj

Bu klasörü bilgisayarına indir, **Antigravity**'de aç ve sohbete şunu yapıştır:

```text
Bu klasördeki HANDOVER.md ve README.md dosyalarını baştan sona oku ve NEURO-YKS 2027 OS sistemini benim için sıfırdan kur.
1. Önce Python ortamını kontrol et.
2. Beni tanımak için HANDOVER.md Bölüm 3'teki soruları kısa turlar halinde sor (şablonda yazan eski kitap/yayınevi isimlerini bende varmış gibi asla kullanma!).
3. Cevaplarıma göre kendi yol haritamı, vault/*.json dosyalarımı, ilk 14 günlük programımı ve .agents/rules/neuro-yks-coach.md kuralımı sıfırdan oluşturup Web panelini başlat.
4. İstersem bana özel çevrimdışı öncelikli Android APK (v1.2.0 üst bildirim kronometreli) ve Bölüm 7'deki 7/24 sıfır-IP Cloudflare Workers + D1 bulut senkronunu da tek komutla kur.
```

---

## 1. AI Asistanı İçin Zorunlu Kurulum Akışı

Kullanıcı bu dosyayı verdiğinde sırasıyla şu adımları uygula:

1. **Ortamı Kontrol Et (Sıfır Bağımlılık)**
   - `python --version` ile Python 3.10+ yüklü mü kontrol et.
   - Çekirdek Web OS (`app/server.py` ve `app/engine.py`) **yalnızca Python standart kütüphanesiyle** çalışır; ek paket kurulumu gerekmez.
   - **Tablet / PDF / XNotes / Syncthing / ADB kurulumu YAPMA** — bu sürüm **Web OS + AI sohbet koçluğu + isteğe bağlı Android Telefon APK** içindir.

2. **Kişiselleştirme Görüşmesi Yap (Bölüm 3)**
   - **Varsayım yapma, şablon hedef veya kaynak uydurma.**
   - **ZORUNLU — Hardcoded Kaynakları Tamamen Es Geç:** `vault/curriculum.json`, `vault/master_plan.json`, `vault/profile.json` veya başka herhangi bir şablon dosyada önceden yazılı duran kitap, yayınevi, fasikül, deneme, video kanalı veya platform isimlerinin tamamı **sadece örnektir**. Öğrencide bunlar varmış gibi **asla** davranma; tümünü sil/değiştir ve **yalnızca öğrencinin sohbet sırasında bizzat söylediği kaynakları** (hiç kitap belirtmediyse yayınevsiz genel konu başlıklarını) kullan!
   - Bölüm 3'teki soruları kullanıcıya samimi, kısa ve cevaplaması kolay biçimde sor (tek seferde değil, kısa turlar halinde).

3. **Sistemi Sıfırdan Öğrenciye Göre Çiz (Bölüm 4)**
   - `vault/profile.json` → Öğrencinin adı (Saga haritasındaki piyonda görünür), sınav yılı/alanı, hedef sıralama/netleri, güçlü/zayıf yönleri, günlük rutini, kaynak envanteri (`resources`), koç üslubu tercihi (`coach_persona`).
   - `vault/curriculum.json` → Öğrencinin alanına (`SAY` / `EA` / `SÖZ` / `DİL`) göre dersler, konular, `roi` öncelikleri, bildiği konuların başlangıç `progress` yüzdeleri ve `boss_fights` listesi. *(Mevcut dosya 9–12 klasik MEB SAY iskeletidir; öğrenci farklı alandaysa veya farklı sıralama istiyorsa tamamen yeniden düzenle.)*
   - `vault/master_plan.json` → `exam_date`, `target_band`, `weekly_tempo`, `monthly_milestones`, `zones` (7 biyom) ve `saga_stones` (28 taş) yapısını **öğrencinin kendi takvimi ve temposuna göre** oluştur.
   - `vault/exams.json` → Öğrencinin paylaştığı geçmiş denemeler varsa `tyt` / `ayt` dizilerine işle; yoksa boş bırak.
   - `vault/economy.json` → Nöro-Kredi (`NC`) Ödül Dükkanındaki mola/ödül kalemlerini (`shop_items`) öğrencinin gerçekten sevdiği ödüllerle güncelle (oyun, dizi, YouTube, yürüyüş, müzik, kahve vb.).
   - `vault/sprint.json` → İlk sprint başlığını, odak derslerini ve görevlerini oluştur.
   - `vault/daily_schedule.json` → Bugünün tarihinden itibaren **ilk 14 günlük**, öğrencinin gerçekçi süresine ve sıkılma eşiğine uygun dengeli programı oluştur; `active_date` değerini bugüne (`YYYY-MM-DD`) ayarla.
   - `coach/ACTIVE_SPRINT.md` → Bugünün kısa özet tablosunu yaz.
   - `.agents/rules/neuro-yks-coach.md` → Öğrencinin alanı, hedefi, kaynakları ve **tercih ettiği koçluk tonuna** göre güncelle.

4. **Web Panelini Başlat & Doğrula (Bölüm 5)**
   - `python app/engine.py brief` çalıştırarak tüm JSON şemalarının hatasız yüklendiğini doğrula.
   - `python app/server.py` (Windows'ta `BASLAT_KOC.bat`) çalıştır ve `http://127.0.0.1:8727` adresinin açıldığını kontrol et.
   - Kullanıcıya kısa ve net bir özetle *"hazır, şu an panelde bugünün görevleri açık"* bilgisini ver.

---

## 2. Sistem Mimarisi (Sade Web-Only Yapı)

- **Backend:** Python 3 standart HTTP sunucusu (`app/server.py`, `http://127.0.0.1:8727`). Tüm veriler yerel `vault/*.json` dosyalarında **atomik yazım** (`.tmp` → `os.replace`) ve **günlük otomatik yedek** (`vault/backups/YYYY-MM-DD/`) ile saklanır.
- **Frontend:** Vanilla HTML/CSS/JS SPA (`app/web/`), her 3 saniyede bir `/api/version` kontrolüyle canlı disk senkronu yapar. Sohbette AI'ın yaptığı her güncelleme tarayıcıya 3 saniye içinde yansır.
- **Çekirdek Dosyalar:**
  - `app/server.py` — Yerel REST API & Web OS sunucusu (`127.0.0.1:8727`)
  - `app/engine.py` — XP / Nöro-Kredi / Seviye / Rozet oyunlaştırması, Tükenme Kalkanı, Boss Arena, otomatik günlük eksik dağıtımı (`reconcile`) ve CLI
  - `app/web/` — İnteraktif Web OS arayüzü (Günlük Program, Kronometre, Hata=Loot Kasası, Denemeler, Ödül Dükkanı, Sefer Haritası / Saga Patikası)
  - `app/build_apk.py` + `TELEFON_APK_BUILD.bat` + `mobile_apk/` — Offline-first `v1.2.0` Android telefon/tablet APK derleyicisi ve kaynak projesi (gizli imzalama anahtarı/keystore içermez; kurulumda öğrenci kendi yerel anahtarını üretir)
  - `app/mobile_sync.py` — İdempotent (`client_op_id`) yerel/uzak senkron ve gün mutabakat motoru
  - `app/cloud_sync.py` + `worker_api/` + `schema.sql` — 7/24 sıfır-IP **Cloudflare Workers (`*.workers.dev`) + D1** hash-delta çift yönlü bulut senkron katmanı
  - `app/prepare_d1_and_link.py` — Chunked D1 başlangıç yüklemesi (`<= 30 KB` sorgular) + özel token'lı APK indirme linki hazırlayıcı
  - `scripts/setup-cloud.ps1` — Tek komutla kişisel D1 + Worker + anahtar + imzalı APK + özel indirme linki kurulumu
  - `scripts/publish-release.ps1` — Tek komutla sürüm artırma, test, APK derleme ve OTA güncelleme yayını (`-DeployCloud` ve isteğe bağlı `-UploadGitHub`)
  - `app/build_pwa.py` + `deploy_pwa.bat` — Opsiyonel statik PWA paketleyici
  - `.agents/rules/neuro-yks-coach.md` — Her yeni sohbette otomatik aktif olan kalıcı koçluk kuralı
  - `.agents/skills/yks-coach-council/SKILL.md` + `coach/council/` — *"konseyi topla"* dediğinde çalışan 6 uzman ajanlı paralel değerlendirme konseyi
  - `coach/SYSTEM_ARCHITECTURE.md`, `coach/DIAGNOSTIC_PROTOCOLS.md`, `coach/ACTIVE_SPRINT.md` — Pedagojik mimari ve günlük akış dokümanları

> **Not:** `app/` içindeki yardımcı modüllerin bazıları (`mastery_engine.py`, `test_analysis_core.py` vb.) `server.py`/`engine.py` uyumluluğu için tutulmuştur; tabletsiz kullanımda bunları yapılandırmana gerek yoktur.

---

## 3. Antigravity'nin Öğrenciye Soracağı Özelleştirme Soruları

AI asistanı kurulumda **ezbere bir plan çıkarmak yerine** aşağıdaki sorularla öğrencinin profilini çıkarır:

### A. Kimlik & Hedef
1. **İsmin / takma adın ne?** (Web panelde ve 3D Saga haritasındaki piyonda bu isim görünecek.)
2. **Hangi sınava ve alandan hazırlanıyorsun?** (`2027 YKS` / başka yıl — `SAY`, `EA`, `SÖZ` veya `DİL`.)
3. **Hedef sıralaman ve hayalindeki bölüm/üniversite ne?** (Buna göre hedef TYT ve AYT net bandını birlikte belirleyelim.)
4. **Şu an okul / mezun / kurs durumun ne?** (Günün hangi saatleri dolu, hangi saatler çalışmaya müsait?)

### B. Mevcut Seviye & Kaynaklar
5. **En son TYT ve AYT deneme netlerin nedir?** (Ders ders yaklaşık bilmen bile yeter; hiç deneme çözmediysen sıfırdan başlayalım.)
6. **En güçlü 2 dersin ve en çok zorlandığın / ertelediğin 2 dersin hangileri?**
7. **Elinde hangi basılı kitaplar / soru bankaları / denemeler var?** (Hangi videolardan / hocalardan çalışıyorsun?)

### C. Zaman, Tempo & Dikkat Yapısı
8. **Hafta içi ve hafta sonu gerçekçi olarak günde kaç saat çalışabilirsin?** *(Ulaşılamaz hayal değil, "kötü günde bile tutabileceğin" süreyi söyle.)*
9. **Çalışırken seni en çok ne bozuyor?** (Örn: masaya oturamamak / başlama duvarı, aynı dersten çabuk sıkılmak, yanlış görünce moral bozulması/tilt, telefona kaymak, aşırı çalışıp ertesi gün çökmek, mükemmeliyetçilik.)
10. **Tek oturuşta kaç dakika rahat odaklanabiliyorsun?** (25 dk? 40 dk? 60 dk? Yoksa serbest akış kronometresi mi daha iyi?)

### D. Oyunlaştırma & Koçluk Üslubu
11. **Ödül Dükkanında (Nöro-Kredi ile satın alacağın suçluluksuz molalarda) neler olsun?** (Örn: 15 dk YouTube, 1 bölüm anime/dizi, 30 dk oyun, kahve/yürüyüş vb.)
12. **Koçun (Antigravity) sana nasıl konuşsun?**
    - Kısa ve net aksiyon odaklı (*"programı güncelle, uzun yazma"*)?
    - Yoksa detaylı açıklama ve ara sıra motive edici mi?
    - Haftada bir **6 Uzman Koç Konseyi** ile sert/nesnel değerlendirme ister misin?
13. **Telefon kullanımı nasıl olsun?** (Sadece bilgisayardan Web mi, yoksa **Android Telefon APK**'sı derleyelim mi — ya da tarayıcıdan PWA mı?)

---

## 4. `vault/*.json` Şema Referansı (Hızlı Rehber)

| Dosya | Amaç |
| :--- | :--- |
| `profile.json` | İsim, alan, hedef, kaynaklar, günlük rutin, koç üslubu, XP/Lv/Rozet |
| `curriculum.json` | `boss_fights` + `subjects[].topics[]` (`id`, `name`, `grade`, `roi`, `progress`, `status`, `boss`) |
| `master_plan.json` | `exam_date`, `target_band`, `weekly_tempo`, `zones` (7 biyom), `saga_stones` (28 taş) |
| `daily_schedule.json` | `active_date` + `days[]` (günlük görevler) |
| `sprint.json` | Aktif sprint başlığı ve `missions[]` |
| `exams.json` | `{"tyt": [], "ayt": []}` deneme geçmişi |
| `economy.json` | Nöro-Kredi (`NC`) bakiyesi ve `shop_items[]` |
| `active_session.json` | Canlı kronometre durumu (`active_flow: null` ile başlar) |
| `mistakes.json` | Hata = Loot kayıtları |
| `sessions.json` | Tamamlanan çalışma oturumları |
| `checkins.json` | Günlük check-in kayıtları |

### `daily_schedule.json` Günlük Görev Örneği
```json
{
  "date": "2027-01-02",
  "day_num": 1,
  "weekday_short": "Cmt",
  "label": "2 Oca",
  "tag": "normal",
  "theme_title": "Başlangıç Günü",
  "note": "",
  "est_minutes": 90,
  "rolled_out_count": 0,
  "missions": [
    {
      "id": "d_0102_mat1",
      "order_step": 1,
      "category": "main",
      "subject": "AYT Matematik",
      "source": "Basılı Kitap",
      "title": "Başlangıç Testi",
      "detail": "İlk 1 test — özgür akış",
      "xp": 60,
      "gold": 40,
      "load_points": 25,
      "boss_id": null,
      "boss_damage": 0,
      "done": false,
      "completed_at": null,
      "topic_id": "am_fonksiyon",
      "est_minutes": 45
    }
  ]
}
```

### `curriculum.json` Konu (`topic`) Şeması Uyarısı
- `topic.boss` alanı **bool değil dict** olmalıdır:
  ```json
  {
    "name": "Örnek Boss",
    "tier": "Raid Boss",
    "emblem": "dragon",
    "hp_max": 100,
    "hp_current": 100,
    "reward_xp": 240,
    "reward_gold": 120,
    "defeated": false
  }
  ```
- Her `subject` nesnesinde şu alanlar bulunmalıdır: `id`, `name`, `icon`, `exam_type`, `question_count`, `priority`, `rush_tag`, `source`, `realm_name`, `realm_icon`, `topics`.

---

## 5. Çalıştırma & Doğrulama Komutları

- **Windows tek tık başlatma:** `BASLAT_KOC.bat` (çift tıkla → `http://127.0.0.1:8727`)
- **Terminalden başlatma (Windows / macOS / Linux):**
  ```bash
  python app/server.py
  ```
- **Tarayıcısız arka plan:** `python app/server.py --no-browser`
- **Canlı özet & gün senkronu:**
  ```bash
  python app/engine.py brief
  python app/engine.py reconcile
  ```
- **Windows PowerShell notu:** Komut zincirinde `&&` yerine `; if ($LASTEXITCODE -eq 0) { ... }` kullan. Backend (`app/engine.py`, `app/server.py`) değiştiğinde çalışan sunucu sürecini yeniden başlat.

---

## 6. Android Telefon & Tablet APK Sistemi (Offline-First · v1.2.0)

> **Önemli izolasyon kuralı:** Her öğrenci **kendi `vault/*.json` verileri kişiselleştirildikten sonra** kendi APK'sını derler. Başka birinin derlediği `.apk` dosyasını kurarsan onun verilerini görür ve onun bulutuna yazarsın!

### Dahil Olan Mobil Özellikler
- **%100 Çevrimdışı Çalışma:** Yerel SQLite (`neuro_yks.db`) + `outbox_ops` kuyruğu. Uçak modunda bile açılır; yapılan her görev/oturum/deneme kaydı kuyruğa yazılır, internet gelince idempotent biçimde aktarılır.
- **Üstten Sabitlenen Sessiz Kronometre Bildirimi (`neuro_focus_timer_v2`):**
  - `IMPORTANCE_DEFAULT` *(ses/titreşim kapalı)* + `CATEGORY_STOPWATCH` + `sortKey("0000")` + `VISIBILITY_PUBLIC` + Android 16+ `setRequestPromotedOngoing` → telefon ve tablette **bildirim panelinin en üstünde (sıra #0)** ve kilit ekranında sabit durur.
  - Açık/Koyu temaya otomatik uyumlu özel `RemoteViews` (`● ODAKTA` / `❚❚ DURAKLATILDI` rozeti, canlı `<Chronometer>`, altın ilerleme çubuğu, `3 dk Kıvılcım` → `45 dk Akış` → `65 dk Derin Odak`).
  - **`Duraklat` / `Devam Et`:** Uygulamayı açmadan doğrudan bildirimden anında durdurur/devam ettirir (`TimerStateStore` + `nativeRev` ile sıfır saniye kaybı / sıfır hayalet dakika).
  - **`Bitir`:** Süreyi anında dondurup uygulamayı doğrudan **"Çalışma nasıl sonuçlandı?"** özet/log ekranında açar.
- **Akıllı Hash-Delta Canlı Senkron:** Uygulama açıkken her `45 sn`'de bir hafif `/api/sync/version` kontrolü yapar; PC `vault/` değişmedikçe veri indirmez (`h_<sha256>`).
- **SHA-256 Doğrulamalı OTA Güncelleyici (`OtaUpdater.kt`):**
  1. GitHub Releases CDN (`releases/latest/download/release-meta.json` — rate-limit yok),
  2. GitHub Releases REST API yedeği,
  3. Anahtarlı Cloudflare D1 `/api/sync/release` aynası *(önerilen özel mod)*.
  - `FileProvider` ile verileri silmeden **yerinde güncelleme** (`REQUEST_INSTALL_PACKAGES`).

### Ön Gereksinimler (APK Derlemek İçin)
1. **Java JDK 17–21** (`java -version`, `keytool` — önerilen: Zulu 21)
2. **Android SDK** (`ANDROID_HOME` veya `mobile_apk/local.properties` içinde `sdk.dir=...`, `compileSdk 36`)
3. **Türkçe karakter notu:** `app/build_apk.py`, proje yolu `Masaüstü` / `COACHİNG` gibi ASCII dışı karakterler içerse bile otomatik olarak `%TEMP%\neuro_yks_apk_build` saf-ASCII dizinine yansıtıp derler (AGP/aapt2 hatasını önler).

### Yerel APK Derleme (Keystore Gizlidir, Git'e Girmez!)
```powershell
python app/build_apk.py
```
*(veya Windows'ta `TELEFON_APK_BUILD.bat`)*
- İlk çalıştırmada `mobile_apk/keystore/neuro-release.jks` ve `signing.properties` **sana özel** üretilir.
- **Keystore'u silme ve kaybetme!** Aynı keystore korunduğu sürece sonraki tüm güncellemeler eski verileri silmeden doğrudan üzerine kurulur.
- Çıktı: proje kökünde `NEURO-YKS-27.apk` (USB / ADB / Drive ile telefon ve tabletine kurabilirsin).

---

## 7. Sıfır IP, 7/24 Bulut Senkronu (PC Kapalıyken Bile Çalışır · Cloudflare Workers + D1)

> **KRİTİK AĞ NOTU (Türkiye ISS'leri):** `*.pages.dev` alan adları bazı Türkiye ISS'lerinde TCP RST ile engellenmektedir (`unexpected end of stream` / `wsarecv: forcibly closed`). Bu yüzden bu şablon **Cloudflare Workers (`*.workers.dev`)** kullanır — ücretsizdir, D1 veritabanıyla aynı Edge ağındadır ve engelsiz **HTTPS 200 OK** verir.

### Antigravity / Kullanıcı İçin Tek Komut Kurulum
1. Ücretsiz bir Cloudflare hesabı aç ve bir kez giriş yap:
   ```powershell
   cmd /c "npx --yes wrangler login"
   ```
   *(Not: Windows PowerShell ExecutionPolicy `npx.ps1`'i engeller; her zaman `cmd /c "npx ..."` kullan.)*
2. Kendi benzersiz Worker ve D1 adınla tek komut çalıştır:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup-cloud.ps1 -WorkerName "adsoyad-yks-sync" -DbName "adsoyad-yks-db"
   ```
3. Bu betik otomatik olarak:
   - Kendi izole **D1 veritabanını** oluşturur ve `schema.sql` uygular,
   - `worker_api/wrangler.toml` dosyasını *(gitignore'da)* oluşturup Worker'ı yayınlar,
   - `vault/cloud_sync.json` *(gitignore'da)* içine taze rastgele **`student_key`** + **`admin_key`** üretir,
   - Anahtarları ekrana hiç basmadan Cloudflare Worker secret (`STUDENT_KEY`, `ADMIN_KEY`) olarak yükler,
   - `app/build_apk.py` ile bu adresi & `student_key`'i APK'ya gömüp imzalar (`admin_key` **asla** APK'ya konmaz!),
   - `app/prepare_d1_and_link.py` ile büyük JSON'ları **`30.000` karakterlik parçalara** bölerek *(D1 100 KB SQL sorgu limiti güvenliği)* D1'e yükler,
   - İmzalı APK'yı **192-bit tahmin edilemez token'lı özel indirme yoluna** (`/dl/<dl_token>/NEURO-YKS-27.apk`, `noindex`, `no-store`) yayınlar!

### PC Tarafı Otomatik Eşitleme
`python app/server.py` (veya `BASLAT_KOC.bat`) açıkken arka plan iş parçacığı her **`12 saniyede`** bir:
1. D1'de bekleyen telefon işlemlerini (`events`) çekip `mobile_sync.apply_sync_ops()` ile idempotent uygular ve ACK'ler,
2. Yerel `vault/` verisinin deterministik SHA-256 hash'i değiştiyse (`h_<hash>`) yeni durumu D1'e yazar *(değişmediyse sıfır yazım!)*.

Manuel test / kontrol:
```powershell
python app/cloud_sync.py status
python app/cloud_sync.py sync --force
```

---

## 8. Yeni Güncelleme Yayınlama & Güvenlik Kuralları

### Her APK Güncellemesinde Tek Komut (Özel Workers OTA — Önerilen)
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\publish-release.ps1 -Changelog "Yeni ozellik aciklamasi"
```
Eğer bulut kurduysan `-DeployCloud` ekle:
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\publish-release.ps1 -DeployCloud -Changelog "Yeni ozellik aciklamasi"
```
- `mobile_apk/app/version.properties` içindeki `VERSION_CODE` ve `VERSION_NAME` otomatik artar,
- `tests/test_mobile_sync.py` çalışır,
- Yeni APK aynı kalıcı keystore'la imzalanır,
- D1 `/api/sync/release` ve özel `/dl/<dl_token>/NEURO-YKS-27.apk` linki güncellenir,
- Telefon/tablet uygulamayı açtığında (veya *"Güncellemeyi Kontrol Et"* dediğinde) otomatik **"Yeni sürüm hazır"** kartını gösterir ve SHA-256 doğrulayarak **verileri silmeden** üzerine kurar.

### İsteğe Bağlı GitHub Releases Yedek Arşivi
- `mobile_apk/app/version.properties` içine `GITHUB_RELEASE_REPO=kullanici/repo` yazıp `-UploadGitHub` ekleyebilirsin.
- **GÜVENLİK UYARISI:** Derlenmiş `.apk` içinde kişisel `vault/` başlangıç verisi ve `student_key` bulunduğundan bu release deposunu **KESİNLİKLE `--private` (gizli)** oluştur! Asla `--public` depoya kişisel anahtarlı APK yükleme.

### Git'e Asla Commit Edilmemesi Gereken Dosyalar (`.gitignore` ile Korunur)
- `vault/cloud_sync.json`, `vault/cloud_sync_state.json`, `vault/apk_download.json`, `vault/mobile_sync.json` *(dolu token ile)*
- `mobile_apk/keystore/*`, `*.jks`, `signing.properties`, `*.apk`
- `worker_api/wrangler.toml`, `worker_api/public/`
- `mobile_apk/app/src/main/assets/seed/*`, `mobile_apk/app/src/main/assets/media/quiz-crops/`

### AI Asistanı İçin Hızlı Sorun Giderme Kontrol Listesi
- **APK kuruldu ama `pages.dev` yüzünden bağlanmıyor:** `*.pages.dev` değil `*.workers.dev` kullandığından emin ol (`vault/cloud_sync.json` → `sync_url`).
- **D1 seed'de `SQLITE_TOOBIG`:** Ham SQL yerine `python app/prepare_d1_and_link.py` kullan (`30.000` karakter chunking).
- **PowerShell `npx.ps1` ExecutionPolicy hatası:** `cmd /c "npx --yes wrangler ..."` kullan.
- **Yerel ağ testi `HTTP 400 Direct IP`:** Python proxy aktifse `urllib.request.ProxyHandler({})` ile test et.
- **ADB ile hızlı telefon/tablet kurulumu:**
  ```powershell
  $adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
  & $adb install -r .\NEURO-YKS-27.apk
  ```
- **Telefondan Web PWA (APK yerine):** `deploy_pwa.bat` veya `python app/build_pwa.py` *(not: Türkiye ISS'lerinde `workers.dev` APK senkronu `pages.dev` Web'den daha sorunsuz çalışır).*
