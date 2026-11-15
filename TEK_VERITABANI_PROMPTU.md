# Codex Talimatı: Tek Veritabanı, Faz 2 (kod ve belge)

Bu dosya `TEK_VERITABANI_PLANI.md` Faz 2'nin Codex'e giden talimatıdır. Codex'e aşağıdaki "PROMPT" bölümü olduğu gibi verilir
(`codex exec`, çalışma dizini bu proje, dal `cok-firma`). Codex Railway'e ve canlı veritabanına dokunmaz.

---

## PROMPT

You are working in a Python/FastAPI project: a WhatsApp order assistant for B2B wholesalers (Turkish codebase: identifiers,
comments, docs and UI are Turkish; keep that style). Current branch: `cok-firma`. Do NOT switch branches, merge, push,
or touch `main`.

### Context

- The `cok-firma` branch already contains a finished multi-tenant design (read `PLAN_COK_FIRMA.md` first, then
  `TEK_VERITABANI_PLANI.md`): every data table has `firma_id`, Postgres Row Level Security via `app.firma_id`, an app role
  `siparis_uygulama` (NOSUPERUSER NOBYPASSRLS) used by `DATABASE_URL`, an admin connection `DATABASE_ADMIN_URL` used only
  for schema/migrations (`app/depo.py: sema_kur, _rls_kur, _goc_1_2`), e-mail login, and an Orkeflow admin screen `/yonetim`.
  `COK_FIRMA=evet` turns it on; without it the app runs single-tenant (`varsayilan` firm) — that mode is used by the public
  demo service (`DEMO_MODU=evet`, SQLite inside the container) and MUST keep working unchanged.
- Decision already made: the whole product runs on ONE Railway Postgres for all customers. The old single-tenant "deneme"
  (test) data in that Postgres will be backed up and then wiped by a human-run tool; the demo service stays as is.
- `araclar/yedek_al.py` exists (backup all `public` tables to JSON with `al`, restore into an EMPTY database with `yukle`).
  It is Postgres-only (pg8000, qmark paramstyle via `app.depo._pg_baglan`).
- Postgres driver: pg8000 only (psycopg DLLs are blocked on this machine). No Docker. No new dependencies.
- Run tests with `.venv/Scripts/python.exe -m pytest -q -p no:warnings`. Postgres tests are skipped unless
  `TEST_PG_ADMIN_URL` is set; follow the pattern in `tests/test_rls_postgres.py` (temporary databases with a random suffix,
  always dropped in teardown).

### Tasks

1. **`araclar/veritabani_sifirla.py`** — wipes the database so the multi-tenant schema can start clean.
   - CLI: `python araclar/veritabani_sifirla.py <ADMIN_DATABASE_URL> --yedek <yedek.json> --onay <veritabani_adi> [--max-yas-dk 60]`
   - Gates, ALL must pass or it exits non-zero having changed nothing:
     a. `--yedek` file exists, parses, and its `alindi` timestamp is not older than `--max-yas-dk` minutes (default 60).
     b. The set of tables in `public` and the row count of every table right now equal exactly the tables/row counts in the
        backup file (compare `len(satirlar)`). Print a diff when they don't match.
     c. `--onay` equals the current database name (`SELECT current_database()`).
   - Before deleting, print the table list with row counts. Then, in ONE transaction: drop every table in `public`
     (CASCADE), drop role `siparis_uygulama` if it exists (after `REASSIGN OWNED`/`DROP OWNED` as needed so the drop
     succeeds; the app recreates it on next start with the new password). Commit, then print a short success line.
   - Put the gate logic in pure functions (e.g. `yedek_kontrol(yedek: dict, simdiki: dict[str,int], simdi: datetime, max_yas_dk: int) -> list[str]`
     returning the list of problems) so it is unit-testable without a database.
   - Module docstring in Turkish, same style as `araclar/yedek_al.py`.

2. **`yonet.ps1 yedek`** — new command. Reads `RAILWAY_TOKEN` from master.env like the existing code, queries Railway GraphQL
   (`https://backboard.railway.com/graphql/v2`, header `Authorization: Bearer <token>`) for the `Postgres` service variables
   (project `b6432d0f-00fb-47c9-a724-2c5c02dd3819`, environment `044a8b67-7642-4772-a284-e1f50029639f`, service
   `ae346aa6-acaa-4a37-982b-933ef736357b`; query `variables(projectId:, environmentId:, serviceId:)`). There is NO
   `DATABASE_PUBLIC_URL`: build `postgresql://<PGUSER>:<url-encoded PGPASSWORD>@<RAILWAY_TCP_PROXY_DOMAIN>:<RAILWAY_TCP_PROXY_PORT>/<PGDATABASE>`
   from the returned variables, and runs
   `.venv\Scripts\python araclar\yedek_al.py al <url> yedekler\yedek_<yyyyMMdd-HHmm>.json`. Never print the URL. Print the
   per-table row counts the tool returns and the output file path. Add the command to the header comment and `ValidateSet`.

3. **Tests**
   - `tests/test_veritabani_sifirla.py`: unit tests for the gate functions (no DB): matching backup passes; extra table,
     missing table, different row count, old backup, wrong `--onay` each fail with a clear Turkish message.
   - Same file, Postgres section skipped without `TEST_PG_ADMIN_URL`: create temp database, create a few tables with rows
     plus a role named with a random suffix (parametrize the role name in the tool for tests, default `siparis_uygulama`),
     run `yedek_al.al` → `veritabani_sifirla` → assert no tables remain and the role is gone; also assert that a backup
     taken BEFORE inserting one extra row blocks the wipe. Then `yedek_al.yukle` round-trip into another temp database
     and compare row counts. Drop everything in teardown.
   - The full existing suite must stay green and unchanged in behaviour (single-tenant + demo + multi-tenant tests).

4. **Docs** (Turkish, plain language, no em-dash characters):
   - `.env.example`: add the multi-tenant section: `COK_FIRMA`, `DATABASE_ADMIN_URL`, `YONETICI_EPOSTA`, `OTURUM_ANAHTARI`,
     `PANEL_ADRESI`, Gmail OAuth vars already in `app/ayarlar.py`; explain that live `DATABASE_URL` is the
     `siparis_uygulama` role URL built from `${{Postgres.PGHOST}}` etc., while `DATABASE_ADMIN_URL=${{Postgres.DATABASE_URL}}`.
   - `TESLIM.md`: replace "İkinci müşteriye taşıma" with "Yeni müşteri ekleme (tek veritabanı)": `/yonetim` → new firm →
     Kapso connection link → bind number → firm settings → WhatsApp templates. State clearly: no new Railway project,
     service or database per customer. Update the panel/login section for e-mail login. Add `yonet.ps1 yedek` to the table.
   - `README.md`: short architecture section matching `TEK_VERITABANI_PLANI.md` section 4.
   - `PLAN_COK_FIRMA.md`: status line → "UYGULANDI (cok-firma dalı), canlıya geçiş TEK_VERITABANI_PLANI.md ile"; in
     sections 1-3 replace the "new separate service + new Postgres, demo and deneme stay" design with the decision: one
     Postgres, the existing `siparis-asistani` service becomes multi-tenant, deneme data wiped, demo unchanged.
   - `DEMO_PLAN.md`: database row now "konteyner içi geçici SQLite dosyası (Railway'de veritabanı servisi yok)".

### Rules

- Do not connect to any database except temporary ones created by tests from `TEST_PG_ADMIN_URL`. Do not call Railway.
- Do not change application behaviour in `app/` unless a test proves a bug; if you find one, fix it minimally and say so.
- Match existing naming (Turkish snake_case), comment density and idioms. No new dependencies.
- Do NOT commit. Leave all changes in the working tree; the reviewer reads the full diff and commits.
- Finish with a report: files changed, test command + result (counts of passed/skipped), anything you were unsure about.

---

## Codex'ten sonra Claude'un kontrol listesi

- [ ] Diff satır satır okundu; `app/` altında beklenmeyen değişiklik yok.
- [ ] `pytest` yerelde yeşil; `TEST_PG_ADMIN_URL` ile Postgres testleri de yeşil (Faz 1 izniyle, geçici veritabanlarında).
- [ ] Sıfırlama aracı: yanlış yedek ve yanlış onayla gerçekten hiçbir şey silmediği elle de denendi (geçici veritabanında).
- [ ] `yonet.ps1 yedek` adresi ekrana yazmıyor.
- [ ] Belgelerde uzun çizgi ve şapkalı harf yok.
