# NEURO-YKS 27 — Kişisel APK Arşiv & Güncelleme Merkezi

Bu depo yalnızca kendi imzalı **NEURO-YKS-27** Android APK sürümlerini ve `release-meta.json` kayıtlarını barındırmak için şablondur.

> **Güvenlik:** Kişisel `vault/` başlangıç verisi ve `student_key` gömülü APK'lar **yalnızca PRIVATE (gizli)** bir depoya yüklenmelidir. Telefon/tablet içi otomatik OTA güncellemeleri için önerilen yol, kişisel `*.workers.dev` + D1 `/api/sync/release` aynasıdır (`scripts/publish-release.ps1 -DeployCloud`).
