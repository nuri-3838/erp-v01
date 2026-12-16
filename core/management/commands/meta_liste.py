"""Meta (Facebook/Instagram) reklamları için CRM'den "müşteri listesi" CSV'si üretir — SALT OKUNUR dışa aktarma.

Veritabanında HİÇBİR kayıt değişmez: tüm okuma Postgres ``READ ONLY`` işlem içinde yapılır.
Ekranda buton/menü yok (bilinçli karar: aday listesinde Excel/toplu dışa aktarma istenmiyor) —
yalnız sunucuda elle çalışır::

    .venv/bin/python manage.py meta_liste                # tüm ülkeler
    .venv/bin/python manage.py meta_liste --ulke IQ,RO   # yalnız bu ülkeler (Ulke.kod)

Çıktı: ``ozel_dosyalar/meta_listeleri/<TR tarihi>/`` (repo dışı, .gitignore'da; klasör 700, dosyalar 600)
    meta_TUMU.csv     — CRM aday kartları + yetkilileri (tüm ülkeler tek dosya)
    meta_CARILER.csv  — 120 MÜŞTERİLER kategorisindeki cariler + cari yetkilileri
    rapor.txt         — ekrana basılan raporun aynısı

Kurallar (Nuri Bey, 16.12.2026):
- Dahil aday tipleri: ``DAHIL_TIP_KODLARI`` (Eski müşteri, Aday, Aracı). Diğer tipler (Lojistik, Rakip,
  Pazar bilgisi, Tedarikçi, Gümrük müşaviri, sistem kodu olmayan serbest tipler) hariç ve raporda sayılır.
- KAPALI aşamadaki kartlar ve "geçersiz (bounce)" işaretli e-postalar DAHİL.
- Cariye dönüşmüş aday kartları HARİÇ (kişileri cari dosyasında; çift sayılmasın).
- Her KİŞİ bir satır: kartın kendi telefon/e-postası 1 satır (isim boş), her yetkili ayrı satır.
  Telefon veya e-posta yeter; ikisi de yoksa satır yazılmaz.
- Aynı telefon/e-posta birden çok satırda geçiyorsa satırlar TEK satıra indirilir (bağlantılı bileşen).
  Birleşen satırda 2'den fazla e-posta/telefon olursa fazlası aynı kişinin ek satırına taşar —
  hiçbir telefon/e-posta iki satırda geçmez, hiçbiri kaybolmaz.
- Sütunlar (Meta şablonu): email, email, phone, phone, fn, ln, ct, country.
  phone = yalnız rakam, ülke koduyla, başında +/00 yok. Ülke kodu çözülemeyen ya da geçersiz numara
  yazılmaz, raporda kart id ile listelenir.
"""
import csv
import os
import re
from collections import Counter, OrderedDict
from pathlib import Path

import phonenumbers
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Prefetch, Q

from core.models import (AdayAsamaTanim, AdayMusteri, AdayTip, AdayYetkili, Cari, CariYetkili,
                         KapanisNedeni)
from core.tarih import tr_bugun

DAHIL_TIP_KODLARI = (AdayTip.ESKI_MUSTERI, AdayTip.ADAY, AdayTip.ARACI)
MUSTERI_CARI_KATEGORI_KODU = "120"           # Cari kategori ağacı: 120 MÜŞTERİLER (120-10 yurtiçi, 120-20 yurtdışı)
BASLIK = ["email", "email", "phone", "phone", "fn", "ln", "ct", "country"]
ONIZLEME_SATIR = 5

# ERP'de ISO dışı ülke kodları -> telefon numaralandırma bölgesi (KKTC +90 392 kullanır).
TELEFON_BOLGE_ESLEME = {"CT": "TR"}

_TR_KUCUK = str.maketrans({"I": "ı", "İ": "i"})
_INTL_KUCUK = str.maketrans({"I": "i", "İ": "i"})
_EPOSTA = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# --- normalizasyon (saf fonksiyonlar — testlenir) -----------------------------------------
def tr_kucuk(metin, turkce=True):
    """Küçük harf; kenar/çoklu boşluk kırpılır. ``turkce=True`` (TR/KKTC kaydı): I->ı, İ->i.
    Yabancı kayıtta I ve İ -> i (ERP büyük harfle "ALİ" de "ALI" da saklayabilir; yabancı isimde
    "alı" Meta eşleşmesini bozar)."""
    return " ".join((metin or "").translate(_TR_KUCUK if turkce else _INTL_KUCUK).lower().split())


def turkce_mi(ulke_kod):
    return (ulke_kod or "").upper() in ("TR", "CT")


def eposta_meta(ham):
    """Küçük harf + boşluksuz; biçimsizse None."""
    e = re.sub(r"\s+", "", ham or "").lower()
    return e if e and _EPOSTA.match(e) else None


def ulke_meta(kod):
    """ISO-2 küçük harf; ISO dışı (örn. ERP'deki 'CT' = KKTC) ise boş."""
    kod = (kod or "").upper()
    return kod.lower() if kod in phonenumbers.SUPPORTED_REGIONS else ""


def ad_meta(ad_soyad, turkce=True):
    """(fn, ln): ilk kelime / son kelime, küçük harf (bkz. tr_kucuk). Tek kelimeyse ln boş."""
    kelimeler = tr_kucuk(ad_soyad, turkce).split()
    if not kelimeler:
        return "", ""
    return kelimeler[0], (kelimeler[-1] if len(kelimeler) > 1 else "")


def telefon_meta(ham, ulke_kod):
    """Meta biçimi telefon: (rakamlar, None) ya da (None, neden).

    neden: 'ulke_yok' (numara + / 00 ile başlamıyor ve kartta ülke yok) | 'gecersiz'.
    '+'/'00' ile başlıyorsa ülke kodu numaradan okunur; değilse kartın ülkesiyle çözülür
    (ulusal biçim) — ülke koduyla ama '+' olmadan yazılmış numaralar da (örn. 212522539256, FAS)
    aynı ülkeye düşüyorsa kabul edilir."""
    t = re.sub(r"[^\d+]", "", ham or "")
    if t.startswith("00"):
        t = "+" + t[2:]
    rakam = t.replace("+", "")
    if not rakam:
        return None, "bos"

    def _e164(p):
        return phonenumbers.format_number(p, phonenumbers.PhoneNumberFormat.E164)[1:]

    def _parse(metin, bolge):
        try:
            return phonenumbers.parse(metin, bolge)
        except phonenumbers.NumberParseException:
            return None

    if t.startswith("+"):
        p = _parse("+" + rakam, None)
        if p is not None and phonenumbers.is_possible_number(p):
            return _e164(p), None
        return None, "gecersiz"

    bolge = (ulke_kod or "").upper()
    bolge = TELEFON_BOLGE_ESLEME.get(bolge, bolge)
    if bolge not in phonenumbers.SUPPORTED_REGIONS:
        return None, "ulke_yok"
    ulusal = _parse(rakam, bolge)
    uluslararasi = _parse("+" + rakam, None)
    ayni_ulke = (uluslararasi is not None
                 and phonenumbers.region_code_for_number(uluslararasi) == bolge)
    for p, sart in ((ulusal, True), (uluslararasi, ayni_ulke)):
        if p is not None and sart and phonenumbers.is_valid_number(p):
            return _e164(p), None
    for p, sart in ((ulusal, True), (uluslararasi, ayni_ulke)):
        if p is not None and sart and phonenumbers.is_possible_number(p):
            return _e164(p), None
    return None, "gecersiz"


# --- kişi toplama + tekilleştirme ---------------------------------------------------------
class Kisi:
    """Bir kaynak kişi (kart satırı ya da yetkili). ``kaynak``: (kart_id, kapali_mi, kapanis_nedeni)."""

    __slots__ = ("epostalar", "telefonlar", "fn", "ln", "ct", "country", "kaynak")

    def __init__(self, epostalar, telefonlar, fn, ln, ct, country, kaynak):
        self.epostalar, self.telefonlar = epostalar, telefonlar
        self.fn, self.ln, self.ct, self.country, self.kaynak = fn, ln, ct, country, kaynak


def tekillestir(kisiler):
    """Ortak telefon/e-postası olan kişileri birleştirir (union-find). Döner: satır sözlükleri listesi.

    Her bileşenin benzersiz e-posta/telefonları ilk görülme sırasıyla 2'şer 2'şer satırlara bölünür;
    isim/şehir/ülke bileşende ilk dolu değerden alınır. Satır, bileşendeki TÜM kaynak kartlar
    kapalıysa 'kapali' sayılır."""
    ebeveyn = list(range(len(kisiler)))

    def bul(i):
        while ebeveyn[i] != i:
            ebeveyn[i] = ebeveyn[ebeveyn[i]]
            i = ebeveyn[i]
        return i

    sahip = {}
    for i, k in enumerate(kisiler):
        for anahtar in [("e", e) for e in k.epostalar] + [("p", p) for p in k.telefonlar]:
            if anahtar in sahip:
                a, b = bul(i), bul(sahip[anahtar])
                if a != b:
                    ebeveyn[max(a, b)] = min(a, b)
            else:
                sahip[anahtar] = i

    gruplar = OrderedDict()
    for i in range(len(kisiler)):
        gruplar.setdefault(bul(i), []).append(kisiler[i])

    satirlar = []
    for grup in gruplar.values():
        epostalar = list(OrderedDict.fromkeys(e for k in grup for e in k.epostalar))
        telefonlar = list(OrderedDict.fromkeys(p for k in grup for p in k.telefonlar))
        isimli = next((k for k in grup if k.fn), None)
        fn, ln = (isimli.fn, isimli.ln) if isimli else ("", "")
        ct = next((k.ct for k in grup if k.ct), "")
        country = next((k.country for k in grup if k.country), "")
        kaynaklar = [k.kaynak for k in grup]
        kapali = all(kap for _, kap, _ in kaynaklar)
        neden = next((n for _, kap, n in kaynaklar if kap), "") if kapali else ""
        parca = max((len(epostalar) + 1) // 2, (len(telefonlar) + 1) // 2, 1)
        for j in range(parca):
            satirlar.append({
                "email": epostalar[2 * j:2 * j + 2], "phone": telefonlar[2 * j:2 * j + 2],
                "fn": fn, "ln": ln, "ct": ct, "country": country,
                "kapali": kapali, "neden": neden, "kartlar": sorted({kid for kid, _, _ in kaynaklar}),
                "birlesen": len(grup),
            })
    return satirlar


def csv_satiri(s):
    e = (s["email"] + ["", ""])[:2]
    p = (s["phone"] + ["", ""])[:2]
    return [e[0], e[1], p[0], p[1], s["fn"], s["ln"], s["ct"], s["country"]]


def maskele(s):
    """Rapor önizlemesi: telefonların son 4 hanesi dışında, e-posta/isim ilk harf dışında maskeli."""
    def tel(x):
        return ("*" * (len(x) - 4) + x[-4:]) if x else ""

    def ep(x):
        if not x:
            return ""
        yerel, _, alan = x.partition("@")
        return f"{yerel[:1]}***@{alan[:1]}***"

    def ad(x):
        return (x[:1] + "***") if x else ""

    r = csv_satiri(s)
    return [ep(r[0]), ep(r[1]), tel(r[2]), tel(r[3]), ad(r[4]), ad(r[5]), r[6], r[7]]


# --- komut -------------------------------------------------------------------------------
class Command(BaseCommand):
    help = "Meta reklamları için CRM'den müşteri listesi CSV'si üretir (salt okunur; ozel_dosyalar/meta_listeleri/)."

    def add_arguments(self, parser):
        parser.add_argument("--ulke", default="", help="Virgülle ISO kodları (örn. IQ,RO). Boş = tüm ülkeler.")
        parser.add_argument("--cikti", default="", help="Çıktı kök klasörü (varsayılan ozel_dosyalar/meta_listeleri).")

    def handle(self, *args, **opts):
        ulkeler = [u.strip().upper() for u in (opts["ulke"] or "").split(",") if u.strip()]
        kok = Path(opts["cikti"]) if opts["cikti"] else Path(settings.IK_OZEL_DIR) / "meta_listeleri"
        hedef = kok / tr_bugun().isoformat()

        with transaction.atomic():
            if connection.vendor == "postgresql":
                with connection.cursor() as c:
                    c.execute("SET TRANSACTION READ ONLY")
            aday = self._aday_kisileri(ulkeler)
            cari = self._cari_kisileri(ulkeler)

        aday_satir = tekillestir(aday["kisiler"])
        cari_satir = tekillestir(cari["kisiler"])

        old_umask = os.umask(0o077)
        try:
            hedef.mkdir(parents=True, exist_ok=True)
            self._yaz(hedef / "meta_TUMU.csv", aday_satir)
            self._yaz(hedef / "meta_CARILER.csv", cari_satir)
            rapor = self._rapor(hedef, ulkeler, aday, aday_satir, cari, cari_satir)
            (hedef / "rapor.txt").write_text(rapor, encoding="utf-8")
        finally:
            os.umask(old_umask)
        self.stdout.write(rapor)

    # -- kaynaklar
    def _aday_kisileri(self, ulkeler):
        qs = (AdayMusteri.objects.filter(silindi=False)
              .select_related("ulke", "sehir", "tip", "asama")
              .prefetch_related(Prefetch("yetkililer", queryset=AdayYetkili.objects.filter(silindi=False).order_by("pk")))
              .order_by("pk"))
        if ulkeler:
            qs = qs.filter(ulke__kod__in=ulkeler)
        kisiler, atlanan_tel, atlanan_eposta = [], [], []
        haric_tip, cari_olmus, iletisimsiz, dahil_kart = Counter(), 0, 0, 0
        tipler = Counter()
        for a in qs:
            tipler[(a.tip.ad, a.tip.sistem_kodu or "—")] += 1
            if a.tip.sistem_kodu not in DAHIL_TIP_KODLARI:
                haric_tip[a.tip.ad] += 1
                continue
            if a.cari_id:
                cari_olmus += 1
                continue
            dahil_kart += 1
            kapali = a.asama.rol == AdayAsamaTanim.Rol.KAPALI
            neden = KapanisNedeni(a.kapanis_nedeni).label if a.kapanis_nedeni else "(neden girilmemiş)"
            kaynak = (a.pk, kapali, neden)
            ulke_kod = a.ulke.kod if a.ulke_id else ""
            ct = tr_kucuk(a.sehir.ad, turkce_mi(ulke_kod)) if a.sehir_id else ""
            country = ulke_meta(ulke_kod)
            once = len(kisiler)
            self._kisi_ekle(kisiler, a.pk, [a.eposta, a.eposta_2], [a.telefon, a.telefon_2], "",
                            ulke_kod, ct, country, kaynak, atlanan_tel, atlanan_eposta)
            for y in a.yetkililer.all():
                self._kisi_ekle(kisiler, a.pk, [y.eposta], [y.telefon], y.ad_soyad,
                                ulke_kod, ct, country, kaynak, atlanan_tel, atlanan_eposta)
            if len(kisiler) == once:
                iletisimsiz += 1
        return {"kisiler": kisiler, "atlanan_tel": atlanan_tel, "atlanan_eposta": atlanan_eposta,
                "haric_tip": haric_tip, "cari_olmus": cari_olmus, "iletisimsiz": iletisimsiz,
                "dahil_kart": dahil_kart, "tipler": tipler}

    def _cari_kisileri(self, ulkeler):
        musteri = (Q(kategori__kod=MUSTERI_CARI_KATEGORI_KODU, kategori__ust__isnull=True)
                   | Q(kategori__ust__kod=MUSTERI_CARI_KATEGORI_KODU, kategori__ust__ust__isnull=True))
        tum = Cari.objects.filter(silindi=False)
        if ulkeler:
            tum = tum.filter(ulke__kod__in=ulkeler)
        haric_kat = Counter()
        for c in tum.exclude(musteri).select_related("kategori", "kategori__ust"):
            haric_kat[c.kategori.kod_yolu + " " + c.kategori.ad if c.kategori_id else "(kategorisiz)"] += 1
        qs = (tum.filter(musteri).select_related("ulke", "sehir")
              .prefetch_related(Prefetch("yetkililer", queryset=CariYetkili.objects.filter(silindi=False).order_by("pk")))
              .order_by("pk"))
        kisiler, atlanan_tel, atlanan_eposta = [], [], []
        iletisimsiz, dahil = 0, 0
        for c in qs:
            dahil += 1
            ulke_kod = c.ulke.kod if c.ulke_id else ""
            ct = tr_kucuk(c.sehir.ad, turkce_mi(ulke_kod)) if c.sehir_id else ""
            country = ulke_meta(ulke_kod)
            kaynak = (c.pk, False, "")
            once = len(kisiler)
            self._kisi_ekle(kisiler, c.pk, [c.eposta], [c.telefon, c.telefon_2], "",
                            ulke_kod, ct, country, kaynak, atlanan_tel, atlanan_eposta)
            for y in c.yetkililer.all():
                self._kisi_ekle(kisiler, c.pk, [y.eposta], [y.telefon], y.ad_soyad,
                                ulke_kod, ct, country, kaynak, atlanan_tel, atlanan_eposta)
            if len(kisiler) == once:
                iletisimsiz += 1
        return {"kisiler": kisiler, "atlanan_tel": atlanan_tel, "atlanan_eposta": atlanan_eposta,
                "haric_kat": haric_kat, "iletisimsiz": iletisimsiz, "dahil_kart": dahil}

    @staticmethod
    def _kisi_ekle(kisiler, kart_id, epostalar_ham, telefonlar_ham, ad_soyad, ulke_kod, ct, country,
                   kaynak, atlanan_tel, atlanan_eposta):
        epostalar, telefonlar = [], []
        for e in epostalar_ham:
            if not (e or "").strip():
                continue
            n = eposta_meta(e)
            if n:
                if n not in epostalar:
                    epostalar.append(n)
            else:
                atlanan_eposta.append((kart_id, e))
        for t in telefonlar_ham:
            if not (t or "").strip():
                continue
            n, neden = telefon_meta(t, ulke_kod)
            if n:
                if n not in telefonlar:
                    telefonlar.append(n)
            else:
                atlanan_tel.append((kart_id, t, neden, ulke_kod or "—"))
        if not epostalar and not telefonlar:
            return
        fn, ln = ad_meta(ad_soyad, turkce_mi(ulke_kod))
        kisiler.append(Kisi(epostalar, telefonlar, fn, ln, ct, country, kaynak))

    @staticmethod
    def _yaz(yol, satirlar):
        with open(yol, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(BASLIK)
            for s in satirlar:
                w.writerow(csv_satiri(s))
        os.chmod(yol, 0o600)

    # -- rapor
    def _rapor(self, hedef, ulkeler, aday, aday_satir, cari, cari_satir):
        L = []
        L.append(f"META LİSTESİ — {tr_bugun().strftime('%d.%m.%Y')}  (salt okunur; veritabanında değişiklik yok)")
        L.append(f"Ülke filtresi: {', '.join(ulkeler) if ulkeler else 'TÜM ÜLKELER'}")
        L.append(f"Klasör: {hedef}")
        L.append("")
        L.append("TİPLER (aday kartı sayısı) — DAHİL: " + ", ".join(DAHIL_TIP_KODLARI))
        for (ad, kod), n in sorted(aday["tipler"].items(), key=lambda x: -x[1]):
            L.append(f"  {'DAHİL ' if kod in DAHIL_TIP_KODLARI else 'hariç '} {ad:<32} [{kod}]  {n}")
        L.append("")
        for ad_, satir, veri in (("meta_TUMU.csv", aday_satir, aday), ("meta_CARILER.csv", cari_satir, cari)):
            tel = sum(1 for s in satir if s["phone"] and not s["email"])
            ep = sum(1 for s in satir if s["email"] and not s["phone"])
            iki = sum(1 for s in satir if s["email"] and s["phone"])
            bir = sum(1 for s in satir if s["birlesen"] > 1)
            L.append(f"{ad_}: {len(satir)} satır  (kaynak kart {veri['dahil_kart']}, "
                     f"iletişimsiz kart {veri['iletisimsiz']}, ham kişi {len(veri['kisiler'])}, "
                     f"birleştirilmiş satır {bir})")
            L.append(f"  sadece telefon {tel} | sadece e-posta {ep} | ikisi birden {iki}")
        L.append("")
        kap = [s for s in aday_satir if s["kapali"]]
        L.append(f"KAPALI kartlardan gelen satır (meta_TUMU): {len(kap)}")
        for n, k in Counter(s["neden"] for s in kap).most_common():
            L.append(f"  {n:<28} {k}")
        L.append("")
        L.append("ÜLKE BAZINDA SATIR — meta_TUMU.csv (çoktan aza)")
        for c, n in Counter(s["country"] or "(boş)" for s in aday_satir).most_common():
            L.append(f"  {c:<6} {n}")
        L.append("")
        L.append("ÜLKE BAZINDA SATIR — meta_CARILER.csv")
        for c, n in Counter(s["country"] or "(boş)" for s in cari_satir).most_common():
            L.append(f"  {c:<6} {n}")
        L.append("")
        L.append("HARİÇ TUTULAN ADAY KARTLARI")
        for t, n in aday["haric_tip"].most_common():
            L.append(f"  tip {t:<32} {n}")
        L.append(f"  cariye dönüşmüş (cari dosyasında) {aday['cari_olmus']}")
        L.append("HARİÇ TUTULAN CARİLER (120 MÜŞTERİLER dışı kategori)")
        for t, n in cari["haric_kat"].most_common():
            L.append(f"  {t:<40} {n}")
        L.append("")
        ortak_e = {e for s in aday_satir for e in s["email"]} & {e for s in cari_satir for e in s["email"]}
        ortak_p = {p for s in aday_satir for p in s["phone"]} & {p for s in cari_satir for p in s["phone"]}
        L.append(f"İki dosyada birden geçen: e-posta {len(ortak_e)}, telefon {len(ortak_p)} (bilgi; silinmedi)")
        L.append("")
        for ad_, veri in (("ADAY", aday), ("CARİ", cari)):
            L.append(f"YAZILMAYAN TELEFONLAR — {ad_} ({len(veri['atlanan_tel'])})  [kart id | numara | neden | kart ülkesi]")
            for kid, t, neden, u in veri["atlanan_tel"]:
                L.append(f"  #{kid} | {t} | {'ülke kodu çözülemedi' if neden == 'ulke_yok' else 'geçersiz numara'} | {u}")
            L.append(f"YAZILMAYAN E-POSTALAR — {ad_} ({len(veri['atlanan_eposta'])})")
            for kid, e in veri["atlanan_eposta"]:
                L.append(f"  #{kid} | {e}")
        L.append("")
        for ad_, satir in (("meta_TUMU.csv", aday_satir), ("meta_CARILER.csv", cari_satir)):
            L.append(f"ÖNİZLEME {ad_} — ilk {ONIZLEME_SATIR} satır (maskeli)")
            L.append("  " + ",".join(BASLIK))
            for s in satir[:ONIZLEME_SATIR]:
                L.append("  " + ",".join(maskele(s)))
        return "\n".join(L) + "\n"
