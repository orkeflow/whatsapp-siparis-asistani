-- Toptanci paneli (2026-12-06). Durumlar: yeni, hazirlaniyor, yolda, teslim, iptal.

-- Telegram grubunda /panel ile uretilen tek kullanimlik giris linkleri (yalniz ozet saklanir)
create table if not exists panel_girisleri (
    id                    bigserial primary key,
    firma_id              bigint not null references firmalar(id) on delete cascade,
    token_ozet            text not null unique,
    kim                   text,
    telegram_kullanici_id bigint,
    son_kullanma          timestamptz not null,
    kullanildi            timestamptz
);

-- Tarayici oturumlari (cerezdeki degerin ozeti)
create table if not exists panel_oturumlari (
    id            bigserial primary key,
    firma_id      bigint not null references firmalar(id) on delete cascade,
    token_ozet    text not null unique,
    csrf          text not null,
    kim           text,
    son_kullanma  timestamptz not null,
    olusturma     timestamptz not null default now()
);
create index if not exists panel_oturumlari_firma on panel_oturumlari (firma_id);

-- Siparis durum gecmisi
create table if not exists siparis_hareketleri (
    id          bigserial primary key,
    siparis_id  bigint not null references siparisler(id) on delete cascade,
    eski        text not null,
    yeni        text not null,
    kim         text,
    zaman       timestamptz not null default now()
);
create index if not exists siparis_hareketleri_siparis on siparis_hareketleri (siparis_id, zaman);
create index if not exists siparisler_firma_tarih on siparisler (firma_id, olusturma desc);
