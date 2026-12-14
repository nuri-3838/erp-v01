"""İHRACAT (KDV %0, istisna 301) — satış teklif/proforma/sipariş/irsaliye başlığında "İhracat (KDV %0)" anahtarı (2026-12-14).

Kural: karşı taraf yurt dışıysa (cari kategorisi 120-20 YURTDIŞI ya da ülke ≠ TR; aday müşteride ülke ≠ TR) varsayılan AÇIK → tüm kalemlerin KDV'si %0, tevkifat yok, istisna kodu 301.
Kullanıcı anahtarı elle kapatabilir; yurt içi belgelerde davranış DEĞİŞMEZ. Dönüşümlerde (teklif→proforma→sipariş→irsaliye→fatura) %0 ve kod taşınır; PDF/Excel'de KDV 0,00 + TR/EN istisna notu.
"""
import datetime
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.template.loader import render_to_string
from django.urls import reverse

from core.models import Cari, CariKategori, FaturaTipi, KdvOrani, TeklifSiparis, Ulke
from core.services import teklif_siparis as ts_servis
from core.services.teklif_siparis import (irsaliyeleri_faturaya_cevir, proformayi_siparise_cevir, siparisi_irsaliyeye_cevir, teklif_kabul_et, teklif_siparis_guncelle,
                                           teklif_siparis_olustur, teklif_siparis_onayla, teklifi_proformaya_cevir)
from core.tarih import tr_bugun
from core.tests.aday_yardimci import varsayilan_kaynak_id
from core.tests.test_fatura import _hesap
from core.tests.test_stok_maliyet_b import MaliyetBTemel
from core.models import AdayAsamaTanim, AdayTipTanim
from core.services.aday import aday_musteri_olustur as _aday_ham
from core.models import Kur

D = datetime.date
Dc = Decimal


def _aday(**kw):
    kw.setdefault("tip_id", AdayTipTanim.objects.get(sistem_kodu="ADAY").pk)
    kw.setdefault("asama_id", AdayAsamaTanim.objects.get(sistem_kodu="YENI").pk)
    kw.setdefault("kategori_id", varsayilan_kaynak_id())
    return _aday_ham(**kw)


class IhracatTaban(MaliyetBTemel):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Kur.objects.create(tarih=tr_bugun(), usd_alis=Dc("30"), eur_alis=Dc("33"))        # irsaliyeli EUR fatura taslağı bugünle açılır; onayda kur şart
        cls.sifir = KdvOrani.objects.create(aciklama="%00 KDV", oran=Dc("0"))
        cls.ihr_tip = FaturaTipi.objects.create(ad="SATIŞ FATURASI-İHRACAT", yon=FaturaTipi.Yon.SATIS)
        cls.kayitli_tip = FaturaTipi.objects.create(ad="SATIŞ FATURASI-İHRAÇ KAYITLI", yon=FaturaTipi.Yon.SATIS)
        cls.tr = Ulke.objects.create(kod="TR", ad="TÜRKİYE")
        cls.bg = Ulke.objects.create(kod="BG", ad="BULGARİSTAN")
        _hesap("120.20.0001", "MÜŞTERİ YURTDIŞI")
        cls.yd = Cari.objects.create(kod="120-20-0001", unvan="YURTDIŞI MÜŞTERİ", para_birimi="EUR", muhasebe_kodu="120.20.0001", ulke=cls.bg)
        cls.yi = Cari.objects.create(kod="120-10-0002", unvan="YURTİÇİ MÜŞTERİ", para_birimi="TRY", muhasebe_kodu="120.10.0001", ulke=cls.tr)

    def govde(self, cari=None, aday=None, **kw):
        g = dict(belge_tur="PROFORMA", yon="SATIS", tarih=D(2026, 3, 10), para_birimi="EUR" if (cari or self.yd) is self.yd else "TRY",
                 satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "100"}], kullanici=None)
        if aday is not None:
            g["aday_musteri_id"] = aday.pk
        else:
            g["cari_id"] = (cari or self.yd).pk
        g.update(kw)
        return g

    def oranlar(self, ts):
        return {k.kdv.oran for k in ts.kalemler.filter(silindi=False).select_related("kdv")}


class VarsayilanTest(IhracatTaban):
    def test_yurt_disi_cari_sifir_kdv_ve_301(self):
        ts = teklif_siparis_olustur(**self.govde())
        self.assertTrue(ts.ihracat_kdv0)
        self.assertEqual(ts.kdv_istisna_kodu, "301")
        self.assertEqual(self.oranlar(ts), {Dc("0")})
        self.assertEqual((ts.ara_toplam, ts.kdv_toplam, ts.genel_toplam), (Dc("1000.00"), Dc("0.00"), Dc("1000.00")))

    def test_yurt_ici_cari_eski_davranis(self):
        ts = teklif_siparis_olustur(**self.govde(cari=self.yi, para_birimi="TRY"))
        self.assertFalse(ts.ihracat_kdv0)
        self.assertEqual(ts.kdv_istisna_kodu, "")
        self.assertEqual(self.oranlar(ts), {Dc("20")})
        self.assertEqual(ts.kdv_toplam, Dc("200.00"))

    def test_ulkesiz_cari_yurt_ici_sayilir(self):
        c = Cari.objects.create(kod="120-10-0003", unvan="ÜLKESİZ", para_birimi="TRY", muhasebe_kodu="120.10.0001")
        self.assertFalse(teklif_siparis_olustur(**self.govde(cari=c, para_birimi="TRY")).ihracat_kdv0)

    def test_kategori_yurtdisi_ulke_bos_olsa_da_ihracat(self):
        ust = CariKategori.objects.create(kod="120", ad="MÜŞTERİLER")
        alt = CariKategori.objects.create(kod="20", ad="MÜŞTERİLER - YURTDIŞI", ust=ust)
        c = Cari.objects.create(kod="120-20-0009", unvan="KATEGORİ YD", para_birimi="EUR", muhasebe_kodu="120.20.0001", kategori=alt)
        ts = teklif_siparis_olustur(**self.govde(cari=c))
        self.assertTrue(ts.ihracat_kdv0)
        self.assertEqual(self.oranlar(ts), {Dc("0")})

    def test_aday_musteri_yurt_disi_sifir_kdv(self):
        ts = teklif_siparis_olustur(**self.govde(aday=_aday(unvan="aday yd", para_birimi="EUR", ulke_id=self.bg.pk)))
        self.assertTrue(ts.ihracat_kdv0)
        self.assertEqual(self.oranlar(ts), {Dc("0")})

    def test_aday_musteri_yurt_ici_eski_davranis(self):
        ts = teklif_siparis_olustur(**self.govde(aday=_aday(unvan="aday yi", para_birimi="TRY", ulke_id=self.tr.pk), para_birimi="TRY"))
        self.assertFalse(ts.ihracat_kdv0)
        self.assertEqual(self.oranlar(ts), {Dc("20")})

    def test_elle_kapatinca_yirmi(self):
        ts = teklif_siparis_olustur(**self.govde(ihracat_kdv0=False))
        self.assertFalse(ts.ihracat_kdv0)
        self.assertEqual((ts.kdv_istisna_kodu, self.oranlar(ts)), ("", {Dc("20")}))

    def test_yurt_ici_elle_acilabilir(self):
        ts = teklif_siparis_olustur(**self.govde(cari=self.yi, para_birimi="TRY", ihracat_kdv0=True))
        self.assertEqual((ts.ihracat_kdv0, ts.kdv_istisna_kodu, self.oranlar(ts)), (True, "301", {Dc("0")}))

    def test_alis_belgesinde_ihracat_olmaz(self):
        ts = teklif_siparis_olustur(belge_tur="SIPARIS", yon="ALIS", cari_id=self.tedarikci.pk, tarih=D(2026, 3, 10), kullanici=None, ihracat_kdv0=True,
                                    satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}])
        self.assertEqual((ts.ihracat_kdv0, self.oranlar(ts)), (False, {Dc("20")}))

    def test_sifir_kdv_tanimsizsa_acik_hata(self):
        KdvOrani.objects.filter(oran=0).delete()
        with self.assertRaisesMessage(ts_servis.TeklifSiparisHatasi, "%0 KDV"):
            teklif_siparis_olustur(**self.govde())


class GuncelleTest(IhracatTaban):
    def test_guncellemede_mevcut_deger_korunur_ve_kalemler_sifir_kalir(self):
        ts = teklif_siparis_olustur(**self.govde())
        teklif_siparis_guncelle(ts, cari_id=self.yd.pk, tarih=D(2026, 3, 11), para_birimi="EUR", kullanici=None,
                                satirlar=[{"stok_id": self.stok.pk, "miktar": "5", "birim_fiyat": "100"}])
        ts.refresh_from_db()
        self.assertEqual((ts.ihracat_kdv0, ts.kdv_istisna_kodu, self.oranlar(ts), ts.kdv_toplam), (True, "301", {Dc("0")}, Dc("0.00")))

    def test_guncellemede_kapatinca_stok_kdv_ye_doner(self):
        ts = teklif_siparis_olustur(**self.govde())
        teklif_siparis_guncelle(ts, cari_id=self.yd.pk, tarih=D(2026, 3, 11), para_birimi="EUR", kullanici=None, ihracat_kdv0=False,
                                satirlar=[{"stok_id": self.stok.pk, "miktar": "5", "birim_fiyat": "100"}])
        ts.refresh_from_db()
        self.assertEqual((ts.ihracat_kdv0, ts.kdv_istisna_kodu, self.oranlar(ts)), (False, "", {Dc("20")}))

    def test_eski_belge_default_false_kalir(self):
        """Anahtar eklenmeden önce açılmış (alan varsayılanı False) yurt dışı belge düzenlenince kendiliğinden %0 olmaz — yalnız ekrandaki anahtar belirler."""
        ts = teklif_siparis_olustur(**self.govde(ihracat_kdv0=False))
        teklif_siparis_guncelle(ts, cari_id=self.yd.pk, tarih=D(2026, 3, 11), para_birimi="EUR", kullanici=None,
                                satirlar=[{"stok_id": self.stok.pk, "miktar": "5", "birim_fiyat": "100"}])
        ts.refresh_from_db()
        self.assertEqual((ts.ihracat_kdv0, self.oranlar(ts)), (False, {Dc("20")}))


class ZincirTest(IhracatTaban):
    def test_teklif_proforma_siparis_irsaliye_fatura_sifir_ve_kod_korunur(self):
        self.alis_yap(D(2026, 3, 5), "50", "10")
        teklif = teklif_siparis_olustur(**self.govde(belge_tur="TEKLIF"))
        teklif_kabul_et(teklif, kullanici=None)
        proforma = teklifi_proformaya_cevir(teklif, tarih=D(2026, 3, 10))
        teklif_siparis_onayla(proforma)
        siparis = proformayi_siparise_cevir(proforma, tarih=D(2026, 3, 10))
        teklif_siparis_onayla(siparis)
        irsaliye = siparisi_irsaliyeye_cevir(siparis, tarih=D(2026, 3, 10), depo_id=self.da.pk)
        teklif_siparis_onayla(irsaliye)
        irsaliye.refresh_from_db()
        for belge in (teklif, proforma, siparis, irsaliye):
            belge.refresh_from_db()
            self.assertEqual((belge.ihracat_kdv0, belge.kdv_istisna_kodu, self.oranlar(belge)), (True, "301", {Dc("0")}), belge.belge_no)
        fatura, _ = irsaliyeleri_faturaya_cevir([irsaliye])
        self.assertEqual({s.kdv.oran for s in fatura.satirlar.filter(silindi=False).select_related("kdv")}, {Dc("0")})
        self.assertEqual(fatura.kdv_istisna_kodu, "301")
        self.assertEqual(fatura.tip_id, self.ihr_tip.pk)                       # tip "SATIŞ FATURASI-İHRACAT" ön-seçili (İHRAÇ KAYITLI değil)

    def test_yurt_ici_zincir_degismez(self):
        self.alis_yap(D(2026, 3, 5), "50", "10")
        siparis = teklif_siparis_olustur(**self.govde(belge_tur="SIPARIS", cari=self.yi, para_birimi="TRY"))
        teklif_siparis_onayla(siparis)
        irsaliye = siparisi_irsaliyeye_cevir(siparis, tarih=D(2026, 3, 10), depo_id=self.da.pk)
        teklif_siparis_onayla(irsaliye)
        irsaliye.refresh_from_db()
        fatura, _ = irsaliyeleri_faturaya_cevir([irsaliye])
        self.assertEqual((irsaliye.ihracat_kdv0, self.oranlar(irsaliye), fatura.kdv_istisna_kodu), (False, {Dc("20")}, ""))
        self.assertIsNone(fatura.tip_id)                                       # yurt içi: tip eskisi gibi boş (kullanıcı seçer)
        self.assertEqual({s.kdv.oran for s in fatura.satirlar.filter(silindi=False).select_related("kdv")}, {Dc("20")})

    def test_aday_proforma_cariye_donunce_siparis_sifir(self):
        aday = _aday(unvan="aday zincir", para_birimi="EUR", ulke_id=self.bg.pk)
        proforma = teklif_siparis_olustur(**self.govde(aday=aday))
        teklif_siparis_onayla(proforma)
        aday.cari = self.yd
        aday.save(update_fields=["cari"])
        siparis = proformayi_siparise_cevir(proforma, tarih=D(2026, 3, 10))
        self.assertEqual((siparis.ihracat_kdv0, siparis.kdv_istisna_kodu, self.oranlar(siparis)), (True, "301", {Dc("0")}))


class EkranTest(IhracatTaban):
    def test_meta_ve_form_alani(self):
        yon = User.objects.create_superuser("ihrady", password="x")
        self.client.force_login(yon)
        r = self.client.get(reverse("core:satis_proforma_ekle"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("ihracat_kdv0", r.context["bform"].fields)
        self.assertTrue(r.context["cari_meta"][str(self.yd.pk)]["ihracat"])
        self.assertFalse(r.context["cari_meta"][str(self.yi.pk)]["ihracat"])
        self.assertContains(r, 'name="ihracat_kdv0"')

    def _post(self, **over):
        govde = {"karsi_taraf_tip": "cari", "cari": self.yd.pk, "tarih": "2026-03-10", "para_birimi": "EUR",
                 "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0", "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000",
                 "form-0-stok": self.kart["mamul"].pk, "form-0-dahil": "on", "form-0-miktar": "10", "form-0-iskonto_yuzdesi": "0", "form-0-birim_fiyat": "100"}
        govde.update(over)
        return govde

    def test_post_isaretli_sifir_isaretsiz_yirmi(self):
        yon = User.objects.create_superuser("ihrady2", password="x")
        self.client.force_login(yon)
        r = self.client.post(reverse("core:satis_proforma_ekle"), self._post(ihracat_kdv0="on"))
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and (r.context["bform"].errors, r.context["formset"].errors, r.context["formset"].non_form_errors()))
        p1 = TeklifSiparis.objects.filter(belge_tur="PROFORMA", cari=self.yd).latest("id")
        self.assertEqual((p1.ihracat_kdv0, self.oranlar(p1)), (True, {Dc("0")}))
        self.client.post(reverse("core:satis_proforma_ekle"), self._post())            # kutu işaretsiz → elle kapatılmış
        p2 = TeklifSiparis.objects.filter(belge_tur="PROFORMA", cari=self.yd).latest("id")
        self.assertNotEqual(p1.pk, p2.pk)
        self.assertEqual((p2.ihracat_kdv0, self.oranlar(p2)), (False, {Dc("20")}))

    def test_detay_sayfasi_ihracat_satiri(self):
        yon = User.objects.create_superuser("ihrady3", password="x")
        self.client.force_login(yon)
        ts = teklif_siparis_olustur(**self.govde())
        r = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertContains(r, "İhracat — KDV %0")
        self.assertContains(r, "301")


class PdfTest(IhracatTaban):
    def _html(self, ts, dil, sablon="core/satis_proforma_pdf.html", baglam="satis_proforma_pdf_baglam"):
        from core import views
        kalemler = list(ts.kalemler.filter(silindi=False).select_related("stok", "kdv", "tevkifat"))
        yon = User.objects.create_superuser(f"pdf{dil}{ts.pk}", password="x")
        ctx = {"ts": ts, "kalemler": kalemler, "belge_basligi": "x"}
        ctx.update(getattr(views, baglam)(ts, kalemler, dil, yon))
        return ctx, render_to_string(sablon, ctx)

    def test_proforma_tr_en_not_ve_sifir_kdv(self):
        ts = teklif_siparis_olustur(**self.govde())
        ctx, html = self._html(ts, "tr")
        self.assertTrue(ctx["kdv_goster"])
        self.assertEqual((ctx["kdv_toplam"], ctx["genel_toplam"]), (Dc("0"), Dc("1000.00")))
        self.assertIn("KDV Kanunu 11/1-a uyarınca ihracat istisnası", html)
        self.assertIn("KDV Toplam", html)
        _, html_en = self._html(ts, "en")
        self.assertIn("VAT exempt – export (Turkish VAT Law Art. 11/1-a)", html_en)
        self.assertIn("VAT Total", html_en)

    def test_yurt_ici_proformada_not_yok(self):
        ts = teklif_siparis_olustur(**self.govde(cari=self.yi, para_birimi="TRY"))
        ctx, html = self._html(ts, "tr")
        self.assertNotIn("11/1-a", html)
        self.assertEqual(ctx["kdv_toplam"], Dc("200.00"))

    def test_siparis_pdf_notu(self):
        ts = teklif_siparis_olustur(**self.govde(belge_tur="SIPARIS"))
        ctx, html = self._html(ts, "en", "core/satis_siparis_pdf.html", "satis_siparis_pdf_baglam")
        self.assertIn("VAT exempt – export", html)
        self.assertEqual(ctx["kdv_toplam"], Dc("0"))

    def test_pdf_ve_excel_indirilir(self):
        yon = User.objects.create_superuser("ihrady4", password="x")
        self.client.force_login(yon)
        ts = teklif_siparis_olustur(**self.govde())
        for ad in ("teklif_siparis_pdf", "teklif_siparis_xlsx"):
            r = self.client.get(reverse(f"core:{ad}", args=[ts.pk]) + "?dil=en")
            self.assertEqual(r.status_code, 200, ad)

    def test_excel_notu(self):
        from io import BytesIO
        from openpyxl import load_workbook
        yon = User.objects.create_superuser("ihrady5", password="x")
        self.client.force_login(yon)
        ts = teklif_siparis_olustur(**self.govde())
        for dil, beklenen in (("tr", "KDV Kanunu 11/1-a uyarınca ihracat istisnası"), ("en", "VAT exempt – export (Turkish VAT Law Art. 11/1-a)")):
            r = self.client.get(reverse("core:teklif_siparis_xlsx", args=[ts.pk]) + f"?dil={dil}")
            ws = load_workbook(BytesIO(r.content)).active
            metinler = [str(c.value) for satir in ws.iter_rows() for c in satir if c.value]
            self.assertIn(beklenen, metinler, dil)


class KomutTest(IhracatTaban):
    def kur(self):
        aday = _aday(unvan="KREZ ALLIANCE EOOD", para_birimi="EUR", ulke_id=self.bg.pk)
        ts = teklif_siparis_olustur(**self.govde(aday=aday, ihracat_kdv0=False))              # eski davranış: %20
        aday.cari = self.yd
        aday.save(update_fields=["cari"])
        return aday, ts

    def calistir(self, *a):
        cikti = StringIO()
        call_command("ihracat_proforma_duzelt", *a, stdout=cikti)
        return cikti.getvalue()

    def test_dry_run_yazmaz(self):
        _, ts = self.kur()
        out = self.calistir("--belge", ts.belge_no, "--beklenen-toplam", "1000.00")
        self.assertIn("DRY-RUN", out)
        ts.refresh_from_db()
        self.assertEqual((ts.cari_id, ts.aday_musteri_id is not None, ts.ihracat_kdv0, self.oranlar(ts)), (None, True, False, {Dc("20")}))

    def test_uygula_cariye_baglar_sifir_yapar_ve_idempotent(self):
        _, ts = self.kur()
        self.calistir("--belge", ts.belge_no, "--beklenen-toplam", "1000.00", "--uygula")
        ts.refresh_from_db()
        self.assertEqual((ts.cari_id, ts.aday_musteri_id, ts.ihracat_kdv0, ts.kdv_istisna_kodu), (self.yd.pk, None, True, "301"))
        self.assertEqual((self.oranlar(ts), ts.kdv_toplam, ts.genel_toplam), ({Dc("0")}, Dc("0.00"), Dc("1000.00")))
        self.assertIn("Zaten uygulanmış", self.calistir("--belge", ts.belge_no, "--beklenen-toplam", "1000.00", "--uygula"))

    def test_beklenen_toplam_tutmazsa_uygulanmaz(self):
        _, ts = self.kur()
        with self.assertRaises(CommandError):
            self.calistir("--belge", ts.belge_no, "--beklenen-toplam", "999.00", "--uygula")
        ts.refresh_from_db()
        self.assertEqual(self.oranlar(ts), {Dc("20")})

    def test_onayli_belgeye_dokunmaz(self):
        _, ts = self.kur()
        teklif_siparis_onayla(ts)
        with self.assertRaisesMessage(CommandError, "taslak değil"):
            self.calistir("--belge", ts.belge_no, "--uygula")

    def test_cariye_donusmemis_aday_reddedilir(self):
        aday = _aday(unvan="henüz aday", para_birimi="EUR", ulke_id=self.bg.pk)
        ts = teklif_siparis_olustur(**self.govde(aday=aday, ihracat_kdv0=False))
        with self.assertRaisesMessage(CommandError, "cariye bağlı değil"):
            self.calistir("--belge", ts.belge_no, "--uygula")


class FaturaTipiTest(IhracatTaban):
    def ihracat_irsaliye(self):
        self.alis_yap(D(2026, 3, 5), "50", "10")
        siparis = teklif_siparis_olustur(**self.govde(belge_tur="SIPARIS"))
        teklif_siparis_onayla(siparis)
        irsaliye = siparisi_irsaliyeye_cevir(siparis, tarih=D(2026, 3, 10), depo_id=self.da.pk)
        teklif_siparis_onayla(irsaliye)
        irsaliye.refresh_from_db()
        return siparis, irsaliye

    def test_ihracat_fatura_tipi_secimi(self):
        from core.services.fatura import ihracat_fatura_tipi
        self.assertEqual(ihracat_fatura_tipi().pk, self.ihr_tip.pk)
        FaturaTipi.objects.filter(pk=self.ihr_tip.pk).delete()
        self.assertIsNone(ihracat_fatura_tipi())                               # "İHRAÇ KAYITLI" ihracat tipi olarak seçilmez

    def test_tip_yoksa_taslak_tipsiz_acilir(self):
        FaturaTipi.objects.filter(pk=self.ihr_tip.pk).delete()
        _, irsaliye = self.ihracat_irsaliye()
        fatura, _ = irsaliyeleri_faturaya_cevir([irsaliye])
        self.assertIsNone(fatura.tip_id)

    def test_uyari_yurt_ici_tip_secilirse(self):
        from core.services.fatura import ihracat_tip_uyarisi
        _, irsaliye = self.ihracat_irsaliye()
        fatura, _ = irsaliyeleri_faturaya_cevir([irsaliye])
        self.assertEqual(ihracat_tip_uyarisi(fatura), "")                      # İhracat tipi: uyarı yok
        fatura.tip = self.satis
        self.assertIn("SATIŞ FATURASI-İHRACAT", ihracat_tip_uyarisi(fatura))   # yurt içi tip: uyarı (engelleme yok)
        fatura.tip = self.kayitli_tip
        self.assertEqual(ihracat_tip_uyarisi(fatura), "")
        fatura.kdv_istisna_kodu = ""
        fatura.tip = self.satis
        self.assertEqual(ihracat_tip_uyarisi(fatura), "")                      # ihracat belgesinden gelmiyorsa uyarı yok

    def test_onayda_uyari_gosterilir_engellenmez(self):
        from django.contrib.messages import get_messages
        _, irsaliye = self.ihracat_irsaliye()
        fatura, _ = irsaliyeleri_faturaya_cevir([irsaliye])
        fatura.tip = self.satis
        fatura.save()
        self.client.force_login(User.objects.create_superuser("ihrady6", password="x"))
        r = self.client.post(reverse("core:fatura_onayla", args=[fatura.pk]), follow=True)
        fatura.refresh_from_db()
        self.assertEqual(fatura.durum, "ONAYLI", [str(m) for m in get_messages(r.wsgi_request)])                               # engellenmedi
        self.assertTrue(any("ihracat" in str(m) and m.level_tag == "warning" for m in get_messages(r.wsgi_request)))

    def test_siparisten_faturaya_cevir_formunda_tip_on_secili(self):
        self.client.force_login(User.objects.create_superuser("ihrady7", password="x"))
        siparis = teklif_siparis_olustur(**self.govde(belge_tur="SIPARIS"))
        teklif_siparis_onayla(siparis)
        r = self.client.get(reverse("core:siparis_faturaya_cevir", args=[siparis.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["fform"].initial["tip"], self.ihr_tip.pk)
        yi = teklif_siparis_olustur(**self.govde(belge_tur="SIPARIS", cari=self.yi, para_birimi="TRY"))
        teklif_siparis_onayla(yi)
        r2 = self.client.get(reverse("core:siparis_faturaya_cevir", args=[yi.pk]))
        self.assertNotIn("tip", r2.context["fform"].initial)
