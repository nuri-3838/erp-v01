"""Stok kartında elle yazılan ``basamak_gosterim`` ("2+2", "4+1"…): DOLUYSA teklif PDF'inde (TR/EN),
stok detayında ve formda o metin çıkar; BOŞSA eski davranış (basamak_sayisi / C-serisi "X+X") aynen sürer.
Excel dökümü bu değeri kullanmaz çünkü sütunlarında zaten Basamak yok (bkz. teklif_siparis_xlsx)."""
import importlib
from decimal import Decimal

from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from core.models import Stok
from core.services.stok import stok_guncelle, stok_olustur
from core.tests import test_satis_teklif as _st      # modül olarak: sınıfı bu dosyaya almak testlerini tekrar koşturur
from core.views import _basamak_goster, satis_teklif_pdf_baglam


class BasamakGosterimTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        _st.SatisTeklifTest.setUpTestData.__func__(cls)      # aynı kurulum (cari, kategori, a21, c22…), testleri tekrar koşmadan
        cls.cs = stok_olustur(
            ad="cs merdiven", kategori_id=cls.kat.pk, uretim_birimi_id=cls.birim.pk,
            fatura_birimi_id=cls.birim.pk, kdv_id=cls.kdv.pk, satis_urunu=True,
            model_kodu="cs22", basamak_sayisi=4, fiyat_try="9000", kullanici=cls.yon)

    _post_govde = _st.SatisTeklifTest._post_govde
    _son_teklif = _st.SatisTeklifTest._son_teklif

    def _guncelle(self, stok, **degisim):
        return stok_guncelle(
            stok, ad=stok.ad, uretim_birimi_id=stok.uretim_birimi_id, fatura_birimi_id=stok.fatura_birimi_id,
            cevirici=stok.cevirici, kdv_id=stok.kdv_id, satis_urunu=True, model_kodu=stok.model_kodu,
            basamak_sayisi=stok.basamak_sayisi, kullanici=self.yon, **degisim)

    def test_bos_ise_eski_davranis_aynen(self):
        self.assertEqual(self.cs.basamak_gosterim, "")
        self.assertEqual(_basamak_goster(self.cs), "4")                      # CS serisi: bugünkü sonuç (sayı)
        self.assertEqual(_basamak_goster(self.a21), "3")
        c66 = Stok(model_kodu="C66", basamak_sayisi=12)
        self.assertEqual(_basamak_goster(c66), "6+6")                        # çift çıkışlı C serisi türetmesi bozulmadı
        self.assertIsNone(_basamak_goster(Stok(model_kodu="X1", basamak_sayisi=None)))
        self.assertEqual(_basamak_goster(Stok(model_kodu="C66", basamak_sayisi=12, basamak_gosterim="   ")), "6+6")   # yalnız boşluk = boş

    def test_dolu_ise_o_metin_cikar(self):
        self.assertEqual(_basamak_goster(Stok(model_kodu="CS22", basamak_sayisi=4, basamak_gosterim="2+2")), "2+2")
        self.assertEqual(_basamak_goster(Stok(model_kodu="C66", basamak_sayisi=12, basamak_gosterim="4+1")), "4+1")   # C serisini de ezer
        self.assertEqual(_basamak_goster(Stok(model_kodu="Z", basamak_sayisi=None, basamak_gosterim="3+2")), "3+2")   # sayı olmasa da

    def test_servis_kaydeder_temizler_ve_satis_degilse_siler(self):
        self._guncelle(self.cs, basamak_gosterim="  2 +2 ")
        self.cs.refresh_from_db()
        self.assertEqual(self.cs.basamak_gosterim, "2 +2")                   # kenar boşluğu atılır, içerik aynen
        self._guncelle(self.cs, basamak_gosterim="2+2")
        self.cs.refresh_from_db()
        self.assertEqual(self.cs.basamak_gosterim, "2+2")
        self.assertEqual(self.cs.basamak_sayisi, 4)                          # sayı alanına dokunulmaz
        self._guncelle(self.cs)                                              # gönderilmezse boşalır (diğer teklif alanlarıyla aynı kural)
        self.cs.refresh_from_db()
        self.assertEqual(self.cs.basamak_gosterim, "")

    def test_pdf_tr_ve_en_dolu_metin_bos_ise_sayi(self):
        self._guncelle(self.c22, basamak_gosterim="4+1")                     # c22: sayı 4, gösterim 4+1
        self.client.force_login(self.yon)
        self.client.post(reverse("core:satis_teklif_ekle"), self._post_govde())
        ts = self._son_teklif()
        for dil in ("tr", "en"):
            kalemler = list(ts.kalemler.filter(silindi=False).select_related("stok"))
            html = render_to_string("core/satis_teklif_pdf.html", {
                "ts": ts, "kalemler": kalemler, "sat_teklif": True,
                **satis_teklif_pdf_baglam(ts, kalemler, dil, self.yon)})
            self.assertIn('<span class="dg">4+1</span>', html, dil)         # dolu: elle yazılan
            self.assertNotIn('<span class="dg">4</span>', html, dil)        # eski sayı çıkmaz
            self.assertIn('<span class="dg">3</span>', html, dil)           # boş olan a21: bugünkü sonuç

    def test_stok_formu_alani_gosterir_kaydeder_ve_detayda_gorunur(self):
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:stok_duzenle", args=[self.cs.pk]))
        self.assertContains(r, "Basamak Gösterimi")
        self.assertContains(r, 'name="basamak_gosterim"')
        form = r.context["form"]
        self.assertIn("basamak_gosterim", form.fields)
        veri = {"ad": self.cs.ad, "uretim_birimi": self.birim.pk, "fatura_birimi": self.birim.pk, "cevirici": "1",
                "kdv": self.kdv.pk, "satis_urunu": "on", "model_kodu": "CS22", "basamak_sayisi": "4",
                "basamak_gosterim": "2+2"}
        self.assertEqual(self.client.post(reverse("core:stok_duzenle", args=[self.cs.pk]), veri).status_code, 302)
        self.cs.refresh_from_db()
        self.assertEqual(self.cs.basamak_gosterim, "2+2")
        self.assertContains(self.client.get(reverse("core:stok_detay", args=[self.cs.pk])), "Basamak Gösterimi")
        r = self.client.post(reverse("core:stok_duzenle", args=[self.cs.pk]), veri | {"basamak_gosterim": "x" * 21})
        self.assertEqual(r.status_code, 200)                                 # 20 karakter sınırı

    def test_veri_migration_yalniz_eslesen_kartlara_yazar(self):
        mig = importlib.import_module("core.migrations.0264_cs_basamak_gosterim_veri")
        from django.apps import apps
        # Eşleşme (id VE model kodu) yok → hiçbir kart değişmez.
        mig.yaz(apps, None)
        self.assertEqual(Stok.objects.exclude(basamak_gosterim="").count(), 0)
        # 239–244 numaralı kart CS22–CS77 ise yazılır; gösterimi dolu olan ezilmez; başka kart değişmez.
        diger = Stok.objects.exclude(pk=self.cs.pk).first()
        Stok.objects.filter(pk=self.cs.pk).update(model_kodu="CS33")
        eski_pk = self.cs.pk
        mig.CS_GOSTERIM = ((eski_pk, "CS33", "3+3"), (diger.pk, "YOK", "9+9"))
        try:
            mig.yaz(apps, None)
            self.assertEqual(Stok.objects.get(pk=eski_pk).basamak_gosterim, "3+3")
            self.assertEqual(Stok.objects.get(pk=diger.pk).basamak_gosterim, "")
            Stok.objects.filter(pk=eski_pk).update(basamak_gosterim="elle")
            mig.yaz(apps, None)
            self.assertEqual(Stok.objects.get(pk=eski_pk).basamak_gosterim, "elle")
        finally:
            importlib.reload(mig)
