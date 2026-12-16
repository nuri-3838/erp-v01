"""Fiş giriş/liste/düzenleme/görüntüleme, rapor, kullanıcı yönetimi ve ekran yetkisi görünümleri."""
import calendar
import datetime
import json
import os
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q, Subquery, Sum, Value
from django.db.models.functions import Replace
from django.forms import formset_factory
from django.http import (
    HttpResponseBadRequest,
    FileResponse, Http404, HttpResponse, HttpResponsePermanentRedirect, JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import format_html
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from core.forms import (
    AdayAktiviteForm, AdayAsamaTanimForm, AdayCariyeMevcutCariForm, AdayCariyeYeniCariForm,
    AktiflestirmeBaslikForm, AktiflestirmeSatirForm, TEVKIFAT_YOK,
    AdayMusteriForm, AdayMusteriKategoriForm, AdayPotansiyelTanimForm, AdayTipTanimForm,
    AdayYetkiliForm,
    BilancoTarihForm, BirimForm, CariAktiviteForm, CariBankaForm, CariForm, CariKategoriForm,
    CariSevkAdresiForm,
    BankaForm, KdvMahsupForm, PersonelBordroForm, PersonelBordroSatirForm, YatirimProjesiKapatForm, BankaHareketDuzenleForm, BankaHareketForm, CariKesintiForm, CariVirmanForm, DovizIslemForm, KrediKartiHareketDuzenleForm, BankaHesapForm, BankaIslemForm, BordroBaslikForm, CariCiroForm, CariYetkiliForm, CekHesapAyariForm, CekKalemForm, CekNakitForm, DepoForm, DuranVarlikDuzenleForm, DuranVarlikForm, FaturaForm, FaturaSatirForm, FasonDonusBaslikForm, FasonDonusSatirForm, FasonFiyatForm, FasonSatirForm, FirmaBankaForm, FirmaBilgisiForm, IslemTarihForm,
    FaturaTipiForm, FisForm,
    KasaForm, KasaHareketForm, KategoriForm, KdvOraniForm, KrediForm, KrediKartiForm,
    BelgeSablonuForm, IseGirisKaydiForm, SozlesmeVarsayilanForm, KrediKartiHareketForm, KrediHareketForm, KrediTaksitForm, KrediTaksitOdemeForm,
    TeklifSiparisForm, TeklifSiparisKalemForm, SatisBelgeBaslikForm, SatisTeklifKalemForm,
    TeklifRedForm,
    SatisProformaBaslikForm, SatisProformaKalemForm,
    TanimSecenegiForm, VaryantForm,
    KullaniciDuzenleForm, KullaniciEkleForm,
    BankaHesapHareketForm, BankaHesapSatirForm, DepoTransferForm, MizanFiltreForm, SarfCikisForm, SatirForm, SehirForm, StokForm, StokHareketForm, TevkifatOraniForm,
    OperasyonEmirsizForm, OfisKarmaKesimForm, UlkeForm, VergiDairesiForm, YemekSayimForm, YemekTakibiFiltreForm,
    IsIstasyonuForm, OperasyonBaslikForm, OperasyonGirdiSatirForm, OperasyonYanCiktiSatirForm, OperasyonParcaCiktiSatirForm, IhtiyacHesaplaSatirForm, UretimRevizeBaslikForm,
    UrunAgaciForm,
    UretimEmriBaslikForm, UretimEmriKalemSatirForm, SiparisUretimEmriSatirForm,
    OperasyonKaydiGirdiDuzeltForm, PersonelForm, PersonelIzinForm,
    PersonelBelgeForm, PersonelFotoForm, PersonelUcretForm, ResmiTatilForm,
    GirisForm, MesaiHesapOlusturForm, MesaiSifreForm, SifreDegistirForm, MesaiIzinliAgForm, MesaiDuzeltForm,
)
from core.models import (
    AdayAktivite, AdayAktiviteEk, AdayAsamaTanim, AdayMusteri, AdayMusteriKategori,
    AdayPotansiyelTanim, AdayTipTanim, AdayYetkili,
    Birim, Cari, CariAktivite, CariAktiviteEk, FaturaEk, IrsaliyeEk, CariBanka, CariKategori, CariSevkAdresi,
    CariYetkili, Depo, EkranYetki, Fatura, FaturaSatir, FasonDonus, FasonFiyat, FasonSiparisi,
    Banka, BankaHesap, CekBordrosu, CekSenet, DuranVarlik, FaturaTipi, FirmaBanka, HesapPlani, Kasa, Kategori, KdvOrani, Kredi, KrediKarti,
    KrediTaksit, Kur, KurDegerleme, Sehir, SiparisKalanKapatma, Stok, TanimSecenegi, TeklifSiparis, TevkifatOrani, Ulke, Varyant, VergiDairesi, YatirimProjesi,
    YemekSayimi,
    YevmiyeFisi, YevmiyeSatir, KdvMahsup, PersonelBordro, IsIstasyonu, Operasyon, UretimEmri, UretimEmriKalemi, IstasyonEmri, OperasyonKaydi,
    BelgeSablonu, Personel, PersonelBelge, PersonelIzin, PersonelUcret, ResmiTatil,
    MesaiKaydi, MesaiIzinliAg, IsOturumu, KarmaKesim,
)
from core.moduller import MODULLER
from core.metin import buyuk_harf_tr
from core.templatetags.core_extras import wa_link
from core import gorsel
from core.sayi import SayiHatasi, format_tr, parse_tr
from core.services.raporlar import (
    bilanco, bilanco_usd, ekstre as ekstre_servis,
    ekstre_devirli as ekstre_devirli_servis, gelir_tablosu, gelir_tablosu_usd,
    mali_yil_araligi, mizan, mizan_usd,
)
from core.services.yevmiye import (
    SatirGirdi, YevmiyeHatasi, fis_guncelle, fis_olustur, kur_usd_birebir,
)
from core.services.tcmb import TcmbHatasi, kurlari_guncelle
from core.services import duran_hesap as duran_hesap_servis
from core.services import birim_cevrim as birim_cevrim_servis
from core.services import varyant as varyant_servis
from core.services import us_detay as us_detay_servis
from core.services import us_detay_yukle as us_yukle_servis
from core.services import us_liste_yukle as us_liste_servis
from core.services import us_onizleme as us_onizleme_servis
from core.services import hesap_plani as hp
from core.services import yedek as yedek_servis
from core.services import stok_ayirma as stok_ayirma_servis
from core.services import urun_agaci as urun_agaci_servis
from core.services import fason_donus as fason_donus_servis
from core.services import urun_agaci_xlsx
from core.services import birim as birim_servis
from core.services import kategori as kategori_servis
from core.services import fatura_tipi as fatura_tipi_servis
from core.services import lokasyon as lokasyon_servis
from core.services import vergi_dairesi as vergi_dairesi_servis
from core.services import cari_kategori as cari_kategori_servis
from core.services import cari as cari_servis
from core.services import cari_kesinti as cari_kesinti_servis
from core.services import cari_virman as cari_virman_servis
from core.services import tanim as tanim_servis
from core.services import stok as stok_servis
from core.services import fatura as fatura_servis
from core.services import fatura_ek as fatura_ek_servis
from core.services import fatura_detay as fatura_detay_servis
from core.services import odeme_takvimi as odeme_takvimi_servis
from core.services import odeme_takvimi_cikti
from core.services import kdv_listeleri as kdv_listeleri_servis
from core.services import kdv_listeleri_cikti
from core.services import irsaliye_ek as irsaliye_ek_servis
from core.services import teklif_siparis as teklif_siparis_servis
from core.services import depo as depo_servis
from core.services import hareket as hareket_servis
from core.services import finans as finans_servis
from core.services import fis_sil as fis_sil_servis
from core.services import kasa_hareket as kasa_hareket_servis
from core.services import banka_hareket as banka_hareket_servis
from core.services import bordro as bordro_servis
from core.services import finans_ozet as finans_ozet_servis
from core.services import crm_ozet as crm_ozet_servis
from core.services import kdv_mahsup as kdv_servis
from core.services import stok_ayirma as stok_ayirma_servis
from core.services import kk_donem as kk_donem_servis
from core.services import doviz_islem as doviz_islem_servis
from core.services import kur_degerleme as kur_degerleme_servis
from core.services import donemsel_gider as donemsel_servis
from core.services import kur_farki as kur_farki_servis
from core.services import kredi_karti_hareket as kredi_karti_hareket_servis
from core.services import kredi_hareket as kredi_hareket_servis
from core.services import cek as cek_servis
from core.services import firma as firma_servis
from core.services import fason as fason_servis
from core.services import uretim as uretim_servis
from core.services import seri as seri_defteri
from core.services import uretim_fire as uretim_fire_servis
from core.services import planlama_varyant as planlama_varyant_servis
from core.services import atolye as atolye_servis
from core.services import is_oturumu as is_oturumu_servis
from core.services import karma_kesim as karma_servis
from core.services import kritik_stok as kritik_stok_servis
from core.services import is_oturumu_xlsx
from core.services import is_takibi as is_takibi_servis
from core.services import is_takibi_xlsx
from core.services import stok_maliyet
from core.services import yemek_takibi as yemek_takibi_servis
from core.services import aday as aday_servis
from core.services import aday_donustur as aday_donustur_servis
from core.services import aday_kategori as aday_kategori_servis
from core.services import aday_tanim as aday_tanim_servis
from core.services import personel as personel_servis
from core.services import personel_izin as izin_servis
from core.services import personel_belge as belge_servis
from core.services import personel_devam as devam_servis
from core.services import belge_sablon as belge_sablon_servis
from core.services import fatura_vade_plani as vade_plani_servis
from core.services import ise_giris as ise_giris_servis
from core.services import ise_giris_muhasebe as ise_giris_muhasebe_servis
from core.services import personel_ucret as ucret_servis
from core.services import personel_dokum as dokum_servis
from core.services import resmi_tatil as tatil_servis
from core.services import mesai as mesai_servis
from core.services import mesai_ag as mesai_ag_servis
from core.services import mesai_hesap as mesai_hesap_servis
from core.services import yatirim_projesi as yp_servis
from core.services import duran_varlik as dv_servis
from core.ip import istemci_ip
from core.dosya_adi import belge_dosya_adi, content_disposition
from core.tarih import ay_araligi, kidem_metni, tr_bugun, tr_gun_araligi
from core.yetki import (
    ekran_gerekli, ekran_gerekli_hepsi, ekran_gerekli_herhangi, ekran_gorebilir, ekranlar_gorebilir,
    atolye_kullanicisi_mi, kullanici_telefon, mesai_kullanicisi_mi, sayim_kullanicisi_mi, yonetici_gerekli, yonetici_mi,
)

SatirFormSet = formset_factory(SatirForm, extra=0, min_num=2, validate_min=True)


class GirisView(auth_views.LoginView):
    """Standart Django LoginView + "Beni hatırla" (bkz. core.forms.GirisForm). İşaretlenirse
    oturum 30 gün sürer; işaretlenmezse mevcut varsayılan (SESSION_COOKIE_AGE) hiç DEĞİŞMEZ —
    yalnız opt-in bir uzatma, başka hiçbir kullanıcı için davranış değişmez."""

    form_class = GirisForm

    def form_valid(self, form):
        yanit = super().form_valid(form)
        if form.cleaned_data.get("beni_hatirla"):
            self.request.session.set_expiry(60 * 60 * 24 * 30)
        return yanit


@login_required
def pano(request):
    """Giriş sonrası açılan PANO (dashboard). Şimdilik karşılama;
    ileride özet/grafik eklenecek (yol haritası). Mesai kullanıcısı (self-servis, EkranYetki'siz)
    doğrudan kendi /mesai/ sayfasına yönlendirilir — LOGIN_REDIRECT_URL hep buraya düştüğü için."""
    if atolye_kullanicisi_mi(request.user):
        return redirect("core:atolye")
    if sayim_kullanicisi_mi(request.user):
        return redirect("core:stok_sayimlari")
    if mesai_kullanicisi_mi(request.user):
        return redirect("core:mesaim")
    kur_uyarisi, acik_oturumlar, kritik_stok, adet_bekleyenler = 0, [], None, []
    if yonetici_mi(request.user):
        from core.models import KurUyarisi
        kur_uyarisi = KurUyarisi.objects.filter(silindi=False, gorulme_zamani__isnull=True).count()
        acik_oturumlar = [is_oturumu_servis.ozet(o) for o in is_oturumu_servis.unutulanlar()]   # 18:00 sonrası bugünküler + dünden kalanlar
        adet_bekleyenler = [is_oturumu_servis.ozet(o) for o in is_oturumu_servis.adet_bekleyenler()]      # adedi girilmemiş (mesai kapanışında) işler
        kritik_stok = kritik_stok_servis.kritik_kalemler()
    return render(request, "core/pano.html", {"kur_uyarisi": kur_uyarisi, "acik_oturumlar": acik_oturumlar, "kritik_stok": kritik_stok, "adet_bekleyenler": adet_bekleyenler})


def _satir_girdileri(formset):
    """Geçerli formset'ten dolu satırları SatirGirdi listesine çevirir."""
    satirlar = []
    for f in formset:
        if not f.temiz_mi():
            continue
        cd = f.cleaned_data
        satirlar.append(
            SatirGirdi(
                hesap_kodu=cd["hesap"].hesap_kodu,
                taraf=cd["taraf"],
                islem_tutari=cd["islem_tutari"],
                islem_pb=cd["islem_pb"],
                islem_kuru=cd.get("islem_kuru") or Decimal("1"),
                aciklama=cd.get("aciklama", ""),
                yatirim_projesi_id=cd["yatirim_projesi"].pk if cd.get("yatirim_projesi") else None,
            )
        )
    return satirlar


@ekran_gerekli("fis_listesi")
def fis_ekle(request):
    if request.method == "POST":
        fform = FisForm(request.POST)
        formset = SatirFormSet(request.POST)
        if fform.is_valid() and formset.is_valid():
            try:
                fis = fis_olustur(
                    tarih=fform.cleaned_data["tarih"],
                    aciklama=fform.cleaned_data.get("aciklama", ""),
                    satirlar=_satir_girdileri(formset),
                    kullanici=request.user,
                )
                messages.success(request, f"Fiş kaydedildi: {fis.yil}/{fis.fis_no}")
                return redirect("core:fis_detay", pk=fis.pk)
            except YevmiyeHatasi as e:
                fform.add_error(None, str(e))
    else:
        fform = FisForm()
        formset = SatirFormSet()
    return render(request, "core/fis_ekle.html", {"fform": fform, "formset": formset})


@ekran_gerekli("fis_listesi")
def fis_listesi(request):
    form, b, s = _tarih_araligi(request)
    # Yalnız "ara" gelince (tarih GET'te yok) tarih formu varsayılanı göstersin
    if not (request.GET.get("baslangic") and request.GET.get("bitis")):
        form = MizanFiltreForm(initial={"baslangic": b, "bitis": s})

    usd = request.GET.get("gorunum") == "usd"
    ara = (request.GET.get("ara") or "").strip()
    taban = YevmiyeFisi.objects.filter(tarih__gte=b, tarih__lte=s, silindi=False)
    if ara:
        kosul = (
            Q(aciklama__contains=buyuk_harf_tr(ara))
            | Q(satirlar__hesap__hesap_kodu__contains=ara)
            | Q(satirlar__hesap__hesap_adi__contains=buyuk_harf_tr(ara))
        )
        if ara.isdigit():
            kosul |= Q(fis_no=int(ara))
        try:
            tutar = parse_tr(ara)
        except SayiHatasi:
            pass
        else:
            kosul |= Q(satirlar__borc=tutar) | Q(satirlar__alacak=tutar)
        # Aramayı ALT SORGU ile uygula: toplam annotate'i join çakışmasından korunur
        eslesen = taban.filter(kosul).values("pk").distinct()
        taban = YevmiyeFisi.objects.filter(pk__in=eslesen, silindi=False)

    fisler = (
        taban.annotate(t_borc=Sum("satirlar__borc"), t_alacak=Sum("satirlar__alacak"))
        .order_by("yil", "fis_no")
    )
    sayfa = Paginator(fisler, 50).get_page(request.GET.get("sayfa"))
    if usd:
        for f in sayfa:
            if f.kur_usd and f.t_borc is not None:
                f.usd_borc = f.t_borc / f.kur_usd
                f.usd_alacak = f.t_alacak / f.kur_usd
            else:
                f.usd_borc = f.usd_alacak = None

    params = {"baslangic": b.isoformat(), "bitis": s.isoformat()}
    if ara:
        params["ara"] = ara
    if usd:
        params["gorunum"] = "usd"
    sorgu = urlencode(params) + "&"
    return render(request, "core/fis_listesi.html",
                  {"form": form, "fisler": sayfa, "ara": ara, "sorgu": sorgu,
                   "usd": usd, "bas": b.isoformat(), "bit": s.isoformat()})


@ekran_gerekli("fis_listesi")
def fis_duzenle(request, pk):
    fis = get_object_or_404(YevmiyeFisi, pk=pk)
    if fis.silindi:
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.FATURA:
        fat = fis.faturalar.filter(silindi=False).first()
        messages.info(request, "Bu fiş bir faturadan oluştu; düzenlemek için faturayı düzenleyin.")
        return redirect("core:fatura_duzenle", pk=fat.pk) if fat else redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.FASON_TAHAKKUK:
        messages.info(request, "Bu fiş bir fason dönüşünün cari tahakkukudur; elle düzenlenemez (dönüş belgesiyle birlikte yönetilir).")
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.NUMUNE:
        nc = fis.numune_cikislari.filter(silindi=False).first()
        messages.info(request, "Bu fiş bir numune çıkışından oluştu; elle düzenlenemez (belgeyle birlikte yönetilir).")
        return redirect("core:numune_detay", pk=nc.pk) if nc else redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.STOK_SAYIM:
        messages.info(request, "Bu fiş bir stok sayımı farkından oluştu; elle düzenlenemez (sayımı geri alarak iptal edin).")
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak in (YevmiyeFisi.Kaynak.STOK_SARF, YevmiyeFisi.Kaynak.URETIM,
                      YevmiyeFisi.Kaynak.STOK_SATIS):
        messages.info(request, "Bu fiş stok maliyetinden otomatik üretilir; elle düzenlenemez "
                               "(tutar ortalama maliyetten gelir).")
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.STOK_DUZELTME:
        messages.info(request, "Bu fiş bir stok maliyet düzeltmesinden (giderden stoğa aktarım / reçete eksik sarfı) oluştu; elle düzenlenemez.")
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.KASA:
        messages.info(request, "Bu fiş bir kasa hareketinden oluştu; düzenlenemez. "
                               "Gerekirse hareketi iptal edip yeniden girin.")
        return (redirect("core:kasa_detay", pk=fis.kasa_id) if fis.kasa_id
                else redirect("core:fis_detay", pk=fis.pk))
    if fis.kaynak == YevmiyeFisi.Kaynak.BANKA:
        messages.info(request, "Bu fiş bir banka hareketinden oluştu; düzenlenemez. "
                               "Gerekirse hareketi iptal edip yeniden girin.")
        return (redirect("core:banka_hesap_detay", pk=fis.banka_hesap_id) if fis.banka_hesap_id
                else redirect("core:fis_detay", pk=fis.pk))
    if fis.kaynak == YevmiyeFisi.Kaynak.CEK_SENET:
        messages.info(request, "Bu fiş bir çek/senet bordrosundan oluştu; düzenlenemez. "
                               "Gerekirse bordroyu geri alıp yeniden girin.")
        return (redirect("core:cek_bordro_detay", pk=fis.cek_bordrosu_id) if fis.cek_bordrosu_id
                else redirect("core:fis_detay", pk=fis.pk))
    if fis.kaynak == YevmiyeFisi.Kaynak.KREDI_KARTI:
        messages.info(request, "Bu fiş bir kredi kartı hareketinden oluştu; düzenlenemez. "
                               "Gerekirse hareketi iptal edip yeniden girin.")
        return (redirect("core:kredi_karti_detay", pk=fis.kredi_karti_id) if fis.kredi_karti_id
                else redirect("core:fis_detay", pk=fis.pk))
    if fis.kaynak == YevmiyeFisi.Kaynak.CARI_KESINTI:
        messages.info(request, "Bu fiş bir cari kesinti/masraf hareketinden oluştu; cari ekstresinden düzenlenir.")
        return (redirect("core:cari_ekstresi", pk=fis.cari_id) if fis.cari_id
                else redirect("core:fis_detay", pk=fis.pk))
    if fis.kaynak == YevmiyeFisi.Kaynak.KDV_MAHSUP:
        messages.info(request, "Bu fiş bir KDV dönem mahsubundan oluştu; KDV Dönem Mahsubu ekranından düzenlenir.")
        return redirect("core:kdv_mahsup_listesi")
    if fis.kaynak == YevmiyeFisi.Kaynak.BORDRO:
        messages.info(request, "Bu fiş bir personel bordrosundan oluştu; bordro ekranından düzenlenir.")
        return (redirect("core:bordro_detay", pk=fis.personel_bordro_id) if fis.personel_bordro_id
                else redirect("core:fis_detay", pk=fis.pk))
    if fis.kaynak == YevmiyeFisi.Kaynak.CARI_VIRMAN:
        messages.info(request, "Bu fiş bir cari virman hareketinden oluştu; cari ekstresinden düzenlenir.")
        return (redirect("core:cari_ekstresi", pk=fis.cari_id) if fis.cari_id
                else redirect("core:fis_detay", pk=fis.pk))
    if fis.kaynak == YevmiyeFisi.Kaynak.KREDI:
        messages.info(request, "Bu fiş bir kredi hareketinden oluştu; düzenlenemez. "
                               "Gerekirse hareketi iptal edip yeniden girin.")
        return (redirect("core:kredi_detay", pk=fis.kredi_id) if fis.kredi_id
                else redirect("core:fis_detay", pk=fis.pk))

    if request.method == "POST":
        fform = FisForm(request.POST)
        formset = SatirFormSet(request.POST)
        if fform.is_valid() and formset.is_valid():
            try:
                fis_guncelle(
                    fis,
                    tarih=fform.cleaned_data["tarih"],
                    aciklama=fform.cleaned_data.get("aciklama", ""),
                    satirlar=_satir_girdileri(formset),
                    kullanici=request.user,
                )
                messages.success(request, f"Fiş güncellendi: {fis.yil}/{fis.fis_no}")
                return redirect("core:fis_detay", pk=fis.pk)
            except YevmiyeHatasi as e:
                fform.add_error(None, str(e))
    else:
        fform = FisForm(initial={
            "tarih": fis.tarih, "aciklama": fis.aciklama,
        })
        # NOT: Borç/Alacak alanları İŞLEM TUTARINI (döviz) taşır; TL değil. Döviz
        # fişte TL = islem_tutari × kur olduğundan kutuya islem_tutari konur (çift
        # çevrim olmaz). TRY'de islem_tutari == TL zaten.
        ilk = []
        for s in fis.satirlar.filter(silindi=False, ana_satir__isnull=True).select_related("hesap"):
            borc_taraf = bool(s.borc and s.borc > 0)
            ilk.append({
                "hesap": s.hesap_id, "islem_pb": s.islem_pb,
                "borc": s.islem_tutari if borc_taraf else None,
                "alacak": None if borc_taraf else s.islem_tutari,
                "islem_kuru": s.islem_kuru, "aciklama": s.aciklama,
                "yatirim_projesi": s.yatirim_projesi_id,
            })
        formset = SatirFormSet(initial=ilk)
    return render(request, "core/fis_duzenle.html",
                  {"fform": fform, "formset": formset, "fis": fis})


def _fis_sil_akisi(request, fis, *, sil, geri, baslik):
    """KALICI silme akışı: GET → onay sayfası (fiş no, tarih, tutar, açıklama + varsa engel nedeni);
    POST → siler (yalnız süper kullanıcı) ve ``geri`` adresine döner."""
    ozet = fis_sil_servis.fis_ozeti(fis)
    if request.method == "POST":
        try:
            sil()
            messages.success(request, f"Silindi: {ozet['no']} · {ozet['tarih']:%d.%m.%Y} · "
                                      f"{format_tr(ozet['tutar'])} TL.")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect(geri)
    yetkisiz = not request.user.is_superuser
    engel = None if yetkisiz else fis_sil_servis.onizle(sil)
    return render(request, "core/fis_sil_onay.html", {
        "baslik": baslik, "ozet": ozet, "engel": engel, "yetkisiz": yetkisiz, "geri": geri,
        "eylem": request.path})


@ekran_gerekli("fis_listesi")
def fis_sil_gorunum(request, pk):
    fis = get_object_or_404(YevmiyeFisi, pk=pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.FATURA and not fis.silindi:
        fat = fis.faturalar.filter(silindi=False).first()
        if fat:
            messages.info(request, "Bu fiş bir faturadan oluştu; iptal için faturayı iptal edin.")
            return redirect("core:fatura_detay", pk=fat.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.YATIRIM and not fis.silindi:
        proje = fis.yatirim_projesi_aktiflestirmeleri.first()
        if proje:
            messages.info(request, "Bu fiş bir yatırım projesi aktifleştirmesinden oluştu; "
                                   "iptal için proje detayındaki 'Aktifleştirmeyi Geri Al'ı kullanın.")
            return redirect("core:yatirim_projesi_detay", pk=proje.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.KASA and fis.kasa_id:
        messages.info(request, "Bu fiş bir kasa hareketinden oluştu; silmek için kasa detayını kullanın.")
        return redirect("core:kasa_detay", pk=fis.kasa_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.BANKA and fis.banka_hesap_id:
        messages.info(request, "Bu fiş bir banka hareketinden oluştu; silmek için banka hesabı detayını kullanın.")
        return redirect("core:banka_hesap_detay", pk=fis.banka_hesap_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.CEK_SENET and fis.cek_bordrosu_id:
        messages.info(request, "Bu fiş bir çek/senet bordrosundan oluştu; silmek için bordro detayını kullanın.")
        return redirect("core:cek_bordro_detay", pk=fis.cek_bordrosu_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.KREDI_KARTI and fis.kredi_karti_id:
        messages.info(request, "Bu fiş bir kredi kartı hareketinden oluştu; silmek için kredi kartı detayını kullanın.")
        return redirect("core:kredi_karti_detay", pk=fis.kredi_karti_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.CARI_KESINTI and fis.cari_id:
        messages.info(request, "Bu fiş bir cari kesinti/masraf hareketinden oluştu; silmek için cari ekstresini kullanın.")
        return redirect("core:cari_ekstresi", pk=fis.cari_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.KDV_MAHSUP:
        messages.info(request, "Bu fiş bir KDV dönem mahsubundan oluştu; silmek için KDV Dönem Mahsubu ekranını kullanın.")
        return redirect("core:kdv_mahsup_listesi")
    if fis.kaynak == YevmiyeFisi.Kaynak.BORDRO and fis.personel_bordro_id:
        messages.info(request, "Bu fiş bir personel bordrosundan oluştu; silmek için bordro ekranını kullanın.")
        return redirect("core:bordro_detay", pk=fis.personel_bordro_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.CARI_VIRMAN and fis.cari_id:
        messages.info(request, "Bu fiş bir cari virman hareketinden oluştu; silmek için cari ekstresini kullanın.")
        return redirect("core:cari_ekstresi", pk=fis.cari_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.KREDI and fis.kredi_id:
        messages.info(request, "Bu fiş bir kredi hareketinden oluştu; silmek için kredi detayını kullanın.")
        return redirect("core:kredi_detay", pk=fis.kredi_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.STOK_SAYIM and not fis.silindi:
        messages.info(request, "Bu fiş bir stok sayımı farkından oluştu; iptal için sayım belgesinde onayı geri alın.")
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.STOK_SARF and not fis.silindi:
        hareket = fis.stok_sarf_hareketleri.filter(silindi=False).first()
        if hareket:
            messages.info(request, "Bu fiş bir stok sarf çıkışından oluştu; iptal için "
                                   "stok detayındaki hareketi silin.")
            return redirect("core:stok_detay", pk=hareket.stok_id)
    if fis.kaynak == YevmiyeFisi.Kaynak.NUMUNE and not fis.silindi:
        nc = fis.numune_cikislari.filter(silindi=False).first()
        messages.info(request, "Bu fiş bir numune çıkışından oluştu; elle silinemez (belgenin onayını geri alınca iptal olur).")
        return redirect("core:numune_detay", pk=nc.pk) if nc else redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.FASON_TAHAKKUK and not fis.silindi:
        messages.info(request, "Bu fiş bir fason dönüşünün cari tahakkukudur; elle silinemez (dönüşü geri alınca iptal olur).")
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.STOK_DUZELTME and not fis.silindi:
        messages.info(request, "Bu fiş bir stok maliyet düzeltmesinden (giderden stoğa aktarım / reçete eksik sarfı) oluştu; elle silinemez "
                               "(bağlı stok hareketleriyle birlikte yönetilir).")
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.URETIM and not fis.silindi:
        messages.info(request, "Bu fiş bir üretim kaydının maliyet aktarımıdır; elle silinemez "
                               "(üretim kaydı ve stok hareketleriyle birlikte yönetilir).")
        return redirect("core:fis_detay", pk=fis.pk)
    if fis.kaynak == YevmiyeFisi.Kaynak.STOK_SATIS and not fis.silindi:
        hareket = fis.stok_sarf_hareketleri.filter(silindi=False).first()
        fatura = hareket.fatura_satir.fatura if hareket and hareket.fatura_satir_id else None
        if hareket is not None and hareket.teklif_siparis_kalem_id:                       # satış İRSALİYESİ maliyet fişi
            messages.info(request, "Bu fiş bir satış irsaliyesinin stok maliyetidir; silmek için irsaliyenin onayını geri alın ya da irsaliyeyi silin.")
            return redirect("core:teklif_siparis_detay", pk=hareket.teklif_siparis_kalem.teklif_siparis_id)
        messages.info(request, "Bu fiş bir satış faturasının stok maliyetidir; silmek için "
                               "faturayı düzenleyin/silin.")
        return redirect("core:fatura_detay", pk=fatura.pk) if fatura else redirect(
            "core:fis_detay", pk=fis.pk)
    if fis.kaynak != YevmiyeFisi.Kaynak.MANUEL:
        messages.error(request, "Bu fiş buradan silinemez; kaynak ekranından yönetilir.")
        return redirect("core:fis_detay", pk=fis.pk)
    return _fis_sil_akisi(
        request, fis, baslik=f"Fiş {fis.yil}/{fis.fis_no}", geri=reverse("core:fis_listesi"),
        sil=lambda: fis_sil_servis.fis_sil(fis, kullanici=request.user,
                                           izinli_kaynaklar={YevmiyeFisi.Kaynak.MANUEL}))


@ekran_gerekli("fis_listesi")
def fis_detay(request, pk):
    fis = get_object_or_404(YevmiyeFisi, pk=pk)
    satirlar = fis.satirlar.filter(silindi=False).select_related("hesap")
    toplam_borc = sum((s.borc for s in satirlar), Decimal("0.00"))
    toplam_alacak = sum((s.alacak for s in satirlar), Decimal("0.00"))
    return render(
        request, "core/fis_detay.html",
        {"fis": fis, "satirlar": satirlar,
         "toplam_borc": toplam_borc, "toplam_alacak": toplam_alacak,
         "fis_listesi_yetkili": ekran_gorebilir(request.user, "fis_listesi")},
    )


def _tarih_araligi(request):
    form = MizanFiltreForm(request.GET or None)
    if form.is_valid():
        return form, form.cleaned_data["baslangic"], form.cleaned_data["bitis"]
    baslangic, bitis = mali_yil_araligi()
    if not request.GET:
        form = MizanFiltreForm(initial={"baslangic": baslangic, "bitis": bitis})
    return form, baslangic, bitis


@login_required
def kur_usd_api(request):
    """Fiş/Fatura/İrsaliye/Kasa/Banka/Kredi Kartı/Çek ekranı önizleme için: tarihe
    (+ opsiyonel ?pb=) göre TCMB kuru. ?cari_id verilirse o carinin kur_tipi tercihine
    göre (bkz. Kur.deger) doğru alan okunur; verilmezse ?pb'siz eski davranış (USD,
    kur_usd_birebir) VEYA ?pb'li MB Alış korunur — mevcut çağıranlar (manuel Yevmiye
    Fişi ekranı dahil) hiç değişmeden çalışır. TRY için hep '1' döner; carry-forward YOK
    (tam o tarih için kayıt yoksa kur=null — bkz. core.services.fatura._kur_coz ile aynı
    kural)."""
    ham = request.GET.get("tarih")
    pb = (request.GET.get("pb") or "USD").upper()
    cari_id = request.GET.get("cari_id")
    kur = None
    if ham:
        try:
            t = datetime.date.fromisoformat(ham)
        except ValueError:
            t = None
        if t is not None:
            if pb == "TRY":
                kur = "1"
            elif cari_id:
                kur_tipi = (Cari.objects.filter(pk=cari_id, silindi=False)
                           .values_list("kur_tipi", flat=True).first()) or Cari.KurTipi.MB_ALIS
                kayit = Kur.objects.filter(tarih=t, silindi=False).first()
                deger = kayit.deger(pb, kur_tipi) if kayit else None
                if deger:
                    kur = str(deger)
            elif pb == "USD":
                k = kur_usd_birebir(t)
                if k is not None:
                    kur = str(k)
            elif pb in ("EUR", "GBP"):
                alan = {"EUR": "eur_alis", "GBP": "gbp_alis"}[pb]
                kayit = Kur.objects.filter(tarih=t, silindi=False).first()
                deger = getattr(kayit, alan, None) if kayit else None
                if deger:
                    kur = str(deger)
    return JsonResponse({"kur": kur})


@login_required
def cari_vade_api(request, pk):
    """Fatura ekranı önizleme: carinin ödeme koşulu tanımlıysa ?tarih=YYYY-MM-DD'ye göre
    hesaplanan vade tarihini döner (bkz. core.services.cari.vade_hesapla). Koşul yoksa veya
    tarih geçersizse ``vade_tarihi: null`` döner — kullanıcı vadeyi elle girer."""
    cari = Cari.objects.filter(pk=pk, silindi=False).first()
    vade = None
    ham = request.GET.get("tarih")
    if cari is not None and ham:
        try:
            t = datetime.date.fromisoformat(ham)
        except ValueError:
            t = None
        if t is not None:
            vade = cari_servis.vade_hesapla(cari, t)
    return JsonResponse({"vade_tarihi": vade.isoformat() if vade else None})


@login_required
def cari_fatura_bilgi_api(request, pk):
    """Fatura formu: cari seçilince kartın altındaki bilgi satırı — ödeme koşulu, güncel bakiye (ekstreyle aynı: pozitif Borç / negatif Alacak), varsayılan para birimi."""
    from core.services import cari_cikti, cari_ozet
    from core.templatetags.core_extras import tr_para
    cari = Cari.objects.filter(pk=pk, silindi=False).first()
    if cari is None:
        return JsonResponse({"var": False})
    b = cari_ozet.bakiyeler([cari])[cari.pk]
    bakiye = f"{tr_para(abs(b['tl']))} TL {cari_cikti.yon_metni(b['tl'])}".strip() if b["tl"] else "0,00 TL"
    doviz = cari_cikti.doviz_metni(sorted(b["doviz"].items()))
    return JsonResponse({"var": True, "kosul": cari.odeme_kosulu_metni or "Tanımlı değil", "bakiye": bakiye, "doviz": doviz, "pb": cari.para_birimi})


@ekran_gerekli_herhangi("alis_faturalari", "satis_faturalari")
def fatura_no_kontrol_api(request):
    """Fatura formu: aynı cari + aynı fatura no başka faturada var mı (kayıt ÖNCESİ uyarı için; engel değil)."""
    cari = Cari.objects.filter(pk=request.GET.get("cari") or 0, silindi=False).first()
    yon = request.GET.get("yon") if request.GET.get("yon") in FaturaTipi.Yon.values else FaturaTipi.Yon.ALIS
    from core.templatetags.core_extras import tr_para
    haric = request.GET.get("haric") if (request.GET.get("haric") or "").isdigit() else None
    f = fatura_servis.mukerrer_bul(cari=cari, fatura_no=request.GET.get("no", ""), yon=yon, haric_pk=haric) if cari else None
    if f is None:
        return JsonResponse({"var": False})
    return JsonResponse({"var": True, "url": reverse("core:fatura_detay", args=[f.pk]), "tarih": f"{f.tarih:%d.%m.%Y}", "tutar": f"{tr_para(f.genel_toplam)} {f.para_birimi}"})


@ekran_gerekli("kurlar")
def kurlar(request):
    pb = (request.GET.get("pb") or "USD").upper()
    if pb not in ("USD", "EUR", "GBP"):
        pb = "USD"
    bugun = tr_bugun()
    # Çekme formu (POST) — varsayılan son 7 gün
    form = MizanFiltreForm(
        request.POST or None,
        initial={"baslangic": bugun - datetime.timedelta(days=7), "bitis": bugun},
    )
    if request.method == "POST" and request.POST.get("eylem") == "uyari_gordum":
        from core.models import KurUyarisi
        u = get_object_or_404(KurUyarisi, pk=request.POST.get("uyari"), silindi=False)
        u.gorulme_zamani = timezone.now()
        u.updated_by = request.user
        u.save(update_fields=["gorulme_zamani", "updated_by", "updated_at"])
        messages.success(request, f"{u.tarih:%d.%m.%Y} kur uyarısı kapatıldı (kur değiştirilmedi).")
        return redirect(f"{reverse('core:kurlar')}?pb={pb}")
    if request.method == "POST" and form.is_valid():
        try:
            ozet = kurlari_guncelle(
                form.cleaned_data["baslangic"], form.cleaned_data["bitis"],
                kullanici=request.user,
            )
        except TcmbHatasi as e:
            form.add_error(None, str(e))
        else:
            messages.success(
                request,
                f"TCMB çekildi: {ozet['yayin']} gün yayın bulundu, "
                f"{ozet['yazilan']} kur satırı yazıldı, "
                f"{ozet['atlanan']} gün yayın yok (hafta sonu/tatil — önceki iş günü kuru yazıldı).",
            )
            if ozet.get("korunan"):
                messages.warning(request, f"{ozet['korunan']} günün kuru DEĞİŞMEDİ: o tarihli fiş/fatura var; aşağıdaki uyarılara bakın.")
            return redirect(f"{reverse('core:kurlar')}?pb={pb}")

    # Liste filtresi (GET) — varsayılan son 30 gün
    def _tarih(ad, varsayilan):
        ham = request.GET.get(ad)
        if ham:
            try:
                return datetime.date.fromisoformat(ham)
            except ValueError:
                pass
        return varsayilan
    liste_bit = _tarih("lbit", bugun)
    liste_bas = _tarih("lbas", bugun - datetime.timedelta(days=30))
    kayitlar = (
        Kur.objects.filter(silindi=False, tarih__gte=liste_bas, tarih__lte=liste_bit)
        .order_by("-tarih")
    )
    from core.models import KurUyarisi
    return render(request, "core/kurlar.html", {
        "form": form, "pb": pb, "kayitlar": kayitlar,
        "liste_bas": liste_bas, "liste_bit": liste_bit,
        "uyarilar": list(KurUyarisi.objects.filter(silindi=False, gorulme_zamani__isnull=True).order_by("tarih")),
    })


RAPOR_KALEMLERI = [
    ("", "— (maliyet 7/A · ya da özet hesap)"),
    ("DV", "Bilanço · Dönen Varlıklar"),
    ("DDV", "Bilanço · Duran Varlıklar"),
    ("KVYK", "Bilanço · Kısa Vadeli Yabancı Kaynaklar"),
    ("UVYK", "Bilanço · Uzun Vadeli Yabancı Kaynaklar"),
    ("OZK", "Bilanço · Özkaynaklar"),
    ("A", "Gelir · A. Brüt Satışlar"),
    ("B", "Gelir · B. Satış İndirimleri"),
    ("C", "Gelir · C. Satışların Maliyeti"),
    ("D", "Gelir · D. Faaliyet Giderleri"),
    ("E", "Gelir · E. Diğer Olağan Gelir/Kâr"),
    ("F", "Gelir · F. Diğer Olağan Gider/Zarar"),
    ("G", "Gelir · G. Finansman Giderleri"),
    ("H", "Gelir · H. Olağandışı Gelir/Kâr"),
    ("I", "Gelir · I. Olağandışı Gider/Zarar"),
    ("J", "Gelir · J. Dönem Kârı Vergi Karşılığı"),
]


@ekran_gerekli("hesap_plani")
def hesap_plani(request):
    # Üst (ara/ana) hesap kodları KODDAN türetilir (ayrı ust_hesap FK yok). Bu küme TÜM
    # kayıtlardan (filtre UYGULANMADAN) çıkarılır — filtrelenmiş görünümde bile "üst/yaprak"
    # ve "silinebilir" durumu gerçek veriyle tutarlı kalsın diye.
    ust_kodlari = set()
    for k in (HesapPlani.objects.filter(silindi=False)
              .values_list("hesap_kodu", flat=True)):
        if "." in k:
            ust_kodlari.add(k.rsplit(".", 1)[0])
    yevmiyeli = set(YevmiyeSatir.objects.filter(silindi=False)
                    .values_list("hesap_id", flat=True).distinct())
    agac = []
    for h in HesapPlani.objects.filter(silindi=False).order_by("hesap_kodu"):
        ust = h.hesap_kodu in ust_kodlari
        agac.append({
            "kod": h.hesap_kodu, "ad": h.hesap_adi,
            "seviye": h.hesap_kodu.count("."),
            "yaprak": not ust,
            "silinebilir": (not ust) and (h.hesap_kodu not in yevmiyeli),
            "grup": h.rapor_grubu, "grup_ad": h.get_rapor_grubu_display(),
            "aktif": h.aktif,
        })

    ara = (request.GET.get("ara") or "").strip()
    grup = (request.GET.get("grup") or "").strip()
    durum = request.GET.get("durum") or "hepsi"
    if ara:
        ara_lower = ara.lower()
        agac = [h for h in agac
                if ara_lower in h["kod"].lower() or ara_lower in h["ad"].lower()]
    if grup in HesapPlani.RaporGrubu.values:
        agac = [h for h in agac if h["grup"] == grup]
    if durum == "aktif":
        agac = [h for h in agac if h["aktif"]]
    elif durum == "pasif":
        agac = [h for h in agac if not h["aktif"]]

    ust_kodu = request.GET.get("ust")
    ust_hesap = (HesapPlani.objects.filter(hesap_kodu=ust_kodu, silindi=False).first()
                 if ust_kodu else None)
    onerilen = hp.alt_kod_oner(ust_hesap) if ust_hesap else ""
    onerilen_silinmis = bool(onerilen) and hp.onerilen_kod_silinmis_mi(onerilen)
    duzenle_kod = request.GET.get("duzenle")
    duzenlenecek = (HesapPlani.objects.filter(hesap_kodu=duzenle_kod, silindi=False).first()
                    if duzenle_kod else None)
    return render(request, "core/hesap_plani.html", {
        "agac": agac, "ust": ust_hesap, "onerilen_kod": onerilen,
        "onerilen_silinmis": onerilen_silinmis,
        "duzenlenecek": duzenlenecek,
        "rapor_gruplari": HesapPlani.RaporGrubu.choices,
        "rapor_kalemleri": RAPOR_KALEMLERI,
        "ara": ara, "grup": grup, "durum": durum,
        "filtre_aktif": bool(ara or grup or durum != "hepsi"),
    })


def _parasal_coz(deger):
    return {"e": True, "h": False}.get(deger)


@ekran_gerekli("hesap_plani")
def hesap_ekle(request):
    if request.method == "POST":
        alanlar = dict(
            kod=request.POST.get("kod", ""),
            ad=request.POST.get("ad", ""),
            ust_kodu=(request.POST.get("ust_kodu") or "").strip() or None,
            rapor_grubu=(request.POST.get("rapor_grubu") or "").strip() or None,
            rapor_kalemi=(request.POST.get("rapor_kalemi") or "").strip(),
            parasal=_parasal_coz(request.POST.get("parasal")),
            kullanici=request.user,
        )
        try:
            h = hp.hesap_olustur(mevcut_hareketleri_tasi=request.POST.get("tasi") == "1", **alanlar)
            ek = (f" — {h.tasinan_satir_sayisi} satır {h.hesap_kodu} hesabına taşındı"
                  if getattr(h, "tasinan_satir_sayisi", 0) else "")
            messages.success(request, f"Hesap eklendi: {h.hesap_kodu} — {h.hesap_adi}{ek}")
        except hp.HareketliUstHesapHatasi as e:
            # Hareketli yaprağa alt hesap: uyar ve aynı taşıma işlemini sun (onay sayfası).
            return render(request, "core/hesap_tasima_onay.html", {
                "ust": e.ust, "satir_sayisi": e.satir_sayisi, "alanlar": alanlar,
                "alt_kod": alanlar["kod"], "alt_ad": buyuk_harf_tr((alanlar["ad"] or "").strip()),
                "ilk_satirlar": YevmiyeSatir.objects.filter(hesap_id=e.ust.hesap_kodu, silindi=False)
                .select_related("fis").order_by("fis__tarih", "fis__fis_no")[:8]})
        except hp.HesapHatasi as e:
            messages.error(request, str(e))
    return redirect("core:hesap_plani")


@ekran_gerekli("hesap_plani")
def hesap_ad_guncelle(request, kod):
    if request.method == "POST":
        try:
            h = hp.hesap_adi_guncelle(kod=kod, yeni_ad=request.POST.get("ad", ""),
                                      kullanici=request.user)
            messages.success(request, f"Hesap adı güncellendi: {h.hesap_kodu} — {h.hesap_adi}")
        except hp.HesapHatasi as e:
            messages.error(request, str(e))
    return redirect("core:hesap_plani")


@ekran_gerekli("hesap_plani")
def hesap_sil(request, kod):
    if request.method == "POST":
        try:
            h = hp.hesap_sil(kod=kod, kullanici=request.user)
            messages.success(request, f"Hesap silindi (pasifleştirildi): {h.hesap_kodu}")
        except hp.HesapHatasi as e:
            messages.error(request, str(e))
    return redirect("core:hesap_plani")


@ekran_gerekli("mizan")
def mizan_gorunum(request):
    form, b, s = _tarih_araligi(request)
    detay = request.GET.get("gorunum") == "detay"
    return render(request, "core/mizan.html", {
        "form": form, "mizan": mizan(b, s, detay=detay), "detay": detay,
    })


@ekran_gerekli("mizan")
def hesap_ekstresi(request, hesap_kodu):
    get_object_or_404(HesapPlani, hesap_kodu=hesap_kodu)
    form, b, s = _tarih_araligi(request)
    eks = ekstre_servis(hesap_kodu, b, s)
    return render(request, "core/hesap_ekstresi.html", {"form": form, "ekstre": eks})


def _acilim_baglami(request, baslangic=None, bitis=None):
    """Bilanço/Gelir Tablosu alt hesap açılımı: yaprak hesap kodu → hesap ekstresi bağlantısı (ekstre 'mizan' ekran yetkisi ister; yoksa düz metin) +
    gelir tablosunda ekstre aynı dönemle açılır."""
    qs = f"?baslangic={baslangic:%Y-%m-%d}&bitis={bitis:%Y-%m-%d}" if (baslangic and bitis) else ""
    return {"ekstre_link": ekran_gorebilir(request.user, "mizan"), "ekstre_qs": qs}


def _bilanco_tarihi(request):
    """Bilanço TEK tarih (anlık durum). Varsayılan: bugün."""
    form = BilancoTarihForm(request.GET or None)
    if form.is_valid():
        return form, form.cleaned_data["tarih"]
    t = tr_bugun()
    if not request.GET:
        form = BilancoTarihForm(initial={"tarih": t})
    return form, t


@ekran_gerekli("bilanco")
def bilanco_gorunum(request):
    form, t = _bilanco_tarihi(request)
    return render(request, "core/bilanco.html", {"form": form, "bilanco": bilanco(t), **_acilim_baglami(request)})


@ekran_gerekli("gelir_tablosu")
def gelir_tablosu_gorunum(request):
    form, b, s = _tarih_araligi(request)
    return render(request, "core/gelir_tablosu.html",
                  {"form": form, "gt": gelir_tablosu(b, s), **_acilim_baglami(request, b, s)})


@ekran_gerekli("mizan_usd")
def mizan_usd_gorunum(request):
    form, b, s = _tarih_araligi(request)
    return render(request, "core/mizan_usd.html",
                  {"form": form, "mizan": mizan_usd(b, s)})


@ekran_gerekli("gelir_tablosu_usd")
def gelir_tablosu_usd_gorunum(request):
    form, b, s = _tarih_araligi(request)
    return render(request, "core/gelir_tablosu_usd.html",
                  {"form": form, "gt": gelir_tablosu_usd(b, s), **_acilim_baglami(request, b, s)})


@ekran_gerekli("bilanco_usd")
def bilanco_usd_gorunum(request):
    form, t = _bilanco_tarihi(request)
    return render(request, "core/bilanco_usd.html",
                  {"form": form, "bilanco": bilanco_usd(t), **_acilim_baglami(request)})


# --- Ayarlar modülü (yalnızca yönetici) ------------------------------------
@yonetici_gerekli
def kullanici_listesi(request):
    kullanicilar = User.objects.select_related("profil").order_by("username")
    return render(request, "core/kullanici_listesi.html",
                  {"kullanicilar": kullanicilar})


@yonetici_gerekli
def kullanici_ekle(request):
    if request.method == "POST":
        form = KullaniciEkleForm(request.POST)
        if form.is_valid():
            u = form.kaydet()
            messages.success(
                request, f"Kullanıcı eklendi: {u.get_full_name()} ({u.username})"
            )
            return redirect("core:kullanici_listesi")
    else:
        form = KullaniciEkleForm()
    return render(request, "core/kullanici_form.html",
                  {"form": form, "baslik": "Yeni Kullanıcı"})


@yonetici_gerekli
def kullanici_duzenle(request, pk):
    kullanici = get_object_or_404(User, pk=pk)
    if request.method == "POST":
        form = KullaniciDuzenleForm(request.POST, kullanici=kullanici)
        if form.is_valid():
            form.kaydet()
            messages.success(request, "Kullanıcı güncellendi.")
            return redirect("core:kullanici_listesi")
    else:
        form = KullaniciDuzenleForm(kullanici=kullanici)
    return render(request, "core/kullanici_form.html",
                  {"form": form, "baslik": "Kullanıcı Düzenle", "duzenlenen": kullanici})


@yonetici_gerekli
def kullanici_yetkileri(request):
    kullanicilar = User.objects.order_by("username")
    pk = request.POST.get("kullanici") or request.GET.get("kullanici")
    secili = get_object_or_404(User, pk=pk) if pk else None

    if request.method == "POST" and secili:
        gecerli = {e.kod for m in MODULLER if not m.yonetici_modulu for e in m.ekranlar}
        secilenler = set(request.POST.getlist("ekranlar")) & gecerli
        kayitlar = EkranYetki.objects.filter(kullanici=secili)
        aktif_kodlar = set(
            kayitlar.filter(silindi=False).values_list("ekran_kod", flat=True))
        simdi = timezone.now()
        # Artık seçilmeyenler: SOFT-DELETE (fiziksel silme yok — CLAUDE.md audit kuralı).
        kaldirilanlar = aktif_kodlar - secilenler
        if kaldirilanlar:
            kayitlar.filter(silindi=False, ekran_kod__in=kaldirilanlar).update(
                silindi=True, silindi_at=simdi, updated_by=request.user, updated_at=simdi)
        # Yeni seçilenler: daha önce soft-delete edilmişse CANLANDIR, hiç yoksa oluştur.
        yeni_secilenler = secilenler - aktif_kodlar
        if yeni_secilenler:
            canlanacaklar = set(
                kayitlar.filter(silindi=True, ekran_kod__in=yeni_secilenler)
                .values_list("ekran_kod", flat=True))
            if canlanacaklar:
                kayitlar.filter(ekran_kod__in=canlanacaklar).update(
                    silindi=False, silindi_at=None, updated_by=request.user,
                    updated_at=simdi)
            olusturulacaklar = yeni_secilenler - canlanacaklar
            EkranYetki.objects.bulk_create([
                EkranYetki(kullanici=secili, ekran_kod=k,
                          created_by=request.user, updated_by=request.user)
                for k in sorted(olusturulacaklar)
            ])
        ad = secili.get_full_name() or secili.username
        messages.success(request, f"{ad} için ekran yetkileri güncellendi.")
        return redirect(f"{reverse('core:kullanici_yetkileri')}?kullanici={secili.pk}")

    mevcut = set()
    if secili:
        mevcut = set(
            EkranYetki.objects.filter(kullanici=secili, silindi=False)
            .values_list("ekran_kod", flat=True)
        )
    return render(request, "core/kullanici_yetkileri.html", {
        "kullanicilar": kullanicilar,
        "secili": secili,
        "mevcut": mevcut,
        "yetki_modulleri": [m for m in MODULLER if not m.yonetici_modulu],
        "secili_yonetici": yonetici_mi(secili) if secili else False,
    })


@yonetici_gerekli
def yedek_yonetim(request):
    """AYARLAR > Yedek: liste + Şimdi Yedek Al (Aşama 1 motorunu tetikler)."""
    if request.method == "POST":
        basari, mesaj = yedek_servis.yedek_al_arkaplan()   # bekletmez (arka plan)
        (messages.success if basari else messages.error)(request, mesaj)
        return redirect("core:yedek")
    yedekler = yedek_servis.yedekleri_listele()
    from django.conf import settings
    from core.services import drive_yedek
    return render(request, "core/yedek.html", {
        "yedekler": yedekler,
        "son_yedek": yedek_servis.son_yedek(),      # yalnız VERİTABANI yedeği (evrak arşivi değil)
        "drive": drive_yedek.ozet(drive_yedek.Ayar.ortamdan(settings.BASE_DIR)),      # Google Drive yedeği durumu (salt-okunur; durum dosyası yoksa None)
    })


@yonetici_gerekli
def silme_kayitlari(request):
    """AYARLAR > Silme Kayıtları: kalıcı silmelerin (fatura, irsaliye, fiş/banka/kasa/kart/virman/kesinti hareketleri, çek bordrosu) denetim kayıtları — SALT OKUNUR, yalnız yönetici.
    Kim / ne zaman / hangi IP / silinen belgenin özeti + JSON dökümü (core.services.silme_kaydi, fis_sil)."""
    from core.models import SilmeKaydi
    tur = request.GET.get("tur") or ""
    ara = (request.GET.get("ara") or "").strip()
    bas, bit = _iso_tarih(request.GET.get("bas")), _iso_tarih(request.GET.get("bit"))
    qs = SilmeKaydi.objects.select_related("silen")
    if tur in SilmeKaydi.Tur.values:
        qs = qs.filter(tur=tur)
    if bas:
        qs = qs.filter(created_at__gte=tr_gun_araligi(bas)[0])           # TR günü (``__date`` UTC gününe bakar: 00:00-03:00 TR arası bir önceki gün)
    if bit:
        qs = qs.filter(created_at__lt=tr_gun_araligi(bit)[1])
    if ara:
        qs = qs.filter(Q(kayit_no__icontains=ara) | Q(aciklama__icontains=ara) | Q(silen__username__icontains=ara) | Q(silen__first_name__icontains=ara)
                       | Q(silen__last_name__icontains=ara) | Q(ip_adresi__startswith=ara))
    toplam = qs.count()
    kayitlar = list(qs.order_by("-created_at", "-id")[:300])
    for k in kayitlar:
        k.veri_json = json.dumps(k.veri, ensure_ascii=False, indent=2, default=str)
    return render(request, "core/silme_kayitlari.html", {
        "kayitlar": kayitlar, "toplam": toplam, "turler": SilmeKaydi.Tur.choices, "tur": tur, "ara": ara,
        "bas": bas.isoformat() if bas else "", "bit": bit.isoformat() if bit else ""})


@yonetici_gerekli
def yedek_indir(request, ad):
    """Bir yedek dosyasını tarayıcıdan indir (offsite kopya). Geçersiz ad => 404."""
    yol = yedek_servis.yedek_yolu(ad)
    if yol is None:
        raise Http404("Yedek bulunamadı.")
    return FileResponse(open(yol, "rb"), as_attachment=True, filename=yol.name)


# --- STOKLAR modülü --------------------------------------------------------
STOK_SIRALAR = ("kod", "ad", "mevcut", "kullanilabilir")
STOK_SAYFA_BOYUTLARI = (25, 50, 100)
STOK_GRUP_ETIKET = (("HAMMADDE", "Hammadde"), ("YARI MAMUL", "Yarı mamul"), ("MAMUL", "Mamul"), ("SARF", "Sarf"))      # üst kategori adı (öneki) → sekme adı; sıra da bu


def _stok_grup_sirasi(ad: str) -> tuple:
    """Üst kategori adı → (sıra, sekme adı): bilinen gruplar (HAMMADDE, YARI MAMULLER, MAMULLER, SARF) sırayla ve düzgün yazımla; başka üst kategori sona, adıyla."""
    buyuk = buyuk_harf_tr(ad or "")
    for i, (onek, etiket) in enumerate(STOK_GRUP_ETIKET):
        if buyuk.startswith(onek):
            return i, etiket
    return len(STOK_GRUP_ETIKET), (ad or "").capitalize()
_TR_SIRA = {c: i for i, c in enumerate("ABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZ")}


def _tr_anahtar(metin: str) -> list:
    """Türkçe alfabe sırası için sıralama anahtarı (C < Ç, S < Ş …); bilinmeyen karakterler (rakam, işaret) önce."""
    return [_TR_SIRA.get(c, -1) for c in buyuk_harf_tr(metin or "")]


def _stok_sorgu_dizgesi(g, **ek) -> str:
    """Stok listesi bağlantıları: mevcut süzgeç/sekme/sıralama/sayfa parametrelerini korur, ``ek`` ile değiştirir (boş değer parametreyi kaldırır)."""
    d = {k: g.get(k) for k in ("ara", "kategori", "grup", "kritik", "sifir", "hareketli", "sirala", "yon", "boyut", "sayfa", "mamul") if g.get(k)}
    for k, v in ek.items():
        if v in (None, ""):
            d.pop(k, None)
        else:
            d[k] = v
    return "?" + urlencode(d) if d else "?"


@ekran_gerekli("stoklar")
def stoklar(request):
    """STOKLAR > Liste (2026-10-22 kullanılabilirlik düzenlemesi — yalnız görünüm): kompakt satır, Stok|Kategori|Birim|Mevcut|Ayrılan|Kullanılabilir|Durum, üst kategori
    sekmeleri, süzgeçler (kritik, stoku sıfır olanları gizle, son 30 günde hareket), sütun başlığıyla sıralama, sayfalama (25/50/100) — hepsi URL'de. Sorgular sabit (yükleyici):
    eldeki + varyant kırılımı TEK gruplu sorgu, ayırma tek sorgu; gelecek/ayırma dağılımı/kritik yalnız görünen sayfa için."""
    g = request.GET
    ara = (g.get("ara") or "").strip()
    kategori_id = g.get("kategori") if (g.get("kategori") or "").isdigit() else ""
    grup_id = g.get("grup") if (g.get("grup") or "").isdigit() else ""
    mamul = g.get("mamul") == "1"
    kritik = g.get("kritik") == "1"
    sifir_gizle = g.get("sifir") == "1"
    hareketli = g.get("hareketli") == "1"
    sirala = g.get("sirala") if g.get("sirala") in STOK_SIRALAR else "kod"
    yon = "desc" if g.get("yon") == "desc" else "asc"
    boyut = int(g["boyut"]) if (g.get("boyut") or "").isdigit() and int(g["boyut"]) in STOK_SAYFA_BOYUTLARI else 50
    qs = Stok.objects.filter(silindi=False).select_related("kategori", "kategori__ust", "uretim_birimi").order_by("kod")
    if ara:
        buyuk = buyuk_harf_tr(ara)
        qs = qs.filter(
            Q(kod__icontains=ara) | Q(ad__contains=buyuk)
            | Q(kategori__ad__contains=buyuk) | Q(kategori__ust__ad__contains=buyuk))
    if kategori_id:
        qs = qs.filter(kategori_id=kategori_id)
    if mamul:
        qs = qs.filter(kod__startswith="152-")               # eski bağlantılar (?mamul=1): yalnız mamuller (152 stok hesabı ailesi)
    if kritik:
        qs = qs.filter(kritik_stok__gt=0)                    # yalnız kritik eşiği olanlar; kalan < kritik süzgeci aşağıda (hesap sonrası)
    liste = list(qs)
    idler = [s.pk for s in liste]
    ev = hareket_servis.toplu_eldeki_varyant(idler)                                     # TEK gruplu sorgu: kart toplamı + varyant kırılımı birlikte
    eldeki = {}
    for (spk, _vpk), m in ev.items():
        eldeki[spk] = eldeki.get(spk, hareket_servis.SIFIR) + m
    kul = stok_ayirma_servis.toplu_kullanilabilir(idler, eldeki=eldeki)                  # mevcut ayırma/kullanılabilir hesabı (tek sorgu)
    for s in liste:
        s.eldeki = eldeki.get(s.pk, hareket_servis.SIFIR)
        s.hizmet = s.kategori.hizmet_kategorisi
        s.ayrilan, s.kullanilabilir = kul[s.pk]["ayrilan"], kul[s.pk]["kullanilabilir"]
    if sifir_gizle:
        liste = [s for s in liste if s.eldeki != 0]
    if hareketli and liste:
        from core.models import StokHareket
        sinir = tr_bugun() - datetime.timedelta(days=30)
        hareketli_idler = set(StokHareket.objects.filter(silindi=False, tarih__gte=sinir, stok_id__in=[s.pk for s in liste]).values_list("stok_id", flat=True).distinct())
        liste = [s for s in liste if s.pk in hareketli_idler]
    # üst kategori sekmeleri: yalnız fiilen stok içeren üst kategoriler; sayılar diğer süzgeçler uygulanmış küme üzerinden
    ust_sayilari = {}
    for s in liste:
        ust_sayilari[s.kategori.ust_id] = ust_sayilari.get(s.kategori.ust_id, 0) + 1
    ustler = {k.pk: k for k in Kategori.objects.filter(silindi=False, ust__isnull=True, pk__in=stok_servis.aktif_stoklar().exclude(kategori=None).values("kategori__ust_id"))}
    sekmeler = [{"ad": "Tümü", "sayi": len(liste), "aktif": not grup_id, "url": _stok_sorgu_dizgesi(g, grup="", sayfa="")}]
    for k in sorted(ustler.values(), key=lambda k: (_stok_grup_sirasi(k.ad)[0], k.ad)):
        sekmeler.append({"ad": _stok_grup_sirasi(k.ad)[1], "sayi": ust_sayilari.get(k.pk, 0), "aktif": grup_id == str(k.pk),
                         "url": _stok_sorgu_dizgesi(g, grup=str(k.pk), sayfa="")})
    if grup_id:
        liste = [s for s in liste if str(s.kategori.ust_id) == grup_id]
    # filtre seçenekleri: yalnız en az bir stokta fiilen kullanılan ALT kategoriler (seçili sekmeyle sınırlı)
    kat_qs = Kategori.objects.filter(silindi=False, pk__in=stok_servis.aktif_stoklar().exclude(kategori=None).values("kategori_id")).select_related("ust").order_by("ust__ad", "ad")
    if grup_id:
        kat_qs = kat_qs.filter(ust_id=grup_id)
    kategoriler = list(kat_qs)
    if kritik:                                                                          # süzgeç tüm kümeye bakar → kritik hesabı tüm küme için
        kritik_harita = kritik_stok_servis.hesapla(liste, kullanilabilir={s.pk: s.kullanilabilir for s in liste})
        liste = [s for s in liste if kritik_harita.get(s.pk) and kritik_harita[s.pk]["kritik_mi"]]
    if sirala == "kod":
        liste.sort(key=lambda s: s.kod, reverse=yon == "desc")
    elif sirala == "ad":
        liste.sort(key=lambda s: _tr_anahtar(s.ad), reverse=yon == "desc")
    else:
        alan = "eldeki" if sirala == "mevcut" else "kullanilabilir"
        liste.sort(key=lambda s: (getattr(s, alan) if not s.hizmet else hareket_servis.SIFIR, s.kod), reverse=yon == "desc")
    sayfa = Paginator(liste, boyut).get_page(g.get("sayfa"))
    gorunen = list(sayfa.object_list)
    gid = [s.pk for s in gorunen]
    ayirma_detay = _ayirma_detaylari(gid)                                                # ÜS bazında dağılım: yalnız görünen sayfa, tek sorgu
    gelecek_harita = kritik_stok_servis.gelecek_haritasi(gid)                             # satınalma (varyantlı, tek kaynak) + üretim + fason
    if not kritik:
        kritik_harita = kritik_stok_servis.hesapla(gorunen, kullanilabilir={s.pk: s.kullanilabilir for s in gorunen})
    varyantli_idler = [s.pk for s in gorunen if s.varyantli]
    varyant_nesneleri = {}
    if varyantli_idler:
        gerekli = {vpk for (spk, vpk), m in ev.items() if spk in varyantli_idler and vpk and m != 0}
        if gerekli:
            varyant_nesneleri = {v.pk: v for v in StokVaryant.objects.filter(pk__in=gerekli).select_related(*planlama_varyant_servis._SV_ILISKI)}
    for s in gorunen:
        s.ayirma_detay = ayirma_detay.get(s.pk, [])
        s.kritik = kritik_harita.get(s.pk)                                                # None: eşik yok / hizmet
        s.gelecek = gelecek_harita.get(s.pk)
        s.eldeki_varyantlar = []
        if s.varyantli and not s.hizmet:
            parcalar = [(vpk, m) for (spk, vpk), m in ev.items() if spk == s.pk and vpk and m != 0 and vpk in varyant_nesneleri]
            if len(parcalar) > 1:                                                         # tek varyantlıda kırılım toplamla aynı → ▾ gösterilmez
                s.eldeki_varyantlar = [{"etiket": varyant_servis.varyant_kisa(varyant_nesneleri[vpk]), "miktar": m}
                                       for vpk, m in sorted(parcalar, key=lambda x: -x[1])]
    # başlık sıralama bağlantıları
    sutunlar = {}
    for alan in STOK_SIRALAR:
        aktif = sirala == alan
        yeni_yon = "desc" if (aktif and yon == "asc") else "asc"
        sutunlar[alan] = {"url": _stok_sorgu_dizgesi(g, sirala=alan, yon=yeni_yon, sayfa=""), "aktif": aktif, "ok": ("▲" if yon == "asc" else "▼") if aktif else ""}
    sayfa_numaralari = [{"no": n, "url": _stok_sorgu_dizgesi(g, sayfa=str(n) if n != 1 else ""), "simdiki": n == sayfa.number} if n != Paginator.ELLIPSIS else None
                        for n in sayfa.paginator.get_elided_page_range(sayfa.number, on_each_side=2, on_ends=1)]
    filtre_aktif = bool(ara or kategori_id or grup_id or mamul or kritik or sifir_gizle or hareketli)
    return render(request, "core/stok_listesi.html", {
        "sayfa": sayfa, "stoklar": gorunen, "toplam": sayfa.paginator.count, "ara": ara, "secili_kategori": kategori_id, "secili_grup": grup_id,
        "kategoriler": kategoriler, "mamul": mamul, "kritik": kritik, "sifir_gizle": sifir_gizle, "hareketli": hareketli,
        "sekmeler": sekmeler, "sutunlar": sutunlar, "sirala": sirala, "yon": yon, "boyut": boyut, "boyutlar": STOK_SAYFA_BOYUTLARI,
        "sayfa_numaralari": sayfa_numaralari, "filtre_aktif": filtre_aktif,
        "onceki_url": _stok_sorgu_dizgesi(g, sayfa=str(sayfa.previous_page_number()) if sayfa.has_previous() else ""),
        "sonraki_url": _stok_sorgu_dizgesi(g, sayfa=str(sayfa.next_page_number())) if sayfa.has_next() else "",
        "sirala_secenekleri": [("kod", "Kod"), ("ad", "Ad"), ("mevcut", "Mevcut"), ("kullanilabilir", "Kullanılabilir")],
        "kritik_sayisi": sum(1 for s in gorunen if s.kritik and s.kritik["kritik_mi"]) if not kritik else sayfa.paginator.count,
    })


def _ayirma_detaylari(stok_idler) -> dict:
    """{stok id: [{"emir", "musteri", "miktar"}]} — açık ÜS ayırmaları (tek sorgu, select_related)."""
    sonuc = {}
    qs = (stok_ayirma_servis.acik_ayirmalar().filter(stok_id__in=list(stok_idler))
          .select_related("uretim_emri", "uretim_emri__kaynak_siparis__cari", "uretim_emri__kaynak_siparis__aday_musteri").order_by("uretim_emri__no"))
    for a in qs:
        sip = a.uretim_emri.kaynak_siparis
        musteri = sip.cari.unvan if sip is not None and sip.cari_id else ("Stok için üretim" if sip is None else (sip.aday_musteri.unvan if sip.aday_musteri_id else "—"))
        sonuc.setdefault(a.stok_id, []).append({"emir": a.uretim_emri, "musteri": musteri, "miktar": a.miktar})
    return sonuc


@ekran_gerekli("stoklar")
def stok_ekle(request):
    if request.method == "POST":
        form = StokForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                gorsel_dosya = (gorsel.kucult_webp(cd["gorsel"], max_kenar=1600, kalite=80,
                                                   ad="stok") if cd.get("gorsel") else None)
                s = stok_servis.stok_olustur(
                    ad=cd["ad"], kategori_id=cd["kategori"].pk,
                    uretim_birimi_id=cd["uretim_birimi"].pk,
                    fatura_birimi_id=cd["fatura_birimi"].pk,
                    cevirici=cd["cevirici"],
                    kdv_id=cd["kdv"].pk if cd.get("kdv") else None,
                    tevkifat_id=cd["tevkifat"].pk if cd.get("tevkifat") else None,
                    kritik_stok=cd.get("kritik_stok"),
                    stoklu_uretim=cd.get("stoklu_uretim"), parti_miktari=cd.get("parti_miktari"),
                    tedarikci_id=cd["tedarikci"].pk if cd.get("tedarikci") else None,
                    tedarikci_adi=cd.get("tedarikci_adi"),
                    alis_fiyati=cd.get("alis_fiyati"),
                    alis_fiyati_pb=cd.get("alis_fiyati_pb"),
                    satinalma_urunu=cd.get("satinalma_urunu"),
                    uretim_urunu=cd.get("uretim_urunu"),
                    satis_urunu=cd.get("satis_urunu"),
                    model_kodu=cd.get("model_kodu"), ad_en=cd.get("ad_en"),
                    hs_kodu=cd.get("hs_kodu"), materyal=cd.get("materyal"),
                    materyal_en=cd.get("materyal_en"),
                    basamak_sayisi=cd.get("basamak_sayisi"),
                    basamak_gosterim=cd.get("basamak_gosterim"),
                    yukseklik=cd.get("yukseklik"), acik_derinlik=cd.get("acik_derinlik"),
                    taban_genisligi=cd.get("taban_genisligi"),
                    kapali_boy=cd.get("kapali_boy"), agirlik=cd.get("agirlik"),
                    azami_yuk=cd.get("azami_yuk"), cbm=cd.get("cbm"),
                    yukleme_20dc=cd.get("yukleme_20dc"),
                    yukleme_40hq=cd.get("yukleme_40hq"),
                    yukleme_tir=cd.get("yukleme_tir"), paket_ici_adet=cd.get("paket_ici_adet"),
                    gorsel=gorsel_dosya,
                    fiyat_try=cd.get("fiyat_try"), fiyat_usd=cd.get("fiyat_usd"),
                    fiyat_eur=cd.get("fiyat_eur"), fiyat_gbp=cd.get("fiyat_gbp"),
                    varyantli=cd.get("varyantli"), varyant_boyutlari=cd.get("varyant_boyutlari"),
                    kullanici=request.user)
                messages.success(request, f"Stok eklendi: {s.kod} — {s.ad}")
                return redirect("core:stoklar")
            except stok_servis.StokHatasi as e:
                form.add_error(None, str(e))
    else:
        form = StokForm()
    return render(request, "core/stok_form.html", {"form": form, "baslik": "Yeni Stok"})


@ekran_gerekli("stoklar")
def stok_duzenle(request, pk):
    stok = get_object_or_404(
        Stok.objects.select_related("kategori", "kategori__ust"), pk=pk, silindi=False)
    if request.method == "POST":
        form = StokForm(request.POST, request.FILES, duzenle=True)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                gorsel_dosya = (gorsel.kucult_webp(cd["gorsel"], max_kenar=1600, kalite=80,
                                                   ad="stok") if cd.get("gorsel") else None)
                stok_servis.stok_guncelle(
                    stok, ad=cd["ad"],
                    uretim_birimi_id=cd["uretim_birimi"].pk,
                    fatura_birimi_id=cd["fatura_birimi"].pk,
                    cevirici=cd["cevirici"],
                    kdv_id=cd["kdv"].pk if cd.get("kdv") else None,
                    tevkifat_id=cd["tevkifat"].pk if cd.get("tevkifat") else None,
                    kritik_stok=cd.get("kritik_stok"),
                    stoklu_uretim=cd.get("stoklu_uretim"), parti_miktari=cd.get("parti_miktari"),
                    tedarikci_id=cd["tedarikci"].pk if cd.get("tedarikci") else None,
                    tedarikci_adi=cd.get("tedarikci_adi"),
                    alis_fiyati=cd.get("alis_fiyati"),
                    alis_fiyati_pb=cd.get("alis_fiyati_pb"),
                    satinalma_urunu=cd.get("satinalma_urunu"),
                    uretim_urunu=cd.get("uretim_urunu"),
                    satis_urunu=cd.get("satis_urunu"),
                    model_kodu=cd.get("model_kodu"), ad_en=cd.get("ad_en"),
                    hs_kodu=cd.get("hs_kodu"), materyal=cd.get("materyal"),
                    materyal_en=cd.get("materyal_en"),
                    basamak_sayisi=cd.get("basamak_sayisi"),
                    basamak_gosterim=cd.get("basamak_gosterim"),
                    yukseklik=cd.get("yukseklik"), acik_derinlik=cd.get("acik_derinlik"),
                    taban_genisligi=cd.get("taban_genisligi"),
                    kapali_boy=cd.get("kapali_boy"), agirlik=cd.get("agirlik"),
                    azami_yuk=cd.get("azami_yuk"), cbm=cd.get("cbm"),
                    yukleme_20dc=cd.get("yukleme_20dc"),
                    yukleme_40hq=cd.get("yukleme_40hq"),
                    yukleme_tir=cd.get("yukleme_tir"), paket_ici_adet=cd.get("paket_ici_adet"),
                    gorsel=gorsel_dosya,
                    fiyat_try=cd.get("fiyat_try"), fiyat_usd=cd.get("fiyat_usd"),
                    fiyat_eur=cd.get("fiyat_eur"), fiyat_gbp=cd.get("fiyat_gbp"),
                    varyantli=cd.get("varyantli"), varyant_boyutlari=cd.get("varyant_boyutlari"),
                    kullanici=request.user)
                messages.success(request, "Stok güncellendi.")
                return redirect("core:stoklar")
            except stok_servis.StokHatasi as e:
                form.add_error(None, str(e))
    else:
        fiyatlar = {f.para_birimi: f.fiyat for f in stok.fiyatlar.filter(silindi=False)}
        form = StokForm(duzenle=True, initial={
            "ad": stok.ad, "uretim_birimi": stok.uretim_birimi_id,
            "fatura_birimi": stok.fatura_birimi_id, "cevirici": stok.cevirici,
            "kdv": stok.kdv_id, "tevkifat": stok.tevkifat_id,
            "kritik_stok": stok.kritik_stok, "stoklu_uretim": stok.stoklu_uretim, "parti_miktari": stok.parti_miktari, "tedarikci": stok.tedarikci_id,
            "tedarikci_adi": stok.tedarikci_adi,
            "alis_fiyati": stok.alis_fiyati, "alis_fiyati_pb": stok.alis_fiyati_pb,
            "satinalma_urunu": stok.satinalma_urunu, "uretim_urunu": stok.uretim_urunu,
            "satis_urunu": stok.satis_urunu, "model_kodu": stok.model_kodu,
            "ad_en": stok.ad_en, "hs_kodu": stok.hs_kodu,
            "materyal": stok.materyal, "materyal_en": stok.materyal_en,
            "basamak_sayisi": stok.basamak_sayisi, "basamak_gosterim": stok.basamak_gosterim,
            "yukseklik": stok.yukseklik, "acik_derinlik": stok.acik_derinlik,
            "taban_genisligi": stok.taban_genisligi, "kapali_boy": stok.kapali_boy,
            "agirlik": stok.agirlik, "azami_yuk": stok.azami_yuk, "cbm": stok.cbm,
            "yukleme_20dc": stok.yukleme_20dc, "yukleme_40hq": stok.yukleme_40hq,
            "yukleme_tir": stok.yukleme_tir, "paket_ici_adet": stok.paket_ici_adet,
            "fiyat_try": fiyatlar.get("TRY"), "fiyat_usd": fiyatlar.get("USD"),
            "fiyat_eur": fiyatlar.get("EUR"), "fiyat_gbp": fiyatlar.get("GBP"),
            "varyantli": stok.varyantli, "varyant_boyutlari": list(stok.varyant_boyutlari or [])})
    return render(request, "core/stok_form.html",
                  {"form": form, "baslik": "Stok Düzenle", "duzenlenen": stok})


@ekran_gerekli("stoklar")
def stok_sil(request, pk):
    stok = get_object_or_404(Stok, pk=pk, silindi=False)
    if request.method == "POST":
        stok_servis.stok_sil(stok, kullanici=request.user)
        messages.success(request, f"Stok silindi: {stok.kod}")
    return redirect("core:stoklar")


@ekran_gerekli("stoklar")
def stok_kopyala(request, pk):
    stok = get_object_or_404(Stok, pk=pk, silindi=False)
    if request.method == "POST":
        yeni = stok_servis.stok_kopyala(stok, kullanici=request.user)
        messages.success(request, f"Stok kopyalandı: {yeni.kod} — {yeni.ad}")
        return redirect("core:stok_detay", pk=yeni.pk)
    return redirect("core:stok_detay", pk=stok.pk)


@ekran_gerekli("stoklar")
def stok_kod_api(request):
    """Yeni stok ekranı için: seçilen ALT kategoriye göre sıradaki otomatik kodu döndürür."""
    kod = None
    ham = request.GET.get("kategori")
    if ham:
        kategori = Kategori.objects.filter(
            pk=ham, silindi=False, ust__isnull=False).select_related("ust").first()
        if kategori is not None:
            kod = stok_servis.sonraki_stok_kodu(kategori)
    return JsonResponse({"kod": kod})


@ekran_gerekli("stoklar")
def stok_detay(request, pk):
    """Stok kartı detay sayfası (read-only): mevcut miktar (toplam + depo dağılımı + kritik
    seviye uyarısı) ve fiyatlar üstte, sonra stok hareketleri, temel bilgiler ve (satış
    ürünüyse) teklif/teknik özellikler, en altta kayıt bilgisi."""
    stok = get_object_or_404(
        Stok.objects.select_related(
            "kategori", "kategori__ust", "uretim_birimi", "fatura_birimi", "kdv", "tevkifat",
            "tedarikci", "created_by", "updated_by"),
        pk=pk, silindi=False)
    eldeki = hareket_servis.eldeki_miktar(stok)
    hareketler = hareket_servis.stok_hareketleri(stok)
    hizmet = hareket_servis.hizmet_mi(stok)
    # Ortalama 0 ve kartta fiyatsız giriş varsa (yalnız maliyetsiz girişlerle oluşmuş ortalama) "maliyet henüz belli değil" — ürün ağacı
    # maliyetiyle aynı kural (core.services.urun_agaci.birim_maliyet); yalnız gösterim, değerleme/mizan değişmez.
    from core.services.stok_ortalama import fiyatsiz_girisli_stoklar
    maliyet_belirsiz = (not hizmet and stok.ort_maliyet_try is not None and stok.ort_maliyet_try == 0
                        and stok.pk in fiyatsiz_girisli_stoklar([stok.pk]))
    kul = stok_ayirma_servis.toplu_kullanilabilir([stok.pk], eldeki={stok.pk: eldeki})[stok.pk]
    from core.services import varyant as varyant_servis
    varyant_satirlari = varyant_servis.varyant_ozeti(stok) if stok.varyantli else []
    son_hareketler = list(hareketler.select_related("varyant", "sayim_satir__sayim", "fatura_satir", "teklif_siparis_kalem")[:100])
    farkli_birim = (not hizmet) and birim_cevrim_servis.farkli_birim_mi(stok)
    for h in son_hareketler:                                 # BELGE BAZLI KG + ADET: belge satırının fatura miktarı ile stoğa giren miktar ("123,4 KG = 1.070 AD (oran 0,11533)")
        h.kg_ad = None
        if not farkli_birim:
            continue
        if h.fatura_satir_id and h.fatura_satir.stok_miktar is not None:
            h.kg_ad = birim_cevrim_servis.satir_metni(stok, h.fatura_satir.miktar, h.fatura_satir.stok_miktar)
        elif h.teklif_siparis_kalem_id and h.teklif_siparis_kalem.uretim_miktar is not None and h.kaynak == "IRSALIYE":
            h.kg_ad = birim_cevrim_servis.satir_metni(stok, h.teklif_siparis_kalem.miktar, h.teklif_siparis_kalem.uretim_miktar)
    if stok.varyantli:                                    # hareket defterinde varyant sütunu (kısa etiket)
        etiketler = {s["varyant"].pk: varyant_servis.varyant_kisa(s["varyant"]) for s in varyant_satirlari}
        for h in son_hareketler:
            h.varyant_etiketi = etiketler.get(h.varyant_id) or (varyant_servis.varyant_kisa(h.varyant) if h.varyant_id else "—")
    return render(request, "core/stok_detay.html", {
        "stok": stok, "eldeki": eldeki, "hizmet": hizmet, "maliyet_belirsiz": maliyet_belirsiz,
        "varyant_boyut_adlari": [varyant_servis.BOYUT_ETIKETI[b] for b in varyant_servis.stok_boyutlari(stok)],
        "varyant_satirlari": varyant_satirlari,
        "ayrilan": kul["ayrilan"], "kullanilabilir": kul["kullanilabilir"], "ayirma_detay": _ayirma_detaylari([stok.pk]).get(stok.pk, []),
        "kritik_alti": (not hizmet) and stok.kritik_stok > 0 and eldeki < stok.kritik_stok,
        # Yalnız stoğu OLAN depolar — net 0'a inmiş depo "stok nerede" sorusunda gürültüdür
        # (geçmişi hareket defterinde zaten görünür).
        "depo_bakiye": [(d, m) for d, m in hareket_servis.depo_bazinda_eldeki(stok) if m != 0],
        "hareketler": son_hareketler, "hareket_sayisi": hareketler.count(),
        "son_sayim": None if hizmet else sayim_servis.son_sayim(stok), "sayim_yonetici": yonetici_mi(request.user),
        "fiyatlar": stok.fiyatlar.filter(silindi=False).order_by("para_birimi"),
    })


# === STOKLAR Faz B — Depolar (CRUD) + Stok hareketleri ===
@ekran_gerekli("depolar")
def depolar(request):
    return render(request, "core/depo_listesi.html",
                  {"depolar": depo_servis.tum_depolar()})


@ekran_gerekli("depolar")
def depo_ekle(request):
    if request.method == "POST":
        form = DepoForm(request.POST)
        if form.is_valid():
            try:
                d = depo_servis.depo_olustur(**form.cleaned_data, kullanici=request.user)
                messages.success(request, f"Depo eklendi: {d.kod} — {d.ad}")
                return redirect("core:depolar")
            except depo_servis.DepoHatasi as e:
                form.add_error(None, str(e))
    else:
        form = DepoForm()
    return render(request, "core/depo_form.html", {"form": form, "baslik": "Yeni Depo"})


@ekran_gerekli("depolar")
def depo_duzenle(request, pk):
    depo = get_object_or_404(Depo, pk=pk, silindi=False)
    if request.method == "POST":
        form = DepoForm(request.POST)
        if form.is_valid():
            try:
                depo_servis.depo_guncelle(depo, **form.cleaned_data, kullanici=request.user)
                messages.success(request, "Depo güncellendi.")
                return redirect("core:depolar")
            except depo_servis.DepoHatasi as e:
                form.add_error(None, str(e))
    else:
        form = DepoForm(initial={"kod": depo.kod, "ad": depo.ad, "fason_cari": depo.fason_cari_id, "aktif": depo.aktif})
    return render(request, "core/depo_form.html",
                  {"form": form, "baslik": "Depo Düzenle", "duzenlenen": depo})


@ekran_gerekli("depolar")
def depo_sil(request, pk):
    depo = get_object_or_404(Depo, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            depo_servis.depo_sil(depo, kullanici=request.user)
            messages.success(request, f"Depo silindi: {depo.kod}")
        except depo_servis.DepoHatasi as e:
            messages.error(request, str(e))
    return redirect("core:depolar")


@ekran_gerekli("stoklar")
def stok_hareket_ekle(request, pk):
    stok = get_object_or_404(Stok.objects.select_related("uretim_birimi", "kategori"),
                             pk=pk, silindi=False)
    if hareket_servis.hizmet_mi(stok):
        messages.error(request, f"{stok.kod}: hizmet kartı — stok tutulmaz; stok hareketi eklenemez.")
        return redirect("core:stok_detay", pk=stok.pk)
    if request.method == "POST":
        form = StokHareketForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                hareket_servis.hareket_ekle(
                    stok_id=stok.pk, depo_id=cd["depo"].pk, tarih=cd["tarih"],
                    tur=cd["tur"], miktar=cd["miktar"], varyant=_varyant_secimi(stok, cd),
                    aciklama=cd.get("aciklama", ""), kullanici=request.user)
                messages.success(request, "Stok hareketi eklendi.")
                return redirect("core:stok_detay", pk=stok.pk)
            except (hareket_servis.HareketHatasi, varyant_servis.VaryantHatasi) as e:
                form.add_error(None, str(e))
    else:
        form = StokHareketForm()
    return render(request, "core/stok_hareket_form.html",
                  {"form": form, "stok": stok, "varyant_meta": varyant_servis.varyant_meta([stok.pk])})


def _varyant_secimi(stok, cd):
    """Tek stoklu formların (elle hareket / transfer / sarf) gizli varyant alanı → StokVaryant|None (boş = kartın varsayılanı)."""
    return varyant_servis.secim_coz(stok, (cd.get("varyant") or "").strip() or None)


@ekran_gerekli("stoklar")
def stok_depo_transferi(request, pk):
    """Aynı stoğu depolar arasında taşır (maliyeti değiştirmez, fiş üretmez)."""
    from core.services import depo_transfer
    stok = get_object_or_404(Stok.objects.select_related("uretim_birimi", "kategori"), pk=pk, silindi=False)
    if hareket_servis.hizmet_mi(stok):
        messages.error(request, f"{stok.kod}: hizmet kartı — stok tutulmaz; depo transferi yapılamaz.")
        return redirect("core:stok_detay", pk=stok.pk)
    if request.method == "POST":
        form = DepoTransferForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                depo_transfer.depo_transferi_yap(
                    stok_id=stok.pk, kaynak_depo_id=cd["kaynak_depo"].pk,
                    hedef_depo_id=cd["hedef_depo"].pk, tarih=cd["tarih"], miktar=cd["miktar"],
                    aciklama=cd.get("aciklama", ""), kullanici=request.user, varyant=_varyant_secimi(stok, cd))
                messages.success(request, "Depo transferi yapıldı.")
                return redirect("core:stok_detay", pk=stok.pk)
            except (hareket_servis.HareketHatasi, varyant_servis.VaryantHatasi) as e:
                form.add_error(None, str(e))
    else:
        form = DepoTransferForm()
    return render(request, "core/stok_transfer_form.html",
                  {"form": form, "stok": stok, "varyant_meta": varyant_servis.varyant_meta([stok.pk])})


@ekran_gerekli("stoklar")
def stok_hareket_sil(request, pk):
    from core.models import StokHareket
    hareket = get_object_or_404(StokHareket, pk=pk, silindi=False)
    stok_pk = hareket.stok_id
    if request.method == "POST":
        try:
            if hareket.kaynak == StokHareket.Kaynak.TRANSFER and hareket.transfer_grubu:
                from core.services import depo_transfer
                depo_transfer.depo_transferi_sil(hareket.transfer_grubu, kullanici=request.user)
                messages.success(request, "Depo transferi silindi (iki hareket).")
                return redirect("core:stok_detay", pk=stok_pk)
            hareket_servis.hareket_sil(hareket, kullanici=request.user)
            messages.success(request, "Stok hareketi silindi.")
        except hareket_servis.HareketHatasi as e:
            messages.error(request, str(e))
    return redirect("core:stok_detay", pk=stok_pk)


@ekran_gerekli("stoklar")
def stok_degerleme_raporu(request):
    """Kart bazında miktar/ortalama maliyet/değer + 150-153 mizan karşılaştırması (salt okunur)."""
    from core.services import stok_ortalama
    return render(request, "core/stok_degerleme.html",
                  {"rapor": stok_ortalama.degerleme_raporu()})


@ekran_gerekli("stoklar")
def stok_sarf_ekle(request, pk):
    """Stoktan hesaba/yatırım projesine SARF çıkışı: miktar + muhasebe fişi bir arada
    (bkz. core.services.hareket.sarf_cikis_ekle). Bugünkü fişsiz '+ Hareket > Çıkış'
    seçeneği DEĞİŞMEDİ — bu ayrı, fiş üreten bir ekrandır."""
    stok = get_object_or_404(Stok.objects.select_related("uretim_birimi", "kategori"),
                             pk=pk, silindi=False)
    if hareket_servis.hizmet_mi(stok):
        messages.error(request, f"{stok.kod}: hizmet kartı — stok tutulmaz; sarf çıkışı yapılamaz.")
        return redirect("core:stok_detay", pk=stok.pk)
    if request.method == "POST":
        form = SarfCikisForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                hareket_servis.sarf_cikis_ekle(
                    stok_id=stok.pk, depo_id=cd["depo"].pk, tarih=cd["tarih"],
                    miktar=cd["miktar"], karsi_hesap_id=cd["karsi_hesap"].pk,
                    yatirim_projesi_id=cd["yatirim_projesi"].pk if cd.get("yatirim_projesi") else None,
                    aciklama=cd.get("aciklama", ""), kullanici=request.user, varyant=_varyant_secimi(stok, cd))
                messages.success(request, "Sarf çıkışı ve muhasebe fişi oluşturuldu.")
                return redirect("core:stok_detay", pk=stok.pk)
            except (hareket_servis.HareketHatasi, varyant_servis.VaryantHatasi) as e:
                form.add_error(None, str(e))
    else:
        form = SarfCikisForm()
    kodlar_258 = {str(h.pk): hp.hesap_kodu_258_mi(h.hesap_kodu)
                 for h in form.fields["karsi_hesap"].queryset}
    return render(request, "core/stok_sarf_form.html",
                  {"form": form, "stok": stok, "kodlar_258": kodlar_258, "varyant_meta": varyant_servis.varyant_meta([stok.pk])})


@ekran_gerekli("stoklar")
def stok_sarf_onizleme_api(request, pk):
    """Sarf ekranı için AJAX önizleme: {depo, miktar} -> birim maliyet + toplam tutar."""
    stok = get_object_or_404(Stok, pk=pk, silindi=False)
    depo_id = request.GET.get("depo")
    miktar = request.GET.get("miktar")
    if not depo_id or not miktar:
        return JsonResponse({"hata": None, "tutar_try": None})
    try:
        sonuc = hareket_servis.sarf_onizleme(stok_id=stok.pk, depo_id=depo_id, miktar=miktar)
    except hareket_servis.HareketHatasi as e:
        return JsonResponse({"hata": str(e), "tutar_try": None})
    return JsonResponse({
        "hata": None,
        "tutar_try": format_tr(sonuc["tutar_try"], 2) if sonuc["tutar_try"] is not None else None,
        "birim_maliyet_try": (format_tr(sonuc["birim_maliyet_try"], 4)
                              if sonuc["birim_maliyet_try"] is not None else None),
        "tam_mi": sonuc["tam_mi"],
    })


@ekran_gerekli("kategoriler")
def kategoriler(request):
    es = Count("hesap_baglari", filter=Q(hesap_baglari__silindi=False))
    alt_qs = Kategori.objects.filter(silindi=False).order_by("kod").annotate(es=es)
    koklar = (Kategori.objects.filter(silindi=False, ust__isnull=True)
              .order_by("kod").annotate(es=es)
              .prefetch_related(Prefetch("alt_kategoriler", queryset=alt_qs)))
    return render(request, "core/kategori_listesi.html", {"koklar": koklar})


def _harita_gruplari(aktif_ft, secili_map):
    """Şablon için fatura tiplerini SATIŞ/ALIŞ gruplar; her birine seçili hesap kodunu ekler."""
    satis, alis = [], []
    for ft in aktif_ft:
        satir = {"ft": ft, "secili": secili_map.get(ft.pk, "")}
        (satis if ft.yon == FaturaTipi.Yon.SATIS else alis).append(satir)
    return satis, alis


@ekran_gerekli("kategoriler")
def kategori_ekle(request):
    # Üst, GİRİŞ NOKTASIYLA belirlenir: ?ust=<kök pk> → ALT (o üstün altına, harita var);
    # yoksa → KÖK kategori (harita yok). POST'ta üst gizli alandan gelir.
    ham_ust = request.POST.get("ust") if request.method == "POST" else request.GET.get("ust")
    ust = (Kategori.objects.filter(pk=ham_ust, silindi=False, ust__isnull=True).first()
           if ham_ust else None)
    alt_mod = ust is not None
    aktif_ft = list(fatura_tipi_servis.aktif_fatura_tipleri()) if alt_mod else []
    secili_map = {}
    if request.method == "POST":
        form = KategoriForm(request.POST)
        if alt_mod:
            secili_map = {ft.pk: (request.POST.get(f"hesap_{ft.pk}") or "").strip()
                          for ft in aktif_ft}
        if form.is_valid():
            try:
                k = kategori_servis.kategori_olustur(
                    ad=form.cleaned_data["ad"], kod=form.cleaned_data["kod"],
                    ust_id=ust.pk if ust else None, hizmet=form.cleaned_data["hizmet_kategorisi"], kullanici=request.user)
                if alt_mod:
                    kategori_servis.kategori_hesaplari_kaydet(
                        k, eslesmeler=secili_map, kullanici=request.user)
                messages.success(request, f"Kategori eklendi: {k.ad}")
                return redirect("core:kategoriler")
            except kategori_servis.KategoriHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KategoriForm()
    satis, alis = _harita_gruplari(aktif_ft, secili_map)
    baslik = (f"{ust.ad} → Yeni Alt Kategori" if alt_mod else "Yeni Üst Kategori")
    return render(request, "core/kategori_form.html", {
        "form": form, "baslik": baslik, "ekle": True, "ust": ust, "kat_alt": alt_mod,
        "harita_satis": satis, "harita_alis": alis, "yaprak": hp.yaprak_hesaplar(),
    })


@ekran_gerekli("kategoriler")
def kategori_duzenle(request, pk):
    kat = get_object_or_404(Kategori, pk=pk, silindi=False)
    kat_alt = kat.ust_id is not None
    aktif_ft = list(fatura_tipi_servis.aktif_fatura_tipleri()) if kat_alt else []
    if request.method == "POST":
        form = KategoriForm(request.POST)
        secili_map = {ft.pk: (request.POST.get(f"hesap_{ft.pk}") or "").strip()
                      for ft in aktif_ft}
        if form.is_valid():
            try:
                kategori_servis.kategori_guncelle(
                    kat, ad=form.cleaned_data["ad"], kod=form.cleaned_data["kod"],
                    hizmet=form.cleaned_data["hizmet_kategorisi"] if kat_alt else None, kullanici=request.user)
                if kat_alt:
                    kategori_servis.kategori_hesaplari_kaydet(
                        kat, eslesmeler=secili_map, kullanici=request.user)
                messages.success(request, "Kategori güncellendi.")
                return redirect("core:kategoriler")
            except kategori_servis.KategoriHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KategoriForm(initial={"ad": kat.ad, "kod": kat.kod, "hizmet_kategorisi": kat.hizmet_kategorisi})
        mevcut = kategori_servis.kategori_hesaplari(kat)
        secili_map = {ft_id: kh.hesap_id for ft_id, kh in mevcut.items()}
    satis, alis = _harita_gruplari(aktif_ft, secili_map)
    return render(request, "core/kategori_form.html", {
        "form": form, "baslik": "Kategori Düzenle", "duzenlenen": kat,
        "ekle": False, "ust": kat.ust, "kat_alt": kat_alt,
        "harita_satis": satis, "harita_alis": alis, "yaprak": hp.yaprak_hesaplar(),
    })


@ekran_gerekli("kategoriler")
def kategori_sil(request, pk):
    kat = get_object_or_404(Kategori, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            kategori_servis.kategori_sil(kat, kullanici=request.user)
            messages.success(request, f"Kategori silindi: {kat.ad}")
        except kategori_servis.KategoriHatasi as e:
            messages.error(request, str(e))
    return redirect("core:kategoriler")


@ekran_gerekli("birimler")
def birimler(request):
    return render(request, "core/birim_listesi.html",
                  {"birimler": birim_servis.aktif_birimler()})


@ekran_gerekli("birimler")
def birim_ekle(request):
    if request.method == "POST":
        form = BirimForm(request.POST)
        if form.is_valid():
            try:
                b = birim_servis.birim_olustur(**form.cleaned_data, kullanici=request.user)
                messages.success(request, f"Birim eklendi: {b.ad} ({b.kisa_ad})")
                return redirect("core:birimler")
            except birim_servis.BirimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BirimForm()
    return render(request, "core/birim_form.html", {"form": form, "baslik": "Yeni Birim"})


@ekran_gerekli("birimler")
def birim_duzenle(request, pk):
    birim = get_object_or_404(Birim, pk=pk, silindi=False)
    if request.method == "POST":
        form = BirimForm(request.POST)
        if form.is_valid():
            try:
                birim_servis.birim_guncelle(birim, **form.cleaned_data, kullanici=request.user)
                messages.success(request, "Birim güncellendi.")
                return redirect("core:birimler")
            except birim_servis.BirimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BirimForm(initial={"ad": birim.ad, "kisa_ad": birim.kisa_ad,
                                  "ondalik": birim.ondalik})
    return render(request, "core/birim_form.html",
                  {"form": form, "baslik": "Birim Düzenle", "duzenlenen": birim})


@ekran_gerekli("birimler")
def birim_sil(request, pk):
    birim = get_object_or_404(Birim, pk=pk, silindi=False)
    if request.method == "POST":
        birim_servis.birim_sil(birim, kullanici=request.user)
        messages.success(request, f"Birim silindi: {birim.ad}")
    return redirect("core:birimler")


@ekran_gerekli("fatura_tipleri")
def fatura_tipleri(request):
    tipler = fatura_tipi_servis.aktif_fatura_tipleri()
    return render(request, "core/fatura_tipi_listesi.html", {
        "satis": [t for t in tipler if t.yon == FaturaTipi.Yon.SATIS],
        "alis": [t for t in tipler if t.yon == FaturaTipi.Yon.ALIS],
    })


@ekran_gerekli("fatura_tipleri")
def fatura_tipi_ekle(request):
    if request.method == "POST":
        form = FaturaTipiForm(request.POST)
        if form.is_valid():
            try:
                t = fatura_tipi_servis.fatura_tipi_olustur(
                    **form.cleaned_data, kullanici=request.user)
                messages.success(request, f"Fatura tipi eklendi: {t.ad}")
                return redirect("core:fatura_tipleri")
            except fatura_tipi_servis.FaturaTipiHatasi as e:
                form.add_error(None, str(e))
    else:
        form = FaturaTipiForm()
    return render(request, "core/fatura_tipi_form.html",
                  {"form": form, "baslik": "Yeni Fatura Tipi"})


@ekran_gerekli("fatura_tipleri")
def fatura_tipi_duzenle(request, pk):
    tip = get_object_or_404(FaturaTipi, pk=pk, silindi=False)
    if request.method == "POST":
        form = FaturaTipiForm(request.POST)
        if form.is_valid():
            try:
                fatura_tipi_servis.fatura_tipi_guncelle(
                    tip, **form.cleaned_data, kullanici=request.user)
                messages.success(request, "Fatura tipi güncellendi.")
                return redirect("core:fatura_tipleri")
            except fatura_tipi_servis.FaturaTipiHatasi as e:
                form.add_error(None, str(e))
    else:
        form = FaturaTipiForm(initial={
            "ad": tip.ad, "yon": tip.yon, "sira": tip.sira, "gider": tip.gider,
            "stopajli": tip.stopajli, "yalniz_kdv": tip.yalniz_kdv})
    return render(request, "core/fatura_tipi_form.html",
                  {"form": form, "baslik": "Fatura Tipi Düzenle", "duzenlenen": tip})


@ekran_gerekli("fatura_tipleri")
def fatura_tipi_sil(request, pk):
    tip = get_object_or_404(FaturaTipi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fatura_tipi_servis.fatura_tipi_sil(tip, kullanici=request.user)
            messages.success(request, f"Fatura tipi silindi: {tip.ad}")
        except fatura_tipi_servis.FaturaTipiHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fatura_tipleri")


# --- CARİLER modülü — Ülke / Şehir -----------------------------------------
@ekran_gerekli("lokasyonlar")
def lokasyonlar(request):
    from django.db.models import Count, Q
    ulkeler = (lokasyon_servis.aktif_ulkeler()
               .annotate(sehir_sayisi=Count("sehirler",
                                            filter=Q(sehirler__silindi=False))))
    return render(request, "core/lokasyon_listesi.html", {
        "ulkeler": ulkeler, "sehirler": lokasyon_servis.aktif_sehirler()})


@ekran_gerekli("lokasyonlar")
def ulke_ekle(request):
    if request.method == "POST":
        form = UlkeForm(request.POST)
        if form.is_valid():
            try:
                lokasyon_servis.ulke_olustur(**form.cleaned_data, kullanici=request.user)
                messages.success(request, "Ülke eklendi.")
                return redirect("core:lokasyonlar")
            except lokasyon_servis.LokasyonHatasi as e:
                form.add_error(None, str(e))
    else:
        form = UlkeForm()
    return render(request, "core/ulke_form.html", {"form": form, "baslik": "Yeni Ülke"})


@ekran_gerekli("lokasyonlar")
def ulke_duzenle(request, pk):
    ulke = get_object_or_404(Ulke, pk=pk, silindi=False)
    if request.method == "POST":
        form = UlkeForm(request.POST)
        if form.is_valid():
            try:
                lokasyon_servis.ulke_guncelle(ulke, **form.cleaned_data, kullanici=request.user)
                messages.success(request, "Ülke güncellendi.")
                return redirect("core:lokasyonlar")
            except lokasyon_servis.LokasyonHatasi as e:
                form.add_error(None, str(e))
    else:
        form = UlkeForm(initial={"kod": ulke.kod, "ad": ulke.ad, "ad_en": ulke.ad_en})
    return render(request, "core/ulke_form.html",
                  {"form": form, "baslik": "Ülke Düzenle", "duzenlenen": ulke})


@ekran_gerekli("lokasyonlar")
def ulke_sil(request, pk):
    ulke = get_object_or_404(Ulke, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            lokasyon_servis.ulke_sil(ulke, kullanici=request.user)
            messages.success(request, f"Ülke silindi: {ulke.ad}")
        except lokasyon_servis.LokasyonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:lokasyonlar")


@ekran_gerekli("lokasyonlar")
def sehir_ekle(request):
    if request.method == "POST":
        form = SehirForm(request.POST)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                lokasyon_servis.sehir_olustur(
                    ulke_id=cd["ulke"].pk, ad=cd["ad"], kod=cd.get("kod", ""),
                    ad_en=cd.get("ad_en", ""), kullanici=request.user)
                messages.success(request, "Şehir eklendi.")
                return redirect("core:lokasyonlar")
            except lokasyon_servis.LokasyonHatasi as e:
                form.add_error(None, str(e))
    else:
        form = SehirForm()
    return render(request, "core/sehir_form.html", {"form": form, "baslik": "Yeni Şehir"})


@ekran_gerekli("lokasyonlar")
def sehir_duzenle(request, pk):
    sehir = get_object_or_404(Sehir, pk=pk, silindi=False)
    if request.method == "POST":
        form = SehirForm(request.POST)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                lokasyon_servis.sehir_guncelle(
                    sehir, ulke_id=cd["ulke"].pk, ad=cd["ad"], kod=cd.get("kod", ""),
                    ad_en=cd.get("ad_en", ""), kullanici=request.user)
                messages.success(request, "Şehir güncellendi.")
                return redirect("core:lokasyonlar")
            except lokasyon_servis.LokasyonHatasi as e:
                form.add_error(None, str(e))
    else:
        form = SehirForm(initial={"ulke": sehir.ulke_id, "ad": sehir.ad,
                                  "kod": sehir.kod, "ad_en": sehir.ad_en})
    return render(request, "core/sehir_form.html",
                  {"form": form, "baslik": "Şehir Düzenle", "duzenlenen": sehir})


@ekran_gerekli("lokasyonlar")
def sehir_sil(request, pk):
    sehir = get_object_or_404(Sehir, pk=pk, silindi=False)
    if request.method == "POST":
        lokasyon_servis.sehir_sil(sehir, kullanici=request.user)
        messages.success(request, f"Şehir silindi: {sehir.ad}")
    return redirect("core:lokasyonlar")


# --- CARİLER modülü — Cari Kategorileri ------------------------------------
@ekran_gerekli("cari_kategoriler")
def cari_kategoriler(request):
    alt_qs = CariKategori.objects.filter(silindi=False).select_related("ust").order_by("kod")
    koklar = (CariKategori.objects.filter(silindi=False, ust__isnull=True)
              .order_by("kod")
              .prefetch_related(Prefetch("alt_kategoriler", queryset=alt_qs)))
    return render(request, "core/cari_kategori_listesi.html", {"koklar": koklar})


@ekran_gerekli("cari_kategoriler")
def cari_kategori_ekle(request):
    ham_ust = (request.POST.get("ust") if request.method == "POST"
               else request.GET.get("ust"))
    ust = (CariKategori.objects.filter(pk=ham_ust, silindi=False, ust__isnull=True).first()
           if ham_ust else None)
    if request.method == "POST":
        form = CariKategoriForm(request.POST)
        if form.is_valid():
            try:
                k = cari_kategori_servis.cari_kategori_olustur(
                    ad=form.cleaned_data["ad"], kod=form.cleaned_data["kod"],
                    ust_id=ust.pk if ust else None, kullanici=request.user)
                messages.success(request, f"Cari kategori eklendi: {k.ad}")
                return redirect("core:cari_kategoriler")
            except cari_kategori_servis.CariKategoriHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariKategoriForm()
    baslik = (f"{ust.ad} → Yeni Alt Kategori" if ust else "Yeni Üst Kategori")
    return render(request, "core/cari_kategori_form.html",
                  {"form": form, "baslik": baslik, "ekle": True, "ust": ust})


@ekran_gerekli("cari_kategoriler")
def cari_kategori_duzenle(request, pk):
    kat = get_object_or_404(CariKategori, pk=pk, silindi=False)
    if request.method == "POST":
        form = CariKategoriForm(request.POST)
        if form.is_valid():
            try:
                cari_kategori_servis.cari_kategori_guncelle(
                    kat, ad=form.cleaned_data["ad"], kod=form.cleaned_data["kod"],
                    kullanici=request.user)
                messages.success(request, "Cari kategori güncellendi.")
                return redirect("core:cari_kategoriler")
            except cari_kategori_servis.CariKategoriHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariKategoriForm(initial={"ad": kat.ad, "kod": kat.kod})
    return render(request, "core/cari_kategori_form.html",
                  {"form": form, "baslik": "Cari Kategori Düzenle", "ekle": False,
                   "ust": kat.ust, "duzenlenen": kat})


@ekran_gerekli("cari_kategoriler")
def cari_kategori_sil(request, pk):
    kat = get_object_or_404(CariKategori, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            cari_kategori_servis.cari_kategori_sil(kat, kullanici=request.user)
            messages.success(request, f"Cari kategori silindi: {kat.ad}")
        except cari_kategori_servis.CariKategoriHatasi as e:
            messages.error(request, str(e))
    return redirect("core:cari_kategoriler")


# --- CARİLER modülü — Cari kartı --------------------------------------------
def _cari_form_kw(cd):
    """CariForm cleaned_data -> cari servis kwargs (FK'ler -> *_id)."""
    g = lambda x: x.pk if x else None
    return dict(
        unvan=cd["unvan"], kategori_id=g(cd["kategori"]), kisa_ad=cd["kisa_ad"], tip=cd.get("tip"),
        vergi_dairesi=cd["vergi_dairesi"], vkn_tckn=cd["vkn_tckn"], tax_id=cd["tax_id"],
        telefon=cd["telefon"], telefon_whatsapp=cd["telefon_whatsapp"],
        telefon_2=cd["telefon_2"], telefon_2_whatsapp=cd["telefon_2_whatsapp"],
        eposta=cd["eposta"],
        web=cd["web"], ilgili_kisi=cd["ilgili_kisi"], kep_adresi=cd["kep_adresi"],
        ulke_id=g(cd["ulke"]), sehir_id=g(cd["sehir"]), adres=cd["adres"],
        para_birimi=cd["para_birimi"], kur_tipi=cd["kur_tipi"], kur_degerleme=cd.get("kur_degerleme"),
        kur_farki_hedefi=cd.get("kur_farki_hedefi"),
        iskonto_yuzdesi=cd["iskonto_yuzdesi"],
        odeme_kosulu=cd["odeme_kosulu"] or None, odeme_gunu=cd["odeme_gunu"],
        notlar=cd["notlar"], fason_faturasiz=bool(cd.get("fason_faturasiz")))


@ekran_gerekli("cariler")
def cariler(request):
    """Cari listesi: bakiye (TL/döviz) + son hareket (toplu hesap, N+1 yok), filtreler (bakiye durumu, dövizli, pasif dahil, ticari/diğer, kategori, şehir, ülke),
    arama (kod, ünvan, VKN, telefon, yetkili, e-posta, şehir — bu alanlar sütunda görünmez), sütun başlığıyla sıralama, sayfalama, Excel (``?xlsx=1``)."""
    from core.services import cari_cikti as cari_cikti_servis
    from core.services import cari_ozet as cari_ozet_servis
    g = request.GET
    ara = (g.get("ara") or "").strip()
    kategori_id = g.get("kategori") or ""
    sehir_id = g.get("sehir") or ""
    ulke_id = g.get("ulke") or ""
    tur = g.get("tur") if g.get("tur") in ("ticari", "diger") else ""
    bakiye = g.get("bakiye") if g.get("bakiye") in ("bakiyeli", "borclu", "alacakli") else ""
    doviz = g.get("doviz") == "1"
    pasif_goster = g.get("pasif") == "1"
    sirala = g.get("sirala") if g.get("sirala") in cari_ozet_servis.SIRALAMA_ANAHTARLARI else "cari"
    yon = "desc" if g.get("yon") == "desc" else "asc"
    satirlar = cari_ozet_servis.liste_getir(ara=ara, kategori_id=kategori_id, sehir_id=sehir_id, ulke_id=ulke_id, tur=tur, bakiye=bakiye, doviz=doviz,
                                            pasif=pasif_goster, sirala=sirala, yon=yon)
    if g.get("xlsx") == "1":
        return _xlsx_yanit(cari_cikti_servis.liste_xlsx(satirlar), f"cariler_{tr_bugun():%Y%m%d}")

    # Filtre seçenekleri yalnız en az bir cari'de fiilen kullanılanlardan oluşur.
    tumu = cari_servis.aktif_cariler()
    kategoriler = CariKategori.objects.filter(
        silindi=False, pk__in=tumu.exclude(kategori=None).values("kategori_id")
    ).select_related("ust").order_by("ust__kod", "kod")
    sehirler = Sehir.objects.filter(silindi=False, pk__in=tumu.exclude(sehir=None).values("sehir_id")).order_by("ad")
    ulkeler = Ulke.objects.filter(silindi=False, pk__in=tumu.exclude(ulke=None).values("ulke_id")).order_by("ad")

    sabit = g.copy()
    for k in ("sayfa", "xlsx"):
        sabit.pop(k, None)

    def sira_linki(anahtar):
        q = sabit.copy()
        q["sirala"], q["yon"] = anahtar, ("desc" if (sirala == anahtar and yon == "asc") else "asc")
        return "?" + q.urlencode()
    siralama = {a: {"url": sira_linki(a), "isaret": (" ▲" if yon == "asc" else " ▼") if sirala == a else ""} for a in cari_ozet_servis.SIRALAMA_ANAHTARLARI}
    sayfa = Paginator(satirlar, 50).get_page(g.get("sayfa"))
    aktif_filtre = bool(ara or kategori_id or sehir_id or ulke_id or tur or bakiye or doviz or pasif_goster)
    return render(request, "core/cari_listesi.html", {
        "sayfa": sayfa, "satirlar": list(sayfa), "toplam_adet": len(satirlar), "ara": ara,
        "kategoriler": kategoriler, "sehirler": sehirler, "ulkeler": ulkeler,
        "secili_kategori": kategori_id, "secili_sehir": sehir_id, "secili_ulke": ulke_id,
        "tur": tur, "bakiye": bakiye, "doviz": doviz, "pasif_goster": pasif_goster, "sirala": sirala, "yon": yon, "siralama": siralama,
        "pasif_sayisi": tumu.filter(aktif=False).count(), "aktif_filtre": aktif_filtre,
        "tur_secenekleri": cari_ozet_servis.TUR_SECENEKLERI, "bakiye_secenekleri": cari_ozet_servis.BAKIYE_SECENEKLERI,
        "sabit_qs": sabit.urlencode(), "xlsx_url": "?" + (sabit.urlencode() + "&" if sabit else "") + "xlsx=1"})


# --- CARİ RAPORLARI (salt-okunur; Cariler > Raporlar) ---------------------------------------------------------------------------------------------------
def _cari_rapor_baglami(request):
    """Cari raporlarının ortak parçası: kategori süzgeci (yalnız en az bir carinin kullandığı), Excel bağlantısı, bağlantı üretici (sekme/sıralama için)."""
    g = request.GET
    kategori_id = g.get("kategori") if (g.get("kategori") or "").isdigit() else ""
    kategoriler = (CariKategori.objects.filter(silindi=False, pk__in=Cari.objects.filter(silindi=False).exclude(kategori=None).values("kategori_id"))
                   .select_related("ust").order_by("ust__kod", "kod"))
    sabit = g.copy()
    sabit.pop("xlsx", None)

    def baglanti(**degisen):
        q = sabit.copy()
        for k, v in degisen.items():
            q[k] = v
        return "?" + q.urlencode()
    return {"kategori_id": kategori_id, "kategoriler": kategoriler, "baglanti": baglanti,
            "xlsx_url": "?" + (sabit.urlencode() + "&" if sabit else "") + "xlsx=1"}


def _pb_param(request):
    pb = (request.GET.get("pb") or "").upper()
    return pb if pb in ("TRY", "USD", "EUR", "GBP") else ""


@ekran_gerekli("cari_yaslandirma")
def cari_yaslandirma(request):
    """Yaşlandırma: tarih itibarıyla açık fatura kalanları vade dilimlerine göre; Alacak (müşteri) / Borç (tedarikçi) sekmeleri; PB başına ayrı tablo."""
    from core.services import cari_rapor, cari_rapor_cikti
    b = _cari_rapor_baglami(request)
    tarih = _tarih_param(request, "tarih") or tr_bugun()
    rapor = cari_rapor.yaslandirma(tarih, request.GET.get("sekme") or "alacak", _pb_param(request), b["kategori_id"])
    if request.GET.get("xlsx") == "1":
        return _xlsx_yanit(cari_rapor_cikti.yaslandirma_xlsx(rapor), f"cari_yaslandirma_{rapor['sekme']}_{tarih:%Y%m%d}")
    sekmeler = [{"kod": k, "ad": ad, "adet": rapor["sekme_adetleri"][k], "aktif": k == rapor["sekme"], "url": b["baglanti"](sekme=k, pb="")}
                for k, ad in cari_rapor.SEKMELER]
    return render(request, "core/cari_rapor_yaslandirma.html", {
        "rapor": rapor, "tarih": tarih, "sekmeler": sekmeler, "dilimler": cari_rapor.DILIMLER, "pb": _pb_param(request),
        "kategori_id": b["kategori_id"], "kategoriler": b["kategoriler"], "xlsx_url": b["xlsx_url"]})


@ekran_gerekli("cari_vadesi_gecenler")
def cari_vadesi_gecenler(request):
    """Vadesi geçmiş açık faturalar (tarih itibarıyla; varsayılan bugün), gecikme gününe göre azalan."""
    from core.services import cari_rapor, cari_rapor_cikti
    b = _cari_rapor_baglami(request)
    tarih = _tarih_param(request, "tarih") or tr_bugun()
    sekme = request.GET.get("sekme") if request.GET.get("sekme") in cari_rapor.SEKME_ANAHTARLARI else ""
    rapor = cari_rapor.vadesi_gecenler(tarih, sekme, _pb_param(request), b["kategori_id"])
    if request.GET.get("xlsx") == "1":
        return _xlsx_yanit(cari_rapor_cikti.vadesi_gecenler_xlsx(rapor), f"cari_vadesi_gecenler_{tarih:%Y%m%d}")
    return render(request, "core/cari_rapor_vadesi_gecenler.html", {
        "rapor": rapor, "tarih": tarih, "sekme": sekme, "sekmeler": cari_rapor.SEKMELER, "pb": _pb_param(request),
        "kategori_id": b["kategori_id"], "kategoriler": b["kategoriler"], "xlsx_url": b["xlsx_url"]})


@ekran_gerekli("cari_bakiye_tarih")
def cari_bakiye_tarih(request):
    """Seçilen tarih itibarıyla tüm cari bakiyeleri (TL + döviz havuzları); bakiyesizleri gizle (varsayılan açık), kategori ve tür süzgeci."""
    from core.services import cari_rapor, cari_rapor_cikti
    b = _cari_rapor_baglami(request)
    g = request.GET
    tarih = _tarih_param(request, "tarih") or tr_bugun()
    tur = g.get("tur") if g.get("tur") in ("ticari", "diger") else ""
    gizle = g.get("bakiyesiz") != "1"                                  # kutu işaretliyse bakiyesizler de gösterilir
    rapor = cari_rapor.bakiye_listesi(tarih, b["kategori_id"], tur, gizle)
    if g.get("xlsx") == "1":
        return _xlsx_yanit(cari_rapor_cikti.bakiye_xlsx(rapor), f"cari_bakiyeler_{tarih:%Y%m%d}")
    return render(request, "core/cari_rapor_bakiye.html", {
        "rapor": rapor, "tarih": tarih, "tur": tur, "bakiyesiz_goster": not gizle, "tur_secenekleri": cari_rapor.cari_ozet.TUR_SECENEKLERI,
        "kategori_id": b["kategori_id"], "kategoriler": b["kategoriler"], "xlsx_url": b["xlsx_url"]})


@ekran_gerekli("cari_ciro")
def cari_ciro(request):
    """Cari ciro özeti: dönem içinde cari bazında satış / alış (KDV hariç TL; brüt, iade, net) ve belge sayıları; en yüksekten sıralı."""
    from core.services import cari_rapor, cari_rapor_cikti
    b = _cari_rapor_baglami(request)
    g = request.GET
    varsayilan_bas, varsayilan_bit = mali_yil_araligi()
    bas, bit = _tarih_param(request, "bas") or varsayilan_bas, _tarih_param(request, "bit") or varsayilan_bit
    if bas > bit:
        bas, bit = bit, bas
    tur = g.get("tur") if g.get("tur") in ("ticari", "diger") else ""
    sirala = g.get("sirala") if g.get("sirala") in {k for k, _ in cari_rapor.SIRALAMALAR} else "toplam"
    rapor = cari_rapor.ciro(bas, bit, b["kategori_id"], tur, sirala)
    if g.get("xlsx") == "1":
        return _xlsx_yanit(cari_rapor_cikti.ciro_xlsx(rapor), f"cari_ciro_{bas:%Y%m%d}_{bit:%Y%m%d}")
    return render(request, "core/cari_rapor_ciro.html", {
        "rapor": rapor, "bas": bas, "bit": bit, "tur": tur, "sirala": sirala, "siralamalar": cari_rapor.SIRALAMALAR, "tur_secenekleri": cari_rapor.cari_ozet.TUR_SECENEKLERI,
        "kategori_id": b["kategori_id"], "kategoriler": b["kategoriler"], "xlsx_url": b["xlsx_url"]})


@ekran_gerekli("cariler")
def cari_ekle(request):
    mukerrer = []
    if request.method == "POST":
        form = CariForm(request.POST)
        if form.is_valid():
            try:
                c = cari_servis.cari_olustur(**_cari_form_kw(form.cleaned_data), kullanici=request.user,
                                             mukerrer_onayi=request.POST.get("mukerrer_onay") == "1")
                for uyari in getattr(c, "telefon_uyarilari", []):
                    messages.error(request, uyari)
                messages.success(request, f"Cari eklendi: {c.kod} — {c.unvan}")
                return redirect("core:cari_detay", pk=c.pk)
            except cari_servis.CariMukerrerVKN as e:
                form.add_error("vkn_tckn", str(e))
                mukerrer = e.mevcutlar
            except cari_servis.CariHatasi as e:
                form.add_error(None, str(e))
    else:
        turkiye = Ulke.objects.filter(silindi=False, kod="TR").first()
        form = CariForm(initial={"ulke": turkiye})
    return render(request, "core/cari_form.html", {"form": form, "baslik": "Yeni Cari", "mukerrer": mukerrer,
                                                   "yonetici": yonetici_mi(request.user)})


@ekran_gerekli("cariler")
def cari_duzenle(request, pk):
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    kategori_kilitli = cari_servis.cari_hareketli_mi(cari)
    yonetici = yonetici_mi(request.user)
    pb_kilitli = kategori_kilitli and not yonetici                   # hareketli carinin ana PB'si yalnız yönetici (onay ekranıyla) değiştirir
    mukerrer = []
    from core.dogrulama import vkn_tckn_gecerli
    vkn_uyari = bool(cari.vkn_tckn) and not vkn_tckn_gecerli(cari.vkn_tckn)
    if request.method == "POST":
        veri = request.POST.copy()
        if pb_kilitli:
            veri["para_birimi"] = cari.para_birimi                   # disabled alan tarayıcıdan gelmez; sunucu kilidi servis katmanında da var
        if kategori_kilitli:
            veri["kategori"] = cari.kategori_id or ""                # disabled alan gelmez; kategori zorunlu olduğundan mevcut değer verilir
        form = CariForm(veri, mevcut_vkn=cari.vkn_tckn, mevcut_vergi_dairesi=cari.vergi_dairesi)
        if kategori_kilitli:
            form.fields["kategori"].widget.attrs["disabled"] = True
        if pb_kilitli:
            form.fields["para_birimi"].widget.attrs["disabled"] = True
        if form.is_valid():
            try:
                kw = _cari_form_kw(form.cleaned_data)
                if kategori_kilitli:
                    # Kilitli alan: tarayıcı disabled select'i hiç göndermez; servis
                    # katmanı da aynı kuralı zorluyor ama burada hiç denemiyoruz.
                    kw["kategori_id"] = cari.kategori_id
                if pb_kilitli:
                    kw["para_birimi"] = cari.para_birimi
                guncellenen = cari_servis.cari_guncelle(
                    cari, **kw, kullanici=request.user, mukerrer_onayi=request.POST.get("mukerrer_onay") == "1",
                    pb_degisim_onayi=(yonetici and request.POST.get("pb_onay") == "1"))
                for uyari in getattr(guncellenen, "telefon_uyarilari", []):
                    messages.error(request, uyari)
                messages.success(request, "Cari güncellendi.")
                return redirect("core:cari_detay", pk=cari.pk)
            except cari_servis.CariPbOnayGerekli as e:
                alanlar = [(k, v) for k, vals in request.POST.lists()
                           if k not in ("csrfmiddlewaretoken", "pb_onay", "mukerrer_onay") for v in vals]
                return render(request, "core/cari_pb_onay.html", {"cari": cari, "havuzlar": e.havuzlar, "eski": e.eski, "yeni": e.yeni,
                                                                   "alanlar": alanlar})
            except cari_servis.CariMukerrerVKN as e:
                form.add_error("vkn_tckn", str(e))
                mukerrer = e.mevcutlar
            except cari_servis.CariHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariForm(mevcut_vkn=cari.vkn_tckn, mevcut_vergi_dairesi=cari.vergi_dairesi, initial={
            "unvan": cari.unvan, "kisa_ad": cari.kisa_ad, "kategori": cari.kategori_id, "tip": cari.tip,
            "vergi_dairesi": cari.vergi_dairesi, "vkn_tckn": cari.vkn_tckn,
            "tax_id": cari.tax_id, "telefon": cari.telefon,
            "telefon_whatsapp": cari.telefon_whatsapp,
            "telefon_2": cari.telefon_2, "telefon_2_whatsapp": cari.telefon_2_whatsapp,
            "eposta": cari.eposta, "web": cari.web, "ilgili_kisi": cari.ilgili_kisi,
            "kep_adresi": cari.kep_adresi,
            "ulke": cari.ulke_id, "sehir": cari.sehir_id, "adres": cari.adres,
            "para_birimi": cari.para_birimi, "kur_tipi": cari.kur_tipi,
            "kur_degerleme": cari.kur_degerleme, "kur_farki_hedefi": cari.kur_farki_hedefi,
            "iskonto_yuzdesi": cari.iskonto_yuzdesi,
            "odeme_kosulu": cari.odeme_kosulu or "", "odeme_gunu": cari.odeme_gunu,
            "notlar": cari.notlar, "fason_faturasiz": cari.fason_faturasiz})
        if kategori_kilitli:
            form.fields["kategori"].widget.attrs["disabled"] = True
        if pb_kilitli:
            form.fields["para_birimi"].widget.attrs["disabled"] = True
    return render(request, "core/cari_form.html",
                  {"form": form, "baslik": "Cari Düzenle", "duzenlenen": cari,
                   "kategori_kilitli": kategori_kilitli, "pb_kilitli": pb_kilitli, "vkn_uyari": vkn_uyari,
                   "mukerrer": mukerrer, "yonetici": yonetici, "kur_gorunur": cari_servis.kur_alanlari_gorunur(cari)})


@ekran_gerekli("cariler")
def cari_detay(request, pk):
    from core.services import cari_ozet as cari_ozet_servis
    cari = get_object_or_404(
        Cari.objects.select_related("kategori", "kategori__ust", "ulke", "sehir",
                                    "created_by", "updated_by"),
        pk=pk, silindi=False)
    silme_engelleri = cari_servis.silme_engelleri(cari)
    doviz_hareketli = cari_servis.cari_doviz_hareketli_mi(cari)
    return render(request, "core/cari_detay.html", {
        "cari": cari,
        "kur_farki_proje": (kur_farki_servis.yatirim_hedefi(cari.muhasebe_kodu) if cari.muhasebe_kodu and (cari.para_birimi != "TRY" or doviz_hareketli) else None),
        "kur_gorunur": cari_servis.kur_alanlari_gorunur(cari, doviz_hareketli=doviz_hareketli),
        "silme_engelleri": silme_engelleri,
        "silme_engeli_metni": cari_servis.silme_engeli_metni(silme_engelleri),
        "bankalar": cari_servis.aktif_bankalar(cari),
        "yetkililer": cari_servis.aktif_yetkililer(cari),
        "sevk_adresleri": cari_servis.aktif_sevk_adresleri(cari),
        "aktiviteler": cari_servis.aktif_aktiviteler(cari),
        # Cariye Dönüştür — bu carinin kaynağı olan aday(lar) (spec madde 4: birden çok
        # aday bağlıysa hepsi listelenir; (B) mevcut cariye bağlama birden fazlasına izin verir).
        "kaynak_adaylar": cari.kaynak_adaylar.filter(silindi=False).order_by("unvan"),
        "ozet": cari_ozet_servis.ozet(cari),
        "belgeler": cari_ozet_servis.belgeler(cari)})


@ekran_gerekli("cariler")
def cari_son_temas(request, pk):
    """Cari detayından elle son temas tarihi girişi (POST ``tarih``; ``temizle`` ile silinir)."""
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            if request.POST.get("temizle"):
                cari_servis.cari_son_temas_ayarla(cari, None, kullanici=request.user)
                messages.success(request, "Son temas tarihi temizlendi.")
            else:
                try:
                    tarih = datetime.date.fromisoformat((request.POST.get("tarih") or "").strip())
                except ValueError:
                    raise cari_servis.CariHatasi("Geçerli bir tarih girin.")
                cari_servis.cari_son_temas_ayarla(cari, tarih, kullanici=request.user)
                messages.success(request, f"Son temas tarihi kaydedildi: {tarih:%d.%m.%Y}")
        except cari_servis.CariHatasi as e:
            messages.error(request, str(e))
    return redirect("core:cari_detay", pk=cari.pk)


# --- CARİLER modülü — Vergi Daireleri (aranabilir liste tanımı) --------------
@ekran_gerekli("vergi_daireleri")
def vergi_daireleri(request):
    """Tanımlar > Vergi Daireleri: il filtresi + arama (ad / resmî ad / kod / il) + durum süzgeci, sayfalı (GİB listesiyle ~860 kayıt)."""
    from core.services.cari_ozet import tr_anahtar
    g = request.GET
    tum = vergi_dairesi_servis.tum_vergi_daireleri()
    iller = sorted(set(tum.exclude(il="").values_list("il", flat=True)), key=tr_anahtar)
    il = g.get("il") if g.get("il") in iller or g.get("il") == "-" else ""
    ara = (g.get("ara") or "").strip()
    durum = g.get("durum") if g.get("durum") in ("aktif", "pasif") else ""
    qs = tum
    if il == "-":
        qs = qs.filter(il="")                                       # il bilgisi olmayan (eski/elle) kayıtlar
    elif il:
        qs = qs.filter(il=il)
    if durum:
        qs = qs.filter(aktif=(durum == "aktif"))
    for kelime in ara.split():                                      # sırasız çok kelimeli arama: her kelime ad / resmî ad / kod / ilde geçmeli
        b = buyuk_harf_tr(kelime)
        qs = qs.filter(Q(ad__contains=b) | Q(resmi_ad__icontains=kelime) | Q(kod__contains=kelime) | Q(il__contains=b))
    sayfa = Paginator(qs, 100).get_page(g.get("sayfa"))
    sabit = g.copy()
    sabit.pop("sayfa", None)
    return render(request, "core/vergi_dairesi_listesi.html", {
        "daireler": sayfa, "toplam": qs.count(), "genel_toplam": tum.count(), "iller": iller, "il": il, "ara": ara, "durum": durum,
        "etiket": vergi_dairesi_servis.etiket, "sabit_qs": sabit.urlencode()})


@ekran_gerekli("vergi_daireleri")
def vergi_dairesi_ekle(request):
    if request.method == "POST":
        form = VergiDairesiForm(request.POST)
        if form.is_valid():
            try:
                vergi_dairesi_servis.vergi_dairesi_olustur(**form.cleaned_data, kullanici=request.user)
                messages.success(request, "Vergi dairesi eklendi.")
                return redirect("core:vergi_daireleri")
            except vergi_dairesi_servis.VergiDairesiHatasi as e:
                form.add_error(None, str(e))
    else:
        form = VergiDairesiForm()
    return render(request, "core/vergi_dairesi_form.html", {"form": form, "baslik": "Yeni Vergi Dairesi"})


@ekran_gerekli("vergi_daireleri")
def vergi_dairesi_duzenle(request, pk):
    vd = get_object_or_404(VergiDairesi, pk=pk, silindi=False)
    if request.method == "POST":
        form = VergiDairesiForm(request.POST)
        if form.is_valid():
            try:
                vergi_dairesi_servis.vergi_dairesi_guncelle(vd, **form.cleaned_data, kullanici=request.user)
                messages.success(request, "Vergi dairesi güncellendi.")
                return redirect("core:vergi_daireleri")
            except vergi_dairesi_servis.VergiDairesiHatasi as e:
                form.add_error(None, str(e))
    else:
        form = VergiDairesiForm(initial={"ad": vd.ad, "il": vd.il, "kod": vd.kod, "aktif": vd.aktif})
    return render(request, "core/vergi_dairesi_form.html", {"form": form, "baslik": "Vergi Dairesi Düzenle", "duzenlenen": vd})


@ekran_gerekli("vergi_daireleri")
def vergi_dairesi_sil(request, pk):
    vd = get_object_or_404(VergiDairesi, pk=pk, silindi=False)
    if request.method == "POST":
        vergi_dairesi_servis.vergi_dairesi_sil(vd, kullanici=request.user)
        messages.success(request, f"Vergi dairesi silindi: {vd.ad}")
    return redirect("core:vergi_daireleri")


def _kesinti_alanlari(cd):
    """Kesinti formunun temiz verisi → servis (önizleme / kayıt / güncelleme) ortak alanları."""
    return dict(tarih=cd["tarih"], tutar=cd["tutar"], gider_kodu=cd["gider"].hesap_kodu if cd.get("gider") else None,
                karsi_cari=cd.get("karsi_cari"), para_birimi=cd.get("para_birimi") or "TRY", kur=cd.get("kur"), sayilan_pb=cd.get("sayilan_pb"),
                aciklama=cd["aciklama"], yatirim_projesi_id=cd["yatirim_projesi"].pk if cd.get("yatirim_projesi") else None,
                yon_secimi=cd.get("yon") or None)


def _kesinti_onizle_ve_kaydet(request, cari, form, *, fis=None):
    """Önizle → onayla akışı. Dönüş: (yönlendirme | None, önizleme | None). Kayıt YALNIZ POST'ta ``onayla`` + gösterilen önizlemenin ``imza``sı eşleşirse yapılır
    (kullanıcı onay ile kayıt arasında bir alanı değiştirdiyse yeni önizleme gösterilir)."""
    alanlar = _kesinti_alanlari(form.cleaned_data)
    try:
        onizleme = cari_kesinti_servis.onizle(cari=cari, haric_fis=fis, **alanlar)
        if request.POST.get("onayla"):
            if request.POST.get("imza") != onizleme["imza"]:
                form.add_error(None, "Bilgiler önizlemeden sonra değişti; yeni önizlemeyi kontrol edip tekrar onaylayın.")
                return None, onizleme
            if fis is None:
                fis = cari_kesinti_servis.kesinti_olustur(cari=cari, kullanici=request.user, **alanlar)
                messages.success(request, f"Kesinti / masraf kaydedildi: fiş {fis.yil}/{fis.fis_no}.")
            else:
                cari_kesinti_servis.kesinti_guncelle(fis=fis, cari=cari, kullanici=request.user, **alanlar)
                messages.success(request, f"Kesinti / masraf güncellendi: fiş {fis.yil}/{fis.fis_no}.")
            return redirect("core:cari_ekstresi", pk=cari.pk), None
        return None, onizleme
    except cari_kesinti_servis.CariKesintiHatasi as e:
        form.add_error(None, str(e))
        return None, None


@ekran_gerekli("cariler")
def cari_kesinti_ekle(request, pk):
    """Cari kartından Kesinti / Masraf hareketi (manuel fiş yerine). Yön seçilir; kayıttan önce fiş satırları önizlenir."""
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    if not cari.aktif:
        messages.error(request, f"{cari.kod} carisi PASİF; yeni kesinti/masraf girilemez. Önce cariyi aktifleştirin.")
        return redirect("core:cari_detay", pk=cari.pk)
    try:
        yon = cari_kesinti_servis.yon_coz(cari)
    except cari_kesinti_servis.CariKesintiHatasi as e:
        messages.error(request, str(e))
        return redirect("core:cari_detay", pk=cari.pk)
    ortak = not (cari.muhasebe_kodu or "").startswith("500.")
    onizleme = None
    if request.method == "POST":
        form = CariKesintiForm(request.POST, ortak_secenegi=ortak, doviz_secenegi=cari.para_birimi != "TRY")
        if form.is_valid():
            yonlendirme, onizleme = _kesinti_onizle_ve_kaydet(request, cari, form)
            if yonlendirme is not None:
                return yonlendirme
    else:
        form = CariKesintiForm(ortak_secenegi=ortak, doviz_secenegi=cari.para_birimi != "TRY")
    return render(request, "core/cari_kesinti_form.html", {
        "cari": cari, "form": form, "yon": yon, "duzenle": False, "onizleme": onizleme,
        "havuzlar": cari_kesinti_servis.havuz_bakiyeleri(cari)})


@ekran_gerekli("cariler")
def cari_kesinti_duzenle(request, pk, fis_pk):
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    try:
        bilgi = cari_kesinti_servis.duzenleme_bilgisi(fis, cari)
    except cari_kesinti_servis.CariKesintiHatasi as e:
        messages.error(request, str(e))
        return redirect("core:cari_ekstresi", pk=cari.pk)
    ortak = not (cari.muhasebe_kodu or "").startswith("500.")
    onizleme = None
    if request.method == "POST":
        form = CariKesintiForm(request.POST, ortak_secenegi=ortak, doviz_secenegi=cari.para_birimi != "TRY")
        if form.is_valid():
            yonlendirme, onizleme = _kesinti_onizle_ve_kaydet(request, cari, form, fis=fis)
            if yonlendirme is not None:
                return yonlendirme
    else:
        form = CariKesintiForm(initial={
            "tarih": fis.tarih, "tutar": bilgi["tutar"],
            **({"gider": bilgi["gider"].hesap_kodu} if bilgi["gider"] is not None else {}),
            "karsi_cari": bilgi["karsi_cari"].pk if bilgi["karsi_cari"] else None,
            "yatirim_projesi": bilgi["yatirim_projesi_id"], "aciklama": fis.aciklama,
            "yon": bilgi.get("yon_secimi", "kapat"),
            "para_birimi": bilgi["para_birimi"], "kur": bilgi["kur"] if bilgi["para_birimi"] != "TRY" else None},
            ortak_secenegi=ortak, doviz_secenegi=cari.para_birimi != "TRY")
    return render(request, "core/cari_kesinti_form.html", {
        "cari": cari, "form": form, "yon": bilgi["yon"], "duzenle": True, "fis": fis, "onizleme": onizleme,
        "havuzlar": cari_kesinti_servis.havuz_bakiyeleri(cari)})


@ekran_gerekli("cariler")
def cari_virman_ekle(request, pk):
    """Cariler arası virman (bu cari ↔ karşı cari; manuel mahsup fişi yerine)."""
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    if not cari.aktif:
        messages.error(request, f"{cari.kod} carisi PASİF; yeni virman girilemez. Önce cariyi aktifleştirin.")
        return redirect("core:cari_detay", pk=cari.pk)
    if request.method == "POST":
        form = CariVirmanForm(request.POST, cari=cari)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                fis = cari_virman_servis.virman_olustur(
                    cari=cari, karsi_cari=cd.get("karsi_cari"), tarih=cd["tarih"], tutar=cd["tutar"], yon=cd["yon"],
                    aciklama=cd["aciklama"], sayilan_pb=cd.get("sayilan_pb"), kullanici=request.user,
                    karsi_hesap_kodu=cd["karsi_hesap"].hesap_kodu if cd.get("karsi_hesap") else None,
                    yatirim_projesi_id=cd["yatirim_projesi"].pk if cd.get("yatirim_projesi") else None,
                    kur=cd.get("kur"), kur_farki_pb=cd.get("kur_farki_pb"))
                messages.success(request, f"Virman kaydedildi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:cari_ekstresi", pk=cari.pk)
            except cari_virman_servis.CariVirmanHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariVirmanForm(cari=cari, initial={"kur_farki_pb": cari_virman_servis.varsayilan_kur_farki_pb(cari) or ""})
    return render(request, "core/cari_virman_form.html", {"cari": cari, "form": form, "duzenle": False})


@ekran_gerekli("cariler")
def cari_virman_duzenle(request, pk, fis_pk):
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    try:
        bilgi = cari_virman_servis.duzenleme_bilgisi(fis, cari)
    except cari_virman_servis.CariVirmanHatasi as e:
        messages.error(request, str(e))
        return redirect("core:cari_ekstresi", pk=cari.pk)
    if request.method == "POST":
        form = CariVirmanForm(request.POST, cari=cari)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                cari_virman_servis.virman_guncelle(
                    fis=fis, cari=cari, karsi_cari=cd.get("karsi_cari"), tarih=cd["tarih"], tutar=cd["tutar"], yon=cd["yon"],
                    aciklama=cd["aciklama"], sayilan_pb=cd.get("sayilan_pb"), kullanici=request.user,
                    karsi_hesap_kodu=cd["karsi_hesap"].hesap_kodu if cd.get("karsi_hesap") else None,
                    yatirim_projesi_id=cd["yatirim_projesi"].pk if cd.get("yatirim_projesi") else None,
                    kur=cd.get("kur"), kur_farki_pb=cd.get("kur_farki_pb"))
                messages.success(request, f"Virman güncellendi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:cari_ekstresi", pk=cari.pk)
            except cari_virman_servis.CariVirmanHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariVirmanForm(cari=cari, initial={
            "tarih": fis.tarih, "tutar": bilgi["tutar"], "kur": bilgi["kur"], "yon": bilgi["yon"],
            "karsi_cari": bilgi["karsi_cari"].pk if bilgi["karsi_cari"] else None,
            "karsi_hesap": bilgi["karsi_hesap"].hesap_kodu if bilgi["karsi_hesap"] else None,
            "yatirim_projesi": bilgi["yatirim_projesi_id"],
            "sayilan_pb": bilgi["sayilan_pb"], "kur_farki_pb": bilgi.get("kur_farki_pb", ""), "aciklama": fis.aciklama})
    return render(request, "core/cari_virman_form.html", {"cari": cari, "form": form, "duzenle": True, "fis": fis})


@ekran_gerekli("cariler")
def cari_virman_sil(request, pk, fis_pk):
    """Virman hareketini KALICI siler (fiş dahil; onay sayfası; yalnız süper kullanıcı)."""
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    return _fis_sil_akisi(
        request, fis, baslik=f"Cari virman · {cari.unvan}", geri=reverse("core:cari_ekstresi", args=[cari.pk]),
        sil=lambda: cari_virman_servis.virman_sil(fis=fis, cari=cari, kullanici=request.user))


@ekran_gerekli("cariler")
def cari_kesinti_sil(request, pk, fis_pk):
    """Kesinti / masraf hareketini KALICI siler (onay sayfası; yalnız süper kullanıcı)."""
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    return _fis_sil_akisi(
        request, fis, baslik=f"Kesinti / masraf · {cari.unvan}", geri=reverse("core:cari_ekstresi", args=[cari.pk]),
        sil=lambda: cari_kesinti_servis.kesinti_sil(fis=fis, cari=cari, kullanici=request.user))


def _ekstre_url(ad, cari, b, s):
    return f"{reverse(ad, args=[cari.pk])}?baslangic={b:%Y-%m-%d}&bitis={s:%Y-%m-%d}"


@ekran_gerekli("cariler")
def cari_ekstresi(request, pk):
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    form, b, s = _tarih_araligi(request)
    eks = ekstre_devirli_servis(cari.muhasebe_kodu, b, s) if cari.muhasebe_kodu else None
    kesinti_fis_pks = set(YevmiyeFisi.objects.filter(
        kaynak=YevmiyeFisi.Kaynak.CARI_KESINTI, cari=cari, silindi=False).values_list("pk", flat=True))
    return render(request, "core/cari_ekstresi.html",
                  {"cari": cari, "form": form, "ekstre": eks, "kesinti_fis_pks": kesinti_fis_pks,
                   "virman_fis_pks": cari_virman_servis.cari_virman_fisleri(cari),
                   "pdf_url": _ekstre_url("core:cari_ekstre_pdf", cari, b, s), "excel_url": _ekstre_url("core:cari_ekstre_xlsx", cari, b, s),
                   "mutabakat_url": reverse("core:cari_mutabakat_pdf", args=[cari.pk]), "bugun": tr_bugun()})


def _ekstre_cikti_verisi(request, pk):
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    form, b, s = _tarih_araligi(request)
    if not cari.muhasebe_kodu:
        return cari, None, b, s
    return cari, ekstre_devirli_servis(cari.muhasebe_kodu, b, s), b, s


@ekran_gerekli("cariler")
def cari_ekstre_xlsx(request, pk):
    """Cari ekstresi Excel çıktısı (seçilen tarih aralığı; devir + hareketler + kapanış)."""
    from core.services import cari_cikti as cari_cikti_servis
    cari, eks, b, s = _ekstre_cikti_verisi(request, pk)
    if eks is None:
        messages.error(request, "Bu carinin muhasebe hesabı tanımlı değil; ekstre üretilemiyor.")
        return redirect("core:cari_ekstresi", pk=cari.pk)
    return _xlsx_yanit(cari_cikti_servis.ekstre_xlsx(cari, eks), f"cari_ekstre_{cari.kod}_{b:%Y%m%d}_{s:%Y%m%d}")


def _pdf_firma_baglami():
    """PDF başlığı için firma bilgisi + gri tonlamalı logo (b/w baskı); firma logosu yoksa statik SEMTA logosu."""
    from django.contrib.staticfiles import finders
    firma = firma_servis.firma_bilgisi_getir()
    logo_bayt = None
    if firma.logo:
        try:
            with firma.logo.open("rb") as f:
                logo_bayt = f.read()
        except Exception:
            logo_bayt = None
    if not logo_bayt:
        yol = finders.find("core/img/semta-logo.png")
        if yol:
            with open(yol, "rb") as f:
                logo_bayt = f.read()
    return {"firma": firma, "logo_b64": _gri_png_b64(logo_bayt) if logo_bayt else None}


@ekran_gerekli("cariler")
def cari_ekstre_pdf(request, pk):
    """Cari ekstresi PDF (A4 yatay): firma başlığı, dönem, devir, hareketler, kapanış, döviz toplamları."""
    from weasyprint import HTML
    cari, eks, b, s = _ekstre_cikti_verisi(request, pk)
    if eks is None:
        messages.error(request, "Bu carinin muhasebe hesabı tanımlı değil; ekstre üretilemiyor.")
        return redirect("core:cari_ekstresi", pk=cari.pk)
    html = render_to_string("core/cari_ekstre_pdf.html", {"cari": cari, "ekstre": eks, "belge_tarihi": tr_bugun(), **_pdf_firma_baglami()})
    resp = HttpResponse(HTML(string=html).write_pdf(), content_type="application/pdf")
    resp["Content-Disposition"] = _pdf_content_disposition(_pdf_dosya_adi("cari-ekstre", cari.unvan[:40], f"{b:%Y%m%d}-{s:%Y%m%d}"))
    resp["Cache-Control"] = "private, no-store"
    return resp


@ekran_gerekli("cariler")
def cari_mutabakat_pdf(request, pk):
    """Cari hesap MUTABAKAT MEKTUBU (A4, siyah-beyaz): ``?tarih=YYYY-MM-DD`` itibarıyla bakiye (TL + döviz), firma başlığı, mutabık/mutabık değil kutuları, imza alanları."""
    from weasyprint import HTML
    from core.services import cari_cikti as cari_cikti_servis
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    tarih = _iso_tarih(request.GET.get("tarih")) or tr_bugun()
    if not cari.muhasebe_kodu:
        messages.error(request, "Bu carinin muhasebe hesabı tanımlı değil; mutabakat mektubu üretilemiyor.")
        return redirect("core:cari_ekstresi", pk=cari.pk)
    ctx = {"cari": cari, "tarih": tarih, "belge_tarihi": tr_bugun(), **cari_cikti_servis.mutabakat_baglami(cari, tarih), **_pdf_firma_baglami()}
    resp = HttpResponse(HTML(string=render_to_string("core/cari_mutabakat_pdf.html", ctx)).write_pdf(), content_type="application/pdf")
    resp["Content-Disposition"] = _pdf_content_disposition(_pdf_dosya_adi("mutabakat", cari.unvan[:40], f"{tarih:%Y%m%d}"))
    resp["Cache-Control"] = "private, no-store"
    return resp


# === FİNANS — Kasa ===
@ekran_gerekli("kasa")
def kasalar(request):
    return render(request, "core/kasa_listesi.html",
                  {"kasalar": finans_servis.aktif_kasalar()})


@ekran_gerekli("kasa")
def kasa_ekle(request):
    if request.method == "POST":
        form = KasaForm(request.POST)
        if form.is_valid():
            try:
                finans_servis.kasa_olustur(
                    ad=form.cleaned_data["ad"],
                    para_birimi=form.cleaned_data["para_birimi"],
                    muhasebe_kodu=form.cleaned_data["muhasebe"].hesap_kodu,
                    kullanici=request.user)
                messages.success(request, "Kasa eklendi.")
                return redirect("core:kasalar")
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KasaForm()
    return render(request, "core/kasa_form.html",
                  {"form": form, "baslik": "Yeni Kasa", "iptal_url": reverse("core:kasalar")})


@ekran_gerekli("kasa")
def kasa_duzenle(request, pk):
    kasa = get_object_or_404(Kasa, pk=pk, silindi=False)
    if request.method == "POST":
        form = KasaForm(request.POST, mevcut_hesap=kasa.muhasebe.hesap_kodu)
        if form.is_valid():
            try:
                finans_servis.kasa_guncelle(
                    kasa, ad=form.cleaned_data["ad"],
                    para_birimi=form.cleaned_data["para_birimi"],
                    muhasebe_kodu=form.cleaned_data["muhasebe"].hesap_kodu,
                    kullanici=request.user)
                messages.success(request, "Kasa güncellendi.")
                return redirect("core:kasalar")
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KasaForm(initial={"ad": kasa.ad, "para_birimi": kasa.para_birimi,
                                 "muhasebe": kasa.muhasebe.hesap_kodu},
                        mevcut_hesap=kasa.muhasebe.hesap_kodu)
    return render(request, "core/kasa_form.html",
                  {"form": form, "baslik": "Kasa Düzenle", "iptal_url": reverse("core:kasalar")})


@ekran_gerekli("kasa")
def kasa_sil(request, pk):
    kasa = get_object_or_404(Kasa, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            finans_servis.kasa_sil(kasa, kullanici=request.user)
            messages.success(request, "Kasa silindi.")
        except finans_servis.FinansHatasi as e:
            messages.error(request, str(e))
    return redirect("core:kasalar")


# Kasa hareket tipleri (Slice 2'de tipe göre otomatik dengeli fiş üretilecek).
def _son_bir_ay(bugun):
    """bugün − 1 takvim ayı (ayın günü taşarsa o ayın son gününe kırpılır)."""
    ay = bugun.month - 1 or 12
    yil = bugun.year - (1 if bugun.month == 1 else 0)
    gun = min(bugun.day, calendar.monthrange(yil, ay)[1])
    return datetime.date(yil, ay, gun)


@ekran_gerekli("kasa")
def kasa_detay(request, pk):
    """Kasa detayı: lacivert başlık + 5 hareket aksiyonu + kasa ekstresi
    (bağlı muhasebe hesabının devirli ekstresi). Tarih + açıklama filtreli;
    varsayılan dönem SON 1 AY. Açıklama filtresi yürüyen bakiyeyi bozmaz:
    ekstre tüm dönem için hesaplanır, satırlar yalnız gösterimde süzülür."""
    kasa = get_object_or_404(Kasa, pk=pk, silindi=False)

    bugun = tr_bugun()
    form = MizanFiltreForm(request.GET) if request.GET else None
    if form and form.is_valid():
        b, s = form.cleaned_data["baslangic"], form.cleaned_data["bitis"]
    else:
        b, s = _son_bir_ay(bugun), bugun
        form = MizanFiltreForm(initial={"baslangic": b, "bitis": s})

    ekstre = (ekstre_devirli_servis(kasa.muhasebe.hesap_kodu, b, s)
              if kasa.muhasebe_id else None)

    aciklama = (request.GET.get("aciklama") or "").strip()
    if ekstre and aciklama:
        ara = buyuk_harf_tr(aciklama)
        satirlar = [r for r in ekstre.satirlar
                    if ara in buyuk_harf_tr(r.fis_aciklama or "")
                    or ara in buyuk_harf_tr(r.satir_aciklama or "")]
    else:
        satirlar = ekstre.satirlar if ekstre else []
    satirlar = list(reversed(satirlar))   # ekstre yeni tarihten eskiye (yürüyen bakiye değişmez)

    # Bu kasanın hareketi olan (kaynak=KASA) fişler -> ekstrede İptal aksiyonu için.
    kasa_fis_pks = set(YevmiyeFisi.objects.filter(
        kasa=kasa, kaynak=YevmiyeFisi.Kaynak.KASA, silindi=False
    ).values_list("pk", flat=True))

    return render(request, "core/kasa_detay.html",
                  {"kasa": kasa, "form": form, "ekstre": ekstre,
                   "satirlar": satirlar, "aciklama": aciklama,
                   "kasa_fis_pks": kasa_fis_pks})


def _kasa_hareket_form(request, kasa, tip):
    """Tipe göre kasa hareketi formu (GET) / kaydı (POST) → otomatik dengeli fiş."""
    tan = kasa_hareket_servis.HAREKET[tip]
    if tan["karsi"] == "kasa" and not Kasa.objects.filter(
            silindi=False).exclude(pk=kasa.pk).exists():
        messages.error(request, "Virman için en az iki kasa tanımlı olmalı.")
        return redirect("core:kasa_detay", pk=kasa.pk)
    if tan["karsi"] == "banka" and not BankaHesap.objects.filter(silindi=False).exists():
        messages.error(request, "Önce FİNANS > Banka'dan bir banka hesabı tanımlayın.")
        return redirect("core:kasa_detay", pk=kasa.pk)
    if request.method == "POST":
        form = KasaHareketForm(request.POST, tip=tip, kasa=kasa)
        if form.is_valid():
            try:
                fis = kasa_hareket_servis.hareket_olustur(
                    kasa=kasa, tip=tip, karsi=form.cleaned_data["karsi"],
                    tutar=form.cleaned_data["tutar"], tarih=form.cleaned_data["tarih"],
                    aciklama=form.cleaned_data["aciklama"], kullanici=request.user,
                    kur_override=form.cleaned_data.get("kur"), sayilan_pb=form.cleaned_data.get("sayilan_pb"))
                messages.success(request, f"{tan['ad']} kaydedildi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:kasa_detay", pk=kasa.pk)
            except kasa_hareket_servis.KasaHareketHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KasaHareketForm(tip=tip, kasa=kasa)
    return render(request, "core/kasa_hareket_form.html",
                  {"kasa": kasa, "form": form, "tip": tip, "tan": tan})


@ekran_gerekli("kasa")
def kasa_hareket_ekle(request, pk, tip):
    """Kasa hareketi girişi — 5 tip de tipe göre form + otomatik dengeli fiş (kaynak=KASA)."""
    kasa = get_object_or_404(Kasa, pk=pk, silindi=False)
    if tip not in kasa_hareket_servis.HAREKET:
        messages.error(request, "Geçersiz hareket tipi.")
        return redirect("core:kasa_detay", pk=kasa.pk)
    return _kasa_hareket_form(request, kasa, tip)


@ekran_gerekli("kasa")
def kasa_hareket_sil(request, pk, fis_pk):
    """Kasa hareketini (kaynak=KASA fiş) KALICI siler — kasa detayından (ham fiş ekranı kilitli)."""
    kasa = get_object_or_404(Kasa, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    return _fis_sil_akisi(
        request, fis, baslik=f"Kasa hareketi · {kasa.ad}", geri=reverse("core:kasa_detay", args=[kasa.pk]),
        sil=lambda: kasa_hareket_servis.hareket_sil(fis=fis, kasa=kasa, kullanici=request.user))


@ekran_gerekli("banka")
def banka_hesap_detay(request, pk):
    """Banka hesabı detayı: lacivert başlık + 5 hareket aksiyonu + hesap ekstresi
    (bağlı muhasebe hesabının devirli ekstresi). Tarih + açıklama filtreli;
    varsayılan dönem SON 1 AY. Kasa detayıyla aynı desen, ekstre yeni→eski."""
    hesap = get_object_or_404(BankaHesap, pk=pk, silindi=False)

    bugun = tr_bugun()
    form = MizanFiltreForm(request.GET) if request.GET else None
    if form and form.is_valid():
        b, s = form.cleaned_data["baslangic"], form.cleaned_data["bitis"]
    else:
        b, s = _son_bir_ay(bugun), bugun
        form = MizanFiltreForm(initial={"baslangic": b, "bitis": s})

    ekstre = (ekstre_devirli_servis(hesap.muhasebe.hesap_kodu, b, s)
              if hesap.muhasebe_id else None)

    aciklama = (request.GET.get("aciklama") or "").strip()
    if ekstre and aciklama:
        ara = buyuk_harf_tr(aciklama)
        satirlar = [r for r in ekstre.satirlar
                    if ara in buyuk_harf_tr(r.fis_aciklama or "")
                    or ara in buyuk_harf_tr(r.satir_aciklama or "")]
    else:
        satirlar = ekstre.satirlar if ekstre else []
    satirlar = list(reversed(satirlar))   # ekstre yeni tarihten eskiye (yürüyen bakiye değişmez)

    banka_fis_pks = set(YevmiyeFisi.objects.filter(
        banka_hesap=hesap, kaynak=YevmiyeFisi.Kaynak.BANKA, silindi=False
    ).values_list("pk", flat=True))

    banka_duzenle_pks = set()
    if hesap.para_birimi == "TRY":       # düzenlenebilir: TL hesaptan cariye ödeme (cari satırı BORÇ)
        banka_duzenle_pks = set(YevmiyeSatir.objects.filter(
            fis_id__in=banka_fis_pks, silindi=False, ana_satir__isnull=True, borc__gt=0,
            hesap_id__in=Cari.objects.filter(silindi=False).exclude(muhasebe_kodu="").values("muhasebe_kodu"),
        ).values_list("fis_id", flat=True))
    gorunen = {s.fis_pk for s in satirlar} & banka_fis_pks      # Hesaba Ödeme / Hesaptan Giriş (tek ya da bölünmüş): her para biriminde Düzenle
    for f in YevmiyeFisi.objects.filter(pk__in=gorunen - banka_duzenle_pks):
        if banka_hareket_servis.hesap_hareketi_uygun_mu(f, hesap):
            banka_duzenle_pks.add(f.pk)

    return render(request, "core/banka_hesap_detay.html",
                  {"hesap": hesap, "form": form, "ekstre": ekstre,
                   "satirlar": satirlar, "aciklama": aciklama,
                   "banka_fis_pks": banka_fis_pks, "banka_duzenle_pks": banka_duzenle_pks})


BankaHesapSatirFormSet = formset_factory(BankaHesapSatirForm, extra=0, min_num=1, validate_min=True)


def _banka_hesap_hareket_form(request, hesap, tip):
    """Hesaba Ödeme / Hesaptan Giriş: karşı taraf hesap planından bir ya da birden çok muavin hesap."""
    tan = banka_hareket_servis.HAREKET[tip]
    if request.method == "POST":
        form = BankaHesapHareketForm(request.POST)
        formset = BankaHesapSatirFormSet(request.POST)
        if form.is_valid() and formset.is_valid():
            satirlar = [
                {"hesap_kodu": f.cleaned_data["hesap"].hesap_kodu,
                 "tutar": f.cleaned_data.get("tutar"),
                 "aciklama": f.cleaned_data.get("aciklama", ""),
                 "yatirim_projesi_id": (f.cleaned_data["yatirim_projesi"].pk
                                        if f.cleaned_data.get("yatirim_projesi") else None)}
                for f in formset if f.cleaned_data.get("hesap")]
            try:
                fis = banka_hareket_servis.hareket_olustur(
                    banka_hesap=hesap, tip=tip, karsi=None, satirlar=satirlar,
                    tutar=form.cleaned_data["tutar"], tarih=form.cleaned_data["tarih"],
                    aciklama=form.cleaned_data["aciklama"], kullanici=request.user,
                    kur_override=form.cleaned_data.get("kur"))
                messages.success(request, f"{tan['ad']} kaydedildi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:banka_hesap_detay", pk=hesap.pk)
            except banka_hareket_servis.BankaHareketHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BankaHesapHareketForm()
        formset = BankaHesapSatirFormSet()
    return render(request, "core/banka_hesap_hareket_form.html",
                  {"hesap": hesap, "form": form, "formset": formset, "tip": tip, "tan": tan})


def _banka_hareket_form(request, hesap, tip):
    """Tipe göre banka hesabı hareketi formu (GET) / kaydı (POST) → otomatik dengeli fiş."""
    tan = banka_hareket_servis.HAREKET[tip]
    if tan["karsi"] == "hesap":
        return _banka_hesap_hareket_form(request, hesap, tip)
    if tan["karsi"] == "banka" and not BankaHesap.objects.filter(
            silindi=False).exclude(pk=hesap.pk).exists():
        messages.error(request, "Virman için en az iki banka hesabı tanımlı olmalı.")
        return redirect("core:banka_hesap_detay", pk=hesap.pk)
    if tan["karsi"] == "kasa" and not Kasa.objects.filter(silindi=False).exists():
        messages.error(request, "Önce FİNANS > Kasa'dan bir kasa tanımlayın.")
        return redirect("core:banka_hesap_detay", pk=hesap.pk)
    if request.method == "POST":
        form = BankaHareketForm(request.POST, tip=tip, banka_hesap=hesap)
        if form.is_valid():
            try:
                fis = banka_hareket_servis.hareket_olustur(
                    banka_hesap=hesap, tip=tip, karsi=form.cleaned_data["karsi"],
                    tutar=form.cleaned_data["tutar"], tarih=form.cleaned_data["tarih"],
                    aciklama=form.cleaned_data["aciklama"], kullanici=request.user,
                    kur_override=form.cleaned_data.get("kur"), sayilan_pb=form.cleaned_data.get("sayilan_pb"),
                    sayilan_doviz=form.cleaned_data.get("sayilan_doviz"))
                messages.success(request, f"{tan['ad']} kaydedildi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:banka_hesap_detay", pk=hesap.pk)
            except banka_hareket_servis.BankaHareketHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BankaHareketForm(tip=tip, banka_hesap=hesap)
    return render(request, "core/banka_hareket_form.html",
                  {"hesap": hesap, "form": form, "tip": tip, "tan": tan})


@ekran_gerekli("banka")
def banka_hareket_ekle(request, pk, tip):
    """Banka hesabı hareketi — 7 tip de tipe göre form + otomatik dengeli fiş (kaynak=BANKA)."""
    hesap = get_object_or_404(BankaHesap, pk=pk, silindi=False)
    if tip not in banka_hareket_servis.HAREKET:
        messages.error(request, "Geçersiz hareket tipi.")
        return redirect("core:banka_hesap_detay", pk=hesap.pk)
    return _banka_hareket_form(request, hesap, tip)


@ekran_gerekli("kur_degerleme")
def kur_degerleme(request):
    """Dönem sonu kur değerleme: tarih seç → dry-run önizleme → değerleme fişi; geçmiş değerlemeler
    için tek tuşla ters kayıt."""
    ham = request.GET.get("tarih") or request.POST.get("tarih")
    try:
        tarih = datetime.date.fromisoformat(ham) if ham else tr_bugun()
    except ValueError:
        tarih = tr_bugun()
    if request.method == "POST":
        eylem = request.POST.get("eylem")
        try:
            if eylem == "uygula":
                d = kur_degerleme_servis.uygula(tarih, kullanici=request.user)
                messages.success(request, f"Değerleme fişi oluşturuldu: {d.fis.yil}/{d.fis.fis_no}.")
            elif eylem == "ters":
                d = get_object_or_404(KurDegerleme, pk=request.POST.get("degerleme"), silindi=False)
                ters_ham = request.POST.get("ters_tarih")
                ters_tarih = datetime.date.fromisoformat(ters_ham) if ters_ham else None
                d = kur_degerleme_servis.ters_kayit(d, tarih=ters_tarih, kullanici=request.user)
                messages.success(request, f"Ters kayıt oluşturuldu: {d.ters_fis.yil}/{d.ters_fis.fis_no}.")
        except (kur_degerleme_servis.KurDegerlemeHatasi, ValueError) as e:
            messages.error(request, str(e))
        return redirect(f"{reverse('core:kur_degerleme')}?tarih={tarih.isoformat()}")
    return render(request, "core/kur_degerleme.html", {
        "tarih": tarih, "onizleme": kur_degerleme_servis.onizle(tarih),
        "degerlemeler": KurDegerleme.objects.filter(silindi=False).select_related("fis", "ters_fis")})


@ekran_gerekli("donemsel_dagitim")
def donemsel_dagitim(request):
    """Dönemsel gider (180) aylık dağıtım fişlerini "bu tarihe kadar" üretir (idempotent; gelecek aylar için fiş üretmez)."""
    ham = request.GET.get("tarih") or request.POST.get("tarih")
    try:
        tarih = datetime.date.fromisoformat(ham) if ham else tr_bugun()
    except ValueError:
        tarih = tr_bugun()
    if request.method == "POST":
        try:
            n = donemsel_servis.uret(tarih, kullanici=request.user)
            messages.success(request, f"{n} dönemsel dağıtım fişi oluşturuldu." if n else "Üretilecek dönemsel dağıtım yok (hepsi güncel).")
        except donemsel_servis.DonemselGiderHatasi as e:
            messages.error(request, str(e))
        return redirect(f"{reverse('core:donemsel_dagitim')}?tarih={tarih.isoformat()}")
    from core.models import DonemselDagitim
    bekleyen = (DonemselDagitim.objects.filter(silindi=False, fis__isnull=True, ay_sonu__lte=tarih, fatura__silindi=False,
                                               fatura__durum=Fatura.Durum.ONAYLI)
                .select_related("fatura", "hesap", "gider_hesap").order_by("ay_sonu", "fatura_id", "hesap_id"))
    uretilen = (DonemselDagitim.objects.filter(silindi=False, fis__isnull=False).select_related("fatura", "hesap", "fis")
                .order_by("-ay_sonu", "-id")[:60])
    return render(request, "core/donemsel_dagitim.html", {"tarih": tarih, "bekleyen": bekleyen, "uretilen": uretilen})


@ekran_gerekli("banka")
def doviz_islem_ekle(request):
    """Döviz Alış / Satış (TL ↔ döviz banka/kasa; ortalama kurla maliyet + otomatik kur farkı)."""
    def coz(deger):
        tur, _, pk = (deger or "").partition(":")
        model = BankaHesap if tur == "banka" else Kasa
        return get_object_or_404(model, pk=int(pk), silindi=False)

    if request.method == "POST":
        form = DovizIslemForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            masraflar = [{"hesap_kodu": cd[f"masraf_hesap_{i}"].hesap_kodu, "tutar": cd.get(f"masraf_tutar_{i}")}
                         for i in ("1", "2") if cd.get(f"masraf_hesap_{i}")]
            try:
                kaynak, hedef = coz(cd["kaynak"]), coz(cd["hedef"])
                fis = doviz_islem_servis.doviz_islem_olustur(
                    kaynak=kaynak, hedef=hedef, doviz_tutari=cd["doviz_tutari"], tarih=cd["tarih"],
                    kur=cd.get("kur"), aciklama=cd["aciklama"], masraflar=masraflar,
                    kullanici=request.user)
                messages.success(request, f"Döviz işlemi kaydedildi: fiş {fis.yil}/{fis.fis_no}.")
                sahip = fis.banka_hesap_id
                return redirect("core:banka_hesap_detay", pk=sahip) if sahip else redirect(
                    "core:kasa_detay", pk=fis.kasa_id)
            except doviz_islem_servis.DovizIslemHatasi as e:
                form.add_error(None, str(e))
    else:
        form = DovizIslemForm(initial={k: request.GET.get(k) for k in ("kaynak", "hedef") if request.GET.get(k)})
    return render(request, "core/doviz_islem_form.html", {"form": form, "pb_haritasi": form.pb})


def _banka_hesap_hareketi_duzenle(request, hesap, fis, bilgi):
    """Hesaba Ödeme / Hesaptan Giriş düzenle (tarih, tutar, karşı hesap satırları [bölme], proje, açıklama) — yeni kayıt formuyla aynı alanlar."""
    tip = bilgi["tip"]
    tan = banka_hareket_servis.HAREKET[tip]
    if request.method == "POST":
        form = BankaHesapHareketForm(request.POST)
        formset = BankaHesapSatirFormSet(request.POST)
        if form.is_valid() and formset.is_valid():
            satirlar = [
                {"hesap_kodu": f.cleaned_data["hesap"].hesap_kodu,
                 "tutar": f.cleaned_data.get("tutar"),
                 "aciklama": f.cleaned_data.get("aciklama", ""),
                 "yatirim_projesi_id": (f.cleaned_data["yatirim_projesi"].pk
                                        if f.cleaned_data.get("yatirim_projesi") else None)}
                for f in formset if f.cleaned_data.get("hesap")]
            try:
                banka_hareket_servis.hesap_hareketi_guncelle(
                    fis=fis, banka_hesap=hesap, tutar=form.cleaned_data["tutar"], tarih=form.cleaned_data["tarih"],
                    aciklama=form.cleaned_data["aciklama"], satirlar=satirlar, kur_override=form.cleaned_data.get("kur"),
                    kullanici=request.user)
                messages.success(request, f"{tan['ad']} güncellendi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:banka_hesap_detay", pk=hesap.pk)
            except banka_hareket_servis.BankaHareketHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BankaHesapHareketForm(initial={
            "tutar": bilgi["tutar"], "tarih": fis.tarih, "aciklama": fis.aciklama,
            "kur": bilgi["kur"] if hesap.para_birimi != "TRY" else None})
        formset = BankaHesapSatirFormSet(initial=[
            {"hesap": s.hesap_id, "tutar": s.islem_tutari, "yatirim_projesi": s.yatirim_projesi_id, "aciklama": s.aciklama}
            for s in bilgi["satirlar"]])
    return render(request, "core/banka_hesap_hareket_form.html",
                  {"hesap": hesap, "form": form, "formset": formset, "tip": tip, "tan": tan, "duzenle": True, "fis": fis})


@ekran_gerekli("banka")
def banka_hareket_duzenle(request, pk, fis_pk):
    """Banka hareketini düzenle: Hesaba Ödeme / Hesaptan Giriş (hesap bölme dahil) ya da TL hesaptan cariye ödeme (açıklama + döviz karşılığı)."""
    hesap = get_object_or_404(BankaHesap, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    try:
        return _banka_hesap_hareketi_duzenle(request, hesap, fis, banka_hareket_servis.hesap_hareketi_bilgisi(fis, hesap))
    except banka_hareket_servis.BankaHareketHatasi:
        pass                                                                            # başka yapı: cariye ödeme düzenleme yolu
    try:
        bilgi = banka_hareket_servis.duzenleme_bilgisi(fis, hesap)
    except banka_hareket_servis.BankaHareketHatasi as e:
        messages.error(request, str(e))
        return redirect("core:banka_hesap_detay", pk=hesap.pk)
    if request.method == "POST":
        form = BankaHareketDuzenleForm(request.POST)
        if form.is_valid():
            try:
                banka_hareket_servis.hareket_guncelle(
                    fis=fis, banka_hesap=hesap, aciklama=form.cleaned_data["aciklama"],
                    sayilan_pb=form.cleaned_data.get("sayilan_pb"), sayilan_doviz=form.cleaned_data.get("sayilan_doviz"),
                    kullanici=request.user)
                messages.success(request, f"Hareket güncellendi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:banka_hesap_detay", pk=hesap.pk)
            except banka_hareket_servis.BankaHareketHatasi as e:
                form.add_error(None, str(e))
    else:
        s = bilgi["cari_satiri"]
        doviz = s.islem_pb != "TRY"
        form = BankaHareketDuzenleForm(initial={
            "aciklama": fis.aciklama, "sayilan_pb": s.islem_pb if doviz else "",
            "sayilan_doviz": s.islem_tutari if doviz else None})
    return render(request, "core/banka_hareket_duzenle.html", {"hesap": hesap, "fis": fis, "form": form, "bilgi": bilgi})


@ekran_gerekli("banka")
def banka_hareket_sil(request, pk, fis_pk):
    """Banka hareketini (kaynak=BANKA fiş) KALICI siler — hesap detayından (ham fiş ekranı kilitli)."""
    hesap = get_object_or_404(BankaHesap, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    return _fis_sil_akisi(
        request, fis, baslik=f"Banka hareketi · {hesap.ad}",
        geri=reverse("core:banka_hesap_detay", args=[hesap.pk]),
        sil=lambda: banka_hareket_servis.hareket_sil(fis=fis, banka_hesap=hesap, kullanici=request.user))


# === FİNANS — Banka (kurum) + bağlı hesaplar (master-detail) ===
@ekran_gerekli("banka")
def bankalar(request):
    return render(request, "core/banka_listesi.html",
                  {"bankalar": finans_servis.aktif_bankalar()})


@ekran_gerekli("banka")
def banka_detay(request, pk):
    banka = get_object_or_404(Banka, pk=pk, silindi=False)
    return render(request, "core/banka_detay.html",
                  {"banka": banka, "hesaplar": finans_servis.banka_hesaplari(banka)})


@ekran_gerekli("banka")
def banka_kurum_ekle(request):
    if request.method == "POST":
        form = BankaForm(request.POST, request.FILES)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                logo = gorsel.kucult_webp(cd["logo"], ad="banka") if cd.get("logo") else None
                banka = finans_servis.banka_olustur(
                    ad=cd["ad"], kisa_ad=cd["kisa_ad"], sube=cd["sube"],
                    swift_kod=cd["swift_kod"], musteri_no=cd["musteri_no"],
                    adres=cd["adres"], logo=logo, kullanici=request.user)
                messages.success(request, "Banka eklendi. Şimdi hesap ekleyebilirsiniz.")
                return redirect("core:banka_detay", pk=banka.pk)
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BankaForm()
    return render(request, "core/banka_form.html",
                  {"form": form, "banka": None, "baslik": "Yeni Banka",
                   "iptal_url": reverse("core:bankalar")})


@ekran_gerekli("banka")
def banka_kurum_duzenle(request, pk):
    banka = get_object_or_404(Banka, pk=pk, silindi=False)
    if request.method == "POST":
        form = BankaForm(request.POST, request.FILES)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                logo = gorsel.kucult_webp(cd["logo"], ad="banka") if cd.get("logo") else None
                finans_servis.banka_guncelle(
                    banka, ad=cd["ad"], kisa_ad=cd["kisa_ad"], sube=cd["sube"],
                    swift_kod=cd["swift_kod"], musteri_no=cd["musteri_no"],
                    adres=cd["adres"], logo=logo, kullanici=request.user)
                messages.success(request, "Banka güncellendi.")
                return redirect("core:banka_detay", pk=banka.pk)
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BankaForm(initial={
            "ad": banka.ad, "kisa_ad": banka.kisa_ad, "sube": banka.sube,
            "swift_kod": banka.swift_kod, "musteri_no": banka.musteri_no,
            "adres": banka.adres})
    return render(request, "core/banka_form.html",
                  {"form": form, "banka": banka, "baslik": "Banka Düzenle",
                   "iptal_url": reverse("core:banka_detay", args=[banka.pk])})


@ekran_gerekli("banka")
def banka_kurum_sil(request, pk):
    banka = get_object_or_404(Banka, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            finans_servis.banka_sil(banka, kullanici=request.user)
            messages.success(request, "Banka silindi.")
        except finans_servis.FinansHatasi as e:
            messages.error(request, str(e))
            return redirect("core:banka_detay", pk=banka.pk)
    return redirect("core:bankalar")


@ekran_gerekli("banka")
def banka_hesap_ekle(request, banka_pk):
    banka = get_object_or_404(Banka, pk=banka_pk, silindi=False)
    if request.method == "POST":
        form = BankaHesapForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                finans_servis.banka_hesap_olustur(
                    banka=banka, ad=cd["ad"], hesap_no=cd["hesap_no"], iban=cd["iban"],
                    para_birimi=cd["para_birimi"], muhasebe_kodu=cd["muhasebe"].hesap_kodu,
                    kullanici=request.user)
                messages.success(request, "Hesap eklendi.")
                return redirect("core:banka_detay", pk=banka.pk)
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BankaHesapForm()
    return render(request, "core/finans_form.html",
                  {"form": form, "baslik": "Yeni Hesap — " + banka.ad, "emoji": "🏦",
                   "iptal_url": reverse("core:banka_detay", args=[banka.pk])})


@ekran_gerekli("banka")
def banka_hesap_duzenle(request, pk):
    hesap = get_object_or_404(BankaHesap, pk=pk, silindi=False)
    if request.method == "POST":
        form = BankaHesapForm(request.POST, mevcut_hesap=hesap.muhasebe.hesap_kodu)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                finans_servis.banka_hesap_guncelle(
                    hesap, ad=cd["ad"], hesap_no=cd["hesap_no"], iban=cd["iban"],
                    para_birimi=cd["para_birimi"], muhasebe_kodu=cd["muhasebe"].hesap_kodu,
                    kullanici=request.user)
                messages.success(request, "Hesap güncellendi.")
                return redirect("core:banka_detay", pk=hesap.banka_id)
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BankaHesapForm(initial={
            "ad": hesap.ad, "hesap_no": hesap.hesap_no, "iban": hesap.iban,
            "para_birimi": hesap.para_birimi, "muhasebe": hesap.muhasebe.hesap_kodu},
            mevcut_hesap=hesap.muhasebe.hesap_kodu)
    return render(request, "core/finans_form.html",
                  {"form": form, "baslik": "Hesap Düzenle", "emoji": "🏦",
                   "iptal_url": reverse("core:banka_detay", args=[hesap.banka_id])})


@ekran_gerekli("banka")
def banka_hesap_sil(request, pk):
    hesap = get_object_or_404(BankaHesap, pk=pk, silindi=False)
    banka_pk = hesap.banka_id
    if request.method == "POST":
        try:
            finans_servis.banka_hesap_sil(hesap, kullanici=request.user)
            messages.success(request, "Hesap silindi.")
        except finans_servis.FinansHatasi as e:
            messages.error(request, str(e))
    return redirect("core:banka_detay", pk=banka_pk)


# === TEKLİF & SİPARİŞ — Satınalma/Satış Teklifi ve Siparişi (yevmiye/stok üretmez) ===
_TS_EKRAN = {
    (TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.ALIS): "satinalma_teklifleri",
    (TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.ALIS): "satinalma_siparisleri",
    (TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.ALIS): "satinalma_irsaliyeleri",
    (TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.SATIS): "satis_irsaliyeleri",
    (TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.SATIS): "satis_teklifleri",
    (TeklifSiparis.BelgeTur.PROFORMA, TeklifSiparis.Yon.SATIS): "satis_proformalari",
    (TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.SATIS): "satis_siparisleri",
}
_TS_EKLE = {
    (TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.ALIS): "satinalma_teklif_ekle",
    (TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.ALIS): "satinalma_siparis_ekle",
    (TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.ALIS): "satinalma_irsaliye_ekle",
    (TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.SATIS): "satis_irsaliye_ekle",
    (TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.SATIS): "satis_teklif_ekle",
    (TeklifSiparis.BelgeTur.PROFORMA, TeklifSiparis.Yon.SATIS): "satis_proforma_ekle",
    (TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.SATIS): "satis_siparis_ekle",
}
_TS_EMOJI = {
    "satinalma_teklifleri": "📥", "satinalma_siparisleri": "🛒",
    "satinalma_irsaliyeleri": "🚚", "satis_teklifleri": "📤", "satis_proformalari": "🧾",
    "satis_siparisleri": "📦", "satis_irsaliyeleri": "🚛",
}
TeklifSiparisKalemFormSet = formset_factory(
    TeklifSiparisKalemForm, extra=0, min_num=1, validate_min=True)
# Satış Teklifi: satır sayısı GET'te satış ürünü kataloğunun boyutuna sabitlenir (bkz.
# satis_teklif_ekle) — min_num burada 0 (formset başlangıçta zaten dolu; "hiç ürün yok"
# durumu ayrıca view'de kontrol edilir).
SatisTeklifKalemFormSet = formset_factory(SatisTeklifKalemForm, extra=0)
# Satış Proforması: aynı desen (bkz. satis_proforma_ekle) — TEK FARK, kalem formunda
# gerçek Miktar alanı var (SatisProformaKalemForm).
SatisProformaKalemFormSet = formset_factory(SatisProformaKalemForm, extra=0)


_TS_SAYFA_BOYUTLARI = (25, 50, 100, 200)

# Durum sekmeleri/filtresi — Satış Teklifi'nin Gönderildi/Kabul/Red/Süresi Doldu/İptal
# akışı yalnız kendi listesinde görünür; diğer 6 belge_tur/yön kombinasyonu hâlâ yalnız
# Taslak/Onaylı gösterir (bkz. TeklifSiparis.Durum docstring'i — _ts_liste'nin sat_teklif
# bayrağına göre ikisinden birini seçer).
_TS_DURUM_STANDART = (TeklifSiparis.Durum.TASLAK, TeklifSiparis.Durum.ONAYLI)
_TS_DURUM_SATIS_TEKLIFI = (
    TeklifSiparis.Durum.TASLAK, TeklifSiparis.Durum.GONDERILDI, TeklifSiparis.Durum.KABUL,
    TeklifSiparis.Durum.RED, TeklifSiparis.Durum.SURESI_DOLDU, TeklifSiparis.Durum.IPTAL)


def _ts_tarih_coz(deger):
    try:
        return datetime.date.fromisoformat((deger or "").strip())
    except ValueError:
        return None


def _ts_liste(request, belge_tur, yon, baslik, emoji):
    sat_teklif = (belge_tur == TeklifSiparis.BelgeTur.TEKLIF
                 and yon == TeklifSiparis.Yon.SATIS)
    durum_secenekleri = _TS_DURUM_SATIS_TEKLIFI if sat_teklif else _TS_DURUM_STANDART
    durum_etiketleri = dict(TeklifSiparis.Durum.choices)
    ara = (request.GET.get("ara") or "").strip()
    durum = request.GET.get("durum") or ""
    if durum not in durum_secenekleri:
        durum = ""
    ulke_id = (request.GET.get("ulke") or "").strip() if sat_teklif else ""
    tarih_bas = _ts_tarih_coz(request.GET.get("bas"))
    tarih_bit = _ts_tarih_coz(request.GET.get("bit"))
    try:
        boyut = int(request.GET.get("boyut", 50))
    except ValueError:
        boyut = 50
    if boyut not in _TS_SAYFA_BOYUTLARI:
        boyut = 50
    # "donustu" rozeti yalnız TEKLİF/PROFORMA/SİPARİŞ için anlamlı (bir sonraki belgeye
    # kaynak_teklif/kaynak_proforma/kaynak_siparis self-FK'sıyla dönüşür). ALIŞ+TEKLİF hedefi
    # Sipariş, SATIŞ+TEKLİF hedefi Proforma (bkz. TeklifSiparis docstring'i). İRSALİYE→Fatura
    # dönüşümü zaten şablonda ayrı (k.fatura_id — "🧾 Faturaya Dönüştü") gösteriliyor, burada
    # tekrar hesaplanmaz.
    donustu_etiket = taslak_etiket = None                  # hedef ONAYLI → "Dönüştü"; hedef hâlâ TASLAK → "… taslağı var" (2026-10-14)
    if belge_tur == TeklifSiparis.BelgeTur.SIPARIS:
        donusen_var = TeklifSiparis.objects.filter(kaynak_siparis=OuterRef("pk"), silindi=False)
        donustu_etiket, taslak_etiket = "🔁 İrsaliyeye Dönüştü", "📝 İrsaliye taslağı var"
    elif belge_tur == TeklifSiparis.BelgeTur.PROFORMA:
        donusen_var = TeklifSiparis.objects.filter(kaynak_proforma=OuterRef("pk"), silindi=False)
        donustu_etiket, taslak_etiket = "🔁 Siparişe Dönüştü", "📝 Sipariş taslağı var"
    elif belge_tur == TeklifSiparis.BelgeTur.TEKLIF and yon == TeklifSiparis.Yon.SATIS:
        donusen_var = TeklifSiparis.objects.filter(kaynak_teklif=OuterRef("pk"), silindi=False)
        donustu_etiket, taslak_etiket = "🔁 Proformaya Dönüştü", "📝 Proforma taslağı var"
    elif belge_tur == TeklifSiparis.BelgeTur.TEKLIF:
        donusen_var = TeklifSiparis.objects.filter(kaynak_teklif=OuterRef("pk"), silindi=False)
        donustu_etiket, taslak_etiket = "🔁 Siparişe Dönüştü", "📝 Sipariş taslağı var"
    else:
        donusen_var = TeklifSiparis.objects.filter(pk=-1)   # her zaman boş — geçerli pk asla negatif değil
    temel = teklif_siparis_servis.aktif_teklif_siparisler(belge_tur, yon)
    faturalanmamis = belge_tur == TeklifSiparis.BelgeTur.IRSALIYE and request.GET.get("faturalanmamis") == "1"          # irsaliye listesi: onaylı + faturası olmayanlar
    if faturalanmamis:
        temel = temel.filter(durum=TeklifSiparis.Durum.ONAYLI, fatura__isnull=True)
    if ara:
        buyuk = buyuk_harf_tr(ara)
        temel = temel.filter(
            Q(cari__unvan__contains=buyuk) | Q(cari__kod__icontains=ara)
            | Q(aday_musteri__unvan__contains=buyuk) | Q(belge_no__icontains=ara))
    # Ülke filtre seçenekleri yalnız bu listede fiilen kullanılan ülkelerden oluşur (bkz.
    # core.views.cariler'deki aynı desen) — yalnız Satış Teklifi'nde anlamlı.
    ulkeler = None
    if sat_teklif:
        ulkeler = Ulke.objects.filter(
            Q(pk__in=temel.exclude(cari__ulke=None).values_list("cari__ulke_id", flat=True))
            | Q(pk__in=temel.exclude(aday_musteri__ulke=None)
                .values_list("aday_musteri__ulke_id", flat=True))
        ).order_by("ad")
        if ulke_id.isdigit():
            temel = temel.filter(
                Q(cari__ulke_id=ulke_id) | Q(aday_musteri__ulke_id=ulke_id))
        else:
            ulke_id = ""
    if tarih_bas:
        temel = temel.filter(tarih__gte=tarih_bas)
    if tarih_bit:
        temel = temel.filter(tarih__lte=tarih_bit)
    # Durum sayaçları (rozet/sekme) arama+tarih süzgecine göre, durum filtresinden ÖNCE —
    # her sekmenin kaç kayıt getireceğini kullanıcı durumu değiştirmeden görsün. ÖNEMLİ:
    # bu, kalem_sayisi/donustu JOIN'leri EKLENMEDEN ÖNСЕ, ham `temel` üzerinden hesaplanır —
    # aksi halde Count("pk") her teklifi kendi kalem satırı sayısı kadar tekrar sayar
    # (ör. 4 teklif × ~11-14 kalem ≈ 55 gibi yanlış, şişirilmiş bir sayı çıkar).
    sayimlar = {d: 0 for d in durum_secenekleri}
    for satir in temel.values("durum").annotate(n=Count("pk")):
        if satir["durum"] in sayimlar:
            sayimlar[satir["durum"]] = satir["n"]
    durum_sekmeleri = [{"kod": kod, "ad": durum_etiketleri[kod], "n": sayimlar.get(kod, 0)}
                       for kod in durum_secenekleri]
    # annotate(Count(...)) model Meta.ordering'i (-tarih, -id) SESSİZCE sıfırlıyor (Django,
    # GROUP BY gerektiren bir annotate'ten sonra örtük varsayılan sıralamayı korumuyor) —
    # bu yüzden en yeni üstte kalsın diye burada AÇIKÇA tekrar belirtiliyor.
    kayitlar = (temel.filter(durum=durum) if durum else temel).annotate(
        donustu=Exists(donusen_var),
        donustu_onayli=Exists(donusen_var.filter(durum=TeklifSiparis.Durum.ONAYLI)),
        kalem_sayisi=Count("kalemler", filter=Q(kalemler__silindi=False)),
    ).order_by("-tarih", "-id").select_related("fatura").prefetch_related("kalemler__kdv", "kalemler__tevkifat")
    sayfa = Paginator(kayitlar, boyut).get_page(request.GET.get("sayfa"))
    if belge_tur == TeklifSiparis.BelgeTur.SIPARIS:         # kısmi teslim (alış) / kısmi sevk (satış) rozetleri (bkz. core.services.siparis_teslim)
        from core.services import siparis_teslim
        sayfa_idler = [k.pk for k in sayfa]
        teslim_durum = siparis_teslim.durumlar(sayfa_idler)
        taslakli = set(TeklifSiparis.objects.filter(silindi=False, belge_tur=TeklifSiparis.BelgeTur.IRSALIYE, durum=TeklifSiparis.Durum.TASLAK,
                                                    kaynak_siparis_id__in=sayfa_idler).values_list("kaynak_siparis_id", flat=True))
        for k in sayfa:
            k.teslim_durumu = teslim_durum[k.pk]["durum"] if k.durum == TeklifSiparis.Durum.ONAYLI else ""
            k.irsaliye_taslagi = k.pk in taslakli
    if belge_tur == TeklifSiparis.BelgeTur.SIPARIS and yon == TeklifSiparis.Yon.SATIS:       # bağlı AKTİF (iptal olmayan) üretim siparişi rozeti
        aktif_us = {}
        for e in (UretimEmri.objects.filter(silindi=False, kaynak_siparis_id__in=[k.pk for k in sayfa]).exclude(durum=UretimEmri.Durum.IPTAL).order_by("pk")):
            aktif_us[e.kaynak_siparis_id] = e
        for k in sayfa:
            k.us = aktif_us.get(k.pk)
    # sayfa linkleri: sayfa DIŞINDAKİ her şeyi (durum dahil) korur — yalnız sayfa değişir.
    sabit_qs = request.GET.copy()
    sabit_qs.pop("sayfa", None)
    # sekme linkleri: durum'u KENDİ href'i belirler (?durum=KOD) — sabit_qs'te de durum
    # olursa aynı isim iki kez eklenip son değer (eski durum) kazanır; bu yüzden ayrı.
    sekme_qs = sabit_qs.copy()
    sekme_qs.pop("durum", None)
    fat_qs = sabit_qs.copy()                                    # "Faturalanmamış" sekmesi: kendi parametresini kendisi belirler
    fat_qs.pop("faturalanmamis", None)
    # Satış Teklifi'nde henüz fatura/sipariş olmadığı için "ödenecek" (tevkifat düşülmüş)
    # kavramı yok — liste bu ekranda sade tutuluyor (Cari/Tarih/Belge No/Durum/Ülke +
    # tıklanabilir satır); tutar yalnız detay sayfasında/PDF'te gösterilir.
    return render(request, "core/teklif_siparis_listesi.html", {
        "kayitlar": sayfa, "baslik": baslik, "emoji": emoji, "ara": ara,
        "durum": durum, "bas": request.GET.get("bas", ""), "bit": request.GET.get("bit", ""),
        "boyut": boyut, "sayfa_boyutlari": _TS_SAYFA_BOYUTLARI,
        "toplam": sum(sayimlar.values()), "durum_sekmeleri": durum_sekmeleri,
        "sabit_qs": sabit_qs.urlencode(), "sekme_qs": sekme_qs.urlencode(), "fat_qs": fat_qs.urlencode(),
        "donustu_etiket": donustu_etiket, "taslak_etiket": taslak_etiket, "sat_teklif": sat_teklif,
        "ulkeler": ulkeler, "ulke_id": ulke_id,
        "coklu_fatura": belge_tur == TeklifSiparis.BelgeTur.IRSALIYE,        # "Seçilenleri Faturaya Çevir"
        "coklu_fatura_url": "core:irsaliyeleri_faturaya_cevir",
        "irsaliye_listesi": belge_tur == TeklifSiparis.BelgeTur.IRSALIYE, "faturalanmamis": faturalanmamis,
        "kismi_etiket": "🚚 Kısmi sevk" if yon == TeklifSiparis.Yon.SATIS else "📦 Kısmi teslim",
        "tamam_etiket": "✅ Sevk edildi" if yon == TeklifSiparis.Yon.SATIS else "✅ Tamamlandı",
        "ekle_url": "core:" + _TS_EKLE[(belge_tur, yon)]})


@ekran_gerekli("satinalma_teklifleri")
def satinalma_teklifleri(request):
    return _ts_liste(request, TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.ALIS,
                     "Satınalma Teklifleri", "📥")


@ekran_gerekli("satinalma_siparisleri")
def satinalma_siparisleri(request):
    return _ts_liste(request, TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.ALIS,
                     "Satınalma Siparişleri", "🛒")


@ekran_gerekli("satinalma_irsaliyeleri")
def satinalma_irsaliyeleri(request):
    return _ts_liste(request, TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.ALIS,
                     "Alış İrsaliyeleri", "🚚")


@ekran_gerekli("satis_irsaliyeleri")
def satis_irsaliyeleri(request):
    return _ts_liste(request, TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.SATIS,
                     "Satış İrsaliyeleri", "🚛")


@ekran_gerekli("satis_teklifleri")
def satis_teklifleri(request):
    return _ts_liste(request, TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.SATIS,
                     "Satış Teklifleri", "📤")


@ekran_gerekli("satis_siparisleri")
def satis_siparisleri(request):
    return _ts_liste(request, TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.SATIS,
                     "Satış Siparişleri", "📦")


def _stok_meta(yon=None):
    """Kalem satırı JS'i için stok başına KDV oranı + tevkifat oranı + üretim/fatura
    birim çevirisi + alış fiyatı (varsa Birim Fiyat'a otomatik öneri için) + (yalnız ALIŞ
    yönünde) Tedarikçi Ürün Adı — stok seçilince alan altında ayrıca gösterilir (satış
    tarafında hiç dönmez, bkz. forms.py'deki akıllı-seç etiketiyle aynı ayrım)."""
    return {str(s.pk): {
        "kdv": float(s.kdv.oran) if s.kdv_id else 0,
        "tevkifat": (float(s.tevkifat.pay) / float(s.tevkifat.payda))
                    if (s.tevkifat_id and s.tevkifat.payda) else 0,
        "cevirici": float(s.cevirici),
        "uretim": s.uretim_birimi.kisa_ad,
        "fatura": s.fatura_birimi.kisa_ad,
        "alisFiyati": float(s.alis_fiyati) if s.alis_fiyati is not None else None,
        "alisFiyatiPb": s.alis_fiyati_pb,
        "tedarikciAdi": (s.tedarikci_adi or None) if yon == "ALIS" else None,
    } for s in Stok.objects.filter(silindi=False)
      .select_related("kdv", "tevkifat", "uretim_birimi", "fatura_birimi")}


def _satis_teklif_stok_meta():
    """Satış Teklifi ekranı için: satis_urunu=True her stoğun görsel/model kodu/KDV oranı
    + PB başına aktif satış fiyatı (yoksa None -> JS'te 'fiyat tanımlı değil' uyarısı).
    (ürünler, meta) döner — ürünler formset'in başlangıç satırlarını, meta JS'in fiyat/
    görsel verisini besler."""
    urunler = list(stok_servis.satis_urunleri_fiyatlariyla())
    meta = {}
    for s in urunler:
        fiyatlar = {f.para_birimi: float(f.fiyat) for f in s.fiyatlar.all()}
        meta[str(s.pk)] = {
            "kod": s.kod, "ad": s.ad, "modelKodu": s.model_kodu,
            "gorselUrl": s.gorsel.url if s.gorsel else None,
            "kdv": float(s.kdv.oran) if s.kdv_id else 0,
            "fiyatlar": {pb: fiyatlar.get(pb) for pb in ("TRY", "USD", "EUR", "GBP")},
            # Yükleme tipi kodu -> bu ürünün o tipe sığan adedi (navlun dağıtımı için).
            "yukleme": {kod: getattr(s, alan) or None
                        for kod, alan in TanimSecenegi.YUKLEME_ALANI.items()},
        }
    return urunler, meta


def _tip_kodlari():
    """Yükleme Tipi seçeneği pk -> kod (JS, seçilen tipin Stok adet alanını bulmak için)."""
    return {str(s.pk): s.kod for s in TanimSecenegi.objects.filter(
        silindi=False, kategori=TanimSecenegi.Kategori.YUKLEME_TIPI)}


def _secenek_kwargs(cd):
    return {
        "yukleme_sekli_id": cd["yukleme_sekli"].pk if cd.get("yukleme_sekli") else None,
        "odeme_kosulu_id": cd["odeme_kosulu"].pk if cd.get("odeme_kosulu") else None,
        "yukleme_tipi_id": cd["yukleme_tipi"].pk if cd.get("yukleme_tipi") else None,
        "teslim_suresi_id": cd["teslim_suresi"].pk if cd.get("teslim_suresi") else None,
        "navlun_tutari": cd.get("navlun_tutari"),
        "ihracat_kdv0": cd.get("ihracat_kdv0"),                       # İhracat (KDV %0) anahtarı; formda yoksa None → servis varsayılanı
    }


def _cari_meta():
    """Cari başına para birimi + varsayılan iskonto + ihracat (yurt dışı → KDV %0) varsayılanı — cari seçilince JS otomatik
    uygular (elle değiştirilebilir), bkz. satis_teklif_ekle.html."""
    return {str(c.pk): {"pb": c.para_birimi, "iskonto": float(c.iskonto_yuzdesi),
                        "ihracat": teklif_siparis_servis.ihracat_varsayilani(cari=c)}
            for c in Cari.objects.filter(silindi=False).select_related("kategori__ust", "ulke")}


def _cari_ihracat_meta():
    """{cari pk: yurt dışı mı} — satış sipariş/irsaliye formunda İhracat (KDV %0) anahtarının varsayılanı (JS)."""
    return {k: v["ihracat"] for k, v in _cari_meta().items()}


def _aday_meta():
    """Aday müşteri başına para birimi + varsayılan iskonto — _cari_meta ile aynı desen,
    aday seçilince JS otomatik uygular. Cariye zaten dönüşmüş adaylar dahil değil (bkz.
    SatisBelgeBaslikForm.aday_musteri queryset'i)."""
    return {str(a.pk): {"pb": a.para_birimi, "iskonto": float(a.iskonto_yuzdesi),
                        "ihracat": teklif_siparis_servis.ihracat_varsayilani(aday=a)}
            for a in AdayMusteri.objects.filter(silindi=False, cari__isnull=True).select_related("ulke")}


def _banka_meta():
    """FİNANS > Banka'daki açık hesap başına para birimi — Satış Proforması'nda para birimi
    seçilince JS ile o PB'deki hesaplar filtrelenir (bkz. satis_proforma_ekle.html,
    SatisProformaBaslikForm)."""
    return {str(b.pk): {"pb": b.para_birimi}
            for b in BankaHesap.objects.filter(silindi=False, banka__silindi=False)}


def _banka_hesap_pdf_goster(banka_hesap, firma):
    """BankaHesap (FİNANS > Banka altındaki gerçek hesap) kaydını Proforma PDF/detay
    şablonunun beklediği düz alanlara çevirir — banka_adi/sube üst kurumdan (Banka) gelir;
    BankaHesap'ta ayrı bir 'hesap sahibi' alanı yok, bu yüzden firma unvanı kullanılır."""
    return {
        "banka_adi": banka_hesap.banka.ad, "sube": banka_hesap.banka.sube,
        "hesap_adi": banka_hesap.ad, "hesap_sahibi": firma.unvan if firma else "",
        "iban": banka_hesap.iban, "para_birimi": banka_hesap.para_birimi,
        "swift_kod": banka_hesap.banka.swift_kod,
    }


def _satis_irsaliyesi_kalem_kw(belge_tur, yon) -> dict:
    return {"yon": yon, "fiyat_opsiyonel": belge_tur == TeklifSiparis.BelgeTur.IRSALIYE and yon == TeklifSiparis.Yon.SATIS}


def _sevk_form_degerleri(cd) -> dict:
    """Satış irsaliyesi sevk alanları (başka belge türlerinde formda yoktur → boş)."""
    return {"sevk_adresi_id": cd["sevk_adresi"].pk if cd.get("sevk_adresi") else None, "plaka": cd.get("plaka", ""),
            "sofor_adi": cd.get("sofor_adi", ""), "sofor_tckn": cd.get("sofor_tckn", "")}


def _sevk_meta():
    """{sevk adresi pk: cari pk} — satış irsaliyesi formunda sevk adresi listesi seçilen cariye göre süzülür (JS)."""
    return {str(a.pk): a.cari_id for a in CariSevkAdresi.objects.filter(silindi=False, cari__silindi=False)}


def _ts_ekle(request, belge_tur, yon, baslik, emoji):
    ekran = _TS_EKRAN[(belge_tur, yon)]
    satis_irs = belge_tur == TeklifSiparis.BelgeTur.IRSALIYE and yon == TeklifSiparis.Yon.SATIS
    if request.method == "POST":
        bform = TeklifSiparisForm(request.POST, belge_tur=belge_tur, yon=yon)
        formset = TeklifSiparisKalemFormSet(request.POST, form_kwargs=_satis_irsaliyesi_kalem_kw(belge_tur, yon))
        if bform.is_valid() and formset.is_valid():
            satirlar = [
                {"stok_id": f.cleaned_data["stok"].pk, "miktar": f.cleaned_data["miktar"],
                 "birim_fiyat": f.cleaned_data["birim_fiyat"], "iskonto_yuzdesi": f.cleaned_data.get("iskonto_yuzdesi"),
                 "uretim_miktar": f.cleaned_data.get("uretim_miktar"), "varyant": f.cleaned_data.get("varyant")}
                for f in formset if f.dolu_mu()
            ]
            try:
                ts = teklif_siparis_servis.teklif_siparis_olustur(
                    belge_tur=belge_tur, yon=yon, cari_id=bform.cleaned_data["cari"].pk,
                    tarih=bform.cleaned_data["tarih"],
                    gecerlilik_teslim_tarihi=bform.cleaned_data.get("gecerlilik_teslim_tarihi"),
                    para_birimi=bform.cleaned_data.get("para_birimi", "TRY"),
                    kur=bform.cleaned_data.get("kur"),
                    aciklama=bform.cleaned_data.get("aciklama", ""),
                    depo_id=(bform.cleaned_data["depo"].pk
                             if bform.cleaned_data.get("depo") else None),
                    irsaliye_no=bform.cleaned_data.get("irsaliye_no", ""),
                    satirlar=satirlar, kullanici=request.user, ihracat_kdv0=bform.cleaned_data.get("ihracat_kdv0"),
                    **_sevk_form_degerleri(bform.cleaned_data))
                messages.success(request, f"{ts.get_belge_tur_display()} kaydedildi.")
                return redirect("core:teklif_siparis_detay", pk=ts.pk)
            except teklif_siparis_servis.TeklifSiparisHatasi as e:
                bform.add_error(None, str(e))
    else:
        bform = TeklifSiparisForm(belge_tur=belge_tur, yon=yon, initial={"tarih": tr_bugun()} if satis_irs else None)
        formset = TeklifSiparisKalemFormSet(form_kwargs=_satis_irsaliyesi_kalem_kw(belge_tur, yon))
    return render(request, "core/teklif_siparis_ekle.html",
                  {"bform": bform, "formset": formset, "baslik": baslik, "emoji": emoji, "iskonto_sutunu": _iskonto_sutunu(belge_tur, yon), "kalem_sutun": 5 if _iskonto_sutunu(belge_tur, yon) else 4,
                   "satis_irsaliyesi": satis_irs, "sevk_meta": _sevk_meta() if satis_irs else {},
                   "cari_ihracat_meta": _cari_ihracat_meta() if yon == TeklifSiparis.Yon.SATIS else {},
                   "varyant_meta": varyant_servis.varyant_meta(), "stok_meta": _stok_meta(yon), "iptal_url": reverse("core:" + ekran)})


def _iskonto_sutunu(belge_tur, yon) -> bool:
    """Kalem formunda iskonto sütunu görünür mü: yalnız SATIŞ SİPARİŞİ (proforma/tekliften gelen liste fiyatı + iskonto; irsaliye/alış gizli)."""
    return belge_tur == TeklifSiparis.BelgeTur.SIPARIS and yon == TeklifSiparis.Yon.SATIS


@ekran_gerekli("satinalma_teklifleri")
def satinalma_teklif_ekle(request):
    return _ts_ekle(request, TeklifSiparis.BelgeTur.TEKLIF, TeklifSiparis.Yon.ALIS,
                    "Yeni Satınalma Teklifi", "📥")


@ekran_gerekli("satinalma_siparisleri")
def satinalma_siparis_ekle(request):
    return _ts_ekle(request, TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.ALIS,
                    "Yeni Satınalma Siparişi", "🛒")


@ekran_gerekli("satinalma_irsaliyeleri")
def satinalma_irsaliye_ekle(request):
    return _ts_ekle(request, TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.ALIS,
                    "Yeni Alış İrsaliyesi", "🚚")


@ekran_gerekli("satis_irsaliyeleri")
def satis_irsaliye_ekle(request):
    return _ts_ekle(request, TeklifSiparis.BelgeTur.IRSALIYE, TeklifSiparis.Yon.SATIS,
                    "Yeni Satış İrsaliyesi", "🚛")


@ekran_gerekli("satis_teklifleri")
def satis_teklif_ekle(request):
    """Satış Teklifi — bağımsız ekran (paylaşımlı ``_ts_ekle``'yi ÇAĞIRMAZ). Sayfa açılırken
    TÜM satış ürünleri (satis_urunu=True) formsete önceden dolu gelir; miktar YOK (her
    zaman 1 birim fiyatı iletilir); karşı taraf (Cari VEYA Aday Müşteri) seçilince PB/iskonto
    JS ile otomatik uygulanır (bkz. satis_teklif_ekle.html)."""
    urunler, stok_meta = _satis_teklif_stok_meta()
    if request.method == "POST":
        bform = SatisBelgeBaslikForm(request.POST)
        formset = SatisTeklifKalemFormSet(request.POST)
        if bform.is_valid() and formset.is_valid():
            satirlar = [
                {"stok_id": f.cleaned_data["stok"].pk, "miktar": Decimal("1"),
                 "birim_fiyat": f.cleaned_data["birim_fiyat"],
                 "iskonto_yuzdesi": f.cleaned_data["iskonto_yuzdesi"], "varyant": f.cleaned_data.get("varyant")}
                for f in formset if f.dahil_mi()
            ]
            if not satirlar:
                bform.add_error(None, "En az bir ürün teklife dahil edilmelidir.")
            else:
                cd = bform.cleaned_data
                try:
                    ts = teklif_siparis_servis.teklif_siparis_olustur(
                        belge_tur=TeklifSiparis.BelgeTur.TEKLIF, yon=TeklifSiparis.Yon.SATIS,
                        cari_id=(cd["cari"].pk if cd.get("cari") else None),
                        aday_musteri_id=(cd["aday_musteri"].pk if cd.get("aday_musteri") else None),
                        tarih=cd["tarih"],
                        gecerlilik_teslim_tarihi=cd.get("gecerlilik_teslim_tarihi"),
                        para_birimi=cd.get("para_birimi", "TRY"),
                        **_secenek_kwargs(cd),
                        taslak_olarak_kaydet=cd.get("taslak_olarak_kaydet", False),
                        satirlar=satirlar, kullanici=request.user)
                    durum_mesaji = ("taslak olarak" if cd.get("taslak_olarak_kaydet")
                                   else "gönderildi olarak")
                    messages.success(
                        request, f"Satış Teklifi {durum_mesaji} kaydedildi: {ts.belge_no}")
                    return redirect("core:teklif_siparis_detay", pk=ts.pk)
                except teklif_siparis_servis.TeklifSiparisHatasi as e:
                    bform.add_error(None, str(e))
    else:
        bform = SatisBelgeBaslikForm()
        formset = SatisTeklifKalemFormSet(initial=[
            {"stok": s.pk, "dahil": True, "iskonto_yuzdesi": Decimal("0"),
             "birim_fiyat": next(
                 (f.fiyat for f in s.fiyatlar.all() if f.para_birimi == "TRY"), None)}
            for s in urunler])
    return render(request, "core/satis_teklif_ekle.html", {
        "bform": bform, "formset": formset, "satirlar": list(zip(urunler, formset)),
        "varyant_meta": varyant_servis.varyant_meta(), "stok_meta": stok_meta, "cari_meta": _cari_meta(), "aday_meta": _aday_meta(),
        "tip_kodlari": _tip_kodlari(), "iptal_url": reverse("core:satis_teklifleri")})


@ekran_gerekli("satis_teklifleri")
def satis_teklif_duzenle(request, pk):
    """Satış Teklifi düzenle — ``satis_teklif_ekle`` ile simetrik (paylaşımlı
    ``teklif_siparis_duzenle``'a hiç dokunmaz). Yalnız SATIŞ+TEKLİF belgeleri kabul eder
    (başka bir kombinasyonun pk'sı 404 verir — URL'den doğrudan erişim de güvenli)."""
    ts = get_object_or_404(
        TeklifSiparis, pk=pk, silindi=False,
        belge_tur=TeklifSiparis.BelgeTur.TEKLIF, yon=TeklifSiparis.Yon.SATIS)
    urunler, stok_meta = _satis_teklif_stok_meta()
    if request.method == "POST":
        bform = SatisBelgeBaslikForm(request.POST)
        formset = SatisTeklifKalemFormSet(request.POST)
        if bform.is_valid() and formset.is_valid():
            satirlar = [
                {"stok_id": f.cleaned_data["stok"].pk, "miktar": Decimal("1"),
                 "birim_fiyat": f.cleaned_data["birim_fiyat"],
                 "iskonto_yuzdesi": f.cleaned_data["iskonto_yuzdesi"], "varyant": f.cleaned_data.get("varyant")}
                for f in formset if f.dahil_mi()
            ]
            if not satirlar:
                bform.add_error(None, "En az bir ürün teklife dahil edilmelidir.")
            else:
                cd = bform.cleaned_data
                try:
                    teklif_siparis_servis.teklif_siparis_guncelle(
                        ts, cari_id=(cd["cari"].pk if cd.get("cari") else None),
                        aday_musteri_id=(cd["aday_musteri"].pk if cd.get("aday_musteri") else None),
                        tarih=cd["tarih"],
                        gecerlilik_teslim_tarihi=cd.get("gecerlilik_teslim_tarihi"),
                        para_birimi=cd.get("para_birimi", "TRY"),
                        aciklama=ts.aciklama,
                        **_secenek_kwargs(cd),
                        satirlar=satirlar, kullanici=request.user)
                    messages.success(request, "Satış Teklifi güncellendi.")
                    return redirect("core:teklif_siparis_detay", pk=ts.pk)
                except teklif_siparis_servis.TeklifSiparisHatasi as e:
                    bform.add_error(None, str(e))
    else:
        bform = SatisBelgeBaslikForm(initial={
            "karsi_taraf_tip": "aday" if ts.aday_musteri_id else "cari",
            "cari": ts.cari_id, "aday_musteri": ts.aday_musteri_id, "tarih": ts.tarih,
            "gecerlilik_teslim_tarihi": ts.gecerlilik_teslim_tarihi,
            "para_birimi": ts.para_birimi,
            "yukleme_sekli": ts.yukleme_sekli_id, "odeme_kosulu": ts.odeme_kosulu_id,
            "yukleme_tipi": ts.yukleme_tipi_id, "teslim_suresi": ts.teslim_suresi_id,
            "navlun_tutari": ts.navlun_tutari, "ihracat_kdv0": ts.ihracat_kdv0})
        mevcut = {k.stok_id: k for k in ts.kalemler.filter(silindi=False)}
        formset = SatisTeklifKalemFormSet(initial=[
            {"stok": s.pk, "dahil": s.pk in mevcut, "varyant": (varyant_servis.secim_degeri(mevcut[s.pk].varyant_id) if s.pk in mevcut else ""),
             "iskonto_yuzdesi": (mevcut[s.pk].iskonto_yuzdesi if s.pk in mevcut
                                 else Decimal("0")),
             "birim_fiyat": (mevcut[s.pk].birim_fiyat if s.pk in mevcut else next(
                 (f.fiyat for f in s.fiyatlar.all() if f.para_birimi == ts.para_birimi), None))}
            for s in urunler])
    return render(request, "core/satis_teklif_ekle.html", {
        "bform": bform, "formset": formset, "satirlar": list(zip(urunler, formset)),
        "varyant_meta": varyant_servis.varyant_meta(), "stok_meta": stok_meta, "cari_meta": _cari_meta(), "aday_meta": _aday_meta(),
        "tip_kodlari": _tip_kodlari(),
        "duzenleme": True,
        "iptal_url": reverse("core:teklif_siparis_detay", args=[ts.pk])})


@ekran_gerekli("satis_proformalari")
def satis_proformalari(request):
    return _ts_liste(request, TeklifSiparis.BelgeTur.PROFORMA, TeklifSiparis.Yon.SATIS,
                     "Satış Proformaları", "🧾")


@ekran_gerekli("satis_proformalari")
def satis_proforma_ekle(request):
    """Satış Proforması — bağımsız ekran (paylaşımlı ``_ts_ekle``'yi ÇAĞIRMAZ, ``satis_teklif_
    ekle`` ile aynı iskelet). Sayfa açılırken TÜM satış ürünleri önceden gelir ama HİÇBİRİ
    dahil değildir (Teklif'in aksine — müşteri hangi üründen kaç adet istediğini belirtmiştir,
    kullanıcı yalnız o satırları işaretleyip gerçek miktarı girer). Genellikle bir Teklif'ten
    "Proformaya Çevir" ile açılır ama bağımsız da oluşturulabilir."""
    urunler, stok_meta = _satis_teklif_stok_meta()
    if request.method == "POST":
        bform = SatisProformaBaslikForm(request.POST)
        formset = SatisProformaKalemFormSet(request.POST)
        if bform.is_valid() and formset.is_valid():
            satirlar = [
                {"stok_id": f.cleaned_data["stok"].pk, "miktar": f.cleaned_data["miktar"],
                 "birim_fiyat": f.cleaned_data["birim_fiyat"],
                 "iskonto_yuzdesi": f.cleaned_data["iskonto_yuzdesi"], "varyant": f.cleaned_data.get("varyant")}
                for f in formset if f.dahil_mi()
            ]
            if not satirlar:
                bform.add_error(None, "En az bir ürün proformaya dahil edilmelidir.")
            else:
                cd = bform.cleaned_data
                try:
                    ts = teklif_siparis_servis.teklif_siparis_olustur(
                        belge_tur=TeklifSiparis.BelgeTur.PROFORMA, yon=TeklifSiparis.Yon.SATIS,
                        cari_id=(cd["cari"].pk if cd.get("cari") else None),
                        aday_musteri_id=(cd["aday_musteri"].pk if cd.get("aday_musteri") else None),
                        tarih=cd["tarih"],
                        gecerlilik_teslim_tarihi=cd.get("gecerlilik_teslim_tarihi"),
                        para_birimi=cd.get("para_birimi", "TRY"),
                        banka_hesabi_id=(cd["banka_hesabi"].pk if cd.get("banka_hesabi") else None),
                        **_secenek_kwargs(cd),
                        satirlar=satirlar, kullanici=request.user)
                    messages.success(request, f"Satış Proforması kaydedildi: {ts.belge_no}")
                    return redirect("core:teklif_siparis_detay", pk=ts.pk)
                except teklif_siparis_servis.TeklifSiparisHatasi as e:
                    bform.add_error(None, str(e))
    else:
        bform = SatisProformaBaslikForm()
        formset = SatisProformaKalemFormSet(initial=[
            {"stok": s.pk, "dahil": False, "iskonto_yuzdesi": Decimal("0"),
             "birim_fiyat": next(
                 (f.fiyat for f in s.fiyatlar.all() if f.para_birimi == "TRY"), None)}
            for s in urunler])
    return render(request, "core/satis_proforma_ekle.html", {
        "bform": bform, "formset": formset, "satirlar": list(zip(urunler, formset)),
        "varyant_meta": varyant_servis.varyant_meta(), "stok_meta": stok_meta, "cari_meta": _cari_meta(), "aday_meta": _aday_meta(),
        "banka_meta": _banka_meta(),
        "iptal_url": reverse("core:satis_proformalari")})


@ekran_gerekli("satis_proformalari")
def satis_proforma_duzenle(request, pk):
    """Satış Proforması düzenle — ``satis_proforma_ekle`` ile simetrik (paylaşımlı
    ``teklif_siparis_duzenle``'a hiç dokunmaz)."""
    ts = get_object_or_404(
        TeklifSiparis, pk=pk, silindi=False,
        belge_tur=TeklifSiparis.BelgeTur.PROFORMA, yon=TeklifSiparis.Yon.SATIS)
    urunler, stok_meta = _satis_teklif_stok_meta()
    if request.method == "POST":
        bform = SatisProformaBaslikForm(request.POST)
        formset = SatisProformaKalemFormSet(request.POST)
        if bform.is_valid() and formset.is_valid():
            satirlar = [
                {"stok_id": f.cleaned_data["stok"].pk, "miktar": f.cleaned_data["miktar"],
                 "birim_fiyat": f.cleaned_data["birim_fiyat"],
                 "iskonto_yuzdesi": f.cleaned_data["iskonto_yuzdesi"], "varyant": f.cleaned_data.get("varyant")}
                for f in formset if f.dahil_mi()
            ]
            if not satirlar:
                bform.add_error(None, "En az bir ürün proformaya dahil edilmelidir.")
            else:
                cd = bform.cleaned_data
                try:
                    teklif_siparis_servis.teklif_siparis_guncelle(
                        ts, cari_id=(cd["cari"].pk if cd.get("cari") else None),
                        aday_musteri_id=(cd["aday_musteri"].pk if cd.get("aday_musteri") else None),
                        tarih=cd["tarih"],
                        gecerlilik_teslim_tarihi=cd.get("gecerlilik_teslim_tarihi"),
                        para_birimi=cd.get("para_birimi", "TRY"),
                        aciklama=ts.aciklama,
                        banka_hesabi_id=(cd["banka_hesabi"].pk if cd.get("banka_hesabi") else None),
                        **_secenek_kwargs(cd),
                        satirlar=satirlar, kullanici=request.user)
                    messages.success(request, "Satış Proforması güncellendi.")
                    return redirect("core:teklif_siparis_detay", pk=ts.pk)
                except teklif_siparis_servis.TeklifSiparisHatasi as e:
                    bform.add_error(None, str(e))
    else:
        bform = SatisProformaBaslikForm(initial={
            "karsi_taraf_tip": "aday" if ts.aday_musteri_id else "cari",
            "cari": ts.cari_id, "aday_musteri": ts.aday_musteri_id, "tarih": ts.tarih,
            "gecerlilik_teslim_tarihi": ts.gecerlilik_teslim_tarihi,
            "para_birimi": ts.para_birimi,
            "yukleme_sekli": ts.yukleme_sekli_id, "odeme_kosulu": ts.odeme_kosulu_id,
            "yukleme_tipi": ts.yukleme_tipi_id, "teslim_suresi": ts.teslim_suresi_id,
            "navlun_tutari": ts.navlun_tutari, "banka_hesabi": ts.banka_hesabi_id,
            "ihracat_kdv0": ts.ihracat_kdv0})
        mevcut = {k.stok_id: k for k in ts.kalemler.filter(silindi=False)}
        formset = SatisProformaKalemFormSet(initial=[
            {"stok": s.pk, "dahil": s.pk in mevcut, "varyant": (varyant_servis.secim_degeri(mevcut[s.pk].varyant_id) if s.pk in mevcut else ""),
             "miktar": mevcut[s.pk].miktar if s.pk in mevcut else None,
             "iskonto_yuzdesi": (mevcut[s.pk].iskonto_yuzdesi if s.pk in mevcut
                                 else Decimal("0")),
             "birim_fiyat": (mevcut[s.pk].birim_fiyat if s.pk in mevcut else next(
                 (f.fiyat for f in s.fiyatlar.all() if f.para_birimi == ts.para_birimi), None))}
            for s in urunler])
    return render(request, "core/satis_proforma_ekle.html", {
        "bform": bform, "formset": formset, "satirlar": list(zip(urunler, formset)),
        "varyant_meta": varyant_servis.varyant_meta(), "stok_meta": stok_meta, "cari_meta": _cari_meta(), "aday_meta": _aday_meta(),
        "banka_meta": _banka_meta(),
        "duzenleme": True,
        "iptal_url": reverse("core:teklif_siparis_detay", args=[ts.pk])})


@ekran_gerekli("satis_siparisleri")
def satis_siparis_ekle(request):
    return _ts_ekle(request, TeklifSiparis.BelgeTur.SIPARIS, TeklifSiparis.Yon.SATIS,
                    "Yeni Satış Siparişi", "📦")


@ekran_gerekli_herhangi("satinalma_teklifleri", "satinalma_siparisleri",
                        "satinalma_irsaliyeleri", "satis_irsaliyeleri", "satis_teklifleri",
                        "satis_proformalari", "satis_siparisleri")
def teklif_siparis_detay(request, pk):
    # silindi filtrelenmez: iptal edilmiş belge de görüntülenebilir (uyarı banner'ıyla).
    ts = get_object_or_404(
        TeklifSiparis.objects.select_related(
            "cari", "aday_musteri", "kaynak_teklif", "kaynak_proforma", "kaynak_siparis",
            "depo", "banka_hesabi", "banka_hesabi__banka"),
        pk=pk)
    kalemler = list(ts.kalemler.filter(silindi=False).select_related("stok__fatura_birimi", "stok__uretim_birimi", "kdv", "tevkifat", "varyant"))
    for k in kalemler:                                                    # satırda standart dışı varyant metni (E-4)
        k.varyant_metni = varyant_servis.standart_disi_metin(k.varyant, "tr") if k.varyant_id else ""
        # BELGE BAZLI KG + ADET: alış kaleminde stoğa giren miktar (uretim_miktar) yazılıysa "123,4 KG = 1.070 AD (oran 0,11533)"
        k.kg_ad = (birim_cevrim_servis.satir_metni(k.stok, k.miktar, k.uretim_miktar)
                   if (ts.yon == TeklifSiparis.Yon.ALIS and k.uretim_miktar is not None) else None)
    ekran = _TS_EKRAN[(ts.belge_tur, ts.yon)]
    emoji = _TS_EMOJI[ekran]
    # kaynak_teklif'in "donustugu belge" ALIŞ'ta Sipariş, SATIŞ'ta Proforma'dır (bkz.
    # TeklifSiparis.kaynak_teklif docstring'i) — iki ayrı context değişkenine ayrılır.
    donusen_siparis = None
    donusen_proforma = None
    if ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF and ts.yon == TeklifSiparis.Yon.ALIS:
        donusen_siparis = ts.donusen_belgeler.filter(silindi=False).first()
    elif ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF and ts.yon == TeklifSiparis.Yon.SATIS:
        donusen_proforma = ts.donusen_belgeler.filter(silindi=False).first()
    elif ts.belge_tur == TeklifSiparis.BelgeTur.PROFORMA:
        donusen_siparis = ts.donusen_siparisler.filter(silindi=False).first()
    donusen_irsaliye = (ts.donusen_irsaliyeler.filter(silindi=False).first()
                       if ts.belge_tur == TeklifSiparis.BelgeTur.SIPARIS else None)
    teslim, siparis_irsaliyeleri, irsaliye_taslagi, irsaliyeye_cevrilebilir = None, [], None, False          # ALIŞ siparişi KISMİ TESLİM (sipariş / teslim / kalan)
    kalan_kapatilabilir = False
    if ts.belge_tur == TeklifSiparis.BelgeTur.SIPARIS and not ts.silindi and ts.durum == TeklifSiparis.Durum.ONAYLI:         # alış: kısmi teslim; satış: kısmi sevk (irsaliye)
        from core.services import siparis_teslim
        teslim = siparis_teslim.durumlar([ts.pk], kalemler=kalemler)[ts.pk]
        satir_haritasi = {s["kalem"].pk: s for s in teslim["kalemler"]}
        for k in kalemler:
            k.teslim_satir = satir_haritasi.get(k.pk)
        stok_haritasi = {k.stok_id: k.stok for k in kalemler}
        for s in teslim["siparissiz"]:
            s["stok"] = stok_haritasi.get(s["stok_id"]) or Stok.objects.filter(pk=s["stok_id"]).first()
        siparis_irsaliyeleri = list(ts.donusen_irsaliyeler.filter(silindi=False).order_by("tarih", "pk"))
        irsaliye_taslagi = siparis_teslim.taslak_irsaliye(ts)
        irsaliyeye_cevrilebilir = teslim["kalan_var"] and irsaliye_taslagi is None
        kalan_kapatilabilir = ts.yon == TeklifSiparis.Yon.ALIS and teslim["teslim_var"] and teslim["kalan_var"] and irsaliye_taslagi is None
    faturalanmamis_irsaliyeler = []
    if ts.belge_tur == TeklifSiparis.BelgeTur.SIPARIS and ts.yon == TeklifSiparis.Yon.SATIS:                              # sevk edilmiş, henüz faturalanmamış irsaliyeler (Faturaya Çevir önerisi)
        faturalanmamis_irsaliyeler = [i for i in siparis_irsaliyeleri if i.durum == TeklifSiparis.Durum.ONAYLI and not i.fatura_id]
    uretim_emri = None
    uretim_emri_acilabilir = False
    ozel_varyant = False
    uretim_rozetleri = []
    if ts.belge_tur == TeklifSiparis.BelgeTur.SIPARIS and ts.yon == TeklifSiparis.Yon.SATIS:
        uretim_emri = ts.uretim_emirleri.filter(silindi=False).exclude(durum=UretimEmri.Durum.IPTAL).first()
        siralama = {UretimEmri.Durum.ACIK: 0, UretimEmri.Durum.KAPALI: 1, UretimEmri.Durum.IPTAL: 2}
        for e in sorted(ts.uretim_emirleri.filter(silindi=False), key=lambda e: (siralama[e.durum], -e.pk)):          # aktif önce, iptaller sonda (soluk)
            uretim_rozetleri.append({"e": e, "yuzde": None if e.durum == UretimEmri.Durum.IPTAL else uretim_servis.uretim_emri_yuzde(e)})
        if not uretim_emri and ts.durum == TeklifSiparis.Durum.ONAYLI:
            uygun, _ = uretim_servis.siparis_uretilebilir_kalemleri(ts)
            ozel_varyant = not planlama_varyant_servis.acik() and uretim_servis.siparis_ozel_varyantli(ts)   # kilit yalnız anahtar KAPALI iken
            uretim_emri_acilabilir = bool(uygun) and not ozel_varyant
    # SATIŞ'taki manuel dönüşüm zincirinde (Teklif->Proforma->Sipariş) kaynak belge artık
    # düzenlenemez/iptal edilemez (bkz. core.services.teklif_siparis._donusum_hedefi_manuel).
    # ALIŞ'taki otomatik zincir kasıtlı olarak kapsam dışı (o yüzden donusen_siparis burada
    # tek başına yeterli değil — yalnız PROFORMA'dan doğan sipariş sayılır). Bir Üretim
    # Emrine bağlanmış sipariş de aynı gerekçeyle kilitlenir: arkada gerçek operasyon kaydı
    # zinciri varken taslağa dönmemeli/silinmemeli.
    donusum_kilitli = bool(
        donusen_proforma or (ts.belge_tur == TeklifSiparis.BelgeTur.PROFORMA and donusen_siparis)
        or uretim_emri)
    return render(request, "core/teklif_siparis_detay.html",
                  {"ts": ts, "kalemler": kalemler, "emoji": emoji,
                   "iskonto_sutunu": _iskonto_sutunu(ts.belge_tur, ts.yon), "kalem_sutun": (5 if _iskonto_sutunu(ts.belge_tur, ts.yon) else 3) + (2 if teslim else 0) + (1 if teslim and teslim["kapatma_var"] else 0),
                   "kalan_kapatilabilir": kalan_kapatilabilir, "faturalanmamis_irsaliyeler": faturalanmamis_irsaliyeler,
                   "teslim": teslim, "siparis_irsaliyeleri": siparis_irsaliyeleri, "irsaliye_taslagi": irsaliye_taslagi, "irsaliyeye_cevrilebilir": irsaliyeye_cevrilebilir,
                   "liste_url": "core:" + ekran, "donusen_siparis": donusen_siparis,
                   "donusen_proforma": donusen_proforma,
                   "donusen_irsaliye": donusen_irsaliye, "donusen_fatura": ts.fatura,
                   "uretim_emri": uretim_emri, "uretim_emri_acilabilir": uretim_emri_acilabilir, "uretim_rozetleri": uretim_rozetleri,
                   "ozel_varyant": ozel_varyant, "ozel_varyant_mesaji": uretim_servis.OZEL_VARYANT_MESAJI,
                   "donusum_kilitli": donusum_kilitli,
                   "ek_bolumu": ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE,                     # Ekler yalnız irsaliyede
                   "ekler": irsaliye_ek_servis.ek_listele(ts) if ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE else []})


@ekran_gerekli("satis_teklifleri")
def teklif_proformaya_cevir(request, pk):
    """Satış Teklifi → Proforma (elle, tek tık). Alış teklifleri buraya hiç gelmez (onaylanınca
    otomatik siparişe dönüşürler, bkz. teklif_siparis_onayla) — URL'e doğrudan erişimde de
    servis katmanı zaten reddeder."""
    teklif = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            proforma = teklif_siparis_servis.teklifi_proformaya_cevir(
                teklif, tarih=tr_bugun(), kullanici=request.user)
            messages.success(
                request, f"Proforma oluşturuldu (teklif {teklif.pk} kaynaklı).")
            return redirect("core:teklif_siparis_detay", pk=proforma.pk)
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=teklif.pk)


@ekran_gerekli("satis_proformalari")
def proforma_siparise_cevir(request, pk):
    """Proforma → Sipariş (elle, tek tık). Aday müşteriye ait proformada servis katmanı
    açık bir hata mesajıyla reddeder (önce Cariye Dönüştür gerekir, bkz.
    proformayi_siparise_cevir)."""
    proforma = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            siparis = teklif_siparis_servis.proformayi_siparise_cevir(
                proforma, tarih=tr_bugun(), kullanici=request.user)
            messages.success(
                request, f"Sipariş oluşturuldu (proforma {proforma.pk} kaynaklı).")
            return redirect("core:teklif_siparis_detay", pk=siparis.pk)
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=proforma.pk)


@ekran_gerekli("satinalma_teklifleri")
def alis_teklif_siparise_cevir(request, pk):
    """ALIŞ Teklif (ONAYLI) → TASLAK Alış Siparişi — yalnız kullanıcı düğmesiyle (2026-10-14: onay otomatik çevirmez)."""
    teklif = get_object_or_404(TeklifSiparis, pk=pk, silindi=False, belge_tur=TeklifSiparis.BelgeTur.TEKLIF, yon=TeklifSiparis.Yon.ALIS)
    if request.method == "POST":
        try:
            siparis = teklif_siparis_servis.teklifi_siparise_cevir(teklif, tarih=tr_bugun(), kullanici=request.user)
            messages.success(request, f"Taslak alış siparişi oluşturuldu ({teklif.belge_no} kaynaklı): {siparis.belge_no}. Kontrol edip onaylayın.")
            return redirect("core:teklif_siparis_detay", pk=siparis.pk)
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=teklif.pk)


@ekran_gerekli("satinalma_siparisleri")
def siparis_kalan_kapat_gorunum(request, pk):
    """Kısmen teslim alınmış satınalma siparişinin KALANINI kapatır (gelmeyecek): tüm kalan (``tumu=1``) ya da kalem bazında (``miktar_<kalem id>``); açıklama zorunlu."""
    from core.services import siparis_teslim
    siparis = get_object_or_404(TeklifSiparis, pk=pk, silindi=False, belge_tur=TeklifSiparis.BelgeTur.SIPARIS, yon=TeklifSiparis.Yon.ALIS)
    if request.method == "POST":
        aciklama = request.POST.get("aciklama", "")
        secim = None
        if not request.POST.get("tumu"):
            secim = {int(k[len("miktar_"):]): v for k, v in request.POST.items() if k.startswith("miktar_") and k[len("miktar_"):].isdigit() and v.strip()}
        try:
            kayitlar = siparis_teslim.kalani_kapat(siparis, aciklama=aciklama, kullanici=request.user, kalem_miktarlari=secim)
            ozet = " · ".join(f"{k.kalem.stok.kod} {k.miktar.normalize():f}" for k in kayitlar)
            messages.success(request, f"Kalan kapatıldı (gelmeyecek): {ozet}. Kapatılan miktar teslim edilmiş sayılmaz; gerekirse sipariş detayından geri alınabilir.")
        except (siparis_teslim.KalanKapatmaHatasi, SayiHatasi) as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=siparis.pk)


@ekran_gerekli("satinalma_siparisleri")
def siparis_kalan_kapatma_geri_al(request, pk):
    """Bir kalan kapatma kaydını geri alır (kalan geri açılır)."""
    from core.services import siparis_teslim
    kayit = get_object_or_404(SiparisKalanKapatma.objects.select_related("siparis"), pk=pk, silindi=False)
    if request.method == "POST":
        try:
            siparis_teslim.kapatmayi_geri_al(kayit, kullanici=request.user)
            messages.success(request, "Kapatma geri alındı; kapatılan miktar tekrar kalan olarak göründü.")
        except siparis_teslim.KalanKapatmaHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=kayit.siparis_id)


@ekran_gerekli_herhangi("satinalma_siparisleri", "satis_siparisleri")
def siparis_irsaliyeye_cevir_gorunum(request, pk):
    """Sipariş (ONAYLI) → TASLAK İrsaliye: depo + tarih seçilir (küçük form), kalan kalemler kopyalanır. ALIŞ: stok girişi irsaliye ONAYLANINCA. SATIŞ (kısmi sevk destekli): stok ÇIKIŞI + maliyet fişi irsaliye ONAYLANINCA."""
    from core.services.depo import varsayilan_depo
    siparis = get_object_or_404(TeklifSiparis, pk=pk, silindi=False, belge_tur=TeklifSiparis.BelgeTur.SIPARIS)
    satis = siparis.yon == TeklifSiparis.Yon.SATIS
    if not ekran_gorebilir(request.user, "satis_siparisleri" if satis else "satinalma_siparisleri"):
        raise PermissionDenied
    depolar = Depo.objects.filter(silindi=False, aktif=True).order_by("kod")
    if request.method == "POST":
        depo = depolar.filter(pk=(request.POST.get("depo") or 0)).first()
        tarih = _iso_tarih(request.POST.get("tarih")) or tr_bugun()
        if depo is None:
            messages.error(request, "Depo seçin.")
        else:
            try:
                varsayilan_adres = siparis.cari.sevk_adresleri.filter(silindi=False).order_by("-varsayilan", "ad").first() if satis else None
                irsaliye = teklif_siparis_servis.siparisi_irsaliyeye_cevir(siparis, tarih=tarih, depo_id=depo.pk, kullanici=request.user,
                                                                          sevk_adresi_id=varsayilan_adres.pk if varsayilan_adres else None)
                if satis:
                    messages.success(request, f"Taslak satış irsaliyesi oluşturuldu ({siparis.belge_no} kaynaklı): {irsaliye.belge_no}. e-İrsaliye no, plaka ve şoförü düzenleyip mal çıkarken onaylayın; stok çıkışı onayda yazılır.")
                else:
                    messages.success(request, f"Taslak alış irsaliyesi oluşturuldu ({siparis.belge_no} kaynaklı): {irsaliye.belge_no}. Mal gelince kontrol edip onaylayın.")
                return redirect("core:teklif_siparis_detay", pk=irsaliye.pk)
            except teklif_siparis_servis.TeklifSiparisHatasi as e:
                messages.error(request, str(e))
                return redirect("core:teklif_siparis_detay", pk=siparis.pk)
    vd = varsayilan_depo(depolar)
    from core.services import siparis_teslim
    kalemler = list(siparis.kalemler.filter(silindi=False).select_related("stok", "varyant"))
    teslim = siparis_teslim.durumlar([siparis.pk], kalemler=kalemler)[siparis.pk]
    return render(request, "core/siparis_irsaliyeye_cevir.html", {"siparis": siparis, "satis": satis, "depolar": depolar, "varsayilan_depo_id": vd.pk if vd else None,
                                                                   "bugun": tr_bugun(), "teslim": teslim, "kalan_satirlari": [s for s in teslim["kalemler"] if s["kalan"] > 0]})


def _irsaliye_ekran_izni(user, yon) -> bool:
    return ekran_gorebilir(user, "satis_irsaliyeleri" if yon == TeklifSiparis.Yon.SATIS else "satinalma_irsaliyeleri")


@ekran_gerekli_herhangi("satinalma_irsaliyeleri", "satis_irsaliyeleri")
def irsaliye_faturaya_cevir_gorunum(request, pk):
    """İrsaliye (ONAYLI) → TASLAK Fatura (alış ya da satış; tip boş, kullanıcı fatura ekranında tip seçip onaylar) — yalnız düğmeyle."""
    irsaliye = get_object_or_404(TeklifSiparis, pk=pk, silindi=False, belge_tur=TeklifSiparis.BelgeTur.IRSALIYE)
    if not _irsaliye_ekran_izni(request.user, irsaliye.yon):
        raise PermissionDenied
    if request.method == "POST":
        try:
            teklif_siparis_servis.irsaliyeyi_faturaya_cevir(irsaliye, kullanici=request.user)
            irsaliye.refresh_from_db()
            messages.success(request, f"Taslak {'satış' if irsaliye.yon == TeklifSiparis.Yon.SATIS else 'alış'} faturası açıldı ({irsaliye.belge_no} kaynaklı); fatura tipini seçip onaylayın.")
            return redirect("core:fatura_detay", pk=irsaliye.fatura_id)
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=irsaliye.pk)


@ekran_gerekli_herhangi("satinalma_irsaliyeleri", "satis_irsaliyeleri")
def irsaliyeleri_faturaya_cevir_gorunum(request):
    """İrsaliye listesinden seçilen (aynı cari, onaylı, faturalanmamış) BİRDEN ÇOK irsaliyeyi (alış ya da satış) TEK taslak faturaya çevirir; tek seçim de aynı yoldan geçer (alış: eski akış)."""
    if request.method != "POST":
        return redirect("core:satinalma_irsaliyeleri")
    ids = [int(x) for x in request.POST.getlist("irsaliye") if x.isdigit()]
    liste = "core:satinalma_irsaliyeleri"
    try:
        irsaliyeler = list(TeklifSiparis.objects.filter(pk__in=ids, belge_tur=TeklifSiparis.BelgeTur.IRSALIYE))
        if irsaliyeler and irsaliyeler[0].yon == TeklifSiparis.Yon.SATIS:
            liste = "core:satis_irsaliyeleri"
        if not ids or len(irsaliyeler) != len(set(ids)):
            raise teklif_siparis_servis.TeklifSiparisHatasi("Faturaya çevrilecek irsaliyeleri listeden seçin." if not ids else "Seçilen irsaliyelerden biri bulunamadı.")
        if any(not _irsaliye_ekran_izni(request.user, i.yon) for i in irsaliyeler):
            raise PermissionDenied
        fatura, kaynaklar = teklif_siparis_servis.irsaliyeleri_faturaya_cevir(irsaliyeler, kullanici=request.user)
    except teklif_siparis_servis.TeklifSiparisHatasi as e:
        messages.error(request, str(e))
        return redirect(liste)
    nolar = ", ".join(i.belge_no for i in kaynaklar)
    messages.success(request, f"Taslak {'satış' if fatura.yon == 'SATIS' else 'alış'} faturası açıldı ({nolar} kaynaklı); fatura tipini seçip onaylayın.")
    return redirect("core:fatura_detay", pk=fatura.pk)


@ekran_gerekli_herhangi("satinalma_siparisleri", "satis_siparisleri")
def siparis_faturaya_cevir(request, pk):
    """Siparişi faturaya çevir: Fatura ekle formunu (core/fatura_ekle.html — Fatura'nın KENDİ
    şablonu, aynen yeniden kullanılır) sipariş verileriyle ön-doldurur. Fatura tipi + depo
    BİLEREK ön-doldurulmaz — bunlar muhasebe hesap haritası/stok deposu belirleyen fatura-
    özel kararlardır; kullanıcı burada seçer/onaylar (tam otomatik DEĞİL, tek tık + gözden
    geçirme). Fatura oluşunca sipariş.fatura set edilir (tek seferlik — TeklifSiparis
    tarafında; Fatura modülü TeklifSiparis'i hiç bilmez)."""
    siparis = get_object_or_404(
        TeklifSiparis, pk=pk, silindi=False, belge_tur=TeklifSiparis.BelgeTur.SIPARIS)
    if siparis.yon == TeklifSiparis.Yon.ALIS:
        messages.error(
            request, "Alış siparişi doğrudan faturaya çevrilemez: önce “İrsaliyeye Çevir”, irsaliye onaylanınca “Faturaya Çevir”.")
        return redirect("core:teklif_siparis_detay", pk=siparis.pk)
    if siparis.fatura_id:
        messages.info(request, "Bu sipariş zaten faturalandırılmış.")
        return redirect("core:fatura_detay", pk=siparis.fatura_id)
    if siparis.durum != TeklifSiparis.Durum.ONAYLI:
        messages.error(request, "Yalnız onaylı sipariş faturaya çevrilebilir.")
        return redirect("core:teklif_siparis_detay", pk=siparis.pk)
    yon = FaturaTipi.Yon.SATIS
    from core.services import siparis_teslim
    teslim_durum = siparis_teslim.siparis_durumu(siparis)
    bekleyen_irsaliyeler = list(siparis.donusen_irsaliyeler.filter(silindi=False, durum=TeklifSiparis.Durum.ONAYLI, fatura__isnull=True).order_by("tarih", "pk"))
    if request.method == "GET" and bekleyen_irsaliyeler and not request.GET.get("irsaliyesiz"):      # sevk edilmiş, faturalanmamış irsaliye var: önce onları öner
        return render(request, "core/siparis_fatura_oneri.html", {"siparis": siparis, "irsaliyeler": bekleyen_irsaliyeler, "kalan_var": teslim_durum["kalan_var"]})
    mukerrer, dosya_uyari = None, False
    if request.method == "POST":
        fform = FaturaForm(request.POST, yon=yon)
        formset = FaturaSatirFormSet(request.POST, form_kwargs={"yon": yon})
        form_tamam, satirlar_tamam = fform.is_valid(), formset.is_valid()
        if form_tamam and satirlar_tamam:
            dosyalar = _fatura_dosyalari_dogrula(request, fform)
            mukerrer = _mukerrer_engeli(fform, yon)
            if not fform.errors:
                cd = fform.cleaned_data
                satirlar = _fatura_satir_girdileri(formset, faturasiz=bool(cd.get("faturasiz")) and not cd.get("fatura_no"))
                try:
                    with transaction.atomic():
                        fatura = fatura_servis.fatura_olustur(
                            tip_id=cd["tip"].pk, cari_id=cd["cari"].pk, tarih=cd["tarih"], fatura_no=cd.get("fatura_no", ""),
                            para_birimi=cd.get("para_birimi", "TRY"), depo_id=(cd["depo"].pk if cd.get("depo") else None),
                            satirlar=satirlar, kullanici=request.user,
                            faturasiz=cd.get("faturasiz", False), mukerrer_onayli=bool(cd.get("mukerrer_onay")))
                        siparis.fatura = fatura
                        siparis.updated_by = request.user
                        siparis.save(update_fields=["fatura", "updated_by", "updated_at"])
                        if siparis.ihracat_kdv0 and not fatura.satirlar.filter(silindi=False).exclude(kdv__oran=0).exists():   # ihracat siparişi + tüm satırlar %0 → istisna kodu faturaya (bilgi)
                            fatura.kdv_istisna_kodu = siparis.kdv_istisna_kodu
                            fatura.save(update_fields=["kdv_istisna_kodu"])
                        dosya_sayisi = _fatura_dosyalari_yaz(request, fatura, dosyalar)
                    messages.success(
                        request, f"Fatura oluşturuldu (sipariş {siparis.pk} kaynaklı); "
                                 f"fiş {fatura.fis.yil}/{fatura.fis.fis_no} oluştu." + (f" {dosya_sayisi} dosya eklendi." if dosya_sayisi else ""))
                    sevk_notu = uretim_servis.siparis_sevk_edildi(siparis, kullanici=request.user)       # üretim siparişi varsa kapanış / uyarı
                    if sevk_notu:
                        messages.warning(request, sevk_notu)
                    if siparis.ihracat_kdv0 and not fatura_servis.ihracat_tipi_mi(fatura.tip):             # ihracat siparişi + yurt içi fatura tipi: uyar (engelleme yok)
                        messages.warning(request, f"⚠ Bu sipariş ihracat (KDV %0, istisna kodu {siparis.kdv_istisna_kodu}) ama fatura tipi “{fatura.tip.ad}” (yurt içi). İhracat için “SATIŞ FATURASI-İHRACAT” tipini seçin.")
                    return redirect("core:fatura_detay", pk=fatura.pk)
                except (fatura_servis.FaturaHatasi, fatura_ek_servis.FaturaEkHatasi) as e:
                    _fatura_hatasi_ekle(fform, e)
        dosya_uyari = bool(request.FILES.getlist("dosyalar"))
    else:
        ihr_tip = fatura_servis.ihracat_fatura_tipi() if siparis.ihracat_kdv0 else None            # ihracat siparişi: tip "SATIŞ FATURASI-İHRACAT" ön-seçili (kullanıcı değiştirebilir)
        fform = FaturaForm(yon=yon, initial={
            "cari": siparis.cari_id, "tarih": tr_bugun(),
            "para_birimi": siparis.para_birimi, **({"tip": ihr_tip.pk} if ihr_tip else {})})
        # NET (iskontolu) birim fiyat, tam hassasiyet: fatura satırında iskonto alanı yok — liste fiyatı taşınırsa iskonto kaybolur, sipariş tutarı
        # ile fatura tutarı tutmaz (irsaliyeyi_faturaya_cevir ile aynı kural). Varyant: sipariş kalem varyantı faturaya taşınır (boş = standart).
        # İrsaliye ile sevk edilmiş miktarlar düşülür: bu akış yalnız sevk EDİLMEMİŞ kalan miktarı faturalar (irsaliyeler ayrıca irsaliyeden faturalanır). İrsaliye yoksa kalan = sipariş.
        kalanlar = teslim_durum["kalan_by_kalem"] if (bekleyen_irsaliyeler or teslim_durum["teslim_var"]) else None
        sifir_kdv = teklif_siparis_servis.sifir_kdv() if siparis.ihracat_kdv0 else None            # ihracat siparişi: satır KDV'si %0 ön-doldurulur (fatura tipi İhracat seçilince zaten %0'a zorlanır)
        ilk = [{"stok": k.stok_id, "miktar": (kalanlar.get(k.pk, k.miktar) if kalanlar is not None else k.miktar), "birim_fiyat": k.net_birim_fiyat_tam,
                "varyant": varyant_servis.secim_degeri(k.varyant_id), **({"kdv": sifir_kdv.pk} if sifir_kdv else {})}
               for k in siparis.kalemler.filter(silindi=False).select_related("stok") if kalanlar is None or kalanlar.get(k.pk, 0) > 0]
        if not ilk:
            messages.info(request, "Siparişin tüm kalemleri irsaliyeyle sevk edilmiş; kalan miktar yok. Sevk edilen irsaliyeleri irsaliye listesinden faturalayın.")
            return redirect("core:teklif_siparis_detay", pk=siparis.pk)
        formset = FaturaSatirFormSet(initial=ilk, form_kwargs={"yon": yon})
    return render(request, "core/fatura_ekle.html", _fatura_form_baglami(
        fform, formset, yon, baslik=f"Fatura Oluştur (Sipariş {siparis.pk} kaynaklı)", iptal_url=reverse("core:teklif_siparis_detay", args=[siparis.pk]),
        mukerrer_fatura=mukerrer, dosya_uyari=dosya_uyari, mevcut_ekler=[]))


@ekran_gerekli_herhangi("satis_siparisleri", "uretim_emirleri")
def siparis_uretim_emrine_cevir(request, pk):
    """SATIŞ Sipariş (ONAYLI) → Üretim Emri. Faturaya Çevir ile aynı UX ağırlığı: tek tık
    DEĞİL, önce siparişin üretime uygun kalemlerini ön-doldurulmuş bir formda göster,
    kullanıcı miktarları gözden geçirsin/istemediği satırı çıkarsın, sonra TEK (çoklu
    kalemli) emir açılır (bkz. core.services.uretim.siparisten_uretim_emri_olustur)."""
    siparis = get_object_or_404(
        TeklifSiparis, pk=pk, silindi=False, belge_tur=TeklifSiparis.BelgeTur.SIPARIS)
    if siparis.yon != TeklifSiparis.Yon.SATIS:
        messages.error(request, "Yalnız satış siparişinden üretim emri açılabilir.")
        return redirect("core:teklif_siparis_detay", pk=siparis.pk)
    mevcut = siparis.uretim_emirleri.filter(silindi=False).exclude(durum=UretimEmri.Durum.IPTAL).first()
    if mevcut:
        messages.info(request, "Bu siparişten zaten bir üretim emri açılmış.")
        return redirect("core:uretim_emri_detay", pk=mevcut.pk)
    if siparis.durum != TeklifSiparis.Durum.ONAYLI:
        messages.error(request, "Yalnız onaylı sipariş için üretim emri açılabilir.")
        return redirect("core:teklif_siparis_detay", pk=siparis.pk)

    if not planlama_varyant_servis.acik() and uretim_servis.siparis_ozel_varyantli(siparis):   # E-4 kilidi: yalnız varyantlı planlama KAPALI iken
        messages.error(request, uretim_servis.OZEL_VARYANT_MESAJI)
        return redirect("core:teklif_siparis_detay", pk=siparis.pk)
    uygun, uygun_degil = uretim_servis.siparis_uretilebilir_kalemleri(siparis)
    if not uygun:
        messages.error(
            request, "Bu siparişte üretime uygun (üretim ürünü + tanımlı operasyonu olan) "
                     "hiçbir kalem yok; üretim emri açılamıyor.")
        return redirect("core:teklif_siparis_detay", pk=siparis.pk)

    onizleme = None
    if request.method == "POST":
        bform = UretimEmriBaslikForm(request.POST)
        formset = SiparisUretimEmriSatirFormSet(request.POST)
        if bform.is_valid() and formset.is_valid():
            secimler = [
                {"kalem_id": f.cleaned_data["kalem_id"],
                 "hedef_miktar": f.cleaned_data["hedef_miktar"]}
                for f in formset if f.dolu_mu()
            ]
            try:
                kalemler, sk = uretim_servis.siparisten_us_kalemleri(siparis, secimler)
                onizleme = uretim_servis.stoktan_karsilama_onizleme(kalemler, siparis_kalemleri=sk, kullanici=request.user)
                stoktan, onayli = _stoktan_coz(request, onizleme)
                if onayli:
                    emir = uretim_servis.siparisten_uretim_emri_olustur(
                        siparis=siparis, depo_id=bform.cleaned_data["depo"].pk,
                        tarih=bform.cleaned_data["tarih"], kalem_secimleri=secimler,
                        aciklama=bform.cleaned_data.get("aciklama", ""), kullanici=request.user, stoktan=stoktan,
                        termin=bform.cleaned_data.get("termin"), oncelik=bform.cleaned_data.get("oncelik") or UretimEmri.Oncelik.NORMAL)
                    messages.success(
                        request, f"Üretim emri açıldı: {emir.no} — sipariş {siparis.pk} kaynaklı.")
                    return redirect("core:uretim_emri_detay", pk=emir.pk)
            except uretim_servis.UretimHatasi as e:
                bform.add_error(None, str(e))
    else:
        bform = UretimEmriBaslikForm(initial={"tarih": tr_bugun(), "termin": siparis.gecerlilik_teslim_tarihi})     # termin: satış siparişinin teslim tarihi (değiştirilebilir)
        formset = SiparisUretimEmriSatirFormSet(initial=[
            {"kalem_id": k.pk, "hedef_miktar": k.miktar} for k in uygun])
    return render(request, "core/siparis_uretim_emri_ekle.html", {
        "bform": bform, "formset": formset, "siparis": siparis,
        "satirlar": zip(uygun, formset), "uygun_degil": uygun_degil, "onizleme": onizleme, "onay_etiket": "Seçimi Onayla ve Üretim Emri Aç",
        "iptal_url": reverse("core:teklif_siparis_detay", args=[siparis.pk])})


@ekran_gerekli_herhangi("satinalma_teklifleri", "satinalma_siparisleri",
                        "satinalma_irsaliyeleri", "satis_irsaliyeleri", "satis_teklifleri",
                        "satis_proformalari", "satis_siparisleri")
def teklif_siparis_duzenle(request, pk):
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    # Satış Teklifi/Proforması artık bağımsız ekranlarla düzenlenir (iskonto/teslim şekli/
    # ödeme koşulu/aday müşteri gibi bu eski paylaşımlı formun bilmediği alanları var —
    # buradan geçilirse sessizce sıfırlanırlardı). Eski URL'e doğrudan gelen istek de
    # güvenle yönlendirilir.
    if ts.yon == TeklifSiparis.Yon.SATIS and ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF:
        return redirect("core:satis_teklif_duzenle", pk=ts.pk)
    if ts.yon == TeklifSiparis.Yon.SATIS and ts.belge_tur == TeklifSiparis.BelgeTur.PROFORMA:
        return redirect("core:satis_proforma_duzenle", pk=ts.pk)
    ekran = _TS_EKRAN[(ts.belge_tur, ts.yon)]
    emoji = _TS_EMOJI[ekran]
    satis_irs = ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE and ts.yon == TeklifSiparis.Yon.SATIS
    if request.method == "POST":
        bform = TeklifSiparisForm(request.POST, belge_tur=ts.belge_tur, yon=ts.yon)
        formset = TeklifSiparisKalemFormSet(request.POST, form_kwargs=_satis_irsaliyesi_kalem_kw(ts.belge_tur, ts.yon))
        if bform.is_valid() and formset.is_valid():
            satirlar = [
                {"stok_id": f.cleaned_data["stok"].pk, "miktar": f.cleaned_data["miktar"],
                 "birim_fiyat": f.cleaned_data["birim_fiyat"], "iskonto_yuzdesi": f.cleaned_data.get("iskonto_yuzdesi"),
                 "uretim_miktar": f.cleaned_data.get("uretim_miktar"), "varyant": f.cleaned_data.get("varyant")}
                for f in formset if f.dolu_mu()
            ]
            try:
                teklif_siparis_servis.teklif_siparis_guncelle(
                    ts, cari_id=bform.cleaned_data["cari"].pk,
                    tarih=bform.cleaned_data["tarih"],
                    gecerlilik_teslim_tarihi=bform.cleaned_data.get("gecerlilik_teslim_tarihi"),
                    para_birimi=bform.cleaned_data.get("para_birimi", "TRY"),
                    kur=bform.cleaned_data.get("kur"),
                    aciklama=bform.cleaned_data.get("aciklama", ""),
                    depo_id=(bform.cleaned_data["depo"].pk
                             if bform.cleaned_data.get("depo") else None),
                    irsaliye_no=bform.cleaned_data.get("irsaliye_no", ""),
                    satirlar=satirlar, kullanici=request.user, ihracat_kdv0=bform.cleaned_data.get("ihracat_kdv0"),
                    **_sevk_form_degerleri(bform.cleaned_data))
                messages.success(request, f"{ts.get_belge_tur_display()} güncellendi.")
                return redirect("core:teklif_siparis_detay", pk=ts.pk)
            except teklif_siparis_servis.TeklifSiparisHatasi as e:
                bform.add_error(None, str(e))
    else:
        bform = TeklifSiparisForm(belge_tur=ts.belge_tur, yon=ts.yon, initial={
            "cari": ts.cari_id, "tarih": ts.tarih,
            "gecerlilik_teslim_tarihi": ts.gecerlilik_teslim_tarihi,
            "para_birimi": ts.para_birimi, "kur": ts.kur, "aciklama": ts.aciklama,
            "depo": ts.depo_id, "irsaliye_no": ts.irsaliye_no,
            "sevk_adresi": ts.sevk_adresi_id, "plaka": ts.plaka, "sofor_adi": ts.sofor_adi, "sofor_tckn": ts.sofor_tckn,
            "ihracat_kdv0": ts.ihracat_kdv0})
        ilk = [{"stok": k.stok_id, "miktar": k.miktar, "birim_fiyat": k.birim_fiyat, "iskonto_yuzdesi": k.iskonto_yuzdesi,
               "uretim_miktar": k.uretim_miktar, "varyant": varyant_servis.secim_degeri(k.varyant_id)}
               for k in ts.kalemler.filter(silindi=False).select_related("stok")]
        formset = TeklifSiparisKalemFormSet(initial=ilk, form_kwargs=_satis_irsaliyesi_kalem_kw(ts.belge_tur, ts.yon))
    return render(request, "core/teklif_siparis_ekle.html",
                  {"bform": bform, "formset": formset,
                   "satis_irsaliyesi": satis_irs, "sevk_meta": _sevk_meta() if satis_irs else {},
                   "cari_ihracat_meta": _cari_ihracat_meta() if ts.yon == TeklifSiparis.Yon.SATIS else {},
                   "baslik": f"{ts.get_belge_tur_display()} Düzenle", "emoji": emoji, "iskonto_sutunu": _iskonto_sutunu(ts.belge_tur, ts.yon),
                   "kalem_sutun": 5 if _iskonto_sutunu(ts.belge_tur, ts.yon) else 4,
                   "varyant_meta": varyant_servis.varyant_meta(), "stok_meta": _stok_meta(ts.yon),
                   "iptal_url": reverse("core:teklif_siparis_detay", args=[ts.pk])})


@ekran_gerekli_herhangi("satinalma_teklifleri", "satinalma_siparisleri",
                        "satinalma_irsaliyeleri", "satis_irsaliyeleri", "satis_teklifleri",
                        "satis_proformalari", "satis_siparisleri")
def teklif_siparis_iptal_gorunum(request, pk):
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        if ts.belge_tur == TeklifSiparis.BelgeTur.IRSALIYE:
            # İrsaliye artık soft-iptal DEĞİL, kalıcı silme (bkz. teklif_siparis_servis.
            # irsaliye_sil) — başarılıysa belge yok olur, detay sayfasına dönülemez.
            ekran = _TS_EKRAN[(ts.belge_tur, ts.yon)]
            try:
                teklif_siparis_servis.irsaliye_sil(ts, kullanici=request.user)
            except teklif_siparis_servis.TeklifSiparisHatasi as e:
                messages.error(request, str(e))
                return redirect("core:teklif_siparis_detay", pk=ts.pk)
            messages.success(request, "İrsaliye kalıcı olarak silindi.")
            if getattr(ts, "sevk_notu", ""):
                messages.warning(request, ts.sevk_notu)
            return redirect("core:" + ekran)
        try:
            teklif_siparis_servis.teklif_siparis_iptal(ts, kullanici=request.user)
            messages.success(request, f"{ts.get_belge_tur_display()} iptal edildi.")
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=ts.pk)


@ekran_gerekli_herhangi("satinalma_teklifleri", "satinalma_siparisleri",
                        "satinalma_irsaliyeleri", "satis_irsaliyeleri", "satis_teklifleri",
                        "satis_proformalari", "satis_siparisleri")
def teklif_siparis_onayla(request, pk):
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            teklif_siparis_servis.teklif_siparis_onayla(ts, kullanici=request.user)
            messages.success(request, f"{ts.get_belge_tur_display()} onaylandı.")
            if getattr(ts, "sevk_notu", ""):
                messages.warning(request, ts.sevk_notu)
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=ts.pk)


@ekran_gerekli_herhangi("satinalma_teklifleri", "satinalma_siparisleri",
                        "satinalma_irsaliyeleri", "satis_irsaliyeleri", "satis_teklifleri",
                        "satis_proformalari", "satis_siparisleri")
def teklif_siparis_onayi_geri_al(request, pk):
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            teklif_siparis_servis.teklif_siparis_onayi_geri_al(ts, kullanici=request.user)
            messages.success(request, f"{ts.get_belge_tur_display()} onayı geri alındı.")
            if getattr(ts, "sevk_notu", ""):
                messages.warning(request, ts.sevk_notu)
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=ts.pk)


# --- Satış Teklifi: Gönderildi/Kabul/Red/İptal (bkz. core.services.teklif_siparis, yalnız
# belge_tur=TEKLIF, yon=SATIS) ---
@ekran_gerekli("satis_teklifleri")
def teklif_gonder_gorunum(request, pk):
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            teklif_siparis_servis.teklif_gonder(ts, kullanici=request.user)
            messages.success(request, "Teklif gönderildi.")
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=ts.pk)


@ekran_gerekli("satis_teklifleri")
def teklif_duzelt_gorunum(request, pk):
    """Gönderilmiş satış teklifini taslağa alır (POST) ve düzenleme ekranına götürür; olmazsa mesajla detaya döner."""
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            teklif_siparis_servis.teklif_duzeltmeye_ac(ts, kullanici=request.user)
            messages.success(request, "Teklif taslağa alındı. Düzenleyip yeniden göndermeyi unutmayın.")
            return redirect("core:satis_teklif_duzenle", pk=ts.pk)
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=ts.pk)


@ekran_gerekli("satis_teklifleri")
def teklif_kabul_gorunum(request, pk):
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            teklif_siparis_servis.teklif_kabul_et(ts, kullanici=request.user)
            messages.success(request, "Teklif kabul edildi olarak işaretlendi.")
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=ts.pk)


@ekran_gerekli("satis_teklifleri")
def teklif_red_gorunum(request, pk):
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        form = TeklifRedForm(request.POST)
        if form.is_valid():
            try:
                teklif_siparis_servis.teklif_reddet(
                    ts, red_nedeni=form.cleaned_data["red_nedeni"], kullanici=request.user)
                messages.success(request, "Teklif reddedildi olarak işaretlendi.")
                return redirect("core:teklif_siparis_detay", pk=ts.pk)
            except teklif_siparis_servis.TeklifSiparisHatasi as e:
                form.add_error(None, str(e))
    else:
        form = TeklifRedForm()
    return render(request, "core/teklif_red_form.html", {"form": form, "ts": ts})


@ekran_gerekli("satis_teklifleri")
def teklif_iptal_gorunum(request, pk):
    ts = get_object_or_404(TeklifSiparis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            teklif_siparis_servis.teklif_iptal_et(ts, kullanici=request.user)
            messages.success(request, "Teklif iptal edildi.")
        except teklif_siparis_servis.TeklifSiparisHatasi as e:
            messages.error(request, str(e))
    return redirect("core:teklif_siparis_detay", pk=ts.pk)


def _pdf_gorsel_b64(gorsel, arkaplan=(255, 255, 255)):
    """Ürün görselini PDF'e gömülecek şekilde hazırlar: WeasyPrint'in şeffaf WebP'yi
    SİYAH dolgu ile çizdiği görüldü (alfa kanalı doğru compositelenmiyor) — bu yüzden
    burada Pillow ile düz bir zemin üzerine biz composite edip PNG (alfasız) olarak
    gömüyoruz; renderer'ın WebP/alfa davranışına hiç bağımlı kalınmıyor."""
    import base64
    import io

    from PIL import Image

    try:
        with gorsel.open("rb") as f:
            img = Image.open(f)
            img.load()
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                img = img.convert("RGBA")
                duz = Image.new("RGB", img.size, arkaplan)
                duz.paste(img, mask=img.split()[-1])
                img = duz
            else:
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            return base64.b64encode(buf.getvalue()).decode("ascii")
    except (OSError, ValueError):
        return None


def _basamak_goster(stok):
    """Basamak sayısı gösterimi: Çift Çıkışlı (model_kodu 'C' + iki eş rakam, ör. 'C66')
    ürünlerde toplam yerine 'X+X' (ör. '6+6') — model_kodu daha güvenilir kaynak, ayrı taraf
    sayısını basamak_sayisi'nden (12) türetmeye çalışmak yerine doğrudan koddan okunur.
    Stok kartında elle yazılmış ``basamak_gosterim`` ("2+2", "4+1"…) DOLUYSA her şeyden önce gelir."""
    elle = (getattr(stok, "basamak_gosterim", "") or "").strip()
    if elle:
        return elle
    if stok.basamak_sayisi is None:
        return None
    kod = (stok.model_kodu or "").upper()
    if (len(kod) == 3 and kod[0] == "C" and kod[1].isdigit() and kod[2].isdigit()
            and kod[1] == kod[2]):
        return f"{kod[1]}+{kod[2]}"
    return str(stok.basamak_sayisi)


def _teslim_sekli_notu(ts, dil, yukleme_sekli_ad, yukleme_tipi_ad, sehir_ad, ulke_ad, E):
    """Teklif PDF'indeki ürün listesi üstü turuncu teslim şekli notu — Incoterm'e
    (ts.yukleme_sekli.kod) göre dinamik. FOB/EXW'de SATICI'nın (bizim) yükleme limanı —
    bkz. TanimSecenegi.ad, ör. "FOB İZMİR" — kullanılır, sonuna sabit ülke eklenir (bu
    firma yalnız Türkiye'den sevkiyat yapıyor). CFR/CIF/DAP'ta navlun/sigorta ALICI'ya
    kadar dahildir; varış konumu olarak ts.taraf (Cari/Aday Müşteri) şehir/ülkesi kullanılır
    (bkz. satis_teklif_pdf_baglam). Tanınmayan/boş kod (admin yeni bir satır eklemiş ama
    henüz kod atamamışsa) güvenli varsayılana düşer: eski statik "navlun dahil" cümlesi."""
    if not ts.yukleme_sekli_id:
        return ""
    kod = ts.yukleme_sekli.kod
    en = dil == "en"
    if kod in ("FOB", "EXW"):
        ulke = "Turkey" if en else "Türkiye"
        if yukleme_tipi_ad:
            if en:
                return f"Prices are {yukleme_sekli_ad}, {ulke}, based on a full {yukleme_tipi_ad}."
            return f"Fiyatlar {yukleme_sekli_ad}, {ulke}, {yukleme_tipi_ad} tam konteyner bazındadır."
        if en:
            return f"Prices are {yukleme_sekli_ad}, {ulke}."
        return f"Fiyatlar {yukleme_sekli_ad}, {ulke} bazındadır."
    if kod in ("CFR", "CIF"):
        varis = f"{sehir_ad}, {ulke_ad}" if sehir_ad and ulke_ad else (sehir_ad or ulke_ad)
        if not varis:
            return ""
        if en:
            cumle = f"Sea freight to {varis} is included."
            if kod == "CIF":
                cumle += " Insurance is included."
        else:
            cumle = f"Fiyatlara {varis} varış limanına kadar deniz navlunu dahildir."
            if kod == "CIF":
                cumle += " Sigorta dahildir."
        return cumle
    if kod == "DAP":
        varis = f"{sehir_ad}, {ulke_ad}" if sehir_ad and ulke_ad else (sehir_ad or ulke_ad)
        if not varis:
            return ""
        if en:
            return f"Freight to {varis} is included."
        return f"Fiyatlara {varis} adresine kadar nakliye dahildir."
    if kod == "NAKLIYE_DAHIL":
        return "Domestic freight is included." if en else "Fiyatlara yurt içi nakliye dahildir."
    if kod == "NAKLIYE_HARIC":
        return ""
    # Tanınmayan/boş kod — güvenli varsayılan: eski statik cümle (yükleme tipi varsa).
    if yukleme_tipi_ad:
        return f"{E['navlun_on']} {yukleme_tipi_ad}{E['navlun_son']}"
    return ""


def satis_teklif_pdf_baglam(ts, kalemler, dil, kullanici):
    """Satış Teklifi PDF şablonuna (satis_teklif_pdf.html) eklenecek bağlam — hem
    teklif_siparis_pdf view'ından hem testlerden çağrılır (context inşası tek yerde, iki
    kopya sürüklenmesin)."""
    E = _PDF_ETIKET[dil]
    for k in kalemler:
        k.urun_ad = k.stok.ad_dil(dil)
        k.varyant_metni = varyant_servis.standart_disi_metin(k.varyant_id, dil)      # yalnız standart dışı seçimler (E-4)
        k.basamak_goster = _basamak_goster(k.stok)
        k.materyal_goster = k.stok.materyal_dil(dil)
    # Yurt içi/dışı: KDV notu yalnız yurt içi alıcıya anlamlı (ihracatta KDV istisnası var —
    # "fiyatlara KDV dahil değildir" ifadesi yurtdışı alıcıyı yanıltır). ts.taraf: Cari VEYA
    # Aday Müşteri (CRM lead) — ortak alan adları (ulke/sehir/unvan) sayesinde tek erişimle
    # ikisini de kapsar (bkz. TeklifSiparis.taraf).
    yurt_ici = not ts.taraf.ulke_id or ts.taraf.ulke.kod == "TR"
    # navlun_var: yalnız KALEM FİYATI gösterimini kontrol eder (nakliye_dahil_fiyat mı,
    # net_birim_fiyat + "(navlun hariç)" mi) — bu, teslim şekli notundan (aşağıda,
    # yukleme_sekli'ye göre) bağımsız bir hesaplama yöntemi bayrağıdır, DEĞİŞMEDİ.
    navlun_var = ts.navlun_tutari is not None and bool(ts.yukleme_tipi_id)
    yukleme_sekli_ad = ts.yukleme_sekli.ad_dil(dil) if ts.yukleme_sekli_id else ""
    yukleme_tipi_ad = ts.yukleme_tipi.ad_dil(dil) if ts.yukleme_tipi_id else ""
    ulke_ad = ts.taraf.ulke.ad_dil(dil) if ts.taraf.ulke_id else ""
    sehir_ad = ts.taraf.sehir.ad_dil(dil) if ts.taraf.sehir_id else ""
    notlar = [E["not_birim_fiyat"]]
    if ts.ihracat_kdv0:
        notlar.append(E["not_ihracat_kdv"])
    elif yurt_ici:
        notlar.append(E["not_kdv"])
    if navlun_var:
        notlar.append(E["not_navlun"])
    notlar.append(E["not_agirlik_tolerans"])
    notlar.append(E["not_yukleme_tahmini"])
    notlar.append(E["not_cbm"])
    if ts.gecerlilik_teslim_tarihi:
        notlar.append(E["not_gecerlilik_tarihli"].format(
            tarih=ts.gecerlilik_teslim_tarihi.strftime("%d.%m.%Y")))
    else:
        notlar.append(E["not_gecerlilik_varsayilan"])
    return {
        "dil": dil, "E": E,
        "yukleme_sekli_ad": yukleme_sekli_ad,
        "odeme_kosulu_ad": ts.odeme_kosulu.ad_dil(dil) if ts.odeme_kosulu_id else "",
        "yukleme_tipi_ad": yukleme_tipi_ad,
        "teslim_suresi_ad": ts.teslim_suresi.ad_dil(dil) if ts.teslim_suresi_id else "",
        "ulke_ad": ulke_ad,
        "sehir_ad": sehir_ad,
        "navlun_var": navlun_var,
        "teslim_notu": _teslim_sekli_notu(
            ts, dil, yukleme_sekli_ad, yukleme_tipi_ad, sehir_ad, ulke_ad, E),
        "notlar": notlar,
        "firma": firma_servis.firma_bilgisi_getir(),
        "hazirlayan": kullanici.get_full_name() or kullanici.get_username(),
        "hazirlayan_eposta": kullanici.email,
        "hazirlayan_telefon": kullanici_telefon(kullanici),
        "yurt_ici": yurt_ici,
    }


# Satış Proforması PDF'i etiketleri — Teklif'in fiyat listesi/katalog PDF'inden farklı,
# tablo + toplam ağırlıklı bir "proforma fatura" tasarımı (bkz. satis_proforma_pdf.html).
_PDF_ETIKET_PROFORMA = {
    "tr": {
        "baslik": "PROFORMA FATURA", "alici": "Alıcı", "satici": "Satıcı",
        "unvan": "Unvan", "ilgili_kisi": "İlgili Kişi", "ulke": "Ülke", "adres": "Adres",
        "telefon": "Telefon", "eposta": "E-posta", "vergi_dairesi": "Vergi Dairesi",
        "vergi_no": "Vergi No", "proforma_no": "Proforma No", "tarih": "Tarih",
        "gecerlilik": "Geçerlilik Tarihi", "para_birimi": "Para Birimi",
        "yukleme_sekli": "Teslim / Yükleme Şekli", "odeme_kosulu": "Ödeme Koşulu",
        "yukleme_tipi": "Yükleme Tipi", "teslim_suresi": "Teslim Süresi", "navlun": "Navlun",
        "urun": "Ürün", "varyant": "Varyant", "miktar": "Miktar", "fiyat": "Fiyat", "tutar": "Tutar", "kdv": "KDV",
        "agirlik": "Ağırlık (kg)", "cbm": "CBM (m³)", "toplam": "TOPLAM",
        "navlun_dahil_toplam": "TOPLAM (Navlun Dahil)",
        "ara_toplam": "Ara Toplam", "kdv_toplam": "KDV Toplam",
        "genel_toplam": "GENEL TOPLAM", "banka_bilgileri": "Banka Bilgileri",
        "banka": "Banka", "sube": "Banka Şubesi",
        "hesap_sahibi": "Hesap Sahibi", "swift_kod": "Swift Kodu",
        "hazirlayan": "Hazırlayan", "notlar": "Notlar",
        "not_gecerlilik_tarihli": "Bu proforma {tarih} tarihine kadar geçerlidir.",
        "not_ihracat_kdv": "KDV Kanunu 11/1-a uyarınca ihracat istisnası",
        "sayfa": "Sayfa", "altbilgi": "SEMTA Alüminyum Merdiven İmalatı · Proforma Fatura",
    },
    "en": {
        "baslik": "PROFORMA INVOICE", "alici": "To", "satici": "From",
        "unvan": "Company", "ilgili_kisi": "Contact Person", "ulke": "Country",
        "adres": "Address", "telefon": "Phone", "eposta": "E-mail",
        "vergi_dairesi": "Tax Office", "vergi_no": "Tax No", "proforma_no": "Proforma No",
        "tarih": "Date", "gecerlilik": "Valid Until", "para_birimi": "Currency",
        "yukleme_sekli": "Delivery Term", "odeme_kosulu": "Payment Term",
        "yukleme_tipi": "Transport Mode", "teslim_suresi": "Lead Time", "navlun": "Freight",
        "urun": "Item", "varyant": "Variant", "miktar": "Qty", "fiyat": "Price", "tutar": "Amount", "kdv": "VAT",
        "agirlik": "Weight (kg)", "cbm": "CBM (m³)", "toplam": "TOTAL",
        "navlun_dahil_toplam": "TOTAL (incl. Freight)",
        "ara_toplam": "Subtotal", "kdv_toplam": "VAT Total",
        "genel_toplam": "GRAND TOTAL", "banka_bilgileri": "Bank Details",
        "banka": "Bank", "sube": "Bank Branch",
        "hesap_sahibi": "Account Holder", "swift_kod": "SWIFT Code",
        "hazirlayan": "Prepared by", "notlar": "Notes",
        "not_gecerlilik_tarihli": "This proforma invoice is valid until {tarih}.",
        "not_ihracat_kdv": "VAT exempt – export (Turkish VAT Law Art. 11/1-a)",
        "sayfa": "Page", "altbilgi": "SEMTA Aluminium Ladder Manufacturing · Proforma Invoice",
    },
}


def satis_proforma_pdf_baglam(ts, kalemler, dil, kullanici):
    """Satış Proforması PDF şablonuna (satis_proforma_pdf.html) eklenecek bağlam — hem
    teklif_siparis_pdf view'ından hem testlerden çağrılır (satis_teklif_pdf_baglam ile aynı
    desen).

    Yurt içi/dışı: KDV yalnız yurt içi alıcıya anlamlı (ihracat KDV'den istisnadır) —
    ts.kdv_toplam/ts.genel_toplam MODEL property'leri kalemin kendi kdv FK'sına göre
    (stoğun kendi KDV oranı, alıcının ülkesinden BAĞIMSIZ) hesaplanır; ihracat proformasında
    bu yüzden buradaki kdv_toplam/genel_toplam context değişkenleri ayrıca hesaplanır ve
    yurt dışı alıcıda KDV'yi SIFIRLAR (şablon da ts.kdv_toplam değil BUNLARI kullanır)."""
    from decimal import Decimal

    E = _PDF_ETIKET_PROFORMA[dil]
    yurt_ici = not ts.taraf.ulke_id or ts.taraf.ulke.kod == "TR"
    toplam_miktar = Decimal("0")
    toplam_agirlik = Decimal("0")
    toplam_cbm = Decimal("0")
    for k in kalemler:
        k.urun_ad = k.stok.ad_dil(dil)
        k.varyant_metni = varyant_servis.standart_disi_metin(k.varyant_id, dil)      # yalnız standart dışı seçimler (E-4)
        k.agirlik_toplam = k.miktar * k.stok.agirlik if k.stok.agirlik is not None else None
        k.cbm_toplam = k.miktar * k.stok.cbm if k.stok.cbm is not None else None
        toplam_miktar += k.miktar
        if k.agirlik_toplam is not None:
            toplam_agirlik += k.agirlik_toplam
        if k.cbm_toplam is not None:
            toplam_cbm += k.cbm_toplam
    kdv_goster = yurt_ici or ts.ihracat_kdv0                       # İhracat (KDV %0) belgesinde KDV sütunu/satırı 0,00 olarak GÖRÜNÜR (+ istisna notu)
    kdv_toplam = Decimal("0") if ts.ihracat_kdv0 else (ts.kdv_toplam if yurt_ici else Decimal("0"))
    genel_toplam = ts.ara_toplam + kdv_toplam
    # Navlun kalem fiyatlarına DAĞITILMAZ (bkz. Satış Teklifi'ndeki navlun_payi/nakliye_dahil_
    # fiyat — proformada BİLİNÇLİ olarak kullanılmaz); yalnız kalemler tablosunun TOPLAM
    # satırının hemen altında düz bir ek satır olarak gösterilir.
    toplam_navlun_dahil = (
        ts.ara_toplam + ts.navlun_tutari if ts.navlun_tutari is not None else None)
    firma = firma_servis.firma_bilgisi_getir()
    bankalar = ([_banka_hesap_pdf_goster(ts.banka_hesabi, firma)] if ts.banka_hesabi_id else [])
    notlar = []
    if ts.gecerlilik_teslim_tarihi:
        notlar.append(E["not_gecerlilik_tarihli"].format(
            tarih=ts.gecerlilik_teslim_tarihi.strftime("%d.%m.%Y")))
    if ts.ihracat_kdv0:
        notlar.append(E["not_ihracat_kdv"])
    return {
        "dil": dil, "E": E,
        "yukleme_sekli_ad": ts.yukleme_sekli.ad_dil(dil) if ts.yukleme_sekli_id else "",
        "odeme_kosulu_ad": ts.odeme_kosulu.ad_dil(dil) if ts.odeme_kosulu_id else "",
        "yukleme_tipi_ad": ts.yukleme_tipi.ad_dil(dil) if ts.yukleme_tipi_id else "",
        "teslim_suresi_ad": ts.teslim_suresi.ad_dil(dil) if ts.teslim_suresi_id else "",
        "ulke_ad": ts.taraf.ulke.ad_dil(dil) if ts.taraf.ulke_id else "",
        "sehir_ad": ts.taraf.sehir.ad_dil(dil) if ts.taraf.sehir_id else "",
        "yurt_ici": yurt_ici,
        "kdv_goster": kdv_goster,
        "kdv_toplam": kdv_toplam,
        "genel_toplam": genel_toplam,
        "toplam_miktar": toplam_miktar,
        "toplam_agirlik": toplam_agirlik if toplam_agirlik else None,
        "toplam_cbm": toplam_cbm if toplam_cbm else None,
        "toplam_navlun_dahil": toplam_navlun_dahil,
        "notlar": notlar,
        "firma": firma,
        "bankalar": bankalar,
        "hazirlayan": kullanici.get_full_name() or kullanici.get_username(),
        "hazirlayan_eposta": kullanici.email,
        "hazirlayan_telefon": kullanici_telefon(kullanici),
    }


# Satış Siparişi PDF'i etiketleri — Satış Proforması ile aynı desen; başlık "SİPARİŞ ONAYI",
# geçerlilik yerine teslim tarihi, genel toplam yerine (tevkifat düşülmüş) ödenecek gösterir.
_PDF_ETIKET_SIPARIS = {
    "tr": {
        "baslik": "SİPARİŞ ONAYI", "alici": "Alıcı", "satici": "Satıcı",
        "unvan": "Unvan", "ilgili_kisi": "İlgili Kişi", "ulke": "Ülke", "adres": "Adres",
        "telefon": "Telefon", "eposta": "E-posta", "vergi_dairesi": "Vergi Dairesi",
        "vergi_no": "Vergi No", "siparis_no": "Sipariş No", "tarih": "Tarih",
        "teslim_tarihi": "Teslim Tarihi", "para_birimi": "Para Birimi",
        "yukleme_sekli": "Teslim / Yükleme Şekli", "odeme_kosulu": "Ödeme Koşulu",
        "yukleme_tipi": "Yükleme Tipi", "teslim_suresi": "Teslim Süresi", "navlun": "Navlun",
        "urun": "Ürün", "varyant": "Varyant", "miktar": "Miktar", "fiyat": "Fiyat", "tutar": "Tutar", "kdv": "KDV",
        "agirlik": "Ağırlık (kg)", "cbm": "CBM (m³)", "toplam": "TOPLAM",
        "navlun_dahil_toplam": "TOPLAM (Navlun Dahil)",
        "ara_toplam": "Ara Toplam", "kdv_toplam": "KDV Toplam", "tevkifat_toplam": "Tevkifat (−)",
        "odenecek": "ÖDENECEK", "banka_bilgileri": "Banka Bilgileri",
        "banka": "Banka", "sube": "Banka Şubesi",
        "hesap_sahibi": "Hesap Sahibi", "swift_kod": "Swift Kodu",
        "hazirlayan": "Hazırlayan", "notlar": "Notlar",
        "not_teslim_tarihli": "Tahmini teslim tarihi: {tarih}.",
        "not_ihracat_kdv": "KDV Kanunu 11/1-a uyarınca ihracat istisnası",
        "sayfa": "Sayfa", "altbilgi": "SEMTA Alüminyum Merdiven İmalatı · Sipariş Onayı",
    },
    "en": {
        "baslik": "ORDER CONFIRMATION", "alici": "To", "satici": "From",
        "unvan": "Company", "ilgili_kisi": "Contact Person", "ulke": "Country",
        "adres": "Address", "telefon": "Phone", "eposta": "E-mail",
        "vergi_dairesi": "Tax Office", "vergi_no": "Tax No", "siparis_no": "Order No",
        "tarih": "Date", "teslim_tarihi": "Delivery Date", "para_birimi": "Currency",
        "yukleme_sekli": "Delivery Term", "odeme_kosulu": "Payment Term",
        "yukleme_tipi": "Transport Mode", "teslim_suresi": "Lead Time", "navlun": "Freight",
        "urun": "Item", "varyant": "Variant", "miktar": "Qty", "fiyat": "Price", "tutar": "Amount", "kdv": "VAT",
        "agirlik": "Weight (kg)", "cbm": "CBM (m³)", "toplam": "TOTAL",
        "navlun_dahil_toplam": "TOTAL (incl. Freight)",
        "ara_toplam": "Subtotal", "kdv_toplam": "VAT Total", "tevkifat_toplam": "Withholding (−)",
        "odenecek": "TOTAL DUE", "banka_bilgileri": "Bank Details",
        "banka": "Bank", "sube": "Bank Branch",
        "hesap_sahibi": "Account Holder", "swift_kod": "SWIFT Code",
        "hazirlayan": "Prepared by", "notlar": "Notes",
        "not_teslim_tarihli": "Estimated delivery date: {tarih}.",
        "not_ihracat_kdv": "VAT exempt – export (Turkish VAT Law Art. 11/1-a)",
        "sayfa": "Page", "altbilgi": "SEMTA Aluminium Ladder Manufacturing · Order Confirmation",
    },
}


def satis_siparis_pdf_baglam(ts, kalemler, dil, kullanici):
    """Satış Siparişi PDF şablonuna (satis_siparis_pdf.html) eklenecek bağlam — Satış
    Proforması ile aynı desen (satis_proforma_pdf_baglam), iki farkla: (1) sipariş GERÇEK bir
    ticari taahhüt olduğu için nihai tutar tevkifatı da düşen 'Ödenecek'tir (Proforma'daki
    'Genel Toplam' KDV dahil ama tevkifatsızdır); (2) banka hesabı Sipariş'in KENDİSİNDE
    seçilmez (yalnız Proforma ekranında bir alan var) — kaynak proformadan varsa devralınır."""
    from decimal import Decimal

    E = _PDF_ETIKET_SIPARIS[dil]
    yurt_ici = not ts.taraf.ulke_id or ts.taraf.ulke.kod == "TR"
    toplam_miktar = Decimal("0")
    toplam_agirlik = Decimal("0")
    toplam_cbm = Decimal("0")
    for k in kalemler:
        k.urun_ad = k.stok.ad_dil(dil)
        k.varyant_metni = varyant_servis.standart_disi_metin(k.varyant_id, dil)      # yalnız standart dışı seçimler (E-4)
        k.agirlik_toplam = k.miktar * k.stok.agirlik if k.stok.agirlik is not None else None
        k.cbm_toplam = k.miktar * k.stok.cbm if k.stok.cbm is not None else None
        toplam_miktar += k.miktar
        if k.agirlik_toplam is not None:
            toplam_agirlik += k.agirlik_toplam
        if k.cbm_toplam is not None:
            toplam_cbm += k.cbm_toplam
    kdv_goster = yurt_ici or ts.ihracat_kdv0                       # İhracat (KDV %0) belgesinde KDV sütunu/satırı 0,00 olarak GÖRÜNÜR (+ istisna notu)
    kdv_toplam = Decimal("0") if ts.ihracat_kdv0 else (ts.kdv_toplam if yurt_ici else Decimal("0"))
    tevkifat_toplam = Decimal("0") if ts.ihracat_kdv0 else ts.tevkifat_toplam
    odenecek = ts.ara_toplam + kdv_toplam - tevkifat_toplam
    toplam_navlun_dahil = (
        ts.ara_toplam + ts.navlun_tutari if ts.navlun_tutari is not None else None)
    firma = firma_servis.firma_bilgisi_getir()
    banka_hesabi = ts.banka_hesabi or (ts.kaynak_proforma.banka_hesabi if ts.kaynak_proforma_id
                                       else None)
    bankalar = [_banka_hesap_pdf_goster(banka_hesabi, firma)] if banka_hesabi else []
    notlar = []
    if ts.gecerlilik_teslim_tarihi:
        notlar.append(E["not_teslim_tarihli"].format(
            tarih=ts.gecerlilik_teslim_tarihi.strftime("%d.%m.%Y")))
    if ts.ihracat_kdv0:
        notlar.append(E["not_ihracat_kdv"])
    return {
        "dil": dil, "E": E,
        "yukleme_sekli_ad": ts.yukleme_sekli.ad_dil(dil) if ts.yukleme_sekli_id else "",
        "odeme_kosulu_ad": ts.odeme_kosulu.ad_dil(dil) if ts.odeme_kosulu_id else "",
        "yukleme_tipi_ad": ts.yukleme_tipi.ad_dil(dil) if ts.yukleme_tipi_id else "",
        "teslim_suresi_ad": ts.teslim_suresi.ad_dil(dil) if ts.teslim_suresi_id else "",
        "ulke_ad": ts.taraf.ulke.ad_dil(dil) if ts.taraf.ulke_id else "",
        "sehir_ad": ts.taraf.sehir.ad_dil(dil) if ts.taraf.sehir_id else "",
        "yurt_ici": yurt_ici,
        "kdv_goster": kdv_goster,
        "kdv_toplam": kdv_toplam,
        "tevkifat_toplam": tevkifat_toplam,
        "odenecek": odenecek,
        "toplam_miktar": toplam_miktar,
        "toplam_agirlik": toplam_agirlik if toplam_agirlik else None,
        "toplam_cbm": toplam_cbm if toplam_cbm else None,
        "toplam_navlun_dahil": toplam_navlun_dahil,
        "notlar": notlar,
        "firma": firma,
        "bankalar": bankalar,
        "hazirlayan": kullanici.get_full_name() or kullanici.get_username(),
        "hazirlayan_eposta": kullanici.email,
        "hazirlayan_telefon": kullanici_telefon(kullanici),
    }


_DOSYA_GECERSIZ = str.maketrans("", "", '\\/:*?"<>|')


def _pdf_dosya_adi(*parcalar) -> str:
    """PDF indirme dosya adı: parçaları '-' ile birleştirir, dosya sisteminde geçersiz
    karakterleri temizler (ör. cari unvanı '/' veya ':' içerebilir)."""
    temiz = [str(p).translate(_DOSYA_GECERSIZ).strip() for p in parcalar if p]
    return "-".join(temiz) + ".pdf"


def _pdf_content_disposition(dosya_adi: str, ek="inline") -> str:
    """Content-Disposition değeri: ASCII yedek + RFC 6266 UTF-8 (Türkçe karakterli
    dosya adı — ör. cari unvanındaki İ/Ş/Ğ — ham haliyle latin-1 header'a sığmaz)."""
    from urllib.parse import quote
    ascii_ad = dosya_adi.encode("ascii", "ignore").decode("ascii").strip(" -") or "belge.pdf"
    return f'{ek}; filename="{ascii_ad}"; filename*=UTF-8\'\'{quote(dosya_adi)}'


@ekran_gerekli_herhangi("satinalma_teklifleri", "satinalma_siparisleri",
                        "satinalma_irsaliyeleri", "satis_irsaliyeleri", "satis_teklifleri",
                        "satis_proformalari", "satis_siparisleri")
def teklif_siparis_pdf(request, pk):
    """Belgenin PDF'i (WeasyPrint, A4) — çek bordrosu PDF'iyle aynı desen."""
    import base64

    from django.contrib.staticfiles import finders
    from weasyprint import HTML

    ts = get_object_or_404(
        TeklifSiparis.objects.select_related(
            "cari", "cari__ulke", "cari__sehir",
            "aday_musteri", "aday_musteri__ulke", "aday_musteri__sehir",
            "banka_hesabi", "banka_hesabi__banka"), pk=pk)
    kalemler = list(ts.kalemler.filter(silindi=False).select_related("stok", "kdv", "tevkifat"))
    for k in kalemler:
        k.gorsel_b64 = None
        if k.stok.satis_urunu and k.stok.gorsel:
            k.gorsel_b64 = _pdf_gorsel_b64(k.stok.gorsel)
    teknik_kalemler = [k for k in kalemler if k.stok.satis_urunu]
    sat_teklif = (ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF
                 and ts.yon == TeklifSiparis.Yon.SATIS)
    sat_proforma = ts.belge_tur == TeklifSiparis.BelgeTur.PROFORMA
    sat_siparis = (ts.belge_tur == TeklifSiparis.BelgeTur.SIPARIS
                  and ts.yon == TeklifSiparis.Yon.SATIS)
    ctx = {"ts": ts, "kalemler": kalemler, "teknik_kalemler": teknik_kalemler,
           "sat_teklif": sat_teklif}
    logo_yol = finders.find("core/img/semta-logo.png")
    if logo_yol:
        with open(logo_yol, "rb") as f:
            ctx["logo_b64"] = base64.b64encode(f.read()).decode("ascii")
    sablon = "core/teklif_siparis_pdf.html"
    dil = "en" if request.GET.get("dil") == "en" else "tr"
    dosya_adi = belge_dosya_adi(ts.belge_no or ts.pk, ts.taraf.unvan, "pdf", dil)
    ctx["belge_basligi"] = _belge_basligi(ts, dil)
    if sat_teklif:
        ctx.update(satis_teklif_pdf_baglam(ts, kalemler, dil, request.user))
        sablon = "core/satis_teklif_pdf.html"
    elif sat_proforma:
        ctx.update(satis_proforma_pdf_baglam(ts, kalemler, dil, request.user))
        sablon = "core/satis_proforma_pdf.html"
    elif sat_siparis:
        ctx.update(satis_siparis_pdf_baglam(ts, kalemler, dil, request.user))
        sablon = "core/satis_siparis_pdf.html"
    html = render_to_string(sablon, ctx)
    pdf = HTML(string=html).write_pdf()
    resp = HttpResponse(pdf, content_type="application/pdf")
    # Varsayılan: İNDİR (attachment; dosya adı belge no + cari). ?goruntule=1 → tarayıcıda göster (inline; detaydaki "Görüntüle" bağlantısı).
    resp["Content-Disposition"] = content_disposition(dosya_adi, "inline" if request.GET.get("goruntule") == "1" else "attachment")
    return resp


_BELGE_TUR_ETIKET = {
    "tr": {"TEKLIF": "Teklif", "PROFORMA": "Proforma", "SIPARIS": "Sipariş", "IRSALIYE": "İrsaliye"},
    "en": {"TEKLIF": "Quotation", "PROFORMA": "Proforma Invoice", "SIPARIS": "Order", "IRSALIYE": "Delivery Note"},
}


def _belge_basligi(ts, dil="tr") -> str:
    """PDF meta başlığı (<title> → PDF Title; sekme başlığı + 'Farklı kaydet' adı): '<BELGE NO> – <CARİ ADI> – <Tür>'."""
    tur = _BELGE_TUR_ETIKET.get(dil, _BELGE_TUR_ETIKET["tr"]).get(ts.belge_tur, "")
    return " – ".join(str(p) for p in (ts.belge_no or ts.pk, ts.taraf.unvan, tur) if p)


@ekran_gerekli_herhangi("satinalma_teklifleri", "satinalma_siparisleri",
                        "satinalma_irsaliyeleri", "satis_irsaliyeleri", "satis_teklifleri",
                        "satis_proformalari", "satis_siparisleri")
def teklif_siparis_xlsx(request, pk):
    """Belgenin sade, resimsiz Excel dökümü (?dil=tr|en; 6 sütun, toplam yok) — PDF ile aynı yetki ve aynı veri kaynağı (PDF bağlamı + kalem property'leri)."""
    from core.services.teklif_siparis_xlsx import teklif_siparis_xlsx as xlsx_uret

    ts = get_object_or_404(
        TeklifSiparis.objects.select_related(
            "cari", "cari__ulke", "cari__sehir",
            "aday_musteri", "aday_musteri__ulke", "aday_musteri__sehir",
            "banka_hesabi", "banka_hesabi__banka"), pk=pk)
    kalemler = list(ts.kalemler.filter(silindi=False).select_related("stok", "stok__fatura_birimi", "kdv", "tevkifat"))
    dil = "en" if request.GET.get("dil") == "en" else "tr"
    sat_teklif = ts.belge_tur == TeklifSiparis.BelgeTur.TEKLIF and ts.yon == TeklifSiparis.Yon.SATIS
    sat_proforma = ts.belge_tur == TeklifSiparis.BelgeTur.PROFORMA
    sat_siparis = ts.belge_tur == TeklifSiparis.BelgeTur.SIPARIS and ts.yon == TeklifSiparis.Yon.SATIS
    if sat_teklif:
        ctx = satis_teklif_pdf_baglam(ts, kalemler, dil, request.user)
    elif sat_proforma:
        ctx = satis_proforma_pdf_baglam(ts, kalemler, dil, request.user)
    elif sat_siparis:
        ctx = satis_siparis_pdf_baglam(ts, kalemler, dil, request.user)
    else:
        ctx = {}
        for k in kalemler:
            k.urun_ad = k.stok.ad_dil(dil)
            k.varyant_metni = varyant_servis.standart_disi_metin(k.varyant_id, dil)
    veri = xlsx_uret(ts, kalemler, ctx, dil, firma_unvan=firma_servis.firma_bilgisi_getir().unvan,
                     navlunlu=bool(sat_teklif and ctx.get("navlun_var")))
    resp = _xlsx_yanit(veri, "", dosya_adi=belge_dosya_adi(ts.belge_no or ts.pk, ts.taraf.unvan, "xlsx", dil))   # PDF ile aynı ad kuralı
    resp["Cache-Control"] = "no-store"
    return resp


# Satış Teklifi PDF'i etiketleri — kullanıcı çıktıyı TR ya da EN seçer (?dil=).
_PDF_ETIKET = {
    "tr": {
        "baslik": "Teklif Detayı", "alt_baslik": "Fiyat Teklifi / QUOTATION",
        "alici": "Alıcı", "satici": "Satıcı", "unvan": "Unvan", "ilgili_kisi": "İlgili Kişi",
        "ulke": "Ülke", "adres": "Adres", "telefon": "Telefon", "web": "Web Sitesi",
        "eposta": "E-posta", "hazirlayan": "Hazırlayan",
        "teklif_no": "Teklif No", "tarih": "Tarih",
        "para_birimi": "Para Birimi", "yukleme_sekli": "Teslim / Yükleme Şekli",
        "odeme_kosulu": "Ödeme Koşulu", "yukleme_tipi": "Yükleme Tipi",
        "teslim_suresi": "Teslim Süresi", "navlun": "Navlun",
        "gorsel": "Görsel", "urun": "Ürün", "varyant": "Varyant", "ozellik": "Teknik Özellikler",
        "fiyat": "Fiyat", "navlun_haric": "(navlun hariç)",
        "navlun_on": "Fiyatlara", "navlun_son": " navlunu dahildir.",
        "agirlik": "Ağırlık (kg)", "cbm": "CBM (m³)",
        "yukleme_adedi": "Yükleme Adedi (adet)", "tir": "TIR", "paket_ici": "Paket İçi Adet",
        "basamak": "Basamak", "yukseklik": "Platform Yüksekliği", "acik_derinlik": "Açık derinlik",
        "taban": "Taban genişliği", "kapali": "Kapalı boy", "azami_yuk": "Azami yük",
        "materyal": "Materyal", "hs_kodu": "H/S Kodu",
        "adet": "adet", "notlar": "Notlar",
        "not_birim_fiyat": ("Fiyatlar birim (1 adet) fiyatıdır; miktar ve toplam tutar "
                            "proforma faturada belirtilir."),
        "not_kdv": "Fiyatlara KDV dahil değildir.",
        "not_ihracat_kdv": "KDV Kanunu 11/1-a uyarınca ihracat istisnası",
        "not_navlun": ("Navlun, seçilen yükleme tipine sığan adede bölünerek ürün başına "
                       "dağıtılmıştır."),
        "not_agirlik_tolerans": "Ürün ve ambalaj ağırlıklarında ±%5 tolerans olabilir.",
        "not_yukleme_tahmini": ("20'DC/40'HQ/TIR yükleme adetleri tahminidir; ambalaj ve "
                                "istifleme düzenine göre değişebilir."),
        "not_cbm": "CBM, ambalajlı ürün başına hacmi ifade eder.",
        "not_gecerlilik_varsayilan": "Teklif, geçerlilik tarihine kadar bağlayıcıdır.",
        "not_gecerlilik_tarihli": "Fiyatlar {tarih} tarihine kadar geçerlidir.",
        "sayfa": "Sayfa", "altbilgi": "SEMTA Alüminyum Merdiven İmalatı · Satış Teklifi",
    },
    "en": {
        "baslik": "Quotation Details", "alt_baslik": "Sales Quotation",
        "alici": "To", "satici": "From", "unvan": "Company", "ilgili_kisi": "Contact Person",
        "ulke": "Country", "adres": "Address", "telefon": "Phone", "web": "Website",
        "eposta": "E-mail", "hazirlayan": "Prepared by",
        "teklif_no": "Quotation No", "tarih": "Date",
        "para_birimi": "Currency", "yukleme_sekli": "Delivery Term",
        "odeme_kosulu": "Payment Term", "yukleme_tipi": "Transport Mode",
        "teslim_suresi": "Lead Time", "navlun": "Freight",
        "gorsel": "Picture", "urun": "Item", "varyant": "Variant", "ozellik": "Specifications",
        "fiyat": "Unit Price", "navlun_haric": "(excl. freight)",
        "navlun_on": "Prices include freight for", "navlun_son": ".",
        "agirlik": "Weight (kg)", "cbm": "CBM (m³)",
        "yukleme_adedi": "Loading Qty (pcs)", "tir": "Truck", "paket_ici": "Pcs/Pkg",
        "basamak": "Steps", "yukseklik": "Platform Height", "acik_derinlik": "Open depth",
        "taban": "Base width", "kapali": "Folded length", "azami_yuk": "Max load",
        "materyal": "Material", "hs_kodu": "HS Code",
        "adet": "pcs", "notlar": "Notes",
        "not_birim_fiyat": ("Prices are per unit (1 pc); quantities and total amount are "
                            "stated on the proforma invoice."),
        "not_kdv": "Prices exclude VAT.",
        "not_ihracat_kdv": "VAT exempt – export (Turkish VAT Law Art. 11/1-a)",
        "not_navlun": ("Freight is allocated per unit by dividing it by the quantity that "
                       "fits the selected loading type."),
        "not_agirlik_tolerans": "Product and package weights may vary by ±5%.",
        "not_yukleme_tahmini": ("20'DC/40'HQ/Truck loading quantities are estimated and may "
                                "vary depending on packaging and stacking."),
        "not_cbm": "CBM refers to the volume per packaged unit.",
        "not_gecerlilik_varsayilan": "This quotation is binding until the validity date.",
        "not_gecerlilik_tarihli": "Prices are valid until {tarih}.",
        "sayfa": "Page", "altbilgi": "SEMTA Aluminium Ladder Manufacturing · Quotation",
    },
}


# === FİNANS — Kredi Kartı ===
@ekran_gerekli("kredi_karti")
def kredi_kartlari(request):
    return render(request, "core/kredi_karti_listesi.html",
                  {"kartlar": finans_servis.aktif_kredi_kartlari()})


@ekran_gerekli("kredi_karti")
def kredi_karti_detay(request, pk):
    """Kredi kartı detayı (Dilim 1): lacivert başlık + kart özeti + hareket buton İSKELETİ
    (yer tutucu, motor Dilim 2'de) + kart ekstresi (bağlı muhasebe hesabının devirli ekstresi).
    Kredi kartı bir YÜKÜMLÜLÜK: bakiye alacak yönlü → güncel borç = negatif kapanış bakiyesi.
    Tarih + açıklama filtreli; varsayılan dönem SON 1 AY."""
    kart = get_object_or_404(KrediKarti, pk=pk, silindi=False)

    bugun = tr_bugun()
    form = MizanFiltreForm(request.GET) if request.GET else None
    if form and form.is_valid():
        b, s = form.cleaned_data["baslangic"], form.cleaned_data["bitis"]
    else:
        b, s = _son_bir_ay(bugun), bugun
        form = MizanFiltreForm(initial={"baslangic": b, "bitis": s})

    ekstre = (ekstre_devirli_servis(kart.muhasebe.hesap_kodu, b, s)
              if kart.muhasebe_id else None)

    aciklama = (request.GET.get("aciklama") or "").strip()
    if ekstre and aciklama:
        ara = buyuk_harf_tr(aciklama)
        satirlar = [r for r in ekstre.satirlar
                    if ara in buyuk_harf_tr(r.fis_aciklama or "")
                    or ara in buyuk_harf_tr(r.satir_aciklama or "")]
    else:
        satirlar = ekstre.satirlar if ekstre else []
    satirlar = list(reversed(satirlar))   # yeni tarihten eskiye (yürüyen bakiye değişmez)

    # Güncel borç = kapanış ALACAK bakiyesi (yükümlülük); TRY kartta TL kapanıştan, DÖVİZ
    # kartta döviz kapanıştan (kur farkı TL bakiyeyi saptırır; limit de kart PB'sinde).
    borc = Decimal("0")
    if ekstre:
        if kart.para_birimi == "TRY":
            net = ekstre.kapanis_bakiye
        else:
            d = ekstre.dvz_toplamlar.get(kart.para_birimi, {}).get("bakiye", Decimal("0"))
            net = (ekstre.acilis_dvz or {}).get(kart.para_birimi, Decimal("0")) + d
        if net < 0:
            borc = -net
    kullanilabilir = (kart.limit or Decimal("0")) - borc

    kk_fis_pks = set(YevmiyeFisi.objects.filter(
        kredi_karti=kart, kaynak=YevmiyeFisi.Kaynak.KREDI_KARTI, silindi=False
    ).values_list("pk", flat=True))
    taksitler = kredi_karti_hareket_servis.kart_taksit_takvimi(kart)
    return render(request, "core/kredi_karti_detay.html",
                  {"kart": kart, "form": form, "ekstre": ekstre, "satirlar": satirlar,
                   "aciklama": aciklama, "borc": borc, "kullanilabilir": kullanilabilir,
                   "kk_fis_pks": kk_fis_pks, "taksitler": taksitler})


KartGiderSatirFormSet = formset_factory(BankaHesapSatirForm, extra=0, min_num=1, validate_min=False)


def _kart_gider_satirlari(formset):
    """Karşı gider hesabı satırları (hesap + tutar + proje + açıklama) — boş satırlar atlanır."""
    return [{"hesap_kodu": f.cleaned_data["hesap"].hesap_kodu,
             "tutar": f.cleaned_data.get("tutar"),
             "aciklama": f.cleaned_data.get("aciklama", ""),
             "yatirim_projesi_id": (f.cleaned_data["yatirim_projesi"].pk
                                    if f.cleaned_data.get("yatirim_projesi") else None)}
            for f in formset if f.cleaned_data.get("hesap")]


def _kredi_karti_hareket_form(request, kart, tip):
    tan = kredi_karti_hareket_servis.HAREKET[tip]
    gider_satirli = "gider" in tan["karsi"]                      # Harcama/İade: karşı taraf Cari VEYA gider hesap satırları (bölünebilir)
    if request.method == "POST":
        form = KrediKartiHareketForm(request.POST, tip=tip, kart=kart)
        formset = KartGiderSatirFormSet(request.POST) if gider_satirli and "form-TOTAL_FORMS" in request.POST else None   # satır verisi yoksa (yalnız cari) boş sayılır
        if form.is_valid() and (formset is None or formset.is_valid()):
            satirlar = _kart_gider_satirlari(formset) if formset is not None else []
            karsi = form.cleaned_data.get("karsi")
            try:
                if gider_satirli and karsi is not None and satirlar:
                    raise kredi_karti_hareket_servis.KrediKartiHareketHatasi(
                        "Karşı taraf olarak Cari veya gider hesabı satırlarından yalnız birini girin.")
                if gider_satirli and karsi is None and not satirlar:
                    raise kredi_karti_hareket_servis.KrediKartiHareketHatasi(
                        "Karşı taraf seçin: Cari ya da en az bir gider hesabı satırı.")
                gider_kw = {"gider_satirlari": satirlar} if satirlar else {}
                if tip == "harcama":
                    fis = kredi_karti_hareket_servis.harcama_olustur(
                        kart=kart, karsi=karsi,
                        tutar=form.cleaned_data["tutar"], tarih=form.cleaned_data["tarih"],
                        taksit_adedi=form.cleaned_data.get("taksit_adedi") or 1,
                        ilk_vade=form.cleaned_data.get("ilk_vade"),
                        aciklama=form.cleaned_data["aciklama"], kullanici=request.user,
                        kur_override=form.cleaned_data.get("kur"), sayilan_pb=form.cleaned_data.get("sayilan_pb"),
                        sayilan_doviz=form.cleaned_data.get("sayilan_doviz"), ilk_donem=form.cleaned_data.get("ilk_donem") or 0,
                        **gider_kw)
                else:
                    fis = kredi_karti_hareket_servis.hareket_olustur(
                        kart=kart, tip=tip, karsi=karsi,
                        tutar=form.cleaned_data["tutar"], tarih=form.cleaned_data["tarih"],
                        aciklama=form.cleaned_data["aciklama"], kullanici=request.user,
                        kur_override=form.cleaned_data.get("kur"), **gider_kw)
                messages.success(request, tan["ad"] + f" kaydedildi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:kredi_karti_detay", pk=kart.pk)
            except kredi_karti_hareket_servis.KrediKartiHareketHatasi as e:
                form.add_error(None, str(e))
    else:
        ilk = {k: request.GET[k] for k in ("tarih", "aciklama") if request.GET.get(k)}      # dönem ekstresi kısayolları (faiz/masraf)
        form = KrediKartiHareketForm(tip=tip, kart=kart, initial=ilk)
        formset = (KartGiderSatirFormSet(initial=[{"hesap": request.GET["gider"]}] if request.GET.get("gider") else None)
                   if gider_satirli else None)
    if gider_satirli and formset is None:
        formset = KartGiderSatirFormSet()                          # hata ile dönen/satırsız gönderilen formda satır bölümü yine görünür
    return render(request, "core/kredi_karti_hareket_form.html",
                  {"kart": kart, "form": form, "formset": formset, "tip": tip, "tan": tan})


@ekran_gerekli("kredi_karti")
def kredi_karti_hareket_ekle(request, pk, tip):
    kart = get_object_or_404(KrediKarti, pk=pk, silindi=False)
    if tip not in kredi_karti_hareket_servis.HAREKET:
        messages.error(request, "Geçersiz hareket tipi.")
        return redirect("core:kredi_karti_detay", pk=kart.pk)
    return _kredi_karti_hareket_form(request, kart, tip)


@ekran_gerekli("kredi_karti")
def kredi_karti_hareket_duzenle(request, pk, fis_pk):
    """Kredi kartı hareketini düzenle: açıklama, gider hesabı, yatırım projesi (fiş otomatik güncellenir)."""
    kart = get_object_or_404(KrediKarti, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    try:
        bilgi = kredi_karti_hareket_servis.duzenleme_bilgisi(fis, kart)
    except kredi_karti_hareket_servis.KrediKartiHareketHatasi as e:
        messages.error(request, str(e))
        return redirect("core:kredi_karti_detay", pk=kart.pk)
    duzenlenebilir = bilgi["gider_duzenlenebilir"]
    taksit_duzenlenebilir = kart.para_birimi == "TRY" and bool(bilgi["kart_satiri"].alacak)      # harcama: taksit planı düzenlenebilir
    if request.method == "POST":
        form = KrediKartiHareketDuzenleForm(request.POST, gider_duzenlenebilir=duzenlenebilir,
                                            doviz_alanlari=bilgi["doviz_duzenlenebilir"], taksit_alanlari=taksit_duzenlenebilir)
        formset = KartGiderSatirFormSet(request.POST) if duzenlenebilir and "form-TOTAL_FORMS" in request.POST else None   # satır verisi yoksa hesaplar aynen kalır
        if form.is_valid() and (formset is None or formset.is_valid()):
            try:
                kredi_karti_hareket_servis.hareket_guncelle(
                    fis=fis, kart=kart, aciklama=form.cleaned_data["aciklama"],
                    gider_satirlari=_kart_gider_satirlari(formset) if formset is not None else None,
                    yatirim_projesi_id=(form.cleaned_data["yatirim_projesi"].pk
                                        if form.cleaned_data.get("yatirim_projesi") else None),
                    sayilan_pb=form.cleaned_data.get("sayilan_pb"), sayilan_doviz=form.cleaned_data.get("sayilan_doviz"),
                    taksit_adedi=(form.cleaned_data.get("taksit_adedi") or 1) if taksit_duzenlenebilir else None,
                    ilk_donem=form.cleaned_data.get("ilk_donem") or 0 if taksit_duzenlenebilir else None,
                    kullanici=request.user)
                messages.success(request, f"Hareket güncellendi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:kredi_karti_detay", pk=kart.pk)
            except kredi_karti_hareket_servis.KrediKartiHareketHatasi as e:
                form.add_error(None, str(e))
    else:
        karsi = bilgi["karsi_satiri"]
        ilk = {"aciklama": fis.aciklama}
        formset = None
        if duzenlenebilir:                                                       # mevcut kayıt: tek satır tek satır, bölünmüş N satır olarak açılır
            formset = KartGiderSatirFormSet(initial=[
                {"hesap": s.hesap_id, "tutar": s.islem_tutari, "yatirim_projesi": s.yatirim_projesi_id, "aciklama": s.aciklama}
                for s in bilgi["karsi_satirlari"]])
        else:
            ilk["yatirim_projesi"] = karsi.yatirim_projesi_id
        if bilgi["doviz_duzenlenebilir"] and karsi.islem_pb != "TRY":
            ilk["sayilan_pb"], ilk["sayilan_doviz"] = karsi.islem_pb, karsi.islem_tutari
        if taksit_duzenlenebilir:
            plan = kk_donem_servis.aktif_plan(fis)
            ilk["taksit_adedi"] = plan.taksit_adedi if plan else 1
            ilk["ilk_donem"] = kk_donem_servis.mevcut_kaydirma(kart, fis, plan)
        form = KrediKartiHareketDuzenleForm(initial=ilk, gider_duzenlenebilir=duzenlenebilir,
                                            doviz_alanlari=bilgi["doviz_duzenlenebilir"], taksit_alanlari=taksit_duzenlenebilir)
    if duzenlenebilir and formset is None:                           # satırsız gönderilip hata ile dönen form: mevcut satırlar gösterilir
        formset = KartGiderSatirFormSet(initial=[
            {"hesap": s.hesap_id, "tutar": s.islem_tutari, "yatirim_projesi": s.yatirim_projesi_id, "aciklama": s.aciklama}
            for s in bilgi["karsi_satirlari"]])
    return render(request, "core/kredi_karti_hareket_duzenle.html", {
        "kart": kart, "fis": fis, "form": form, "formset": formset, "bilgi": bilgi, "tutar": bilgi["kart_satiri"].islem_tutari,
        "plan": kk_donem_servis.aktif_plan(fis) if taksit_duzenlenebilir else None})


@ekran_gerekli("kredi_karti")
def kredi_karti_hareket_sil(request, pk, fis_pk):
    """Kredi kartı hareketini (fiş + taksit planı) KALICI siler."""
    kart = get_object_or_404(KrediKarti, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    return _fis_sil_akisi(
        request, fis, baslik=f"Kredi kartı hareketi · {kart.ad}",
        geri=reverse("core:kredi_karti_detay", args=[kart.pk]),
        sil=lambda: kredi_karti_hareket_servis.hareket_sil(fis=fis, kart=kart, kullanici=request.user))


@ekran_gerekli("kredi_karti")
def kredi_karti_ekle(request):
    if request.method == "POST":
        form = KrediKartiForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                finans_servis.kredi_karti_olustur(
                    ad=cd["ad"], banka=cd["banka"], kart_son4=cd["kart_son4"],
                    limit=cd["limit"], kesim_gunu=cd["kesim_gunu"],
                    son_odeme_gunu=cd["son_odeme_gunu"], para_birimi=cd["para_birimi"],
                    muhasebe_kodu=cd["muhasebe"].hesap_kodu, kullanici=request.user, kurus_farki=cd["kurus_farki"])
                messages.success(request, "Kredi kartı eklendi.")
                return redirect("core:kredi_kartlari")
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KrediKartiForm()
    return render(request, "core/finans_form.html",
                  {"form": form, "baslik": "Yeni Kredi Kartı", "emoji": "💳",
                   "iptal_url": reverse("core:kredi_kartlari")})


@ekran_gerekli("kredi_karti")
def kredi_karti_duzenle(request, pk):
    kart = get_object_or_404(KrediKarti, pk=pk, silindi=False)
    if request.method == "POST":
        form = KrediKartiForm(request.POST, mevcut_hesap=kart.muhasebe.hesap_kodu)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                finans_servis.kredi_karti_guncelle(
                    kart, ad=cd["ad"], banka=cd["banka"], kart_son4=cd["kart_son4"],
                    limit=cd["limit"], kesim_gunu=cd["kesim_gunu"],
                    son_odeme_gunu=cd["son_odeme_gunu"], para_birimi=cd["para_birimi"],
                    muhasebe_kodu=cd["muhasebe"].hesap_kodu, kullanici=request.user, kurus_farki=cd["kurus_farki"])
                messages.success(request, "Kredi kartı güncellendi.")
                return redirect("core:kredi_kartlari")
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KrediKartiForm(initial={
            "ad": kart.ad, "banka": kart.banka_id, "kart_son4": kart.kart_son4,
            "limit": kart.limit, "kesim_gunu": kart.kesim_gunu,
            "son_odeme_gunu": kart.son_odeme_gunu, "kurus_farki": kart.kurus_farki, "para_birimi": kart.para_birimi,
            "muhasebe": kart.muhasebe.hesap_kodu}, mevcut_hesap=kart.muhasebe.hesap_kodu)
    return render(request, "core/finans_form.html",
                  {"form": form, "baslik": "Kredi Kartı Düzenle", "emoji": "💳",
                   "iptal_url": reverse("core:kredi_kartlari")})


@ekran_gerekli("kredi_karti")
def kredi_karti_sil(request, pk):
    kart = get_object_or_404(KrediKarti, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            finans_servis.kredi_karti_sil(kart, kullanici=request.user)
            messages.success(request, "Kredi kartı silindi.")
        except finans_servis.FinansHatasi as e:
            messages.error(request, str(e))
    return redirect("core:kredi_kartlari")


# === FİNANS — Kredi ===
@ekran_gerekli("kredi")
def krediler(request):
    return render(request, "core/kredi_listesi.html",
                  {"krediler": finans_servis.aktif_krediler()})


@ekran_gerekli("kredi")
def kredi_ekle(request):
    if request.method == "POST":
        form = KrediForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                finans_servis.kredi_olustur(
                    ad=cd["ad"], banka=cd["banka"], anapara=cd["anapara"],
                    faiz_orani=cd["faiz_orani"], para_birimi=cd["para_birimi"],
                    muhasebe_kodu=cd["muhasebe"].hesap_kodu, kullanici=request.user)
                messages.success(request, "Kredi eklendi.")
                return redirect("core:krediler")
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KrediForm()
    return render(request, "core/finans_form.html",
                  {"form": form, "baslik": "Yeni Kredi", "emoji": "🏛️",
                   "iptal_url": reverse("core:krediler")})


@ekran_gerekli("kredi")
def kredi_duzenle(request, pk):
    kredi = get_object_or_404(Kredi, pk=pk, silindi=False)
    if request.method == "POST":
        form = KrediForm(request.POST, mevcut_hesap=kredi.muhasebe.hesap_kodu)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                finans_servis.kredi_guncelle(
                    kredi, ad=cd["ad"], banka=cd["banka"], anapara=cd["anapara"],
                    faiz_orani=cd["faiz_orani"], para_birimi=cd["para_birimi"],
                    muhasebe_kodu=cd["muhasebe"].hesap_kodu, kullanici=request.user)
                messages.success(request, "Kredi güncellendi.")
                return redirect("core:krediler")
            except finans_servis.FinansHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KrediForm(initial={
            "ad": kredi.ad, "banka": kredi.banka_id, "anapara": kredi.anapara,
            "faiz_orani": kredi.faiz_orani, "para_birimi": kredi.para_birimi,
            "muhasebe": kredi.muhasebe.hesap_kodu}, mevcut_hesap=kredi.muhasebe.hesap_kodu)
    return render(request, "core/finans_form.html",
                  {"form": form, "baslik": "Kredi Düzenle", "emoji": "🏛️",
                   "iptal_url": reverse("core:krediler")})


@ekran_gerekli("kredi")
def kredi_detay(request, pk):
    """Kredi detayı (Dilim 1): başlık + kredi özeti + Kullandırım + kredi ekstresi. Kredi
    YÜKÜMLÜLÜK: kalan borç = negatif kapanış bakiyesi. Tarih + açıklama filtreli; SON 1 AY."""
    kredi = get_object_or_404(Kredi, pk=pk, silindi=False)
    bugun = tr_bugun()
    form = MizanFiltreForm(request.GET) if request.GET else None
    if form and form.is_valid():
        b, s = form.cleaned_data["baslangic"], form.cleaned_data["bitis"]
    else:
        b, s = _son_bir_ay(bugun), bugun
        form = MizanFiltreForm(initial={"baslangic": b, "bitis": s})
    ekstre = (ekstre_devirli_servis(kredi.muhasebe.hesap_kodu, b, s)
              if kredi.muhasebe_id else None)
    aciklama = (request.GET.get("aciklama") or "").strip()
    if ekstre and aciklama:
        ara = buyuk_harf_tr(aciklama)
        satirlar = [r for r in ekstre.satirlar
                    if ara in buyuk_harf_tr(r.fis_aciklama or "")
                    or ara in buyuk_harf_tr(r.satir_aciklama or "")]
    else:
        satirlar = ekstre.satirlar if ekstre else []
    satirlar = list(reversed(satirlar))
    # Kalan borç: TRY kredide TL kapanıştan; DÖVİZ kredide döviz kapanıştan — kur farkı
    # TL bakiyeyi saptırır, kalan borç kredinin KENDİ para biriminde anlamlıdır.
    kalan = Decimal("0")
    if ekstre:
        if kredi.para_birimi == "TRY":
            net = ekstre.kapanis_bakiye
        else:
            d = ekstre.dvz_toplamlar.get(kredi.para_birimi, {}).get("bakiye", Decimal("0"))
            net = (ekstre.acilis_dvz or {}).get(kredi.para_birimi, Decimal("0")) + d
        if net < 0:
            kalan = -net
    kredi_fis_pks = set(YevmiyeFisi.objects.filter(
        kredi=kredi, kaynak=YevmiyeFisi.Kaynak.KREDI, silindi=False
    ).values_list("pk", flat=True))
    tozet = kredi_hareket_servis.taksit_ozet(kredi)
    return render(request, "core/kredi_detay.html",
                  {"kredi": kredi, "form": form, "ekstre": ekstre, "satirlar": satirlar,
                   "aciklama": aciklama, "kalan": kalan, "kredi_fis_pks": kredi_fis_pks,
                   "taksitler": tozet["taksitler"], "bekleyen": tozet["bekleyen"],
                   "odenen": tozet["odenen"], "bekleyen_sayi": tozet["bekleyen_sayi"],
                   "odeme_form": KrediTaksitOdemeForm()})


def _kredi_hareket_form(request, kredi, tip):
    tan = kredi_hareket_servis.HAREKET[tip]
    if request.method == "POST":
        form = KrediHareketForm(request.POST, tip=tip, kredi=kredi)
        if form.is_valid():
            try:
                fis = kredi_hareket_servis.hareket_olustur(
                    kredi=kredi, tip=tip, karsi=form.cleaned_data["karsi"],
                    tutar=form.cleaned_data["tutar"], tarih=form.cleaned_data["tarih"],
                    aciklama=form.cleaned_data["aciklama"], kullanici=request.user)
                messages.success(request, tan["ad"] + f" kaydedildi: fiş {fis.yil}/{fis.fis_no}.")
                return redirect("core:kredi_detay", pk=kredi.pk)
            except kredi_hareket_servis.KrediHareketHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KrediHareketForm(tip=tip, kredi=kredi)
    return render(request, "core/kredi_hareket_form.html",
                  {"kredi": kredi, "form": form, "tip": tip, "tan": tan})


@ekran_gerekli("kredi")
def kredi_hareket_ekle(request, pk, tip):
    kredi = get_object_or_404(Kredi, pk=pk, silindi=False)
    if tip not in kredi_hareket_servis.HAREKET:
        messages.error(request, "Geçersiz hareket tipi.")
        return redirect("core:kredi_detay", pk=kredi.pk)
    return _kredi_hareket_form(request, kredi, tip)


@ekran_gerekli("kredi")
def kredi_hareket_sil(request, pk, fis_pk):
    """Kredi hareketini KALICI siler (ödeme fişiyse taksitler BEKLİYOR'a döner)."""
    kredi = get_object_or_404(Kredi, pk=pk, silindi=False)
    fis = get_object_or_404(YevmiyeFisi, pk=fis_pk)
    return _fis_sil_akisi(
        request, fis, baslik=f"Kredi hareketi · {kredi.ad}",
        geri=reverse("core:kredi_detay", args=[kredi.pk]),
        sil=lambda: kredi_hareket_servis.hareket_sil(fis=fis, kredi=kredi, kullanici=request.user))


KrediTaksitFormSet = formset_factory(KrediTaksitForm, extra=0, min_num=1, validate_min=True)



@ekran_gerekli("kredi")
def kredi_taksit_ekle(request, pk):
    """Ödeme planına ELLE taksit(ler) ekle (formset: vade + anapara + faiz)."""
    kredi = get_object_or_404(Kredi, pk=pk, silindi=False)
    if request.method == "POST":
        formset = KrediTaksitFormSet(request.POST)
        if formset.is_valid():
            satirlar = [f.cleaned_data for f in formset if f.dolu_mu()]
            try:
                olusan = kredi_hareket_servis.taksit_plani_ekle(
                    kredi=kredi, satirlar=satirlar, kullanici=request.user)
                messages.success(request, f"{len(olusan)} taksit eklendi.")
                return redirect("core:kredi_detay", pk=kredi.pk)
            except kredi_hareket_servis.KrediHareketHatasi as e:
                formset.forms[0].add_error(None, str(e))
    else:
        formset = KrediTaksitFormSet(initial=[{}])
    return render(request, "core/kredi_taksit_ekle.html", {"kredi": kredi, "formset": formset})


@ekran_gerekli("kredi")
def kredi_taksit_sil(request, pk, taksit_pk):
    kredi = get_object_or_404(Kredi, pk=pk, silindi=False)
    taksit = get_object_or_404(KrediTaksit, pk=taksit_pk, kredi=kredi, silindi=False)
    if request.method == "POST":
        try:
            kredi_hareket_servis.taksit_sil(taksit, kullanici=request.user)
            messages.success(request, "Taksit silindi.")
        except kredi_hareket_servis.KrediHareketHatasi as e:
            messages.error(request, str(e))
    return redirect("core:kredi_detay", pk=kredi.pk)


@ekran_gerekli("kredi")
def kredi_taksit_ode(request, pk):
    """Seçilen bekleyen taksitleri tek geri ödeme fişiyle öder."""
    kredi = get_object_or_404(Kredi, pk=pk, silindi=False)
    if request.method == "POST":
        form = KrediTaksitOdemeForm(request.POST)
        taksit_ids = request.POST.getlist("taksit_ids")
        if form.is_valid():
            try:
                fis = kredi_hareket_servis.taksitleri_ode(
                    kredi=kredi, taksit_ids=taksit_ids, karsi=form.cleaned_data["karsi"],
                    faiz_hesap=form.cleaned_data.get("faiz_hesap"),
                    tarih=form.cleaned_data["tarih"], aciklama=form.cleaned_data["aciklama"],
                    kullanici=request.user)
                messages.success(request,
                                 f"{len(taksit_ids)} taksit ödendi: fiş {fis.yil}/{fis.fis_no}.")
            except kredi_hareket_servis.KrediHareketHatasi as e:
                messages.error(request, str(e))
        else:
            messages.error(request, "Nakit hesabı olarak Banka hesabı VEYA Kasa (yalnız biri) seçin.")
    return redirect("core:kredi_detay", pk=kredi.pk)


@ekran_gerekli("kredi")
def kredi_sil(request, pk):
    kredi = get_object_or_404(Kredi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            finans_servis.kredi_sil(kredi, kullanici=request.user)
            messages.success(request, "Kredi silindi.")
        except finans_servis.FinansHatasi as e:
            messages.error(request, str(e))
    return redirect("core:krediler")


# === FİNANS — Çek / Senet (bordro mantığı; yeniden inşa) ===
CekKalemFormSet = formset_factory(CekKalemForm, extra=0, min_num=1, validate_min=True)


@ekran_gerekli("cek_senet")
def cek_senetler(request):
    """Çek/Senet ana sayfa: Muhasebe Hesap Kodları butonu + giriş/çıkış işlem
    butonları + Bordrolar/Çek-Senetler tabları (listeler)."""
    return render(request, "core/cek_senetler.html", {
        "bordrolar": cek_servis.aktif_bordrolar(),
        "cekler": cek_servis.aktif_cek_senetler(),
    })


def _bordro_giris_view(request, *, servis_fn, cari_label, baslik, emoji, yardim, basari_ek):
    """Giriş/çıkış bordrosu giriş ekranı ortak gövdesi (çok satır + görsel + tek fiş)."""
    if request.method == "POST":
        bform = BordroBaslikForm(request.POST, cari_label=cari_label)
        formset = CekKalemFormSet(request.POST, request.FILES)
        if bform.is_valid() and formset.is_valid():
            satirlar = []
            for f in formset:
                if not f.dolu_mu():
                    continue
                cd = f.cleaned_data
                satirlar.append({
                    "tip": cd["tip"], "tutar": cd["tutar"], "vade": cd["vade"],
                    "belge_no": cd["belge_no"], "kesideci": cd["kesideci"],
                    "on_yuz": (gorsel.kucult_webp(cd["on_yuz"], max_kenar=1600, kalite=80, ad="cek_on")
                               if cd.get("on_yuz") else None),
                    "arka_yuz": (gorsel.kucult_webp(cd["arka_yuz"], max_kenar=1600, kalite=80, ad="cek_arka")
                                 if cd.get("arka_yuz") else None),
                })
            try:
                bordro = servis_fn(
                    cari_id=bform.cleaned_data["cari"].pk,
                    tarih=bform.cleaned_data["tarih"],
                    para_birimi=bform.cleaned_data["para_birimi"],
                    kur_override=bform.cleaned_data.get("kur"),
                    satirlar=satirlar, kullanici=request.user)
                messages.success(request, f"Bordro kaydedildi; {bordro.cek_senetler.count()} "
                                          f"evrak {basari_ek}, fiş oluşturuldu.")
                return redirect("core:cek_bordro_detay", pk=bordro.pk)
            except cek_servis.CekHatasi as e:
                bform.add_error(None, str(e))
    else:
        bform = BordroBaslikForm(cari_label=cari_label)
        formset = CekKalemFormSet()
    return render(request, "core/cek_bordro_form.html",
                  {"bform": bform, "formset": formset, "baslik": baslik, "emoji": emoji, "yardim": yardim})


@ekran_gerekli("cek_senet")
def cek_cari_giris(request):
    """Cari Giriş: alınan çek/senetler portföye girer → N evrak (PORTFÖYDE) + tek fiş."""
    return _bordro_giris_view(
        request, servis_fn=cek_servis.cari_giris_bordrosu_olustur,
        cari_label="Cari (çeki/senedi veren)", baslik="Cari Giriş Bordrosu", emoji="🤝",
        yardim="Alınan çek/senetler portföye girer; bordro için tek birleşik yevmiye fişi oluşur "
               "(Portföydeki çek/senet borç / cari alacak). Hesaplar Muhasebe Hesap Kodları'ndan gelir.",
        basari_ek="portföye girdi")


@ekran_gerekli("cek_senet")
def cek_firma_cikis(request):
    """Firma Çek-Senet: kendi çek/senedimizi cariye veririz → N evrak (VERİLDİ) + tek fiş."""
    return _bordro_giris_view(
        request, servis_fn=cek_servis.firma_cikis_bordrosu_olustur,
        cari_label="Cari (çek/senedi verdiğimiz)", baslik="Firma Çek-Senet Bordrosu", emoji="🏭",
        yardim="Kendi çek/senedimiz cariye verilir; bordro için tek birleşik yevmiye fişi oluşur "
               "(cari borç / Verilen çek/senet alacak). Hesaplar Muhasebe Hesap Kodları'ndan gelir.",
        basari_ek="verildi")


def _islem_secim_view(request, *, form_cls, hedef_alani, servis_fn, baslik, emoji, yardim, buton,
                      basari, durum=CekSenet.Durum.PORTFOYDE, yon=CekSenet.Yon.ALINAN):
    """Portföy-seçim işlem bordrosu ortak gövdesi (Ciro / Banka Tahsil / Teminat / İade / Cari İade).
    hedef_alani=None → formda hedef seçici yok (İade işlemleri; hedef zaten mevcut duruma bağlı).
    durum → seçim listesindeki evrakın aranan durumu (İade'de TAHSILDE/TEMINATTA)."""
    if request.method == "POST":
        form = form_cls(request.POST)
        cek_ids = request.POST.getlist("cek_ids")
        if form.is_valid():
            try:
                kwargs = {"tarih": form.cleaned_data["tarih"], "cek_ids": cek_ids,
                         "kullanici": request.user}
                if hedef_alani:
                    kwargs["hedef_id"] = form.cleaned_data[hedef_alani].pk
                if "kur" in form.fields:
                    kwargs["kur_override"] = form.cleaned_data.get("kur")
                bordro = servis_fn(**kwargs)
                messages.success(request, f"Bordro kaydedildi; {len(cek_ids)} evrak {basari}, "
                                          f"fiş oluşturuldu.")
                return redirect("core:cek_bordro_detay", pk=bordro.pk)
            except cek_servis.CekHatasi as e:
                form.add_error(None, str(e))
    else:
        form = form_cls()
    return render(request, "core/cek_islem_secim.html",
                  {"form": form, "portfoy": cek_servis.portfoydeki_cekler(yon=yon, durum=durum),
                   "baslik": baslik, "emoji": emoji, "yardim": yardim, "buton": buton,
                   "secili_ids": request.POST.getlist("cek_ids")})


@ekran_gerekli("cek_senet")
def cek_cari_ciro(request):
    """Cari Ciro: portföydeki alınan çek/senetleri listeden seçip bir cariye ciro."""
    return _islem_secim_view(
        request, form_cls=CariCiroForm, hedef_alani="cari",
        servis_fn=cek_servis.cari_ciro_bordrosu_olustur, baslik="Cari Ciro", emoji="🔁",
        yardim="Portföydeki alınan çek/senetler seçtiğin cariye ciro edilir "
               "(ciro carisi borç / Portföydeki çek-senet alacak). Seçilenler aynı para biriminde olmalı.",
        buton="Ciro Et", basari="ciro edildi")


@ekran_gerekli("cek_senet")
def cek_banka_tahsil(request):
    """Banka Tahsil: portföydeki çek/senetleri seçip bankaya tahsile ver (→ Bankada Tahsilde)."""
    return _islem_secim_view(
        request, form_cls=BankaIslemForm, hedef_alani="banka_hesap",
        servis_fn=cek_servis.banka_tahsil_bordrosu_olustur, baslik="Banka Tahsil", emoji="🏦",
        yardim="Portföydeki çek/senetler seçtiğin bankaya tahsile verilir; Bankada Tahsildeki "
               "hesabına geçer (Tahsildeki çek-senet borç / Portföydeki çek-senet alacak). "
               "Para vade gelince ayrı işlenir; yanlışsa geri alınabilir.",
        buton="Tahsile Ver", basari="tahsile verildi")


@ekran_gerekli("cek_senet")
def cek_banka_teminat(request):
    """Banka Teminat: portföydeki çek/senetleri seçip bankaya teminat ver (→ Bankada Teminatta)."""
    return _islem_secim_view(
        request, form_cls=BankaIslemForm, hedef_alani="banka_hesap",
        servis_fn=cek_servis.banka_teminat_bordrosu_olustur, baslik="Banka Teminat", emoji="🔒",
        yardim="Portföydeki çek/senetler seçtiğin bankaya teminat olarak verilir; Bankada "
               "Teminattaki hesabına geçer (Teminattaki çek-senet borç / Portföydeki çek-senet alacak). "
               "Banka iade ederse geri alınabilir.",
        buton="Teminata Ver", basari="teminata verildi")


@ekran_gerekli("cek_senet")
def cek_banka_tahsil_iade(request):
    """Banka Tahsil İade: Bankada Tahsildeki çek/senetler portföye iade edilir (banka tahsil
    edemedi / işlemden vazgeçildi)."""
    return _islem_secim_view(
        request, form_cls=IslemTarihForm, hedef_alani=None,
        servis_fn=cek_servis.banka_tahsil_iade_bordrosu_olustur, baslik="Banka Tahsil İade", emoji="↩️",
        yardim="Bankada Tahsildeki çek/senetler portföye iade edilir (Portföydeki çek-senet borç / "
               "Tahsildeki çek-senet alacak). Hangi banka olduğu önemli değil; hedef seçilmez.",
        buton="Portföye İade Al", basari="portföye iade alındı",
        durum=CekSenet.Durum.TAHSILDE)


@ekran_gerekli("cek_senet")
def cek_banka_teminat_iade(request):
    """Banka Teminat İade: Bankada Teminattaki çek/senetler portföye iade edilir (teminat çözüldü)."""
    return _islem_secim_view(
        request, form_cls=IslemTarihForm, hedef_alani=None,
        servis_fn=cek_servis.banka_teminat_iade_bordrosu_olustur, baslik="Banka Teminat İade", emoji="↩️",
        yardim="Bankada Teminattaki çek/senetler portföye iade edilir (Portföydeki çek-senet borç / "
               "Teminattaki çek-senet alacak). Teminat çözüldüğünde kullanılır.",
        buton="Portföye İade Al", basari="portföye iade alındı",
        durum=CekSenet.Durum.TEMINATTA)


@ekran_gerekli("cek_senet")
def cek_cari_iade(request):
    """Cari İade: portföydeki alınan çek/senetler kendi carisine (evrakı veren) iade edilir."""
    return _islem_secim_view(
        request, form_cls=IslemTarihForm, hedef_alani=None,
        servis_fn=cek_servis.cari_iade_bordrosu_olustur, baslik="Cari İade", emoji="↩️",
        yardim="Portföydeki alınan çek/senetler kendi carisine (evrakı veren) iade edilir "
               "(cari borç / Portföydeki çek-senet alacak). Evrak portföyden çıkar (İade Edildi).",
        buton="Cariye İade Et", basari="cariye iade edildi")


@ekran_gerekli("cek_senet")
def cek_karsiliksiz(request):
    """Karşılıksız: Portföyde / Bankada Tahsilde / Teminattaki alınan çek/senetler
    karşılıksız çıkar; borç kendi carisine geri yüklenir (durum → Karşılıksız)."""
    return _islem_secim_view(
        request, form_cls=IslemTarihForm, hedef_alani=None,
        servis_fn=cek_servis.karsiliksiz_bordrosu_olustur, baslik="Karşılıksız", emoji="⛔",
        yardim="Portföyde, Bankada Tahsilde veya Teminattaki alınan çek/senetler karşılıksız "
               "çıktığında seçilir; borç kendi carisine geri yüklenir (cari borç / kaynak "
               "çek-senet alacak). Nakit hareketi yoktur; durum Karşılıksız (terminal) olur.",
        buton="Karşılıksız İşle", basari="karşılıksız işlendi",
        durum=(CekSenet.Durum.PORTFOYDE, CekSenet.Durum.TAHSILDE, CekSenet.Durum.TEMINATTA))


@ekran_gerekli("cek_senet")
def cek_firma_karsiliksiz(request):
    """Firma Çek Karşılıksız: Verildi durumundaki kendi (verilen) çek/senetlerimiz
    karşılıksız çıkar; verilen çek-senet borç / cari alacak (borcumuz geri doğar)."""
    return _islem_secim_view(
        request, form_cls=IslemTarihForm, hedef_alani=None,
        servis_fn=cek_servis.firma_karsiliksiz_bordrosu_olustur,
        baslik="Firma Çek Karşılıksız", emoji="🚫",
        yardim="Verildi durumundaki kendi (verilen) çek/senetlerimiz karşılıksız çıktığında "
               "seçilir; verilen çek-senet borç / cari alacak (borcumuz geri doğar). Nakit "
               "hareketi yoktur; durum Karşılıksız (terminal) olur.",
        buton="Karşılıksız İşle", basari="karşılıksız işlendi",
        yon=CekSenet.Yon.VERILEN, durum=CekSenet.Durum.VERILDI)


def _nakit_islem_view(request, *, servis_fn, yon, durum, baslik, emoji, yardim, buton,
                      basari, liste_baslik, bos_metin):
    """Nakit gerçekleşme ekranı ortak gövdesi (Tahsil / Firma Çek Ödeme): evrak seçimi +
    nakit hesabı (Banka VEYA Kasa) + tarih → tek birleşik fiş."""
    if request.method == "POST":
        form = CekNakitForm(request.POST)
        cek_ids = request.POST.getlist("cek_ids")
        if form.is_valid():
            try:
                bh = form.cleaned_data.get("banka_hesap")
                ks = form.cleaned_data.get("kasa")
                bordro = servis_fn(
                    tarih=form.cleaned_data["tarih"], cek_ids=cek_ids,
                    banka_hesap_id=bh.pk if bh else None,
                    kasa_id=ks.pk if ks else None, kullanici=request.user)
                messages.success(request, f"Bordro kaydedildi; {len(cek_ids)} evrak {basari}, "
                                          f"fiş oluşturuldu.")
                return redirect("core:cek_bordro_detay", pk=bordro.pk)
            except cek_servis.CekHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CekNakitForm()
    return render(request, "core/cek_islem_secim.html", {
        "form": form, "baslik": baslik, "emoji": emoji, "yardim": yardim, "buton": buton,
        "durum_goster": True, "liste_baslik": liste_baslik, "bos_metin": bos_metin,
        "portfoy": cek_servis.portfoydeki_cekler(yon=yon, durum=durum),
        "secili_ids": request.POST.getlist("cek_ids"),
    })


@ekran_gerekli("cek_senet")
def cek_tahsil(request):
    """Tahsil Gerçekleşme: Bankada Tahsildeki veya Portföydeki alınan çek/senetler nakde
    döner; para seçilen Banka hesabı VEYA Kasa'ya girer (evrak durumu → Tahsil Edildi)."""
    return _nakit_islem_view(
        request, servis_fn=cek_servis.tahsil_bordrosu_olustur,
        yon=CekSenet.Yon.ALINAN, durum=(CekSenet.Durum.TAHSILDE, CekSenet.Durum.PORTFOYDE),
        baslik="Tahsil Gerçekleşme", emoji="💰",
        yardim="Bankada Tahsildeki veya Portföydeki alınan çek/senetler seçilir; para seçtiğin "
               "Banka hesabı ya da Kasa'ya girer (nakit hesabı borç / kaynak çek-senet alacak). "
               "Evrak durumu Tahsil Edildi olur; yanlışsa bordrodan geri alınabilir.",
        buton="Tahsil Et", basari="tahsil edildi",
        liste_baslik="Tahsil Edilebilir Çek / Senetler (Bankada Tahsilde + Portföyde)",
        bos_metin="Tahsil edilebilir alınan çek/senet yok (Bankada Tahsilde veya Portföyde "
                  "evrak gerekli).")


@ekran_gerekli("cek_senet")
def cek_odeme(request):
    """Firma Çek Ödeme: Verildi durumundaki verilen çek/senetler ödenir; para seçilen
    Banka hesabı VEYA Kasa'dan çıkar (evrak durumu → Ödendi)."""
    return _nakit_islem_view(
        request, servis_fn=cek_servis.odeme_bordrosu_olustur,
        yon=CekSenet.Yon.VERILEN, durum=CekSenet.Durum.VERILDI,
        baslik="Firma Çek Ödeme", emoji="💸",
        yardim="Verildi durumundaki kendi çek/senetlerimiz seçilir; para seçtiğin Banka hesabı "
               "ya da Kasa'dan çıkar (Verilen çek-senet borç / nakit hesabı alacak). Evrak "
               "durumu Ödendi olur; yanlışsa bordrodan geri alınabilir.",
        buton="Öde", basari="ödendi",
        liste_baslik="Ödenecek Firma Çek / Senetleri (Verildi)",
        bos_metin="Ödenecek verilen çek/senet yok. Önce Firma Çek-Senet ile evrak verin.")


def _bordro_baglam(bordro):
    """Bordro + çek/senetleri + fişleri + toplam + ORTALAMA VADE bağlamı.
    Evrak: giriş/çıkış → oluşturduğu; işlem bordrosu → seçtiği (evrak_qs)."""
    cekler = list(bordro.evrak_qs().order_by("vade", "id"))
    toplam = sum((c.tutar for c in cekler), Decimal("0"))
    ort_vade, vade_gun = cek_servis.ortalama_vade(
        [(c.tutar, c.vade) for c in cekler], bordro.tarih)
    return {
        "bordro": bordro, "cekler": cekler,
        "fisler": bordro.fisler.filter(silindi=False).order_by("yil", "fis_no"),
        "toplam": toplam, "para_birimi": (cekler[0].para_birimi if cekler else "TRY"),
        "ort_vade": ort_vade, "vade_gun": vade_gun,
        "giris_mi": bordro.tur in CekBordrosu.GIRIS_TURLERI,
    }


@ekran_gerekli("cek_senet")
def cek_bordro_detay(request, pk):
    """Bordro detayı: başlık + çek/senetler + toplam/ortalama vade + bağlı yevmiye fişi."""
    bordro = get_object_or_404(CekBordrosu, pk=pk, silindi=False)
    return render(request, "core/cek_bordro_detay.html", _bordro_baglam(bordro))


@never_cache
@ekran_gerekli("cek_senet")
def cek_gorsel(request, pk, yuz):
    """Çek/senet ön ya da arka yüz görseli (özel depoda) — yalnız bu yetkili görünümle sunulur,
    /media/ üzerinden DEĞİL."""
    if yuz not in ("on", "arka"):
        raise Http404
    cek = get_object_or_404(CekSenet, pk=pk, silindi=False)
    alan = cek.on_yuz if yuz == "on" else cek.arka_yuz
    if not alan:
        raise Http404
    return _ozel_dosya_yanit(alan, f"cek-{cek.pk}-{yuz}")


@ekran_gerekli("cek_senet")
def cek_bordro_pdf(request, pk):
    """Bordronun PDF'i (WeasyPrint, A4) — tarayıcıda açılır, oradan yazdırılır/kaydedilir."""
    import base64

    from django.contrib.staticfiles import finders
    from weasyprint import HTML

    bordro = get_object_or_404(CekBordrosu, pk=pk, silindi=False)
    ctx = _bordro_baglam(bordro)
    logo_yol = finders.find("core/img/semta-logo.png")
    if logo_yol:
        with open(logo_yol, "rb") as f:
            ctx["logo_b64"] = base64.b64encode(f.read()).decode("ascii")
    html = render_to_string("core/cek_bordro_pdf.html", ctx)
    pdf = HTML(string=html).write_pdf()
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="cek-senet-bordro-{bordro.pk}.pdf"'
    return resp


@ekran_gerekli("cek_senet")
def cek_bordro_sil(request, pk):
    """Bordroyu KALICI siler (fiş + satırlar + bordro; giriş bordrosunda evraklar da). GET onay sayfası."""
    bordro = get_object_or_404(CekBordrosu, pk=pk, silindi=False)
    geri = reverse("core:cek_bordro_detay", args=[bordro.pk])
    ctx = _bordro_baglam(bordro)
    fisler = list(bordro.fisler.order_by("yil", "fis_no"))
    ozet = {"no": f"{bordro.get_tur_display()} #{bordro.pk}", "tarih": bordro.tarih, "tutar": ctx["toplam"],
            "aciklama": bordro.aciklama,
            "fis_nolari": ", ".join(f"{f.yil}/{f.fis_no}" for f in fisler),
            "evrak_sayisi": len(ctx["cekler"]), "giris_mi": ctx["giris_mi"], "satirlar": []}

    def sil():
        return cek_servis.bordro_sil(bordro, kullanici=request.user)
    if request.method == "POST":
        try:
            sil()
            messages.success(request, f"Bordro silindi: {ozet['no']} (fiş {ozet['fis_nolari'] or '-'}).")
            return redirect("core:cek_senetler")
        except cek_servis.CekHatasi as e:
            messages.error(request, str(e))
            return redirect(geri)
    yetkisiz = not request.user.is_superuser
    engel = None if yetkisiz else fis_sil_servis.onizle(sil)
    return render(request, "core/fis_sil_onay.html", {
        "baslik": f"Bordro · {ozet['no']}", "ozet": ozet, "engel": engel, "yetkisiz": yetkisiz,
        "geri": geri, "eylem": request.path, "bordro_mu": True})


@ekran_gerekli("cek_senet")
def cek_hesap_ayari(request):
    """Çek/Senet muhasebe hesap eşlemesi (durum × çek/senet matrisi)."""
    ayar = cek_servis.hesap_ayari()
    if request.method == "POST":
        form = CekHesapAyariForm(request.POST)
        if form.is_valid():
            try:
                kodlar = {a: (form.cleaned_data[a].hesap_kodu if form.cleaned_data[a] else "")
                          for a in (*cek_servis.AYAR_ALANLARI, "doviz_cari_ara")}
                cek_servis.hesap_ayari_kaydet(kodlar, kullanici=request.user)
                messages.success(request, "Çek/Senet muhasebe hesapları kaydedildi.")
                return redirect("core:cek_senetler")
            except cek_servis.CekHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CekHesapAyariForm(initial={
            a: (getattr(ayar, a).hesap_kodu if getattr(ayar, a) else None)
            for a in (*cek_servis.AYAR_ALANLARI, "doviz_cari_ara")})
    return render(request, "core/cek_hesap_ayari.html", {"form": form})


@ekran_gerekli("cariler")
def cari_sil(request, pk):
    """Yalnız hiç hareketi/belgesi olmayan cari silinir; engel varsa nedenleri listelenir ve "Pasife al" önerilir (detay ekranında düğme)."""
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            cari_servis.cari_sil(cari, kullanici=request.user)
            messages.success(request, f"Cari silindi: {cari.kod}")
        except cari_servis.CariSilmeEngeli as e:
            messages.error(request, str(e))
            return redirect("core:cari_detay", pk=cari.pk)
        except cari_servis.CariHatasi as e:
            messages.error(request, str(e))
            return redirect("core:cari_detay", pk=cari.pk)
    return redirect("core:cariler")


@ekran_gerekli("cariler")
def cari_pasife_al(request, pk):
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    if request.method == "POST":
        cari_servis.cari_pasife_al(cari, kullanici=request.user)
        messages.success(request, f"{cari.kod} PASİFE alındı: yeni belge/harekette seçilemez; geçmiş belge, ekstre ve raporlar etkilenmedi.")
    return redirect("core:cari_detay", pk=cari.pk)


@ekran_gerekli("cariler")
def cari_aktiflestir(request, pk):
    cari = get_object_or_404(Cari, pk=pk, silindi=False)
    if request.method == "POST":
        cari_servis.cari_aktiflestir(cari, kullanici=request.user)
        messages.success(request, f"{cari.kod} yeniden AKTİF.")
    return redirect("core:cari_detay", pk=cari.pk)


@ekran_gerekli("cariler")
def cari_kod_api(request):
    """Yeni cari ekranı için: seçilen kategoriye göre sıradaki otomatik kodu döndürür."""
    ham = request.GET.get("kategori")
    kategori = (CariKategori.objects.filter(pk=ham, silindi=False).select_related("ust").first()
                if ham else None)
    return JsonResponse({"kod": cari_servis.sonraki_cari_kodu(kategori)})


def _alt_kayit_kilidi(request, cari, ne):
    """PASİF cari: banka/sevk adresi/yetkili alt kayıtları eklenemez/değiştirilemez (silinmiş cari zaten 404). Kilit varsa yönlendirme döner."""
    if cari.aktif:
        return None
    messages.error(request, f"{cari.kod} carisi PASİF; {ne} yapılamaz. Önce cariyi aktifleştirin.")
    return redirect("core:cari_detay", pk=cari.pk)


# --- Cari banka hesapları ---------------------------------------------------
def _banka_baglam(form, baslik, cari):
    from core.dogrulama import TR_BANKA_KODLARI
    return {"form": form, "baslik": baslik, "cari": cari, "banka_kodlari": TR_BANKA_KODLARI}


@ekran_gerekli("cariler")
def banka_ekle(request, cari_pk):
    cari = get_object_or_404(Cari, pk=cari_pk, silindi=False)
    if (kilit := _alt_kayit_kilidi(request, cari, "banka hesabı eklenemez")):
        return kilit
    if request.method == "POST":
        form = CariBankaForm(request.POST)
        if form.is_valid():
            try:
                cari_servis.banka_ekle(cari, **form.cleaned_data, kullanici=request.user)
                messages.success(request, "Banka hesabı eklendi.")
                return redirect("core:cari_detay", pk=cari.pk)
            except cari_servis.CariHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariBankaForm()
    return render(request, "core/cari_banka_form.html", _banka_baglam(form, "Yeni Banka Hesabı", cari))


@ekran_gerekli("cariler")
def banka_duzenle(request, pk):
    banka = get_object_or_404(CariBanka, pk=pk, silindi=False, cari__silindi=False)
    if (kilit := _alt_kayit_kilidi(request, banka.cari, "banka hesabı düzenlenemez")):
        return kilit
    if request.method == "POST":
        form = CariBankaForm(request.POST)
        if form.is_valid():
            try:
                cari_servis.banka_guncelle(banka, **form.cleaned_data, kullanici=request.user)
                messages.success(request, "Banka hesabı güncellendi.")
                return redirect("core:cari_detay", pk=banka.cari_id)
            except cari_servis.CariHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariBankaForm(initial={
            "banka_adi": banka.banka_adi, "hesap_sahibi": banka.hesap_sahibi,
            "iban": banka.iban, "swift": banka.swift, "para_birimi": banka.para_birimi,
            "aciklama": banka.aciklama, "varsayilan": banka.varsayilan})
    return render(request, "core/cari_banka_form.html", _banka_baglam(form, "Banka Hesabı Düzenle", banka.cari))


@ekran_gerekli("cariler")
def banka_sil(request, pk):
    banka = get_object_or_404(CariBanka, pk=pk, silindi=False, cari__silindi=False)
    if (kilit := _alt_kayit_kilidi(request, banka.cari, "banka hesabı silinemez")):
        return kilit
    if request.method == "POST":
        cari_servis.banka_sil(banka, kullanici=request.user)
        messages.success(request, "Banka hesabı silindi.")
    return redirect("core:cari_detay", pk=banka.cari_id)


# --- Cari sevk (teslimat) adresleri ------------------------------------------
def _sevk_form_kw(cd):
    g = lambda x: x.pk if x else None
    return dict(ad=cd["ad"], ulke_id=g(cd["ulke"]), sehir_id=g(cd["sehir"]),
                adres=cd["adres"], varsayilan=cd["varsayilan"])


@ekran_gerekli("cariler")
def sevk_adresi_ekle(request, cari_pk):
    cari = get_object_or_404(Cari, pk=cari_pk, silindi=False)
    if (kilit := _alt_kayit_kilidi(request, cari, "sevk adresi eklenemez")):
        return kilit
    if request.method == "POST":
        form = CariSevkAdresiForm(request.POST)
        if form.is_valid():
            try:
                cari_servis.sevk_adresi_ekle(cari, **_sevk_form_kw(form.cleaned_data),
                                             kullanici=request.user)
                messages.success(request, "Sevk adresi eklendi.")
                return redirect("core:cari_detay", pk=cari.pk)
            except cari_servis.CariHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariSevkAdresiForm()
    return render(request, "core/cari_sevk_adresi_form.html",
                  {"form": form, "baslik": "Yeni Sevk Adresi", "cari": cari})


@ekran_gerekli("cariler")
def sevk_adresi_duzenle(request, pk):
    sevk = get_object_or_404(CariSevkAdresi, pk=pk, silindi=False, cari__silindi=False)
    if (kilit := _alt_kayit_kilidi(request, sevk.cari, "sevk adresi düzenlenemez")):
        return kilit
    if request.method == "POST":
        form = CariSevkAdresiForm(request.POST)
        if form.is_valid():
            try:
                cari_servis.sevk_adresi_guncelle(sevk, **_sevk_form_kw(form.cleaned_data),
                                                 kullanici=request.user)
                messages.success(request, "Sevk adresi güncellendi.")
                return redirect("core:cari_detay", pk=sevk.cari_id)
            except cari_servis.CariHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariSevkAdresiForm(initial={
            "ad": sevk.ad, "ulke": sevk.ulke_id, "sehir": sevk.sehir_id,
            "adres": sevk.adres, "varsayilan": sevk.varsayilan})
    return render(request, "core/cari_sevk_adresi_form.html",
                  {"form": form, "baslik": "Sevk Adresi Düzenle", "cari": sevk.cari})


@ekran_gerekli("cariler")
def sevk_adresi_sil(request, pk):
    sevk = get_object_or_404(CariSevkAdresi, pk=pk, silindi=False, cari__silindi=False)
    if (kilit := _alt_kayit_kilidi(request, sevk.cari, "sevk adresi silinemez")):
        return kilit
    if request.method == "POST":
        cari_servis.sevk_adresi_sil(sevk, kullanici=request.user)
        messages.success(request, "Sevk adresi silindi.")
    return redirect("core:cari_detay", pk=sevk.cari_id)


# --- Cari yetkili kişiler ---------------------------------------------------
@ekran_gerekli("cariler")
def yetkili_ekle(request, cari_pk):
    cari = get_object_or_404(Cari, pk=cari_pk, silindi=False)
    if (kilit := _alt_kayit_kilidi(request, cari, "yetkili kişi eklenemez")):
        return kilit
    if request.method == "POST":
        form = CariYetkiliForm(request.POST)
        if form.is_valid():
            y = cari_servis.yetkili_ekle(cari, **form.cleaned_data, kullanici=request.user)
            for uyari in getattr(y, "telefon_uyarilari", []):
                messages.error(request, uyari)
            messages.success(request, "Yetkili kişi eklendi.")
            return redirect("core:cari_detay", pk=cari.pk)
    else:
        form = CariYetkiliForm()
    return render(request, "core/cari_yetkili_form.html",
                  {"form": form, "baslik": "Yeni Yetkili Kişi", "cari": cari})


@ekran_gerekli("cariler")
def yetkili_duzenle(request, pk):
    yetkili = get_object_or_404(CariYetkili, pk=pk, silindi=False, cari__silindi=False)
    if (kilit := _alt_kayit_kilidi(request, yetkili.cari, "yetkili kişi düzenlenemez")):
        return kilit
    if request.method == "POST":
        form = CariYetkiliForm(request.POST)
        if form.is_valid():
            g = cari_servis.yetkili_guncelle(yetkili, **form.cleaned_data, kullanici=request.user)
            for uyari in getattr(g, "telefon_uyarilari", []):
                messages.error(request, uyari)
            messages.success(request, "Yetkili kişi güncellendi.")
            return redirect("core:cari_detay", pk=yetkili.cari_id)
    else:
        form = CariYetkiliForm(initial={
            "ad_soyad": yetkili.ad_soyad, "unvan": yetkili.unvan,
            "telefon": yetkili.telefon, "eposta": yetkili.eposta, "notlar": yetkili.notlar})
    return render(request, "core/cari_yetkili_form.html",
                  {"form": form, "baslik": "Yetkili Kişi Düzenle", "cari": yetkili.cari})


@ekran_gerekli("cariler")
def yetkili_sil(request, pk):
    yetkili = get_object_or_404(CariYetkili, pk=pk, silindi=False, cari__silindi=False)
    if (kilit := _alt_kayit_kilidi(request, yetkili.cari, "yetkili kişi silinemez")):
        return kilit
    if request.method == "POST":
        cari_servis.yetkili_sil(yetkili, kullanici=request.user)
        messages.success(request, "Yetkili kişi silindi.")
    return redirect("core:cari_detay", pk=yetkili.cari_id)


# --- Cari aktiviteler (görüşme/temas kayıtları) -----------------------------
def _aktivite_ekleri_kaydet(request, aktivite, dosyalar):
    for f in dosyalar:
        try:
            cari_servis.aktivite_ek_ekle(aktivite, dosya=f, kullanici=request.user)
        except cari_servis.CariHatasi as e:
            messages.warning(request, str(e))


@ekran_gerekli("cariler")
def aktivite_ekle(request, cari_pk):
    cari = get_object_or_404(Cari, pk=cari_pk, silindi=False)
    if request.method == "POST":
        form = CariAktiviteForm(request.POST)
        if form.is_valid():
            try:
                aktivite = cari_servis.aktivite_ekle(
                    cari, **form.cleaned_data, kullanici=request.user)
                _aktivite_ekleri_kaydet(request, aktivite, request.FILES.getlist("dosyalar"))
                messages.success(request, "Aktivite eklendi.")
                return redirect("core:cari_detay", pk=cari.pk)
            except cari_servis.CariHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariAktiviteForm()
    return render(request, "core/cari_aktivite_form.html",
                  {"form": form, "baslik": "Yeni Aktivite", "cari": cari})


@ekran_gerekli("cariler")
def aktivite_duzenle(request, pk):
    aktivite = get_object_or_404(CariAktivite, pk=pk, silindi=False, cari__silindi=False)
    if request.method == "POST":
        form = CariAktiviteForm(request.POST)
        if form.is_valid():
            try:
                cari_servis.aktivite_guncelle(
                    aktivite, **form.cleaned_data, kullanici=request.user)
                _aktivite_ekleri_kaydet(request, aktivite, request.FILES.getlist("dosyalar"))
                messages.success(request, "Aktivite güncellendi.")
                return redirect("core:cari_detay", pk=aktivite.cari_id)
            except cari_servis.CariHatasi as e:
                form.add_error(None, str(e))
    else:
        form = CariAktiviteForm(initial={
            "tarih": aktivite.tarih, "tur": aktivite.tur, "aciklama": aktivite.aciklama})
    return render(request, "core/cari_aktivite_form.html", {
        "form": form, "baslik": "Aktivite Düzenle", "cari": aktivite.cari,
        "aktivite": aktivite, "ekler": aktivite.ekler.filter(silindi=False)})


@ekran_gerekli("cariler")
def aktivite_sil(request, pk):
    aktivite = get_object_or_404(CariAktivite, pk=pk, silindi=False, cari__silindi=False)
    if request.method == "POST":
        cari_servis.aktivite_sil(aktivite, kullanici=request.user)
        messages.success(request, "Aktivite silindi.")
    return redirect("core:cari_detay", pk=aktivite.cari_id)


@ekran_gerekli("cariler")
def aktivite_ek_sil(request, pk):
    ek = get_object_or_404(CariAktiviteEk, pk=pk, silindi=False, aktivite__silindi=False, aktivite__cari__silindi=False)
    if request.method == "POST":
        cari_servis.aktivite_ek_sil(ek, kullanici=request.user)
        messages.success(request, "Dosya silindi.")
    return redirect("core:aktivite_duzenle", pk=ek.aktivite_id)


@never_cache
@ekran_gerekli("cariler")
def cari_ek_indir(request, pk):
    """Cari aktivite ekini (özel depoda) yetkili görünümden sunar — /media/ üzerinden DEĞİL."""
    ek = get_object_or_404(
        CariAktiviteEk, pk=pk, silindi=False, aktivite__silindi=False,
        aktivite__cari__silindi=False)
    return _ozel_dosya_yanit(ek.dosya, ek.orijinal_ad)


# --- CRM: Aday Kaynakları (model/servis adı tarihsel nedenle "kategori" kalır — kullanıcıya
# görünen HER YER "Kaynak"tır, bkz. core/models.py::AdayMusteriKategori docstring'i) --------
@ekran_gerekli("aday_kategoriler")
def aday_kategoriler(request):
    alt_qs = AdayMusteriKategori.objects.filter(silindi=False).select_related("ust").order_by("kod")
    koklar = (AdayMusteriKategori.objects.filter(silindi=False, ust__isnull=True)
              .order_by("kod")
              .prefetch_related(Prefetch("alt_kategoriler", queryset=alt_qs)))
    return render(request, "core/aday_kategori_listesi.html", {"koklar": koklar})


@ekran_gerekli("aday_kategoriler")
def aday_kategori_ekle(request):
    ham_ust = (request.POST.get("ust") if request.method == "POST"
               else request.GET.get("ust"))
    ust = (AdayMusteriKategori.objects.filter(pk=ham_ust, silindi=False, ust__isnull=True).first()
           if ham_ust else None)
    if request.method == "POST":
        form = AdayMusteriKategoriForm(request.POST)
        if form.is_valid():
            try:
                k = aday_kategori_servis.aday_kategori_olustur(
                    ad=form.cleaned_data["ad"], kod=form.cleaned_data["kod"],
                    ust_id=ust.pk if ust else None, kullanici=request.user)
                messages.success(request, f"Kaynak eklendi: {k.ad}")
                return redirect("core:aday_kategoriler")
            except aday_kategori_servis.AdayKategoriHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayMusteriKategoriForm()
    baslik = (f"{ust.ad} → Yeni Alt Kaynak" if ust else "Yeni Üst Kaynak")
    return render(request, "core/aday_kategori_form.html",
                  {"form": form, "baslik": baslik, "ekle": True, "ust": ust})


@ekran_gerekli("aday_kategoriler")
def aday_kategori_duzenle(request, pk):
    kat = get_object_or_404(AdayMusteriKategori, pk=pk, silindi=False)
    if request.method == "POST":
        form = AdayMusteriKategoriForm(request.POST)
        if form.is_valid():
            try:
                aday_kategori_servis.aday_kategori_guncelle(
                    kat, ad=form.cleaned_data["ad"], kod=form.cleaned_data["kod"],
                    kullanici=request.user)
                messages.success(request, "Kaynak güncellendi.")
                return redirect("core:aday_kategoriler")
            except aday_kategori_servis.AdayKategoriHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayMusteriKategoriForm(initial={"ad": kat.ad, "kod": kat.kod})
    return render(request, "core/aday_kategori_form.html",
                  {"form": form, "baslik": "Kaynak Düzenle", "ekle": False,
                   "ust": kat.ust, "duzenlenen": kat})


@ekran_gerekli("aday_kategoriler")
def aday_kategori_sil(request, pk):
    kat = get_object_or_404(AdayMusteriKategori, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            aday_kategori_servis.aday_kategori_sil(kat, kullanici=request.user)
            messages.success(request, f"Kaynak silindi: {kat.ad}")
        except aday_kategori_servis.AdayKategoriHatasi as e:
            messages.error(request, str(e))
    return redirect("core:aday_kategoriler")


def aday_kategoriler_eski_url(request):
    """Eski /crm/kategoriler/... adresleri — kalıcı yönlendirme (301), querystring korunur."""
    hedef = "/crm/kaynaklar/"
    if request.GET:
        hedef += "?" + request.GET.urlencode()
    return HttpResponsePermanentRedirect(hedef)


def aday_kategori_ekle_eski_url(request):
    hedef = "/crm/kaynaklar/ekle/"
    if request.GET:
        hedef += "?" + request.GET.urlencode()
    return HttpResponsePermanentRedirect(hedef)


def aday_kategori_duzenle_eski_url(request, pk):
    return HttpResponsePermanentRedirect(f"/crm/kaynaklar/{pk}/duzenle/")


def aday_kategori_sil_eski_url(request, pk):
    return HttpResponsePermanentRedirect(f"/crm/kaynaklar/{pk}/sil/")


# --- CRM: Tipler / Potansiyeller / Aşamalar (tanım tabloları) -------------------------
def _tanim_kullanim_sayilari(Model):
    """{pk: kullanım sayısı} — silinmemiş aday müşteri sayısı (liste ekranının 'kullanım
    sayısı' sütunu + sil/pasif-yap düğmelerinin görünürlüğü için)."""
    from django.db.models import Count, Q as _Q
    return dict(Model.objects.filter(silindi=False).annotate(
        n=Count("aday_musteriler", filter=_Q(aday_musteriler__silindi=False))
    ).values_list("pk", "n"))


def _kullanim_sayisi_isle(kayitlar, Model):
    """Her tanım nesnesine ``.kullanim_sayisi`` ekler (template'te ayrı bir dict-lookup
    filtresi gerekmesin diye)."""
    kullanim = _tanim_kullanim_sayilari(Model)
    for k in kayitlar:
        k.kullanim_sayisi = kullanim.get(k.pk, 0)
    return kayitlar


@ekran_gerekli("aday_tipleri")
def aday_tipleri(request):
    kayitlar = _kullanim_sayisi_isle(list(aday_tanim_servis.tum_tanimlar(AdayTipTanim)
                                          .select_related("cari_kategori_yurtici",
                                                          "cari_kategori_yurtdisi")),
                                     AdayTipTanim)
    return render(request, "core/aday_tip_listesi.html", {"kayitlar": kayitlar})


@ekran_gerekli("aday_tipleri")
def aday_tipi_ekle(request):
    if request.method == "POST":
        form = AdayTipTanimForm(request.POST)
        if form.is_valid():
            try:
                t = aday_tanim_servis.tip_olustur(
                    ad=form.cleaned_data["ad"], sira=form.cleaned_data["sira"],
                    aktif=form.cleaned_data["aktif"], renk=form.cleaned_data["renk"],
                    cari_kategori_yurtici=form.cleaned_data["cari_kategori_yurtici"],
                    cari_kategori_yurtdisi=form.cleaned_data["cari_kategori_yurtdisi"],
                    cariye_donusturulebilir=form.cleaned_data["cariye_donusturulebilir"],
                    kullanici=request.user)
                messages.success(request, f"Tip eklendi: {t.ad}")
                return redirect("core:aday_tipleri")
            except aday_tanim_servis.AdayTanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayTipTanimForm(initial={"aktif": True, "cariye_donusturulebilir": True})
    return render(request, "core/aday_tip_form.html",
                  {"form": form, "baslik": "Yeni Tip", "ekle": True})


@ekran_gerekli("aday_tipleri")
def aday_tipi_duzenle(request, pk):
    tanim = get_object_or_404(AdayTipTanim, pk=pk, silindi=False)
    if request.method == "POST":
        form = AdayTipTanimForm(request.POST)
        if form.is_valid():
            try:
                aday_tanim_servis.tip_guncelle(
                    tanim, ad=form.cleaned_data["ad"], sira=form.cleaned_data["sira"],
                    aktif=form.cleaned_data["aktif"], renk=form.cleaned_data["renk"],
                    cari_kategori_yurtici=form.cleaned_data["cari_kategori_yurtici"],
                    cari_kategori_yurtdisi=form.cleaned_data["cari_kategori_yurtdisi"],
                    cariye_donusturulebilir=form.cleaned_data["cariye_donusturulebilir"],
                    kullanici=request.user)
                messages.success(request, "Tip güncellendi.")
                return redirect("core:aday_tipleri")
            except aday_tanim_servis.AdayTanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayTipTanimForm(initial={
            "ad": tanim.ad, "sira": tanim.sira, "aktif": tanim.aktif, "renk": tanim.renk,
            "cari_kategori_yurtici": tanim.cari_kategori_yurtici_id,
            "cari_kategori_yurtdisi": tanim.cari_kategori_yurtdisi_id,
            "cariye_donusturulebilir": tanim.cariye_donusturulebilir})
    return render(request, "core/aday_tip_form.html",
                  {"form": form, "baslik": "Tip Düzenle", "ekle": False, "duzenlenen": tanim})


@ekran_gerekli("aday_tipleri")
def aday_tipi_sil(request, pk):
    tanim = get_object_or_404(AdayTipTanim, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            aday_tanim_servis.tanim_sil(tanim, kullanici=request.user)
            messages.success(request, f"Tip silindi: {tanim.ad}")
        except aday_tanim_servis.AdayTanimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:aday_tipleri")


@ekran_gerekli("aday_tipleri")
def aday_tipi_pasif_yap(request, pk):
    tanim = get_object_or_404(AdayTipTanim, pk=pk, silindi=False)
    if request.method == "POST":
        aday_tanim_servis.tanim_pasif_yap(tanim, aktif=not tanim.aktif, kullanici=request.user)
        messages.success(request, f"{'Aktif' if tanim.aktif else 'Pasif'} yapıldı: {tanim.ad}")
    return redirect("core:aday_tipleri")


@ekran_gerekli("aday_potansiyelleri")
def aday_potansiyelleri(request):
    kayitlar = _kullanim_sayisi_isle(
        list(aday_tanim_servis.tum_tanimlar(AdayPotansiyelTanim)), AdayPotansiyelTanim)
    return render(request, "core/aday_potansiyel_listesi.html", {"kayitlar": kayitlar})


@ekran_gerekli("aday_potansiyelleri")
def aday_potansiyeli_ekle(request):
    if request.method == "POST":
        form = AdayPotansiyelTanimForm(request.POST)
        if form.is_valid():
            try:
                t = aday_tanim_servis.potansiyel_olustur(
                    ad=form.cleaned_data["ad"], sira=form.cleaned_data["sira"],
                    aktif=form.cleaned_data["aktif"], renk=form.cleaned_data["renk"],
                    sicak=form.cleaned_data["sicak"], kullanici=request.user)
                messages.success(request, f"Potansiyel eklendi: {t.ad}")
                return redirect("core:aday_potansiyelleri")
            except aday_tanim_servis.AdayTanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayPotansiyelTanimForm(initial={"aktif": True})
    return render(request, "core/aday_potansiyel_form.html",
                  {"form": form, "baslik": "Yeni Potansiyel", "ekle": True})


@ekran_gerekli("aday_potansiyelleri")
def aday_potansiyeli_duzenle(request, pk):
    tanim = get_object_or_404(AdayPotansiyelTanim, pk=pk, silindi=False)
    if request.method == "POST":
        form = AdayPotansiyelTanimForm(request.POST)
        if form.is_valid():
            try:
                aday_tanim_servis.potansiyel_guncelle(
                    tanim, ad=form.cleaned_data["ad"], sira=form.cleaned_data["sira"],
                    aktif=form.cleaned_data["aktif"], renk=form.cleaned_data["renk"],
                    sicak=form.cleaned_data["sicak"], kullanici=request.user)
                messages.success(request, "Potansiyel güncellendi.")
                return redirect("core:aday_potansiyelleri")
            except aday_tanim_servis.AdayTanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayPotansiyelTanimForm(initial={
            "ad": tanim.ad, "sira": tanim.sira, "aktif": tanim.aktif, "renk": tanim.renk,
            "sicak": tanim.sicak})
    return render(request, "core/aday_potansiyel_form.html",
                  {"form": form, "baslik": "Potansiyel Düzenle", "ekle": False,
                   "duzenlenen": tanim})


@ekran_gerekli("aday_potansiyelleri")
def aday_potansiyeli_sil(request, pk):
    tanim = get_object_or_404(AdayPotansiyelTanim, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            aday_tanim_servis.tanim_sil(tanim, kullanici=request.user)
            messages.success(request, f"Potansiyel silindi: {tanim.ad}")
        except aday_tanim_servis.AdayTanimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:aday_potansiyelleri")


@ekran_gerekli("aday_potansiyelleri")
def aday_potansiyeli_pasif_yap(request, pk):
    tanim = get_object_or_404(AdayPotansiyelTanim, pk=pk, silindi=False)
    if request.method == "POST":
        aday_tanim_servis.tanim_pasif_yap(tanim, aktif=not tanim.aktif, kullanici=request.user)
        messages.success(request, f"{'Aktif' if tanim.aktif else 'Pasif'} yapıldı: {tanim.ad}")
    return redirect("core:aday_potansiyelleri")


@ekran_gerekli("aday_asamalari")
def aday_asamalari(request):
    kayitlar = _kullanim_sayisi_isle(
        list(aday_tanim_servis.tum_tanimlar(AdayAsamaTanim)), AdayAsamaTanim)
    return render(request, "core/aday_asama_listesi.html", {"kayitlar": kayitlar})


@ekran_gerekli("aday_asamalari")
def aday_asamasi_ekle(request):
    if request.method == "POST":
        form = AdayAsamaTanimForm(request.POST)
        if form.is_valid():
            try:
                t = aday_tanim_servis.asama_olustur(
                    ad=form.cleaned_data["ad"], sira=form.cleaned_data["sira"],
                    aktif=form.cleaned_data["aktif"], renk=form.cleaned_data["renk"],
                    rol=form.cleaned_data["rol"], kullanici=request.user)
                messages.success(request, f"Aşama eklendi: {t.ad}")
                return redirect("core:aday_asamalari")
            except aday_tanim_servis.AdayTanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayAsamaTanimForm(initial={"aktif": True, "rol": AdayAsamaTanim.Rol.ARA})
    return render(request, "core/aday_asama_form.html",
                  {"form": form, "baslik": "Yeni Aşama", "ekle": True})


@ekran_gerekli("aday_asamalari")
def aday_asamasi_duzenle(request, pk):
    tanim = get_object_or_404(AdayAsamaTanim, pk=pk, silindi=False)
    if request.method == "POST":
        form = AdayAsamaTanimForm(request.POST)
        if form.is_valid():
            try:
                aday_tanim_servis.asama_guncelle(
                    tanim, ad=form.cleaned_data["ad"], sira=form.cleaned_data["sira"],
                    aktif=form.cleaned_data["aktif"], renk=form.cleaned_data["renk"],
                    rol=form.cleaned_data["rol"], kullanici=request.user)
                messages.success(request, "Aşama güncellendi.")
                return redirect("core:aday_asamalari")
            except aday_tanim_servis.AdayTanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayAsamaTanimForm(initial={
            "ad": tanim.ad, "sira": tanim.sira, "aktif": tanim.aktif, "renk": tanim.renk,
            "rol": tanim.rol})
    return render(request, "core/aday_asama_form.html",
                  {"form": form, "baslik": "Aşama Düzenle", "ekle": False, "duzenlenen": tanim})


@ekran_gerekli("aday_asamalari")
def aday_asamasi_sil(request, pk):
    tanim = get_object_or_404(AdayAsamaTanim, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            aday_tanim_servis.asama_sil(tanim, kullanici=request.user)
            messages.success(request, f"Aşama silindi: {tanim.ad}")
        except aday_tanim_servis.AdayTanimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:aday_asamalari")


@ekran_gerekli("aday_asamalari")
def aday_asamasi_pasif_yap(request, pk):
    tanim = get_object_or_404(AdayAsamaTanim, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            aday_tanim_servis.asama_pasif_yap(
                tanim, aktif=not tanim.aktif, kullanici=request.user)
            messages.success(request, f"{'Aktif' if tanim.aktif else 'Pasif'} yapıldı: {tanim.ad}")
        except aday_tanim_servis.AdayTanimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:aday_asamalari")


# --- CRM: Aday Müşteriler ----------------------------------------------------
_ADAY_SAYFA_BOYUTLARI = (25, 50, 100, 200)
_ADAY_GORUNUMLER = ("takip", "sicak", "temas_yok", "kapali", "tumu")
_ADAY_TAKIP_ETIKET = {"gecmis": "Gecikmiş", "bugun": "Bugün", "hafta": "Bu hafta (7 gün)",
                      "planli": "Tarihi planlı (hepsi)", "yok": "Tarihi yok"}
_ADAY_EPOSTA_ETIKET = {"gecerli": "Geçerli adresi var", "gecersiz": "Hepsi geçersiz",
                       "yok": "Adresi yok"}
_ADAY_SON_AKT_ETIKET = {"30": "Son 30 gün", "90": "31-90 gün", "eski": "90 günden eski",
                        "yok": "Hiç aktivite yok"}
_ADAY_CARI_ETIKET = {"var": "Cari oldu", "yok": "Aday (cari değil)"}
_ADAY_SIRALAMA_SECENEKLERI = (
    ("unvan", "Unvan (A→Z)"), ("-unvan", "Unvan (Z→A)"),
    ("sonraki", "Sonraki adım (yakın→uzak)"), ("-sonraki", "Sonraki adım (uzak→yakın)"),
    ("son_akt", "Son aktivite (eski→yeni)"), ("-son_akt", "Son aktivite (yeni→eski)"),
    ("potansiyel", "Potansiyel (yüksek→düşük)"),
)
_ADAY_SIRALAMA_HARITASI = {
    "unvan": (F("unvan").asc(),),
    "-unvan": (F("unvan").desc(),),
    "sonraki": (F("sonraki_adim_tarihi").asc(nulls_last=True),),
    "-sonraki": (F("sonraki_adim_tarihi").desc(nulls_last=True),),
    "son_akt": (F("son_aktivite_tarihi").asc(nulls_last=True),),
    "-son_akt": (F("son_aktivite_tarihi").desc(nulls_last=True),),
    # Potansiyel'in kendi sira alanı (tanım tablosu) TEK kaynak — Yüksek=1/Orta=2/Düşük=3
    # tohum verisiyle "yüksek→düşük" ile aynı yönde (bkz. migration 0132).
    "potansiyel": (F("potansiyel__sira").asc(nulls_last=True), F("unvan").asc()),
}


def _tanim_coz(Model, deger):
    """GET parametresindeki tip/potansiyel/asama değerini tanım kaydına çözer — yeni linkler
    tanım pk'sı, eski linkler sistem_kodu (metin, ör. ?tip=ARACI) gönderir; ikisi de kabul
    edilir (spec: eski filtre parametreleri kırılmasın). Pasif tanımlar da bulunur (filtreleme
    var-olan veriyi süzer, yeni değer seçmez)."""
    if not deger:
        return None
    qs = Model.objects.filter(silindi=False)
    if deger.isdigit():
        bulunan = qs.filter(pk=deger).first()
        if bulunan:
            return bulunan
    return qs.filter(sistem_kodu=deger).first()


def _aday_tab_q(gorunum, bugun):
    """Sekme kuralı — hem sekme sayaçlarında (Count filter=) hem asıl listede (filter())
    AYNI Q nesnesinden kullanılır (tek kaynak, iki temsil arasında sürüklenme riski yok).
    Cariye dönüşmüş adaylar Takibim/Sıcak/Temas yok'tan düşer (artık aktif bir "lead"
    değiller); Kapalı ve Tümü'nde görünmeye devam ederler (spec: Cariye Dönüştür yeniden
    yazılması, madde 4). Sıcak/Temas yok/Kapalı artık AdayPotansiyelTanim.sicak ve
    AdayAsamaTanim.rol'den okunur (bkz. CRM > Tipler/Potansiyeller/Aşamalar — spec: 'Kategori'
    → 'Kaynak' + tanım ekranları). CARI rollü aşama KAPALI gibi davranmaz (Kapalı sekmesine
    girmez) ama Takibim/Sıcak/Temas yok'a da girmez — elle bu aşamaya alınmış, henüz
    dönüşmemiş bir aday da (cari__isnull=True) düşsün (spec: hızlı işlemler/otomatik aşama)."""
    if gorunum == "takip":
        return (Q(sonraki_adim_tarihi__isnull=False)
                & Q(sonraki_adim_tarihi__lte=bugun + datetime.timedelta(days=7))
                & ~Q(asama__rol__in=(AdayAsamaTanim.Rol.KAPALI, AdayAsamaTanim.Rol.CARI))
                & Q(cari__isnull=True))
    if gorunum == "sicak":
        return (Q(potansiyel__sicak=True)
                & ~Q(asama__rol__in=(AdayAsamaTanim.Rol.KAPALI, AdayAsamaTanim.Rol.CARI))
                & Q(cari__isnull=True))
    if gorunum == "temas_yok":
        return Q(asama__rol=AdayAsamaTanim.Rol.BASLANGIC) & Q(cari__isnull=True)
    if gorunum == "kapali":
        return Q(asama__rol=AdayAsamaTanim.Rol.KAPALI)
    return Q()  # tumu


def _aday_tab_sira(gorunum, takip_secim):
    if gorunum == "takip":
        return (F("sonraki_adim_tarihi").asc(nulls_last=True),)
    if gorunum == "sicak":
        return (F("son_aktivite_tarihi").desc(nulls_last=True),)
    if gorunum in {"temas_yok", "kapali"}:
        return (F("unvan").asc(),)
    # tumu: mevcut (eski) davranış — Takip filtresi seçiliyken sonraki adıma göre.
    if takip_secim in {"gecmis", "bugun", "hafta", "planli", "yok"}:
        return (F("sonraki_adim_tarihi").asc(nulls_last=True), "-created_at")
    return ("-created_at",)


def _aday_qs_with(request, **degisiklikler):
    """Mevcut querystring'i korur; her kwarg None ise o parametreyi kaldırır, değilse
    değerini değiştirir. sayfa her zaman kaldırılır (parametre değişince 1. sayfaya dön)."""
    qs = request.GET.copy()
    qs.pop("sayfa", None)
    for anahtar, deger in degisiklikler.items():
        if deger is None:
            qs.pop(anahtar, None)
        else:
            qs[anahtar] = deger
    kodlu = qs.urlencode()
    return "?" + kodlu if kodlu else "?"


def _aday_siralama_baglantisi(request, sirala_simdi, anahtar, tersi_var=True):
    if sirala_simdi == anahtar:
        sonraki, ok = (f"-{anahtar}" if tersi_var else anahtar), "▲"
    elif tersi_var and sirala_simdi == f"-{anahtar}":
        sonraki, ok = anahtar, "▼"
    else:
        sonraki, ok = anahtar, ""
    return {"url": _aday_qs_with(request, sirala=sonraki), "ok": ok}


def _whatsapp_secenekleri(aday):
    """Liste satırındaki 🟢 WhatsApp hızlı butonu için tıklanabilir seçenek listesi —
    yalnız WhatsApp işaretli VE '+' ile başlayan numaralar (mevcut wa_link filtresi
    yeniden kullanılır, spec). Kartın telefon/telefon_2'si + whatsapp_yetkilileri
    (bkz. aday_musteriler'deki Prefetch) taranır; boşsa buton hiç gösterilmez."""
    secenekler = []
    if aday.telefon_whatsapp:
        link = wa_link(aday.telefon)
        if link:
            secenekler.append({"etiket": f"Kart: {aday.telefon}", "url": link})
    if aday.telefon_2_whatsapp:
        link = wa_link(aday.telefon_2)
        if link:
            etiket = "Kart (2)" if secenekler else "Kart"
            secenekler.append({"etiket": f"{etiket}: {aday.telefon_2}", "url": link})
    for y in getattr(aday, "whatsapp_yetkilileri", []):
        link = wa_link(y.telefon)
        if link:
            secenekler.append({"etiket": f"{y.ad_soyad}: {y.telefon}", "url": link})
    return secenekler


def _aday_form_kw(cd):
    """AdayMusteriForm cleaned_data -> aday servis kwargs (FK'ler -> *_id)."""
    g = lambda x: x.pk if x else None
    return dict(
        unvan=cd["unvan"], ilgili_kisi=cd["ilgili_kisi"], telefon=cd["telefon"],
        telefon_whatsapp=cd["telefon_whatsapp"],
        telefon_2=cd["telefon_2"], telefon_2_whatsapp=cd["telefon_2_whatsapp"],
        eposta=cd["eposta"], eposta_2=cd["eposta_2"],
        eposta_gecersiz=cd["eposta_gecersiz"], eposta_2_gecersiz=cd["eposta_2_gecersiz"],
        web=cd["web"],
        ulke_id=g(cd["ulke"]), sehir_id=g(cd["sehir"]), adres=cd["adres"],
        kategori_id=g(cd["kategori"]), para_birimi=cd["para_birimi"],
        iskonto_yuzdesi=cd["iskonto_yuzdesi"],
        tip_id=g(cd["tip"]), potansiyel_id=g(cd["potansiyel"]), asama_id=g(cd["asama"]),
        kapanis_nedeni=cd["kapanis_nedeni"],
        sonraki_adim=cd["sonraki_adim"], sonraki_adim_tarihi=cd["sonraki_adim_tarihi"],
        farkli_firma_onay=cd["farkli_firma_onay"])


def _aday_duzenlenebilir_kontrol(request, aday):
    """Cariye dönüşmüş aday salt okunur — düzenle/sil/yetkili/aktivite işlemleri view
    seviyesinde engellenir (spec: butonlar zaten gizli, bu son çare/doğrudan URL koruması).
    Engelliyse redirect döner (view onu döndürüp çıkar), aksi halde None."""
    if aday.cari_id:
        messages.error(request, "Bu aday cariye dönüştürülmüş; kaydı salt okunur.")
        return redirect("core:aday_musteri_detay", pk=aday.pk)
    return None


@ekran_gerekli("aday_musteriler")
def crm_ozeti(request):
    """CRM ÖZETİ (dashboard, yalnız okur). İki sekme: gorunum=bugun (varsayılan; tüm ülkelerin geciken/bugünkü/yaklaşan takipleri) ve gorunum=ulke
    (ülke bazında her adayın kanal durumu + son aktivite + sonraki adım + uyarılar). Son seçilen sekme oturumda tutulur."""
    gorunum = request.GET.get("gorunum")
    if gorunum in ("bugun", "ulke"):
        request.session["crm_ozet_gorunum"] = gorunum
    else:
        gorunum = request.session.get("crm_ozet_gorunum") or "bugun"
    return _crm_bugun(request) if gorunum == "bugun" else _crm_ulke(request)


def _crm_bugun(request):
    """"Bugün" sekmesi. GET: grup=geciken|bugun|yakinda, ulke=<id> (yalnız bu sekmede; 0 = ülkesi girilmemiş). İki süzgeç birlikte çalışır;
    her sayaç diğer süzgeç uygulanmış haliyle sayılır, böylece üstündeki sayı tıklayınca listelenen satır sayısıdır."""
    b = crm_ozet_servis.bugun(tr_bugun())
    grup = request.GET.get("grup") or ""
    grup = grup if grup in crm_ozet_servis.GRUP_KODLARI else ""
    ham = (request.GET.get("ulke") or "").strip()
    ulke_id = int(ham) if ham.isdecimal() else None

    def url(**degisen):
        p = {"gorunum": "bugun", "grup": grup, "ulke": "" if ulke_id is None else ulke_id}
        p.update(degisen)
        return "?" + urlencode({k: v for k, v in p.items() if v != ""})
    ulkede = crm_ozet_servis.ulke_suz(b["satirlar"], ulke_id)
    grupta = crm_ozet_servis.grup_suz(b["satirlar"], grup)
    satirlar = crm_ozet_servis.grup_suz(ulkede, grup)
    kartlar = [{"kod": k, "ad": "Önümüzdeki 3 gün" if k == "yakinda" else ad, "ton": ton, "sayi": len(crm_ozet_servis.grup_suz(ulkede, k)),
                "secili": k == grup, "url": url(grup="" if k == grup else k)} for k, ad, ton in crm_ozet_servis.GRUPLAR]
    cipler = [{**u, "sayi": len(crm_ozet_servis.ulke_suz(grupta, u["id"])), "secili": u["id"] == ulke_id,
               "url": url(ulke="" if u["id"] == ulke_id else u["id"])} for u in b["ulkeler"]]
    gruplar = [{"kod": k, "ad": ad, "ton": ton, "satirlar": s} for k, ad, ton in crm_ozet_servis.GRUPLAR
               if (s := crm_ozet_servis.grup_suz(satirlar, k))]
    return render(request, "core/crm_ozet.html", {
        "gorunum": "bugun", "b": b, "satirlar": satirlar, "gruplar": gruplar, "kartlar": kartlar,
        "ulke_cipleri": [c for c in cipler if c["sayi"] or c["secili"]], "grup": grup, "ulke_id": ulke_id,
        "filtre_temizle_url": url(grup="", ulke=""), "geri_url": reverse("core:crm_ozet") + url(),
    })


def _crm_ulke(request):
    """"Ülke özeti" sekmesi. GET: ulke (id; boş = Tümü; verilmezse oturumdaki son seçim), kapali=1, uyari=<kod>, asama=<id>,
    sirala=adim|son|potansiyel|unvan."""
    if "ulke" in request.GET:                                         # açık seçim (boş = Tümü) oturuma yazılır
        ham = (request.GET.get("ulke") or "").strip()
        ulke_id = int(ham) if ham.isdigit() else None
        request.session["crm_ozet_ulke"] = ulke_id if ulke_id is not None else ""
    else:
        ham = request.session.get("crm_ozet_ulke")
        ulke_id = ham if isinstance(ham, int) else None
    kapali = request.GET.get("kapali") == "1"
    uyari = request.GET.get("uyari") or ""
    uyari = uyari if uyari in crm_ozet_servis.FILTRE_KODLARI else ""
    sirala = request.GET.get("sirala") or "adim"
    sirala = sirala if sirala in crm_ozet_servis.SIRALAMALAR else "adim"
    ham_asama = (request.GET.get("asama") or "").strip()
    asama_id = int(ham_asama) if ham_asama.isdecimal() else None
    o = crm_ozet_servis.ozet(ulke_id, tr_bugun(), kapalilar_dahil=kapali)
    suzulen = crm_ozet_servis.asama_filtrele(crm_ozet_servis.filtrele(o["satirlar"], uyari), asama_id)
    satirlar = crm_ozet_servis.sirala(suzulen, sirala)

    def url(**degisen):
        p = {"ulke": "" if ulke_id is None else ulke_id, "kapali": "1" if kapali else "", "uyari": uyari,
             "asama": "" if asama_id is None else asama_id, "sirala": sirala if sirala != "adim" else ""}
        p.update(degisen)
        p["gorunum"] = "ulke"
        return "?" + urlencode({k: v for k, v in p.items() if v not in ("", None) or k == "ulke"})
    uyari_ad = crm_ozet_servis.UYARI_AD.get(uyari) or {"hafta": "Bu hafta yapılacak", "iki_kanal": "İki kanaldan temas"}.get(uyari, "")
    asama_ad = next((a["etiket"] for a in o["asama_dagilimi"] if a["id"] == asama_id), "Seçili aşama") if asama_id is not None else ""
    # KPI kartı ve aşama rozeti TEK süzgeçtir (biri seçilince diğeri kalkar): üstlerindeki sayı her zaman listelenen satır sayısıyla tutar.
    asama_cipleri = [{**a, "secili": a["id"] == asama_id, "url": url(uyari="", asama="" if a["id"] == asama_id else a["id"])}
                     for a in o["asama_dagilimi"]]
    return render(request, "core/crm_ozet.html", {
        "gorunum": "ulke", "o": o, "satirlar": satirlar, "ulke_id": ulke_id, "kapali": kapali, "uyari": uyari, "sirala": sirala, "asama_id": asama_id,
        "suzgec_ad": " · ".join(x for x in (uyari_ad, asama_ad) if x), "asama_cipleri": asama_cipleri,
        "kpi_url": {k: url(uyari=k if k != "toplam" else "", asama="") for k in ("toplam", "iki_kanal", "hic_temas_yok", "adim_gecmis", "uzun_sessizlik", "hafta")},
        "sirala_url": {k: url(sirala=k if k != "adim" else "") for k in crm_ozet_servis.SIRALAMALAR},
        "filtre_temizle_url": url(uyari="", asama=""),
        "ulke_secili": next((u for u in o["ulkeler"] if u["id"] == ulke_id), None),
    })


@ekran_gerekli("aday_musteriler")
def aday_musteriler(request):
    ara = (request.GET.get("ara") or "").strip()
    # "kaynak" yeni kanonik parametre; eski "kategori" linkleri de çalışır (spec).
    kaynak_id = request.GET.get("kaynak") or request.GET.get("kategori") or ""
    sehir_id = request.GET.get("sehir") or ""
    ulke_id = request.GET.get("ulke") or ""
    tip_secim = request.GET.get("tip") or ""
    potansiyel_secim = request.GET.get("potansiyel") or ""
    asama_secim = request.GET.get("asama") or ""
    takip_secim = request.GET.get("takip") or ""
    eposta_secim = request.GET.get("eposta") or ""
    son_akt_secim = request.GET.get("son_akt") or ""
    cari_secim = request.GET.get("cari") or ""
    sirala = request.GET.get("sirala") or ""
    try:
        boyut = int(request.GET.get("boyut", 50))
    except ValueError:
        boyut = 50
    if boyut not in _ADAY_SAYFA_BOYUTLARI:
        boyut = 50
    bugun = tr_bugun()
    kayitlar = aday_servis.aktif_aday_musteriler()
    if ara:
        buyuk = buyuk_harf_tr(ara)
        # Telefon artık uluslararası INTERNATIONAL biçiminde boşluklu saklanabilir (bkz.
        # core.dogrulama.telefon_normalize) — kullanıcı genelde boşluksuz arar, o yüzden hem
        # arama terimi hem alan boşluksuzlaştırılıp öyle karşılaştırılır (Replace() ek sorgu
        # eklemez, aynı SELECT'e sütun ekler — assertNumQueries etkilenmez).
        ara_duz = ara.replace(" ", "")
        # Yetkili/aktivite eşleşmesi Exists ile — JOIN + distinct YOK (satır çoğalmaz, sorgu
        # sayısı artmaz: aynı SQL ifadesine gömülü korele alt sorgu, bkz. assertNumQueries
        # testi). aciklama TR büyük harfe ÇEVRİLMEDEN saklanır (serbest metin — unvan/adres
        # gibi kimlik alanı değil), o yüzden icontains (mevcut telefon/eposta/web deseniyle
        # aynı) — DB Türkçe collation'a güvenir (bkz. CLAUDE.md); contains+buyuk_harf_tr
        # yalnız YAZARKEN zaten büyük harfe çevrilen alanlarda (unvan/ilgili_kisi/adres) işe
        # yarar.
        yetkili_eslesme = AdayYetkili.objects.filter(
            aday_id=OuterRef("pk"), silindi=False
        ).annotate(_telefon_duz=Replace("telefon", Value(" "), Value(""))).filter(
            Q(ad_soyad__contains=buyuk) | Q(_telefon_duz__icontains=ara_duz)
            | Q(eposta__icontains=ara))
        aktivite_eslesme = AdayAktivite.objects.filter(
            aday_id=OuterRef("pk"), silindi=False, aciklama__icontains=ara)
        kayitlar = kayitlar.annotate(
            _telefon_duz=Replace("telefon", Value(" "), Value("")),
            _telefon_2_duz=Replace("telefon_2", Value(" "), Value(""))
        ).filter(
            Q(unvan__contains=buyuk) | Q(ilgili_kisi__contains=buyuk)
            | Q(_telefon_duz__icontains=ara_duz) | Q(_telefon_2_duz__icontains=ara_duz)
            | Q(eposta__icontains=ara) | Q(eposta_2__icontains=ara)
            | Q(web__icontains=ara) | Q(adres__contains=buyuk)
            | Q(Exists(yetkili_eslesme)) | Q(Exists(aktivite_eslesme)))
    if kaynak_id:
        # Hiyerarşik filtre: üst kaynak seçilince alt kaynaklardaki adaylar da gelir
        # (2 seviye sınırı sayesinde tek OR yeterli — bkz. AdayMusteriKategori).
        kayitlar = kayitlar.filter(
            Q(kategori_id=kaynak_id) | Q(kategori__ust_id=kaynak_id))
    if sehir_id:
        kayitlar = kayitlar.filter(sehir_id=sehir_id)
    if ulke_id:
        kayitlar = kayitlar.filter(ulke_id=ulke_id)
    tip_tanim = _tanim_coz(AdayTipTanim, tip_secim)
    if tip_tanim:
        kayitlar = kayitlar.filter(tip_id=tip_tanim.pk)
    potansiyel_tanim = None
    if potansiyel_secim == "BOS":
        kayitlar = kayitlar.filter(potansiyel__isnull=True)
    else:
        potansiyel_tanim = _tanim_coz(AdayPotansiyelTanim, potansiyel_secim)
        if potansiyel_tanim:
            kayitlar = kayitlar.filter(potansiyel_id=potansiyel_tanim.pk)
    asama_tanim = _tanim_coz(AdayAsamaTanim, asama_secim)
    if asama_tanim:
        kayitlar = kayitlar.filter(asama_id=asama_tanim.pk)
    if takip_secim == "gecmis":
        kayitlar = kayitlar.filter(sonraki_adim_tarihi__lt=bugun)
    elif takip_secim == "bugun":
        kayitlar = kayitlar.filter(sonraki_adim_tarihi=bugun)
    elif takip_secim == "hafta":
        kayitlar = kayitlar.filter(sonraki_adim_tarihi__gte=bugun,
                                   sonraki_adim_tarihi__lte=bugun + datetime.timedelta(days=7))
    elif takip_secim == "planli":
        kayitlar = kayitlar.filter(sonraki_adim_tarihi__isnull=False)
    elif takip_secim == "yok":
        kayitlar = kayitlar.filter(sonraki_adim_tarihi__isnull=True)
    _eposta_dolu_1, _eposta_dolu_2 = ~Q(eposta=""), ~Q(eposta_2="")
    _eposta_gecerli_1 = _eposta_dolu_1 & Q(eposta_gecersiz=False)
    _eposta_gecerli_2 = _eposta_dolu_2 & Q(eposta_2_gecersiz=False)
    if eposta_secim == "gecerli":
        kayitlar = kayitlar.filter(_eposta_gecerli_1 | _eposta_gecerli_2)
    elif eposta_secim == "gecersiz":
        kayitlar = (kayitlar.filter(_eposta_dolu_1 | _eposta_dolu_2)
                    .exclude(_eposta_gecerli_1 | _eposta_gecerli_2))
    elif eposta_secim == "yok":
        kayitlar = kayitlar.filter(eposta="", eposta_2="")
    if cari_secim == "var":
        kayitlar = kayitlar.filter(cari__isnull=False)
    elif cari_secim == "yok":
        kayitlar = kayitlar.filter(cari__isnull=True)

    # Son aktivite (tarih + tür) — korele Subquery (OuterRef), JOIN+GROUP BY YOK: filtre/
    # sıralama/sayım sıradan bir alan gibi çalışır (bkz. ix_aday_aktivite_aday_tarih index'i).
    _son_aktivite_sq = AdayAktivite.objects.filter(
        aday=OuterRef("pk"), silindi=False).order_by("-tarih", "-id")
    kayitlar = kayitlar.annotate(
        son_aktivite_tarihi=Subquery(_son_aktivite_sq.values("tarih")[:1]),
        son_aktivite_turu=Subquery(_son_aktivite_sq.values("tur")[:1]))
    # Liste satırındaki 🟢 WhatsApp hızlı butonu + kanal ikonu: kartın kendi alanları
    # (telefon_whatsapp/telefon_2_whatsapp) YETERLİ değilse yetkililerin WhatsApp işaretli
    # +'lı numaraları da gerekir (buton etiketi için ad_soyad+telefon) — Prefetch ile TEK
    # ek sorgu (satır sayısı kadar çoğalmaz), bkz. assertNumQueries testi.
    kayitlar = kayitlar.prefetch_related(Prefetch(
        "yetkililer",
        queryset=AdayYetkili.objects.filter(silindi=False, whatsapp=True, telefon__startswith="+"),
        to_attr="whatsapp_yetkilileri"))
    _son_akt_30_sinir = bugun - datetime.timedelta(days=29)
    _son_akt_90_sinir = bugun - datetime.timedelta(days=89)
    if son_akt_secim == "30":
        kayitlar = kayitlar.filter(son_aktivite_tarihi__gte=_son_akt_30_sinir)
    elif son_akt_secim == "90":
        kayitlar = kayitlar.filter(son_aktivite_tarihi__gte=_son_akt_90_sinir,
                                   son_aktivite_tarihi__lt=_son_akt_30_sinir)
    elif son_akt_secim == "eski":
        kayitlar = kayitlar.filter(son_aktivite_tarihi__lt=_son_akt_90_sinir)
    elif son_akt_secim == "yok":
        kayitlar = kayitlar.filter(son_aktivite_tarihi__isnull=True)

    # Sekme sayıları: arama + yukarıdaki TÜM filtreler uygulanmış, yalnız sekme kuralı hariç
    # (tek sorgu — Count(filter=) ile 5 koşullu sayım aynı anda).
    filtreli = kayitlar
    sekme_sayilari = filtreli.aggregate(**{
        g: Count("pk", filter=_aday_tab_q(g, bugun)) for g in _ADAY_GORUNUMLER})
    gorunum = request.GET.get("gorunum") or ""
    if gorunum not in _ADAY_GORUNUMLER:
        gorunum = "takip" if sekme_sayilari["takip"] > 0 else "tumu"
    kayitlar = filtreli.filter(_aday_tab_q(gorunum, bugun))
    siralama_ifadeleri = (_ADAY_SIRALAMA_HARITASI[sirala] if sirala in _ADAY_SIRALAMA_HARITASI
                          else _aday_tab_sira(gorunum, takip_secim))
    kayitlar = kayitlar.order_by(*siralama_ifadeleri, "pk")

    gecikmis_sayisi = aday_servis.aktif_aday_musteriler().filter(
        sonraki_adim_tarihi__lt=bugun, cari__isnull=True).count()
    # Filtre seçenekleri yalnız en az bir adayda fiilen kullanılanlardan oluşur (bkz.
    # cariler view'ındaki aynı desen — tüm kategori/lokasyon master verisini değil,
    # sayfadaki gerçek veriyi yansıtır).
    tumu = aday_servis.aktif_aday_musteriler()
    kaynaklar = list(AdayMusteriKategori.objects.filter(
        silindi=False, pk__in=tumu.exclude(kategori=None).values("kategori_id")
    ).order_by("kod"))
    # Tip/Potansiyel/Aşama: kullanılan/kullanılmayan ayrımı yok — sabit tanım tablosu, tümü
    # (aktif de pasif de) filtre seçeneği olarak gösterilir (mevcut veri süzülüyor olabilir).
    tip_secenekleri = [(str(t.pk), t.ad) for t in
                       AdayTipTanim.objects.filter(silindi=False).order_by("sira", "ad")]
    potansiyel_secenekleri = [(str(t.pk), t.ad) for t in
                              AdayPotansiyelTanim.objects.filter(silindi=False)
                              .order_by("sira", "ad")]
    asama_secenekleri = [(str(t.pk), t.ad) for t in
                         AdayAsamaTanim.objects.filter(silindi=False).order_by("sira", "ad")]
    # Şehir seçenekleri Ülke seçilmeden anlamsız (hangi ülkeninkiler gösterilecek?) — Ülke
    # seçilene kadar boş/kilitli, seçilince yalnız o ülkenin (fiilen kullanılan) şehirleri.
    sehirler = list(Sehir.objects.filter(
        silindi=False, ulke_id=ulke_id,
        pk__in=tumu.exclude(sehir=None).values("sehir_id")
    ).order_by("ad")) if ulke_id else []
    ulkeler = list(Ulke.objects.filter(
        silindi=False, pk__in=tumu.exclude(ulke=None).values("ulke_id")
    ).order_by("ad"))

    # --- Aktif filtre çipleri (arama kutusunun altında; ✕ yalnız o parametreyi kaldırır) ---
    cipler = []
    if ara:
        cipler.append({"etiket": f'Arama: "{ara}"', "url": _aday_qs_with(request, ara=None)})
    if kaynak_id:
        # Kaynaklar listesi yalnız FİİLEN kullanılan kayıtlardan oluşur — hiyerarşik filtre
        # yüzünden bir ÜST kaynak yalnızca alt kaynaklar üzerinden "kullanımda" olabilir,
        # bu yüzden çip etiketi ayrı (kullanım şartsız) bir sorguyla çözülür.
        kat = AdayMusteriKategori.objects.filter(pk=kaynak_id, silindi=False).first()
        cipler.append({"etiket": f"Kaynak: {kat.ad if kat else kaynak_id}",
                       "url": _aday_qs_with(request, kaynak=None, kategori=None)})
    if ulke_id:
        u = next((x for x in ulkeler if str(x.pk) == ulke_id), None)
        cipler.append({"etiket": f"Ülke: {u.ad if u else ulke_id}",
                       "url": _aday_qs_with(request, ulke=None)})
    if sehir_id:
        s = next((x for x in sehirler if str(x.pk) == sehir_id), None)
        cipler.append({"etiket": f"Şehir: {s.ad if s else sehir_id}",
                       "url": _aday_qs_with(request, sehir=None)})
    if tip_tanim:
        cipler.append({"etiket": f"Tip: {tip_tanim.ad}",
                       "url": _aday_qs_with(request, tip=None)})
    if potansiyel_secim == "BOS":
        cipler.append({"etiket": "Potansiyel: Belirlenmedi",
                       "url": _aday_qs_with(request, potansiyel=None)})
    elif potansiyel_tanim:
        cipler.append({"etiket": f"Potansiyel: {potansiyel_tanim.ad}",
                       "url": _aday_qs_with(request, potansiyel=None)})
    if asama_tanim:
        cipler.append({"etiket": f"Aşama: {asama_tanim.ad}",
                       "url": _aday_qs_with(request, asama=None)})
    if takip_secim in _ADAY_TAKIP_ETIKET:
        cipler.append({"etiket": f"Takip: {_ADAY_TAKIP_ETIKET[takip_secim]}",
                       "url": _aday_qs_with(request, takip=None)})
    if eposta_secim in _ADAY_EPOSTA_ETIKET:
        cipler.append({"etiket": f"E-posta: {_ADAY_EPOSTA_ETIKET[eposta_secim]}",
                       "url": _aday_qs_with(request, eposta=None)})
    if son_akt_secim in _ADAY_SON_AKT_ETIKET:
        cipler.append({"etiket": f"Son aktivite: {_ADAY_SON_AKT_ETIKET[son_akt_secim]}",
                       "url": _aday_qs_with(request, son_akt=None)})
    if cari_secim in _ADAY_CARI_ETIKET:
        cipler.append({"etiket": f"Cari durumu: {_ADAY_CARI_ETIKET[cari_secim]}",
                       "url": _aday_qs_with(request, cari=None)})
    aktif_filtre_sayisi = sum(1 for x in (
        kaynak_id, ulke_id, sehir_id, tip_secim, potansiyel_secim, asama_secim,
        takip_secim, eposta_secim, son_akt_secim, cari_secim) if x)

    # sirala TAŞINMAZ: sekmeye geçince o sekmenin kendi varsayılan sıralaması uygulanır
    # (kullanıcı önceki sekmede elle bir sıralama seçmiş olsa bile).
    sekmeler = [{"kod": g, "sayi": sekme_sayilari[g],
                "url": _aday_qs_with(request, gorunum=g, sirala=None),
                "aktif": g == gorunum} for g in _ADAY_GORUNUMLER]
    siralama_baglar = {
        "unvan": _aday_siralama_baglantisi(request, sirala, "unvan"),
        "sonraki": _aday_siralama_baglantisi(request, sirala, "sonraki"),
        "son_akt": _aday_siralama_baglantisi(request, sirala, "son_akt"),
        "potansiyel": _aday_siralama_baglantisi(request, sirala, "potansiyel", tersi_var=False),
    }

    sayfa = Paginator(kayitlar, boyut).get_page(request.GET.get("sayfa"))
    for a in sayfa:
        a.whatsapp_secenekleri = _whatsapp_secenekleri(a)
    sabit_qs = request.GET.copy()
    sabit_qs.pop("sayfa", None)
    return render(request, "core/aday_musteri_listesi.html", {
        "kayitlar": sayfa, "ara": ara, "secili_kaynak": kaynak_id,
        "secili_sehir": sehir_id, "secili_ulke": ulke_id, "boyut": boyut,
        "sayfa_boyutlari": _ADAY_SAYFA_BOYUTLARI, "kaynaklar": kaynaklar,
        "sehirler": sehirler, "ulkeler": ulkeler,
        "tip_secenekleri": tip_secenekleri,
        "secili_tip": str(tip_tanim.pk) if tip_tanim else "",
        "potansiyel_secenekleri": potansiyel_secenekleri,
        "secili_potansiyel": ("BOS" if potansiyel_secim == "BOS"
                              else (str(potansiyel_tanim.pk) if potansiyel_tanim else "")),
        "asama_secenekleri": asama_secenekleri,
        "secili_asama": str(asama_tanim.pk) if asama_tanim else "",
        "secili_takip": takip_secim, "secili_eposta": eposta_secim,
        "secili_son_akt": son_akt_secim, "secili_cari": cari_secim, "secili_sirala": sirala,
        "siralama_secenekleri": _ADAY_SIRALAMA_SECENEKLERI, "siralama_baglar": siralama_baglar,
        "gecikmis_sayisi": gecikmis_sayisi,
        "gecikmis_url": _aday_qs_with(request, gorunum="takip", takip="gecmis", sirala=None),
        "sekmeler": sekmeler, "gorunum": gorunum,
        "tumu_url": _aday_qs_with(request, gorunum="tumu", sirala=None),
        "cipler": cipler, "aktif_filtre_sayisi": aktif_filtre_sayisi,
        "sabit_qs": sabit_qs.urlencode(),
        "liste_url": request.get_full_path(),
        "bugun_iso": bugun.isoformat(),
        "aktivite_tur_secenekleri": AdayAktivite.Tur.choices})


def _aday_form_varsayilanlar():
    """Yeni aday formunun tip/aşama varsayılanı — eski sabit AdayTip.ADAY/AdayAsama.YENI
    yerine tanım tablosundaki sistem_kodu ile bulunur (bulunamazsa aktif ilk kayıt)."""
    tip0 = (AdayTipTanim.objects.filter(silindi=False, aktif=True, sistem_kodu="ADAY").first()
            or AdayTipTanim.objects.filter(silindi=False, aktif=True).order_by("sira").first())
    asama0 = (AdayAsamaTanim.objects.filter(
                silindi=False, aktif=True, rol=AdayAsamaTanim.Rol.BASLANGIC).first())
    return {"para_birimi": "TRY", "tip": tip0, "asama": asama0}


@ekran_gerekli("aday_musteriler")
def aday_musteri_ekle(request):
    eslesmeler = None
    if request.method == "POST":
        form = AdayMusteriForm(request.POST)
        if form.is_valid():
            try:
                aday = aday_servis.aday_musteri_olustur(
                    **_aday_form_kw(form.cleaned_data), kullanici=request.user)
            except aday_servis.MukerrerKayitBulunduHatasi as e:
                eslesmeler = e.eslesmeler
            except aday_servis.AdayHatasi as e:
                form.add_error(None, str(e))
            else:
                for uyari in getattr(aday, "telefon_uyarilari", []):
                    messages.error(request, uyari)
                messages.success(request, f"Aday müşteri eklendi: {aday.unvan}")
                return redirect("core:aday_musteri_detay", pk=aday.pk)
    else:
        form = AdayMusteriForm(initial=_aday_form_varsayilanlar())
    return render(request, "core/aday_musteri_form.html",
                  {"form": form, "baslik": "Yeni Aday Müşteri", "eslesmeler": eslesmeler})


@ekran_gerekli("aday_musteriler")
def aday_musteri_duzenle(request, pk):
    aday = get_object_or_404(AdayMusteri, pk=pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, aday)
    if engel:
        return engel
    eslesmeler = None
    if request.method == "POST":
        form = AdayMusteriForm(request.POST, duzenlenen_aday=aday)
        if form.is_valid():
            try:
                guncellenen = aday_servis.aday_musteri_guncelle(
                    aday, **_aday_form_kw(form.cleaned_data), kullanici=request.user)
            except aday_servis.MukerrerKayitBulunduHatasi as e:
                eslesmeler = e.eslesmeler
            except aday_servis.AdayHatasi as e:
                form.add_error(None, str(e))
            else:
                for uyari in getattr(guncellenen, "telefon_uyarilari", []):
                    messages.error(request, uyari)
                messages.success(request, "Aday müşteri güncellendi.")
                return redirect("core:aday_musteri_detay", pk=aday.pk)
    else:
        form = AdayMusteriForm(duzenlenen_aday=aday, initial={
            "unvan": aday.unvan, "ilgili_kisi": aday.ilgili_kisi, "telefon": aday.telefon,
            "telefon_whatsapp": aday.telefon_whatsapp,
            "telefon_2": aday.telefon_2, "telefon_2_whatsapp": aday.telefon_2_whatsapp,
            "eposta": aday.eposta, "eposta_2": aday.eposta_2,
            "eposta_gecersiz": aday.eposta_gecersiz, "eposta_2_gecersiz": aday.eposta_2_gecersiz,
            "web": aday.web,
            "ulke": aday.ulke_id, "sehir": aday.sehir_id, "adres": aday.adres,
            "kategori": aday.kategori_id, "para_birimi": aday.para_birimi,
            "iskonto_yuzdesi": aday.iskonto_yuzdesi,
            "tip": aday.tip_id, "potansiyel": aday.potansiyel_id, "asama": aday.asama_id,
            "kapanis_nedeni": aday.kapanis_nedeni,
            "sonraki_adim": aday.sonraki_adim, "sonraki_adim_tarihi": aday.sonraki_adim_tarihi})
    return render(request, "core/aday_musteri_form.html", {
        "form": form, "baslik": "Aday Müşteri Düzenle", "duzenlenen": aday,
        "eslesmeler": eslesmeler})


@ekran_gerekli("aday_musteriler")
def aday_musteri_detay(request, pk):
    aday = get_object_or_404(
        AdayMusteri.objects.select_related(
            "ulke", "sehir", "kategori", "cari", "tip", "potansiyel", "asama"),
        pk=pk, silindi=False)
    return render(request, "core/aday_musteri_detay.html", {
        "aday": aday, "aktiviteler": aday_servis.aktif_aday_aktiviteleri(aday),
        "yetkililer": aday_servis.aktif_aday_yetkilileri(aday)})


@ekran_gerekli("aday_musteriler")
def aday_musteri_sil(request, pk):
    aday = get_object_or_404(AdayMusteri, pk=pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, aday)
    if engel:
        return engel
    if request.method == "POST":
        aday_servis.aday_musteri_sil(aday, kullanici=request.user)
        messages.success(request, f"Aday müşteri silindi: {aday.unvan}")
    return redirect("core:aday_musteriler")


@ekran_gerekli("aday_musteriler")
def aday_cariye_donustur(request, pk):
    aday = get_object_or_404(AdayMusteri, pk=pk, silindi=False)
    if aday.cari_id:
        messages.info(request, "Bu aday zaten bir cariye dönüştürülmüş.")
        return redirect("core:cari_detay", pk=aday.cari_id)

    engel = aday_donustur_servis.donusturme_engeli_var_mi(aday)
    if engel:
        messages.error(request, engel)
        return render(request, "core/aday_cariye_donustur.html",
                      {"aday": aday, "engel": engel})

    mod = request.POST.get("mod") or request.GET.get("mod") or "A"
    if request.method == "POST" and mod == "A":
        form_a = AdayCariyeYeniCariForm(request.POST)
        form_b = AdayCariyeMevcutCariForm()
        if form_a.is_valid():
            try:
                cari = aday_donustur_servis.yeni_cari_ac(
                    aday, kullanici=request.user, **_cari_form_kw(form_a.cleaned_data))
                messages.success(request, f"Cariye dönüştürüldü: {cari.kod} — {cari.unvan}")
                return redirect("core:cari_detay", pk=cari.pk)
            except (aday_donustur_servis.AdayDonusturHatasi, cari_servis.CariHatasi) as e:
                form_a.add_error(None, str(e))
    elif request.method == "POST" and mod == "B":
        form_a = AdayCariyeYeniCariForm(initial=aday_donustur_servis.yeni_cari_baslangic_degerleri(aday))
        form_b = AdayCariyeMevcutCariForm(request.POST)
        if form_b.is_valid():
            try:
                cari = aday_donustur_servis.mevcut_cariye_bagla(
                    aday, form_b.cleaned_data["cari"], kullanici=request.user)
                messages.success(request, f"Cariye bağlandı: {cari.kod} — {cari.unvan}")
                return redirect("core:cari_detay", pk=cari.pk)
            except aday_donustur_servis.AdayDonusturHatasi as e:
                form_b.add_error(None, str(e))
    else:
        form_a = AdayCariyeYeniCariForm(
            initial=aday_donustur_servis.yeni_cari_baslangic_degerleri(aday))
        form_b = AdayCariyeMevcutCariForm()

    onizleme = None
    onizleme_cari_id = request.GET.get("mevcut_cari") or ""
    if onizleme_cari_id:
        secili_cari = Cari.objects.filter(pk=onizleme_cari_id, silindi=False).first()
        if secili_cari:
            alanlar = aday_donustur_servis.doldurulacak_alanlar(aday, secili_cari)
            etiketler = [v for k, v in {
                "telefon": "Telefon", "telefon_2": "Telefon 2", "eposta": "E-posta",
                "web": "Web", "adres": "Adres", "ilgili_kisi": "İlgili Kişi"}.items()
                if k in alanlar]
            onizleme = {"cari": secili_cari, "etiketler": etiketler}
            mod = "B"
            form_b.fields["cari"].initial = secili_cari.pk

    eslesmeler = aday_donustur_servis.eslesen_cariler(aday)
    return render(request, "core/aday_cariye_donustur.html", {
        "aday": aday, "form_a": form_a, "form_b": form_b, "mod": mod,
        "eslesmeler": eslesmeler, "onizleme": onizleme})


# --- Aday yetkilileri (CariYetkili ile birebir aynı desen) --------------------
@ekran_gerekli("aday_musteriler")
def aday_yetkili_ekle(request, aday_pk):
    aday = get_object_or_404(AdayMusteri, pk=aday_pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, aday)
    if engel:
        return engel
    if request.method == "POST":
        form = AdayYetkiliForm(request.POST)
        if form.is_valid():
            y = aday_servis.aday_yetkili_ekle(aday, **form.cleaned_data, kullanici=request.user)
            for uyari in getattr(y, "telefon_uyarilari", []):
                messages.error(request, uyari)
            messages.success(request, "Yetkili kişi eklendi.")
            return redirect("core:aday_musteri_detay", pk=aday.pk)
    else:
        form = AdayYetkiliForm()
    return render(request, "core/aday_yetkili_form.html",
                  {"form": form, "baslik": "Yeni Yetkili Kişi", "aday": aday})


@ekran_gerekli("aday_musteriler")
def aday_yetkili_duzenle(request, pk):
    yetkili = get_object_or_404(AdayYetkili.objects.select_related("aday"), pk=pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, yetkili.aday)
    if engel:
        return engel
    if request.method == "POST":
        form = AdayYetkiliForm(request.POST)
        if form.is_valid():
            g = aday_servis.aday_yetkili_guncelle(
                yetkili, **form.cleaned_data, kullanici=request.user)
            for uyari in getattr(g, "telefon_uyarilari", []):
                messages.error(request, uyari)
            messages.success(request, "Yetkili kişi güncellendi.")
            return redirect("core:aday_musteri_detay", pk=yetkili.aday_id)
    else:
        form = AdayYetkiliForm(initial={
            "ad_soyad": yetkili.ad_soyad, "unvan": yetkili.unvan, "telefon": yetkili.telefon,
            "whatsapp": yetkili.whatsapp, "eposta": yetkili.eposta, "notlar": yetkili.notlar})
    return render(request, "core/aday_yetkili_form.html",
                  {"form": form, "baslik": "Yetkili Kişi Düzenle", "aday": yetkili.aday})


@ekran_gerekli("aday_musteriler")
def aday_yetkili_sil(request, pk):
    yetkili = get_object_or_404(AdayYetkili.objects.select_related("aday"), pk=pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, yetkili.aday)
    if engel:
        return engel
    if request.method == "POST":
        aday_servis.aday_yetkili_sil(yetkili, kullanici=request.user)
        messages.success(request, "Yetkili kişi silindi.")
    return redirect("core:aday_musteri_detay", pk=yetkili.aday_id)


def _aday_aktivite_ekleri_kaydet(request, aktivite, dosyalar):
    for f in dosyalar:
        try:
            aday_servis.aday_aktivite_ek_ekle(aktivite, dosya=f, kullanici=request.user)
        except aday_servis.AdayHatasi as e:
            messages.warning(request, str(e))


@ekran_gerekli("aday_musteriler")
def aday_aktivite_ekle(request, aday_pk):
    aday = get_object_or_404(AdayMusteri, pk=aday_pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, aday)
    if engel:
        return engel
    if request.method == "POST":
        form = AdayAktiviteForm(request.POST)
        if form.is_valid():
            try:
                aktivite = aday_servis.aday_aktivite_ekle(
                    aday, **form.cleaned_data, sonraki_adim_guncelle=True, kullanici=request.user)
                _aday_aktivite_ekleri_kaydet(request, aktivite, request.FILES.getlist("dosyalar"))
                messages.success(request, f"Aktivite eklendi — {aday.unvan}.")
                # Liste satırındaki hızlı "+ Aktivite" penceresi buraya ?next=<liste url>#aday-
                # <id> ile POST eder — geçerliyse (açık yönlendirme koruması) oraya dönülür,
                # aksi halde (tam sayfa formu) her zamanki gibi aday detayına.
                sonraki = request.POST.get("next") or request.GET.get("next")
                if sonraki and url_has_allowed_host_and_scheme(
                        sonraki, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
                    return redirect(sonraki)
                return redirect("core:aday_musteri_detay", pk=aday.pk)
            except aday_servis.AdayHatasi as e:
                form.add_error(None, str(e))
    else:
        # Form adayın MEVCUT sonraki adımıyla dolu açılır (spec) — aktivitenin kendisi
        # yeni olduğu için tarih/tür/açıklama boş kalır.
        form = AdayAktiviteForm(initial={
            "sonraki_adim": aday.sonraki_adim, "sonraki_adim_tarihi": aday.sonraki_adim_tarihi})
    return render(request, "core/aday_aktivite_form.html",
                  {"form": form, "baslik": "Yeni Aktivite", "aday": aday})


@ekran_gerekli("aday_musteriler")
@require_POST
def aday_ertele(request, pk):
    """CRM Özeti "Ertele" (paneldeki tek yazma işlemi): POST gun ∈ {1, 3, 7}. Yetki aday düzenleme ile aynı (cariye dönüşmüş aday salt okunur)."""
    aday = get_object_or_404(AdayMusteri, pk=pk, silindi=False)
    gun = request.POST.get("gun") or ""
    if gun not in {str(g) for g in aday_servis.ERTELEME_GUNLERI}:
        return HttpResponseBadRequest("Geçersiz erteleme süresi.")
    engel = _aday_duzenlenebilir_kontrol(request, aday)
    if engel:
        return engel
    try:
        yeni = aday_servis.aday_takip_ertele(aday, int(gun), bugun=tr_bugun(), kullanici=request.user)
        messages.success(request, f"Takip ertelendi — {aday.unvan}: {yeni:%d.%m.%Y}.")
    except aday_servis.AdayHatasi as e:
        messages.error(request, str(e))
    sonraki = request.POST.get("next")
    if sonraki and url_has_allowed_host_and_scheme(sonraki, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(sonraki)
    return redirect(reverse("core:crm_ozet") + "?gorunum=bugun")


@ekran_gerekli("aday_musteriler")
def aday_aktivite_duzenle(request, pk):
    aktivite = get_object_or_404(AdayAktivite.objects.select_related("aday"), pk=pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, aktivite.aday)
    if engel:
        return engel
    if request.method == "POST":
        form = AdayAktiviteForm(request.POST)
        if form.is_valid():
            try:
                aday_servis.aday_aktivite_guncelle(
                    aktivite, **form.cleaned_data, sonraki_adim_guncelle=True,
                    kullanici=request.user)
                _aday_aktivite_ekleri_kaydet(request, aktivite, request.FILES.getlist("dosyalar"))
                messages.success(request, "Aktivite güncellendi.")
                return redirect("core:aday_musteri_detay", pk=aktivite.aday_id)
            except aday_servis.AdayHatasi as e:
                form.add_error(None, str(e))
    else:
        form = AdayAktiviteForm(initial={
            "tarih": aktivite.tarih, "tur": aktivite.tur, "aciklama": aktivite.aciklama,
            "sonraki_adim": aktivite.aday.sonraki_adim,
            "sonraki_adim_tarihi": aktivite.aday.sonraki_adim_tarihi})
    return render(request, "core/aday_aktivite_form.html", {
        "form": form, "baslik": "Aktivite Düzenle", "aday": aktivite.aday,
        "aktivite": aktivite, "ekler": aktivite.ekler.filter(silindi=False)})


@ekran_gerekli("aday_musteriler")
def aday_aktivite_sil(request, pk):
    aktivite = get_object_or_404(AdayAktivite.objects.select_related("aday"), pk=pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, aktivite.aday)
    if engel:
        return engel
    if request.method == "POST":
        aday_servis.aday_aktivite_sil(aktivite, kullanici=request.user)
        messages.success(request, "Aktivite silindi.")
    return redirect("core:aday_musteri_detay", pk=aktivite.aday_id)


@ekran_gerekli("aday_musteriler")
def aday_aktivite_ek_sil(request, pk):
    ek = get_object_or_404(
        AdayAktiviteEk.objects.select_related("aktivite__aday"), pk=pk, silindi=False)
    engel = _aday_duzenlenebilir_kontrol(request, ek.aktivite.aday)
    if engel:
        return engel
    if request.method == "POST":
        aday_servis.aday_aktivite_ek_sil(ek, kullanici=request.user)
        messages.success(request, "Dosya silindi.")
    return redirect("core:aday_aktivite_duzenle", pk=ek.aktivite_id)


@never_cache
@ekran_gerekli("aday_musteriler")
def aday_ek_indir(request, pk):
    """Aday aktivite ekini (özel depoda) yetkili görünümden sunar — /media/ üzerinden DEĞİL."""
    ek = get_object_or_404(
        AdayAktiviteEk, pk=pk, silindi=False, aktivite__silindi=False,
        aktivite__aday__silindi=False)
    return _ozel_dosya_yanit(ek.dosya, ek.orijinal_ad)


# --- AYARLAR > Üretim Ayarları (E-6 varyantlı planlama anahtarı; docs/varyant_kararlari.md) ---
@yonetici_gerekli
def uretim_ayarlari(request):
    """"Varyantlı planlama" anahtarı (varsayılan KAPALI): kapalıyken planlama/ÜS/istasyon emri kart bazında (bugünkü motor) ve özel varyantlı
    siparişten ÜS açılmaz; açıkken plan (stok, varyant) düğümleriyle kurulur (lazer markalama emirleri, TAŞI/SABİT girdiler)."""
    from core.forms import UretimAyariForm
    if request.method == "POST":
        form = UretimAyariForm(request.POST)
        if form.is_valid():
            planlama_varyant_servis.anahtar_ayarla(form.cleaned_data["varyantli_planlama"], kullanici=request.user)
            messages.success(request, "Üretim ayarları kaydedildi: varyantlı planlama "
                             + ("AÇIK." if form.cleaned_data["varyantli_planlama"] else "KAPALI."))
            return redirect("core:uretim_ayarlari")
    else:
        form = UretimAyariForm(initial={"varyantli_planlama": planlama_varyant_servis.acik()})
    return render(request, "core/uretim_ayarlari.html", {"form": form, "acik": planlama_varyant_servis.acik()})


# --- AYARLAR > Varyantlar (docs/varyant_kararlari.md) ------------------------
@yonetici_gerekli
def varyantlar(request):
    from core.services import varyant as varyant_servis
    return render(request, "core/varyant_listesi.html", {"varyantlar": varyant_servis.aktif_varyantlar()})


def _varyant_form_kaydet(request, form, v=None):
    from core.services import varyant as varyant_servis
    cd = form.cleaned_data
    kw = dict(kod=cd["kod"], ad=cd["ad"], ad_en=cd.get("ad_en", ""), sira=cd["sira"], aktif=cd.get("aktif", True),
              varsayilan=cd.get("varsayilan", False), kullanici=request.user)
    return varyant_servis.varyant_olustur(**kw) if v is None else varyant_servis.varyant_guncelle(v, **kw)


@yonetici_gerekli
def varyant_ekle(request):
    from core.services import varyant as varyant_servis
    if request.method == "POST":
        form = VaryantForm(request.POST)
        if form.is_valid():
            try:
                _varyant_form_kaydet(request, form)
                messages.success(request, "Varyant eklendi.")
                return redirect("core:varyantlar")
            except varyant_servis.VaryantHatasi as e:
                form.add_error(None, str(e))
    else:
        form = VaryantForm()
    return render(request, "core/varyant_form.html", {"form": form, "form_baslik": "Yeni Varyant"})


@yonetici_gerekli
def varyant_duzenle(request, pk):
    from core.services import varyant as varyant_servis
    v = get_object_or_404(Varyant, pk=pk, silindi=False)
    if request.method == "POST":
        form = VaryantForm(request.POST)
        if form.is_valid():
            try:
                _varyant_form_kaydet(request, form, v)
                messages.success(request, "Varyant güncellendi.")
                return redirect("core:varyantlar")
            except varyant_servis.VaryantHatasi as e:
                form.add_error(None, str(e))
    else:
        form = VaryantForm(initial={"kod": v.kod, "ad": v.ad, "ad_en": v.ad_en, "sira": v.sira, "aktif": v.aktif,
                                    "varsayilan": v.varsayilan})
    return render(request, "core/varyant_form.html", {"form": form, "form_baslik": "Varyant Düzenle", "duzenlenen": v})


@yonetici_gerekli
def varyant_varsayilan_yap(request, pk):
    from core.services import varyant as varyant_servis
    v = get_object_or_404(Varyant, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            varyant_servis.varyant_varsayilan_yap(v, kullanici=request.user)
            messages.success(request, f"Varsayılan varyant: {v.kod}")
        except varyant_servis.VaryantHatasi as e:
            messages.error(request, str(e))
    return redirect("core:varyantlar")


@yonetici_gerekli
def varyant_sil(request, pk):
    from core.services import varyant as varyant_servis
    v = get_object_or_404(Varyant, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            varyant_servis.varyant_sil(v, kullanici=request.user)
            messages.success(request, "Varyant silindi.")
        except varyant_servis.VaryantHatasi as e:
            messages.error(request, str(e))
    return redirect("core:varyantlar")


@login_required
def varyant_hizli_ekle(request):
    """Proforma/teklif/sipariş satırındaki "+ yeni varyant" (E-4): POST kod[, ad] → JSON {pk, kod}; hata → {hata}. Yönetici ekranı
    gerekmez (kullanıcı o anda değer ekleyebilsin — karar 4); kod büyük harf + benzersiz serviste."""
    if request.method != "POST":
        return JsonResponse({"hata": "POST gerekli."}, status=405)
    kod = (request.POST.get("kod") or "").strip()
    ad = (request.POST.get("ad") or kod).strip()
    try:
        v = varyant_servis.varyant_olustur(kod=kod, ad=ad, sira=100, kullanici=request.user)
    except varyant_servis.VaryantHatasi as e:
        return JsonResponse({"hata": str(e)}, status=400)
    return JsonResponse({"pk": v.pk, "kod": v.kod})


# --- AYARLAR > Tanım Listeleri (KDV / Tevkifat oranları) --------------------
def _hesap_kodu(cd, alan="hesap"):
    h = cd.get(alan)
    return h.hesap_kodu if h else ""


@yonetici_gerekli
def tanim_listeleri(request):
    return render(request, "core/tanim_listeleri.html")


@yonetici_gerekli
def kdv_oranlari(request):
    return render(request, "core/kdv_orani_listesi.html",
                  {"kdvler": tanim_servis.aktif_kdv_oranlari()})


@yonetici_gerekli
def kdv_orani_ekle(request):
    if request.method == "POST":
        form = KdvOraniForm(request.POST)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                tanim_servis.kdv_orani_olustur(
                    aciklama=cd["aciklama"], oran=cd["oran"], sira=cd["sira"],
                    hesap_borc_kodu=_hesap_kodu(cd, "hesap_borc"),
                    hesap_alacak_kodu=_hesap_kodu(cd, "hesap_alacak"),
                    kullanici=request.user)
                messages.success(request, "KDV oranı eklendi.")
                return redirect("core:kdv_oranlari")
            except tanim_servis.TanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KdvOraniForm()
    return render(request, "core/kdv_orani_form.html",
                  {"form": form, "baslik": "Yeni KDV Oranı"})


@yonetici_gerekli
def kdv_orani_duzenle(request, pk):
    k = get_object_or_404(KdvOrani, pk=pk, silindi=False)
    if request.method == "POST":
        form = KdvOraniForm(request.POST)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                tanim_servis.kdv_orani_guncelle(
                    k, aciklama=cd["aciklama"], oran=cd["oran"], sira=cd["sira"],
                    hesap_borc_kodu=_hesap_kodu(cd, "hesap_borc"),
                    hesap_alacak_kodu=_hesap_kodu(cd, "hesap_alacak"),
                    kullanici=request.user)
                messages.success(request, "KDV oranı güncellendi.")
                return redirect("core:kdv_oranlari")
            except tanim_servis.TanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = KdvOraniForm(initial={"aciklama": k.aciklama, "oran": k.oran,
                                     "sira": k.sira, "hesap_borc": k.hesap_borc_id,
                                     "hesap_alacak": k.hesap_alacak_id})
    return render(request, "core/kdv_orani_form.html",
                  {"form": form, "baslik": "KDV Oranı Düzenle", "duzenlenen": k})


@yonetici_gerekli
def kdv_orani_sil(request, pk):
    k = get_object_or_404(KdvOrani, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            tanim_servis.kdv_orani_sil(k, kullanici=request.user)
            messages.success(request, "KDV oranı silindi.")
        except tanim_servis.TanimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:kdv_oranlari")


# Tanım seçenekleri (Yükleme Şekli / Ödeme Koşulu / Yükleme Tipi) — tek model, kategoriye göre
# parametreli ortak view'lar (kdv_orani_* kalıbı). slug -> (kategori, başlık, emoji).
_SECENEK_KATEGORI = {
    "yukleme-sekli": (TanimSecenegi.Kategori.YUKLEME_SEKLI, "Yükleme Şekli", "🚢"),
    "odeme-kosulu": (TanimSecenegi.Kategori.ODEME_KOSULU, "Ödeme Koşulları", "💳"),
    "yukleme-tipi": (TanimSecenegi.Kategori.YUKLEME_TIPI, "Yükleme Tipi", "🚚"),
    "teslim-suresi": (TanimSecenegi.Kategori.TESLIM_SURESI, "Teslim Süresi", "🕒"),
}


def _secenek_kategori(slug):
    if slug not in _SECENEK_KATEGORI:
        raise Http404
    return _SECENEK_KATEGORI[slug]


def _secenek_ctx(slug, **ek):
    kategori, baslik, emoji = _secenek_kategori(slug)
    return {"slug": slug, "kategori": kategori, "baslik": baslik, "emoji": emoji,
            "kod_var": kategori == TanimSecenegi.Kategori.YUKLEME_TIPI, **ek}


@yonetici_gerekli
def secenek_listesi(request, slug):
    kategori, _, _ = _secenek_kategori(slug)
    return render(request, "core/tanim_secenek_listesi.html",
                  _secenek_ctx(slug, secenekler=tanim_servis.aktif_secenekler(kategori)))


@yonetici_gerekli
def secenek_ekle(request, slug):
    kategori, baslik, _ = _secenek_kategori(slug)
    if request.method == "POST":
        form = TanimSecenegiForm(request.POST, kategori=kategori)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                tanim_servis.secenek_olustur(
                    kategori, ad=cd["ad"], kod=cd.get("kod", ""), ad_en=cd.get("ad_en", ""),
                    sira=cd["sira"], varsayilan=cd["varsayilan"], kullanici=request.user)
                messages.success(request, f"{baslik} eklendi.")
                return redirect("core:secenek_listesi", slug=slug)
            except tanim_servis.TanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = TanimSecenegiForm(kategori=kategori)
    return render(request, "core/tanim_secenek_form.html",
                  _secenek_ctx(slug, form=form, form_baslik=f"Yeni {baslik}"))


@yonetici_gerekli
def secenek_duzenle(request, slug, pk):
    kategori, baslik, _ = _secenek_kategori(slug)
    s = get_object_or_404(TanimSecenegi, pk=pk, silindi=False, kategori=kategori)
    if request.method == "POST":
        form = TanimSecenegiForm(request.POST, kategori=kategori)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                tanim_servis.secenek_guncelle(
                    s, ad=cd["ad"], kod=cd.get("kod", ""), ad_en=cd.get("ad_en", ""),
                    sira=cd["sira"], varsayilan=cd["varsayilan"], kullanici=request.user)
                messages.success(request, f"{baslik} güncellendi.")
                return redirect("core:secenek_listesi", slug=slug)
            except tanim_servis.TanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = TanimSecenegiForm(kategori=kategori, initial={
            "ad": s.ad, "kod": s.kod, "ad_en": s.ad_en, "sira": s.sira,
            "varsayilan": s.varsayilan})
    return render(request, "core/tanim_secenek_form.html",
                  _secenek_ctx(slug, form=form, form_baslik=f"{baslik} Düzenle", duzenlenen=s))


@yonetici_gerekli
def secenek_varsayilan_ayarla(request, slug, pk):
    """Tanım listesi ekranındaki satır içi 'Varsayılan' checkbox'ı — tam form açmadan tek
    alanı değiştirir (kural 2). POST'ta checkbox işaretliyse True, yoksa False gelir."""
    kategori, baslik, _ = _secenek_kategori(slug)
    s = get_object_or_404(TanimSecenegi, pk=pk, silindi=False, kategori=kategori)
    if request.method == "POST":
        varsayilan = request.POST.get("varsayilan") == "1"
        try:
            tanim_servis.secenek_varsayilan_ayarla(s, varsayilan, kullanici=request.user)
            messages.success(
                request,
                f"{s.ad} varsayılan yapıldı." if varsayilan else f"{s.ad} varsayılan olmaktan çıkarıldı.")
        except tanim_servis.TanimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:secenek_listesi", slug=slug)


@yonetici_gerekli
def secenek_sil(request, slug, pk):
    kategori, baslik, _ = _secenek_kategori(slug)
    s = get_object_or_404(TanimSecenegi, pk=pk, silindi=False, kategori=kategori)
    if request.method == "POST":
        try:
            tanim_servis.secenek_sil(s, kullanici=request.user)
            messages.success(request, f"{baslik} silindi.")
        except tanim_servis.TanimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:secenek_listesi", slug=slug)


@yonetici_gerekli
def tevkifat_oranlari(request):
    return render(request, "core/tevkifat_orani_listesi.html",
                  {"tevkifatlar": tanim_servis.aktif_tevkifat_oranlari()})


@yonetici_gerekli
def tevkifat_orani_ekle(request):
    if request.method == "POST":
        form = TevkifatOraniForm(request.POST)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                tanim_servis.tevkifat_orani_olustur(
                    kod=cd["kod"], pay=cd["pay"], payda=cd["payda"],
                    aciklama=cd["aciklama"], hesap_kodu=_hesap_kodu(cd),
                    kullanici=request.user)
                messages.success(request, "Tevkifat oranı eklendi.")
                return redirect("core:tevkifat_oranlari")
            except tanim_servis.TanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = TevkifatOraniForm()
    return render(request, "core/tevkifat_orani_form.html",
                  {"form": form, "baslik": "Yeni Tevkifat Oranı"})


@yonetici_gerekli
def tevkifat_orani_duzenle(request, pk):
    t = get_object_or_404(TevkifatOrani, pk=pk, silindi=False)
    if request.method == "POST":
        form = TevkifatOraniForm(request.POST)
        if form.is_valid():
            try:
                cd = form.cleaned_data
                tanim_servis.tevkifat_orani_guncelle(
                    t, kod=cd["kod"], pay=cd["pay"], payda=cd["payda"],
                    aciklama=cd["aciklama"], hesap_kodu=_hesap_kodu(cd),
                    kullanici=request.user)
                messages.success(request, "Tevkifat oranı güncellendi.")
                return redirect("core:tevkifat_oranlari")
            except tanim_servis.TanimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = TevkifatOraniForm(initial={"kod": t.kod, "pay": t.pay, "payda": t.payda,
                                          "aciklama": t.aciklama, "hesap": t.hesap_id})
    return render(request, "core/tevkifat_orani_form.html",
                  {"form": form, "baslik": "Tevkifat Oranı Düzenle", "duzenlenen": t})


@yonetici_gerekli
def tevkifat_orani_sil(request, pk):
    t = get_object_or_404(TevkifatOrani, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            tanim_servis.tevkifat_orani_sil(t, kullanici=request.user)
            messages.success(request, "Tevkifat oranı silindi.")
        except tanim_servis.TanimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:tevkifat_oranlari")


# === AYARLAR — Firma Bilgileri (tekil kayıt + serbest sayıda banka hesabı) ===
FirmaBankaFormSet = formset_factory(FirmaBankaForm, extra=0)


@yonetici_gerekli
def firma_bilgileri(request):
    firma = firma_servis.firma_bilgisi_getir()
    if request.method == "POST":
        form = FirmaBilgisiForm(request.POST, request.FILES)
        formset = FirmaBankaFormSet(request.POST, prefix="banka")
        if form.is_valid() and formset.is_valid():
            cd = form.cleaned_data
            logo_dosya = (gorsel.kucult_webp(cd["logo"], max_kenar=800, kalite=85, ad="firma")
                         if cd.get("logo") else None)
            bankalar = [
                {"banka_adi": f.cleaned_data.get("banka_adi", ""),
                 "sube": f.cleaned_data.get("sube", ""),
                 "hesap_sahibi": f.cleaned_data.get("hesap_sahibi", ""),
                 "iban": f.cleaned_data.get("iban", ""),
                 "para_birimi": f.cleaned_data.get("para_birimi") or "TRY"}
                for f in formset if f.dolu_mu()
            ]
            try:
                firma_servis.firma_bilgisi_kaydet(
                    unvan=cd["unvan"], vergi_dairesi=cd["vergi_dairesi"], vergi_no=cd["vergi_no"],
                    adres=cd["adres"], telefon=cd["telefon"], eposta=cd["eposta"], web=cd["web"],
                    logo=logo_dosya, bankalar=bankalar, kullanici=request.user,
                    isveren_vekili_adi=cd["isveren_vekili_adi"], isveren_vekili_unvani=cd["isveren_vekili_unvani"],
                    mersis_no=cd["mersis_no"], sgk_isyeri_sicil_no=cd["sgk_isyeri_sicil_no"], kep_adresi=cd["kep_adresi"])
                messages.success(request, "Firma bilgileri kaydedildi.")
                return redirect("core:firma_bilgileri")
            except firma_servis.FirmaHatasi as e:
                form.add_error(None, str(e))
    else:
        form = FirmaBilgisiForm(initial={
            "unvan": firma.unvan, "vergi_dairesi": firma.vergi_dairesi, "vergi_no": firma.vergi_no,
            "adres": firma.adres, "telefon": firma.telefon, "eposta": firma.eposta,
            "web": firma.web, "isveren_vekili_adi": firma.isveren_vekili_adi, "isveren_vekili_unvani": firma.isveren_vekili_unvani,
            "mersis_no": firma.mersis_no, "sgk_isyeri_sicil_no": firma.sgk_isyeri_sicil_no, "kep_adresi": firma.kep_adresi})
        ilk =[{"banka_adi": b.banka_adi, "sube": b.sube, "hesap_sahibi": b.hesap_sahibi,
                "iban": b.iban, "para_birimi": b.para_birimi}
               for b in firma.bankalar.filter(silindi=False)]
        formset = FirmaBankaFormSet(initial=ilk, prefix="banka")
    return render(request, "core/firma_bilgileri.html",
                  {"form": form, "formset": formset, "firma": firma})


# === AYARLAR > Belge Şablonları (işe giriş evrakları: sözleşme, KVKK, fazla çalışma) ===
def _sozlesme_varsayilan_baslangic(ayar):
    return {"sozlesme_deneme_suresi_ay": ayar.sozlesme_deneme_suresi_ay, "sozlesme_haftalik_saat": ayar.sozlesme_haftalik_saat,
            "sozlesme_calisma_gunleri": ayar.sozlesme_calisma_gunleri, "sozlesme_calisma_saatleri": ayar.sozlesme_calisma_saatleri,
            "sozlesme_ucret_odeme": ayar.sozlesme_ucret_odeme}


@yonetici_gerekli
def belge_sablonlari(request):
    return render(request, "core/belge_sablon_listesi.html", {
        "sablonlar": belge_sablon_servis.hazirla(request.user), "yer_tutucular": belge_sablon_servis.YER_TUTUCULAR,
        "sabit_kodlar": list(belge_sablon_servis.VARSAYILAN),
        "varsayilan_form": SozlesmeVarsayilanForm(initial=_sozlesme_varsayilan_baslangic(ise_giris_servis.sozlesme_ayari()))})


@yonetici_gerekli
def sozlesme_varsayilan_kaydet(request):
    """Firma geneli varsayılan sözleşme çalışma düzenini kaydeder (POST); hata varsa mesajla listeye döner."""
    if request.method == "POST":
        form = SozlesmeVarsayilanForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                ise_giris_servis.sozlesme_ayar_kaydet(
                    deneme_suresi_ay=cd.get("sozlesme_deneme_suresi_ay"), haftalik_calisma_saati=cd.get("sozlesme_haftalik_saat"),
                    calisma_gunleri=cd.get("sozlesme_calisma_gunleri", ""), calisma_saatleri=cd.get("sozlesme_calisma_saatleri", ""),
                    ucret_odeme=cd.get("sozlesme_ucret_odeme", ""), kullanici=request.user)
                messages.success(request, "Varsayılan sözleşme bilgileri kaydedildi.")
            except ise_giris_servis.IseGirisHatasi as e:
                messages.error(request, str(e))
        else:
            messages.error(request, "Kayıt yapılamadı: " + "; ".join(f"{form.fields[k].label}: {' '.join(v)}" for k, v in form.errors.items()))
    return redirect("core:belge_sablonlari")


@yonetici_gerekli
def belge_sablonu_ekle(request):
    """Yeni belge şablonu (ad, belge türü, sıra, aktif, imza düzeni/notu, metin). Silme yok; pasife alma düzenleme ekranından."""
    if request.method == "POST":
        form = BelgeSablonuForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                s = belge_sablon_servis.olustur(
                    baslik=cd["baslik"], metin=cd["metin"], tur=cd["tur"], sira=cd["sira"], aktif=cd["aktif"],
                    imza=cd["imza"], imza_notu=cd["imza_notu"], kullanici=request.user)
                messages.success(request, f"Şablon eklendi: {s.baslik}")
                return redirect("core:belge_sablonlari")
            except belge_sablon_servis.SablonHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BelgeSablonuForm()
    return render(request, "core/belge_sablonu_form.html", {
        "form": form, "sablon": None, "yer_tutucular": belge_sablon_servis.YER_TUTUCULAR})


@yonetici_gerekli
def belge_sablonu_duzenle(request, pk):
    belge_sablon_servis.hazirla(request.user)
    sablon = get_object_or_404(BelgeSablonu, pk=pk, silindi=False)
    if request.method == "POST":
        form = BelgeSablonuForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                belge_sablon_servis.kaydet(sablon, baslik=cd["baslik"], metin=cd["metin"], aktif=cd["aktif"], sira=cd["sira"], tur=cd["tur"],
                                           imza=cd["imza"], imza_notu=cd["imza_notu"], kullanici=request.user)
                messages.success(request, f"Şablon kaydedildi: {sablon.baslik}")
                return redirect("core:belge_sablonlari")
            except belge_sablon_servis.SablonHatasi as e:
                form.add_error(None, str(e))
    else:
        form = BelgeSablonuForm(initial={"baslik": sablon.baslik, "metin": sablon.metin, "aktif": sablon.aktif, "sira": sablon.sira,
                                         "tur": sablon.tur, "imza": sablon.imza, "imza_notu": sablon.imza_notu})
    return render(request, "core/belge_sablonu_form.html", {
        "form": form, "sablon": sablon, "yer_tutucular": belge_sablon_servis.YER_TUTUCULAR})


@yonetici_gerekli
def belge_sablonu_varsayilan(request, pk):
    """Şablonu varsayılan taslağa döndürür (POST; yapılan düzenleme kaybolur)."""
    sablon = get_object_or_404(BelgeSablonu, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            belge_sablon_servis.varsayilana_don(sablon, kullanici=request.user)
            messages.success(request, f"Varsayılan metne dönüldü: {sablon.baslik}")
        except belge_sablon_servis.SablonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:belge_sablonlari")


# === FASON — Kesim Listesi Hesapla (+ PDF), Fason Fiyatları, Dönüşler, Mutabakat ===


FasonDonusSatirFormSet = formset_factory(FasonDonusSatirForm, extra=0)


@ekran_gerekli("fason_donusleri")
def fason_donusleri(request):
    return render(request, "core/fason_donus_listesi.html", {"donusler": fason_donus_servis.aktif_donusler()})


@ekran_gerekli("fason_donusleri")
def fason_donus_ekle(request):
    if request.method == "POST":
        baslik = FasonDonusBaslikForm(request.POST)
        formset = FasonDonusSatirFormSet(request.POST, prefix="satir")
        if baslik.is_valid() and formset.is_valid():
            satirlar = [(f.cleaned_data["operasyon"].pk, f.cleaned_data["adet"], f.cleaned_data.get("gelen"), None, f.cleaned_data.get("istasyon_emri"))
                        for f in formset if f.dolu_mu()]
            cd = baslik.cleaned_data
            try:
                donus = fason_donus_servis.donus_olustur(
                    cari_id=cd["cari"].pk, depo_id=cd["depo"].pk, tarih=cd["tarih"], irsaliye_no=cd["irsaliye_no"],
                    aciklama=cd["aciklama"], satirlar=satirlar, onayla=request.POST.get("eylem") == "onayla", kullanici=request.user,
                    fason_siparis_id=cd["fason_siparis"].pk if cd.get("fason_siparis") else None)
                messages.success(request, f"Fason dönüş {donus.no} " + ("kaydedildi ve onaylandı." if request.POST.get("eylem") == "onayla"
                                                                      else "taslak olarak kaydedildi."))
                for u in getattr(donus, "fason_uyarilari", []):
                    messages.warning(request, u)
                return redirect("core:fason_donus_detay", pk=donus.pk)
            except fason_servis.FasonHatasi as e:
                messages.error(request, str(e))
    else:
        ilk = [{}, {}, {}]
        bas_ilk = {}
        ie = (IstasyonEmri.objects.filter(pk=request.GET["istasyon_emri"], silindi=False).select_related("operasyon", "istasyon").first()
              if (request.GET.get("istasyon_emri") or "").isdigit() else None)
        if ie is not None:                                             # istasyon emrinden "Fason dönüş aç": operasyon + açık kalan adet hazır gelir
            kalan = uretim_servis.istasyon_emri_acik_kalan(ie)
            beklenen = (max(kalan, 0) * uretim_servis._referans_miktar(ie.operasyon)).quantize(Decimal("0.001")) or None
            ilk = [{"operasyon": ie.operasyon_id, "istasyon_emri": ie.pk, "adet": beklenen, "gelen": beklenen}]
            if ie.istasyon.fasoncu_id:                                 # istasyonun varsayılan fasoncusu hazır seçili gelir
                bas_ilk["cari"] = ie.istasyon.fasoncu_id
        fs = (FasonSiparisi.objects.filter(pk=request.GET["fason_siparis"], silindi=False).first()
              if (request.GET.get("fason_siparis") or "").isdigit() else None)
        if fs is not None:                                             # fason siparişinden "Dönüş aç": fasoncu + sipariş + kalan satırlar hazır gelir
            from core.services import fason_siparis as fason_siparis_servis
            bas_ilk.update({"cari": fs.cari_id, "fason_siparis": fs.pk})
            ilk = [{**s, "gelen": s["adet"]} for s in fason_siparis_servis.fd_satir_onerisi(fs)] or ilk
        baslik = FasonDonusBaslikForm(initial=bas_ilk)
        formset = FasonDonusSatirFormSet(prefix="satir", initial=ilk)
    return render(request, "core/fason_donus_form.html", {"baslik": baslik, "formset": formset})


@ekran_gerekli("fason_donusleri")
def fason_donus_detay(request, pk):
    donus = get_object_or_404(FasonDonus.objects.select_related("cari", "depo", "fatura"), pk=pk, silindi=False)
    bilgi = fason_donus_servis.donus_bilgisi(donus)
    adaylar = []
    if bilgi["durum"] == "ONAYLI" and not donus.fatura_id:
        adaylar = list(Fatura.objects.filter(silindi=False, yon="ALIS", cari_id=donus.cari_id).order_by("-tarih", "-pk")[:50])
    return render(request, "core/fason_donus_detay.html", {
        "donus": donus, "bilgi": bilgi, "fatura_adaylari": adaylar, "yonetici": yonetici_mi(request.user),
        "faturasiz": donus.cari.fason_faturasiz, "tahakkuk_var": fason_donus_servis.tahakkuk_var_mi(donus),
        "kar": fason_donus_servis.fatura_karsilastirma(donus.fatura) if donus.fatura_id else None})


@yonetici_gerekli
def fason_donus_geri_al_sil(request, pk):
    """YALNIZ yönetici: onaylı dönüşü tüm satırlarıyla (atomik) geri alıp siler."""
    donus = get_object_or_404(FasonDonus, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fason_donus_servis.donus_geri_al_sil(donus, kullanici=request.user)
            messages.success(request, f"{donus.no} geri alındı ve silindi (stok hareketleri ve maliyet fişleri dahil).")
            return redirect("core:fason_donusleri")
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fason_donus_detay", pk=donus.pk)


@yonetici_gerekli
def fason_donus_tahakkuk_olustur(request, pk):
    """YALNIZ yönetici: mevcut ONAYLI dönüş için (faturasız fasoncu, fişi yoksa) cari tahakkuk fişini DÖNÜŞ TARİHİYLE yazar; mükerrer engelli."""
    donus = get_object_or_404(FasonDonus.objects.select_related("cari"), pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fis = fason_donus_servis.tahakkuk_olustur(donus, kullanici=request.user)
            if fis is None:
                messages.info(request, f"{donus.no}: fason bedeli olmadığı için tahakkuk fişi yazılmadı.")
            else:
                messages.success(request, f"{donus.no} cariye tahakkuk etti: fiş {fis.yil}/{fis.fis_no}.")
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fason_donus_detay", pk=donus.pk)


@ekran_gerekli("fason_donusleri")
def fason_donus_fatura_bagla(request, pk):
    donus = get_object_or_404(FasonDonus, pk=pk, silindi=False)
    if request.method == "POST":
        fatura = Fatura.objects.filter(pk=request.POST.get("fatura") or 0, silindi=False).first()
        if fatura is None:
            messages.error(request, "Fatura seçin.")
        else:
            try:
                fason_donus_servis.faturaya_bagla(donus, fatura, kullanici=request.user)
                messages.success(request, f"{donus.no} faturaya bağlandı.")
            except fason_servis.FasonHatasi as e:
                messages.error(request, str(e))
    return redirect("core:fason_donus_detay", pk=donus.pk)


@ekran_gerekli("fason_donusleri")
def fason_donus_fatura_kopar(request, pk):
    donus = get_object_or_404(FasonDonus, pk=pk, silindi=False)
    if request.method == "POST":
        fason_donus_servis.faturadan_kopar(donus, kullanici=request.user)
        messages.success(request, f"{donus.no} faturadan ayrıldı; fason bedeli yeniden tahmini sayılıyor.")
    return redirect("core:fason_donus_detay", pk=donus.pk)


@ekran_gerekli("fason_donusleri")
def fason_fatura_guncelle(request, pk):
    """AÇIK işlem: bağlı dönüşlerin fason maliyetini fatura tutarına çeker (sessiz düzeltme yok)."""
    fatura = get_object_or_404(Fatura, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            sonuc = fason_donus_servis.faturaya_gore_guncelle(fatura, kullanici=request.user)
            messages.success(request, "Fason maliyeti fatura tutarına göre güncellendi; ortalama maliyet yeniden hesaplandı."
                             if sonuc["guncellendi"] else "Fark yok; güncelleme gerekmedi.")
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fatura_detay", pk=fatura.pk)


@ekran_gerekli("fason_donusleri")
def fason_donus_gelen(request, pk):
    """TASLAK belgede fasoncudan GELEN adetleri (ana + yan çıktılar) kaydeder."""
    donus = get_object_or_404(FasonDonus, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fason_donus_servis.gelen_guncelle(donus, request.POST)
            messages.success(request, "Gelen adetler kaydedildi.")
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fason_donus_detay", pk=donus.pk)


@ekran_gerekli("fason_donusleri")
def fason_donus_onayla(request, pk):
    donus = get_object_or_404(FasonDonus, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fason_donus_servis.donus_onayla(donus, kullanici=request.user)
            messages.success(request, f"{donus.no} onaylandı: girdiler fason depodan düşüldü, çıktılar depoya girdi.")
            for u in getattr(donus, "fason_uyarilari", []):
                messages.warning(request, u)
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fason_donus_detay", pk=donus.pk)


@ekran_gerekli("fason_donusleri")
def fason_donus_sil(request, pk):
    donus = get_object_or_404(FasonDonus, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fason_donus_servis.donus_sil(donus, kullanici=request.user)
            messages.success(request, f"{donus.no} silindi.")
            return redirect("core:fason_donusleri")
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fason_donus_detay", pk=donus.pk)


@ekran_gerekli("fason_mutabakat")
def fason_mutabakat(request):
    from core.models import Cari
    from core.services import fason_mutabakat as fason_mutabakat_servis
    cariler = list(fason_mutabakat_servis.fasoncular())
    cari = next((c for c in cariler if str(c.pk) == request.GET.get("cari", "")), cariler[0] if len(cariler) == 1 else None)

    def tarih(ad):
        try:
            return datetime.date.fromisoformat(request.GET.get(ad, ""))
        except ValueError:
            return None
    bas, bit = tarih("baslangic"), tarih("bitis")
    rapor = fason_mutabakat_servis.mutabakat(cari, bas, bit) if cari else None
    return render(request, "core/fason_mutabakat.html", {"cariler": cariler, "cari": cari, "rapor": rapor, "baslangic": bas, "bitis": bit})


@ekran_gerekli("fason_fiyatlari")
def fason_fiyatlari(request):
    return render(request, "core/fason_fiyat_listesi.html", {"fiyatlar": fason_servis.aktif_fiyatlar(), "bugun": tr_bugun()})


def _fason_fiyat_kaydet(request, form, f=None):
    cd = form.cleaned_data
    ortak = dict(cari_id=cd["cari"].pk, stok_id=cd["stok"].pk, birim_fiyat=cd["birim_fiyat"], para_birimi=cd["para_birimi"],
                 gecerlilik_baslangic=cd["gecerlilik_baslangic"], fasoncu_kodu=cd["fasoncu_kodu"], aktif=cd["aktif"],
                 kullanici=request.user)
    if f is None:
        return fason_servis.fiyat_olustur(**ortak)
    return fason_servis.fiyat_guncelle(f, **ortak)


@yonetici_gerekli
def fason_fiyat_ekle(request):
    if request.method == "POST":
        form = FasonFiyatForm(request.POST)
        if form.is_valid():
            try:
                _fason_fiyat_kaydet(request, form)
                messages.success(request, "Fason fiyatı eklendi.")
                return redirect("core:fason_fiyatlari")
            except fason_servis.FasonHatasi as e:
                form.add_error(None, str(e))
    else:
        initial = {k: request.GET[k] for k in ("cari", "stok") if request.GET.get(k, "").isdigit()}
        form = FasonFiyatForm(initial=initial)
    return render(request, "core/fason_fiyat_form.html", {"form": form, "baslik": "Yeni Fason Fiyatı"})


@yonetici_gerekli
def fason_fiyat_duzenle(request, pk):
    f = get_object_or_404(FasonFiyat, pk=pk, silindi=False)
    if request.method == "POST":
        form = FasonFiyatForm(request.POST)
        if form.is_valid():
            try:
                _fason_fiyat_kaydet(request, form, f)
                messages.success(request, "Fason fiyatı güncellendi.")
                return redirect("core:fason_fiyatlari")
            except fason_servis.FasonHatasi as e:
                form.add_error(None, str(e))
    else:
        form = FasonFiyatForm(initial={
            "cari": f.cari_id, "stok": f.stok_id, "fasoncu_kodu": f.fasoncu_kodu, "birim_fiyat": f.birim_fiyat,
            "para_birimi": f.para_birimi, "gecerlilik_baslangic": f.gecerlilik_baslangic, "aktif": f.aktif})
    return render(request, "core/fason_fiyat_form.html", {"form": form, "baslik": "Fason Fiyatı Düzenle", "duzenlenen": f})


@yonetici_gerekli
def fason_fiyat_sil(request, pk):
    f = get_object_or_404(FasonFiyat, pk=pk, silindi=False)
    if request.method == "POST":
        fason_servis.fiyat_sil(f, kullanici=request.user)
        messages.success(request, "Fason fiyatı silindi.")
    return redirect("core:fason_fiyatlari")


FasonSatirFormSet = formset_factory(FasonSatirForm, extra=0)


def _fason_cari_secimi(request):
    """Kesim listesi hazırlanan fasoncu (isteğe bağlı): fason fiyatı tanımlı cariler arasından."""
    from core.models import Cari
    cariler = list(Cari.objects.filter(silindi=False, fason_fiyatlari__silindi=False).distinct().order_by("unvan"))
    secili = request.POST.get("cari") or request.GET.get("cari") or ""
    return cariler, next((c for c in cariler if str(c.pk) == secili), None)


def _fason_pdf_yanit(*, kalemler, sonuc, kullanici):
    import base64

    from django.contrib.staticfiles import finders
    from weasyprint import HTML
    logo_b64 = None
    logo_yol = finders.find("core/img/semta-logo.png")
    if logo_yol:
        with open(logo_yol, "rb") as f:
            logo_b64 = base64.b64encode(f.read()).decode("ascii")
    html = render_to_string("core/fason_pdf.html", {
        "kalemler": kalemler, "sonuc": sonuc, "logo_b64": logo_b64,
        "hazirlayan": kullanici.get_full_name() or kullanici.username,
        "tarih": tr_bugun()})
    pdf = HTML(string=html).write_pdf()
    resp = HttpResponse(pdf, content_type="application/pdf")
    dosya_adi = "fason-kesim-listesi.pdf"
    resp["Content-Disposition"] = f'inline; filename="{dosya_adi}"'
    return resp


@ekran_gerekli("fason_hesapla")
def fason_hesapla(request):
    sonuc = None
    cariler, cari = _fason_cari_secimi(request)
    if request.method == "POST":
        formset = FasonSatirFormSet(request.POST, prefix="satir")
        if formset.is_valid():
            kalemler = [(f.cleaned_data["urun"], f.cleaned_data["miktar"])
                       for f in formset if f.dolu_mu()]
            if not kalemler:
                messages.error(request, "En az bir ürün satırı girin.")
            else:
                sonuc = fason_servis.fason_listesi_operasyondan(kalemler, cari=cari)
                if request.POST.get("eylem") == "pdf":          # PDF indirir; kayıt OLUŞTURMAZ
                    return _fason_pdf_yanit(kalemler=kalemler, sonuc=sonuc, kullanici=request.user)
                if request.POST.get("eylem") == "fason_siparis":    # hesaplanan liste → TASLAK fason siparişi formu (ön dolu, adetler düzenlenebilir)
                    from urllib.parse import urlencode
                    sorgu = [("satir", f"{o['kesilmis_parca'].pk}:{o['toplam_adet'].normalize():f}") for o in sonuc["ozet"] if o["toplam_adet"] > 0]
                    if cari:
                        sorgu.append(("cari", cari.pk))
                    if not sorgu:
                        messages.error(request, "Fason siparişi için hesaplanmış kesim satırı yok.")
                    else:
                        return redirect(reverse("core:fason_siparis_ekle") + "?" + urlencode(sorgu))
    else:
        formset = FasonSatirFormSet(prefix="satir")
    return render(request, "core/fason_hesapla.html", {
        "formset": formset, "sonuc": sonuc, "cariler": cariler, "cari": cari})


# === ÜRETİM — İş İstasyonu + Operasyon (rota) modeli (FASON'dan bağımsız) ===
OperasyonGirdiSatirFormSet = formset_factory(OperasyonGirdiSatirForm, extra=0)
OperasyonYanCiktiFormSet = formset_factory(OperasyonYanCiktiSatirForm, extra=0)
OperasyonParcaCiktiFormSet = formset_factory(OperasyonParcaCiktiSatirForm, extra=0)


def _yan_ciktilar_post(post):
    """(formset, gonderildi): yan çıktı bölümü forma hiç gönderilmediyse (eski/özel istemci) boş-geçerli formset + gonderildi=False
    (düzenlemede mevcut yan çıktılar KORUNUR)."""
    if "yan-TOTAL_FORMS" in post:
        return OperasyonYanCiktiFormSet(post, prefix="yan"), True
    return OperasyonYanCiktiFormSet({"yan-TOTAL_FORMS": "0", "yan-INITIAL_FORMS": "0"}, prefix="yan"), False


def _parca_ciktilar_post(post):
    """(formset, gonderildi): PARÇALA çıktı tablosu (prefix 'pc') forma gönderilmediyse boş-geçerli formset + gonderildi=False (mevcut çıktılar korunur)."""
    if "pc-TOTAL_FORMS" in post:
        return OperasyonParcaCiktiFormSet(post, prefix="pc"), True
    return OperasyonParcaCiktiFormSet({"pc-TOTAL_FORMS": "0", "pc-INITIAL_FORMS": "0"}, prefix="pc"), False


def _tur_post(post):
    t = (post.get("tur") or Operasyon.Tur.URET).upper()
    return t if t in Operasyon.Tur.values else Operasyon.Tur.URET


def _pc_satirlar(pc_formset):
    return [(f.cleaned_data["stok"], f.cleaned_data["miktar"], f.cleaned_data.get("boy_mm"), f.cleaned_data.get("yuzde")) for f in pc_formset if f.dolu_mu()]


def _pc_initial(operasyon, referans_bos=False):
    """PARÇALA çıktı tablosunun başlangıç satırları: PARÇALA tanımda tüm çıktılar (ilk = referans; kopyada referans stoğu boş), ÜRET tanımda yalnız
    referans (türü PARÇALA'ya çevirince ilk satır hazır olsun)."""
    if operasyon.tur == Operasyon.Tur.PARCALA:
        return [{"stok": (None if referans_bos else c.stok_id), "miktar": c.miktar, "boy_mm": c.boy_mm, "yuzde": c.yuzde}
                for c in uretim_servis.tanim_ciktilari(operasyon)]
    return [{"stok": (None if referans_bos else operasyon.cikti_id), "miktar": operasyon.cikti_miktar,
             "boy_mm": (None if referans_bos else operasyon.boy_mm), "yuzde": None}]      # kopyada kaynağın ana boyu kopyalanmaz (çıktı farklı parça)
IhtiyacHesaplaSatirFormSet = formset_factory(IhtiyacHesaplaSatirForm, extra=0)
OperasyonKaydiGirdiDuzeltFormSet = formset_factory(OperasyonKaydiGirdiDuzeltForm, extra=0)
UretimEmriKalemSatirFormSet = formset_factory(
    UretimEmriKalemSatirForm, extra=0, min_num=1, validate_min=True)
SiparisUretimEmriSatirFormSet = formset_factory(SiparisUretimEmriSatirForm, extra=0)


# --- İş İstasyonları ---
@ekran_gerekli("is_istasyonlari")
def is_istasyonlari(request):
    return render(request, "core/is_istasyonu_listesi.html",
                  {"satirlar": uretim_servis.istasyon_listesi()})


def _istasyon_form_verisi(cd):
    return dict(kod=cd["kod"], ad=cd["ad"], fason=cd.get("fason", False), fasoncu_id=cd["fasoncu"].pk if cd.get("fasoncu") else None,
                sira=cd.get("sira") or 0)


@ekran_gerekli("is_istasyonlari")
def is_istasyonu_ekle(request):
    if request.method == "POST":
        form = IsIstasyonuForm(request.POST)
        if form.is_valid():
            try:
                i = uretim_servis.istasyon_olustur(**_istasyon_form_verisi(form.cleaned_data), kullanici=request.user)
                messages.success(request, f"İş istasyonu eklendi: {i.kod} — {i.ad}")
                return redirect("core:is_istasyonlari")
            except uretim_servis.UretimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = IsIstasyonuForm()
    return render(request, "core/is_istasyonu_form.html",
                  {"form": form, "baslik": "Yeni İş İstasyonu"})


@ekran_gerekli("is_istasyonlari")
def is_istasyonu_duzenle(request, pk):
    istasyon = get_object_or_404(IsIstasyonu, pk=pk, silindi=False)
    if request.method == "POST":
        form = IsIstasyonuForm(request.POST)
        if form.is_valid():
            try:
                uretim_servis.istasyon_guncelle(
                    istasyon, **_istasyon_form_verisi(form.cleaned_data), kullanici=request.user)
                messages.success(request, "İş istasyonu güncellendi.")
                return redirect("core:is_istasyonlari")
            except uretim_servis.UretimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = IsIstasyonuForm(initial={"kod": istasyon.kod, "ad": istasyon.ad, "fason": istasyon.fason, "fasoncu": istasyon.fasoncu_id,
                                        "sira": istasyon.sira})
    return render(request, "core/is_istasyonu_form.html",
                  {"form": form, "baslik": "İş İstasyonu Düzenle", "duzenlenen": istasyon})


@ekran_gerekli("is_istasyonlari")
def is_istasyonu_sil(request, pk):
    istasyon = get_object_or_404(IsIstasyonu, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            uretim_servis.istasyon_sil(istasyon, kullanici=request.user)
            messages.success(request, f"İş istasyonu silindi: {istasyon.kod}")
        except uretim_servis.UretimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:is_istasyonlari")


# --- Operasyon Tanımları ---
@ekran_gerekli("operasyon_tanimlari")
def operasyon_tanimlari(request):
    """Operasyon Tanımları listesi: ?ara= (çıktı/girdi/yan çıktı kod-ad), ?istasyon=<pk> (sekme), ?seri=<seri kodu: A|C|CS…|ORTAK|BAGLANTISIZ — core.services.seri>, ?tam_boy=1,
    ?yan_cikti=1, ?baglantisiz=1, ?kullanan=<operasyon pk> (bu operasyonun çıktısını girdi olarak kullananlar). Hepsi birlikte çalışır, URL'de kalır."""
    from urllib.parse import urlencode
    g = request.GET
    ara, istasyon, seri = (g.get("ara") or "").strip(), g.get("istasyon") or "", (g.get("seri") or "").upper()
    seri = seri if seri in seri_defteri.FILTRE_KODLARI else ""
    tam_boy, yan_cikti, baglantisiz = g.get("tam_boy") == "1", g.get("yan_cikti") == "1", g.get("baglantisiz") == "1"
    kullanan = g.get("kullanan") or ""
    veri = uretim_servis.operasyon_liste(ara=ara, istasyon=istasyon or None, seri=seri, tam_boy=tam_boy, yan_cikti=yan_cikti,
                                         baglantisiz=baglantisiz, kullanan=kullanan or None)
    temel = {k: v for k, v in (("ara", ara), ("seri", seri), ("tam_boy", "1" if tam_boy else ""), ("yan_cikti", "1" if yan_cikti else ""),
                               ("baglantisiz", "1" if baglantisiz else ""), ("kullanan", kullanan if veri["kullanan_op"] else "")) if v}

    def url(**ek):
        d = {**temel, **ek}
        d = {k: v for k, v in d.items() if v not in ("", None)}
        return "?" + urlencode(d) if d else "?"

    secili = veri["secili_istasyon"]
    sekmeler = [{"ad": "Tümü", "kod": "", "sayi": veri["tum_sayi"], "aktif": secili is None, "url": url()}] + [
        {"ad": x["ad"], "kod": x["kod"], "sayi": x["sayi"], "aktif": secili is not None and secili["pk"] == x["pk"], "url": url(istasyon=x["pk"])}
        for x in veri["sekmeler"]]
    ozet = veri["ozet"]
    seri_secenekleri = seri_defteri.filtre_secenekleri()
    return render(request, "core/operasyon_tanimlari.html", {
        **veri, "sekmeler_url": sekmeler, "ara": ara, "seri": seri, "seri_secenekleri": seri_secenekleri, "tam_boy": tam_boy, "yan_cikti": yan_cikti,
        "baglantisiz": baglantisiz, "istasyon": istasyon if secili else "", "filtre_var": bool(temel or secili),
        "ozet_url_baglantisiz": "?baglantisiz=1", "ozet_url_tam": "?tam_boy=1", "ozet_url_yan": "?yan_cikti=1",
        "ozet_url_tumu": "?"})


def _form_hatalari(bform, formset, yan_formset, pc_formset=None) -> list:
    """Sayfa başı hata özeti: başlık formu + girdi satırları + yan çıktı satırları + PARÇALA çıktı satırları hataları (alan altındaki hatalarla birlikte)."""
    out = []
    if bform is not None:
        out += [str(e) for e in bform.non_field_errors()]
        for ad, hatalar in bform.errors.items():
            if ad != "__all__":
                out += [f"{bform.fields[ad].label}: {e}" for e in hatalar]
    out += [str(e) for e in formset.non_form_errors()]
    for i, f in enumerate(formset, start=1):
        out += [f"Girdi {i}: {e}" for e in f.non_field_errors()]
        out += [f"Girdi {i} — {f.fields[ad].label}: {e}" for ad, hatalar in f.errors.items() if ad != "__all__" for e in hatalar]
    for i, f in enumerate(yan_formset, start=1):
        out += [f"Yan çıktı {i}: {e}" for e in f.non_field_errors()]
        out += [f"Yan çıktı {i} — {f.fields[ad].label}: {e}" for ad, hatalar in f.errors.items() if ad != "__all__" for e in hatalar]
    for i, f in enumerate(pc_formset or [], start=1):
        out += [f"Çıktı {i}: {e}" for e in f.non_field_errors()]
        out += [f"Çıktı {i} — {f.fields[ad].label}: {e}" for ad, hatalar in f.errors.items() if ad != "__all__" for e in hatalar]
    return out


def _tam_boy_post(post):
    """Formdaki 'Tam boy zorunlu' kutusu: işaret alanı (tam_boy_var) varsa kutunun durumu, yoksa None (servis varsayılanı / mevcut değer)."""
    if post.get("tam_boy_var") is None:
        return None
    return post.get("tam_boy") == "1"


def _operasyon_form_baglam(**ek):
    op = ek.get("operasyon")
    return {"tam_boy_secili": None, "tur": Operasyon.Tur.URET, "pay_anahtari": Operasyon.PayAnahtari.BOY, "pay_secenekleri": Operasyon.PayAnahtari.choices,
            "varyant_degerleri": varyant_servis.secilebilir_varyantlar(), "kural_secenekleri": Operasyon.VaryantKurali.choices,
            "cikti_kurali": op.cikti_varyant_kurali if op else Operasyon.VaryantKurali.TASI,
            "cikti_sabit_id": op.cikti_sabit_varyant_id if op else None,
            "boy_stok_idler": uretim_servis.boy_stok_idleri(), "stok_bilgi": uretim_servis.stok_bilgi_haritasi(), **ek}


@ekran_gerekli("operasyon_tanimlari")
def operasyon_ekle(request):
    """Yeni operasyon (ÜRET ya da PARÇALA). ``?kopya=<operasyon pk>``: kaynağın türü, istasyonu, çıktı miktarı, girdileri ve yan/parçala çıktılarıyla DOLU,
    ÇIKTI (PARÇALA'da referans çıktı stoğu) BOŞ açılır (kayıt yine bu görünümün normal oluşturma akışından geçer)."""
    kaynak = Operasyon.objects.filter(pk=request.GET.get("kopya") or 0, silindi=False).select_related("cikti").first()
    baslik = f"Operasyon Kopyala — kaynak: {kaynak.cikti.kod}" if kaynak else "Yeni Operasyon"
    hatalar = []
    tam_boy_secili = None
    tur, pay_anahtari = Operasyon.Tur.URET, Operasyon.PayAnahtari.BOY
    if request.method == "POST":
        tur = _tur_post(request.POST)
        pay_anahtari = request.POST.get("pay_anahtari") or Operasyon.PayAnahtari.BOY
        bform = OperasyonBaslikForm(request.POST)
        if tur == Operasyon.Tur.PARCALA:                                   # referans çıktı, çıktı tablosunun ilk satırıdır
            bform.fields["cikti"].required = False
            bform.fields["cikti_miktar"].required = False
        formset = OperasyonGirdiSatirFormSet(request.POST, prefix="satir")
        yan_formset, _yan_var = _yan_ciktilar_post(request.POST)
        pc_formset, _pc_var = _parca_ciktilar_post(request.POST)
        if bform.is_valid() and formset.is_valid() and yan_formset.is_valid() and pc_formset.is_valid():
            satirlar = [(f.cleaned_data["girdi"], f.cleaned_data["miktar"], f.cleaned_data.get("varyant_kurali") or None,
                         f.cleaned_data.get("sabit_varyant"))
                       for f in formset if f.dolu_mu()]
            cd = bform.cleaned_data
            try:
                if tur == Operasyon.Tur.PARCALA:
                    uretim_servis.operasyon_olustur(
                        istasyon_id=cd["istasyon"].pk, satirlar=satirlar, kullanici=request.user, tam_boy=_tam_boy_post(request.POST),
                        tur=tur, ciktilar=_pc_satirlar(pc_formset), pay_anahtari=pay_anahtari)
                else:
                    yanlar = [(f.cleaned_data["stok"], f.cleaned_data["miktar"], f.cleaned_data["boy_mm"])
                              for f in yan_formset if f.dolu_mu()]
                    uretim_servis.operasyon_olustur(
                        istasyon_id=cd["istasyon"].pk, cikti_id=cd["cikti"].pk,
                        cikti_miktar=cd["cikti_miktar"], satirlar=satirlar,
                        kullanici=request.user, boy_mm=cd.get("boy_mm"), yan_ciktilar=yanlar, tam_boy=_tam_boy_post(request.POST),
                        tur=tur, cikti_varyant_kurali=cd.get("cikti_varyant_kurali") or None,
                        cikti_sabit_varyant_id=(cd["cikti_sabit_varyant"].pk if cd.get("cikti_sabit_varyant") else None))
                messages.success(request, "Operasyon tanımı kaydedildi.")
                return redirect("core:operasyon_tanimlari")
            except uretim_servis.UretimHatasi as e:
                bform.add_error(None, str(e))
        hatalar = _form_hatalari(bform, formset, yan_formset, pc_formset)
        tam_boy_secili = _tam_boy_post(request.POST)
    elif kaynak is not None:
        tur, pay_anahtari = kaynak.tur, kaynak.pay_anahtari
        bform = OperasyonBaslikForm(initial={"istasyon": kaynak.istasyon_id, "cikti_miktar": kaynak.cikti_miktar})
        formset = OperasyonGirdiSatirFormSet(initial=[
            {"girdi": s.girdi_id, "miktar": s.miktar, "varyant_kurali": s.varyant_kurali, "sabit_varyant": s.sabit_varyant_id} for s in uretim_servis.operasyon_girdileri(kaynak)], prefix="satir")
        yan_formset = OperasyonYanCiktiFormSet(initial=[
            {"stok": y.stok_id, "miktar": y.miktar, "boy_mm": y.boy_mm}
            for y in (uretim_servis.ek_ciktilar(kaynak) if kaynak.tur == Operasyon.Tur.URET else [])], prefix="yan")
        pc_formset = OperasyonParcaCiktiFormSet(initial=_pc_initial(kaynak, referans_bos=True), prefix="pc")
    else:
        bform = OperasyonBaslikForm()
        formset = OperasyonGirdiSatirFormSet(prefix="satir")
        yan_formset = OperasyonYanCiktiFormSet(prefix="yan")
        pc_formset = OperasyonParcaCiktiFormSet(prefix="pc")
    return render(request, "core/operasyon_form.html", _operasyon_form_baglam(
        bform=bform, formset=formset, yan_formset=yan_formset, pc_formset=pc_formset, baslik=baslik, hatalar=hatalar, kopya_kaynak=kaynak,
        tam_boy_secili=tam_boy_secili, tur=tur, pay_anahtari=pay_anahtari))


@ekran_gerekli("operasyon_tanimlari")
def operasyon_duzenle(request, pk):
    operasyon = get_object_or_404(Operasyon, pk=pk, silindi=False)
    hatalar = []
    tur, pay_anahtari = operasyon.tur, operasyon.pay_anahtari
    if request.method == "POST":
        tur = _tur_post(request.POST)
        pay_anahtari = request.POST.get("pay_anahtari") or operasyon.pay_anahtari
        formset = OperasyonGirdiSatirFormSet(request.POST, prefix="satir")
        yan_formset, yan_var = _yan_ciktilar_post(request.POST)
        pc_formset, pc_var = _parca_ciktilar_post(request.POST)
        istasyon_id = request.POST.get("istasyon")
        cikti_miktar = request.POST.get("cikti_miktar")
        if formset.is_valid() and yan_formset.is_valid() and pc_formset.is_valid():
            satirlar = [(f.cleaned_data["girdi"], f.cleaned_data["miktar"], f.cleaned_data.get("varyant_kurali") or None,
                         f.cleaned_data.get("sabit_varyant"))
                       for f in formset if f.dolu_mu()]
            try:
                if tur == Operasyon.Tur.PARCALA:
                    uretim_servis.operasyon_guncelle(
                        operasyon, istasyon_id=istasyon_id, cikti_miktar=cikti_miktar or None, satirlar=satirlar, kullanici=request.user,
                        tam_boy=_tam_boy_post(request.POST), tur=tur, ciktilar=_pc_satirlar(pc_formset) if pc_var else None, pay_anahtari=pay_anahtari)
                else:
                    yanlar = [(f.cleaned_data["stok"], f.cleaned_data["miktar"], f.cleaned_data["boy_mm"])
                              for f in yan_formset if f.dolu_mu()]
                    uretim_servis.operasyon_guncelle(
                        operasyon, istasyon_id=istasyon_id, cikti_miktar=cikti_miktar,
                        satirlar=satirlar, kullanici=request.user,
                        boy_mm=request.POST.get("boy_mm", "") if yan_var or "boy_mm" in request.POST else uretim_servis.KORU,
                        yan_ciktilar=yanlar if yan_var else None, tam_boy=_tam_boy_post(request.POST), tur=tur,
                        cikti_varyant_kurali=request.POST.get("cikti_varyant_kurali") or None,
                        cikti_sabit_varyant_id=request.POST.get("cikti_sabit_varyant") or None)
                messages.success(request, "Operasyon tanımı güncellendi.")
                return redirect("core:operasyon_tanimlari")
            except uretim_servis.UretimHatasi as e:
                hatalar = [str(e)]
        else:
            hatalar = _form_hatalari(None, formset, yan_formset, pc_formset)
    else:
        formset = OperasyonGirdiSatirFormSet(initial=[
            {"girdi": s.girdi_id, "miktar": s.miktar, "varyant_kurali": s.varyant_kurali, "sabit_varyant": s.sabit_varyant_id}
            for s in uretim_servis.operasyon_girdileri(operasyon)], prefix="satir")
        yan_formset = OperasyonYanCiktiFormSet(initial=[
            {"stok": y.stok_id, "miktar": y.miktar, "boy_mm": y.boy_mm}
            for y in (uretim_servis.ek_ciktilar(operasyon) if operasyon.tur == Operasyon.Tur.URET else [])], prefix="yan")
        pc_formset = OperasyonParcaCiktiFormSet(initial=_pc_initial(operasyon), prefix="pc")
    istasyonlar = uretim_servis.aktif_istasyonlar()
    return render(request, "core/operasyon_form.html", _operasyon_form_baglam(
        formset=formset, yan_formset=yan_formset, pc_formset=pc_formset, operasyon=operasyon, istasyonlar=istasyonlar,
        baslik="Operasyon Düzenle", hatalar=hatalar, tur=tur, pay_anahtari=pay_anahtari))


@ekran_gerekli("operasyon_tanimlari")
def operasyon_sil(request, pk):
    operasyon = get_object_or_404(Operasyon, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            uretim_servis.operasyon_sil(operasyon, kullanici=request.user)
            messages.success(request, "Operasyon tanımı silindi.")
        except uretim_servis.UretimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:operasyon_tanimlari")


# --- İhtiyaç Hesapla: ESKİ adres (menüden kalktı; adım 5) → Ürün Ağacı'nın "İhtiyaç (çoklu ürün)" görünümüne kalıcı yönlendirme ---
@login_required
def ihtiyac_hesapla(request):
    return redirect(reverse("core:urun_agaci") + "?gorunum=ihtiyac", permanent=True)


def _ihtiyac_gorunumu(request, graf):
    """Ürün Ağacı > İhtiyaç (çoklu ürün): birden çok hedef ürün + miktar, zincir ve istasyon bazında toplanmış özet (salt-okunur, kayıt açmaz).
    "Kullanılabilir stoğu düş" → NET ihtiyaç (kullanılabilir = eldeki − üretim siparişlerine ayrılan, her seviyede); varsayılan BRÜT."""
    sonuc, stok_dus = None, False
    if request.method == "POST":
        formset = IhtiyacHesaplaSatirFormSet(request.POST, prefix="satir")
        stok_dus = request.POST.get("stok_dus") == "1"
        if formset.is_valid():
            kalemler = [(f.cleaned_data["hedef"], f.cleaned_data["miktar"]) for f in formset if f.dolu_mu()]
            if not kalemler:
                messages.error(request, "En az bir hedef ürün satırı girin.")
            else:
                try:
                    sonuc = uretim_servis.ihtiyac_hesapla(
                        kalemler, graf=graf, kullanilabilir=stok_ayirma_servis.kullanilabilir_haritasi if stok_dus else None)
                except uretim_servis.UretimHatasi as e:
                    messages.error(request, str(e))
    else:
        formset = IhtiyacHesaplaSatirFormSet(prefix="satir")
    return {"formset": formset, "sonuc": sonuc, "stok_dus": stok_dus, "sonuc_var": bool(sonuc),
            "baslik_yazdir": "İhtiyaç (çoklu ürün)" if sonuc else ""}


# --- Ürün Ağacı: dört salt-okunur görünüm (Ürün · Nerede kullanılıyor · Karşılaştır · İhtiyaç) — hepsi Operasyon zincirinden hesaplanır, kayıt açmaz ---
URUN_AGACI_ACIK_SEVIYE = 2      # kök + bir alt seviye açık başlar; derindekiler kapalı
URUN_AGACI_SEKMELER = (("agac", "Ağaç"), ("malzeme", "Malzeme ve Stok"), ("maliyet", "Maliyet"))


def _xlsx_yanit(veri, ad, *, dosya_adi=None):
    """Excel indirme yanıtı. ``dosya_adi`` (uzantılı, Türkçe olabilir) verilirse ASCII yedek + UTF-8 asıl ad başlığı kurulur (core.dosya_adi)."""
    resp = HttpResponse(veri, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = content_disposition(dosya_adi, "attachment") if dosya_adi else f'attachment; filename="{ad}.xlsx"'
    return resp


@ekran_gerekli("urun_agaci")
def urun_agaci(request):
    from urllib.parse import urlencode
    g = request.GET
    gorunum = g.get("gorunum") if g.get("gorunum") in ("kullanim", "karsilastir", "ihtiyac") else "urun"
    graf = urun_agaci_servis.graf_yukle()
    xlsx = g.get("xlsx") == "1"
    # işlem/fason bedeli seçimi (Maliyet sekmesi + Karşılaştır/maliyet): fiyat tarihi (ISO; boş/geçersiz = bugün). Fasoncu seçimi YOK: her parçanın fasoncusu üreten istasyondan gelir
    try:
        fason_tarih = datetime.date.fromisoformat(g.get("tarih") or "")
    except ValueError:
        fason_tarih = None

    def url(**ek):
        d = {k: v for k, v in g.items() if k not in ("xlsx",)}
        d.update(ek)
        d = {k: v for k, v in d.items() if v not in ("", None)}
        return "?" + urlencode(d) if d else "?"

    ctx = {
        "gorunum": gorunum, "acik_seviye": URUN_AGACI_ACIK_SEVIYE,
        "segmentler": [("urun", "Ürün", "?"), ("kullanim", "Nerede kullanılıyor", "?gorunum=kullanim"),
                       ("karsilastir", "Karşılaştır", "?gorunum=karsilastir"), ("ihtiyac", "İhtiyaç (çoklu ürün)", "?gorunum=ihtiyac")],
        "xlsx_url": None, "sonuc_var": False, "baslik_yazdir": "",
        "fason_tarih": (fason_tarih or tr_bugun()).isoformat(),
        "duzenleyebilir": ekran_gorebilir(request.user, "operasyon_tanimlari"),      # ağaç düğümlerindeki ✎ (operasyon tanımını düzenle)
    }

    if gorunum == "ihtiyac":
        ctx.update(_ihtiyac_gorunumu(request, graf))
    elif gorunum == "urun":
        sekme = g.get("sekme") if g.get("sekme") in ("agac", "malzeme", "maliyet") else "agac"
        secenekler = urun_agaci_servis.urun_secenekleri(graf)
        agac = malzeme = maliyet = urun = None
        miktar = Decimal("1")
        depo = None
        depo_listesi = urun_agaci_servis.depolar() if sekme == "malzeme" else []
        if g.get("depo"):
            depo = next((d for d in depo_listesi if str(d.pk) == g.get("depo")), None)
        if g.get("urun"):
            form = UrunAgaciForm(g, secenekler=secenekler)
            if form.is_valid():
                urun = graf.stoklar.get(form.cleaned_data["urun"].pk, form.cleaned_data["urun"])
                miktar = form.cleaned_data["miktar"]
                try:
                    if sekme == "agac":
                        agac = uretim_servis.ihtiyac_hesapla([(urun, miktar)], graf=graf)["agac"][0]
                    elif sekme == "malzeme":
                        malzeme = urun_agaci_servis.urun_malzeme(graf, urun, miktar, depo)
                    else:
                        maliyet = urun_agaci_servis.urun_maliyet(graf, urun, miktar, tarih=fason_tarih)
                except uretim_servis.UretimHatasi as e:
                    messages.error(request, str(e))
        else:
            form = UrunAgaciForm(secenekler=secenekler)
        sonuc = agac or malzeme or maliyet
        if xlsx and sonuc:
            ad = f"urun_agaci_{urun.kod}_{sekme}"
            if sekme == "agac":
                return _xlsx_yanit(urun_agaci_xlsx.agac_xlsx(agac, miktar), ad)
            if sekme == "malzeme":
                return _xlsx_yanit(urun_agaci_xlsx.malzeme_xlsx(urun, miktar, malzeme, depo.ad if depo else "Tüm depolar"), ad)
            return _xlsx_yanit(urun_agaci_xlsx.maliyet_xlsx(urun, miktar, maliyet), ad)
        kok_ops = []
        for st in graf.kokler():
            op = graf.op_of[st.pk]
            op.girdi_sayisi = len(graf.girdiler[op.pk])
            kok_ops.append(op)
        ctx.update({
            "form": form, "agac": agac, "malzeme": malzeme, "maliyet": maliyet, "urun": urun, "miktar": miktar, "sekme": sekme,
            "sekmeler": [(k, ad, url(sekme=k)) for k, ad in URUN_AGACI_SEKMELER], "depolar": depo_listesi, "depo": depo,
            "kokler": None if sonuc else kok_ops, "sonuc_var": bool(sonuc),
            "xlsx_url": url(xlsx="1") if sonuc else None,
            "baslik_yazdir": (f"{urun.kod} {urun.ad} × {miktar.normalize():f}" if urun and sonuc else "")})

    elif gorunum == "kullanim":
        secenekler = urun_agaci_servis.kullanim_secenekleri(graf)
        stok = urun_agaci_servis.stok_bul(graf, int(g["stok"])) if (g.get("stok") or "").isdigit() else None
        sonuc = urun_agaci_servis.nerede_kullaniliyor(graf, stok) if stok else None
        if xlsx and sonuc:
            return _xlsx_yanit(urun_agaci_xlsx.kullanim_xlsx(sonuc), f"nerede_kullaniliyor_{stok.kod}")
        ctx.update({"secenekler": secenekler, "stok": stok, "sonuc": sonuc, "sonuc_var": bool(sonuc),
                    "xlsx_url": url(xlsx="1") if sonuc else None,
                    "baslik_yazdir": f"Nerede kullanılıyor: {stok.kod} {stok.ad}" if stok else ""})

    else:
        seri = g.get("seri") if g.get("seri") in seri_defteri.KODLAR else ""
        mod = "maliyet" if g.get("mod") == "maliyet" else "miktar"
        pb = "USD" if g.get("pb") == "USD" else "TL"
        idler = [int(x) for x in g.getlist("urunler") if x.isdigit()]
        urunler, uyari = urun_agaci_servis.karsilastir_urunleri(graf, seri, idler)
        sonuc = urun_agaci_servis.karsilastir(graf, urunler, mod, pb, tarih=fason_tarih) if urunler else None
        kok_gruplar = [x for x in urun_agaci_servis.urun_secenekleri(graf) if x[0] != "Ara parçalar"]
        if xlsx and sonuc:
            sonuclar = [sonuc] if mod == "miktar" else [urun_agaci_servis.karsilastir(graf, urunler, mod, x, tarih=fason_tarih)
                                                        for x in ("TL", "USD")]
            return _xlsx_yanit(urun_agaci_xlsx.karsilastir_xlsx(sonuclar), f"karsilastir_{seri or 'secim'}_{mod}")
        ctx.update({"seri": seri, "seri_listesi": seri_defteri.karsilastir_secenekleri(), "mod": mod, "pb": pb, "pb_url_tl": url(pb="TL"), "pb_url_usd": url(pb="USD"), "urunler_secili": {u.pk for u in urunler}, "uyari": uyari, "sonuc": sonuc,
                    "kok_gruplar": kok_gruplar, "sonuc_var": bool(sonuc), "en_fazla": urun_agaci_servis.KARSILASTIR_EN_FAZLA,
                    "mod_url_miktar": url(mod="miktar"), "mod_url_maliyet": url(mod="maliyet"),
                    "xlsx_url": url(xlsx="1") if sonuc else None,
                    "baslik_yazdir": "Karşılaştırma — " + (urun_agaci_servis.SERI_AD[seri] + " serisi" if seri else f"{len(urunler)} ürün")})
    return render(request, "core/urun_agaci.html", ctx)


# --- Üretim Siparişleri (ÜS; modeli UretimEmri — ekran kodu geçmişten `uretim_emirleri`) ---
UTS_SUZGEC = (("AKTIF", "Açık + Sevk bekliyor"), ("ACIK", "Açık (üretimde)"), ("SEVK", "Sevk bekliyor"), ("KAPALI", "Tamamlandı"), ("IPTAL", "İptal"), ("TUMU", "Tümü"))


@ekran_gerekli("uretim_emirleri")
def uretim_emirleri(request):
    """ÜS listesi: süzgeç varsayılan AKTIF = Açık + Sevk bekliyor (``Sevk bekliyor`` türetilir: üretimi bitmiş, sevk edilmemiş siparişli ÜS). Açık/Sevk bekliyor listeleri
    ``uretim.siralama`` ile (Acil → termin → tarih); Tamamlandı / İptal / Tümü yeni tarih önce. Faz 2: süzgeç çipleri (Müşteri / Stok için, Termini geçen, Eksik malzeme,
    Bekleyen malzeme, Acil) bellekte uygulanır (ek sorgu yok); satırda termin + kalan gün ve darboğaz istasyonu."""
    g = request.GET
    ara = (g.get("ara") or "").strip()
    durum = (g.get("durum") or "").strip().upper() if "durum" in g else "AKTIF"
    if durum == "":
        durum = "TUMU"
    if durum not in dict(UTS_SUZGEC):
        durum = "AKTIF"
    tur = g.get("tur") if g.get("tur") in ("musteri", "stok") else ""
    f_gecen, f_eksik, f_bekleyen, f_acil = g.get("termin") == "gecen", g.get("eksik") == "1", g.get("bekleyen") == "1", g.get("acil") == "1"
    sql_durum = {"AKTIF": UretimEmri.Durum.ACIK, "ACIK": UretimEmri.Durum.ACIK, "SEVK": UretimEmri.Durum.ACIK,
                 "KAPALI": UretimEmri.Durum.KAPALI, "IPTAL": UretimEmri.Durum.IPTAL}.get(durum)
    siralama = uretim_servis.siralama() if durum in ("AKTIF", "ACIK", "SEVK") else ["-yil", "-sira"]
    qs = (UretimEmri.objects.filter(silindi=False)
         .select_related("depo", "kaynak_siparis__cari", "kaynak_siparis__aday_musteri")
         .prefetch_related(Prefetch(
             "kalemler",
             queryset=UretimEmriKalemi.objects.filter(silindi=False).select_related("hedef_urun", *us_yukle_servis.derin("varyant"))))
         .order_by(*siralama))
    if sql_durum:
        qs = qs.filter(durum=sql_durum)
    if ara:
        buyuk = buyuk_harf_tr(ara)
        qs = qs.filter(
            Q(no__icontains=ara) | Q(kalemler__hedef_urun__kod__icontains=ara)
            | Q(kalemler__hedef_urun__ad__contains=buyuk) | Q(depo__kod__icontains=ara)
            | Q(depo__ad__contains=buyuk) | Q(kaynak_siparis__belge_no__icontains=ara)
            | Q(kaynak_siparis__cari__unvan__contains=buyuk) | Q(kaynak_siparis__cari__kod__icontains=ara)).distinct()
    liste = list(qs)
    ozet = uretim_servis.uretim_emirleri_ozet(liste)                      # toplu: ilerleme / mamul % / iş % / sevk bekliyor / silinebilir (emir başına sorgu yok)
    if durum in ("ACIK", "SEVK"):                                         # türetilmiş durum: SQL'de değil, özetten
        liste = [e for e in liste if ozet[e.pk]["sevk_bekliyor"] == (durum == "SEVK")]
    # Rozet sayıları (eksik malzeme / satınalmadan / fasondan / fason emri gerekli) + darboğaz: açık ÜS'lerin TOPLU yükleyicisi — sorgu sayısı ÜS sayısından bağımsız, GET yazmaz
    acik_liste = [e for e in liste if e.durum == UretimEmri.Durum.ACIK]
    toplu = us_liste_servis.ListeYukleme(acik_liste) if acik_liste else None
    graf = urun_agaci_servis.graf_yukle() if any(not e.varyantli_plan for e in acik_liste) else None          # yalnız kart bazlı (eski) planlı açık ÜS varsa
    bugun = tr_bugun()
    emirler = []
    for e in liste:
        kalemler = list(e.kalemler.all())
        sip = e.kaynak_siparis
        musteri = sip.cari.unvan if sip is not None and sip.cari_id else ("Stok için üretim" if sip is None else (sip.aday_musteri.unvan if sip.aday_musteri_id else "—"))
        termin = uretim_servis.etkin_termin(e)
        o = ozet[e.pk]
        eksikler = uretim_servis.uretim_emri_eksikleri(e, graf=graf, yukle=toplu.icin(e) if toplu is not None else None)
        acik = e.durum == UretimEmri.Durum.ACIK
        kalan = (termin - bugun).days if (termin and acik) else None
        eksik_sayisi = sum(1 for x in eksikler if x["tur"] in ("SATINALMA", "STOKLU"))            # gerçek eksik; fason siparişinden beklenen sayılmaz
        fason_bekleyen = sum(1 for x in eksikler if x["tur"] == "FASON_SIPARIS")
        satinalma_bekleyen = sum(1 for x in eksikler if x["tur"] == "SATINALMA_SIPARIS")
        emirler.append({
            "e": e, "musteri": musteri, "siparisli": sip is not None, "sip_no": (sip.belge_no or f"#{sip.pk}") if sip is not None else "",
            "kalem_sayisi": len(kalemler), "toplam_miktar": sum((k.hedef_miktar for k in kalemler), Decimal("0")),
            "termin": termin, "termin_gecmis": bool(termin and termin < bugun and acik),
            "kalan_gun": kalan, "kalan_metin": ("" if kalan is None else f"{-kalan} gün geçti" if kalan < 0 else "bugün" if kalan == 0 else f"{kalan} gün kaldı"),
            "darbogaz": toplu.darbogaz(e.pk) if (toplu is not None and acik) else None,
            "acil": e.oncelik == UretimEmri.Oncelik.ACIL, "sevk_bekliyor": o["sevk_bekliyor"],
            "silinebilir": o["silinebilir"], "ilerleme": o["ilerleme"], "yuzde": o["yuzde"] if e.durum != UretimEmri.Durum.IPTAL else Decimal("0"),
            "is_yuzde": o["is_yuzde"],
            "tamamlandi": e.durum == UretimEmri.Durum.KAPALI and sip is None and not e.sevk_dusen,       # tamamlanmış stok ÜS'si: ayırmalar serbest
            "eksik_sayisi": eksik_sayisi, "fason_bekleyen": fason_bekleyen, "satinalma_bekleyen": satinalma_bekleyen,
            "bekleyen_var": bool(fason_bekleyen or satinalma_bekleyen),
            "fason_emri_gerekli": sum(1 for x in eksikler if x["tur"] == "FASON_EMRI_GEREKLI"),
            "arama": " ".join([e.no, musteri, e.depo.kod, e.depo.ad, (sip.belge_no or "") if sip is not None else ""] + [f"{k.hedef_urun.kod} {k.hedef_urun.ad}" for k in kalemler])})
    # süzgeç çipleri: sayılar (çipler uygulanmadan önceki küme), sonra bellekte süzme
    sayilar = {"musteri": sum(1 for s in emirler if s["siparisli"]), "stok": sum(1 for s in emirler if not s["siparisli"]), "gecen": sum(1 for s in emirler if s["termin_gecmis"]),
               "eksik": sum(1 for s in emirler if s["eksik_sayisi"] > 0), "bekleyen": sum(1 for s in emirler if s["bekleyen_var"]), "acil": sum(1 for s in emirler if s["acil"])}
    emirler = [s for s in emirler if (not tur or s["siparisli"] == (tur == "musteri")) and (not f_gecen or s["termin_gecmis"]) and (not f_eksik or s["eksik_sayisi"] > 0)
               and (not f_bekleyen or s["bekleyen_var"]) and (not f_acil or s["acil"])]

    def url(**ek):
        d = {"ara": ara, "durum": durum, "tur": tur, "termin": "gecen" if f_gecen else "", "eksik": "1" if f_eksik else "", "bekleyen": "1" if f_bekleyen else "", "acil": "1" if f_acil else ""}
        d.update(ek)
        return "?" + urlencode({k: v for k, v in d.items() if v})

    suzgecler = [
        {"ad": "Müşteri", "sayi": sayilar["musteri"], "aktif": tur == "musteri", "url": url(tur="" if tur == "musteri" else "musteri"), "ipucu": "Satış siparişine bağlı üretimler"},
        {"ad": "Stok için", "sayi": sayilar["stok"], "aktif": tur == "stok", "url": url(tur="" if tur == "stok" else "stok"), "ipucu": "Siparişsiz, stok için açılan üretimler"},
        {"ad": "Termini geçen", "sayi": sayilar["gecen"], "aktif": f_gecen, "url": url(termin="" if f_gecen else "gecen"), "ipucu": "Açık, termini bugünden önce olan"},
        {"ad": "Eksik malzeme", "sayi": sayilar["eksik"], "aktif": f_eksik, "url": url(eksik="" if f_eksik else "1"), "ipucu": "Satınalma ya da stoklu ara mamul eksiği olan (kırmızı rozet)"},
        {"ad": "Bekleyen malzeme", "sayi": sayilar["bekleyen"], "aktif": f_bekleyen, "url": url(bekleyen="" if f_bekleyen else "1"), "ipucu": "Satınalmadan ya da fasondan bekleniyor"},
        {"ad": "Acil", "sayi": sayilar["acil"], "aktif": f_acil, "url": url(acil="" if f_acil else "1"), "ipucu": "Önceliği Acil olan"},
    ]
    chip_gizli = {k: v for k, v in (("tur", tur), ("termin", "gecen" if f_gecen else ""), ("eksik", "1" if f_eksik else ""), ("bekleyen", "1" if f_bekleyen else ""),
                                    ("acil", "1" if f_acil else "")) if v}
    return render(request, "core/uretim_emirleri.html", {"emirler": emirler, "ara": ara, "durum": durum, "durumlar": UTS_SUZGEC, "suzgecler": suzgecler,
                                                         "chip_gizli": chip_gizli, "chip_aktif": bool(chip_gizli)})


# --- "Stoktan karşıla" sorusu (ÜS aç / siparişten aç / revize / sipariş revize): kaydetmeden önce kalem başına ön izleme + seçim onayı ---
def _stoktan_secimleri(post, onizleme):
    """POST'taki seçimleri (stoktan_mod_<i>, stoktan_miktar_<i>) okur, yeniden gösterim için satırlara işler; (mod, miktar) listesi döner."""
    secimler = []
    for r in onizleme:
        i = r["sira"]
        mod = post.get(f"stoktan_mod_{i}") or r["secim_mod"]
        miktar = post.get(f"stoktan_miktar_{i}") or r["secim_miktar"]
        r["secim_mod"], r["secim_miktar"] = mod, miktar
        secimler.append((mod, miktar))
    return secimler


def _stoktan_coz(request, onizleme):
    """Ön izlemede soru varsa: onay yoksa None (ekran gösterilir); onay varsa ``stoktan`` sözlüğü. Soru yoksa ({} , True) — doğrudan kaydet."""
    if not uretim_servis.stoktan_sorusu_var(onizleme):
        return {}, True
    secimler = _stoktan_secimleri(request.POST, onizleme)
    if request.POST.get("secim_onay") != "1":
        return None, False
    return uretim_servis.stoktan_secimleri_coz(onizleme, secimler), True


def _us_varyant_meta(varyantli_plan: bool) -> dict:
    """Satır JS'i (core/_varyant_js.html) için: varyantlı planlama KAPALIyken varyant seçimi gösterilmez (ÜS kart bazında planlanır, varyant yok sayılır)."""
    return varyant_servis.varyant_meta() if varyantli_plan else {"etiket": {}, "degerler": [], "stoklar": {}}


def _us_kalemleri(formset, *, kullanici, ham: bool, varyantli: bool) -> list:
    """Formset → servis kalemleri. Varyantlı planda varyantlı kartın satır varyantı: ``ham`` (Önizle) 'v:…' metni olduğu gibi (HİÇBİR ŞEY YAZILMAZ), değilse ``secim_coz``
    (kombinasyonu bulur ya da açar — yalnız kaydederken). Varyantsız kart / kapalı planda varyant yok sayılır."""
    kalemler = []
    for f in formset:
        if not f.dolu_mu():
            continue
        urun = f.cleaned_data["hedef_urun"]
        satir = {"hedef_urun_id": urun.pk, "hedef_miktar": f.cleaned_data["hedef_miktar"]}
        deger = (f.cleaned_data.get("varyant") or "").strip()
        if deger and varyantli and urun.varyantli:
            if ham:
                satir["varyant"] = deger
            else:
                satir["varyant_id"] = varyant_servis.secim_coz(urun, deger, kullanici)
        kalemler.append(satir)
    return kalemler


@ekran_gerekli("uretim_emirleri")
def uretim_emri_ekle(request):
    onizleme = None
    plan_onizleme = None
    varyantli = planlama_varyant_servis.acik()
    if request.method == "POST":
        bform = UretimEmriBaslikForm(request.POST)
        formset = UretimEmriKalemSatirFormSet(request.POST, prefix="satir")
        if bform.is_valid() and formset.is_valid():
            cd = bform.cleaned_data
            try:
                if request.POST.get("onizle"):
                    # ÖNİZLE: açılacak istasyon emirleri / ayrılacak stok / eksik malzeme — HİÇBİR KAYIT YAZMAZ (core.services.us_onizleme)
                    plan_onizleme = us_onizleme_servis.onizle(kalemler=_us_kalemleri(formset, kullanici=request.user, ham=True, varyantli=varyantli), kullanici=request.user)
                else:
                    kalemler = _us_kalemleri(formset, kullanici=request.user, ham=False, varyantli=varyantli)
                    # Stok için ÜS: kök hedef kendi stoğundan karşılanmaz (soru yok) — bkz. uretim.stok_icin_tavan
                    emir = uretim_servis.uretim_emri_olustur(
                        kalemler=kalemler, depo_id=cd["depo"].pk, tarih=cd["tarih"],
                        aciklama=cd.get("aciklama", ""), kullanici=request.user, termin=cd.get("termin"), oncelik=cd.get("oncelik") or UretimEmri.Oncelik.NORMAL)
                    messages.success(
                        request, f"Üretim siparişi açıldı: {emir.no} — hedefin tamamı üretilecek (stok için), alt bileşenler için stok ayrıldı, istasyon emirleri oluşturuldu.")
                    return redirect("core:uretim_emri_detay", pk=emir.pk)
            except (uretim_servis.UretimHatasi, varyant_servis.VaryantHatasi) as e:
                bform.add_error(None, str(e))
    else:
        bform = UretimEmriBaslikForm()
        ilk = []
        urun, miktar = request.GET.get("urun", ""), request.GET.get("miktar", "")
        if urun.isdigit():                                                         # kritik stok önerisi: ?urun=<pk>&miktar=<m> ön dolu
            try:
                ilk = [{"hedef_urun": int(urun), "hedef_miktar": Decimal(miktar.replace(",", ".")) if miktar else None}]
            except (InvalidOperation, ValueError):
                ilk = [{"hedef_urun": int(urun)}]
        formset = UretimEmriKalemSatirFormSet(prefix="satir", initial=ilk)
    return render(request, "core/uretim_emri_form.html", {"bform": bform, "formset": formset, "onizleme": onizleme, "onay_etiket": "Seçimi Onayla ve Siparişi Aç",
                                                          "varyant_meta": _us_varyant_meta(varyantli), "plan_onizleme": plan_onizleme, "onizle_acik": True})


def _tarih_goster(iso):
    return datetime.date.fromisoformat(iso).strftime("%d.%m.%Y") if iso else "—"


def _termin_oncelik_farklari(once, sonra) -> list:
    """{"termin": iso|None, "oncelik": kod} önce/sonra → ["Termin: 12.11.2026 → 15.11.2026", "Öncelik: Normal → Acil"] (yalnız değişenler)."""
    farklar = []
    if (once or {}).get("termin") != (sonra or {}).get("termin"):
        farklar.append(f"Termin: {_tarih_goster((once or {}).get('termin'))} → {_tarih_goster((sonra or {}).get('termin'))}")
    if (once or {}).get("oncelik") != (sonra or {}).get("oncelik"):
        etiket = dict(UretimEmri.Oncelik.choices)
        farklar.append(f"Öncelik: {etiket.get((once or {}).get('oncelik'), '—')} → {etiket.get((sonra or {}).get('oncelik'), '—')}")
    return farklar


def _revizyon_satirlari(emir):
    """Revize geçmişi: her olay için (revizyon, kalem/termin/öncelik değişim satırları). REVIZE'de önce/sonra kalem miktarları ("KOD: 3 → 5") çıkarılır; REVIZE ve
    DUZENLEME'de termin/öncelik değişikliği ("Termin: a → b"). Kullanıcı ve zaman satırın ``created_by`` / ``created_at`` alanlarından."""
    sonuc = []
    for r in emir.revizyonlar.select_related("created_by"):
        farklar = []
        if r.tur == "REVIZE":
            once = {k["stok"]: k["miktar"] for k in (r.detay.get("once") or {}).get("kalemler", [])}
            sonra = {k["stok"]: k["miktar"] for k in (r.detay.get("sonra") or {}).get("kalemler", [])}
            for kod in sorted(set(once) | set(sonra)):
                if once.get(kod) != sonra.get(kod):
                    farklar.append(f"{kod}: {once.get(kod, '—')} → {sonra.get(kod, '—')}")
            to = r.detay.get("termin_oncelik") or {}
            farklar += _termin_oncelik_farklari(to.get("once"), to.get("sonra"))
        elif r.tur == "DUZENLEME":
            farklar += _termin_oncelik_farklari(r.detay.get("once"), r.detay.get("sonra"))
        elif r.tur == "FASON_EMRI":
            d = r.detay or {}
            farklar.append(f"{d.get('ie', '')}: planlanan {d.get('once', '—')} → {d.get('sonra', '—')} ({d.get('durum_once') or 'yeni'} → {d.get('durum_sonra', '')})")
        elif r.tur in ("FIRE_EK_PLAN", "FIRE_GERI_ALMA"):
            if r.detay.get("hata"):
                farklar.append(f"Yapılamadı: {r.detay['hata']}")
            for a in r.detay.get("ayirma", []):
                farklar.append(f"Ayırma {'−' if r.tur == 'FIRE_GERI_ALMA' else '+'}{a['miktar']}: {a['kod']}{' [' + a['varyant'] + ']' if a.get('varyant') else ''}")
            for f in r.detay.get("fason_siparis", []):
                farklar.append(f"Fason siparişi rezervi {'−' if r.tur == 'FIRE_GERI_ALMA' else '+'}{f['miktar']}: {f['kod']}")
            for x in r.detay.get("istasyon_emirleri", []):
                farklar.append(f"{x['no']}: planlanan {x['once']} → {x['sonra']}")
        sonuc.append((r, farklar))
    return sonuc


@ekran_gerekli("uretim_emirleri")
def uretim_emri_detay(request, pk):
    # 2026-10-14: sorgu sayısı emir/kalem/varyant sayısından BAĞIMSIZ (core.services.us_detay_yukle — toplu yükleyici); GET hiçbir kayıt oluşturmaz
    emir = get_object_or_404(
        UretimEmri.objects.select_related("depo", "kaynak_siparis", "kaynak_siparis__cari")
        .prefetch_related(Prefetch("kalemler", queryset=UretimEmriKalemi.objects.select_related("hedef_urun", *us_yukle_servis.derin("varyant")))),
        pk=pk, silindi=False)
    ayirmalar = list(stok_ayirma_servis.emir_ayirmalari(emir).select_related(*us_yukle_servis.derin("varyant")))
    for a in ayirmalar:                                                   # varyantlı planda ayırma satırı varyantıyla gösterilir
        a.varyant_etiketi = varyant_servis.varyant_kisa(a.varyant) if (emir.varyantli_plan and a.varyant_id) else ""
    kalem_satirlari = []
    tamamlandi = emir.durum == UretimEmri.Durum.KAPALI and uretim_servis.stok_us_mu(emir) and not emir.sevk_dusen   # stok ÜS'si %100: ayırmalar serbest
    for k, ayrilan_k, sevk_k in uretim_servis.kalem_ayrilan_sevk(emir, ayirmalar):
        hazir = ayrilan_k + sevk_k
        yuzde = min(Decimal("100"), hazir * 100 / k.hedef_miktar) if k.hedef_miktar else Decimal("0")
        if tamamlandi:
            yuzde = Decimal("100")                                                    # kapanmış stok ÜS'sinde ayırmalar serbest bırakılır: satır ilerlemesi de genel %100 ile tutarlı
        # Üretilecek, İlerleme ile AYNI mantık (2026-11-11): açık ÜS'de hedef − hazır (ayrılan + sevk); kapanmış stok ÜS'si 0; kapalı/iptal diğerlerinde eski snapshot (hedef − eldeki ayrılan).
        if emir.durum == UretimEmri.Durum.ACIK:
            uretilecek = max(Decimal("0"), k.hedef_miktar - ayrilan_k - sevk_k)
        elif tamamlandi:
            uretilecek = Decimal("0")
        else:
            uretilecek = max(Decimal("0"), k.hedef_miktar - k.eldeki_ayrilan)
        kalem_satirlari.append({"k": k, "ayrilan": ayrilan_k, "sevk": sevk_k, "varyant": varyant_servis.varyant_kisa(k.varyant) if k.varyant_id else "",
                                "uretilecek": uretilecek, "yuzde": yuzde, "yuzde_css": us_detay_servis.css_yuzde(yuzde)})
    hatalar = request.session.pop("uret_hata", {})
    yukle = us_yukle_servis.Yukleme(emir, ayirmalar)
    gruplar = yukle.gruplar(hatalar)                                                  # istasyon bazında katlanır gruplar (üretim sırası)
    emirler = [s for g in gruplar for s in g["satirlar"]]
    kayit_sayisi = us_detay_servis.kayit_sayilari(emir)                                 # tek aggregate (eski: 3 sayım)
    revize_url = None
    if emir.durum == UretimEmri.Durum.ACIK:
        revize_url = (reverse("core:siparis_revize", args=[emir.kaynak_siparis_id]) if emir.kaynak_siparis_id
                      else reverse("core:uretim_emri_revize", args=[emir.pk]))
    eksikler, eksik_tablosu = yukle.eksik_ve_tablo()
    # 2026-10-14 yeniden tasarım: üst bant + akış şeridi + sekmeler (core.services.us_detay — yalnız görünüm verisi; sorgu sayısı eskisinden az)
    bugun_tarih = tr_bugun()
    bant = us_detay_servis.bant(emir, bugun_tarih, eksikler)
    seritler = us_detay_servis.akis_seridi(gruplar, us_detay_servis.eksik_istasyonlari(gruplar, eksikler, yukle.ops))
    ilerleme = us_detay_servis.ilerleme(gruplar, kayit_sayisi)
    yuzde = us_detay_servis.genel_yuzde(kalem_satirlari, tamamlandi)
    bant["sevk_bekliyor"] = uretim_servis.sevk_bekliyor_mu(emir, ilerleme)
    is_yuzde = us_detay_servis.is_yuzdesi(gruplar)
    irs = uretim_servis.bagli_taslak_irsaliyeler([emir]).get(emir.pk)          # tarih uyarısı: bağlı onaysız irsaliye (tarih seçicilerde veri özniteliği)
    return render(request, "core/uretim_emri_detay.html", {
        "irs_no": irs[0] if irs else "", "irs_tarih": irs[1].isoformat() if irs else "", "irs_tarih_tr": f"{irs[1]:%d.%m.%Y}" if irs else "",
        "emir": emir, "kalemler": kalem_satirlari, "kayit_sayisi": kayit_sayisi, "istasyon_emirleri": emirler, "gruplar": gruplar, "tamamlandi": tamamlandi,
        "toplu_uretilebilir": emir.durum == UretimEmri.Durum.ACIK and any(g["uretilebilir"] for g in gruplar), "ayirmalar": ayirmalar,
        "eksikler": eksikler, "eksik_tablosu": eksik_tablosu, "eksiksiz_sayisi": sum(1 for r in eksik_tablosu if r["eksik"] <= 0 and r["fazla"] <= 0),
        "eksikli_sayisi": sum(1 for r in eksik_tablosu if r["eksik"] > 0 or r["fazla"] > 0),
        "yonetici": yonetici_mi(request.user), "fire_notlari": uretim_fire_servis.fire_notlari(emir), "fason_emri_gerekli": bant["fason_emri_gerekli"], "uret_yetkili": ekran_gorebilir(request.user, "operasyon_kayitlari"),
        "bugun": bugun_tarih.isoformat(),
        "revizyonlar": _revizyon_satirlari(emir), "silinebilir": us_detay_servis.silinebilir(emir, yukle.ieler, kayit_sayisi), "revize_url": revize_url,
        "ilerleme": ilerleme, "bant": bant, "seritler": seritler, "yuzde": yuzde, "yuzde_css": us_detay_servis.css_yuzde(yuzde),
        "sekme": us_detay_servis.sekme_sec(request.GET.get("sekme"), bool(hatalar)), "kayitlar": us_detay_servis.son_kayitlar(emir),
        "kayit_adet": us_detay_servis.KAYIT_ADET, "gruplar_sirali": sorted(gruplar, key=lambda g: g["tamam"]),         # açık gruplar üstte (sıra korunur)
        "acik_emir_sayisi": sum(1 for g in gruplar for s in g["satirlar"] if s["ie"].durum in ("BEKLIYOR", "BASLADI")),
        "malzeme_sayisi": len(eksikler), "is_yuzde": is_yuzde, "is_yuzde_css": us_detay_servis.css_yuzde(is_yuzde or 0),
        "oncelik_secenekleri": UretimEmri.Oncelik.choices})


@yonetici_gerekli
def uretim_emri_fason_emri(request, pk):
    """Eksik tablosundaki "Fason emri aç / güncelle" (yalnız yönetici, POST): fason istasyon emrini o anki ÜS ihtiyacı kadar açar/günceller (``uretim.fason_emri_ac``);
    fason emri ÜS açılış/revize/fire ile KENDİLİĞİNDEN açılmaz ya da değişmez. Satınalma/fason BELGESİ açmaz."""
    emir = get_object_or_404(UretimEmri, pk=pk, silindi=False)
    geri = reverse("core:uretim_emri_detay", args=[emir.pk]) + "?sekme=malzeme"
    if request.method != "POST":
        return redirect(geri)
    try:
        ie = uretim_servis.fason_emri_ac(emir, operasyon_id=request.POST.get("operasyon"), cikti_varyant_id=request.POST.get("varyant"), kullanici=request.user)
    except (uretim_servis.UretimHatasi, ValueError, TypeError) as e:
        messages.error(request, str(e) or "Fason emri açılamadı.")
        return redirect(geri)
    messages.success(request, f"Fason emri {ie.no} ({ie.operasyon.cikti.kod}): planlanan {ie.planlanan.normalize():f} çalıştırma"
                              f"{' — iptal edildi (ihtiyaç kalmadı)' if ie.durum == 'IPTAL' else ''}. ÜS geçmişine yazıldı.")
    return redirect(geri)


@ekran_gerekli("uretim_emirleri")
def uretim_emri_termin_oncelik(request, pk):
    """Detay sayfasından revize açmadan termin/öncelik değiştirir (plan dokunulmaz); değişiklik geçmişe kim/ne zaman/eski → yeni yazılır."""
    emir = get_object_or_404(UretimEmri, pk=pk, silindi=False)
    geri = reverse("core:uretim_emri_detay", args=[emir.pk])
    if request.method != "POST":
        return redirect(geri)
    ham = (request.POST.get("termin") or "").strip()
    termin = _iso_tarih(ham) if ham else None
    if ham and termin is None:
        messages.error(request, "Termin geçerli bir tarih olmalı.")
        return redirect(geri)
    try:
        degisti = uretim_servis.termin_oncelik_guncelle(emir, termin=termin, oncelik=request.POST.get("oncelik") or UretimEmri.Oncelik.NORMAL, kullanici=request.user)
    except uretim_servis.UretimHatasi as e:
        messages.error(request, str(e))
        return redirect(geri)
    messages.success(request, "Termin/öncelik güncellendi; geçmişe yazıldı." if degisti else "Değişiklik yok.")
    return redirect(geri)


@ekran_gerekli("operasyon_kayitlari")
def uretim_emri_toplu_uret_gorunum(request, pk):
    """"Bu istasyonu üret" (``istasyon``=pk) / "Tümünü üret": ÜS'nin açık, fason olmayan istasyon emirlerini istasyon sırasıyla tek tarihle üretir —
    tek atomik işlem (ilk hatada hiçbir şey yazılmaz; hata hangi emir/stokta durduğunu söyler, ilgili satırda da gösterilir)."""
    emir = get_object_or_404(UretimEmri, pk=pk, silindi=False)
    geri = reverse("core:uretim_emri_detay", args=[emir.pk]) + "?sekme=istasyonlar"
    if request.method != "POST":
        return redirect(geri)
    istasyon = request.POST.get("istasyon") or None
    if istasyon is not None and not istasyon.isdigit():
        messages.error(request, "İstasyon geçerli değil.")
        return redirect(geri)
    try:
        tarih = datetime.date.fromisoformat((request.POST.get("tarih") or "").strip()) if (request.POST.get("tarih") or "").strip() else None
        yapilan = uretim_servis.uretim_emri_toplu_uret(emir, istasyon=int(istasyon) if istasyon else None, tarih=tarih, kullanici=request.user, oturum_asma=_oturum_asma(request))
    except uretim_servis.TopluUretimHatasi as e:
        hatalar = request.session.get("uret_hata", {})
        hatalar[str(e.istasyon_emri.pk)] = str(e)
        request.session["uret_hata"] = hatalar
        messages.error(request, f"Toplu üretim yapılmadı — {e}")
        return redirect(f"{geri}#ie-{e.istasyon_emri.pk}")
    except uretim_servis.UretimHatasi as e:
        messages.error(request, str(e))
        return redirect(geri)
    except ValueError:
        messages.error(request, "Tarih geçerli değil.")
        return redirect(geri)
    kapsam = f"{yapilan[0][0].istasyon.kod} {yapilan[0][0].istasyon.ad}" if istasyon else "tüm istasyonlar"
    messages.success(request, f"{len(yapilan)} istasyon emri üretildi ({kapsam}): " + ", ".join(f"{ie.no} → {k.no}" for ie, k in yapilan)
                     + " — kayıtlar onaylandı, stok hareketleri yazıldı.")
    irs_uyari = uretim_servis.irsaliye_tarih_uyarisi(emir, tarih)
    if irs_uyari:
        messages.warning(request, irs_uyari)
    return redirect(geri)


@ekran_gerekli("uretim_emirleri")
def uretim_emri_sil_gorunum(request, pk):
    emir = get_object_or_404(UretimEmri, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            uretim_servis.uretim_emri_sil(emir, kullanici=request.user)
        except uretim_servis.UretimHatasi as e:
            messages.error(request, str(e))
            return redirect("core:uretim_emri_detay", pk=emir.pk)
        messages.success(request, "Üretim siparişi ve bağlı taslak kayıtlar kalıcı olarak silindi.")
        return redirect("core:uretim_emirleri")
    return redirect("core:uretim_emri_detay", pk=emir.pk)


@ekran_gerekli("uretim_emirleri")
def uretim_emri_iptal_gorunum(request, pk):
    emir = get_object_or_404(UretimEmri, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            uretim_servis.uretim_emri_iptal(emir, kullanici=request.user)
            messages.success(request, "Üretim siparişi iptal edildi; ayrılan stok serbest kaldı, bitmemiş istasyon emirleri iptal oldu.")
        except uretim_servis.UretimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:uretim_emri_detay", pk=emir.pk)


@ekran_gerekli("uretim_emirleri")
def uretim_emri_revize_gorunum(request, pk):
    """Manuel (siparişsiz) ÜS'nin kalemlerini revize eder; siparişli ÜS sipariş revize ekranına yönlenir (kalemler sipariş kaleminden gelir)."""
    emir = get_object_or_404(UretimEmri, pk=pk, silindi=False)
    if emir.kaynak_siparis_id:
        return redirect("core:siparis_revize", pk=emir.kaynak_siparis_id)
    if emir.durum != UretimEmri.Durum.ACIK:
        messages.error(request, "Yalnız açık üretim siparişi revize edilebilir.")
        return redirect("core:uretim_emri_detay", pk=emir.pk)
    onizleme = None
    if request.method == "POST":
        bform = UretimRevizeBaslikForm(request.POST)
        formset = UretimEmriKalemSatirFormSet(request.POST, prefix="satir")
        if bform.is_valid() and formset.is_valid():
            try:
                kalemler = _us_kalemleri(formset, kullanici=request.user, ham=False, varyantli=emir.varyantli_plan)      # kalem varyantı revizede korunur
                uretim_servis.uretim_emri_revize(emir, kalemler=kalemler, tarih=bform.cleaned_data["tarih"],
                                                 aciklama=bform.cleaned_data.get("aciklama", ""), kullanici=request.user,
                                                 termin=bform.cleaned_data.get("termin"), oncelik=bform.cleaned_data.get("oncelik") or emir.oncelik)   # stok için: kök stoktan karşılanmaz
                messages.success(request, f"{emir.no} revize edildi (revizyon {emir.revizyon_no}).")
                return redirect("core:uretim_emri_detay", pk=emir.pk)
            except (uretim_servis.UretimHatasi, varyant_servis.VaryantHatasi) as e:
                bform.add_error(None, str(e))
    else:
        bform = UretimRevizeBaslikForm(initial={"termin": emir.termin, "oncelik": emir.oncelik})
        formset = UretimEmriKalemSatirFormSet(prefix="satir", initial=[
            {"hedef_urun": k.hedef_urun_id, "hedef_miktar": k.hedef_miktar, "varyant": varyant_servis.secim_degeri(k.varyant_id) if emir.varyantli_plan else ""}
            for k in emir.kalemler.filter(silindi=False).order_by("sira", "pk")])
    return render(request, "core/uretim_emri_form.html", {
        "bform": bform, "formset": formset, "baslik": f"{emir.no} Revize", "geri_url": reverse("core:uretim_emri_detay", args=[emir.pk]),
        "gonder_etiket": "Revize Et", "onizleme": onizleme, "onay_etiket": "Seçimi Onayla ve Revize Et", "varyant_meta": _us_varyant_meta(emir.varyantli_plan),
        "aciklama": "Kalem miktarını artırıp azaltabilir, kalem ekleyip çıkarabilirsiniz. Ayırma ve istasyon emirleri yeniden planlanır; "
                    "sevk/fatura edilmiş miktarın altına inilemez. Bu ÜS'ten zaten üretilmiş mamul (onaylı kayıtlar) yeniden üretilmez, tamamlanmış istasyon emirleri büyütülmez. "
                    "İhtiyaç, revize anındaki (bugünkü) serbest stok ve ayırmalara göre hesaplanır — ÜS'nin ilk açıldığı günkü stok durumuna göre değil. "
                    "Geçmiş tarihli üretim kayıtları ise kayıt tarihindeki stoğa göre kontrol edilir (\"Bu tarihte yetersiz\" uyarısı bu yüzden çıkabilir)."})


@ekran_gerekli_herhangi("satis_siparisleri", "uretim_emirleri")
def siparis_revize_gorunum(request, pk):
    """Onaylı SATIŞ siparişinin kalemlerini düzenler ve aynı işlemde bağlı açık üretim siparişini revize eder (karar 6)."""
    siparis = get_object_or_404(TeklifSiparis, pk=pk, silindi=False, belge_tur=TeklifSiparis.BelgeTur.SIPARIS, yon=TeklifSiparis.Yon.SATIS)
    emir = siparis.uretim_emirleri.filter(silindi=False, durum=UretimEmri.Durum.ACIK).first()
    if emir is None or siparis.durum != TeklifSiparis.Durum.ONAYLI:
        messages.error(request, "Bu siparişin açık bir üretim siparişi yok; siparişi normal yoldan düzenleyin.")
        return redirect("core:teklif_siparis_detay", pk=siparis.pk)
    onizleme = None
    if request.method == "POST":
        bform = UretimRevizeBaslikForm(request.POST)
        formset = TeklifSiparisKalemFormSet(request.POST, form_kwargs={"yon": siparis.yon})
        if bform.is_valid() and formset.is_valid():
            satirlar = [{"stok_id": f.cleaned_data["stok"].pk, "miktar": f.cleaned_data["miktar"], "birim_fiyat": f.cleaned_data["birim_fiyat"],
                         "iskonto_yuzdesi": f.cleaned_data.get("iskonto_yuzdesi"), "uretim_miktar": f.cleaned_data.get("uretim_miktar"),
                         "varyant": f.cleaned_data.get("varyant")} for f in formset if f.dolu_mu()]
            try:
                kalemler, sk = uretim_servis.siparis_revize_kalemleri(siparis, satirlar)
                onizleme = uretim_servis.stoktan_karsilama_onizleme(kalemler, varyantli=emir.varyantli_plan, haric_emir=emir, siparis_kalemleri=sk,
                                                                    kullanici=request.user)
                stoktan, onayli = _stoktan_coz(request, onizleme)
                if onayli:
                    uretim_servis.siparis_revize(siparis, satirlar=satirlar, tarih=bform.cleaned_data["tarih"],
                                                 aciklama=bform.cleaned_data.get("aciklama", ""), kullanici=request.user, stoktan=stoktan,
                                                 termin=bform.cleaned_data.get("termin"), oncelik=bform.cleaned_data.get("oncelik") or emir.oncelik)
                    emir.refresh_from_db()
                    messages.success(request, f"Sipariş kalemleri güncellendi; {emir.no} revize edildi (revizyon {emir.revizyon_no}).")
                    return redirect("core:uretim_emri_detay", pk=emir.pk)
            except uretim_servis.UretimHatasi as e:
                bform.add_error(None, str(e))
    else:
        bform = UretimRevizeBaslikForm(initial={"termin": emir.termin, "oncelik": emir.oncelik})
        formset = TeklifSiparisKalemFormSet(form_kwargs={"yon": siparis.yon}, initial=[
            {"stok": k.stok_id, "miktar": k.miktar, "birim_fiyat": k.birim_fiyat, "iskonto_yuzdesi": k.iskonto_yuzdesi, "uretim_miktar": k.uretim_miktar,
             "varyant": varyant_servis.secim_degeri(k.varyant_id)}
            for k in siparis.kalemler.filter(silindi=False).select_related("stok")])
    return render(request, "core/siparis_revize.html", {"bform": bform, "formset": formset, "siparis": siparis, "emir": emir, "varyant_meta": varyant_servis.varyant_meta(),
                                                         "iskonto_sutunu": _iskonto_sutunu(siparis.belge_tur, siparis.yon),
                                                         "onizleme": onizleme, "onay_etiket": "Seçimi Onayla ve Revize Et",
                                                         "geri_url": reverse("core:teklif_siparis_detay", args=[siparis.pk])})


# --- İstasyon Emirleri ---
@ekran_gerekli("istasyon_emirleri")
def istasyon_emirleri(request):
    """İstasyon Emirleri: istasyon SEKMELERİ (açık emir sayısıyla) + Tümü; süzgeç ÜS no (``us``; eski ``ara`` da kabul) ve durum (varsayılan açık =
    bekleyen + başlamış, açık ÜS); satır başına tek işlem (Üretildi / Fason dönüş aç / Tamamlandı); seçili (fason olmayan) istasyonda "Bu istasyondaki
    açık emirlerin tümünü üret"."""
    g = request.GET
    us = (g.get("us") or g.get("ara") or "").strip()
    durum = (g.get("durum") or "").strip()
    istasyon_p = (g.get("istasyon") or "").strip()
    istasyonlar = list(uretim_servis.aktif_istasyonlar())
    secili = next((i for i in istasyonlar if istasyon_p.isdigit() and i.pk == int(istasyon_p)), None)
    sayilar = uretim_servis.istasyon_acik_emir_sayilari()
    uretim_emri = g.get("uretim_emri", "") if g.get("uretim_emri", "").isdigit() else ""

    def url(**ek):
        d = {"us": us, "durum": durum, "uretim_emri": uretim_emri, "istasyon": secili.pk if secili else ""}
        d.update(ek)
        d = {k: v for k, v in d.items() if v not in ("", None)}
        return "?" + urlencode(d) if d else "?"

    sekmeler = [{"istasyon": None, "ad": "Tümü", "sayi": sum(sayilar.values()), "aktif": secili is None, "url": url(istasyon="")}] + [
        {"istasyon": i, "ad": f"{i.kod} {i.ad}", "sayi": sayilar.get(i.pk, 0), "aktif": secili is not None and secili.pk == i.pk, "url": url(istasyon=i.pk)}
        for i in istasyonlar]
    qs = (IstasyonEmri.objects.filter(silindi=False, uretim_emri__silindi=False)
         .select_related("uretim_emri", "istasyon", "operasyon__cikti").order_by("-yil", "-sira"))
    if durum == "":
        qs = qs.filter(durum__in=[IstasyonEmri.Durum.BEKLIYOR, IstasyonEmri.Durum.BASLADI], uretim_emri__durum=UretimEmri.Durum.ACIK)   # varsayılan: açık işler
        qs = qs.order_by(*uretim_servis.siralama("uretim_emri__"), "-seviye", "pk")                 # Acil → termin → tarih (ÜS listesi ve atölye ile ortak)
    elif durum in IstasyonEmri.Durum.values:
        qs = qs.filter(durum=durum)
    if istasyon_p.isdigit():
        qs = qs.filter(istasyon_id=int(istasyon_p))                      # bilinmeyen/silinmiş istasyon pk → boş liste (Tümü'ye düşmez)
    if uretim_emri:
        qs = qs.filter(uretim_emri_id=int(uretim_emri))
    if us:
        qs = qs.filter(Q(uretim_emri__no__icontains=us) | Q(no__icontains=us))
    sayfa = Paginator(qs, 50).get_page(g.get("sayfa"))
    hatalar = request.session.pop("uret_hata", {})
    satirlar = [uretim_servis.istasyon_emri_satiri(ie, ie.uretim_emri, hatalar) for ie in sayfa]
    irsaliyeler = uretim_servis.bagli_taslak_irsaliyeler([ie.uretim_emri for ie in sayfa])               # tarih uyarısı: ÜS'nin bağlı onaysız irsaliyesi
    for s in satirlar:
        irs = irsaliyeler.get(s["ie"].uretim_emri_id)
        s["irs_no"], s["irs_tarih"], s["irs_tarih_tr"] = (irs[0], irs[1].isoformat(), f"{irs[1]:%d.%m.%Y}") if irs else ("", "", "")
    uret_yetkili = ekran_gorebilir(request.user, "operasyon_kayitlari")
    toplu_emirler = (uretim_servis.istasyon_toplu_uretilecek_emirler(secili)
                     if secili is not None and not secili.fason and durum == "" and uret_yetkili else [])
    toplu = bool(toplu_emirler)
    toplu_irs = sorted(uretim_servis.bagli_taslak_irsaliyeler([ie.uretim_emri for ie in toplu_emirler]).values(), key=lambda x: x[1])[:1]   # en erken
    toplu_irs = toplu_irs[0] if toplu_irs else None
    return render(request, "core/istasyon_emirleri.html", {
        "toplu_irs_no": toplu_irs[0] if toplu_irs else "", "toplu_irs_tarih": toplu_irs[1].isoformat() if toplu_irs else "",
        "toplu_irs_tarih_tr": f"{toplu_irs[1]:%d.%m.%Y}" if toplu_irs else "",
        "satirlar": satirlar, "sayfa": sayfa, "us": us, "durum": durum, "istasyon": istasyon_p, "secili": secili, "sekmeler": sekmeler,
        "durumlar": IstasyonEmri.Durum.choices, "uretim_emri": uretim_emri, "uret_yetkili": uret_yetkili, "toplu_uretilebilir": toplu,
        "bugun": tr_bugun().isoformat(), "geri": request.get_full_path(), "sayfa_url": url()})


@ekran_gerekli("operasyon_kayitlari")
def istasyon_toplu_uret_gorunum(request, pk):
    """"Bu istasyondaki açık emirlerin tümünü üret": istasyonun tüm açık ÜS'lerdeki emirleri tek tarihle, tek atomik işlemde (ilk hatada hiçbir şey
    yazılmaz; hata mesajda + ilgili satırda)."""
    istasyon = get_object_or_404(IsIstasyonu, pk=pk, silindi=False)
    geri = reverse("core:istasyon_emirleri") + f"?istasyon={istasyon.pk}"
    if request.method != "POST":
        return redirect(geri)
    try:
        ham = (request.POST.get("tarih") or "").strip()
        tarih = datetime.date.fromisoformat(ham) if ham else None
        yapilan = uretim_servis.istasyon_toplu_uret(istasyon, tarih=tarih, kullanici=request.user, oturum_asma=_oturum_asma(request))
    except uretim_servis.TopluUretimHatasi as e:
        hatalar = request.session.get("uret_hata", {})
        hatalar[str(e.istasyon_emri.pk)] = str(e)
        request.session["uret_hata"] = hatalar
        messages.error(request, f"Toplu üretim yapılmadı — {e}")
        return redirect(f"{geri}#ie-{e.istasyon_emri.pk}")
    except uretim_servis.UretimHatasi as e:
        messages.error(request, str(e))
        return redirect(geri)
    except ValueError:
        messages.error(request, "Tarih geçerli değil.")
        return redirect(geri)
    messages.success(request, f"{istasyon.kod} {istasyon.ad}: {len(yapilan)} istasyon emri üretildi — "
                     + ", ".join(f"{ie.uretim_emri.no}/{ie.no} → {k.no}" for ie, k in yapilan) + "; kayıtlar onaylandı, stok hareketleri yazıldı.")
    for emir in {ie.uretim_emri_id: ie.uretim_emri for ie, _k in yapilan}.values():
        irs_uyari = uretim_servis.irsaliye_tarih_uyarisi(emir, tarih)
        if irs_uyari:
            messages.warning(request, f"{emir.no}: {irs_uyari}")
    return redirect(geri)


def _oturum_asma(request):
    """Ofis üretim kaydı engelini (emirde açık iş oturumu) aşma: YALNIZ süper kullanıcı + dolu not (``asma_notu``); diğer yönetici hesapları aşamaz (servis de kontrol eder)."""
    if request.user.is_superuser and (request.POST.get("asma_notu") or "").strip():
        return (request.user, request.POST["asma_notu"].strip())
    return None


def _guvenli_geri(request, varsayilan):
    geri = request.POST.get("geri") or ""
    return geri if geri and url_has_allowed_host_and_scheme(geri, allowed_hosts={request.get_host()}) else varsayilan


@ekran_gerekli("operasyon_kayitlari")
def istasyon_emri_uret_gorunum(request, pk):
    """"Üretildi": istasyon emrinden kayıt açıp onaylar (tek işlem, bkz. uretim_servis.istasyon_emri_uret). Hata satırda gösterilir (oturumda taşınır)."""
    ie = get_object_or_404(IstasyonEmri, pk=pk, silindi=False)
    geri = _guvenli_geri(request, reverse("core:uretim_emri_detay", args=[ie.uretim_emri_id]) + "?sekme=istasyonlar")
    if request.method != "POST":
        return redirect(geri)
    hedef, tarih, hata = None, None, None
    try:
        ham = (request.POST.get("miktar") or "").strip()
        if ham:
            hedef = parse_tr(ham)
        if (request.POST.get("tarih") or "").strip():
            tarih = datetime.date.fromisoformat(request.POST["tarih"].strip())
        kayit, uyari = uretim_servis.istasyon_emri_uret(ie, miktar=hedef, tarih=tarih, kullanici=request.user, oturum_asma=_oturum_asma(request))
    except uretim_servis.UretimHatasi as e:
        hata = str(e)
    except SayiHatasi:
        hata = "Miktar geçerli bir sayı değil."
    except ValueError:
        hata = "Tarih geçerli değil."
    if hata:
        hatalar = request.session.get("uret_hata", {})
        hatalar[str(ie.pk)] = hata
        request.session["uret_hata"] = hatalar
        messages.error(request, f"{ie.no}: üretim yapılmadı (ayrıntı satırda).")
        return redirect(f"{geri}#ie-{ie.pk}")
    messages.success(request, f"{ie.no}: üretildi — {kayit.no} oluşturuldu ve onaylandı; stok hareketleri yazıldı.")
    if uyari:
        messages.warning(request, uyari)
    irs_uyari = uretim_servis.irsaliye_tarih_uyarisi(ie.uretim_emri, tarih)
    if irs_uyari:
        messages.warning(request, irs_uyari)
    return redirect(f"{geri}#ie-{ie.pk}")


# --- Operasyon Kayıtları ---
def _iso_tarih(ham):
    try:
        return datetime.date.fromisoformat((ham or "").strip())
    except ValueError:
        return None


@ekran_gerekli("operasyon_kayitlari")
def operasyon_kayitlari(request):
    """Sade kayıt listesi: Onaylı (varsayılan) / Taslak (yalnız açık taslak varsa — pratikte fason dönüş taslakları) / Tümü (geri alınan kayıtlar
    dahil, rozetli) sekmeleri, özet çipleri, tek satır süzgeç, 50/sayfa. Emirlerden gelen bağlantılar (``?istasyon_emri=``, ``?uretim_emri=``) sekme
    verilmediyse TÜMÜ gösterir. Bağımsız kayıt açma ekranı yok: kayıtlar istasyon emirlerinden ("Üretildi") ve fason dönüşlerden açılır."""
    g = request.GET
    aktif = OperasyonKaydi.objects.filter(silindi=False)
    bugun = tr_bugun()
    hafta_bas = bugun - datetime.timedelta(days=bugun.weekday())
    onayli = aktif.filter(durum=OperasyonKaydi.Durum.ONAYLI)            # onaylı kayıt kilitlidir: updated_at = onay anı
    cipler = {"taslak": aktif.filter(durum=OperasyonKaydi.Durum.TASLAK).count(),
              "bugun": onayli.filter(updated_at__gte=tr_gun_araligi(bugun)[0], updated_at__lt=tr_gun_araligi(bugun)[1]).count(),      # TR günü (UTC ``__date`` değil)
              "hafta": onayli.filter(updated_at__gte=tr_gun_araligi(hafta_bas)[0], updated_at__lt=tr_gun_araligi(bugun)[1]).count()}
    taslak_sekmesi = cipler["taslak"] > 0                                 # açık taslak yoksa sekme gizli
    emirden = bool(g.get("istasyon_emri", "").isdigit() or g.get("uretim_emri", "").isdigit())
    sekme = g.get("sekme") if g.get("sekme") in ("taslak", "onayli", "tumu") else ("tumu" if emirden else "onayli")
    if sekme == "taslak" and not taslak_sekmesi:
        sekme = "onayli"
    taban = OperasyonKaydi.objects.filter(Q(silindi=False) | Q(geri_alan__isnull=False))        # Tümü: geri alınan (soft-silinmiş) kayıtlar da
    kayitlar = (taban.select_related("operasyon__istasyon", "operasyon__cikti", "uretim_emri", "istasyon_emri", "fason_donus", "geri_alan",
                                     "personel", "created_by", "karma")
                .order_by("-yil", "-sira"))
    if sekme == "taslak":
        kayitlar = kayitlar.filter(silindi=False, durum=OperasyonKaydi.Durum.TASLAK)
    elif sekme == "onayli":
        kayitlar = kayitlar.filter(silindi=False, durum=OperasyonKaydi.Durum.ONAYLI)
    istasyon = (g.get("istasyon") or "").strip()
    if istasyon.isdigit():
        kayitlar = kayitlar.filter(operasyon__istasyon_id=int(istasyon))
    bas, bit = _iso_tarih(g.get("bas")), _iso_tarih(g.get("bit"))
    if bas:
        kayitlar = kayitlar.filter(tarih__gte=bas)
    if bit:
        kayitlar = kayitlar.filter(tarih__lte=bit)
    us = (g.get("us") or "").strip()
    if us:
        kayitlar = kayitlar.filter(uretim_emri__no__icontains=us)
    ara = (g.get("ara") or "").strip()
    if ara:
        buyuk = buyuk_harf_tr(ara)
        kayitlar = kayitlar.filter(Q(no__icontains=ara) | Q(operasyon__cikti__kod__icontains=ara) | Q(operasyon__cikti__ad__contains=buyuk)
                                   | Q(istasyon_emri__no__icontains=ara) | Q(fason_donus__no__icontains=ara))
    filtre = {}
    if g.get("uretim_emri", "").isdigit():
        filtre["uretim_emri"] = int(g["uretim_emri"])
        kayitlar = kayitlar.filter(uretim_emri_id=filtre["uretim_emri"])
    if g.get("istasyon_emri", "").isdigit():
        filtre["istasyon_emri"] = int(g["istasyon_emri"])
        kayitlar = kayitlar.filter(istasyon_emri_id=filtre["istasyon_emri"])
    emir = g.get("emir") or ""
    if emir == "bagimsiz":                                                  # eski bağlantı adı
        emir = "emirsiz"
    if emir == "ie":                                                        # istasyon emirli
        kayitlar = kayitlar.filter(istasyon_emri__isnull=False)
    elif emir == "emirsiz":                                                 # ÜS/IE/fason yok
        kayitlar = kayitlar.filter(uretim_emri__isnull=True, istasyon_emri__isnull=True, fason_cari__isnull=True, fason_donus__isnull=True)
    elif emir == "fason":
        kayitlar = kayitlar.filter(Q(fason_cari__isnull=False) | Q(fason_donus__isnull=False))
    elif emir in ("karma", "karma_atolye", "karma_ofis"):                  # karma kesim kayıtları (atölye / ofis kaynaklı)
        kayitlar = kayitlar.filter(karma__isnull=False)
        if emir != "karma":
            kayitlar = kayitlar.filter(karma__kaynak=KarmaKesim.Kaynak.ATOLYE if emir == "karma_atolye" else KarmaKesim.Kaynak.OFIS)
    else:
        emir = ""
    sayfa = Paginator(kayitlar, 50).get_page(g.get("sayfa"))
    sorgu = {k: v for k, v in g.items() if k != "sayfa" and v}
    return render(request, "core/operasyon_kayitlari.html", {
        "kayitlar": sayfa, "filtre": filtre, "sekme": sekme, "cipler": cipler, "taslak_sekmesi": taslak_sekmesi, "istasyon": istasyon, "emir": emir,
        "emirsiz_yetkili": ekran_gorebilir(request.user, "emirsiz_uretim"),
        "bas": g.get("bas", ""), "bit": g.get("bit", ""),
        "us": us, "ara": ara, "istasyonlar": uretim_servis.aktif_istasyonlar(), "sorgu": urlencode(sorgu),
        "sekme_url": {k: urlencode({**{a: b for a, b in sorgu.items() if a != "sekme"}, "sekme": k}) for k in ("taslak", "onayli", "tumu")}})


def _emirsiz_sayi(ham):
    ham = (ham or "").strip()
    return ham or None


@ekran_gerekli("emirsiz_uretim")
def emirsiz_onizleme(request):
    """Emirsiz üretim formunun canlı uyarıları (JSON; hiçbir şey yazılmaz): açık ÜS'lerde planlı miktar, girdi stok durumu (eldeki / ayrılan / kullanılabilir),
    ayrılmış stok onayı gerekip gerekmediği, çıktı kartının varyantları."""
    g = request.GET
    op = Operasyon.objects.filter(pk=g.get("operasyon") or 0, silindi=False).first()
    cevap = {"hata": "", "planli": [], "planli_toplam": "0", "girdiler": [], "ayrilmis_gerekli": False, "varyantlar": []}
    if op is None:
        return JsonResponse(cevap)
    cevap["varyantlar"] = uretim_servis.emirsiz_varyant_secenekleri(op.cikti_id)
    s = uretim_servis.emirsiz_onizleme(operasyon_id=op.pk, saglam=_emirsiz_sayi(g.get("saglam")), fire=_emirsiz_sayi(g.get("fire")),
                                       cikti_varyant_id=int(g["varyant"]) if (g.get("varyant") or "").isdigit() else None,
                                       depo_id=int(g["depo"]) if (g.get("depo") or "").isdigit() else None)
    f = lambda d: format(d.normalize(), "f")
    cevap.update(hata=s["hata"], planli=[{**x, "adet": f(x["adet"])} for x in s["planli"]], planli_toplam=f(s["planli_toplam"]),
                 girdiler=[{"kod": x["stok"].kod, "ad": x["stok"].ad, "varyant": x["varyant"], "gerekli": f(x["gerekli"]), "eldeki": f(x["eldeki"]),
                            "ayrilan": f(x["ayrilan"]), "kullanilabilir": f(x["kullanilabilir"])} for x in s["girdiler"]],
                 ayrilmis_gerekli=s["ayrilmis_gerekli"])
    return JsonResponse(cevap)


@ekran_gerekli("emirsiz_uretim")
def emirsiz_uretim(request):
    """+ Yeni Kayıt: iş emrine / ÜS'ye bağlı olmayan operasyon kaydı (``uretim.emirsiz_uret``): mevcut onay servisiyle hemen onaylanır, stoğa girer."""
    ayrilmis = []
    if request.method == "POST":
        form = OperasyonEmirsizForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                kayit, planli = uretim_servis.emirsiz_uret(
                    operasyon_id=cd["operasyon"].pk, depo_id=cd["depo"].pk, tarih=cd["tarih"], saglam=cd["saglam"], fire=cd.get("fire"),
                    cikti_varyant_id=cd["varyant"].pk if cd.get("varyant") else None, personel=cd.get("personel"), aciklama=cd.get("aciklama", ""),
                    kullanici=request.user, ayrilmis_onay=bool(cd.get("ayrilmis_onay")))
                messages.success(request, f"Emirsiz üretim kaydedildi ve stoğa işlendi: {kayit.no}")
                if planli:
                    messages.warning(request, "Not: açık üretim siparişlerinde bu parça için " + ", ".join(
                        f"{x['us']}/{x['ie']} {x['adet'].normalize():f} adet" for x in planli) + " planlı; bu üretim serbest stoğa girdi, planı etkilemez.")
                return redirect("core:operasyon_kaydi_detay", pk=kayit.pk)
            except uretim_servis.AyrilmisStokOnayGerekli as e:
                form.add_error(None, str(e))
                ayrilmis = e.satirlar
            except uretim_servis.UretimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = OperasyonEmirsizForm()
    secili_op = None
    ham_op = form.data.get("operasyon") if form.is_bound else None
    if (ham_op or "").isdigit():
        secili_op = Operasyon.objects.filter(pk=int(ham_op), silindi=False).select_related("cikti").first()
    return render(request, "core/operasyon_emirsiz_form.html", {
        "form": form, "ayrilmis_satirlar": ayrilmis, "varyant_secenekleri": uretim_servis.emirsiz_varyant_secenekleri(secili_op.cikti_id) if secili_op else [],
        "secili_varyant": (form.data.get("varyant") or "") if form.is_bound else ""})


@ekran_gerekli("emirsiz_uretim")
def emirsiz_karma_onizleme(request):
    """Ofis karma kesim formunun canlı önizlemesi (JSON; hiçbir şey yazılmaz): uzunluk + fire dökümü (testere / çene / uç), parça × emir dağılımı, profil stok durumu,
    açık atölye karma oturumu / tekil oturum engeli. GET: ``istasyon``, ``profil``, ``boy``, ``a_<parça stok pk>``."""
    g = request.GET
    if not (g.get("istasyon") or "").isdigit() or not (g.get("profil") or "").isdigit():
        return JsonResponse({"ok": False, "hata": "", "engel": ""})
    adetler = {k[2:]: v for k, v in g.items() if k.startswith("a_")}
    return JsonResponse(karma_servis.ofis_onizleme(int(g["istasyon"]), int(g["profil"]), g.get("boy"), adetler))


@ekran_gerekli("emirsiz_uretim")
def emirsiz_karma(request):
    """Emirsiz Üretim › Karma kesim (ofis): atölyedekiyle AYNI servis (``karma_kesim``), kaynak OFIS; iş oturumu / işçilik süresi yazılmaz. Açık atölye karma oturumu varken
    engellenir (süper kullanıcı notla aşar); başka ÜS'lere ayrılmış profil stoğu için onay kutusu."""
    adetler = {k[2:]: v for k, v in request.POST.items() if k.startswith("a_")} if request.method == "POST" else {}
    onay_gerekli = False
    if request.method == "POST":
        form = OfisKarmaKesimForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            not_ = (cd.get("asma_notu") or "").strip()
            try:
                karma = karma_servis.ofis_karma_kes(
                    istasyon_id=cd["istasyon"].pk, profil_id=cd["profil"].pk, depo_id=cd["depo"].pk, boy_sayisi=cd["boy_sayisi"],
                    satirlar=karma_servis.satirlari_ham_coz(adetler), tarih=cd["tarih"], aciklama=cd.get("aciklama", ""), kullanici=request.user,
                    personel=cd.get("personel"), ayrilmis_onay=bool(cd.get("ayrilmis_onay")),
                    oturum_asma=(request.user, not_) if (not_ and request.user.is_superuser) else None)
                messages.success(request, f"Ofis karma kesim kaydedildi ve stoğa işlendi: {karma.no} · {karma.boy_sayisi} boy, {karma.toplam_adet} parça · "
                                          f"fire {format_tr(karma.fire_mm, 2)} mm (%{format_tr(karma.fire_orani * 100, 2)})")
                return redirect("core:karma_kesim_detay", pk=karma.pk)
            except uretim_servis.AyrilmisStokOnayGerekli as e:
                form.add_error(None, str(e))
                onay_gerekli = True
            except uretim_servis.UretimHatasi as e:
                form.add_error(None, str(e))
    else:
        form = OfisKarmaKesimForm()
    return render(request, "core/operasyon_karma_form.html", {
        "form": form, "harita": karma_servis.harita(), "adetler": adetler, "onay_gerekli": onay_gerekli or bool(form.data.get("ayrilmis_onay")) if form.is_bound else False,
        "super_kullanici": request.user.is_superuser})


@ekran_gerekli("operasyon_kayitlari")
def karma_kesim_listesi(request):
    """ÜRETİM › Karma Kesimler: atölye / ofis karma kesim kayıtları (kaynak, istasyon, profil, boy, parça, fire mm / oranı, giren, durum). Süzgeç: kaynak, istasyon, tarih, ara; ``?geri=1`` geri alınanlar da."""
    g = request.GET
    qs = (KarmaKesim.objects.select_related("istasyon", "profil", "personel", "created_by").order_by("-yil", "-sira"))
    if g.get("geri") != "1":
        qs = qs.filter(silindi=False)
    kaynak = g.get("kaynak") if g.get("kaynak") in KarmaKesim.Kaynak.values else ""
    if kaynak:
        qs = qs.filter(kaynak=kaynak)
    istasyon = (g.get("istasyon") or "").strip()
    if istasyon.isdigit():
        qs = qs.filter(istasyon_id=int(istasyon))
    bas, bit = _iso_tarih(g.get("bas")), _iso_tarih(g.get("bit"))
    if bas:
        qs = qs.filter(tarih__gte=bas)
    if bit:
        qs = qs.filter(tarih__lte=bit)
    ara = (g.get("ara") or "").strip()
    if ara:
        qs = qs.filter(Q(no__icontains=ara) | Q(profil__kod__icontains=ara) | Q(satirlar__stok__kod__icontains=ara)).distinct()
    sayfa = Paginator(qs, 50).get_page(g.get("sayfa"))
    sorgu = {k: v for k, v in g.items() if k != "sayfa" and v}
    return render(request, "core/karma_kesim_listesi.html", {
        "kesimler": sayfa, "kaynak": kaynak, "istasyon": istasyon, "bas": g.get("bas", ""), "bit": g.get("bit", ""), "ara": ara, "geri": g.get("geri") == "1",
        "kaynaklar": KarmaKesim.Kaynak.choices, "istasyonlar": uretim_servis.aktif_istasyonlar(), "sorgu": urlencode(sorgu),
        "emirsiz_yetkili": ekran_gorebilir(request.user, "emirsiz_uretim")})


@ekran_gerekli("operasyon_kayitlari")
def karma_kesim_detay(request, pk):
    """Karma kesim detayı: başlık (kaynak, boy, ayarlar), uzunluk / fire dökümü (testere + çene + uç — stoğa girmez), parça satırları, kayıtlar (parça × emir, profil payı, çıktı
    maliyeti), iş oturumu (atölye) ve "Tümünü geri al"."""
    from core.models import StokHareket
    karma = get_object_or_404(KarmaKesim.objects.select_related("istasyon", "profil", "depo", "personel", "created_by", "updated_by"), pk=pk)
    satirlar = list(karma.satirlar.filter(silindi=False).select_related("stok"))
    for s in satirlar:
        s.toplam_mm = s.adet * s.parca_mm
    kayitlar = []
    for k in karma.kayitlar.select_related("operasyon__cikti", "uretim_emri", "istasyon_emri", "geri_alan").order_by("pk"):
        profil_payi = next((g.gerceklesen_miktar for g in uretim_servis.kaydi_girdi_satirlari(k) if g.girdi_id == karma.profil_id), None)
        tutar = StokHareket.objects.filter(operasyon_kaydi=k, tur=StokHareket.Tur.GIRIS, silindi=False).aggregate(t=Sum("tutar_try"))["t"]
        kayitlar.append({"kayit": k, "profil_payi": profil_payi, "tutar": tutar})
    oturum = IsOturumu.objects.filter(karma_kesim=karma, silindi=False).select_related("baslatan", "sorumlu", "bitiren").first()
    return render(request, "core/karma_kesim_detay.html", {
        "karma": karma, "satirlar": satirlar, "kayitlar": kayitlar, "geri_alindi": karma.silindi,
        "is_oturumu": is_oturumu_servis.ozet(oturum) if oturum is not None else None,
        "toplam_mm": karma.boy_sayisi * karma.boy_mm, "parca_yuzde": (karma.parca_mm * 100 / (karma.boy_sayisi * karma.boy_mm)) if karma.boy_mm else 0})


@ekran_gerekli("operasyon_kayitlari")
def karma_kesim_geri_al(request, pk):
    """Karma kesimi (atölye ya da ofis kaynaklı) BÜTÜN olarak geri alır: tüm kayıtların stok hareketleri, maliyet fişleri, ÜS ayırma / tamamlananı, daraltılan emir planlananı.
    Biri alınamazsa (çıktı başka üretimde kullanıldıysa) hiçbir şey değişmez; hata mesajı gösterilir."""
    karma = get_object_or_404(KarmaKesim, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            karma_servis.karma_geri_al(karma, kullanici=request.user)
            messages.success(request, f"{karma.no}: karma kesimin tüm kayıtları geri alındı (stok hareketleri ve maliyet fişleri geri sarıldı).")
        except uretim_servis.UretimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:karma_kesim_detay", pk=karma.pk)


@ekran_gerekli("operasyon_kayitlari")
def operasyon_kaydi_detay(request, pk):
    """Kayıt detayı; GERİ ALINMIŞ (soft-silinmiş, ``geri_alan`` dolu) kayıt da salt-okunur görünür (kim/ne zaman geri aldı)."""
    kayit = get_object_or_404(OperasyonKaydi.objects.filter(Q(silindi=False) | Q(geri_alan__isnull=False)), pk=pk)
    oturum = IsOturumu.objects.filter(kayit=kayit, silindi=False).select_related("baslatan", "sorumlu", "bitiren").prefetch_related("uyeler__personel").first()
    is_oturumu = is_oturumu_servis.ozet(oturum) if oturum is not None else None
    satirlar = list(uretim_servis.kaydi_girdi_satirlari(kayit))
    for satir in satirlar:                                                # E-6: girdi varyantı (varyantlı planda dolu)
        satir.varyant_etiketi = planlama_varyant_servis.etiket(satir.varyant_id) if satir.varyant_id else ""
    if request.method == "POST" and kayit.durum == OperasyonKaydi.Durum.TASLAK and not kayit.silindi:
        formset = OperasyonKaydiGirdiDuzeltFormSet(request.POST, prefix="gs")
        if formset.is_valid():
            satir_map = {s.pk: s for s in satirlar}
            hata = None
            for f in formset:
                satir = satir_map.get(f.cleaned_data["satir_id"])
                if satir is None:
                    continue
                try:
                    uretim_servis.operasyon_kaydi_girdi_guncelle(
                        satir, gerceklesen_miktar=f.cleaned_data["gerceklesen_miktar"],
                        kullanici=request.user)
                except uretim_servis.UretimHatasi as e:
                    hata = str(e)
                    break
            if hata:
                messages.error(request, hata)
            else:
                messages.success(request, "Miktarlar güncellendi.")
                return redirect("core:operasyon_kaydi_detay", pk=kayit.pk)
    else:
        formset = OperasyonKaydiGirdiDuzeltFormSet(initial=[
            {"satir_id": s.pk, "gerceklesen_miktar": s.gerceklesen_miktar}
            for s in satirlar], prefix="gs")
    maliyetler = [None] * len(satirlar)
    cikti_katmani = None
    if kayit.durum == OperasyonKaydi.Durum.ONAYLI:
        from core.models import StokHareket
        for i, satir in enumerate(satirlar):
            hareket = satir.stok_hareketleri.filter(
                silindi=False, kaynak=StokHareket.Kaynak.URETIM,
                tur=StokHareket.Tur.CIKIS).first()
            if hareket is not None:
                maliyetler[i] = stok_maliyet.hareket_maliyet_durumu(hareket)
        cikti_hareketleri = list(StokHareket.objects.filter(
            operasyon_kaydi=kayit, tur=StokHareket.Tur.GIRIS, silindi=False).select_related("stok").order_by("pk"))
        cikti_katmani = next((h for h in cikti_hareketleri if h.stok_id == kayit.operasyon.cikti_id), None)
        saklanan = {c.stok_id: c for c in kayit.ciktilar.filter(silindi=False)}          # onay anında saklanan boy / pay oranı
        ciktilar = [{"hareket": h, "ana": h.stok_id == kayit.operasyon.cikti_id,
                     "boy_mm": saklanan[h.stok_id].boy_mm if h.stok_id in saklanan else None,
                     "pay": saklanan[h.stok_id].pay_orani * 100 if h.stok_id in saklanan else None}
                    for h in cikti_hareketleri]
    else:
        ciktilar = []
    yan_tanimlar = list(uretim_servis.ek_ciktilar(kayit.operasyon))
    parcala = kayit.operasyon.tur == Operasyon.Tur.PARCALA
    return render(request, "core/operasyon_kaydi_detay.html",
                  {"kayit": kayit, "satirlar": list(zip(satirlar, formset, maliyetler)),
                   "formset": formset, "cikti_katmani": cikti_katmani, "ciktilar": ciktilar, "yan_tanimlar": yan_tanimlar, "parcala": parcala,
                   "cikti_varyant": planlama_varyant_servis.etiket(kayit.cikti_varyant_id) if kayit.cikti_varyant_id else "",
                   "geri_alindi": bool(kayit.silindi and kayit.geri_alan_id), "is_oturumu": is_oturumu})


@ekran_gerekli("operasyon_kayitlari")
def operasyon_kaydi_onayla(request, pk):
    kayit = get_object_or_404(OperasyonKaydi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            uretim_servis.operasyon_kaydi_onayla(kayit, kullanici=request.user)
            messages.success(request, f"{kayit.no} onaylandı; stok hareketleri oluşturuldu.")
        except uretim_servis.UretimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:operasyon_kaydi_detay", pk=kayit.pk)


@ekran_gerekli("operasyon_kayitlari")
def operasyon_kaydi_geri_al_sil(request, pk):
    """Operasyon Kayıtları ekran yetkisi olan herkes (yalnız yönetici değil): ONAYLI kaydın tüm stok hareketlerini (girdi çıkışları + ana/yan çıktı
    girişleri) ve maliyet aktarım fişini geri alıp kaydı siler; geri alan kullanıcı + zaman kayda yazılır (detayda görünür). Çıktı başka yerde
    tüketildiyse servisin hata mesajı gösterilir, hiçbir şey değişmez."""
    kayit = get_object_or_404(OperasyonKaydi.objects.select_related("karma"), pk=pk, silindi=False)
    if request.method != "POST":
        return redirect("core:operasyon_kaydi_detay", pk=kayit.pk)
    if kayit.karma_id:                                                      # karma kesim kaydı tek başına geri alınamaz: grup (profil payı, fire özeti, emir daralması) bütündür
        messages.error(request, f"{kayit.no}, {kayit.karma.no} karma kesiminin bir parçasıdır; tek başına geri alınamaz. Karma kesimi bütün olarak geri alın.")
        return redirect("core:karma_kesim_detay", pk=kayit.karma_id)
    if kayit.durum != OperasyonKaydi.Durum.ONAYLI:
        messages.error(request, "Yalnız onaylı kayıt geri alınıp silinebilir (taslak için 'İptal Et').")
        return redirect("core:operasyon_kaydi_detay", pk=kayit.pk)
    try:
        uretim_servis.operasyon_kaydi_sil(kayit, kullanici=request.user, onayli_geri_al=True)
    except uretim_servis.UretimHatasi as e:
        messages.error(request, str(e))
        return redirect("core:operasyon_kaydi_detay", pk=kayit.pk)
    messages.success(request, f"{kayit.no}: stok hareketleri ve maliyet fişi geri alındı, kayıt silindi (geri alan: {request.user.username}).")
    return redirect("core:operasyon_kayitlari")


@ekran_gerekli("operasyon_kayitlari")
def operasyon_kaydi_sil(request, pk):
    kayit = get_object_or_404(OperasyonKaydi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            uretim_servis.operasyon_kaydi_sil(kayit, kullanici=request.user)
            messages.success(request, "Operasyon kaydı iptal edildi.")
        except uretim_servis.UretimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:operasyon_kayitlari")


# === FATURALAR — Alış/Satış faturası (otomatik yevmiye) ===
FaturaSatirFormSet = formset_factory(FaturaSatirForm, extra=0, min_num=1, validate_min=True)


def _fatura_yon_kod(yon):
    return "alis_faturalari" if yon == FaturaTipi.Yon.ALIS else "satis_faturalari"


def _fatura_liste_url(yon):
    return "core:" + _fatura_yon_kod(yon)


def _fatura_ekle_url(yon):
    return ("core:alis_fatura_ekle" if yon == FaturaTipi.Yon.ALIS
            else "core:satis_fatura_ekle")


def _stok_kdv_tevkifat(yon=None):
    _stoklar = list(Stok.objects.filter(silindi=False).select_related("kdv", "tevkifat"))
    stok_kdv = {str(s.pk): float(s.kdv.oran) if s.kdv_id else 0 for s in _stoklar}
    # stok_id -> tevkifat_id: satır formundaki tevkifat seçicisini stok seçilince ön-doldurmak
    # için (JS); kullanıcı sonra değiştirebilir — oranın kendisi artık `tevkifat_oran`'dan
    # (bkz. _fatura_gider_baglami) seçili tevkifat_id'ye göre okunuyor, stok_id'ye göre değil.
    stok_tevkifat = {str(s.pk): s.tevkifat_id for s in _stoklar if s.tevkifat_id}
    # Yalnız ALIŞ yönünde: stok seçilince alan altında gösterilecek Tedarikçi Ürün Adı
    # (bkz. _stok_meta'daki aynı ayrım, fatura_ekle.html'nin tedarikci-etiket JS'i).
    stok_tedarikci = ({str(s.pk): s.tedarikci_adi for s in _stoklar if s.tedarikci_adi}
                       if yon == "ALIS" else {})
    return stok_kdv, stok_tevkifat, stok_tedarikci


def _tevkifat_initial(satir):
    """Düzenleme formunun tevkifat seçicisi için kayıtlı 3 durumdan hangisini
    göstereceğini çözer. FaturaSatir yalnız `tevkifat_id`'yi (nullable FK) saklar; "boş
    bırakıldı" (stok varsayılanını kullan) ile "açıkça Yok seçildi" ayrımı KAYDEDİLMEZ
    ama şuradan türetilebilir: stoklu bir kalemde satır.tevkifat_id boşken stok kartının
    KENDİ tevkifatı doluysa, bu ancak kullanıcının o anda tevkifatı AÇIKÇA temizlemiş
    olmasıyla açıklanır (boş bırakılsaydı satır.tevkifat_id de stoktan dolardı) — bkz.
    core.services.fatura._tevkifat_coz / core.forms.TEVKIFAT_YOK."""
    if satir.tevkifat_id:
        return str(satir.tevkifat_id)
    if satir.stok_id and satir.stok.tevkifat_id:
        return TEVKIFAT_YOK
    return ""


def _fatura_satir_girdileri(formset, faturasiz=False):
    """Fatura kalem formlarından servis girdisi: stok kalemi ya da (gider faturasında) gider
    hesabı + satırda seçilen KDV oranı. Tip × kalem türü tutarlılığı serviste doğrulanır.
    Tevkifat seçicisi üç değerli (bkz. core.forms.TEVKIFAT_YOK): "" (boş) -> stoklu kalemde
    stok kartının güncel tevkifatı kullanılır (`tevkifat_id`/`tevkifat_yok` ikisi de boş/
    False); TEVKIFAT_YOK -> `tevkifat_yok=True` (stok kartında tanımlı olsa bile
    uygulanmaz); <pk> -> `tevkifat_id` o orana işaret eder.
    KDV: satırda seçilen oran AYNEN servise gider (stok kartı yalnız forma varsayılan olarak gelir); stoklu satırda hiç gelmediyse
    ``faturasiz`` faturada %0 varsayılır, aksi halde servis stok kartının KDV'sini kullanır."""
    girdiler = []
    sifir_kdv = KdvOrani.objects.filter(oran=0, silindi=False).order_by("pk").first() if faturasiz else None
    for f in formset:
        if not f.dolu_mu():
            continue
        cd = f.cleaned_data
        tev_ham = (cd.get("tevkifat") or "").strip()
        tevkifat_id = None
        tevkifat_yok = False
        if tev_ham == TEVKIFAT_YOK:
            tevkifat_yok = True
        elif tev_ham:
            tevkifat_id = int(tev_ham)
        girdiler.append({
            "stok_id": cd["stok"].pk if cd.get("stok") else None,
            "hesap_id": cd["hesap"].pk if cd.get("hesap") else None,
            "demirbas_id": cd["demirbas"].pk if cd.get("demirbas") else None,
            "irsaliye_kalem_id": cd.get("irsaliye_kalem") or None,
            "kdv_id": cd["kdv"].pk if cd.get("kdv") else (sifir_kdv.pk if (sifir_kdv and cd.get("stok")) else None),
            "tevkifat_id": tevkifat_id, "tevkifat_yok": tevkifat_yok,
            "yatirim_projesi_id": cd["yatirim_projesi"].pk if cd.get("yatirim_projesi") else None,
            "varlik_adi": (cd.get("varlik_adi") or "").strip(),
            "varyant": (cd.get("varyant") or "").strip() or None,
            "donemsel": bool(cd.get("donemsel")),
            "donem_grup": cd["donem_grup"].hesap_kodu if cd.get("donem_grup") else None,
            "donem_hesap_id": (cd.get("donem_hesap") or "").strip() or None,
            "donem_baslangic": cd.get("donem_baslangic"), "donem_bitis": cd.get("donem_bitis"),
            "donem_aciklama": (cd.get("donem_aciklama") or "").strip(),
            "miktar": cd["miktar"], "stok_miktar": cd.get("stok_miktar"), "birim_fiyat": cd["birim_fiyat"]})
    return girdiler


def _fatura_gider_baglami(fform):
    """fatura_ekle.html JS'i için: hangi fatura tipleri GİDER faturası (depo gizlenir, kalem
    = gider hesabı) + KDV oran haritası (gider kaleminin KDV önizlemesi) + hangi gider hesabı
    seçenekleri DURAN VARLIK hesabı (proje alanı yalnız bunlarda gösterilir)."""
    from core.services import birim_cevrim
    return {"stok_cevrim": {str(s.pk): {"cevirici": float(s.cevirici), "uretim": s.uretim_birimi.kisa_ad, "fatura": s.fatura_birimi.kisa_ad, "asiri": birim_cevrim.asiri_mi(s)}
                            for s in Stok.objects.filter(silindi=False).exclude(cevirici=1, fatura_birimi=F("uretim_birimi")).select_related("uretim_birimi", "fatura_birimi")},     # miktar altında canlı çevrim notu + "stoğa giren" alanı (birimleri farklı kartlar)
            "tip_gider": {str(t.pk): bool(t.gider) for t in fform.fields["tip"].queryset},
            "tip_karma": {str(t.pk): fatura_servis.karma_alis_tipi_mi(t) for t in fform.fields["tip"].queryset},      # ALIŞ FATURASI / İHRAÇ KAYITLI: stok + hesap satırı
            "tip_stopajli": {str(t.pk): bool(t.stopajli) for t in fform.fields["tip"].queryset},
            "tip_yalniz_kdv": {str(t.pk): bool(t.yalniz_kdv) for t in fform.fields["tip"].queryset},               # "Yalnız KDV": matrah "—", toplam = KDV (liste ile aynı mantık)
            "stok_birim": {str(s.pk): s.fatura_birimi.kisa_ad for s in Stok.objects.filter(silindi=False).select_related("fatura_birimi")},      # satırda birim: stok kartının fatura birimi
            "tevkifat_pp": {str(t.pk): [t.pay, t.payda] for t in TevkifatOrani.objects.filter(silindi=False) if t.payda},           # canlı hesap sunucuyla AYNI kuruş yuvarlaması için pay/payda tam sayı
            "duran_varlik_hesap": {str(h.pk): True for h in (
                hp.duran_varlik_hesaplari() | duran_hesap_servis.grup_hesaplari(duran_hesap_servis.KART_AILELERI))},
            "demirbas_bilgi": {str(d.pk): {"maliyet": float(d.maliyet), "amortisman": float(d.birikmis_amortisman)}
                               for d in DuranVarlik.objects.filter(silindi=False)},
            "kdv_oran": {str(k.pk): float(k.oran)
                         for k in KdvOrani.objects.filter(silindi=False)},
            "stok_kdv_id": {str(sid): kid for sid, kid in Stok.objects.filter(silindi=False, kdv__isnull=False).values_list("pk", "kdv_id")},
            "kdv_sifir_id": next(iter(KdvOrani.objects.filter(oran=0, silindi=False).order_by("pk").values_list("pk", flat=True)), None),
            "tevkifat_oran": {str(t.pk): float(t.pay) / float(t.payda)
                              for t in TevkifatOrani.objects.filter(silindi=False) if t.payda}}


def _fatura_listesi(request, yon, baslik):
    """Faturalar liste ekranı (alış/satış AYNI yapı): tarih/no/cari/tip/matrah/KDV/toplam(+TL)/vade/ödeme durumu(FIFO, hesaplanan)/PDF; hızlı filtre çipleri, cari + PB süzgeci,
    sütun sıralaması, sayfa boyutu, filtrelenmiş toplam satırı, Excel (``?xlsx=1``). Tüm süzgeçler URL'de. Veri/hesap: core.services.fatura_liste (salt-okunur)."""
    from core.services import fatura_liste as fl
    from core.services import fatura_liste_cikti
    g = request.GET
    ara = (g.get("ara") or "").strip()
    durum = g.get("durum") if g.get("durum") in (Fatura.Durum.TASLAK, Fatura.Durum.ONAYLI) else "hepsi"
    tip_id = (g.get("tip") or "").strip()
    tip_id = tip_id if tip_id.isdigit() else ""
    cari_id = (g.get("cari") or "").strip()
    cari_id = cari_id if cari_id.isdigit() else ""
    pb = (g.get("pb") or "").strip().upper()
    pb = pb if len(pb) == 3 and pb.isalpha() else ""
    hizli = g.get("hizli") if g.get("hizli") in fl.HIZLI_ANAHTARLAR else "hepsi"
    sirala = g.get("sirala") if g.get("sirala") in fl.SIRALAMA_ANAHTARLARI else "tarih"
    yon_s = "asc" if g.get("dir") == "asc" else ("desc" if g.get("dir") == "desc" else ("desc" if sirala == "tarih" else "asc"))
    try:
        boyut = int(g.get("boyut") or fl.SAYFA_BOYUTLARI[0])
    except ValueError:
        boyut = fl.SAYFA_BOYUTLARI[0]
    boyut = boyut if boyut in fl.SAYFA_BOYUTLARI else fl.SAYFA_BOYUTLARI[0]

    def _tarih(anahtar):
        try:
            return datetime.date.fromisoformat((g.get(anahtar) or "").strip())
        except ValueError:
            return None
    bas, bit = _tarih("bas"), _tarih("bit")

    sonuc = fl.liste_getir(yon, hizli=hizli, sirala=sirala, yon_siralama=yon_s, ara=ara, durum=durum, tip_id=tip_id, bas=bas, bit=bit, cari_id=cari_id, pb=pb)
    sabit = g.copy()
    for k in ("sayfa", "xlsx"):
        sabit.pop(k, None)
    if g.get("xlsx") == "1":
        return _xlsx_yanit(fatura_liste_cikti.liste_xlsx(sonuc["satirlar"], sonuc["toplamlar"], baslik=baslik), f"{'alis' if yon == FaturaTipi.Yon.ALIS else 'satis'}_faturalari_{tr_bugun():%Y%m%d}")
    sayfa = Paginator(sonuc["satirlar"], boyut).get_page(g.get("sayfa"))

    def url(**ek):
        q = sabit.copy()
        for k, v in ek.items():
            if v in (None, ""):
                q.pop(k, None)
            else:
                q[k] = v
        q.pop("sayfa", None)
        return "?" + q.urlencode() if q else "?"
    cipler = [{"kod": k, "ad": ad, "sayi": sonuc["chip_sayilari"][k], "aktif": hizli == k, "url": url(hizli=(None if k == "hepsi" else k))} for k, ad in fl.HIZLI_FILTRELER]
    siralama = {a: {"url": url(sirala=a, dir=("desc" if (sirala == a and yon_s == "asc") else "asc")), "isaret": (" ▲" if yon_s == "asc" else " ▼") if sirala == a else ""}
                for a in fl.SIRALAMA_ANAHTARLARI}
    secenek = fl.filtre_secenekleri(yon)
    filtre_aktif = bool(ara or durum != "hepsi" or tip_id or bas or bit or cari_id or pb or hizli != "hepsi")
    return render(request, "core/fatura_listesi.html", {
        "sayfa": sayfa, "satirlar": list(sayfa), "toplam_adet": len(sonuc["satirlar"]), "genel_adet": sonuc["genel_adet"], "toplamlar": sonuc["toplamlar"],
        "baslik": baslik, "ekle_url": _fatura_ekle_url(yon), "liste_url": _fatura_liste_url(yon), "yon": yon,
        "ara": ara, "durum": durum, "secili_tip": tip_id, "bas": bas.isoformat() if bas else "", "bit": bit.isoformat() if bit else "", "secili_cari": cari_id, "secili_pb": pb,
        "hizli": hizli, "cipler": cipler, "sirala": sirala, "dir": yon_s, "siralama": siralama, "boyut": boyut, "boyutlar": fl.SAYFA_BOYUTLARI,
        "tipler": FaturaTipi.objects.filter(yon=yon, silindi=False).order_by("sira", "ad"), "cariler": secenek["cariler"], "pbler": secenek["pbler"],
        "sabit_qs": sabit.urlencode(),
        "irsaliyeden_url": reverse("core:satis_irsaliyeleri") + "?faturalanmamis=1" if yon == FaturaTipi.Yon.SATIS else reverse("core:satinalma_irsaliyeleri") + "?faturalanmamis=1",
        "xlsx_url": "?" + (sabit.urlencode() + "&" if sabit else "") + "xlsx=1", "filtre_aktif": filtre_aktif, "bugun": tr_bugun()})


@ekran_gerekli("alis_faturalari")
def alis_faturalari(request):
    return _fatura_listesi(request, FaturaTipi.Yon.ALIS, "Alış Faturaları")


@ekran_gerekli("satis_faturalari")
def satis_faturalari(request):
    return _fatura_listesi(request, FaturaTipi.Yon.SATIS, "Satış Faturaları")


def _fatura_hatasi_ekle(fform, hata):
    """Servis hatasını forma ekler; mükerrer faturada mevcut kayda LİNK verir."""
    if isinstance(hata, fatura_servis.MukerrerFaturaHatasi):
        f = hata.fatura
        fform.add_error(None, format_html(
            '{} — <a href="{}">faturayı aç</a>', str(hata),
            reverse("core:fatura_detay", args=[f.pk])))
    else:
        fform.add_error(None, str(hata))


def _mukerrer_engeli(fform, yon, haric_pk=None):
    """Aynı cari + aynı fatura no başka faturada varsa ve kullanıcı "yine de kaydet" demediyse forma LİNKLİ uyarı ekler ve mevcut faturayı döner (kayıt yapılmaz);
    onay varsa ya da mükerrer yoksa None. Engel DEĞİL, onay adımıdır (yön fark etmez: alış + satış)."""
    cd = fform.cleaned_data
    f = fatura_servis.mukerrer_bul(cari=cd["cari"], fatura_no=cd.get("fatura_no", ""), yon=yon, haric_pk=haric_pk)
    if f is None or cd.get("mukerrer_onay"):
        return None
    fform.add_error(None, format_html(
        '{} — <a href="{}" target="_blank" rel="noopener">faturayı aç</a>. Yine de kaydetmek için “Yine de kaydet” kutusunu işaretleyip tekrar kaydedin.',
        str(fatura_servis.MukerrerFaturaHatasi(f)), reverse("core:fatura_detay", args=[f.pk])))
    return f


def _fatura_dosyalari_dogrula(request, fform):
    """Forma eklenen dosyaları (PDF/resim; XML reddedilir — mevcut ek kuralları) KAYIT ÖNCESİ doğrular; hata forma eklenir. Dosyalar listesini döner."""
    dosyalar = request.FILES.getlist("dosyalar")
    for d in dosyalar:
        try:
            fatura_ek_servis.dosya_kontrol(d)
        except fatura_ek_servis.FaturaEkHatasi as e:
            fform.add_error(None, str(e))
    return dosyalar


def _fatura_dosyalari_yaz(request, fatura, dosyalar):
    for d in dosyalar:
        fatura_ek_servis.ek_ekle(fatura, dosya=d, kullanici=request.user)
    return len(dosyalar)


def _mevcut_ekler(fatura):
    """Düzenle ekranı sağ paneli: faturanın mevcut ekleri (önizleme + silme bağlantıları)."""
    if fatura is None:
        return []
    return [{"id": e.pk, "ad": e.orijinal_ad or "dosya", "url": reverse("core:fatura_ek_indir", args=[e.pk]), "sil": reverse("core:fatura_ek_sil", args=[e.pk]),
             "resim": e.resim_mi, "pdf": e.dosya.name.lower().endswith(".pdf")} for e in fatura_ek_servis.ek_listele(fatura)]


def _silinecek_ek_idleri(request, fatura):
    """Düzenle formunda "sil" işaretlenen mevcut eklerin id'leri (POST ``silinecek_ek``); YALNIZ bu faturanın silinmemiş ekleri sayılır. Kayıt olmazsa ek yerinde kalır."""
    if request.method != "POST" or fatura is None:
        return []
    ham = {int(x) for x in request.POST.getlist("silinecek_ek") if str(x).isdigit()}
    return sorted(fatura_ek_servis.ek_listele(fatura).filter(pk__in=ham).values_list("pk", flat=True))


def _silinecek_ekleri_sil(request, fatura):
    n = 0
    for ek in fatura_ek_servis.ek_listele(fatura).filter(pk__in=_silinecek_ek_idleri(request, fatura)):
        fatura_ek_servis.ek_sil(ek, kullanici=request.user)
        n += 1
    return n


def _vade_plani_girdisi(post):
    """Fatura formunun «Vade planı» satırları [{"vade", "tutar"}]: bölüm gönderilmediyse (``vp_var`` yok) None → plana dokunulmaz; gönderildiyse liste (boş = planı kaldır)."""
    if "vp_var" not in post:
        return None
    return [{"vade": t, "tutar": u} for t, u in zip(post.getlist("vp_tarih"), post.getlist("vp_tutar"))]


def _vade_plani_ekran(fatura=None, post=None):
    """Şablondaki plan satırları: POST ise girilenler (hata varsa aynen geri gelir), değilse faturanın kayıtlı planı, yoksa boş."""
    if post is not None and "vp_var" in post:
        return [{"vade": t, "tutar": u} for t, u in zip(post.getlist("vp_tarih"), post.getlist("vp_tutar"))]
    if fatura is not None:
        return [{"vade": v.isoformat(), "tutar": format_tr(t)} for v, t in vade_plani_servis.plan_oku(fatura)]
    return []


def _fatura_form_baglami(fform, formset, yon, **ek):
    """Ekle / düzenle / siparişten fatura ekranlarının ORTAK şablon bağlamı (core/fatura_ekle.html)."""
    stok_kdv, stok_tevkifat, stok_tedarikci = _stok_kdv_tevkifat(yon)
    ek.setdefault("silinecek_ek_idleri", [])
    from core.models import TeklifSiparisKalem
    duzenlenen = ek.get("duzenlenen")                          # çoklu irsaliye: bağlı satırda "🚚 SAI-…" etiketi (kalem id → irsaliye belge no)
    ek.setdefault("irsaliye_kalem_etiket", {str(kid): no for kid, no in TeklifSiparisKalem.objects.filter(
        silindi=False, teklif_siparis__fatura=duzenlenen, teklif_siparis__belge_tur=TeklifSiparis.BelgeTur.IRSALIYE).values_list("pk", "teklif_siparis__belge_no")}
        if duzenlenen is not None else {})
    # İrsaliyeli faturada stoğa giren miktar irsaliye kaleminden DEVRALINIR (stok hareketini irsaliye yazmıştır): alan salt okunur gösterilir.
    ek.setdefault("stok_miktar_kilitli", bool(duzenlenen is not None and fatura_servis.irsaliyeden_mi(duzenlenen)))
    return {"fform": fform, "formset": formset, "stok_kdv": stok_kdv, "stok_tevkifat": stok_tevkifat, "stok_tedarikci": stok_tedarikci,
            **_fatura_gider_baglami(fform), "varyant_meta": varyant_servis.varyant_meta(), "yon": yon, **ek}


def _fatura_kayit_mesaji(fatura, tip, depo, satirlar, dosya_sayisi):
    mesaj = f"Fatura kaydedildi; fiş {fatura.fis.yil}/{fatura.fis.fis_no} oluştu."
    if depo is None and not tip.gider and any(g.get("stok_id") for g in satirlar):
        mesaj += " (Depo seçilmedi; stok hareketi oluşmadı.)"
    if dosya_sayisi:
        mesaj += f" {dosya_sayisi} dosya eklendi."
    return mesaj


def _fatura_ekle(request, yon, baslik):
    mukerrer, dosya_uyari = None, False
    if request.method == "POST":
        fform = FaturaForm(request.POST, yon=yon)
        formset = FaturaSatirFormSet(request.POST, form_kwargs={"yon": yon})
        form_tamam, satirlar_tamam = fform.is_valid(), formset.is_valid()           # İKİSİ de doğrulanır: hata özeti tüm hataları gösterir
        if form_tamam and satirlar_tamam:
            dosyalar = _fatura_dosyalari_dogrula(request, fform)
            mukerrer = _mukerrer_engeli(fform, yon)
            if not fform.errors:
                cd = fform.cleaned_data
                satirlar = _fatura_satir_girdileri(formset, faturasiz=bool(cd.get("faturasiz")) and not cd.get("fatura_no"))
                try:
                    # fatura_olustur = taslak + hemen onay (tip formda zaten seçili) — günlük
                    # fatura girişi tek tıkla kalır, tam atomik (eskisi gibi ya hepsi ya hiçbiri; ekler dahil).
                    with transaction.atomic():
                        fatura = fatura_servis.fatura_olustur(
                            tip_id=cd["tip"].pk, cari_id=cd["cari"].pk, tarih=cd["tarih"], fatura_no=cd.get("fatura_no", ""),
                            para_birimi=cd.get("para_birimi", "TRY"), kur=cd.get("kur"),
                            depo_id=(cd["depo"].pk if cd.get("depo") else None), aciklama=cd.get("aciklama", ""),
                            vade_tarihi=cd.get("vade_tarihi"), sahsi_alis=cd.get("sahsi_alis", False),
                            gv_stopaj_orani=cd.get("gv_stopaj_orani"),
                            sahsi_ortak_id=(cd["sahsi_ortak"].pk if cd.get("sahsi_ortak") else None),
                            satirlar=satirlar, kullanici=request.user,
                            faturasiz=cd.get("faturasiz", False), mukerrer_onayli=bool(cd.get("mukerrer_onay")),
                            vade_plani=_vade_plani_girdisi(request.POST))
                        dosya_sayisi = _fatura_dosyalari_yaz(request, fatura, dosyalar)
                    messages.success(request, _fatura_kayit_mesaji(fatura, cd["tip"], cd.get("depo"), satirlar, dosya_sayisi))
                    for u in fatura_servis.asiri_cevrim_uyarilari(fatura):          # SAI-2026-0015: aşırı birim çevrimi (1.000+ kat) açık uyarı
                        messages.warning(request, "⚠ Birim çevrimi: " + u)
                    return redirect("core:fatura_detay", pk=fatura.pk)
                except (fatura_servis.FaturaHatasi, fatura_ek_servis.FaturaEkHatasi) as e:
                    _fatura_hatasi_ekle(fform, e)
        dosya_uyari = bool(request.FILES.getlist("dosyalar"))                      # kayıt olmadı: tarayıcı dosya seçimini sayfa yenilenince tutmaz → kullanıcıya açıkça söylenir
    else:
        fform = FaturaForm(yon=yon)
        formset = FaturaSatirFormSet(form_kwargs={"yon": yon})
    return render(request, "core/fatura_ekle.html", _fatura_form_baglami(
        fform, formset, yon, baslik=baslik, iptal_url=reverse(_fatura_liste_url(yon)), mukerrer_fatura=mukerrer, dosya_uyari=dosya_uyari, mevcut_ekler=[],
        vade_plani_goster=True, vade_plani_satirlari=_vade_plani_ekran(None, request.POST if request.method == "POST" else None)))


@ekran_gerekli("alis_faturalari")
def alis_fatura_ekle(request):
    return _fatura_ekle(request, FaturaTipi.Yon.ALIS, "Yeni Alış Faturası")


@ekran_gerekli("satis_faturalari")
def satis_fatura_ekle(request):
    return _fatura_ekle(request, FaturaTipi.Yon.SATIS, "Yeni Satış Faturası")


FaturaSatirDuzenleFormSet = formset_factory(FaturaSatirForm, extra=0, min_num=1, validate_min=True)


@ekran_gerekli_herhangi("alis_faturalari", "satis_faturalari")
def fatura_duzenle(request, pk):
    fatura = get_object_or_404(Fatura, pk=pk, silindi=False)
    yon = fatura.yon
    mukerrer, dosya_uyari = None, False
    if request.method == "POST":
        fform = FaturaForm(request.POST, yon=yon, mevcut_no=fatura.fatura_no)
        formset = FaturaSatirDuzenleFormSet(request.POST, form_kwargs={"yon": yon, "fatura_pk": fatura.pk})
        form_tamam, satirlar_tamam = fform.is_valid(), formset.is_valid()
        if form_tamam and satirlar_tamam:
            dosyalar = _fatura_dosyalari_dogrula(request, fform)
            mukerrer = _mukerrer_engeli(fform, yon, haric_pk=fatura.pk)
            if not fform.errors:
                cd = fform.cleaned_data
                satirlar = _fatura_satir_girdileri(formset, faturasiz=bool(cd.get("faturasiz")) and not cd.get("fatura_no"))
                try:
                    with transaction.atomic():
                        fatura_servis.fatura_guncelle(
                            fatura, tip_id=cd["tip"].pk, cari_id=cd["cari"].pk, tarih=cd["tarih"], fatura_no=cd.get("fatura_no", ""),
                            para_birimi=cd.get("para_birimi", "TRY"), kur=cd.get("kur"),
                            depo_id=cd["depo"].pk if cd.get("depo") else None, aciklama=cd.get("aciklama", ""),
                            vade_tarihi=cd.get("vade_tarihi"), sahsi_alis=cd.get("sahsi_alis", False),
                            gv_stopaj_orani=cd.get("gv_stopaj_orani"),
                            sahsi_ortak_id=(cd["sahsi_ortak"].pk if cd.get("sahsi_ortak") else None),
                            satirlar=satirlar, kullanici=request.user,
                            faturasiz=cd.get("faturasiz", False), mukerrer_onayli=bool(cd.get("mukerrer_onay")),
                            vade_plani=_vade_plani_girdisi(request.POST))
                        dosya_sayisi = _fatura_dosyalari_yaz(request, fatura, dosyalar)
                        silinen = _silinecek_ekleri_sil(request, fatura)                      # onaylı fatura da dahil; detay sayfasındaki ek silmeyle AYNI yetki (alış/satış faturaları ekranı)
                    if fatura.durum == Fatura.Durum.TASLAK:
                        mesaj = "Taslak fatura güncellendi."
                    else:
                        mesaj = f"Fatura güncellendi; fiş {fatura.fis.yil}/{fatura.fis.fis_no} yenilendi."
                        if cd.get("depo") is None and not cd["tip"].gider and any(g.get("stok_id") for g in satirlar):
                            mesaj += " (Depo seçilmedi; stok hareketi oluşmadı.)"
                    if dosya_sayisi:
                        mesaj += f" {dosya_sayisi} dosya eklendi."
                    if silinen:
                        mesaj += f" {silinen} ek silindi."
                    messages.success(request, mesaj)
                    for u in fatura_servis.asiri_cevrim_uyarilari(fatura):          # SAI-2026-0015: aşırı birim çevrimi (1.000+ kat) açık uyarı
                        messages.warning(request, "⚠ Birim çevrimi: " + u)
                    ihr_uyari = fatura_servis.ihracat_tip_uyarisi(fatura)           # ihracat belgesinden gelen faturada yurt içi tip: uyar (engelleme yok)
                    if ihr_uyari:
                        messages.warning(request, "⚠ " + ihr_uyari)
                    return redirect("core:fatura_detay", pk=fatura.pk)
                except (fatura_servis.FaturaHatasi, fatura_ek_servis.FaturaEkHatasi) as e:
                    _fatura_hatasi_ekle(fform, e)
        dosya_uyari = bool(request.FILES.getlist("dosyalar"))
    else:
        fform = FaturaForm(yon=yon, mevcut_no=fatura.fatura_no, initial={
            "tip": fatura.tip_id, "cari": fatura.cari_id, "tarih": fatura.tarih,
            "fatura_no": fatura.fatura_no, "faturasiz": fatura.faturasiz, "para_birimi": fatura.para_birimi,
            # TASLAK'ta fatura.kur hep "1" yer tutucusudur (henüz gerçek hesaplanmadı) —
            # forma taşınırsa yanıltıcı olur; JS zaten taze bir önizleme dolduracak.
            "kur": (fatura.kur if fatura.durum == Fatura.Durum.ONAYLI else fatura.taslak_kur),
            "depo": fatura.depo_id, "aciklama": fatura.aciklama,
            "vade_tarihi": fatura.vade_tarihi,
            "sahsi_alis": fatura.sahsi_alis, "sahsi_ortak": fatura.sahsi_ortak_id,
            "gv_stopaj_orani": fatura.gv_stopaj_orani if fatura.gv_stopaj_orani is not None
            else Decimal("20")})
        ilk = [{"stok": s.stok_id,
                "hesap": s.donem_gider_id if s.donem_baslangic else (None if s.demirbas_id else s.hesap_id), "kdv": s.kdv_id,
                "donemsel": bool(s.donem_baslangic), "donem_hesap": s.hesap_id if s.donem_baslangic else "",
                "donem_baslangic": s.donem_baslangic, "donem_bitis": s.donem_bitis, "donem_aciklama": s.donem_aciklama,
                "tur": s.satir_tipi, "demirbas": s.demirbas_id,
                "yatirim_projesi": s.yatirim_projesi_id, "varyant": varyant_servis.secim_degeri(fatura_servis.satir_etkin_varyant_id(s)),     # NULL = kartın varsayılanı → gizli alan dolu gelir (irsaliyeli satırda "değişti" sanılmasın)
                "tevkifat": _tevkifat_initial(s), "miktar": s.miktar, "stok_miktar": s.stok_miktar, "birim_fiyat": s.birim_fiyat, "irsaliye_kalem": s.irsaliye_kalem_id}
               for s in fatura.satirlar.filter(silindi=False)
               .select_related("stok__tevkifat", "hesap", "irsaliye_kalem__stok")]
        formset = FaturaSatirDuzenleFormSet(initial=ilk, form_kwargs={"yon": yon, "fatura_pk": fatura.pk})
    return render(request, "core/fatura_ekle.html", _fatura_form_baglami(
        fform, formset, yon, baslik="Fatura Düzenle", iptal_url=reverse("core:fatura_detay", args=[fatura.pk]),
        mukerrer_fatura=mukerrer, dosya_uyari=dosya_uyari, mevcut_ekler=_mevcut_ekler(fatura), duzenlenen=fatura,
        silinecek_ek_idleri=_silinecek_ek_idleri(request, fatura),
        vade_plani_goster=True, vade_plani_satirlari=_vade_plani_ekran(fatura, request.POST if request.method == "POST" else None)))


@ekran_gerekli_herhangi("alis_faturalari", "satis_faturalari")
def fatura_detay(request, pk):
    fatura = get_object_or_404(
        Fatura.objects.select_related("tip", "cari", "fis"), pk=pk)
    satirlar = fatura.satirlar.filter(silindi=False).select_related(
        "stok__fatura_birimi", "stok__uretim_birimi", "hesap", "kdv", "tevkifat", "yatirim_projesi", "demirbas", "irsaliye_kalem__teklif_siparis").prefetch_related(
        Prefetch("duran_varliklar", queryset=DuranVarlik.objects.filter(silindi=False)))
    kart_acilabilir_hesap = set(
        hp.duran_varlik_karti_hesaplari().values_list("pk", flat=True))
    satirlar = list(satirlar.select_related("varyant"))
    for s in satirlar:                                            # varyantlı kartta satır varyantı rozeti (E-3)
        s.varyant_etiketi = varyant_servis.varyant_kisa(s.varyant) if s.varyant_id else ""
    kaynak_irsaliyeler = list(fatura.kaynak_siparisler.filter(belge_tur=TeklifSiparis.BelgeTur.IRSALIYE, silindi=False).order_by("tarih", "id").prefetch_related(
        Prefetch("ekler", queryset=IrsaliyeEk.objects.filter(silindi=False), to_attr="ekler_aktif")))      # kaynak irsaliyenin ekleri (kopyalanmaz, irsaliyede durur)
    detay = fatura_detay_servis.baglam(fatura, satirlar, kaynak_irsaliyeler=kaynak_irsaliyeler, kaynak_siparisler=list(fatura.kaynak_siparisler.filter(silindi=False).order_by("pk")))
    return render(request, "core/fatura_detay.html",
                  {"fatura": fatura, "satirlar": satirlar, "d": detay,
                   "kaynak_irsaliyeler": kaynak_irsaliyeler, "irsaliye_ek_gorebilir": ekran_gorebilir(request.user, "satinalma_irsaliyeleri") or ekran_gorebilir(request.user, "satis_irsaliyeleri"),
                   "vade_plani": vade_plani_servis.plan_oku(fatura),
                   "karma_satir": fatura.yon == "ALIS" and not (fatura.tip and fatura.tip.gider) and any(s.hesap_id for s in satirlar),      # ALIŞ'ta stok yanında hesap satırı var
                   "donemsel_tablolar": donemsel_servis.fatura_tablolari(fatura),
                   "irsaliye_farklari": fatura_servis.irsaliye_miktar_farklari(fatura),
                   "liste_url": _fatura_liste_url(fatura.yon),
                   "fason_kar": (fason_donus_servis.fatura_karsilastirma(fatura)
                                 if fatura.yon == "ALIS" and fatura.fason_donusleri.filter(silindi=False).exists() else None),
                   "ekler": fatura_ek_servis.ek_listele(fatura),
                   "kart_acilabilir_hesap": kart_acilabilir_hesap})


@ekran_gerekli_herhangi("alis_faturalari", "satis_faturalari")
def fatura_ek_ekle(request, pk):
    fatura = get_object_or_404(Fatura, pk=pk, silindi=False)
    if request.method == "POST":
        dosyalar = request.FILES.getlist("dosyalar")
        if not dosyalar:
            messages.error(request, "Dosya seçilmedi.")
        eklenen = 0
        for d in dosyalar:
            try:
                fatura_ek_servis.ek_ekle(fatura, dosya=d, kullanici=request.user)
                eklenen += 1
            except fatura_ek_servis.FaturaEkHatasi as e:
                messages.error(request, str(e))
        if eklenen:
            messages.success(request, f"{eklenen} dosya eklendi.")
    return redirect("core:fatura_detay", pk=fatura.pk)


@ekran_gerekli_herhangi("alis_faturalari", "satis_faturalari")
def fatura_ek_sil(request, pk):
    ek = get_object_or_404(FaturaEk, pk=pk, silindi=False, fatura__silindi=False)
    if request.method == "POST":
        fatura_ek_servis.ek_sil(ek, kullanici=request.user)
        messages.success(request, "Dosya silindi.")
    return redirect("core:fatura_detay", pk=ek.fatura_id)


@never_cache
@xframe_options_sameorigin                       # fatura formundaki PDF önizleme paneli aynı sitede iframe ile gösterir
@ekran_gerekli_herhangi("alis_faturalari", "satis_faturalari")
def fatura_ek_indir(request, pk):
    """Fatura ekini (özel depoda) yetkili görünümden sunar — /media/ üzerinden DEĞİL."""
    ek = get_object_or_404(FaturaEk, pk=pk, silindi=False, fatura__silindi=False)
    return _ozel_dosya_yanit(ek.dosya, ek.orijinal_ad)


@ekran_gerekli_herhangi("satinalma_irsaliyeleri", "satis_irsaliyeleri")
def irsaliye_ek_ekle(request, pk):
    irsaliye = get_object_or_404(TeklifSiparis, pk=pk, belge_tur=TeklifSiparis.BelgeTur.IRSALIYE)
    if request.method == "POST":
        dosyalar = request.FILES.getlist("dosyalar")
        if not dosyalar:
            messages.error(request, "Dosya seçilmedi.")
        eklenen = 0
        for d in dosyalar:
            try:
                irsaliye_ek_servis.ek_ekle(irsaliye, dosya=d, kullanici=request.user)
                eklenen += 1
            except irsaliye_ek_servis.IrsaliyeEkHatasi as e:
                messages.error(request, str(e))
        if eklenen:
            messages.success(request, f"{eklenen} dosya eklendi.")
    return redirect("core:teklif_siparis_detay", pk=irsaliye.pk)


@ekran_gerekli_herhangi("satinalma_irsaliyeleri", "satis_irsaliyeleri")
def irsaliye_ek_sil(request, pk):
    """KALICI silme (soft-delete değil): ek kaydı ve dosya diskten kalkar."""
    ek = get_object_or_404(IrsaliyeEk, pk=pk, silindi=False)
    irsaliye_id = ek.irsaliye_id
    if request.method == "POST":
        irsaliye_ek_servis.ek_sil(ek, kullanici=request.user)
        messages.success(request, "Dosya kalıcı olarak silindi.")
    return redirect("core:teklif_siparis_detay", pk=irsaliye_id)


@never_cache
@ekran_gerekli_herhangi("satinalma_irsaliyeleri", "satis_irsaliyeleri")
def irsaliye_ek_indir(request, pk):
    """İrsaliye ekini (özel depoda) yetkili görünümden sunar — /media/ üzerinden DEĞİL."""
    ek = get_object_or_404(IrsaliyeEk, pk=pk, silindi=False, irsaliye__silindi=False)
    return _ozel_dosya_yanit(ek.dosya, ek.orijinal_ad)


# === DURAN VARLIK — Yatırım Projeleri (FAZ 1) ===
def _proje_satir_qs(proje):
    return (proje.fatura_satirlari.filter(silindi=False, fatura__silindi=False)
            .select_related("fatura", "fatura__cari", "hesap")
            .order_by("fatura__tarih", "fatura_id"))


_YP_KOLONLAR = (("kod", "Kod", False), ("ad", "Ad", False), ("hesap", "Hesap", False), ("durum", "Durum", False),
                ("ilk", "İlk hareket", False), ("son", "Son hareket", False), ("hareket", "Hareket", True), ("toplam", "Toplam (KDV hariç)", True))


@ekran_gerekli("yatirim_projeleri")
def yatirim_projeleri(request):
    from urllib.parse import urlencode
    g = request.GET

    def _tarih(anahtar):
        try:
            return datetime.date.fromisoformat(g.get(anahtar) or "")
        except ValueError:
            return None

    sonuc = yp_servis.proje_listesi(
        arama=g.get("q", ""), grup=g.get("grup", ""), baslangic=_tarih("bas"), bitis=_tarih("bit"),
        durum=g.get("durum", "DEVAM"), sirala=g.get("sirala", "son"), yon=g.get("yon", "azalan"), bugun=tr_bugun())
    temel = {k: g.get(k) for k in ("q", "grup", "bas", "bit") if g.get(k)}

    def url(**ek):
        d = {**temel, "durum": sonuc["durum"], "sirala": sonuc["sirala"], "yon": sonuc["yon"], **ek}
        return "?" + urlencode(d)

    sekmeler = [{"kod": k, "ad": ad, "sayi": sonuc["sayilar"][k], "aktif": sonuc["durum"] == k, "url": url(durum=k)}
                for k, ad in yp_servis.DURUM_SEKMELERI]
    kolonlar = []
    for anahtar, etiket, sag in _YP_KOLONLAR:
        aktif = sonuc["sirala"] == anahtar
        yeni = ("artan" if sonuc["yon"] == "azalan" else "azalan") if aktif else ("artan" if anahtar in ("kod", "ad", "hesap", "durum") else "azalan")
        kolonlar.append({"etiket": etiket, "sag": sag, "aktif": aktif, "ok": ("▼" if sonuc["yon"] == "azalan" else "▲") if aktif else "",
                         "url": url(sirala=anahtar, yon=yeni)})
    return render(request, "core/yatirim_projeleri.html", {
        **sonuc, "sekmeler": sekmeler, "kolonlar": kolonlar, "gruplar": duran_hesap_servis.grup_hesaplari(("258",)),
        "q": g.get("q", ""), "grup": g.get("grup", ""), "bas": g.get("bas", ""), "bit": g.get("bit", ""),
        "filtre_var": bool(temel), "temizle_url": "?durum=" + sonuc["durum"], "bugun_yil": tr_bugun().year})


@ekran_gerekli("yatirim_projeleri")
def yatirim_projesi_ekle(request):
    if request.method == "POST":
        try:
            grup = (request.POST.get("grup") or "").strip()
            if not grup and duran_hesap_servis.grup_hesaplari(("258",)).exists():
                raise yp_servis.YatirimProjesiHatasi("Proje grubunu seçin (258.01 … 258.04).")
            p = yp_servis.proje_olustur(
                ad=request.POST.get("ad", ""), aciklama=request.POST.get("aciklama", ""),
                grup_kodu=grup or None, kullanici=request.user)
            messages.success(request, f"Proje eklendi: {p.kod} — {p.ad}")
        except yp_servis.YatirimProjesiHatasi as e:
            messages.error(request, str(e))
    return redirect("core:yatirim_projeleri")


@ekran_gerekli("yatirim_projeleri")
def yatirim_projesi_detay(request, pk):
    from core.services import stok_maliyet
    proje = get_object_or_404(YatirimProjesi, pk=pk, silindi=False)
    parca = yp_servis.proje_parcalari(proje)
    satirlar = list(_proje_satir_qs(proje))
    sarf_hareketleri = [
        {"hareket": h, "tutar_try": stok_maliyet.hareket_maliyet_durumu(h)["tutar_try"]}
        for h in yp_servis.proje_sarf_hareketleri(proje)
    ]
    diger = list(yp_servis.proje_diger_hareketler(proje))
    ekstre = yp_servis.proje_yevmiye_kalemleri(proje)
    yevmiye_satirlari = []
    if ekstre:
        kaynaklar = {f.pk: f.get_kaynak_display() for f in YevmiyeFisi.objects.filter(pk__in={e.fis_pk for e in ekstre.satirlar})}
        yevmiye_satirlari = [{"tarih": e.tarih, "fis_pk": e.fis_pk, "fis_yil": e.fis_yil, "fis_no": e.fis_no, "kaynak": kaynaklar.get(e.fis_pk, ""),
                              "satir_aciklama": e.satir_aciklama, "fis_aciklama": e.fis_aciklama, "borc": e.borc, "alacak": e.alacak,
                              "yur_bakiye": e.yur_bakiye} for e in ekstre.satirlar]
    duran_varliklar_qs = DuranVarlik.objects.filter(
        yatirim_projesi=proje, silindi=False).select_related("hesap")
    bakiye = yp_servis.proje_bakiye_258(proje) if proje.durum == YatirimProjesi.Durum.DEVAM else None
    sekme = request.GET.get("sekme") if request.GET.get("sekme") in ("faturalar", "diger", "yevmiye") else "faturalar"
    sekmeler = [
        {"kod": "faturalar", "ad": "Faturalar", "sayi": len(satirlar)},
        {"kod": "diger", "ad": "Diğer Hareketler", "sayi": len(diger)},
        {"kod": "yevmiye", "ad": "Yevmiye Kalemleri", "sayi": len(ekstre.satirlar) if ekstre else 0},
    ]
    for t in sekmeler:
        t["aktif"] = t["kod"] == sekme
    return render(request, "core/yatirim_projesi_detay.html",
                  {"proje": proje, "satirlar": satirlar, "fatura_toplam": parca["fatura"],
                   "bakiye_258": bakiye, "kapatilabilir": bakiye is not None and bakiye == Decimal("0.00"),
                   "sarf_hareketleri": sarf_hareketleri, "sarf_toplam": parca["sarf"],
                   "diger_hareketler": diger, "diger_toplam": parca["diger"], "ekstre": ekstre,
                   "yevmiye_satirlari": yevmiye_satirlari,
                   "sekme": sekme, "sekmeler": sekmeler,
                   "toplam": parca["toplam"],
                   "yonetici": yonetici_mi(request.user), "duran_varliklar": duran_varliklar_qs})


AktiflestirmeSatirFormSet = formset_factory(
    AktiflestirmeSatirForm, extra=0, min_num=1, validate_min=True)


@ekran_gerekli("yatirim_projeleri")
def yatirim_projesi_aktiflestir(request, pk):
    proje = get_object_or_404(YatirimProjesi, pk=pk, silindi=False)
    if proje.durum != YatirimProjesi.Durum.DEVAM:
        messages.info(request, "Bu proje kapatılmış; aktifleştirmek için önce yeniden açın."
                      if proje.durum == YatirimProjesi.Durum.KAPANDI else "Bu proje zaten aktifleştirilmiş.")
        return redirect("core:yatirim_projesi_detay", pk=proje.pk)
    toplam = yp_servis.proje_toplami(proje)

    if request.method == "POST":
        baslik = AktiflestirmeBaslikForm(request.POST)
        formset = AktiflestirmeSatirFormSet(request.POST)
        if baslik.is_valid() and formset.is_valid():
            satirlar = [
                ({"grup_kodu": f.cleaned_data["hesap"].pk} if duran_hesap_servis.grup_mu(f.cleaned_data["hesap"].pk)
                 else {"hesap_id": f.cleaned_data["hesap"].pk})
                | {"varlik_adi": f.cleaned_data["varlik_adi"], "tutar": f.cleaned_data["tutar"]}
                for f in formset if f.cleaned_data and f.dolu_mu()
            ]
            try:
                yp_servis.proje_aktiflestir(
                    proje, tarih=baslik.cleaned_data["tarih"], satirlar=satirlar,
                    kullanici=request.user)
                messages.success(request, f"{proje.kod} aktifleştirildi.")
                return redirect("core:yatirim_projesi_detay", pk=proje.pk)
            except yp_servis.YatirimProjesiHatasi as e:
                baslik.add_error(None, str(e))
    else:
        baslik = AktiflestirmeBaslikForm(initial={"tarih": tr_bugun()})
        formset = AktiflestirmeSatirFormSet()
    return render(request, "core/yatirim_projesi_aktiflestir.html", {
        "proje": proje, "toplam": toplam, "baslik": baslik, "formset": formset})


@ekran_gerekli("yatirim_projeleri")
def yatirim_projesi_kapat(request, pk):
    """Projeyi kapat (satıldı / diğer): yalnız 258 bakiyesi 0,00 ise; fiş üretmez, durum 'Kapandı' olur."""
    proje = get_object_or_404(YatirimProjesi, pk=pk, silindi=False)
    if proje.durum != YatirimProjesi.Durum.DEVAM:
        messages.info(request, "Yalnız 'Devam Ediyor' durumundaki proje kapatılabilir.")
        return redirect("core:yatirim_projesi_detay", pk=proje.pk)
    bakiye = yp_servis.proje_bakiye_258(proje)
    if request.method == "POST":
        form = YatirimProjesiKapatForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                yp_servis.proje_kapat(proje, tarih=cd["kapanis_tarihi"], neden=cd["kapanis_nedeni"],
                                      aciklama=cd["kapanis_aciklama"], kullanici=request.user)
                messages.success(request, f"{proje.kod} kapatıldı.")
                return redirect("core:yatirim_projesi_detay", pk=proje.pk)
            except yp_servis.YatirimProjesiHatasi as e:
                form.add_error(None, str(e))
    else:
        form = YatirimProjesiKapatForm()
    return render(request, "core/yatirim_projesi_kapat.html", {
        "proje": proje, "form": form, "bakiye": bakiye, "kapatilabilir": bakiye == Decimal("0.00")})


@ekran_gerekli("yatirim_projeleri")
def yatirim_projesi_yeniden_ac(request, pk):
    """Kapanmış projeyi geri açar (yalnız süper kullanıcı; POST)."""
    proje = get_object_or_404(YatirimProjesi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            yp_servis.proje_yeniden_ac(proje, kullanici=request.user)
            messages.success(request, f"{proje.kod} yeniden açıldı.")
        except yp_servis.YatirimProjesiHatasi as e:
            messages.error(request, str(e))
    return redirect("core:yatirim_projesi_detay", pk=proje.pk)


@yonetici_gerekli
def yatirim_projesi_geri_al(request, pk):
    proje = get_object_or_404(YatirimProjesi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            yp_servis.proje_geri_al(proje, kullanici=request.user)
            messages.success(request, f"{proje.kod} aktifleştirmesi geri alındı.")
        except yp_servis.YatirimProjesiHatasi as e:
            messages.error(request, str(e))
    return redirect("core:yatirim_projesi_detay", pk=proje.pk)


# === DURAN VARLIK — Duran Varlık Kartları (FAZ 2) ===
@ekran_gerekli("duran_varliklar")
def duran_varliklar(request):
    hesap_id = request.GET.get("hesap") or None
    durum = request.GET.get("durum") or None
    qs = dv_servis.varliklar(hesap_id=hesap_id, durum=durum)
    return render(request, "core/duran_varliklar.html", {
        "varliklar": qs,
        "hesap_ozet": dv_servis.hesap_bazli_toplam(qs if durum == DuranVarlik.Durum.BOLUNDU else qs.exclude(durum=DuranVarlik.Durum.BOLUNDU)),
        "hesaplar": hp.duran_varlik_karti_hesaplari(),
        "durum_secenekleri": DuranVarlik.Durum.choices,
        "hesap_id": hesap_id, "durum": durum,
        "kontrol_raporu": dv_servis.kontrol_raporu(),
    })


@ekran_gerekli("duran_varliklar")
def duran_varlik_ekle(request):
    satir_id = request.GET.get("satir") or request.POST.get("satir")
    satir = (FaturaSatir.objects.filter(pk=satir_id, silindi=False, fatura__silindi=False)
             .select_related("fatura", "hesap").first()) if satir_id else None

    if satir and duran_hesap_servis.varlik_hesabi_mi(satir.hesap_id):
        # Kalem zaten bir kartın hesabında (kalem = kart ya da mevcut karta eklenmiş): yeni kart açılmaz.
        # Hesap kart hesabı BİÇİMİNDE ama henüz kartı yoksa (kartsız yaprak) kart bu hesaba bağlanarak açılır.
        kart = dv_servis.hesaptaki_kart(satir.hesap_id)
        if kart is not None:
            messages.info(request, "Bu kalem zaten bir duran varlık kartının hesabında; yeni kart açılmaz.")
            return redirect("core:duran_varlik_detay", pk=kart.pk)

    adaylar = FaturaSatir.objects.none()
    otomatik_maliyet = None
    if satir:
        adaylar = (FaturaSatir.objects.filter(
                fatura_id=satir.fatura_id, hesap_id=satir.hesap_id,
                silindi=False, fatura__silindi=False)
            .exclude(duran_varliklar__silindi=False)
            .select_related("fatura").order_by("id"))
        secili_adaylar = list(adaylar) or [satir]
        otomatik_maliyet = sum((s.tutar for s in secili_adaylar), Decimal("0.00"))

    if request.method == "POST":
        form = DuranVarlikForm(request.POST, satir_adaylari=adaylar)
        if satir:
            form.fields["maliyet"].required = False   # satır(lar) varsa maliyet otomatik
            del form.fields["karsi_hesap"]            # fatura kalemli kartta karşı hesap/fiş yok
        if form.is_valid():
            try:
                cd = form.cleaned_data
                dv = dv_servis.duran_varlik_olustur(
                    ad=cd["ad"], hesap_id=cd["hesap"].pk,
                    grup_kodu=cd["hesap"].pk if duran_hesap_servis.grup_mu(cd["hesap"].pk) else None,
                    aktiflestirme_tarihi=cd["aktiflestirme_tarihi"], maliyet=cd.get("maliyet"),
                    marka_model=cd["marka_model"], seri_no=cd["seri_no"], notlar=cd["notlar"],
                    fatura_satirlari=list(cd["fatura_satir_ids"]), kullanici=request.user,
                    karsi_hesap_kodu=cd["karsi_hesap"].hesap_kodu if cd.get("karsi_hesap") else None)
                messages.success(request, f"Duran varlık kartı eklendi: {dv.demirbas_kodu} — {dv.ad}")
                return redirect("core:duran_varlik_detay", pk=dv.pk)
            except dv_servis.DuranVarlikHatasi as e:
                form.add_error(None, str(e))
    else:
        initial = {}
        if satir:
            initial = {"hesap": satir.hesap_id, "maliyet": otomatik_maliyet,
                       "aktiflestirme_tarihi": satir.fatura.tarih,
                       "fatura_satir_ids": [s.pk for s in (list(adaylar) or [satir])]}
        form = DuranVarlikForm(initial=initial, satir_adaylari=adaylar)
        if satir:
            form.fields["maliyet"].required = False
            del form.fields["karsi_hesap"]
    return render(request, "core/duran_varlik_form.html",
                  {"form": form, "satir": satir, "otomatik_maliyet": otomatik_maliyet})


@ekran_gerekli("duran_varliklar")
def duran_varlik_detay(request, pk):
    varlik = get_object_or_404(DuranVarlik, pk=pk, silindi=False)
    satirlar = (varlik.fatura_satirlari.filter(silindi=False, fatura__silindi=False)
                .select_related("fatura", "fatura__cari").order_by("fatura__tarih", "fatura_id"))
    baglanti_toplami = dv_servis.baglanti_toplami(varlik)
    return render(request, "core/duran_varlik_detay.html", {
        "varlik": varlik, "satirlar": satirlar,
        "baglanabilir": dv_servis.baglanabilir_satirlar(varlik),
        "baglanti_toplami": baglanti_toplami,
        "toplam_farkli": satirlar.exists() and baglanti_toplami != varlik.maliyet,
        "silinebilir": dv_servis.silinebilir_mi(varlik),
        "bolunebilir": dv_servis.bolunebilir_mi(varlik),
        "yeni_kartlar": list(dv_servis.yeni_kartlar(varlik)) if varlik.durum == DuranVarlik.Durum.BOLUNDU else [],
        "geri_neden": dv_servis.bolme_geri_alinabilir_mi(varlik) if varlik.durum == DuranVarlik.Durum.BOLUNDU else "",
        "kaynak_satirlari": dv_servis.kaynak_satirlari(varlik) if varlik.bolunen_kart_id else [],
    })


@ekran_gerekli("duran_varliklar")
def duran_varlik_duzenle(request, pk):
    varlik = get_object_or_404(DuranVarlik, pk=pk, silindi=False)
    maliyet_otomatik = varlik.fatura_satirlari.exists()
    karsi_uygun = varlik.kaynak == DuranVarlik.Kaynak.ACILIS and not maliyet_otomatik
    if request.method == "POST":
        form = DuranVarlikDuzenleForm(request.POST)
        if not karsi_uygun:
            del form.fields["karsi_hesap"]
        if maliyet_otomatik:
            form.fields["maliyet"].required = False
        if form.is_valid():
            try:
                cd = form.cleaned_data
                dv_servis.duran_varlik_guncelle(
                    varlik, ad=cd["ad"], maliyet=cd.get("maliyet"), marka_model=cd["marka_model"],
                    seri_no=cd["seri_no"], notlar=cd["notlar"],
                    birikmis_amortisman=cd.get("birikmis_amortisman"), kullanici=request.user,
                    karsi_hesap_guncelle=karsi_uygun,
                    karsi_hesap_kodu=cd["karsi_hesap"].hesap_kodu if cd.get("karsi_hesap") else None)
                messages.success(request, f"{varlik.demirbas_kodu} güncellendi.")
                return redirect("core:duran_varlik_detay", pk=pk)
            except dv_servis.DuranVarlikHatasi as e:
                form.add_error(None, str(e))
    else:
        form = DuranVarlikDuzenleForm(initial={
            "ad": varlik.ad, "maliyet": varlik.maliyet, "marka_model": varlik.marka_model,
            "birikmis_amortisman": varlik.birikmis_amortisman, "karsi_hesap": varlik.karsi_hesap_id,
            "seri_no": varlik.seri_no, "notlar": varlik.notlar})
        if not karsi_uygun:
            del form.fields["karsi_hesap"]
        if maliyet_otomatik:
            form.fields["maliyet"].required = False
    return render(request, "core/duran_varlik_duzenle.html",
                  {"form": form, "varlik": varlik, "maliyet_otomatik": maliyet_otomatik})


@ekran_gerekli("duran_varliklar")
def duran_varlik_sil(request, pk):
    varlik = get_object_or_404(DuranVarlik, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            dv_servis.varlik_sil(varlik, kullanici=request.user)
            messages.success(request, f"{varlik.demirbas_kodu} silindi.")
            return redirect("core:duran_varliklar")
        except dv_servis.DuranVarlikHatasi as e:
            messages.error(request, str(e))
    return redirect("core:duran_varlik_detay", pk=pk)


@ekran_gerekli("duran_varliklar")
def duran_varlik_durum_degistir(request, pk):
    varlik = get_object_or_404(DuranVarlik, pk=pk, silindi=False)
    if request.method == "POST":
        yeni = (DuranVarlik.Durum.PASIF if varlik.durum == DuranVarlik.Durum.AKTIF
                else DuranVarlik.Durum.AKTIF)
        try:
            dv_servis.durum_degistir(varlik, durum=yeni, kullanici=request.user)
            messages.success(request, f"{varlik.demirbas_kodu} {varlik.get_durum_display().lower()} yapıldı.")
        except dv_servis.DuranVarlikHatasi as e:
            messages.error(request, str(e))
    return redirect("core:duran_varlik_detay", pk=pk)


@ekran_gerekli("duran_varliklar")
def duran_varlik_kalem_bagla(request, pk):
    varlik = get_object_or_404(DuranVarlik, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            dv_servis.satir_bagla(varlik, request.POST.get("satir_id"), kullanici=request.user)
            messages.success(request, "Fatura kalemi karta bağlandı.")
        except dv_servis.DuranVarlikHatasi as e:
            messages.error(request, str(e))
    return redirect("core:duran_varlik_detay", pk=pk)


@ekran_gerekli("duran_varliklar")
def duran_varlik_kalem_cikar(request, pk, satir_id):
    varlik = get_object_or_404(DuranVarlik, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            dv_servis.satir_cikar(varlik, satir_id, kullanici=request.user)
            messages.success(request, "Fatura kalemi karttan çıkarıldı.")
        except dv_servis.DuranVarlikHatasi as e:
            messages.error(request, str(e))
    return redirect("core:duran_varlik_detay", pk=pk)


@ekran_gerekli("duran_varliklar")
def duran_varlik_bol(request, pk):
    """Kartı yeni kartlara böl (kısmi satış için): yeni kart sayısı + her kartın adı/maliyeti (varsayılan eşit; kuruş son karta). Muhasebe fişi yazılmaz."""
    varlik = get_object_or_404(DuranVarlik, pk=pk, silindi=False)
    if not dv_servis.bolunebilir_mi(varlik):
        messages.error(request, "Yalnız aktif, satılmamış ve bölünmemiş kart bölünebilir.")
        return redirect("core:duran_varlik_detay", pk=pk)
    try:
        adet = min(max(int(request.POST.get("adet") or request.GET.get("adet") or 2), 2), 50)
    except ValueError:
        adet = 2
    satirlar = None
    if request.method == "POST" and request.POST.get("islem") == "kaydet":
        satirlar = [{"ad": request.POST.get(f"ad_{i}", ""), "maliyet": request.POST.get(f"maliyet_{i}", "")} for i in range(1, adet + 1)]
        try:
            yeniler = dv_servis.bol(varlik, satirlar, kullanici=request.user)
            messages.success(request, f"{varlik.demirbas_kodu} bölündü: " + ", ".join(y.demirbas_kodu for y in yeniler) + ". Muhasebe fişi yazılmadı; hesap bakiyesi değişmedi.")
            return redirect("core:duran_varlik_detay", pk=pk)
        except dv_servis.DuranVarlikHatasi as e:
            messages.error(request, str(e))
    if satirlar is None:
        satirlar = [{"ad": o["ad"], "maliyet": format_tr(o["maliyet"])} for o in dv_servis.bolme_onerisi(varlik, adet)]
    for i, s in enumerate(satirlar, 1):
        s["no"] = i
    return render(request, "core/duran_varlik_bol.html", {"varlik": varlik, "adet": adet, "satirlar": satirlar})


@ekran_gerekli("duran_varliklar")
def duran_varlik_bolmeyi_geri_al(request, pk):
    varlik = get_object_or_404(DuranVarlik, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            dv_servis.bolmeyi_geri_al(varlik, kullanici=request.user)
            messages.success(request, f"{varlik.demirbas_kodu} bölmesi geri alındı; kart yeniden aktif.")
        except dv_servis.DuranVarlikHatasi as e:
            messages.error(request, str(e))
    return redirect("core:duran_varlik_detay", pk=pk)


@ekran_gerekli_herhangi("alis_faturalari", "satis_faturalari")
def fatura_sil_gorunum(request, pk):
    fatura = get_object_or_404(Fatura, pk=pk, silindi=False)
    yon = fatura.yon
    if request.method == "POST":
        try:
            fatura_servis.fatura_sil(fatura, kullanici=request.user)
        except fatura_servis.FaturaHatasi as e:
            messages.error(request, str(e))
            return redirect("core:fatura_detay", pk=fatura.pk)
        messages.success(request, "Fatura ve bağlı yevmiye kaydı kalıcı olarak silindi.")
    return redirect(_fatura_liste_url(yon))


@ekran_gerekli_herhangi("alis_faturalari", "satis_faturalari")
def fatura_onayla(request, pk):
    fatura = get_object_or_404(Fatura, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fatura_servis.fatura_onayla(fatura, kullanici=request.user)
            messages.success(
                request, f"Fatura onaylandı; fiş {fatura.fis.yil}/{fatura.fis.fis_no} oluştu.")
            for u in fatura_servis.asiri_cevrim_uyarilari(fatura):
                messages.warning(request, "⚠ Birim çevrimi: " + u)
            ihr_uyari = fatura_servis.ihracat_tip_uyarisi(fatura)
            if ihr_uyari:
                messages.warning(request, "⚠ " + ihr_uyari)
        except fatura_servis.FaturaHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fatura_detay", pk=fatura.pk)


# === İNSAN KAYNAKLARI > Yemek Takibi ====================================================
def _yemek_takibi_bu_ay():
    bugun = tr_bugun()
    return bugun.replace(day=1), bugun


def _yemek_takibi_liste_url(cari_id=None):
    url = reverse("core:yemek_takibi")
    return f"{url}?cari={cari_id}" if cari_id else url


def _yemek_takibi_filtrele(request):
    """GET parametrelerinden (cari, tarih aralığı) çözer + aktif kayıtları/özeti getirir.
    Liste ekranı ve PDF dökümü aynı filtre mantığını kullanır."""
    form = YemekTakibiFiltreForm(request.GET or None)
    if form.is_valid():
        cari = form.cleaned_data["cari"]
        baslangic, bitis = form.cleaned_data["baslangic"], form.cleaned_data["bitis"]
    else:
        # Tarih aralığı eksik/geçersizse (örn. kayıt eklendikten sonra yalnız ?cari= ile
        # dönülünce) varsayılan bu-ay aralığına düş, ama GET'te bir cari geldiyse onu
        # yok SAYMA — form'u tutarlı biçimde (cari + hesaplanan aralık) yeniden kur.
        baslangic, bitis = _yemek_takibi_bu_ay()
        cari_id = request.GET.get("cari")
        cari = Cari.objects.filter(pk=cari_id, silindi=False).first() if cari_id else None
        form = YemekTakibiFiltreForm(initial={
            "cari": cari.pk if cari else None, "baslangic": baslangic, "bitis": bitis})
    kayitlar = list(yemek_takibi_servis.aktif_kayitlar(
        cari=cari, baslangic=baslangic, bitis=bitis))
    gun, kisi, tutar = yemek_takibi_servis.aylik_ozet(kayitlar)
    return form, cari, baslangic, bitis, kayitlar, gun, kisi, tutar


@ekran_gerekli("yemek_takibi")
def yemek_takibi(request):
    form, cari, baslangic, bitis, kayitlar, gun, kisi, tutar = _yemek_takibi_filtrele(request)
    return render(request, "core/yemek_takibi_listesi.html", {
        "form": form, "kayitlar": kayitlar, "cari": cari,
        "baslangic": baslangic, "bitis": bitis,
        "gun": gun, "kisi": kisi, "tutar": tutar,
        "ekle_url": f"{reverse('core:yemek_sayimi_ekle')}{'?cari=' + str(cari.pk) if cari else ''}",
        "pdf_url": f"{reverse('core:yemek_takibi_pdf')}?{request.GET.urlencode()}",
    })


@ekran_gerekli("yemek_takibi")
def yemek_takibi_pdf(request):
    """Filtrelenen dökümün PDF'i (WeasyPrint, A4) — çek bordrosu PDF'iyle aynı desen."""
    import base64

    from django.contrib.staticfiles import finders
    from weasyprint import HTML

    _form, cari, baslangic, bitis, kayitlar, gun, kisi, tutar = _yemek_takibi_filtrele(request)
    ctx = {"cari": cari, "baslangic": baslangic, "bitis": bitis,
           "kayitlar": kayitlar, "gun": gun, "kisi": kisi, "tutar": tutar}
    logo_yol = finders.find("core/img/semta-logo.png")
    if logo_yol:
        with open(logo_yol, "rb") as f:
            ctx["logo_b64"] = base64.b64encode(f.read()).decode("ascii")
    html = render_to_string("core/yemek_takibi_pdf.html", ctx)
    pdf = HTML(string=html).write_pdf()
    resp = HttpResponse(pdf, content_type="application/pdf")
    dosya_adi = f"yemek-takibi-{baslangic:%Y-%m-%d}-{bitis:%Y-%m-%d}.pdf"
    resp["Content-Disposition"] = f'inline; filename="{dosya_adi}"'
    return resp


@ekran_gerekli("yemek_takibi")
def yemek_sayimi_ekle(request):
    if request.method == "POST":
        form = YemekSayimForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                yemek_takibi_servis.kayit_ekle(
                    cari=cd["cari"], tarih=cd["tarih"], kisi_sayisi=cd["kisi_sayisi"],
                    birim_fiyat=cd["birim_fiyat"], notlar=cd["notlar"], kullanici=request.user)
                messages.success(request, "Kayıt eklendi.")
                return redirect(_yemek_takibi_liste_url(cd["cari"].pk))
            except yemek_takibi_servis.YemekTakibiHatasi as e:
                form.add_error(None, str(e))
    else:
        initial = {}
        cari_id = request.GET.get("cari")
        if cari_id:
            cari_obj = Cari.objects.filter(pk=cari_id, silindi=False).first()
            if cari_obj:
                initial["cari"] = cari_obj.pk
                son_fiyat = yemek_takibi_servis.son_birim_fiyat(cari_obj)
                if son_fiyat is not None:
                    initial["birim_fiyat"] = son_fiyat
        form = YemekSayimForm(initial=initial)
    return render(request, "core/yemek_sayimi_form.html",
                  {"form": form, "baslik": "Yeni Kayıt"})


@ekran_gerekli("yemek_takibi")
def yemek_sayimi_duzenle(request, pk):
    kayit = get_object_or_404(YemekSayimi, pk=pk, silindi=False)
    if request.method == "POST":
        form = YemekSayimForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                yemek_takibi_servis.kayit_guncelle(
                    kayit, tarih=cd["tarih"], kisi_sayisi=cd["kisi_sayisi"],
                    birim_fiyat=cd["birim_fiyat"], notlar=cd["notlar"], kullanici=request.user)
                messages.success(request, "Kayıt güncellendi.")
                return redirect(_yemek_takibi_liste_url(kayit.cari_id))
            except yemek_takibi_servis.YemekTakibiHatasi as e:
                form.add_error(None, str(e))
    else:
        form = YemekSayimForm(initial={
            "cari": kayit.cari_id, "tarih": kayit.tarih, "kisi_sayisi": kayit.kisi_sayisi,
            "birim_fiyat": kayit.birim_fiyat, "notlar": kayit.notlar})
    return render(request, "core/yemek_sayimi_form.html",
                  {"form": form, "baslik": "Kayıt Düzenle", "duzenlenen": kayit})


@ekran_gerekli("yemek_takibi")
def yemek_sayimi_sil(request, pk):
    kayit = get_object_or_404(YemekSayimi, pk=pk, silindi=False)
    cari_id = kayit.cari_id
    if request.method == "POST":
        yemek_takibi_servis.kayit_sil(kayit, kullanici=request.user)
        messages.success(request, "Kayıt silindi.")
    return redirect(_yemek_takibi_liste_url(cari_id))


# === İNSAN KAYNAKLARI ===
_PERSONEL_ALANLARI = (
    "ad", "soyad", "tc_kimlik_no", "dogum_tarihi", "kan_grubu", "telefon", "eposta", "adres",
    "acil_durum_kisi", "acil_durum_telefon", "acil_durum_kisi_2", "acil_durum_telefon_2", "dogum_yeri", "baba_adi", "ana_adi", "cinsiyet", "medeni_durum",
    "cocuk_sayisi", "ogrenim_durumu", "uyruk", "meslek_kodu", "meslek_adi", "emekli_sgdp", "departman", "gorev", "ise_giris_tarihi",
    "isten_cikis_tarihi", "cikis_nedeni", "notlar", "iban", "banka_adi", "hesap_sahibi")


def _personel_form_kw(cd):
    kw = {k: cd.get(k) for k in _PERSONEL_ALANLARI}
    # Yalnız İzinler yetkisi olan formda bulunur; boş bırakılırsa mevcut değer korunur.
    if cd.get("izin_onceki_kullanilan") is not None:
        kw["izin_onceki_kullanilan"] = cd["izin_onceki_kullanilan"]
    return kw


def _personel_form_context(form, baslik, **ek):
    from core.dogrulama import TR_BANKA_KODLARI
    return {"form": form, "baslik": baslik, "departmanlar": personel_servis.departmanlar(),
            "gorevler": personel_servis.gorevler(), "banka_kodlari": TR_BANKA_KODLARI, **ek}


@ekran_gerekli("personel")
def personeller(request):
    ara = (request.GET.get("ara") or "").strip()
    durum = request.GET.get("durum") or "aktif"
    if durum not in personel_servis.DURUMLAR:
        durum = "aktif"
    departman = (request.GET.get("departman") or "").strip()
    bugun = tr_bugun()
    liste = list(personel_servis.personel_listele(
        ara=ara, durum=durum, departman=departman, bugun=bugun))
    belge_gorebilir = ekran_gorebilir(request.user, "personel_belgeleri")      # belge bilgisi yalnız belge yetkisi olana (rozet + süzgeç)
    belge_uyari = belge_gorebilir and request.GET.get("belge") == "uyari"
    if belge_gorebilir:
        uyarili = {u.belge.personel_id for u in belge_servis.suresi_dolacaklar(bugun=bugun)}
        for p in liste:
            p.belge_uyari = p.pk in uyarili
        if belge_uyari:
            liste = [p for p in liste if p.belge_uyari]
    # Ücret listede GÖSTERİLMEZ (yetkisi olana da): yalnız personel kartı > Ücret sekmesinde görünür.
    return render(request, "core/personel_listesi.html", {
        "personeller": liste, "ara": ara, "durum": durum, "secili_departman": departman,
        "departmanlar": personel_servis.departmanlar(), "bugun": bugun,
        "belge_gorebilir": belge_gorebilir, "belge_uyari": belge_uyari})


@never_cache
@ekran_gerekli("personel")
def personel_ekle(request):
    izin_alani = ekran_gorebilir(request.user, "personel_izinleri")
    if request.method == "POST":
        form = PersonelForm(request.POST, izin_alani=izin_alani)
        if form.is_valid():
            try:
                p = personel_servis.personel_olustur(
                    **_personel_form_kw(form.cleaned_data), kullanici=request.user)
                messages.success(request, f"Personel kartı eklendi: {p.ad_soyad}")
                if ekran_gorebilir(request.user, "personel_belgeleri"):                  # yeni işe giriş: evrak/kontrol listesi açılır
                    return redirect(_personel_sekme_url(p.pk, "ise_giris"))
                return redirect("core:personel_detay", pk=p.pk)
            except personel_servis.PersonelHatasi as e:
                form.add_error(None, str(e))
    else:
        form = PersonelForm(izin_alani=izin_alani)
    return render(request, "core/personel_form.html",
                  _personel_form_context(form, "Yeni Personel", izin_alani=izin_alani))


@never_cache
@ekran_gerekli("personel")
def personel_duzenle(request, pk):
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    izin_alani = ekran_gorebilir(request.user, "personel_izinleri")
    if request.method == "POST":
        form = PersonelForm(request.POST, izin_alani=izin_alani)
        if form.is_valid():
            try:
                personel_servis.personel_guncelle(
                    p, **_personel_form_kw(form.cleaned_data), kullanici=request.user)
                messages.success(request, "Personel kartı güncellendi.")
                return redirect("core:personel_detay", pk=p.pk)
            except personel_servis.PersonelHatasi as e:
                form.add_error(None, str(e))
    else:
        baslangic = {k: getattr(p, k) for k in _PERSONEL_ALANLARI}
        baslangic["izin_onceki_kullanilan"] = p.izin_onceki_kullanilan
        form = PersonelForm(initial=baslangic, izin_alani=izin_alani)
    ek = {"duzenlenen": p, "izin_alani": izin_alani}
    if izin_alani:
        ek["hak_edilen_bugun"] = izin_servis.bakiye(p).hak_edilen
    return render(request, "core/personel_form.html",
                  _personel_form_context(form, "Personel Düzenle", **ek))


_PERSONEL_SEKMELERI = (("genel", "Genel"), ("ise_giris", "İşe Giriş"), ("ucret", "Ücret"), ("izin", "İzin"),
                       ("belgeler", "Belgeler"), ("devam", "Devam"), ("mesai", "Mesai Hesabı"))


def _personel_sekme_url(personel_id, sekme="genel"):
    """Personel kartının sekmesi (genel = sekmesiz adres). Kayıt ekle/düzenle/sil sonrası ilgili sekmeye dönüş."""
    url = reverse("core:personel_detay", args=[personel_id])
    return url if sekme == "genel" else f"{url}?sekme={sekme}"


def _personel_gorunur_sekmeler(user):
    """Kullanıcının görebildiği sekmeler (bölümlerin ayrı ekran yetkileri korunur): ücret/izin/belge/devam yetkileri, mesai hesabı yalnız yönetici."""
    y = ekranlar_gorebilir(user, "personel_ucret", "personel_izinleri", "personel_belgeleri", "personel_devam")        # tek sorgu
    izinli = {"genel": True, "ise_giris": y["personel_belgeleri"], "ucret": y["personel_ucret"], "izin": y["personel_izinleri"],
              "belgeler": y["personel_belgeleri"], "devam": y["personel_devam"], "mesai": yonetici_mi(user)}
    return [(k, ad) for k, ad in _PERSONEL_SEKMELERI if izinli[k]]


def _ise_giris_baslangic(kayit):
    return {"calisma_sekli": kayit.calisma_sekli, "deneme_suresi_ay": kayit.deneme_suresi_ay, "haftalik_calisma_saati": kayit.haftalik_calisma_saati,
            "calisma_gunleri": kayit.calisma_gunleri, "calisma_saatleri": kayit.calisma_saatleri,
            "ucret_odeme": kayit.ucret_odeme, "notlar": kayit.notlar}


@ekran_gerekli_hepsi("personel", "personel_belgeleri")
def ise_giris_kaydet(request, pk):
    """Personel kartı > İşe Giriş: sözleşme parametrelerini kaydeder (POST); hata varsa sekmede mesajla döner."""
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        form = IseGirisKaydiForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                ise_giris_servis.kayit_kaydet(
                    p, calisma_sekli=cd.get("calisma_sekli") or "TAM", deneme_suresi_ay=cd.get("deneme_suresi_ay"), haftalik_calisma_saati=cd.get("haftalik_calisma_saati"),
                    calisma_gunleri=cd.get("calisma_gunleri", ""), calisma_saatleri=cd.get("calisma_saatleri", ""),
                    ucret_odeme=cd.get("ucret_odeme", ""), notlar=cd.get("notlar", ""), kullanici=request.user)
                messages.success(request, "İşe giriş bilgileri kaydedildi.")
            except ise_giris_servis.IseGirisHatasi as e:
                messages.error(request, str(e))
        else:
            messages.error(request, "Kayıt yapılamadı: " + "; ".join(f"{form.fields[k].label}: {' '.join(v)}" for k, v in form.errors.items()))
    return redirect(_personel_sekme_url(p.pk, "ise_giris"))


def _belge_bazli_pdf(ctx, belgeler) -> bytes:
    """İşe giriş paketi PDF'i: HER BELGE AYRI render edilir, böylece sayfa altlığı o belgenin kendi "Sayfa 1 / N"sidir (N = o belgenin sayfa sayısı;
    paket için ortak numara yok); sayfalar WeasyPrint'in kendi birleştirmesiyle (``Document.copy``) tek PDF'e dizilir — ek kütüphane gerekmez. Her belge zaten
    yeni sayfadan başlıyordu, bu yüzden toplam sayfa sayısı değişmez. Tek belgede çıktı eskisiyle aynıdır."""
    from weasyprint import HTML
    belgeler_render = [HTML(string=render_to_string("core/ise_giris_paket_pdf.html", {**ctx, "belgeler": [b]})).render() for b in belgeler]
    if len(belgeler_render) == 1:
        return belgeler_render[0].write_pdf()
    return belgeler_render[0].copy([sayfa for d in belgeler_render for sayfa in d.pages]).write_pdf()


@ekran_gerekli_hepsi("personel", "personel_belgeleri")
def ise_giris_paket_pdf(request, pk):
    """İşe giriş evrak paketi (iş sözleşmesi, KVKK, fazla çalışma muvafakatnamesi…): seçilen şablonlar personel/firma bilgisiyle doldurulur,
    tek A4 PDF olarak döner (yalnız indirilir). POST: zorunlu "belge_tarihi" ({bugun} ve PDF anteti bundan beslenir; basım zamanı kaydedilir; GET yazmaz). Ücret yalnız `personel_ucret` yetkisi olana basılır, yoksa noktalı çizgi.
    Eksik bilgi basımı engellemez (çıktıda elle doldurulacak noktalı çizgi olur). Sayfa numarası BELGE BAZLIDIR (bkz. ``_belge_bazli_pdf``)."""
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    donus = _personel_sekme_url(p.pk, request.POST.get("donus") if request.POST.get("donus") in ("ise_giris", "belgeler") else "ise_giris")
    if request.method != "POST":
        return redirect(donus)
    secilen = set(request.POST.getlist("belge"))
    sablonlar = belge_sablon_servis.paket_sirala([s for s in belge_sablon_servis.hazirla(request.user) if s.aktif and s.kod in secilen])   # sözleşme en başta
    bilgi_formu = ise_giris_servis.BILGI_FORMU_KODU in secilen
    if not sablonlar and not bilgi_formu:
        messages.error(request, "Basılacak belge seçilmedi. (Aktif şablonlar Ayarlar > Belge Şablonları'ndan belirlenir.)")
        return redirect(donus)
    ctx = _pdf_firma_baglami()
    tarih_ham = (request.POST.get("belge_tarihi") or "").strip()          # zorunlu; geçmiş/gelecek serbest ({bugun} + PDF anteti bu tarihten beslenir)
    try:
        belge_tarihi = datetime.date.fromisoformat(tarih_ham)
        if not 2000 <= belge_tarihi.year <= 2100:
            raise ValueError
    except ValueError:
        messages.error(request, "Belge tarihi boş bırakılamaz; geçerli bir tarih seçin.")
        return redirect(donus)
    ucret = ise_giris_servis.ucret_metni(p, bugun=belge_tarihi) if ekran_gorebilir(request.user, "personel_ucret") else ""
    belgeler = ise_giris_servis.paket_hazirla(p, ctx["firma"], ise_giris_servis.kayit_oku(p), sablonlar, bilgi_formu=bilgi_formu,
                                              ucret=ucret, bugun=belge_tarihi, ayar=ise_giris_servis.sozlesme_ayari())
    ctx.update({"belgeler": belgeler, "belge_tarihi": belge_tarihi, "personel": p})
    pdf = _belge_bazli_pdf(ctx, belgeler)                                                      # yalnız indirilir; özlüğe kayıt yapılmaz
    ise_giris_servis.paket_basildi(p, kullanici=request.user)
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = _pdf_content_disposition(_pdf_dosya_adi("ise-giris-evraklari", p.ad_soyad, belge_tarihi.isoformat()))
    resp["Cache-Control"] = "private, no-store"
    return resp


@ekran_gerekli_hepsi("personel", "personel_belgeleri")
def ise_giris_muhasebe_indir(request, pk, bicim):
    """Muhasebe paketi indirme (GET, hiçbir şey yazmaz): ``muhasebe.xlsx`` (iki sütunlu bilgi listesi) / ``muhasebe.pdf`` (imzasız bilgi formu).
    Eksik bilgi indirmeyi engellemez (Excel'de zorunlu eksikler kırmızı). Ücret yalnız `personel_ucret` yetkisi olana dahil edilir."""
    if bicim not in ("xlsx", "pdf"):
        raise Http404
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    bugun = tr_bugun()
    firma = firma_servis.firma_bilgisi_getir()
    kayit = ise_giris_servis.kayit_oku(p)
    ayar = ise_giris_servis.sozlesme_ayari()
    ucret_gorebilir = ekran_gorebilir(request.user, "personel_ucret")
    ad = ise_giris_muhasebe_servis.dosya_adi(p, bicim, bugun)
    if bicim == "xlsx":
        veri = ise_giris_muhasebe_servis.excel(p, firma, kayit, ucret_gorebilir=ucret_gorebilir, bugun=bugun, ayar=ayar)
        resp = HttpResponse(veri, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = _pdf_content_disposition(ad, ek="attachment")
    else:
        from weasyprint import HTML
        ctx = _pdf_firma_baglami()
        ctx.update({"belgeler": [ise_giris_muhasebe_servis.pdf_belgesi(p, firma, kayit, ucret_gorebilir=ucret_gorebilir, bugun=bugun, ayar=ayar)],
                    "belge_tarihi": bugun, "personel": p})
        resp = HttpResponse(HTML(string=render_to_string("core/ise_giris_paket_pdf.html", ctx)).write_pdf(), content_type="application/pdf")
        resp["Content-Disposition"] = _pdf_content_disposition(ad)
    resp["Cache-Control"] = "private, no-store"
    return resp


@ekran_gerekli_hepsi("personel", "personel_belgeleri")
def ise_giris_muhasebe_gonderildi(request, pk):
    """"Muhasebeye gönderildi" işareti (POST): tarih (boşsa bugün) yazılır; ``geri_al=1`` temizler. Paketi indirmek gönderim sayılmaz."""
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        geri_al = request.POST.get("geri_al") == "1"
        tarih = None
        ham = (request.POST.get("tarih") or "").strip()
        try:
            if ham and not geri_al:
                tarih = datetime.date.fromisoformat(ham)
            ise_giris_muhasebe_servis.gonderildi_isaretle(p, tarih=tarih, geri_al=geri_al, kullanici=request.user)
            messages.success(request, "Muhasebe gönderim işareti kaldırıldı." if geri_al else "Muhasebeye gönderildi olarak işaretlendi.")
        except ValueError as e:                                      # IseGirisHatasi ve geçersiz tarih (ikisi de ValueError)
            messages.error(request, str(e) if isinstance(e, ise_giris_servis.IseGirisHatasi) else "Geçersiz tarih.")
    return redirect(_personel_sekme_url(p.pk, "ise_giris") + "#muhasebe-paketi")


@never_cache
@ekran_gerekli("personel")
def personel_detay(request, pk):
    """Personel kartı: sabit başlık + sekmeler (?sekme=genel|ucret|izin|belgeler|devam|mesai). YALNIZ açık sekmenin verisi yüklenir; diğer sekmeler
    için başlıktaki sayı rozetleri ucuz sayım sorgularıyla gelir. Yetkisiz/geçersiz sekme Genel'e düşer."""
    p = get_object_or_404(Personel.objects.select_related("kullanici"), pk=pk, silindi=False)
    bugun = tr_bugun()
    gorunur = _personel_gorunur_sekmeler(request.user)
    kodlar = [k for k, _ in gorunur]
    sekme = request.GET.get("sekme")
    if sekme not in kodlar:
        sekme = "genel"
    ctx = {"p": p, "calisiyor": personel_servis.aktif_mi(p, bugun), "sekme": sekme}
    rozet = {}                                                              # sekme -> (sayı, uyarı mı)
    if "ucret" in kodlar:
        if sekme == "ucret":
            ctx["guncel_ucret"] = ucret_servis.gecerli_ucret(p, bugun)
            ctx["ucret_gecmisi"] = list(ucret_servis.ucretler(p))
            rozet["ucret"] = (len(ctx["ucret_gecmisi"]), False)
        else:
            rozet["ucret"] = (PersonelUcret.objects.filter(personel=p, silindi=False).count(), False)
    if "izin" in kodlar:
        rozet["izin"] = (PersonelIzin.objects.filter(personel=p, silindi=False).count(), False)
        if sekme == "izin":
            ctx["bakiye"] = izin_servis.bakiye(p, bugun=bugun)
            ctx["son_izinler"] = list(
                PersonelIzin.objects.filter(personel=p, silindi=False).select_related("imzali_belge")
                .order_by("-baslangic", "-id")[:10])
    if "belgeler" in kodlar:
        belgeler = belge_servis.belge_durumlari(p, bugun=bugun)
        rozet["belgeler"] = (len(belgeler), any(d in ("SURESI_DOLDU", "YAKLASIYOR") for _b, d, _k in belgeler))
        if sekme == "belgeler":
            ctx["belgeler"] = belgeler
            ctx["uretilebilir_sablonlar"] = [s for s in belge_sablon_servis.gorunum_listesi() if s["aktif"]]       # "Şablondan üret" (salt-okunur, GET yazmaz)
            ctx["bugun_iso"] = bugun.isoformat()                                                                    # «Belge tarihi» varsayılanı
        kl = ise_giris_servis.kontrol_listesi(p, belgeler=belgeler, bugun=bugun)                 # aynı belge listesinden, ek sorgu yok
        rozet["ise_giris"] = (kl["eksik_zorunlu"], kl["eksik_zorunlu"] > 0 or kl["uyari"])
        if sekme == "ise_giris":
            ctx["kontrol"] = kl
            ctx["ise_giris_kaydi"] = ise_giris_servis.kayit_oku(p)
            ayar = ise_giris_servis.sozlesme_ayari()
            ctx["ise_giris_form"] = IseGirisKaydiForm(initial=_ise_giris_baslangic(ctx["ise_giris_kaydi"]), varsayilan=ayar)
            ctx["sozlesme_ayari"] = ayar
            ctx["ise_giris_duzenlenebilir"] = ekran_gorebilir(request.user, "personel")
            ucret_gorebilir = ekran_gorebilir(request.user, "personel_ucret")
            firma = firma_servis.firma_bilgisi_getir()
            ctx["paket_belgeleri"] = [{"kod": ise_giris_servis.BILGI_FORMU_KODU, "baslik": "PERSONEL BİLGİ FORMU (PERSONEL KARTINDAN OTOMATİK DOLAR)", "aktif": True},
                                      *[s for s in belge_sablon_servis.gorunum_listesi() if s["aktif"]]]
            ctx["eksik_bilgiler"] = ise_giris_servis.eksik_bilgiler(
                p, firma, ctx["ise_giris_kaydi"], ucret_gorebilir=ucret_gorebilir, ayar=ayar,
                ucret=ise_giris_servis.ucret_metni(p, bugun=bugun) if ucret_gorebilir else "")
            ctx["etkin_sozlesme"] = ise_giris_servis.etkin_sozlesme(ctx["ise_giris_kaydi"], ayar)
            ctx["muhasebe"] = ise_giris_muhasebe_servis.hazirlik(p, ctx["ise_giris_kaydi"], bugun=bugun)
            ctx["bugun_iso"] = bugun.isoformat()
            ctx["ucret_gorebilir"] = ucret_gorebilir
    if sekme == "genel":
        bitis = p.isten_cikis_tarihi if (p.isten_cikis_tarihi and p.isten_cikis_tarihi < bugun) else bugun
        ctx["kidem"] = kidem_metni(p.ise_giris_tarihi, bitis)
    if sekme == "devam":
        ozet = devam_servis.aylik_ozet(bugun.year, bugun.month, bugun=bugun, personel_ids=[p.pk])
        ctx["devam_ozet"] = ozet[0] if ozet else None
        ctx["devam_ay"] = bugun.replace(day=1)
        ctx["devam_ay_param"] = f"{bugun.year:04d}-{bugun.month:02d}"
    if sekme == "mesai":
        ctx["atolye_operator"] = atolye_servis.operator_mu(p)
    ctx["sekmeler"] = [{"kod": k, "ad": ad, "url": _personel_sekme_url(p.pk, k), "aktif": k == sekme,
                        "sayi": rozet.get(k, (None, False))[0], "uyari": rozet.get(k, (None, False))[1]} for k, ad in gorunur]
    return render(request, "core/personel_detay.html", ctx)


@ekran_gerekli("personel")
def personel_sil(request, pk):
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            personel_servis.personel_sil(p, kullanici=request.user)
        except personel_servis.PersonelHatasi as e:
            messages.error(request, str(e))
            return redirect("core:personel_detay", pk=p.pk)
        messages.success(request, f"Personel kartı silindi: {p.ad_soyad}")
        return redirect("core:personeller")
    return redirect("core:personel_detay", pk=p.pk)


# --- Ücretler --- (yalnız KAYIT; bordro/brüt/SGK/vergi hesabı yok — dönüş her zaman personel kartı)
@ekran_gerekli("personel_ucret")
def ucret_ekle(request):
    pid = request.GET.get("personel")
    donus_pk = int(pid) if pid and pid.isdigit() else None
    if request.method == "POST":
        form = PersonelUcretForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                u = ucret_servis.ucret_ekle(
                    cd["personel"], gecerlilik_baslangic=cd["gecerlilik_baslangic"],
                    tip=cd["tip"], net_tutar=cd.get("net_tutar"),
                    aciklama=cd.get("aciklama", ""), kullanici=request.user)
                messages.success(request, f"Ücret kaydedildi: {u.personel.ad_soyad}.")
                return redirect(_personel_sekme_url(u.personel_id, "ucret"))
            except ucret_servis.PersonelUcretHatasi as e:
                form.add_error(None, str(e))
    else:
        form = PersonelUcretForm(initial={"personel": donus_pk} if donus_pk else None)
    return render(request, "core/ucret_form.html", {
        "form": form, "baslik": "Yeni Ücret Kaydı", "donus_pk": donus_pk})


@ekran_gerekli("personel_ucret")
def ucret_duzenle(request, pk):
    ucret = get_object_or_404(
        PersonelUcret.objects.select_related("personel"), pk=pk, silindi=False,
        personel__silindi=False)
    if request.method == "POST":
        form = PersonelUcretForm(request.POST, personel_sabit=True)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                ucret_servis.ucret_guncelle(
                    ucret, gecerlilik_baslangic=cd["gecerlilik_baslangic"], tip=cd["tip"],
                    net_tutar=cd.get("net_tutar"), aciklama=cd.get("aciklama", ""),
                    kullanici=request.user)
                messages.success(request, "Ücret kaydı güncellendi.")
                return redirect(_personel_sekme_url(ucret.personel_id, "ucret"))
            except ucret_servis.PersonelUcretHatasi as e:
                form.add_error(None, str(e))
    else:
        form = PersonelUcretForm(personel_sabit=True, initial={
            "gecerlilik_baslangic": ucret.gecerlilik_baslangic, "tip": ucret.tip,
            "net_tutar": ucret.net_tutar, "aciklama": ucret.aciklama})
    return render(request, "core/ucret_form.html", {
        "form": form, "baslik": "Ücret Kaydı Düzenle", "duzenlenen": ucret})


@ekran_gerekli("personel_ucret")
def ucret_sil(request, pk):
    ucret = get_object_or_404(
        PersonelUcret.objects.select_related("personel"), pk=pk, silindi=False,
        personel__silindi=False)
    if request.method == "POST":
        ucret_servis.ucret_sil(ucret, kullanici=request.user)
        messages.success(request, f"Ücret kaydı silindi: {ucret.personel.ad_soyad}")
    return redirect(_personel_sekme_url(ucret.personel_id, "ucret"))


# --- İzinler ---
def _tarih_param(request, ad):
    ham = (request.GET.get(ad) or "").strip()
    try:
        return datetime.date.fromisoformat(ham) if ham else None
    except ValueError:
        return None


@ekran_gerekli("personel_izinleri")
def izinler(request):
    bugun = tr_bugun()
    personel_id = request.GET.get("personel") or ""
    tur = request.GET.get("tur") or ""
    if tur not in PersonelIzin.Tur.values:
        tur = ""
    bas, bit = _tarih_param(request, "bas"), _tarih_param(request, "bit")
    izinde = request.GET.get("izinde") == "1"
    kayitlar = izin_servis.izin_listele(
        personel_id=personel_id if personel_id.isdigit() else None, tur=tur,
        baslangic=bas, bitis=bit, izinde_bugun=bugun if izinde else None)
    sayfa = Paginator(kayitlar, 50).get_page(request.GET.get("sayfa"))
    sabit_qs = request.GET.copy()
    sabit_qs.pop("sayfa", None)
    return render(request, "core/izin_listesi.html", {
        "kayitlar": sayfa, "personeller": personel_servis.aktif_personeller(),
        "turler": PersonelIzin.Tur.choices, "secili_personel": personel_id, "secili_tur": tur,
        "bas": bas, "bit": bit, "izinde": izinde, "bugun": bugun,
        "personel_link": ekran_gorebilir(request.user, "personel"),
        "sabit_qs": sabit_qs.urlencode()})


@ekran_gerekli("personel_izinleri")
def izin_bakiyeleri(request):
    bugun = tr_bugun()
    ayrilan_dahil = request.GET.get("ayrilan") == "1"
    personeller = (personel_servis.aktif_personeller() if ayrilan_dahil
                   else personel_servis.calisan_personeller(bugun))
    personeller = list(personeller)
    bakiyeler = izin_servis.bakiyeler(personeller, bugun=bugun)
    satirlar = [{"p": p, "b": bakiyeler[p.pk],
                 "ayrildi": bool(p.isten_cikis_tarihi and p.isten_cikis_tarihi < bugun)}
                for p in personeller]
    return render(request, "core/izin_bakiyeleri.html", {
        "satirlar": satirlar, "ayrilan_dahil": ayrilan_dahil, "bugun": bugun})


def _tatil_tarihleri_json():
    """İzin formundaki JS gün-önerisinin resmî tatilleri de düşebilmesi için (bkz.
    personel_izin.pazarsiz_gun aynı listeyi sunucu tarafında kullanır)."""
    return json.dumps([t.isoformat() for t in tatil_servis.aktif_tatiller()
                       .values_list("tarih", flat=True)])


@ekran_gerekli("personel_izinleri")
def izin_ekle(request):
    if request.method == "POST":
        form = PersonelIzinForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                izin = izin_servis.izin_ekle(
                    cd["personel"], tur=cd["tur"], baslangic=cd["baslangic"], bitis=cd.get("bitis"),
                    gun=cd.get("gun"), aciklama=cd.get("aciklama", ""), kullanici=request.user,
                    saatlik=form.saatlik, baslangic_saati=cd.get("baslangic_saati"), bitis_saati=cd.get("bitis_saati"))
                messages.success(request, f"İzin kaydedildi: {izin.personel.ad_soyad} — {_izin_sure_metni(izin)}.")
                _mesai_cakisma_uyarisi(request, izin)
                return redirect(_izin_donus_url(request, izin.personel_id))
            except izin_servis.PersonelIzinHatasi as e:
                form.add_error(None, str(e))
    else:
        baslangic = {}
        pid = request.GET.get("personel")
        if pid and pid.isdigit():
            baslangic["personel"] = int(pid)
        form = PersonelIzinForm(initial=baslangic)
    return render(request, "core/izin_form.html", {
        "form": form, "baslik": "Yeni İzin", "sonraki": request.GET.get("sonraki", ""),
        "tatil_tarihleri_json": _tatil_tarihleri_json()})


@ekran_gerekli("personel_izinleri")
def izin_duzenle(request, pk):
    izin = get_object_or_404(
        PersonelIzin.objects.select_related("personel"), pk=pk, silindi=False,
        personel__silindi=False)
    if request.method == "POST":
        form = PersonelIzinForm(request.POST, personel_sabit=True)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                izin_servis.izin_guncelle(
                    izin, tur=cd["tur"], baslangic=cd["baslangic"], bitis=cd.get("bitis"),
                    gun=cd.get("gun"), aciklama=cd.get("aciklama", ""), kullanici=request.user,
                    saatlik=form.saatlik, baslangic_saati=cd.get("baslangic_saati"), bitis_saati=cd.get("bitis_saati"))
                messages.success(request, f"İzin güncellendi — {_izin_sure_metni(izin)}.")
                _mesai_cakisma_uyarisi(request, izin)
                return redirect(_izin_donus_url(request, izin.personel_id))
            except izin_servis.PersonelIzinHatasi as e:
                form.add_error(None, str(e))
    else:
        form = PersonelIzinForm(personel_sabit=True, initial={
            "tur": izin.tur, "baslangic": izin.baslangic, "bitis": izin.bitis,
            "gun": None if izin.saatlik else izin.gun, "aciklama": izin.aciklama,
            "sure_turu": "SAAT" if izin.saatlik else "GUN", "baslangic_saati": izin.baslangic_saati, "bitis_saati": izin.bitis_saati})
    return render(request, "core/izin_form.html", {
        "form": form, "baslik": "İzin Düzenle", "duzenlenen": izin,
        "sonraki": request.GET.get("sonraki", ""), "tatil_tarihleri_json": _tatil_tarihleri_json()})


@ekran_gerekli("personel_izinleri")
def izin_sil(request, pk):
    izin = get_object_or_404(
        PersonelIzin.objects.select_related("personel"), pk=pk, silindi=False,
        personel__silindi=False)
    if request.method == "POST":
        izin_servis.izin_sil(izin, kullanici=request.user)
        messages.success(request, f"İzin silindi: {izin.personel.ad_soyad}")
        return redirect(_izin_donus_url(request, izin.personel_id))
    return redirect("core:izinler")


@ekran_gerekli("personel")
def izin_formu_pdf(request, pk):
    """İzin Talep ve Onay Formu (WeasyPrint, tek sayfa A4) — teklif/çek PDF'leriyle aynı altyapı; yetki: personel kartı."""
    import base64

    from django.contrib.staticfiles import finders
    from weasyprint import HTML

    izin = get_object_or_404(PersonelIzin.objects.select_related("personel"), pk=pk, silindi=False, personel__silindi=False)
    firma = firma_servis.firma_bilgisi_getir()
    ctx = izin_servis.izin_formu_baglam(izin)
    ctx.update({"firma": firma, "belge_tarihi": tr_bugun(), "logo_b64": None})
    logo_bayt = None
    if firma.logo:
        try:
            with firma.logo.open("rb") as f:
                logo_bayt = f.read()
        except Exception:                                                      # bozuk/eksik dosya: statik logoya düş
            logo_bayt = None
    if not logo_bayt:
        logo_yol = finders.find("core/img/semta-logo.png")
        if logo_yol:
            with open(logo_yol, "rb") as f:
                logo_bayt = f.read()
    if logo_bayt:
        ctx["logo_b64"] = _gri_png_b64(logo_bayt)                              # siyah-beyaz form: logo gri tonlamalı
    html = render_to_string("core/izin_formu_pdf.html", ctx)
    pdf = HTML(string=html).write_pdf()
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = _pdf_content_disposition(_pdf_dosya_adi("izin-formu", izin.personel.ad_soyad, izin.baslangic.isoformat()))
    resp["Cache-Control"] = "private, no-store"
    return resp


def _gri_png_b64(bayt):
    """Logoyu gri tonlamalı PNG'ye çevirip base64 döner (şeffaf alan beyaz)."""
    import base64
    import io

    from PIL import Image

    try:
        img = Image.open(io.BytesIO(bayt))
        img.load()
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            img = img.convert("RGBA")
            duz = Image.new("RGB", img.size, (255, 255, 255))
            duz.paste(img, mask=img.split()[-1])
            img = duz
        img = img.convert("L")
        cikti = io.BytesIO()
        img.save(cikti, format="PNG")
        return base64.b64encode(cikti.getvalue()).decode("ascii")
    except Exception:
        return None


@ekran_gerekli("personel")
def izin_imzali_yukle(request, pk):
    """İmzalı formu (PDF/JPG/PNG ≤ 15 MB) izne bağlar + Özlük Belgeleri'ne "İzin formu – tarih"; yeniden yükleme eskisini değiştirir (onay ekranda)."""
    izin = get_object_or_404(PersonelIzin.objects.select_related("personel"), pk=pk, silindi=False, personel__silindi=False)
    if request.method == "POST":
        try:
            belge = izin_servis.imzali_form_yukle(izin, request.FILES.get("dosya"), kullanici=request.user)
            messages.success(request, f"İmzalı izin formu yüklendi: {izin.personel.ad_soyad} — {belge.aciklama} (Özlük Belgeleri'ne de eklendi).")
        except izin_servis.PersonelIzinHatasi as e:
            messages.error(request, str(e))
    return redirect(_izin_donus_url(request, izin.personel_id))


def _izin_sure_metni(izin):
    if izin.saatlik:
        return f"{izin.baslangic:%d.%m.%Y} {izin.baslangic_saati:%H:%M}–{izin.bitis_saati:%H:%M} ({izin_servis.sure_metni(izin.dakika)}, {izin.gun.normalize():f} gün karşılığı)"
    return f"{izin.gun.normalize():f} gün"


def _mesai_cakisma_uyarisi(request, izin):
    """Saatlik izin aralığında mesai kaydı varsa uyarı (engel yok)."""
    if not izin.saatlik:
        return
    kayitlar = izin_servis.mesai_cakismasi(izin.personel, izin.baslangic, izin.baslangic_saati, izin.bitis_saati)
    if kayitlar:
        from core.templatetags.core_extras import tr_zaman
        aralik = ", ".join(f"{tr_zaman(m.giris_zamani, 'H:i')}–{tr_zaman(m.cikis_zamani, 'H:i') if m.cikis_zamani else 'açık'}" for m in kayitlar)
        messages.warning(request, f"Dikkat: izin saatleri personelin mesai kaydıyla çakışıyor ({aralik}). Kayıt yapıldı; mesai kaydını kontrol edin.")


def _izin_donus_url(request, personel_id):
    """İzin ekle/düzenle/sil sonrası dönüş: personel kartından gelindiyse (sonraki=personel) ve
    kullanıcı personel ekranını görebiliyorsa karta, aksi halde izin listesine."""
    if (request.POST.get("sonraki") or request.GET.get("sonraki")) == "personel" \
            and ekran_gorebilir(request.user, "personel"):
        return _personel_sekme_url(personel_id, "izin")
    return reverse("core:izinler")


# --- Özlük Belgeleri + fotoğraf (dosyalar ÖZEL depoda; yalnız bu görünümlerle sunulur) ---
_ICERIK_TURU = {".pdf": "application/pdf", ".webp": "image/webp", ".xml": "application/xml"}
# XML tarayıcıda açılmaz (içindeki XSLT/betik riski): her zaman indirme olarak sunulur.
_INDIRME_ZORUNLU = {".xml"}


def _ozel_dosya_yanit(alan, indirme_adi):
    """Özel depodaki dosyayı yetkili görünümden akıtır: içerik türü DEPOLANAN uzantıdan
    (beyaz liste; istemci değeri değil), PDF/resim tarayıcıda açılır, önbelleğe alınmaz."""
    uz = os.path.splitext(alan.name or "")[1].lower()
    tur = _ICERIK_TURU.get(uz)
    if not tur:
        raise Http404
    try:
        dosya = alan.open("rb")
    except (OSError, SuspiciousFileOperation, ValueError):
        raise Http404
    ad = os.path.splitext(os.path.basename(indirme_adi or "dosya"))[0] or "dosya"
    yanit = FileResponse(dosya, content_type=tur, filename=ad + uz,
                         as_attachment=uz in _INDIRME_ZORUNLU)
    yanit["Cache-Control"] = "private, no-store"
    yanit["X-Content-Type-Options"] = "nosniff"
    return yanit


@ekran_gerekli("personel_belgeleri")
def belgeler(request):
    bugun = tr_bugun()
    personel_id = request.GET.get("personel") or ""
    tur = request.GET.get("tur") or ""
    if tur not in PersonelBelge.Tur.values:
        tur = ""
    kayitlar = belge_servis.belge_listele(
        personel_id=personel_id if personel_id.isdigit() else None, tur=tur)
    sayfa = Paginator(kayitlar, 50).get_page(request.GET.get("sayfa"))
    durumlar = belge_servis.durum_haritasi(list(belge_servis.aktif_belgeler()), bugun=bugun)
    satirlar = [{"b": b, "durum": durumlar.get(b.pk, ("SURESIZ", None))} for b in sayfa]
    sabit_qs = request.GET.copy()
    sabit_qs.pop("sayfa", None)
    return render(request, "core/belge_listesi.html", {
        "kayitlar": sayfa, "satirlar": satirlar, "personeller": personel_servis.aktif_personeller(),
        "turler": PersonelBelge.Tur.choices, "secili_personel": personel_id, "secili_tur": tur,
        "personel_link": ekran_gorebilir(request.user, "personel"),
        "sabit_qs": sabit_qs.urlencode()})


@ekran_gerekli("personel_belgeleri")
def belge_uyarilari(request):
    try:
        gun = int(request.GET.get("gun", 30))
    except ValueError:
        gun = 30
    if gun not in (15, 30, 60, 90):
        gun = 30
    return render(request, "core/belge_uyarilari.html", {
        "uyarilar": belge_servis.suresi_dolacaklar(gun=gun), "gun": gun,
        "gunler": (15, 30, 60, 90),
        "personel_link": ekran_gorebilir(request.user, "personel")})


def _belge_donus_url(request, personel_id):
    """Belge ekle/düzenle/sil sonrası dönüş: kartın Belgeler sekmesinden gelindiyse (sonraki=personel) oraya, İşe Giriş
    kontrol listesinden gelindiyse (sonraki=ise_giris) İşe Giriş sekmesine; yetki yoksa/başka yerden gelindiyse belge listesine."""
    sonraki = request.POST.get("sonraki") or request.GET.get("sonraki")
    if sonraki in ("personel", "ise_giris") and ekran_gorebilir(request.user, "personel"):
        return _personel_sekme_url(personel_id, "belgeler" if sonraki == "personel" else "ise_giris")
    return reverse("core:belgeler")


@ekran_gerekli("personel_belgeleri")
def belge_ekle(request):
    if request.method == "POST":
        form = PersonelBelgeForm(request.POST, request.FILES)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                belge = belge_servis.belge_ekle(
                    cd["personel"], tur=cd["tur"], dosya=cd["dosya"],
                    aciklama=cd.get("aciklama", ""), bitis_tarihi=cd.get("bitis_tarihi"),
                    kullanici=request.user)
                messages.success(
                    request, f"Belge kaydedildi: {belge.personel.ad_soyad} — {belge.get_tur_display()}")
                return redirect(_belge_donus_url(request, belge.personel_id))
            except belge_servis.PersonelBelgeHatasi as e:
                form.add_error(None, str(e))
    else:
        baslangic = {}
        pid = request.GET.get("personel")
        if pid and pid.isdigit():
            baslangic["personel"] = int(pid)
        if request.GET.get("tur") in PersonelBelge.Tur.values:                       # İşe Giriş kontrol listesinden: tür hazır gelir
            baslangic["tur"] = request.GET["tur"]
        form = PersonelBelgeForm(initial=baslangic)
    return render(request, "core/belge_form.html", {
        "form": form, "baslik": "Yeni Belge", "sonraki": request.GET.get("sonraki", "")})


@ekran_gerekli("personel_belgeleri")
def belge_duzenle(request, pk):
    belge = get_object_or_404(
        PersonelBelge.objects.select_related("personel"), pk=pk, silindi=False,
        personel__silindi=False)
    if request.method == "POST":
        form = PersonelBelgeForm(request.POST, personel_sabit=True, dosya_alani=False)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                belge_servis.belge_guncelle(
                    belge, tur=cd["tur"], aciklama=cd.get("aciklama", ""),
                    bitis_tarihi=cd.get("bitis_tarihi"), kullanici=request.user)
                messages.success(request, "Belge güncellendi.")
                return redirect(_belge_donus_url(request, belge.personel_id))
            except belge_servis.PersonelBelgeHatasi as e:
                form.add_error(None, str(e))
    else:
        form = PersonelBelgeForm(personel_sabit=True, dosya_alani=False, initial={
            "tur": belge.tur, "aciklama": belge.aciklama, "bitis_tarihi": belge.bitis_tarihi})
    return render(request, "core/belge_form.html", {
        "form": form, "baslik": "Belge Düzenle", "duzenlenen": belge,
        "sonraki": request.GET.get("sonraki", "")})


@ekran_gerekli("personel_belgeleri")
def belge_sil(request, pk):
    belge = get_object_or_404(
        PersonelBelge.objects.select_related("personel"), pk=pk, silindi=False,
        personel__silindi=False)
    if request.method == "POST":
        belge_servis.belge_sil(belge, kullanici=request.user)
        messages.success(request, "Belge silindi.")
        return redirect(_belge_donus_url(request, belge.personel_id))
    return redirect("core:belgeler")


@never_cache
@ekran_gerekli("personel_belgeleri")
def belge_indir(request, pk):
    belge = get_object_or_404(
        PersonelBelge.objects.select_related("personel"), pk=pk, silindi=False,
        personel__silindi=False)
    return _ozel_dosya_yanit(belge.dosya, belge.orijinal_ad)


@never_cache
@ekran_gerekli("personel")
def personel_foto(request, pk):
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if not p.foto:
        raise Http404
    return _ozel_dosya_yanit(p.foto, "foto")


@ekran_gerekli("personel")
def personel_foto_yukle(request, pk):
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        form = PersonelFotoForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                belge_servis.foto_ayarla(p, form.cleaned_data["dosya"], kullanici=request.user)
                messages.success(request, "Fotoğraf güncellendi.")
            except belge_servis.PersonelBelgeHatasi as e:
                messages.error(request, str(e))
        else:
            messages.error(request, "Fotoğraf seçilmedi.")
    return redirect("core:personel_detay", pk=p.pk)


@ekran_gerekli("personel")
def personel_foto_kaldir(request, pk):
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        belge_servis.foto_kaldir(p, kullanici=request.user)
        messages.success(request, "Fotoğraf kaldırıldı.")
    return redirect("core:personel_detay", pk=p.pk)


# --- Devam / Yoklama ---
def _yoklama_tarihi(veri, varsayilan):
    """`tarih=YYYY-MM-DD` (GET ya da POST); geçersiz / makul aralık dışı → varsayılan."""
    try:
        t = datetime.datetime.strptime((veri.get("tarih") or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return varsayilan
    return t if 2000 <= t.year <= 2100 else varsayilan


def _yoklama_ay(veri, varsayilan):
    """`ay=YYYY-MM` → (yıl, ay); geçersiz → varsayılan tarihin yılı/ayı."""
    try:
        d = datetime.datetime.strptime((veri.get("ay") or "").strip(), "%Y-%m").date()
    except ValueError:
        return varsayilan.year, varsayilan.month
    if not 2000 <= d.year <= 2100:
        return varsayilan.year, varsayilan.month
    return d.year, d.month


@ekran_gerekli("personel_devam")
def yoklama(request):
    bugun = tr_bugun()
    if request.method == "POST":
        tarih = _yoklama_tarihi(request.POST, bugun)
        girdi = {}
        # Yalnız formda GÖSTERİLEN (kilitsiz) satırlar işlenir; alan adları personel pk'sına bağlıdır
        # (sıra kayması yok). Gönderilmeyen personele dokunulmaz.
        for s in devam_servis.gun_satirlari(tarih):
            pid = s.personel.pk
            if not s.kilitli and f"durum_{pid}" in request.POST:
                girdi[pid] = (request.POST.get(f"durum_{pid}", ""), request.POST.get(f"not_{pid}", ""))
        try:
            kaydedilen, temizlenen, _ = devam_servis.gunluk_kaydet(
                tarih, girdi, kullanici=request.user)
        except devam_servis.PersonelDevamHatasi as e:
            messages.error(request, str(e))
        else:
            if kaydedilen or temizlenen:
                messages.success(
                    request, f"{tarih:%d.%m.%Y} yoklaması kaydedildi "
                             f"({kaydedilen} kayıt eklendi/güncellendi, {temizlenen} temizlendi).")
            else:
                messages.success(request, "Değişiklik yok; yoklama zaten güncel.")
        return redirect(f"{reverse('core:yoklama')}?tarih={tarih.isoformat()}")

    tarih = _yoklama_tarihi(request.GET, bugun)
    satirlar = devam_servis.gun_satirlari(tarih)
    mesai_bilgisi = {}
    for m in MesaiKaydi.objects.filter(
            is_tarihi=tarih, silindi=False, personel_id__in=[s.personel.pk for s in satirlar]
    ).order_by("giris_zamani"):
        mesai_bilgisi.setdefault(m.personel_id, []).append(m)
    return render(request, "core/yoklama.html", {
        "tarih": tarih, "bugun": bugun, "satirlar": satirlar,
        "ozet": devam_servis.gun_ozeti(satirlar),
        "onceki": tarih - datetime.timedelta(days=1),
        "sonraki": tarih + datetime.timedelta(days=1) if tarih < bugun else None,
        "gelecek": tarih > bugun, "pazar": tarih.weekday() == 6,
        "tatil": tatil_servis.gunun_tatili(tarih),
        "mesai_bilgisi": mesai_bilgisi,
        "durumlar": [("GELDI", "Geldi", "Geldi"), ("YARIM_GUN", "Yarım", "Yarım Gün"),
                     ("GELMEDI", "Gelmedi", "Gelmedi")],
        "personel_link": ekran_gorebilir(request.user, "personel")})


@ekran_gerekli("personel_devam")
def yoklama_aylik(request):
    bugun = tr_bugun()
    yil, ay = _yoklama_ay(request.GET, bugun)
    ilk, son = ay_araligi(yil, ay)
    satirlar = devam_servis.aylik_ozet(yil, ay, bugun=bugun)
    onceki = ilk - datetime.timedelta(days=1)
    sonraki = son + datetime.timedelta(days=1)
    return render(request, "core/yoklama_aylik.html", {
        "ay": ilk, "ay_param": f"{yil:04d}-{ay:02d}",
        "onceki_ay": f"{onceki.year:04d}-{onceki.month:02d}",
        "sonraki_ay": f"{sonraki.year:04d}-{sonraki.month:02d}" if ilk < bugun.replace(day=1) else None,
        "satirlar": satirlar, "toplam": devam_servis.aylik_toplam(satirlar), "bugun": bugun,
        "personel_link": ekran_gorebilir(request.user, "personel"),
        "dokum_gorebilir": ekran_gorebilir(request.user, "personel_ucret")})


@ekran_gerekli_hepsi("personel_devam", "personel_ucret")
def yoklama_aylik_dokum(request):
    bugun = tr_bugun()
    yil, ay = _yoklama_ay(request.GET, bugun)
    xlsx = dokum_servis.dokum_xlsx(yil, ay, bugun=bugun, kullanici=request.user)
    resp = HttpResponse(
        xlsx, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="puantaj_{yil:04d}-{ay:02d}.xlsx"'
    resp["Cache-Control"] = "private, no-store"
    return resp


# --- Resmî Tatiller ---
@ekran_gerekli("resmi_tatil")
def resmi_tatiller(request):
    bugun = tr_bugun()
    try:
        yil = int(request.GET.get("yil") or bugun.year)
    except ValueError:
        yil = bugun.year
    if not 2000 <= yil <= 2100:
        yil = bugun.year
    return render(request, "core/resmi_tatil_listesi.html", {
        "tatiller": list(tatil_servis.yil_tatilleri(yil)), "yil": yil,
        "onceki_yil": yil - 1, "sonraki_yil": yil + 1,
        "dini_bayram_eksik": not tatil_servis.dini_bayram_var_mi(yil)})


@ekran_gerekli("resmi_tatil")
def resmi_tatil_ekle(request):
    if request.method == "POST":
        form = ResmiTatilForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                t = tatil_servis.tatil_ekle(
                    tarih=cd["tarih"], ad=cd["ad"], kullanici=request.user)
                messages.success(request, f"Tatil eklendi: {t.ad} ({t.tarih:%d.%m.%Y}).")
                return redirect(f"{reverse('core:resmi_tatiller')}?yil={t.tarih.year}")
            except tatil_servis.ResmiTatilHatasi as e:
                form.add_error(None, str(e))
    else:
        form = ResmiTatilForm()
    return render(request, "core/resmi_tatil_form.html", {"form": form, "baslik": "Yeni Tatil"})


@ekran_gerekli("resmi_tatil")
def resmi_tatil_duzenle(request, pk):
    tatil = get_object_or_404(ResmiTatil, pk=pk, silindi=False)
    if request.method == "POST":
        form = ResmiTatilForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                tatil_servis.tatil_guncelle(
                    tatil, tarih=cd["tarih"], ad=cd["ad"], kullanici=request.user)
                messages.success(request, "Tatil güncellendi.")
                return redirect(f"{reverse('core:resmi_tatiller')}?yil={cd['tarih'].year}")
            except tatil_servis.ResmiTatilHatasi as e:
                form.add_error(None, str(e))
    else:
        form = ResmiTatilForm(initial={"tarih": tatil.tarih, "ad": tatil.ad})
    return render(request, "core/resmi_tatil_form.html", {
        "form": form, "baslik": "Tatil Düzenle", "duzenlenen": tatil})


@ekran_gerekli("resmi_tatil")
def resmi_tatil_sil(request, pk):
    tatil = get_object_or_404(ResmiTatil, pk=pk, silindi=False)
    if request.method == "POST":
        yil = tatil.tarih.year
        tatil_servis.tatil_sil(tatil, kullanici=request.user)
        messages.success(request, f"Tatil silindi: {tatil.ad}")
        return redirect(f"{reverse('core:resmi_tatiller')}?yil={yil}")
    return redirect("core:resmi_tatiller")


# === Mesai (personelin kendi telefonundan başlat/bitir) ====================================
_MESAI_TR = ZoneInfo("Europe/Istanbul")


# --- Mesai Hesabı (Personel kartından, yalnız yönetici) ---
@yonetici_gerekli
def mesai_hesap_olustur(request, pk):
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        form = MesaiHesapOlusturForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                mesai_hesap_servis.hesap_olustur(
                    p, kullanici_adi=cd["kullanici_adi"], sifre=cd["sifre"], yapan=request.user)
                messages.success(request, f"Mesai hesabı oluşturuldu: {cd['kullanici_adi']}")
                return redirect(_personel_sekme_url(p.pk, "mesai"))
            except mesai_hesap_servis.MesaiHesapHatasi as e:
                form.add_error(None, str(e))
    else:
        form = MesaiHesapOlusturForm()
    return render(request, "core/mesai_hesap_form.html", {
        "form": form, "baslik": "Mesai Hesabı Oluştur", "personel": p})


@yonetici_gerekli
def mesai_sifre_sifirla(request, pk):
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        form = MesaiSifreForm(request.POST)
        if form.is_valid():
            try:
                mesai_hesap_servis.sifre_sifirla(
                    p, sifre=form.cleaned_data["sifre"], yapan=request.user)
                messages.success(request, "Mesai hesabının şifresi sıfırlandı.")
                return redirect(_personel_sekme_url(p.pk, "mesai"))
            except mesai_hesap_servis.MesaiHesapHatasi as e:
                form.add_error(None, str(e))
    else:
        form = MesaiSifreForm()
    return render(request, "core/mesai_hesap_form.html", {
        "form": form, "baslik": "Mesai Hesabı Şifresini Sıfırla", "personel": p})


@yonetici_gerekli
def mesai_hesap_durum(request, pk):
    """Hesabı kapatır/açar — mevcut duruma göre toggle, POST only."""
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            if p.kullanici_id and p.kullanici.is_active:
                mesai_hesap_servis.hesap_kapat(p, yapan=request.user)
                messages.success(request, "Mesai hesabı kapatıldı.")
            else:
                mesai_hesap_servis.hesap_ac(p, yapan=request.user)
                messages.success(request, "Mesai hesabı yeniden açıldı.")
        except mesai_hesap_servis.MesaiHesapHatasi as e:
            messages.error(request, str(e))
    return redirect(_personel_sekme_url(p.pk, "mesai"))


@yonetici_gerekli
def mesai_hesap_atolye(request, pk):
    """Personel kartı: "Atölye operatörü" yetkisini verir/kaldırır (EkranYetki 'atolye'; toggle, POST only)."""
    p = get_object_or_404(Personel, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            acik = atolye_servis.operator_ayarla(p, not atolye_servis.operator_mu(p), yapan=request.user)
            messages.success(request, "Atölye operatörü yetkisi verildi." if acik else "Atölye operatörü yetkisi kaldırıldı.")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, str(e))
    return redirect(_personel_sekme_url(p.pk, "mesai"))


# --- ATÖLYE (operatör ekranı: mesai → istasyon → Üretildi; bkz. core.services.atolye) ---
def _atolye_baglam(request):
    try:
        d = atolye_servis.durum(request.user)
    except atolye_servis.AtolyeHatasi as e:
        raise PermissionDenied(str(e))
    return d


@ekran_gerekli("atolye")
@never_cache
def atolye(request):
    d = _atolye_baglam(request)
    acik_islerim = atolye_servis.acik_islerim(request.user) if not d["izleme"] else []           # mesai açık/kapalı fark etmez; emir tamamlanmış olsa da kart görünür
    return render(request, "core/atolye.html", {**d, "istasyon_kartlari": atolye_servis.istasyon_kartlari(), "acik_islerim": acik_islerim,
                                                "mesai_bitir_adet_gerekli": bool(atolye_servis.mesai_bitir_bilgisi(request.user)["tek_sorumlu"]) if d["acik_kayit"] else False})


@login_required
@require_POST
def atolye_ping(request):
    """Heartbeat (2 dk'da bir): fabrika IP'sinden gelen istek ``FabrikaKapisiMiddleware``'de açık mesainin son görülmesini günceller; fabrika dışıysa
    middleware 403 döner. Görünüm kendi başına bir şey yapmaz."""
    return HttpResponse(status=204)


@ekran_gerekli("atolye")
def atolye_mesai(request):
    if request.method == "POST":
        ip = istemci_ip(request)
        try:
            if request.POST.get("eylem") == "baslat":
                atolye_servis.mesai_baslat(request.user, ip)
                messages.success(request, "Mesai başlatıldı. İstasyonunuzu seçin.")
            elif request.POST.get("eylem") == "bitir":
                atolye_servis.mesai_bitir(request.user, ip, request.POST.get("miktar"), request.POST.get("fire"), request.POST.get("bekle"))
                messages.success(request, "Mesai bitirildi. İyi günler.")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, str(e))
            if request.POST.get("eylem") == "bitir" and atolye_servis.mesai_bitir_bilgisi(request.user)["tek_sorumlu"]:
                return redirect("core:atolye_mesai_bitir")                                  # tek başına sorumlu: adet/fire ya da "Adet bekliyor" seçimi
    return redirect(f"{reverse('core:atolye')}?sec=1")


@ekran_gerekli("atolye")
@never_cache
def atolye_mesai_bitir(request):
    """Mesai bitir ekranı: tek başına SORUMLU açık iş varsa adet/fire kutusu (doldurursa iş normal Bitir ile kapanır) ya da onay kutusuyla "Adet bekliyor"."""
    d = _atolye_baglam(request)
    if d["izleme"] or d["acik_kayit"] is None:
        return redirect("core:atolye")
    if request.method == "POST":
        try:
            atolye_servis.mesai_bitir(request.user, istemci_ip(request), request.POST.get("miktar"), request.POST.get("fire"), request.POST.get("bekle"))
            messages.success(request, "Mesai bitirildi. İyi günler.")
            return redirect(f"{reverse('core:atolye')}?sec=1")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, str(e))
    return render(request, "core/atolye_mesai_bitir.html", {**d, "bilgi": atolye_servis.mesai_bitir_bilgisi(request.user), "acik_islerim": atolye_servis.acik_islerim(request.user)})


@ekran_gerekli("atolye")
@never_cache
def atolye_istasyon(request, pk):
    d = _atolye_baglam(request)
    istasyon = get_object_or_404(IsIstasyonu, pk=pk, silindi=False, fason=False)
    if d["acik_kayit"] is None and not d["izleme"]:
        messages.error(request, "Önce mesainizi başlatın; mesai açık değilken üretim girilemez.")
        return redirect(f"{reverse('core:atolye')}?sec=1")
    acik_islerim = atolye_servis.acik_islerim(request.user) if not d["izleme"] else []
    emirler = atolye_servis.acik_emirler(istasyon, request.user)
    return render(request, "core/atolye_istasyon.html", {
        **d, "istasyon": istasyon, "emirler": emirler, "acik_islerim": acik_islerim,
        "mesai_bitir_adet_gerekli": bool(atolye_servis.mesai_bitir_bilgisi(request.user)["tek_sorumlu"]) if not d["izleme"] else False,
        "ekip_adaylari": atolye_servis.ekip_adaylari(request.user) if not d["izleme"] else [],
        "baslatabilir": not d["izleme"] and not acik_islerim, "karma": atolye_servis.karma_istasyon(istasyon, request.user),
        "fazla_yasak_not": any(s["fazla_yasak"] for s in emirler)})        # LAZER MARKALAMA / PAKETLEME: not kartta değil, başlıkta bir kez


@ekran_gerekli("atolye")
def atolye_oturum_baslat(request, pk):
    """"Başla": emirde iş oturumu açar; ``ekip`` = seçilen personel pk'ları (çoklu)."""
    ie = get_object_or_404(IstasyonEmri.objects.select_related("istasyon", "operasyon__cikti"), pk=pk, silindi=False)
    if request.method == "POST":
        try:
            o = atolye_servis.oturum_baslat(request.user, ie, request.POST.getlist("ekip"), istemci_ip(request))
            ekip = ", ".join(u.personel.ad_soyad for u in o.uyeler.filter(silindi=False).select_related("personel"))
            messages.success(request, f"▶ {ie.operasyon.cikti.kod}: iş başladı · {ekip}")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {ie.operasyon.cikti.kod}: {e}")
    return redirect(f"{reverse('core:atolye_istasyon', args=[ie.istasyon_id])}#ie-{ie.pk}")


def _oturum_yonlendir(o):
    return redirect(f"{reverse('core:atolye_istasyon', args=[o.istasyon_id])}#{'karma' if o.karma else f'ie-{o.istasyon_emri_id}'}")


@ekran_gerekli("atolye")
def atolye_karma_basla(request, pk):
    """"Karma kesim başlat": istasyonda, seçilen profil için karma kesim oturumu açar (istasyon başına tek açık oturum); ``ekip`` = seçilen personel pk'ları."""
    istasyon = get_object_or_404(IsIstasyonu, pk=pk, silindi=False, fason=False)
    if request.method == "POST":
        try:
            o = atolye_servis.oturum_baslat_karma(request.user, istasyon, request.POST.get("profil"), request.POST.getlist("ekip"), istemci_ip(request))
            ekip = ", ".join(u.personel.ad_soyad for u in o.uyeler.filter(silindi=False).select_related("personel"))
            messages.success(request, f"▶ Karma kesim ({o.karma_profil.kod}) başladı · {ekip}")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ Karma kesim: {e}")
    return redirect(f"{reverse('core:atolye_istasyon', args=[istasyon.pk])}#karma")


@ekran_gerekli("atolye")
def atolye_karma_bitir(request, pk):
    """Karma kesim "Bitir" / "Adet gir": kullanılan boy sayısı (``boy``) + parça adetleri (``a_<parça stok pk>``); hatada oturum açık kalır, form yeniden doldurulur."""
    o = get_object_or_404(IsOturumu.objects.select_related("karma_profil"), pk=pk, silindi=False, karma=True)
    if request.method == "POST":
        adetler = {k[2:]: v for k, v in request.POST.items() if k.startswith("a_")}
        try:
            karma = atolye_servis.oturum_karma_bitir(request.user, o, request.POST.get("boy"), adetler, request.POST.get("bitis"), istemci_ip(request))
            messages.success(request, f"✅ Karma kesim {karma.no}: {karma.boy_sayisi} boy, {karma.toplam_adet} parça · fire {format_tr(karma.fire_mm, 2)} mm "
                                      f"(%{format_tr(karma.fire_orani * 100, 2)})")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ Karma kesim: {e} — iş oturumu açık kaldı; düzeltip tekrar deneyin.")
    return _oturum_yonlendir(o)


@ekran_gerekli("atolye")
def atolye_karma_geri_al(request, pk):
    """Bugünkü kendi SON karma kesimini bütün olarak geri alır (fabrika ağı + mesai açık)."""
    karma = get_object_or_404(KarmaKesim.objects.select_related("istasyon"), pk=pk, silindi=False)
    if request.method == "POST":
        try:
            atolye_servis.karma_geri_al(request.user, karma, istemci_ip(request))
            messages.success(request, f"↶ Karma kesim {karma.no} geri alındı (tüm parça kayıtları).")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {e}")
    return redirect(f"{reverse('core:atolye_istasyon', args=[karma.istasyon_id])}#karma")


@ekran_gerekli("atolye")
def atolye_karma_onizleme(request, pk):
    """Karma kesim formunun canlı önizlemesi (JSON, hiçbir şey yazılmaz): ``profil``, ``boy``, ``a_<parça stok pk>`` GET parametreleri."""
    istasyon = get_object_or_404(IsIstasyonu, pk=pk, silindi=False, fason=False)
    profil = request.GET.get("profil") or ""
    adetler = {k[2:]: v for k, v in request.GET.items() if k.startswith("a_")}
    if not profil.isdigit():
        return JsonResponse({"ok": False, "hata": "Profil seçilmedi."})
    return JsonResponse(atolye_servis.karma_onizleme(istasyon.pk, int(profil), request.GET.get("boy"), adetler))


@ekran_gerekli("atolye")
def atolye_oturum_bitir(request, pk):
    """"Bitir": sağlam adet + fire adet (+ önceki günden kalan oturumda ``bitis`` datetime-local); üretim hatasında oturum açık kalır."""
    o = get_object_or_404(IsOturumu.objects.select_related("istasyon_emri__operasyon__cikti"), pk=pk, silindi=False)
    kod = o.is_kodu
    if request.method == "POST":
        try:
            kayit, uyari, miktar, fire = atolye_servis.oturum_bitir(request.user, o, request.POST.get("miktar"), request.POST.get("bitis"),
                                                                    istemci_ip(request), request.POST.get("fire"))
            if fire:
                messages.success(request, f"✅ {kod}: {miktar.normalize():f} sağlam + {fire.normalize():f} fire yazıldı · {kayit.no}")
            else:
                messages.success(request, f"✅ {kod}: {miktar.normalize():f} adet yazıldı · {kayit.no}")
            if uyari:
                messages.warning(request, uyari)
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {kod}: {e} — iş oturumu açık kaldı; adedi düzeltip tekrar deneyin.")
    return _oturum_yonlendir(o)


@ekran_gerekli("atolye")
def atolye_oturum_iptal(request, pk):
    """"İptal (iş yapılmadı)": kayıt açılmaz, süre raporda kalır."""
    o = get_object_or_404(IsOturumu.objects.select_related("istasyon_emri__operasyon__cikti"), pk=pk, silindi=False)
    kod = o.is_kodu
    if request.method == "POST":
        try:
            atolye_servis.oturum_iptal(request.user, o, request.POST.get("bitis"), istemci_ip(request))
            messages.success(request, f"✕ {kod}: iş oturumu iptal edildi (iş yapılmadı).")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {kod}: {e}")
    return _oturum_yonlendir(o)


@ekran_gerekli("atolye")
def atolye_oturum_katil(request, pk):
    """"Ekibe katıl": emirdeki açık oturuma üye olur (adet giremez; süresi işçiliğe sayılır)."""
    o = get_object_or_404(IsOturumu.objects.select_related("istasyon_emri__operasyon__cikti", "baslatan", "sorumlu"), pk=pk, silindi=False)
    kod = o.is_kodu
    if request.method == "POST":
        try:
            atolye_servis.oturum_katil(request.user, o, istemci_ip(request))
            messages.success(request, f"🤝 {kod}: ekibe katıldınız · sorumlu {o.sorumlu_kisi.ad_soyad}")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {kod}: {e}")
    return _oturum_yonlendir(o)


@ekran_gerekli("atolye")
def atolye_oturum_ayril(request, pk):
    o = get_object_or_404(IsOturumu.objects.select_related("istasyon_emri__operasyon__cikti"), pk=pk, silindi=False)
    kod = o.is_kodu
    if request.method == "POST":
        try:
            atolye_servis.oturum_ayril(request.user, o, istemci_ip(request))
            messages.success(request, f"👋 {kod}: ekipten ayrıldınız.")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {kod}: {e}")
    return _oturum_yonlendir(o)


@ekran_gerekli("atolye")
def atolye_oturum_devret(request, pk):
    """Sorumlu "Sorumluluğu devret": ekipten birini seçer (``ayril=1``: devrettikten sonra ekipten ayrıl)."""
    o = get_object_or_404(IsOturumu.objects.select_related("istasyon_emri__operasyon__cikti"), pk=pk, silindi=False)
    kod = o.is_kodu
    if request.method == "POST":
        try:
            yeni = atolye_servis.oturum_devret(request.user, o, request.POST.get("yeni"), request.POST.get("ayril"), istemci_ip(request)).sorumlu_kisi
            messages.success(request, f"🔁 {kod}: sorumluluk {yeni.ad_soyad} kişisine devredildi.")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {kod}: {e}")
    return _oturum_yonlendir(o)


@ekran_gerekli("atolye")
def atolye_oturum_adet_gir(request, pk):
    """"Adet bekliyor" oturuma sorumlunun adet/fire girişi (mesai açık + fabrika ağı); normal üretim kaydı oluşur."""
    o = get_object_or_404(IsOturumu.objects.select_related("istasyon_emri__operasyon__cikti"), pk=pk, silindi=False)
    kod = o.is_kodu
    if request.method == "POST":
        try:
            kayit, uyari, miktar, fire = atolye_servis.oturum_adet_gir(request.user, o, request.POST.get("miktar"), request.POST.get("fire"), istemci_ip(request))
            messages.success(request, f"✅ {kod}: {miktar.normalize():f} sağlam" + (f" + {fire.normalize():f} fire" if fire else "") + f" yazıldı · {kayit.no}")
            if uyari:
                messages.warning(request, uyari)
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {kod}: {e} — iş adet bekliyor durumunda kaldı; düzeltip tekrar deneyin.")
    return redirect("core:atolye") if o.istasyon_emri_id is None else _oturum_yonlendir(o)


@ekran_gerekli("atolye")
def atolye_geri_al(request, pk):
    kayit = get_object_or_404(OperasyonKaydi.objects.select_related("istasyon_emri", "uretim_emri", "operasyon__cikti"), pk=pk, silindi=False)
    ie = kayit.istasyon_emri
    if request.method == "POST":
        try:
            atolye_servis.geri_al(request.user, kayit, istemci_ip(request))
            messages.success(request, f"↶ Karma kesimin tüm kayıtları geri alındı ({kayit.karma.no})." if kayit.karma_id else f"↶ {kayit.no} geri alındı ({kayit.operasyon.cikti.kod}).")
        except atolye_servis.AtolyeHatasi as e:
            messages.error(request, f"❌ {e}")
    if ie is None:
        return redirect("core:atolye")
    return redirect(f"{reverse('core:atolye_istasyon', args=[ie.istasyon_id])}#ie-{ie.pk}")


# --- 🔑 Şifre (personel/operatör hesabı kendi şifresini değiştirir) ---
@login_required
@never_cache
def sifre_degistir(request):
    """Atölye/Mesaim › 🔑 Şifre: mevcut + yeni + tekrar; kurallar serviste (Türkçe mesaj); ilk girişte zorunluysa (middleware buraya
    yönlendirir) değişmeden başka ekrana geçilemez; değişince oturum açık kalır (``update_session_auth_hash``)."""
    from django.contrib.auth import update_session_auth_hash
    p = Personel.objects.filter(kullanici=request.user, silindi=False).first()
    if p is None:
        raise PermissionDenied("Bu hesaba bağlı bir personel kartı yok.")
    geri = reverse("core:atolye") if atolye_kullanicisi_mi(request.user) else reverse("core:mesaim")
    if request.method == "POST":
        form = SifreDegistirForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                u = mesai_hesap_servis.sifre_degistir(p, mevcut=cd["mevcut"], yeni=cd["yeni"], yeni_tekrar=cd["yeni_tekrar"], yapan=request.user)
                update_session_auth_hash(request, u)
                from core.middleware import SESSION_ANAHTARI
                request.session[SESSION_ANAHTARI] = False                                   # zorunluluk kalktı (giriş anındaki işaret)
                messages.success(request, "Şifreniz değiştirildi.")
                return redirect(geri)
            except mesai_hesap_servis.MesaiHesapHatasi as e:
                form.add_error(None, str(e))
    else:
        form = SifreDegistirForm()
    zorunlu = p.sifre_degistirilmeli or bool(request.session.get("sifre_degistirilmeli"))
    return render(request, "core/sifre_degistir.html", {"form": form, "personel": p, "zorunlu": zorunlu, "geri": geri,
                                                        "acik_kayit": mesai_servis.acik_kayit(p)})


# --- Mesaim (personelin kendisi, mobil öncelikli) ---
@login_required
@never_cache
def mesaim(request):
    p = Personel.objects.filter(kullanici=request.user, silindi=False).first()
    if p is None:
        raise PermissionDenied("Bu hesaba bağlı bir personel kartı yok.")
    calisiyor = personel_servis.aktif_mi(p)
    if request.method == "POST":
        if not calisiyor:
            messages.error(request, "Artık çalışmıyorsunuz; mesai başlatılamaz.")
        else:
            ip = istemci_ip(request)
            try:
                if request.POST.get("eylem") == "baslat":
                    mesai_servis.baslat(p, ip=ip, kullanici=request.user)
                    messages.success(request, "Mesai başlatıldı.")
                elif request.POST.get("eylem") == "bitir":
                    mesai_servis.bitir(p, ip=ip, kullanici=request.user)
                    messages.success(request, "Mesai bitirildi.")
            except mesai_servis.MesaiHatasi as e:
                messages.error(request, str(e))
        return redirect("core:mesaim")
    return render(request, "core/mesaim.html", {
        "p": p, "calisiyor": calisiyor, "acik_kayit": mesai_servis.acik_kayit(p),
        "kayitlar": list(mesai_servis.son_kayitlar(p, gun=7))})


# --- Mesai Kayıtları (yönetici ekranı) ---
def _mesai_tarih_araligi(request):
    bugun = tr_bugun()
    try:
        bas = datetime.date.fromisoformat(request.GET.get("bas") or "")
    except ValueError:
        bas = bugun - datetime.timedelta(days=30)
    try:
        bit = datetime.date.fromisoformat(request.GET.get("bit") or "")
    except ValueError:
        bit = bugun
    return bas, bit


@yonetici_gerekli
def is_oturumu_yonetici_islem(request, pk):
    """Yönetici işlemleri (İş Takibi kartları + İş Oturumları listesi, POST): ``eylem`` = sorumlu (sorumluyu değiştir) | adet_bekliyor (adet bekliyor olarak kapat) |
    iptal (iş yapılmadı; not ZORUNLU) | adet_gir ("Adet bekliyor" oturuma adet/fire). Hepsi ``IsOturumuOlay`` denetim kaydı yazar."""
    o = get_object_or_404(IsOturumu.objects.select_related("istasyon_emri__operasyon__cikti"), pk=pk, silindi=False)
    geri = _guvenli_geri(request, reverse("core:is_oturumlari"))
    ip = istemci_ip(request)
    g = request.POST
    kod = o.is_kodu
    try:
        eylem = g.get("eylem")
        if request.method != "POST":
            return redirect(geri)
        if eylem == "sorumlu":
            yeni = Personel.objects.filter(pk=g.get("yeni"), silindi=False).first() if (g.get("yeni") or "").isdigit() else None
            is_oturumu_servis.yonetici_sorumlu_degistir(o, yeni, kullanici=request.user, ip=ip, aciklama=g.get("aciklama", ""))
            messages.success(request, f"🔁 {kod}: sorumlu {yeni.ad_soyad} olarak değiştirildi.")
        elif eylem in ("adet_bekliyor", "iptal") and o.durum == IsOturumu.Durum.ACIK:
            bitis = atolye_servis._bitis_coz(g.get("bitis"))
            is_oturumu_servis.yonetici_kapat(o, adet_bekliyor=(eylem == "adet_bekliyor"), aciklama=g.get("aciklama", ""), kullanici=request.user, ip=ip, bitis=bitis)
            messages.success(request, f"{kod}: iş " + ("adet bekliyor olarak kapatıldı (süre işçiliğe sayılır)." if eylem == "adet_bekliyor" else "iptal edildi (iş yapılmadı)."))
        elif eylem == "iptal" and o.durum == IsOturumu.Durum.ADET:
            is_oturumu_servis.yonetici_adet_bekleyen_iptal(o, aciklama=g.get("aciklama", ""), kullanici=request.user, ip=ip)
            messages.success(request, f"{kod}: adet bekleyen iş iptal edildi.")
        elif eylem == "adet_gir":
            miktar = atolye_servis._miktar_coz(g.get("miktar"), ad="Sağlam adet")
            fire = atolye_servis._miktar_coz(g.get("fire"), ad="Fire", zorunlu=False)
            kayit, uyari = is_oturumu_servis.adet_gir(o, miktar, fire=fire, personel=None, kullanici=request.user, ip=ip)
            messages.success(request, f"✅ {kod}: {miktar.normalize():f} sağlam" + (f" + {fire.normalize():f} fire" if fire else "") + f" yazıldı · {kayit.no}")
            if uyari:
                messages.warning(request, uyari)
        else:
            messages.error(request, "İşlem anlaşılamadı ya da bu durumda yapılamaz.")
    except (is_oturumu_servis.OturumHatasi, atolye_servis.AtolyeHatasi) as e:
        messages.error(request, f"❌ {kod}: {e}")
    return redirect(geri)


@ekran_gerekli("is_oturumlari")
def is_oturumlari(request):
    """ÜRETİM › İş Oturumları: atölye Başla/Bitir oturumları (tarih, istasyon, ürün, ekip, süre, adet, adet/saat, adam-saat); ``?xlsx=1`` Excel."""
    g = request.GET
    bugun = tr_bugun()
    bas = _iso_tarih(g.get("bas")) or (bugun - datetime.timedelta(days=30))
    bit = _iso_tarih(g.get("bit")) or bugun
    istasyon = (g.get("istasyon") or "").strip()
    personel = (g.get("personel") or "").strip()
    durum = (g.get("durum") or "").strip()
    ara = (g.get("ara") or "").strip()
    qs = is_oturumu_servis.listele(baslangic=bas, bitis=bit, istasyon_id=int(istasyon) if istasyon.isdigit() else None,
                                   personel_id=int(personel) if personel.isdigit() else None, durum=durum or None, ara=ara)
    if g.get("xlsx") == "1":
        satirlar = [is_oturumu_servis.ozet(o) for o in qs]
        return _xlsx_yanit(is_oturumu_xlsx.oturumlar_xlsx(satirlar, bas, bit), f"is_oturumlari_{bas:%Y%m%d}_{bit:%Y%m%d}")
    sayfa = Paginator(qs, 50).get_page(g.get("sayfa"))
    satirlar = [is_oturumu_servis.ozet(o) for o in sayfa]
    for r in satirlar:                                           # yönetici "sorumluyu değiştir" adayları: açık oturumda açık üyeler, adet bekleyende oturumun üyeleri
        r["yonetici_adaylari"] = list({u.personel_id: u.personel for u in (r["acik_uyeler"] if r["oturum"].durum == IsOturumu.Durum.ACIK else r["uyeler"])
                                       if u.personel_id != r["sorumlu"].pk}.values())          # ayrılıp tekrar katılan kişi listede bir kez
    sabit_qs = g.copy()
    sabit_qs.pop("sayfa", None)
    sabit_qs.pop("xlsx", None)
    toplam = {"adet": sum((r["adet"] or 0) for r in satirlar), "fire": sum((r["fire"] or 0) for r in satirlar),
              "adam_saat": sum(r["adam_saat"] for r in satirlar)}
    return render(request, "core/is_oturumlari.html", {
        "sayfa": sayfa, "satirlar": satirlar, "bas": bas, "bit": bit, "istasyon": istasyon, "personel": personel, "durum": durum, "ara": ara,
        "istasyonlar": IsIstasyonu.objects.filter(silindi=False, fason=False).order_by("sira", "kod"),
        "personeller": personel_servis.aktif_personeller(), "durumlar": IsOturumu.Durum.choices, "toplam": toplam, "yonetici": yonetici_mi(request.user),
        "sabit_qs": sabit_qs.urlencode(), "xlsx_url": f"?{sabit_qs.urlencode()}&xlsx=1" if sabit_qs else "?xlsx=1"})


@yonetici_gerekli
def atolye_takip(request):
    """ATÖLYE › Personel İş Takibi (yalnız yönetici): Şu an (personel kartları: çalışıyor / boşta / mesaide değil, canlı sayaç) / Geçmiş (hızlı tarih düğmeleri,
    kişi kartları + verimlilik çubuğu + zaman çizelgesi, istasyon özeti, ayrıntılı tablo; ``?xlsx=1`` üç sayfalı Excel). Operatör ekranına dokunmaz."""
    g = request.GET
    sekme = "gecmis" if g.get("sekme") == "gecmis" else "simdi"
    an = timezone.now()
    if sekme == "simdi":
        return render(request, "core/atolye_takip.html", {"sekme": sekme, "simdi": is_takibi_servis.su_an_kartlar(an), "an": an})
    bugun = tr_bugun()
    aralik = g.get("aralik") if g.get("aralik") in ("bugun", "dun", "hafta", "ay", "ozel") else ("ozel" if (g.get("bas") or g.get("bit")) else "hafta")
    if aralik == "bugun":
        bas, bit = bugun, bugun
    elif aralik == "dun":
        bas = bit = bugun - datetime.timedelta(days=1)
    elif aralik == "ay":
        bas, bit = bugun.replace(day=1), bugun
    elif aralik == "hafta":
        bas, bit = bugun - datetime.timedelta(days=bugun.weekday()), bugun
    else:
        bas = _iso_tarih(g.get("bas")) or (bugun - datetime.timedelta(days=6))
        bit = _iso_tarih(g.get("bit")) or bugun
    if bit < bas:
        bas, bit = bit, bas
    if (bit - bas).days > 366:
        bas = bit - datetime.timedelta(days=366)
    personel = (g.get("personel") or "").strip()
    istasyon = (g.get("istasyon") or "").strip()
    kaynak = g.get("kaynak") if g.get("kaynak") in dict(is_takibi_servis.KAYNAKLAR) else ""
    satirlar = is_takibi_servis.gecmis(baslangic=bas, bitis=bit, personel_id=int(personel) if personel.isdigit() else None,
                                       istasyon_id=int(istasyon) if istasyon.isdigit() else None, kaynak=kaynak, simdi=an)
    mesai = is_takibi_servis.mesai_araliklari(bas, bit, an)
    kisiler = is_takibi_servis.kisi_ozeti(satirlar, baslangic=bas, bitis=bit, simdi=an, mesai=mesai)
    if personel.isdigit():
        kisiler = [k for k in kisiler if k["personel"].pk == int(personel)]
    istasyon_ozetleri = is_takibi_servis.istasyon_ozeti(satirlar)
    if g.get("xlsx") == "1":
        return _xlsx_yanit(is_takibi_xlsx.takip_xlsx(satirlar, kisiler, istasyon_ozetleri, bas, bit), f"personel_is_takibi_{bas:%Y%m%d}_{bit:%Y%m%d}")
    cizelge = is_takibi_servis.zaman_cizelgesi(satirlar, mesai, baslangic=bas, bitis=bit, simdi=an)
    for k in kisiler:
        k["cizelge"] = cizelge.get(k["personel"].pk) or {"personel": k["personel"], "gunler": [], "suresiz": [], "cok_uzun": False}
        v = k["verimlilik"]
        k["verim_sinif"] = "" if v is None else ("iyi" if v > 60 else ("orta" if v >= 30 else "dusuk"))
    renk = is_takibi_servis.istasyon_renkleri(satirlar)
    lejant = sorted(({"istasyon": s["istasyon"], "renk": renk[s["istasyon"].pk]} for s in satirlar if s["tur"] == "oturum"), key=lambda x: (x["istasyon"].sira, x["istasyon"].kod))
    lejant = [x for n, x in enumerate(lejant) if x["istasyon"].pk not in {y["istasyon"].pk for y in lejant[:n]}]
    sayfa = Paginator(satirlar, 50).get_page(g.get("sayfa"))
    sabit_qs = g.copy()
    for k in ("sayfa", "xlsx"):
        sabit_qs.pop(k, None)
    sabit_qs["sekme"] = "gecmis"
    sabit_qs["aralik"] = aralik
    ortak = {k: v for k, v in sabit_qs.items() if k not in ("aralik", "bas", "bit")}
    hizli_url = {a: urlencode({**ortak, "aralik": a}) for a in ("bugun", "dun", "hafta", "ay", "ozel")}
    return render(request, "core/atolye_takip.html", {
        "sekme": sekme, "an": an, "bas": bas, "bit": bit, "aralik": aralik, "hizli_url": hizli_url, "personel": personel, "istasyon": istasyon, "kaynak": kaynak,
        "kaynaklar": is_takibi_servis.KAYNAKLAR, "daha_fazla_acik": bool(istasyon or kaynak),
        "sayfa": sayfa, "kisiler": kisiler, "istasyon_ozetleri": istasyon_ozetleri, "toplam": is_takibi_servis.toplamlar(satirlar), "lejant": lejant,
        "cizelge_azami": is_takibi_servis.CIZELGE_AZAMI_GUN,
        "istasyonlar": IsIstasyonu.objects.filter(silindi=False, fason=False).order_by("sira", "kod"), "personeller": personel_servis.aktif_personeller(),
        "sabit_qs": sabit_qs.urlencode(), "xlsx_url": f"?{sabit_qs.urlencode()}&xlsx=1"})


@ekran_gerekli("mesai_kayitlari")
def mesai_kayitlari(request):
    bas, bit = _mesai_tarih_araligi(request)
    personel_id = (request.GET.get("personel") or "").strip()
    kayitlar = mesai_servis.kayitlari_listele(
        baslangic=bas, bitis=bit, personel_id=personel_id if personel_id.isdigit() else None)
    sayfa = Paginator(kayitlar, 50).get_page(request.GET.get("sayfa"))
    sabit_qs = request.GET.copy()
    sabit_qs.pop("sayfa", None)
    return render(request, "core/mesai_kayitlari.html", {
        "sayfa": sayfa, "bas": bas, "bit": bit, "secili_personel": personel_id,
        "personeller": personel_servis.aktif_personeller(),
        "cikisi_eksik": list(mesai_servis.cikisi_eksik_kayitlar()),
        "yoklama_uyusmazlik": list(
            mesai_servis.yoklama_uyusmazliklari(baslangic=bas, bitis=bit)),
        "izinli_giris": list(
            mesai_servis.izinli_gunde_giris_uyarilari(baslangic=bas, bitis=bit)),
        "sabit_qs": sabit_qs.urlencode()})


@ekran_gerekli("mesai_kayitlari")
def mesai_kaydi_ekle(request):
    if request.method == "POST":
        form = MesaiDuzeltForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                mesai_servis.manuel_ekle(
                    cd["personel"], giris_zamani=cd["giris_zamani"],
                    cikis_zamani=cd.get("cikis_zamani"), duzeltme_notu=cd["duzeltme_notu"],
                    kullanici=request.user)
                messages.success(request, "Mesai kaydı eklendi.")
                return redirect("core:mesai_kayitlari")
            except mesai_servis.MesaiHatasi as e:
                form.add_error(None, str(e))
    else:
        form = MesaiDuzeltForm()
    return render(request, "core/mesai_kaydi_form.html", {
        "form": form, "baslik": "Mesai Kaydı Ekle"})


@ekran_gerekli("mesai_kayitlari")
def mesai_kaydi_duzenle(request, pk):
    kayit = get_object_or_404(
        MesaiKaydi.objects.select_related("personel"), pk=pk, silindi=False)
    if request.method == "POST":
        form = MesaiDuzeltForm(request.POST, personel_sabit=True)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                mesai_servis.duzelt(
                    kayit, giris_zamani=cd["giris_zamani"], cikis_zamani=cd.get("cikis_zamani"),
                    duzeltme_notu=cd["duzeltme_notu"], kullanici=request.user)
                messages.success(request, "Mesai kaydı güncellendi.")
                return redirect("core:mesai_kayitlari")
            except mesai_servis.MesaiHatasi as e:
                form.add_error(None, str(e))
    else:
        form = MesaiDuzeltForm(personel_sabit=True, initial={
            "giris_zamani": kayit.giris_zamani.astimezone(_MESAI_TR),
            "cikis_zamani": kayit.cikis_zamani.astimezone(_MESAI_TR) if kayit.cikis_zamani else None,
            "duzeltme_notu": kayit.duzeltme_notu})
    return render(request, "core/mesai_kaydi_form.html", {
        "form": form, "baslik": "Mesai Kaydı Düzenle", "duzenlenen": kayit})


@ekran_gerekli("mesai_kayitlari")
def mesai_kaydi_sil(request, pk):
    kayit = get_object_or_404(MesaiKaydi, pk=pk, silindi=False)
    if request.method == "POST":
        mesai_servis.sil(kayit, kullanici=request.user)
        messages.success(request, "Mesai kaydı silindi.")
    return redirect("core:mesai_kayitlari")


# --- Mesai Ayarları (Ayarlar > yalnız yönetici) ---
@yonetici_gerekli
def mesai_ayarlari(request):
    from core.forms import IkAyariForm
    return render(request, "core/mesai_ayarlari.html", {
        "aglar": list(mesai_ag_servis.aktif_aglar()),
        "ik_form": IkAyariForm(initial={"gunluk_calisma_saati": izin_servis.gunluk_saat()}), "gunluk_saat": izin_servis.gunluk_saat(),
        "otomatik_ayar": _mesai_otomatik_ayar_baglami()})


@yonetici_gerekli
def ik_ayari_kaydet(request):
    """Günlük çalışma süresi (saatlik izin → gün çevrimi); Mesai Ayarları ekranından."""
    from core.forms import IkAyariForm
    if request.method == "POST":
        form = IkAyariForm(request.POST)
        if form.is_valid():
            try:
                izin_servis.gunluk_saat_ayarla(form.cleaned_data["gunluk_calisma_saati"], kullanici=request.user)
                messages.success(request, f"Günlük çalışma süresi kaydedildi: {form.cleaned_data['gunluk_calisma_saati']} saat.")
            except izin_servis.PersonelIzinHatasi as e:
                messages.error(request, str(e))
        else:
            messages.error(request, "Günlük çalışma süresi geçerli bir sayı olmalı (örn. 7,5).")
    return redirect("core:mesai_ayarlari")


def _mesai_otomatik_ayar_baglami():
    from core.forms import MesaiOtomatikAyarForm
    from core.services import mesai_otomatik as otomatik_servis
    a = otomatik_servis.ayar()
    return {"form": MesaiOtomatikAyarForm(initial={"acik": a.fabrika_kisiti_acik, "tolerans_dk": a.dis_ip_tolerans_dk,
                                                   "heartbeat_sn": a.heartbeat_sn, "gece_saati": a.gece_kapanis_saati.strftime("%H:%M")}),
            "devrede": otomatik_servis.devrede_mi()}


@yonetici_gerekli
def mesai_otomatik_ayari_kaydet(request):
    """Fabrika kısıtı + otomatik mesai kapatma ayarları (tolerans, heartbeat, gece saati, açık/kapalı)."""
    from core.forms import MesaiOtomatikAyarForm
    from core.services import mesai_otomatik as otomatik_servis
    if request.method == "POST":
        form = MesaiOtomatikAyarForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                otomatik_servis.ayar_kaydet(acik=cd["acik"], tolerans_dk=cd["tolerans_dk"], heartbeat_sn=cd["heartbeat_sn"],
                                            gece_saati=cd["gece_saati"], kullanici=request.user)
                messages.success(request, "Fabrika kısıtı / otomatik mesai kapatma ayarları kaydedildi.")
            except otomatik_servis.MesaiOtomatikHatasi as e:
                messages.error(request, str(e))
        else:
            messages.error(request, "Ayarlar geçersiz: tolerans (dk), heartbeat (sn) ve gece saati (SS:DD) girin.")
    return redirect("core:mesai_ayarlari")


@yonetici_gerekli
def mesai_ag_ekle(request):
    if request.method == "POST":
        form = MesaiIzinliAgForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                mesai_ag_servis.ag_ekle(
                    cidr=cd["cidr"], aciklama=cd.get("aciklama", ""), kullanici=request.user)
                messages.success(request, f"İzinli ağ eklendi: {cd['cidr']}")
            except mesai_ag_servis.MesaiAgHatasi as e:
                messages.error(request, str(e))
    return redirect("core:mesai_ayarlari")


@yonetici_gerekli
def mesai_ag_sil(request, pk):
    ag = get_object_or_404(MesaiIzinliAg, pk=pk, silindi=False)
    if request.method == "POST":
        mesai_ag_servis.ag_sil(ag, kullanici=request.user)
        messages.success(request, f"İzinli ağ silindi: {ag.cidr}")
    return redirect("core:mesai_ayarlari")



# === İNSAN KAYNAKLARI — Aylık Bordro Tahakkuku ===
def _bordro_form_baglam(request, bordro=None):
    """Bordro ekle/düzenle: başlık formu + satır formset'i (POST ya da düzenlemede mevcut kayıttan)."""
    if request.method == "POST":
        return PersonelBordroForm(request.POST, request.FILES), PersonelBordroSatirFormSet(request.POST)
    if bordro is None:
        bugun = tr_bugun()
        ay_sonu = (bugun.replace(day=1) - datetime.timedelta(days=1))          # varsayılan: geçen ay sonu
        return (PersonelBordroForm(initial={"yil": ay_sonu.year, "ay": ay_sonu.month, "tahakkuk_tarihi": ay_sonu}),
                PersonelBordroSatirFormSet())
    fis = bordro_servis.bordro_fisi(bordro)
    baslik = PersonelBordroForm(initial={"yil": bordro.yil, "ay": bordro.ay, "tahakkuk_tarihi": bordro.tahakkuk_tarihi,
                                         "aciklama": bordro.aciklama})
    ilk = [{"cari": s.cari_id, "ad_soyad": s.ad_soyad, "gider_hesap": s.gider_hesap_id,
            **{a: getattr(s, a) for a in bordro_servis.TUTAR_ALANLARI}}
           for s in bordro_servis.satirlar(bordro)]
    return baslik, PersonelBordroSatirFormSet(initial=ilk)


def _bordro_kaydet(request, bordro=None):
    form, formset = _bordro_form_baglam(request, bordro)
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        satirlar = [f.girdi() for f in formset if f.dolu_mu()]
        cd = form.cleaned_data
        try:
            kw = dict(yil=cd["yil"], ay=cd["ay"], tahakkuk_tarihi=cd["tahakkuk_tarihi"], satirlar=satirlar,
                      aciklama=cd["aciklama"], dosya=cd.get("dosya") or None, kullanici=request.user)
            if bordro is None:
                bordro = bordro_servis.bordro_olustur(**kw)
                messages.success(request, f"Bordro kaydedildi: {AYLAR_TR[bordro.ay]} {bordro.yil}.")
            else:
                bordro_servis.bordro_guncelle(bordro, dosyayi_kaldir=cd.get("dosyayi_kaldir"), **kw)
                messages.success(request, "Bordro güncellendi; fiş yeniden yazıldı.")
            return None, None, redirect("core:bordro_detay", pk=bordro.pk)
        except bordro_servis.BordroHatasi as e:
            form.add_error(None, str(e))
    return form, formset, None


PersonelBordroSatirFormSet = formset_factory(PersonelBordroSatirForm, extra=0, min_num=1, validate_min=True)
AYLAR_TR = ["", "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


@ekran_gerekli("bordro")
def bordro_listesi(request):
    liste = []
    for b in PersonelBordro.objects.filter(silindi=False):
        liste.append({"bordro": b, "t": bordro_servis.ozet(b), "fis": bordro_servis.bordro_fisi(b), "ay_adi": AYLAR_TR[b.ay]})
    return render(request, "core/bordro_listesi.html", {"liste": liste})


@ekran_gerekli("bordro")
def bordro_ekle(request):
    form, formset, yanit = _bordro_kaydet(request)
    if yanit:
        return yanit
    return render(request, "core/bordro_form.html", {"form": form, "formset": formset, "duzenle": False,
                                                     "ucretsiz_saatlik": _bordro_ucretsiz_saatlik(form)})


@ekran_gerekli("bordro")
def bordro_duzenle(request, pk):
    bordro = get_object_or_404(PersonelBordro, pk=pk, silindi=False)
    form, formset, yanit = _bordro_kaydet(request, bordro)
    if yanit:
        return yanit
    return render(request, "core/bordro_form.html", {"form": form, "formset": formset, "duzenle": True, "bordro": bordro,
                                                     "ucretsiz_saatlik": _bordro_ucretsiz_saatlik(form, bordro)})


def _bordro_ucretsiz_saatlik(form, bordro=None):
    """Bordro ekranı bilgi paneli: dönemin ÜCRETSİZ saatlik izinleri + önerilen kesinti (net ücret / 30 / günlük saat × saat). Bordro satırları elle
    girildiğinden hesap öneri olarak gösterilir, satıra otomatik işlenmez."""
    try:
        yil = int(form["yil"].value() or (bordro.yil if bordro else 0))
        ay = int(form["ay"].value() or (bordro.ay if bordro else 0))
    except (TypeError, ValueError):
        return None
    if not (yil and 1 <= ay <= 12):
        return None
    gunluk = izin_servis.gunluk_saat()
    satirlar = izin_servis.ucretsiz_saatlik_ozet(yil, ay)
    ilk, son = ay_araligi(yil, ay)
    for r in satirlar:
        ucret = ucret_servis.gecerli_ucret(r["personel"], son)
        r["net_ucret"] = ucret.net_tutar if (ucret is not None and ucret.tip != ucret.Tip.ASGARI and ucret.net_tutar) else None
        r["kesinti"] = ((r["net_ucret"] / 30 / gunluk) * r["saat"]).quantize(Decimal("0.01")) if r["net_ucret"] else None
    return {"yil": yil, "ay": ay, "satirlar": satirlar, "gunluk": gunluk}


@ekran_gerekli("bordro")
def bordro_detay(request, pk):
    bordro = get_object_or_404(PersonelBordro, pk=pk, silindi=False)
    return render(request, "core/bordro_detay.html", {
        "bordro": bordro, "satirlar": bordro_servis.satirlar(bordro), "t": bordro_servis.ozet(bordro),
        "fis": bordro_servis.bordro_fisi(bordro), "ay_adi": AYLAR_TR[bordro.ay]})


@ekran_gerekli("bordro")
def bordro_sil(request, pk):
    bordro = get_object_or_404(PersonelBordro, pk=pk, silindi=False)
    fis = bordro_servis.bordro_fisi(bordro)
    if fis is None:
        messages.error(request, "Bordronun fişi bulunamadı.")
        return redirect("core:bordro_detay", pk=bordro.pk)
    return _fis_sil_akisi(
        request, fis, baslik=f"Bordro · {AYLAR_TR[bordro.ay]} {bordro.yil}", geri=reverse("core:bordro_listesi"),
        sil=lambda: bordro_servis.bordro_sil(bordro, kullanici=request.user))


@never_cache
@ekran_gerekli("bordro")
def bordro_dosya(request, pk):
    """Bordro PDF'ini (özel depoda) yetkili görünümden sunar — /media/ üzerinden DEĞİL."""
    bordro = get_object_or_404(PersonelBordro, pk=pk, silindi=False)
    if not bordro.dosya:
        raise Http404
    return _ozel_dosya_yanit(bordro.dosya, bordro.orijinal_ad)



@ekran_gerekli_herhangi("kasa", "banka", "kredi_karti", "kredi", "cek_senet")
def finans_ozeti(request):
    """FİNANS özeti (dashboard): kasa/banka bakiyeleri, kredi kartı + kredi borcu, çek/senet durumu ve yaklaşan vadeler (yalnız okur)."""
    o = finans_ozet_servis.ozet(tr_bugun())
    return render(request, "core/finans_ozet.html", {"o": o})



# === KREDİ KARTI — Dönem Ekstresi / Nakit Akışı / Taksit Önerileri ===
@ekran_gerekli("kredi_karti")
def kredi_karti_donem_ekstresi(request, pk):
    """Kart başına dönem ekstresi: kesim tarihi seç → devir + taksitler + tek çekimler − ödemeler = dönem borcu, son ödeme tarihi; banka ekstresiyle
    karşılaştırma (yalnız görüntü — kayıt yazmaz)."""
    kart = get_object_or_404(KrediKarti, pk=pk, silindi=False)
    bugun = tr_bugun()
    ctx = {"kart": kart, "bugun": bugun, "hata": ""}
    if kart.para_birimi != "TRY" or not kk_donem_servis.gunler_tanimli(kart):
        ctx["hata"] = ("Dönem ekstresi yalnız TL kartlar için hesaplanır." if kart.para_birimi != "TRY"
                       else "Kartta hesap kesim günü ve son ödeme günü tanımlı olmalı — Kart Düzenle'den girin.")
        return render(request, "core/kredi_karti_donem_ekstresi.html", ctx)
    secenekler = kk_donem_servis.kesim_secenekleri(kart, bugun)
    ham = request.GET.get("kesim")
    try:
        kesim = datetime.date.fromisoformat(ham) if ham else kk_donem_servis.son_kesilmis_kesim(kart, bugun)
    except ValueError:
        kesim = kk_donem_servis.son_kesilmis_kesim(kart, bugun)
    kesim = kk_donem_servis.donem_kesimi(kart, kesim)
    ekstre = kk_donem_servis.donem_ekstresi(kart, kesim, bugun)
    banka_tutar, fark = None, None
    ham_banka = (request.GET.get("banka_tutar") or "").strip()
    if ham_banka:
        try:
            banka_tutar = parse_tr(ham_banka)
            fark = banka_tutar - ekstre["donem_borcu"]
        except SayiHatasi:
            ctx["hata"] = "Banka ekstresi tutarı geçerli bir sayı değil (örn. 12.345,67)."
    from core.services.hesap_plani import yaprak_hesaplar
    kodlar = {h.hesap_kodu for h in yaprak_hesaplar().filter(hesap_kodu__in=["770.03"]) | yaprak_hesaplar().filter(hesap_kodu__startswith="780")}
    faiz = sorted(k for k in kodlar if k.startswith("780"))
    ctx.update({"ekstre": ekstre, "secenekler": secenekler, "kesim": kesim, "banka_tutar": banka_tutar, "fark": fark, "ham_banka": ham_banka,
                "faiz_kodu": faiz[0] if faiz else "", "masraf_kodu": "770.03" if "770.03" in kodlar else ""})
    return render(request, "core/kredi_karti_donem_ekstresi.html", ctx)


@ekran_gerekli_herhangi("kk_nakit_akisi", "kredi_karti")
def kredi_karti_nakit_akisi(request):
    """Tüm TL kartların gelecek son ödeme tarihleri ve tutarları (ay bazında özet + ayrıntı)."""
    return render(request, "core/kredi_karti_nakit_akisi.html", {"o": kk_donem_servis.nakit_akisi(tr_bugun())})


@ekran_gerekli("kdv_listeleri")
def kdv_listeleri(request):
    """MUHASEBE › Raporlar › KDV Listeleri (SALT-OKUNUR; bkz. core.services.kdv_listeleri). GET: yil, ay, sekme (indirilecek / satis), excel=1."""
    bugun = tr_bugun()
    try:
        yil, ay = int(request.GET.get("yil") or bugun.year), int(request.GET.get("ay") or bugun.month)
        if not (2000 <= yil <= 2100 and 1 <= ay <= 12):
            raise ValueError
    except ValueError:
        yil, ay = bugun.year, bugun.month
    sekme = "satis" if request.GET.get("sekme") == "satis" else "indirilecek"
    veri = kdv_listeleri_servis.satislar(yil, ay) if sekme == "satis" else kdv_listeleri_servis.indirilecek(yil, ay)
    if request.GET.get("excel"):
        govde = kdv_listeleri_cikti.satis_xlsx(veri) if sekme == "satis" else kdv_listeleri_cikti.indirilecek_xlsx(veri)
        ad = "satislara_ait_fatura_listesi" if sekme == "satis" else "indirilecek_kdv_listesi"
        r = HttpResponse(govde, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = f'attachment; filename="{ad}_{yil}_{ay:02d}.xlsx"'
        return r
    yillar = list(range(min(2025, bugun.year), bugun.year + 1))
    return render(request, "core/kdv_listeleri.html", {"veri": veri, "sekme": sekme, "yil": yil, "ay": ay, "yillar": yillar, "aylar": list(enumerate(kdv_listeleri_servis.AYLAR, start=1)),
                                                      "excel_sorgu": f"yil={yil}&ay={ay}&sekme={sekme}"})


def _odeme_takvimi_tarih(ham, varsayilan):
    try:
        return datetime.date.fromisoformat((ham or "").strip())
    except ValueError:
        return varsayilan


@ekran_gerekli("odeme_takvimi")
def odeme_takvimi(request):
    """FİNANS › Raporlar › Ödeme Takvimi (SALT-OKUNUR; bkz. core.services.odeme_takvimi). GET süzgeçleri: bas, bit, grup (gun/hafta/ay), yon, kaynak (çoklu), cari; ?excel=1 Excel."""
    ot = odeme_takvimi_servis
    bugun = tr_bugun()
    bas = _odeme_takvimi_tarih(request.GET.get("bas"), bugun)
    bit = _odeme_takvimi_tarih(request.GET.get("bit"), ot.ay_ekle(bugun, 6))
    if bit < bas:
        bas, bit = bit, bas
    grup = request.GET.get("grup") if request.GET.get("grup") in dict(ot.GRUPLAMALAR) else "gun"
    yon = request.GET.get("yon") if request.GET.get("yon") in (ot.CIKIS, ot.GIRIS) else ""
    kaynaklar = [k for k in request.GET.getlist("kaynak") if k in ot.KAYNAKLAR]
    try:
        cari_id = int(request.GET.get("cari") or 0) or None
    except ValueError:
        cari_id = None
    veri = ot.tum_satirlar(bugun)
    satirlar = ot.filtrele(veri["satirlar"], yon=yon, kaynaklar=kaynaklar, cari_id=cari_id)
    sonuc = ot.grupla(satirlar, bugun=bugun, bas=bas, bit=bit, grup=grup, acilis=veri["nakit_tl"])
    mutabakat = ot.mutabakat(veri, veri["atlanan_kartlar"])
    if request.GET.get("excel"):
        govde = odeme_takvimi_cikti.takvim_xlsx(veri, sonuc, mutabakat, bas=bas, bit=bit)
        r = HttpResponse(govde, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = f'attachment; filename="odeme_takvimi_{bugun:%Y%m%d}.xlsx"'
        return r
    cariler = sorted({(x["cari_id"], x["cari_ad"]) for x in veri["satirlar"] if x["cari_id"]}, key=lambda c: c[1])
    return render(request, "core/odeme_takvimi.html", {
        "veri": veri, "sonuc": sonuc, "mutabakat": mutabakat, "bas": bas, "bit": bit, "grup": grup, "yon": yon, "cari_id": cari_id, "cariler": cariler,
        "gruplamalar": ot.GRUPLAMALAR, "kaynak_secenekleri": [(k, v[0], v[1], (k in kaynaklar)) for k, v in ot.KAYNAKLAR.items()], "secili_kaynaklar": kaynaklar,
        "excel_sorgu": request.GET.urlencode(), "bugun": bugun, "toplam_satir": len(satirlar)})



@ekran_gerekli("kredi_karti")
def kredi_karti_taksit_onerileri(request):
    """Mevcut harcamalardan açıklamasında 'N TAKSİT' geçen ve planı olmayanlar için taksit planı önerisi; seçilenler onayla uygulanır
    (yalnız plan kaydeder; fiş/muhasebe değişmez)."""
    if request.method == "POST":
        secilen = request.POST.getlist("fis")
        try:
            n = kk_donem_servis.oneri_uygula(secilen, kullanici=request.user) if secilen else 0
            messages.success(request, f"{n} harcama için taksit planı oluşturuldu." if n else "Seçim yapılmadı.")
        except kk_donem_servis.KkDonemHatasi as e:
            messages.error(request, str(e))
        return redirect("core:kredi_karti_taksit_onerileri")
    return render(request, "core/kredi_karti_taksit_onerileri.html", {"oneriler": kk_donem_servis.oneriler()})



# === MUHASEBE — KDV Dönem Mahsubu (191 / 391 / 190 / 360.30) ===
def _kdv_baglam(request, m=None):
    """Mahsup formu: (form, önizleme). POST ``islem=onizle`` → hesapla ve göster; ``islem=kaydet`` → yaz."""
    if request.method == "POST":
        return KdvMahsupForm(request.POST, request.FILES, donem_sabit=m is not None, initial=({"yil": m.yil, "ay": m.ay} if m is not None else None))
    if m is None:
        bugun = tr_bugun()
        onceki = bugun.replace(day=1) - datetime.timedelta(days=1)
        return KdvMahsupForm(initial={"yil": onceki.year, "ay": onceki.month, "fark_hesap": "659"})
    return KdvMahsupForm(donem_sabit=True, initial={
        "yil": m.yil, "ay": m.ay, "beyan_devreden": m.beyan_devreden, "beyan_odenecek": m.beyan_odenecek, "fark_hesap": m.fark_hesap_id, "aciklama": m.aciklama})


def _kdv_kaydet_ekran(request, m=None):
    form = _kdv_baglam(request, m)
    onizleme, yanit = None, None
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        yil, ay = (m.yil, m.ay) if m is not None else (cd["yil"], cd["ay"])
        fis = kdv_servis.fis_of(m) if m is not None else None
        try:
            onizleme = kdv_servis.hesapla(yil=yil, ay=ay, beyan_devreden=cd.get("beyan_devreden"), beyan_odenecek=cd.get("beyan_odenecek"),
                                          fark_hesap_kodu=cd["fark_hesap"], haric_fis=fis)
            if request.POST.get("islem") == "kaydet":
                kw = dict(beyan_devreden=cd.get("beyan_devreden"), beyan_odenecek=cd.get("beyan_odenecek"), fark_hesap_kodu=cd["fark_hesap"],
                          aciklama=cd["aciklama"], dosya=cd.get("dosya") or None, kullanici=request.user)
                if m is None:
                    m = kdv_servis.olustur(yil=yil, ay=ay, **kw)
                    messages.success(request, f"{kdv_servis.donem_adi(m.yil, m.ay)} KDV mahsubu kaydedildi: fiş {kdv_servis.fis_of(m).yil}/{kdv_servis.fis_of(m).fis_no}.")
                else:
                    kdv_servis.guncelle(m, dosyayi_kaldir=cd.get("dosyayi_kaldir"), **kw)
                    messages.success(request, f"{kdv_servis.donem_adi(m.yil, m.ay)} KDV mahsubu güncellendi; fiş aynı numarayla yeniden yazıldı.")
                yanit = redirect("core:kdv_mahsup_listesi")
        except kdv_servis.KdvMahsupHatasi as e:
            form.add_error(None, str(e))
            if onizleme is None:
                onizleme = None
    return form, onizleme, yanit


@ekran_gerekli("kdv_mahsup")
def kdv_mahsup_listesi(request):
    satirlar = []
    for m in kdv_servis.aktifler():
        sonraki = kdv_servis.sonraki_mahsup(m)
        satirlar.append({"m": m, "fis": kdv_servis.fis_of(m), "degisiklik": kdv_servis.degisiklik_var(m), "sonraki": sonraki,
                         "donem": kdv_servis.donem_adi(m.yil, m.ay)})
    return render(request, "core/kdv_mahsup_listesi.html", {"satirlar": satirlar})


@ekran_gerekli("kdv_mahsup")
def kdv_mahsup_ekle(request):
    form, onizleme, yanit = _kdv_kaydet_ekran(request)
    if yanit:
        return yanit
    return render(request, "core/kdv_mahsup_form.html", {"form": form, "o": onizleme, "duzenle": False})


@ekran_gerekli("kdv_mahsup")
def kdv_mahsup_duzenle(request, pk):
    m = get_object_or_404(KdvMahsup, pk=pk, silindi=False)
    sonraki = kdv_servis.sonraki_mahsup(m)
    if sonraki is not None:
        messages.error(request, f"{kdv_servis.donem_adi(sonraki.yil, sonraki.ay)} dönemine ait mahsup var; bu mahsup düzenlenemez "
                                f"(190 açılışı sonraki dönemi etkiler). Önce {kdv_servis.donem_adi(sonraki.yil, sonraki.ay)} mahsubunu silin.")
        return redirect("core:kdv_mahsup_listesi")
    form, onizleme, yanit = _kdv_kaydet_ekran(request, m)
    if yanit:
        return yanit
    return render(request, "core/kdv_mahsup_form.html", {"form": form, "o": onizleme, "duzenle": True, "m": m})


@ekran_gerekli("kdv_mahsup")
def kdv_mahsup_sil(request, pk):
    m = get_object_or_404(KdvMahsup, pk=pk, silindi=False)
    fis = kdv_servis.fis_of(m)
    sonraki = kdv_servis.sonraki_mahsup(m)
    if sonraki is not None or fis is None:
        messages.error(request, (f"{kdv_servis.donem_adi(sonraki.yil, sonraki.ay)} dönemine ait mahsup var; önce onu silin (en yeni dönemden geriye doğru)."
                                 if sonraki is not None else "Mahsubun fişi bulunamadı."))
        return redirect("core:kdv_mahsup_listesi")
    return _fis_sil_akisi(
        request, fis, baslik=f"KDV dönem mahsubu · {kdv_servis.donem_adi(m.yil, m.ay)}", geri=reverse("core:kdv_mahsup_listesi"),
        sil=lambda: kdv_servis.sil(m, kullanici=request.user))


@never_cache
@ekran_gerekli("kdv_mahsup")
def kdv_mahsup_dosya(request, pk):
    """Beyanname PDF'ini (özel depoda) yetkili görünümden sunar — /media/ üzerinden DEĞİL."""
    m = get_object_or_404(KdvMahsup, pk=pk, silindi=False)
    if not m.dosya:
        raise Http404
    return _ozel_dosya_yanit(m.dosya, m.orijinal_ad)


# === Numune Çıkışı (Satış menüsü) =========================================================
from core.forms import NumuneAyariForm, NumuneBaslikForm, NumuneSatirForm      # noqa: E402
from core.models import NumuneCikis      # noqa: E402
from core.services import numune as numune_servis      # noqa: E402

NumuneSatirFormSet = formset_factory(NumuneSatirForm, extra=0, min_num=1, validate_min=True)
numune_yetkisi = ekran_gerekli_herhangi("numune_cikislari", "stoklar", "satis_siparisleri")


def _numune_satirlari(formset):
    return [{"stok_id": f.cleaned_data["stok"].pk, "miktar": f.cleaned_data["miktar"],
             "varyant": (f.cleaned_data.get("varyant") or "").strip() or None} for f in formset if f.dolu_mu()]


@numune_yetkisi
def numune_cikislari(request):
    ara = (request.GET.get("ara") or "").strip()
    durum = (request.GET.get("durum") or "").strip()
    qs = NumuneCikis.objects.filter(silindi=False).select_related("cari", "ulke", "depo", "fis").prefetch_related("satirlar")
    if durum in NumuneCikis.Durum.values:
        qs = qs.filter(durum=durum)
    satirlar = []
    for nc in qs:
        adet = sum((s.miktar for s in nc.satirlar.all() if not s.silindi), Decimal("0"))
        maliyet = sum((s.maliyet_try or Decimal("0") for s in nc.satirlar.all() if not s.silindi), Decimal("0")) if nc.durum == NumuneCikis.Durum.ONAYLI else None
        metin = f"{nc.no} {nc.alici} {nc.ulke.ad if nc.ulke_id else ''} {nc.belge_no_gumruk}".lower()
        if ara and ara.lower() not in metin:
            continue
        satirlar.append({"nc": nc, "adet": adet, "maliyet": maliyet})
    return render(request, "core/numune_listesi.html", {
        "satirlar": satirlar, "ara": ara, "durum": durum, "durumlar": NumuneCikis.Durum.choices,
        "toplam_adet": sum((r["adet"] for r in satirlar), Decimal("0")),
        "toplam_maliyet": sum((r["maliyet"] or Decimal("0") for r in satirlar), Decimal("0"))})


def _numune_form(request, nc=None):
    if request.method == "POST":
        bform = NumuneBaslikForm(request.POST)
        formset = NumuneSatirFormSet(request.POST, prefix="satir")
        if bform.is_valid() and formset.is_valid():
            cd = bform.cleaned_data
            kw = dict(tarih=cd["tarih"], depo_id=cd["depo"].pk, satirlar=_numune_satirlari(formset),
                      cari_id=cd["cari"].pk if cd.get("cari") else None, alici_adi=cd.get("alici_adi", ""),
                      ulke_id=cd["ulke"].pk if cd.get("ulke") else None, belge_no_gumruk=cd.get("belge_no_gumruk", ""),
                      aciklama=cd.get("aciklama", ""), kullanici=request.user)
            try:
                if nc is None:
                    nc = numune_servis.numune_olustur(**kw)
                    messages.success(request, f"Numune çıkışı kaydedildi: {nc.no} (taslak) — stoktan düşmek için onaylayın.")
                else:
                    numune_servis.numune_guncelle(nc, **kw)
                    messages.success(request, f"{nc.no} güncellendi.")
                return redirect("core:numune_detay", pk=nc.pk)
            except numune_servis.NumuneHatasi as e:
                bform.add_error(None, str(e))
    elif nc is None:
        bform = NumuneBaslikForm()
        formset = NumuneSatirFormSet(prefix="satir")
    else:
        bform = NumuneBaslikForm(initial={
            "tarih": nc.tarih, "depo": nc.depo_id, "cari": nc.cari_id, "alici_adi": nc.alici_adi, "ulke": nc.ulke_id,
            "belge_no_gumruk": nc.belge_no_gumruk, "aciklama": nc.aciklama})
        formset = NumuneSatirFormSet(prefix="satir", initial=[
            {"stok": s.stok_id, "miktar": s.miktar.normalize(), "varyant": varyant_servis.secim_degeri(s.varyant_id)}
            for s in nc.satirlar.filter(silindi=False).order_by("id")])
    return render(request, "core/numune_form.html", {"bform": bform, "formset": formset, "nc": nc,
                                                     "varyant_meta": varyant_servis.varyant_meta()})


@numune_yetkisi
def numune_ekle(request):
    return _numune_form(request)


@numune_yetkisi
def numune_duzenle(request, pk):
    nc = get_object_or_404(NumuneCikis, pk=pk, silindi=False)
    if nc.durum != NumuneCikis.Durum.TASLAK:
        messages.error(request, "Onaylı numune çıkışı düzenlenemez; önce onayını geri alın.")
        return redirect("core:numune_detay", pk=nc.pk)
    return _numune_form(request, nc)


@numune_yetkisi
def numune_detay(request, pk):
    nc = get_object_or_404(NumuneCikis.objects.select_related("cari", "ulke", "depo", "fis"), pk=pk, silindi=False)
    satirlar = list(nc.satirlar.filter(silindi=False).select_related("stok").order_by("id"))
    hatalar = []
    if nc.durum == NumuneCikis.Durum.TASLAK:
        try:
            numune_servis.uygunluk_kontrol(nc, satirlar)
        except numune_servis.NumuneHatasi as e:
            hatalar.append(str(e))
    toplam = sum((s.maliyet_try or Decimal("0") for s in satirlar), Decimal("0"))
    return render(request, "core/numune_detay.html", {
        "nc": nc, "satirlar": satirlar, "adet": sum((s.miktar for s in satirlar), Decimal("0")),
        "maliyet": toplam if nc.durum == NumuneCikis.Durum.ONAYLI else None, "uygunluk_hatalari": hatalar})


@numune_yetkisi
def numune_onayla(request, pk):
    nc = get_object_or_404(NumuneCikis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            numune_servis.numune_onayla(nc, kullanici=request.user)
            messages.success(request, f"{nc.no} onaylandı: stoktan düşüldü, gider fişi kesildi.")
        except numune_servis.NumuneHatasi as e:
            messages.error(request, str(e))
    return redirect("core:numune_detay", pk=nc.pk)


@numune_yetkisi
def numune_geri_al(request, pk):
    nc = get_object_or_404(NumuneCikis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            numune_servis.numune_geri_al(nc, kullanici=request.user)
            messages.success(request, f"{nc.no} onayı geri alındı: stok ve fiş geri döndü (taslak).")
        except numune_servis.NumuneHatasi as e:
            messages.error(request, str(e))
    return redirect("core:numune_detay", pk=nc.pk)


@numune_yetkisi
def numune_sil(request, pk):
    nc = get_object_or_404(NumuneCikis, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            numune_servis.numune_sil(nc, kullanici=request.user)
            messages.success(request, f"{nc.no} silindi.")
            return redirect("core:numune_cikislari")
        except numune_servis.NumuneHatasi as e:
            messages.error(request, str(e))
    return redirect("core:numune_detay", pk=nc.pk)


@yonetici_gerekli
def numune_ayari(request):
    """Numune gider hesabı (varsayılan 760.06 NUMUNE GİDERLERİ) — Ayarlar."""
    from core.models import NumuneAyari
    ayar = NumuneAyari.get()
    if request.method == "POST":
        form = NumuneAyariForm(request.POST)
        if form.is_valid():
            numune_servis.ayar_kaydet(form.cleaned_data["gider_hesap"], kullanici=request.user)
            messages.success(request, "Numune gider hesabı kaydedildi.")
            return redirect("core:numune_cikislari")
    else:
        try:
            mevcut = numune_servis.gider_hesabi()
        except numune_servis.NumuneHatasi:
            mevcut = None
        form = NumuneAyariForm(initial={"gider_hesap": mevcut.pk if mevcut else None})
    return render(request, "core/numune_ayari.html", {"form": form, "ayar": ayar})


# === FASON > Fason Siparişleri (2026-10-12; core.services.fason_siparis) ===
from core.forms import FasonSiparisBaslikForm, FasonSiparisSatirForm      # noqa: E402
from core.services import fason_siparis as fason_siparis_servis      # noqa: E402

FasonSiparisSatirFormSet = formset_factory(FasonSiparisSatirForm, extra=0)


def _fs_satirlar_post(formset):
    return [(f.cleaned_data["stok"].pk, f.cleaned_data["adet"]) for f in formset if f.dolu_mu()]


def _fs_emir_notu(request, stok_idler):
    """Aynı parça için açık ÜS'de fason istasyon emri varsa bilgi notu (ihtiyaç iki kez sipariş edilmesin); ÜS planı değişmez."""
    for ie, stok, kalan in fason_siparis_servis.acik_fason_emirleri(stok_idler):
        messages.info(request, f"Bilgi: {stok.kod} için {ie.uretim_emri.no} / {ie.no} fason emri zaten açık ({kalan.normalize():f} adet) — "
                               "bu ihtiyaç ÜS'den de sipariş edilmiş olabilir; iki kez sipariş etmeyin. Açık ÜS'nin planı kendiliğinden değişmez.")


def _fs_etkilenen_uyar(request, etkilenen):
    if etkilenen:
        messages.warning(request, "Rezervi düşen üretim siparişleri: " + ", ".join(e.no for e in etkilenen)
                         + " — bu ÜS'lerde parça yeniden eksik görünür (fason emri gerekli); revize edin.")


@ekran_gerekli("fason_siparisleri")
def fason_siparisleri(request):
    durum = (request.GET.get("durum") or "ACIK").upper()
    qs = fason_siparis_servis.aktif_siparisler()
    if durum == "ACIK":
        qs = qs.filter(durum__in=fason_siparis_servis.LISTE_DURUMLARI)
    elif durum in FasonSiparisi.Durum.values:
        qs = qs.filter(durum=durum)
    satirlar = [{"s": s, "t": fason_siparis_servis.siparis_toplamlari(s)} for s in qs]
    return render(request, "core/fason_siparis_listesi.html", {"satirlar": satirlar, "durum": durum, "durumlar": FasonSiparisi.Durum.choices})


def _fs_ilk_satirlar(request):
    """GET ön doldurma: ``satir=stokpk:adet`` (kesim listesinden) ya da ``stok=&adet=`` (kritik stok önerisi)."""
    ilk = []
    for ham in request.GET.getlist("satir"):
        pk, _, adet = ham.partition(":")
        if pk.isdigit():
            ilk.append({"stok": int(pk), "adet": adet})
    if (request.GET.get("stok") or "").isdigit():
        ilk.append({"stok": int(request.GET["stok"]), "adet": request.GET.get("adet") or ""})
    return ilk


@ekran_gerekli("fason_siparisleri")
def fason_siparis_ekle(request):
    if request.method == "POST":
        baslik = FasonSiparisBaslikForm(request.POST)
        formset = FasonSiparisSatirFormSet(request.POST, prefix="satir")
        if baslik.is_valid() and formset.is_valid():
            cd = baslik.cleaned_data
            try:
                fs = fason_siparis_servis.siparis_olustur(cari_id=cd["cari"].pk, tarih=cd["tarih"], termin=cd.get("termin"), aciklama=cd["aciklama"],
                                                           satirlar=_fs_satirlar_post(formset), kullanici=request.user)
                if request.POST.get("eylem") == "gonder":
                    fason_siparis_servis.gonder(fs, kullanici=request.user)
                messages.success(request, f"Fason siparişi {fs.no} " + ("kaydedildi ve gönderildi." if fs.durum == "GONDERILDI" else "taslak olarak kaydedildi."))
                _fs_emir_notu(request, [s.stok_id for s in fs.satirlar.filter(silindi=False)])
                return redirect("core:fason_siparis_detay", pk=fs.pk)
            except fason_servis.FasonHatasi as e:
                messages.error(request, str(e))
    else:
        bas_ilk = {}
        if (request.GET.get("cari") or "").isdigit():
            bas_ilk["cari"] = int(request.GET["cari"])
        ilk = _fs_ilk_satirlar(request) or [{}, {}, {}]
        baslik = FasonSiparisBaslikForm(initial=bas_ilk)
        formset = FasonSiparisSatirFormSet(prefix="satir", initial=ilk)
        _fs_emir_notu(request, [s["stok"] for s in ilk if s.get("stok")])
    return render(request, "core/fason_siparis_form.html", {"baslik": baslik, "formset": formset, "siparis": None})


@ekran_gerekli("fason_siparisleri")
def fason_siparis_duzenle(request, pk):
    fs = get_object_or_404(FasonSiparisi, pk=pk, silindi=False)
    if fs.durum in ("TAMAMLANDI", "IPTAL"):
        messages.error(request, "Tamamlanmış/iptal edilmiş fason siparişi düzenlenemez.")
        return redirect("core:fason_siparis_detay", pk=fs.pk)
    if request.method == "POST":
        baslik = FasonSiparisBaslikForm(request.POST)
        formset = FasonSiparisSatirFormSet(request.POST, prefix="satir")
        if baslik.is_valid() and formset.is_valid():
            cd = baslik.cleaned_data
            try:
                fs, etkilenen = fason_siparis_servis.siparis_guncelle(fs, cari_id=cd["cari"].pk, tarih=cd["tarih"], termin=cd.get("termin"),
                                                                       aciklama=cd["aciklama"], satirlar=_fs_satirlar_post(formset), kullanici=request.user)
                messages.success(request, f"{fs.no} güncellendi.")
                _fs_etkilenen_uyar(request, etkilenen)
                return redirect("core:fason_siparis_detay", pk=fs.pk)
            except fason_servis.FasonHatasi as e:
                messages.error(request, str(e))
    else:
        baslik = FasonSiparisBaslikForm(initial={"cari": fs.cari_id, "tarih": fs.tarih, "termin": fs.termin, "aciklama": fs.aciklama})
        formset = FasonSiparisSatirFormSet(prefix="satir", initial=[{"stok": s.stok_id, "adet": s.adet} for s in fs.satirlar.filter(silindi=False)])
    return render(request, "core/fason_siparis_form.html", {"baslik": baslik, "formset": formset, "siparis": fs})


@ekran_gerekli("fason_siparisleri")
def fason_siparis_detay(request, pk):
    fs = get_object_or_404(FasonSiparisi.objects.select_related("cari"), pk=pk, silindi=False)
    toplam = fason_siparis_servis.siparis_toplamlari(fs)
    return render(request, "core/fason_siparis_detay.html", {
        "siparis": fs, "t": toplam, "us_rezervleri": fason_siparis_servis.us_rezerv_ozeti(fs),
        "donusler": fs.fason_donusleri.filter(silindi=False).order_by("-yil", "-sira"),
        "fason_emirleri": fason_siparis_servis.acik_fason_emirleri([b["satir"].stok_id for b in toplam["satirlar"]]) if fs.durum != "IPTAL" else [],
        "duzenlenebilir": fs.durum in ("TASLAK", "GONDERILDI", "KISMI"), "iptal_edilebilir": fs.durum in ("TASLAK", "GONDERILDI", "KISMI")})


@ekran_gerekli("fason_siparisleri")
def fason_siparis_gonder(request, pk):
    fs = get_object_or_404(FasonSiparisi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fason_siparis_servis.gonder(fs, kullanici=request.user)
            messages.success(request, f"{fs.no} gönderildi: planlama ve kritik stok artık bu siparişi 'gelecek stok' sayar.")
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fason_siparis_detay", pk=fs.pk)


@ekran_gerekli("fason_siparisleri")
def fason_siparis_iptal(request, pk):
    fs = get_object_or_404(FasonSiparisi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            etkilenen = fason_siparis_servis.iptal(fs, kullanici=request.user)
            messages.success(request, f"{fs.no} iptal edildi; rezervler geri alındı.")
            _fs_etkilenen_uyar(request, etkilenen)
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fason_siparis_detay", pk=fs.pk)


@ekran_gerekli("fason_siparisleri")
def fason_siparis_sil(request, pk):
    fs = get_object_or_404(FasonSiparisi, pk=pk, silindi=False)
    if request.method == "POST":
        try:
            fason_siparis_servis.sil(fs, kullanici=request.user)
            messages.success(request, f"{fs.no} silindi.")
            return redirect("core:fason_siparisleri")
        except fason_servis.FasonHatasi as e:
            messages.error(request, str(e))
    return redirect("core:fason_siparis_detay", pk=fs.pk)


@ekran_gerekli("fason_siparisleri")
def fason_siparis_pdf(request, pk):
    import base64

    from django.contrib.staticfiles import finders
    from weasyprint import HTML
    fs = get_object_or_404(FasonSiparisi.objects.select_related("cari"), pk=pk, silindi=False)
    logo_b64 = None
    logo_yol = finders.find("core/img/semta-logo.png")
    if logo_yol:
        with open(logo_yol, "rb") as f:
            logo_b64 = base64.b64encode(f.read()).decode("ascii")
    html = render_to_string("core/fason_siparis_pdf.html", {
        "siparis": fs, "t": fason_siparis_servis.siparis_toplamlari(fs), "logo_b64": logo_b64,
        "hazirlayan": request.user.get_full_name() or request.user.username, "tarih": tr_bugun()})
    resp = HttpResponse(HTML(string=html).write_pdf(), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="fason-siparisi-{fs.no}.pdf"'
    return resp


# === STOKLAR > Stok Sayımları (2026-10-16, dilim 2: liste / yeni / giriş / fark-karar) =======================================================
from collections import defaultdict as _sy_defaultdict  # noqa: E402
from urllib.parse import quote as _sy_quote  # noqa: E402

from core.forms import StokSayimAcForm  # noqa: E402
from core.models import StokSayimGirdisi, StokSayimi, StokSayimSatiri, StokVaryant  # noqa: E402
from core.services import stok_sayim as sayim_servis  # noqa: E402


def _sayim_getir(pk):
    return get_object_or_404(StokSayimi.objects.select_related("depo", "kategori"), pk=pk, silindi=False)


def _varyant_etiketi(satir_veya_varyant) -> str:
    v = getattr(satir_veya_varyant, "varyant", satir_veya_varyant)
    return varyant_servis.varyant_kisa(v) if v is not None else ""


@ekran_gerekli("stok_sayim")
def stok_sayimlari(request):
    """Sayım belgeleri. Yönetici: tüm belgeler (durum/depo süzgeci) + Yeni sayım + fark/karar; yalnız ``stok_sayim`` yetkili personel: yalnız GİRİŞİ AÇIK belgeler ve Giriş düğmesi."""
    yonetici = yonetici_mi(request.user)
    durum = (request.GET.get("durum") or "").strip()
    depo_id = (request.GET.get("depo") or "").strip()
    qs = StokSayimi.objects.filter(silindi=False).select_related("depo", "kategori")
    if not yonetici:
        qs = qs.filter(durum=StokSayimi.Durum.ACIK)
    else:
        if durum in StokSayimi.Durum.values:
            qs = qs.filter(durum=durum)
        if depo_id.isdigit():
            qs = qs.filter(depo_id=int(depo_id))
    qs = qs.annotate(
        satir_adet=Count("satirlar", filter=Q(satirlar__silindi=False), distinct=True),
        sayilan_adet=Count("satirlar", filter=Q(satirlar__silindi=False, satirlar__girdiler__silindi=False, satirlar__girdiler__gecersiz=False), distinct=True)).order_by("-yil", "-sira")
    return render(request, "core/stok_sayim_listesi.html", {
        "sayimlar": list(qs), "yonetici": yonetici, "durum": durum, "depo_id": depo_id, "durumlar": StokSayimi.Durum.choices,
        "depolar": Depo.objects.filter(silindi=False).order_by("kod")})


@yonetici_gerekli
def stok_sayim_yeni(request):
    if request.method == "POST":
        form = StokSayimAcForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                sayim = sayim_servis.sayim_ac(depo_id=cd["depo"].pk, tarih=cd["tarih"], kategori_id=cd["kategori"].pk if cd["kategori"] else None, kor=cd["kor"],
                                              sifirlar_dahil=cd["sifirlar_dahil"], aciklama=cd["aciklama"], kullanici=request.user)
            except sayim_servis.SayimHatasi as e:
                form.add_error(None, str(e))
            else:
                messages.success(request, f"{sayim.no} açıldı: {sayim.satirlar.count()} satır (kesme anı sistem miktarları kaydedildi).")
                return redirect("core:stok_sayim_belge", pk=sayim.pk)
    else:
        form = StokSayimAcForm()
    return render(request, "core/stok_sayim_form.html", {"form": form})


@yonetici_gerekli
def stok_sayim_belge(request, pk):
    """Belge özeti + FARK / KARAR ekranı (yalnız yönetici): sistem / sayım / fark / birim maliyet / tutar / karar, girişler (geçersiz işaretleme), toplam fazla-eksik tutarı."""
    sayim = _sayim_getir(pk)
    goster = (request.GET.get("goster") or "hepsi").strip()
    donmus = sayim.durum in (StokSayimi.Durum.ONAYLI, StokSayimi.Durum.GERI_ALINDI)
    if donmus:                                                           # onay sonrası canlı fark anlamsızdır (referans düzeltme hareketlerini içerir): onay anındaki değerler gösterilir
        sonuc = _sayim_donmus_sonuc(sayim)
    else:
        sonuc = sayim_servis.fark_satirlari(sayim)
    girdiler = _sy_defaultdict(list)
    for g in StokSayimGirdisi.objects.filter(satir__sayim=sayim, silindi=False).select_related("kullanici").order_by("created_at", "id"):
        girdiler[g.satir_id].append(g)
    from core.models import StokSayimMaliyetLogu
    loglar = _sy_defaultdict(list)
    for lg in StokSayimMaliyetLogu.objects.filter(satir__sayim=sayim, silindi=False).select_related("kullanici").order_by("created_at", "id"):
        loglar[lg.satir_id].append(lg)
    graf_onbellek = {}

    def graf_getir():
        if "g" not in graf_onbellek:
            from core.services import urun_agaci
            graf_onbellek["g"] = urun_agaci.graf_yukle()
        return graf_onbellek["g"]
    duzenlenebilir = sayim.durum in (StokSayimi.Durum.ACIK, StokSayimi.Durum.KAPALI)
    satirlar = []
    for d in sonuc["satirlar"]:
        d["girdiler"] = girdiler.get(d["satir"].pk, [])
        d["maliyet_log"] = loglar.get(d["satir"].pk, [])
        d["etiket"] = _varyant_etiketi(d["varyant"])
        d["fark_var"] = d["fark"] is not None and abs(d["fark"]) >= sayim_servis.ESIK
        d["oneri"] = None
        if duzenlenebilir and not donmus and d["belirsiz"] and d["fark"] is not None and d["fark"] > 0:            # elle/önerilen maliyetle FAZLA düzeltilebilir
            d["oneri"] = sayim_servis.maliyet_onerisi(d["stok"], d["satir"].varyant_id, graf_getir)
        satirlar.append(d)
    elle_adet = sum(1 for d in satirlar if d["elle"] and d["karar"] == "DUZELT")
    suzgecler = {
        "fark": lambda d: d["fark_var"], "sayilmadi": lambda d: d["fark"] is None, "duzelt": lambda d: d["karar"] == "DUZELT", "arastir": lambda d: d["karar"] == "ARASTIR"}
    if goster in suzgecler:
        satirlar = [d for d in satirlar if suzgecler[goster](d)]
    else:
        goster = "hepsi"
    return render(request, "core/stok_sayim_belge.html", {
        "sayim": sayim, "satirlar": satirlar, "ozet": sonuc["ozet"], "goster": goster, "toplam_satir": len(sonuc["satirlar"]), "donmus": donmus, "elle_adet": elle_adet,
        "kur_bekleniyor": sayim.durum == StokSayimi.Durum.KAPALI and sayim_servis.kur_bekleniyor_mu(sayim),
        "duzenlenebilir": sayim.durum in (StokSayimi.Durum.ACIK, StokSayimi.Durum.KAPALI)})


def _sayim_donmus_sonuc(sayim) -> dict:
    """Onaylı / geri alınmış sayım için satır verisi: onay anında kaydedilen referans, sayılan, fark ve (Düzelt satırlarında) düzeltme tutarı."""
    satirlar, ozet = [], {"sayilan_adet": 0, "fazla_tutar": Decimal("0"), "eksik_tutar": Decimal("0"), "duzelt_adet": 0, "duzelt_fazla_tutar": Decimal("0"), "duzelt_eksik_tutar": Decimal("0"), "belirsiz_adet": 0}
    for s in sayim.satirlar.filter(silindi=False).select_related("stok", "varyant").order_by("stok__kod", "varyant_id", "id"):
        referans = s.onay_referans if s.onay_referans is not None else s.sistem_snapshot
        elle = s.manuel_birim_maliyet_try is not None and s.onay_tutar_try is not None and s.onay_tutar_try > 0
        satirlar.append({"satir": s, "stok": s.stok, "varyant": s.varyant, "snapshot": s.sistem_snapshot, "referans": referans, "degisen": referans - s.sistem_snapshot, "sayilan": s.onay_sayilan,
                         "fark": s.onay_fark, "birim_maliyet": s.manuel_birim_maliyet_try if elle else None, "tutar": s.onay_tutar_try, "belirsiz": False, "neden": "", "karar": s.karar,
                         "elle": elle, "manuel_kaynak": s.maliyet_kaynagi if elle else ""})
        if s.onay_fark is not None:
            ozet["sayilan_adet"] += 1
        if s.karar == "DUZELT" and s.onay_tutar_try is not None:
            ozet["duzelt_adet"] += 1
            yon = "fazla_tutar" if s.onay_tutar_try > 0 else "eksik_tutar"
            ozet[yon] += abs(s.onay_tutar_try)
            ozet["duzelt_" + yon] += abs(s.onay_tutar_try)
    return {"satirlar": satirlar, "ozet": ozet}


@yonetici_gerekli
def stok_sayim_karar(request, pk):
    sayim = _sayim_getir(pk)
    if request.method == "POST":
        degisen, hatalar = 0, []
        for satir in sayim.satirlar.filter(silindi=False).select_related("stok"):
            yeni = request.POST.get(f"karar_{satir.pk}")
            if yeni is None:
                continue
            notu = (request.POST.get(f"not_{satir.pk}") or "").strip()
            if yeni == satir.karar and notu == satir.karar_notu:
                continue
            try:
                sayim_servis.karar_ver(satir, yeni, kullanici=request.user, not_=notu)
                degisen += 1
            except sayim_servis.SayimHatasi as e:
                hatalar.append(str(e))
        if degisen:
            messages.success(request, f"{degisen} satırın kararı kaydedildi.")
        for h in hatalar[:10]:
            messages.error(request, h)
    return redirect(f"{reverse('core:stok_sayim_belge', args=[sayim.pk])}?goster={_sy_quote(request.POST.get('goster') or 'hepsi')}")


@yonetici_gerekli
def stok_sayim_durum(request, pk):
    sayim = _sayim_getir(pk)
    if request.method == "POST":
        islem = request.POST.get("islem")
        try:
            if islem == "kapat":
                sayim_servis.giris_kapat(sayim, request.user)
                messages.success(request, f"{sayim.no}: sayım girişi kapatıldı.")
            elif islem == "ac":
                sayim_servis.giris_ac(sayim, request.user)
                messages.success(request, f"{sayim.no}: sayım girişi yeniden açıldı.")
            elif islem == "sil":
                sayim_servis.sayim_sil(sayim, request.user)
                messages.success(request, f"{sayim.no} silindi (stok/muhasebe etkisi yoktu).")
                return redirect("core:stok_sayimlari")
        except sayim_servis.SayimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:stok_sayim_belge", pk=sayim.pk)


@yonetici_gerekli
def stok_sayim_girdi_gecersiz(request, pk):
    girdi = get_object_or_404(StokSayimGirdisi.objects.select_related("satir__sayim"), pk=pk, silindi=False)
    if request.method == "POST":
        try:
            sayim_servis.girdi_gecersiz(girdi, kullanici=request.user, gecersiz=request.POST.get("gecersiz") != "0")
        except sayim_servis.SayimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:stok_sayim_belge", pk=girdi.satir.sayim_id)


@ekran_gerekli("stok_sayim")
def stok_sayim_giris(request, pk):
    """SAYIM GİRİŞİ (mobil uyumlu; ``stok_sayim`` yetkili personel + yönetici). Satır başına "bu kez saydığım" miktarı girilir (toplamsal). KÖR belgede sistem miktarı HİÇ gönderilmez."""
    sayim = _sayim_getir(pk)
    if sayim.durum != StokSayimi.Durum.ACIK:
        messages.warning(request, f"{sayim.no}: sayım girişi kapalı.")
        return redirect("core:stok_sayimlari")
    ara = (request.GET.get("ara") or "").strip()
    qs = sayim.satirlar.filter(silindi=False).select_related("stok__uretim_birimi", "varyant")
    for terim in ara.split():
        qs = qs.filter(Q(stok__kod__icontains=terim) | Q(stok__ad__contains=buyuk_harf_tr(terim)))
    satirlar = list(qs.order_by("stok__kod", "varyant_id", "id"))
    toplamlar = sayim_servis.sayilanlar(sayim)
    benim = {g["satir_id"]: g["t"] for g in StokSayimGirdisi.objects.filter(satir__sayim=sayim, kullanici=request.user, silindi=False, gecersiz=False)
             .values("satir_id").annotate(t=Sum("miktar"))}
    satir_veri = [{"satir": s, "etiket": _varyant_etiketi(s), "birim": s.stok.uretim_birimi.kisa_ad if s.stok.uretim_birimi_id else "",
                   "sistem": None if sayim.kor else s.sistem_snapshot, "benim": benim.get(s.pk), "toplam": toplamlar.get(s.pk)} for s in satirlar]
    ekle_ara = (request.GET.get("ekle_ara") or "").strip()
    ekle_sonuc = []
    if len(ekle_ara) >= 2:
        mevcut = {(x.stok_id, x.varyant_id) for x in sayim.satirlar.filter(silindi=False)}
        adaylar = Stok.objects.filter(silindi=False).exclude(kategori__hizmet_kategorisi=True).select_related("kategori")
        for terim in ekle_ara.split():
            adaylar = adaylar.filter(Q(kod__icontains=terim) | Q(ad__contains=buyuk_harf_tr(terim)))
        for st in adaylar.order_by("kod")[:12]:
            if st.varyantli:
                secenekler = [(v.pk, varyant_servis.varyant_kisa(v), (st.pk, v.pk) in mevcut) for v in StokVaryant.objects.filter(stok=st, silindi=False).order_by("-standart", "id")]
            else:
                secenekler = [("", "", (st.pk, None) in mevcut)]
            ekle_sonuc.append({"stok": st, "secenekler": secenekler})
    return render(request, "core/stok_sayim_giris.html", {
        "sayim": sayim, "satirlar": satir_veri, "ara": ara, "ekle_ara": ekle_ara, "ekle_sonuc": ekle_sonuc, "toplam_satir": sayim.satirlar.filter(silindi=False).count(),
        "yonetici": yonetici_mi(request.user)})


@ekran_gerekli("stok_sayim")
def stok_sayim_giris_kaydet(request, pk):
    sayim = _sayim_getir(pk)
    ara = request.POST.get("ara", "")
    if request.method == "POST":
        satirlar = {s.pk: s for s in sayim.satirlar.filter(silindi=False).select_related("stok")}
        yazilan, hatalar = 0, []
        for anahtar, deger in request.POST.items():
            if not anahtar.startswith("m_") or not deger.strip():
                continue
            try:
                satir = satirlar[int(anahtar[2:])]
            except (ValueError, KeyError):
                continue
            try:
                sayim_servis.girdi_ekle(satir, kullanici=request.user, miktar=deger.strip())
                yazilan += 1
            except sayim_servis.SayimHatasi as e:
                hatalar.append(f"{satir.stok.kod}: {e}")
        if yazilan:
            messages.success(request, f"{yazilan} satıra sayım girişi kaydedildi.")
        elif not hatalar:
            messages.info(request, "Girilen miktar yok.")
        for h in hatalar[:10]:
            messages.error(request, h)
    hedef = reverse("core:stok_sayim_giris", args=[sayim.pk])
    return redirect(f"{hedef}?ara={_sy_quote(ara)}" if ara else hedef)


@ekran_gerekli("stok_sayim")
def stok_sayim_satir_ekle(request, pk):
    sayim = _sayim_getir(pk)
    if request.method == "POST":
        try:
            vid = request.POST.get("varyant_id") or None
            satir = sayim_servis.satir_ekle(sayim, stok_id=int(request.POST.get("stok_id") or 0), varyant_id=int(vid) if vid else None, kullanici=request.user)
            messages.success(request, f"{satir.stok.kod} sayıma eklendi." + ("" if sayim.kor else f" (sistem miktarı {satir.sistem_snapshot.normalize():f})"))
        except (sayim_servis.SayimHatasi, ValueError) as e:
            messages.error(request, str(e))
    return redirect("core:stok_sayim_giris", pk=sayim.pk)


# --- Stok Sayımları dilim 3 + 4: onay / geri alma, Excel, raporlar -------------------------------------------------------------------------------
import hashlib as _sy_hashlib  # noqa: E402
import uuid as _sy_uuid  # noqa: E402

from django.http import HttpResponse as _SyHttpResponse  # noqa: E402

from core.services import stok_sayim_excel as sayim_excel  # noqa: E402

_XLSX_TURU = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@yonetici_gerekli
def stok_sayim_onay(request, pk):
    sayim = _sayim_getir(pk)
    if request.method == "POST":
        try:
            sayim = sayim_servis.onayla(sayim, request.user)
            messages.success(request, f"{sayim.no} onaylandı: stok düzeltme hareketleri ve muhasebe fişi {sayim.fis.yil}/{sayim.fis.fis_no} oluştu.")
        except sayim_servis.SayimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:stok_sayim_belge", pk=sayim.pk)


@yonetici_gerekli
def stok_sayim_geri_al(request, pk):
    sayim = _sayim_getir(pk)
    if request.method == "POST":
        try:
            sayim_servis.geri_al(sayim, request.user)
            messages.success(request, f"{sayim.no} geri alındı: sayım hareketleri silindi, muhasebe fişi iptal edildi.")
        except sayim_servis.SayimHatasi as e:
            messages.error(request, str(e))
    return redirect("core:stok_sayim_belge", pk=sayim.pk)


def _giris_satirlari(sayim):
    satirlar = list(sayim.satirlar.filter(silindi=False).select_related("stok__uretim_birimi", "varyant").order_by("stok__kod", "varyant_id", "id"))
    return [{"satir": s, "etiket": _varyant_etiketi(s), "birim": s.stok.uretim_birimi.kisa_ad if s.stok.uretim_birimi_id else ""} for s in satirlar]


@ekran_gerekli("stok_sayim")
def stok_sayim_excel_indir(request, pk):
    """``?tur=giris`` (varsayılan; giriş yetkilisi, yalnız açık belge; KÖR belgede sistem sütunu yok) · ``?tur=fark`` (yalnız yönetici: fark/karar Excel'i)."""
    sayim = _sayim_getir(pk)
    tur = request.GET.get("tur") or "giris"
    if tur == "fark":
        if not yonetici_mi(request.user):
            raise PermissionDenied("Fark Excel'i yalnızca yöneticiler içindir.")
        sonuc = sayim_servis.fark_satirlari(sayim)
        satirlar = sonuc["satirlar"]
        for d in satirlar:
            d["etiket"] = _varyant_etiketi(d["varyant"])
        veri, ad = sayim_excel.fark_raporu(sayim, satirlar, sonuc["ozet"]), f"{sayim.no}-fark.xlsx"
    else:
        if sayim.durum != StokSayimi.Durum.ACIK:
            messages.warning(request, f"{sayim.no}: sayım girişi kapalı; şablon indirilemez.")
            return redirect("core:stok_sayimlari")
        veri, ad = sayim_excel.giris_sablonu(sayim, _giris_satirlari(sayim), sistem_goster=not sayim.kor), f"{sayim.no}-sayim-sablonu.xlsx"
    yanit = _SyHttpResponse(veri, content_type=_XLSX_TURU)
    yanit["Content-Disposition"] = f'attachment; filename="{ad}"'
    return yanit


@ekran_gerekli("stok_sayim")
def stok_sayim_excel_yukle(request, pk):
    """Excel yükleme: 1) dosya → çözümlenir, ÖNİZLEME (satırlar + hatalar) · 2) onay → girişler (kaynak EXCEL) yazılır. Aynı içerik aynı belgeye iki kez yazılmaz."""
    sayim = _sayim_getir(pk)
    if sayim.durum != StokSayimi.Durum.ACIK:
        messages.warning(request, f"{sayim.no}: sayım girişi kapalı.")
        return redirect("core:stok_sayimlari")
    if request.method != "POST":
        return redirect("core:stok_sayim_giris", pk=sayim.pk)
    anahtar = f"sayim_excel_{sayim.pk}"
    token = request.POST.get("token")
    if token:                                                                                     # 2. aşama: uygula
        bekleyen = request.session.get(anahtar)
        if not bekleyen or bekleyen.get("token") != token:
            messages.error(request, "Yükleme oturumu bulunamadı ya da süresi doldu; dosyayı yeniden yükleyin.")
            return redirect("core:stok_sayim_giris", pk=sayim.pk)
        etiket = f"Excel {bekleyen['ozet']}"
        if StokSayimGirdisi.objects.filter(satir__sayim=sayim, silindi=False, aciklama=etiket).exists():
            request.session.pop(anahtar, None)
            messages.error(request, "Bu dosya bu sayıma daha önce yüklenmiş; tekrar yüklenmedi.")
            return redirect("core:stok_sayim_giris", pk=sayim.pk)
        satirlar = {s.pk: s for s in sayim.satirlar.filter(silindi=False)}
        yazilan = 0
        try:
            with transaction.atomic():
                for satir_id, miktar in bekleyen["satirlar"]:
                    sayim_servis.girdi_ekle(satirlar[int(satir_id)], kullanici=request.user, miktar=miktar, kaynak=StokSayimGirdisi.Kaynak.EXCEL, not_=etiket)
                    yazilan += 1
        except (sayim_servis.SayimHatasi, KeyError) as e:
            messages.error(request, f"Yükleme uygulanamadı, hiçbir giriş yazılmadı: {e}")
            return redirect("core:stok_sayim_giris", pk=sayim.pk)
        request.session.pop(anahtar, None)
        messages.success(request, f"Excel'den {yazilan} satıra sayım girişi kaydedildi.")
        return redirect("core:stok_sayim_giris", pk=sayim.pk)
    dosya = request.FILES.get("dosya")                                                            # 1. aşama: önizleme
    if dosya is None:
        messages.error(request, "Bir .xlsx dosyası seçin.")
        return redirect("core:stok_sayim_giris", pk=sayim.pk)
    try:
        sonuc = sayim_excel.oku(dosya.read(sayim_excel.MAKS_BOYUT + 1), sayim, {s.pk: s for s in sayim.satirlar.filter(silindi=False).select_related("stok")})
    except sayim_excel.ExcelHatasi as e:
        messages.error(request, str(e))
        return redirect("core:stok_sayim_giris", pk=sayim.pk)
    tekrar = StokSayimGirdisi.objects.filter(satir__sayim=sayim, silindi=False, aciklama=f"Excel {sonuc['ozet']}").exists() and bool(sonuc["satirlar"])
    token = _sy_uuid.uuid4().hex
    request.session[anahtar] = {"token": token, "ozet": sonuc["ozet"], "satirlar": [[sid, str(m)] for sid, _kod, m in sonuc["satirlar"]]}
    satir_ad = {s.pk: s for s in sayim.satirlar.filter(silindi=False).select_related("stok", "varyant")}
    return render(request, "core/stok_sayim_excel_onizle.html", {
        "sayim": sayim, "token": token, "tekrar": tekrar, "hatalar": sonuc["hatalar"],
        "satirlar": [{"kod": kod, "ad": satir_ad[sid].stok.ad, "etiket": _varyant_etiketi(satir_ad[sid]), "miktar": m} for sid, kod, m in sonuc["satirlar"]]})


@yonetici_gerekli
def stok_sayim_raporlari(request):
    """Sayım geçmişi (belge bazlı) — yıl / depo / durum süzgeci + Excel."""
    yil = (request.GET.get("yil") or "").strip()
    depo_id = (request.GET.get("depo") or "").strip()
    durum = (request.GET.get("durum") or "").strip()
    satirlar = sayim_servis.sayim_gecmisi(yil=int(yil) if yil.isdigit() else None, depo_id=int(depo_id) if depo_id.isdigit() else None, durum=durum or None)
    if request.GET.get("excel"):
        yanit = _SyHttpResponse(sayim_excel.gecmis_raporu(satirlar), content_type=_XLSX_TURU)
        yanit["Content-Disposition"] = 'attachment; filename="stok-sayim-gecmisi.xlsx"'
        return yanit
    return render(request, "core/stok_sayim_raporlari.html", {
        "satirlar": satirlar, "yil": yil, "depo_id": depo_id, "durum": durum, "durumlar": StokSayimi.Durum.choices, "depolar": Depo.objects.filter(silindi=False).order_by("kod"),
        "yillar": sorted(set(StokSayimi.objects.filter(silindi=False).values_list("yil", flat=True)), reverse=True)})


@yonetici_gerekli
def stok_sayim_rapor_stok(request):
    """Stok bazında sayım fark geçmişi: ``?ara=`` (kod/ad) → eşleşenler; ``?stok=<pk>`` → o stokun tüm sayım satırları (+ Excel)."""
    ara = (request.GET.get("ara") or "").strip()
    stok_id = (request.GET.get("stok") or "").strip()
    stok, adaylar, satirlar = None, [], []
    if stok_id.isdigit():
        stok = Stok.objects.filter(pk=int(stok_id), silindi=False).first()
    elif len(ara) >= 2:
        qs = Stok.objects.filter(silindi=False)
        for terim in ara.split():
            qs = qs.filter(Q(kod__icontains=terim) | Q(ad__contains=buyuk_harf_tr(terim)))
        adaylar = list(qs.order_by("kod")[:30])
        if len(adaylar) == 1:
            stok = adaylar[0]
    if stok is not None:
        satirlar = sayim_servis.stok_fark_gecmisi(stok)
        for r in satirlar:
            r["etiket"] = _varyant_etiketi(r["varyant"])
        if request.GET.get("excel"):
            yanit = _SyHttpResponse(sayim_excel.stok_gecmisi_raporu(stok, satirlar), content_type=_XLSX_TURU)
            yanit["Content-Disposition"] = f'attachment; filename="sayim-{stok.kod}.xlsx"'
            return yanit
    return render(request, "core/stok_sayim_rapor_stok.html", {"ara": ara, "stok": stok, "adaylar": adaylar, "satirlar": satirlar})


@yonetici_gerekli
def stok_sayim_maliyet(request, pk):
    """Maliyeti belirsiz kartın FAZLA satırı için birim maliyet: kabul (sistem önerisi) / elle / kaldır — yalnız yönetici, loglu."""
    sayim = _sayim_getir(pk)
    if request.method == "POST":
        try:
            satir = get_object_or_404(StokSayimSatiri.objects.select_related("stok"), pk=int(request.POST.get("satir") or 0), sayim=sayim, silindi=False)
        except ValueError:
            raise Http404("Satır bulunamadı.")
        islem = request.POST.get("islem")
        try:
            if islem == "kaldir":
                sayim_servis.maliyet_kaldir(satir, kullanici=request.user)
                messages.success(request, f"{satir.stok.kod}: elle maliyet kaldırıldı.")
            else:
                oneri = sayim_servis.maliyet_onerisi(satir.stok, satir.varyant_id)
                if islem == "kabul":
                    if oneri["deger"] is None:
                        raise sayim_servis.SayimHatasi("Öneri yok; elle birim maliyet girin.")
                    sayim_servis.maliyet_kaydet(satir, kullanici=request.user, birim=oneri["deger"], kaynak=oneri["kaynak"], oneri=oneri)
                else:
                    sayim_servis.maliyet_kaydet(satir, kullanici=request.user, birim=request.POST.get("birim", ""), kaynak="Elle giriş", oneri=oneri)
                messages.success(request, f"{satir.stok.kod}: birim maliyet kaydedildi; satır artık Düzelt kararına açık.")
        except sayim_servis.SayimHatasi as e:
            messages.error(request, str(e))
    return redirect(f"{reverse('core:stok_sayim_belge', args=[sayim.pk])}?goster={_sy_quote(request.POST.get('goster') or 'hepsi')}")
