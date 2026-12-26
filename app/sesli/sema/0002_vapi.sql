-- Vapi asistan kimligi (ElevenLabs yerine Vapi kullaniliyor, 2026-12-06)
alter table firmalar add column if not exists vapi_asistan_id text unique;
