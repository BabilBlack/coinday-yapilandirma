"""TCMB'nin kredi kartı azami faiz tablosunu kredi.json → krediKarti.azamiFaiz'e işler.

Kullanım:
    python arac/tcmb_kart_faizi.py <kredi.json yolu>
    python arac/tcmb_kart_faizi.py <kredi.json> --sayfa <kayitli.html>   # çevrimdışı deneme

Kaynak: TCMB "Kredi Kartı İşlemlerinde Uygulanacak Azami Faiz Oranları" sayfası (Tebliğ
2020/16). Her ayın sondan beşinci iş günü ilan edilir, ertesi ayın 1'inden geçerlidir.
Tablo satırı: geçerlilik tarihi, referans oran, sonra dönem borcu dilimlerine göre
(akdi, gecikme) × 3, nakit (akdi, gecikme), yabancı para (akdi, gecikme). Aylık %.

Yalnızca geçerlilik tarihi BUGÜN ya da öncesi olan en yeni satır alınır: ilan edilen ama
henüz başlamamış oran, başlayınca (bir sonraki çalışmada) yazılır.
Dilim sınırları sayfanın başlığından okunur ("30.000 TL altında", "30.000-180.000 TL
arasında"); düzen değişirse betik hata verir, dosyaya dokunmaz.

Çıkış kodu 0: güncellendi ya da zaten güncel. 1: sorun var, dosyaya dokunulmadı.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from yapilandirma_yayinla import denetle  # noqa: E402

ADRES = (
    "https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Istatistikler/"
    "Bankacilik+Verileri/Kredi_Karti_Islemlerinde_Uygulanacak_Azami_Faiz_Oranlari"
)


class Sorun(Exception):
    pass


def _metin(sayfa: str) -> str:
    s = re.sub(r"<script.*?</script>|<style.*?</style>", " ", sayfa, flags=re.S | re.I)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s)


def _tl(s: str) -> int:
    """'30.000' → kuruş."""
    return int(s.replace(".", "")) * 100


def coz(sayfa: str) -> list[tuple[dt.date, list[float]]]:
    """Sayfadaki satırlar: (geçerlilik, [ref, a1, g1, a2, g2, a3, g3, na, ng, ya, yg]).
    Ayrıca dilim sınırlarını denetler."""
    m = _metin(sayfa)
    alt = re.search(r"([\d.]+) TL altında", m)
    ara = re.search(r"([\d.]+) ?- ?([\d.]+) TL arasında", m)
    ust = re.search(r"([\d.]+) TL üzerinde", m)
    if not (alt and ara and ust):
        raise Sorun("dilim başlıkları bulunamadı (sayfa düzeni değişmiş olabilir)")
    if not (alt.group(1) == ara.group(1) and ara.group(2) == ust.group(1)):
        raise Sorun("dilim sınırları tutarsız")
    sayi = r"(\d{1,2},\d{2})"
    satir = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})" + (r"\s+" + sayi) * 11)
    sonuc = []
    for r in satir.finditer(m):
        g, a, y = int(r.group(1)), int(r.group(2)), int(r.group(3))
        degerler = [float(r.group(i).replace(",", ".")) for i in range(4, 15)]
        sonuc.append((dt.date(y, a, g), degerler))
    if not sonuc:
        raise Sorun("tabloda satır yok")
    return sonuc


def sinirlar(sayfa: str) -> tuple[int, int]:
    m = _metin(sayfa)
    ara = re.search(r"([\d.]+) ?- ?([\d.]+) TL arasında", m)
    return _tl(ara.group(1)), _tl(ara.group(2))


def isle(j: dict, sayfa: str, bugun: dt.date) -> bool:
    """kredi.json'u yerinde günceller. Değişiklik yoksa False."""
    satirlar = [s for s in coz(sayfa) if s[0] <= bugun]
    if not satirlar:
        raise Sorun("geçerli satır yok")
    gecerlilik, d = max(satirlar, key=lambda s: s[0])
    _ref, a1, g1, a2, g2, a3, g3, _na, _ng, _ya, _yg = d
    alt, ust = sinirlar(sayfa)
    for a, g in ((a1, g1), (a2, g2), (a3, g3)):
        if not (0.5 <= a <= 15 and a <= g <= 16):
            raise Sorun(f"makul olmayan oran {a}/{g}")
    if not (a1 <= a2 <= a3):
        raise Sorun("dilim oranları artan değil")

    kart = j.get("krediKarti")
    if kart is None:
        raise Sorun("kredi.json'da krediKarti bölümü yok")
    eski = kart.get("azamiFaiz", {})
    if eski.get("gecerlilik") and dt.date.fromisoformat(eski["gecerlilik"]) > gecerlilik:
        raise Sorun(f"dosyadaki tarih ({eski['gecerlilik']}) sayfadakinden yeni")
    yeni = {
        "gecerlilik": gecerlilik.isoformat(),
        "dilimler": [
            {"borcAltinda": alt, "akdi": a1, "gecikme": g1},
            {"borcAltinda": ust, "sinirDahil": True, "akdi": a2, "gecikme": g2},
            {"borcAltinda": None, "akdi": a3, "gecikme": g3},
        ],
    }
    if eski == yeni:
        return False
    kart["azamiFaiz"] = yeni
    kart["kaynak"] = re.sub(
        r"Azami faiz: TCMB, [^(]*\(",
        f"Azami faiz: TCMB, geçerlilik {gecerlilik.day}.{gecerlilik.month}.{gecerlilik.year} (",
        kart.get("kaynak", ""),
    )
    j["guncelleme"] = max(j.get("guncelleme", ""), bugun.isoformat())
    return True


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    yol = Path(argv[0])
    bugun = dt.date.today()
    try:
        if len(argv) == 3 and argv[1] == "--sayfa":
            sayfa = Path(argv[2]).read_text(encoding="utf-8")
        else:
            istek = urllib.request.Request(ADRES, headers={"User-Agent": "Mozilla/5.0 (coinday)"})
            with urllib.request.urlopen(istek, timeout=30) as y:
                sayfa = y.read().decode("utf-8", errors="replace")
        j = json.loads(yol.read_text(encoding="utf-8"))
        if not isle(j, sayfa, bugun):
            print("Zaten güncel.")
            return 0
        hatalar = denetle(j, bugun, banka_tarihi_zorunlu=False)
        if hatalar:
            raise Sorun("; ".join(hatalar))
    except Exception as e:  # noqa: BLE001
        print(f"Güncellenmedi: {type(e).__name__} {e}")
        return 1
    yol.write_text(json.dumps(j, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Güncellendi: {j['krediKarti']['azamiFaiz']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
