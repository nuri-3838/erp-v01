"""Kullanıcı yönetimi + modül/menü testleri (Adım 2-2.5)."""
import re

from django.contrib.auth import password_validation
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.dogrulama import tc_gecerli, telefon_dogrula, telefon_kanonik
from core.models import EkranYetki, Profil

GECERLI_TC = "10000000146"
GUCLU_SIFRE = "Abc12345!"


class TcDogrulamaTest(SimpleTestCase):
    def test_gecerli(self):
        self.assertTrue(tc_gecerli(GECERLI_TC))

    def test_gecersizler(self):
        for tc in ["12345678901", "00000000000", "1234567890",
                   "abcdefghijk", "1000000014", "100000001460"]:
            with self.subTest(tc=tc):
                self.assertFalse(tc_gecerli(tc))


class TelefonTest(SimpleTestCase):
    def test_gecerli_formatlar_kanonik_plus90(self):
        for giris in ["+905327024005", "905327024005", "05327024005",
                      "5327024005", "+90 532 702 40 05", "(0532) 702-40-05"]:
            with self.subTest(giris=giris):
                telefon_dogrula(giris)
                self.assertEqual(telefon_kanonik(giris), "+905327024005")

    def test_gecersizler(self):
        for giris in ["123", "12345678901234", "abc", ""]:
            with self.subTest(giris=giris):
                with self.assertRaises(ValidationError):
                    telefon_dogrula(giris)


class SifreKuraliTest(SimpleTestCase):
    def test_zayif_reddedilir(self):
        for s in ["abc", "abcdefgh", "ABCDEFGH", "abcd1234", "Abcd1234"]:
            with self.subTest(sifre=s):
                with self.assertRaises(ValidationError):
                    password_validation.validate_password(s)

    def test_guclu_gecer(self):
        password_validation.validate_password(GUCLU_SIFRE)


class KullaniciYonetimTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.yonetici = User.objects.create_superuser("yonetici", password="x")
        cls.normal = User.objects.create_user("normal", password="x")

    def _veri(self, **degis):
        data = {
            "tc": GECERLI_TC, "isim": "nuri", "soyisim": "özer",
            "email": "NURI@X.COM", "telefon": "0532 123 45 67",
            "sifre": GUCLU_SIFRE, "yonetici": "on",
        }
        data.update(degis)
        return data

    def test_giris_yapmadan_kapali(self):
        r = self.client.get(reverse("core:kullanici_listesi"))
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login/", r.url)

    def test_yonetici_olmayan_giremez(self):
        self.client.force_login(self.normal)
        self.assertEqual(self.client.get(reverse("core:kullanici_listesi")).status_code, 403)
        self.assertEqual(self.client.get(reverse("core:kullanici_ekle")).status_code, 403)
        self.assertEqual(self.client.get(reverse("core:kullanici_yetkileri")).status_code, 403)

    def test_yonetici_girebilir(self):
        self.client.force_login(self.yonetici)
        self.assertEqual(self.client.get(reverse("core:kullanici_listesi")).status_code, 200)
        self.assertEqual(self.client.get(reverse("core:kullanici_yetkileri")).status_code, 200)

    def test_ayarlar_modulu_yalnizca_yoneticiye_menude(self):
        # Yönetici: Ayarlar modülü + ekranları menüde
        self.client.force_login(self.yonetici)
        r = self.client.get(reverse("core:fis_ekle"))
        self.assertContains(r, "Ayarlar")
        self.assertContains(r, "Kullanıcılar")
        self.assertContains(r, "Kullanıcı Yetkileri")
        # Normal kullanıcı (fiş ekranına yetkili): Ayarlar modülü menüde YOK
        EkranYetki.objects.create(kullanici=self.normal, ekran_kod="fis_listesi")
        self.client.force_login(self.normal)
        r = self.client.get(reverse("core:fis_ekle"))
        self.assertNotContains(r, "Kullanıcılar")
        self.assertNotContains(r, "Kullanıcı Yetkileri")

    def test_kullanici_olusturma_isim_buyuk_email_kucuk(self):
        self.client.force_login(self.yonetici)
        r = self.client.post(reverse("core:kullanici_ekle"), self._veri())
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username=GECERLI_TC)
        self.assertEqual(u.first_name, "NURİ")
        self.assertEqual(u.last_name, "ÖZER")
        self.assertEqual(u.email, "nuri@x.com")
        self.assertTrue(u.check_password(GUCLU_SIFRE))
        self.assertEqual(u.profil.telefon, "+905321234567")
        self.assertTrue(u.profil.yonetici)

    def test_uluslararasi_telefon_kabul(self):
        self.client.force_login(self.yonetici)
        r = self.client.post(reverse("core:kullanici_ekle"),
                             self._veri(telefon="+90 532 702 40 05"))
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username=GECERLI_TC)
        self.assertEqual(u.profil.telefon, "+905327024005")

    def test_sade_telefon_da_plus90_saklanir(self):
        self.client.force_login(self.yonetici)
        r = self.client.post(reverse("core:kullanici_ekle"),
                             self._veri(telefon="5327024005"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(
            User.objects.get(username=GECERLI_TC).profil.telefon, "+905327024005"
        )

    def test_zayif_sifre_reddedilir_turkce(self):
        self.client.force_login(self.yonetici)
        r = self.client.post(reverse("core:kullanici_ekle"), self._veri(sifre="abc"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "içermeli")
        self.assertFalse(User.objects.filter(username=GECERLI_TC).exists())

    def test_gecersiz_tc_reddedilir(self):
        self.client.force_login(self.yonetici)
        r = self.client.post(reverse("core:kullanici_ekle"), self._veri(tc="12345678901"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Geçersiz TC")
        self.assertEqual(User.objects.filter(username="12345678901").count(), 0)

    def test_pasif_yapma(self):
        self.client.force_login(self.yonetici)
        self.client.post(reverse("core:kullanici_ekle"), self._veri())
        u = User.objects.get(username=GECERLI_TC)
        r = self.client.post(reverse("core:kullanici_duzenle", args=[u.pk]), {
            "isim": "nuri", "soyisim": "özer", "email": "nuri@x.com",
            "telefon": "05321234567", "yonetici": "on", "sifre": "",
        })
        self.assertEqual(r.status_code, 302)
        u.refresh_from_db()
        self.assertFalse(u.is_active)

    def test_menude_isim_soyisim_gorunur(self):
        u = User.objects.create_user("adsoyad", password="x",
                                     first_name="NURİ", last_name="ÖZER")
        EkranYetki.objects.create(kullanici=u, ekran_kod="fis_listesi")
        self.client.force_login(u)
        r = self.client.get(reverse("core:fis_ekle"))
        self.assertContains(r, "NURİ ÖZER")


class TcIstegeBagliTest(TestCase):
    """TC isteğe bağlı: boşsa giriş adı = e-posta; doluysa eski kural (11 hane + sağlama) aynen."""

    @classmethod
    def setUpTestData(cls):
        cls.yonetici = User.objects.create_superuser("yonetici", password="x")

    def setUp(self):
        self.client.force_login(self.yonetici)

    def _veri(self, **degis):
        data = {"tc": "", "isim": "ali", "soyisim": "yılmaz", "email": "Ali.Yilmaz@Ornek.com",
                "telefon": "0532 123 45 67", "sifre": GUCLU_SIFRE}
        data.update(degis)
        return data

    def _ekle(self, **degis):
        return self.client.post(reverse("core:kullanici_ekle"), self._veri(**degis))

    def test_form_tc_alani_zorunlu_degil(self):
        r = self.client.get(reverse("core:kullanici_ekle"))
        girdi = re.search(r'<input[^>]*name="tc"[^>]*>', r.content.decode()).group(0)
        self.assertNotIn("required", girdi)
        self.assertContains(r, "e-posta adresiyle giriş yapar")

    def test_tc_bos_eposta_giris_adi_olur(self):
        r = self._ekle()
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username="ali.yilmaz@ornek.com")
        self.assertEqual((u.email, u.last_name), ("ali.yilmaz@ornek.com", "YILMAZ"))
        self.assertTrue(u.check_password(GUCLU_SIFRE))

    def test_tc_ve_eposta_bos_hata(self):
        r = self._ekle(email="")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "TC boşsa e-posta zorunlu")
        self.assertEqual(User.objects.count(), 1)

    def test_ayni_eposta_ikinci_kez_reddedilir(self):
        self._ekle()
        r = self._ekle(email="ALI.YILMAZ@ornek.com")
        self.assertContains(r, "zaten var")
        self.assertEqual(User.objects.count(), 2)

    def test_gecersiz_tc_epostaya_dusmez_kayit_olmaz(self):
        r = self._ekle(tc="12345678901")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Geçersiz TC")
        self.assertEqual(User.objects.count(), 1)

    def test_gecerli_tc_giris_adi_tc_eposta_bos_olabilir(self):
        r = self._ekle(tc=GECERLI_TC, email="")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(User.objects.filter(username=GECERLI_TC).exists())

    def _duzenle(self, u, **degis):
        data = {"isim": "ali", "soyisim": "yılmaz", "email": u.email, "telefon": "05321234567", "sifre": "", "aktif": "on"}
        data.update(degis)
        return self.client.post(reverse("core:kullanici_duzenle", args=[u.pk]), data)

    def test_eposta_kullanicisinda_eposta_degisince_giris_adi_degisir(self):
        self._ekle()
        u = User.objects.get(username="ali.yilmaz@ornek.com")
        self.assertContains(self.client.get(reverse("core:kullanici_duzenle", args=[u.pk])), "Giriş adı (e-posta)")
        self.assertEqual(self._duzenle(u, email="Yeni@Ornek.com").status_code, 302)
        u.refresh_from_db()
        self.assertEqual((u.username, u.email), ("yeni@ornek.com", "yeni@ornek.com"))

    def test_eposta_kullanicisinda_eposta_bosaltilamaz(self):
        self._ekle()
        u = User.objects.get(username="ali.yilmaz@ornek.com")
        r = self._duzenle(u, email="")
        self.assertContains(r, "TC boşsa e-posta zorunlu")
        u.refresh_from_db()
        self.assertEqual(u.username, "ali.yilmaz@ornek.com")

    def test_tc_kullanicisinda_giris_adi_degismez(self):
        self._ekle(tc=GECERLI_TC)
        u = User.objects.get(username=GECERLI_TC)
        self.assertEqual(self._duzenle(u, email="").status_code, 302)
        u.refresh_from_db()
        self.assertEqual(u.username, GECERLI_TC)

    def test_eposta_ile_giris_buyuk_harfle_de_calisir(self):
        self._ekle()
        self.client.logout()
        r = self.client.post(reverse("login"), {"username": "Ali.Yilmaz@Ornek.com", "password": GUCLU_SIFRE})
        self.assertEqual(r.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_giris_adi_epostasindan_farkli_hesabin_adi_degismez(self):
        u = User.objects.create_user("eski@hesap.com", password="x", email="baska@hesap.com")
        Profil.objects.create(kullanici=u, telefon="+905321234567")
        self.assertEqual(self._duzenle(u, email="uc@hesap.com").status_code, 302)
        u.refresh_from_db()
        self.assertEqual((u.username, u.email), ("eski@hesap.com", "uc@hesap.com"))
