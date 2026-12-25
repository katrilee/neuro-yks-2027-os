# NEURO-YKS 2027 OS — Sistem Mimarisi & Nöro-Strateji Kılavuzu

## 1. Stratejik Hedef & Net ROI Matematiği
- **Hedef:** `vault/profile.json` içindeki kişisel YKS hedefi (varsayılan: 2027 YKS SAY — kurulumda EA / SÖZ / DİL olarak özelleştirilebilir).
- **Kaldıraç Analizi:**
  - Deneme verileri (`vault/exams.json`) üzerinden hedef net makası hesaplanır.
  - En hızlı ve en yüksek puanlı sıçrama sağlayan konular (`vault/curriculum.json` -> `roi: "high"`) öncelikli bloklara alınır.
  - Sıkıcı/rutin TYT tekrarları, sıkılma bariyerini tetiklememek için günde en fazla **1 mikro test** halinde yayılır.

---

## 2. Altı ADHD Kalkanı

| # | Bariyer | Mekanik Çözüm | Ödül / Etki |
| :--- | :--- | :--- | :--- |
| 1 | **Başlama Duvarı** | 2 Dakikalık Kıvılcım (kitabı aç + ilk 3 soru) | `+25 XP`, `+15 NC` |
| 2 | **Sıkılma & Tekdüzelik** | Odaklı ana ders bloğu + TYT'de günde max 1 mikro test | Odak dağılmasını keser |
| 3 | **Mükemmeliyetçilik** | Modsuz Tek Standart Düzen + Otomatik Eksik Dağıtımı | Aksayan görevler denge bozulmadan sonraki günlere yayılır |
| 4 | **Yanlış Tilt'i** | Hata = Loot Kasası + 1g/3g/7g Aralıklı Tekrar | `+15 XP`, `+10 NC` / yanlış |
| 5 | **Hiperodak Çöküşü** | Tükenme Kalkanı (Overheat Meter) + Akıllı Fren | %75+ yükte durunca `+30 XP`, `+25 NC` |
| 6 | **Telefon Kaybolması** | Telefon Karantinası Buff'ı + Geri Sayımlı Ödül Dükkanı | Çalışmada **1.25x XP/NC**; molada alarmlı sınır |

---

## 3. Çift Para Birimi Ekonomisi (XP + Nöro-Kredi)
- **XP (Kalıcı İlerleme):** Asla harcanmaz; Seviye (`Lv 1 → 20+`) ve Rütbe yükseltir.
- **Nöro-Kredi (NC — Harcanabilir Dopamin):** Her test, kıvılcım, yanlış analizi ve akıllı frenle kazanılır. **Ödül Dükkanında** suçluluk duymadan zamanlı mola veya Seri Dondurucu Kalkan satın almak için kullanılır.

---

## 4. Çift Yönlü Veri Mimarisi (`vault/` + `app/`)
- Tüm veriler `vault/*.json` dosyalarında **atomik yazım** (`.tmp` → `os.replace`) ve **günlük otomatik yedek** (`vault/backups/YYYY-MM-DD/`) ile saklanır.
- `app/server.py` (yerel `127.0.0.1:8727`) ve sohbet koçu aynı çekirdek motoru (`app/engine.py`) kullanır.
- Tarayıcı paneli her 3 saniyede bir `/api/version` kontrolü yapar: sohbette koçun yaptığı her değişiklik tarayıcıya anında yansır.
