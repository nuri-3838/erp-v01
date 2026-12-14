"""TEK SEFERLİK: aday müşteriye açılmış bir satış proformasını (varsayılan SSP-2026-0006) carisine bağlar ve kalemlerini İHRACAT (KDV %0, istisna 301) yapar.

Neden: yurt dışı müşteriye kesilen proformada kalemler stok kartından %20 KDV aldı (ihracat anahtarı yoktu); aday sonradan cariye dönüştürüldü ama belge adaya bağlı kaldı.
Yapılan (yalnız TASLAK + dönüşmemiş satış PROFORMASI için, TEK atomik işlem):
  1) karşı taraf: aday müşteri → aday.cari (cari + aday_musteri alanları tek kayıtta; aday kaydı değişmez),
  2) başlık: ihracat_kdv0 = True, kdv_istisna_kodu = 301,
  3) kalemler: KDV = %0 oranı, tevkifat yok (kalem pk'ları, miktar ve fiyatlar AYNEN kalır; yeniden yazılmaz).
Muhasebe fişi / stok hareketi YOK (proforma bunları üretmez). Onaylı veya başka belgeye dönüşmüş belgeye DOKUNMAZ (hata verir).
Kullanım:
    python manage.py ihracat_proforma_duzelt                       # DRY-RUN (varsayılan): önce/sonra tutarlar, yazmaz
    python manage.py ihracat_proforma_duzelt --uygula              # yazar
    python manage.py ihracat_proforma_duzelt --belge SSP-2026-0006 --beklenen-toplam 26963.50
İdempotent: belge zaten cariye bağlı + ihracat + tüm kalemler %0 ise hiçbir şey yapmaz.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import TeklifSiparis
from core.sayi import format_tr
from core.services import teklif_siparis as ts_servis


class Command(BaseCommand):
    help = "Aday müşteriye açılmış satış proformasını carisine bağlar ve kalemlerini ihracat (KDV %0, istisna 301) yapar (varsayılan DRY-RUN)."

    def add_arguments(self, parser):
        parser.add_argument("--belge", default="SSP-2026-0006", help="proforma belge no (varsayılan SSP-2026-0006)")
        parser.add_argument("--beklenen-toplam", default="26963.50", help="beklenen genel toplam (KDV %0 sonrası); tutmazsa uygulanmaz")
        parser.add_argument("--uygula", action="store_true", help="gerçekten yazar (verilmezse DRY-RUN)")

    def handle(self, *args, belge, beklenen_toplam, uygula, **opts):
        ts = (TeklifSiparis.objects.select_related("cari", "aday_musteri", "aday_musteri__cari", "aday_musteri__ulke")
              .filter(belge_no=belge, silindi=False).first())
        if ts is None:
            raise CommandError(f"{belge} bulunamadı.")
        if ts.belge_tur != TeklifSiparis.BelgeTur.PROFORMA or ts.yon != TeklifSiparis.Yon.SATIS:
            raise CommandError(f"{belge} bir satış proforması değil.")
        if ts.durum != TeklifSiparis.Durum.TASLAK:
            raise CommandError(f"{belge} taslak değil ({ts.get_durum_display()}); onaylı belgeye dokunulmaz.")
        if ts.donusen_siparisler.filter(silindi=False).exists() or ts.fatura_id:
            raise CommandError(f"{belge} başka bir belgeye dönüşmüş; dokunulmaz.")
        cari = ts.cari or (ts.aday_musteri.cari if ts.aday_musteri_id else None)
        if cari is None:
            raise CommandError(f"{belge}: karşı taraf cariye bağlı değil (aday henüz cariye dönüşmemiş).")
        if not ts_servis.yurt_disi_taraf_mi(cari=cari):
            raise CommandError(f"{belge}: cari {cari.kod} {cari.unvan} yurt dışı görünmüyor (kategori/ülke); ihracat yapılmaz.")
        sifir = ts_servis.sifir_kdv()
        if sifir is None:
            raise CommandError("%0 KDV oranı tanımlı değil.")
        kalemler = list(ts.kalemler.filter(silindi=False).select_related("stok", "kdv").order_by("id"))
        if not kalemler:
            raise CommandError(f"{belge}: kalem yok.")

        self.stdout.write(f"Belge: {ts.belge_no} ({ts.get_durum_display()}) — PB {ts.para_birimi}")
        self.stdout.write(f"  Karşı taraf ŞİMDİ : {'aday ' + str(ts.aday_musteri_id) + ' ' + ts.aday_musteri.unvan if ts.aday_musteri_id else 'cari ' + str(ts.cari_id)}")
        self.stdout.write(f"  Karşı taraf SONRA : cari {cari.pk} {cari.kod} {cari.unvan} ({cari.kategori or '-'}, {cari.ulke or '-'})")
        self.stdout.write(f"  İhracat anahtarı  : {ts.ihracat_kdv0} → True | istisna kodu '{ts.kdv_istisna_kodu}' → '{ts_servis.IHRACAT_ISTISNA_KODU}'")
        onceki = (ts.ara_toplam, ts.kdv_toplam, ts.genel_toplam)
        self.stdout.write("  Kalemler:")
        for k in kalemler:
            eski = f"%{k.kdv.oran:g}" if k.kdv_id else "—"
            self.stdout.write(f"    #{k.pk} {k.stok.kod} {k.stok.ad[:34]:<34} {k.miktar:>9} × {k.birim_fiyat} = {format_tr(k.tutar)}  KDV {eski} → %0")
        sonra_ara = sum((k.tutar for k in kalemler), Decimal("0"))
        self.stdout.write(f"  ÖNCE : ara {format_tr(onceki[0])} | KDV {format_tr(onceki[1])} | genel {format_tr(onceki[2])} {ts.para_birimi}")
        self.stdout.write(f"  SONRA: ara {format_tr(sonra_ara)} | KDV {format_tr(Decimal('0'))} | genel {format_tr(sonra_ara)} {ts.para_birimi}")
        beklenen = Decimal(beklenen_toplam)
        if sonra_ara != beklenen:
            raise CommandError(f"Beklenen toplam {format_tr(beklenen)} ama hesaplanan {format_tr(sonra_ara)}; uygulanmadı.")

        zaten = (ts.cari_id == cari.pk and not ts.aday_musteri_id and ts.ihracat_kdv0
                 and all(k.kdv_id == sifir.pk and not k.tevkifat_id for k in kalemler))
        if zaten:
            self.stdout.write(self.style.SUCCESS("Zaten uygulanmış; yapılacak bir şey yok."))
            return
        if not uygula:
            self.stdout.write(self.style.WARNING("DRY-RUN: hiçbir şey yazılmadı. Yazmak için --uygula."))
            return
        with transaction.atomic():
            ts.cari, ts.aday_musteri = cari, None
            ts.ihracat_kdv0, ts.kdv_istisna_kodu = True, ts_servis.IHRACAT_ISTISNA_KODU
            ts.save(update_fields=["cari", "aday_musteri", "ihracat_kdv0", "kdv_istisna_kodu", "updated_at"])
            for k in kalemler:
                k.kdv, k.tevkifat = sifir, None
                k.save(update_fields=["kdv", "tevkifat", "updated_at"])
            ts.refresh_from_db()
            if ts.ara_toplam != beklenen or ts.kdv_toplam != 0:
                raise CommandError("Uygulama sonrası toplamlar beklenenle tutmuyor; geri alındı.")
        self.stdout.write(self.style.SUCCESS(f"UYGULANDI: {ts.belge_no} cari {cari.kod} · ara {format_tr(ts.ara_toplam)} · KDV {format_tr(ts.kdv_toplam)} · genel {format_tr(ts.genel_toplam)} {ts.para_birimi}"))
