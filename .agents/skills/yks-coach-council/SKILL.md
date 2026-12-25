---
name: yks-coach-council
description: >-
  Runs the NEURO-YKS 2027 6-agent objective coaching council (Strategy ROI, Schedule Balancer,
  Error Diagnostician, SAY Subject Tutor, Cognitive Pace Coach, and Devil's Advocate) in parallel
  via run_workflow on live vault/*.json data, then synthesizes a single decisive, zero-fluff action
  report saved to coach/council/reports/. Use when the user asks to "konseyi topla", "tüm koçlar
  baksın", "haftalık değerlendirme", "nesnel analiz", or wants multi-perspective coaching feedback.
---

# NEURO-YKS 2027 — 6 Uzman Koç Konseyi

Bu skill, öğrencinin gerçek `vault/*.json` telemetrisini **tek bir bakış açısı yerine 6 bağımsız, nesnel, kanıt-odaklı uzman subagent** ile paralel değerlendirip çapraz denetlenmiş tek bir eylem planına dönüştürür.

## Konsey Üyeleri (`coach/council/agents/`)
1. **`strategy-roi-coach`** — Net/saat getirisi (ROI), hedef makası, öncelik & takas maliyeti
2. **`schedule-balancer`** — Gerçek tempo vs plan sapması, darboğaz günleri, 2 sf/gün & denge kuralları
3. **`error-diagnostician`** — Bekleyen incelemeler, kök sebep örüntüleri, Telafi Quizi eşiği
4. **`subject-say-tutor`** — SAY ön koşul zinciri, eksik kaynaklar, `Öğretmenle Çöz` adayları
5. **`cognitive-pace-coach`** — Başlama sürtünmesi, seri/çöküş, ADHD kalkanları, süreklilik
6. **`devils-advocate`** — İlk 5 rapordaki iyimserlik, çelişki ve kör noktaları yakalayan denetçi

## Çalıştırma Prosedürü
1. `run_workflow` aracını [yks_council_workflow.py](../../../coach/council/yks_council_workflow.py) scriptiyle çalıştır:
   ```text
   run_workflow(ScriptPath="coach/council/yks_council_workflow.py", Description="NEURO-YKS 6 Uzman Koç Konseyi")
   ```
2. Tüm 6 uzman **read-only** çalışır; hiçbir `vault/*.json` dosyasını değiştirmezler.
3. Workflow tamamlanınca:
   - Çelişkileri ayıkla, tüm somut önerileri önceliklendir (`P0 / P1 / P2`).
   - Sonucu `coach/council/reports/<YYYY-MM-DD>_council.md` olarak kaydet.
   - Kullanıcıya **uzun motivasyon metni olmadan**, sadece net bulgular ve **onaylanınca hemen uygulanacak 3–5 keskin aksiyon** ile sun.

## Güvenlik & Kural Sınırları
- Klasik **MEB 9–12 SAY** müfredatı (**Türkiye Yüzyılı Maarif Modeli kesinlikle hariç**).
- Enerji modu (`Survival / Steady / Rush`) **asla önerilmez**.
- Tüm iddialar `vault/*.json` içindeki gerçek tarih/sayı/dosya kanıtına dayanır; eksik veri uydurulmaz.
