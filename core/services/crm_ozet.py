"""CRM ÖZETİ (dashboard): ülke bazında her adayın HANGİ KANALDAN aranıp EN SON NE yapıldığını tek tabloda gösterir; gözden kaçan adayları uyarı rozetleriyle yakalar.
"Bugün" sekmesi (``bugun``): TÜM ülkelerde geciken, bugünkü ve önümüzdeki ``YAKINDA_GUN`` günün takipleri tek listede.

Yalnız OKUR (yeni model/migration yok, hiçbir kayıt yazmaz). Tek sorgu: aday + ``annotate`` (soft-delete edilmiş aktiviteler sayılmaz) — son aktivite tarihi,
kanal bazında (WhatsApp / E-posta / Telefon-Görüşme-Toplantı) son temas, aktivite sayısı ve son aktivitenin tür + açıklaması (korele Subquery, ``-tarih, -id``).
Satır/KPI/aşama dağılımı bu tek sonuç kümesinden Python'da türetilir (N+1 yok); ikinci sorgu yalnız ülke seçicisi içindir. Aday sayısından bağımsız SABİT sorgu sayısı.

Kapalı aşama: ``AdayAsamaTanim.rol == KAPALI`` (CRM > Aşamalar'daki rol; sabit pk YOK). ``CARI`` rollü aşama (cariye dönüşmüş) kapalı sayılmaz — mevcut liste
ekranının sekme kuralıyla aynı (bkz. views._aday_tab_q).

Kanal durumu: WhatsApp 'var' = telefon_whatsapp / telefon_2_whatsapp işaretli, 'kuruldu' = WhatsApp aktivitesi var. E-posta 'var' = geçerli adres (dolu ve bounce
değil), 'kuruldu' = EPOSTA aktivitesi var, 'geçersiz' = adres(ler) var ama hepsi geçersiz.

Sessizlik: son aktivite bugünden ``SESSIZLIK_GUN`` (30) gün ya da daha eski (``>=``; mevcut listenin "30 günden eski" penceresiyle aynı: 29 gün içi = yakın).
"""
from __future__ import annotations

import datetime

from django.db.models import Count, Max, OuterRef, Q, Subquery

from core.metin import buyuk_harf_tr
from core.models import AdayAktivite, AdayAsamaTanim, AdayMusteri, Ulke
from core.services.aday import ERTELEME_ONEKI
from core.templatetags.core_extras import wa_link

SESSIZLIK_GUN = 30
HAFTA_GUN = 7
YAKINDA_GUN = 3
# "Bugün" sekmesinin grupları: kod → (ad, ton). Sıra listedeki grup sırasıdır.
GRUPLAR = (("geciken", "Geciken", "kirmizi"), ("bugun", "Bugün", "turuncu"), ("yakinda", "Yakında", "mavi"))
GRUP_KODLARI = tuple(k for k, _a, _t in GRUPLAR)
ACIKLAMA_UZUNLUK = 90
_TEL_TURLERI = (AdayAktivite.Tur.TELEFON, AdayAktivite.Tur.GORUSME, AdayAktivite.Tur.TOPLANTI)

# Uyarı rozetleri: kod → (Türkçe kısa ad, ton). Sıra rozetlerin satırda görünme sırasıdır.
UYARILAR = (
    ("hic_temas_yok", "Hiç temas yok", "kirmizi"),
    ("kanal_yok", "Kanal yok", "kirmizi"),
    ("eposta_gecersiz", "E-posta geçersiz", "kirmizi"),
    ("adim_gecmis", "Adım gecikti", "kirmizi"),
    ("wa_var_temas_yok", "WhatsApp yazılmadı", "turuncu"),
    ("eposta_var_temas_yok", "E-posta atılmadı", "turuncu"),
    ("adim_yok", "Adım yok", "turuncu"),
    ("uzun_sessizlik", "30+ gün sessiz", "turuncu"),
)
UYARI_AD = {k: ad for k, ad, _ton in UYARILAR}
UYARI_TON = {k: ton for k, _ad, ton in UYARILAR}
# Tablo süzgeci: uyarı kodları + KPI kartlarının süzgeçleri (uyarı rozeti olmayanlar).
FILTRE_KODLARI = tuple(k for k, _a, _t in UYARILAR) + ("hafta", "iki_kanal")
SIRALAMALAR = ("adim", "son", "potansiyel", "unvan")
TUR_IKON = {"GORUSME": "🤝", "TELEFON": "📞", "TOPLANTI": "👥", "EPOSTA": "✉\ufe0e", "WHATSAPP": "💬", "NOT": "📝"}
# Potansiyel noktasının rengi (CSS sınıfı); kullanıcı tanımlı diğer potansiyeller gri.
POTANSIYEL_NOKTA = {"YUKSEK": "yuksek", "ORTA": "orta", "DUSUK": "dusuk"}
_TR_KUCUK = str.maketrans({"I": "ı", "İ": "i"})


def normal_harf(ad: str) -> str:
    """Yalnız GÖRÜNÜM: tamamı büyük harfli tanım adını cümle düzenine çevirir ('TEMAS KURULDU' → 'Temas kuruldu'); karışık yazılmış ada dokunmaz."""
    if not ad or ad != buyuk_harf_tr(ad):
        return ad
    kucuk = ad.translate(_TR_KUCUK).lower()
    return buyuk_harf_tr(kucuk[0]) + kucuk[1:]


def _ikonlar(uyari: dict) -> list:
    """Firma adının yanındaki uyarı ikonları (KPI süzgeçleriyle aynı anlam). En fazla 3: 'hiç temas yok' ile 'sessiz' aynı satırda olamaz."""
    ikonlar = []
    if uyari["hic_temas_yok"]:
        ikonlar.append({"simge": "∅", "ad": UYARI_AD["hic_temas_yok"], "ton": "turuncu"})
    if uyari["adim_gecmis"]:
        ikonlar.append({"simge": "⏰", "ad": UYARI_AD["adim_gecmis"], "ton": "kirmizi"})
    kanal = [k for k in ("kanal_yok", "eposta_gecersiz") if uyari[k]]
    if kanal:
        ikonlar.append({"simge": "⚠\ufe0e", "ad": ", ".join(UYARI_AD[k] for k in kanal),
                        "ton": "kirmizi" if uyari["eposta_gecersiz"] else "turuncu"})
    if uyari["uzun_sessizlik"]:
        ikonlar.append({"simge": "💤", "ad": UYARI_AD["uzun_sessizlik"], "ton": "gri"})
    return ikonlar[:3]


def _kisalt(metin: str) -> str:
    m = " ".join((metin or "").split())
    return m if len(m) <= ACIKLAMA_UZUNLUK else m[:ACIKLAMA_UZUNLUK].rstrip() + "…"


def _kanal_wa(a) -> dict:
    var = bool(a.telefon_whatsapp or a.telefon_2_whatsapp)
    durum = "kuruldu" if a.son_wa_tarih else ("var" if var else "yok")
    return {"var": var, "kuruldu": bool(a.son_wa_tarih), "durum": durum, "tarih": a.son_wa_tarih}


def _kanal_eposta(a) -> dict:
    gecerli = bool((a.eposta and not a.eposta_gecersiz) or (a.eposta_2 and not a.eposta_2_gecersiz))
    var_adres = bool(a.eposta or a.eposta_2)
    gecersiz = var_adres and not gecerli
    if a.son_eposta_tarih:
        durum = "kuruldu"
    elif gecerli:
        durum = "var"
    elif gecersiz:
        durum = "gecersiz"
    else:
        durum = "yok"
    return {"var": gecerli, "gecersiz": gecersiz, "kuruldu": bool(a.son_eposta_tarih), "durum": durum, "tarih": a.son_eposta_tarih}


def _satir(a, bugun) -> dict:
    wa, ep = _kanal_wa(a), _kanal_eposta(a)
    adim_t = a.sonraki_adim_tarihi
    sessiz = a.son_akt_tarih is not None and (bugun - a.son_akt_tarih).days >= SESSIZLIK_GUN
    uyari = {
        "hic_temas_yok": a.akt_sayisi == 0,
        "wa_var_temas_yok": wa["var"] and not wa["kuruldu"],
        "eposta_var_temas_yok": ep["var"] and not ep["kuruldu"],
        "eposta_gecersiz": ep["gecersiz"],
        "kanal_yok": not wa["var"] and not ep["var"],
        "adim_gecmis": adim_t is not None and adim_t < bugun,
        "adim_yok": not (a.sonraki_adim or "").strip(),
        "uzun_sessizlik": sessiz,
    }
    kodlar = [k for k, _ad, _ton in UYARILAR if uyari[k]]
    if adim_t is None:
        adim_durum = ""
    elif adim_t < bugun:
        adim_durum = "gecmis"
    elif adim_t <= bugun + datetime.timedelta(days=HAFTA_GUN):
        adim_durum = "hafta"
    else:
        adim_durum = "ileri"
    return {
        "pk": a.pk, "unvan": a.unvan, "ilgili_kisi": a.ilgili_kisi, "sehir": a.sehir.ad if a.sehir_id else "", "ulke": a.ulke.ad if a.ulke_id else "",
        "cari_id": a.cari_id,
        "tip": {"ad": a.tip.ad, "renk": a.tip.renk, "kod": a.tip.sistem_kodu, "etiket": normal_harf(a.tip.ad)},
        "potansiyel": ({"ad": a.potansiyel.ad, "renk": a.potansiyel.renk, "sira": a.potansiyel.sira, "etiket": normal_harf(a.potansiyel.ad),
                        "nokta": POTANSIYEL_NOKTA.get(a.potansiyel.sistem_kodu, "dusuk")} if a.potansiyel_id else None),
        "asama": {"id": a.asama_id, "ad": a.asama.ad, "etiket": normal_harf(a.asama.ad), "renk": a.asama.renk, "sira": a.asama.sira,
                  "kapali": a.asama.rol == AdayAsamaTanim.Rol.KAPALI},
        "wa": wa, "eposta": ep,
        "son_tel_tarih": a.son_tel_tarih,
        "akt_sayisi": a.akt_sayisi,
        "son_akt_tarih": a.son_akt_tarih,
        "son_akt_tur": a.son_akt_tur,
        "son_akt_tur_etiket": AdayAktivite.Tur(a.son_akt_tur).label if a.son_akt_tur else "",
        "son_akt_aciklama": a.son_akt_aciklama or "",
        "son_akt_ozet": _kisalt(a.son_akt_aciklama or ""),
        "son_akt_ikon": TUR_IKON.get(a.son_akt_tur, ""),
        "sonraki_adim": a.sonraki_adim, "sonraki_adim_tarihi": adim_t, "adim_durum": adim_durum,
        "adim_gecikme": (bugun - adim_t).days if adim_durum == "gecmis" else 0,
        "ikonlar": _ikonlar(uyari),
        "uyari_kodlari": kodlar,
        "uyarilar": [{"kod": k, "ad": UYARI_AD[k], "ton": UYARI_TON[k]} for k in kodlar],
        "iki_kanal": wa["kuruldu"] and ep["kuruldu"],
    }


def _kpi(satirlar) -> dict:
    return {
        "toplam": len(satirlar),
        "iki_kanal": sum(1 for s in satirlar if s["wa"]["kuruldu"] and s["eposta"]["kuruldu"]),
        "yalniz_wa": sum(1 for s in satirlar if s["wa"]["kuruldu"] and not s["eposta"]["kuruldu"]),
        "yalniz_eposta": sum(1 for s in satirlar if s["eposta"]["kuruldu"] and not s["wa"]["kuruldu"]),
        "hic_temas_yok": sum(1 for s in satirlar if "hic_temas_yok" in s["uyari_kodlari"]),
        "adim_gecmis": sum(1 for s in satirlar if "adim_gecmis" in s["uyari_kodlari"]),
        "hafta": sum(1 for s in satirlar if s["adim_durum"] == "hafta"),
        "uzun_sessizlik": sum(1 for s in satirlar if "uzun_sessizlik" in s["uyari_kodlari"]),
    }


def _asama_dagilimi(satirlar) -> list:
    sayac = {}
    for s in satirlar:
        a = s["asama"]
        anahtar = (a["sira"], a["ad"])
        if anahtar not in sayac:
            sayac[anahtar] = {"id": a["id"], "ad": a["ad"], "etiket": a["etiket"], "renk": a["renk"], "sayi": 0}
        sayac[anahtar]["sayi"] += 1
    return [sayac[k] for k in sorted(sayac)]


def ulke_listesi() -> list:
    """Adayı olan ülkeler (ad sırasıyla) + açık (kapalı aşamada olmayan) aday sayısı — ülke seçicisi için (tek sorgu)."""
    aday = Q(aday_musteriler__silindi=False)
    acik = aday & ~Q(aday_musteriler__asama__rol=AdayAsamaTanim.Rol.KAPALI)
    qs = (Ulke.objects.filter(silindi=False)
          .annotate(toplam=Count("aday_musteriler", filter=aday), acik=Count("aday_musteriler", filter=acik))
          .filter(toplam__gt=0).order_by("ad"))
    return [{"id": u.pk, "ad": u.ad, "acik": u.acik, "toplam": u.toplam} for u in qs]


def _aday_sorgusu():
    """Silinmemiş adaylar + son temas/aktivite bilgileri (tek sorgu). Silinmiş aktiviteler ve erteleme notları (``ERTELEME_ONEKI``) sayılmaz:
    ertelemek temas değildir; son aktivite, "hiç temas yok" ve sessizlik hesabı değişmez (notlar adayın aktivite geçmişinde durur)."""
    erteleme = Q(aktiviteler__tur=AdayAktivite.Tur.NOT, aktiviteler__aciklama__startswith=ERTELEME_ONEKI)
    aktif = Q(aktiviteler__silindi=False) & ~erteleme
    son_sq = (AdayAktivite.objects.filter(aday=OuterRef("pk"), silindi=False)
              .exclude(tur=AdayAktivite.Tur.NOT, aciklama__startswith=ERTELEME_ONEKI)
              .order_by("-tarih", "-id"))
    return (AdayMusteri.objects.filter(silindi=False)
            .select_related("tip", "potansiyel", "asama", "sehir", "ulke")
            .annotate(
                son_akt_tarih=Max("aktiviteler__tarih", filter=aktif),
                son_wa_tarih=Max("aktiviteler__tarih", filter=aktif & Q(aktiviteler__tur=AdayAktivite.Tur.WHATSAPP)),
                son_eposta_tarih=Max("aktiviteler__tarih", filter=aktif & Q(aktiviteler__tur=AdayAktivite.Tur.EPOSTA)),
                son_tel_tarih=Max("aktiviteler__tarih", filter=aktif & Q(aktiviteler__tur__in=_TEL_TURLERI)),
                akt_sayisi=Count("aktiviteler", filter=aktif),
                son_akt_tur=Subquery(son_sq.values("tur")[:1]),
                son_akt_aciklama=Subquery(son_sq.values("aciklama")[:1]),
            )
            .order_by("unvan", "pk"))


def _wa_url(a):
    """İlk WhatsApp işaretli numaranın wa.me linki (yalnız rakam). Mevcut kural (``wa_link``): ülke kodu '+' ile yazılmamış numaradan link üretilmez."""
    for numara, isaretli in ((a.telefon, a.telefon_whatsapp), (a.telefon_2, a.telefon_2_whatsapp)):
        if isaretli and (url := wa_link(numara)):
            return url
    return None


def bugun(bugun_tarih: datetime.date) -> dict:
    """"Bugün yapılacaklar": tüm ülkeler, kapalı aşamalar hariç; sonraki adım tarihi en geç bugün + ``YAKINDA_GUN`` olan adaylar (tek sorgu).
    {'bugun', 'satirlar' [grup → tarih (eski önce) → potansiyel → unvan], 'ulkeler' [ülke bazında geciken/bugün/yakında sayımı]}."""
    qs = (_aday_sorgusu()
          .filter(sonraki_adim_tarihi__lte=bugun_tarih + datetime.timedelta(days=YAKINDA_GUN))
          .exclude(asama__rol=AdayAsamaTanim.Rol.KAPALI))
    satirlar = []
    for a in qs:
        s = _satir(a, bugun_tarih)
        t = a.sonraki_adim_tarihi
        s["grup"] = "geciken" if t < bugun_tarih else ("bugun" if t == bugun_tarih else "yakinda")
        s["ulke_id"] = a.ulke_id or 0                                     # 0 = ülkesi girilmemiş
        s["wa_url"] = _wa_url(a)
        satirlar.append(s)
    satirlar.sort(key=lambda s: (GRUP_KODLARI.index(s["grup"]), s["sonraki_adim_tarihi"], s["potansiyel"] is None,
                                 s["potansiyel"]["sira"] if s["potansiyel"] else 0, s["unvan"]))
    return {"bugun": bugun_tarih, "satirlar": satirlar, "ulkeler": ulke_sayimi(satirlar)}


def ulke_sayimi(satirlar) -> list:
    """"Bugün" satırlarının ülke bazında sayımı (en çok takibi olan ülke önce)."""
    sayac = {}
    for s in satirlar:
        u = sayac.setdefault(s["ulke_id"], {"id": s["ulke_id"], "ad": s["ulke"] or "ÜLKE YOK", "toplam": 0, **{k: 0 for k in GRUP_KODLARI}})
        u[s["grup"]] += 1
        u["toplam"] += 1
    return sorted(sayac.values(), key=lambda u: (-u["toplam"], u["ad"]))


def grup_suz(satirlar, grup: str) -> list:
    return [s for s in satirlar if not grup or s["grup"] == grup]


def ulke_suz(satirlar, ulke_id) -> list:
    return [s for s in satirlar if ulke_id is None or s["ulke_id"] == ulke_id]


def ozet(ulke_id, bugun: datetime.date, kapalilar_dahil: bool = False) -> dict:
    """{'bugun', 'ulke_id', 'kapalilar_dahil', 'satirlar' [süzgeçsiz, adaylar unvan sıralı], 'kpi', 'asama_dagilimi', 'ulkeler'}.
    ``ulke_id`` None = tüm ülkeler. Sorgu sayısı aday sayısından bağımsızdır (2)."""
    qs = _aday_sorgusu()
    if ulke_id is not None:
        qs = qs.filter(ulke_id=ulke_id)
    if not kapalilar_dahil:
        qs = qs.exclude(asama__rol=AdayAsamaTanim.Rol.KAPALI)
    satirlar = [_satir(a, bugun) for a in qs]
    return {"bugun": bugun, "ulke_id": ulke_id, "kapalilar_dahil": kapalilar_dahil, "satirlar": satirlar, "kpi": _kpi(satirlar),
            "asama_dagilimi": _asama_dagilimi(satirlar), "ulkeler": ulke_listesi()}


def filtrele(satirlar, kod: str) -> list:
    """Uyarı rozeti koduna ya da KPI süzgecine ('hafta', 'iki_kanal') göre satırları süzer; geçersiz/boş kod = süzme yok."""
    if kod not in FILTRE_KODLARI:
        return list(satirlar)
    if kod == "hafta":
        return [s for s in satirlar if s["adim_durum"] == "hafta"]
    if kod == "iki_kanal":
        return [s for s in satirlar if s["iki_kanal"]]
    return [s for s in satirlar if kod in s["uyari_kodlari"]]


def asama_filtrele(satirlar, asama_id) -> list:
    """Yalnız verilen aşamadaki satırlar; ``asama_id`` None = süzme yok."""
    if asama_id is None:
        return list(satirlar)
    return [s for s in satirlar if s["asama"]["id"] == asama_id]


def sirala(satirlar, anahtar: str) -> list:
    """'adim' (varsayılan): sonraki adım tarihine göre — gecikenler en üstte (tarih artan), sonra yaklaşanlar, tarihsizler sonda;
    'son': son aktivite eskiden yeniye (hiç aktivitesi olmayan en başta); 'potansiyel': potansiyel sırası (boş sonda); 'unvan'."""
    if anahtar == "son":
        return sorted(satirlar, key=lambda s: (s["son_akt_tarih"] is not None, s["son_akt_tarih"] or datetime.date.min, s["unvan"]))
    if anahtar == "potansiyel":
        return sorted(satirlar, key=lambda s: (s["potansiyel"] is None, s["potansiyel"]["sira"] if s["potansiyel"] else 0, s["unvan"]))
    if anahtar == "unvan":
        return sorted(satirlar, key=lambda s: s["unvan"])
    return sorted(satirlar, key=lambda s: (s["sonraki_adim_tarihi"] is None, s["sonraki_adim_tarihi"] or datetime.date.max, s["unvan"]))
