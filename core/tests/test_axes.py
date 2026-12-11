"""django-axes brute-force kilidi testleri.

Prod'da (DEBUG=False) AXES_ENABLED=True; WSL/dev ve normal test (DEBUG=True) KAPALI.
Bu testler axes davranışını override_settings(AXES_ENABLED=True) ile, küçük eşikle
doğrular: 5 (burada 3) hatalı deneme -> kilit + Türkçe sayfa; başarılı giriş çalışır
ve sayacı sıfırlar. Her testte axes durumu reset() ile temizlenir.
"""
from axes.models import AccessAttempt
from axes.utils import reset
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(
    AXES_ENABLED=True,
    AXES_FAILURE_LIMIT=3,
    AXES_LOCKOUT_PARAMETERS=[["username", "ip_address"]],
    AXES_RESET_ON_SUCCESS=True,
    AXES_LOCKOUT_TEMPLATE="registration/kilitlendi.html",
)
class AxesKilitTest(TestCase):
    def setUp(self):
        reset()
        User.objects.create_user("denek", password="Denek!2026x")

    def tearDown(self):
        reset()

    def _giris(self, sifre):
        return self.client.post(reverse("login"),
                                {"username": "denek", "password": sifre})

    def test_dogru_giris_calisir(self):
        r = self._giris("Denek!2026x")
        self.assertEqual(r.status_code, 302)            # başarılı -> yönlendirme

    def test_esik_asilinca_kilit_ve_turkce_mesaj(self):
        for _ in range(3):                              # eşik = 3 hatalı
            self._giris("yanlis")
        r = self._giris("yanlis")                       # kilitli
        self.assertEqual(r.status_code, 429)
        self.assertContains(r, "Çok fazla hatalı", status_code=429)
        self.assertContains(r, "30 dakika", status_code=429)
        # Kilitliyken DOĞRU şifre bile girilemez
        r2 = self._giris("Denek!2026x")
        self.assertEqual(r2.status_code, 429)

    def test_basarili_giris_sayaci_sifirlar(self):
        self._giris("yanlis")
        self._giris("yanlis")                           # 2 hata (eşik 3, henüz kilit yok)
        self.assertEqual(self._giris("Denek!2026x").status_code, 302)  # başarı -> sıfır
        self.client.logout()
        # Sayaç sıfırlandı: tek hata kilitlemez
        self.assertNotEqual(self._giris("yanlis").status_code, 429)

    def test_elle_reset_kilidi_acar(self):
        for _ in range(4):
            self._giris("yanlis")
        self.assertEqual(self._giris("yanlis").status_code, 429)       # kilitli
        reset()                                         # = manage.py axes_reset
        self.assertEqual(self._giris("Denek!2026x").status_code, 302)  # açıldı


class AxesVarsayilanKapaliTest(TestCase):
    """DEBUG=True (test ortamı) varsayılanında axes KAPALI: normal giriş bozulmaz."""
    def test_normal_test_ortaminda_kilit_yok(self):
        User.objects.create_user("u2", password="Parola!2026")
        for _ in range(8):  # axes kapalı olduğundan çok hata bile kilitlemez
            self.client.post(reverse("login"), {"username": "u2", "password": "x"})
        r = self.client.post(reverse("login"), {"username": "u2", "password": "Parola!2026"})
        self.assertEqual(r.status_code, 302)            # giriş hâlâ çalışıyor


OFIS, DISARIDAKI = "203.0.113.10", "198.51.100.77"


@override_settings(AXES_ENABLED=True, GIRIS_IP_HATA_SINIRI=8, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class GirisIpKilidiTest(TestCase):
    """CANLI AYARLARLA (kilit kuralı + IP okuma settings'ten; yalnız IP eşiği testte 8): gerçek IP nginx'in X-Real-IP başlığından okunur;
    kullanıcı+IP 5 hatada, aynı IP toplam eşikte kilitlenir; başka IP etkilenmez."""

    def setUp(self):
        reset()
        User.objects.create_user("gercek", password="Dogru!2026x")
        User.objects.create_user("ofisteki", password="Dogru!2026x")

    def tearDown(self):
        reset()

    def giris(self, ad, sifre="yanlis", ip=OFIS, uzak="127.0.0.1", **meta):
        """Varsayılan: istek nginx'ten gelir (REMOTE_ADDR 127.0.0.1), gerçek istemci X-Real-IP'de."""
        self.client.logout()
        if ip is not None:
            meta["HTTP_X_REAL_IP"] = ip
        return self.client.post(reverse("login"), {"username": ad, "password": sifre}, REMOTE_ADDR=uzak, **meta)

    def kayitli_ipler(self):
        return sorted(set(AccessAttempt.objects.values_list("ip_address", flat=True)))

    def test_guvenilir_proxy_basligi_okunur(self):
        self.giris("gercek", ip=OFIS, HTTP_X_FORWARDED_FOR="9.9.9.9, " + OFIS)
        self.assertEqual(self.kayitli_ipler(), [OFIS])

    def test_proxy_disindan_gelen_sahte_baslik_yok_sayilir(self):
        self.giris("gercek", ip="9.9.9.9", uzak=DISARIDAKI, HTTP_X_FORWARDED_FOR="8.8.8.8")
        self.assertEqual(self.kayitli_ipler(), [DISARIDAKI])

    def test_gecersiz_ya_da_eksik_baslikta_baglanti_adresi_kullanilir(self):
        self.giris("gercek", ip="abc")
        self.giris("gercek", ip=None, HTTP_X_FORWARDED_FOR="8.8.8.8")
        self.assertEqual(self.kayitli_ipler(), ["127.0.0.1"])

    def test_sahte_baslik_degistirerek_kilitten_kacilamaz(self):
        for i in range(5):
            r = self.giris("gercek", ip=f"10.0.0.{i}", uzak=DISARIDAKI)
        self.assertEqual(r.status_code, 429)

    def test_ayni_kullanici_ve_ip_5_hatada_kilitlenir(self):
        for _ in range(4):
            self.assertEqual(self.giris("gercek").status_code, 200)
        self.assertEqual(self.giris("gercek").status_code, 429)
        self.assertEqual(self.giris("gercek", "Dogru!2026x").status_code, 429)

    def test_ayni_ipteki_baska_kullanici_5_hatadan_etkilenmez(self):
        for _ in range(5):
            self.giris("gercek")
        self.assertEqual(self.giris("ofisteki", "Dogru!2026x").status_code, 302)

    def test_ayni_ipden_farkli_kullanici_adlari_kilitlenir(self):
        for i in range(7):
            self.assertEqual(self.giris(f"deneme{i}").status_code, 200, i)
        self.assertEqual(self.giris("deneme7").status_code, 429)                       # 8. hata: IP kilitlendi
        self.assertEqual(self.giris("hic-denenmemis").status_code, 429)
        self.assertEqual(self.giris("ofisteki", "Dogru!2026x").status_code, 429)       # o IP'den doğru şifre de giremez

    def test_baska_ipden_dogru_giris_engellenmez(self):
        for i in range(8):
            self.giris(f"deneme{i}")
        for _ in range(5):
            self.giris("gercek", ip=DISARIDAKI)                                        # saldırgan gerçek kullanıcı adını da dener
        self.assertEqual(self.giris("gercek", ip=DISARIDAKI).status_code, 429)
        self.assertEqual(self.giris("gercek", "Dogru!2026x", ip="192.0.2.5").status_code, 302)

    def test_basarili_giris_ip_toplamini_sifirlamaz(self):
        for i in range(7):
            self.giris(f"deneme{i}")
        self.assertEqual(self.giris("ofisteki", "Dogru!2026x").status_code, 302)       # kendi hesabıyla girmek sayacı silmez
        self.assertEqual(self.giris("deneme7").status_code, 429)

    def test_yonetim_paneli_girisi_de_ayni_kurala_tabi(self):
        for i in range(8):
            r = self.client.post(reverse("admin:login"), {"username": f"deneme{i}", "password": "x"}, REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP=OFIS)
        self.assertEqual(r.status_code, 429)
