"""Django yönetim panelinin yolu ``ADMIN_URL`` ayarından gelir: ayarlanınca eski ``/admin/`` yolu 404, yeni yol giriş sayfası."""
import importlib

from django.test import TestCase, override_settings
from django.urls import clear_url_caches, reverse

import config.urls


def url_haritasini_yenile():
    """URL listesi modül yüklenirken kurulur; ayar değişince yeniden yüklemek gerekir."""
    importlib.reload(config.urls)
    clear_url_caches()


class AdminAdresiTest(TestCase):
    def test_varsayilan_admin_yolu(self):
        self.assertEqual(reverse("admin:index"), "/admin/")
        self.assertEqual(self.client.get("/admin/login/").status_code, 200)

    def test_admin_url_ayarliyken_eski_yol_404_yeni_yol_giris_sayfasi(self):
        self.addCleanup(url_haritasini_yenile)               # ayar geri alındıktan SONRA çalışır
        with override_settings(ADMIN_URL="yonetim-deneme/"):
            url_haritasini_yenile()
            for eski in ("/admin/", "/admin/login/", "/admin/auth/user/"):
                self.assertEqual(self.client.get(eski).status_code, 404, eski)
            self.assertEqual(reverse("admin:index"), "/yonetim-deneme/")
            r = self.client.get("/yonetim-deneme/login/")
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'name="password"')
            r = self.client.get("/yonetim-deneme/")
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.url.startswith("/yonetim-deneme/login/"))
