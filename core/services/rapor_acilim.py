"""Bilanço / Gelir Tablosu (TL ve USD) ALT HESAP AÇILIMI — ana (3 haneli) hesap satırı tıklanınca bağlı tüm alt seviyeler aynı sayfada açılır.

Veri kaynağı raporların KENDİ sorgusudur (bkz. ``raporlar._hareketler`` / ``mizan_usd``: tek sorguda per-hesap borç/alacak); burada ek sorgu yalnız hesap
planı adları için BİR kez atılır (N+1 yok). Hiyerarşi hesap kodundan türetilir (320.10.0001 → üst 320.10 → 320; bkz. HesapPlani). Düğüm tutarı =
kendi doğrudan hareketi + tüm alt düğümler (mizan muavin ile aynı toplama); ara düğümün (ör. 320.10) kendi doğrudan hareketi varsa "doğrudan hareket"
satırı olarak ayrıca gösterilir ki alt satırlar toplamı üst satıra eşit kalsın.

Kontrol: ana satırın raporlanan tutarı (``raporlar._ana_topla`` / USD mizan roll-up — bağımsız yol) ile ağaç toplamı karşılaştırılır; fark varsa satırda ``fark``
doldurulur (uyarı). Normalde 0'dır; hesap planı/kod tutarsızlığını yakalamak içindir.

Gösterim: ``duz_satirlar`` hiyerarşiyi DÜZ listeye çevirir (her satır: id, ust, derinlik, kod, ad, tutar, var, sifir, yaprak); şablon ``core/_acilim_alt_satirlar.html``,
davranış ``core/_acilim_arac.html`` (tek ortak JS). ``sifir`` = düğüm ve tüm alt düğümleri 0 bakiyeli (varsayılan gizli).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from core.models import HesapPlani

SIFIR = Decimal("0.00")
KAYIP_AD = "(hesap planında yok)"
KURUS = Decimal("0.01")


def _fark(raporlanan: Decimal, agac_toplami: Decimal):
    """İki tutar arasındaki fark KURUŞ (2 hane) hassasiyetinde; 0 ise None. USD'de her satır kendi kuruyla bölündüğü için (tam hassasiyetli Decimal) toplam
    sırası 1e-22 mertebesinde gürültü bırakır — bu GERÇEK bir fark değildir, uyarı vermemeli."""
    f = (raporlanan - agac_toplami).quantize(KURUS)
    return f if f != 0 else None


@dataclass
class Dugum:
    kod: str
    ad: str
    net: Decimal = SIFIR                     # bu hesabın KENDİ doğrudan hareketi (borç − alacak)
    cocuk: list = field(default_factory=list)
    toplam: Decimal = SIFIR                  # kendi + tüm alt düğümler
    sifir: bool = True                       # düğüm + tüm alt düğümler 0 bakiyeli mi


def agac_kur(net_hesap: dict) -> dict:
    """{hesap_kodu: net (borç − alacak, işaretsiz yön)} → {ana_kod: kök Dugum}. Hesap planındaki TÜM hesaplar (hareketsiz olanlar dahil — "sıfır bakiyeleri göster" için) ve
    hareketi olup planda bulunmayan kodlar (ara üst düğümler sentezlenir) ağaca girer."""
    plan = dict(HesapPlani.objects.values_list("hesap_kodu", "hesap_adi"))
    kodlar = set(plan) | set(net_hesap)
    tum = set()
    for k in kodlar:
        parca = k.split(".")
        for i in range(1, len(parca) + 1):
            tum.add(".".join(parca[:i]))
    dugumler = {k: Dugum(k, plan.get(k, KAYIP_AD), net_hesap.get(k, SIFIR)) for k in tum}
    for k in sorted(tum):
        if "." in k:
            dugumler[k.rsplit(".", 1)[0]].cocuk.append(dugumler[k])
    kokler = {k: d for k, d in dugumler.items() if "." not in k}

    def hesapla(d):
        d.toplam = d.net
        d.sifir = True
        for c in d.cocuk:
            hesapla(c)
            d.toplam += c.toplam
        d.sifir = (d.toplam == 0) and all(c.sifir for c in d.cocuk) and d.net == 0
        # toplam 0 ama alt hesaplar birbirini götürüyorsa (±) satır görünür kalır (alt satırlar bakiyeli)
    for d in kokler.values():
        hesapla(d)
    return kokler


def duz_satirlar(dugumler, isaret: int, derinlik: int, ust_id: str) -> list:
    """Düğüm listesini (kod sıralı) DÜZ satırlara çevirir; her satır ``ust_id`` altında. ``isaret``: tutar = isaret × (borç − alacak)."""
    sonuc = []
    for d in sorted(dugumler, key=lambda x: x.kod):
        sid = f"h{d.kod}"
        sonuc.append(dict(id=sid, ust=ust_id, derinlik=derinlik, kod=d.kod, ad=d.ad, tutar=isaret * d.toplam, var=bool(d.cocuk),
                          sifir=d.sifir, yaprak=not d.cocuk, dogrudan=False))
        if d.cocuk:
            if d.net != 0:                    # ara düğümün kendi doğrudan hareketi: alt toplamı üst satıra eşit kalsın
                sonuc.append(dict(id=f"{sid}~", ust=sid, derinlik=derinlik + 1, kod="", ad=f"{d.kod} — doğrudan hareket", tutar=isaret * d.net,
                                  var=False, sifir=False, yaprak=False, dogrudan=True))
            sonuc.extend(duz_satirlar(d.cocuk, isaret, derinlik + 1, sid))
    return sonuc


def ana_alt_satirlar(kok: Dugum, isaret: int) -> list:
    """Bir ANA hesap satırının altındaki tüm düzeyler (ana satırın kendisi hariç)."""
    ust = f"h{kok.kod}"
    sonuc = []
    if kok.cocuk and kok.net != 0:
        sonuc.append(dict(id=f"{ust}~", ust=ust, derinlik=1, kod="", ad=f"{kok.kod} — doğrudan hareket", tutar=isaret * kok.net,
                          var=False, sifir=False, yaprak=False, dogrudan=True))
    sonuc.extend(duz_satirlar(kok.cocuk, isaret, 1, ust))
    return sonuc


def bilanco_ekle(gruplar, isaret: int, agac: dict) -> None:
    """Bilanço grup satırlarına (BilancoSatir) ``alt`` + ``fark`` yazar. Aktif: isaret +1 (net), Pasif: −1."""
    for g in gruplar:
        for s in g.satirlar:
            kok = agac.get(s.kod)
            if kok is None:                    # "—" (dönem sonucu) ya da hareketsiz ana satır
                continue
            s.alt = ana_alt_satirlar(kok, isaret)
            s.fark = _fark(s.tutar, isaret * kok.toplam)


def gelir_ekle(satirlar, kalem_ana: dict, agac: dict) -> None:
    """Gelir tablosu satırlarına (GelirSatir, ``kalem`` dolu olanlar) ``alt`` + ``fark`` yazar. Alacak kalemleri (A, E, H) tutar = alacak − borç; borç kalemleri
    (B, C, D, F, G, I, J) tutar = borç − alacak; '*' (yansıtılmamış maliyet ve diğer) = alacak − borç. ``kalem_ana``: {kalem: [ana hesap kodları]}."""
    for s in satirlar:
        if not s.kalem:
            continue
        isaret = -1 if s.kalem in ("A", "E", "H", "*") else 1
        kokler = [agac[a] for a in kalem_ana.get(s.kalem, []) if a in agac]
        if not kokler:
            continue
        s.alt = duz_satirlar(kokler, isaret, 1, f"k{s.kalem}")
        s.fark = _fark(s.tutar, sum((isaret * k.toplam for k in kokler), SIFIR))
