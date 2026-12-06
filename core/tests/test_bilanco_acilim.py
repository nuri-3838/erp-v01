"""Bilanço / Gelir Tablosu (TL + USD) ALT HESAP AÇILIMI (core.services.rapor_acilim): ana hesap satırı → tüm alt seviyeler, kendi bakiyeleriyle; ana toplam = alt toplamı;
mizan (muavin) ile aynı hesap; sıfır bakiye gizleme; fark uyarısı; tek sorguda (hesap sayısıyla sorgu artmaz); ekranlar (kapalı başlangıç, yaprak → ekstre bağlantısı, yetki)."""
import datetime
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import EkranYetki, Kur
from core.services import hesap_plani as hp
from core.services import rapor_acilim
from core.services.raporlar import (BilancoSatir, bilanco, bilanco_usd, gelir_tablosu, gelir_tablosu_usd, mizan, mizan_usd)
from core.services.yevmiye import SatirGirdi, fis_olustur

D = datetime.date
Dc = Decimal
T = D(2026, 6, 30)
DONEM = (D(2026, 1, 1), D(2026, 12, 31))


def _s(kod, taraf, tutar):
    return SatirGirdi(hesap_kodu=kod, taraf=taraf, islem_tutari=Dc(tutar), islem_pb="TRY", islem_kuru=Dc("1"))


def _fis(*satirlar, tarih=D(2026, 3, 10)):
    return fis_olustur(tarih=tarih, aciklama="TEST", satirlar=list(satirlar))


def _satir(bil, kod):
    for g in list(bil.aktif) + list(bil.pasif):
        for s in g.satirlar:
            if s.kod == kod:
                return s
    raise AssertionError(f"{kod} yok")


def _alt(satir, kod):
    return next(a for a in satir.alt if a["kod"] == kod)


class AcilimTemel(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_hesap_plani")
        b0 = D(2024, 1, 1)
        Kur.objects.bulk_create([Kur(tarih=b0 + datetime.timedelta(days=i), usd_alis=Dc("30")) for i in range((D(2027, 12, 31) - b0).days + 1)])
        for kod, ad, ust in (("102.01", "TL HESAPLAR", "102"), ("102.01.0001", "ZİRAAT TL", "102.01"), ("102.01.0002", "HALK TL", "102.01"),
                             ("102.02", "DÖVİZ HESAPLAR", "102"), ("102.02.0001", "ZİRAAT USD", "102.02"), ("102.03", "BOŞ GRUP", "102"),
                             ("136.10", "DİĞER", "136"), ("136.10.0001", "BAREN", "136.10"),
                             ("320.10", "YURTİÇİ SATICI", "320"), ("320.10.0001", "FORMAL", "320.10"), ("320.10.0002", "ARGEMA", "320.10"),
                             ("336.10", "ORTAKLAR", "336"), ("336.10.0001", "NURİ", "336.10"),
                             ("600.01", "SATIŞ A", "600"), ("600.02", "SATIŞ B", "600"), ("632.01", "YÖNETİM", "632"), ("770.01", "GENEL YÖNETİM MALİYETİ", "770")):
            hp.hesap_olustur(kod=kod, ad=ad, ust_kodu=ust)
        _fis(_s("102.01.0001", "B", "1000"), _s("320.10.0001", "A", "1000"))
        _fis(_s("102.01.0002", "B", "500"), _s("320.10.0002", "A", "500"))
        _fis(_s("102.02.0001", "B", "300"), _s("336.10.0001", "A", "300"))
        _fis(_s("136.10.0001", "B", "250"), _s("102.01.0001", "A", "250"))
        _fis(_s("136.10.0001", "B", "100"), _s("102.01.0001", "A", "100"))
        _fis(_s("102.01.0001", "B", "100"), _s("136.10.0001", "A", "100"))                    # ±: 136.10.0001 net 250
        _fis(_s("102.01.0002", "B", "400"), _s("600.01", "A", "400"))
        _fis(_s("102.01.0002", "B", "600"), _s("600.02", "A", "600"))
        _fis(_s("632.01", "B", "150"), _s("102.01.0002", "A", "150"))
        _fis(_s("770.01", "B", "90"), _s("102.01.0001", "A", "90"))
        cls.su = User.objects.create_superuser("acilim", password="x")


class AgacVeBilancoTest(AcilimTemel):
    def test_ana_satir_alt_hesaplari_kendi_bakiyeleriyle(self):
        b = bilanco(T)
        s102 = _satir(b, "102")
        self.assertEqual(s102.tutar, Dc("2310"))                                                    # 660 + 1.350 + 300 (mizan roll-up, bağımsız yol)
        g1 = _alt(s102, "102.01")
        self.assertEqual((g1["derinlik"], g1["var"], g1["yaprak"]), (1, True, False))
        z = _alt(s102, "102.01.0001")
        self.assertEqual((z["derinlik"], z["ust"], z["yaprak"]), (2, "h102.01", True))
        self.assertEqual(z["tutar"], Dc("1000") - Dc("250") - Dc("100") + Dc("100") - Dc("90"))
        self.assertEqual(_alt(s102, "102.02.0001")["tutar"], Dc("300"))

    def test_ana_toplam_alt_toplamina_esit_ve_fark_yok(self):
        b = bilanco(T)
        for kod in ("102", "136", "320", "336"):
            s = _satir(b, kod)
            self.assertIsNone(s.fark, kod)
            ust_duzey = [a for a in s.alt if a["ust"] == f"h{kod}"]
            self.assertEqual(sum((a["tutar"] for a in ust_duzey), Dc("0")), s.tutar, kod)           # ana = Σ doğrudan alt satırlar
            for a in s.alt:                                                                          # her ara düğüm = Σ çocukları
                cocuk = [x for x in s.alt if x["ust"] == a["id"]]
                if cocuk:
                    self.assertEqual(sum((x["tutar"] for x in cocuk), Dc("0")), a["tutar"], a["kod"])

    def test_pasif_tarafta_isaret_pozitif_alacak_bakiye(self):
        b = bilanco(T)
        s320 = _satir(b, "320")
        self.assertEqual(s320.tutar, Dc("1500"))
        self.assertEqual(_alt(s320, "320.10")["tutar"], Dc("1500"))
        self.assertEqual(_alt(s320, "320.10.0001")["tutar"], Dc("1000"))
        self.assertEqual(_alt(s320, "320.10.0002")["tutar"], Dc("500"))

    def test_mizan_muavin_ile_ayni_hesaplama(self):
        b = bilanco(T)
        m = mizan(None, T, detay=True)
        for ms in m.satirlar:
            if ms.seviye == 0:
                continue
            ana = ms.hesap_kodu.split(".")[0]
            if ana not in ("102", "136", "320", "336"):
                continue
            s = _satir(b, ana)
            a = _alt(s, ms.hesap_kodu)
            isaret = 1 if ana in ("102", "136") else -1
            if a["yaprak"]:
                self.assertEqual(a["tutar"], isaret * (ms.borc - ms.alacak), ms.hesap_kodu)

    def test_sifir_bakiye_isareti(self):
        s102 = _satir(bilanco(T), "102")
        self.assertTrue(_alt(s102, "102.03")["sifir"])                                              # hareketsiz grup: varsayılan gizli
        self.assertFalse(_alt(s102, "102.01")["sifir"])
        self.assertFalse(_alt(s102, "102.01.0001")["sifir"])
        # ± götüren iki alt hesap: ara düğüm toplamı 0 ama alt satırlar bakiyeli → görünür kalır
        d = rapor_acilim.agac_kur({"320.10.0001": Dc("100"), "320.10.0002": Dc("-100")})
        ara = next(c for c in d["320"].cocuk if c.kod == "320.10")
        self.assertEqual(ara.toplam, Dc("0"))
        self.assertFalse(ara.sifir)

    def test_dogrudan_hareket_satiri_alt_toplami_esitler(self):
        d = rapor_acilim.agac_kur({"320": Dc("100"), "320.10.0001": Dc("50")})
        rows = rapor_acilim.ana_alt_satirlar(d["320"], -1)
        self.assertEqual([r["kod"] for r in rows][:1], [""])                                         # "320 — doğrudan hareket"
        self.assertTrue(rows[0]["dogrudan"])
        self.assertEqual(rows[0]["tutar"], Dc("-100"))
        self.assertEqual(sum((r["tutar"] for r in rows if r["ust"] == "h320"), Dc("0")), -d["320"].toplam)

    def test_planda_olmayan_kod_agaca_girer_ve_fark_yok(self):
        d = rapor_acilim.agac_kur({"999.10.0001": Dc("5")})
        self.assertEqual(d["999"].toplam, Dc("5"))
        self.assertEqual(d["999"].cocuk[0].ad, rapor_acilim.KAYIP_AD)

    def test_fark_uyarisi(self):
        from core.services.raporlar import BilancoGrup
        agac = rapor_acilim.agac_kur({"320.10.0001": Dc("-1000")})
        g = BilancoGrup("KVYK", "x", [BilancoSatir("320", "SATICILAR", Dc("1234"))])             # raporlanan tutar ağaçla uyumsuz
        rapor_acilim.bilanco_ekle([g], -1, agac)
        self.assertEqual(g.satirlar[0].fark, Dc("234"))
        g2 = BilancoGrup("KVYK", "x", [BilancoSatir("320", "SATICILAR", Dc("1000"))])
        rapor_acilim.bilanco_ekle([g2], -1, agac)
        self.assertIsNone(g2.satirlar[0].fark)

    def test_usd_ondalik_gurultusu_sahte_fark_uyarisi_uretmez(self):
        """Canlıda yakalanan hata: USD tam hassasiyetli bölme toplamları 1e-22 farkla çıkıyor → her ana satırda 'fark: 0,00' uyarısı çıkıyordu."""
        from core.services.raporlar import BilancoGrup
        ucte_bir = -(Dc(1) / Dc(3))
        agac = rapor_acilim.agac_kur({"320.10.0001": ucte_bir, "320.10.0002": ucte_bir, "320.10.0003": ucte_bir})
        self.assertNotEqual(agac["320"].toplam, Dc(-1))                                              # gürültü gerçekten var (…9999)
        g = BilancoGrup("KVYK", "x", [BilancoSatir("320", "SATICILAR", Dc(1))])
        rapor_acilim.bilanco_ekle([g], -1, agac)
        self.assertIsNone(g.satirlar[0].fark)
        g2 = BilancoGrup("KVYK", "x", [BilancoSatir("320", "SATICILAR", Dc("1.01"))])                  # gerçek kuruş farkı yine uyarır
        rapor_acilim.bilanco_ekle([g2], -1, agac)
        self.assertEqual(g2.satirlar[0].fark, Dc("0.01"))

    def test_donem_sonucu_satirinda_acilim_yok(self):
        b = bilanco(T)
        ozk = next(g for g in b.pasif if g.kod == "OZK")
        donem = [s for s in ozk.satirlar if s.kod == "—"][0]
        self.assertEqual(donem.alt, [])

    def test_sorgu_sayisi_hesap_sayisina_bagli_degil(self):
        with CaptureQueriesContext(connection) as az:
            bilanco(T)
        for i in range(1, 31):
            hp.hesap_olustur(kod=f"320.10.{i:04d}" if i > 2 else f"320.10.9{i:03d}", ad=f"SATICI {i}", ust_kodu="320.10")
        with CaptureQueriesContext(connection) as cok:
            bilanco(T)
        self.assertEqual(len(az), len(cok))                                                         # N+1 yok
        self.assertLessEqual(len(cok), 6)


class GelirAcilimTest(AcilimTemel):
    def test_kalem_satiri_ana_ve_alt_hesaplara_acilir(self):
        gt = gelir_tablosu(*DONEM)
        brut = next(s for s in gt.satirlar if s.kalem == "A")
        self.assertEqual(brut.tutar, Dc("1000"))
        self.assertIsNone(brut.fark)
        ana = brut.alt[0]
        self.assertEqual((ana["kod"], ana["derinlik"], ana["ust"], ana["tutar"]), ("600", 1, "kA", Dc("1000")))
        self.assertEqual({a["kod"]: a["tutar"] for a in brut.alt if a["derinlik"] == 2}, {"600.01": Dc("400"), "600.02": Dc("600")})

    def test_gider_kalemi_borc_net_pozitif(self):
        gt = gelir_tablosu(*DONEM)
        d = next(s for s in gt.satirlar if s.kalem == "D")
        self.assertEqual(d.tutar, Dc("150"))
        self.assertEqual(d.alt[0]["tutar"], Dc("150"))
        self.assertEqual(d.alt[1]["tutar"], Dc("150"))
        self.assertIsNone(d.fark)

    def test_yansitilmamis_maliyet_satiri_7xx_hesaplarini_acar(self):
        gt = gelir_tablosu(*DONEM)
        y = next(s for s in gt.satirlar if s.kalem == "*")
        self.assertEqual(y.tutar, Dc("-90"))                                                        # alacak − borç (770 borç)
        self.assertEqual(y.alt[0]["kod"], "770")
        self.assertEqual(y.alt[0]["tutar"], Dc("-90"))
        self.assertIsNone(y.fark)

    def test_ara_toplam_satirlari_acilmaz(self):
        gt = gelir_tablosu(*DONEM)
        for s in gt.satirlar:
            if s.ara:
                self.assertEqual(s.alt, [])

    def test_donem_filtresi_ayni(self):
        bos = gelir_tablosu(D(2025, 1, 1), D(2025, 12, 31))
        for s in bos.satirlar:
            self.assertEqual(s.alt, [])                                                              # dönem dışı: açılım yok


class UsdAcilimTest(AcilimTemel):
    def test_usd_bilanco_alt_toplam_ana_toplama_esit(self):
        b = bilanco_usd(T)
        for kod in ("102", "320", "336"):
            s = _satir(b, kod)
            self.assertIsNone(s.fark, kod)
            ust = [a for a in s.alt if a["ust"] == f"h{kod}"]
            self.assertEqual(sum((a["tutar"] for a in ust), Dc("0")).quantize(Dc("0.01")), s.tutar.quantize(Dc("0.01")), kod)
        self.assertEqual(_alt(_satir(b, "320"), "320.10.0001")["tutar"].quantize(Dc("0.01")), (Dc("1000") / Dc("30")).quantize(Dc("0.01")))   # 33,33 USD

    def test_usd_mizan_hesap_bazli_toplam_ana_ile_ayni(self):
        m = mizan_usd(bitis=T, kumulatif=True)
        ana = {}
        for h, v in m.hesap.items():
            ana[h.split(".")[0]] = ana.get(h.split(".")[0], Dc("0")) + v
        for s in m.satirlar:
            self.assertEqual(ana[s.hesap_kodu].quantize(Dc("0.01")), (s.usd_borc - s.usd_alacak).quantize(Dc("0.01")), s.hesap_kodu)

    def test_usd_gelir_tablosu_acilir(self):
        gt = gelir_tablosu_usd(*DONEM)
        brut = next(s for s in gt.satirlar if s.kalem == "A")
        self.assertEqual(brut.alt[0]["kod"], "600")
        self.assertEqual(brut.alt[0]["tutar"].quantize(Dc("0.01")), (Dc("1000") / Dc("30")).quantize(Dc("0.01")))
        self.assertIsNone(brut.fark)


class EkranTest(AcilimTemel):
    def test_dort_ekran_kapali_baslar_ve_arac_cubugu_var(self):
        self.client.force_login(self.su)
        for ad, qs in (("core:bilanco", {"tarih": "2026-06-30"}), ("core:bilanco_usd", {"tarih": "2026-06-30"}),
                       ("core:gelir_tablosu", {"baslangic": "2026-01-01", "bitis": "2026-12-31"}),
                       ("core:gelir_tablosu_usd", {"baslangic": "2026-01-01", "bitis": "2026-12-31"})):
            with self.subTest(ekran=ad):
                r = self.client.get(reverse(ad), qs)
                self.assertEqual(r.status_code, 200)
                h = r.content.decode()
                self.assertIn('id="acilim-arac"', h)
                self.assertIn("Tümünü aç", h)
                self.assertIn("Tümünü kapat", h)
                self.assertIn("Sıfır bakiyeleri göster", h)
                self.assertIn('data-acilim-id=', h)
                self.assertRegex(h, r'<tr class="acilim-alt[^"]*" data-acilim-id="[^"]+" data-ust="[^"]+"[^>]* hidden')            # alt satırlar kapalı (hidden)
                self.assertNotRegex(h, r'<tr class="acilim-ana[^>]*\bhidden\b')                                                   # üst düzey satır hep görünür

    def test_yaprak_kod_ekstre_baglantisi_ve_tarih_filtresi(self):
        self.client.force_login(self.su)
        h = self.client.get(reverse("core:bilanco"), {"tarih": "2026-06-30"}).content.decode()
        self.assertIn(f'href="{reverse("core:hesap_ekstresi", args=["320.10.0001"])}"', h)
        self.assertNotIn(f'href="{reverse("core:hesap_ekstresi", args=["320.10"])}"', h)                                           # ara düğüm yaprak değil
        g = self.client.get(reverse("core:gelir_tablosu"), {"baslangic": "2026-01-01", "bitis": "2026-12-31"}).content.decode()
        self.assertIn(reverse("core:hesap_ekstresi", args=["600.01"]) + "?baslangic=2026-01-01&amp;bitis=2026-12-31", g)

    def test_mizan_yetkisi_yoksa_baglanti_yok_ama_acilim_var(self):
        u = User.objects.create_user("bilancocu", password="x")
        EkranYetki.objects.create(kullanici=u, ekran_kod="bilanco")
        self.client.force_login(u)
        h = self.client.get(reverse("core:bilanco"), {"tarih": "2026-06-30"}).content.decode()
        self.assertIn('data-acilim-id="h320.10.0001"', h)
        self.assertNotIn(reverse("core:hesap_ekstresi", args=["320.10.0001"]), h)

    def test_alt_hesapsiz_ana_satir_acilir_degil_ama_ekstreye_gider(self):
        _fis(_s("100", "B", "5"), _s("336.10.0001", "A", "5"))                                    # alt hesabı olmayan ana hesap (Kasa) hareket görsün
        self.client.force_login(self.su)
        h = self.client.get(reverse("core:bilanco"), {"tarih": "2026-06-30"}).content.decode()
        self.assertNotIn('data-acilim-id="h100"', h)                                              # açılacak alt yok
        self.assertIn(f'href="{reverse("core:hesap_ekstresi", args=["100"])}"', h)               # ana yaprak → ekstre bağlantısı
