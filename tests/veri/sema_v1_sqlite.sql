CREATE TABLE IF NOT EXISTS islenen_mesajlar (
    mesaj_id TEXT PRIMARY KEY,
    alindi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS konusmalar (
    telefon TEXT PRIMARY KEY,
    durum TEXT NOT NULL,
    veri TEXT NOT NULL,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS siparisler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    siparis_no TEXT NOT NULL UNIQUE,
    gun TEXT NOT NULL,
    tarih TEXT NOT NULL,
    telefon TEXT NOT NULL,
    bayi_adi TEXT NOT NULL,
    kalemler TEXT NOT NULL,
    ara_toplam REAL NOT NULL,
    iskonto_orani REAL NOT NULL,
    iskonto REAL NOT NULL,
    toplam REAL NOT NULL,
    durum TEXT NOT NULL,
    sepet_hash TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS stok_yok_talepler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    gun TEXT NOT NULL,
    tarih TEXT NOT NULL,
    telefon TEXT NOT NULL,
    bayi_adi TEXT,
    urun_kodu TEXT NOT NULL,
    urun_adi TEXT NOT NULL,
    istenen REAL,
    stok REAL
);
CREATE TABLE IF NOT EXISTS taslaklar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tarih TEXT NOT NULL,
    alici TEXT NOT NULL,
    metin TEXT NOT NULL,
    tur TEXT NOT NULL,
    durum TEXT NOT NULL,
    hata TEXT,
    butonlar TEXT,
    ek TEXT
);
CREATE TABLE IF NOT EXISTS islem_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tarih TEXT NOT NULL,
    adim TEXT NOT NULL,
    girdi TEXT,
    cikti TEXT,
    sure_ms INTEGER,
    hata TEXT
);
CREATE TABLE IF NOT EXISTS urunler (
    kod TEXT PRIMARY KEY,
    ad TEXT NOT NULL,
    birim TEXT NOT NULL,
    fiyat REAL,
    stok REAL,
    es_anlamlilar TEXT NOT NULL DEFAULT '',
    alternatif_kod TEXT NOT NULL DEFAULT '',
    aktif INTEGER NOT NULL DEFAULT 1,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bayiler (
    telefon TEXT PRIMARY KEY,
    bayi_adi TEXT NOT NULL,
    iskonto_orani REAL NOT NULL DEFAULT 0,
    aktif INTEGER NOT NULL DEFAULT 1,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mesaj_metinleri (
    anahtar TEXT PRIMARY KEY,
    metin TEXT NOT NULL,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ayarlar (
    anahtar TEXT PRIMARY KEY,
    deger TEXT NOT NULL,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS muhasebe_baglantilari (
    program TEXT PRIMARY KEY,
    adres TEXT NOT NULL,
    kullanici TEXT NOT NULL,
    firma_kodu TEXT NOT NULL,
    gizli TEXT NOT NULL,
    guncellendi TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS siparisler_gun ON siparisler (gun);
CREATE INDEX IF NOT EXISTS stok_yok_gun ON stok_yok_talepler (gun);
CREATE INDEX IF NOT EXISTS taslak_durum ON taslaklar (durum);
