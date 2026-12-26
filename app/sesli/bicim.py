"""Panelde gosterilen sayi bicimleri."""


def tl(tutar: float) -> str:
    """1500.5 -> '1.500,50'"""
    return f"{tutar:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
