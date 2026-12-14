"""Teklif & Sipariş — model + servis + view: liste/yeni/düzenle/iptal/görüntüle +
teklif→sipariş/sipariş→fatura dönüşümü + durum akışı (Taslak→Onaylı) + otomatik
(müteselsil) belge no + PDF."""
import tempfile
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Birim, Cari, HesapPlani, KdvOrani, Kategori, Stok


def _zincir_cevir(belge, kullanici, depo):
    """Eski otomatik zincirin TESTTE elle karşılığı (2026-10-14: onay belge açmaz): TEKLİF→taslak sipariş, SİPARİŞ→taslak irsaliye, İRSALİYE→taslak
    fatura. (sipariş|None, irsaliye|None) döner."""
    from core.services.teklif_siparis import irsaliyeyi_faturaya_cevir, siparisi_irsaliyeye_cevir, teklifi_siparise_cevir
    if belge.belge_tur == "TEKLIF":
        return teklifi_siparise_cevir(belge, tarih=belge.tarih, kullanici=kullanici), None
    if belge.belge_tur == "SIPARIS":
        return None, siparisi_irsaliyeye_cevir(belge, tarih=belge.tarih, depo_id=depo.pk, kullanici=kullanici)
    irsaliyeyi_faturaya_cevir(belge, kullanici=kullanici)
    return None, None

EKRANLAR = ("satinalma_teklifleri", "satinalma_siparisleri", "satinalma_irsaliyeleri",
            "satis_teklifleri", "satis_siparisleri")
EKLE_URL = {
    "satinalma_teklifleri": "satinalma_teklif_ekle",
    "satinalma_siparisleri": "satinalma_siparis_ekle",
    "satinalma_irsaliyeleri": "satinalma_irsaliye_ekle",
    "satis_teklifleri": "satis_teklif_ekle",
    "satis_siparisleri": "satis_siparis_ekle",
}


def _hesap(kod, ad, grup="BILANCO", kalem="DV"):
    return HesapPlani.objects.create(hesap_kodu=kod, hesap_adi=ad,
                                     rapor_grubu=grup, rapor_kalemi=kalem, parasal=True)


class TeklifSiparisModelServisTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.yon = User.objects.create_superuser("tsmyon", password="x")
        _hesap("120.01", "MÜŞTERİ A")
        cls.cari = Cari.objects.create(kod="C1", unvan="MÜŞTERİ A", muhasebe_kodu="120.01",
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.kat = Kategori.objects.create(kod="K1", ad="GENEL", created_by=cls.yon,
                                          updated_by=cls.yon)
        cls.kdv = KdvOrani.objects.create(oran=Decimal("20"), aciklama="Genel",
                                          created_by=cls.yon, updated_by=cls.yon)
        cls.birim = Birim.objects.create(ad="ADET", kisa_ad="AD", ondalik=0)
        cls.stok = Stok.objects.create(kod="S1", ad="ÜRÜN A", kategori=cls.kat, kdv=cls.kdv,
                                       uretim_birimi=cls.birim, fatura_birimi=cls.birim,
                                       created_by=cls.yon, updated_by=cls.yon)

    def test_olustur_yevmiye_ve_stok_hareketi_uretmez(self):
        import datetime
        from core.models import StokHareket, YevmiyeFisi
        from core.services.teklif_siparis import teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "25,50"}],
            kullanici=self.yon)
        self.assertEqual(ts.belge_tur, "TEKLIF")
        self.assertEqual(ts.yon, "SATIS")
        # Satış Teklifi varsayılan olarak doğrudan GONDERILDI başlar (bkz. Gönderildi/Kabul/
        # Red/Süresi Doldu/İptal akışı) — TASLAK yalnız taslak_olarak_kaydet=True ile.
        self.assertEqual(ts.durum, "GONDERILDI")
        self.assertEqual(ts.kalemler.count(), 1)
        self.assertEqual(ts.ara_toplam, Decimal("255.00"))
        self.assertEqual(ts.kdv_toplam, Decimal("51.00"))
        self.assertEqual(ts.genel_toplam, Decimal("306.00"))
        self.assertFalse(YevmiyeFisi.objects.exists())          # yevmiye ÜRETMEZ
        self.assertFalse(StokHareket.objects.exists())           # stok hareketi YARATMAZ

    def test_cari_bulunamaz_reddedilir(self):
        import datetime
        from core.services.teklif_siparis import TeklifSiparisHatasi, teklif_siparis_olustur
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_olustur(
                belge_tur="SIPARIS", yon="ALIS", cari_id=999999,
                tarih=datetime.date(2026, 6, 28),
                satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "1"}],
                kullanici=self.yon)

    def test_bos_satir_reddedilir(self):
        import datetime
        from core.services.teklif_siparis import TeklifSiparisHatasi, teklif_siparis_olustur
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_olustur(
                belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk,
                tarih=datetime.date(2026, 6, 28), satirlar=[], kullanici=self.yon)

    def test_negatif_miktar_reddedilir(self):
        import datetime
        from core.services.teklif_siparis import TeklifSiparisHatasi, teklif_siparis_olustur
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_olustur(
                belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk,
                tarih=datetime.date(2026, 6, 28),
                satirlar=[{"stok_id": self.stok.pk, "miktar": "-1", "birim_fiyat": "10"}],
                kullanici=self.yon)

    def test_kdvsiz_stok_kdv_toplam_sifir(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        stok2 = Stok.objects.create(kod="S2", ad="ÜRÜN B (KDV YOK)", kategori=self.kat,
                                    uretim_birimi=self.birim, fatura_birimi=self.birim,
                                    created_by=self.yon, updated_by=self.yon)
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": stok2.pk, "miktar": "5", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.assertEqual(ts.kdv_toplam, Decimal("0.00"))
        self.assertEqual(ts.genel_toplam, Decimal("50.00"))

    def test_tevkifatli_stok_otomatik_snapshot_ve_odenecek(self):
        """Stokta tanımlı tevkifat kalemde otomatik snapshot alınır (kullanıcı seçmez);
        Ödenecek = mal+KDV-tevkifat, Genel Toplam ise tevkifattan etkilenmez."""
        import datetime
        from core.models import TevkifatOrani
        from core.services.teklif_siparis import teklif_siparis_olustur
        tevkifat = TevkifatOrani.objects.create(kod="7/10", pay=7, payda=10,
                                                created_by=self.yon, updated_by=self.yon)
        stok3 = Stok.objects.create(kod="S4", ad="ÜRÜN TEVKİFATLI", kategori=self.kat,
                                    kdv=self.kdv, tevkifat=tevkifat,
                                    uretim_birimi=self.birim, fatura_birimi=self.birim,
                                    created_by=self.yon, updated_by=self.yon)
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": stok3.pk, "miktar": "10", "birim_fiyat": "100"}],
            kullanici=self.yon)
        k = ts.kalemler.get()
        self.assertEqual(k.tevkifat_id, tevkifat.pk)
        # 1000 mal, %20 KDV=200, tevkifat 7/10 * 200 = 140
        self.assertEqual(k.kdv_tutari, Decimal("200.00"))
        self.assertEqual(k.tevkifat_tutari, Decimal("140.00"))
        self.assertEqual(ts.tevkifat_toplam, Decimal("140.00"))
        self.assertEqual(ts.genel_toplam, Decimal("1200.00"))     # mal+KDV, tevkifattan etkilenmez
        self.assertEqual(ts.odenecek, Decimal("1060.00"))         # 1200 - 140

    def test_tevkifatsiz_odenecek_genel_toplama_esit(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "25,50"}],
            kullanici=self.yon)
        self.assertEqual(ts.tevkifat_toplam, Decimal("0.00"))
        self.assertEqual(ts.odenecek, ts.genel_toplam)

    def test_teklifi_siparise_cevir_tevkifat_kopyalanir(self):
        """Onay sonraki belgeyi AÇMAZ (2026-10-14); sipariş kullanıcı düğmesiyle (teklifi_siparise_cevir) açılır."""
        import datetime
        from core.models import TevkifatOrani
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla, teklifi_siparise_cevir
        tevkifat = TevkifatOrani.objects.create(kod="5/10", pay=5, payda=10,
                                                created_by=self.yon, updated_by=self.yon)
        stok4 = Stok.objects.create(kod="S5", ad="ÜRÜN T2", kategori=self.kat,
                                    kdv=self.kdv, tevkifat=tevkifat,
                                    uretim_birimi=self.birim, fatura_birimi=self.birim,
                                    created_by=self.yon, updated_by=self.yon)
        teklif = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": stok4.pk, "miktar": "1", "birim_fiyat": "100"}],
            kullanici=self.yon)
        teklif_siparis_onayla(teklif, kullanici=self.yon)
        self.assertEqual(teklif.donusen_belgeler.count(), 0)                                   # onay belge açmaz
        teklifi_siparise_cevir(teklif, tarih=teklif.tarih, kullanici=self.yon)
        siparis = teklif.donusen_belgeler.get()
        self.assertEqual(siparis.kalemler.get().tevkifat_id, tevkifat.pk)

    def test_miktar_toplam_birim_bazinda_gruplar(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        kg = Birim.objects.create(ad="KİLOGRAM", kisa_ad="KG", ondalik=3)
        stok_kg = Stok.objects.create(kod="S6", ad="ÜRÜN KG", kategori=self.kat, kdv=self.kdv,
                                      uretim_birimi=self.birim, fatura_birimi=kg,
                                      created_by=self.yon, updated_by=self.yon)
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "3", "birim_fiyat": "10"},
                     {"stok_id": stok_kg.pk, "miktar": "9,015", "birim_fiyat": "50"}],
            kullanici=self.yon)
        toplam = ts.miktar_toplam
        self.assertEqual(toplam["AD"], Decimal("3.000"))
        self.assertEqual(toplam["KG"], Decimal("9.015"))

    def test_aktif_teklif_siparisler_belge_tur_yon_filtreler(self):
        import datetime
        from core.services.teklif_siparis import (aktif_teklif_siparisler,
                                                   teklif_siparis_olustur)
        teklif_siparis_olustur(belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
                               tarih=datetime.date(2026, 6, 28),
                               satirlar=[{"stok_id": self.stok.pk, "miktar": "1",
                                         "birim_fiyat": "1"}], kullanici=self.yon)
        teklif_siparis_olustur(belge_tur="SIPARIS", yon="SATIS", cari_id=self.cari.pk,
                               tarih=datetime.date(2026, 6, 28),
                               satirlar=[{"stok_id": self.stok.pk, "miktar": "1",
                                         "birim_fiyat": "1"}], kullanici=self.yon)
        self.assertEqual(aktif_teklif_siparisler("TEKLIF", "SATIS").count(), 1)
        self.assertEqual(aktif_teklif_siparisler("SIPARIS", "SATIS").count(), 1)
        self.assertEqual(aktif_teklif_siparisler("TEKLIF", "ALIS").count(), 0)

    def test_guncelle_kalemleri_degistirir(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_guncelle, teklif_siparis_olustur
        stok2 = Stok.objects.create(kod="S9", ad="ÜRÜN GÜNCEL", kategori=self.kat, kdv=self.kdv,
                                    uretim_birimi=self.birim, fatura_birimi=self.birim,
                                    created_by=self.yon, updated_by=self.yon)
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            taslak_olarak_kaydet=True, kullanici=self.yon)
        eski_belge_no = ts.belge_no
        eski_kalem_pk = ts.kalemler.get().pk
        teklif_siparis_guncelle(
            ts, cari_id=self.cari.pk, tarih=datetime.date(2026, 7, 1),
            satirlar=[{"stok_id": stok2.pk, "miktar": "3", "birim_fiyat": "20"}],
            kullanici=self.yon)
        ts.refresh_from_db()
        self.assertEqual(ts.belge_no, eski_belge_no)               # belge no SABİT (düzenlemede değişmez)
        self.assertEqual(ts.tarih, datetime.date(2026, 7, 1))
        self.assertEqual(ts.genel_toplam, Decimal("72.00"))       # 3x20=60 + %20 KDV=12
        aktif = list(ts.kalemler.filter(silindi=False))
        self.assertEqual(len(aktif), 1)
        self.assertEqual(aktif[0].stok_id, stok2.pk)
        from core.models import TeklifSiparisKalem
        self.assertTrue(TeklifSiparisKalem.objects.get(pk=eski_kalem_pk).silindi)  # eski soft-delete
        # belge_tur/yon SABİT kalır
        self.assertEqual(ts.belge_tur, "TEKLIF")
        self.assertEqual(ts.yon, "SATIS")

    def test_iptal_edilmis_duzenlenemez(self):
        import datetime
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_siparis_guncelle,
                                                   teklif_siparis_iptal, teklif_siparis_olustur)
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="ALIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_siparis_iptal(ts, kullanici=self.yon)
        ts.refresh_from_db()
        self.assertTrue(ts.silindi)
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_guncelle(
                ts, cari_id=self.cari.pk, tarih=datetime.date(2026, 6, 28),
                satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
                kullanici=self.yon)

    def test_iptal_tekrar_cagrilinca_sessiz(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_iptal, teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_siparis_iptal(ts, kullanici=self.yon)
        teklif_siparis_iptal(ts, kullanici=self.yon)   # ikinci çağrı hata vermez
        ts.refresh_from_db()
        self.assertTrue(ts.silindi)

    def test_teklifi_proformaya_cevir_kalemler_kopyalanir(self):
        """SATIŞ yönünde artık doğrudan Sipariş'e değil Proforma'ya çevrilir (bkz.
        teklifi_siparise_cevir'in ALIŞ-only guard'ı) — zincir Teklif → Proforma → Sipariş."""
        import datetime
        from core.services.teklif_siparis import (teklif_siparis_olustur, teklif_kabul_et,
                                                   teklifi_proformaya_cevir)
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "4", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_kabul_et(t, kullanici=self.yon)
        proforma = teklifi_proformaya_cevir(t, tarih=datetime.date(2026, 7, 1), kullanici=self.yon)
        self.assertEqual(proforma.belge_tur, "PROFORMA")
        self.assertEqual(proforma.yon, "SATIS")
        self.assertEqual(proforma.durum, "TASLAK")                 # yeni belge kendi onayından geçer
        self.assertEqual(proforma.cari_id, self.cari.pk)
        self.assertEqual(proforma.para_birimi, t.para_birimi)
        self.assertEqual(proforma.kaynak_teklif_id, t.pk)
        self.assertEqual(proforma.tarih, datetime.date(2026, 7, 1))
        self.assertEqual(proforma.genel_toplam, t.genel_toplam)
        self.assertEqual(proforma.kalemler.count(), 1)
        k = proforma.kalemler.get()
        self.assertEqual(k.stok_id, self.stok.pk)
        self.assertEqual(k.miktar, Decimal("4"))
        self.assertEqual(k.birim_fiyat, Decimal("10"))
        # belge_no otomatik üretilir, teklifinkinden bağımsız kendi numarası olur
        self.assertNotEqual(proforma.belge_no, t.belge_no)
        self.assertTrue(proforma.belge_no.startswith("SSP-2026-"))

    def test_taslak_teklif_siparise_cevrilemez(self):
        import datetime
        from core.services.teklif_siparis import TeklifSiparisHatasi, teklif_siparis_olustur, teklifi_siparise_cevir
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        with self.assertRaises(TeklifSiparisHatasi):
            teklifi_siparise_cevir(t, tarih=datetime.date(2026, 6, 28), kullanici=self.yon)

    def test_iki_kez_cevrilemez(self):
        """Teklif bir kez siparişe çevrilir; ikinci çevirme denemesi (zaten dönüştürülmüş) reddedilir."""
        import datetime
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_siparis_olustur,
                                                   teklif_siparis_onayla, teklifi_siparise_cevir)
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_siparis_onayla(t, kullanici=self.yon)
        teklifi_siparise_cevir(t, tarih=datetime.date(2026, 6, 28), kullanici=self.yon)
        self.assertEqual(t.donusen_belgeler.filter(silindi=False).count(), 1)
        with self.assertRaises(TeklifSiparisHatasi):
            teklifi_siparise_cevir(t, tarih=datetime.date(2026, 6, 28), kullanici=self.yon)

    def test_siparis_cevrilemez(self):
        import datetime
        from core.models import Depo
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_siparis_olustur,
                                                   teklif_siparis_onayla, teklifi_siparise_cevir)
        Depo.objects.create(kod="D1", ad="ANA DEPO", created_by=self.yon, updated_by=self.yon)
        sip = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="ALIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        # onaylı olsa bile SIPARIS teklifi_siparise_cevir'e çevrilemez (yalnız TEKLİF çevrilir).
        teklif_siparis_onayla(sip, kullanici=self.yon)
        with self.assertRaises(TeklifSiparisHatasi):
            teklifi_siparise_cevir(sip, tarih=datetime.date(2026, 6, 28), kullanici=self.yon)

    def test_iptal_edilmis_teklif_cevrilemez(self):
        import datetime
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_siparis_iptal,
                                                   teklif_siparis_olustur, teklif_siparis_onayla,
                                                   teklifi_siparise_cevir)
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_siparis_onayla(t, kullanici=self.yon)
        teklif_siparis_iptal(t, kullanici=self.yon)
        with self.assertRaises(TeklifSiparisHatasi):
            teklifi_siparise_cevir(t, tarih=datetime.date(2026, 6, 28), kullanici=self.yon)


class TeklifSiparisDurumBelgeNoPdfTest(TestCase):
    """Durum akışı (Taslak→Onaylı) + otomatik (müteselsil) belge no + PDF çıktısı."""
    @classmethod
    def setUpTestData(cls):
        cls.yon = User.objects.create_superuser("tsdyon", password="x")
        cls.bos = User.objects.create_user("tsdbos", password="x")
        _hesap("120.03", "MÜŞTERİ D")
        cls.cari = Cari.objects.create(kod="C3", unvan="MÜŞTERİ D", muhasebe_kodu="120.03",
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.kat = Kategori.objects.create(kod="K3", ad="GENEL3", created_by=cls.yon,
                                          updated_by=cls.yon)
        cls.birim = Birim.objects.create(ad="ADET3", kisa_ad="AD3", ondalik=0)
        cls.stok = Stok.objects.create(kod="S5", ad="ÜRÜN D", kategori=cls.kat,
                                       uretim_birimi=cls.birim, fatura_birimi=cls.birim,
                                       created_by=cls.yon, updated_by=cls.yon)

    def _teklif(self, belge_tur="TEKLIF", yon="SATIS"):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        return teklif_siparis_olustur(
            belge_tur=belge_tur, yon=yon, cari_id=self.cari.pk,
            tarih=datetime.date(2026, 7, 19),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)

    def test_belge_no_otomatik_format_ve_artan_sira(self):
        t1 = self._teklif(belge_tur="TEKLIF", yon="SATIS")
        t2 = self._teklif(belge_tur="TEKLIF", yon="SATIS")
        self.assertTrue(t1.belge_no.startswith("SST-2026-"))
        self.assertEqual(t1.sira, 1)
        self.assertEqual(t2.sira, 2)
        self.assertNotEqual(t1.belge_no, t2.belge_no)

    def test_belge_no_tur_yon_bazinda_ayri_sayac(self):
        t = self._teklif(belge_tur="TEKLIF", yon="ALIS")
        s = self._teklif(belge_tur="SIPARIS", yon="ALIS")
        self.assertEqual(t.sira, 1)
        self.assertEqual(s.sira, 1)                                # ayrı sayaç, ikisi de 1'den başlar
        self.assertTrue(t.belge_no.startswith("SAT-"))
        self.assertTrue(s.belge_no.startswith("SAS-"))

    def test_onayla_servis_idempotent(self):
        # Satış Teklifi artık bu generic onayla/geri_al mekanizmasını KULLANMAZ (bkz.
        # teklif_gonder/teklif_kabul_et); burada hâlâ TASLAK/ONAYLI akışını kullanan bir
        # belge türüyle (Satış Siparişi) generic mekanizma test ediliyor.
        from core.services.teklif_siparis import teklif_siparis_onayla
        t = self._teklif(belge_tur="SIPARIS", yon="SATIS")
        teklif_siparis_onayla(t, kullanici=self.yon)
        t.refresh_from_db()
        self.assertEqual(t.durum, "ONAYLI")
        teklif_siparis_onayla(t, kullanici=self.yon)                # idempotent
        t.refresh_from_db()
        self.assertEqual(t.durum, "ONAYLI")

    def test_onayla_satis_teklifinde_reddedilir(self):
        """Satış Teklifi (TEKLIF+SATIS) artık ONAYLI durumunu hiç kullanmaz — generic
        onayla çağrılırsa (ör. eski entegrasyon/URL) net bir hatayla reddedilir."""
        from core.services.teklif_siparis import TeklifSiparisHatasi, teklif_siparis_onayla
        t = self._teklif()
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_onayla(t, kullanici=self.yon)

    def test_onayla_iptal_edilmis_hata(self):
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_siparis_iptal,
                                                   teklif_siparis_onayla)
        t = self._teklif(belge_tur="SIPARIS", yon="SATIS")
        teklif_siparis_iptal(t, kullanici=self.yon)
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_onayla(t, kullanici=self.yon)

    def test_onayi_geri_al_servis_idempotent(self):
        from core.services.teklif_siparis import teklif_siparis_onayi_geri_al, teklif_siparis_onayla
        t = self._teklif(belge_tur="SIPARIS", yon="SATIS")
        teklif_siparis_onayla(t, kullanici=self.yon)
        teklif_siparis_onayi_geri_al(t, kullanici=self.yon)
        t.refresh_from_db()
        self.assertEqual(t.durum, "TASLAK")
        teklif_siparis_onayi_geri_al(t, kullanici=self.yon)         # idempotent
        t.refresh_from_db()
        self.assertEqual(t.durum, "TASLAK")

    def test_onayi_geri_al_donusturulmus_engellenir(self):
        """Proforma → Sipariş'e dönüştükten sonra proformanın onayı geri alınamaz (generic
        mekanizma — Satış Teklifi'nin kendi zincirinde aynı korumayı teklif_iptal_et sağlar,
        bkz. test_teklif_iptal_donusturulmus_engellenir)."""
        import datetime
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_siparis_onayi_geri_al,
                                                   teklif_siparis_onayla, proformayi_siparise_cevir)
        p = self._teklif(belge_tur="PROFORMA", yon="SATIS")
        teklif_siparis_onayla(p, kullanici=self.yon)
        proformayi_siparise_cevir(p, tarih=datetime.date(2026, 7, 19), kullanici=self.yon)
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_onayi_geri_al(p, kullanici=self.yon)

    def test_teklif_iptal_donusturulmus_engellenir(self):
        """Satış Teklifi'nin kendi zinciri: Kabul edilip Proformaya çevrilen teklif artık
        iptal edilemez (bkz. _donusum_hedefi_manuel, teklif_iptal_et)."""
        import datetime
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_iptal_et,
                                                   teklif_kabul_et, teklifi_proformaya_cevir)
        t = self._teklif()
        teklif_kabul_et(t, kullanici=self.yon)
        teklifi_proformaya_cevir(t, tarih=datetime.date(2026, 7, 19), kullanici=self.yon)
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_iptal_et(t, kullanici=self.yon)

    def test_onayli_belge_duzenlenemez(self):
        import datetime
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_siparis_guncelle,
                                                   teklif_siparis_onayla)
        t = self._teklif(belge_tur="SIPARIS", yon="SATIS")
        teklif_siparis_onayla(t, kullanici=self.yon)
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_guncelle(
                t, cari_id=self.cari.pk, tarih=datetime.date(2026, 7, 19),
                satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
                kullanici=self.yon)

    def test_view_onayla_ve_geri_al_buton_gorunurlugu(self):
        """Generic onayla/geri_al buton görünürlüğü — hâlâ TASLAK/ONAYLI kullanan bir belge
        türüyle (Satış Siparişi). Satış Teklifi'nin kendi Gönder/Kabul/Red/İptal buton
        görünürlüğü ayrı test ediliyor (bkz. test_view_teklif_gonder_kabul_red_iptal_
        buton_gorunurlugu)."""
        self.client.force_login(self.yon)
        t = self._teklif(belge_tur="SIPARIS", yon="SATIS")
        d0 = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertContains(d0, reverse("core:teklif_siparis_onayla", args=[t.pk]))
        self.assertContains(d0, "Taslak")
        self.assertContains(d0, reverse("core:teklif_siparis_duzenle", args=[t.pk]))
        r = self.client.post(reverse("core:teklif_siparis_onayla", args=[t.pk]))
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.durum, "ONAYLI")
        d1 = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertContains(d1, reverse("core:teklif_siparis_onayi_geri_al", args=[t.pk]))
        self.assertContains(d1, "Onaylı")
        self.assertNotContains(d1, reverse("core:teklif_siparis_duzenle", args=[t.pk]))
        r2 = self.client.post(reverse("core:teklif_siparis_onayi_geri_al", args=[t.pk]))
        self.assertRedirects(r2, reverse("core:teklif_siparis_detay", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.durum, "TASLAK")

    def test_view_teklif_gonder_kabul_red_iptal_buton_gorunurlugu(self):
        """Satış Teklifi'nin kendi durum akışı: Taslak->Gönder->Gönderildi->Kabul/Red/İptal."""
        from core.services.teklif_siparis import teklif_siparis_olustur
        self.client.force_login(self.yon)
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=__import__("datetime").date(2026, 7, 19),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            taslak_olarak_kaydet=True, kullanici=self.yon)
        d0 = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertContains(d0, "Taslak")
        self.assertContains(d0, reverse("core:teklif_gonder", args=[t.pk]))
        self.assertContains(d0, reverse("core:satis_teklif_duzenle", args=[t.pk]))
        r = self.client.post(reverse("core:teklif_gonder", args=[t.pk]))
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.durum, "GONDERILDI")
        d1 = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertContains(d1, "Gönderildi")
        self.assertContains(d1, reverse("core:teklif_kabul", args=[t.pk]))
        self.assertContains(d1, reverse("core:teklif_red", args=[t.pk]))
        self.assertNotContains(d1, reverse("core:satis_teklif_duzenle", args=[t.pk]))
        r2 = self.client.post(reverse("core:teklif_kabul", args=[t.pk]))
        self.assertRedirects(r2, reverse("core:teklif_siparis_detay", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.durum, "KABUL")
        d2 = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertContains(d2, "Kabul Edildi")
        self.assertContains(d2, reverse("core:teklif_proformaya_cevir", args=[t.pk]))

    def test_duzelt_gonderilmis_teklifi_taslaga_alir_ve_yeniden_gonderilir(self):
        from core.services.teklif_siparis import teklif_gonder
        self.client.force_login(self.yon)
        t = self._teklif()                                                                       # varsayılan: GONDERILDI
        belge_no = t.belge_no
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertContains(d, reverse("core:teklif_duzelt", args=[t.pk]))                       # Gönderildi iken "Düzelt" var
        self.assertEqual(self.client.get(reverse("core:teklif_duzelt", args=[t.pk])).status_code, 302)
        t.refresh_from_db()
        self.assertEqual(t.durum, "GONDERILDI")                                                  # GET durum değiştirmez
        r = self.client.post(reverse("core:teklif_duzelt", args=[t.pk]))
        self.assertRedirects(r, reverse("core:satis_teklif_duzenle", args=[t.pk]))               # doğrudan düzenleme ekranına
        t.refresh_from_db()
        self.assertEqual((t.durum, t.belge_no, t.updated_by), ("TASLAK", belge_no, self.yon))
        self.assertContains(self.client.get(reverse("core:satis_teklif_duzenle", args=[t.pk])), "Satış Teklifi")
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertNotContains(d, reverse("core:teklif_duzelt", args=[t.pk]))                    # taslakta "Düzelt" yok, "Düzenle" var
        self.assertContains(d, reverse("core:satis_teklif_duzenle", args=[t.pk]))
        teklif_gonder(t, kullanici=self.yon)
        t.refresh_from_db()
        self.assertEqual(t.durum, "GONDERILDI")

    def test_duzelt_kabul_red_ve_donusmus_teklifte_reddedilir(self):
        from core.services.teklif_siparis import (TeklifSiparisHatasi, teklif_duzeltmeye_ac, teklif_kabul_et, teklifi_proformaya_cevir)
        import datetime
        t = self._teklif()
        teklif_kabul_et(t, kullanici=self.yon)
        with self.assertRaises(TeklifSiparisHatasi):                                             # kabul edilmiş teklif düzeltilemez
            teklif_duzeltmeye_ac(t, kullanici=self.yon)
        teklifi_proformaya_cevir(t, tarih=datetime.date(2026, 7, 20), kullanici=self.yon)
        t.durum = "GONDERILDI"                                                                   # (zorla) proformaya dönüşmüşse yine de reddedilir
        t.save(update_fields=["durum"])
        with self.assertRaisesMessage(TeklifSiparisHatasi, "proformaya dönüştürülmüş"):
            teklif_duzeltmeye_ac(t, kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.post(reverse("core:teklif_duzelt", args=[t.pk]), follow=True)
        self.assertContains(r, "proformaya dönüştürülmüş")
        t.refresh_from_db()
        self.assertEqual(t.durum, "GONDERILDI")

    def test_duzelt_alis_teklifi_ve_siparis_icin_gecersiz(self):
        from core.services.teklif_siparis import TeklifSiparisHatasi, teklif_duzeltmeye_ac
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_duzeltmeye_ac(self._teklif(yon="ALIS"), kullanici=self.yon)

    def test_duzelt_suresi_dolmus_teklifte_calisir(self):
        from core.services.teklif_siparis import teklif_duzeltmeye_ac
        t = self._teklif()
        t.durum = "SURESI_DOLDU"
        t.save(update_fields=["durum"])
        self.assertEqual(teklif_duzeltmeye_ac(t, kullanici=self.yon).durum, "TASLAK")

    def test_pdf_alici_kutusu_uzun_unvan_ve_adreste_tasmaz(self):
        """Satış teklif/proforma/sipariş PDF'inde uzun alıcı unvanı + adresi kutunun dışına taşıp alttaki SATICI kutusunun üstüne binmemeli
        (iç içe flex satır>sütun kutu yüksekliğini eksik hesaplıyordu). WeasyPrint düzen ağacında her kutunun içeriği kutu sınırları içinde olmalı."""
        from unittest import mock

        from django.template.loader import render_to_string as gercek
        from weasyprint import HTML

        def kutular(kutu, sonuc):
            cls = (getattr(kutu, "element", None).get("class") if getattr(kutu, "element", None) is not None else None) or ""
            if "kutu" in cls.split() and "taraf" in cls.split():
                def en_alt(b, m):
                    for c in getattr(b, "children", []) or []:
                        if hasattr(c, "position_y") and getattr(c, "height", None) is not None:
                            m[0] = max(m[0], c.position_y + c.margin_top + c.height)
                        en_alt(c, m)
                    return m[0]
                sonuc.append((kutu.position_y + kutu.margin_height() - kutu.margin_top, en_alt(kutu, [0])))
            for c in getattr(kutu, "children", []) or []:
                kutular(c, sonuc)
            return sonuc

        adres = "KÜÇÜKBAKKALKÖY MAH. DUDULLU CAD. BRANDİUM R3 BLOK NO:23-25 KAT:23 İÇ KAPI NO:157 ATAŞEHİR İSTANBUL"
        Cari.objects.filter(pk=self.cari.pk).update(unvan="REM MARKET ÜRÜNLERİ ÜRETİM VE PAZ. TİC. LTD. ŞTİ.", adres=adres)
        self.client.force_login(self.yon)
        for tur in ("TEKLIF", "PROFORMA", "SIPARIS"):
            t = self._teklif(belge_tur=tur)
            yakala = {}

            def sahte(ad, ctx=None, *a, **kw):
                h = gercek(ad, ctx, *a, **kw)
                if ad.endswith("_pdf.html") and "satis_" in ad:
                    yakala["html"] = h
                return h
            with mock.patch("core.views.render_to_string", side_effect=sahte):
                r = self.client.get(reverse("core:teklif_siparis_pdf", args=[t.pk]))
            self.assertEqual(r.status_code, 200, tur)
            self.assertIn("html", yakala, tur)
            olculer = kutular(HTML(string=yakala["html"]).render().pages[0]._page_box, [])
            self.assertEqual(len(olculer), 2, tur)                                             # ALICI + SATICI kutuları
            for kutu_alt, icerik_alt in olculer:
                self.assertLessEqual(icerik_alt, kutu_alt + 0.5, f"{tur}: içerik kutudan taşıyor")

    def test_view_teklif_red_nedeni_kaydedilir(self):
        from core.services.teklif_siparis import teklif_siparis_olustur
        self.client.force_login(self.yon)
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=__import__("datetime").date(2026, 7, 19),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        r = self.client.post(reverse("core:teklif_red", args=[t.pk]),
                             {"red_nedeni": "Fiyat çok yüksek bulundu."})
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.durum, "RED")
        self.assertEqual(t.red_nedeni, "Fiyat çok yüksek bulundu.")
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertContains(d, "Fiyat çok yüksek bulundu.")

    def test_view_onayli_duzenleme_post_reddedilir(self):
        # t zaten varsayılan olarak GONDERILDI başlar (onayla çağrısına gerek yok) —
        # Satış Teklifi yalnız TASLAK iken düzenlenebilir.
        t = self._teklif()
        self.client.force_login(self.yon)
        # t belge_tur=TEKLIF/yon=SATIS -> düzenleme artık bağımsız satis_teklif_duzenle
        # ekranından yapılır; formun stok alanı yalnız satis_urunu=True kabul eder.
        satis_stok = Stok.objects.create(
            kod="S5S", ad="ÜRÜN D SATIŞ", kategori=self.kat, uretim_birimi=self.birim,
            fatura_birimi=self.birim, satis_urunu=True,
            created_by=self.yon, updated_by=self.yon)
        r = self.client.post(reverse("core:satis_teklif_duzenle", args=[t.pk]), {
            "cari": self.cari.pk, "tarih": "2026-07-19", "para_birimi": "TRY",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": satis_stok.pk, "form-0-dahil": "on",
            "form-0-iskonto_yuzdesi": "0", "form-0-birim_fiyat": "9",
        })
        self.assertEqual(r.status_code, 200)                       # redirect değil; form hatalı geri döner
        self.assertContains(r, "Yalnız taslak durumundaki teklif düzenlenebilir")
        t.refresh_from_db()
        self.assertEqual(t.kalemler.filter(silindi=False).first().miktar, Decimal("1"))  # değişmedi

    def test_pdf_gercek_pdf_uretir(self):
        t = self._teklif()
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:teklif_siparis_pdf", args=[t.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertEqual(r.content[:5], b"%PDF-")

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_pdf_satis_urunu_teknik_ozellikleri_ve_gorseli_iceriyor(self):
        import io

        import datetime

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        from core.services.teklif_siparis import teklif_siparis_olustur

        buf = io.BytesIO()
        Image.new("RGB", (40, 40), (200, 30, 30)).save(buf, "PNG")
        gorselli = Stok.objects.create(
            kod="S6", ad="MERDİVEN X", kategori=self.kat, uretim_birimi=self.birim,
            fatura_birimi=self.birim, satis_urunu=True, model_kodu="A21",
            basamak_sayisi=3, yukseklik=Decimal("120.5"), agirlik=Decimal("8.20"),
            gorsel=SimpleUploadedFile("x.png", buf.getvalue(), content_type="image/png"),
            created_by=self.yon, updated_by=self.yon)
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 7, 19),
            satirlar=[{"stok_id": gorselli.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content[:5], b"%PDF-")

    def test_pdf_yetkisiz_403(self):
        t = self._teklif()
        self.client.force_login(self.bos)
        self.assertEqual(
            self.client.get(reverse("core:teklif_siparis_pdf", args=[t.pk])).status_code, 403)


class TeklifSiparisViewTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        from core.models import Depo
        cls.yon = User.objects.create_superuser("tsvyon", password="x")
        cls.bos = User.objects.create_user("tsvbos", password="x")
        _hesap("120.02", "MÜŞTERİ B")
        cls.cari = Cari.objects.create(kod="C2", unvan="MÜŞTERİ B", muhasebe_kodu="120.02",
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.kat = Kategori.objects.create(kod="K2", ad="GENEL2", created_by=cls.yon,
                                          updated_by=cls.yon)
        cls.kdv = KdvOrani.objects.create(oran=Decimal("18"), aciklama="Genel2",
                                          created_by=cls.yon, updated_by=cls.yon)
        cls.birim = Birim.objects.create(ad="ADET", kisa_ad="AD", ondalik=0)
        cls.stok = Stok.objects.create(kod="S3", ad="ÜRÜN C", kategori=cls.kat, kdv=cls.kdv,
                                       uretim_birimi=cls.birim, fatura_birimi=cls.birim,
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.depo = Depo.objects.create(kod="DV1", ad="VIEW TEST DEPO",
                                       created_by=cls.yon, updated_by=cls.yon)

    def test_liste_ekranlari_200(self):
        self.client.force_login(self.yon)
        for ad in EKRANLAR:
            self.assertEqual(self.client.get(reverse("core:" + ad)).status_code, 200)

    def test_liste_durum_sekme_sayaci_kalem_sayisindan_etkilenmez(self):
        """Regresyon: durum sekmelerindeki sayaç (Tümü/Taslak/Onaylı), teklifin kaç kalemi
        olduğuna bakmaksızın gerçek BELGE sayısını göstermeli — kalem_sayisi/donustu JOIN'i
        eklendikten SONRA sayılırsa her teklif kendi kalem sayısı kadar tekrar sayılır (ör.
        1 teklif × 3 kalem -> yanlışlıkla '3' görünür)."""
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        stoklar = [Stok.objects.create(
            kod=f"SREG{i}", ad=f"ÇOK KALEM ÜRÜN {i}", kategori=self.kat, kdv=self.kdv,
            uretim_birimi=self.birim, fatura_birimi=self.birim,
            created_by=self.yon, updated_by=self.yon) for i in range(3)]
        teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": s.pk, "miktar": "1", "birim_fiyat": "10"} for s in stoklar],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satis_teklifleri"))
        self.assertContains(r, "Tümü <span class=\"n\">1</span>")
        self.assertContains(r, "Gönderildi <span class=\"n\">1</span>")
        self.assertContains(r, "1 kayıt.")

    def test_yetkisiz_403(self):
        self.client.force_login(self.bos)
        for ad in EKRANLAR:
            self.assertEqual(self.client.get(reverse("core:" + ad)).status_code, 403)
            self.assertEqual(
                self.client.get(reverse("core:" + EKLE_URL[ad])).status_code, 403)

    def test_detay_ve_pdf_tevkifat_ve_toplam_miktar_gosterir(self):
        import datetime
        from core.models import TevkifatOrani
        from core.services.teklif_siparis import teklif_siparis_olustur
        tevkifat = TevkifatOrani.objects.create(kod="9/10", pay=9, payda=10,
                                                created_by=self.yon, updated_by=self.yon)
        stok_tev = Stok.objects.create(kod="S7", ad="ÜRÜN TEVKİFAT GÖRÜNÜM", kategori=self.kat,
                                       kdv=self.kdv, tevkifat=tevkifat,
                                       uretim_birimi=self.birim, fatura_birimi=self.birim,
                                       created_by=self.yon, updated_by=self.yon)
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": stok_tev.pk, "miktar": "2", "birim_fiyat": "100"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertContains(d, "9/10")
        self.assertContains(d, "Tevkifat (−)")
        self.assertContains(d, "Ödenecek")
        self.assertContains(d, "Toplam miktar")
        self.assertContains(d, "AD")
        pdf = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]))
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf["Content-Type"], "application/pdf")

    def test_alis_yonunde_dropdown_sadece_ad_meta_tedarikci_adi_detay_pdf_tedarikci_adi(self):
        """Satınalma (ALIŞ) stok seçim formunda (akıllı-seç) görünen etiket YALNIZ dahili
        ad olmalı — kod ve tedarikçi ürün adı satırda görünmez (bkz. forms.py'deki ALIŞ
        dalı: ``lambda o: o.ad``); tedarikçi ürün adı bunun yerine stok_meta JSON'ında
        taşınır ve seçim sonrası alan altında JS ile gösterilir (bkz. views._stok_meta,
        teklif_siparis_ekle.html tedarikciGuncelle). Kaydedilen belgenin detay/PDF
        görünümünde ise yine yalnız tedarikçinin bildiği isim (bkz. Stok.ad_satinalma)."""
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        stok_ted = Stok.objects.create(
            kod="S8", ad="DAHİLİ İMALAT ADI", tedarikci_adi="Supplier Catalog Name",
            kategori=self.kat, kdv=self.kdv,
            uretim_birimi=self.birim, fatura_birimi=self.birim,
            created_by=self.yon, updated_by=self.yon)
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="ALIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": stok_ted.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        e = self.client.get(reverse("core:teklif_siparis_duzenle", args=[ts.pk]))
        self.assertContains(e, "DAHİLİ İMALAT ADI")
        self.assertNotContains(e, "S8  DAHİLİ İMALAT ADI")   # kod artık etikette yok
        self.assertContains(e, '"tedarikciAdi": "Supplier Catalog Name"')  # stok_meta JSON'ında var
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertContains(d, "Supplier Catalog Name")
        self.assertNotContains(d, "DAHİLİ İMALAT ADI")
        pdf = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]))
        self.assertEqual(pdf.status_code, 200)

    def test_satis_yonunde_dahili_ad_gosterilir_tedarikci_adi_degil(self):
        """Regresyon: satış tarafı (Satış Siparişi de aynı paylaşımlı ekranı/meta'yı
        kullanıyor) bu özellikten hiç etkilenmemeli — ne dropdown etikette ne stok_meta
        JSON'ında tedarikçi ürün adı geçmemeli."""
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        stok_ted = Stok.objects.create(
            kod="S9", ad="DAHİLİ İMALAT ADI 2", tedarikci_adi="Supplier Catalog Name 2",
            kategori=self.kat, kdv=self.kdv,
            uretim_birimi=self.birim, fatura_birimi=self.birim,
            created_by=self.yon, updated_by=self.yon)
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": stok_ted.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        e = self.client.get(reverse("core:teklif_siparis_duzenle", args=[ts.pk]))
        self.assertContains(e, "S9  DAHİLİ İMALAT ADI 2")   # satış tarafında kod hâlâ görünür
        self.assertNotContains(e, "Supplier Catalog Name 2")
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertContains(d, "DAHİLİ İMALAT ADI 2")
        self.assertNotContains(d, "Supplier Catalog Name 2")

    def test_birim_fiyat_4_basamak_yazilir_ve_gosterilir(self):
        """Birim fiyat 4 ondalık basamağa kadar hem forma yazılabilmeli hem de detay/PDF
        görünümünde tam olarak gösterilmeli (2 basamağa yuvarlanıp kaybolmamalı)."""
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="ALIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "45,6789"}],
            kullanici=self.yon)
        k = ts.kalemler.get()
        self.assertEqual(k.birim_fiyat, Decimal("45.6789"))
        self.client.force_login(self.yon)
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertContains(d, "45,6789")
        e = self.client.get(reverse("core:teklif_siparis_duzenle", args=[ts.pk]))
        self.assertContains(e, "45,6789")                  # düzenleme formunda kaybolmuyor
        pdf = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]))
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf["Content-Type"], "application/pdf")

    def test_ekle_formunda_stok_meta_cevirici_ve_birimler(self):
        """Kalem satırındaki 'Üretim Miktarı' JS'i stok_meta context'ine bağlı: her stok
        için KDV oranı + çevirici + üretim/fatura birim kısa adı gelmeli."""
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satinalma_teklif_ekle"))
        self.assertEqual(r.status_code, 200)
        meta = r.context["stok_meta"][str(self.stok.pk)]
        self.assertEqual(meta["cevirici"], float(self.stok.cevirici))
        self.assertEqual(meta["uretim"], self.stok.uretim_birimi.kisa_ad)
        self.assertEqual(meta["fatura"], self.stok.fatura_birimi.kisa_ad)
        self.assertIsNone(meta["alisFiyati"])                # bu stokta alış fiyatı yok
        self.assertContains(r, "Üretim Miktarı")
        self.assertContains(r, "uretim-miktar-yardimci")

    def test_ekle_formunda_stok_meta_alis_fiyati(self):
        """Stokta alış fiyatı varsa stok_meta'ya gelmeli (JS bunu Birim Fiyat'a önerir)."""
        stok_af = Stok.objects.create(
            kod="S8", ad="ÜRÜN ALIŞ FİYATLI", kategori=self.kat, kdv=self.kdv,
            uretim_birimi=self.birim, fatura_birimi=self.birim,
            alis_fiyati=Decimal("45.6789"), alis_fiyati_pb="USD",
            created_by=self.yon, updated_by=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satinalma_teklif_ekle"))
        meta = r.context["stok_meta"][str(stok_af.pk)]
        self.assertEqual(meta["alisFiyati"], 45.6789)
        self.assertEqual(meta["alisFiyatiPb"], "USD")
        self.assertContains(r, "birim-fiyat-etiket")

    def test_her_4_ekranda_olustur_ve_detay(self):
        from core.models import TeklifSiparis
        self.client.force_login(self.yon)
        # satis_teklifleri (TEKLIF/SATIS) burada YOK — artık bağımsız bir ekranı var
        # (satis_teklif_ekle, miktar sormaz), bkz. test_satis_teklif.py.
        kombinasyonlar = [
            ("satinalma_teklifleri", "TEKLIF", "ALIS"),
            ("satinalma_siparisleri", "SIPARIS", "ALIS"),
            ("satis_siparisleri", "SIPARIS", "SATIS"),
        ]
        for ekran, belge_tur, yon in kombinasyonlar:
            ekle_ad = EKLE_URL[ekran]
            self.assertEqual(self.client.get(reverse("core:" + ekle_ad)).status_code, 200)
            r = self.client.post(reverse("core:" + ekle_ad), {
                "cari": self.cari.pk, "tarih": "2026-06-28", "para_birimi": "TRY",
                "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
                "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
                "form-0-stok": self.stok.pk, "form-0-miktar": "2", "form-0-birim_fiyat": "100",
            })
            ts = TeklifSiparis.objects.filter(belge_tur=belge_tur, yon=yon).latest("id")
            self.assertEqual(ts.durum, "TASLAK")
            self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[ts.pk]))
            d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
            self.assertEqual(d.status_code, 200)
            self.assertContains(d, "ÜRÜN C")
            self.assertContains(d, "236,00")                     # 200 + %18 KDV=36
            rl = self.client.get(reverse("core:" + ekran))
            self.assertContains(rl, reverse("core:teklif_siparis_detay", args=[ts.pk]))

    def test_irsaliye_ekle_formunda_uretim_miktar_kaydedilir_ve_kullanilir(self):
        """Formdan gönderilen Üretim Miktarı (gerçek BOY adedi), İrsaliye onayında
        miktar/cevirici yerine kullanılmalı (bkz. SatinalmaZinciriTest'teki servis testi —
        burada tüm HTTP+form+servis zincirinin uçtan uca çalıştığı doğrulanıyor)."""
        from core.models import StokHareket, TeklifSiparis
        from core.services.teklif_siparis import teklif_siparis_onayla
        cevirici_stok = Stok.objects.create(
            kod="S9U", ad="ÇEVİRİCİLİ VIEW ÜRÜN", kategori=self.kat, kdv=self.kdv,
            uretim_birimi=self.birim, fatura_birimi=self.birim, cevirici=Decimal("3.8520"),
            created_by=self.yon, updated_by=self.yon)
        self.client.force_login(self.yon)
        r = self.client.post(reverse("core:satinalma_irsaliye_ekle"), {
            "cari": self.cari.pk, "tarih": "2026-06-28", "para_birimi": "TRY",
            "depo": self.depo.pk, "irsaliye_no": "",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": cevirici_stok.pk, "form-0-miktar": "3974.200",
            "form-0-birim_fiyat": "5.15", "form-0-uretim_miktar": "1078",
        })
        irsaliye = TeklifSiparis.objects.get(belge_tur="IRSALIYE", cari=self.cari,
                                             kalemler__stok=cevirici_stok)
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[irsaliye.pk]))
        kalem = irsaliye.kalemler.get(silindi=False)
        self.assertEqual(kalem.uretim_miktar, Decimal("1078"))
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)
        hareket = StokHareket.objects.get(stok=cevirici_stok)
        self.assertEqual(hareket.miktar, Decimal("1078.000"))

    def test_irsaliye_ekle_formunda_negatif_uretim_miktar_reddedilir(self):
        self.client.force_login(self.yon)
        r = self.client.post(reverse("core:satinalma_irsaliye_ekle"), {
            "cari": self.cari.pk, "tarih": "2026-06-28", "para_birimi": "TRY",
            "depo": self.depo.pk, "irsaliye_no": "",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.stok.pk, "form-0-miktar": "10",
            "form-0-birim_fiyat": "5", "form-0-uretim_miktar": "-3",
        })
        self.assertEqual(r.status_code, 200)   # forma geri döner, kaydetmez
        self.assertContains(r, "Üretim miktarı girildiyse sıfırdan büyük olmalı")

    def test_liste_arama_cari_ve_belge_no(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)   # belge_no oluşturulurken hemen üretilir (durumdan bağımsız)
        self.client.force_login(self.yon)
        r_cari = self.client.get(reverse("core:satis_teklifleri"), {"ara": "müşteri b"})
        self.assertContains(r_cari, ts.belge_no)
        r_belge = self.client.get(reverse("core:satis_teklifleri"), {"ara": ts.belge_no})
        self.assertContains(r_belge, ts.belge_no)
        r_yok = self.client.get(reverse("core:satis_teklifleri"), {"ara": "olmayan-xyz"})
        self.assertNotContains(r_yok, ts.belge_no)
        self.assertContains(r_yok, "eşleşen kayıt yok")

    def test_liste_en_yeni_tarih_en_ustte(self):
        """Regresyon: annotate(Count(...)) model Meta.ordering'i (-tarih,-id) sessizce
        sıfırlıyordu — liste eski->yeni (fiilen sırasız) görünüyordu. _ts_liste artık
        açıkça order_by('-tarih','-id') uyguluyor."""
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        eski = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 1),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        yeni = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satis_teklifleri"))
        self.assertLess(r.content.index(yeni.belge_no.encode()),
                        r.content.index(eski.belge_no.encode()))

    def test_liste_tutar_sutunu_yok(self):
        """Kullanıcı isteği: tutar listede gösterilmesin (yalnız detay/PDF'te)."""
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "2", "birim_fiyat": "100"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satis_teklifleri"))
        self.assertNotContains(r, "Tutar")
        self.assertNotContains(r, "200,00")

    def test_liste_tarihte_gecerlilik_uyarisi_yok_sade_gorunur(self):
        """Kullanıcı isteği: tarih altında 'X gün kaldı' gibi ek bilgi olmasın, yalnız
        teklifin verildiği tarih görünsün."""
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            gecerlilik_teslim_tarihi=datetime.date(2026, 6, 20),  # geçmiş -> eskiden "süresi doldu" yazardı
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satis_teklifleri"))
        self.assertContains(r, "28.06.2026")
        self.assertNotContains(r, "süresi doldu")
        self.assertNotContains(r, "gün kaldı")

    def test_liste_ulke_sutunu_gosterir(self):
        from core.models import Ulke
        from core.services.teklif_siparis import teklif_siparis_olustur
        ulke = Ulke.objects.create(kod="DE", ad="ALMANYA")
        KdvOrani.objects.create(oran=Decimal("0"), aciklama="%00 KDV")      # yurt dışı satış belgesi ihracat (KDV %0) varsayılanıyla açılır
        self.cari.ulke = ulke
        self.cari.save(update_fields=["ulke"])
        teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=__import__("datetime").date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satis_teklifleri"))
        self.assertContains(r, "Ülke")
        self.assertContains(r, "ALMANYA")

    def test_liste_sutun_sirasi_belge_no_tarih_cari_ulke_durum(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satis_teklifleri"))
        html = r.content.decode("utf-8")
        baslik_sirasi = [html.index(">Belge No<"), html.index(">Tarih<"),
                         html.index(">Cari<"), html.index(">Ülke<"), html.index(">Durum<")]
        self.assertEqual(baslik_sirasi, sorted(baslik_sirasi))

    def test_liste_aday_musteri_satirinda_alt_etiket_yok(self):
        """Kullanıcı isteği: Cari isminin altında 'Aday Müşteri' alt yazısı görünmesin."""
        from core.models import AdayMusteri, AdayAsamaTanim, AdayTipTanim
        from core.tests.aday_yardimci import varsayilan_kaynak_id
        from core.services.aday import aday_musteri_olustur
        from core.services.teklif_siparis import teklif_siparis_olustur
        aday = aday_musteri_olustur(
            unvan="LISTE ADAY TEST", para_birimi="TRY",
            tip_id=AdayTipTanim.objects.get(sistem_kodu="ADAY").pk,
            asama_id=AdayAsamaTanim.objects.get(sistem_kodu="YENI").pk,
            kategori_id=varsayilan_kaynak_id(), kullanici=self.yon)
        teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", aday_musteri_id=aday.pk,
            tarih=__import__("datetime").date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satis_teklifleri"))
        self.assertContains(r, "LISTE ADAY TEST")
        # "Aday Müşteri" tek başına sidebar menüsündeki "Aday Müşteriler" linkinin İÇİNDE de
        # geçtiği için alt dize kontrolü yanlış pozitif verir — eski alt-etiket div'inin
        # artık hiç üretilmediğini doğrudan kontrol ediyoruz.
        self.assertNotContains(r, '<div class="alt">Aday Müşteri</div>')

    def test_liste_ulke_filtresi_calisir(self):
        import datetime
        from core.models import Ulke
        from core.services.teklif_siparis import teklif_siparis_olustur
        de = Ulke.objects.create(kod="DE", ad="ALMANYA")
        fr = Ulke.objects.create(kod="FR", ad="FRANSA")
        KdvOrani.objects.create(oran=Decimal("0"), aciklama="%00 KDV")      # yurt dışı satış belgesi ihracat (KDV %0) varsayılanıyla açılır
        _hesap("120.09", "FRANSIZ MÜŞTERİ HESABI")
        cari2 = Cari.objects.create(kod="C-ULKE2", unvan="FRANSIZ MÜŞTERİ",
                                    muhasebe_kodu="120.09", ulke=fr,
                                    created_by=self.yon, updated_by=self.yon)
        self.cari.ulke = de
        self.cari.save(update_fields=["ulke"])
        t_de = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk, tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        t_fr = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=cari2.pk, tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satis_teklifleri"), {"ulke": de.pk})
        self.assertContains(r, t_de.belge_no)
        self.assertNotContains(r, t_fr.belge_no)

    def test_bos_kalemle_kaydedilmez(self):
        self.client.force_login(self.yon)
        r = self.client.post(reverse("core:satis_teklif_ekle"), {
            "cari": self.cari.pk, "tarih": "2026-06-28", "para_birimi": "TRY",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": "", "form-0-birim_fiyat": "",
        })
        self.assertEqual(r.status_code, 200)                     # hiçbir ürün dahil değil -> hata, kalır
        self.assertContains(r, "En az bir ürün teklife dahil edilmelidir")

    def test_menude_gorunur(self):
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:pano"))
        self.assertContains(r, "Satınalma")
        self.assertContains(r, "Satış")
        for ad in EKRANLAR:
            self.assertContains(r, reverse("core:" + ad))

    def test_duzenle_get_ve_post(self):
        from core.models import TeklifSiparis
        from core.services.teklif_siparis import teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.cari.pk,
            tarih=__import__("datetime").date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        eski_belge_no = ts.belge_no
        self.client.force_login(self.yon)
        g = self.client.get(reverse("core:teklif_siparis_duzenle", args=[ts.pk]))
        self.assertEqual(g.status_code, 200)
        r = self.client.post(reverse("core:teklif_siparis_duzenle", args=[ts.pk]), {
            "cari": self.cari.pk, "tarih": "2026-07-01", "para_birimi": "TRY",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.stok.pk, "form-0-miktar": "5", "form-0-birim_fiyat": "40",
        })
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[ts.pk]))
        ts = TeklifSiparis.objects.get(pk=ts.pk)
        self.assertEqual(ts.belge_no, eski_belge_no)                # belge no düzenlemede değişmez
        self.assertEqual(ts.kalemler.filter(silindi=False).count(), 1)
        self.assertEqual(ts.kalemler.filter(silindi=False).first().miktar, Decimal("5"))

    def test_iptal_view_detay_hala_gorunur_liste_kaybolur(self):
        from core.services.teklif_siparis import teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.cari.pk,
            tarih=__import__("datetime").date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        belge_no = ts.belge_no
        self.client.force_login(self.yon)
        r = self.client.post(reverse("core:teklif_siparis_iptal", args=[ts.pk]))
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[ts.pk]))
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertEqual(d.status_code, 200)                      # 404 değil — hâlâ görüntülenir
        self.assertContains(d, "iptal edilmiş")
        rl = self.client.get(reverse("core:satis_siparisleri"))
        self.assertNotContains(rl, belge_no)                       # listeden düşer

    def test_iptal_sonrasi_duzenle_404(self):
        from core.services.teklif_siparis import teklif_siparis_iptal, teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk,
            tarih=__import__("datetime").date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_siparis_iptal(ts, kullanici=self.yon)
        self.client.force_login(self.yon)
        self.assertEqual(
            self.client.get(reverse("core:teklif_siparis_duzenle", args=[ts.pk])).status_code, 404)

    def test_duzenle_iptal_yetkisiz_403(self):
        from core.services.teklif_siparis import teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk,
            tarih=__import__("datetime").date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.bos)
        self.assertEqual(
            self.client.get(reverse("core:teklif_siparis_duzenle", args=[ts.pk])).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("core:teklif_siparis_iptal", args=[ts.pk])).status_code, 403)

    def test_view_teklif_proformaya_cevir(self):
        """SATIŞ yönünde manuel dönüşüm artık Teklif→Proforma (Teklif→Sipariş direkt yolu
        kaldırıldı — bkz. teklifi_siparise_cevir'in ALIŞ-only guard'ı)."""
        import datetime
        from core.models import TeklifSiparis
        from core.services.teklif_siparis import teklif_siparis_olustur
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "2", "birim_fiyat": "100"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        # t zaten GONDERILDI başlar (varsayılan) — Kabul Edildi'ye geçmeden Proformaya
        # Çevir butonu görünmez.
        self.client.post(reverse("core:teklif_kabul", args=[t.pk]))
        d0 = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertContains(d0, reverse("core:teklif_proformaya_cevir", args=[t.pk]))
        r = self.client.post(reverse("core:teklif_proformaya_cevir", args=[t.pk]))
        proforma = TeklifSiparis.objects.get(kaynak_teklif=t)
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[proforma.pk]))
        self.assertEqual(proforma.belge_tur, "PROFORMA")
        self.assertEqual(proforma.kalemler.count(), 1)
        # teklif detayında artık "Proformaya Çevir" değil, dönüştüğü proformaya link var
        d1 = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertNotContains(d1, reverse("core:teklif_proformaya_cevir", args=[t.pk]))
        self.assertContains(d1, "Proforma taslağı var")            # hero rozeti (hedef henüz TASLAK — 2026-10-14)
        # liste sayfasında da aynı belge için rozet görünmeli
        rl = self.client.get(reverse("core:satis_teklifleri"))
        self.assertContains(rl, "Proforma taslağı var")
        self.assertContains(d1, reverse("core:teklif_siparis_detay", args=[proforma.pk]))
        # proforma detayında kaynak teklife link var
        d2 = self.client.get(reverse("core:teklif_siparis_detay", args=[proforma.pk]))
        self.assertContains(d2, "Kaynak Teklif")
        self.assertContains(d2, reverse("core:teklif_siparis_detay", args=[t.pk]))
        # tekrar dönüştürme denemesi hata mesajıyla teklife geri döner
        r2 = self.client.post(reverse("core:teklif_proformaya_cevir", args=[t.pk]))
        self.assertRedirects(r2, reverse("core:teklif_siparis_detay", args=[t.pk]))

    def test_view_proforma_siparise_cevir(self):
        """Proforma → Sipariş (ikinci aşama, gerçek cari'de sorunsuz çalışır)."""
        import datetime
        from core.models import TeklifSiparis
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        p = teklif_siparis_olustur(
            belge_tur="PROFORMA", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "2", "birim_fiyat": "100"}],
            kullanici=self.yon)
        teklif_siparis_onayla(p, kullanici=self.yon)
        self.client.force_login(self.yon)
        d0 = self.client.get(reverse("core:teklif_siparis_detay", args=[p.pk]))
        self.assertContains(d0, reverse("core:proforma_siparise_cevir", args=[p.pk]))
        r = self.client.post(reverse("core:proforma_siparise_cevir", args=[p.pk]))
        siparis = TeklifSiparis.objects.get(kaynak_proforma=p)
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[siparis.pk]))
        self.assertEqual(siparis.belge_tur, "SIPARIS")
        d1 = self.client.get(reverse("core:teklif_siparis_detay", args=[p.pk]))
        self.assertContains(d1, "Sipariş taslağı var")            # hedef sipariş henüz TASLAK
        d2 = self.client.get(reverse("core:teklif_siparis_detay", args=[siparis.pk]))
        self.assertContains(d2, "Kaynak Proforma")

    def test_donusmemis_onayli_teklifte_rozet_yok(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_kabul_et
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_kabul_et(t, kullanici=self.yon)
        self.client.force_login(self.yon)
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertNotContains(d, "Siparişe Dönüştü")

    def test_taslak_teklifte_donusturme_butonu_yok(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[t.pk]))
        self.assertNotContains(d, reverse("core:teklif_proformaya_cevir", args=[t.pk]))

    def test_siparis_donusturme_butonu_yok(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        sip = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[sip.pk]))
        self.assertNotContains(d, reverse("core:teklif_proformaya_cevir", args=[sip.pk]))
        self.assertNotContains(d, reverse("core:proforma_siparise_cevir", args=[sip.pk]))

    def test_donusum_yetkisiz_403(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        t = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.cari.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.bos)
        self.assertEqual(
            self.client.post(reverse("core:teklif_proformaya_cevir", args=[t.pk])).status_code, 403)


class TeklifSiparisFaturayaCevirTest(TestCase):
    """Sipariş→Fatura dönüşümü: Fatura ekle formunu (Fatura'nın kendi şablonu) sipariş
    verileriyle ön-doldurur; kullanıcı tip/depo seçip onaylar (tam otomatik değil)."""
    @classmethod
    def setUpTestData(cls):
        import datetime
        from decimal import Decimal
        from core.models import (Birim, FaturaTipi, Kategori, KategoriHesap, Kur)
        cls.yon = User.objects.create_superuser("tsfyon", password="x")
        cls.bos = User.objects.create_user("tsfbos", password="x")
        Kur.objects.create(tarih=datetime.date(2026, 6, 28), usd_alis=Decimal("40"))
        _hesap("153.10", "ALÜMİNYUM MAL")
        _hesap("191", "İNDİRİLECEK KDV")
        _hesap("391", "HESAPLANAN KDV", kalem="KVYK")
        _hesap("600", "YURTİÇİ SATIŞLAR", grup="GELIR_TABLOSU", kalem="A")
        _hesap("320.20.0001", "TEDARİKÇİ B", kalem="KVYK")
        _hesap("120.20.0001", "MÜŞTERİ B")
        cls.kdv = KdvOrani.objects.create(
            aciklama="GENEL2", oran=Decimal("20"),
            hesap_borc=HesapPlani.objects.get(hesap_kodu="191"),
            hesap_alacak=HesapPlani.objects.get(hesap_kodu="391"))
        ust = Kategori.objects.create(ad="HAMMADDE2", kod="153f")
        alt = Kategori.objects.create(ad="ALÜMİNYUM2", kod="10f", ust=ust)
        birim = Birim.objects.create(ad="ADET2", kisa_ad="AD2", ondalik=0)
        cls.stok = Stok.objects.create(kod="Sf1", ad="ÜRÜN FATURA", kategori=alt, kdv=cls.kdv,
                                       uretim_birimi=birim, fatura_birimi=birim,
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.alis_tip = FaturaTipi.objects.create(ad="ALIŞ FATURASI2", yon=FaturaTipi.Yon.ALIS)
        cls.satis_tip = FaturaTipi.objects.create(ad="SATIŞ FATURASI2", yon=FaturaTipi.Yon.SATIS)
        KategoriHesap.objects.create(kategori=alt, fatura_tipi=cls.alis_tip,
                                     hesap=HesapPlani.objects.get(hesap_kodu="153.10"))
        KategoriHesap.objects.create(kategori=alt, fatura_tipi=cls.satis_tip,
                                     hesap=HesapPlani.objects.get(hesap_kodu="600"))
        cls.tedarikci = Cari.objects.create(kod="C-F1", unvan="TEDARİKÇİ B",
                                            muhasebe_kodu="320.20.0001",
                                            created_by=cls.yon, updated_by=cls.yon)
        cls.musteri = Cari.objects.create(kod="C-F2", unvan="MÜŞTERİ B",
                                          muhasebe_kodu="120.20.0001",
                                          created_by=cls.yon, updated_by=cls.yon)
        from core.models import Depo
        cls.depo = Depo.objects.create(kod="DF1", ad="FATURA DEPO",
                                       created_by=cls.yon, updated_by=cls.yon)

    def _siparis(self, yon="SATIS", cari=None):
        """ONAYLI bir sipariş — bu sınıftaki her senaryo faturaya çevirmeyi hedefler."""
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        sip = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon=yon, cari_id=(cari or self.musteri).pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "3", "birim_fiyat": "50"}],
            kullanici=self.yon)
        return teklif_siparis_onayla(sip, kullanici=self.yon)

    def test_get_form_on_doldurulmus(self):
        sip = self._siparis()
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:siparis_faturaya_cevir", args=[sip.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, f"Sipariş {sip.pk} kaynaklı")
        self.assertContains(r, "MÜŞTERİ B")

    def test_post_fatura_olusturur_ve_baglar(self):
        from core.models import Fatura, TeklifSiparis
        sip = self._siparis()
        self.client.force_login(self.yon)
        r = self.client.post(reverse("core:siparis_faturaya_cevir", args=[sip.pk]), {
            "tip": self.satis_tip.pk, "cari": self.musteri.pk, "tarih": "2026-06-28",
            "para_birimi": "TRY", "faturasiz": "on", "depo": "",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.stok.pk, "form-0-miktar": "3", "form-0-birim_fiyat": "50",
        })
        fatura = Fatura.objects.get(cari=self.musteri, tip=self.satis_tip)
        self.assertRedirects(r, reverse("core:fatura_detay", args=[fatura.pk]))
        sip = TeklifSiparis.objects.get(pk=sip.pk)
        self.assertEqual(sip.fatura_id, fatura.pk)
        self.assertEqual(fatura.satirlar.filter(silindi=False).count(), 1)
        self.assertIsNotNone(fatura.fis_id)                        # yevmiye fişi de üretildi
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[sip.pk]))
        self.assertContains(d, "Faturaya Dönüştü")                 # hero rozeti
        rl = self.client.get(reverse("core:satis_siparisleri"))
        self.assertContains(rl, "Faturaya Dönüştü")                # liste rozeti

    def test_post_dosya_ek_ve_mukerrer_onayi_ayni_formdan(self):
        """Sipariş→fatura formu ekle/düzenle ile AYNI şablon/akış: PDF eki faturaya yazılır, XML reddedilir; mükerrer no uyarı + onayla geçer."""
        import shutil
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.models import Fatura, FaturaEk
        from core.tests.ik_yardimci import PDF_BAYT
        ozel = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, ozel, True)
        sip = self._siparis()
        self.client.force_login(self.yon)
        veri = {"tip": self.satis_tip.pk, "cari": self.musteri.pk, "tarih": "2026-06-28", "para_birimi": "TRY", "fatura_no": "SF-1", "depo": "",
                "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
                "form-0-stok": self.stok.pk, "form-0-miktar": "3", "form-0-birim_fiyat": "50"}
        with override_settings(IK_OZEL_DIR=ozel):
            r = self.client.post(reverse("core:siparis_faturaya_cevir", args=[sip.pk]),
                                 {**veri, "dosyalar": [SimpleUploadedFile("x.xml", b"<x/>")]})
            self.assertContains(r, "XML dosyaları ek olarak kabul edilmiyor")
            self.assertContains(r, "ek dosyaları tekrar seçin")
            self.assertEqual(Fatura.objects.count(), 0)
            r = self.client.post(reverse("core:siparis_faturaya_cevir", args=[sip.pk]), {**veri, "dosyalar": [SimpleUploadedFile("f.pdf", PDF_BAYT)]})
            fatura = Fatura.objects.get(cari=self.musteri, tip=self.satis_tip)
            self.assertRedirects(r, reverse("core:fatura_detay", args=[fatura.pk]))
            self.assertEqual([e.orijinal_ad for e in FaturaEk.objects.filter(fatura=fatura)], ["f.pdf"])
            sip2 = self._siparis()                                                                       # aynı no ile ikinci fatura: uyarı + onay
            r = self.client.post(reverse("core:siparis_faturaya_cevir", args=[sip2.pk]), veri)
            self.assertContains(r, "Bu fatura zaten kayıtlı")
            r = self.client.post(reverse("core:siparis_faturaya_cevir", args=[sip2.pk]), {**veri, "mukerrer_onay": "on"})
            self.assertEqual(r.status_code, 302)

    def test_taslak_siparis_faturaya_cevrilemez(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        sip = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.musteri.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)                                    # ONAYLANMADI (TASLAK kalır)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:siparis_faturaya_cevir", args=[sip.pk]))
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[sip.pk]))

    def test_ikinci_kez_cevrilemez_faturaya_yonlenir(self):
        from core.models import Fatura
        sip = self._siparis()
        self.client.force_login(self.yon)
        self.client.post(reverse("core:siparis_faturaya_cevir", args=[sip.pk]), {
            "tip": self.satis_tip.pk, "cari": self.musteri.pk, "tarih": "2026-06-28",
            "para_birimi": "TRY", "faturasiz": "on", "depo": "",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.stok.pk, "form-0-miktar": "3", "form-0-birim_fiyat": "50",
        })
        fatura = Fatura.objects.get(cari=self.musteri, tip=self.satis_tip)
        r2 = self.client.get(reverse("core:siparis_faturaya_cevir", args=[sip.pk]))
        self.assertRedirects(r2, reverse("core:fatura_detay", args=[fatura.pk]))

    def test_teklif_dogrudan_faturaya_cevrilemez(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        teklif = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.musteri.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        self.assertEqual(
            self.client.get(reverse("core:siparis_faturaya_cevir", args=[teklif.pk])).status_code, 404)

    def test_alis_siparis_dogrudan_post_ile_de_faturaya_cevrilemez(self):
        """Yalnız buton gizlemek yetmez — ALIŞ sipariş onaylanınca zaten otomatik irsaliyeye
        (ve oradan faturaya) dönüşür, Sipariş.fatura HİÇ dolmaz — bu yüzden mevcut
        `if siparis.fatura_id` koruması bunu yakalamaz; ayrı bir yon==ALIS erken reddi şart."""
        from core.models import Fatura
        sip = self._siparis(yon="ALIS", cari=self.tedarikci)
        onceki_fatura_sayisi = Fatura.objects.count()
        self.client.force_login(self.yon)
        r = self.client.post(reverse("core:siparis_faturaya_cevir", args=[sip.pk]), {
            "tip": self.alis_tip.pk, "cari": self.tedarikci.pk, "tarih": "2026-06-28",
            "para_birimi": "TRY", "depo": "",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.stok.pk, "form-0-miktar": "3", "form-0-birim_fiyat": "50",
        })
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[sip.pk]))
        self.assertEqual(Fatura.objects.count(), onceki_fatura_sayisi)

    def test_buton_gorunurluk_ve_fatura_detay_kaynak_linki(self):
        from core.models import Fatura
        sip = self._siparis()
        self.client.force_login(self.yon)
        d0 = self.client.get(reverse("core:teklif_siparis_detay", args=[sip.pk]))
        self.assertContains(d0, reverse("core:siparis_faturaya_cevir", args=[sip.pk]))
        self.client.post(reverse("core:siparis_faturaya_cevir", args=[sip.pk]), {
            "tip": self.satis_tip.pk, "cari": self.musteri.pk, "tarih": "2026-06-28",
            "para_birimi": "TRY", "faturasiz": "on", "depo": "",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.stok.pk, "form-0-miktar": "3", "form-0-birim_fiyat": "50",
        })
        fatura = Fatura.objects.get(cari=self.musteri, tip=self.satis_tip)
        # sipariş detayında artık buton değil, Fatura linki
        d1 = self.client.get(reverse("core:teklif_siparis_detay", args=[sip.pk]))
        self.assertNotContains(d1, reverse("core:siparis_faturaya_cevir", args=[sip.pk]))
        self.assertContains(d1, reverse("core:fatura_detay", args=[fatura.pk]))
        # fatura detayında kaynak sipariş linki
        d2 = self.client.get(reverse("core:fatura_detay", args=[fatura.pk]))
        self.assertContains(d2, "Kaynak Sipariş")
        self.assertContains(d2, reverse("core:teklif_siparis_detay", args=[sip.pk]))

    def test_yetkisiz_403(self):
        sip = self._siparis()
        self.client.force_login(self.bos)
        self.assertEqual(
            self.client.get(reverse("core:siparis_faturaya_cevir", args=[sip.pk])).status_code, 403)


class SiparisUretimFixture:
    """Sipariş→Üretim Emri testlerinin ORTAK fixture'ı (mixin, TestCase ile birlikte kullanılır; test_uretim_siparisi_sema.py de
    kullanır): hammadde → üretilebilir ürün (ISTU istasyonu, 1:1), üretilemez ticari ürün, müşteri, depo; ``_siparis`` onaylı satış siparişi."""
    @classmethod
    def setUpTestData(cls):
        import datetime
        from core.models import Depo, IsIstasyonu
        from core.services.uretim import operasyon_olustur
        cls.yon = User.objects.create_superuser("tsuyon", password="x")
        cls.bos = User.objects.create_user("tsubos", password="x")
        _hesap("153.20", "ALÜMİNYUM MAL U")
        _hesap("191.20", "İNDİRİLECEK KDV U")
        _hesap("391.20", "HESAPLANAN KDV U", kalem="KVYK")
        _hesap("120.30.0001", "MÜŞTERİ U")
        cls.kdv = KdvOrani.objects.create(
            aciklama="GENELU", oran=Decimal("20"),
            hesap_borc=HesapPlani.objects.get(hesap_kodu="191.20"),
            hesap_alacak=HesapPlani.objects.get(hesap_kodu="391.20"))
        ust = Kategori.objects.create(ad="HAMMADDEU", kod="153u")
        alt = Kategori.objects.create(ad="ALÜMİNYUMU", kod="10u", ust=ust)
        birim = Birim.objects.create(ad="ADETU", kisa_ad="ADU", ondalik=0)
        cls.musteri = Cari.objects.create(kod="C-U1", unvan="MÜŞTERİ U",
                                          muhasebe_kodu="120.30.0001",
                                          created_by=cls.yon, updated_by=cls.yon)
        cls.depo = Depo.objects.create(kod="DU1", ad="ÜRETİM DEPO",
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.hammadde = Stok.objects.create(
            kod="Su-HAM", ad="HAMMADDE U", kategori=alt, kdv=cls.kdv,
            uretim_birimi=birim, fatura_birimi=birim, satinalma_urunu=True,
            created_by=cls.yon, updated_by=cls.yon)
        cls.uretilebilir = Stok.objects.create(
            kod="Su1", ad="ÜRETİLEBİLİR ÜRÜN", kategori=alt, kdv=cls.kdv,
            uretim_birimi=birim, fatura_birimi=birim, satis_urunu=True,
            created_by=cls.yon, updated_by=cls.yon)
        cls.uretilemez = Stok.objects.create(
            kod="Su2", ad="TİCARİ ÜRÜN", kategori=alt, kdv=cls.kdv,
            uretim_birimi=birim, fatura_birimi=birim, satis_urunu=True, uretim_urunu=False,
            created_by=cls.yon, updated_by=cls.yon)
        istasyon = IsIstasyonu.objects.create(kod="ISTU", ad="ÜRETİM İSTASYONU")
        cls.operasyon = operasyon_olustur(
            istasyon_id=istasyon.pk, cikti_id=cls.uretilebilir.pk, cikti_miktar=Decimal("1"),
            satirlar=[(cls.hammadde, Decimal("1"))], kullanici=cls.yon)

    def _siparis(self, *, iki_kalemli=True):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        satirlar = [{"stok_id": self.uretilebilir.pk, "miktar": "5", "birim_fiyat": "100"}]
        if iki_kalemli:
            satirlar.append({"stok_id": self.uretilemez.pk, "miktar": "2", "birim_fiyat": "30"})
        sip = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.musteri.pk,
            tarih=datetime.date(2026, 6, 28), satirlar=satirlar, kullanici=self.yon)
        return teklif_siparis_onayla(sip, kullanici=self.yon)

    def _form_govde(self, sip, *, miktar="5"):
        return {
            "depo": self.depo.pk, "tarih": "2026-06-28", "aciklama": "",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000",
            "form-0-kalem_id": sip.kalemler.get(stok=self.uretilebilir).pk,
            "form-0-hedef_miktar": miktar,
        }


class TeklifSiparisUretimEmrineCevirTest(SiparisUretimFixture, TestCase):
    """Sipariş→Üretim Emri dönüşümü: 'tek emir, çoklu kalem' — Faturaya Çevir ile aynı UX
    ağırlığı (önce ön-doldurulmuş onay ekranı, sonra tek tık onay), fakat üretime uygun
    olmayan kalemler (üretim ürünü değil / tanımlı operasyonu yok) sessizce dışlanır."""

    def test_get_form_on_doldurulmus(self):
        sip = self._siparis()
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "ÜRETİLEBİLİR ÜRÜN")
        self.assertContains(r, "TİCARİ ÜRÜN")                 # uygun_degil listesinde görünür
        self.assertContains(r, "üretim ürünü işaretli değil")

    def test_post_uretim_emri_olusturur_ve_baglar(self):
        from core.models import UretimEmri
        sip = self._siparis()
        self.client.force_login(self.yon)
        r = self.client.post(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]),
                             self._form_govde(sip))
        emir = UretimEmri.objects.get(kaynak_siparis=sip)
        self.assertRedirects(r, reverse("core:uretim_emri_detay", args=[emir.pk]))
        self.assertEqual(emir.kalemler.count(), 1)
        self.assertEqual(emir.kalemler.first().hedef_urun_id, self.uretilebilir.pk)

    def test_uygun_olmayan_kalem_haric_tutulur(self):
        from core.models import UretimEmri
        sip = self._siparis()
        self.client.force_login(self.yon)
        self.client.post(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]),
                         self._form_govde(sip))
        emir = UretimEmri.objects.get(kaynak_siparis=sip)
        self.assertFalse(emir.kalemler.filter(hedef_urun=self.uretilemez).exists())

    def test_tum_kalemler_uygun_degilse_hata(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        sip = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.musteri.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.uretilemez.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        sip = teklif_siparis_onayla(sip, kullanici=self.yon)
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]))
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[sip.pk]))

    def test_taslak_siparis_uretim_emrine_cevrilemez(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        sip = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.musteri.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.uretilebilir.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)                                       # ONAYLANMADI
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]))
        self.assertRedirects(r, reverse("core:teklif_siparis_detay", args=[sip.pk]))

    def test_ikinci_kez_cevrilemez_mevcut_emre_yonlenir(self):
        from core.models import UretimEmri
        sip = self._siparis()
        self.client.force_login(self.yon)
        self.client.post(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]),
                         self._form_govde(sip))
        emir = UretimEmri.objects.get(kaynak_siparis=sip)
        r2 = self.client.get(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]))
        self.assertRedirects(r2, reverse("core:uretim_emri_detay", args=[emir.pk]))

    def test_teklif_dogrudan_uretim_emrine_cevrilemez(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur
        teklif = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="SATIS", cari_id=self.musteri.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.uretilebilir.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.client.force_login(self.yon)
        self.assertEqual(
            self.client.get(
                reverse("core:siparis_uretim_emrine_cevir", args=[teklif.pk])).status_code, 404)

    def test_buton_gorunurluk_uygun_kalem_yoksa_gizli(self):
        import datetime
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        sip = teklif_siparis_olustur(
            belge_tur="SIPARIS", yon="SATIS", cari_id=self.musteri.pk,
            tarih=datetime.date(2026, 6, 28),
            satirlar=[{"stok_id": self.uretilemez.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        sip = teklif_siparis_onayla(sip, kullanici=self.yon)
        self.client.force_login(self.yon)
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[sip.pk]))
        self.assertNotContains(d, reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]))

    def test_uretim_emri_baglandiktan_sonra_onayi_geri_al_ve_iptal_kilitlenir(self):
        sip = self._siparis()
        self.client.force_login(self.yon)
        d0 = self.client.get(reverse("core:teklif_siparis_detay", args=[sip.pk]))
        self.assertContains(d0, reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]))
        self.assertContains(d0, reverse("core:teklif_siparis_onayi_geri_al", args=[sip.pk]))
        self.client.post(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]),
                         self._form_govde(sip))
        d1 = self.client.get(reverse("core:teklif_siparis_detay", args=[sip.pk]))
        self.assertNotContains(d1, reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]))
        self.assertNotContains(d1, reverse("core:teklif_siparis_onayi_geri_al", args=[sip.pk]))
        self.assertNotContains(d1, reverse("core:teklif_siparis_iptal", args=[sip.pk]))
        self.assertContains(d1, "Üretim Siparişine Dönüştü")

    def test_uretim_emri_detay_kaynak_linki(self):
        from core.models import UretimEmri
        sip = self._siparis()
        self.client.force_login(self.yon)
        self.client.post(reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk]),
                         self._form_govde(sip))
        emir = UretimEmri.objects.get(kaynak_siparis=sip)
        d = self.client.get(reverse("core:uretim_emri_detay", args=[emir.pk]))
        self.assertContains(d, "Kaynak Sipariş")
        self.assertContains(d, reverse("core:teklif_siparis_detay", args=[sip.pk]))

    def test_yetkisiz_403(self):
        sip = self._siparis()
        self.client.force_login(self.bos)
        self.assertEqual(
            self.client.get(
                reverse("core:siparis_uretim_emrine_cevir", args=[sip.pk])).status_code, 403)

    def test_satis_yonunde_onaylama_hala_hicbir_seyi_tetiklemez(self):
        """Regresyon: sipariş onaylandığında (bu özellik eklendikten SONRA bile) hâlâ
        otomatik bir Üretim Emri açılmıyor — tetikleme yalnız bu ekrandaki manuel düğmeyle."""
        from core.models import UretimEmri
        sip = self._siparis()
        self.assertEqual(UretimEmri.objects.filter(kaynak_siparis=sip).count(), 0)


class SatinalmaZinciriTest(TestCase):
    """Teklif→Sipariş→İrsaliye→Fatura otomasyon zinciri (yalnız ALIŞ) uçtan uca."""
    @classmethod
    def setUpTestData(cls):
        import datetime
        from core.models import Depo, FaturaTipi, KategoriHesap, Kur
        cls.yon = User.objects.create_superuser("zincyon", password="x")
        Kur.objects.create(tarih=datetime.date(2026, 6, 28), usd_alis=Decimal("30"),
                           created_by=cls.yon, updated_by=cls.yon)
        _hesap("153.20", "ZİNCİR MAL")
        _hesap("191", "İNDİRİLECEK KDV Z")
        _hesap("391", "HESAPLANAN KDV Z", kalem="KVYK")
        _hesap("320.30.0001", "TEDARİKÇİ Z", kalem="KVYK")
        cls.kdv = KdvOrani.objects.create(
            aciklama="Zincir Genel", oran=Decimal("20"),
            hesap_borc=HesapPlani.objects.get(hesap_kodu="191"),
            hesap_alacak=HesapPlani.objects.get(hesap_kodu="391"),
            created_by=cls.yon, updated_by=cls.yon)
        cls.kat = Kategori.objects.create(kod="KZ1", ad="ZİNCİR KATEGORİ",
                                          created_by=cls.yon, updated_by=cls.yon)
        cls.birim = Birim.objects.create(ad="ZİNCİR ADET", kisa_ad="ZAD", ondalik=0)
        cls.stok = Stok.objects.create(
            kod="SZ1", ad="ZİNCİR ÜRÜN", kategori=cls.kat, kdv=cls.kdv,
            uretim_birimi=cls.birim, fatura_birimi=cls.birim,
            created_by=cls.yon, updated_by=cls.yon)
        cls.alis_tipi = FaturaTipi.objects.create(ad="ZİNCİR ALIŞ FATURASI", yon=FaturaTipi.Yon.ALIS)
        KategoriHesap.objects.create(kategori=cls.kat, fatura_tipi=cls.alis_tipi,
                                     hesap=HesapPlani.objects.get(hesap_kodu="153.20"))
        cls.cari = Cari.objects.create(kod="CZ1", unvan="TEDARİKÇİ Z",
                                       muhasebe_kodu="320.30.0001", para_birimi="TRY",
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.depo = Depo.objects.create(kod="DZ1", ad="ZİNCİR DEPO",
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.tarih = datetime.date(2026, 6, 28)

    def _teklif(self):
        from core.services.teklif_siparis import teklif_siparis_olustur
        return teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk, tarih=self.tarih,
            satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "100"}],
            kullanici=self.yon)

    def test_tam_zincir_teklif_siparise_irsaliyeye_faturaya(self):
        from core.models import Fatura, StokHareket
        from core.services.fatura import fatura_onayla
        from core.services.teklif_siparis import (irsaliyeyi_faturaya_cevir, siparisi_irsaliyeye_cevir, teklif_siparis_onayla,
                                                   teklifi_siparise_cevir)

        teklif = self._teklif()
        teklif_siparis_onayla(teklif, kullanici=self.yon)
        self.assertEqual(teklif.donusen_belgeler.count(), 0)                                   # onay belge açmaz (2026-10-14)
        teklifi_siparise_cevir(teklif, tarih=self.tarih, kullanici=self.yon)
        siparis = teklif.donusen_belgeler.get()
        self.assertEqual(siparis.durum, "TASLAK")
        self.assertEqual(siparis.belge_tur, "SIPARIS")
        self.assertEqual(siparis.kalemler.get().miktar, Decimal("10"))

        teklif_siparis_onayla(siparis, kullanici=self.yon)
        self.assertEqual(siparis.donusen_irsaliyeler.count(), 0)                               # onay belge açmaz
        siparisi_irsaliyeye_cevir(siparis, tarih=self.tarih, depo_id=self.depo.pk, kullanici=self.yon)
        irsaliye = siparis.donusen_irsaliyeler.get()
        self.assertEqual(irsaliye.durum, "TASLAK")
        self.assertEqual(irsaliye.belge_tur, "IRSALIYE")
        self.assertEqual(irsaliye.depo_id, self.depo.pk)
        self.assertEqual(irsaliye.kalemler.get().miktar, Decimal("10"))
        self.assertEqual(StokHareket.objects.count(), 0)          # irsaliye henüz onaylanmadı

        teklif_siparis_onayla(irsaliye, kullanici=self.yon)
        self.assertEqual(StokHareket.objects.count(), 1)
        hareket = StokHareket.objects.get()
        self.assertEqual(hareket.tur, "GIRIS")
        self.assertEqual(hareket.kaynak, "IRSALIYE")
        self.assertEqual(hareket.miktar, Decimal("10.000"))
        self.assertEqual(hareket.depo_id, self.depo.pk)

        irsaliye.refresh_from_db()
        self.assertIsNone(irsaliye.fatura_id)                                                   # onay fatura açmaz
        self.assertEqual(Fatura.objects.count(), 0)
        irsaliyeyi_faturaya_cevir(irsaliye, kullanici=self.yon)
        irsaliye.refresh_from_db()
        fatura = irsaliye.fatura
        self.assertIsNotNone(fatura)
        self.assertIsNone(fatura.tip_id)
        self.assertEqual(fatura.yon, "ALIS")
        self.assertEqual(fatura.durum, "TASLAK")
        self.assertIsNone(fatura.fis_id)
        self.assertEqual(fatura.satirlar.filter(silindi=False).count(), 1)

        fatura.tip = self.alis_tipi
        fatura.save(update_fields=["tip"])
        fatura_onayla(fatura, kullanici=self.yon)
        fatura.refresh_from_db()
        self.assertEqual(fatura.durum, "ONAYLI")
        self.assertIsNotNone(fatura.fis_id)
        self.assertEqual(StokHareket.objects.count(), 1)          # ÇİFTE SAYIM YOK

    def _onayli_irsaliyeli_fatura(self):
        from core.services.fatura import fatura_onayla
        from core.services.teklif_siparis import teklif_siparis_onayla
        teklif = self._teklif()
        teklif_siparis_onayla(teklif, kullanici=self.yon)
        siparis = _zincir_cevir(teklif, self.yon, self.depo)[0]
        teklif_siparis_onayla(siparis, kullanici=self.yon)
        irsaliye = _zincir_cevir(siparis, self.yon, self.depo)[1]
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)
        _zincir_cevir(irsaliye, self.yon, self.depo)
        irsaliye.refresh_from_db()
        fatura = irsaliye.fatura
        fatura.tip = self.alis_tipi
        fatura.save(update_fields=["tip"])
        fatura_onayla(fatura, kullanici=self.yon)
        fatura.refresh_from_db()
        return irsaliye, fatura

    def _duzenle(self, fatura, miktar="10"):
        from core.services.fatura import fatura_guncelle
        fatura_guncelle(
            fatura, tip_id=self.alis_tipi.pk, cari_id=self.cari.pk, tarih=self.tarih,
            satirlar=[{"stok_id": self.stok.pk, "miktar": miktar, "birim_fiyat": "100"}],
            depo_id=self.depo.pk, kullanici=self.yon)

    def test_onayli_irsaliyeli_fatura_duzenlenince_stok_tekrar_girmez(self):
        """Canlı bug: irsaliyeli ONAYLI fatura düzenlenince (fatura_guncelle) stok bir kez
        daha giriyordu. Artık tek giriş (irsaliyeden) kalır, fiş doğru yenilenir."""
        from core.models import StokHareket
        from core.services.hareket import eldeki_miktar
        irsaliye, fatura = self._onayli_irsaliyeli_fatura()
        self.assertEqual(StokHareket.objects.filter(silindi=False).count(), 1)
        self._duzenle(fatura)
        self.assertEqual(StokHareket.objects.filter(silindi=False).count(), 1)
        self.assertEqual(eldeki_miktar(self.stok), Decimal("10"))
        fatura.refresh_from_db()
        sat = {s.hesap_id: s.borc for s in fatura.fis.satirlar.filter(silindi=False)}
        self.assertEqual(sat["153.20"], Decimal("1000.00"))

    def test_irsaliyesiz_fatura_stok_girisi_yapar(self):
        from core.models import StokHareket
        from core.services.fatura import fatura_olustur
        fatura_olustur(
            tip_id=self.alis_tipi.pk, cari_id=self.cari.pk, tarih=self.tarih,
            satirlar=[{"stok_id": self.stok.pk, "miktar": "5", "birim_fiyat": "100"}],
            depo_id=self.depo.pk, kullanici=self.yon)
        h = StokHareket.objects.get(silindi=False)
        self.assertEqual((h.kaynak, h.miktar), ("FATURA", Decimal("5.000")))

    def test_irsaliye_miktar_farki_uyarisi(self):
        from core.services.fatura import irsaliye_miktar_farklari
        irsaliye, fatura = self._onayli_irsaliyeli_fatura()
        self.assertEqual(irsaliye_miktar_farklari(fatura), [])
        self._duzenle(fatura, miktar="9")
        fatura.refresh_from_db()
        (stok, ir, fa), = irsaliye_miktar_farklari(fatura)
        self.assertEqual((ir, fa), (Decimal("10"), Decimal("9")))

    def test_duzeltme_komutu_dry_run_ve_uygula(self):
        from io import StringIO
        from django.core.management import call_command
        from core.models import StokHareket
        from core.services.hareket import eldeki_miktar, hareket_ekle
        irsaliye, fatura = self._onayli_irsaliyeli_fatura()
        satir = fatura.satirlar.filter(silindi=False).first()
        hareket_ekle(stok_id=self.stok.pk, depo_id=self.depo.pk, tarih=self.tarih, tur="GIRIS",
                     miktar="10", kaynak="FATURA", fatura_satir=satir,
                     giris_tutar_try=Decimal("1000"), kullanici=self.yon)   # eski bug'ın izi
        self.assertEqual(eldeki_miktar(self.stok), Decimal("20"))
        out = StringIO()
        call_command("irsaliyeli_fatura_stok_duzelt", stdout=out)
        self.assertIn("DRY-RUN", out.getvalue())
        self.assertEqual(eldeki_miktar(self.stok), Decimal("20"))        # dry-run yazmaz
        call_command("irsaliyeli_fatura_stok_duzelt", "--uygula", stdout=StringIO())
        self.assertEqual(eldeki_miktar(self.stok), Decimal("10"))
        self.assertEqual(StokHareket.objects.filter(silindi=False, kaynak="IRSALIYE").count(), 1)

    def test_irsaliye_onayinda_giris_maliyetsiz_fatura_bekler(self):
        """İrsaliye onayı, fatura beklemeden gerçek stok girişi yazıyor (bkz.
        _irsaliye_stok_hareketi_yaz) — ama MALİYETİ fatura belirler: giriş önce fiyatsızdır
        (bkz. core.services.stok_ortalama)."""
        from core.models import StokHareket
        from core.services.teklif_siparis import teklif_siparis_onayla

        teklif = self._teklif()
        teklif_siparis_onayla(teklif, kullanici=self.yon)
        siparis = _zincir_cevir(teklif, self.yon, self.depo)[0]
        teklif_siparis_onayla(siparis, kullanici=self.yon)
        irsaliye = _zincir_cevir(siparis, self.yon, self.depo)[1]
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)

        hareket = StokHareket.objects.get()
        self.assertEqual(hareket.miktar, Decimal("10.000"))
        self.assertIsNone(hareket.giris_tutar_try)
        self.assertEqual(hareket.maliyet_durumu, StokHareket.MaliyetDurumu.YOK)

    def test_irsaliye_uretim_miktar_override_gercek_boy_adedini_korur(self):
        """Gerçek olay: 1 BOY teorik 3,852 KG gelir; kullanıcı 1078 BOY girip Miktar'ı
        gerçek tartılan 3974,200 KG'ye elle düzeltir. Eskiden StokHareket miktar/cevirici
        (3974,200/3,852=1031,724) ile YANLIŞ hesaplanıyordu — artık kullanıcının onayladığı
        uretim_miktar (1078) DOĞRUDAN kullanılıyor. FIFO maliyet katmanı da TOPLAM maliyeti
        (birim_fiyat × kur × KG) korur, override'dan etkilenmez — sadece birime bölünen adet
        değişir (aynı toplam harcama, daha çok parça = daha düşük parça başı maliyet)."""
        from core.models import StokHareket
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        from core.sayi import yuvarla
        stok_ted = Stok.objects.create(
            kod="SZ-CEVIRICI", ad="7376-BASAMAK-6000MM BENZERI", kategori=self.kat, kdv=self.kdv,
            uretim_birimi=self.birim, fatura_birimi=self.birim, cevirici=Decimal("3.8520"),
            created_by=self.yon, updated_by=self.yon)
        irsaliye = teklif_siparis_olustur(
            belge_tur="IRSALIYE", yon="ALIS", cari_id=self.cari.pk, tarih=self.tarih,
            depo_id=self.depo.pk,
            satirlar=[{"stok_id": stok_ted.pk, "miktar": "3974.200", "birim_fiyat": "5.15",
                      "uretim_miktar": "1078"}],
            kullanici=self.yon)
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)

        hareket = StokHareket.objects.get(stok=stok_ted)
        self.assertEqual(hareket.miktar, Decimal("1078.000"))   # 1031.724 DEĞİL
        self.assertIsNone(hareket.giris_tutar_try)       # maliyeti fatura belirler

    def test_irsaliye_uretim_miktar_bossa_eski_davranis_calisir(self):
        """Regresyon: uretim_miktar hiç girilmezse eski miktar/cevirici hesabı aynen çalışır."""
        from core.models import StokHareket
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        stok_ted = Stok.objects.create(
            kod="SZ-CEVIRICI2", ad="CEVIRICILI URUN 2", kategori=self.kat, kdv=self.kdv,
            uretim_birimi=self.birim, fatura_birimi=self.birim, cevirici=Decimal("2"),
            created_by=self.yon, updated_by=self.yon)
        irsaliye = teklif_siparis_olustur(
            belge_tur="IRSALIYE", yon="ALIS", cari_id=self.cari.pk, tarih=self.tarih,
            depo_id=self.depo.pk,
            satirlar=[{"stok_id": stok_ted.pk, "miktar": "20", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)
        hareket = StokHareket.objects.get(stok=stok_ted)
        self.assertEqual(hareket.miktar, Decimal("10.000"))   # 20/2

    def test_irsaliye_kur_override_carinin_tercihini_ezer(self):
        """Kullanıcı İrsaliye formunda kuru elle girdiyse/değiştirdiyse (kur alanı, bu
        oturumda eklendi), carinin kur_tipi tercihine göre otomatik hesaplama YERİNE o
        kullanılır — FIFO maliyet katmanına da yansır."""
        from core.models import Kur
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        Kur.objects.filter(tarih=self.tarih).update(usd_satis=Decimal("30.5"))
        self.cari.para_birimi = "USD"
        self.cari.kur_tipi = Cari.KurTipi.MB_SATIS
        self.cari.save(update_fields=["para_birimi", "kur_tipi"])
        irsaliye = teklif_siparis_olustur(
            belge_tur="IRSALIYE", yon="ALIS", cari_id=self.cari.pk, tarih=self.tarih,
            depo_id=self.depo.pk, para_birimi="USD", kur=Decimal("99"),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "1"}],
            kullanici=self.yon)
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)
        from core.models import StokHareket
        hareket = StokHareket.objects.get(stok=self.stok)
        # Belgedeki elle kur saklanır (maliyet artık faturadan gelir, irsaliye kur çözmez).
        irsaliye.refresh_from_db()
        self.assertEqual(irsaliye.kur, Decimal("99.000000"))
        self.assertEqual(hareket.maliyet_durumu, StokHareket.MaliyetDurumu.YOK)

    def test_irsaliye_kur_bossa_carinin_kur_tipi_tercihine_gore_hesaplanir(self):
        from core.models import Kur, StokHareket
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        Kur.objects.filter(tarih=self.tarih).update(usd_efektif_satis=Decimal("31.25"))
        self.cari.para_birimi = "USD"
        self.cari.kur_tipi = Cari.KurTipi.EFEKTIF_SATIS
        self.cari.save(update_fields=["para_birimi", "kur_tipi"])
        irsaliye = teklif_siparis_olustur(
            belge_tur="IRSALIYE", yon="ALIS", cari_id=self.cari.pk, tarih=self.tarih,
            depo_id=self.depo.pk, para_birimi="USD",
            satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "1"}],
            kullanici=self.yon)
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)
        hareket = StokHareket.objects.get(stok=self.stok)
        self.assertEqual(hareket.miktar, Decimal("10.000"))   # kur çeşidi girişi engellemez

    def test_try_irsaliyede_kur_hep_bir(self):
        """Kalıntı bir kur değeri gönderilse bile (JS'in TRY'de temizlemesi gerekiyor ama
        sunucu tarafında da savunma hattı var) TL irsaliyesinde kur her zaman 1 kalmalı."""
        from core.models import StokHareket
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        irsaliye = teklif_siparis_olustur(
            belge_tur="IRSALIYE", yon="ALIS", cari_id=self.cari.pk, tarih=self.tarih,
            depo_id=self.depo.pk, para_birimi="TRY", kur=Decimal("32"),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "100"}],
            kullanici=self.yon)
        self.assertIsNone(irsaliye.kur)   # pb=TRY -> kur zorla None'a normalize edilir
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)
        hareket = StokHareket.objects.get(stok=self.stok)
        self.assertEqual(hareket.miktar, Decimal("10.000"))

    def test_donusum_zincirinde_kur_tasinir(self):
        """Teklif'te elle girilen kur, Sipariş'e ve İrsaliye'ye dönüşümde taşınır."""
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        self.cari.para_birimi = "USD"
        self.cari.save(update_fields=["para_birimi"])
        teklif = teklif_siparis_olustur(
            belge_tur="TEKLIF", yon="ALIS", cari_id=self.cari.pk, tarih=self.tarih,
            para_birimi="USD", kur=Decimal("31"),
            satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "100"}],
            kullanici=self.yon)
        teklif_siparis_onayla(teklif, kullanici=self.yon)
        siparis = _zincir_cevir(teklif, self.yon, self.depo)[0]
        self.assertEqual(siparis.kur, Decimal("31"))
        teklif_siparis_onayla(siparis, kullanici=self.yon)
        irsaliye = _zincir_cevir(siparis, self.yon, self.depo)[1]
        self.assertEqual(irsaliye.kur, Decimal("31"))

    def _onayli_irsaliye(self):
        """Onaylı bir İrsaliye kurar ve "Faturaya Çevir" ile taslak Fatura açar (onay kendisi açmaz — 2026-10-14)."""
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        irsaliye = teklif_siparis_olustur(
            belge_tur="IRSALIYE", yon="ALIS", cari_id=self.cari.pk, tarih=self.tarih,
            depo_id=self.depo.pk,
            satirlar=[{"stok_id": self.stok.pk, "miktar": "10", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_siparis_onayla(irsaliye, kullanici=self.yon)
        _zincir_cevir(irsaliye, self.yon, self.depo)
        irsaliye.refresh_from_db()
        return irsaliye

    def test_irsaliye_sil_faturaya_donusmusken_engellenir(self):
        """Taslak Fatura hâlâ mevcutken irsaliye_sil reddetmeli (kullanıcı kararı: önce Fatura silinmeli)."""
        from core.models import TeklifSiparis
        from core.services.teklif_siparis import TeklifSiparisHatasi, irsaliye_sil
        irsaliye = self._onayli_irsaliye()
        self.assertIsNotNone(irsaliye.fatura_id)
        with self.assertRaises(TeklifSiparisHatasi):
            irsaliye_sil(irsaliye, kullanici=self.yon)
        self.assertTrue(TeklifSiparis.objects.filter(pk=irsaliye.pk).exists())

    def test_fatura_sil_sonrasi_irsaliye_sil_calisir(self):
        """Bağlı Fatura kalıcı silinince İrsaliye artık düzenlenebilir/silinebilir hale
        gelir: fatura_id temizlenir, 'Faturaya Dönüştü' rozeti gider, irsaliye_sil işler."""
        from core.models import StokHareket, TeklifSiparis
        from core.services.fatura import fatura_sil
        from core.services.teklif_siparis import irsaliye_sil
        irsaliye = self._onayli_irsaliye()
        fatura = irsaliye.fatura
        fatura_sil(fatura)
        irsaliye.refresh_from_db()
        self.assertIsNone(irsaliye.fatura_id)
        irsaliye_id = irsaliye.pk
        irsaliye_sil(irsaliye, kullanici=self.yon)
        self.assertFalse(TeklifSiparis.objects.filter(pk=irsaliye_id).exists())
        self.assertFalse(StokHareket.objects.filter(
            teklif_siparis_kalem__teklif_siparis_id=irsaliye_id).exists())

    def test_irsaliye_silme_denetim_kaydi_yazar(self):
        """Silme kaydı: silen kullanıcı + özet (no, cari, tarih, toplam) + kalem/stok hareketi JSON dökümü; silme geri alınırsa kayıt da geri alınır."""
        from unittest import mock
        from core.models import SilmeKaydi, TeklifSiparis
        from core.services import silme_kaydi
        from core.services.fatura import fatura_sil
        from core.services.teklif_siparis import irsaliye_sil
        irsaliye = self._onayli_irsaliye()
        fatura_sil(irsaliye.fatura)
        irsaliye.refresh_from_db()
        no, pk = irsaliye.belge_no, irsaliye.pk
        with mock.patch.object(silme_kaydi, "irsaliye_yaz", side_effect=RuntimeError("yazim hatasi")):
            with self.assertRaises(RuntimeError):
                irsaliye_sil(irsaliye, kullanici=self.yon)
        self.assertTrue(TeklifSiparis.objects.filter(pk=pk).exists())                                  # kayıt yazılamadı → silme de geri alındı
        self.assertFalse(SilmeKaydi.objects.filter(tur="IRSALIYE").exists())
        irsaliye_sil(TeklifSiparis.objects.get(pk=pk), kullanici=self.yon)
        k = SilmeKaydi.objects.get(tur="IRSALIYE")
        self.assertEqual((k.kayit_no, k.silen_id, k.kaynak, k.tarih), (no, self.yon.pk, "IRSALIYE", self.tarih))
        self.assertEqual(k.tutar, Decimal("120.00"))                                                    # 10 × 10 + %20 KDV
        self.assertIn(self.cari.unvan, k.aciklama)
        self.assertEqual(len(k.veri["kalemler"]), 1)
        self.assertEqual(k.veri["kalemler"][0]["miktar"], "10.000")
        self.assertEqual(len(k.veri["stok_hareketleri"]), 1)
        self.assertEqual(k.veri["irsaliye"]["belge_no"], no)

    def test_irsaliye_sil_tuketilmis_stok_engellenir(self):
        from core.models import TeklifSiparis
        from core.services.fatura import fatura_sil
        from core.services.hareket import hareket_ekle
        from core.services.teklif_siparis import TeklifSiparisHatasi, irsaliye_sil
        irsaliye = self._onayli_irsaliye()
        fatura_sil(irsaliye.fatura)
        hareket_ekle(stok_id=self.stok.pk, depo_id=self.depo.pk, tarih=self.tarih,
                    tur="CIKIS", miktar="3", kaynak="MANUEL")
        irsaliye.refresh_from_db()
        with self.assertRaises(TeklifSiparisHatasi):
            irsaliye_sil(irsaliye, kullanici=self.yon)
        self.assertTrue(TeklifSiparis.objects.filter(pk=irsaliye.pk).exists())

    def test_onayi_geri_al_irsaliyede_stok_hareketini_geri_alir(self):
        """Rejenerasyon: teklif_siparis_onayi_geri_al artık İrsaliye'nin yazdığı GERÇEK
        stok girişini de geri alıyor (eskiden yalnız durum flip ediyordu — bkz. plan
        dosyasındaki keşfedilen hata)."""
        from core.models import StokHareket
        from core.services.fatura import fatura_sil
        from core.services.teklif_siparis import teklif_siparis_onayi_geri_al
        irsaliye = self._onayli_irsaliye()
        fatura_sil(irsaliye.fatura)
        irsaliye.refresh_from_db()
        self.assertEqual(StokHareket.objects.filter(
            teklif_siparis_kalem__teklif_siparis=irsaliye, silindi=False).count(), 1)
        teklif_siparis_onayi_geri_al(irsaliye, kullanici=self.yon)
        irsaliye.refresh_from_db()
        self.assertEqual(irsaliye.durum, "TASLAK")
        self.assertEqual(StokHareket.objects.filter(
            teklif_siparis_kalem__teklif_siparis=irsaliye, silindi=False).count(), 0)

    def test_fatura_sil_sonrasi_irsaliye_tekrar_duzenlenebilir(self):
        """Uçtan uca: Fatura sil -> Onayı Geri Al -> Düzenle artık çalışır."""
        from core.services.fatura import fatura_sil
        from core.services.teklif_siparis import (teklif_siparis_guncelle,
                                                   teklif_siparis_onayi_geri_al)
        irsaliye = self._onayli_irsaliye()
        fatura_sil(irsaliye.fatura)
        irsaliye.refresh_from_db()
        teklif_siparis_onayi_geri_al(irsaliye, kullanici=self.yon)
        irsaliye.refresh_from_db()
        teklif_siparis_guncelle(
            irsaliye, cari_id=self.cari.pk, tarih=self.tarih, depo_id=self.depo.pk,
            satirlar=[{"stok_id": self.stok.pk, "miktar": "20", "birim_fiyat": "10"}],
            kullanici=self.yon)
        irsaliye.refresh_from_db()
        self.assertEqual(irsaliye.kalemler.get(silindi=False).miktar, Decimal("20"))

    def test_satis_yonunde_onay_zincir_tetiklemez(self):
        # PROFORMA+SATIS kullanılıyor (Satış Teklifi artık generic onayla'yı kullanmıyor —
        # bkz. teklif_siparis_onayla'daki SATIŞ Teklifi guard'ı); test amacı aynı: SATIŞ
        # yönünde onaylama hiçbir otomatik dönüşüm zinciri tetiklemez.
        from core.models import Fatura, StokHareket, TeklifSiparis
        from core.services.teklif_siparis import teklif_siparis_olustur, teklif_siparis_onayla
        t = teklif_siparis_olustur(
            belge_tur="PROFORMA", yon="SATIS", cari_id=self.cari.pk, tarih=self.tarih,
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        teklif_siparis_onayla(t, kullanici=self.yon)
        self.assertEqual(t.donusen_belgeler.count(), 0)
        self.assertEqual(TeklifSiparis.objects.filter(belge_tur="SIPARIS").count(), 0)
        self.assertEqual(StokHareket.objects.count(), 0)
        self.assertEqual(Fatura.objects.count(), 0)

    def test_depo_yoksa_onay_calisir_irsaliyeye_cevirme_reddedilir(self):
        """Onay artık depo gerektirmez (irsaliye açmaz); İrsaliyeye Çevir geçersiz depoda reddedilir, sipariş onaylı kalır."""
        from core.models import Depo
        from core.services.teklif_siparis import TeklifSiparisHatasi, siparisi_irsaliyeye_cevir, teklif_siparis_onayla
        Depo.objects.filter(pk=self.depo.pk).update(silindi=True)
        teklif = self._teklif()
        teklif_siparis_onayla(teklif, kullanici=self.yon)
        siparis = _zincir_cevir(teklif, self.yon, self.depo)[0]
        teklif_siparis_onayla(siparis, kullanici=self.yon)
        siparis.refresh_from_db()
        self.assertEqual(siparis.durum, "ONAYLI")
        with self.assertRaises(TeklifSiparisHatasi):
            siparisi_irsaliyeye_cevir(siparis, tarih=self.tarih, depo_id=self.depo.pk, kullanici=self.yon)
        self.assertEqual(siparis.donusen_irsaliyeler.count(), 0)

    def test_irsaliyeye_donusmus_siparisin_onayi_geri_alinamaz(self):
        from core.services.teklif_siparis import (TeklifSiparisHatasi,
                                                   teklif_siparis_onayi_geri_al,
                                                   teklif_siparis_onayla)
        teklif = self._teklif()
        teklif_siparis_onayla(teklif, kullanici=self.yon)
        siparis = _zincir_cevir(teklif, self.yon, self.depo)[0]
        teklif_siparis_onayla(siparis, kullanici=self.yon)
        _zincir_cevir(siparis, self.yon, self.depo)                                             # irsaliyeye çevrildi (taslak)
        with self.assertRaises(TeklifSiparisHatasi):
            teklif_siparis_onayi_geri_al(siparis, kullanici=self.yon)


class TeklifSiparisIrsaliyeNoTest(TestCase):
    """İrsaliye No: tedarikçinin KENDİ (kağıt) irsaliye numarasını girebileceğimiz serbest
    metin alan — Fatura.fatura_no ile aynı desen, yalnız belge_tur=IRSALIYE'de gösterilir."""
    @classmethod
    def setUpTestData(cls):
        from core.models import Depo
        cls.yon = User.objects.create_superuser("tsinyon", password="x")
        _hesap("120.09", "MÜŞTERİ IN")
        cls.cari = Cari.objects.create(kod="CIN1", unvan="MÜŞTERİ IN", muhasebe_kodu="120.09",
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.kat = Kategori.objects.create(kod="KIN1", ad="GENEL IN", created_by=cls.yon,
                                          updated_by=cls.yon)
        cls.birim = Birim.objects.create(ad="ADET IN", kisa_ad="ADIN", ondalik=0)
        cls.stok = Stok.objects.create(kod="SIN1", ad="ÜRÜN IN", kategori=cls.kat,
                                       uretim_birimi=cls.birim, fatura_birimi=cls.birim,
                                       created_by=cls.yon, updated_by=cls.yon)
        cls.depo = Depo.objects.create(kod="DIN1", ad="IN DEPO",
                                       created_by=cls.yon, updated_by=cls.yon)

    def test_irsaliye_formunda_alan_var_ve_kaydedilir(self):
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satinalma_irsaliye_ekle"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "İrsaliye No")
        self.assertContains(r, "Depo")
        post = self.client.post(reverse("core:satinalma_irsaliye_ekle"), {
            "cari": self.cari.pk, "tarih": "2026-06-28", "para_birimi": "TRY",
            "depo": self.depo.pk, "irsaliye_no": "İRS-2026/00042",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.stok.pk, "form-0-miktar": "3", "form-0-birim_fiyat": "10",
        })
        from core.models import TeklifSiparis
        irsaliye = TeklifSiparis.objects.get(belge_tur="IRSALIYE", cari=self.cari)
        self.assertRedirects(post, reverse("core:teklif_siparis_detay", args=[irsaliye.pk]))
        self.assertEqual(irsaliye.irsaliye_no, "İRS-2026/00042")
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[irsaliye.pk]))
        self.assertContains(d, "İRS-2026/00042")
        rl = self.client.get(reverse("core:satinalma_irsaliyeleri"))
        self.assertContains(rl, "İRS-2026/00042")

    def test_teklif_ve_siparis_formunda_alan_yok(self):
        """İrsaliye No yalnız İRSALİYE ekranında görünür — Teklif/Sipariş formunda olmamalı."""
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:satinalma_teklif_ekle"))
        self.assertNotContains(r, "İrsaliye No")

    def test_duzenlemede_irsaliye_no_degistirilebilir(self):
        from core.services.teklif_siparis import teklif_siparis_olustur
        ts = teklif_siparis_olustur(
            belge_tur="IRSALIYE", yon="ALIS", cari_id=self.cari.pk,
            tarih=__import__("datetime").date(2026, 6, 28), depo_id=self.depo.pk,
            irsaliye_no="ESKİ-001",
            satirlar=[{"stok_id": self.stok.pk, "miktar": "1", "birim_fiyat": "10"}],
            kullanici=self.yon)
        self.assertEqual(ts.irsaliye_no, "ESKİ-001")
        self.client.force_login(self.yon)
        e = self.client.get(reverse("core:teklif_siparis_duzenle", args=[ts.pk]))
        self.assertContains(e, "ESKİ-001")
        self.client.post(reverse("core:teklif_siparis_duzenle", args=[ts.pk]), {
            "cari": self.cari.pk, "tarih": "2026-06-28", "para_birimi": "TRY",
            "depo": self.depo.pk, "irsaliye_no": "YENİ-002",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1",
            "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.stok.pk, "form-0-miktar": "1", "form-0-birim_fiyat": "10",
        })
        ts.refresh_from_db()
        self.assertEqual(ts.irsaliye_no, "YENİ-002")
