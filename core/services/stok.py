"""Stok/ürün kartı (STOKLAR — master) servis katmanı. Kurallar tek noktada.

- Kod OTOMATİK: ``ÜST.kod-ALT.kod-NNNN`` (örn. 150-10-0001); sıra her ALT kategori
  içinde ayrı ilerler. Elle girilmez/değiştirilmez. Silinen numara tekrar kullanılmaz
  (o kategorideki en büyük sıranın +1'i alınır).
- Kart yalnız ALT (yaprak değil — "alt") kategoriye bağlanır (ust dolu). Üst kategoriye
  stok açılamaz. Kategori ve kod oluşturmadan sonra DEĞİŞMEZ.
- Üretim ve fatura birimi farklı olabilir; ``cevirici`` = 1 üretim birimi kaç fatura
  birimi eder (> 0). KDV oranı ZORUNLU (tevkifat opsiyonel kalır).
- Alış fiyatı (tutar + para birimi) tamamen opsiyonel, yalnız BİLGİ amaçlı — fatura/
  teklif-sipariş fiyatını ETKİLEMEZ, muhasebeye yansımaz.
- Ürün grubu (satınalma/üretim/satış) birden çok seçilebilir, en az biri ZORUNLU.
  Satış işaretli değilse teklif/katalog teknik alanları (ölçü/ağırlık/yükleme adedi)
  serviste None'a sabitlenir — formda ne gönderilirse gönderilsin kayıtta kalmaz.
- Silme: soft-delete (iz kalır).
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone

from core.metin import buyuk_harf_tr
from core.models import Birim, Cari, Kategori, KdvOrani, Stok, StokFiyat, TevkifatOrani
from core.sayi import SayiHatasi, parse_tr
from core.services import kategori as kategori_servis


class StokHatasi(ValueError):
    """Stok kural ihlali (Türkçe mesaj)."""


def aktif_stoklar():
    """Silinmemiş stoklar (kod sırasıyla); kategori + birimler birlikte çekilir."""
    return (Stok.objects.filter(silindi=False)
            .select_related("kategori", "kategori__ust", "uretim_birimi",
                            "fatura_birimi", "kdv", "tevkifat", "tedarikci")
            .order_by("kod"))


def sonraki_stok_kodu(kategori: Kategori) -> str:
    """Bir ALT kategori için sıradaki stok kodunu üretir: ÜST.kod-ALT.kod-NNNN."""
    if kategori.ust_id is None:
        raise StokHatasi("Stok yalnız ALT kategoriye açılabilir (üst kategori değil).")
    onek = f"{kategori.ust.kod}-{kategori.kod}-"
    son = 0
    for k in Stok.objects.filter(kategori=kategori).values_list("kod", flat=True):
        parca = k.rsplit("-", 1)[-1]
        if parca.isdigit():
            son = max(son, int(parca))
    return f"{onek}{str(son + 1).zfill(4)}"


def _ad_dogrula(ad):
    ad = buyuk_harf_tr((ad or "").strip())
    if not ad:
        raise StokHatasi("Stok adı boş olamaz.")
    return ad


def _birim_coz(birim_id, etiket):
    b = Birim.objects.filter(pk=birim_id, silindi=False).first()
    if b is None:
        raise StokHatasi(f"{etiket} bulunamadı.")
    return b


def _kdv_coz(kdv_id):
    """Zorunlu KDV oranı FK çözümü."""
    if not kdv_id:
        raise StokHatasi("KDV oranı seçilmelidir.")
    k = KdvOrani.objects.filter(pk=kdv_id, silindi=False).first()
    if k is None:
        raise StokHatasi("KDV oranı bulunamadı.")
    return k


def _tevkifat_coz(tevkifat_id):
    """Opsiyonel tevkifat oranı FK çözümü (boşsa None)."""
    if not tevkifat_id:
        return None
    t = TevkifatOrani.objects.filter(pk=tevkifat_id, silindi=False).first()
    if t is None:
        raise StokHatasi("Tevkifat oranı bulunamadı.")
    return t


def _tedarikci_coz(tedarikci_id):
    """Opsiyonel tedarikçi (Cari) FK çözümü (boşsa None)."""
    if not tedarikci_id:
        return None
    c = Cari.objects.filter(pk=tedarikci_id, silindi=False).first()
    if c is None:
        raise StokHatasi("Tedarikçi cari bulunamadı.")
    return c


def _cevirici_dogrula(deger):
    try:
        c = parse_tr(deger)
    except SayiHatasi:
        raise StokHatasi("Çevirici geçerli bir sayı olmalı.")
    if c <= 0:
        raise StokHatasi("Çevirici sıfırdan büyük olmalı.")
    return c


def _negatif_olmaz(deger, etiket) -> Decimal:
    """≥ 0 ondalık doğrular; boş/None -> 0 (alanlar opsiyonel, varsayılan 0)."""
    try:
        d = parse_tr(deger if deger not in (None, "") else 0)
    except SayiHatasi:
        raise StokHatasi(f"{etiket} geçerli bir sayı olmalı.")
    if d < 0:
        raise StokHatasi(f"{etiket} negatif olamaz.")
    return d


def _tutar_opsiyonel(deger, etiket):
    """≥ 0 ondalık veya None — boş girilirse "bilinmiyor" demektir, 0 değil."""
    if deger in (None, ""):
        return None
    try:
        d = parse_tr(deger)
    except SayiHatasi:
        raise StokHatasi(f"{etiket} geçerli bir sayı olmalı.")
    if d < 0:
        raise StokHatasi(f"{etiket} negatif olamaz.")
    return d


def _pb_dogrula(para_birimi):
    from core.models import YevmiyeSatir
    pb = (para_birimi or "TRY").strip().upper()
    if pb not in dict(YevmiyeSatir.IslemPB.choices):
        raise StokHatasi("Geçersiz para birimi.")
    return pb


SATIS_URUNU_MAMUL_MESAJI = ("Satış ürünü ham madde (150) ve yarı mamul (151) kartlarında işaretlenemez; teklif/proforma/sipariş listesine "
                            "yalnız 152 MAMULLER gelir.")


def _grup_dogrula(satinalma_urunu, uretim_urunu, satis_urunu, kategori=None):
    if not (satinalma_urunu or uretim_urunu or satis_urunu):
        raise StokHatasi("En az bir grup (Satınalma/Üretim/Satış) seçilmelidir.")
    if satis_urunu and kategori is not None and not kategori_servis.satis_urunu_olabilir_mi(kategori):
        raise StokHatasi(SATIS_URUNU_MAMUL_MESAJI)


def _tam_sayi_opsiyonel(deger, etiket):
    """≥ 0 tam sayı veya None — boş girilirse alan hiç doldurulmamış demektir."""
    if deger in (None, ""):
        return None
    try:
        d = int(deger)
    except (TypeError, ValueError):
        raise StokHatasi(f"{etiket} geçerli bir tam sayı olmalı.")
    if d < 0:
        raise StokHatasi(f"{etiket} negatif olamaz.")
    return d


# SEMTA ürün kataloğu teknik ölçü tablosuyla birebir; yalnız satis_urunu=True
# kartlarda anlamlı — kart bu grupla işaretli değilse bu alanların HEPSİ None'a
# sabitlenir (Satınalma-yalnız bir kartta eski/yanlış teklif verisi kalmasın).
_SATIS_ALAN_ADLARI = (
    "basamak_sayisi", "yukseklik", "acik_derinlik", "taban_genisligi", "kapali_boy",
    "agirlik", "azami_yuk", "cbm", "yukleme_20dc", "yukleme_40hq", "yukleme_tir",
)
# model_kodu ayrı tutulur: CharField (null=True DEĞİL), temizlenince None değil "" olur.
_SATIS_METIN_ALAN_ADLARI = ("model_kodu", "ad_en", "hs_kodu", "materyal", "materyal_en", "basamak_gosterim")


def _paket_ici_adet(deger, *, varsayilan):
    """Paket içi adet: boş/None → ``varsayilan`` (oluşturmada 1; düzenlemede mevcut değer KORUNUR — fiyat silme tuzağındaki gibi çağıran vermezse sıfırlanmaz);
    doluysa tam sayı ve en az 1."""
    if deger in (None, ""):
        return varsayilan
    d = _tam_sayi_opsiyonel(deger, "Paket içi adet")
    if d is None or d < 1:
        raise StokHatasi("Paket içi adet en az 1 olmalı.")
    return d


def _satis_alanlarini_coz(satis_urunu, *, model_kodu="", ad_en="", hs_kodu="", materyal="",
                          materyal_en="", basamak_sayisi=None, basamak_gosterim="",
                          yukseklik=None, acik_derinlik=None, taban_genisligi=None,
                          kapali_boy=None, agirlik=None, azami_yuk=None, cbm=None,
                          yukleme_20dc=None, yukleme_40hq=None, yukleme_tir=None):
    if not satis_urunu:
        return {**dict.fromkeys(_SATIS_ALAN_ADLARI, None),
               **dict.fromkeys(_SATIS_METIN_ALAN_ADLARI, "")}
    return {
        "model_kodu": buyuk_harf_tr((model_kodu or "").strip()),
        # ad_en/materyal_en İngilizce SERBEST metin — buyuk_harf_tr UYGULANMAZ (TR
        # formatter "i"yi Türkçe "İ"ye çevirir, İngilizce metni bozar — bkz. Ulke/Sehir
        # ad_en'inde aynı hatanın 2026-09-09'da farkına varıldığı oturum notu).
        "ad_en": (ad_en or "").strip(),
        "hs_kodu": buyuk_harf_tr((hs_kodu or "").strip()),
        "materyal": buyuk_harf_tr((materyal or "").strip()),
        "materyal_en": (materyal_en or "").strip(),
        "basamak_sayisi": _tam_sayi_opsiyonel(basamak_sayisi, "Basamak sayısı"),
        # Serbest metin (örn. "2+2"): büyük/küçük harf aynen korunur, yalnız kenar boşlukları atılır.
        "basamak_gosterim": " ".join((basamak_gosterim or "").split()),
        "yukseklik": _tutar_opsiyonel(yukseklik, "Yükseklik"),
        "acik_derinlik": _tutar_opsiyonel(acik_derinlik, "Açık derinlik"),
        "taban_genisligi": _tutar_opsiyonel(taban_genisligi, "Taban genişliği"),
        "kapali_boy": _tutar_opsiyonel(kapali_boy, "Kapalı boy"),
        "agirlik": _tutar_opsiyonel(agirlik, "Ağırlık"),
        "azami_yuk": _tutar_opsiyonel(azami_yuk, "Azami yük"),
        "cbm": _tutar_opsiyonel(cbm, "CBM"),
        "yukleme_20dc": _tam_sayi_opsiyonel(yukleme_20dc, "20' DC yükleme adedi"),
        "yukleme_40hq": _tam_sayi_opsiyonel(yukleme_40hq, "40' HQ yükleme adedi"),
        "yukleme_tir": _tam_sayi_opsiyonel(yukleme_tir, "TIR yükleme adedi"),
    }


def _fiyat_listesini_coz(satis_urunu, *, fiyat_try=None, fiyat_usd=None,
                         fiyat_eur=None, fiyat_gbp=None):
    if not satis_urunu:
        return {"TRY": None, "USD": None, "EUR": None, "GBP": None}
    return {
        "TRY": _tutar_opsiyonel(fiyat_try, "TRY satış fiyatı"),
        "USD": _tutar_opsiyonel(fiyat_usd, "USD satış fiyatı"),
        "EUR": _tutar_opsiyonel(fiyat_eur, "EUR satış fiyatı"),
        "GBP": _tutar_opsiyonel(fiyat_gbp, "GBP satış fiyatı"),
    }


def _fiyat_listesini_yaz(stok, fiyatlar, kullanici=None):
    """``fiyatlar``: {"TRY": Decimal|None, ...}. None -> aktif satır varsa soft-delete;
    sayı -> upsert (fiziksel silme yok, diğer satış alanlarıyla aynı invariant)."""
    mevcutlar = {f.para_birimi: f for f in stok.fiyatlar.filter(silindi=False)}
    for pb, deger in fiyatlar.items():
        mevcut = mevcutlar.get(pb)
        if deger is None:
            if mevcut is not None:
                mevcut.silindi = True
                mevcut.silindi_at = timezone.now()
                mevcut.updated_by = kullanici
                mevcut.save(update_fields=["silindi", "silindi_at", "updated_by", "updated_at"])
        elif mevcut is not None:
            if mevcut.fiyat != deger:
                mevcut.fiyat = deger
                mevcut.updated_by = kullanici
                mevcut.save(update_fields=["fiyat", "updated_by", "updated_at"])
        else:
            StokFiyat.objects.create(stok=stok, para_birimi=pb, fiyat=deger,
                                     created_by=kullanici, updated_by=kullanici)


def satis_urunleri_fiyatlariyla():
    """satis_urunu=True stoklar + aktif fiyat listesi (prefetch) — Satış Teklifi ekranı
    için: her stok, ``.fiyatlar.all()`` üzerinden PB başına en fazla bir aktif satır taşır."""
    return (Stok.objects.filter(silindi=False, satis_urunu=True)
            .select_related("kdv")
            .prefetch_related(Prefetch("fiyatlar", queryset=StokFiyat.objects.filter(silindi=False)))
            .order_by("kod"))


@transaction.atomic
def stok_olustur(*, ad, kategori_id, uretim_birimi_id, fatura_birimi_id,
                 cevirici=Decimal("1"), kdv_id=None, tevkifat_id=None,
                 kritik_stok=Decimal("0"), tedarikci_id=None, tedarikci_adi="",
                 stoklu_uretim=False, parti_miktari=Decimal("0"),
                 alis_fiyati=None, alis_fiyati_pb="TRY",
                 satinalma_urunu=False, uretim_urunu=True, satis_urunu=False,
                 model_kodu="", ad_en="", hs_kodu="", materyal="", materyal_en="",
                 basamak_sayisi=None, basamak_gosterim="", yukseklik=None, acik_derinlik=None,
                 taban_genisligi=None, kapali_boy=None, agirlik=None, azami_yuk=None,
                 cbm=None, yukleme_20dc=None, yukleme_40hq=None, yukleme_tir=None,
                 gorsel=None, fiyat_try=None, fiyat_usd=None, fiyat_eur=None, fiyat_gbp=None,
                 varyantli=False, varyant_boyutlari=(), kullanici=None, paket_ici_adet=None) -> Stok:
    from core.services import varyant as varyant_servis
    ad = _ad_dogrula(ad)
    try:
        boyutlar = varyant_servis.boyutlari_dogrula(varyantli, varyant_boyutlari)
    except varyant_servis.VaryantHatasi as e:
        raise StokHatasi(str(e))
    kategori = Kategori.objects.filter(pk=kategori_id, silindi=False).first()
    if kategori is None:
        raise StokHatasi("Kategori bulunamadı.")
    if kategori.ust_id is None:
        raise StokHatasi("Stok yalnız ALT kategoriye açılabilir (üst kategori değil).")
    uretim = _birim_coz(uretim_birimi_id, "Üretim birimi")
    fatura = _birim_coz(fatura_birimi_id, "Fatura birimi")
    _grup_dogrula(satinalma_urunu, uretim_urunu, satis_urunu, kategori)
    satis_alanlari = _satis_alanlarini_coz(
        satis_urunu, model_kodu=model_kodu, ad_en=ad_en, hs_kodu=hs_kodu,
        materyal=materyal, materyal_en=materyal_en, basamak_sayisi=basamak_sayisi,
        basamak_gosterim=basamak_gosterim,
        yukseklik=yukseklik, acik_derinlik=acik_derinlik, taban_genisligi=taban_genisligi,
        kapali_boy=kapali_boy, agirlik=agirlik, azami_yuk=azami_yuk, cbm=cbm,
        yukleme_20dc=yukleme_20dc, yukleme_40hq=yukleme_40hq, yukleme_tir=yukleme_tir)
    fiyat_listesi = _fiyat_listesini_coz(
        satis_urunu, fiyat_try=fiyat_try, fiyat_usd=fiyat_usd,
        fiyat_eur=fiyat_eur, fiyat_gbp=fiyat_gbp)
    stok = Stok.objects.create(
        kod=sonraki_stok_kodu(kategori), ad=ad, kategori=kategori,
        uretim_birimi=uretim, fatura_birimi=fatura,
        cevirici=_cevirici_dogrula(cevirici),
        kdv=_kdv_coz(kdv_id), tevkifat=_tevkifat_coz(tevkifat_id),
        kritik_stok=_negatif_olmaz(kritik_stok, "Kritik stok seviyesi"),
        stoklu_uretim=bool(stoklu_uretim), parti_miktari=_negatif_olmaz(parti_miktari, "Parti miktarı"),
        tedarikci=_tedarikci_coz(tedarikci_id),
        tedarikci_adi=(tedarikci_adi or "").strip(),
        alis_fiyati=_tutar_opsiyonel(alis_fiyati, "Alış fiyatı"),
        alis_fiyati_pb=_pb_dogrula(alis_fiyati_pb),
        satinalma_urunu=bool(satinalma_urunu), uretim_urunu=bool(uretim_urunu),
        satis_urunu=bool(satis_urunu),
        paket_ici_adet=_paket_ici_adet(paket_ici_adet, varsayilan=1),
        gorsel=(gorsel if satis_urunu else None),
        varyantli=bool(varyantli), varyant_boyutlari=boyutlar,
        created_by=kullanici, updated_by=kullanici,
        **satis_alanlari,
    )
    _fiyat_listesini_yaz(stok, fiyat_listesi, kullanici)
    if stok.varyantli:
        varyant_servis.standart_varyant(stok, kullanici)          # standart (SEMTA/…) varyant satırı hazır gelsin
    return stok


def stok_kopyala(stok: Stok, kullanici=None) -> Stok:
    """Var olan bir stok kartının birebir kopyasını oluşturur. ``kod`` farklıdır
    (aynı kategoride sıradaki numarayı otomatik alır); ``ad`` sonuna " KOPYA"
    eklenir (hangisinin kopya olduğu ayırt edilsin diye) — kategori, birimler,
    çevirici, KDV/tevkifat, kritik stok, tedarikçi, alış fiyatı, ürün grubu,
    satış/teklif alanları, fiyat listesi ve görsel aynen kopyalanır.
    """
    fiyatlar = {f.para_birimi: f.fiyat for f in stok.fiyatlar.filter(silindi=False)}
    return stok_olustur(
        ad=f"{stok.ad} KOPYA", kategori_id=stok.kategori_id,
        uretim_birimi_id=stok.uretim_birimi_id, fatura_birimi_id=stok.fatura_birimi_id,
        cevirici=stok.cevirici, kdv_id=stok.kdv_id, tevkifat_id=stok.tevkifat_id,
        kritik_stok=stok.kritik_stok, stoklu_uretim=stok.stoklu_uretim, parti_miktari=stok.parti_miktari, tedarikci_id=stok.tedarikci_id,
        tedarikci_adi=stok.tedarikci_adi,
        alis_fiyati=stok.alis_fiyati, alis_fiyati_pb=stok.alis_fiyati_pb,
        satinalma_urunu=stok.satinalma_urunu, uretim_urunu=stok.uretim_urunu,
        satis_urunu=stok.satis_urunu, model_kodu=stok.model_kodu, ad_en=stok.ad_en,
        hs_kodu=stok.hs_kodu, materyal=stok.materyal, materyal_en=stok.materyal_en,
        basamak_sayisi=stok.basamak_sayisi, basamak_gosterim=stok.basamak_gosterim,
        yukseklik=stok.yukseklik, acik_derinlik=stok.acik_derinlik,
        taban_genisligi=stok.taban_genisligi, kapali_boy=stok.kapali_boy,
        agirlik=stok.agirlik, azami_yuk=stok.azami_yuk, cbm=stok.cbm,
        yukleme_20dc=stok.yukleme_20dc, yukleme_40hq=stok.yukleme_40hq,
        yukleme_tir=stok.yukleme_tir, paket_ici_adet=stok.paket_ici_adet, gorsel=(stok.gorsel if stok.gorsel else None),
        fiyat_try=fiyatlar.get("TRY"), fiyat_usd=fiyatlar.get("USD"),
        fiyat_eur=fiyatlar.get("EUR"), fiyat_gbp=fiyatlar.get("GBP"),
        varyantli=stok.varyantli, varyant_boyutlari=list(stok.varyant_boyutlari or []),
        kullanici=kullanici)


@transaction.atomic
def stok_guncelle(stok: Stok, *, ad, uretim_birimi_id, fatura_birimi_id,
                  cevirici, kdv_id=None, tevkifat_id=None,
                  kritik_stok=Decimal("0"), tedarikci_id=None, tedarikci_adi="",
                  stoklu_uretim=False, parti_miktari=Decimal("0"),
                  alis_fiyati=None, alis_fiyati_pb="TRY",
                  satinalma_urunu=False, uretim_urunu=True, satis_urunu=False,
                  model_kodu="", ad_en="", hs_kodu="", materyal="", materyal_en="",
                  basamak_sayisi=None, basamak_gosterim="", yukseklik=None, acik_derinlik=None,
                  taban_genisligi=None, kapali_boy=None, agirlik=None, azami_yuk=None,
                  cbm=None, yukleme_20dc=None, yukleme_40hq=None, yukleme_tir=None,
                  gorsel=None, fiyat_try=None, fiyat_usd=None, fiyat_eur=None, fiyat_gbp=None,
                  varyantli=False, varyant_boyutlari=(), kullanici=None, paket_ici_adet=None) -> Stok:
    """Ad, birimler, çevirici, vergi/stok/grup/teklif/görsel/fiyat listesi alanları
    güncellenir. KOD ve KATEGORİ DEĞİŞMEZ. ``gorsel=None`` + Satış işaretliyse mevcut
    görsel korunur (yeni dosya yüklenmedi demektir); Satış işareti kaldırılırsa görsel
    de temizlenir (bkz. diğer satış/teklif alanları). Varyantlı/boyut ayarı değişince
    StokVaryant satırları eşitlenir (bkz. core.services.varyant)."""
    from core.services import varyant as varyant_servis
    if stok.silindi:
        raise StokHatasi("Silinmiş stok düzenlenemez.")
    try:
        boyutlar = varyant_servis.boyutlari_dogrula(varyantli, varyant_boyutlari)
    except varyant_servis.VaryantHatasi as e:
        raise StokHatasi(str(e))
    _grup_dogrula(satinalma_urunu, uretim_urunu, satis_urunu, stok.kategori)
    satis_alanlari = _satis_alanlarini_coz(
        satis_urunu, model_kodu=model_kodu, ad_en=ad_en, hs_kodu=hs_kodu,
        materyal=materyal, materyal_en=materyal_en, basamak_sayisi=basamak_sayisi,
        basamak_gosterim=basamak_gosterim,
        yukseklik=yukseklik, acik_derinlik=acik_derinlik, taban_genisligi=taban_genisligi,
        kapali_boy=kapali_boy, agirlik=agirlik, azami_yuk=azami_yuk, cbm=cbm,
        yukleme_20dc=yukleme_20dc, yukleme_40hq=yukleme_40hq, yukleme_tir=yukleme_tir)
    fiyat_listesi = _fiyat_listesini_coz(
        satis_urunu, fiyat_try=fiyat_try, fiyat_usd=fiyat_usd,
        fiyat_eur=fiyat_eur, fiyat_gbp=fiyat_gbp)
    stok.ad = _ad_dogrula(ad)
    stok.uretim_birimi = _birim_coz(uretim_birimi_id, "Üretim birimi")
    stok.fatura_birimi = _birim_coz(fatura_birimi_id, "Fatura birimi")
    stok.cevirici = _cevirici_dogrula(cevirici)
    stok.kdv = _kdv_coz(kdv_id)
    stok.tevkifat = _tevkifat_coz(tevkifat_id)
    stok.kritik_stok = _negatif_olmaz(kritik_stok, "Kritik stok seviyesi")
    stok.stoklu_uretim = bool(stoklu_uretim)
    stok.parti_miktari = _negatif_olmaz(parti_miktari, "Parti miktarı")
    stok.tedarikci = _tedarikci_coz(tedarikci_id)
    stok.tedarikci_adi = (tedarikci_adi or "").strip()
    stok.alis_fiyati = _tutar_opsiyonel(alis_fiyati, "Alış fiyatı")
    stok.alis_fiyati_pb = _pb_dogrula(alis_fiyati_pb)
    stok.satinalma_urunu = bool(satinalma_urunu)
    stok.uretim_urunu = bool(uretim_urunu)
    stok.satis_urunu = bool(satis_urunu)
    stok.paket_ici_adet = _paket_ici_adet(paket_ici_adet, varsayilan=stok.paket_ici_adet)
    for alan, deger in satis_alanlari.items():
        setattr(stok, alan, deger)
    if satis_urunu:
        if gorsel is not None:             # yalnız yeni dosya yüklendiyse değiştir
            stok.gorsel = gorsel
    else:
        stok.gorsel = None
    varyant_degisti = (stok.varyantli, list(stok.varyant_boyutlari or [])) != (bool(varyantli), boyutlar)
    stok.varyantli, stok.varyant_boyutlari = bool(varyantli), boyutlar
    stok.updated_by = kullanici
    stok.save(update_fields=[
        "ad", "uretim_birimi", "fatura_birimi", "cevirici", "kdv", "tevkifat",
        "kritik_stok", "stoklu_uretim", "parti_miktari", "tedarikci", "tedarikci_adi", "alis_fiyati", "alis_fiyati_pb",
        "satinalma_urunu", "uretim_urunu", "satis_urunu", "paket_ici_adet",
        *_SATIS_ALAN_ADLARI, *_SATIS_METIN_ALAN_ADLARI,
        "gorsel", "varyantli", "varyant_boyutlari", "updated_by", "updated_at"])
    _fiyat_listesini_yaz(stok, fiyat_listesi, kullanici)
    if varyant_degisti:
        try:
            varyant_servis.stok_varyantlarini_esitle(stok, kullanici)
        except varyant_servis.VaryantHatasi as e:
            raise StokHatasi(str(e))                      # atomic: kart kaydı da geri alınır
    return stok


def stok_sil(stok: Stok, kullanici=None) -> Stok:
    """Soft-delete (iz kalır)."""
    if stok.silindi:
        return stok
    stok.silindi = True
    stok.silindi_at = timezone.now()
    stok.updated_by = kullanici
    stok.save(update_fields=["silindi", "silindi_at", "updated_by", "updated_at"])
    return stok
