# Mocked vs live integrations — Phase 0+1

Startup validation prints this list to the API log; `/health` reports live
component status. Anything not confirmed stays mocked or disabled — the
system never pretends an integration is live when it is not.

| Integration | Mode | Enabling condition | Where |
|---|---|---|---|
| SQL Server | LIVE | — (always; system of record) | `apps/api` + `infrastructure/sql` |
| Qdrant | LIVE (collection only; functionally used from Phase 2) | — | `docker-compose.yml`, migrator `--init-qdrant` |
| File storage | LIVE (local volume) | swap to object storage via adapter later | `services/storage/files.py` |
| LLM — mock | LIVE (default) | — | `services/llm_gateway/mock_provider.py` |
| LLM — Ollama | OFF by default | `docker compose --profile llm up -d ollama` + `OLLAMA_MODEL` + `LLM_DEFAULT_PROVIDER=ollama` | `services/llm_gateway/ollama_provider.py` |
| LLM — Gemini | DISABLED | `GEMINI_API_KEY` + approved model; policy restricts to `public`/`synthetic` data | `services/llm_gateway/gemini_provider.py` |
| Email | MOCK (nothing leaves the machine) | company OAuth + IT approval (D-11) | `services/notifications/__init__.py` |
| Voice | DISABLED (V1-optional per blueprint v1.1) | STT/TTS provider decision (D-12) | — |
| Demo factory | DISABLED | sandbox threat model + resource controls (blueprint step 10) | — |
| Malware scanner | SEAM only (validation checks active) | approved scanner wired into `services/storage` | `config/app.yaml` `uploads.malware_scanner: none` |
| Executive cockpit | DISABLED (Phase 6) | — | `config/app.yaml` `features.executive_dashboard` |

Deterministic-mock guarantees: identical inputs produce identical outputs,
every mock text carries an explicit `MOCK/DETERMINISTIC` label, and CI runs
all workflows on the mock so tests never depend on a live model.
