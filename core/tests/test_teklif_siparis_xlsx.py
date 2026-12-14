"""Teklif / Proforma / Sipariş Excel dökümü (core/services/teklif_siparis_xlsx.py, view teklif_siparis_xlsx): sade 7 sütun
(Model Kodu, Ürün Adı, Paket İçi Adet, Adet, Net Birim Fiyat, Birim Brüt KG, Birim CBM), toplam satırı YOK, PDF ile aynı veri kaynağı, TR/EN, sayısal hücre tipleri, yetki."""
import datetime
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from core.models import (
    Birim, Cari, HesapPlani, KdvOrani, Kategori, TanimSecenegi, TeklifSiparis, TeklifSiparisKalem,
)
from core.services.stok import stok_olustur

_BASLIK_TR = ["Model Kodu", "Ürün Adı", "Paket İçi Adet", "Adet", "Net Birim Fiyat (TRY)", "Birim Brüt KG", "Birim CBM"]
_TOPLAM_ETIKETLERI = {
    "Ara toplam", "Ara toplam (iskonto sonrası)", "İskonto toplamı", "KDV toplamı", "Genel toplam", "Tevkifat (−)", "Ödenecek",
    "Subtotal", "Subtotal (after discount)", "Discount total", "VAT total", "Grand total",
}


def _hesap(kod, ad):
    return HesapPlani.objects.create(hesap_kodu=kod, hesap_adi=ad, rapor_grubu="BILANCO", rapor_kalemi="DV", parasal=True)


def _secenek(kategori, **f):
    return TanimSecenegi.objects.filter(silindi=False, kategori=kategori, **f).first()


class TeklifSiparisXlsxTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.yon = User.objects.create_superuser("xlyon", password="x")
        cls.bos = User.objects.create_user("xlbos", password="x")
        _hesap("120.01", "MÜŞTERİ XLSX")
        cls.cari = Cari.objects.create(kod="X1", unvan="MÜŞTERİ XLSX", muhasebe_kodu="120.01", para_birimi="USD",
                                       created_by=cls.yon, updated_by=cls.yon)
        ust = Kategori.objects.create(kod="152", ad="MAMUL", created_by=cls.yon, updated_by=cls.yon)
        kat = Kategori.objects.create(kod="10", ad="MERDİVEN", ust=ust, created_by=cls.yon, updated_by=cls.yon)
        birim = Birim.objects.create(ad="ADET", kisa_ad="AD", ondalik=0)
        cls.kdv = KdvOrani.objects.create(oran=Decimal("20"), aciklama="Genel", created_by=cls.yon, updated_by=cls.yon)
        cls.a21 = stok_olustur(ad="a tipi merdiven", kategori_id=kat.pk, uretim_birimi_id=birim.pk, fatura_birimi_id=birim.pk,
                               kdv_id=cls.kdv.pk, satis_urunu=True, model_kodu="a21", basamak_sayisi=3, yukseklik="58",
                               yukleme_40hq=1000, yukleme_20dc=400, fiyat_try="12000", fiyat_usd="350", kullanici=cls.yon)
        cls.a21.ad_en = "Aluminium Platform Stepladder 2+1"
        cls.a21.agirlik, cls.a21.cbm, cls.a21.paket_ici_adet = Decimal("6.5"), Decimal("0.012"), 6
        cls.a21.save(update_fields=["ad_en", "agirlik", "cbm", "paket_ici_adet"])
        cls.c22 = stok_olustur(ad="cift cikisli merdiven", kategori_id=kat.pk, uretim_birimi_id=birim.pk, fatura_birimi_id=birim.pk,
                               kdv_id=cls.kdv.pk, satis_urunu=True, model_kodu="c22", basamak_sayisi=4, fiyat_try="15000", kullanici=cls.yon)
        cls.c22.ad_en = "Double-Sided Aluminium Stepladder 2+2"
        cls.c22.save(update_fields=["ad_en"])                       # ağırlık / CBM / yükleme adedi YOK
        cls.sekil = _secenek("YUKLEME_SEKLI", ad="FOB İZMİR")
        cls.kosul = _secenek("ODEME_KOSULU", ad="PEŞİN")
        cls.tip_40hq = _secenek("YUKLEME_TIPI", kod="40HQ")
        cls.teslim = _secenek("TESLIM_SURESI", ad="SİPARİŞ ONAYI SONRASI 15 İŞ GÜNÜ")

    # --- yardımcılar ---
    def _teklif_olustur(self, **over):
        govde = {
            "cari": self.cari.pk, "tarih": "2026-09-07", "para_birimi": "TRY",
            "yukleme_sekli": self.sekil.pk, "odeme_kosulu": self.kosul.pk,
            "yukleme_tipi": self.tip_40hq.pk, "teslim_suresi": self.teslim.pk, "navlun_tutari": "3.000",
            "form-TOTAL_FORMS": "2", "form-INITIAL_FORMS": "0", "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000",
            "form-0-stok": self.a21.pk, "form-0-dahil": "on", "form-0-iskonto_yuzdesi": "10", "form-0-birim_fiyat": "12.000",
            "form-1-stok": self.c22.pk, "form-1-dahil": "on", "form-1-iskonto_yuzdesi": "0", "form-1-birim_fiyat": "15.000",
        }
        govde.update(over)
        self.client.force_login(self.yon)
        self.client.post(reverse("core:satis_teklif_ekle"), govde)
        return TeklifSiparis.objects.filter(belge_tur="TEKLIF", yon="SATIS", cari=self.cari).latest("id")

    def _belge(self, belge_tur, no, kalemler, yon="SATIS"):
        ts = TeklifSiparis.objects.create(
            belge_tur=belge_tur, yon=yon, cari=self.cari, tarih=datetime.date(2026, 9, 7), para_birimi="USD", belge_no=no,
            gecerlilik_teslim_tarihi=datetime.date(2026, 10, 1), created_by=self.yon, updated_by=self.yon)
        for stok, miktar, fiyat, isk in kalemler:
            TeklifSiparisKalem.objects.create(teklif_siparis=ts, stok=stok, miktar=Decimal(miktar), birim_fiyat=Decimal(fiyat),
                                              iskonto_yuzdesi=Decimal(isk), kdv=self.kdv, created_by=self.yon, updated_by=self.yon)
        return ts

    def _xlsx(self, ts, dil=None, kullanici=None):
        self.client.force_login(kullanici or self.yon)
        return self.client.get(reverse("core:teklif_siparis_xlsx", args=[ts.pk]) + (f"?dil={dil}" if dil else ""))

    def _sayfa(self, yanit):
        """(sayfa, başlık satırı numarası, veri satırları [7'li liste]) — veri satırları ürün adı dolu olduğu sürece."""
        ws = load_workbook(BytesIO(yanit.content)).active
        for r in range(1, ws.max_row + 1):
            if ws.cell(r, 1).value in ("Model Kodu", "Model Code") and ws.cell(r, 2).value in ("Ürün Adı", "Product Name"):
                satirlar, i = [], r + 1
                while ws.cell(i, 2).value is not None:
                    satirlar.append([ws.cell(i, c).value for c in range(1, 8)])
                    i += 1
                return ws, r, satirlar
        self.fail("başlık satırı bulunamadı")

    # --- testler ---
    def test_teklif_tr_yedi_sutun_sira_tipler_ve_toplam_yok(self):
        ts = self._teklif_olustur()
        r = self._xlsx(ts, "tr")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertIn(f'filename="{ts.belge_no}_MUSTERI XLSX.xlsx"', r["Content-Disposition"])             # <BELGE NO>_<CARİ ADI>.xlsx (ASCII yedek)
        ws, baslik, satirlar = self._sayfa(r)
        self.assertEqual(ws.max_column, 7)                                                                # tam 7 sütun (ws.cell okuması sütun yaratır; önce bak)
        self.assertEqual([ws.cell(baslik, c).value for c in range(1, 8)], _BASLIK_TR)                     # bu sırada
        self.assertEqual(len(satirlar), 2)
        a21, c22 = (next(s for s in satirlar if s[0] == m) for m in ("A21", "C22"))
        self.assertEqual(a21[1], self.a21.ad_dil("tr"))                                                   # ad_dil('tr') (kart adı büyük harfe normalize)
        self.assertEqual((a21[2], c22[2]), (6, 1))                                                        # Paket İçi Adet: kartın değeri (A21 = 6, varsayılan 1)
        self.assertIsInstance(a21[2], int)
        self.assertEqual(a21[3], 1)
        self.assertIsInstance(a21[3], int)                                                                # adet tam sayı
        self.assertEqual(Decimal(str(a21[4])), Decimal("10803"))                                          # navlunlu teklif: nakliye dahil (PDF fiyatı)
        self.assertEqual(Decimal(str(c22[4])), Decimal("15000"))                                          # yükleme adedi yok -> PDF gibi net fiyat
        self.assertEqual(Decimal(str(a21[5])), Decimal("6.5"))
        self.assertEqual(Decimal(str(a21[6])), Decimal("0.012"))
        for s in satirlar:
            for sutun in (2, 3, 4):
                self.assertIsInstance(s[sutun], (int, float), f"sayı değil: {s[sutun]!r}")
        self.assertIsNone(c22[5])                                                                         # boş değer = boş hücre
        self.assertIsNone(c22[6])
        satir_a21 = baslik + 1 + satirlar.index(a21)
        self.assertEqual([ws.cell(satir_a21, c).number_format for c in (3, 4, 5, 6, 7)], ["#,##0", "#,##0", "#,##0.00##", "#,##0.00", "0.0000"])
        self.assertTrue(all(ws.cell(baslik, c).font.bold for c in range(1, 8)))                            # başlık kalın
        self.assertEqual(ws.freeze_panes, f"A{baslik + 1}")                                               # başlık dondurulmuş
        # toplam satırı / ek sütun yok: 7 sütun, toplam etiketi yok, tablonun altında sayı yok
        self.assertEqual(ws.max_column, 7)
        tum = [h.value for satir in ws.iter_rows() for h in satir if h.value is not None]
        self.assertFalse(_TOPLAM_ETIKETLERI & {v for v in tum if isinstance(v, str)})
        for satir in ws.iter_rows(min_row=baslik + 1 + len(satirlar)):
            for h in satir:
                self.assertNotIsInstance(h.value, (int, float, Decimal), f"tablo altında sayı: {h.coordinate}")
        # üst blok + not satırları kalır, görsel yok
        metin = " | ".join(str(v) for v in tum)
        for beklenen in (ts.belge_no, "MÜŞTERİ XLSX", "PEŞİN", "FOB İZMİR", "SİPARİŞ ONAYI SONRASI 15 İŞ GÜNÜ", "TRY", "Notlar",
                         "Ürün ve ambalaj ağırlıklarında"):
            self.assertIn(beklenen, metin)
        self.assertEqual(len(ws._images), 0)

    def test_teklif_en_basliklar_ve_ad_en(self):
        ts = self._teklif_olustur()
        r = self._xlsx(ts, "en")
        self.assertEqual(r.status_code, 200)
        self.assertIn(f'filename="{ts.belge_no}_MUSTERI XLSX_EN.xlsx"', r["Content-Disposition"])
        ws, baslik, satirlar = self._sayfa(r)
        self.assertEqual([ws.cell(baslik, c).value for c in range(1, 8)],
                         ["Model Code", "Product Name", "Pcs/Pkg", "Qty", "Net Unit Price (TRY)", "Unit Gross KG", "Unit CBM"])
        self.assertEqual({s[1] for s in satirlar}, {"Aluminium Platform Stepladder 2+1", "Double-Sided Aluminium Stepladder 2+2"})
        self.assertEqual({s[0]: s[2] for s in satirlar}, {"A21": 6, "C22": 1})                            # EN çıktıda da Pcs/Pkg değeri
        self.assertEqual(ws.max_column, 7)
        metin = " | ".join(str(h.value) for satir in ws.iter_rows() for h in satir if h.value is not None)
        self.assertIn(self.sekil.ad_dil("en"), metin)              # seçenekler PDF'teki gibi EN karşılıklarıyla
        self.assertIn(self.kosul.ad_dil("en"), metin)
        self.assertFalse(_TOPLAM_ETIKETLERI & {h.value for satir in ws.iter_rows() for h in satir if isinstance(h.value, str)})

    def test_navlunsuz_teklif_net_birim_fiyat(self):
        ts = self._teklif_olustur(yukleme_tipi="", navlun_tutari="")
        _, _, satirlar = self._sayfa(self._xlsx(ts, "tr"))
        kalemler = {k.stok.model_kodu.upper(): k for k in ts.kalemler.filter(silindi=False)}
        for s in satirlar:
            self.assertEqual(Decimal(str(s[4])), kalemler[s[0]].net_birim_fiyat)
        self.assertEqual(Decimal(str(next(s for s in satirlar if s[0] == "A21")[4])), Decimal("10800"))      # 12000 - %10

    def test_dil_yoksa_turkce(self):
        ts = self._teklif_olustur()
        ws, baslik, _ = self._sayfa(self._xlsx(ts))
        self.assertEqual(ws.cell(baslik, 2).value, "Ürün Adı")

    def test_yetkisiz_kullanici_indiremez(self):
        ts = self._teklif_olustur()
        self.assertNotEqual(self._xlsx(ts, "tr", self.bos).status_code, 200)
        self.client.logout()
        self.assertNotEqual(self.client.get(reverse("core:teklif_siparis_xlsx", args=[ts.pk])).status_code, 200)

    def test_detay_ekraninda_excel_dugmeleri(self):
        ts = self._teklif_olustur()
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertContains(d, "Excel (TR)")
        self.assertContains(d, "Excel (EN)")
        self.assertContains(d, reverse("core:teklif_siparis_xlsx", args=[ts.pk]) + "?dil=en")

    def test_proforma_miktarli_adet_tam_sayi_ve_ondalikli_fiyat_net(self):
        ts = self._belge("PROFORMA", "PRF-XL-1", [(self.a21, "3", "350", "10"), (self.c22, "2.5", "100.123456", "0")])
        ws, baslik, satirlar = self._sayfa(self._xlsx(ts, "tr"))
        self.assertEqual([ws.cell(baslik, c).value for c in range(1, 8)],
                         ["Model Kodu", "Ürün Adı", "Paket İçi Adet", "Adet", "Net Birim Fiyat (USD)", "Birim Brüt KG", "Birim CBM"])      # para birimi başlıkta
        a21, c22 = (next(s for s in satirlar if s[0] == m) for m in ("A21", "C22"))
        self.assertEqual((a21[3], type(a21[3])), (3, int))
        self.assertEqual(c22[3], 2.5)                                                                     # ondalıklı adet kırpılmaz
        self.assertEqual(Decimal(str(a21[4])), Decimal("315.0000"))                                       # 350 * 0,90 — proformada navlun dağıtılmaz
        self.assertEqual(Decimal(str(c22[4])), Decimal("100.1235"))
        self.assertEqual((a21[2], c22[2]), (6, 1))                                                        # Excel tüm belge türlerinde ortak: proformada da Paket İçi Adet
        self.assertEqual(ws.max_column, 7)

    # --- PDF/Excel İNDİRME: attachment, dosya adı kuralı, görüntüleme, PDF Title ---
    UNVAN_TR = "GÖKRAY PLASTİK İNŞAAT SAN. VE TİC. LTD. ŞTİ."
    ASCII_UNVAN = "GOKRAY PLASTIK INSAAT SAN. VE TIC. LTD. STI"

    def _unvanli(self, tur="TEKLIF", no="SST-2026-0045"):
        """Cari unvanı Türkçe harfli + sonu 'ŞTİ.' (eskiden '..pdf' üreten durum) olan belge."""
        if tur == "TEKLIF":
            ts = self._teklif_olustur()
        else:
            ts = self._belge(tur, no, [(self.a21, "4", "350", "5")])
        Cari.objects.filter(pk=ts.cari_id).update(unvan=self.UNVAN_TR)
        return ts

    @staticmethod
    def _pdf_basligi(icerik: bytes) -> str:
        """PDF bilgi sözlüğündeki /Title (WeasyPrint: <title> → Title; ASCII dışı metin UTF-16BE hex)."""
        import re
        import zlib
        parcalar = [icerik]                                              # WeasyPrint nesneleri sıkıştırır (ObjStm): akışları aç, bilgi sözlüğünü orada ara
        for akis in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", icerik, re.S):
            try:
                parcalar.append(zlib.decompress(akis.group(1)))
            except zlib.error:
                pass
        m = None                                                         # /Title birden çok yerde olur (içindekiler/yer imi girdileri); belge bilgisi = /Producer ile aynı sözlükte
        for p in parcalar:
            for x in re.finditer(rb"/Title\s*(<([0-9A-Fa-f]+)>|\(([^)]*)\))", p):
                if b"/Producer" in p[max(0, x.start() - 300): x.end() + 300] and b"/Parent" not in p[x.start(): x.end() + 60]:
                    m = x
        if not m:
            return ""
        if m.group(2):
            ham = bytes.fromhex(m.group(2).decode())
            return ham.decode("utf-16-be").lstrip("﻿")
        return m.group(3).decode("latin-1")

    def test_pdf_varsayilan_indirilir_dosya_adi_belge_no_ve_cari(self):
        from urllib.parse import quote
        ts = self._unvanli()
        self.client.force_login(self.yon)
        for dil in ("tr", "en"):
            r = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]) + f"?dil={dil}")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r["Content-Type"], "application/pdf")
            cd = r["Content-Disposition"]
            self.assertTrue(cd.startswith("attachment;"), cd)                                              # sekmede açılmaz, iner
            ek = "_EN" if dil == "en" else ""
            self.assertIn(f'filename="{ts.belge_no}_{self.ASCII_UNVAN}{ek}.pdf"', cd)                      # Türkçe harf SİLİNMEZ, çevrilir: GOKRAY PLASTIK INSAAT
            self.assertIn("GOKRAY PLASTIK INSAAT", cd)
            self.assertNotIn("..pdf", cd)                                                                  # 'ŞTİ.' + '.pdf' → '..pdf' olmaz
            self.assertIn(f"filename*=UTF-8''{quote(f'{ts.belge_no}_{self.UNVAN_TR[:-1]}{ek}.pdf', safe='')}", cd)   # Türkçe asıl ad (sondaki nokta atılmış)
            cd.encode("latin-1")

    def test_pdf_goruntule_inline_ayni_ad(self):
        ts = self._unvanli()
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]) + "?dil=tr&goruntule=1")
        self.assertTrue(r["Content-Disposition"].startswith("inline;"), r["Content-Disposition"])
        self.assertIn(f'filename="{ts.belge_no}_{self.ASCII_UNVAN}.pdf"', r["Content-Disposition"])

    def test_pdf_title_belge_no_cari_ve_tur(self):
        self.client.force_login(self.yon)
        for tur, no, etiket_tr, etiket_en in (("TEKLIF", None, "Teklif", "Quotation"), ("PROFORMA", "SSP-2026-0005", "Proforma", "Proforma Invoice"),
                                              ("SIPARIS", "SSS-2026-0003", "Sipariş", "Order")):
            ts = self._unvanli(tur, no) if no else self._unvanli(tur)
            for dil, etiket in (("tr", etiket_tr), ("en", etiket_en)):
                r = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]) + f"?dil={dil}")
                self.assertEqual(r["Content-Type"], "application/pdf")
                self.assertEqual(self._pdf_basligi(r.content), f"{ts.belge_no} – {self.UNVAN_TR} – {etiket}", f"{tur}/{dil}")

    def test_pdf_title_alis_belgesi_sablonunda_da_var(self):
        ts = self._belge("TEKLIF", "ST-ALIS-1", [(self.a21, "4", "350", "5")], yon="ALIS")
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]))
        self.assertEqual(self._pdf_basligi(r.content), "ST-ALIS-1 – MÜŞTERİ XLSX – Teklif")
        self.assertTrue(r["Content-Disposition"].startswith("attachment;"))

    def test_excel_ayni_ad_kurali_attachment_ve_utf8_ad(self):
        from urllib.parse import quote
        ts = self._unvanli("PROFORMA", "SSP-2026-0005")
        r = self._xlsx(ts, "tr")
        cd = r["Content-Disposition"]
        self.assertTrue(cd.startswith("attachment;"), cd)
        self.assertIn(f'filename="SSP-2026-0005_{self.ASCII_UNVAN}.xlsx"', cd)
        self.assertNotIn("..xlsx", cd)
        self.assertIn(f"filename*=UTF-8''{quote(f'SSP-2026-0005_{self.UNVAN_TR[:-1]}.xlsx', safe='')}", cd)
        cd.encode("latin-1")

    def test_detay_ve_liste_pdf_baglantilari_indirir_goruntule_yeni_sekmede(self):
        import re
        ts = self._unvanli("PROFORMA", "SSP-2026-0005")
        self.client.force_login(self.yon)
        pdf_url = reverse("core:teklif_siparis_pdf", args=[ts.pk])
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk])).content.decode()
        for dil in ("tr", "en"):
            indir = re.search(rf'<a[^>]*href="{re.escape(pdf_url)}\?dil={dil}"[^>]*>', d)
            self.assertIsNotNone(indir, dil)
            self.assertNotIn("target=", indir.group(0))                                                    # indirme bağlantısı sekme açmaz
            gor = re.search(rf'<a[^>]*href="{re.escape(pdf_url)}\?dil={dil}&amp;goruntule=1"[^>]*>', d)
            self.assertIsNotNone(gor, f"Görüntüle ({dil}) yok")
            self.assertIn('target="_blank"', gor.group(0))
        self.assertIn("Görüntüle", d)
        liste = self.client.get(reverse("core:satis_proformalari")).content.decode()
        baglanti = re.search(rf'<a[^>]*href="{re.escape(pdf_url)}"[^>]*>PDF</a>', liste)
        self.assertIsNotNone(baglanti)
        self.assertNotIn("target=", baglanti.group(0))

    def test_alis_belgesinde_detay_tek_pdf_indirir_ve_goruntule_var(self):
        ts = self._belge("TEKLIF", "ST-ALIS-2", [(self.a21, "4", "350", "5")], yon="ALIS")
        self.client.force_login(self.yon)
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk])).content.decode()
        pdf_url = reverse("core:teklif_siparis_pdf", args=[ts.pk])
        self.assertIn(f'href="{pdf_url}?goruntule=1" target="_blank"', d)
        self.assertNotIn(f'href="{pdf_url}" target="_blank"', d)

    def test_siparis_ekraninda_da_calisir_dosya_adi_ve_teslim_tarihi(self):
        ts = self._belge("SIPARIS", "SIP-XL-1", [(self.a21, "4", "350", "5")])
        r = self._xlsx(ts, "en")
        self.assertEqual(r.status_code, 200)
        self.assertIn('filename="SIP-XL-1_MUSTERI XLSX_EN.xlsx"', r["Content-Disposition"])
        ws, baslik, satirlar = self._sayfa(r)
        self.assertEqual(len(satirlar), 1)
        self.assertEqual(Decimal(str(satirlar[0][4])), Decimal("332.5"))
        metin = " | ".join(str(h.value) for satir in ws.iter_rows() for h in satir if h.value is not None)
        self.assertIn("Delivery date", metin)
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertContains(d, "Excel (EN)")

    def test_alis_belgesi_de_indirilir(self):
        ts = self._belge("SIPARIS", "SAS-XL-1", [(self.a21, "2", "100", "0")], yon="ALIS")
        r = self._xlsx(ts)
        self.assertEqual(r.status_code, 200)
        ws, baslik, satirlar = self._sayfa(r)
        self.assertEqual([ws.cell(baslik, c).value for c in range(1, 7)],
                         ["Model Kodu", "Ürün Adı", "Adet", "Net Birim Fiyat (USD)", "Birim Brüt KG", "Birim CBM"])      # ALIŞ: Paket İçi Adet sütunu YOK (6 sütun)
        self.assertNotIn("Paket İçi Adet", [ws.cell(baslik, c).value for c in range(1, 8)])
        self.assertEqual((satirlar[0][2], Decimal(str(satirlar[0][3]))), (2, Decimal("100")))                         # alışta: [model, ad, adet, net, kg, cbm]
        d = self.client.get(reverse("core:teklif_siparis_detay", args=[ts.pk]))
        self.assertContains(d, "📊 Excel")

    def test_tum_belge_turlerinde_en_adi_eklenir_tr_degismez(self):
        turler = (("TEKLIF", "SATIS"), ("PROFORMA", "SATIS"), ("SIPARIS", "SATIS"), ("IRSALIYE", "SATIS"),
                  ("TEKLIF", "ALIS"), ("SIPARIS", "ALIS"), ("IRSALIYE", "ALIS"))
        for i, (tur, yon) in enumerate(turler):
            no = f"BLG-{i}"
            ts = self._belge(tur, no, [(self.a21, "2", "100", "0")], yon=yon)
            self.client.force_login(self.yon)
            for uz, yol in (("pdf", "core:teklif_siparis_pdf"), ("xlsx", "core:teklif_siparis_xlsx")):
                url = reverse(yol, args=[ts.pk])
                for sorgu, ek in (("", ""), ("?dil=tr", ""), ("?dil=en", "_EN")):
                    with self.subTest(tur=tur, yon=yon, uz=uz, sorgu=sorgu):
                        r = self.client.get(url + sorgu)
                        self.assertEqual(r.status_code, 200)
                        self.assertTrue(r["Content-Disposition"].startswith("attachment;"))
                        self.assertIn(f'filename="{no}_MUSTERI XLSX{ek}.{uz}"', r["Content-Disposition"])

    def test_en_goruntule_inline_kalir_ayni_ad(self):
        ts = self._belge("PROFORMA", "SSP-2026-0007", [(self.a21, "2", "100", "0")])
        self.client.force_login(self.yon)
        r = self.client.get(reverse("core:teklif_siparis_pdf", args=[ts.pk]) + "?dil=en&goruntule=1")
        self.assertTrue(r["Content-Disposition"].startswith("inline;"))
        self.assertIn('filename="SSP-2026-0007_MUSTERI XLSX_EN.pdf"', r["Content-Disposition"])
