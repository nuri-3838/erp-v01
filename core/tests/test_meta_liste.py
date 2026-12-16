"""meta_liste komutu — Meta müşteri listesi CSV dışa aktarımı (salt okunur)."""
import csv
import io
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from core.management.commands.meta_liste import (
    Kisi, ad_meta, eposta_meta, telefon_meta, tekillestir, tr_kucuk, ulke_meta,
)
from core.models import (
    AdayAsamaTanim, AdayMusteri, AdayTipTanim, AdayYetkili, Cari, CariKategori, CariYetkili,
    Sehir, Ulke,
)
from core.tests.aday_yardimci import varsayilan_kaynak_id


class NormalizasyonTest(TestCase):
    def test_telefon_uluslararasi(self):
        self.assertEqual(telefon_meta("+964 770 123 4567", "IQ"), ("9647701234567", None))
        self.assertEqual(telefon_meta("00964 770 123 4567", ""), ("9647701234567", None))
        # '+' varsa kartın ülkesi önemsiz — numaranın kendi kodu esas
        self.assertEqual(telefon_meta("+40 721 234 567", "TR"), ("40721234567", None))

    def test_telefon_ulusal_kart_ulkesiyle(self):
        self.assertEqual(telefon_meta("0532 702 40 05", "TR"), ("905327024005", None))
        self.assertEqual(telefon_meta("(0721) 234-567", "RO"), ("40721234567", None))

    def test_telefon_kodlu_ama_artısız(self):
        self.assertEqual(telefon_meta("212522539256", "MA"), ("212522539256", None))
        self.assertEqual(telefon_meta("905327024005", "TR"), ("905327024005", None))

    def test_telefon_kktc_ve_cozulemeyen(self):
        self.assertEqual(telefon_meta("0392 123 45 67", "CT"), ("903921234567", None))
        self.assertEqual(telefon_meta("0532 702 40 05", ""), (None, "ulke_yok"))
        self.assertEqual(telefon_meta("12", "TR"), (None, "gecersiz"))
        self.assertEqual(telefon_meta("+1", ""), (None, "gecersiz"))
        self.assertEqual(telefon_meta("  ", "TR"), (None, "bos"))

    def test_eposta_ad_sehir_ulke(self):
        self.assertEqual(eposta_meta("  Ali.Veli@Firma.COM "), "ali.veli@firma.com")
        self.assertIsNone(eposta_meta("firma.com"))
        self.assertEqual(ad_meta("AHMET  KEMAL YILDIZ"), ("ahmet", "yıldız"))
        self.assertEqual(ad_meta("İSMAİL"), ("ismail", ""))
        self.assertEqual(tr_kucuk("İSTANBUL"), "istanbul")
        self.assertEqual(tr_kucuk("ISPARTA"), "ısparta")
        self.assertEqual(ad_meta("AHMED ALI", turkce=False), ("ahmed", "ali"))
        self.assertEqual(tr_kucuk("ERBİL", turkce=False), "erbil")
        self.assertEqual(ulke_meta("IQ"), "iq")
        self.assertEqual(ulke_meta("CT"), "")   # ISO dışı -> boş

    def test_tekillestir_baglantili_bilesen_ve_tasma(self):
        k = lambda e, p, fn="", kap=False, kid=1: Kisi(e, p, fn, "", "", "tr", (kid, kap, "Ulaşılamıyor" if kap else ""))
        satirlar = tekillestir([
            k(["a@x.com"], ["901"], kid=1, kap=True),
            k(["b@x.com"], ["902"], fn="ali", kid=2, kap=True),
            k(["a@x.com", "c@x.com"], ["902"], kid=3, kap=True),   # 1 ve 2'yi birbirine bağlar
            k([], ["903"], kid=4),
        ])
        self.assertEqual(len(satirlar), 3)        # bileşen(1,2,3): 3 e-posta + 2 tel -> 2 satır; (4) -> 1
        ilk, ikinci, ucuncu = satirlar
        self.assertEqual(ilk["email"], ["a@x.com", "b@x.com"])
        self.assertEqual(ilk["phone"], ["901", "902"])
        self.assertEqual(ikinci["email"], ["c@x.com"])
        self.assertEqual(ikinci["phone"], [])
        self.assertEqual(ilk["fn"], "ali")
        self.assertTrue(ilk["kapali"])
        self.assertEqual(ilk["kartlar"], [1, 2, 3])
        self.assertFalse(ucuncu["kapali"])
        tum = [x for s in satirlar for x in s["email"] + s["phone"]]
        self.assertEqual(len(tum), len(set(tum)))  # hiçbir değer iki satırda yok


class KomutTest(TestCase):
    def setUp(self):
        self.tr, _ = Ulke.objects.get_or_create(kod="TR", silindi=False, defaults={"ad": "TÜRKİYE"})
        self.iq, _ = Ulke.objects.get_or_create(kod="IQ", silindi=False, defaults={"ad": "IRAK"})
        self.erbil, _ = Sehir.objects.get_or_create(ulke=self.iq, ad="ERBİL")
        self.tip = {t.sistem_kodu: t for t in AdayTipTanim.objects.filter(silindi=False)}
        self.yeni = AdayAsamaTanim.objects.get(sistem_kodu="YENI", silindi=False)
        self.kapali = AdayAsamaTanim.objects.get(rol=AdayAsamaTanim.Rol.KAPALI, silindi=False)
        self.kaynak = varsayilan_kaynak_id()

    def _aday(self, unvan, tip="ADAY", asama=None, **kw):
        return AdayMusteri.objects.create(unvan=unvan, tip=self.tip[tip], asama=asama or self.yeni,
                                          kategori_id=self.kaynak, **kw)

    def _calistir(self, *args):
        with tempfile.TemporaryDirectory() as d:
            out = io.StringIO()
            call_command("meta_liste", "--cikti", d, *args, stdout=out)
            klasor = next(Path(d).iterdir())
            oku = lambda ad: list(csv.reader(open(klasor / ad, encoding="utf-8")))
            return oku("meta_TUMU.csv"), oku("meta_CARILER.csv"), out.getvalue(), (klasor / "rapor.txt").read_text(encoding="utf-8")

    def test_uctan_uca(self):
        a = self._aday("ALFA", ulke=self.iq, sehir=self.erbil, telefon="+964 770 123 4567",
                       eposta="INFO@ALFA.IQ", eposta_gecersiz=True)
        AdayYetkili.objects.create(aday=a, ad_soyad="AHMED KARIM ALI", telefon="0750 123 4567", eposta="ahmed@alfa.iq")
        AdayYetkili.objects.create(aday=a, ad_soyad="TEKRAR", eposta="info@alfa.iq")      # kart e-postasıyla aynı -> birleşir
        self._aday("BETA KAPALI", tip="ESKI_MUSTERI", asama=self.kapali, kapanis_nedeni="ULASILAMIYOR",
                   ulke=self.tr, telefon="0532 702 40 05")
        self._aday("RAKİP", tip="RAKIP", ulke=self.tr, telefon="0532 111 22 33")
        self._aday("LOJ", tip="LOJISTIK", ulke=self.tr, eposta="loj@x.com")
        self._aday("ÜLKESİZ", telefon="0532 999 88 77")                                   # ülke kodu çözülemez
        self._aday("BOŞ")
        must = CariKategori.objects.create(kod="120", ust=None, ad="MÜŞTERİLER")
        yi = CariKategori.objects.create(kod="10", ust=must, ad="MÜŞTERİLER - YURTİÇİ")
        ted = CariKategori.objects.create(kod="320", ust=None, ad="TEDARİKÇİLER")
        cari = Cari.objects.create(kod="120-10-0001", unvan="GERÇEK MÜŞTERİ", kategori=yi, ulke=self.tr,
                                   telefon="+90 352 321 40 90")
        CariYetkili.objects.create(cari=cari, ad_soyad="Mehmet Öz", eposta="mehmet@gm.com.tr")
        Cari.objects.create(kod="320-0001", unvan="TEDARİKÇİ", kategori=ted, eposta="ted@x.com")
        self._aday("DÖNÜŞMÜŞ", ulke=self.tr, telefon="0532 555 44 33", cari=cari)

        sayac_once = (AdayMusteri.objects.count(), Cari.objects.count())
        tumu, cariler, cikti, rapor = self._calistir()
        self.assertEqual((AdayMusteri.objects.count(), Cari.objects.count()), sayac_once)

        self.assertEqual(tumu[0], ["email", "email", "phone", "phone", "fn", "ln", "ct", "country"])
        self.assertEqual(tumu[1], ["info@alfa.iq", "", "9647701234567", "", "tekrar", "", "erbil", "iq"])  # birleşince isim yetkiliden
        self.assertEqual(tumu[2], ["ahmed@alfa.iq", "", "9647501234567", "", "ahmed", "ali", "erbil", "iq"])
        self.assertEqual(tumu[3], ["", "", "905327024005", "", "", "", "", "tr"])
        self.assertEqual(len(tumu), 4)            # rakip, lojistik, ülkesiz, boş, dönüşmüş yok
        self.assertEqual(cariler[1:], [["", "", "903523214090", "", "", "", "", "tr"],
                                       ["mehmet@gm.com.tr", "", "", "", "mehmet", "öz", "", "tr"]])
        self.assertIn("KAPALI kartlardan gelen satır (meta_TUMU): 1", rapor)
        self.assertIn("Ulaşılamıyor", rapor)
        self.assertIn("ülke kodu çözülemedi", rapor)
        self.assertIn("cariye dönüşmüş (cari dosyasında) 1", rapor)
        self.assertIn("hariç  Rakip", rapor)
        self.assertIn("320 TEDARİKÇİLER", rapor)
        self.assertEqual(cikti, rapor)
        self.assertNotIn("5327024005", rapor.split("ÖNİZLEME")[1].replace("****4005", ""))  # önizleme maskeli

    def test_ulke_filtresi(self):
        self._aday("IRAKLI", ulke=self.iq, telefon="+964 770 123 4567")
        self._aday("TÜRK", ulke=self.tr, telefon="0532 702 40 05")
        tumu, _, _, rapor = self._calistir("--ulke", "iq")
        self.assertEqual([r[2] for r in tumu[1:]], ["9647701234567"])
        self.assertIn("Ülke filtresi: IQ", rapor)
