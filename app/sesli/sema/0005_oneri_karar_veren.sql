-- Telegram kaldirildi (2026-12-17): ad onerileri panelden karara baglanir, karari veren kisi yazilir.
alter table ad_onerileri add column if not exists karar_veren text;
