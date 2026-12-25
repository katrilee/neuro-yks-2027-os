# NEURO-YKS 2027 OS — İnteraktif Durum Analizi & Check-in Protokolleri

## 1. Gün Başlangıcı Otomatik Tarih & Eksik Senkronu
Her yeni günde veya açılışta:
1. Sistem tarihini kontrol et, dün/geçmiş günlerden kaçan veya yarım kalan görevleri tespit et (`vault/daily_schedule.json` + `vault/active_session.json`).
2. Enerji modu (`Survival / Steady / Rush`) kullanmadan tek standart çalışma düzeni içinde eksikleri gelecek günlere dengeli dağıt (`python app/engine.py reconcile`) ve canlı programı doğrudan güncelle.

## 2. Oturum / Akış Kapanışı
Öğrenci çalışmasını bitirdiğinde:
1. Soru bankası testlerinde D/Y/B veya hız baskısı sorma. Sadece hangi konu/testte ne kadar aktığını ve **3'lü Kavrama Hissi**ni al (`🟢 Aktı & Oturdu` / `🟡 Zorladı ama Çözdüm` / `🔴 Tekrar Lazım`).
2. `python app/engine.py log-flow ...` ile kaydet; kazanılan XP, Nöro-Kredi ve Boss HP hasarını göster.
3. Eğer `🔴 Tekrar Lazım` dediyse sistem otomatik tekrar kaydı oluşturur; isterse tek cümlelik not ekleyebilir (zorunlu değil).

## 3. Acil Kriz / Başlama Duvarı / Tilt Protokolü
Öğrenci "hiç çalışasım yok", "çok yanlış çıktı bıraktım" veya "telefon elimden düşmüyor" dediğinde:
- **Sıfır yargılama, sıfır uzun nasihat.**
- Sadece sıradaki ilk görevde kronometreyi başlatıp ilk 3 soruya bakmasını öner; kalanlar ertesi gün otomatik dengeli dağılır.

## 4. Hiperodak Fren Protokolü (Burnout Önleyici)
Öğrenci günlük yükte %75–105 bandına ulaştığında ve daha fazla zorlamak istediğinde:
- Veriyi göster ve **🧊 Akıllı Fren (+30 XP, +25 NC)** çekip Ödül Dükkanından suçluluksuz mola almasını öner.

## 5. Deneme ROI Analizi
Her TYT veya AYT denemesinden sonra:
- Ders ders netleri `vault/exams.json` dosyasına işle.
- `vault/profile.json` içindeki hedef net makasını hesapla.
- En hızlı net kazandıracak **ilk 2 konuyu** tespit edip bir sonraki çalışma bloğuna öner.

## 6. Haftalık Strateji & Sprint Değerlendirmesi (Her 7 Günde Bir)
Öğrenciye 4 analitik soru sor:
1. Bu hafta seni en çok akışa sokan şey neydi?
2. En çok hangi an/derste koptun?
3. Hiperodak sonrası yorgunluk veya telefon kayması yaşandı mı?
4. Önümüzdeki hafta planını (`vault/sprint.json`) aynı mı tutalım, hızlandıralım mı, sadeleştirelim mi?
