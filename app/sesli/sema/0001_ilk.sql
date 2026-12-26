-- Tezgah ilk sema. 'tezgah' veritabaninda, tezgah_uygulama rolu ile calisir.
-- vector ve pg_trgm eklentileri yonetici tarafindan kuruldu.

create table if not exists firmalar (
    id                  bigserial primary key,
    kisa_ad             text not null unique,
    ad                  text not null,
    arac_anahtari_ozet  text not null,          -- sha256(arac anahtari), anahtarin kendisi saklanmaz
    telegram_chat_id    text,
    satis_hatti         text,
    elevenlabs_ajan_id  text unique,
    olusturma           timestamptz not null default now()
);

create table if not exists bayiler (
    id          bigserial primary key,
    firma_id    bigint not null references firmalar(id) on delete cascade,
    kod         text not null,
    ad          text not null,
    yetkili     text,
    telefon     text,                          -- +905xxxxxxxxx
    adres       text,
    bolge       text,
    arama_metni text not null,
    unique (firma_id, kod)
);
create index if not exists bayiler_telefon on bayiler (firma_id, telefon);
create index if not exists bayiler_trgm on bayiler using gin (arama_metni gin_trgm_ops);

create table if not exists urunler (
    id          bigserial primary key,
    firma_id    bigint not null references firmalar(id) on delete cascade,
    kod         text not null,
    ad          text not null,
    marka       text,
    kategori    text,
    birim       text not null default 'adet',  -- satis birimi: koli, paket, adet, cuval...
    koli_ici    integer,
    fiyat       numeric(12,2),                 -- liste fiyati, KDV haric, satis birimi basina
    stok        integer,                       -- satis birimi cinsinden
    diger_adlar text,                          -- halk arasindaki adlari, virgulle
    aktif       boolean not null default true,
    arama_metni text not null,
    gomme       vector(1536),
    unique (firma_id, kod)
);
create index if not exists urunler_trgm on urunler using gin (arama_metni gin_trgm_ops);
create index if not exists urunler_gomme on urunler using hnsw (gomme vector_cosine_ops);

create table if not exists bilgi_parcalari (
    id        bigserial primary key,
    firma_id  bigint not null references firmalar(id) on delete cascade,
    baslik    text not null,
    metin     text not null,
    gomme     vector(1536) not null
);
create index if not exists bilgi_gomme on bilgi_parcalari using hnsw (gomme vector_cosine_ops);

create table if not exists siparisler (
    id          bigserial primary key,
    firma_id    bigint not null references firmalar(id) on delete cascade,
    no          text not null,
    bayi_id     bigint not null references bayiler(id),
    durum       text not null default 'yeni',
    notu        text,
    toplam      numeric(14,2),
    cagri_id    text,
    olusturma   timestamptz not null default now(),
    unique (firma_id, no)
);
create index if not exists siparisler_bayi on siparisler (bayi_id, olusturma desc);

create table if not exists siparis_kalemleri (
    id          bigserial primary key,
    siparis_id  bigint not null references siparisler(id) on delete cascade,
    urun_id     bigint not null references urunler(id),
    urun_ad     text not null,
    miktar      integer not null check (miktar > 0),
    birim       text not null,
    birim_fiyat numeric(12,2)
);

create table if not exists cagrilar (
    id          bigserial primary key,
    firma_id    bigint references firmalar(id) on delete cascade,
    cagri_id    text not null unique,
    arayan      text,
    sure_sn     integer,
    ozet        text,
    metin       jsonb,
    olusturma   timestamptz not null default now()
);
