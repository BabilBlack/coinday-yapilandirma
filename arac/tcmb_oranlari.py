"""TCMB'nin haftalık kredi faizi ortalamalarını kredi.json'a işler.

Kullanım:
    EVDS_ANAHTAR=... python arac/tcmb_oranlari.py <kredi.json yolu>
    python arac/tcmb_oranlari.py <kredi.json> --veri <seri_listesi.json> <seriler.json>   # çevrimdışı deneme

Kaynak: TCMB EVDS, "Kredi Faiz Oranları (Akım)" veri grubu (bie_kt100h), haftalık
ağırlıklı ortalama, yıllık EFEKTİF faiz (TCMB metaverisi). Konut serisi yalnızca sabit
faizli kredileri kapsar. Veri bir hafta gecikmeli yayımlanır.

EVDS kullanım şartları: kaynak gösterilir; veri kullanıcıya ek ücret olarak yansıtılmaz
(yani bu oranlar uygulamada ücretsiz kalır).

Çıkış kodu 0: dosya güncellendi ya da zaten günceldi. 1: sorun var, dosyaya dokunulmadı.
GitHub Actions bu betiği haftada iki kez çalıştırır (docs/yapilandirma.md).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from yapilandirma_yayinla import denetle  # noqa: E402

TEMEL = "https://evds3.tcmb.gov.tr/igmevdsms-dis/"
VERI_GRUBU = "bie_kt100h"

# Seri adları EVDS'de göründüğü gibi. Kod yerine adla eşleniyor: TCMB kodları
# değiştirirse yanlış seri sessizce okunmasın, betik hata versin.
SERILER = {
    "ihtiyac": "İhtiyaç Kredisi (TL, Akım, %)",
    "tasit": "Taşıt Kredisi (TL, Akım, %)",
    "konut": "Konut Kredisi (TL, Akım, %)",
}
KAYNAK_METNI = (
    "TCMB EVDS, Kredi Faiz Oranları (Akım): bankaların o hafta açtığı TL kredilerin "
    "ağırlıklı ortalama yıllık efektif faizi. Konut yalnızca sabit faizli."
)

# Makullük sınırları (yıllık efektif %). Dışına çıkan değer yayımlanmaz.
EN_AZ, EN_COK = 3.0, 400.0
# TCMB'nin son haftası bundan eskiyse veri akışı durmuş demektir.
AZAMI_GECIKME_GUNU = 45


class Sorun(Exception):
    pass


def _getir(yol: str, anahtar: str) -> object:
    istek = urllib.request.Request(
        TEMEL + yol, headers={"key": anahtar, "User-Agent": "coinday-yapilandirma"}
    )
    with urllib.request.urlopen(istek, timeout=60) as y:
        return json.loads(y.read(2_000_000).decode("utf-8"))


def _alan(d: dict, ad: str):
    """EVDS alan adlarının büyük/küçük harfi sürüme göre değişebiliyor."""
    for k, v in d.items():
        if k.lower() == ad.lower():
            return v
    return None


def _norm(s: str) -> str:
    return " ".join(str(s).split()).casefold()


def kodlari_bul(seri_listesi: object) -> dict[str, str]:
    satirlar = seri_listesi if isinstance(seri_listesi, list) else _alan(seri_listesi, "items")
    if not isinstance(satirlar, list):
        raise Sorun("seri listesi beklenen biçimde değil")
    adlar = {_norm(_alan(s, "SERIE_NAME") or ""): _alan(s, "SERIE_CODE") for s in satirlar}
    kodlar = {}
    for tur, ad in SERILER.items():
        kod = adlar.get(_norm(ad))
        if not kod:
            raise Sorun(f"EVDS'de '{ad}' serisi bulunamadı (TCMB adı değiştirmiş olabilir)")
        kodlar[tur] = kod
    return kodlar


def _sayi(v) -> float | None:
    if v is None:
        return None
    s = str(v).strip().replace(",", ".")
    if s in ("", "null", "None", "ND"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def son_degerler(seriler: object, kodlar: dict[str, str]) -> tuple[dt.date, dict[str, float]]:
    """Üç serinin de dolu olduğu en son hafta ve değerleri."""
    satirlar = _alan(seriler, "items") if isinstance(seriler, dict) else seriler
    if not isinstance(satirlar, list) or not satirlar:
        raise Sorun("seri verisi boş")
    en_son = None
    for s in satirlar:
        tarih_metni = _alan(s, "Tarih")
        if not tarih_metni:
            continue
        try:
            tarih = dt.datetime.strptime(str(tarih_metni).strip(), "%d-%m-%Y").date()
        except ValueError:
            continue
        degerler = {}
        for tur, kod in kodlar.items():
            # Yanıtta kod noktalı ya da alt çizgili gelebilir (TP.KTF10 / TP_KTF10).
            v = _alan(s, kod)
            if v is None:
                v = _alan(s, kod.replace(".", "_"))
            degerler[tur] = _sayi(v)
        if all(v is not None for v in degerler.values()) and (en_son is None or tarih > en_son[0]):
            en_son = (tarih, degerler)
    if en_son is None:
        raise Sorun("üç seri için de dolu bir hafta yok")
    return en_son


def isle(j: dict, hafta: dt.date, yillik: dict[str, float], bugun: dt.date) -> bool:
    """kredi.json içeriğini günceller; bir şey değiştiyse True."""
    for tur, v in yillik.items():
        if not EN_AZ <= v <= EN_COK:
            raise Sorun(f"{tur} için {v} makul değil (yıllık efektif %)")
    if (bugun - hafta).days > AZAMI_GECIKME_GUNU:
        raise Sorun(f"TCMB'nin son verisi {hafta}: {AZAMI_GECIKME_GUNU} günden eski")
    if hafta > bugun + dt.timedelta(days=2):
        raise Sorun(f"hafta {hafta} gelecekte")
    eski = j.get("piyasaOrtalamasi") or {}
    if eski.get("hafta") and dt.date.fromisoformat(eski["hafta"]) > hafta:
        raise Sorun(f"elimizdeki veri ({eski['hafta']}) TCMB'nin verdiğinden ({hafta}) yeni")
    yeni = {
        "hafta": hafta.isoformat(),
        "kaynak": KAYNAK_METNI,
        "yillikEfektif": {t: round(yillik[t], 2) for t in SERILER},
    }
    if eski == yeni:
        return False
    j["piyasaOrtalamasi"] = yeni
    # Uygulama yalnızca daha yeni "guncelleme"li dosyayı alır.
    j["guncelleme"] = max(dt.date.fromisoformat(j["guncelleme"]), bugun).isoformat()
    return True


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 1
    yol = Path(argv[0])
    bugun = dt.date.today()
    try:
        if len(argv) == 4 and argv[1] == "--veri":
            liste = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
            veri = json.loads(Path(argv[3]).read_text(encoding="utf-8"))
            kodlar = kodlari_bul(liste)
        else:
            anahtar = os.environ.get("EVDS_ANAHTAR", "").strip()
            if not anahtar:
                raise Sorun("EVDS_ANAHTAR ortam değişkeni yok")
            kodlar = kodlari_bul(_getir(f"serieList/type=json&code={VERI_GRUBU}", anahtar))
            bas = (bugun - dt.timedelta(days=70)).strftime("%d-%m-%Y")
            bit = (bugun + dt.timedelta(days=7)).strftime("%d-%m-%Y")
            veri = _getir(
                f"series={'-'.join(kodlar.values())}&startDate={bas}&endDate={bit}&type=json",
                anahtar,
            )
        hafta, yillik = son_degerler(veri, kodlar)
        j = json.loads(yol.read_text(encoding="utf-8"))
        degisti = isle(j, hafta, yillik, bugun)
        hatalar = denetle(j, bugun, banka_tarihi_zorunlu=False)
        if hatalar:
            raise Sorun("denetim: " + "; ".join(hatalar))
    except Sorun as e:
        print(f"Güncellenmedi: {e}")
        return 1
    except OSError as e:  # ağ, dosya
        print(f"Güncellenmedi: {type(e).__name__}: {e}")
        return 1
    ozet = ", ".join(f"{t} %{v:.2f}" for t, v in yillik.items())
    if not degisti:
        print(f"Zaten güncel: {hafta} haftası ({ozet})")
        return 0
    yol.write_text(json.dumps(j, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Güncellendi: {hafta} haftası, yıllık efektif {ozet}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
