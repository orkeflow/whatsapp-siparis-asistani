-- Hatali konusmalardan ogrenme (2026-12-06)

-- Bayiye ozel: bu bayi bu sozu soyleyince bu urunu istiyor. Kendiliginden ogrenilir.
create table if not exists bayi_urun_adlari (
    id          bigserial primary key,
    firma_id    bigint not null references firmalar(id) on delete cascade,
    bayi_id     bigint not null references bayiler(id) on delete cascade,
    ifade       text not null,                 -- sade() bicimi, miktarsiz
    urun_id     bigint not null references urunler(id) on delete cascade,
    sayac       integer not null default 1,
    son_kullanim timestamptz not null default now(),
    unique (bayi_id, ifade, urun_id)
);

-- Firma geneli: birden cok bayi ayni sozu ayni urun icin kullaninca firmaya sorulur.
create table if not exists ad_onerileri (
    id          bigserial primary key,
    firma_id    bigint not null references firmalar(id) on delete cascade,
    ifade       text not null,
    ifade_orijinal text not null,
    urun_id     bigint not null references urunler(id) on delete cascade,
    durum       text not null default 'bekliyor',   -- bekliyor / onaylandi / reddedildi
    olusturma   timestamptz not null default now(),
    karar_zamani timestamptz,
    unique (firma_id, ifade, urun_id)
);

-- Denetci sonucu
alter table cagrilar add column if not exists denetim jsonb;
