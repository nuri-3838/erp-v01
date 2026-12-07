"""TEK SEFERLİK: VERİLEN ÇEKLERİ 103.01.0001'den 321.01.0002'ye taşır (muhasebe sınıflaması değişir; fiş/tutar/tarih aynı kalır).

Karar (2026-12-07, kullanıcı): verilen çekler 103 (verilen çekler ve ödeme emirleri) yerine 321.01.0002 "VERİLEN ÇEKLER (TL)" hesabında izlenir; verilen senet 321.01.0001'de kalır.
Üç adım, TEK atomik işlemde (``--uygula``; varsayılan DRY-RUN hiçbir şey yazmaz):
  1) Hesap planında 321.01.0002 yaprak hesabını açar (üst 321.01; yoksa idempotent — varsa dokunmaz).
  2) Çek/senet hesap ayarında verilen_cek → 321.01.0002 (verilen_senet ve diğer alanlar AYNEN kalır). Bundan sonra açılan/yeniden kaydedilen firma çek bordrosu / çek ödemesi
     fişleri ``core.services.cek._ayar_hesap`` üzerinden 321.01.0002'ye yazılır (tekrar 103'e dönmez).
  3) 103.01.0001'e yazılmış AKTİF fiş satırlarından kaynağı çek/senet modülü olanların (fiş.kaynak = CEK_SENET) HESABINI 321.01.0002 yapar. Satırın borç/alacak/PB/tutarı, fişin kendisi
     DEĞİŞMEZ (manuel/mahsup fişi açılmaz). Kaynağı BAŞKA olan satıra DOKUNULMAZ, raporlanır.
Kontroller (biri tutmazsa --uygula tümüyle GERİ ALINIR): 103 (alt hesaplar dahil) bakiyesi 0; 321.01.0002 bakiyesi beklenen tutarda ALACAK (varsayılan 4.005.000,00); tüm aktif satırların
borç/alacak toplamları (mizan) değişmedi.
Kullanım:
    python manage.py verilen_cek_321_tasi                  # DRY-RUN: satır listesi + kontroller, yazmaz
    python manage.py verilen_cek_321_tasi --uygula         # yazar (taşınan satır pk'ları logs/ altına JSON olarak kaydedilir → elle geri alınabilir)
İdempotent: taşınacak satır kalmadıysa hiçbir şey yapmaz.
"""
import datetime
import json
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.models import CekHesapAyari, HesapPlani, YevmiyeFisi, YevmiyeSatir
from core.sayi import format_tr
from core.services import hesap_plani as hp
from core.services import kur_farki as kf
from core.services import raporlar

KAYNAK_KOD = "103.01.0001"
KAYNAK_ANA = "103"
HEDEF_KOD = "321.01.0002"
HEDEF_AD = "VERİLEN ÇEKLER (TL)"
HEDEF_UST = "321.01"
SIFIR = Decimal("0.00")


def _net(kod_veya_onek, *, onek):
    """Aktif satırların net bakiyesi (borç − alacak): onek=True → hesap kodu o önekle başlayanlar (alt hesaplar dahil), değilse tam eşleşme."""
    qs = YevmiyeSatir.objects.filter(silindi=False, fis__silindi=False)
    qs = qs.filter(hesap__hesap_kodu__startswith=kod_veya_onek) if onek else qs.filter(hesap_id=kod_veya_onek)
    a = qs.aggregate(b=Sum("borc"), a=Sum("alacak"))
    return (a["b"] or SIFIR) - (a["a"] or SIFIR)


def _mizan_toplamlari():
    a = YevmiyeSatir.objects.filter(silindi=False, fis__silindi=False).aggregate(b=Sum("borc"), a=Sum("alacak"))
    m = raporlar.mizan(datetime.date(1990, 1, 1), datetime.date(2100, 1, 1))
    return (a["b"] or SIFIR, a["a"] or SIFIR, m.toplam_borc, m.toplam_alacak)


def _bakiye_metni(net):
    return f"{format_tr(abs(net), 2)} {'B' if net > 0 else ('A' if net < 0 else '')}".strip()


def _bordro_ad(fis) -> str:
    return fis.cek_bordrosu.get_tur_display() if fis.cek_bordrosu_id else "—"


class Command(BaseCommand):
    help = "Verilen çekleri 103.01.0001'den 321.01.0002'ye taşır (hesap aç + ayar + fiş satırları; kontrollü, atomik). Varsayılan DRY-RUN."

    def add_arguments(self, parser):
        parser.add_argument("--uygula", action="store_true", help="Değişikliği YAZ (yoksa yalnız dry-run)")
        parser.add_argument("--beklenen", default="4005000.00", help="Taşıma sonrası 321.01.0002 beklenen ALACAK bakiyesi (kontrol; varsayılan 4005000.00)")

    def handle(self, *args, uygula, beklenen, **kw):
        try:
            beklenen = Decimal(str(beklenen))
        except Exception:
            raise CommandError("--beklenen sayı olmalı (ör. 4005000.00).")
        out = self.stdout
        hedef = HesapPlani.objects.filter(hesap_kodu=HEDEF_KOD, silindi=False).first()
        ust = HesapPlani.objects.filter(hesap_kodu=HEDEF_UST, silindi=False).first()
        kaynak_hesap = HesapPlani.objects.filter(hesap_kodu=KAYNAK_KOD, silindi=False).first()
        if kaynak_hesap is None:
            raise CommandError(f"{KAYNAK_KOD} hesabı hesap planında yok.")
        if hedef is None and ust is None:
            raise CommandError(f"{HEDEF_KOD} açılamaz: üst hesap {HEDEF_UST} hesap planında yok.")
        ayar = CekHesapAyari.objects.filter(pk=1).first() or CekHesapAyari.get()
        mevcut_ayar = ayar.verilen_cek_id or "(boş)"

        satirlar = list(YevmiyeSatir.objects.filter(hesap_id=KAYNAK_KOD, silindi=False, fis__silindi=False)
                        .select_related("fis", "fis__cek_bordrosu").order_by("fis__tarih", "fis__fis_no", "id"))
        tasinacak = [s for s in satirlar if s.fis.kaynak == YevmiyeFisi.Kaynak.CEK_SENET]
        dokunulmayacak = [s for s in satirlar if s.fis.kaynak != YevmiyeFisi.Kaynak.CEK_SENET]

        out.write("== 1) Hesap planı ==")
        out.write(f"  {HEDEF_KOD} {HEDEF_AD}: " + (f"VAR ({hedef.hesap_adi})" if hedef else f"AÇILACAK (üst {HEDEF_UST} {ust.hesap_adi})"))
        out.write("== 2) Çek/senet hesap ayarı ==")
        out.write(f"  verilen_cek: {mevcut_ayar}  →  {HEDEF_KOD}   (verilen_senet {ayar.verilen_senet_id or '(boş)'} aynen kalır)")
        out.write(f"== 3) {KAYNAK_KOD} aktif fiş satırları ({len(satirlar)}) ==")
        out.write(f"  {'Fiş':<11}{'Tarih':<12}{'Kaynak':<12}{'Bordro/İşlem':<20}{'B/A':<4}{'Tutar':>16}  PB   Durum")
        for s in satirlar:
            f = s.fis
            durum = "TAŞINACAK" if s in tasinacak else "DOKUNULMAYACAK (kaynak çek/senet değil)"
            out.write(f"  {f'{f.yil}/{f.fis_no}':<11}{f'{f.tarih:%d.%m.%Y}':<12}{f.kaynak:<12}{_bordro_ad(f):<20}{'B' if s.borc else 'A':<4}{format_tr(s.borc or s.alacak, 2):>16}  {s.islem_pb:<4} {durum}")
        net_tasinan = sum((s.borc - s.alacak for s in tasinacak), SIFIR)
        net_kalan = sum((s.borc - s.alacak for s in dokunulmayacak), SIFIR)
        out.write(f"  Taşınacak: {len(tasinacak)} satır, net {_bakiye_metni(net_tasinan)} · Dokunulmayacak: {len(dokunulmayacak)} satır, net {_bakiye_metni(net_kalan)}")
        if dokunulmayacak:
            out.write(self.style.WARNING("  UYARI: kaynağı çek/senet olmayan satır var; DOKUNULMAZ (raporlandı) — 103 bakiyesi bu yüzden 0 olmayacak, kontrol başarısız olur."))
        farkli_pb = sorted({s.islem_pb for s in tasinacak if s.islem_pb != "TRY"})
        if farkli_pb:
            out.write(self.style.WARNING(f"  Not: döviz satırı var ({', '.join(farkli_pb)}); kur farkı havuzları taşıma sonrası yeniden hesaplanır."))

        once = _mizan_toplamlari()
        net_103_once, net_hedef_once = _net(KAYNAK_ANA, onek=True), _net(HEDEF_KOD, onek=False)
        net_103_sonra = net_103_once - net_tasinan
        net_hedef_sonra = net_hedef_once + net_tasinan
        out.write("== Kontroller (beklenen sonuç) ==")
        kontroller = self._kontroller(net_103_sonra, net_hedef_sonra, beklenen)
        out.write(f"  103 bakiyesi: {_bakiye_metni(net_103_once)} → {_bakiye_metni(net_103_sonra)}")
        out.write(f"  {HEDEF_KOD}: {_bakiye_metni(net_hedef_once)} → {_bakiye_metni(net_hedef_sonra)}")
        out.write(f"  Mizan toplamı (aktif satırlar) borç {format_tr(once[0], 2)} / alacak {format_tr(once[1], 2)} → DEĞİŞMEZ (yalnız hesap kodu değişir)")
        for ad, tamam in kontroller:
            out.write(("  ✓ " if tamam else "  ✗ ") + ad)
        if not uygula:
            out.write(self.style.WARNING("DRY-RUN: hiçbir şey yazılmadı. Uygulamak için --uygula ekleyin."))
            return
        if not tasinacak and hedef is not None and ayar.verilen_cek_id == HEDEF_KOD:
            out.write(self.style.SUCCESS("Taşınacak satır yok, hesap ve ayar hazır — yapılacak bir şey yok (idempotent)."))
            return
        with transaction.atomic():
            if hedef is None:
                hp.hesap_olustur(kod=HEDEF_KOD, ad=HEDEF_AD, ust_kodu=HEDEF_UST)
                out.write(f"  hesap açıldı: {HEDEF_KOD} {HEDEF_AD}")
            ayar.verilen_cek = HesapPlani.objects.get(hesap_kodu=HEDEF_KOD, silindi=False)
            ayar.save(update_fields=["verilen_cek", "updated_at"])
            ids = [s.pk for s in tasinacak]
            if ids:
                YevmiyeSatir.objects.filter(pk__in=ids).update(hesap_id=HEDEF_KOD, updated_at=timezone.now())
            for pb in farkli_pb:
                kf.havuzlari_yeniden_hesapla({c for c in {(KAYNAK_KOD, pb), (HEDEF_KOD, pb)} if kf.uygun_kume().uygun_mu(*c)})
            sonra = _mizan_toplamlari()
            net_103, net_hedef = _net(KAYNAK_ANA, onek=True), _net(HEDEF_KOD, onek=False)
            hatalar = [ad for ad, tamam in self._kontroller(net_103, net_hedef, beklenen) if not tamam]
            if sonra != once:
                hatalar.append(f"mizan toplamları değişti: {once} → {sonra}")
            if hatalar:
                raise CommandError("Kontrol başarısız, işlem GERİ ALINDI: " + "; ".join(hatalar))
        log = Path(settings.BASE_DIR) / "logs" / f"verilen_cek_321_tasi_{timezone.now():%Y%m%d_%H%M%S}.json"
        try:
            log.parent.mkdir(exist_ok=True)
            log.write_text(json.dumps({"eski_hesap": KAYNAK_KOD, "yeni_hesap": HEDEF_KOD, "satir_idleri": ids,
                                       "eski_verilen_cek_ayari": mevcut_ayar}, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            log = None
        out.write(self.style.SUCCESS(f"UYGULANDI: {len(ids)} satır {KAYNAK_KOD} → {HEDEF_KOD}; ayar verilen_cek = {HEDEF_KOD}."))
        out.write(f"  103 bakiyesi: {_bakiye_metni(net_103)} · {HEDEF_KOD}: {_bakiye_metni(net_hedef)}" + (f" · log: {log}" if log else ""))

    @staticmethod
    def _kontroller(net_103, net_hedef, beklenen):
        return [
            ("103 (alt hesaplar dahil) bakiyesi 0", net_103 == 0),
            (f"{HEDEF_KOD} = {format_tr(beklenen, 2)} ALACAK", net_hedef == -beklenen),
        ]
