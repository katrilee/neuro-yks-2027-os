# HANDOVER — NEURO-YKS 2027 OS (Web-Only · Antigravity Otomatik Kurulum Rehberi)

> **Bu dosya, arkadaşının kendi Antigravity (veya başka bir AI kodlama aracı) asistanına verildiğinde sistemi sıfırdan, tamamen ona özel ve sadece Web üzerinden çalışacak şekilde kurması için hazırlanmış eksiksiz devir ve kurulum şartnamesidir.**
>
> **Durum:** Temiz (Fresh) şablon — **sıfır kişisel veri**, tablet/PDF/APK karmaşası yok. Her öğrenci kendi yapay zekasıyla kendi yol haritasını sıfırdan çizer.

---

## 0. Başlangıç — Kendi Antigravity'ne Yapıştıracağın İlk Mesaj

Bu klasörü bilgisayarına indir, **Antigravity**'de aç ve sohbete şunu yapıştır:

```text
Bu klasördeki HANDOVER.md dosyasını baştan sona oku ve NEURO-YKS 2027 OS web koçluk sistemini benim için sıfırdan kur.
Tabletim yok; sadece web arayüzü ve sohbet koçluğu kullanacağım.
Önce Python ortamını kontrol et, sonra beni tanıyıp sistemi bana göre özelleştirmek için HANDOVER.md Bölüm 3'teki soruları sor.
Cevaplarıma göre kendi yol haritamı, vault/*.json dosyalarımı, ilk 14 günlük programımı ve .agents/rules/neuro-yks-coach.md kuralını sıfırdan oluştur, ardından web panelini başlatıp doğrula.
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
  - `app/build_apk.py` + `TELEFON_APK_BUILD.bat` + `mobile_apk/` — Offline-first Android telefon APK derleyicisi ve kaynak projesi (gizli imzalama anahtarı/keystore içermez; kurulumda öğrenci kendi yerel anahtarını üretir)
  - `app/mobile_sync.py` — Telefon APK / PWA ile yerel Web OS sunucusu arasında çift yönlü Wi-Fi senkronizasyonu
  - `app/build_pwa.py` + `deploy_pwa.bat` — İstersen paneli ücretsiz Cloudflare Pages'e yükleyip telefondan tarayıcıda açmak için (opsiyonel)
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

## 6. Opsiyonel: Android Telefon APK Sistemi (Offline-First)

Öğrenci telefonuna native APK kurmak isterse kendi Antigravity'si bu adımları tamamen otomatik halleder:

1. **Ön Gereksinimler:**
   - **Java JDK 17+** (`java -version`) ve `keytool`
   - **Android SDK** (`ANDROID_HOME` veya `mobile_apk/local.properties` içinde `sdk.dir=...`)
   - Eksikse Antigravity kullanıcıya hangi aracın eksik olduğunu bildirip kurulumuna rehberlik eder.
2. **Kendi Yerel Keystore'unu Oluşturma (Gizlidir, Git'e Commit Edilmez!):**
   - `python app/build_apk.py` (veya Windows'ta `TELEFON_APK_BUILD.bat`) ilk çalıştırıldığında `mobile_apk/keystore/` içinde öğrenciye özel taze bir release keystore ve `signing.properties` oluşturur.
   - `mobile_apk/keystore/*`, `*.jks`, `signing.properties`, `*.apk`, `mobile_apk/local.properties` ve `mobile_apk/app/src/main/assets/seed/*` dosyaları `.gitignore` ile otomatik korunur.
3. **Derleme & Güncelleme:**
   - Öğrencinin `vault/*.json` verileri kişiselleştirildikten **sonra** derleme çalıştır:
     ```bash
     python app/build_apk.py
     ```
   - Çıktı: proje kökünde `NEURO-YKS-27.apk`.
   - Telefona USB / WhatsApp / Drive ile atıp kurabilirsin.
4. **Çift Yönlü Senkron (`app/mobile_sync.py`):**
   - Telefon ve bilgisayar aynı Wi-Fi ağındayken ve `python app/server.py` açıkken APK içindeki ayarlardan PC'nin yerel IP:8727 adresiyle otomatik eşitlenir.
   - İnternet veya PC kapalıyken **offline-first** çalışır; veriler telefonda tutulur, PC açılınca eşitlenir.

---

## 7. Opsiyonel: Telefondan Web Olarak Erişme (PWA)
APK derlemek istemiyorsan web panelini ücretsiz Cloudflare Pages'e yayınlayıp telefon tarayıcısından *"Ana Ekrana Ekle"* diyebilirsin:
- Windows: `deploy_pwa.bat`
- Terminal: `python app/build_pwa.py`
