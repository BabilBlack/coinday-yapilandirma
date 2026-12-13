"""Kredi yapılandırmasını denetler ve yayın klasörüne kopyalar.

Kullanım:
    python arac/yapilandirma_yayinla.py                    # yalnızca denetle
    python arac/yapilandirma_yayinla.py <yayın klasörü>    # denetle ve kopyala

Uygulamanın uzak dosyada yaptığı denetimin aynısı (KrediYapilandirmasi.makulDegil)
burada da yapılır: yayınlanan dosya uygulamada reddedilmesin. Ayrıntı: docs/yapilandirma.md
"""

import datetime as dt
import json
import shutil
import sys
from pathlib import Path

KAYNAK = Path(__file__).resolve().parent.parent / "assets" / "yapilandirma" / "kredi.json"
DESTEKLENEN_SURUM = 1
ORAN_GECERLILIK_GUNU = 30


def denetle(j: dict, bugun: dt.date, banka_tarihi_zorunlu: bool = True) -> list[str]:
    """Sorunların listesi; boşsa yayınlanabilir.

    banka_tarihi_zorunlu=False: banka oranlarının eskimesi hata sayılmaz (TCMB otomatik
    güncellemesi, elle güncelleme aksadı diye durmasın; uygulama eski tabloyu zaten gizler).
    """
    hatalar = []
    surum = j.get("surum", 1)
    if not 1 <= surum <= DESTEKLENEN_SURUM:
        hatalar.append(f"surum {surum}: uygulama en çok {DESTEKLENEN_SURUM} anlar")
    guncelleme = dt.date.fromisoformat(j["guncelleme"])
    oran_tarihi = dt.date.fromisoformat(j["oranTarihi"]) if j.get("oranTarihi") else None
    yarin = bugun + dt.timedelta(days=2)
    if guncelleme > yarin:
        hatalar.append("guncelleme tarihi gelecekte")
    if oran_tarihi and oran_tarihi > yarin:
        hatalar.append("oranTarihi gelecekte")
    if banka_tarihi_zorunlu and oran_tarihi is None:
        hatalar.append("oranTarihi yok: banka tablosu gösterilmez")
    elif banka_tarihi_zorunlu and (bugun - oran_tarihi).days > ORAN_GECERLILIK_GUNU:
        hatalar.append(f"oranTarihi {ORAN_GECERLILIK_GUNU} günden eski: tablo gizlenir")
    if j.get("kuralTarihi") and dt.date.fromisoformat(j["kuralTarihi"]) > yarin:
        hatalar.append("kuralTarihi gelecekte")
    piyasa = j.get("piyasaOrtalamasi")
    if piyasa is not None:
        hafta = dt.date.fromisoformat(piyasa["hafta"])
        if hafta > yarin:
            hatalar.append("piyasaOrtalamasi haftası gelecekte")
        if guncelleme < hafta:
            hatalar.append("guncelleme, piyasaOrtalamasi haftasından önce olamaz")
        yillik = piyasa.get("yillikEfektif", {})
        if set(yillik) != {"konut", "tasit", "ihtiyac"}:
            hatalar.append("piyasaOrtalamasi: üç tür de olmalı")
        for tur, v in yillik.items():
            if not 3 <= v <= 400:
                hatalar.append(f"piyasaOrtalamasi {tur} {v}: yıllık efektif yüzde olmalı")
    if oran_tarihi and guncelleme < oran_tarihi:
        hatalar.append("guncelleme, oranTarihi'nden önce olamaz (uygulama yeni dosyayı tanımaz)")
    if not 0 <= j.get("tahsisUcretiAzamiOrani", 0) <= 0.05:
        hatalar.append("tahsisUcretiAzamiOrani")
    turler = j["turler"]
    for tur in ("konut", "tasit", "ihtiyac"):
        k = turler.get(tur)
        if k is None:
            hatalar.append(f"{tur} kuralı yok")
            continue
        if not (0 <= k["kkdf"] <= 0.5 and 0 <= k["bsmv"] <= 0.5):
            hatalar.append(f"{tur} vergi")
        if not 1 <= k["azamiVade"] <= 480:
            hatalar.append(f"{tur} azamiVade")
        if not 1 <= k["varsayilanVade"] <= k["azamiVade"]:
            hatalar.append(f"{tur} varsayilanVade")
        for v in k.get("vadeSinirlari", []):
            if not 1 <= v["azamiVade"] <= k["azamiVade"]:
                hatalar.append(f"{tur} vade sınırı")
    bankalar = j.get("bankalar", [])
    if len(bankalar) > 80:
        hatalar.append("çok fazla banka")
    adlar = set()
    for b in bankalar:
        ad = b["banka"].strip()
        if not ad or len(ad) > 40:
            hatalar.append(f"banka adı: {ad!r}")
        if ad in adlar:
            hatalar.append(f"aynı banka iki kez: {ad}")
        adlar.add(ad)
        for tur, oran in b["oranlar"].items():
            if tur not in ("konut", "tasit", "ihtiyac"):
                hatalar.append(f"{ad}: bilinmeyen tür {tur}")
            if not 0.1 <= oran <= 15:
                hatalar.append(f"{ad} {tur} oranı {oran}: aylık yüzde olmalı (ör. 3.29)")
    return hatalar


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    metin = KAYNAK.read_text(encoding="utf-8")
    j = json.loads(metin)
    hatalar = denetle(j, dt.date.today())
    if hatalar:
        print("Yayınlanamaz:")
        for h in hatalar:
            print(" -", h)
        return 1
    print(f"Geçerli: {len(j.get('bankalar', []))} banka, oran tarihi {j.get('oranTarihi')}")
    if len(sys.argv) > 1:
        hedef = Path(sys.argv[1]) / "kredi.json"
        hedef.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(KAYNAK, hedef)
        print(f"Kopyalandı: {hedef}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
