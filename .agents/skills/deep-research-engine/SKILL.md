---
name: deep-research-engine
description: Protocol for evidence-backed, anti-slop, multi-source deep research (YouTube yt-dlp transcripts, crawl4ai/trafilatura/markitdown web docs, OpenAlex top venues, networkx claim/contradiction graphs, speaker bias auditing, and second-order critical synthesis). Use when conducting deep research comparing academic majors, universities, career markets, or complex decisions.
---

# Deep Research Engine Protocol (Anti-Slop Epistemic Standard)

Never dump raw summaries. Every deep research output MUST follow this 6-stage discipline:

1. **Multi-Source Triangulation:** Combine official quantitative data (`tercih.db` / YÖK Atlas / MÜDEK / CBİKO / OpenAlex), long-form practitioner/academic voices (`yt-dlp` YouTube transcripts with `?t=<sec>` timestamps), web articles/reports (`ddgs` + `crawl4ai` + `trafilatura` + `markitdown`), and balanced community voices (symmetric positive + negative queries, quarantined as `anecdotal_community`).
2. **Atomic Claim Extraction:** Store each finding as a typed `ClaimNode` (`statement`, `polarity`, `pillar`, `speaker_role`, `bias_flags`, `source_url`, `timestamp_sec`, `published_year`, `raw_excerpt`, `confidence`).
3. **Incentive & Recency Audit:** Weight `2025–2026` post-LLM evidence higher than pre-2023 advice. Flag `uni_promo`, `sales_funnel` (course/bootcamp sellers), `survivor_bias`, `tiny_quota_artifact`, and `pre_llm_2022`.
4. **Contradiction Mapping (`networkx`):** Actively search for opposing claims and link `supports` / `contradicts` / `refines` edges. Never smooth away disagreement; display the exact conflict and explain *why* speakers disagree.
5. **Cross-Context Reasoning & Steelmanning:** Connect structural variables (e.g. *ranking band × quota × program maturity × faculty depth × Turkey vs global hiring reality*). Write the strongest fair case (Steelman) AND sharpest critique (Red-Team) for each competing option before concluding.
6. **Conditional Verdict & Falsifiability:** End with a clear recommendation tied to constraints (e.g. realistic rank bands `20k–50k`, `50k–80k`, `80k–120k`), plus *"What evidence would change my mind?"*.

## Compliance Boundaries
- Never bypass login walls, LinkedIn authentication, Cloudflare/Turnstile, or CAPTCHAs.
- Keep heavy raw media/transcript/crawl caches in `%LOCALAPPDATA%\tercih_radar\research_cache\` (outside OneDrive).
