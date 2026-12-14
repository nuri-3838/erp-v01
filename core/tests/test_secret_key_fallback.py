"""SECRET_KEY döndürme: settings SECRET_KEY_FALLBACKS'i .env'den okur ve eski anahtarla açılmış oturum
yeni anahtar + fallback ile geçerli kalır (kullanıcı oturumdan atılmaz). Anahtar DEĞERLERİ hiçbir
çıktıya yazılmaz; testler yalnız sahte değerlerle çalışır."""
import importlib
import os
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

ESKI = "eski-anahtar-" + "a" * 40
YENI = "yeni-anahtar-" + "b" * 40


class AnahtarListesiTest(SimpleTestCase):
    def test_virgullu_liste_ayrisir_bosluk_ve_bos_ogeler_atilir(self):
        from config.settings import anahtar_listesi
        self.assertEqual(anahtar_listesi(" a , b ,, c,"), ["a", "b", "c"])

    def test_bos_veya_tanimsiz_bos_liste(self):
        from config.settings import anahtar_listesi
        self.assertEqual(anahtar_listesi(""), [])
        self.assertEqual(anahtar_listesi(None), [])

    def test_settings_ortam_degiskeninden_okur(self):
        """settings modülü yeniden yüklenince DJANGO_SECRET_KEY_FALLBACKS -> SECRET_KEY_FALLBACKS."""
        import config.settings as s
        env = {"DJANGO_SECRET_KEY": YENI, "DJANGO_SECRET_KEY_FALLBACKS": f"{ESKI}, ikinci-eski"}
        try:
            with mock.patch.dict(os.environ, env):
                yeni = importlib.reload(s)
                self.assertEqual(yeni.SECRET_KEY, YENI)
                self.assertEqual(yeni.SECRET_KEY_FALLBACKS, [ESKI, "ikinci-eski"])
            with mock.patch.dict(os.environ, {"DJANGO_SECRET_KEY": YENI}):
                os.environ.pop("DJANGO_SECRET_KEY_FALLBACKS", None)
                self.assertEqual(importlib.reload(s).SECRET_KEY_FALLBACKS, [])
        finally:
            importlib.reload(s)  # ortamı eski haline getir


class OturumDonmeTest(TestCase):
    """Eski anahtarla açılmış oturum, anahtar döndürülünce fallback varken geçerli; yokken düşer."""

    @classmethod
    def setUpTestData(cls):
        cls.kullanici = User.objects.create_user("rotasyon_test", password="Test-Parola-123")

    def _giris_eski_anahtarla(self):
        with override_settings(SECRET_KEY=ESKI, SECRET_KEY_FALLBACKS=[]):
            self.assertTrue(self.client.login(username="rotasyon_test", password="Test-Parola-123"))

    def _oturum_acik_mi(self):
        yanit = self.client.get("/")
        return yanit.wsgi_request.user.is_authenticated

    def test_fallback_varken_oturum_korunur(self):
        self._giris_eski_anahtarla()
        with override_settings(SECRET_KEY=YENI, SECRET_KEY_FALLBACKS=[ESKI]):
            self.assertTrue(self._oturum_acik_mi())

    def test_fallback_yokken_oturum_duser(self):
        """Fallback kaldırılınca eski anahtarla açılan oturumlar geçersiz olur (planlanan süre sonu davranışı)."""
        self._giris_eski_anahtarla()
        with override_settings(SECRET_KEY=YENI, SECRET_KEY_FALLBACKS=[]):
            self.assertFalse(self._oturum_acik_mi())

    def test_yeni_anahtarla_acilan_oturum_normal_calisir(self):
        with override_settings(SECRET_KEY=YENI, SECRET_KEY_FALLBACKS=[ESKI]):
            self.assertTrue(self.client.login(username="rotasyon_test", password="Test-Parola-123"))
            self.assertTrue(self._oturum_acik_mi())

    def test_projede_fallback_ayari_tanimli(self):
        self.assertTrue(hasattr(settings, "SECRET_KEY_FALLBACKS"))
        self.assertIsInstance(settings.SECRET_KEY_FALLBACKS, list)
