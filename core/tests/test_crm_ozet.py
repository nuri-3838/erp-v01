"""CRM ÖZETİ (core.services.crm_ozet + core:crm_ozet): ülke bazında kanal durumu (WhatsApp / e-posta), son aktivite, sonraki adım, uyarı rozetleri, KPI;
yalnız okur, sabit sorgu sayısı, kapalı aşama hariç, soft-delete sayılmaz, ülke seçimi oturumda."""
import datetime

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import AdayAktivite, AdayAsamaTanim, AdayMusteri, AdayPotansiyelTanim, AdayTipTanim, EkranYetki, Ulke
from core.moduller import MODULLER
from core.services import crm_ozet
from core.tarih import tr_bugun

D = datetime.date
BUGUN = D(2026, 12, 7)
T = AdayAktivite.Tur


class Temel(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tr = Ulke.objects.create(kod="TR", ad="TÜRKİYE")
        cls.de = Ulke.objects.create(kod="DE", ad="ALMANYA")
        cls.tip = AdayTipTanim.objects.get(sistem_kodu="ADAY")
        cls.yeni = AdayAsamaTanim.objects.get(sistem_kodu="YENI")
        cls.kapali = AdayAsamaTanim.objects.filter(rol=AdayAsamaTanim.Rol.KAPALI, silindi=False).first() or AdayAsamaTanim.objects.create(
            ad="TEST KAPALI", rol=AdayAsamaTanim.Rol.KAPALI, sira=99)
        cls.su = User.objects.create_superuser("crmozet", password="x")

    def aday(self, unvan, ulke=None, **kw):
        kw.setdefault("tip", self.tip)
        kw.setdefault("asama", self.yeni)
        kw.setdefault("sonraki_adim", "ARA")
        return AdayMusteri.objects.create(unvan=unvan, ulke=ulke if ulke is not None else self.tr, **kw)

    def akt(self, aday, gun_once, tur=T.NOT, aciklama="not", **kw):
        return AdayAktivite.objects.create(aday=aday, tarih=BUGUN - datetime.timedelta(days=gun_once), tur=tur, aciklama=aciklama, **kw)

    def satir(self, aday, **kw):
        o = crm_ozet.ozet(kw.pop("ulke_id", None), BUGUN, **kw)
        return next(s for s in o["satirlar"] if s["pk"] == aday.pk)


class WhatsAppKanaliTest(Temel):
    def test_isaretli_ve_whatsapp_aktivitesi_var_kuruldu(self):
        a = self.aday("A1", telefon_whatsapp=True)
        self.akt(a, 3, T.WHATSAPP)
        s = self.satir(a)
        self.assertEqual((s["wa"]["durum"], s["wa"]["var"], s["wa"]["kuruldu"], s["wa"]["tarih"]), ("kuruldu", True, True, BUGUN - datetime.timedelta(days=3)))
        self.assertNotIn("wa_var_temas_yok", s["uyari_kodlari"])

    def test_isaretli_ama_aktivite_yok_temas_yok_uyarisi(self):
        a = self.aday("A2", telefon_2_whatsapp=True)                                             # ikinci numara da sayılır
        s = self.satir(a)
        self.assertEqual((s["wa"]["durum"], s["wa"]["var"], s["wa"]["kuruldu"]), ("var", True, False))
        self.assertIn("wa_var_temas_yok", s["uyari_kodlari"])

    def test_baska_turde_aktivite_whatsapp_sayilmaz(self):
        a = self.aday("A3", telefon_whatsapp=True)
        for tur in (T.TELEFON, T.EPOSTA, T.NOT, T.GORUSME, T.TOPLANTI):
            self.akt(a, 2, tur)
        s = self.satir(a)
        self.assertEqual(s["wa"]["durum"], "var")
        self.assertIn("wa_var_temas_yok", s["uyari_kodlari"])

    def test_numara_isaretsiz_ama_whatsapp_aktivitesi_var_kuruldu(self):
        a = self.aday("A4")
        self.akt(a, 5, T.WHATSAPP)
        s = self.satir(a)
        self.assertEqual((s["wa"]["durum"], s["wa"]["var"]), ("kuruldu", False))
        self.assertNotIn("wa_var_temas_yok", s["uyari_kodlari"])

    def test_numara_yok_aktivite_yok(self):
        s = self.satir(self.aday("A5", telefon="+90 352 111 22 33"))                              # yalnız sabit hat: WhatsApp işaretli değil
        self.assertEqual((s["wa"]["durum"], s["wa"]["var"]), ("yok", False))
        self.assertNotIn("wa_var_temas_yok", s["uyari_kodlari"])

    def test_son_whatsapp_tarihi_en_yeni(self):
        a = self.aday("A6", telefon_whatsapp=True)
        self.akt(a, 40, T.WHATSAPP)
        self.akt(a, 9, T.WHATSAPP)
        self.akt(a, 1, T.NOT)
        self.assertEqual(self.satir(a)["wa"]["tarih"], BUGUN - datetime.timedelta(days=9))


class EpostaKanaliTest(Temel):
    def test_gecerli_adres_ve_eposta_aktivitesi_kuruldu(self):
        a = self.aday("E1", eposta="a@b.com")
        self.akt(a, 4, T.EPOSTA)
        s = self.satir(a)
        self.assertEqual((s["eposta"]["durum"], s["eposta"]["var"], s["eposta"]["gecersiz"]), ("kuruldu", True, False))
        self.assertNotIn("eposta_var_temas_yok", s["uyari_kodlari"])

    def test_gecerli_adres_aktivite_yok_temas_yok_uyarisi(self):
        s = self.satir(self.aday("E2", eposta="a@b.com"))
        self.assertEqual(s["eposta"]["durum"], "var")
        self.assertIn("eposta_var_temas_yok", s["uyari_kodlari"])
        self.assertNotIn("eposta_gecersiz", s["uyari_kodlari"])

    def test_gecersiz_adres_hepsi_gecersiz(self):
        s = self.satir(self.aday("E3", eposta="a@b.com", eposta_gecersiz=True))
        self.assertEqual((s["eposta"]["durum"], s["eposta"]["var"], s["eposta"]["gecersiz"]), ("gecersiz", False, True))
        self.assertIn("eposta_gecersiz", s["uyari_kodlari"])
        self.assertNotIn("eposta_var_temas_yok", s["uyari_kodlari"])

    def test_biri_gecersiz_digeri_gecerli_gecerli_sayilir(self):
        s = self.satir(self.aday("E4", eposta="a@b.com", eposta_gecersiz=True, eposta_2="c@d.com"))
        self.assertEqual((s["eposta"]["durum"], s["eposta"]["var"], s["eposta"]["gecersiz"]), ("var", True, False))
        self.assertNotIn("eposta_gecersiz", s["uyari_kodlari"])

    def test_adres_yok(self):
        s = self.satir(self.aday("E5"))
        self.assertEqual(s["eposta"]["durum"], "yok")
        self.assertNotIn("eposta_gecersiz", s["uyari_kodlari"])

    def test_baska_turde_aktivite_eposta_sayilmaz(self):
        a = self.aday("E6", eposta="a@b.com")
        for tur in (T.WHATSAPP, T.TELEFON, T.NOT):
            self.akt(a, 2, tur)
        s = self.satir(a)
        self.assertEqual(s["eposta"]["durum"], "var")
        self.assertIn("eposta_var_temas_yok", s["uyari_kodlari"])

    def test_gecersiz_ama_eposta_aktivitesi_var_kuruldu_ve_isaretli(self):
        a = self.aday("E7", eposta="a@b.com", eposta_gecersiz=True)
        self.akt(a, 6, T.EPOSTA)
        s = self.satir(a)
        self.assertEqual((s["eposta"]["durum"], s["eposta"]["gecersiz"]), ("kuruldu", True))
        self.assertIn("eposta_gecersiz", s["uyari_kodlari"])


class UyariTest(Temel):
    def test_adim_gecmis(self):
        gecmis = self.aday("U1", sonraki_adim_tarihi=BUGUN - datetime.timedelta(days=1))
        bugun = self.aday("U1b", sonraki_adim_tarihi=BUGUN)
        self.assertIn("adim_gecmis", self.satir(gecmis)["uyari_kodlari"])
        self.assertEqual(self.satir(gecmis)["adim_durum"], "gecmis")
        self.assertNotIn("adim_gecmis", self.satir(bugun)["uyari_kodlari"])                      # bugün gecikmiş sayılmaz

    def test_adim_yok(self):
        self.assertIn("adim_yok", self.satir(self.aday("U2", sonraki_adim=""))["uyari_kodlari"])
        self.assertNotIn("adim_yok", self.satir(self.aday("U2b", sonraki_adim="ARA"))["uyari_kodlari"])

    def test_hic_temas_yok(self):
        a = self.aday("U3")
        self.assertIn("hic_temas_yok", self.satir(a)["uyari_kodlari"])
        self.akt(a, 1, T.NOT)                                                                    # her tür aktivite "temas var" sayılır
        self.assertNotIn("hic_temas_yok", self.satir(a)["uyari_kodlari"])

    def test_uzun_sessizlik_siniri(self):
        for gun, beklenen in ((29, False), (30, True), (31, True), (200, True)):
            a = self.aday(f"U4-{gun}")
            self.akt(a, gun, T.NOT)
            self.assertEqual("uzun_sessizlik" in self.satir(a)["uyari_kodlari"], beklenen, gun)
        self.assertNotIn("uzun_sessizlik", self.satir(self.aday("U4-hic"))["uyari_kodlari"])    # hiç aktivite: ayrı uyarı (hic_temas_yok)

    def test_uzun_sessizlik_son_aktiviteye_bakar(self):
        a = self.aday("U4b")
        self.akt(a, 120)
        self.akt(a, 2)
        self.assertNotIn("uzun_sessizlik", self.satir(a)["uyari_kodlari"])

    def test_kanal_yok(self):
        self.assertIn("kanal_yok", self.satir(self.aday("U5", telefon="+90 352 111 22 33"))["uyari_kodlari"])        # yalnız sabit hat
        self.assertIn("kanal_yok", self.satir(self.aday("U5b", eposta="a@b.com", eposta_gecersiz=True))["uyari_kodlari"])
        self.assertNotIn("kanal_yok", self.satir(self.aday("U5c", telefon_whatsapp=True))["uyari_kodlari"])
        self.assertNotIn("kanal_yok", self.satir(self.aday("U5d", eposta="a@b.com"))["uyari_kodlari"])

    def test_eposta_gecersiz(self):
        self.assertIn("eposta_gecersiz", self.satir(self.aday("U6", eposta="a@b.com", eposta_gecersiz=True))["uyari_kodlari"])
        self.assertNotIn("eposta_gecersiz", self.satir(self.aday("U6b", eposta="a@b.com"))["uyari_kodlari"])
        self.assertNotIn("eposta_gecersiz", self.satir(self.aday("U6c"))["uyari_kodlari"])

    def test_rozet_adlari_turkce_ve_sirali(self):
        s = self.satir(self.aday("U7", sonraki_adim=""))                                         # hiç temas + kanal yok + adım yok
        self.assertEqual([u["kod"] for u in s["uyarilar"]], ["hic_temas_yok", "kanal_yok", "adim_yok"])
        self.assertEqual([u["ad"] for u in s["uyarilar"]], ["Hiç temas yok", "Kanal yok", "Adım yok"])


class SonAktiviteTest(Temel):
    def test_son_aktivite_tur_ve_aciklama_ayni_gun_en_yuksek_id(self):
        a = self.aday("S1")
        self.akt(a, 5, T.EPOSTA, "eski")
        self.akt(a, 2, T.NOT, "aynı gün ilk")
        self.akt(a, 2, T.TELEFON, "aynı gün son")
        s = self.satir(a)
        self.assertEqual((s["son_akt_tur"], s["son_akt_tur_etiket"], s["son_akt_aciklama"], s["akt_sayisi"]), (T.TELEFON, "Telefon", "aynı gün son", 3))
        self.assertEqual(s["son_akt_tarih"], BUGUN - datetime.timedelta(days=2))

    def test_aciklama_ilk_90_karakter_tam_metin_saklanir(self):
        a = self.aday("S2")
        uzun = "x" * 150
        self.akt(a, 1, T.NOT, uzun)
        s = self.satir(a)
        self.assertEqual(len(s["son_akt_ozet"]), 91)                                             # 90 + "…"
        self.assertTrue(s["son_akt_ozet"].startswith("x" * 90) and s["son_akt_ozet"].endswith("…"))
        self.assertEqual(s["son_akt_aciklama"], uzun)
        kisa = self.aday("S2b")
        self.akt(kisa, 1, T.NOT, "kısa  not\nikinci satır")
        self.assertEqual(self.satir(kisa)["son_akt_ozet"], "kısa not ikinci satır")

    def test_telefon_gorusme_toplanti_son_tel_tarihi(self):
        a = self.aday("S3")
        self.akt(a, 30, T.TELEFON)
        self.akt(a, 10, T.TOPLANTI)
        self.akt(a, 20, T.GORUSME)
        self.akt(a, 1, T.EPOSTA)                                                                 # tel değil
        self.assertEqual(self.satir(a)["son_tel_tarih"], BUGUN - datetime.timedelta(days=10))
        self.assertIsNone(self.satir(self.aday("S3b"))["son_tel_tarih"])

    def test_aktivitesiz_aday(self):
        s = self.satir(self.aday("S4"))
        self.assertEqual((s["son_akt_tarih"], s["son_akt_tur"], s["son_akt_tur_etiket"], s["akt_sayisi"], s["son_akt_ozet"]), (None, None, "", 0, ""))


class KapsamTest(Temel):
    def test_ulke_filtresi(self):
        a, b, c = self.aday("TR-1", self.tr), self.aday("TR-2", self.tr), self.aday("DE-1", self.de)
        tum = {s["pk"] for s in crm_ozet.ozet(None, BUGUN)["satirlar"]}
        self.assertEqual(tum, {a.pk, b.pk, c.pk})
        self.assertEqual({s["pk"] for s in crm_ozet.ozet(self.tr.pk, BUGUN)["satirlar"]}, {a.pk, b.pk})
        self.assertEqual({s["pk"] for s in crm_ozet.ozet(self.de.pk, BUGUN)["satirlar"]}, {c.pk})

    def test_kapali_asama_varsayilan_haric_dahil_edilince_gelir(self):
        acik, kapali = self.aday("K-ACIK"), self.aday("K-KAPALI", asama=self.kapali)
        o = crm_ozet.ozet(None, BUGUN)
        self.assertEqual({s["pk"] for s in o["satirlar"]}, {acik.pk})
        o = crm_ozet.ozet(None, BUGUN, kapalilar_dahil=True)
        self.assertEqual({s["pk"] for s in o["satirlar"]}, {acik.pk, kapali.pk})
        self.assertTrue(next(s for s in o["satirlar"] if s["pk"] == kapali.pk)["asama"]["kapali"])

    def test_cari_rollu_asama_kapali_sayilmaz(self):
        cari_asama = AdayAsamaTanim.objects.filter(rol=AdayAsamaTanim.Rol.CARI, silindi=False).first()
        if cari_asama is None:
            self.skipTest("CARI rollü aşama yok")
        a = self.aday("K-CARI", asama=cari_asama)
        self.assertIn(a.pk, {s["pk"] for s in crm_ozet.ozet(None, BUGUN)["satirlar"]})           # mevcut liste kuralı: yalnız KAPALI rol hariç

    def test_silinmis_aday_sayilmaz(self):
        a, b = self.aday("SIL-1"), self.aday("SIL-2")
        AdayMusteri.objects.filter(pk=b.pk).update(silindi=True)
        self.assertEqual({s["pk"] for s in crm_ozet.ozet(None, BUGUN)["satirlar"]}, {a.pk})
        self.assertEqual(crm_ozet.ozet(None, BUGUN)["kpi"]["toplam"], 1)

    def test_silinmis_aktivite_sayilmaz(self):
        a = self.aday("SIL-3", telefon_whatsapp=True, eposta="a@b.com")
        self.akt(a, 50, T.NOT, "eski aktif")
        yeni_wa = self.akt(a, 1, T.WHATSAPP, "silinecek wa")
        yeni_ep = self.akt(a, 1, T.EPOSTA, "silinecek e-posta")
        AdayAktivite.objects.filter(pk__in=[yeni_wa.pk, yeni_ep.pk]).update(silindi=True)
        s = self.satir(a)
        self.assertEqual(s["akt_sayisi"], 1)
        self.assertEqual((s["wa"]["durum"], s["eposta"]["durum"]), ("var", "var"))
        self.assertEqual((s["son_akt_tarih"], s["son_akt_aciklama"]), (BUGUN - datetime.timedelta(days=50), "eski aktif"))
        self.assertIn("uzun_sessizlik", s["uyari_kodlari"])
        b = self.aday("SIL-4")
        AdayAktivite.objects.filter(pk=self.akt(b, 1).pk).update(silindi=True)                   # tek aktivite de silinmiş → "hiç temas yok"
        self.assertIn("hic_temas_yok", self.satir(b)["uyari_kodlari"])

    def test_ulke_listesi(self):
        self.aday("L1", self.tr)
        self.aday("L2", self.tr, asama=self.kapali)
        silinen = self.aday("L3", self.de)
        AdayMusteri.objects.filter(pk=silinen.pk).update(silindi=True)
        Ulke.objects.create(kod="FR", ad="FRANSA")                                               # adayı yok → listede yok
        liste = crm_ozet.ulke_listesi()
        self.assertEqual([(u["ad"], u["acik"], u["toplam"]) for u in liste], [("TÜRKİYE", 1, 2)])
        self.aday("L4", self.de)
        self.assertEqual([u["ad"] for u in crm_ozet.ulke_listesi()], ["ALMANYA", "TÜRKİYE"])      # ad sırası


class KpiSiralaFiltreTest(Temel):
    def kur(self):
        g = datetime.timedelta
        iki = self.aday("Z-IKI", telefon_whatsapp=True, eposta="a@b.com", sonraki_adim_tarihi=BUGUN + g(days=3))
        self.akt(iki, 2, T.WHATSAPP)
        self.akt(iki, 3, T.EPOSTA)
        yalniz_wa = self.aday("Z-WA", telefon_whatsapp=True, sonraki_adim_tarihi=BUGUN - g(days=2))
        self.akt(yalniz_wa, 4, T.WHATSAPP)
        yalniz_ep = self.aday("Z-EP", eposta="a@b.com", sonraki_adim_tarihi=BUGUN + g(days=20))
        self.akt(yalniz_ep, 90, T.EPOSTA)
        hic = self.aday("Z-HIC", sonraki_adim="")
        return iki, yalniz_wa, yalniz_ep, hic

    def test_kpi(self):
        self.kur()
        k = crm_ozet.ozet(None, BUGUN)["kpi"]
        self.assertEqual(k, {"toplam": 4, "iki_kanal": 1, "yalniz_wa": 1, "yalniz_eposta": 1, "hic_temas_yok": 1, "adim_gecmis": 1, "hafta": 1, "uzun_sessizlik": 1})

    def test_asama_dagilimi(self):
        self.aday("D1")
        self.aday("D2")
        self.aday("D3", asama=self.kapali)
        o = crm_ozet.ozet(None, BUGUN, kapalilar_dahil=True)
        self.assertEqual({a["ad"]: a["sayi"] for a in o["asama_dagilimi"]}, {self.yeni.ad: 2, self.kapali.ad: 1})
        self.assertEqual(sum(a["sayi"] for a in o["asama_dagilimi"]), o["kpi"]["toplam"])
        self.assertEqual({a["ad"] for a in crm_ozet.ozet(None, BUGUN)["asama_dagilimi"]}, {self.yeni.ad})

    def test_filtrele(self):
        iki, wa, ep, hic = self.kur()
        satirlar = crm_ozet.ozet(None, BUGUN)["satirlar"]
        ad = lambda kod: sorted(s["unvan"] for s in crm_ozet.filtrele(satirlar, kod))
        self.assertEqual(ad("hic_temas_yok"), ["Z-HIC"])
        self.assertEqual(ad("adim_gecmis"), ["Z-WA"])
        self.assertEqual(ad("hafta"), ["Z-IKI"])
        self.assertEqual(ad("iki_kanal"), ["Z-IKI"])
        self.assertEqual(ad("uzun_sessizlik"), ["Z-EP"])
        self.assertEqual(ad(""), ["Z-EP", "Z-HIC", "Z-IKI", "Z-WA"])
        self.assertEqual(ad("gecersiz-kod"), ["Z-EP", "Z-HIC", "Z-IKI", "Z-WA"])

    def test_sirala(self):
        self.kur()
        satirlar = crm_ozet.ozet(None, BUGUN)["satirlar"]
        unvan = lambda anahtar: [s["unvan"] for s in crm_ozet.sirala(satirlar, anahtar)]
        self.assertEqual(unvan("adim"), ["Z-WA", "Z-IKI", "Z-EP", "Z-HIC"])                     # geciken, yaklaşan, uzak, tarihsiz
        self.assertEqual(unvan("son"), ["Z-HIC", "Z-EP", "Z-WA", "Z-IKI"])                      # hiç aktivite en başta, eskiden yeniye
        self.assertEqual(unvan("unvan"), ["Z-EP", "Z-HIC", "Z-IKI", "Z-WA"])

    def test_sirala_potansiyel(self):
        p1 = AdayPotansiyelTanim.objects.create(ad="TEST SICAK", sira=1)
        p2 = AdayPotansiyelTanim.objects.create(ad="TEST ILIK", sira=2)
        self.aday("P-BOS")
        self.aday("P-2", potansiyel=p2)
        self.aday("P-1", potansiyel=p1)
        satirlar = crm_ozet.ozet(None, BUGUN)["satirlar"]
        self.assertEqual([s["unvan"] for s in crm_ozet.sirala(satirlar, "potansiyel")], ["P-1", "P-2", "P-BOS"])

    def test_sabit_sorgu_sayisi_aday_sayisindan_bagimsiz(self):
        for i in range(3):
            self.akt(self.aday(f"Q{i}", telefon_whatsapp=True, eposta="a@b.com"), i, T.WHATSAPP)
        with CaptureQueriesContext(connection) as az:
            crm_ozet.ozet(None, BUGUN)
        for i in range(3, 30):
            a = self.aday(f"Q{i}", telefon_whatsapp=True, eposta="a@b.com")
            self.akt(a, i, T.EPOSTA)
            self.akt(a, i + 1, T.TELEFON)
        with CaptureQueriesContext(connection) as cok:
            o = crm_ozet.ozet(None, BUGUN)
        self.assertEqual(len(o["satirlar"]), 30)
        self.assertEqual(len(az), len(cok))
        self.assertEqual(len(cok), 2)                                                            # aday + ülke listesi
        with self.assertNumQueries(2):
            crm_ozet.ozet(self.tr.pk, BUGUN, kapalilar_dahil=True)


class EkranTest(Temel):
    def setUp(self):
        self.client.force_login(self.su)

    def adlar(self, r):
        return [s["unvan"] for s in r.context["satirlar"]]

    def test_rota_200_ve_yetki(self):
        r = self.client.get(reverse("core:crm_ozet"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "CRM Özeti")
        self.assertEqual(reverse("core:crm_ozet"), "/crm/")
        self.client.logout()
        r = self.client.get(reverse("core:crm_ozet"))
        self.assertEqual(r.status_code, 302)                                                     # giriş yapmamış: login'e yönlenir
        self.assertIn(reverse(settings.LOGIN_URL), r.url)
        yetkisiz = User.objects.create_user("yetkisiz", password="x")
        self.client.force_login(yetkisiz)
        self.assertEqual(self.client.get(reverse("core:crm_ozet")).status_code, 403)             # giriş yapmış ama ekran yetkisi yok
        yetkili = User.objects.create_user("yetkili", password="x")
        EkranYetki.objects.create(kullanici=yetkili, ekran_kod="aday_musteriler")
        self.client.force_login(yetkili)
        self.assertEqual(self.client.get(reverse("core:crm_ozet")).status_code, 200)             # aday listesini görebilen paneli de görür

    def test_ulke_filtresi_ve_oturumda_kalir(self):
        self.aday("EK-TR", self.tr)
        self.aday("EK-DE", self.de)
        r = self.client.get(reverse("core:crm_ozet"))
        self.assertEqual(sorted(self.adlar(r)), ["EK-DE", "EK-TR"])                              # varsayılan Tümü
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": self.tr.pk})
        self.assertEqual(self.adlar(r), ["EK-TR"])
        self.assertEqual(self.client.session["crm_ozet_ulke"], self.tr.pk)
        r = self.client.get(reverse("core:crm_ozet"))                                            # parametresiz: son seçilen ülke
        self.assertEqual((self.adlar(r), r.context["ulke_id"]), (["EK-TR"], self.tr.pk))
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": self.de.pk})
        self.assertEqual(self.adlar(r), ["EK-DE"])
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": ""})                              # açıkça Tümü
        self.assertEqual(sorted(self.adlar(r)), ["EK-DE", "EK-TR"])
        self.assertEqual(self.client.session["crm_ozet_ulke"], "")
        r = self.client.get(reverse("core:crm_ozet"))
        self.assertIsNone(r.context["ulke_id"])
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": "abc"})                           # geçersiz → Tümü
        self.assertEqual(sorted(self.adlar(r)), ["EK-DE", "EK-TR"])

    def test_ulke_secici_ve_kapali_kutusu(self):
        self.aday("EK-1", self.tr)
        r = self.client.get(reverse("core:crm_ozet"))
        self.assertContains(r, 'name="ulke"')
        self.assertContains(r, "TÜRKİYE (1 açık)")
        self.assertContains(r, 'name="kapali"')
        self.assertContains(r, "Kapalılar dahil")

    def test_kapali_varsayilan_haric_kapali_1_dahil(self):
        self.aday("EK-ACIK")
        self.aday("EK-KAPALI", asama=self.kapali)
        self.assertEqual(self.adlar(self.client.get(reverse("core:crm_ozet"), {"ulke": ""})), ["EK-ACIK"])
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": "", "kapali": "1"})
        self.assertEqual(sorted(self.adlar(r)), ["EK-ACIK", "EK-KAPALI"])
        self.assertContains(r, "checked")

    def test_uyari_filtresi_ve_gecersiz_kod(self):
        self.aday("EK-HIC")
        g = self.aday("EK-AKT", telefon_whatsapp=True)
        self.akt(g, 1, T.WHATSAPP)
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": "", "uyari": "hic_temas_yok"})
        self.assertEqual(self.adlar(r), ["EK-HIC"])
        self.assertContains(r, "Süzgeç: Hiç temas yok")
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": "", "uyari": "olmayan"})
        self.assertEqual(sorted(self.adlar(r)), ["EK-AKT", "EK-HIC"])
        self.assertEqual(r.context["uyari"], "")

    def test_siralama_parametresi(self):
        a = self.aday("EK-A", sonraki_adim_tarihi=tr_bugun() + datetime.timedelta(days=9))
        b = self.aday("EK-B", sonraki_adim_tarihi=tr_bugun() - datetime.timedelta(days=9))
        self.assertEqual(self.adlar(self.client.get(reverse("core:crm_ozet"), {"ulke": ""})), ["EK-B", "EK-A"])                 # geciken önce
        self.assertEqual(self.adlar(self.client.get(reverse("core:crm_ozet"), {"ulke": "", "sirala": "unvan"})), ["EK-A", "EK-B"])
        self.assertEqual(self.client.get(reverse("core:crm_ozet"), {"ulke": "", "sirala": "bozuk"}).context["sirala"], "adim")

    def test_tablo_icerigi_baslik_baglantilari_ve_bos_durum(self):
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": self.tr.pk})
        self.assertContains(r, "Bu ülkede aday yok.")
        a = self.aday("EK-FIRMA", ilgili_kisi="AYŞE", telefon_whatsapp=True, eposta="a@b.com")
        self.akt(a, 1, T.WHATSAPP, "açıklama metni")
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": self.tr.pk})
        for parca in ("EK-FIRMA", "AYŞE", "● kuruldu", "adres var, temas yok", "açıklama metni", "+ Aktivite",
                      reverse("core:aday_musteri_detay", args=[a.pk]), reverse("core:aday_aktivite_ekle", args=[a.pk]),
                      "?ulke=" + str(self.tr.pk) + "&amp;sirala=son", "?ulke=" + str(self.tr.pk) + "&amp;sirala=unvan"):
            self.assertContains(r, parca)
        for kart in ("Toplam aday", "İki kanaldan temas", "Hiç temas yok", "Sonraki adımı geciken", "30+ gün sessiz", "Bu hafta yapılacak"):
            self.assertContains(r, kart)

    def test_kpi_kartlari_uyari_filtresine_baglanir(self):
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": ""})
        for k, v in r.context["kpi_url"].items():
            self.assertTrue(v.startswith("?"), k)
        self.assertIn("uyari=hic_temas_yok", r.context["kpi_url"]["hic_temas_yok"])
        self.assertIn("uyari=adim_gecmis", r.context["kpi_url"]["adim_gecmis"])
        self.assertIn("uyari=uzun_sessizlik", r.context["kpi_url"]["uzun_sessizlik"])
        self.assertIn("uyari=hafta", r.context["kpi_url"]["hafta"])
        self.assertIn("uyari=iki_kanal", r.context["kpi_url"]["iki_kanal"])
        self.assertNotIn("uyari=", r.context["kpi_url"]["toplam"])

    def test_cariye_donusmus_aday_aktivite_ekle_baglantisi_yok(self):
        from core.models import Cari
        c = Cari.objects.create(kod="C-1", unvan="CARI", para_birimi="TRY")
        a = self.aday("EK-CARILI", cari=c)
        r = self.client.get(reverse("core:crm_ozet"), {"ulke": ""})
        self.assertNotContains(r, reverse("core:aday_aktivite_ekle", args=[a.pk]))                # salt-okunur aday: aktivite eklenemez

    def test_panel_hicbir_kayit_yazmaz(self):
        a = self.aday("EK-YAZMA", telefon_whatsapp=True)
        self.akt(a, 1, T.WHATSAPP)
        once = (AdayMusteri.objects.count(), AdayAktivite.objects.count(), list(AdayMusteri.objects.values_list("updated_at", flat=True)))
        self.client.get(reverse("core:crm_ozet"), {"ulke": self.tr.pk, "uyari": "hic_temas_yok", "kapali": "1"})
        self.assertEqual((AdayMusteri.objects.count(), AdayAktivite.objects.count(), list(AdayMusteri.objects.values_list("updated_at", flat=True))), once)

    def test_modul_linki_crm_ozetine_gider(self):
        crm = next(m for m in MODULLER if m.kod == "CRM")
        self.assertEqual(crm.ana_url_adi, "core:crm_ozet")
        self.assertEqual([e.url_adi for e in crm.ekranlar][0], "core:aday_musteriler")           # ekran listesine dokunulmadı
        r = self.client.get(reverse("core:crm_ozet"))
        self.assertContains(r, 'href="/crm/"')                                                   # menüde CRM adı bu panele bağlı
        self.assertEqual(r.context["aktif_modul_kod"], "CRM")                                    # panel açıkken CRM menüsü açık/vurgulu

    def test_view_sorgu_sayisi_aday_sayisindan_bagimsiz(self):
        for i in range(3):
            self.akt(self.aday(f"VQ{i}", telefon_whatsapp=True, eposta="a@b.com"), i, T.WHATSAPP)
        self.client.get(reverse("core:crm_ozet"), {"ulke": ""})                                  # ısınma (oturum/yetki önbellekleri)
        with CaptureQueriesContext(connection) as az:
            self.client.get(reverse("core:crm_ozet"), {"ulke": ""})
        for i in range(3, 30):
            a = self.aday(f"VQ{i}", telefon_whatsapp=True, eposta="a@b.com")
            self.akt(a, i, T.EPOSTA)
        with CaptureQueriesContext(connection) as cok:
            r = self.client.get(reverse("core:crm_ozet"), {"ulke": ""})
        self.assertEqual(len(r.context["satirlar"]), 30)
        self.assertEqual(len(az), len(cok))


class AsamaFiltreTest(Temel):
    def setUp(self):
        self.client.force_login(self.su)
        self.ilgili = AdayAsamaTanim.objects.get(sistem_kodu="ILGILI")

    def test_asama_filtresi_yalniz_o_asamayi_getirir(self):
        self.aday("AS-YENI-1")
        self.aday("AS-YENI-2")
        self.aday("AS-ILGILI", asama=self.ilgili)
        url = reverse("core:crm_ozet")
        r = self.client.get(url, {"ulke": "", "asama": self.ilgili.pk})
        self.assertEqual([s["unvan"] for s in r.context["satirlar"]], ["AS-ILGILI"])
        self.assertEqual(r.context["o"]["kpi"]["toplam"], 3)                                     # KPI ve rozet sayıları süzgeçten etkilenmez
        self.assertContains(r, "Süzgeç: İlgileniyor")
        cip = {c["id"]: c for c in r.context["asama_cipleri"]}
        self.assertEqual((cip[self.ilgili.pk]["sayi"], cip[self.ilgili.pk]["secili"]), (1, True))
        self.assertNotIn("asama=", cip[self.ilgili.pk]["url"])                                   # seçili rozete tekrar tıklamak süzgeci kaldırır
        self.assertIn(f"asama={self.yeni.pk}", cip[self.yeni.pk]["url"])
        self.assertIn(f"asama={self.ilgili.pk}", r.context["sirala_url"]["son"])                 # sıralama süzgeci korur
        self.assertNotIn("asama=", r.context["kpi_url"]["toplam"])
        r = self.client.get(url, {"ulke": "", "asama": "bozuk"})
        self.assertEqual(len(r.context["satirlar"]), 3)

    def test_gorunum_adlari_normal_harf_ve_ikonlar(self):
        self.assertEqual(crm_ozet.normal_harf("TEMAS KURULDU"), "Temas kuruldu")
        self.assertEqual(crm_ozet.normal_harf("İLGİLENİYOR"), "İlgileniyor")
        self.assertEqual(crm_ozet.normal_harf("SIRA DIŞI"), "Sıra dışı")
        self.assertEqual(crm_ozet.normal_harf("Karışık Ad"), "Karışık Ad")
        s = self.satir(self.aday("AS-IKON", sonraki_adim_tarihi=BUGUN - datetime.timedelta(days=4), eposta="a@b.com", eposta_gecersiz=True))
        self.assertEqual([i["simge"][0] for i in s["ikonlar"]], ["∅", "⏰", "⚠"])
        self.assertEqual(s["adim_gecikme"], 4)
