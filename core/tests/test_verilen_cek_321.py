"""VERİLEN ÇEKLER 103 → 321.01.0002 (komut verilen_cek_321_tasi + ödeme takvimi mutabakatı).

Komut: dry-run varsayılan (hiçbir şey yazmaz); --uygula tek atomik işlemde hesabı açar, çek/senet hesap ayarında verilen_cek'i 321.01.0002 yapar, 103.01.0001'deki kaynağı çek/senet olan
fiş satırlarının hesabını değiştirir (tutar/B-A/fiş aynı; mizan toplamı değişmez); kaynağı başka olan satıra dokunmaz; kontrol (103 = 0, 321.01.0002 = beklenen) tutmazsa geri alır.
Ayar değiştikten sonra bordro/ödeme yeniden kaydedilince fiş tekrar 103'e dönmez. Ödeme takvimi mutabakatı 103'e sabit değil: ayardaki verilen çek/senet hesaplarını da okur."""
import datetime
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.db.models import Sum
from django.test import TestCase

from core.models import Banka, BankaHesap, Cari, CekHesapAyari, CekSenet, HesapPlani, Kur, YevmiyeFisi, YevmiyeSatir
from core.services import cek as cek_servis
from core.services import odeme_takvimi as ot
from core.services.yevmiye import SatirGirdi, fis_olustur

D = datetime.date
Dc = Decimal
TARIH = D(2026, 6, 28)


def _hesap(kod, ad, kalem="DV"):
    return HesapPlani.objects.create(hesap_kodu=kod, hesap_adi=ad, rapor_grubu="BILANCO", rapor_kalemi=kalem, parasal=True)


def _net(kod):
    a = YevmiyeSatir.objects.filter(hesap_id=kod, silindi=False, fis__silindi=False).aggregate(b=Sum("borc"), a=Sum("alacak"))
    return (a["b"] or Dc("0")) - (a["a"] or Dc("0"))


def _net_onek(onek):
    a = YevmiyeSatir.objects.filter(hesap__hesap_kodu__startswith=onek, silindi=False, fis__silindi=False).aggregate(b=Sum("borc"), a=Sum("alacak"))
    return (a["b"] or Dc("0")) - (a["a"] or Dc("0"))


def _toplamlar():
    a = YevmiyeSatir.objects.filter(silindi=False, fis__silindi=False).aggregate(b=Sum("borc"), a=Sum("alacak"))
    return a["b"], a["a"]


class Temel(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.yon = User.objects.create_superuser("v321", password="x")
        for kod, ad, kalem in (("103", "VERİLEN ÇEKLER VE ÖDEME EMİRLERİ (-)", "DV"), ("103.01", "VERİLEN ÇEKLER TL", "DV"), ("103.01.0001", "VERİLEN ÇEKLER TL", "DV"),
                               ("321", "BORÇ SENETLERİ", "KVYK"), ("321.01", "BORÇ SENETLERİ TL", "KVYK"), ("321.01.0001", "BORÇ SENETLERİ TL", "KVYK"),
                               ("320", "SATICILAR", "KVYK"), ("320.01", "SATICILAR TL", "KVYK"), ("320.01.0001", "SATICI A", "KVYK"),
                               ("102", "BANKALAR", "DV"), ("102.01", "TL", "DV"), ("102.01.0001", "İŞ BANKASI TL", "DV")):
            _hesap(kod, ad, kalem)
        cek_servis.hesap_ayari_kaydet({"verilen_cek": "103.01.0001", "verilen_senet": "321.01.0001"}, kullanici=cls.yon)
        cls.satici = Cari.objects.create(kod="S1", unvan="SATICI A", muhasebe_kodu="320.01.0001", created_by=cls.yon, updated_by=cls.yon)
        banka = Banka.objects.create(ad="İŞ BANKASI", created_by=cls.yon, updated_by=cls.yon)
        cls.bh = BankaHesap.objects.create(banka=banka, ad="VADESİZ", muhasebe_id="102.01.0001", para_birimi="TRY", created_by=cls.yon, updated_by=cls.yon)
        for g in (D(2026, 6, 28), D(2026, 7, 1), D(2026, 7, 5)):
            Kur.objects.create(tarih=g, usd_alis=Dc("40"))

    def setUp(self):
        # Eski düzen: verilen çek 103.01.0001'de. A: 5.000 çek verildi + ödendi (103 B 5.000), B: 3.000 çek verildi, senet 2.000 (321.01.0001).
        a = self.cikis([{"tip": "CEK", "tutar": "5.000", "vade": D(2026, 9, 1)}])
        self.odeme(a)
        self.cikis([{"tip": "CEK", "tutar": "3.000", "vade": D(2026, 10, 1)}, {"tip": "SENET", "tutar": "2.000", "vade": D(2026, 11, 1)}])
        self.fis_sayisi = YevmiyeFisi.objects.count()

    def cikis(self, satirlar, tarih=TARIH):
        return cek_servis.firma_cikis_bordrosu_olustur(cari_id=self.satici.pk, tarih=tarih, para_birimi="TRY", satirlar=satirlar, kullanici=self.yon)

    def odeme(self, bordro, tarih=TARIH):
        ids = list(bordro.cek_senetler.values_list("pk", flat=True))
        return cek_servis.odeme_bordrosu_olustur(banka_hesap_id=self.bh.pk, tarih=tarih, cek_ids=ids, kullanici=self.yon)

    def komut(self, *arg):
        out = StringIO()
        call_command("verilen_cek_321_tasi", "--beklenen", "3000", *arg, stdout=out)
        return out.getvalue()


class KomutTest(Temel):
    def test_baslangic_durumu_eski_duzen(self):
        self.assertEqual(_net("103.01.0001"), Dc("-3000.00"))                                       # 8.000 verildi − 5.000 ödendi
        self.assertEqual(_net("321.01.0001"), Dc("-2000.00"))                                       # senet
        self.assertEqual(CekHesapAyari.get().verilen_cek_id, "103.01.0001")

    def test_dry_run_yazmaz_ve_listeler(self):
        once = (_toplamlar(), _net("103.01.0001"), YevmiyeSatir.objects.filter(hesap_id="103.01.0001").count())
        cikti = self.komut()
        self.assertIn("DRY-RUN", cikti)
        self.assertIn("AÇILACAK", cikti)                                                            # 321.01.0002 henüz yok
        self.assertIn("TAŞINACAK", cikti)
        self.assertIn("Firma Çek-Senet", cikti)                                                     # bordro türü
        self.assertIn("Firma Çek Ödeme", cikti)
        self.assertIn("Taşınacak: 3 satır", cikti)                                                  # 5.000 A + 5.000 B + 3.000 A
        self.assertIn("✓ 103 (alt hesaplar dahil) bakiyesi 0", cikti)
        self.assertIn("✓ 321.01.0002 = 3.000,00 ALACAK", cikti)
        self.assertFalse(HesapPlani.objects.filter(hesap_kodu="321.01.0002").exists())             # hiçbir şey yazılmadı
        self.assertEqual(CekHesapAyari.get().verilen_cek_id, "103.01.0001")
        self.assertEqual((_toplamlar(), _net("103.01.0001"), YevmiyeSatir.objects.filter(hesap_id="103.01.0001").count()), once)

    def test_uygula_hesap_ayar_satirlar_ve_mizan(self):
        once, fis_once = _toplamlar(), list(YevmiyeSatir.objects.filter(hesap_id="103.01.0001").order_by("pk").values_list("pk", "borc", "alacak", "islem_pb", "fis_id"))
        cikti = self.komut("--uygula")
        self.assertIn("UYGULANDI: 3 satır", cikti)
        h = HesapPlani.objects.get(hesap_kodu="321.01.0002")
        self.assertEqual((h.hesap_adi, h.rapor_grubu, h.rapor_kalemi, h.silindi, h.aktif), ("VERİLEN ÇEKLER (TL)", "BILANCO", "KVYK", False, True))
        ayar = CekHesapAyari.get()
        self.assertEqual((ayar.verilen_cek_id, ayar.verilen_senet_id), ("321.01.0002", "321.01.0001"))        # senet kalır
        self.assertEqual(YevmiyeSatir.objects.filter(hesap_id="103.01.0001").count(), 0)
        self.assertEqual(_net_onek("103"), Dc("0.00"))                                              # 103 bakiyesi 0
        self.assertEqual(_net("321.01.0002"), Dc("-3000.00"))                                       # ALACAK
        self.assertEqual(_net("321.01.0001"), Dc("-2000.00"))                                       # senet dokunulmadı
        self.assertEqual(_toplamlar(), once)                                                        # mizan toplamları aynı
        sonra = list(YevmiyeSatir.objects.filter(hesap_id="321.01.0002").order_by("pk").values_list("pk", "borc", "alacak", "islem_pb", "fis_id"))
        self.assertEqual(sonra, fis_once)                                                           # aynı satırlar: pk/borç/alacak/PB/fiş değişmedi, yalnız hesap
        self.assertEqual(YevmiyeFisi.objects.count(), self.fis_sayisi)                              # manuel/mahsup fişi açılmadı

    def test_uygula_ikinci_kez_idempotent(self):
        self.komut("--uygula")
        once = _toplamlar()
        self.assertIn("yapılacak bir şey yok", self.komut("--uygula"))
        self.assertEqual(_toplamlar(), once)
        self.assertEqual(_net("321.01.0002"), Dc("-3000.00"))

    def test_baska_kaynakli_satira_dokunulmaz_ve_kontrol_basarisiz_olur(self):
        fis = fis_olustur(tarih=TARIH, aciklama="MANUEL", satirlar=[SatirGirdi(hesap_kodu="103.01.0001", taraf="B", islem_tutari="100"),
                                                                    SatirGirdi(hesap_kodu="102.01.0001", taraf="A", islem_tutari="100")])
        self.assertEqual(fis.kaynak, YevmiyeFisi.Kaynak.MANUEL)
        dry = self.komut()
        self.assertIn("DOKUNULMAYACAK", dry)
        self.assertIn("Dokunulmayacak: 1 satır", dry)
        self.assertIn("✗ 103 (alt hesaplar dahil) bakiyesi 0", dry)                                 # kalan manuel satır yüzünden 103 ≠ 0
        once = (_toplamlar(), _net("103.01.0001"), YevmiyeSatir.objects.filter(hesap_id="103.01.0001").count())
        with self.assertRaisesMessage(CommandError, "GERİ ALINDI"):
            self.komut("--uygula")
        self.assertFalse(HesapPlani.objects.filter(hesap_kodu="321.01.0002").exists())             # atomik: hesap da açılmadı
        self.assertEqual(CekHesapAyari.get().verilen_cek_id, "103.01.0001")                         # ayar da değişmedi
        self.assertEqual((_toplamlar(), _net("103.01.0001"), YevmiyeSatir.objects.filter(hesap_id="103.01.0001").count()), once)
        self.assertEqual(YevmiyeSatir.objects.filter(hesap_id="103.01.0001", fis=fis).count(), 1)  # manuel satır yerinde

    def test_beklenen_tutar_tutmazsa_geri_alinir(self):
        out = StringIO()
        with self.assertRaisesMessage(CommandError, "GERİ ALINDI"):
            call_command("verilen_cek_321_tasi", "--uygula", "--beklenen", "4005000.00", stdout=out)           # bu veride bakiye 3.000
        self.assertFalse(HesapPlani.objects.filter(hesap_kodu="321.01.0002").exists())
        self.assertEqual(CekHesapAyari.get().verilen_cek_id, "103.01.0001")
        self.assertEqual(YevmiyeSatir.objects.filter(hesap_id="321.01.0002").count(), 0)

    def test_ust_hesap_yoksa_net_hata(self):
        HesapPlani.objects.filter(hesap_kodu="321.01").update(silindi=True)
        with self.assertRaisesMessage(CommandError, "üst hesap 321.01"):
            self.komut()


class YenidenKayitTest(Temel):
    """Taşımadan sonra bordro/ödeme yeniden kaydedilince fiş TEKRAR 103'e dönmez (hesap ayardan çözülür)."""

    def test_yeni_bordro_ve_odeme_321_e_yazilir(self):
        self.komut("--uygula")
        yeni = self.cikis([{"tip": "CEK", "tutar": "7.000", "vade": D(2026, 12, 1)}], tarih=D(2026, 7, 1))
        fis = yeni.fisler.get()
        s = {x.hesap_id: (x.borc, x.alacak) for x in fis.satirlar.all()}
        self.assertEqual(s["321.01.0002"], (Dc("0.00"), Dc("7000.00")))                             # verilen çek alacak → 321.01.0002
        self.assertNotIn("103.01.0001", s)
        odeme = self.odeme(yeni, tarih=D(2026, 7, 5))
        s2 = {x.hesap_id: (x.borc, x.alacak) for x in odeme.fisler.get().satirlar.all()}
        self.assertEqual(s2["321.01.0002"], (Dc("7000.00"), Dc("0.00")))                            # ödeme: verilen çek borç (kapanır)
        self.assertEqual(YevmiyeSatir.objects.filter(hesap__hesap_kodu__startswith="103", silindi=False).count(), 0)
        self.assertEqual(_net_onek("103"), Dc("0.00"))

    def test_bordro_silinip_yeniden_kaydedilince_103_e_donmez(self):
        self.komut("--uygula")
        b = self.cikis([{"tip": "CEK", "tutar": "4.000", "vade": D(2026, 12, 1)}], tarih=D(2026, 7, 1))
        cek_servis.bordro_sil(b, kullanici=self.yon)
        b2 = self.cikis([{"tip": "CEK", "tutar": "4.000", "vade": D(2026, 12, 1)}], tarih=D(2026, 7, 1))
        self.assertIn("321.01.0002", {x.hesap_id for x in b2.fisler.get().satirlar.all()})
        self.assertEqual(YevmiyeSatir.objects.filter(hesap__hesap_kodu__startswith="103", silindi=False).count(), 0)

    def test_mevcut_tasinan_bordro_silinince_321_den_cikar(self):
        self.komut("--uygula")
        from core.models import CekBordrosu
        b = CekBordrosu.objects.filter(tur=CekBordrosu.Tur.FIRMA_CIKIS, silindi=False).order_by("pk").last()   # taşınan bordrolardan (3.000 çek + senet)
        cek_servis.bordro_sil(b, kullanici=self.yon)
        self.assertEqual(_net("321.01.0002"), Dc("0.00"))                                           # A: 5.000 A − 5.000 B = 0; B bordrosu (3.000 A) silindi
        self.assertEqual(_net_onek("103"), Dc("0.00"))


class TakvimMutabakatTest(Temel):
    def verilen_blok(self):
        v = ot.tum_satirlar(D(2026, 7, 10))
        return next(b for b in ot.mutabakat(v) if b["ad"].startswith("Verilen çek/senetler"))

    def test_taşıma_oncesi_mutabakat_fark_sifir(self):
        b = self.verilen_blok()
        self.assertEqual(ot.verilen_cek_hesaplari(), ["103", "321.01.0001"])                        # 103.01.0001 zaten 103 altında → tek sayılır
        self.assertEqual((b["defter"], b["takvim"], b["fark"]), (Dc("5000.00"), Dc("5000.00"), Dc("0.00")))      # 3.000 çek + 2.000 senet verildi

    def test_taşıma_sonrasi_321_okunur_fark_sifir(self):
        self.komut("--uygula")
        self.assertEqual(ot.verilen_cek_hesaplari(), ["103", "321.01.0002", "321.01.0001"])
        b = self.verilen_blok()
        self.assertIn("321.01.0002", b["ad"])
        self.assertEqual((b["defter"], b["takvim"], b["fark"]), (Dc("5000.00"), Dc("5000.00"), Dc("0.00")))      # aynı rakam: 103 yerine 321.01.0002 okunuyor

    def test_cift_sayim_yok_ayar_103_altinda_ise(self):
        self.assertEqual(ot.verilen_cek_hesaplari().count("103"), 1)
        self.assertNotIn("103.01.0001", ot.verilen_cek_hesaplari())
