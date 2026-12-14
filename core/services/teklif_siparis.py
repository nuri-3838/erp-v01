"""TEKLİF & PROFORMA & SİPARİŞ & İRSALİYE servis katmanı — Satınalma/Satış teklifi,
(yalnız Satış) proforması, siparişi ve (yalnız Satınalma/Alış) irsaliyesi.

TEKLİF/PROFORMA/SİPARİŞ TİCARİ belge: yevmiye fişi ÜRETMEZ, stok hareketi YARATMAZ.
İRSALİYE ise BİLİNÇLİ istisna — onaylanınca GERÇEK stok girişi yazar (mal fatura
beklenmeden depoya girmiş sayılır). belge_tur × yon — ekranları tek modelden besler.
ALIŞ yönünde onay, otomasyon zincirini de tetikler: Teklif onaylanınca Taslak Sipariş,
Sipariş onaylanınca Taslak İrsaliye + stok girişi, İrsaliye onaylanınca Taslak Alış
Faturası — hepsi arka planda sessizce (bkz. teklif_siparis_onayla). SATIŞ yönünde
otomasyon yok, dönüşümler manuel ve üç aşamalı: Teklif → Proforma (teklifi_proformaya_
cevir) → Sipariş (proformayi_siparise_cevir, aday müşteride ENGELLENİR) →
core.services.fatura üzerinden Faturaya Çevir ekranı."""
from __future__ import annotations

from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Max

from core.models import (AdayMusteri, BankaHesap, Cari, CariSevkAdresi, Depo, KdvOrani, Kur, Stok, StokHareket,
                         StokMaliyetKatmani, StokMaliyetTuketimi, TanimSecenegi, TeklifSiparis,
                         TeklifSiparisKalem, UretimEmri, YevmiyeFisi)
from core.sayi import SayiHatasi, parse_tr
from core.services import aday_donustur
from core.services.hareket import HareketHatasi, hareket_ekle, hareket_sil
from core.tarih import tr_bugun


class TeklifSiparisHatasi(ValueError):
    """Teklif/Sipariş kural ihlali (Türkçe mesaj)."""


# Belge no öneki, belge_tur × yon'a göre (SAT-2026-0001 gibi). (IRSALIYE, SATIS) = SATIŞ İRSALİYESİ (2026-10-20): onayda stok ÇIKIŞI + satış maliyeti fişi yazar,
# faturaya çevrilince fatura stok/maliyet yazmaz (bkz. _satis_irsaliye_cikis_yaz). PROFORMA yalnız SATIŞ'ta var (bkz. TeklifSiparis docstring'i, Teklif→Proforma→Sipariş).
_BELGE_ONEK = {
    (TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.ALIS): "SAT",
    (TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.ALIS): "SAS",
    (TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.ALIS): "SAI",
    (TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.SATIS): "SSI",
    (TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.SATIS): "SST",
    (TeklifSiparis.BelgeTur.PROFORMA, TeklifSiparis.Yon.SATIS): "SSP",
    (TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.SATIS): "SSS",
}

# Aday müşteriye (CRM lead, henüz Cari değil) yalnız bu iki ekrandan belge açılabilir —
# ikisi de SATIŞ zincirinin henüz muhasebe/stok'a dokunmayan ilk iki aşaması. SIPARIS'e
# (ne satış ne alış) aday müşteri hiçbir zaman giremez (bkz. proformayi_siparise_cevir).
_ADAY_MUSTERI_IZINLI = {
    (TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.SATIS),
    (TeklifSiparis.BelgeTur.PROFORMA, TeklifSiparis.Yon.SATIS),
}


def _sayi(deger, etiket, *, pozitif=False):
    try:
        d = parse_tr(deger if deger not in (None, "") else 0)
    except SayiHatasi:
        raise TeklifSiparisHatasi(f"{etiket} geçerli bir sayı olmalı.")
    if pozitif and d <= 0:
        raise TeklifSiparisHatasi(f"{etiket} sıfırdan büyük olmalı.")
    if d < 0:
        raise TeklifSiparisHatasi(f"{etiket} negatif olamaz.")
    return d


def aktif_teklif_siparisler(belge_tur, yon):
    # cari__ulke/aday_musteri__ulke: Satış Teklifi listesindeki "Ülke" sütunu için (bkz.
    # core/templates/core/teklif_siparis_listesi.html) — diğer ekranlarda kullanılmasa da
    # ek JOIN maliyeti düşük, N+1 sorgudan kaçınmak için burada tutuluyor.
    return (TeklifSiparis.objects.filter(silindi=False, belge_tur=belge_tur, yon=yon)
            .select_related("cari__ulke", "aday_musteri__ulke"))


def _yuzde(deger, etiket):
    """0-100 arası ondalık doğrular; boş/None -> 0 (iskonto opsiyonel, varsayılan yok)."""
    try:
        d = parse_tr(deger if deger not in (None, "") else 0)
    except SayiHatasi:
        raise TeklifSiparisHatasi(f"{etiket} geçerli bir sayı olmalı.")
    if d < 0 or d > 100:
        raise TeklifSiparisHatasi(f"{etiket} 0 ile 100 arasında olmalı.")
    return d


IHRACAT_ISTISNA_KODU = "301"          # KDV Kanunu 11/1-a (mal ihracatı) istisna kodu


def yurt_disi_taraf_mi(cari=None, aday=None) -> bool:
    """Karşı taraf yurt dışı mı: cari kategorisi 120-20 (MÜŞTERİLER - YURTDIŞI) ya da ülke ≠ TÜRKİYE.
    Ülke boşsa (ve kategori yurt dışı değilse) yurt içi sayılır — PDF'teki ``yurt_ici`` kuralıyla aynı."""
    from core.metin import buyuk_harf_tr
    ulke = None
    if cari is not None:
        kat = cari.kategori if cari.kategori_id else None
        if kat is not None and (kat.kod_yolu.startswith("120-20") or "YURTDI" in buyuk_harf_tr(kat.ad).replace("Ş", "S")):
            return True
        ulke = cari.ulke if cari.ulke_id else None
    elif aday is not None:
        ulke = aday.ulke if aday.ulke_id else None
    return bool(ulke is not None and ulke.kod != "TR")


def ihracat_varsayilani(cari=None, aday=None) -> bool:
    """Başlıktaki "İhracat (KDV %0)" anahtarının varsayılanı (yalnız SATIŞ belgeleri): karşı taraf yurt dışıysa AÇIK."""
    return yurt_disi_taraf_mi(cari, aday)


def sifir_kdv():
    """%0 KDV oranı kaydı (ihracat fatura tipinin de kullandığı: oran=0, en küçük pk)."""
    return KdvOrani.objects.filter(oran=0, silindi=False).order_by("pk").first()


def _ihracat_uygula(hazir):
    """Hazırlanan kalemlerin KDV'sini %0'a çeker, tevkifatı kaldırır (ihracatta tevkifat olmaz)."""
    sifir = sifir_kdv()
    if sifir is None:
        raise TeklifSiparisHatasi("%0 KDV oranı tanımlı değil; ihracat belgesi oluşturulamaz.")
    return [(st, mi, bf, isk, sifir, None, um, v) for (st, mi, bf, isk, _kdv, _tev, um, v) in hazir]


def _ihracat_coz(yon, istek, varsayilan=False, mevcut_kod=""):
    """(ihracat_kdv0, kdv_istisna_kodu) çözer. ``istek`` None → ``varsayilan`` (yeni belgede karşı tarafa göre, güncellemede mevcut değer).
    İhracat yalnız SATIŞ belgesinde anlamlıdır."""
    if yon != TeklifSiparis.Yon.SATIS:
        return False, ""
    ihracat = bool(istek) if istek is not None else bool(varsayilan)
    if not ihracat:
        return False, ""
    return True, (mevcut_kod or IHRACAT_ISTISNA_KODU)


def _hazirla(*, cari_id=None, aday_musteri_id=None, satirlar, mevcut_cari_id=None, irsaliye=False):
    """Ortak hazırlık (oluştur/güncelle): cari VEYA aday müşteri (karşılıklı dışlayıcı —
    ikisi birden ya da hiçbiri verilemez) + satırları doğrular. ``irsaliye``: stok girişi yazacak belge — aşırı birim çevrimi koruması (bkz. core.services.birim_cevrim). (cari, aday_musteri, hazir)
    döner — hazir = [(stok, miktar, birim_fiyat, iskonto_yuzdesi, kdv, tevkifat,
    uretim_miktar), ...]."""
    if cari_id and aday_musteri_id:
        raise TeklifSiparisHatasi("Cari ve aday müşteri aynı anda seçilemez.")
    cari = aday = None
    if aday_musteri_id:
        aday = AdayMusteri.objects.filter(pk=aday_musteri_id, silindi=False).first()
        if aday is None:
            raise TeklifSiparisHatasi("Aday müşteri bulunamadı.")
    elif cari_id:
        cari = Cari.objects.filter(pk=cari_id, silindi=False).first()
        if cari is None:
            raise TeklifSiparisHatasi("Cari bulunamadı.")
        from core.services.cari import pasif_kontrol
        pasif_kontrol(cari, TeklifSiparisHatasi, mevcut_cari_id=mevcut_cari_id, ne="Yeni teklif/sipariş/irsaliye")
    else:
        raise TeklifSiparisHatasi("Cari veya aday müşteri seçilmeli.")
    if not satirlar:
        raise TeklifSiparisHatasi("En az bir kalem olmalı.")
    hazir = []
    for sira, s in enumerate(satirlar, start=1):
        stok = (Stok.objects.filter(pk=s["stok_id"], silindi=False)
                .select_related("kdv", "tevkifat").first())
        if stok is None:
            raise TeklifSiparisHatasi("Stok bulunamadı.")
        miktar = _sayi(s.get("miktar"), "Miktar", pozitif=True)
        birim_fiyat = _sayi(s.get("birim_fiyat"), "Birim fiyat")
        iskonto_yuzdesi = _yuzde(s.get("iskonto_yuzdesi"), "İskonto %")
        uretim_miktar = (_sayi(s["uretim_miktar"], "Üretim miktarı", pozitif=True)
                         if s.get("uretim_miktar") not in (None, "") else None)
        if irsaliye:                                                  # SAI-2026-0015: yanlış birimle girilen miktar sessizce 1.000+ kat stok yazmasın
            from core.services import birim_cevrim
            hata = birim_cevrim.irsaliye_kalem_hatasi(stok, miktar, uretim_miktar, satir=sira)
            if hata:
                raise TeklifSiparisHatasi(hata)
        hazir.append((stok, miktar, birim_fiyat, iskonto_yuzdesi, stok.kdv, stok.tevkifat,
                     uretim_miktar, _kalem_varyanti(stok, s.get("varyant"))))
    return cari, aday, hazir


def _kalem_varyanti(stok, deger):
    """Kalemin varyantı (E-3): boş → None (kartın varsayılanı); 'v:…' / pk → StokVaryant (gerekirse açılır). Varyantsız kartta dolu değer hata."""
    from core.services import varyant as varyant_servis
    try:
        return varyant_servis.secim_coz(stok, deger)
    except varyant_servis.VaryantHatasi as e:
        raise TeklifSiparisHatasi(str(e))


def _pb_dogrula(para_birimi):
    pb = (para_birimi or "TRY").strip().upper()
    if pb not in dict(Cari.PARA_CHOICES):
        raise TeklifSiparisHatasi("Geçersiz para birimi.")
    return pb


def _secenek_coz(pk, kategori):
    """Satış Teklifi'nin Tanım Listesi FK'ları: boşsa None; doluysa aktif + doğru kategoride
    bir TanimSecenegi olmalı (yanlış listeden pk gönderilemez)."""
    if not pk:
        return None
    s = TanimSecenegi.objects.filter(pk=pk, silindi=False, kategori=kategori).first()
    if s is None:
        raise TeklifSiparisHatasi(
            f"{TanimSecenegi.Kategori(kategori).label} seçeneği bulunamadı.")
    return s


def _navlun_coz(navlun_tutari):
    if navlun_tutari in (None, ""):
        return None
    return _sayi(navlun_tutari, "Navlun tutarı")


def _teklif_secenekleri(yukleme_sekli_id, odeme_kosulu_id, yukleme_tipi_id, navlun_tutari,
                        teslim_suresi_id=None):
    K = TanimSecenegi.Kategori
    return {
        "yukleme_sekli": _secenek_coz(yukleme_sekli_id, K.YUKLEME_SEKLI),
        "odeme_kosulu": _secenek_coz(odeme_kosulu_id, K.ODEME_KOSULU),
        "yukleme_tipi": _secenek_coz(yukleme_tipi_id, K.YUKLEME_TIPI),
        "teslim_suresi": _secenek_coz(teslim_suresi_id, K.TESLIM_SURESI),
        "navlun_tutari": _navlun_coz(navlun_tutari),
    }


def _banka_coz(banka_hesabi_id, pb):
    """Yalnız SATIŞ+PROFORMA'da anlamlı (PDF + detay sayfasında gösterilir) — boşsa None.
    FİNANS > Banka altındaki (açık) gerçek banka hesaplarından seçilir (core.models.BankaHesap) —
    AYARLAR > Firma Bilgileri'ndeki statik FirmaBanka DEĞİL. Seçilen hesabın para birimi
    proformanın KENDİ para birimiyle uyuşmalı (form/JS zaten yalnız eşleşenleri listeler — bkz.
    satis_proforma_ekle.html; burası sunucu tarafı güvence, JS atlanırsa/devre dışı kalırsa)."""
    if not banka_hesabi_id:
        return None
    banka = BankaHesap.objects.filter(
        pk=banka_hesabi_id, silindi=False, banka__silindi=False).select_related("banka").first()
    if banka is None:
        raise TeklifSiparisHatasi("Banka hesabı bulunamadı.")
    if banka.para_birimi != pb:
        raise TeklifSiparisHatasi(
            "Seçilen banka hesabının para birimi, proformanın para birimiyle uyuşmuyor.")
    return banka


def _depo_coz_irsaliye(belge_tur, depo_id):
    """İRSALİYE'de depo ZORUNLU (gerçek stok hareketi için); diğer belge türlerinde hep None."""
    if belge_tur != TeklifSiparis.BelgeTur.IRSALIYE:
        return None
    depo = Depo.objects.filter(pk=depo_id, silindi=False).first() if depo_id else None
    if depo is None:
        raise TeklifSiparisHatasi("İrsaliye için depo seçilmeli.")
    return depo


def satis_irsaliyesi_mi(ts) -> bool:
    return ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE and ts.yon == TeklifSiparis.Yon.SATIS


def _sevk_bilgisi(belge_tur, yon, cari, sevk_adresi_id, plaka, sofor_adi, sofor_tckn) -> dict:
    """SATIŞ İRSALİYESİ sevk bloğu: carinin sevk adresi + plaka + şoför ad/TCKN (hepsi opsiyonel). Diğer belge türlerinde hep boş döner."""
    bos = {"sevk_adresi": None, "plaka": "", "sofor_adi": "", "sofor_tckn": ""}
    if not (belge_tur == TeklifSiparis.BelgeTur.IRSALIYE and yon == TeklifSiparis.Yon.SATIS):
        return bos
    adres = None
    if sevk_adresi_id:
        adres = CariSevkAdresi.objects.filter(pk=sevk_adresi_id, silindi=False, cari=cari).first()
        if adres is None:
            raise TeklifSiparisHatasi("Sevk adresi bu cariye ait değil.")
    tckn = "".join(c for c in str(sofor_tckn or "") if c.isdigit())
    if tckn:
        from core.dogrulama import tc_gecerli
        if not tc_gecerli(tckn):
            raise TeklifSiparisHatasi("Şoför TCKN geçersiz (11 hane, geçerli kontrol hanesi).")
    return {"sevk_adresi": adres, "plaka": "".join(str(plaka or "").upper().split()), "sofor_adi": (sofor_adi or "").strip(), "sofor_tckn": tckn}


def _kalemleri_yaz(ts, hazir, kullanici):
    for stok, miktar, birim_fiyat, iskonto_yuzdesi, kdv, tevkifat, uretim_miktar, varyant in hazir:
        TeklifSiparisKalem.objects.create(
            teklif_siparis=ts, stok=stok, varyant=varyant, miktar=miktar, birim_fiyat=birim_fiyat,
            iskonto_yuzdesi=iskonto_yuzdesi, kdv=kdv, tevkifat=tevkifat,
            uretim_miktar=uretim_miktar, created_by=kullanici, updated_by=kullanici)


def _sonraki_sira(belge_tur, yon, yil):
    """Belge türü × yön × yıl içinde sıradaki sıra (iptaller dahil; numara yeniden kullanılmaz)."""
    m = (TeklifSiparis.objects.filter(belge_tur=belge_tur, yon=yon, yil=yil)
         .aggregate(m=Max("sira"))["m"])
    return (m or 0) + 1


def _belge_olustur(*, belge_tur, yon, cari=None, aday_musteri=None, tarih,
                   gecerlilik_teslim_tarihi, para_birimi,
                   aciklama, kaynak_teklif=None, kaynak_proforma=None, kaynak_siparis=None,
                   depo=None, banka_hesabi=None, kur=None,
                   irsaliye_no="", yukleme_sekli=None, odeme_kosulu=None, yukleme_tipi=None,
                   teslim_suresi=None, navlun_tutari=None, kullanici=None,
                   sevk_adresi=None, plaka="", sofor_adi="", sofor_tckn="",
                   ihracat_kdv0=False, kdv_istisna_kodu="") -> TeklifSiparis:
    """Numaralı başlık oluşturur: belge_no = ÖNEK-yıl-sıra (müteselsil/boşluksuz — fiş no ile
    aynı invariant, kullanıcı giremez/değiştiremez). Numara çakışırsa (eşzamanlı oluşturma)
    savepoint geri alınır, bir sonraki sırayla yeniden denenir (fis_olustur ile aynı desen)."""
    yil = tarih.year
    onek = _BELGE_ONEK[(belge_tur, yon)]
    for _ in range(10):
        try:
            with transaction.atomic():
                sira = _sonraki_sira(belge_tur, yon, yil)
                return TeklifSiparis.objects.create(
                    belge_tur=belge_tur, yon=yon, cari=cari, aday_musteri=aday_musteri,
                    tarih=tarih,
                    gecerlilik_teslim_tarihi=gecerlilik_teslim_tarihi,
                    belge_no=f"{onek}-{yil}-{sira:04d}", yil=yil, sira=sira,
                    para_birimi=para_birimi, kur=kur, aciklama=(aciklama or "").strip(),
                    kaynak_teklif=kaynak_teklif, kaynak_proforma=kaynak_proforma,
                    kaynak_siparis=kaynak_siparis, depo=depo, banka_hesabi=banka_hesabi,
                    irsaliye_no=(irsaliye_no or "").strip(),
                    yukleme_sekli=yukleme_sekli, odeme_kosulu=odeme_kosulu,
                    yukleme_tipi=yukleme_tipi, teslim_suresi=teslim_suresi,
                    navlun_tutari=navlun_tutari,
                    sevk_adresi=sevk_adresi, plaka=plaka, sofor_adi=sofor_adi, sofor_tckn=sofor_tckn,
                    ihracat_kdv0=ihracat_kdv0, kdv_istisna_kodu=kdv_istisna_kodu,
                    created_by=kullanici, updated_by=kullanici)
        except IntegrityError as e:
            if "uq_teklif_siparis_tur_yon_yil_sira" not in str(e):
                raise
            continue
    raise TeklifSiparisHatasi("Belge numarası üretilemedi; tekrar deneyin.")


def _aday_musteri_izin_kontrol(belge_tur, yon, aday_musteri_id):
    """Aday müşteriye yalnız SATIŞ+TEKLİF/PROFORMA ekranlarından belge açılabilir — CRM lead
    henüz gerçek Cari değil, Satınalma zincirlerinin ve Sipariş'in hiçbiri (muhasebe hesabı,
    stok hareketi, fatura) onunla çalışamaz (bkz. _ADAY_MUSTERI_IZINLI)."""
    if aday_musteri_id and (belge_tur, yon) not in _ADAY_MUSTERI_IZINLI:
        raise TeklifSiparisHatasi(
            "Aday müşteriye yalnızca satış teklifi veya proforması oluşturulabilir.")


@transaction.atomic
def teklif_siparis_olustur(*, belge_tur, yon, cari_id=None, aday_musteri_id=None, tarih,
                           satirlar, gecerlilik_teslim_tarihi=None, para_birimi="TRY",
                           aciklama="", depo_id=None, irsaliye_no="",
                           yukleme_sekli_id=None, odeme_kosulu_id=None, yukleme_tipi_id=None,
                           teslim_suresi_id=None, banka_hesabi_id=None, kur=None,
                           navlun_tutari=None, taslak_olarak_kaydet=False,
                           kullanici=None, sevk_adresi_id=None, plaka="", sofor_adi="", sofor_tckn="",
                           ihracat_kdv0=None) -> TeklifSiparis:
    """Teklif/Sipariş/İrsaliye başlığı + kalemlerini oluşturur. Yevmiye ÜRETMEZ; İRSALİYE
    stok hareketi de ÜRETMEZ (o yalnız onaylanınca — bkz. teklif_siparis_onayla). Durum
    TASLAK başlar; belge_no otomatik (müteselsil) üretilir.

    İSTİSNA — Satış Teklifi (belge_tur=TEKLIF, yon=SATIS): kullanıcı teklifi hazırlar
    hazırlamaz göndermeyi varsayar; ``taslak_olarak_kaydet=True`` verilmediği sürece durum
    doğrudan GONDERILDI başlar (TASLAK → Onayla ekstra adımı atlanır). ``taslak_olarak_
    kaydet`` diğer 6 belge_tur/yon kombinasyonunda hiçbir etkisi yoktur (hep TASLAK).

    İHRACAT (KDV %0): ``ihracat_kdv0`` None ise SATIŞ belgesinde karşı taraf yurt dışıysa AÇIK (``ihracat_varsayilani``); True/False elle belirler.
    Açıkken tüm kalemlerin KDV'si %0, tevkifat yok, istisna kodu 301."""
    if belge_tur not in TeklifSiparis.BelgeTur.values:
        raise TeklifSiparisHatasi("Geçersiz belge türü.")
    if yon not in TeklifSiparis.Yon.values:
        raise TeklifSiparisHatasi("Geçersiz yön.")
    _aday_musteri_izin_kontrol(belge_tur, yon, aday_musteri_id)
    cari, aday, hazir = _hazirla(cari_id=cari_id, aday_musteri_id=aday_musteri_id,
                                 satirlar=satirlar, irsaliye=(belge_tur == TeklifSiparis.BelgeTur.IRSALIYE))
    ihracat, istisna = _ihracat_coz(yon, ihracat_kdv0, varsayilan=ihracat_varsayilani(cari, aday))
    if ihracat:
        hazir = _ihracat_uygula(hazir)
    pb = _pb_dogrula(para_birimi)
    if pb == "TRY":
        kur = None
    banka = _banka_coz(banka_hesabi_id, pb)
    depo = _depo_coz_irsaliye(belge_tur, depo_id)
    secenekler = _teklif_secenekleri(yukleme_sekli_id, odeme_kosulu_id, yukleme_tipi_id,
                                     navlun_tutari, teslim_suresi_id)
    sevk = _sevk_bilgisi(belge_tur, yon, cari, sevk_adresi_id, plaka, sofor_adi, sofor_tckn)
    ts = _belge_olustur(belge_tur=belge_tur, yon=yon, cari=cari, aday_musteri=aday, tarih=tarih,
                        gecerlilik_teslim_tarihi=gecerlilik_teslim_tarihi,
                        irsaliye_no=irsaliye_no, **secenekler, **sevk,
                        para_birimi=pb, kur=kur, aciklama=aciklama, depo=depo,
                        banka_hesabi=banka, kullanici=kullanici,
                        ihracat_kdv0=ihracat, kdv_istisna_kodu=istisna)
    _kalemleri_yaz(ts, hazir, kullanici)
    satis_teklifi_mi = belge_tur == TeklifSiparis.BelgeTur.TEKLIF and yon == TeklifSiparis.Yon.SATIS
    if satis_teklifi_mi and not taslak_olarak_kaydet:
        ts.durum = TeklifSiparis.Durum.GONDERILDI
        ts.updated_by = kullanici
        ts.save(update_fields=["durum", "updated_by", "updated_at"])
        if ts.aday_musteri_id:
            aday_donustur.aday_asama_ilerlet(
                ts.aday_musteri, aday_donustur._teklif_rollu_asama(), kullanici=kullanici)
    return ts


def _donusum_hedefi(ts):
    """Belge zaten bir sonraki aşamaya dönüştürülmüş mü? (Teklif->Proforma/Sipariş,
    Proforma->Sipariş, Sipariş->İrsaliye, ya da Faturaya) — dönüşmüşse zincirin bütünlüğünü
    bozacak işlemler (düzenleme/iptal/onay geri alma) engellenir; hedefin Türkçe adı döner,
    dönüşmemişse None."""
    if (ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF
            and ts.donusen_belgeler.filter(silindi=False).exists()):
        return "siparişe" if ts.yon == TeklifSiparis.Yon.ALIS else "proformaya"
    if (ts.belge_tur == TeklifSiparis.BelgeTur.PROFORMA
            and ts.donusen_siparisler.filter(silindi=False).exists()):
        return "siparişe"
    if (ts.belge_tur == TeklifSiparis.BelgeTur.SIPARIS
            and ts.donusen_irsaliyeler.filter(silindi=False).exists()):
        return "irsaliyeye"
    if ts.fatura_id:
        return "faturaya"
    return _uretim_siparisi_hedefi(ts)


def _uretim_siparisi_hedefi(ts):
    """SATIŞ siparişi aktif (iptal edilmemiş) bir ÜRETİM SİPARİŞİNE bağlıysa "üretim siparişine" — arkada ayırma/istasyon emri zinciri varken
    kaynak sipariş düzenlenemez, iptal edilemez, onayı geri alınamaz (eskiden yalnız ekranda kilitliydi; bkz. docs/uretim-siparisi-plan.md).
    Onaylı siparişin kalem revizesi ayrı yoldan (adım 7) yapılır."""
    if (ts.belge_tur == TeklifSiparis.BelgeTur.SIPARIS and ts.yon == TeklifSiparis.Yon.SATIS
            and ts.uretim_emirleri.filter(silindi=False).exclude(durum=UretimEmri.Durum.IPTAL).exists()):
        return "üretim siparişine"
    return None


def _donusum_hedefi_manuel(ts):
    """_donusum_hedefi'nin İPTAL için kullanılan DAR sürümü — yalnız SATIŞ tarafındaki
    MANUEL (kullanıcının kendi seçtiği "Proformaya Çevir"/"Siparişe Çevir" tuşuyla yaptığı)
    dönüşümleri kapsar: Teklif(SATIŞ)->Proforma, Proforma->Sipariş. ALIŞ zinciri (Teklif->Sipariş->İrsaliye->Fatura; 2026-10-14'ten beri o da
    yalnız düğmeyle) kapsam dışı kalmaya devam eder — kullanıcı isteği yalnız SATIŞ'taki zinciri kapsıyor."""
    if (ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF and ts.yon == TeklifSiparis.Yon.SATIS
            and ts.donusen_belgeler.filter(silindi=False).exists()):
        return "proformaya"
    if (ts.belge_tur == TeklifSiparis.BelgeTur.PROFORMA
            and ts.donusen_siparisler.filter(silindi=False).exists()):
        return "siparişe"
    return _uretim_siparisi_hedefi(ts)


@transaction.atomic
def teklif_siparis_guncelle(ts: TeklifSiparis, *, cari_id=None, aday_musteri_id=None, tarih,
                            satirlar, gecerlilik_teslim_tarihi=None, para_birimi="TRY",
                            aciklama="", depo_id=None, irsaliye_no="",
                            yukleme_sekli_id=None, odeme_kosulu_id=None, yukleme_tipi_id=None,
                            teslim_suresi_id=None, banka_hesabi_id=None, kur=None,
                            navlun_tutari=None, kullanici=None, sevk_adresi_id=None, plaka="", sofor_adi="", sofor_tckn="",
                            ihracat_kdv0=None) -> TeklifSiparis:
    """Teklif/Sipariş/İrsaliye başlığı + kalemlerini günceller (belge_tur/yon/belge_no SABİT —
    hangi ekrana ait olduğunu ve numarasını belirler, değişmez). Onaylı belge düzenlenemez
    (önce onayı geri alın); bir sonraki aşamaya dönüştürülmüş belge de düzenlenemez (bkz.
    _donusum_hedefi — durum/onay bağımsız, kaynak belge dönüşümden sonra hiç değişmemeli).
    Satış Teklifi'nde (Gönderildi/Kabul/Red/Süresi Doldu/İptal akışı) yalnız TASLAK
    düzenlenebilir — gönderildikten sonra düzenleme kilitlenir. Eski kalemler soft-delete
    edilir, yenileri yazılır."""
    from django.utils import timezone
    if ts.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş belge düzenlenemez.")
    if ts.durum == TeklifSiparis.Durum.ONAYLI:
        raise TeklifSiparisHatasi("Onaylı belge düzenlenemez; önce onayı geri alın.")
    if (ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF and ts.yon == TeklifSiparis.Yon.SATIS
            and ts.durum != TeklifSiparis.Durum.TASLAK):
        raise TeklifSiparisHatasi("Yalnız taslak durumundaki teklif düzenlenebilir.")
    hedef = _donusum_hedefi(ts)
    if hedef:
        raise TeklifSiparisHatasi(f"Bu belge {hedef} dönüştürülmüş; düzenlenemez.")
    _aday_musteri_izin_kontrol(ts.belge_tur, ts.yon, aday_musteri_id)
    cari, aday, hazir = _hazirla(cari_id=cari_id, aday_musteri_id=aday_musteri_id,
                                 satirlar=satirlar, mevcut_cari_id=ts.cari_id, irsaliye=(ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE))
    ihracat, istisna = _ihracat_coz(ts.yon, ihracat_kdv0, varsayilan=ts.ihracat_kdv0, mevcut_kod=ts.kdv_istisna_kodu)   # None → mevcut değer korunur
    if ihracat:
        hazir = _ihracat_uygula(hazir)
    ts.ihracat_kdv0, ts.kdv_istisna_kodu = ihracat, istisna
    pb = _pb_dogrula(para_birimi)
    if pb == "TRY":
        kur = None
    banka = _banka_coz(banka_hesabi_id, pb)
    depo = _depo_coz_irsaliye(ts.belge_tur, depo_id)
    sevk = _sevk_bilgisi(ts.belge_tur, ts.yon, cari, sevk_adresi_id, plaka, sofor_adi, sofor_tckn)
    ts.kalemler.filter(silindi=False).update(
        silindi=True, silindi_at=timezone.now(), updated_by=kullanici)
    ts.cari, ts.aday_musteri, ts.tarih = cari, aday, tarih
    ts.gecerlilik_teslim_tarihi = gecerlilik_teslim_tarihi
    ts.para_birimi = pb
    ts.kur = kur
    ts.aciklama = (aciklama or "").strip()
    ts.depo = depo
    ts.banka_hesabi = banka
    ts.irsaliye_no = (irsaliye_no or "").strip()
    for alan, deger in sevk.items():
        setattr(ts, alan, deger)
    for alan, deger in _teklif_secenekleri(yukleme_sekli_id, odeme_kosulu_id, yukleme_tipi_id,
                                           navlun_tutari, teslim_suresi_id).items():
        setattr(ts, alan, deger)
    ts.updated_by = kullanici
    ts.save(update_fields=["cari", "aday_musteri", "tarih", "gecerlilik_teslim_tarihi",
                           "para_birimi", "kur", "aciklama", "depo", "banka_hesabi",
                           "irsaliye_no", "yukleme_sekli", "odeme_kosulu", "yukleme_tipi",
                           "teslim_suresi", "navlun_tutari", "sevk_adresi", "plaka", "sofor_adi", "sofor_tckn",
                           "ihracat_kdv0", "kdv_istisna_kodu", "updated_by", "updated_at"])
    _kalemleri_yaz(ts, hazir, kullanici)
    return ts


@transaction.atomic
def teklif_siparis_onayla(ts: TeklifSiparis, kullanici=None) -> TeklifSiparis:
    """TASLAK → ONAYLI. İptal edilmiş belge onaylanamaz; zaten onaylıysa sessiz (idempotent).

    Onay BAŞKA BİR BELGE AÇMAZ (2026-10-14 kuralı: bir sonraki ticari belge yalnız kullanıcı "… Çevir" düğmesine basınca açılır — ALIŞ'ta
    Teklif→Sipariş ``teklifi_siparise_cevir``, Sipariş→İrsaliye ``siparisi_irsaliyeye_cevir``, İrsaliye→Fatura ``irsaliyeyi_faturaya_cevir``).
    Tek yan etki: ALIŞ İRSALİYESİ onaylanınca gerçek stok girişi yazılır (``_irsaliye_stok_hareketi_yaz`` — belge değil, hareket; bilinçli istisna).

    Satış Teklifi (belge_tur=TEKLIF, yon=SATIS) BU FONKSİYONU KULLANMAZ — Gönderildi/Kabul/
    Red/Süresi Doldu/İptal akışı var (bkz. teklif_gonder/teklif_kabul_et), burada reddedilir;
    aksi halde ONAYLI durumu o belge türünde hiç kullanılmayan, tanımsız bir duruma düşerdi."""
    if ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF and ts.yon == TeklifSiparis.Yon.SATIS:
        raise TeklifSiparisHatasi(
            "Satış Teklifi bu akışı kullanmaz; Gönder/Kabul Edildi/Reddedildi kullanın.")
    if ts.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş belge onaylanamaz.")
    if ts.durum == TeklifSiparis.Durum.ONAYLI:
        return ts
    ts.durum = TeklifSiparis.Durum.ONAYLI
    ts.updated_by = kullanici
    ts.save(update_fields=["durum", "updated_by", "updated_at"])

    if ts.yon == TeklifSiparis.Yon.ALIS and ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE:
        _irsaliye_stok_hareketi_yaz(ts, kullanici)
    elif satis_irsaliyesi_mi(ts):
        _satis_irsaliye_cikis_yaz(ts, kullanici)
        ts.sevk_notu = _satis_sevk_senkronla(ts, kullanici)          # ÜS "Sevk bekliyor" kapanışı / mamul ayırması düşümü (uyarı metni ekranda gösterilir)
    return ts


@transaction.atomic
def teklif_siparis_onayi_geri_al(ts: TeklifSiparis, kullanici=None) -> TeklifSiparis:
    """ONAYLI → TASLAK. Zaten siparişe/irsaliyeye/faturaya dönüştürülmüş belgenin onayı geri
    alınamaz (zincirin bütünlüğü bozulur). İptal edilmişse hata; zaten taslaksa sessiz
    (idempotent). İRSALİYE ise, onaylanınca yazdığı GERÇEK stok girişi de geri alınır
    (bir stok+depoda eldeki miktarı negatife düşürüyorsa geri alma engellenir — aynı
    teklif_siparis_iptal'daki _irsaliye_hareketleri_iptal deseni).

    Satış Teklifi BU FONKSİYONU KULLANMAZ — bkz. teklif_siparis_onayla'daki aynı not."""
    if ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF and ts.yon == TeklifSiparis.Yon.SATIS:
        raise TeklifSiparisHatasi(
            "Satış Teklifi bu akışı kullanmaz; Gönder/Kabul Edildi/Reddedildi kullanın.")
    if ts.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş belge için onay geri alınamaz.")
    if ts.durum == TeklifSiparis.Durum.TASLAK:
        return ts
    hedef = _donusum_hedefi(ts)
    if hedef:
        raise TeklifSiparisHatasi(f"Bu belge {hedef} dönüştürülmüş; onayı geri alınamaz.")
    if ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE:
        _irsaliye_hareketleri_iptal(ts, kullanici)
    ts.durum = TeklifSiparis.Durum.TASLAK
    ts.updated_by = kullanici
    ts.save(update_fields=["durum", "updated_by", "updated_at"])
    if satis_irsaliyesi_mi(ts):
        ts.sevk_notu = _satis_sevk_senkronla(ts, kullanici)
    return ts


# === Satış Teklifi: Gönderildi/Kabul/Red/Süresi Doldu/İptal akışı ==========================
# Bu durumlar YALNIZ belge_tur=TEKLIF, yon=SATIS için kullanılır (bkz. TeklifSiparis.Durum
# docstring'i) — aşağıdaki fonksiyonların hiçbiri diğer 6 belge_tur/yon kombinasyonunda
# çağrılmaz; teklif_siparis_onayla/_geri_al (TASLAK/ONAYLI akışı) onlar için AYNEN kalır.
def _satis_teklif_dogrula(ts: TeklifSiparis):
    if ts.belge_tur != TeklifSiparis.BelgeTur.TEKLIF or ts.yon != TeklifSiparis.Yon.SATIS:
        raise TeklifSiparisHatasi("Bu işlem yalnız Satış Teklifi için geçerlidir.")
    if ts.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş belge üzerinde işlem yapılamaz.")


@transaction.atomic
def teklif_gonder(ts: TeklifSiparis, kullanici=None) -> TeklifSiparis:
    """TASLAK → GONDERILDI. Aday müşteriye bağlıysa (henüz Cari değilse) CRM aşamasını
    TEKLIF rollü aşamaya ilerletir (rol atanmamışsa sessizce atlanır — bkz.
    core.services.aday_donustur._teklif_rollu_asama)."""
    _satis_teklif_dogrula(ts)
    if ts.durum != TeklifSiparis.Durum.TASLAK:
        return ts
    ts.durum = TeklifSiparis.Durum.GONDERILDI
    ts.updated_by = kullanici
    ts.save(update_fields=["durum", "updated_by", "updated_at"])
    if ts.aday_musteri_id:
        aday_donustur.aday_asama_ilerlet(
            ts.aday_musteri, aday_donustur._teklif_rollu_asama(), kullanici=kullanici)
    return ts


@transaction.atomic
def teklif_duzeltmeye_ac(ts: TeklifSiparis, kullanici=None) -> TeklifSiparis:
    """{GONDERILDI, SURESI_DOLDU} → TASLAK ("Düzelt"): gönderilmiş teklifin kalem/fiyat/koşulunu değiştirebilmek için taslağa geri alır; belge no
    AYNI kalır, düzenlenince yeniden "Gönder" gerekir (müşteriye giden PDF değişeceği için bilinçli adım). Kabul/Red/İptal edilmiş teklif ya da
    proformaya dönüşmüş teklif düzeltilemez. CRM aşaması geri alınmaz (yeniden gönderimde aynı aşamaya zaten ilerlemiş olur)."""
    _satis_teklif_dogrula(ts)
    if ts.durum == TeklifSiparis.Durum.TASLAK:
        return ts
    if ts.durum not in (TeklifSiparis.Durum.GONDERILDI, TeklifSiparis.Durum.SURESI_DOLDU):
        raise TeklifSiparisHatasi("Yalnız gönderilmiş (ya da süresi dolmuş) teklif düzeltilebilir.")
    hedef = _donusum_hedefi(ts)
    if hedef:
        raise TeklifSiparisHatasi(f"Bu teklif {hedef} dönüştürülmüş; düzeltilemez.")
    ts.durum = TeklifSiparis.Durum.TASLAK
    ts.updated_by = kullanici
    ts.save(update_fields=["durum", "updated_by", "updated_at"])
    return ts


@transaction.atomic
def teklif_kabul_et(ts: TeklifSiparis, kullanici=None) -> TeklifSiparis:
    """{GONDERILDI, SURESI_DOLDU} → KABUL (geç gelen müşteri cevabı için süresi dolmuş
    teklif de kabul edilebilir — bkz. teklif_suresi_dolanlari_isaretle). Aday müşteriye
    bağlıysa CRM aşamasını SIPARIS rollü aşamaya ilerletir (bkz. teklif_gonder deseni)."""
    _satis_teklif_dogrula(ts)
    if ts.durum == TeklifSiparis.Durum.KABUL:
        return ts
    if ts.durum not in (TeklifSiparis.Durum.GONDERILDI, TeklifSiparis.Durum.SURESI_DOLDU):
        raise TeklifSiparisHatasi("Yalnız gönderilmiş bir teklif kabul edilebilir.")
    ts.durum = TeklifSiparis.Durum.KABUL
    ts.updated_by = kullanici
    ts.save(update_fields=["durum", "updated_by", "updated_at"])
    if ts.aday_musteri_id:
        aday_donustur.aday_asama_ilerlet(
            ts.aday_musteri, aday_donustur._siparis_rollu_asama(), kullanici=kullanici)
    return ts


@transaction.atomic
def teklif_reddet(ts: TeklifSiparis, *, red_nedeni="", kullanici=None) -> TeklifSiparis:
    """{GONDERILDI, SURESI_DOLDU} → RED. red_nedeni isteğe bağlı kısa açıklama."""
    _satis_teklif_dogrula(ts)
    if ts.durum == TeklifSiparis.Durum.RED:
        return ts
    if ts.durum not in (TeklifSiparis.Durum.GONDERILDI, TeklifSiparis.Durum.SURESI_DOLDU):
        raise TeklifSiparisHatasi("Yalnız gönderilmiş bir teklif reddedilebilir.")
    ts.durum = TeklifSiparis.Durum.RED
    ts.red_nedeni = (red_nedeni or "").strip()
    ts.updated_by = kullanici
    ts.save(update_fields=["durum", "red_nedeni", "updated_by", "updated_at"])
    return ts


@transaction.atomic
def teklif_iptal_et(ts: TeklifSiparis, kullanici=None) -> TeklifSiparis:
    """{TASLAK, GONDERILDI, SURESI_DOLDU} → IPTAL. Kabul edilmiş/reddedilmiş/zaten
    dönüştürülmüş teklif iptal edilemez. NOT: bu, teklif_siparis_iptal (soft-delete) ile
    AYNI DEĞİL — Satış Teklifi'nde iptal artık silindi=True yerine durum=IPTAL olarak
    kaydedilir, böylece liste/filtrede görünür ve geri izlenebilir kalır."""
    _satis_teklif_dogrula(ts)
    if ts.durum == TeklifSiparis.Durum.IPTAL:
        return ts
    if ts.durum not in (TeklifSiparis.Durum.TASLAK, TeklifSiparis.Durum.GONDERILDI,
                        TeklifSiparis.Durum.SURESI_DOLDU):
        raise TeklifSiparisHatasi("Bu durumdaki teklif iptal edilemez.")
    hedef = _donusum_hedefi_manuel(ts)
    if hedef:
        raise TeklifSiparisHatasi(f"Bu belge {hedef} dönüştürülmüş; iptal edilemez.")
    ts.durum = TeklifSiparis.Durum.IPTAL
    ts.updated_by = kullanici
    ts.save(update_fields=["durum", "updated_by", "updated_at"])
    return ts


def teklif_suresi_dolanlari_isaretle(bugun=None) -> int:
    """GONDERILDI durumunda ve geçerlilik tarihi geçmiş Satış Tekliflerini SURESI_DOLDU'ya
    çeker — bkz. core.management.commands.teklif_suresi_kontrol (günlük cron). "Yumuşak" bir
    durak: SURESI_DOLDU'dan da Kabul/Red edilebilir (geç gelen müşteri cevabı), bkz.
    teklif_kabul_et/teklif_reddet. Kaç kayıt güncellendiğini döner."""
    bugun = bugun or tr_bugun()
    return TeklifSiparis.objects.filter(
        belge_tur=TeklifSiparis.BelgeTur.TEKLIF, yon=TeklifSiparis.Yon.SATIS, silindi=False,
        durum=TeklifSiparis.Durum.GONDERILDI,
        gecerlilik_teslim_tarihi__lt=bugun).update(durum=TeklifSiparis.Durum.SURESI_DOLDU)


@transaction.atomic
def teklifi_siparise_cevir(teklif: TeklifSiparis, *, tarih, kullanici=None) -> TeklifSiparis:
    """Teklifi siparişe DOĞRUDAN çevirir — yalnız ALIŞ zincirinde kullanılır (Satınalma
    Teklifi onaylanınca otomatik, bkz. teklif_siparis_onayla). SATIŞ yönünde artık bu
    doğrudan yol YOK — zincir Teklif → Proforma → Sipariş (bkz. teklifi_proformaya_cevir /
    proformayi_siparise_cevir); satış için buraya gelinmesi kapsam hatasıdır. Aynı cari/
    yön/para birimi, kalemler (stok/miktar/fiyat/KDV snapshot) kopyalanır. Yalnız aktif +
    ONAYLI TEKLİF + henüz dönüştürülmemiş teklif çevrilebilir (tek seferlik)."""
    if teklif.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş teklif siparişe çevrilemez.")
    if teklif.belge_tur != TeklifSiparis.BelgeTur.TEKLIF:
        raise TeklifSiparisHatasi("Yalnız teklif siparişe çevrilebilir.")
    if teklif.yon != TeklifSiparis.Yon.ALIS:
        raise TeklifSiparisHatasi(
            "Satış teklifi doğrudan siparişe çevrilemez; önce proformaya çevrilmeli.")
    if teklif.durum != TeklifSiparis.Durum.ONAYLI:
        raise TeklifSiparisHatasi("Yalnız onaylı teklif siparişe çevrilebilir.")
    if teklif.donusen_belgeler.filter(silindi=False).exists():
        raise TeklifSiparisHatasi("Bu teklif zaten bir siparişe dönüştürülmüş.")
    kalemler = list(teklif.kalemler.filter(silindi=False))
    if not kalemler:
        raise TeklifSiparisHatasi("Teklifte kalem yok; sipariş oluşturulamaz.")
    siparis = _belge_olustur(belge_tur=TeklifSiparis.BelgeTur.SIPARIS, yon=teklif.yon,
                             cari=teklif.cari, tarih=tarih, gecerlilik_teslim_tarihi=None,
                             para_birimi=teklif.para_birimi, kur=teklif.kur,
                             aciklama=teklif.aciklama,
                             yukleme_sekli=teklif.yukleme_sekli, odeme_kosulu=teklif.odeme_kosulu,
                             yukleme_tipi=teklif.yukleme_tipi, navlun_tutari=teklif.navlun_tutari,
                             kaynak_teklif=teklif, kullanici=kullanici)
    for k in kalemler:
        TeklifSiparisKalem.objects.create(
            teklif_siparis=siparis, stok=k.stok, varyant=k.varyant, miktar=k.miktar, birim_fiyat=k.birim_fiyat,
            iskonto_yuzdesi=k.iskonto_yuzdesi, kdv=k.kdv, tevkifat=k.tevkifat,
            uretim_miktar=k.uretim_miktar, created_by=kullanici, updated_by=kullanici)
    return siparis


@transaction.atomic
def teklifi_proformaya_cevir(teklif: TeklifSiparis, *, tarih, kullanici=None) -> TeklifSiparis:
    """Satış teklifini proformaya çevirir: aynı cari/aday müşteri/para birimi, kalemler
    (stok/miktar/fiyat/iskonto/KDV snapshot) kopyalanır — miktarlar burada teklifteki gibi
    kalır, müşterinin istediği GERÇEK adede Düzenle ekranından güncellenir. Yalnız aktif +
    KABUL edilmiş + SATIŞ yönünde TEKLİF + henüz dönüştürülmemiş teklif çevrilebilir (tek
    seferlik) — "Kabul Edildi" butonundan sonra görünen "Proformaya Çevir" aksiyonu budur.
    Aday müşteride de çalışır — proforma aşaması henüz muhasebe/stok'a dokunmaz (bkz.
    _ADAY_MUSTERI_IZINLI); Cariye dönüşüm zorunluluğu bir sonraki adımda, Siparişe
    çevrilirken devreye girer (bkz. proformayi_siparise_cevir)."""
    if teklif.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş teklif proformaya çevrilemez.")
    if teklif.belge_tur != TeklifSiparis.BelgeTur.TEKLIF or teklif.yon != TeklifSiparis.Yon.SATIS:
        raise TeklifSiparisHatasi("Yalnız satış teklifi proformaya çevrilebilir.")
    if teklif.durum != TeklifSiparis.Durum.KABUL:
        raise TeklifSiparisHatasi("Yalnız kabul edilmiş teklif proformaya çevrilebilir.")
    if teklif.donusen_belgeler.filter(silindi=False).exists():
        raise TeklifSiparisHatasi("Bu teklif zaten bir proformaya dönüştürülmüş.")
    kalemler = list(teklif.kalemler.filter(silindi=False))
    if not kalemler:
        raise TeklifSiparisHatasi("Teklifte kalem yok; proforma oluşturulamaz.")
    proforma = _belge_olustur(belge_tur=TeklifSiparis.BelgeTur.PROFORMA, yon=teklif.yon,
                              cari=teklif.cari, aday_musteri=teklif.aday_musteri, tarih=tarih,
                              gecerlilik_teslim_tarihi=None, para_birimi=teklif.para_birimi,
                              kur=teklif.kur, aciklama=teklif.aciklama,
                              yukleme_sekli=teklif.yukleme_sekli, odeme_kosulu=teklif.odeme_kosulu,
                              yukleme_tipi=teklif.yukleme_tipi, navlun_tutari=teklif.navlun_tutari,
                              ihracat_kdv0=teklif.ihracat_kdv0, kdv_istisna_kodu=teklif.kdv_istisna_kodu,
                              kaynak_teklif=teklif, kullanici=kullanici)
    for k in kalemler:
        TeklifSiparisKalem.objects.create(
            teklif_siparis=proforma, stok=k.stok, varyant=k.varyant, miktar=k.miktar, birim_fiyat=k.birim_fiyat,
            iskonto_yuzdesi=k.iskonto_yuzdesi, kdv=k.kdv, tevkifat=k.tevkifat,
            uretim_miktar=k.uretim_miktar, created_by=kullanici, updated_by=kullanici)
    return proforma


@transaction.atomic
def proformayi_siparise_cevir(proforma: TeklifSiparis, *, tarih, kullanici=None) -> TeklifSiparis:
    """Proformayı siparişe çevirir: kalemler (gerçek miktarlarıyla) kopyalanır. Aday
    müşteriye ait proforma, aday HENÜZ Cariye dönüştürülmediyse ÇEVRİLEMEZ — sipariş artık
    gerçek zincire (fatura/muhasebe) giden bir belge. Aday bu arada Cariye dönüştürülmüşse
    (bkz. core.services.aday_donustur) proformanın KENDİ cari alanı geriye dönük
    güncellenmez — bu yüzden burada aday_musteri.cari'ye her seferinde taze bakılır, dönüşüm
    o anda tamamlanmışsa sipariş o gerçek cariyle açılır. Yalnız aktif + ONAYLI PROFORMA +
    henüz dönüştürülmemiş proforma çevrilebilir (tek seferlik)."""
    if proforma.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş proforma siparişe çevrilemez.")
    if proforma.belge_tur != TeklifSiparis.BelgeTur.PROFORMA:
        raise TeklifSiparisHatasi("Yalnız proforma siparişe çevrilebilir.")
    if proforma.durum != TeklifSiparis.Durum.ONAYLI:
        raise TeklifSiparisHatasi("Yalnız onaylı proforma siparişe çevrilebilir.")
    if proforma.donusen_siparisler.filter(silindi=False).exists():
        raise TeklifSiparisHatasi("Bu proforma zaten bir siparişe dönüştürülmüş.")
    cari = proforma.cari
    if cari is None and proforma.aday_musteri_id:
        # proforma.aday_musteri Django'nun ilişki önbelleğinde oluşturulduğu andaki (henüz
        # dönüştürülmemiş) haliyle takılı kalabilir — taze bir sorguyla okunur.
        cari = (AdayMusteri.objects.filter(pk=proforma.aday_musteri_id)
                .select_related("cari").first().cari)
    if cari is None:
        raise TeklifSiparisHatasi(
            "Bu proforma bir aday müşteriye ait; siparişe çevirmeden önce aday müşteriyi "
            "cariye dönüştürün.")
    kalemler = list(proforma.kalemler.filter(silindi=False))
    if not kalemler:
        raise TeklifSiparisHatasi("Proformada kalem yok; sipariş oluşturulamaz.")
    siparis = _belge_olustur(belge_tur=TeklifSiparis.BelgeTur.SIPARIS, yon=proforma.yon,
                             cari=cari, tarih=tarih, gecerlilik_teslim_tarihi=None,
                             para_birimi=proforma.para_birimi, kur=proforma.kur,
                             aciklama=proforma.aciklama,
                             yukleme_sekli=proforma.yukleme_sekli,
                             odeme_kosulu=proforma.odeme_kosulu,
                             yukleme_tipi=proforma.yukleme_tipi,
                             navlun_tutari=proforma.navlun_tutari,
                             ihracat_kdv0=proforma.ihracat_kdv0, kdv_istisna_kodu=proforma.kdv_istisna_kodu,
                             kaynak_proforma=proforma, kullanici=kullanici)
    for k in kalemler:
        TeklifSiparisKalem.objects.create(
            teklif_siparis=siparis, stok=k.stok, varyant=k.varyant, miktar=k.miktar, birim_fiyat=k.birim_fiyat,
            iskonto_yuzdesi=k.iskonto_yuzdesi, kdv=k.kdv, tevkifat=k.tevkifat,
            uretim_miktar=k.uretim_miktar, created_by=kullanici, updated_by=kullanici)
    return siparis


@transaction.atomic
def siparisi_irsaliyeye_cevir(siparis: TeklifSiparis, *, tarih, depo_id,
                              kullanici=None, sevk_adresi_id=None, plaka="", sofor_adi="", sofor_tckn="", irsaliye_no="") -> TeklifSiparis:
    """Siparişi irsaliyeye çevirir: aynı cari/yön/para birimi, kalemler (stok/miktar/fiyat/
    KDV/tevkifat snapshot) kopyalanır. Yalnız aktif + ONAYLI SİPARİŞ çevrilebilir. KISMİ TESLİM/SEVK (alış 2026-10-20, satış aynı gün; bkz. core.services.siparis_teslim): sipariş
    birden çok irsaliyeye çevrilebilir; irsaliyeye yalnız KALAN miktarlar kopyalanır (kalan 0 olan kalem alınmaz) ve henüz onaylanmamış (taslak) bir irsaliyesi varken yenisi
    açılamaz. SATIŞ siparişinde irsaliye = SATIŞ İRSALİYESİ (sevk bilgileri opsiyonel; üretim miktarı kopyalanmaz). Gerçek stok hareketi burada DEĞİL — irsaliyenin
    KENDİSİ onaylanınca yazılır (bkz. _irsaliye_stok_hareketi_yaz)."""
    if siparis.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş sipariş irsaliyeye çevrilemez.")
    if siparis.belge_tur != TeklifSiparis.BelgeTur.SIPARIS:
        raise TeklifSiparisHatasi("Yalnız sipariş irsaliyeye çevrilebilir.")
    if siparis.durum != TeklifSiparis.Durum.ONAYLI:
        raise TeklifSiparisHatasi("Yalnız onaylı sipariş irsaliyeye çevrilebilir.")
    kalemler = list(siparis.kalemler.filter(silindi=False).select_related("stok"))
    if not kalemler:
        raise TeklifSiparisHatasi("Siparişte kalem yok; irsaliye oluşturulamaz.")
    satis = siparis.yon == TeklifSiparis.Yon.SATIS
    from core.services import siparis_teslim
    taslak = siparis_teslim.taslak_irsaliye(siparis)
    if taslak is not None:
        raise TeklifSiparisHatasi(f"Bu siparişin onaylanmamış bir irsaliye taslağı var ({taslak.belge_no}); önce onaylayın ya da silin.")
    durum_bilgisi = siparis_teslim.durumlar([siparis.pk], kalemler=kalemler)[siparis.pk]
    kalanlar = durum_bilgisi["kalan_by_kalem"]
    kalemler = [k for k in kalemler if kalanlar.get(k.pk, Decimal("0")) > 0]
    if not kalemler:
        if durum_bilgisi["kapatma_var"]:
            raise TeklifSiparisHatasi("Siparişin kalanı kapatılmış (gelmeyecek); irsaliyeye çevrilecek miktar yok. Gerekirse önce kapatmayı geri alın.")
        raise TeklifSiparisHatasi("Siparişin tüm kalemleri sevk edilmiş (kalan yok); irsaliyeye çevrilecek miktar kalmadı." if satis
                                  else "Siparişin tüm kalemleri teslim alınmış (kalan yok); irsaliyeye çevrilecek miktar kalmadı.")
    depo = Depo.objects.filter(pk=depo_id, silindi=False).first()
    if depo is None:
        raise TeklifSiparisHatasi("Depo bulunamadı.")
    irsaliye = _belge_olustur(belge_tur=TeklifSiparis.BelgeTur.IRSALIYE, yon=siparis.yon,
                              cari=siparis.cari, tarih=tarih, gecerlilik_teslim_tarihi=None,
                              para_birimi=siparis.para_birimi, kur=siparis.kur,
                              aciklama=siparis.aciklama,
                              yukleme_sekli=siparis.yukleme_sekli, odeme_kosulu=siparis.odeme_kosulu,
                              yukleme_tipi=siparis.yukleme_tipi, navlun_tutari=siparis.navlun_tutari,
                              ihracat_kdv0=siparis.ihracat_kdv0, kdv_istisna_kodu=siparis.kdv_istisna_kodu,
                              kaynak_siparis=siparis, depo=depo, kullanici=kullanici, irsaliye_no=irsaliye_no,
                              **_sevk_bilgisi(TeklifSiparis.BelgeTur.IRSALIYE, siparis.yon, siparis.cari, sevk_adresi_id, plaka, sofor_adi, sofor_tckn))
    from core.sayi import yuvarla
    for k in kalemler:
        miktar = kalanlar[k.pk]
        uretim = None if satis else k.uretim_miktar                    # satış irsaliyesi stoğu fatura birimi/çeviriciyle düşer; sipariş üretim miktarı taşınmaz
        if uretim is not None and miktar != k.miktar:                       # kısmi: onaylanmış üretim miktarı kalan oranında
            uretim = yuvarla(uretim * miktar / k.miktar, 3)
            uretim = uretim if uretim > 0 else None
        TeklifSiparisKalem.objects.create(
            teklif_siparis=irsaliye, stok=k.stok, varyant=k.varyant, miktar=miktar, birim_fiyat=k.birim_fiyat,
            iskonto_yuzdesi=k.iskonto_yuzdesi, kdv=k.kdv, tevkifat=k.tevkifat,
            uretim_miktar=uretim, created_by=kullanici, updated_by=kullanici)
    return irsaliye


def _kur_coz(pb, tarih, cari=None):
    """İrsaliye para biriminin tarihindeki TCMB kuru — carinin kur_tipi tercihine göre
    (bkz. Kur.deger); cari verilmezse MB Alış. TRY -> 1. (fatura.py'deki _kur_coz ile aynı
    desen — proje genelinde her modül kendi hata sınıfıyla kendi kopyasını tutuyor.)"""
    if pb == "TRY":
        return Decimal("1")
    k = Kur.objects.filter(tarih=tarih, silindi=False).first()
    kur_tipi = cari.kur_tipi if cari else Cari.KurTipi.MB_ALIS
    deger = k.deger(pb, kur_tipi) if k else None
    if not deger:
        raise TeklifSiparisHatasi(
            f"{tarih:%d.%m.%Y} için {pb} kuru yok; Kurlar ekranından bu tarihi çekmeden "
            f"döviz irsaliyesi onaylanamaz.")
    return deger


def _irsaliye_stok_hareketi_yaz(irsaliye: TeklifSiparis, kullanici):
    """İrsaliye onaylanınca: kalemleri için GERÇEK giriş stok hareketi (mal depoya girmiş
    sayılır — fatura beklenmez, bkz. CLAUDE.md'nin bu zincire özel bilinçli istisnası).
    Miktar üretim birimine çevrilir (fatura._hareketleri_yaz ile aynı desen) — kalemde
    kullanıcının onayladığı/düzelttiği ``uretim_miktar`` VARSA (gerçek dünya tolerans farkı,
    örn. profil ağırlığı teorikten sapabilir) miktar/cevirici YERİNE o kullanılır. ALIŞ
    yönünde ayrıca bir FIFO maliyet katmanı açılır: birim maliyet = TOPLAM maliyet (fatura
    biriminden, KG üzerinden — gerçek fatura tutarı bu şekilde her zaman korunur) ÷ gerçek
    üretim miktarı — bu, override YOKSA eski formülle (net_birim_fiyat × kur × cevirici)
    matematiksel olarak birebir aynı sonucu verir. Belgede kullanıcının elle girdiği/
    değiştirdiği ``irsaliye.kur`` VARSA bu kur, carinin kur_tipi'ne göre otomatik hesaplama
    YERİNE doğrudan kullanılır."""
    from core.sayi import yuvarla
    for k in irsaliye.kalemler.filter(silindi=False).select_related("stok__kategori"):
        if k.stok.kategori.hizmet_kategorisi:            # hizmet kartı: stok girişi YOK
            continue
        from core.services import birim_cevrim                       # son kapı (siparişten/eski kayıtlardan gelen kalem de aynı korumadan geçer)
        hata = birim_cevrim.irsaliye_kalem_hatasi(k.stok, k.miktar, k.uretim_miktar)
        if hata:
            raise TeklifSiparisHatasi(hata)
        cevirici = k.stok.cevirici or Decimal("1")
        uretim_miktar = (k.uretim_miktar if k.uretim_miktar is not None
                        else yuvarla(k.miktar / cevirici, 3))
        if uretim_miktar <= 0:
            raise TeklifSiparisHatasi(
                f"{k.stok.kod}: çevirici ({cevirici}) ile dönüştürülen miktar sıfır oluyor; "
                f"miktarı veya çeviriciyi düzeltin.")
        try:
            hareket_ekle(
                stok_id=k.stok_id, depo_id=irsaliye.depo_id, tarih=irsaliye.tarih,
                tur=StokHareket.Tur.GIRIS, miktar=uretim_miktar, varyant=k.varyant_id,
                aciklama=f"{irsaliye.belge_no} irsaliyesi — {irsaliye.cari.unvan}",
                kaynak=StokHareket.Kaynak.IRSALIYE, teklif_siparis_kalem=k, kullanici=kullanici)
        except HareketHatasi as e:
            raise TeklifSiparisHatasi(str(e))


@transaction.atomic
def irsaliyeyi_faturaya_cevir(irsaliye: TeklifSiparis, kullanici=None) -> TeklifSiparis:
    """Onaylı alış irsaliyesinden TASLAK Alış Faturası açar — kullanıcı "Faturaya Çevir" düğmesine basınca (onay otomatik açmaz); tip BİLİNMEZ
    (kullanıcı fatura ekranında tip seçip onaylar). KDV/tevkifat stoktan taze çekilir (siparis_faturaya_
    cevir'in bugün yaptığı gibi — yalnız stok_id/miktar/birim_fiyat geçirilir)."""
    from core.services import fatura as fatura_servis

    if irsaliye.silindi:
        raise TeklifSiparisHatasi("İptal edilmiş irsaliye faturaya çevrilemez.")
    if irsaliye.belge_tur != TeklifSiparis.BelgeTur.IRSALIYE:
        raise TeklifSiparisHatasi("Yalnız irsaliye faturaya çevrilebilir.")
    if irsaliye.durum != TeklifSiparis.Durum.ONAYLI:
        raise TeklifSiparisHatasi("Yalnız onaylı irsaliye faturaya çevrilebilir.")
    if irsaliye.fatura_id:
        raise TeklifSiparisHatasi("Bu irsaliye zaten bir faturaya dönüştürülmüş.")
    if irsaliye.yon == TeklifSiparis.Yon.SATIS:                                    # satış irsaliyesi: satır-kalem bağı + irsaliyeli fatura kuralları ortak yolda
        return irsaliyeleri_faturaya_cevir([irsaliye], kullanici=kullanici)[1][0]
    kalemler = list(irsaliye.kalemler.filter(silindi=False))
    if not kalemler:
        raise TeklifSiparisHatasi("İrsaliyede kalem yok; fatura oluşturulamaz.")
    # NET (iskontolu) birim fiyat, TAM hassasiyetle (6 hane): fatura satırında ayrı iskonto alanı yok;
    # liste fiyatı taşınırsa iskonto kaybolur, 4 haneye yuvarlanırsa toplam kayar.
    satirlar = [{"stok_id": k.stok_id, "miktar": k.miktar, "birim_fiyat": k.net_birim_fiyat_tam, "varyant": k.varyant_id,
                "stok_miktar": k.uretim_miktar}
                for k in kalemler]
    fatura = fatura_servis.fatura_taslak_olustur(
        cari_id=irsaliye.cari_id, tarih=irsaliye.tarih, satirlar=satirlar,
        tip_id=None, yon=irsaliye.yon, para_birimi=irsaliye.para_birimi,
        depo_id=irsaliye.depo_id, kullanici=kullanici)
    irsaliye.fatura = fatura
    irsaliye.updated_by = kullanici
    irsaliye.save(update_fields=["fatura", "updated_by", "updated_at"])
    return irsaliye


@transaction.atomic
def irsaliyeleri_faturaya_cevir(irsaliyeler, kullanici=None):
    """Aynı cariye ait, onaylı ve henüz faturalanmamış BİRDEN ÇOK irsaliyeden (alış YA DA satış) TEK taslak fatura açar (tip bilinmez; kullanıcı fatura ekranında tip seçip
    onaylar). Tek irsaliye seçilmişse eski akış (``irsaliyeyi_faturaya_cevir``) AYNEN çalışır. Her irsaliye kalemi bir fatura satırı olur ve satır kalemine BAĞLANIR
    (``FaturaSatir.irsaliye_kalem``: stok/varyant kilitli, miktar/fiyat düzenlenebilir; maliyet o kaleme göre dağıtılır); her irsaliye faturaya bağlanır (``irsaliye.fatura``).
    Farklı cari / farklı para birimi / faturalanmış / onaysız / iptal edilmiş irsaliye açık hatayla reddedilir. (fatura, irsaliyeler) döner."""
    from core.models import FaturaSatir
    from core.services import fatura as fatura_servis

    irsaliyeler = list(irsaliyeler)
    if not irsaliyeler:
        raise TeklifSiparisHatasi("Faturaya çevrilecek irsaliye seçilmedi.")
    if len({i.pk for i in irsaliyeler}) != len(irsaliyeler):
        raise TeklifSiparisHatasi("Aynı irsaliye birden çok kez seçilmiş.")
    if len(irsaliyeler) == 1 and irsaliyeler[0].yon == TeklifSiparis.Yon.ALIS:
        i = irsaliyeyi_faturaya_cevir(irsaliyeler[0], kullanici=kullanici)
        return i.fatura, [i]
    # taze satırlar + kilit (aynı irsaliye iki isteğe aynı anda faturalanmasın)
    kilitli = {t.pk: t for t in TeklifSiparis.objects.select_for_update(of=("self",)).select_related("cari").filter(pk__in=[i.pk for i in irsaliyeler])}
    irsaliyeler = [kilitli[i.pk] for i in irsaliyeler if i.pk in kilitli]
    for i in irsaliyeler:
        ad = i.belge_no or f"#{i.pk}"
        if i.silindi:
            raise TeklifSiparisHatasi(f"{ad}: iptal edilmiş irsaliye faturaya çevrilemez.")
        if i.belge_tur != TeklifSiparis.BelgeTur.IRSALIYE:
            raise TeklifSiparisHatasi(f"{ad}: yalnız irsaliye faturaya çevrilebilir.")
        if i.yon != irsaliyeler[0].yon:
            raise TeklifSiparisHatasi("Alış ve satış irsaliyeleri aynı faturaya çevrilemez.")
        if i.durum != TeklifSiparis.Durum.ONAYLI:
            raise TeklifSiparisHatasi(f"{ad}: yalnız onaylı irsaliye faturaya çevrilebilir (bu irsaliye onaylı değil).")
        if i.fatura_id:
            raise TeklifSiparisHatasi(f"{ad}: bu irsaliye zaten bir faturaya dönüştürülmüş.")
    cariler = {i.cari_id for i in irsaliyeler}
    if len(cariler) != 1:
        unvanlar = ", ".join(sorted({i.cari.unvan for i in irsaliyeler if i.cari_id}))
        raise TeklifSiparisHatasi(f"Seçilen irsaliyeler farklı carilere ait ({unvanlar}); tek faturaya yalnız aynı carinin irsaliyeleri çevrilebilir.")
    pbler = {i.para_birimi for i in irsaliyeler}
    if len(pbler) != 1:
        raise TeklifSiparisHatasi(f"Seçilen irsaliyelerin para birimi farklı ({', '.join(sorted(pbler))}); tek faturaya yalnız aynı para birimindeki irsaliyeler çevrilebilir.")
    irsaliyeler.sort(key=lambda t: (t.tarih, t.pk))
    ihracat_kdv_id = None
    if any(i.ihracat_kdv0 for i in irsaliyeler):
        sifir = sifir_kdv()
        if sifir is None:
            raise TeklifSiparisHatasi("%0 KDV oranı tanımlı değil; ihracat irsaliyesi faturaya çevrilemez.")
        ihracat_kdv_id = sifir.pk
    satirlar, kaynaklar = [], []
    for i in irsaliyeler:
        kalemler = list(i.kalemler.filter(silindi=False).order_by("id"))
        if not kalemler:
            raise TeklifSiparisHatasi(f"{i.belge_no or '#' + str(i.pk)}: irsaliyede kalem yok; fatura oluşturulamaz.")
        for k in kalemler:
            # NET (iskontolu) birim fiyat, TAM hassasiyetle (bkz. irsaliyeyi_faturaya_cevir)
            # ALIŞ: irsaliye satırının KG'si (miktar) + AD'si (uretim_miktar) faturaya devralınır; stok hareketini irsaliye yazmıştır, maliyet AD başına = satır tutarı ÷ AD
            # (stok_ortalama.irsaliye_girislerini_fiyatla). Satış irsaliyesinde uretim_miktar taşınmaz.
            satirlar.append({"stok_id": k.stok_id, "miktar": k.miktar, "birim_fiyat": k.net_birim_fiyat_tam, "varyant": k.varyant_id,
                             "stok_miktar": k.uretim_miktar if i.yon == TeklifSiparis.Yon.ALIS else None,
                             "kdv_id": ihracat_kdv_id if i.ihracat_kdv0 else None})        # ihracat irsaliyesi: satır KDV'si %0 (fatura tipi İhracat seçilince zaten %0'a zorlanır)
            kaynaklar.append(k)
    yon = irsaliyeler[0].yon
    son_irsaliye = max(i.tarih for i in irsaliyeler)
    ihracat_tipi = fatura_servis.ihracat_fatura_tipi() if (yon == TeklifSiparis.Yon.SATIS and all(i.ihracat_kdv0 for i in irsaliyeler)) else None   # ihracat irsaliyesi: tip "SATIŞ FATURASI-İHRACAT" ön-seçili (değiştirilebilir)
    fatura = fatura_servis.fatura_taslak_olustur(
        cari_id=irsaliyeler[0].cari_id, tarih=(son_irsaliye if yon == TeklifSiparis.Yon.ALIS else max(son_irsaliye, tr_bugun())), satirlar=satirlar,   # satış faturası genelde irsaliyeden sonra kesilir: taslak bugünle açılır (formdan değişir)
        tip_id=(ihracat_tipi.pk if ihracat_tipi else None), yon=yon, para_birimi=irsaliyeler[0].para_birimi,
        depo_id=irsaliyeler[0].depo_id, kullanici=kullanici)
    if all(i.ihracat_kdv0 for i in irsaliyeler):                   # tüm irsaliyeler ihracat → faturada istisna kodu (bilgi; fiş/mizan mantığı değişmez)
        fatura.kdv_istisna_kodu = irsaliyeler[0].kdv_istisna_kodu or IHRACAT_ISTISNA_KODU
        fatura.save(update_fields=["kdv_istisna_kodu"])
    for i in irsaliyeler:
        i.fatura = fatura
        i.updated_by = kullanici
        i.save(update_fields=["fatura", "updated_by", "updated_at"])
    for satir, kalem in zip(fatura.satirlar.filter(silindi=False).order_by("id"), kaynaklar):      # satır sırası = kalem sırası
        FaturaSatir.objects.filter(pk=satir.pk).update(irsaliye_kalem_id=kalem.pk)
    return fatura, irsaliyeler


def _satis_irsaliye_cikis_yaz(irsaliye: TeklifSiparis, kullanici):
    """SATIŞ İRSALİYESİ onaylanınca: kalemler için GERÇEK stok ÇIKIŞI (irsaliye tarihi, irsaliye deposu, kalem varyantı) + satış maliyeti fişi (620/621/623 borç, stok alacak —
    ``stok_fis.irsaliye_satis_senkronla``). Miktar fatura biriminden üretim birimine çevirici ile çevrilir (fatura ``_uretim_miktari`` ile aynı). Hizmet kartı: hareket yok.
    Tarih bazlı yetersiz stok kontrolü ``hareket_ekle``'de çalışır. Çıkış maliyeti o günkü ağırlıklı ortalamadır; irsaliyeli faturada stok/maliyet TEKRAR yazılmaz."""
    from core.sayi import yuvarla
    from core.services import stok_fis
    from core.services.stok_ortalama import MaliyetHatasi
    for k in irsaliye.kalemler.filter(silindi=False).select_related("stok__kategori"):
        if k.stok.kategori.hizmet_kategorisi:
            continue
        cevirici = k.stok.cevirici or Decimal("1")
        miktar = yuvarla(k.miktar / cevirici, 3)
        if miktar <= 0:
            raise TeklifSiparisHatasi(f"{k.stok.kod}: çevirici ({cevirici}) ile dönüştürülen miktar sıfır oluyor; miktarı veya çeviriciyi düzeltin.")
        try:
            hareket_ekle(
                stok_id=k.stok_id, depo_id=irsaliye.depo_id, tarih=irsaliye.tarih, tur=StokHareket.Tur.CIKIS, miktar=miktar, varyant=k.varyant_id,
                aciklama=f"{irsaliye.belge_no} satış irsaliyesi — {irsaliye.cari.unvan}",
                kaynak=StokHareket.Kaynak.IRSALIYE, teklif_siparis_kalem=k, kullanici=kullanici)
        except HareketHatasi as e:
            raise TeklifSiparisHatasi(str(e))
    try:
        stok_fis.irsaliye_satis_senkronla(irsaliye, kullanici=kullanici)
    except MaliyetHatasi as e:
        raise TeklifSiparisHatasi(str(e))


def _satis_sevk_senkronla(irsaliye: TeklifSiparis, kullanici) -> str:
    """Satış irsaliyesi onaylandı / geri alındı / iptal edildi / silindi: kaynak satış siparişinin ÜS sevk durumunu (mamul ayırması + KAPALI/yeniden AÇIK) yeniden uzlaştırır.
    Uyarı metni ('' = yok) döner. Siparişsiz (elle) irsaliye ÜS'ye dokunmaz."""
    if irsaliye.kaynak_siparis_id is None:
        return ""
    from core.services import uretim as uretim_servis
    return uretim_servis.sevk_senkronla(irsaliye.kaynak_siparis, kullanici=kullanici, tarih=irsaliye.tarih)


def _irsaliye_hareketleri_iptal(irsaliye: TeklifSiparis, kullanici):
    """İrsaliye iptal edilince onun onaylanınca yazdığı GERÇEK stok girişini de geri alır
    (hareket_sil'in kendi negatif-eldeki koruması aynen geçerli — bir stok+depoda eldeki
    miktarı negatife düşürüyorsa TeklifSiparisHatasi ile iptal engellenir)."""
    hareketler = list(StokHareket.objects.filter(
        teklif_siparis_kalem__teklif_siparis=irsaliye, silindi=False))
    for h in hareketler:
        try:
            hareket_sil(h, kullanici=kullanici)
        except HareketHatasi as e:
            raise TeklifSiparisHatasi(str(e))


@transaction.atomic
def teklif_siparis_iptal(ts: TeklifSiparis, kullanici=None) -> TeklifSiparis:
    """Belgeyi soft-delete eder (kalemler kalır; geçmiş görüntüleme için). SATIŞ'taki manuel
    dönüşüm zincirinde (Teklif->Proforma->Sipariş) bir sonraki aşamaya dönüştürülmüş belge
    iptal edilemez (bkz. _donusum_hedefi_manuel — zincirin bütünlüğü bozulur; ALIŞ'taki
    otomatik zincir kasıtlı olarak kapsam dışı). İRSALİYE ise, onaylanınca yazdığı GERÇEK
    stok girişi de geri alınır (bir stok+depoda eldeki miktarı negatife düşürüyorsa iptal
    engellenir — bkz. _irsaliye_hareketleri_iptal).

    Satış Teklifi BU FONKSİYONU KULLANMAZ — iptali durum=IPTAL ile kaydeder (soft-delete
    DEĞİL), böylece liste/filtrede görünür kalır; bkz. teklif_iptal_et."""
    from django.utils import timezone
    if ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF and ts.yon == TeklifSiparis.Yon.SATIS:
        raise TeklifSiparisHatasi("Satış Teklifi bu akışı kullanmaz; İptal Et kullanın.")
    if ts.silindi:
        return ts
    hedef = _donusum_hedefi_manuel(ts)
    if hedef:
        raise TeklifSiparisHatasi(f"Bu belge {hedef} dönüştürülmüş; iptal edilemez.")
    if satis_irsaliyesi_mi(ts) and ts.fatura_id and not ts.fatura.silindi:
        raise TeklifSiparisHatasi("Bu irsaliye bir faturaya bağlı; önce faturayı silin.")
    if ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE:
        _irsaliye_hareketleri_iptal(ts, kullanici)
    ts.silindi = True
    ts.silindi_at = timezone.now()
    ts.updated_by = kullanici
    ts.save(update_fields=["silindi", "silindi_at", "updated_by", "updated_at"])
    if satis_irsaliyesi_mi(ts):
        ts.sevk_notu = _satis_sevk_senkronla(ts, kullanici)
    return ts


@transaction.atomic
def irsaliye_miktar_duzelt(irsaliye: TeklifSiparis, duzeltmeler, *, kullanici=None, aciklama="") -> list:
    """ONAYLI ALIŞ irsaliyesinde kalem miktarlarını YERİNDE düzeltir — FATURAYA BAĞLI olsa da (ekrandan düzenleme "faturaya dönüştürülmüş" diye kapalıdır; kalem silinip yeniden
    yazılsaydı fatura satırlarının ``irsaliye_kalem`` bağı kopardı). Kalem satırı (pk) ve fatura satırı bağı KORUNUR; fatura satırları/fişi/muhasebe DEĞİŞMEZ ("fatura miktarı irsaliyeden
    farklı" uyarısı normaldir). ``duzeltmeler`` = [(kalem pk, yeni miktar)]. Giriş hareketi miktarı çeviriciyle güncellenir; faturalıysa maliyet GENEL kuralla yeniden verilir (stok_ortalama.irsaliye_girislerini_fiyatla: fatura
    satırı tutarı irsaliyedeki TÜM miktara yayılır; faturasız fazla teslim bedelsizdir), kart yeniden hesaplanır (sonraki çıkışların/üretim fişlerinin maliyeti kendiliğinden güncellenir). Düzeltme
    herhangi bir (stok, varyant) zincirini NEGATİFE düşürürse hiçbir şey yazılmaz. Döner: [{kalem, eski, yeni, hareket, ...}]."""
    from core.sayi import yuvarla
    from core.services import stok_ortalama
    irsaliye = TeklifSiparis.objects.select_for_update(of=("self",)).select_related("fatura", "cari").get(pk=irsaliye.pk)
    if irsaliye.silindi or irsaliye.belge_tur != TeklifSiparis.BelgeTur.IRSALIYE or irsaliye.yon != TeklifSiparis.Yon.ALIS:
        raise TeklifSiparisHatasi("Yalnız aktif ALIŞ irsaliyesinin miktarı düzeltilebilir.")
    if irsaliye.durum != TeklifSiparis.Durum.ONAYLI:
        raise TeklifSiparisHatasi("Taslak irsaliye ekrandan düzenlenir; bu işlem onaylı irsaliye içindir.")
    if not duzeltmeler:
        raise TeklifSiparisHatasi("Düzeltilecek kalem verilmedi.")
    sonuc, stoklar, gorulen = [], {}, set()
    for kalem_id, yeni in duzeltmeler:
        if kalem_id in gorulen:
            raise TeklifSiparisHatasi("Aynı kalem birden çok kez verilmiş.")
        gorulen.add(kalem_id)
        k = irsaliye.kalemler.select_for_update().select_related("stok").filter(pk=kalem_id, silindi=False).first()
        if k is None:
            raise TeklifSiparisHatasi(f"Kalem #{kalem_id} bu irsaliyede yok.")
        yeni = _sayi(yeni, "Yeni miktar", pozitif=True)
        hs = list(StokHareket.objects.filter(teklif_siparis_kalem=k, silindi=False, tur=StokHareket.Tur.GIRIS))
        if len(hs) != 1:
            raise TeklifSiparisHatasi(f"{k.stok.kod}: kalemin tek bir giriş hareketi olmalı ({len(hs)} bulundu).")
        h = hs[0]
        eski, eski_hareket = k.miktar, h.miktar
        if k.uretim_miktar is not None:                                  # onayda girilen üretim miktarı hareketi belirlemişti: yalnız tutarlıysa oranla ölçeklenir
            if k.uretim_miktar != h.miktar:
                raise TeklifSiparisHatasi(f"{k.stok.kod}: kalemdeki üretim miktarı ({k.uretim_miktar.normalize():f}) giriş hareketiyle ({h.miktar.normalize():f}) tutarsız; bu işlemle düzeltilemez.")
            yeni_hareket = yuvarla(k.uretim_miktar * yeni / eski, 3)
            k.uretim_miktar = yeni_hareket
        else:
            yeni_hareket = yuvarla(yeni / (k.stok.cevirici or Decimal("1")), 3)
        if yeni_hareket <= 0:
            raise TeklifSiparisHatasi(f"{k.stok.kod}: çevirici ile dönüştürülen miktar sıfır oluyor.")
        k.miktar, k.updated_by = yeni, kullanici
        k.save(update_fields=["miktar", "uretim_miktar", "updated_by", "updated_at"])
        h.miktar, h.updated_by = yeni_hareket, kullanici
        h.save(update_fields=["miktar", "updated_by", "updated_at"])
        stoklar[k.stok_id] = k.stok
        sonuc.append({"kalem": k, "hareket": h, "eski": eski, "yeni": yeni, "eski_hareket": eski_hareket, "yeni_hareket": yeni_hareket})
    if irsaliye.fatura_id and not irsaliye.fatura.silindi:
        stok_ortalama.irsaliye_girislerini_fiyatla(irsaliye.fatura)                  # GENEL kural (8bbfc11): maliyet = fatura satırı tutarı, irsaliyedeki tüm miktara yayılır (faturasız fazla teslim bedelsiz)
    for stok in stoklar.values():
        try:
            stok_ortalama.yeniden_hesapla(stok)
        except stok_ortalama.MaliyetHatasi as e:
            raise TeklifSiparisHatasi(str(e))
        negatif = StokHareket.objects.filter(stok=stok, silindi=False, sonrasi_miktar__lt=0).order_by("tarih", "id").first()
        if negatif is not None:
            raise TeklifSiparisHatasi(f"{stok.kod}: düzeltme stoğu negatife düşürüyor ({negatif.tarih:%d.%m.%Y} hareketinden sonra {negatif.sonrasi_miktar.normalize():f}); hiçbir şey yazılmadı.")
    if aciklama:
        irsaliye.aciklama = f"{irsaliye.aciklama} | " if irsaliye.aciklama else ""
        irsaliye.aciklama = (irsaliye.aciklama + aciklama.strip())[:500]
        irsaliye.updated_by = kullanici
        irsaliye.save(update_fields=["aciklama", "updated_by", "updated_at"])
    return sonuc


@transaction.atomic
def irsaliye_sil(irsaliye: TeklifSiparis, kullanici=None) -> None:
    """İrsaliyeyi KALICI olarak siler — yazdığı gerçek stok girişi (+ varsa FIFO maliyet
    katmanı) dahil hiçbir iz kalmaz (CLAUDE.md'nin bu ekrana özel BİLİNÇLİ istisnası —
    kullanıcı isteği, bkz. proje belleği). Zaten bir Faturaya dönüşmüşse (hâlâ mevcutsa)
    reddedilir — önce o Fatura silinmeli (bkz. fatura.fatura_sil). Getirdiği stok başka bir
    hareketle (satış/üretim) zaten tüketilmişse de reddedilir (hareket_sil güvenlik
    kontrolü)."""
    if irsaliye.belge_tur != TeklifSiparis.BelgeTur.IRSALIYE:
        raise TeklifSiparisHatasi("Yalnız İrsaliye kalıcı olarak silinebilir.")
    if irsaliye.fatura_id and not irsaliye.fatura.silindi:
        raise TeklifSiparisHatasi(
            "Bu irsaliye bir faturaya dönüştürülmüş; önce o faturayı silin.")
    from core.services import silme_kaydi
    denetim = silme_kaydi.irsaliye_verisi(irsaliye)       # silmeden ÖNCE topla; kayıt sonda aynı transaction'da yazılır
    siparis_sevk = irsaliye.kaynak_siparis if satis_irsaliyesi_mi(irsaliye) else None
    hareketler = list(StokHareket.objects.filter(
        teklif_siparis_kalem__teklif_siparis=irsaliye, silindi=False))
    maliyet_fis_idler = {h.fis_id for h in hareketler if h.fis_id}                 # satış irsaliyesi maliyet fişi (alışta boş)
    for h in hareketler:
        try:
            hareket_sil(h, kullanici=kullanici)
        except HareketHatasi as e:
            raise TeklifSiparisHatasi(str(e))
    katman_ids = list(StokMaliyetKatmani.objects.filter(
        stok_hareket__in=hareketler).values_list("id", flat=True))
    StokMaliyetTuketimi.objects.filter(katman_id__in=katman_ids).delete()
    StokMaliyetKatmani.objects.filter(id__in=katman_ids).delete()
    StokHareket.objects.filter(id__in=[h.pk for h in hareketler]).delete()
    if maliyet_fis_idler:                                                          # satış maliyet fişi KALICI silinir; numarası bir daha verilmez
        from core.services.yevmiye import fis_no_sayacini_koru
        for yil in set(YevmiyeFisi.objects.filter(pk__in=maliyet_fis_idler).values_list("yil", flat=True)):
            fis_no_sayacini_koru(yil)
        YevmiyeFisi.objects.filter(pk__in=maliyet_fis_idler, kaynak=YevmiyeFisi.Kaynak.STOK_SATIS).delete()
    irsaliye.kalemler.all().delete()
    irsaliye.delete()
    silme_kaydi.irsaliye_yaz(denetim, kullanici)
    if siparis_sevk is not None:
        from core.services import uretim as uretim_servis
        irsaliye.sevk_notu = uretim_servis.sevk_senkronla(siparis_sevk, kullanici=kullanici, tarih=irsaliye.tarih)
