-- Guvenlik taramasi duzeltmeleri (2026-12-17). Hepsi eklemeli; eski kod da bu semayla calisir.

-- Bayi kimligi arayan numaraya bagli: kayitli olmayan numaradan gelen siparis panelde firma dogrulamasina isaretli
alter table siparisler add column if not exists numara_dogrulandi boolean not null default true;

-- Listeden cikarilan bayi pasif olur: telefonla ya da adla tanınmaz, siparis veremez
alter table bayiler add column if not exists aktif boolean not null default true;

-- Iptalde ogrenilen ad geri alinsin diye kalem bayinin o urune dedigi adi saklar
alter table siparis_kalemleri add column if not exists bayinin_soyledigi text;

-- Oturum onu acan linke bagli: link silinince (yeni link uretilince) ondan acilmis oturumlar da gider
alter table panel_oturumlari add column if not exists giris_id bigint references panel_girisleri(id) on delete cascade;
update panel_oturumlari o set giris_id = g.id from panel_girisleri g where o.giris_id is null and g.firma_id = o.firma_id;
create index if not exists panel_oturumlari_giris on panel_oturumlari (giris_id);
