"""Fatura (FATURALAR) servis katmanı — Alış/Satış faturasından OTOMATİK yevmiye.

Fatura kaydedildiğinde dengeli bir yevmiye fişi üretilir (mevcut fis_olustur ile)
ve faturaya bağlanır. Muhasebe haritası:
  - Mal/gelir hesabı  = stok kategorisi × fatura tipi (KategoriHesap).
  - KDV hesabı         = stoğun KDV oranının BORÇ (alış 191) / ALACAK (satış 391) hesabı.
  - Karşı taraf        = carinin muhasebe hesabı (320.../120... yaprak).
ALIŞ:  Borç mal + Borç KDV  / Alacak cari.
GİDER (FaturaTipi.gider, yalnız ALIŞ): kalem STOK değil doğrudan bir GİDER HESABI (yaprak
  7xx/63x...; bkz. hesap_plani.gider_hesaplari) + satırda seçilen KDV oranı; kategori haritası,
  depo ve stok hareketi YOKTUR. Borç gider hesabı + Borç 191 KDV / Alacak cari.
SATIŞ: Alacak gelir + Alacak KDV / Borç cari.
KARMA ALIŞ (``karma_alis_tipi_mi``: ALIŞ FATURASI / İHRAÇ KAYITLI): STOK satırları (stok hesabı 15x B + stok hareketi) YANINDA HESAP satırı (gider/maliyet 7xx, 258 + proje, dönemsel
  gider; tip 8 ile aynı küme) girilebilir; TEK fiş: stok 15x B + hesap B + KDV 191 B (+ tevkifat 360 A) / cari A. Stok hareketi yalnız stok satırları içindir; hesap
  satırı stok/depoya dokunmaz. Depo yalnız karma faturada (stok + hesap birlikte) stoklu satır varsa zorunludur (irsaliyeli faturada irsaliye zaten stokladı).

İlk dilim: TL (kur=1). Tutarlar satırlardan; her şey atomik (eksik harita -> hiç kayıt yok).
"""
from __future__ import annotations

from core.tarih import tr_bugun
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.metin import buyuk_harf_tr
from core.models import (Cari, Depo, DuranVarlik, Fatura, FaturaSatir, FaturaTipi, HesapPlani,
                         KategoriHesap, KdvOrani, Kur, Stok, StokHareket, StokMaliyetKatmani,
                         StokMaliyetTuketimi, TeklifSiparis, TeklifSiparisKalem, TevkifatOrani, YatirimProjesi,
                         YevmiyeFisi)
from core.sayi import SayiHatasi, parse_tr, yuvarla
from core.services.cari import vade_hesapla
from core.services import birim_cevrim, fatura_vade_plani
from core.services.hareket import HareketHatasi, eldeki_miktar, hareket_ekle, hareket_sil, hizmet_mi
from core.services import donemsel_gider
from core.services import duran_hesap
from core.services import duran_varlik as dv_servis
from core.services.hesap_plani import (duran_varlik_hesaplari, gelir_hesaplari, gider_hesaplari,
                                       hesap_kodu_258_mi, hesap_kodu_duran_varlik_mi)
from core.services.yevmiye import (SatirGirdi, YevmiyeHatasi, fis_guncelle,
                                   fis_iptal, fis_olustur)

SIFIR = Decimal("0.00")

# Demirbaş (duran varlık) satışı: defter değeri üzerinden kâr 649'a, zarar 659'a; birikmiş amortisman 257'ye borç.
DEMIRBAS_KAR_HESABI = "649"
DEMIRBAS_ZARAR_HESABI = "659"
BIRIKMIS_AMORTISMAN_HESABI = "257"


class FaturaHatasi(ValueError):
    """Fatura kural ihlali (Türkçe mesaj)."""


def _sayi(deger, etiket, *, pozitif=False):
    try:
        d = parse_tr(deger if deger not in (None, "") else 0)
    except SayiHatasi:
        raise FaturaHatasi(f"{etiket} geçerli bir sayı olmalı.")
    if pozitif and d <= 0:
        raise FaturaHatasi(f"{etiket} sıfırdan büyük olmalı.")
    if not pozitif and d < 0:
        raise FaturaHatasi(f"{etiket} negatif olamaz.")
    return d


def aktif_faturalar():
    return (Fatura.objects.filter(silindi=False)
            .select_related("tip", "cari", "fis").order_by("-tarih", "-id"))


def _kur_coz(pb, tarih, cari=None):
    """Fatura para biriminin fiş tarihindeki TCMB kuru — carinin kur_tipi tercihine göre
    (bkz. Kur.deger); cari verilmezse MB Alış. TRY -> 1. Döviz için o tarihin KUR kaydı ve
    ilgili PB/kur tipi alanı dolu olmalı (carry-forward yok)."""
    if pb == "TRY":
        return Decimal("1")
    k = Kur.objects.filter(tarih=tarih, silindi=False).first()
    kur_tipi = cari.kur_tipi if cari else Cari.KurTipi.MB_ALIS
    deger = k.deger(pb, kur_tipi) if k else None
    if not deger:
        raise FaturaHatasi(
            f"{tarih:%d.%m.%Y} için {pb} kuru yok; Kurlar ekranından bu tarihi çekmeden "
            f"döviz faturası kesilemez.")
    return deger


def _gider_ve_duran_varlik_hesaplari():
    """GİDER faturası kalem hesabı seçiminde izin verilen TAM küme: gider hesapları
    (7xx/65x/66x/68x) + duran varlık hesapları (253/254/255/258/260) — bkz.
    core.services.hesap_plani.gider_hesaplari / duran_varlik_hesaplari."""
    return gider_hesaplari() | duran_varlik_hesaplari() | duran_hesap.grup_hesaplari(duran_hesap.KART_AILELERI)


# Ortak adına (şahsi) alış: KDV'nin (191'e borçlanan TAM tutar) karşılığı bu hesaba
# alacak yazılır — şirket KDV'yi normal indirir ama ortak faturanın KDV DAHİL tamamını
# öder, aradaki KDV "FAZLA" (şirket için fazladan gelir) olarak burada izlenir.
FAZLA_KDV_HESAP_KODU = "602.01"


class MukerrerFaturaHatasi(FaturaHatasi):
    """Aynı cari + aynı fatura no zaten kayıtlı; ``fatura`` mevcut kaydı taşır."""

    def __init__(self, fatura):
        self.fatura = fatura
        super().__init__(
            f"Bu fatura zaten kayıtlı: {fatura.tarih:%d.%m.%Y}, "
            f"{fatura.genel_toplam} {fatura.para_birimi}")


def irsaliyeden_mi(fatura) -> bool:
    """Fatura bir (silinmemiş) İRSALİYE'ye bağlı mı? Öyleyse stok girişini İRSALİYE zaten
    yazmıştır — fatura yalnız muhasebe fişi üretir, stok hareketi YAZMAZ (çifte giriş olur).
    Hem ilk onayda hem ONAYLI faturanın düzenlenmesinde geçerlidir."""
    return fatura.kaynak_siparisler.filter(
        belge_tur=TeklifSiparis.BelgeTur.IRSALIYE, silindi=False).exists()


def irsaliyeli_satis_mi(fatura) -> bool:
    """Fatura bir SATIŞ İRSALİYESİNE (stok çıkışı + satış maliyeti fişi irsaliyede yazılı) bağlı mı? Öyleyse fatura yalnız gelir/KDV/cari fişi yazar: stok hareketi ve maliyet fişi YAZMAZ.
    (Alış irsaliyeli faturadaki "irsaliye girişlerini fiyatla" adımı satışta YOKTUR.)"""
    return fatura.yon == FaturaTipi.Yon.SATIS and irsaliyeden_mi(fatura)


def _irsaliyeli_satis_tip_kontrol(fatura, tip):
    if irsaliyeli_satis_mi(fatura) and tip.maliyet_fisi != FaturaTipi.MaliyetFisi.SATIS:
        raise FaturaHatasi("Satış irsaliyesine bağlı faturada tip, satış maliyeti fişli bir SATIŞ tipi olmalı (iade/alış iadesi tipleri irsaliyeli kullanılamaz).")


def irsaliye_miktar_farklari(fatura) -> list:
    """İrsaliyeye bağlı faturada stok başına irsaliye miktarı ile fatura miktarı farklıysa
    [(stok, irsaliye_miktar, fatura_miktar)] döner (boşsa fark yok ya da irsaliyeli değil).
    Stok irsaliyeden girdiği için fatura miktarı stoğu ETKİLEMEZ — yalnız bilgi/uyarıdır."""
    from collections import defaultdict
    irsaliyeler = list(fatura.kaynak_siparisler.filter(belge_tur=TeklifSiparis.BelgeTur.IRSALIYE, silindi=False).order_by("tarih", "id"))
    if not irsaliyeler:
        return []
    satirlar = list(fatura.satirlar.filter(silindi=False, stok__isnull=False, stok__kategori__hizmet_kategorisi=False).select_related("stok"))
    bagli_kalemler = {s.irsaliye_kalem_id for s in satirlar if s.irsaliye_kalem_id}
    ir, fa, stoklar = defaultdict(Decimal), defaultdict(Decimal), {}
    for irsaliye in irsaliyeler:
        for k in irsaliye.kalemler.filter(silindi=False, stok__kategori__hizmet_kategorisi=False).select_related("stok"):
            anahtar = ("k", k.pk) if k.pk in bagli_kalemler else ("s", k.stok_id)       # bağlı satır: kalem bazında (satır bazında uyarı); bağsız: stok bazında (eski davranış)
            ir[anahtar] += k.miktar
            stoklar[anahtar] = k.stok
    for s in satirlar:
        anahtar = ("k", s.irsaliye_kalem_id) if s.irsaliye_kalem_id in bagli_kalemler and ("k", s.irsaliye_kalem_id) in ir else ("s", s.stok_id)
        fa[anahtar] += s.miktar
        stoklar[anahtar] = s.stok
    return [(stoklar[i], ir[i], fa[i]) for i in stoklar
            if abs(ir[i] - fa[i]) > Decimal("0.0005")]


def _fatura_no_anahtar(fatura_no):
    """Büyük/küçük harf ve boşluk farkını yok sayan karşılaştırma anahtarı."""
    return buyuk_harf_tr("".join((fatura_no or "").split()))


def mukerrer_bul(*, cari, fatura_no, yon, haric_pk=None):
    """Aynı cari + aynı fatura no (normalize) + aynı yönde başka (silinmemiş) fatura varsa onu döner, yoksa None. ``haric_pk`` düzenlenen faturanın kendisini dışarıda
    tutar. Boş fatura no aranmaz. (Form uyarısı ve ALIŞ sunucu kontrolü ortak kullanır.)"""
    anahtar = _fatura_no_anahtar(fatura_no)
    if not anahtar or cari is None:
        return None
    adaylar = Fatura.objects.filter(cari=cari, yon=yon, silindi=False)
    if haric_pk:
        adaylar = adaylar.exclude(pk=haric_pk)
    for f in adaylar.exclude(fatura_no=""):
        if _fatura_no_anahtar(f.fatura_no) == anahtar:
            return f
    return None


def _mukerrer_alis_kontrol(*, cari, fatura_no, yon, haric_pk=None):
    """ALIŞ faturasında aynı cari + aynı fatura no (normalize) zaten varsa
    MukerrerFaturaHatasi. Silinmiş faturalar sayılmaz; ``haric_pk`` düzenlenen faturanın
    kendisini dışarıda tutar. Boş fatura no kontrol edilmez."""
    if yon != FaturaTipi.Yon.ALIS:
        return
    f = mukerrer_bul(cari=cari, fatura_no=fatura_no, yon=FaturaTipi.Yon.ALIS, haric_pk=haric_pk)
    if f is not None:
        raise MukerrerFaturaHatasi(f)


# Serbest meslek makbuzu gibi GV stopajlı faturada kesilen stopaj bu hesaba alacak yazılır
# (360 Ödenecek Vergi ve Fonlar altında, bkz. FaturaTipi.stopajli).
GV_STOPAJ_HESAP_KODU = "360.20"


def _gv_stopaj_hesabi():
    hesap = HesapPlani.objects.filter(hesap_kodu=GV_STOPAJ_HESAP_KODU, silindi=False).first()
    if hesap is None:
        raise FaturaHatasi(
            f"{GV_STOPAJ_HESAP_KODU} (Ödenecek GV Stopajı) hesabı tanımlı değil; önce hesap "
            f"planında açılmalı.")
    return hesap


def _stopaj_orani_coz(tip, oran):
    """Stopajlı tipte oran ZORUNLU (0–100); diğer tiplerde yok sayılır (None)."""
    if tip is None or not getattr(tip, "stopajli", False):
        return None
    if oran is None or oran == "":
        raise FaturaHatasi("GV stopaj oranını girin.")
    oran = _sayi(oran, "GV stopaj oranı")
    if oran > 100:
        raise FaturaHatasi("GV stopaj oranı 100'den büyük olamaz.")
    return oran


def _fazla_kdv_hesabi():
    hesap = HesapPlani.objects.filter(hesap_kodu=FAZLA_KDV_HESAP_KODU, silindi=False).first()
    if hesap is None:
        raise FaturaHatasi(
            f"{FAZLA_KDV_HESAP_KODU} (FAZLA KDV) hesabı tanımlı değil; önce hesap "
            f"planında açılmalı.")
    return hesap


def _ortak_hesabi_coz(sahsi_ortak_id):
    """'Ortak adına (şahsi) alış' için seçilen hesabı çözer — bkz.
    core.services.hesap_plani.ortak_hesaplari (131 ailesi, yaprak)."""
    from core.services.hesap_plani import ortak_hesaplari
    hesap = ortak_hesaplari().filter(pk=sahsi_ortak_id).first() if sahsi_ortak_id else None
    if hesap is None:
        raise FaturaHatasi(
            "Ortak adına şahsi alış için geçerli bir ortak hesabı seçin (131 ailesi).")
    return hesap


def _tevkifat_coz(g, i, *, stok_varsayilani=None):
    """``g["tevkifat_yok"]`` True ise (kullanıcı seçicide "Yok"u AÇIKÇA seçti) stok
    kartında tanımlı olsa bile None döner. ``g["tevkifat_id"]`` doluysa o oran kullanılır.
    İkisi de yoksa (boş seçim) ``stok_varsayilani`` döner — stoklu kalemde stok kartının
    GÜNCEL tevkifatı, gider kaleminde zaten None (varsayılan yok)."""
    if g.get("tevkifat_yok"):
        return None
    tevkifat_id = g.get("tevkifat_id")
    if not tevkifat_id:
        return stok_varsayilani
    tevkifat = TevkifatOrani.objects.filter(pk=tevkifat_id, silindi=False).first()
    if tevkifat is None:
        raise FaturaHatasi(f"Satır {i}: tevkifat oranı bulunamadı.")
    return tevkifat


def _satis_hesap_kumesi():
    """SATIŞ faturasındaki "Hesap satırı" için izin verilen TAM küme: gider hesapları (7xx/65x/66x/68x) +
    258 Yapılmakta Olan Yatırımlar ailesi (alış iade faturaları: gideri/maliyeti azaltır) + GELİR hesapları (60x/64x: ör. ihracat
    navlunu 601). Diğer duran varlık hesapları (253/254/255/260) BURADA yoktur — duran varlık satışı "Demirbaş satırı" ile yapılır.
    Her satır hesaba ALACAK yazılır; KDV satırın KDV oranına göre, cari borç tüm satırların toplamıdır."""
    return (gider_hesaplari() | duran_varlik_hesaplari().filter(
        Q(hesap_kodu="258") | Q(hesap_kodu__startswith="258.")) | gelir_hesaplari())


def _hesap_satiri_coz(g, i, hesap_kumesi, *, kullanici=None, tarih=None):
    """Gider/duran varlık/satış hesap satırı: (hesap, kdv, tevkifat, proje).

    * 258 ailesi: proje ZORUNLU, aktifleşmiş proje seçilemez; satır PROJENİN kendi hesabına (258.0X.000N) yazılır.
    * 253/254/255/260: GRUP (ör. 253.01) seçilirse bu kalem için YENİ KART + sıradaki 000N hesabı otomatik açılır (kalem = kart;
      kart adı ``varlik_adi``, boşsa grup adı); kartın hesabı (253.01.0001) seçilirse kalem O KARTA eklenir (yeni kart açılmaz).
    * Gider hesabında proje yok."""
    hesap = (hesap_kumesi.filter(pk=g.get("hesap_id")).first() if g.get("hesap_id") else None)
    if hesap is None:
        raise FaturaHatasi(
            f"Satır {i}: geçerli bir gider veya duran varlık hesabı seçin "
            f"(yaprak hesap olmalı).")
    kdv = None
    if g.get("kdv_id"):
        kdv = KdvOrani.objects.filter(pk=g["kdv_id"], silindi=False).first()
        if kdv is None:
            raise FaturaHatasi(f"Satır {i}: KDV oranı bulunamadı.")
    tevkifat = _tevkifat_coz(g, i)
    proje = None
    if hesap_kodu_duran_varlik_mi(hesap.hesap_kodu):
        proje_id = g.get("yatirim_projesi_id")
        if proje_id:
            proje = YatirimProjesi.objects.filter(pk=proje_id, silindi=False).first()
            if proje is None:
                raise FaturaHatasi(f"Satır {i}: yatırım projesi bulunamadı.")
            if proje.durum != YatirimProjesi.Durum.DEVAM:
                durum_ad = "kapanmış" if proje.durum == YatirimProjesi.Durum.KAPANDI else "aktifleşmiş"
                raise FaturaHatasi(
                    f"Satır {i}: {proje.kod} projesi {durum_ad}; yeni kalem eklenemez.")
        elif hesap_kodu_258_mi(hesap.hesap_kodu):
            raise FaturaHatasi(
                f"Satır {i}: {hesap.hesap_kodu} hesabı için yatırım projesi seçimi "
                f"zorunludur.")
        if proje is not None and hesap_kodu_258_mi(hesap.hesap_kodu) and proje.hesap_id:
            hesap = proje.hesap                         # satır projenin hesabına yazılır
        elif duran_hesap.grup_mu(hesap.hesap_kodu) and not hesap_kodu_258_mi(hesap.hesap_kodu):
            ad = (g.get("varlik_adi") or "").strip() or hesap.hesap_adi
            try:
                hesap = dv_servis.kart_ac(hesap.hesap_kodu, ad, tarih=tarih or tr_bugun(),
                                          kullanici=kullanici).hesap
            except dv_servis.DuranVarlikHatasi as e:
                raise FaturaHatasi(f"Satır {i}: {e}")
        elif duran_hesap.varlik_hesabi_mi(hesap.hesap_kodu) and not hesap_kodu_258_mi(hesap.hesap_kodu):
            kart = dv_servis.hesaptaki_kart(hesap.hesap_kodu)
            if kart is not None and kart.durum == DuranVarlik.Durum.SATILDI:
                raise FaturaHatasi(f"Satır {i}: {kart.demirbas_kodu} kartı satılmış; ek maliyet yazılamaz.")
    return hesap, kdv, tevkifat, proje


def _donemsel_satir_coz(g, i, *, kullanici=None, fatura_no=""):
    """Dönemsel gider satırı (alış gider faturası): 180.xx.000N hesabı (faturaya özel; düzenlemede mevcut hesap korunur) + gider hesabı + dönem.
    (None, hesap180, kdv, tevkifat, None, None) döner; hesap180._donem = gider/dönem bilgisi (bkz. _satirlari_yaz)."""
    gider_h = gider_hesaplari().filter(pk=g.get("hesap_id")).first() if g.get("hesap_id") else None
    if gider_h is None:
        raise FaturaHatasi(f"Satır {i}: dönemsel gider için gider hesabı (7xx/65x/66x/68x yaprak) seçin.")
    baslangic, bitis = g.get("donem_baslangic"), g.get("donem_bitis")
    try:
        donemsel_gider.ay_sonlari(baslangic, bitis)
    except donemsel_gider.DonemselGiderHatasi as e:
        raise FaturaHatasi(f"Satır {i}: {e}")
    aciklama = (g.get("donem_aciklama") or "").strip()[:200]
    h180 = None
    if g.get("donem_hesap_id"):
        h180 = HesapPlani.objects.filter(pk=g["donem_hesap_id"], silindi=False).first()
        if h180 is None or not donemsel_gider.HESAP_180.match(h180.hesap_kodu):
            raise FaturaHatasi(f"Satır {i}: dönemsel gider 180 hesabı geçersiz.")
    else:
        try:
            h180 = donemsel_gider.hesap_ac(g.get("donem_grup"), fatura_no, aciklama, kullanici=kullanici)
        except donemsel_gider.DonemselGiderHatasi as e:
            raise FaturaHatasi(f"Satır {i}: {e}")
    kdv = None
    if g.get("kdv_id"):
        kdv = KdvOrani.objects.filter(pk=g["kdv_id"], silindi=False).first()
        if kdv is None:
            raise FaturaHatasi(f"Satır {i}: KDV oranı bulunamadı.")
    h180._donem = {"baslangic": baslangic, "bitis": bitis, "gider": gider_h, "aciklama": aciklama}
    return None, h180, kdv, _tevkifat_coz(g, i), None, None


def _donemsel_senkronla(fatura, kullanici):
    try:
        donemsel_gider.senkronla(fatura, kullanici)
    except donemsel_gider.DonemselGiderHatasi as e:
        raise FaturaHatasi(str(e))


def _demirbas_coz(g, i, *, fatura_pk=None):
    """Demirbaş satırı: satılabilir (AKTİF, silinmemiş; bu fatura zaten satmışsa SATILDI da olur) kartı çözer."""
    dv = DuranVarlik.objects.filter(pk=g.get("demirbas_id"), silindi=False).first() if g.get("demirbas_id") else None
    if dv is None:
        raise FaturaHatasi(f"Satır {i}: satılacak demirbaş (duran varlık kartı) seçin.")
    kendi = (dv.durum == DuranVarlik.Durum.SATILDI and fatura_pk is not None and dv.satis_faturasi_id == fatura_pk)
    if dv.durum != DuranVarlik.Durum.AKTIF and not kendi:
        raise FaturaHatasi(
            f"Satır {i}: {dv.demirbas_kodu} kartı satılamaz (durum: {dv.get_durum_display()}); "
            f"yalnız aktif, satılmamış kartlar satılabilir.")
    if dv.birikmis_amortisman > dv.maliyet:
        raise FaturaHatasi(f"Satır {i}: {dv.demirbas_kodu} kartının birikmiş amortismanı maliyetinden büyük.")
    return dv


def karma_alis_tipi_mi(tip) -> bool:
    """KARMA ALIŞ tipi: ALIŞ yönlü; gider / yalnız KDV / GV stopajlı / iade (maliyet fişi) OLMAYAN tip — ALIŞ FATURASI ve İHRAÇ KAYITLI. Bu tiplerde STOK satırlarının yanında
    HESAP satırı (gider·258·dönemsel) da girilebilir. Gider tipi (stok yasağı) ve iade tipleri bu kapsamda DEĞİLDİR."""
    return bool(tip) and tip.yon == FaturaTipi.Yon.ALIS and not (tip.gider or tip.yalniz_kdv or tip.stopajli or tip.maliyet_fisi)


def _karma_depo_kontrol(tip, *, stoklu, hesapli, depo, irsaliyeli=False):
    """Karma ALIŞ faturasında (stok + hesap satırı BİRLİKTE) stoklu (hizmet olmayan) satır varsa depo ZORUNLU — aksi halde stok girişi sessizce yazılmazdı. Yalnız hesap
    satırı ya da yalnız stok satırı olan faturada ve irsaliyeli faturada (stoğu irsaliye yazdı) aranmaz."""
    if irsaliyeli or depo is not None or not karma_alis_tipi_mi(tip):
        return
    if stoklu and hesapli:
        raise FaturaHatasi("Faturada stok satırı ve hesap satırı birlikte: stok satırları için depo seçin "
                           "(hesap satırları stok/depoya dokunmaz; depo yalnız stok satırlarının girişini yazar).")


def _hazir_depo_kontrol(tip, hazir, depo, *, irsaliyeli=False):
    _karma_depo_kontrol(tip, stoklu=any(h[0] is not None and not hizmet_mi(h[0]) for h in hazir),
                        hesapli=any(h[1] is not None for h in hazir), depo=depo, irsaliyeli=irsaliyeli)


def ihracat_tipi_mi(tip) -> bool:
    """SATIŞ FATURASI-İHRACAT / -İHRAÇ KAYITLI: stok satırı KDV'si her zaman %0 (formdan geleni yok say)."""
    ad = buyuk_harf_tr((getattr(tip, "ad", "") or "")).replace("İ", "I")
    return bool(tip) and tip.yon == FaturaTipi.Yon.SATIS and "IHRA" in ad


def ihracat_fatura_tipi():
    """"SATIŞ FATURASI-İHRACAT" tipi (ad "İHRACAT" içeren satış tipi; "İHRAÇ KAYITLI" DEĞİL). İhracat belgesinden (sipariş/irsaliye) gelen faturada ön-seçili tip; yoksa None."""
    for t in FaturaTipi.objects.filter(silindi=False, yon=FaturaTipi.Yon.SATIS).order_by("pk"):
        if "IHRACAT" in buyuk_harf_tr(t.ad or "").replace("İ", "I"):
            return t
    return None


def ihracat_tip_uyarisi(fatura) -> str:
    """İhracat (KDV %0, istisna kodu) belgesinden gelen faturada yurt içi bir satış tipi (ör. "SATIŞ FATURASI") seçilmişse uyarı metni, değilse "". ENGELLEMEZ — yalnız bilgi."""
    tip = fatura.tip if fatura.tip_id else None
    if fatura.kdv_istisna_kodu and tip is not None and tip.yon == FaturaTipi.Yon.SATIS and not ihracat_tipi_mi(tip):
        return (f"Bu fatura ihracat (KDV %0, istisna kodu {fatura.kdv_istisna_kodu}) belgesinden geliyor ama fatura tipi “{tip.ad}” (yurt içi). "
                "İhracat için “SATIŞ FATURASI-İHRACAT” tipini seçin.")
    return ""


def _stok_kdv_coz(g, i, stok, *, ihracat=False):
    """Stok satırı KDV'si: ihracat tiplerinde %0 zorla; diğerlerinde formdan seçilen (``kdv_id``), boşsa stok kartından."""
    if ihracat:
        return KdvOrani.objects.filter(oran=0, silindi=False).order_by("pk").first()
    if g.get("kdv_id"):
        kdv = KdvOrani.objects.filter(pk=g["kdv_id"], silindi=False).first()
        if kdv is None:
            raise FaturaHatasi(f"Satır {i}: KDV oranı bulunamadı.")
        return kdv
    return stok.kdv


def _satir_coz(g, i, gider, *, sahsi_ortak=None, satis=False, fatura_pk=None, kullanici=None, tarih=None, fatura_no="", ihracat=False, karma=False):
    """Girdi satırını çözer -> (stok, hesap, kdv, tevkifat, proje, demirbas).

    Satır türü (``g["tur"]``: STOK / HESAP / DEMIRBAS; verilmezse alanlardan türetilir):
      * GİDER faturası (``gider``): kalem GİDER/DURAN VARLIK HESABI + KDV + opsiyonel tevkifat (eski davranış).
      * Diğer tiplerde STOK (KDV stoktan; tevkifat stoktan, `tevkifat_yok`/`tevkifat_id` ile ezilebilir).
      * SATIŞ yönünde (``satis``) ek olarak HESAP satırı (alış iade faturası: gider/258 hesabı ALACAK) ve
        DEMİRBAŞ satırı (aktif duran varlık kartı satışı).
      * KARMA ALIŞ (``karma``: ALIŞ FATURASI / İHRAÇ KAYITLI, ya da tipi henüz bilinmeyen ALIŞ taslağı): STOK yanında HESAP satırı — gider/duran varlık hesabı, 258 + proje,
        dönemsel gider (tip 8 ile aynı küme); hesap BORÇ.
    Karışıklık reddedilir (UI'a güvenilmez). ``sahsi_ortak`` doluysa (Ortak adına şahsi alış) satırın hesabı
    SUBMIT EDİLEN DEĞERDEN BAĞIMSIZ olarak doğrudan bu hesaba sabitlenir (131 ailesi)."""
    tur = (g.get("tur") or "").strip().upper()
    if not tur:
        tur = "DEMIRBAS" if g.get("demirbas_id") else ("HESAP" if g.get("hesap_id") else "STOK")
    if tur not in ("STOK", "HESAP", "DEMIRBAS"):
        raise FaturaHatasi(f"Satır {i}: geçersiz satır türü.")
    if gider:
        if g.get("stok_id") or g.get("demirbas_id"):
            raise FaturaHatasi(
                f"Satır {i}: gider faturasında stok kullanılamaz; gider hesabı seçin.")
        if g.get("donemsel"):
            if sahsi_ortak is not None:
                raise FaturaHatasi(f"Satır {i}: ortak adına (şahsi) alışta dönemsel gider kullanılamaz.")
            return _donemsel_satir_coz(g, i, kullanici=kullanici, fatura_no=fatura_no)
        if sahsi_ortak is not None:
            kdv = None
            if g.get("kdv_id"):
                kdv = KdvOrani.objects.filter(pk=g["kdv_id"], silindi=False).first()
                if kdv is None:
                    raise FaturaHatasi(f"Satır {i}: KDV oranı bulunamadı.")
            tevkifat = _tevkifat_coz(g, i)
            return None, sahsi_ortak, kdv, tevkifat, None, None
        hesap, kdv, tevkifat, proje = _hesap_satiri_coz(g, i, _gider_ve_duran_varlik_hesaplari(),
                                                        kullanici=kullanici, tarih=tarih)
        return None, hesap, kdv, tevkifat, proje, None
    if tur == "HESAP":
        if not satis and not karma:
            raise FaturaHatasi(
                f"Satır {i}: gider hesabı yalnız gider faturası tipinde (ya da satış faturasında / karma alış faturasında "
                f"[ALIŞ FATURASI, İHRAÇ KAYITLI] hesap satırı olarak) kullanılabilir.")
        if g.get("stok_id") or g.get("demirbas_id"):
            raise FaturaHatasi(f"Satır {i}: hesap satırında stok/demirbaş seçilemez.")
        if not satis:                                             # karma ALIŞ: tip 8 ile aynı hesap kümesi + dönemsel gider
            if g.get("donemsel"):
                return _donemsel_satir_coz(g, i, kullanici=kullanici, fatura_no=fatura_no)
            hesap, kdv, tevkifat, proje = _hesap_satiri_coz(g, i, _gider_ve_duran_varlik_hesaplari(), kullanici=kullanici, tarih=tarih)
            return None, hesap, kdv, tevkifat, proje, None
        hesap, kdv, tevkifat, proje = _hesap_satiri_coz(g, i, _satis_hesap_kumesi(), kullanici=kullanici, tarih=tarih)
        return None, hesap, kdv, tevkifat, proje, None
    if tur == "DEMIRBAS":
        if not satis:
            raise FaturaHatasi(f"Satır {i}: demirbaş satışı yalnız satış faturasında yapılabilir.")
        if g.get("stok_id") or g.get("hesap_id"):
            raise FaturaHatasi(f"Satır {i}: demirbaş satırında stok/hesap seçilemez.")
        dv = _demirbas_coz(g, i, fatura_pk=fatura_pk)
        kdv = None
        if g.get("kdv_id"):
            kdv = KdvOrani.objects.filter(pk=g["kdv_id"], silindi=False).first()
            if kdv is None:
                raise FaturaHatasi(f"Satır {i}: KDV oranı bulunamadı.")
        return None, dv.hesap, kdv, _tevkifat_coz(g, i), None, dv
    if g.get("hesap_id") or g.get("demirbas_id"):
        raise FaturaHatasi(
            f"Satır {i}: stok satırında hesap/demirbaş seçilemez.")
    stok = (Stok.objects.filter(pk=g.get("stok_id"), silindi=False)
            .select_related("kategori", "kdv", "tevkifat").first())
    if stok is None:
        raise FaturaHatasi(f"Satır {i}: stok bulunamadı.")
    tevkifat = _tevkifat_coz(g, i, stok_varsayilani=stok.tevkifat)
    return stok, None, _stok_kdv_coz(g, i, stok, ihracat=ihracat), tevkifat, None, None


def _demirbas_satirlari(dv, satis_tl):
    """Demirbaş satışının TL yevmiye satırları: 25x hesabı kart maliyetiyle ALACAK, birikmiş amortisman (257)
    varsa BORÇ, defter değeri ile satış bedeli (KDV hariç) farkı: kâr → 649 ALACAK, zarar → 659 BORÇ.
    (satırlar, borç_tl, alacak_tl) döner; cari/KDV satırları çağıranda."""
    maliyet = yuvarla(dv.maliyet, 2)
    amort = yuvarla(dv.birikmis_amortisman or SIFIR, 2)
    fark = yuvarla(satis_tl, 2) - (maliyet - amort)
    satirlar, borc, alacak = [], SIFIR, SIFIR

    def _tl(kod, taraf, tutar, ack):
        if not HesapPlani.objects.filter(hesap_kodu=kod, silindi=False, aktif=True).exists():
            raise FaturaHatasi(f"{kod} hesabı hesap planında tanımlı değil; demirbaş satışı için önce açılmalı.")
        satirlar.append(SatirGirdi(hesap_kodu=kod, taraf=taraf, islem_tutari=tutar, islem_pb="TRY",
                                   islem_kuru=Decimal("1"), aciklama=ack))
    _tl(dv.hesap_id, "A", maliyet, f"{dv.demirbas_kodu} MALİYET")
    alacak += maliyet
    if amort > 0:
        _tl(BIRIKMIS_AMORTISMAN_HESABI, "B", amort, f"{dv.demirbas_kodu} BİRİKMİŞ AMORTİSMAN")
        borc += amort
    if fark > 0:
        _tl(DEMIRBAS_KAR_HESABI, "A", fark, f"{dv.demirbas_kodu} SATIŞ KÂRI")
        alacak += fark
    elif fark < 0:
        _tl(DEMIRBAS_ZARAR_HESABI, "B", -fark, f"{dv.demirbas_kodu} SATIŞ ZARARI")
        borc += -fark
    return satirlar, borc, alacak


def _demirbas_satildi_yaz(fatura, kullanici=None):
    """ONAYLI satış faturasındaki demirbaş satırlarının kartlarını SATILDI yapar (tarih + fatura bağı)."""
    for s in fatura.satirlar.filter(silindi=False, demirbas__isnull=False).select_related("demirbas"):
        dv = s.demirbas
        dv.durum, dv.satis_tarihi, dv.satis_faturasi = DuranVarlik.Durum.SATILDI, fatura.tarih, fatura
        dv.updated_by = kullanici
        dv.save(update_fields=["durum", "satis_tarihi", "satis_faturasi", "updated_by", "updated_at"])


def _demirbas_geri_al(fatura, kullanici=None):
    """Bu faturayla satılmış kartları eski durumuna (AKTİF) döndürür; fatura silinince/düzenlenince çağrılır."""
    for dv in DuranVarlik.objects.filter(satis_faturasi=fatura, durum=DuranVarlik.Durum.SATILDI):
        dv.durum, dv.satis_tarihi, dv.satis_faturasi = DuranVarlik.Durum.AKTIF, None, None
        dv.updated_by = kullanici
        dv.save(update_fields=["durum", "satis_tarihi", "satis_faturasi", "updated_by", "updated_at"])


def _hazirla(*, tip_id, cari_id, tarih, satirlar, para_birimi, kur_override=None,
             sahsi_ortak_id=None, gv_stopaj_orani=None, fatura_pk=None, kullanici=None, fatura_no=""):
    """Ortak hazırlık (oluştur+güncelle): doğrula, kur çöz, yevmiye satırlarını ve
    FaturaSatir verisini kur. (tip, cari, pb, kur, yevmiye_satirlari, hazir) döner.
    ``kur_override`` doluysa (kullanıcı elle girdi/değiştirdi) carinin kur_tipi'ne göre
    otomatik hesaplama YERİNE doğrudan kullanılır. ``sahsi_ortak_id`` doluysa (Ortak adına
    şahsi alış) her satırın hesabı ortak hesabına sabitlenir; mal satırı KDV DAHİL (gross)
    tutarla o hesaba borçlanır ve KDV'nin aynı tutarı FAZLA_KDV_HESAP_KODU'na alacak
    yazılır (bkz. core.services.fatura modül docstring'i ve _satir_coz)."""
    tip = FaturaTipi.objects.filter(pk=tip_id, silindi=False).first()
    if tip is None:
        raise FaturaHatasi("Fatura tipi bulunamadı.")
    cari = Cari.objects.filter(pk=cari_id, silindi=False).first()
    if cari is None:
        raise FaturaHatasi("Cari bulunamadı.")
    from core.services.cari import pasif_kontrol
    pasif_kontrol(cari, FaturaHatasi, ne="Yeni fatura",
                  mevcut_cari_id=(Fatura.objects.filter(pk=fatura_pk).values_list("cari_id", flat=True).first() if fatura_pk else None))
    if not satirlar:
        raise FaturaHatasi("Faturada en az bir satır olmalı.")

    # Carinin muhasebe (yaprak) hesabı
    cari_hesap = HesapPlani.objects.filter(
        hesap_kodu=cari.muhasebe_kodu, silindi=False).first() if cari.muhasebe_kodu else None
    if cari_hesap is None:
        raise FaturaHatasi(
            f"{cari.unvan} carisinin muhasebe hesabı yok; önce hesap planında açılmalı.")

    alis = (tip.yon == FaturaTipi.Yon.ALIS)
    pb = (para_birimi or "TRY").strip().upper()
    if pb not in dict(Cari.PARA_CHOICES):
        raise FaturaHatasi("Geçersiz para birimi.")
    kur = Decimal("1") if pb == "TRY" else (kur_override or _kur_coz(pb, tarih, cari=cari))

    if sahsi_ortak_id and not (tip.gider and alis):
        raise FaturaHatasi("Ortak adına şahsi alış yalnız alış-gider faturasında kullanılabilir.")
    sahsi_ortak = _ortak_hesabi_coz(sahsi_ortak_id) if sahsi_ortak_id else None
    sahsi = sahsi_ortak is not None
    stopaj_orani = _stopaj_orani_coz(tip, gv_stopaj_orani)
    matrah_toplam = SIFIR

    yevmiye_satirlari = []
    kdv_hesap_toplam = {}          # hesap_kodu -> KDV tutarı (PB) [alışta tam, satışta net]
    tevkifat_hesap_toplam = {}     # hesap_kodu -> tevkifat tutarı (PB) [yalnız ALIŞ -> 360]
    fazla_kdv_toplam = SIFIR       # yalnız şahsi alış: 602.01'e alacak
    borc_tl = SIFIR               # cari HARİÇ borç satırlarının TL toplamı
    alacak_tl = SIFIR             # cari HARİÇ alacak satırlarının TL toplamı
    cari_pb = SIFIR               # carinin PB tutarı = mal + (KDV − tevkifat) − GV stopajı
    hazir = []                     # FaturaSatir için (stok, hesap, miktar, fiyat, kdv, tevkifat)

    def _ekle(taraf, tutar_pb):
        nonlocal borc_tl, alacak_tl
        tl = yuvarla(tutar_pb * kur, 2)
        if taraf == "B":
            borc_tl += tl
        else:
            alacak_tl += tl

    if tip.gider and not alis:
        raise FaturaHatasi("Gider faturası yalnız alış yönünde olabilir.")

    dv_satis = {}
    ihracat = ihracat_tipi_mi(tip)
    for i, g in enumerate(satirlar, start=1):
        stok, hesap, kdv, tevkifat, proje, dv = _satir_coz(
            g, i, tip.gider, sahsi_ortak=sahsi_ortak, satis=not alis, fatura_pk=fatura_pk,
            kullanici=kullanici, tarih=tarih, fatura_no=fatura_no, ihracat=ihracat, karma=karma_alis_tipi_mi(tip))
        miktar = _sayi(g.get("miktar"), f"Satır {i} miktar", pozitif=True)
        birim = _sayi(g.get("birim_fiyat"), f"Satır {i} birim fiyat")
        if dv is not None:
            miktar = Decimal("1")                  # kart tek birimdir; birim fiyat = satış bedeli

        # Mal/gider hesabı: gider faturasında satırın kendi gider hesabı; diğer tiplerde
        # kategori × fatura tipi haritası
        if tip.yalniz_kdv:                                 # matrah fişe yazılmaz: kategori-hesap eşlemesi gerekmez
            mal_kodu, mal_ad, etiket = None, stok.ad, stok.kod
        elif hesap is not None:
            mal_kodu, mal_ad, etiket = hesap.hesap_kodu, hesap.hesap_adi, hesap.hesap_kodu
        else:
            kh = KategoriHesap.objects.filter(
                kategori=stok.kategori, fatura_tipi=tip, silindi=False).first()
            if kh is None:
                raise FaturaHatasi(
                    f"Satır {i}: {stok.kod} kategorisinin '{tip.ad}' için muhasebe hesabı "
                    f"tanımlı değil (STOKLAR > Kategoriler'den bağlayın).")
            mal_kodu, mal_ad, etiket = kh.hesap.hesap_kodu, stok.ad, stok.kod

        satir_tutar = yuvarla(miktar * birim, 2)
        oran = kdv.oran if kdv else SIFIR
        satir_kdv = yuvarla(satir_tutar * oran / Decimal("100"), 2)

        # Tevkifat (varsa): KDV'nin pay/payda kadarı
        tev = SIFIR
        if tevkifat and tevkifat.payda and satir_kdv > 0:
            tev = yuvarla(satir_kdv * Decimal(tevkifat.pay) / Decimal(tevkifat.payda), 2)
        kdv_net = satir_kdv - tev      # cariye yansıyan KDV

        # Mal/gider/gelir satırı (alış: Borç, satış: Alacak). Şahsi alışta KDV DAHİL
        # (gross) tutarla ortak hesabına borçlanır — ortak faturanın tamamını öder.
        if dv is not None:
            # Demirbaş satışı: aynı kart birden çok satırda olabilir (ör. biri %20 KDV'li, biri KDV'siz) — satış bedelleri TOPLANIR; kartın maliyet/
            # amortisman/kâr-zarar satırları döngüden sonra TEK kez yazılır.
            dv_satis.setdefault(dv.pk, [dv, SIFIR])[1] += yuvarla(satir_tutar * kur, 2)
        elif not tip.yalniz_kdv:
            mal_taraf = "B" if alis else "A"
            mal_tutar = (satir_tutar + satir_kdv) if sahsi else satir_tutar
            _ekle(mal_taraf, mal_tutar)
            yevmiye_satirlari.append(SatirGirdi(
                hesap_kodu=mal_kodu, taraf=mal_taraf,
                islem_tutari=mal_tutar, islem_pb=pb, islem_kuru=kur, aciklama=mal_ad))

        # KDV hesabı — ALIŞ: 191 TAM KDV (borç); SATIŞ: 391 NET KDV (alacak)
        kdv_post = satir_kdv if alis else kdv_net
        if kdv_post > 0:
            if kdv is None:
                raise FaturaHatasi(f"Satır {i}: {etiket} için KDV oranı tanımlı değil.")
            kdv_hesap = kdv.hesap_borc if alis else kdv.hesap_alacak
            if kdv_hesap is None:
                yer = "borç (İndirilecek)" if alis else "alacak (Hesaplanan)"
                raise FaturaHatasi(
                    f"Satır {i}: %{oran} KDV oranının {yer} hesabı tanımlı değil "
                    f"(AYARLAR > KDV Oranları).")
            kdv_hesap_toplam[kdv_hesap.hesap_kodu] = (
                kdv_hesap_toplam.get(kdv_hesap.hesap_kodu, SIFIR) + kdv_post)
            if sahsi:
                fazla_kdv_toplam += kdv_post

        # Tevkifat — yalnız ALIŞ'ta 360'a (Ödenecek) alacak yazılır
        if alis and tev > 0:
            tev_hesap = tevkifat.hesap
            if tev_hesap is None:
                raise FaturaHatasi(
                    f"Satır {i}: {tevkifat.kod} tevkifatının muhasebe hesabı tanımlı "
                    f"değil (AYARLAR > Tevkifat Oranları).")
            tevkifat_hesap_toplam[tev_hesap.hesap_kodu] = (
                tevkifat_hesap_toplam.get(tev_hesap.hesap_kodu, SIFIR) + tev)

        cari_pb += kdv_net if tip.yalniz_kdv else (satir_tutar + kdv_net)       # yalnız KDV: cariye yalnız net KDV
        matrah_toplam += satir_tutar
        hazir.append((stok, hesap, miktar, birim, kdv, tevkifat, proje, dv, _satir_varyanti(stok, g.get("varyant"), i, kullanici),
                      _stok_miktari_coz(g, i, stok, alis=alis)))

    for dv_, satis_tl in dv_satis.values():               # aynı kart birden çok satırda → maliyet/amortisman/kâr-zarar TEK kez
        dv_satirlar, dv_b, dv_a = _demirbas_satirlari(dv_, satis_tl)
        yevmiye_satirlari.extend(dv_satirlar)
        borc_tl += dv_b
        alacak_tl += dv_a

    # KDV satırları (alış: Borç, satış: Alacak)
    for hkod, tutar in kdv_hesap_toplam.items():
        kdv_taraf = "B" if alis else "A"
        _ekle(kdv_taraf, tutar)
        yevmiye_satirlari.append(SatirGirdi(
            hesap_kodu=hkod, taraf=kdv_taraf,
            islem_tutari=tutar, islem_pb=pb, islem_kuru=kur, aciklama="KDV"))

    # Tevkifat satırları (ALIŞ -> 360 Alacak)
    for hkod, tutar in tevkifat_hesap_toplam.items():
        _ekle("A", tutar)
        yevmiye_satirlari.append(SatirGirdi(
            hesap_kodu=hkod, taraf="A",
            islem_tutari=tutar, islem_pb=pb, islem_kuru=kur, aciklama="KDV TEVKİFATI"))

    # Fazla KDV (yalnız şahsi alış) — 191'e borçlanan KDV kadar 602.01'e alacak.
    if fazla_kdv_toplam > 0:
        fazla_kdv_hesap = _fazla_kdv_hesabi()
        _ekle("A", fazla_kdv_toplam)
        yevmiye_satirlari.append(SatirGirdi(
            hesap_kodu=fazla_kdv_hesap.hesap_kodu, taraf="A",
            islem_tutari=fazla_kdv_toplam, islem_pb=pb, islem_kuru=kur,
            aciklama="FAZLA KDV (ortak adına şahsi alış)"))

    # GV stopajı (yalnız stopajlı tip — serbest meslek makbuzu): brüt ücret × oran/100,
    # 360.xx'e alacak; cariden düşülür (vergi dairesine yatar, satıcıya ödenmez).
    stopaj = yuvarla(matrah_toplam * stopaj_orani / Decimal("100"), 2) if stopaj_orani else SIFIR
    if stopaj > 0:
        stopaj_hesap = _gv_stopaj_hesabi()
        _ekle("A", stopaj)
        yevmiye_satirlari.append(SatirGirdi(
            hesap_kodu=stopaj_hesap.hesap_kodu, taraf="A",
            islem_tutari=stopaj, islem_pb=pb, islem_kuru=kur, aciklama="GV STOPAJI"))
        cari_pb -= stopaj

    # Karşı taraf (cari): alış -> Alacak, satış -> Borç. TL'si DENGE için diğer
    # satırların TL'sinden türetilir (tl_override) -> döviz kuruş farkı oluşmaz.
    cari_taraf = "A" if alis else "B"
    cari_tl = (borc_tl - alacak_tl) if cari_taraf == "A" else (alacak_tl - borc_tl)
    yevmiye_satirlari.append(SatirGirdi(
        hesap_kodu=cari_hesap.hesap_kodu, taraf=cari_taraf,
        islem_tutari=cari_pb, islem_pb=pb, islem_kuru=kur, aciklama=cari.unvan,
        tl_override=cari_tl))

    _irsaliye_baglarini_dogrula(satirlar, hazir, fatura_pk)
    return tip, cari, pb, kur, yevmiye_satirlari, hazir


def _hazirla_taslak(*, cari_id, satirlar, para_birimi, gider=False, sahsi_ortak_id=None, satis=False,
                    fatura_pk=None, kullanici=None, tarih=None, fatura_no="", ihracat=False, karma=False):
    """Taslak oluştur/güncelle ortak hazırlığı: cari + satırları doğrular — TİP'e ihtiyaç
    DUYMAZ (muhasebe haritası + yevmiye satırları onaylamaya ertelenir, bkz. fatura_onayla).
    KDV stoktan, tevkifat ise satırda elle seçilmemişse stoktan (seçilmişse formdan) bu anda
    (taslak anında) çekilip FaturaSatir'e SNAPSHOT yazılır. Gider faturasında (gider=True)
    kalemler stok değil gider/duran-varlık hesabıdır (+ satırda seçilen KDV + opsiyonel
    tevkifat, bkz. _satir_coz). ``sahsi_ortak_id`` doluysa (Ortak adına şahsi alış) her
    satırın hesabı o ortak hesabına sabitlenir. (cari, pb, hazir) döner — hazir =
    [(stok, hesap, miktar, fiyat, kdv, tevkifat, proje), ...]."""
    cari = Cari.objects.filter(pk=cari_id, silindi=False).first()
    if cari is None:
        raise FaturaHatasi("Cari bulunamadı.")
    from core.services.cari import pasif_kontrol
    pasif_kontrol(cari, FaturaHatasi, ne="Yeni fatura",
                  mevcut_cari_id=(Fatura.objects.filter(pk=fatura_pk).values_list("cari_id", flat=True).first() if fatura_pk else None))
    if not satirlar:
        raise FaturaHatasi("Faturada en az bir satır olmalı.")
    pb = (para_birimi or "TRY").strip().upper()
    if pb not in dict(Cari.PARA_CHOICES):
        raise FaturaHatasi("Geçersiz para birimi.")

    sahsi_ortak = _ortak_hesabi_coz(sahsi_ortak_id) if sahsi_ortak_id else None
    hazir = []
    dv_satis = {}
    for i, g in enumerate(satirlar, start=1):
        stok, hesap, kdv, tevkifat, proje, dv = _satir_coz(
            g, i, gider, sahsi_ortak=sahsi_ortak, satis=satis, fatura_pk=fatura_pk,
            kullanici=kullanici, tarih=tarih, fatura_no=fatura_no, ihracat=ihracat, karma=karma)
        miktar = _sayi(g.get("miktar"), f"Satır {i} miktar", pozitif=True)
        birim = _sayi(g.get("birim_fiyat"), f"Satır {i} birim fiyat")
        if dv is not None:
            miktar = Decimal("1")
        hazir.append((stok, hesap, miktar, birim, kdv, tevkifat, proje, dv, _satir_varyanti(stok, g.get("varyant"), i, kullanici),
                      _stok_miktari_coz(g, i, stok, alis=not satis)))
    _irsaliye_baglarini_dogrula(satirlar, hazir, fatura_pk)
    return cari, pb, hazir


def _satir_varyanti(stok, deger, i, kullanici=None):
    """Stok satırının varyantı (E-3): ``deger`` boşsa None (hareket kartın varsayılan varyantıyla yazılır); 'v:…' / pk → StokVaryant
    (yeni kombinasyon açılabilir — alış faturasında müşteri afişi gibi). Stoksuz (hesap/demirbaş) satırda hep None."""
    from core.services import varyant as varyant_servis
    if stok is None:
        return None
    try:
        return varyant_servis.secim_coz(stok, deger, kullanici)
    except varyant_servis.VaryantHatasi as e:
        raise FaturaHatasi(f"Satır {i}: {e}")


def _hareket_varyant_id(stok, varyant):
    """Satırın stok hareketine yazılacak varyant pk'sı (boşsa kartın varsayılanı; varyantsız kartta None) — yerinde eşleşme anahtarı için."""
    from core.services import varyant as varyant_servis
    if stok is None or not stok.varyantli:
        return None
    sv = varyant_servis.hareket_varyanti(stok, varyant)
    return sv.pk if sv is not None else None


def _muhasebe_satirlari(fatura, tip, cari, pb, kur):
    """fatura_onayla için: yevmiye satırlarını RAM'deki girdiden değil, faturaya zaten
    YAZILMIŞ FaturaSatir satırlarının KDV/tevkifat SNAPSHOT'ından kurar — taslak ile onay
    arasında stoğun KDV oranı değişse bile kullanıcının gördüğü taslak tutarlar korunur."""
    alis = (tip.yon == FaturaTipi.Yon.ALIS)
    cari_hesap = HesapPlani.objects.filter(
        hesap_kodu=cari.muhasebe_kodu, silindi=False).first() if cari.muhasebe_kodu else None
    if cari_hesap is None:
        raise FaturaHatasi(
            f"{cari.unvan} carisinin muhasebe hesabı yok; önce hesap planında açılmalı.")

    satirlar = list(fatura.satirlar.filter(silindi=False)
                    .select_related("stok__kategori", "hesap", "kdv", "tevkifat"))
    if not satirlar:
        raise FaturaHatasi("Faturada en az bir satır olmalı.")

    sahsi = bool(fatura.sahsi_alis and fatura.sahsi_ortak_id)
    stopaj_orani = fatura.gv_stopaj_orani if getattr(tip, "stopajli", False) else None
    if getattr(tip, "stopajli", False) and not stopaj_orani:
        raise FaturaHatasi("GV stopaj oranını girin.")
    matrah_toplam = SIFIR
    if sahsi and not (tip.gider and alis):
        raise FaturaHatasi("Ortak adına şahsi alış yalnız alış-gider faturasında kullanılabilir.")

    yevmiye_satirlari = []
    kdv_hesap_toplam = {}
    tevkifat_hesap_toplam = {}
    fazla_kdv_toplam = SIFIR       # yalnız şahsi alış: 602.01'e alacak
    borc_tl = SIFIR
    alacak_tl = SIFIR
    cari_pb = SIFIR

    def _ekle(taraf, tutar_pb):
        nonlocal borc_tl, alacak_tl
        tl = yuvarla(tutar_pb * kur, 2)
        if taraf == "B":
            borc_tl += tl
        else:
            alacak_tl += tl

    if tip.gider and not alis:
        raise FaturaHatasi("Gider faturası yalnız alış yönünde olabilir.")

    dv_satis = {}
    for i, satir in enumerate(satirlar, start=1):
        dv = satir.demirbas if satir.demirbas_id else None
        if tip.gider:
            if satir.hesap_id is None or dv is not None:
                raise FaturaHatasi(
                    f"Satır {i}: kalem türü fatura tipiyle uyuşmuyor "
                    f"(gider faturasında gider hesabı olmalı).")
        elif satir.hesap_id is not None and alis and not karma_alis_tipi_mi(tip):
            raise FaturaHatasi(
                f"Satır {i}: kalem türü fatura tipiyle uyuşmuyor "
                f"(hesap satırı yalnız gider faturasında, karma alış faturasında [ALIŞ FATURASI, İHRAÇ KAYITLI] ya da satış faturasında olabilir).")
        if tip.yalniz_kdv:                                 # matrah fişe yazılmaz: kategori-hesap eşlemesi gerekmez
            stok = satir.stok
            mal_kodu, mal_ad, etiket = None, stok.ad if stok else "", stok.kod if stok else ""
        elif satir.hesap_id:
            mal_kodu, mal_ad, etiket = satir.hesap.hesap_kodu, satir.hesap.hesap_adi, satir.hesap.hesap_kodu
        else:
            stok = satir.stok
            kh = KategoriHesap.objects.filter(
                kategori=stok.kategori, fatura_tipi=tip, silindi=False).first()
            if kh is None:
                raise FaturaHatasi(
                    f"Satır {i}: {stok.kod} kategorisinin '{tip.ad}' için muhasebe hesabı "
                    f"tanımlı değil (STOKLAR > Kategoriler'den bağlayın).")
            mal_kodu, mal_ad, etiket = kh.hesap.hesap_kodu, stok.ad, stok.kod

        satir_tutar = satir.tutar
        kdv = satir.kdv
        satir_kdv = satir.kdv_tutari
        tevkifat = satir.tevkifat
        tev = satir.tevkifat_tutari
        kdv_net = satir_kdv - tev

        if dv is not None:
            # Demirbaş satışı: aynı kart birden çok satırda olabilir (ör. biri %20 KDV'li, biri KDV'siz) — satış bedelleri TOPLANIR; kartın maliyet/
            # amortisman/kâr-zarar satırları döngüden sonra TEK kez yazılır.
            dv_satis.setdefault(dv.pk, [dv, SIFIR])[1] += yuvarla(satir_tutar * kur, 2)
        elif not tip.yalniz_kdv:
            mal_taraf = "B" if alis else "A"
            mal_tutar = (satir_tutar + satir_kdv) if sahsi else satir_tutar
            _ekle(mal_taraf, mal_tutar)
            yevmiye_satirlari.append(SatirGirdi(
                hesap_kodu=mal_kodu, taraf=mal_taraf,
                islem_tutari=mal_tutar, islem_pb=pb, islem_kuru=kur, aciklama=mal_ad))

        kdv_post = satir_kdv if alis else kdv_net
        if kdv_post > 0:
            if kdv is None:
                raise FaturaHatasi(f"Satır {i}: {etiket} için KDV oranı tanımlı değil.")
            kdv_hesap = kdv.hesap_borc if alis else kdv.hesap_alacak
            if kdv_hesap is None:
                yer = "borç (İndirilecek)" if alis else "alacak (Hesaplanan)"
                raise FaturaHatasi(
                    f"Satır {i}: %{kdv.oran} KDV oranının {yer} hesabı tanımlı değil "
                    f"(AYARLAR > KDV Oranları).")
            kdv_hesap_toplam[kdv_hesap.hesap_kodu] = (
                kdv_hesap_toplam.get(kdv_hesap.hesap_kodu, SIFIR) + kdv_post)
            if sahsi:
                fazla_kdv_toplam += kdv_post

        if alis and tev > 0:
            tev_hesap = tevkifat.hesap
            if tev_hesap is None:
                raise FaturaHatasi(
                    f"Satır {i}: {tevkifat.kod} tevkifatının muhasebe hesabı tanımlı "
                    f"değil (AYARLAR > Tevkifat Oranları).")
            tevkifat_hesap_toplam[tev_hesap.hesap_kodu] = (
                tevkifat_hesap_toplam.get(tev_hesap.hesap_kodu, SIFIR) + tev)

        cari_pb += kdv_net if tip.yalniz_kdv else (satir_tutar + kdv_net)       # yalnız KDV: cariye yalnız net KDV
        matrah_toplam += satir_tutar

    for dv_, satis_tl in dv_satis.values():               # aynı kart birden çok satırda → maliyet/amortisman/kâr-zarar TEK kez
        dv_satirlar, dv_b, dv_a = _demirbas_satirlari(dv_, satis_tl)
        yevmiye_satirlari.extend(dv_satirlar)
        borc_tl += dv_b
        alacak_tl += dv_a

    for hkod, tutar in kdv_hesap_toplam.items():
        kdv_taraf = "B" if alis else "A"
        _ekle(kdv_taraf, tutar)
        yevmiye_satirlari.append(SatirGirdi(
            hesap_kodu=hkod, taraf=kdv_taraf,
            islem_tutari=tutar, islem_pb=pb, islem_kuru=kur, aciklama="KDV"))

    if fazla_kdv_toplam > 0:
        fazla_kdv_hesap = _fazla_kdv_hesabi()
        _ekle("A", fazla_kdv_toplam)
        yevmiye_satirlari.append(SatirGirdi(
            hesap_kodu=fazla_kdv_hesap.hesap_kodu, taraf="A",
            islem_tutari=fazla_kdv_toplam, islem_pb=pb, islem_kuru=kur,
            aciklama="FAZLA KDV (ortak adına şahsi alış)"))

    for hkod, tutar in tevkifat_hesap_toplam.items():
        _ekle("A", tutar)
        yevmiye_satirlari.append(SatirGirdi(
            hesap_kodu=hkod, taraf="A",
            islem_tutari=tutar, islem_pb=pb, islem_kuru=kur, aciklama="KDV TEVKİFATI"))

    # GV stopajı (yalnız stopajlı tip — serbest meslek makbuzu): brüt ücret × oran/100,
    # 360.xx'e alacak; cariden düşülür (vergi dairesine yatar, satıcıya ödenmez).
    stopaj = yuvarla(matrah_toplam * stopaj_orani / Decimal("100"), 2) if stopaj_orani else SIFIR
    if stopaj > 0:
        stopaj_hesap = _gv_stopaj_hesabi()
        _ekle("A", stopaj)
        yevmiye_satirlari.append(SatirGirdi(
            hesap_kodu=stopaj_hesap.hesap_kodu, taraf="A",
            islem_tutari=stopaj, islem_pb=pb, islem_kuru=kur, aciklama="GV STOPAJI"))
        cari_pb -= stopaj

    cari_taraf = "A" if alis else "B"
    cari_tl = (borc_tl - alacak_tl) if cari_taraf == "A" else (alacak_tl - borc_tl)
    yevmiye_satirlari.append(SatirGirdi(
        hesap_kodu=cari_hesap.hesap_kodu, taraf=cari_taraf,
        islem_tutari=cari_pb, islem_pb=pb, islem_kuru=kur, aciklama=cari.unvan,
        tl_override=cari_tl))

    return yevmiye_satirlari


def _aciklama(tip, cari, fatura_no):
    return buyuk_harf_tr(f"{tip.ad} - {cari.unvan}" + (f" - {fatura_no}" if fatura_no else ""))


def _kartlari_yenile(fatura, kullanici):
    """Faturanın (silinmiş kalemler dahil) kart hesaplarındaki kart maliyetlerini hesap bakiyesine eşitler."""
    for kod in set(fatura.satirlar.values_list("hesap_id", flat=True)):
        if kod and duran_hesap.varlik_hesabi_mi(kod) and not duran_hesap.proje_hesabi_mi(kod):
            dv_servis.kart_maliyetini_yenile(kod, kullanici=kullanici)


def asiri_cevrim_uyarilari(fatura) -> list:
    """Faturanın stok satırlarında aşırı birim çevrimi (bkz. core.services.birim_cevrim) — stoğa FATURA satırından girecekse (irsaliyeli değil, depo var) açık uyarı metinleri.
    Faturada üretim miktarı alanı olmadığından ENGEL değil UYARI (irsaliyeli faturada stoğu irsaliye yazdı; uyarı gerekmez)."""
    from core.services import birim_cevrim
    if not fatura.depo_id or irsaliyeden_mi(fatura):
        return []
    return [f"{s.stok.kod} {s.stok.ad}: {birim_cevrim.aciklama(s.stok, s.miktar)} stoğa girdi — birim doğru mu? Değilse faturayı düzeltin."
            for s in fatura.satirlar.filter(silindi=False, stok__isnull=False).select_related("stok__uretim_birimi", "stok__fatura_birimi", "stok__kategori")
            if not hizmet_mi(s.stok) and s.stok_miktar is None and birim_cevrim.asiri_mi(s.stok)]


def _hizmetsiz_depo(hazir, depo):
    """Faturada stok kalemi VAR ve hepsi hizmet kartıysa depo YOK SAYILIR (None). Karışık faturada depo diğer (stoklu) kalemler için geçerlidir."""
    stoklar = [h[0] for h in hazir if h[0] is not None]
    if depo is not None and stoklar and all(hizmet_mi(s) for s in stoklar):
        return None
    return depo


def kalem_etkin_varyant_id(k):
    """İrsaliye kaleminin GERÇEK varyantı: kalemde NULL "kartın varsayılanı" demektir (varyant verilmeyen satır/kalem standart yazılır — bkz. ``_kalem_varyanti``);
    stok hareketi bunu yazılırken çözmüştür → önce kalemin kendi varyantı, yoksa hareketinki, yoksa kartın varsayılanı. Varyantsız kartta None."""
    if not k.stok.varyantli:
        return None
    if k.varyant_id:
        return k.varyant_id
    h = StokHareket.objects.filter(teklif_siparis_kalem=k, silindi=False, varyant__isnull=False).values_list("varyant_id", flat=True).first()
    return h or k.stok.varsayilan_varyant_id


def satir_etkin_varyant_id(satir):
    """FaturaSatir'ın GERÇEK varyantı (Düzenle ekranı ön-doldurma + 'değişmedi' imzası): satırda NULL ise bağlı irsaliye kaleminin, o da yoksa kartın varsayılanı.
    Böylece sayfa JS'inin boş alana yazdığı varsayılan varyant, kaydedilmiş NULL ile 'farklı' sayılmaz. Varyantsız kart/stoksuz satırda None."""
    if satir.stok_id is None or not satir.stok.varyantli:
        return satir.varyant_id
    if satir.varyant_id:
        return satir.varyant_id
    if satir.irsaliye_kalem_id:
        v = kalem_etkin_varyant_id(satir.irsaliye_kalem)
        if v:
            return v
    return satir.stok.varsayilan_varyant_id


def _varyant_degisti_mi(kalem, form_varyanti) -> bool:
    """İrsaliyeye bağlı satırda forma gelen varyant (çözülmüş StokVaryant ya da None) kalemin gerçek varyantından FARKLI mı?
    Her iki taraf da NULL = 'kartın varsayılanı' anlamıyla karşılaştırılır; forma boş gelmesi (JS'siz POST) değişiklik talebi sayılmaz."""
    if form_varyanti is None:
        return kalem.varyant_id is not None          # boş gönderim: kalem varsayılan (NULL) ise değişiklik yok; özel varyantlı kalemde eskisi gibi reddedilir
    return form_varyanti.pk != kalem_etkin_varyant_id(kalem)


def _irsaliye_baglarini_dogrula(satirlar, hazir, fatura_pk):
    """Satırdaki irsaliye bağı (``irsaliye_kalem_id``): yalnız BU faturaya bağlı (silinmemiş) bir irsaliyenin kalemi olabilir; stok ve varyant kilitlidir
    (kalemle aynı olmalı — miktar/fiyat/KDV serbest); aynı kaleme birden çok satır bağlanamaz. ``hazir`` = ``satirlar`` ile aynı sırada çözülmüş satırlar."""
    gorulen = set()
    for i, (g, h) in enumerate(zip(satirlar, hazir), start=1):
        kid = g.get("irsaliye_kalem_id")
        if not kid:
            continue
        k = TeklifSiparisKalem.objects.filter(pk=kid, silindi=False).select_related("teklif_siparis", "stok").first()
        if (k is None or fatura_pk is None or k.teklif_siparis.silindi or k.teklif_siparis.fatura_id != fatura_pk
                or k.teklif_siparis.belge_tur != TeklifSiparis.BelgeTur.IRSALIYE):
            raise FaturaHatasi(f"Satır {i}: irsaliye bağı geçersiz (kalem bu faturanın irsaliyesine ait değil).")
        if h[0] is None or h[0].pk != k.stok_id:
            raise FaturaHatasi(f"Satır {i}: irsaliyeye bağlı satırda stok değiştirilemez ({k.teklif_siparis.belge_no}).")
        if _varyant_degisti_mi(k, h[8]):
            raise FaturaHatasi(f"Satır {i}: irsaliyeye bağlı satırda varyant değiştirilemez ({k.teklif_siparis.belge_no}).")
        if k.pk in gorulen:
            raise FaturaHatasi(f"Satır {i}: aynı irsaliye kalemine ({k.teklif_siparis.belge_no}) birden çok satır bağlanamaz.")
        gorulen.add(k.pk)


def _satirlari_yaz(fatura, hazir, kullanici, girdiler=None):
    for idx, (stok, hesap, miktar, birim, kdv, tevkifat, proje, demirbas, varyant, stok_miktar) in enumerate(hazir):
        donem = getattr(hesap, "_donem", None) or {}       # dönemsel gider: gider hesabı + dönem (bkz. _donemsel_satir_coz)
        kalem_id = (girdiler[idx].get("irsaliye_kalem_id") or None) if girdiler is not None and idx < len(girdiler) else None
        satir = FaturaSatir.objects.create(
            fatura=fatura, stok=stok, varyant=varyant, hesap=hesap, miktar=miktar, birim_fiyat=birim, kdv=kdv,
            tevkifat=tevkifat, yatirim_projesi=proje, demirbas=demirbas, irsaliye_kalem_id=kalem_id,
            donem_baslangic=donem.get("baslangic"), donem_bitis=donem.get("bitis"), donem_gider=donem.get("gider"),
            donem_aciklama=donem.get("aciklama", ""), stok_miktar=stok_miktar,
            created_by=kullanici, updated_by=kullanici)
        dv_servis.satiri_karta_bagla(satir, kullanici=kullanici)   # kalem = kart / mevcut karta ekle
    _kartlari_yenile(fatura, kullanici)


def _taslak_kur_coz(kur, para_birimi):
    """Taslakta kullanıcının girdiği kur (yalnız döviz faturada anlamlı): saklanır, onayda aynen
    kullanılır. Boş/TRY -> None (onayda sistem atar)."""
    if kur in (None, "") or para_birimi == "TRY":
        return None
    kur = Decimal(str(kur)) if not isinstance(kur, Decimal) else kur
    if kur <= 0:
        raise FaturaHatasi("Kur sıfırdan büyük olmalı.")
    return kur


def _depo_coz(depo_id):
    """depo_id boşsa None (hareket üretilmez); doluysa aktif depoyu çözer."""
    if depo_id in (None, ""):
        return None
    depo = Depo.objects.filter(pk=depo_id, silindi=False).first()
    if depo is None:
        raise FaturaHatasi("Depo bulunamadı.")
    return depo


def _stok_miktari_coz(g, i, stok, *, alis):
    """Satır girdisindeki ``stok_miktar`` (stoğa giren GERÇEK miktar, üretim biriminde — BELGE BAZLI KG + ADET): boşsa None (stok miktar ÷ kart çeviricisi girer).
    Yalnız ALIŞ stok satırında kabul edilir (satışta hata); hizmet kartında ve fatura birimi = stok birimi olan kartta (iki miktar anlamsız) YOK SAYILIR."""
    ham = g.get("stok_miktar")
    if ham in (None, "") or stok is None:
        return None
    if not alis:
        raise FaturaHatasi(f"Satır {i}: 'stoğa giren miktar' yalnız alış faturasında girilebilir.")
    if hizmet_mi(stok) or not birim_cevrim.farkli_birim_mi(stok):
        return None
    return yuvarla(_sayi(ham, f"Satır {i} stoğa giren miktar", pozitif=True), 3)


def _uretim_miktari(stok, miktar, stok_miktar=None):
    """Satırın stoğa girecek/çıkacak miktarı (üretim birimi): ``stok_miktar`` (satırda açıkça girilen gerçek miktar) VARSA o; yoksa fatura birimindeki miktarın çevirici
    karşılığı (bkz. Stok.cevirici)."""
    if stok_miktar is not None:
        return yuvarla(stok_miktar, 3)
    cevirici = stok.cevirici or Decimal("1")
    uretim_miktar = yuvarla(miktar / cevirici, 3)
    if uretim_miktar <= 0:
        raise FaturaHatasi(
            f"{stok.kod}: çevirici ({cevirici}) ile dönüştürülen miktar "
            f"sıfır oluyor; miktarı veya çeviriciyi düzeltin.")
    return uretim_miktar


def _hareket_degerleri(fatura, satir) -> dict:
    """Bir fatura satırının stok hareketine yazılacak MALİYET değerleri (giriş tutarı TL/USD,
    maliyet kaynağı satır, ortalamayla giriş). Hem ilk yazımda (``_hareketleri_yaz``) hem de
    yalnız tutar değişince yerinde güncellemede (``_hareketleri_yerinde_guncelle``) kullanılır."""
    alis = (fatura.tip.yon == FaturaTipi.Yon.ALIS)
    # Ağırlıklı ortalama maliyet: giriş tutarı = fatura satır tutarı (TL, KDV/tevkifat hariç).
    # Alış iadesi (tedarikçiye iade) çıkışı da ortalamayla DEĞİL iade faturasının tutarıyla değerlenir.
    alis_iade = (not alis) and fatura.tip.maliyet_fisi == FaturaTipi.MaliyetFisi.ALIS_IADE
    giris_tl = satir.tutar_tl if (alis or alis_iade) else None
    giris_usd = None
    if giris_tl is not None:
        usd_kuru = fatura.fis.kur_usd if fatura.fis_id else None
        giris_usd = yuvarla(giris_tl / usd_kuru, 2) if usd_kuru else None
    # Satış iadesi tipi: giriş fatura (satış) fiyatıyla DEĞİL o anki ortalama maliyetle değerlenir.
    iade = alis and fatura.tip.maliyet_fisi == FaturaTipi.MaliyetFisi.SATIS_IADE
    if iade:
        giris_tl = giris_usd = None
    return {"giris_tutar_try": giris_tl, "giris_tutar_usd": giris_usd,
            "maliyet_fatura_satir": satir if ((alis and not iade) or alis_iade) else None,
            "giris_ortalama": iade}


def _hareketleri_yaz(fatura, depo, *, kur, kullanici):
    """Fatura kalemleri için stok hareketi: ALIŞ→giriş, SATIŞ→çıkış. Miktar fatura
    biriminden üretim birimine çevrilir (çevirici). Çıkışta eldeki yetmezse engellenir.
    Giriş tutarı = satır tutarı (TL, KDV hariç); bkz. _hareket_degerleri."""
    alis = (fatura.tip.yon == FaturaTipi.Yon.ALIS)
    tur = StokHareket.Tur.GIRIS if alis else StokHareket.Tur.CIKIS
    for satir in fatura.satirlar.filter(silindi=False, stok__isnull=False).select_related("stok__kategori"):
        if hizmet_mi(satir.stok):                     # hizmet kartı: stok hareketi YOK (muhasebe fişi kategori haritasından normal oluşur)
            continue
        uretim_miktar = _uretim_miktari(satir.stok, satir.miktar, satir.stok_miktar)
        try:
            hareket_ekle(
                stok_id=satir.stok_id, depo_id=depo.pk, tarih=fatura.tarih, tur=tur,
                miktar=uretim_miktar, varyant=satir.varyant_id,
                aciklama=_aciklama(fatura.tip, fatura.cari, fatura.fatura_no),
                kaynak=StokHareket.Kaynak.FATURA, fatura_satir=satir, kullanici=kullanici,
                **_hareket_degerleri(fatura, satir))
        except HareketHatasi as e:
            raise FaturaHatasi(str(e))
    _maliyet_fisi_senkronla(fatura, kullanici)


def _hareket_anahtari(stok, miktar, varyant=None, stok_miktar=None):
    return (stok.pk, _uretim_miktari(stok, miktar, stok_miktar), _hareket_varyant_id(stok, varyant))


def _yerinde_eslesme(fatura, *, tip, depo, tarih, hazir):
    """Onaylı fatura güncellemesinde stok hareketleri SİLİNMEDEN yerinde güncellenebilir mi?
    Koşul: tip, depo ve tarih aynı; faturanın aktif hareketleri ile yeni stok kalemleri
    (stok, üretim miktarı) bire bir eşleşiyor — yani yalnız birim fiyat/tutar (ya da kur) değişti.
    Sağlanıyorsa mevcut hareketlerin listesi, değilse None (sil + yeniden yaz yolu)."""
    if (depo is None or tip.pk != fatura.tip_id or depo.pk != fatura.depo_id or tarih != fatura.tarih
            or irsaliyeden_mi(fatura)):
        return None
    eski = list(StokHareket.objects.filter(fatura_satir__fatura=fatura, silindi=False)
                .select_related("stok").order_by("id"))
    if not eski or any(h.depo_id != depo.pk or h.tarih != tarih for h in eski):
        return None
    yeni = [(stok, miktar, varyant, stok_miktar) for stok, _hesap, miktar, _b, _k, _t, _p, _d, varyant, stok_miktar in hazir
            if stok is not None and not hizmet_mi(stok)]
    if len(yeni) != len(eski):
        return None
    try:
        if (sorted(_hareket_anahtari(s, m, v, sm) for s, m, v, sm in yeni)
                != sorted((h.stok_id, h.miktar, h.varyant_id) for h in eski)):
            return None
    except FaturaHatasi:
        return None
    return eski


def _hareketleri_yerinde_guncelle(fatura, eski, *, kullanici):
    """Yalnız tutar değişen onaylı faturada mevcut stok hareketlerini yeni satırlara bağlar ve
    maliyet değerlerini (giriş tutarı vb.) YERİNDE yazar; hareket silinmez (kısmen tüketilmiş
    giriş de düzeltilebilir). Sonra kart baştan hesaplanır: değişen çıkışların zinciri —
    üretim çıktıları + aktarım fişi, sonraki üretimler, satış/numune/sarf fişleri — mevcut
    ``stok_ortalama.yeniden_hesapla`` mantığıyla yerinde güncellenir."""
    from core.services import stok_ortalama
    havuz = {}
    for h in eski:
        havuz.setdefault((h.stok_id, h.miktar, h.varyant_id), []).append(h)
    aciklama = buyuk_harf_tr(_aciklama(fatura.tip, fatura.cari, fatura.fatura_no))
    stoklar = {}
    for satir in fatura.satirlar.filter(silindi=False, stok__isnull=False).select_related("stok__kategori").order_by("id"):
        if hizmet_mi(satir.stok):
            continue
        h = havuz[_hareket_anahtari(satir.stok, satir.miktar, satir.varyant_id, satir.stok_miktar)].pop(0)
        h.fatura_satir, h.aciklama, h.updated_by = satir, aciklama, kullanici
        for alan, deger in _hareket_degerleri(fatura, satir).items():
            setattr(h, alan, deger)
        h.save(update_fields=["fatura_satir", "aciklama", "giris_tutar_try", "giris_tutar_usd",
                              "maliyet_fatura_satir", "giris_ortalama", "updated_by", "updated_at"])
        stoklar[h.stok_id] = h.stok
    for stok in stoklar.values():
        try:
            stok_ortalama.yeniden_hesapla(stok)
        except stok_ortalama.MaliyetHatasi as e:
            raise FaturaHatasi(str(e))
    _maliyet_fisi_senkronla(fatura, kullanici)


def _maliyet_fisi_senkronla(fatura, kullanici=None):
    """Satış (çıkış) / satış iadesi (giriş) maliyet fişi — tip.maliyet_fisi doluysa."""
    if not fatura.tip.maliyet_fisi:
        return
    from core.services import stok_fis
    try:
        stok_fis.satis_senkronla(fatura, kullanici=kullanici)
    except stok_fis.MaliyetHatasi as e:
        raise FaturaHatasi(str(e))


def _irsaliye_girislerini_fiyatla(fatura):
    """İrsaliyeli faturada maliyeti FATURA belirler (bkz. core.services.stok_ortalama)."""
    from core.services import stok_ortalama
    try:
        stok_ortalama.irsaliye_girislerini_fiyatla(fatura)
    except stok_ortalama.MaliyetHatasi as e:
        raise FaturaHatasi(str(e))


def _irsaliye_girislerini_fiyatsiz_yap(fatura):
    """Fatura silinirken irsaliye girişlerinin maliyetini fatura belirlemişti; geri al: giriş irsaliye KALEMİNİN birim fiyatına döner (kalem fiyatı 0 ise fiyatsız)."""
    from core.models import Stok
    from core.services import stok_ortalama
    for stok in Stok.objects.filter(pk__in=stok_ortalama.irsaliye_girislerini_kalem_fiyatina_dondur(fatura)):
        try:
            stok_ortalama.yeniden_hesapla(stok)
        except stok_ortalama.MaliyetHatasi as e:
            raise FaturaHatasi(str(e))


def _hareketleri_iptal(fatura, *, kullanici):
    """Faturaya bağlı silinmemiş stok hareketlerini tek tek geri alır (hareket_sil
    üzerinden — ham toplu .update() DEĞİL, çünkü bir girişin maliyeti üretimde/satışta
    zaten tüketilmişse hareket_sil bunu tespit edip engelliyor; bkz. İrsaliye iptalindeki
    aynı desen, core/services/teklif_siparis.py)."""
    for hareket in StokHareket.objects.filter(fatura_satir__fatura=fatura, silindi=False):
        try:
            hareket_sil(hareket, kullanici=kullanici)
        except HareketHatasi as e:
            raise FaturaHatasi(str(e))


def _fatura_hareket_ciftleri(fatura):
    """Faturanın aktif stok hareketlerinin (stok_id, depo_id) kümesi."""
    return set(StokHareket.objects.filter(
        fatura_satir__fatura=fatura, silindi=False).values_list("stok_id", "depo_id"))


def _negatif_eldeki_dogrula(ciftler):
    """Verilen (stok_id, depo_id) çiftlerinde eldeki negatife düştüyse hata. Bir alış
    faturası, malı satıldıktan sonra aşağı düzenlenince eldekinin eksiye düşmesini engeller
    (giriş `hareket_ekle`'de kontrol edilmez; bu güncelleme-sonrası backstop o açığı kapatır)."""
    for stok_id, depo_id in ciftler:
        if eldeki_miktar(stok_id, depo_id) < 0:
            raise FaturaHatasi(
                "Bu güncelleme bir stok+depoda eldeki miktarı negatife düşürüyor; "
                "önce o stoğun bağlı çıkış/satış hareketlerini düzeltin.")


@transaction.atomic
def fatura_taslak_olustur(*, cari_id, tarih, satirlar, tip_id=None, yon=None, fatura_no="",
                          para_birimi="TRY", depo_id=None, aciklama="", vade_tarihi=None,
                          sahsi_alis=False, sahsi_ortak_id=None, gv_stopaj_orani=None,
                          kullanici=None, kur=None, faturasiz=False, mukerrer_onayli=False, vade_plani=None) -> Fatura:
    """Faturayı TASLAK olarak oluşturur — fiş/stok hareketi ÜRETMEZ (bkz. fatura_onayla). ``vade_plani``: [{"vade", "tutar"}] (None = plan yok).
    tip_id verilirse yön ondan türetilir; verilmezse `yon` zorunludur (İrsaliye'den otomatik
    açılan, tipi henüz bilinmeyen taslaklar için). ``sahsi_alis``/``sahsi_ortak_id``: Ortak
    adına şahsi alış — yalnız alış-gider faturasında; kalemlerin hesabı ortak hesabına
    sabitlenir (bkz. _hazirla_taslak/_satir_coz)."""
    tip = FaturaTipi.objects.filter(pk=tip_id, silindi=False).first() if tip_id else None
    gider = bool(tip and tip.gider)
    if sahsi_alis and not sahsi_ortak_id:
        raise FaturaHatasi("Ortak adına şahsi alış için bir ortak hesabı seçin.")
    if sahsi_alis and not gider:
        raise FaturaHatasi("Ortak adına şahsi alış yalnız alış-gider faturasında kullanılabilir.")
    sahsi_ortak = _ortak_hesabi_coz(sahsi_ortak_id) if sahsi_alis else None
    satis = bool(tip and tip.yon == FaturaTipi.Yon.SATIS) or (tip is None and yon == FaturaTipi.Yon.SATIS)
    karma = karma_alis_tipi_mi(tip) or (tip is None and yon == FaturaTipi.Yon.ALIS)          # tipi henüz bilinmeyen ALIŞ taslağı: hesap satırı kabul, onayda tipe göre doğrulanır
    cari, pb, hazir = _hazirla_taslak(
        cari_id=cari_id, satirlar=satirlar, para_birimi=para_birimi, gider=gider, satis=satis,
        sahsi_ortak_id=(sahsi_ortak.pk if sahsi_ortak else None), kullanici=kullanici, tarih=tarih, fatura_no=fatura_no,
        ihracat=ihracat_tipi_mi(tip), karma=karma)
    if tip is not None:
        cozulen_yon = tip.yon
    elif yon in FaturaTipi.Yon.values:
        cozulen_yon = yon
    else:
        raise FaturaHatasi("Fatura yönü belirlenemedi.")
    if gider and cozulen_yon != FaturaTipi.Yon.ALIS:
        raise FaturaHatasi("Gider faturası yalnız alış yönünde olabilir.")
    if sahsi_ortak is not None and cozulen_yon != FaturaTipi.Yon.ALIS:
        raise FaturaHatasi("Ortak adına şahsi alış yalnız alış yönünde olabilir.")
    depo = None if (gider or (tip and tip.yalniz_kdv)) else _hizmetsiz_depo(hazir, _depo_coz(depo_id))   # gider / yalnız KDV faturasında depo/stok hareketi yok; yalnız hizmet kalemi varsa depo yok sayılır
    _hazir_depo_kontrol(tip, hazir, depo)                                                             # karma ALIŞ: stok + hesap birlikteyse depo zorunlu
    fatura_no = (fatura_no or "").strip()
    if not mukerrer_onayli:                                       # kullanıcı "yine de kaydet" dediyse (form onayı) mükerrer kontrolü atlanır
        _mukerrer_alis_kontrol(cari=cari, fatura_no=fatura_no, yon=cozulen_yon)
    # Sunucu tarafı yedek: vade boş + carinin ödeme koşulu tanımlıysa otomatik hesapla
    # (ön yüz JS'i zaten doldurur; bu yalnız JS çalışmadıysa/atlandıysa devreye girer).
    if vade_tarihi is None:
        vade_tarihi = vade_hesapla(cari, tarih)
    fatura = Fatura.objects.create(
        tip=tip, yon=cozulen_yon, durum=Fatura.Durum.TASLAK, cari=cari, tarih=tarih,
        fatura_no=fatura_no, faturasiz=bool(faturasiz) and not fatura_no, para_birimi=pb, kur=1, fis=None, depo=depo,
        aciklama=(aciklama or "").strip(), vade_tarihi=vade_tarihi,
        sahsi_alis=bool(sahsi_ortak), sahsi_ortak=sahsi_ortak,
        gv_stopaj_orani=_stopaj_orani_coz(tip, gv_stopaj_orani),
        taslak_kur=_taslak_kur_coz(kur, pb),
        created_by=kullanici, updated_by=kullanici)
    _satirlari_yaz(fatura, hazir, kullanici)
    vade_plani_yaz(fatura, vade_plani, kullanici)
    return fatura


def vade_plani_yaz(fatura, vade_plani, kullanici=None) -> None:
    """``vade_plani`` None → plana dokunulmaz; liste (boş dahil) → doğrulanıp yazılır/kaldırılır (toplam = ödenecek tutar). Kural ihlali FaturaHatasi (atomik blok geri alınır)."""
    if vade_plani is None:
        return
    try:
        fatura_vade_plani.ayarla(fatura, vade_plani, kullanici)
    except fatura_vade_plani.VadePlaniHatasi as e:
        raise FaturaHatasi(str(e))


@transaction.atomic
def fatura_onayla(fatura: Fatura, kullanici=None, kur_override=None) -> Fatura:
    """TASLAK → ONAYLI: muhasebe haritasını (tip artık zorunlu) çözer, dengeli yevmiye
    fişini üretir ve — bu fatura bir İRSALİYE'den doğmadıysa (o zaten stokladı, çifte
    sayım olmasın) — depo verilmişse stok hareketlerini yazar. İdempotent (zaten onaylıysa
    sessiz). ``kur_override`` doluysa (kullanıcı Fatura formunda elle girdi/değiştirdi)
    carinin kur_tipi'ne göre otomatik hesaplama YERİNE doğrudan kullanılır."""
    if fatura.silindi:
        raise FaturaHatasi("İptal edilmiş fatura onaylanamaz.")
    if fatura.durum == Fatura.Durum.ONAYLI:
        return fatura
    kur_override = kur_override or fatura.taslak_kur          # taslakta elle girilen kur korunur
    if fatura.tip_id is None:
        raise FaturaHatasi("Fatura tipi seçilmeden onaylanamaz.")
    if fatura.tip.yon != fatura.yon:
        raise FaturaHatasi("Fatura tipi, faturanın yönüyle uyuşmuyor.")
    tip, cari = fatura.tip, fatura.cari
    _irsaliyeli_satis_tip_kontrol(fatura, tip)
    kur = (Decimal("1") if fatura.para_birimi == "TRY"
          else (kur_override or _kur_coz(fatura.para_birimi, fatura.tarih, cari=cari)))
    yevmiye_satirlari = _muhasebe_satirlari(fatura, tip, cari, fatura.para_birimi, kur)
    if karma_alis_tipi_mi(tip):                                   # taslakta tip bilinmiyordu olabilir: karma + stok varsa depo şart (irsaliyeli hariç)
        satir_say = list(fatura.satirlar.filter(silindi=False).select_related("stok__kategori"))
        _karma_depo_kontrol(tip, stoklu=any(x.stok_id and not hizmet_mi(x.stok) for x in satir_say), hesapli=any(x.hesap_id for x in satir_say),
                            depo=fatura.depo, irsaliyeli=irsaliyeden_mi(fatura))
    try:
        fis = fis_olustur(tarih=fatura.tarih, satirlar=yevmiye_satirlari,
                          aciklama=_aciklama(tip, cari, fatura.fatura_no), kur_usd=None,
                          kaynak=YevmiyeFisi.Kaynak.FATURA, kullanici=kullanici)
    except YevmiyeHatasi as e:
        raise FaturaHatasi(str(e))
    fatura.fis, fatura.kur, fatura.durum = fis, kur, Fatura.Durum.ONAYLI
    fatura.updated_by = kullanici
    fatura.save(update_fields=["fis", "kur", "durum", "updated_by", "updated_at"])
    _demirbas_satildi_yaz(fatura, kullanici)
    _kartlari_yenile(fatura, kullanici)
    _donemsel_senkronla(fatura, kullanici)
    if irsaliyeden_mi(fatura):
        if not irsaliyeli_satis_mi(fatura):                      # satışta stok çıkışı + maliyet fişi irsaliyede yazıldı: burada stok/maliyet YOK
            _irsaliye_girislerini_fiyatla(fatura)
    elif fatura.depo_id:
        _hareketleri_yaz(fatura, fatura.depo, kur=kur, kullanici=kullanici)
    from core.services import fason_donus
    fason_donus.fatura_degisti(fatura)                  # bağlı fason dönüşlerin fason bedeli 'tahmini'likten çıkar
    return fatura


@transaction.atomic
def fatura_olustur(*, tip_id, cari_id, tarih, satirlar, fatura_no="",
                   para_birimi="TRY", depo_id=None, aciklama="", vade_tarihi=None,
                   sahsi_alis=False, sahsi_ortak_id=None, gv_stopaj_orani=None,
                   kullanici=None, kur=None, faturasiz=False, mukerrer_onayli=False, vade_plani=None) -> Fatura:
    """Kolaylık sarmalayıcısı: taslak oluşturur ve tip zaten bilindiği için HEMEN onaylar —
    tek atomik blok, onaylama başarısız olursa (eksik harita/kur/vb.) taslak da geri alınır
    (eskisi gibi tam atomik: ya hepsi ya hiçbiri). Tip'in önceden bilinmediği tek durum —
    İrsaliye'den otomatik açılan taslak — bunun yerine doğrudan fatura_taslak_olustur kullanır.
    ``kur`` doluysa (Fatura formunda elle girildi/değiştirildi) otomatik hesaplama YERİNE
    doğrudan kullanılır."""
    fatura = fatura_taslak_olustur(
        cari_id=cari_id, tarih=tarih, satirlar=satirlar, tip_id=tip_id,
        fatura_no=fatura_no, para_birimi=para_birimi, depo_id=depo_id,
        aciklama=aciklama, vade_tarihi=vade_tarihi, sahsi_alis=sahsi_alis,
        sahsi_ortak_id=sahsi_ortak_id, gv_stopaj_orani=gv_stopaj_orani, kullanici=kullanici,
        faturasiz=faturasiz, mukerrer_onayli=mukerrer_onayli, vade_plani=vade_plani)
    return fatura_onayla(fatura, kullanici=kullanici, kur_override=kur)


def _uretim_siparisi_kilidi(fatura: Fatura, *, depo_id, satirlar) -> None:
    """Üretim siparişine (ÜS) bağlı satış faturasında depo / stok / miktar değiştiren düzenleme engellenir: ÜS'nin sevk düşümü (``sevk_dusen``) ve kapanışı
    bu bilgiye dayanır. Faturayı silip yeniden kesmek gerekir. Fiyat, tarih, açıklama vb. serbesttir. İptal edilmiş ÜS engel değildir."""
    if not TeklifSiparis.objects.filter(fatura=fatura, uretim_emirleri__silindi=False, uretim_emirleri__durum__in=["ACIK", "KAPALI"]).exists():
        return
    yeni = {}
    for i, g in enumerate(satirlar, 1):
        if g.get("stok_id"):
            yeni[int(g["stok_id"])] = yeni.get(int(g["stok_id"]), Decimal("0")) + _sayi(g.get("miktar"), f"Satır {i} miktar", pozitif=True)
    eski = {}
    for sat in fatura.satirlar.filter(silindi=False, stok__isnull=False):
        eski[sat.stok_id] = eski.get(sat.stok_id, Decimal("0")) + sat.miktar
    if (fatura.depo_id or None) != (int(depo_id) if depo_id not in (None, "") else None) or yeni != eski:
        raise FaturaHatasi("Bu fatura bir üretim siparişine bağlı; depo, stok ve miktar değiştirilemez. Faturayı silip yeniden kesin.")


# ---------------------------------------------------------------- değişmediyse fişe dokunma (2026-10-15)
def _kayit_satir_imzasi(s, *, sahsi):
    """Kayıtlı FaturaSatir'ın imzası — Düzenle formunun ön-doldurduğu değerlerle AYNI anahtarlar (bkz. ``_girdi_satir_imzasi``)."""
    from core.services import varyant as varyant_servis
    if s.donem_baslangic:                                  # dönemsel gider: kalem hesabı = faturaya özel 180.xx; gider hesabı + dönem ayrı alanlarda
        return (None, s.donem_gider_id, None, None, s.kdv_id, s.tevkifat_id, s.miktar, s.birim_fiyat, None,
                s.hesap_id, s.donem_baslangic, s.donem_bitis, (s.donem_aciklama or "").strip(), None)
    hesap = None if (sahsi or s.stok_id or s.demirbas_id) else s.hesap_id
    return (s.stok_id, hesap, s.demirbas_id, s.yatirim_projesi_id, s.kdv_id, s.tevkifat_id, s.miktar, s.birim_fiyat,
            varyant_servis.secim_degeri(satir_etkin_varyant_id(s)) or None, None, None, None, None, s.stok_miktar)


def _girdi_satir_imzasi(g, i, tip, *, sahsi):
    """Form girdisi satırının imzası; ``_satir_coz`` ile aynı çözümleme (KDV/tevkifat varsayılanları) ama DOĞRULAMASIZ. Çözülemezse None."""
    if g.get("donemsel"):                                  # dönemsel gider: 180 hesabı formda gizli alanla taşınır (düzenlemede mevcut hesap korunur); yoksa (yeni açılacak) → değişmiş sayılır
        if not g.get("donem_hesap_id") or not g.get("hesap_id"):
            return None
        try:
            tevkifat = _tevkifat_coz(g, i)
            miktar = _sayi(g.get("miktar"), f"Satır {i} miktar", pozitif=True)
            birim = _sayi(g.get("birim_fiyat"), f"Satır {i} birim fiyat")
        except FaturaHatasi:
            return None
        kdv = KdvOrani.objects.filter(pk=g["kdv_id"], silindi=False).first() if g.get("kdv_id") else None
        return (None, g["hesap_id"], None, None, kdv.pk if kdv is not None else None, tevkifat.pk if tevkifat is not None else None, miktar, birim, None,
                g["donem_hesap_id"], g.get("donem_baslangic"), g.get("donem_bitis"), (g.get("donem_aciklama") or "").strip()[:200], None)
    stok = None
    if g.get("stok_id"):
        stok = Stok.objects.filter(pk=g["stok_id"], silindi=False).select_related("kdv", "tevkifat").first()
        if stok is None:
            return None
    dv_id = g["demirbas_id"] if g.get("demirbas_id") else None
    try:
        tevkifat = _tevkifat_coz(g, i, stok_varsayilani=(stok.tevkifat if stok is not None else None))
        if stok is not None:
            kdv = _stok_kdv_coz(g, i, stok, ihracat=ihracat_tipi_mi(tip))
        else:
            kdv = KdvOrani.objects.filter(pk=g["kdv_id"], silindi=False).first() if g.get("kdv_id") else None
            if g.get("kdv_id") and kdv is None:
                return None
        miktar = _sayi(g.get("miktar"), f"Satır {i} miktar", pozitif=True)
        birim = _sayi(g.get("birim_fiyat"), f"Satır {i} birim fiyat")
        stok_miktar = _stok_miktari_coz(g, i, stok, alis=(tip.yon == FaturaTipi.Yon.ALIS))
    except FaturaHatasi:
        return None
    if dv_id is not None:
        miktar = Decimal("1")
    hesap = None if (sahsi or stok is not None or dv_id is not None) else (g["hesap_id"] if g.get("hesap_id") else None)       # hesap pk'si hesap kodudur (metin)
    proje = g["yatirim_projesi_id"] if (g.get("yatirim_projesi_id") and stok is None and dv_id is None) else None
    return (stok.pk if stok is not None else None, hesap, dv_id, proje, kdv.pk if kdv is not None else None,
            tevkifat.pk if tevkifat is not None else None, miktar, birim, (g.get("varyant") or None), None, None, None, None, stok_miktar)


def fis_girdileri_ayni_mi(fatura, *, tip_id, cari_id, tarih, satirlar, para_birimi, kur, depo_id, sahsi_ortak_id, gv_stopaj_orani, fatura_no=None) -> bool:
    """ONAYLI faturada formdan gelen FİŞİ/STOĞU/KUR FARKINI etkileyen girdiler kayıtlı olanla AYNI mı?

    İmza = tip, cari, tarih, para birimi, kur (döviz), depo, GV stopajı, şahsi alış ortak hesabı + her kalemin
    (stok, hesap, demirbaş, proje, KDV, tevkifat, miktar, birim fiyat, varyant). Sıra önemsizdir. Fatura no, vade, açıklama,
    faturasız işareti ve ekler imzada YOK (fişi etkilemez). Dönemsel giderde (180.xx hesabı + dönem alanları imzada) fatura no değişirse (hesap adı/dağıtım fişi metni etkilenir)
    ve çözülemeyen herhangi bir girdi → False (tam yeniden yazma yoluna düşer; bugünkü davranış). Bu fonksiyon HİÇBİR ŞEY YAZMAZ ve doğrulama hatası fırlatmaz."""
    tip = FaturaTipi.objects.filter(pk=tip_id, silindi=False).first() if tip_id else None
    if tip is None or fatura.tip_id != tip.pk or not cari_id or str(fatura.cari_id) != str(cari_id) or fatura.tarih != tarih:
        return False
    pb = (para_birimi or "TRY").strip().upper()
    if pb != fatura.para_birimi:
        return False
    if pb != "TRY" and (kur in (None, "") or yuvarla(_sayi(kur, "kur"), 6) != yuvarla(fatura.kur, 6)):
        return False
    sahsi_kayit = fatura.sahsi_ortak_id if fatura.sahsi_alis else None
    if (str(sahsi_ortak_id) if sahsi_ortak_id else None) != (str(sahsi_kayit) if sahsi_kayit else None):
        return False
    try:
        if _stopaj_orani_coz(tip, gv_stopaj_orani) != fatura.gv_stopaj_orani:
            return False
    except FaturaHatasi:
        return False
    depo_girdi = None if (tip.gider or tip.yalniz_kdv) else (str(depo_id) if depo_id not in (None, "") else None)
    if depo_girdi != (str(fatura.depo_id) if fatura.depo_id else None):
        return False
    kayit = list(fatura.satirlar.filter(silindi=False).select_related("stok", "irsaliye_kalem__stok"))
    if len(kayit) != len(satirlar):
        return False
    if fatura_no is not None and (fatura_no or "").strip() != fatura.fatura_no and any(s.donem_baslangic for s in kayit):
        return False
    sahsi = sahsi_kayit is not None
    girdi = [_girdi_satir_imzasi(g, i, tip, sahsi=sahsi) for i, g in enumerate(satirlar, 1)]
    if any(x is None for x in girdi):
        return False
    anahtar = lambda t: tuple("" if x is None else (format(x.normalize(), "f") if isinstance(x, Decimal) else str(x)) for x in t)       # Decimal: 1 ile 1.000 aynı
    return sorted(map(anahtar, girdi)) == sorted(anahtar(_kayit_satir_imzasi(s, sahsi=sahsi)) for s in kayit)


def _basligi_guncelle(fatura, *, fatura_no, aciklama, vade_tarihi, faturasiz, mukerrer_onayli, kullanici):
    """Fişi etkileyen girdi DEĞİŞMEDİYSE: yalnız fatura başlığı (fatura no, vade, açıklama, faturasız) güncellenir.
    Fiş satırları, fatura kalemleri, stok hareketleri, kur farkı satırları ve demirbaş/dönemsel kayıtları YENİDEN ÜRETİLMEZ; proje/kart doğrulaması çalışmaz.
    Fatura no değiştiyse fiş BAŞLIK açıklaması (``_aciklama``), stok hareketi açıklama metni ve (satış tiplerinde) maliyet fişinin başlık metni de aynı no ile yenilenir
    (satır tutar/hesaplarına KESİNLİKLE dokunulmaz)."""
    fatura_no = (fatura_no or "").strip()
    if not mukerrer_onayli:
        _mukerrer_alis_kontrol(cari=fatura.cari, fatura_no=fatura_no, yon=fatura.tip.yon, haric_pk=fatura.pk)
    no_degisti = fatura_no != fatura.fatura_no
    fatura.fatura_no = fatura_no
    fatura.faturasiz = bool(faturasiz) and not fatura_no
    fatura.aciklama = (aciklama or "").strip()
    fatura.vade_tarihi = vade_tarihi
    fatura.updated_by = kullanici
    fatura.save(update_fields=["fatura_no", "faturasiz", "aciklama", "vade_tarihi", "updated_by", "updated_at"])
    if no_degisti:
        ack = buyuk_harf_tr(_aciklama(fatura.tip, fatura.cari, fatura_no))
        fis = fatura.fis
        fis.aciklama, fis.updated_by = ack, kullanici
        fis.save(update_fields=["aciklama", "updated_by", "updated_at"])
        StokHareket.objects.filter(fatura_satir__fatura=fatura, silindi=False).update(aciklama=ack)
        if fatura.tip.maliyet_fisi:
            from core.services import stok_fis
            stok_fis.satis_fisi_aciklamasi_yenile(fatura, kullanici=kullanici)               # satış / satış iadesi maliyet fişi: yalnız başlık metni
    return fatura


@transaction.atomic
def fatura_guncelle(fatura: Fatura, *, vade_plani=None, **kw) -> Fatura:
    """Faturayı günceller (gövde: ``_fatura_guncelle``) + ``vade_plani`` verildiyse (liste; boş = planı kaldır) kalemler yazıldıktan SONRA doğrulayıp yazar. None = plana dokunulmaz."""
    sonuc = _fatura_guncelle(fatura, **kw)
    vade_plani_yaz(sonuc, vade_plani, kw.get("kullanici"))
    return sonuc


@transaction.atomic
def _fatura_guncelle(fatura: Fatura, *, tip_id=None, cari_id, tarih, satirlar,
                    fatura_no="", para_birimi="TRY", depo_id=None, aciklama="",
                    vade_tarihi=None, sahsi_alis=False, sahsi_ortak_id=None,
                    gv_stopaj_orani=None, kullanici=None, kur=None, faturasiz=False, mukerrer_onayli=False) -> Fatura:
    """Faturayı günceller. TASLAK ise hafif düzenleme (fiş/hareket yok — tip dahil her şey
    serbestçe değişebilir). ONAYLI ise bugünkü mevcut davranış AYNEN (bağlı fiş+stok
    hareketleri de reverse+rewrite edilir); yalnız koşul `fis_id`'den `durum`'a çevrilir.
    İSTİSNA (2026-10-15): fişi etkileyen girdiler kayıtlıyla AYNIYSA (``fis_girdileri_ayni_mi``) fişe/kalemlere/stoğa/kur farkına dokunulmaz,
    yalnız başlık güncellenir (``_basligi_guncelle``).
    ``vade_tarihi`` burada OTOMATİK HESAPLANMAZ (bkz. fatura_taslak_olustur) — boş gelirse
    boş kalır; mevcut faturalar düzenlenirken beklenmedik bir vade yazılmasın diye kasıtlı.
    ``sahsi_alis``/``sahsi_ortak_id``: Ortak adına şahsi alış — sonradan kaldırılırsa (False/
    None gelirse) fiş normal alış-gider fişine döner (bkz. _hazirla/_muhasebe_satirlari)."""
    from django.utils import timezone
    if fatura.silindi:
        raise FaturaHatasi("Silinmiş fatura düzenlenemez.")
    if sahsi_alis and not sahsi_ortak_id:
        raise FaturaHatasi("Ortak adına şahsi alış için bir ortak hesabı seçin.")
    sahsi_ortak = _ortak_hesabi_coz(sahsi_ortak_id) if sahsi_alis else None
    _uretim_siparisi_kilidi(fatura, depo_id=depo_id, satirlar=satirlar)

    if fatura.durum == Fatura.Durum.TASLAK:
        tip = FaturaTipi.objects.filter(pk=tip_id, silindi=False).first() if tip_id else None
        gider = bool(tip and tip.gider)
        if sahsi_ortak is not None and not gider:
            raise FaturaHatasi("Ortak adına şahsi alış yalnız alış-gider faturasında kullanılabilir.")
        cozulen_yon = tip.yon if tip is not None else fatura.yon
        karma = karma_alis_tipi_mi(tip) or (tip is None and cozulen_yon == FaturaTipi.Yon.ALIS)
        cari, pb, hazir = _hazirla_taslak(
            cari_id=cari_id, satirlar=satirlar, para_birimi=para_birimi, gider=gider,
            satis=(cozulen_yon == FaturaTipi.Yon.SATIS), fatura_pk=fatura.pk,
            sahsi_ortak_id=(sahsi_ortak.pk if sahsi_ortak else None), kullanici=kullanici, tarih=tarih, fatura_no=fatura_no,
            ihracat=ihracat_tipi_mi(tip), karma=karma)
        if gider and cozulen_yon != FaturaTipi.Yon.ALIS:
            raise FaturaHatasi("Gider faturası yalnız alış yönünde olabilir.")
        depo = None if (gider or (tip and tip.yalniz_kdv)) else _hizmetsiz_depo(hazir, _depo_coz(depo_id))
        _hazir_depo_kontrol(tip, hazir, depo, irsaliyeli=irsaliyeden_mi(fatura))
        fatura_no = (fatura_no or "").strip()
        if not mukerrer_onayli:
            _mukerrer_alis_kontrol(cari=cari, fatura_no=fatura_no, yon=cozulen_yon,
                                   haric_pk=fatura.pk)
        fatura.satirlar.filter(silindi=False).update(
            silindi=True, silindi_at=timezone.now(), updated_by=kullanici)
        fatura.tip, fatura.yon, fatura.cari, fatura.tarih = tip, cozulen_yon, cari, tarih
        fatura.fatura_no, fatura.para_birimi, fatura.depo = fatura_no, pb, depo
        fatura.faturasiz = bool(faturasiz) and not fatura_no
        fatura.aciklama = (aciklama or "").strip()
        fatura.vade_tarihi = vade_tarihi
        fatura.sahsi_alis, fatura.sahsi_ortak = bool(sahsi_ortak), sahsi_ortak
        fatura.gv_stopaj_orani = _stopaj_orani_coz(tip, gv_stopaj_orani)
        fatura.taslak_kur = _taslak_kur_coz(kur, pb)
        fatura.updated_by = kullanici
        fatura.save(update_fields=["tip", "yon", "cari", "tarih", "fatura_no", "faturasiz", "para_birimi",
                                   "depo", "aciklama", "vade_tarihi", "sahsi_alis", "sahsi_ortak",
                                   "gv_stopaj_orani", "taslak_kur", "updated_by", "updated_at"])
        _satirlari_yaz(fatura, hazir, kullanici, girdiler=satirlar)
        return fatura

    # ONAYLI — bugünkü mevcut mantık aynen.
    if fatura.fis_id is None or fatura.fis.silindi:
        raise FaturaHatasi("Faturanın aktif yevmiye fişi yok; düzenlenemez.")
    # Fişi etkileyen girdi (kalemler, tarih, tip, cari, PB, kur, depo, stopaj, ortak) DEĞİŞMEDİYSE fişe/stoğa/kur farkına dokunulmaz; yalnız başlık güncellenir.
    if (fis_girdileri_ayni_mi(fatura, tip_id=tip_id, cari_id=cari_id, tarih=tarih, satirlar=satirlar, para_birimi=para_birimi, kur=kur,
                                      depo_id=depo_id, sahsi_ortak_id=(sahsi_ortak.pk if sahsi_ortak else None), gv_stopaj_orani=gv_stopaj_orani, fatura_no=fatura_no)):
        return _basligi_guncelle(fatura, fatura_no=fatura_no, aciklama=aciklama, vade_tarihi=vade_tarihi, faturasiz=faturasiz,
                                 mukerrer_onayli=mukerrer_onayli, kullanici=kullanici)
    tip, cari, pb, kur, yevmiye_satirlari, hazir = _hazirla(
        tip_id=tip_id, cari_id=cari_id, tarih=tarih, satirlar=satirlar,
        para_birimi=para_birimi, kur_override=kur,
        sahsi_ortak_id=(sahsi_ortak.pk if sahsi_ortak else None),
        gv_stopaj_orani=gv_stopaj_orani, fatura_pk=fatura.pk, kullanici=kullanici, fatura_no=fatura_no)
    _irsaliyeli_satis_tip_kontrol(fatura, tip)
    depo = None if (tip.gider or tip.yalniz_kdv) else _hizmetsiz_depo(hazir, _depo_coz(depo_id))    # gider / yalnız KDV faturasında depo yok; yalnız hizmet kalemi varsa depo yok sayılır
    _hazir_depo_kontrol(tip, hazir, depo, irsaliyeli=irsaliyeden_mi(fatura))                          # karma ALIŞ: stok + hesap birlikteyse depo zorunlu (irsaliyeli hariç)
    fatura_no = (fatura_no or "").strip()
    if not mukerrer_onayli:
        _mukerrer_alis_kontrol(cari=cari, fatura_no=fatura_no, yon=tip.yon, haric_pk=fatura.pk)
    try:
        fis_guncelle(fatura.fis, tarih=tarih, satirlar=yevmiye_satirlari,
                     aciklama=_aciklama(tip, cari, fatura_no), kullanici=kullanici)
    except YevmiyeHatasi as e:
        raise FaturaHatasi(str(e))
    # Etkilenen (stok, depo) çiftleri — eski + yeni; güncelleme sonrası NEGATİF eldeki backstop'u.
    etkilenen = _fatura_hareket_ciftleri(fatura)
    # Yalnız tutar/fiyat (ya da kur) değiştiyse hareketler silinmez, yerinde güncellenir (tüketilmiş giriş de düzeltilebilir).
    yerinde = _yerinde_eslesme(fatura, tip=tip, depo=depo, tarih=tarih, hazir=hazir)
    # Eski stok hareketleri + satırları geri al (yeni çıkış kontrolü doğru eldekiyi görsün)
    _demirbas_geri_al(fatura, kullanici)             # önceki demirbaş satışları (yeniden işaretlenecek)
    if yerinde is None:
        _hareketleri_iptal(fatura, kullanici=kullanici)
    fatura.satirlar.filter(silindi=False).update(
        silindi=True, silindi_at=timezone.now(), updated_by=kullanici)
    fatura.tip, fatura.yon, fatura.cari, fatura.tarih = tip, tip.yon, cari, tarih
    fatura.fatura_no, fatura.para_birimi, fatura.kur, fatura.depo = fatura_no, pb, kur, depo
    fatura.faturasiz = bool(faturasiz) and not fatura_no
    fatura.aciklama = (aciklama or "").strip()
    fatura.vade_tarihi = vade_tarihi
    fatura.sahsi_alis, fatura.sahsi_ortak = bool(sahsi_ortak), sahsi_ortak
    fatura.gv_stopaj_orani = _stopaj_orani_coz(tip, gv_stopaj_orani)
    fatura.updated_by = kullanici
    fatura.save(update_fields=["tip", "yon", "cari", "tarih", "fatura_no", "faturasiz", "para_birimi",
                               "kur", "depo", "aciklama", "vade_tarihi", "sahsi_alis",
                               "sahsi_ortak", "gv_stopaj_orani", "updated_by", "updated_at"])
    _satirlari_yaz(fatura, hazir, kullanici, girdiler=satirlar)
    _demirbas_satildi_yaz(fatura, kullanici)
    _donemsel_senkronla(fatura, kullanici)
    if irsaliyeden_mi(fatura):
        if not irsaliyeli_satis_mi(fatura):
            _irsaliye_girislerini_fiyatla(fatura)
    elif yerinde is not None:
        _hareketleri_yerinde_guncelle(fatura, yerinde, kullanici=kullanici)
    elif depo is not None:
        _hareketleri_yaz(fatura, depo, kur=kur, kullanici=kullanici)
    _negatif_eldeki_dogrula(etkilenen | _fatura_hareket_ciftleri(fatura))
    return fatura


@transaction.atomic
def fatura_sil(fatura: Fatura, kullanici=None) -> None:
    """Faturayı KALICI olarak siler — bağlı yevmiye fişi ve stok hareketleri (+ varsa FIFO
    maliyet katmanları) dahil hiçbir iz kalmaz (CLAUDE.md'nin bu ekrana özel BİLİNÇLİ
    istisnası — kullanıcı isteği, bkz. proje belleği). Girdiği stok başka bir hareketle
    (satış/üretim) zaten tüketilmişse reddedilir (hareket_sil'in mevcut güvenlik kontrolü).
    Bu fatura bir İrsaliye'den doğduysa (irsaliye.fatura), o bağlantı temizlenir —
    İrsaliye SİLİNMEZ, "Faturaya Dönüştü" rozetini kaybedip yeniden düzenlenebilir hale
    gelir (bkz. teklif_siparis.teklif_siparis_onayi_geri_al)."""
    from core.models import FasonDonus
    from core.services import silme_kaydi
    denetim = silme_kaydi.fatura_verisi(fatura)       # silmeden ÖNCE topla; kayıt aşağıda aynı transaction'da yazılır (kim/ne zaman/IP + JSON döküm)
    bagli_fason_donusleri = list(FasonDonus.objects.filter(fatura=fatura, silindi=False).values_list("pk", flat=True))   # silinince bağ kopar → bedel yeniden tahmini
    _demirbas_geri_al(fatura, kullanici)             # satılan demirbaş kartları eski durumuna döner
    kart_hesaplari = set(fatura.satirlar.values_list("hesap_id", flat=True))
    hareketler = list(StokHareket.objects.filter(fatura_satir__fatura=fatura, silindi=False))
    maliyet_fis_idler = {h.fis_id for h in hareketler if h.fis_id}   # satış maliyet fişi
    for h in hareketler:
        try:
            hareket_sil(h, kullanici=kullanici)
        except HareketHatasi as e:
            raise FaturaHatasi(str(e))
    if fatura.fis_id and not fatura.fis.silindi:
        fis_iptal(fatura.fis, kullanici=kullanici)
    if irsaliyeden_mi(fatura) and not irsaliyeli_satis_mi(fatura):
        _irsaliye_girislerini_fiyatsiz_yap(fatura)    # maliyeti fatura belirlemişti; geri al (satış irsaliyesinde maliyeti irsaliye belirledi: dokunulmaz)
    bagli_siparisler = list(TeklifSiparis.objects.filter(fatura=fatura))
    TeklifSiparis.objects.filter(fatura=fatura).update(fatura=None)
    if bagli_siparisler:                                  # üretim siparişi: sevk nedeniyle düşen ayırma geri gelir, kapalı ÜS yeniden açılır
        from core.services import uretim as uretim_servis
        for sip in bagli_siparisler:
            sip.fatura = None
            uretim_servis.siparis_fatura_silindi(sip, kullanici=kullanici)
    katman_ids = list(StokMaliyetKatmani.objects.filter(
        stok_hareket__in=hareketler).values_list("id", flat=True))
    StokMaliyetTuketimi.objects.filter(katman_id__in=katman_ids).delete()
    StokMaliyetKatmani.objects.filter(id__in=katman_ids).delete()
    StokHareket.objects.filter(id__in=[h.pk for h in hareketler]).delete()
    YevmiyeFisi.objects.filter(pk__in=maliyet_fis_idler,
                               kaynak=YevmiyeFisi.Kaynak.STOK_SATIS).delete()
    donemsel_gider.fatura_temizle(fatura)             # aylık dağıtım fişleri + plan silinir (180 hesabı geçmiş için kalır)
    fis_id = fatura.fis_id
    fis_yil = fatura.fis.yil if fis_id else None
    fatura.delete()                                    # FaturaSatir CASCADE (FasonDonus.fatura SET_NULL)
    if bagli_fason_donusleri:
        from core.services import fason_donus
        fason_donus.yeniden_senkronla(list(FasonDonus.objects.filter(pk__in=bagli_fason_donusleri)))
    if fis_id:
        from core.services.yevmiye import fis_no_sayacini_koru
        fis_no_sayacini_koru(fis_yil)                  # silinen fiş numarası bir daha verilmez
        YevmiyeFisi.objects.filter(pk=fis_id).delete()  # YevmiyeSatir CASCADE (fis PROTECT
                                                         # olduğu için fatura'dan SONRA silinir)
    for kod in kart_hesaplari:                           # kart maliyeti hesaba eşitlenir; boş kalan kart silinir (hesap KALIR)
        if kod and duran_hesap.varlik_hesabi_mi(kod) and not duran_hesap.proje_hesabi_mi(kod):
            dv_servis.kart_maliyetini_yenile(kod, kullanici=kullanici)
    silme_kaydi.fatura_yaz(denetim, kullanici)           # denetim kaydı: kim / ne zaman / IP + fatura-satır-fiş-hareket dökümü (silmeyle aynı transaction)
