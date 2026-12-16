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


def kart_denetle(k: dict, bugun: dt.date) -> list[str]:
    """KartKurallari.makulDegil ile aynı denetim."""
    h = []
    asg = k.get("asgariDilimleri", [])
    dil = k.get("azamiFaiz", {}).get("dilimler", [])
    if not asg or not dil:
        return ["krediKarti: dilim yok"]
    if asg[-1].get("limiteKadar") is not None or dil[-1].get("borcAltinda") is not None:
        h.append("krediKarti: son dilim sınırsız olmalı")
    onceki = None
    for d in asg:
        if not 0.2 <= d["oran"] <= 0.4:
            h.append(f"krediKarti: asgari oranı {d['oran']} (%20-%40 arası olmalı, ör. 0.2)")
        s = d.get("limiteKadar")
        if s is not None:
            if onceki is not None and s <= onceki:
                h.append("krediKarti: asgari dilim sırası")
            onceki = s
    onceki = None
    for d in dil:
        if not (0.5 <= d["akdi"] <= 15 and d["akdi"] <= d["gecikme"] <= 16):
            h.append(f"krediKarti: faiz {d['akdi']}/{d['gecikme']} (aylık yüzde olmalı)")
        s = d.get("borcAltinda")
        if s is not None:
            if onceki is not None and s <= onceki:
                h.append("krediKarti: faiz dilim sırası")
            onceki = s
    if not (0 <= k["kkdf"] <= 0.5 and 0 <= k["bsmv"] <= 0.5):
        h.append("krediKarti: vergi")
    gec = dt.date.fromisoformat(k["azamiFaiz"]["gecerlilik"])
    if gec > bugun + dt.timedelta(days=37):
        h.append("krediKarti: faiz geçerlilik tarihi çok ileride")
    return h


def tufe_denetle(t: dict, bugun: dt.date) -> list[str]:
    """TÜFE endeksi (2003=100): "YYYY-AA" → değer. Uygulamadaki makulDegil ile aynı."""
    hatalar = []
    endeks = t.get("endeks")
    if not isinstance(endeks, dict) or not endeks:
        return ["tufe.endeks boş"]
    aylar = {}
    for k, v in endeks.items():
        try:
            y, a = (int(x) for x in k.split("-"))
        except ValueError:
            hatalar.append(f"tufe ayı {k}")
            continue
        if not 1 <= a <= 12 or not isinstance(v, (int, float)) or not 50 <= v <= 1_000_000:
            hatalar.append(f"tufe {k}: {v}")
            continue
        aylar[y * 12 + a - 1] = float(v)
    for k in sorted(aylar):
        once = aylar.get(k - 1)
        if once and not 0.95 <= aylar[k] / once <= 1.3:
            hatalar.append(f"tufe aylık değişimi makul değil ({k // 12}-{k % 12 + 1:02d})")
    if aylar and max(aylar) > bugun.year * 12 + bugun.month - 1:
        hatalar.append("tufe ayı gelecekte")
    return hatalar


def tasarruf_denetle(t: dict) -> list[str]:
    """TasarrufKurallari.makulDegil ile aynı denetim."""
    h = []
    if not 0.2 <= t["teslimBirikimOrani"] <= 0.8:
        h.append("tasarruf: teslim birikim oranı (0.45 gibi yazılmalı)")
    if not 30 <= t["enErkenTeslimGun"] <= 730:
        h.append("tasarruf: en erken teslim günü")
    if not 0 <= t["orgPesinOrani"] <= 1:
        h.append("tasarruf: organizasyon peşin payı")
    if not 0 <= t["orgKalanTaksit"] <= 24:
        h.append("tasarruf: organizasyon taksit sayısı")
    if t["azamiTutarKonut"] <= 0 or t["azamiTutarTasit"] <= 0:
        h.append("tasarruf: azami tutar")
    if not t.get("sirketler"):
        h.append("tasarruf: şirket listesi boş")
    for s in t.get("sirketler", []):
        if not (0.01 <= s["enAz"] <= s["enCok"] <= 0.25):
            h.append(f"tasarruf: {s['ad']} ücret aralığı")
    if not t.get("kaynak"):
        h.append("tasarruf: kaynak yok")
    return h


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
    kart = j.get("krediKarti")
    if kart is not None:
        hatalar.extend(kart_denetle(kart, bugun))
    tasarruf = j.get("tasarruf")
    if tasarruf is not None:
        hatalar.extend(tasarruf_denetle(tasarruf))
    tufe = j.get("tufe")
    if tufe is not None:
        hatalar.extend(tufe_denetle(tufe, bugun))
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
