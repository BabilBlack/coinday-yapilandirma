"""TÜİK TÜFE genel endeksini (2003=100) TCMB EVDS'den kredi.json → tufe'ye işler.

Kullanım:
    EVDS_ANAHTAR=... python arac/tcmb_tufe.py <kredi.json yolu>
    python arac/tcmb_tufe.py <kredi.json> --veri <seri_listesi.json> <seriler.json>   # çevrimdışı deneme

Uygulama bunu raporlarda (ücretsiz; EVDS verisi ücrete yansıtılmaz) "enflasyondan arındırılmış harcama" için kullanır
(yıllık değişim = endeks / 12 ay önceki endeks). Son 36 ay yazılır.

Seri adla bulunur (kod değişirse yanlış seri sessizce okunmasın). TÜİK baz yılını
değiştirirse aylık değişim denetimi (%−5…%+30) ek yerinde hata verir: dosyaya
dokunulmaz, görev kırmızı görünür, seri elle gözden geçirilir.

Çıkış kodu 0: güncellendi ya da zaten günceldi. 1: sorun var, dosyaya dokunulmadı.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tcmb_oranlari import Sorun, _alan, _getir, _norm, _sayi  # noqa: E402
from yapilandirma_yayinla import denetle, tufe_denetle  # noqa: E402

# Önce denenecek veri grupları; bulunamazsa EVDS grup listesinden "tüketici fiyat" adlı,
# arşivde olmayan gruplar aranır. (17 Ara 2026: bie_tukfiy4 = 2003=100 serisi arşive alınmış,
# seri adları "GENEL (Tüketici) (Arşiv)" biçiminde; TÜİK baz yılını değiştirdi.)
VERI_GRUPLARI: list[str] = []
KAYNAK_METNI = "TÜİK, Tüketici Fiyat Endeksi, TCMB EVDS üzerinden"
AY_SAYISI = 36


def _arsiv(ad: str) -> bool:
    return "arşiv" in ad or "arsiv" in ad


def seri_bul(seri_listesi: object) -> str:
    """Genel endeks serisinin kodu: adında 'genel' ve 'tüketici'/'tüfe' geçen; 'değişim' ve
    'arşiv' geçmeyen tek seri (ör. "GENEL (Tüketici)", "Tüketici Fiyat Endeksi Genel")."""
    satirlar = seri_listesi if isinstance(seri_listesi, list) else _alan(seri_listesi, "items")
    if not isinstance(satirlar, list):
        raise Sorun("seri listesi beklenen biçimde değil")
    adaylar = []
    for s in satirlar:
        ad = _norm(_alan(s, "SERIE_NAME") or "")
        if "genel" in ad and ("tüketici" in ad or "tufe" in ad or "tüfe" in ad):
            if "değişim" not in ad and "degisim" not in ad and not _arsiv(ad):
                adaylar.append((ad, _alan(s, "SERIE_CODE")))
    if len(adaylar) != 1:
        adlar = "; ".join(a for a, _ in adaylar) or "yok"
        # Teşhis: kalıp tutmazsa gruptaki adları günlüğe yaz (adlar gizli değil).
        for s in satirlar[:15]:
            print("  seri:", _alan(s, "SERIE_CODE"), "|", _alan(s, "SERIE_NAME"))
        raise Sorun(f"TÜFE genel endeksi tek seri olarak bulunamadı (adaylar: {adlar})")
    return adaylar[0][1]


def gruplari_bul(grup_listesi: object) -> list[str]:
    """EVDS grup listesinden arşivde olmayan 'tüketici fiyat' grupları."""
    satirlar = grup_listesi if isinstance(grup_listesi, list) else _alan(grup_listesi, "items")
    if not isinstance(satirlar, list):
        raise Sorun("grup listesi beklenen biçimde değil")
    bulunan = []
    for g in satirlar:
        ad = _norm(_alan(g, "DATAGROUP_NAME") or "")
        if "tüketici fiyat" in ad and not _arsiv(ad):
            kod = _alan(g, "DATAGROUP_CODE")
            print("  grup:", kod, "|", _alan(g, "DATAGROUP_NAME"))
            bulunan.append(kod)
    return bulunan


def aylik_degerler(seriler: object, kod: str) -> dict[str, float]:
    """"YYYY-AA" → endeks. EVDS aylık tarihi "2026-11" ya da "11-2026" verebilir."""
    satirlar = _alan(seriler, "items") if isinstance(seriler, dict) else seriler
    if not isinstance(satirlar, list) or not satirlar:
        raise Sorun("seri verisi boş")
    sonuc = {}
    for s in satirlar:
        t = str(_alan(s, "Tarih") or "").strip()
        parca = t.split("-")
        if len(parca) == 2 and len(parca[0]) == 4:
            y, a = parca
        elif len(parca) == 2 and len(parca[1]) == 4:
            a, y = parca
        else:
            continue
        v = _alan(s, kod)
        if v is None:
            v = _alan(s, kod.replace(".", "_"))
        v = _sayi(v)
        if v is not None and y.isdigit() and a.isdigit():
            sonuc[f"{int(y):04d}-{int(a):02d}"] = round(v, 2)
    if not sonuc:
        raise Sorun("dolu ay yok")
    return dict(sorted(sonuc.items())[-AY_SAYISI:])


def isle(j: dict, endeks: dict[str, float], bugun: dt.date) -> bool:
    yeni = {"kaynak": KAYNAK_METNI, "endeks": endeks}
    hatalar = tufe_denetle(yeni, bugun)
    if hatalar:
        raise Sorun("; ".join(hatalar))
    son = max(endeks)
    y, a = (int(x) for x in son.split("-"))
    if (bugun.year * 12 + bugun.month) - (y * 12 + a) > 3:
        raise Sorun(f"son TÜFE ayı {son}: veri akışı durmuş olabilir")
    if j.get("tufe") == yeni:
        return False
    j["tufe"] = yeni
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
            kod = seri_bul(json.loads(Path(argv[2]).read_text(encoding="utf-8")))
            veri = json.loads(Path(argv[3]).read_text(encoding="utf-8"))
        else:
            anahtar = os.environ.get("EVDS_ANAHTAR", "").strip()
            if not anahtar:
                raise Sorun("EVDS_ANAHTAR ortam değişkeni yok")
            kod = None
            gruplar = list(VERI_GRUPLARI)
            try:
                gruplar += [g for g in gruplari_bul(_getir("datagroups/mode=0&type=json", anahtar))
                            if g not in gruplar]
            except (Sorun, OSError, ValueError) as e:
                print(f"grup listesi alınamadı: {e}")
            for grup in gruplar:
                try:
                    kod = seri_bul(_getir(f"serieList/type=json&code={grup}", anahtar))
                    break
                except Sorun as e:
                    print(f"{grup}: {e}")
            if kod is None:
                raise Sorun("TÜFE serisi hiçbir grupta bulunamadı")
            bas = f"01-{bugun.month:02d}-{bugun.year - 4}"
            bit = bugun.strftime("%d-%m-%Y")
            veri = _getir(
                f"series={kod}&startDate={bas}&endDate={bit}&frequency=5&type=json", anahtar
            )
        endeks = aylik_degerler(veri, kod)
        j = json.loads(yol.read_text(encoding="utf-8"))
        degisti = isle(j, endeks, bugun)
        hatalar = denetle(j, bugun, banka_tarihi_zorunlu=False)
        if hatalar:
            raise Sorun("denetim: " + "; ".join(hatalar))
    except Sorun as e:
        print(f"Güncellenmedi: {e}")
        return 1
    except OSError as e:
        print(f"Güncellenmedi: {type(e).__name__}: {e}")
        return 1
    son = max(endeks)
    if not degisti:
        print(f"Zaten güncel: son TÜFE ayı {son}")
        return 0
    yol.write_text(json.dumps(j, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Güncellendi: TÜFE {min(endeks)} … {son} ({len(endeks)} ay)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
