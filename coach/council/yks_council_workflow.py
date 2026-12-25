"""
NEURO-YKS 2027 — 6-Specialist Objective Coaching Council (run_workflow Script)

Phase 1 (Parallel Fan-Out): 5 domain specialists read vault/*.json strictly read-only
  and return structured, evidence-backed JSON diagnostics.
Phase 2 (Adversarial Audit): devil's-advocate cross-examines all 5 reports against raw
  reality (exams, sessions, schedule) to expose optimism bias, contradictions, and blind spots.
Phase 3 (Output): Prints the complete structured JSON council bundle for the Head Coach
  to synthesize and save to coach/council/reports/<YYYY-MM-DD>_council.md.
"""

import json
from datetime import datetime
from pathlib import Path

BASE = Path(WORKSPACES[0]) if WORKSPACES else Path(".")
AGENTS_DIR = BASE / "coach" / "council" / "agents"
TODAY = datetime.now().strftime("%Y-%m-%d")

COMMON_GUARD = (
    f"\n\nBUGÜNÜN TARİHİ: {TODAY}\n"
    "ZORUNLU KURALLAR:\n"
    "- Yalnızca gerçek dosyaları oku (read-only). Hiçbir vault/*.json dosyasını DEĞİŞTİRME.\n"
    "- Klasik MEB 9–12 SAY müfredatı dışına çıkma (Maarif Modeli hariç).\n"
    "- Enerji modu (Survival/Steady/Rush) önerme; tek standart düzen kullan.\n"
    "- Boş motivasyon, övgü veya genel nasihat YAZMA; her iddia dosya/sayı/tarih kanıtlı olsun.\n"
    "- Veri yoksa 'VERİ EKSİK' yaz, asla uydurma.\n"
    "- Tüm yanıtlar kısa, keskin ve Türkçe olsun.\n"
)

SPECIALIST_SCHEMA = {
    "type": "object",
    "properties": {
        "coach_role": {"type": "string"},
        "verdict_one_line": {"type": "string"},
        "evidence_facts": {"type": "array", "items": {"type": "string"}},
        "critical_risks": {"type": "array", "items": {"type": "string"}},
        "concrete_actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "priority": {"type": "string"},
                    "action": {"type": "string"},
                    "expected_impact": {"type": "string"},
                },
                "required": ["priority", "action", "expected_impact"],
            },
        },
        "data_gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "coach_role",
        "verdict_one_line",
        "evidence_facts",
        "critical_risks",
        "concrete_actions",
        "data_gaps",
    ],
}

ADVOCATE_SCHEMA = {
    "type": "object",
    "properties": {
        "blind_spots": {"type": "array", "items": {"type": "string"}},
        "contradictions_between_coaches": {"type": "array", "items": {"type": "string"}},
        "over_optimistic_assumptions": {"type": "array", "items": {"type": "string"}},
        "cuts_or_simplifications": {"type": "array", "items": {"type": "string"}},
        "single_hard_truth_decision": {"type": "string"},
    },
    "required": [
        "blind_spots",
        "contradictions_between_coaches",
        "over_optimistic_assumptions",
        "cuts_or_simplifications",
        "single_hard_truth_decision",
    ],
}

SPECIALISTS = [
    ("strategy-roi-coach", "01_strategy_roi.md", "ROI & Sınav Stratejisti", "strategy-roi-coach"),
    ("schedule-balancer", "02_schedule_balancer.md", "Program & Tempo Mimarı", "schedule-balancer"),
    ("error-diagnostician", "03_error_diagnostician.md", "Hata & Kazanım Analisti", "error-diagnostician"),
    ("subject-say-tutor", "04_subject_say_tutor.md", "SAY Pedagoji & Kaynak Uzmanı", "subject-say-tutor"),
    ("cognitive-pace-coach", "05_cognitive_pace.md", "Bilişsel Yük & Süreklilik Koçu", "cognitive-pace-coach"),
]

# Run Phase 1: 5 domain specialists concurrently!
phase("1 · Uzman Koçlar Paralel İnceleme")
log(f"Starting 5 specialist coaches for {TODAY} ...")


def _build_prompt(fname: str) -> str:
    spec_path = AGENTS_DIR / fname
    spec_txt = spec_path.read_text(encoding="utf-8") if spec_path.exists() else fname
    return (
        f"Aşağıdaki uzman koç rolünü uygula ve çalışma alanındaki vault/*.json dosyalarını "
        f"doğrudan okuyarak (read-only) nesnel analizini JSON şemasında finish aracıyla döndür.\n\n"
        f"{spec_txt}{COMMON_GUARD}"
    )


reports = await parallel(
    SPECIALISTS,
    lambda s: agent(
        prompt=_build_prompt(s[1]),
        schema=SPECIALIST_SCHEMA,
        role=s[2],
        type_name=s[3],
        model="inherit",
    ),
)

bundle = {}
for spec, rep in zip(SPECIALISTS, reports):
    bundle[spec[0]] = rep
    log(f"DONE [{spec[0]}]: {rep.get('verdict_one_line', '')}")

# Run Phase 2: Adversarial Devil's Advocate audits all 5 reports!
phase("2 · Kör Nokta & Karşı-Görüş Denetimi")
adv_spec = (AGENTS_DIR / "06_devils_advocate.md").read_text(encoding="utf-8")
adv_prompt = (
    f"{adv_spec}{COMMON_GUARD}\n\n"
    f"İLK 5 UZMAN KOÇUN RAPORLARI (JSON):\n"
    f"{json.dumps(bundle, ensure_ascii=False, indent=2)}\n\n"
    "Şimdi vault/exams.json, vault/sessions.json ve vault/daily_schedule.json ile çapraz kontrol yapıp "
    "en keskin kör noktaları, aşırı iyimser varsayımları ve sadeleştirme önerilerini finish ile döndür."
)

advocate_report = await agent(
    prompt=adv_prompt,
    schema=ADVOCATE_SCHEMA,
    role="Karşı-Görüş & Kör Nokta Avcısı",
    type_name="devils-advocate",
    model="inherit",
)
log(f"DONE [devils-advocate]: {advocate_report.get('single_hard_truth_decision', '')}")

final_output = {
    "date": TODAY,
    "specialists": bundle,
    "devils_advocate": advocate_report,
}
print(json.dumps(final_output, ensure_ascii=False, indent=2))
