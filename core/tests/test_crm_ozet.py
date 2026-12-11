"""CRM ÖZETİ (core.services.crm_ozet + core:crm_ozet): ülke bazında kanal durumu (WhatsApp / e-posta), son aktivite, sonraki adım, uyarı rozetleri, KPI;
yalnız okur, sabit sorgu sayısı, kapalı aşama hariç, soft-delete sayılmaz, ülke seçimi oturumda."""
import datetime

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase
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


def ulke_sekmesi(client):
    """Oturumda "Ülke özeti" sekmesini seçili yapar (varsayılan sekme "Bugün")."""
    oturum = client.session
    oturum["crm_ozet_gorunum"] = "ulke"
    oturum.save()


class EkranTest(Temel):
    def setUp(self):
        self.client.force_login(self.su)
        ulke_sekmesi(self.client)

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
        ulke_sekmesi(self.client)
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


def gun(n, temel=BUGUN):
    return temel + datetime.timedelta(days=n)


class BugunServisTest(Temel):
    def liste(self):
        return crm_ozet.bugun(BUGUN)["satirlar"]

    def test_gruplama_sinirlari(self):
        for ad, tarih in (("DUN", gun(-1)), ("ESKI", gun(-40)), ("BUGUN", BUGUN), ("YARIN", gun(1)), ("UC", gun(3)), ("DORT", gun(4)), ("TARIHSIZ", None)):
            self.aday(ad, sonraki_adim_tarihi=tarih)
        gruplar = {s["unvan"]: s["grup"] for s in self.liste()}
        self.assertEqual(gruplar, {"ESKI": "geciken", "DUN": "geciken", "BUGUN": "bugun", "YARIN": "yakinda", "UC": "yakinda"})
        self.assertEqual({s["unvan"]: s["adim_gecikme"] for s in self.liste()}["ESKI"], 40)

    def test_kapali_ve_silinmis_adaylar_yok(self):
        self.aday("ACIK", sonraki_adim_tarihi=BUGUN)
        self.aday("KAPALI", asama=self.kapali, sonraki_adim_tarihi=BUGUN)
        silinen = self.aday("SILINMIS", sonraki_adim_tarihi=BUGUN)
        AdayMusteri.objects.filter(pk=silinen.pk).update(silindi=True)
        self.assertEqual([s["unvan"] for s in self.liste()], ["ACIK"])

    def test_siralama_grup_tarih_potansiyel_unvan(self):
        yuksek = AdayPotansiyelTanim.objects.get(sistem_kodu="YUKSEK")
        dusuk = AdayPotansiyelTanim.objects.get(sistem_kodu="DUSUK")
        self.aday("C-BUGUN", sonraki_adim_tarihi=BUGUN)
        self.aday("B-DUN-BOS", sonraki_adim_tarihi=gun(-1))
        self.aday("A-DUN-DUSUK", sonraki_adim_tarihi=gun(-1), potansiyel=dusuk)
        self.aday("Z-DUN-YUKSEK", sonraki_adim_tarihi=gun(-1), potansiyel=yuksek)
        self.aday("D-DUN-YUKSEK", sonraki_adim_tarihi=gun(-1), potansiyel=yuksek)
        self.aday("E-ESKI", sonraki_adim_tarihi=gun(-9))
        self.assertEqual([s["unvan"] for s in self.liste()],
                         ["E-ESKI", "D-DUN-YUKSEK", "Z-DUN-YUKSEK", "A-DUN-DUSUK", "B-DUN-BOS", "C-BUGUN"])

    def test_satir_bilgileri_ve_ulke_sayimi(self):
        a = self.aday("TR-1", sonraki_adim_tarihi=gun(-2), eposta="a@b.com", ilgili_kisi="AYŞE")
        self.akt(a, 3, T.TELEFON, "x" * 150)
        self.aday("TR-2", sonraki_adim_tarihi=BUGUN)
        self.aday("TR-3", sonraki_adim_tarihi=gun(2))
        self.aday("DE-1", self.de, sonraki_adim_tarihi=gun(-1))
        self.aday("DE-UZAK", self.de, sonraki_adim_tarihi=gun(9))
        b = crm_ozet.bugun(BUGUN)
        self.assertEqual([(u["ad"], u["geciken"], u["bugun"], u["yakinda"], u["toplam"]) for u in b["ulkeler"]],
                         [("TÜRKİYE", 1, 1, 1, 3), ("ALMANYA", 1, 0, 0, 1)])
        s = next(s for s in b["satirlar"] if s["pk"] == a.pk)
        self.assertEqual((s["ulke"], s["ilgili_kisi"], s["eposta"]["var"], s["son_akt_tur_etiket"], len(s["son_akt_ozet"])),
                         ("TÜRKİYE", "AYŞE", True, "Telefon", 91))

    def test_wa_linki_yalniz_rakam(self):
        a = self.aday("WA-1", sonraki_adim_tarihi=BUGUN, telefon="+381 (63) 123-45-67", telefon_whatsapp=True)
        b = self.aday("WA-2", sonraki_adim_tarihi=BUGUN, telefon="+90 352 111 22 33", telefon_2="+90 532 000 11 22", telefon_2_whatsapp=True)
        c = self.aday("WA-YOK", sonraki_adim_tarihi=BUGUN, telefon="+90 532 000 11 22")                  # WhatsApp işaretli değil
        d = self.aday("WA-KODSUZ", sonraki_adim_tarihi=BUGUN, telefon="0532 000 11 22", telefon_whatsapp=True)    # ülke kodu yok
        urller = {s["pk"]: s["wa_url"] for s in self.liste()}
        self.assertEqual(urller, {a.pk: "https://wa.me/381631234567", b.pk: "https://wa.me/905320001122", c.pk: None, d.pk: None})

    def test_sabit_sorgu_sayisi(self):
        for i in range(3):
            self.akt(self.aday(f"Q{i}", sonraki_adim_tarihi=BUGUN), i, T.WHATSAPP)
        with self.assertNumQueries(1):
            self.assertEqual(len(self.liste()), 3)
        for i in range(3, 30):
            self.akt(self.aday(f"Q{i}", sonraki_adim_tarihi=gun(-i), telefon="+90 532 000 11 22", telefon_whatsapp=True), i, T.EPOSTA)
        with self.assertNumQueries(1):
            self.assertEqual(len(self.liste()), 30)


class BugunEkranTest(Temel):
    def setUp(self):
        self.client.force_login(self.su)
        self.url = reverse("core:crm_ozet")
        self.bugun = tr_bugun()

    def takip(self, unvan, n=0, ulke=None, **kw):
        return self.aday(unvan, ulke, sonraki_adim_tarihi=gun(n, self.bugun), **kw)

    def adlar(self, r):
        return [s["unvan"] for s in r.context["satirlar"]]

    def test_varsayilan_bugun_ve_sekme_oturumda_kalir(self):
        r = self.client.get(self.url)
        self.assertEqual((r.status_code, r.context["gorunum"]), (200, "bugun"))
        r = self.client.get(self.url, {"gorunum": "bugun"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Bugün için geciken ya da planlı takip yok 🎉")
        self.assertEqual(self.client.get(self.url, {"gorunum": "ulke"}).context["gorunum"], "ulke")
        self.assertEqual(self.client.get(self.url).context["gorunum"], "ulke")
        self.assertEqual(self.client.get(self.url, {"gorunum": "bozuk"}).context["gorunum"], "ulke")
        self.assertEqual(self.client.get(self.url, {"gorunum": "bugun"}).context["gorunum"], "bugun")
        self.assertEqual(self.client.get(self.url).context["gorunum"], "bugun")

    def test_ulke_secimi_bugun_sekmesini_etkilemez(self):
        self.takip("TR-1", -1, self.tr)
        self.takip("DE-1", -1, self.de)
        self.client.get(self.url, {"gorunum": "ulke", "ulke": self.de.pk})
        self.assertEqual(sorted(self.adlar(self.client.get(self.url, {"gorunum": "bugun"}))), ["DE-1", "TR-1"])
        self.client.get(self.url, {"gorunum": "bugun", "ulke": self.tr.pk})                       # bugün sekmesindeki süzgeç…
        self.assertEqual(self.client.session["crm_ozet_ulke"], self.de.pk)                        # …ülke özetinin seçimini değiştirmez

    def test_ulke_ve_grup_suzgeci_sayaclar(self):
        self.takip("TR-GEC", -2, self.tr)
        self.takip("TR-BUGUN", 0, self.tr)
        self.takip("DE-GEC", -1, self.de)
        r = self.client.get(self.url, {"gorunum": "bugun"})
        self.assertEqual({k["kod"]: k["sayi"] for k in r.context["kartlar"]}, {"geciken": 2, "bugun": 1, "yakinda": 0})
        self.assertEqual({c["ad"]: c["sayi"] for c in r.context["ulke_cipleri"]}, {"TÜRKİYE": 2, "ALMANYA": 1})
        r = self.client.get(self.url, {"gorunum": "bugun", "ulke": self.tr.pk})
        self.assertEqual(self.adlar(r), ["TR-GEC", "TR-BUGUN"])
        self.assertEqual({k["kod"]: k["sayi"] for k in r.context["kartlar"]}, {"geciken": 1, "bugun": 1, "yakinda": 0})
        r = self.client.get(self.url, {"gorunum": "bugun", "grup": "geciken"})
        self.assertEqual(self.adlar(r), ["TR-GEC", "DE-GEC"])
        self.assertEqual({c["ad"]: c["sayi"] for c in r.context["ulke_cipleri"]}, {"TÜRKİYE": 1, "ALMANYA": 1})
        r = self.client.get(self.url, {"gorunum": "bugun", "grup": "geciken", "ulke": self.de.pk})
        self.assertEqual(self.adlar(r), ["DE-GEC"])
        r = self.client.get(self.url, {"gorunum": "bugun", "grup": "yakinda"})
        self.assertContains(r, "Bu süzgeçle eşleşen takip yok.")

    def test_islem_dugmeleri(self):
        a = self.takip("DUGME", -3, telefon="+381 63 123 45 67", telefon_whatsapp=True)
        r = self.client.get(self.url, {"gorunum": "bugun"})
        for parca in ('href="https://wa.me/381631234567" target="_blank"', reverse("core:aday_ertele", args=[a.pk]),
                      reverse("core:aday_aktivite_ekle", args=[a.pk]) + "?next=/crm/%3Fgorunum%3Dbugun%23aday-" + str(a.pk),
                      "+1 gün", "+3 gün", "+7 gün", "3 gün gecikti"):
            self.assertContains(r, parca)

    def test_cariye_donusmus_adayda_aktivite_ve_ertele_yok(self):
        from core.models import Cari
        c = Cari.objects.create(kod="C-2", unvan="CARI", para_birimi="TRY")
        a = self.takip("CARILI", -1, cari=c)
        r = self.client.get(self.url, {"gorunum": "bugun"})
        self.assertNotContains(r, reverse("core:aday_ertele", args=[a.pk]))
        self.assertNotContains(r, reverse("core:aday_aktivite_ekle", args=[a.pk]))
        self.client.post(reverse("core:aday_ertele", args=[a.pk]), {"gun": "3"})
        a.refresh_from_db()
        self.assertEqual(a.sonraki_adim_tarihi, gun(-1, self.bugun))                              # doğrudan POST da değiştiremez

    def test_aktivite_ekleyince_panele_doner(self):
        a = self.takip("DONUS", -1)
        geri = f"/crm/?gorunum=bugun#aday-{a.pk}"
        r = self.client.post(reverse("core:aday_aktivite_ekle", args=[a.pk]) + "?next=/crm/%3Fgorunum%3Dbugun%23aday-" + str(a.pk),
                             {"tarih": self.bugun.isoformat(), "tur": "NOT", "aciklama": "arandı"})
        self.assertRedirects(r, geri, fetch_redirect_response=False)

    def test_view_sorgu_sayisi_aday_sayisindan_bagimsiz(self):
        for i in range(3):
            self.akt(self.takip(f"VB{i}", -i), i, T.WHATSAPP)
        self.client.get(self.url, {"gorunum": "bugun"})
        with CaptureQueriesContext(connection) as az:
            self.client.get(self.url, {"gorunum": "bugun"})
        for i in range(3, 30):
            self.akt(self.takip(f"VB{i}", -i), i, T.EPOSTA)
        with CaptureQueriesContext(connection) as cok:
            r = self.client.get(self.url, {"gorunum": "bugun"})
        self.assertEqual(len(r.context["satirlar"]), 30)
        self.assertEqual(len(az), len(cok))


class ErteleTest(Temel):
    def setUp(self):
        self.client.force_login(self.su)
        self.bugun = tr_bugun()

    def takip(self, n, **kw):
        kw.setdefault("sonraki_adim", "TEKLİF GÖNDER")
        return self.aday(f"ERT{n}", sonraki_adim_tarihi=gun(n, self.bugun), **kw)

    def ertele(self, aday, g, **ek):
        return self.client.post(reverse("core:aday_ertele", args=[aday.pk]), {"gun": g, **ek})

    def test_gecikmis_takip_bugunden_sayilir_ve_not_aktivitesi(self):
        a = self.takip(-6)
        r = self.ertele(a, "3")
        self.assertRedirects(r, "/crm/?gorunum=bugun", fetch_redirect_response=False)
        a.refresh_from_db()
        self.assertEqual((a.sonraki_adim_tarihi, a.sonraki_adim), (gun(3, self.bugun), "TEKLİF GÖNDER"))
        akt = a.aktiviteler.get()
        self.assertEqual((akt.tur, akt.tarih, akt.created_by), (T.NOT, self.bugun, self.su))
        self.assertEqual(akt.aciklama, f"Takip ertelendi: {gun(-6, self.bugun):%d.%m} → {gun(3, self.bugun):%d.%m} (+3 gün)")

    def test_ileri_tarihli_takip_o_tarihten_sayilir(self):
        for g in (1, 3, 7):
            a = self.takip(2, sonraki_adim=f"ADIM {g}")
            self.ertele(a, str(g))
            a.refresh_from_db()
            self.assertEqual(a.sonraki_adim_tarihi, gun(2 + g, self.bugun), g)

    def test_gecersiz_gun_400_hicbir_sey_degismez(self):
        a = self.takip(-1)
        for g in ("5", "0", "-1", "abc", ""):
            self.assertEqual(self.ertele(a, g).status_code, 400, g)
        a.refresh_from_db()
        self.assertEqual((a.sonraki_adim_tarihi, a.aktiviteler.count()), (gun(-1, self.bugun), 0))

    def test_get_405(self):
        a = self.takip(-1)
        self.assertEqual(self.client.get(reverse("core:aday_ertele", args=[a.pk])).status_code, 405)

    def test_yetkisiz_ve_girissiz_reddedilir(self):
        a = self.takip(-1)
        self.client.force_login(User.objects.create_user("ert-yetkisiz", password="x"))
        self.assertEqual(self.ertele(a, "3").status_code, 403)
        self.client.logout()
        r = self.ertele(a, "3")
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse(settings.LOGIN_URL), r.url)
        a.refresh_from_db()
        self.assertEqual((a.sonraki_adim_tarihi, a.aktiviteler.count()), (gun(-1, self.bugun), 0))

    def test_csrf_korumali(self):
        a = self.takip(-1)
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.su)
        self.assertEqual(c.post(reverse("core:aday_ertele", args=[a.pk]), {"gun": "3"}).status_code, 403)

    def test_next_yerel_ise_oraya_doner_dis_adrese_gitmez(self):
        a = self.takip(-1)
        hedef = f"/crm/?gorunum=bugun&ulke={self.tr.pk}#aday-{a.pk}"
        self.assertRedirects(self.ertele(a, "1", next=hedef), hedef, fetch_redirect_response=False)
        self.assertRedirects(self.ertele(a, "1", next="https://example.com/x"), "/crm/?gorunum=bugun", fetch_redirect_response=False)

    def test_tarihi_olmayan_aday_degismez(self):
        a = self.aday("ERT-TARIHSIZ")
        self.ertele(a, "3")
        a.refresh_from_db()
        self.assertEqual((a.sonraki_adim_tarihi, a.aktiviteler.count()), (None, 0))


class ErtelemeNotuTest(Temel):
    """Erteleme notu temas sayılmaz: son aktivite, "hiç temas yok" ve "30+ gün sessiz" değişmez; not adayın geçmişinde görünür."""

    def setUp(self):
        self.client.force_login(self.su)
        self.bugun = tr_bugun()

    def takip(self, unvan, temas_gun_once=None, tur=T.WHATSAPP):
        a = self.aday(unvan, sonraki_adim_tarihi=gun(-2, self.bugun))
        if temas_gun_once is not None:
            AdayAktivite.objects.create(aday=a, tarih=gun(-temas_gun_once, self.bugun), tur=tur, aciklama="fiyat listesi gönderildi")
        return a

    def ertele(self, a):
        self.assertEqual(self.client.post(reverse("core:aday_ertele", args=[a.pk]), {"gun": "3"}).status_code, 302)

    def panel_satirlari(self, a):
        """Aynı adayın iki sekmedeki satırı."""
        for satirlar in (crm_ozet.bugun(self.bugun)["satirlar"], crm_ozet.ozet(None, self.bugun)["satirlar"]):
            yield next(s for s in satirlar if s["pk"] == a.pk)

    def test_ertele_sonrasi_son_aktivite_degismez(self):
        a = self.takip("SON-AKT", 5)
        onceki = [(s["son_akt_tarih"], s["son_akt_tur"], s["son_akt_aciklama"], s["akt_sayisi"]) for s in self.panel_satirlari(a)]
        self.ertele(a)
        sonraki = [(s["son_akt_tarih"], s["son_akt_tur"], s["son_akt_aciklama"], s["akt_sayisi"]) for s in self.panel_satirlari(a)]
        self.assertEqual(sonraki, onceki)
        self.assertEqual(sonraki[0], (gun(-5, self.bugun), T.WHATSAPP, "fiyat listesi gönderildi", 1))
        r = self.client.get(reverse("core:crm_ozet"), {"gorunum": "bugun"})
        self.assertContains(r, "fiyat listesi gönderildi")
        self.assertNotContains(r, "Takip ertelendi: ")

    def test_40_gun_once_temas_edilen_ertelenince_hala_sessiz(self):
        a = self.takip("SESSIZ", 40)
        self.ertele(a)
        for s in self.panel_satirlari(a):
            self.assertIn("uzun_sessizlik", s["uyari_kodlari"])
        self.assertEqual(crm_ozet.ozet(None, self.bugun)["kpi"]["uzun_sessizlik"], 1)

    def test_hic_temas_edilmeyen_ertelenince_hala_temassiz(self):
        a = self.takip("TEMASSIZ")
        self.ertele(a)
        for s in self.panel_satirlari(a):
            self.assertIn("hic_temas_yok", s["uyari_kodlari"])
            self.assertIsNone(s["son_akt_tarih"])

    def test_elle_yazilan_not_sayilmaya_devam_eder(self):
        a = self.takip("ELLE-NOT", 40)
        AdayAktivite.objects.create(aday=a, tarih=self.bugun, tur=T.NOT, aciklama="Müşteri takip istemedi, sonra aranacak")
        for s in self.panel_satirlari(a):
            self.assertEqual((s["son_akt_tarih"], s["son_akt_tur"]), (self.bugun, T.NOT))
            self.assertNotIn("uzun_sessizlik", s["uyari_kodlari"])

    def test_not_adayin_aktivite_gecmisinde_gorunur(self):
        a = self.takip("GECMIS", 5)
        self.ertele(a)
        self.assertContains(self.client.get(reverse("core:aday_musteri_detay", args=[a.pk])), "Takip ertelendi:")

    def test_erteleme_notlariyla_sorgu_sayisi_sabit(self):
        for i in range(3):
            self.ertele(self.takip(f"S{i}", i + 1))
        with self.assertNumQueries(1):
            self.assertEqual(len(crm_ozet.bugun(self.bugun)["satirlar"]), 3)
        for i in range(3, 12):
            self.ertele(self.takip(f"S{i}", i + 1))
        with self.assertNumQueries(1):
            self.assertEqual(len(crm_ozet.bugun(self.bugun)["satirlar"]), 12)
