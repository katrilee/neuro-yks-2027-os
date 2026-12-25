# ⚡ NEURO-YKS 2027 OS — Web Tabanlı AI YKS Koçluk Sistemi

> **Sade (Web-Only), Temiz (Fresh) GitHub Şablonu** — Sıfır kişisel veri, tablet veya ekstra uygulama gerektirmez.
> Klasörü kendi **Antigravity** (veya AI kodlama aracına) açıp **[HANDOVER.md](HANDOVER.md)** dosyasını ver; sana sorular sorarak tüm sistemi ve yol haritanı sıfırdan kursun!

## Özellikler
- **Sıfır Bağımlılıklı Web OS (`http://127.0.0.1:8727`):** Python standart kütüphanesiyle çalışır; `pip install` bile gerekmez.
- **Canlı Çift Yönlü Senkron:** Panelde tıkladığın görevler/oturumlar/yanlışlar `vault/*.json` dosyasına yazılır; AI koçunun sohbette yaptığı güncellemeler 3 saniye içinde tarayıcıya yansır.
- **Oyunlaştırma & Sefer Haritası:** XP, Seviye, Nöro-Kredi (`NC`), Ödül Dükkanı, Boss Arena ve 7 biyomlu 3D Saga Patikası.
- **6 Odak & Sürdürülebilirlik Kalkanı:** Yukarı sayan özgür akış kronometresi, 3'lü kavrama hissi, günde max 1 sıkıcı mikro doz, Hata = Loot (`+15 XP / +10 NC`), Akıllı Fren (burnout önleyici) ve Telefon Karantinası (`1.25x Buff`).
- **Otomatik Günlük Eksik Dağıtımı:** Kaçan veya yarım kalan görevleri hiçbir günü boğmadan gelecek günlere dengeli dağıtır.
- **Opsiyonel Android Telefon APK (`mobile_apk/`):** Offline-first APK derleyicisi (`TELEFON_APK_BUILD.bat` / `python app/build_apk.py`) ve Wi-Fi senkronizasyonu (`app/mobile_sync.py`).
- **6 Uzman Koç Konseyi:** *"konseyi topla"* dediğinde 6 bağımsız AI rolüyle nesnel haftalık değerlendirme üretir.

## Hızlı Başlangıç (Antigravity ile Otomatik Kurulum)
1. Bu repoyu indir / klonla ve **Antigravity**'de klasörü aç.
2. Sohbete şu mesajı yapıştır:
   > *"Bu klasördeki `HANDOVER.md` dosyasını oku ve NEURO-YKS 2027 OS web koçluk sistemini benim için sıfırdan kur. Tabletim yok; bana özelleştirme sorularını sor ve kendi yol haritamı çiz."*
3. Soruları cevapla; AI senin için `vault/*.json` dosyalarını, ilk 14 günlük programını ve koç kurallarını oluşturup paneli başlatsın.

## Manuel Başlangıç
- **Windows:** [BASLAT_KOC.bat](BASLAT_KOC.bat) dosyasına çift tıkla.
- **macOS / Linux / Terminal:**
  ```bash
  python app/server.py
  ```
- Tarayıcıda `http://127.0.0.1:8727` açılır.

## Klasör Yapısı
- `app/` — Python sunucu, oyunlaştırma/planlama motoru, APK/PWA derleyicileri ve Web OS arayüzü (`app/web/`)
- `mobile_apk/` — Temiz Android APK kaynak projesi (kişisel keystore/seed içermez)
- `vault/` — Temiz (fresh) JSON şablonları
- `coach/` — Sistem mimarisi, teşhis protokolleri ve 6 uzman koç tanımları
- `.agents/` — Kalıcı AI koç kuralları ve `yks-coach-council` skill dosyası
- `HANDOVER.md` — Detaylı AI otomatik kurulum & kişiselleştirme şartnamesi

## Lisans
[MIT License](LICENSE)
