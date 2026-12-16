"""Formlar.

Sayı alanları İSTİSNASIZ tek parser/formatter'dan geçer (core.sayi).
İsim/soyisim TR büyük harfe çevrilir; e-posta küçük; TC/telefon doğrulanır.
"""
from __future__ import annotations

import re

from datetime import timedelta
from decimal import Decimal

from zoneinfo import ZoneInfo

from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User
from django.db.models import Q
from django.utils import timezone

from core.dogrulama import (VKN_TCKN_HATA, iban_dogrula, iban_dogrula_genel, tc_dogrula, telefon_dogrula, telefon_kanonik,
                            vkn_tckn_gecerli)
from core.metin import buyuk_harf_tr
from core.models import (
    AdayAktivite, AdayAsamaTanim, AdayMusteri, AdayMusteriKategori, AdayPotansiyelTanim,
    AdayTipTanim, Banka,
    BankaHesap, Birim, Cari, CariSevkAdresi,
    CariAktivite, CariKategori, KapanisNedeni,
    CekSenet, Depo, DuranVarlik, FaturaSatir, FaturaTipi, FirmaBanka,
    BelgeSablonu, HesapPlani, IsIstasyonu, IseGirisKaydi, Kasa, Kategori, KdvOrani, Operasyon, Personel, PersonelBelge, Varyant,
    PersonelIzin, PersonelUcret, Profil, Sehir, Stok, StokHareket, TanimRenk, TanimSecenegi,
    TevkifatOrani, Ulke, UretimEmri, YatirimProjesi, YevmiyeSatir,
)
from core.sayi import SayiHatasi, format_tr, parse_tr, yuvarla
from core.tarih import tr_bugun


class TRDecimalField(forms.CharField):
    """TR biçimli ondalık alan: parse_tr ile çözer, format_tr ile gösterir."""

    def __init__(self, *args, basamak: int = 2, **kwargs):
        self.basamak = basamak
        kwargs.setdefault("widget", forms.TextInput(attrs={"inputmode": "decimal"}))
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        if value is None:
            return None
        value = value.strip()
        if value == "":
            return None
        try:
            return parse_tr(value)
        except SayiHatasi:
            raise forms.ValidationError("Geçersiz sayı biçimi (örn. 1.234,56).")

    def prepare_value(self, value):
        if isinstance(value, Decimal):
            # basamak yalnız TİPİK gösterim hassasiyetidir — değerin kendisi ondan FAZLA
            # anlamlı ondalık taşıyorsa (örn. model alanı basamak'tan derin bir
            # decimal_places'e sahipse) round-trip'te (formu HİÇ değiştirmeden yeniden
            # kaydetmede) sessiz veri kaybı olmasın diye tam hassasiyetle gösterilir.
            if yuvarla(value, self.basamak) == value:
                return format_tr(value, self.basamak)
            tam_basamak = max(self.basamak, -value.normalize().as_tuple().exponent)
            return format_tr(value, tam_basamak)
        return value


class FisForm(forms.Form):
    tarih = forms.DateField(
        label="Muhasebe tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun,
    )
    aciklama = forms.CharField(
        label="Açıklama", required=False,
        widget=forms.TextInput(attrs={"maxlength": 500}),
    )


def _aktif_hesaplar():
    from core.services.hesap_plani import yaprak_hesaplar
    return yaprak_hesaplar()


class SatirForm(forms.Form):
    """Klasik yevmiye satırı: tutar BORÇ veya ALACAK sütununa yazılır."""

    # queryset burada DEĞİL __init__ içinde atanır — class gövdesindeki bir default
    # değer yalnız modül ilk import edildiğinde BİR KEZ hesaplanır (_aktif_hesaplar ->
    # yaprak_hesaplar -> _ust_kod_kumesi, hesap kodlarını set() ile hemen materyalize
    # eder); o andan sonra hangi hesaplar "üst/ara" olduğu donar ve bir daha
    # güncellenmez. __init__'te atamak her form örneğinde (istek başına) taze sorgu
    # garanti eder — bkz. KrediKartiHareketForm'daki "gider" alanı, aynı desen.
    hesap = forms.ModelChoiceField(
        label="Hesap", queryset=HesapPlani.objects.none(), to_field_name="hesap_kodu",
        empty_label="— hesap seç —", required=False,
    )
    islem_pb = forms.ChoiceField(
        label="İşlem PB", choices=YevmiyeSatir.IslemPB.choices, initial="TRY",
        required=False,
    )
    borc = TRDecimalField(label="Borç", basamak=2, required=False)
    alacak = TRDecimalField(label="Alacak", basamak=2, required=False)
    islem_kuru = TRDecimalField(
        label="İşlem kuru", basamak=6, initial=Decimal("1"), required=False,
    )
    aciklama = forms.CharField(label="Satır açıklaması", required=False)
    # Yalnız hesap 258 (Yapılmakta Olan Yatırımlar) ailesi seçilince anlamlı — fatura
    # dışı (örn. gümrükçü dekontu) tutarları projeye bağlamak için (bkz. clean()).
    yatirim_projesi = forms.ModelChoiceField(
        label="Yatırım projesi", queryset=YatirimProjesi.objects.none(), required=False,
        empty_label="— proje seç —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["hesap"].queryset = _aktif_hesaplar()
        self.fields["yatirim_projesi"].queryset = YatirimProjesi.objects.filter(
            silindi=False, durum=YatirimProjesi.Durum.DEVAM)
        self.fields["yatirim_projesi"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"

    def clean(self):
        cd = super().clean()
        hesap = cd.get("hesap")
        borc = cd.get("borc")
        alacak = cd.get("alacak")
        proje = cd.get("yatirim_projesi")
        if not hesap and not borc and not alacak:
            return cd
        if borc and alacak:
            raise forms.ValidationError(
                "Bir satırda yalnızca Borç veya Alacak dolu olabilir."
            )
        if not borc and not alacak:
            raise forms.ValidationError("Borç veya Alacak tutarı girin.")
        if not hesap:
            raise forms.ValidationError("Hesap seçin.")
        from core.services.hesap_plani import hesap_kodu_258_mi
        if proje and not hesap_kodu_258_mi(hesap.hesap_kodu):
            self.add_error("yatirim_projesi",
                           "Yatırım projesi yalnız 258 hesabı seçilince kullanılabilir.")
        if borc:
            cd["taraf"], cd["islem_tutari"] = "B", borc
        else:
            cd["taraf"], cd["islem_tutari"] = "A", alacak
        return cd

    def temiz_mi(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("taraf"))


class MizanFiltreForm(forms.Form):
    baslangic = forms.DateField(
        label="Başlangıç",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    bitis = forms.DateField(
        label="Bitiş",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )

    def clean(self):
        cd = super().clean()
        b, s = cd.get("baslangic"), cd.get("bitis")
        if b and s and b > s:
            raise forms.ValidationError("Başlangıç, bitişten sonra olamaz.")
        return cd


class BilancoTarihForm(forms.Form):
    """Bilanço TEK tarihtir (o tarihteki anlık durum), aralık değil."""
    tarih = forms.DateField(
        label="Bilanço Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))


# ---------------------------------------------------------------------------
# Kullanıcı yönetimi formları (Adım 2) — tarayıcı otomatik tamamlama KAPALI
# ---------------------------------------------------------------------------
_KAPALI = {"autocomplete": "off"}


def _eposta_giris_adi(eposta, haric_pk=None):
    """TC'siz kullanıcının giriş adı = e-posta (küçük harf). Boş / 150 karakteri aşan / başkasında olan e-posta reddedilir."""
    ad = (eposta or "").strip().lower()
    if not ad:
        raise forms.ValidationError("TC boşsa e-posta zorunlu: kullanıcı e-posta adresiyle giriş yapar.")
    if len(ad) > User._meta.get_field("username").max_length:
        raise forms.ValidationError("Giriş adı olarak kullanılacak e-posta en fazla 150 karakter olabilir.")
    if User.objects.filter(username__iexact=ad).exclude(pk=haric_pk).exists():
        raise forms.ValidationError("Bu e-posta ile giriş yapan bir kullanıcı zaten var.")
    return ad


class KullaniciEkleForm(forms.Form):
    tc = forms.CharField(
        label="TC Kimlik No", max_length=11, required=False, validators=[tc_dogrula],
        help_text="İsteğe bağlı. Boş bırakılırsa kullanıcı e-posta adresiyle giriş yapar (e-posta zorunlu olur).",
        widget=forms.TextInput(attrs={**_KAPALI, "inputmode": "numeric"}),
    )
    isim = forms.CharField(
        label="İsim", max_length=150, widget=forms.TextInput(attrs=_KAPALI),
    )
    soyisim = forms.CharField(
        label="Soyisim", max_length=150, widget=forms.TextInput(attrs=_KAPALI),
    )
    email = forms.EmailField(
        label="E-posta", required=False, widget=forms.EmailInput(attrs=_KAPALI),
    )
    telefon = forms.CharField(
        label="Telefon", validators=[telefon_dogrula],
        widget=forms.TextInput(attrs={**_KAPALI, "inputmode": "tel"}),
    )
    yonetici = forms.BooleanField(label="Yönetici", required=False)
    sifre = forms.CharField(
        label="Şifre",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_tc(self):
        tc = (self.cleaned_data.get("tc") or "").strip()
        if tc and User.objects.filter(username=tc).exists():
            raise forms.ValidationError("Bu TC ile kayıtlı kullanıcı zaten var.")
        return tc

    def clean(self):
        cleaned = super().clean()
        # TC geçersizse (hata zaten alanda) e-postaya DÜŞÜLMEZ: kullanıcı TC'yi düzeltsin ya da boşaltsın.
        if "tc" in cleaned and not cleaned["tc"] and "email" not in self.errors:
            try:
                cleaned["giris_adi"] = _eposta_giris_adi(cleaned.get("email"))
            except forms.ValidationError as e:
                self.add_error("email", e)
        elif cleaned.get("tc"):
            cleaned["giris_adi"] = cleaned["tc"]
        return cleaned

    def clean_sifre(self):
        sifre = self.cleaned_data["sifre"]
        password_validation.validate_password(sifre)
        return sifre

    def kaydet(self) -> User:
        cd = self.cleaned_data
        u = User(
            username=cd["giris_adi"],
            first_name=buyuk_harf_tr(cd["isim"].strip()),
            last_name=buyuk_harf_tr(cd["soyisim"].strip()),
            email=(cd.get("email") or "").strip().lower(),
            is_active=True,
        )
        u.set_password(cd["sifre"])
        u.save()
        Profil.objects.create(
            kullanici=u, telefon=telefon_kanonik(cd["telefon"]),
            yonetici=cd["yonetici"],
        )
        return u


class KullaniciDuzenleForm(forms.Form):
    isim = forms.CharField(
        label="İsim", max_length=150, widget=forms.TextInput(attrs=_KAPALI),
    )
    soyisim = forms.CharField(
        label="Soyisim", max_length=150, widget=forms.TextInput(attrs=_KAPALI),
    )
    email = forms.EmailField(
        label="E-posta", required=False, widget=forms.EmailInput(attrs=_KAPALI),
    )
    telefon = forms.CharField(
        label="Telefon", validators=[telefon_dogrula],
        widget=forms.TextInput(attrs={**_KAPALI, "inputmode": "tel"}),
    )
    yonetici = forms.BooleanField(label="Yönetici", required=False)
    aktif = forms.BooleanField(label="Aktif", required=False)
    sifre = forms.CharField(
        label="Yeni şifre (boş = değiştirme)", required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, *args, kullanici=None, **kwargs):
        self.kullanici = kullanici
        # Giriş adı e-postası olan (TC'siz açılmış) kullanıcı — yalnız bunlarda giriş adı e-postayı izler; başka hesaplara dokunulmaz.
        self.eposta_ile_giris = bool(kullanici and "@" in kullanici.username
                                     and kullanici.username.lower() == (kullanici.email or "").lower())
        if kullanici is not None and not args and "data" not in kwargs:
            try:
                profil = kullanici.profil
            except Profil.DoesNotExist:
                profil = None
            kwargs.setdefault("initial", {
                "isim": kullanici.first_name,
                "soyisim": kullanici.last_name,
                "email": kullanici.email,
                "telefon": profil.telefon if profil else "",
                "yonetici": profil.yonetici if profil else False,
                "aktif": kullanici.is_active,
            })
        super().__init__(*args, **kwargs)

    def clean_sifre(self):
        sifre = self.cleaned_data.get("sifre")
        if sifre:
            password_validation.validate_password(sifre, self.kullanici)
        return sifre

    def clean(self):
        cleaned = super().clean()
        # E-posta ile giriş yapan (TC'siz) kullanıcıda giriş adı e-postayı izler; e-posta boşaltılamaz.
        if self.eposta_ile_giris and "email" not in self.errors:
            try:
                cleaned["giris_adi"] = _eposta_giris_adi(cleaned.get("email"), haric_pk=self.kullanici.pk)
            except forms.ValidationError as e:
                self.add_error("email", e)
        return cleaned

    def kaydet(self) -> User:
        cd = self.cleaned_data
        u = self.kullanici
        if cd.get("giris_adi"):
            u.username = cd["giris_adi"]
        u.first_name = buyuk_harf_tr(cd["isim"].strip())
        u.last_name = buyuk_harf_tr(cd["soyisim"].strip())
        u.email = (cd.get("email") or "").strip().lower()
        u.is_active = cd["aktif"]
        if cd.get("sifre"):
            u.set_password(cd["sifre"])
        u.save()
        profil, _ = Profil.objects.get_or_create(kullanici=u)
        profil.telefon = telefon_kanonik(cd["telefon"])
        profil.yonetici = cd["yonetici"]
        profil.save()
        return u


class BirimForm(forms.Form):
    """Birim ekle/düzenle formu (STOKLAR). TR büyük harf + ondalık doğrulama serviste."""

    ad = forms.CharField(
        label="Ad", max_length=50,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    kisa_ad = forms.CharField(
        label="Kısa Ad", max_length=10,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ondalik = forms.IntegerField(
        label="Ondalık hane (0-6)", min_value=0, max_value=6, initial=0,
        widget=forms.NumberInput(attrs={"min": 0, "max": 6, "inputmode": "numeric"}))


class KategoriForm(forms.Form):
    """Kategori ekle/düzenle (STOKLAR). Yalnız Ad + Kod; TR büyük harf/benzersizlik
    serviste. Üst kategori formda DEĞİL — ekleme giriş noktasıyla belirlenir
    (kök: "+ Yeni Üst"; alt: bir üstün "+ Alt"'ından, ``?ust=`` ile). Muhasebe hesabı
    haritası da şablonda ``hesap_<fatura_tipi_id>`` select'leriyle gelir.
    """

    ad = forms.CharField(
        label="Ad", max_length=100,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    kod = forms.CharField(
        label="Kod", max_length=30,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    hizmet_kategorisi = forms.BooleanField(label="Hizmet (stok hareketi yapmaz)", required=False)


class FaturaTipiForm(forms.Form):
    """Fatura tipi ekle/düzenle (STOKLAR). Ad TR büyük harf + benzersizlik serviste."""

    ad = forms.CharField(
        label="Ad", max_length=100,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    yon = forms.ChoiceField(label="Yön", choices=FaturaTipi.Yon.choices)
    sira = forms.IntegerField(
        label="Sıra", min_value=0, initial=0,
        widget=forms.NumberInput(attrs={"min": 0, "inputmode": "numeric"}))
    gider = forms.BooleanField(
        label="Gider faturası (kalemler stok yerine gider hesabına yazılır; depo/stok hareketi yok — "
              "yalnız Alış)", required=False)
    stopajli = forms.BooleanField(
        label="GV stopajlı (serbest meslek makbuzu — faturada stopaj oranı girilir; "
              "yalnız gider faturası)", required=False)
    yalniz_kdv = forms.BooleanField(
        label="Yalnız KDV (matrah fişe yazılmaz — fişe yalnız 191 KDV borç / cari alacak yazılır; stok hareketi yok; "
              "yalnız Alış, gider/stopajlı ile birlikte olmaz)", required=False)


class StokForm(forms.Form):
    """Stok kartı ekle/düzenle (STOKLAR). Kod OTOMATİK (formda yok). Kategori yalnız
    eklemede (akıllı arama; düzenlemede ``duzenle=True`` ile kaldırılır — kod/kategori
    sabit). Ad TR büyük harf + doğrulamalar serviste.
    """

    ad = forms.CharField(
        label="Ad", max_length=200,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    kategori = forms.ModelChoiceField(
        label="Alt Kategori", queryset=Kategori.objects.none(),
        empty_label="— alt kategori seç —")
    uretim_birimi = forms.ModelChoiceField(
        label="Üretim Birimi", queryset=Birim.objects.none(),
        empty_label="— birim seç —")
    fatura_birimi = forms.ModelChoiceField(
        label="Fatura Birimi", queryset=Birim.objects.none(),
        empty_label="— birim seç —")
    cevirici = TRDecimalField(label="Çevirici", basamak=4, initial=Decimal("1"))
    kdv = forms.ModelChoiceField(
        label="KDV Oranı", queryset=KdvOrani.objects.none(),
        empty_label="— KDV oranı seç —")
    tevkifat = forms.ModelChoiceField(
        label="Tevkifat Oranı", queryset=TevkifatOrani.objects.none(), required=False,
        empty_label="— yok —")
    kritik_stok = TRDecimalField(
        label="Kritik stok seviyesi", basamak=3, initial=Decimal("0"), required=False)
    # Stoklu üretim (ara mamul başka ÜS'de planlanmaz, stoktan ayrılır) + kritik stok önerisi için parti miktarı.
    stoklu_uretim = forms.BooleanField(label="Stoklu üretim", required=False)
    parti_miktari = TRDecimalField(label="Parti miktarı", basamak=3, initial=Decimal("0"), required=False)
    tedarikci = forms.ModelChoiceField(
        label="Tedarikçi (Cari)", queryset=Cari.objects.none(), required=False,
        empty_label="— tedarikçi seç —")
    tedarikci_adi = forms.CharField(
        label="Tedarikçi Ürün Adı", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off",
                                      "placeholder": "tedarikçinin kullandığı isim — boşsa dahili ad kullanılır"}))
    alis_fiyati_pb = forms.ChoiceField(
        label="Alış Fiyatı Para Birimi", choices=Cari.PARA_CHOICES, required=False,
        initial="TRY")
    alis_fiyati = TRDecimalField(
        label="Alış Fiyatı", basamak=6, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "— girilmedi —"}))

    # Ürün grubu — birden çok seçilebilir, en az biri zorunlu (clean() + serviste).
    # Gruba göre formda hangi bölümlerin görüneceği JS ile ayarlanır (stok_form.html).
    satinalma_urunu = forms.BooleanField(label="Satınalma", required=False)
    uretim_urunu = forms.BooleanField(label="Üretim", required=False, initial=True)
    satis_urunu = forms.BooleanField(label="Satış", required=False)

    # Satış/teklif alanları — yalnız Satış işaretliyken formda görünür/anlamlıdır;
    # işaretli değilse serviste None'a (model_kodu için "") sabitlenir
    # (bkz. core/services/stok.py).
    model_kodu = forms.CharField(
        label="Model Kodu", max_length=30, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "örn. A21"}))
    ad_en = forms.CharField(
        label="Ürün Adı (İngilizce)", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off",
                                      "placeholder": "örn. Aluminium Platform Stepladder 2+1"}))
    hs_kodu = forms.CharField(
        label="H/S Kodu", max_length=20, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "örn. 7615.10"}))
    materyal = forms.CharField(
        label="Materyal (Türkçe)", max_length=100, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "örn. Alüminyum"}))
    materyal_en = forms.CharField(
        label="Materyal (İngilizce)", max_length=100, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "örn. Aluminium"}))
    basamak_sayisi = forms.IntegerField(
        label="Basamak Sayısı", required=False, min_value=0)
    basamak_gosterim = forms.CharField(
        label="Basamak Gösterimi", max_length=20, required=False,
        help_text="İsteğe bağlı. Doluysa tekliflerde Basamak yerine bu metin yazılır.",
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "örn. 2+2, 4+1"}))
    yukseklik = TRDecimalField(label="Yükseklik (cm)", basamak=1, required=False)
    acik_derinlik = TRDecimalField(label="Açık Derinlik (cm)", basamak=1, required=False)
    taban_genisligi = TRDecimalField(
        label="Taban Genişliği (cm)", basamak=1, required=False)
    kapali_boy = TRDecimalField(label="Kapalı Boy (cm)", basamak=1, required=False)
    agirlik = TRDecimalField(label="Ağırlık (kg)", basamak=2, required=False)
    azami_yuk = TRDecimalField(label="Azami Yük (kg)", basamak=2, required=False)
    cbm = TRDecimalField(label="CBM (m³ / adet)", basamak=3, required=False)
    yukleme_20dc = forms.IntegerField(
        label="20' DC Yükleme Adedi", required=False, min_value=0)
    yukleme_40hq = forms.IntegerField(
        label="40' HQ Yükleme Adedi", required=False, min_value=0)
    yukleme_tir = forms.IntegerField(
        label="TIR Yükleme Adedi", required=False, min_value=0)
    paket_ici_adet = forms.IntegerField(
        label="Paket İçi Adet", required=False, min_value=1, initial=1)
    gorsel = forms.ImageField(label="Ürün Görseli", required=False)

    # Satış fiyat listesi — PB başına sabit 4 alan (StokFiyat, Satış Teklifi ekranının
    # birim fiyatları buradan otomatik gelir). Boş bırakılan PB'nin fiyatı tanımsız kalır.
    fiyat_try = TRDecimalField(label="Satış Fiyatı (TRY)", basamak=4, required=False)
    fiyat_usd = TRDecimalField(label="Satış Fiyatı (USD)", basamak=4, required=False)
    fiyat_eur = TRDecimalField(label="Satış Fiyatı (EUR)", basamak=4, required=False)
    fiyat_gbp = TRDecimalField(label="Satış Fiyatı (GBP)", basamak=4, required=False)

    # Varyantlı kart (docs/varyant_kararlari.md): işaretliyse en az bir boyut seçilir; stok/maliyet kart + varyant bazında (adım 2+).
    varyantli = forms.BooleanField(label="Varyantlı kart", required=False)
    varyant_boyutlari = forms.MultipleChoiceField(
        label="Varyant boyutları", choices=Stok.VaryantBoyutu.choices, required=False,
        widget=forms.CheckboxSelectMultiple)

    def clean(self):
        cd = super().clean()
        if not (cd.get("satinalma_urunu") or cd.get("uretim_urunu")
               or cd.get("satis_urunu")):
            raise forms.ValidationError(
                "En az bir grup (Satınalma/Üretim/Satış) seçilmelidir.")
        if cd.get("varyantli") and not cd.get("varyant_boyutlari"):
            self.add_error("varyant_boyutlari", "Varyantlı kartta en az bir boyut seçin.")
        return cd

    def __init__(self, *args, duzenle: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.birim import aktif_birimler
        b = aktif_birimler()
        self.fields["uretim_birimi"].queryset = b
        self.fields["fatura_birimi"].queryset = b
        self.fields["kdv"].queryset = KdvOrani.objects.filter(silindi=False).order_by("oran")
        self.fields["kdv"].label_from_instance = lambda o: f"%{o.oran:g} {o.aciklama}"
        self.fields["tevkifat"].queryset = (
            TevkifatOrani.objects.filter(silindi=False).order_by("kod"))
        self.fields["tevkifat"].label_from_instance = (
            lambda o: f"{o.pay}/{o.payda} {o.aciklama}".strip())
        self.fields["tedarikci"].queryset = (
            _secilebilir_cariler(self))
        self.fields["tedarikci"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["tedarikci"].widget.attrs["class"] = "akilli-sec"
        if duzenle:
            self.fields.pop("kategori")
        else:
            self.fields["kategori"].queryset = (
                Kategori.objects.filter(silindi=False, ust__isnull=False)
                .select_related("ust").order_by("ust__kod", "kod"))
            self.fields["kategori"].label_from_instance = (
                lambda o: f"{o.ust.kod}-{o.kod}  {o.ust.ad} › {o.ad}")


class UlkeForm(forms.Form):
    """Ülke ekle/düzenle (CARİLER). Kod (ISO 2 harf) + ad TR büyük harf serviste."""

    kod = forms.CharField(
        label="ISO Kod (2 harf)", max_length=2,
        widget=forms.TextInput(attrs={"autocomplete": "off", "style": "text-transform:uppercase"}))
    ad = forms.CharField(
        label="Ad", max_length=80, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ad_en = forms.CharField(
        label="İngilizce Ad", max_length=80, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))


class VergiDairesiForm(forms.Form):
    """Vergi dairesi tanımı ekle/düzenle (CARİLER). Ad/il TR büyük harf + benzersizlik serviste."""

    ad = forms.CharField(label="Vergi Dairesi", max_length=100, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    il = forms.CharField(label="İl (isteğe bağlı)", max_length=60, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    kod = forms.CharField(label="GİB kodu (5 hane, isteğe bağlı)", max_length=5, required=False, widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "numeric"}))
    aktif = forms.BooleanField(label="Aktif (cari formunda seçilebilir)", required=False, initial=True)


class SehirForm(forms.Form):
    """Şehir ekle/düzenle (CARİLER). Ad ülke içinde benzersiz (serviste)."""

    ulke = forms.ModelChoiceField(
        label="Ülke", queryset=Ulke.objects.none(), empty_label="— ülke seç —")
    ad = forms.CharField(
        label="Ad", max_length=80, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    kod = forms.CharField(
        label="Plaka / Kod", max_length=10, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ad_en = forms.CharField(
        label="İngilizce Ad", max_length=80, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.lokasyon import aktif_ulkeler
        self.fields["ulke"].queryset = aktif_ulkeler()


class CariKategoriForm(forms.Form):
    """Cari kategori ekle/düzenle (CARİLER). Ad+Kod TR büyük harf + benzersizlik serviste.
    Üst kategori formda değil — ekleme giriş noktasıyla belirlenir (kök / +Alt)."""

    ad = forms.CharField(
        label="Ad", max_length=100, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    kod = forms.CharField(
        label="Kod", max_length=10, widget=forms.TextInput(attrs={"autocomplete": "off"}))


def _secilebilir_cariler(form):
    """Yeni belge/hareket formlarının cari seçenekleri: silinmemiş + AKTİF cariler; düzenlenen kaydın (initial ya da POST'taki) mevcut carisi pasif
    olsa da listede kalır. Yeni belgede PASİF cari servis katmanında ayrıca reddedilir (services.cari.pasif_kontrol)."""
    from core.services.cari import secilebilir_cariler
    ek = []
    for ad in ("cari", "karsi", "karsi_cari", "fasoncu", "fason_cari", "tedarikci"):
        degerler = [form.initial.get(ad)]
        if form.is_bound:
            degerler.append(form.data.get(form.add_prefix(ad)))
        for v in degerler:
            v = getattr(v, "pk", v)
            if v not in (None, "") and str(v).isdigit():
                ek.append(int(v))
    return secilebilir_cariler(ek)


class SehirSelect(forms.Select):
    """Şehir <select>'i: her seçeneğe ``data-ulke`` (ülke pk) ekler ve ``data-ulke-bagli`` ile işaretlenir —
    ortak JS (``_ulke_sehir.html``) ülke seçimine göre listeyi süzer. Alan adı ``...sehir`` ise eşi ``...ulke`` alanıdır."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.attrs["data-ulke-bagli"] = "1"

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        secenek = super().create_option(name, value, label, selected, index, subindex=subindex, attrs=attrs)
        ornek = getattr(value, "instance", None)                       # ModelChoiceIteratorValue — boş seçenekte yok
        if ornek is not None:
            secenek["attrs"]["data-ulke"] = str(ornek.ulke_id)
        return secenek


class UlkeSehirKurali:
    """Ülke + şehir alanı olan formların SUNUCU tarafı kuralı (JS süzmesi atlatılsa/devre dışı olsa da): şehir seçilen ülkeye ait olmalı."""

    SEHIR_ULKE_UYUMSUZ = "Seçilen şehir bu ülkeye ait değil."
    SEHIR_ULKE_YOK = "Şehir seçmek için önce ülke seçin."

    def clean(self):
        cleaned = super().clean()
        ulke, sehir = cleaned.get("ulke"), cleaned.get("sehir")
        if sehir is not None:
            if ulke is None:
                if "ulke" not in self.errors:
                    self.add_error("sehir", self.SEHIR_ULKE_YOK)
            elif sehir.ulke_id != ulke.pk:
                self.add_error("sehir", self.SEHIR_ULKE_UYUMSUZ)
        return cleaned


class CariForm(UlkeSehirKurali, forms.Form):
    """Cari kartı ekle/düzenle (CARİLER). Kod OTOMATİK (formda yok).
    Büyük harf/benzersizlik/sevk temizliği serviste."""

    _K = {"autocomplete": "off"}
    # Kimlik
    unvan = forms.CharField(label="Unvan / Ad Soyad", max_length=200,
                            widget=forms.TextInput(attrs=_K))
    kisa_ad = forms.CharField(label="Kısa Ad", max_length=80, required=False,
                              widget=forms.TextInput(attrs=_K))
    # Cari tipi (2026-10-13): Tüzel → VKN (10 hane), Şahıs → TCKN (11 hane); ekranda etiketler/alanlar tipe göre değişir (JS), doğrulama sunucuda.
    tip = forms.ChoiceField(label="Cari Tipi", choices=[("", "— seçin —")] + list(Cari.Tip.choices))
    kategori = forms.ModelChoiceField(label="Kategori", queryset=CariKategori.objects.none(),
                                      empty_label="— kategori seç —")
    # Vergi: tanımlı listeden aranabilir seçim (Cari / Vergi Daireleri); kartta yine yalnız ad saklanır.
    vergi_dairesi = forms.ChoiceField(label="Vergi Dairesi", required=False, choices=[("", "— vergi dairesi seç —")])
    vkn_tckn = forms.CharField(label="VKN / TCKN", max_length=15, required=False,
                               widget=forms.TextInput(attrs={**_K, "inputmode": "numeric"}))
    tax_id = forms.CharField(label="Tax ID (yurtdışı)", max_length=30, required=False,
                             widget=forms.TextInput(attrs=_K))
    # İletişim
    telefon = forms.CharField(label="Telefon", max_length=20, required=False,
                              widget=forms.TextInput(attrs={**_K, "inputmode": "tel"}))
    telefon_whatsapp = forms.BooleanField(label="Bu numara WhatsApp kullanıyor", required=False)
    telefon_2 = forms.CharField(label="Telefon 2", max_length=20, required=False,
                                widget=forms.TextInput(attrs={**_K, "inputmode": "tel"}))
    telefon_2_whatsapp = forms.BooleanField(label="Bu numara WhatsApp kullanıyor", required=False)
    eposta = forms.EmailField(label="E-posta", required=False,
                              widget=forms.EmailInput(attrs=_K))
    # Doğrulama/normalizasyon serviste (core.dogrulama.web_normalize) — UI'a güvenilmez
    # (spec invariant'ı); form yalnız ham metni alır, "www.x.com" gibi şemasız girişi
    # reddetmez (Django URLField burada reddedebilirdi).
    web = forms.CharField(label="Web", max_length=200, required=False,
                          widget=forms.TextInput(attrs=_K))
    ilgili_kisi = forms.CharField(label="Yetkili", max_length=120, required=False,
                                  widget=forms.TextInput(attrs=_K))
    kep_adresi = forms.CharField(label="KEP", max_length=100, required=False,
                                 widget=forms.TextInput(attrs=_K))
    # Ana adres
    ulke = forms.ModelChoiceField(label="Ülke", queryset=Ulke.objects.none(),
                                  required=False, empty_label="— ülke seç —")
    sehir = forms.ModelChoiceField(label="Şehir", queryset=Sehir.objects.none(),
                                   required=False, empty_label="— şehir seç —", widget=SehirSelect)
    adres = forms.CharField(label="Adres", required=False,
                            widget=forms.Textarea(attrs={"rows": 7, **_K}))
    # Ticari
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    # Yalnız para_birimi != TRY iken gösterilir (JS) — bkz. Cari.kur_tipi. required=False:
    # TRY carilerde/eski POST'larda hiç gönderilmeyebilir, servis katmanı boşsa MB_ALIS'e düşer.
    kur_tipi = forms.ChoiceField(label="Kur Tipi", choices=Cari.KurTipi.choices,
                                 initial=Cari.KurTipi.MB_ALIS, required=False)
    kur_degerleme = forms.ChoiceField(label="Kur Değerlemesi", choices=Cari.DegerlemeKurali.choices,
                                      initial=Cari.DegerlemeKurali.OTOMATIK, required=False)
    kur_farki_hedefi = forms.ChoiceField(label="Kur Farkı Hedefi", choices=Cari.KurFarkiHedefi.choices,
                                         initial=Cari.KurFarkiHedefi.OTOMATIK, required=False)
    iskonto_yuzdesi = TRDecimalField(label="Varsayılan İskonto %", basamak=2,
                                     initial=Decimal("0"), required=False)
    # Boş: koşul yok, fatura vade tarihi elle girilir (varsayılan). odeme_gunu alanı
    # yalnız GÜN_SONRA/SONRAKİ_AY_GÜNÜ seçiliyken gösterilir (JS) — bkz. cari_form.html.
    odeme_kosulu = forms.ChoiceField(
        label="Ödeme Koşulu", required=False,
        choices=[("", "— koşul yok (vade elle girilir) —")] + list(Cari.OdemeKosulu.choices))
    odeme_gunu = forms.IntegerField(label="Gün", required=False, min_value=0, max_value=365,
                                    widget=forms.NumberInput(attrs=_K))
    fason_faturasiz = forms.BooleanField(label="Faturasız fason (dönüş onayında cariye yaz)", required=False)
    notlar = forms.CharField(label="Notlar", required=False,
                             widget=forms.Textarea(attrs={"rows": 3, **_K}))

    def __init__(self, *args, mevcut_vkn=None, mevcut_vergi_dairesi=None, **kwargs):
        """``mevcut_vkn``: düzenlenen carinin kayıtlı VKN/TCKN'si — hatalı olsa bile alana DOKUNULMADIYSA (aynı değer) kayıt engellenmez.
        ``mevcut_vergi_dairesi``: kartta kayıtlı ama tanım listesinde olmayan değer — seçenek olarak korunur ("listede yok"), alana dokunulmazsa kayıt engellenmez."""
        super().__init__(*args, **kwargs)
        from core.services.vergi_dairesi import secenekler as vergi_dairesi_secenekleri
        secenekler = vergi_dairesi_secenekleri(mevcut_vergi_dairesi)               # "İL – AD (KOD)" etiketli, aranabilir; kartta kayıtlı ama listede olmayan değer korunur
        self.fields["vergi_dairesi"].choices = secenekler
        self.fields["vergi_dairesi"].widget.attrs["class"] = "akilli-sec"
        self.mevcut_vkn = (mevcut_vkn or "").strip() if mevcut_vkn is not None else None
        from core.services.cari_kategori import aktif_cari_kategoriler
        from core.services.lokasyon import aktif_sehirler, aktif_ulkeler
        # Cari yalnız ALT kategoriye bağlanır; üst (ana) kategoriler seçilemez.
        self.fields["kategori"].queryset = aktif_cari_kategoriler().filter(ust__isnull=False)
        self.fields["kategori"].label_from_instance = lambda o: f"{o.kod_yolu}  {o.ad}"
        self.fields["ulke"].queryset = aktif_ulkeler()
        self.fields["sehir"].queryset = aktif_sehirler()
        self.fields["sehir"].label_from_instance = lambda o: f"{o.ad} ({o.ulke.kod})"
        for f in ("kategori", "ulke", "sehir"):
            self.fields[f].widget.attrs["class"] = "akilli-sec"

    def clean_vkn_tckn(self):
        v = re.sub(r"[\s.]", "", self.cleaned_data.get("vkn_tckn") or "")
        if not v:
            return ""
        if self.mevcut_vkn is not None and v == self.mevcut_vkn:      # dokunulmamış (olası hatalı) eski kayıt: engel değil, ekranda uyarı
            return v
        if not vkn_tckn_gecerli(v):
            raise forms.ValidationError(VKN_TCKN_HATA)
        return v

    def clean(self):
        cleaned = super().clean()
        from core.services.cari import tip_vkn_uyumsuzlugu
        hata = tip_vkn_uyumsuzlugu(cleaned.get("tip"), cleaned.get("vkn_tckn"))
        if hata:
            self.add_error("vkn_tckn", hata)
        return cleaned


class OperasyonEmirsizForm(forms.Form):
    """ÜRETİM > Emirsiz Üretim (2026-10-13): iş emrine / üretim siparişine bağlı olmayan operasyon kaydı — operasyon (reçete), varyant, depo, tarih, sağlam + fire,
    personel, not. Varyant seçimi şablonda elle çizilir (operasyonun çıktı kartına göre); burada yalnız doğrulanır."""

    operasyon = forms.ModelChoiceField(label="Operasyon (reçete)", queryset=None, empty_label="— operasyon seç —")
    varyant = forms.ModelChoiceField(label="Varyant", queryset=None, required=False)
    depo = forms.ModelChoiceField(label="Çıktı deposu", queryset=None, empty_label="— depo seç —")
    tarih = forms.DateField(label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), initial=tr_bugun)
    saglam = TRDecimalField(label="Sağlam adet", basamak=3)
    fire = TRDecimalField(label="Fire adet", basamak=3, required=False)
    personel = forms.ModelChoiceField(label="Personel", queryset=None, required=False, empty_label="— personel —")
    aciklama = forms.CharField(label="Not", max_length=300, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ayrilmis_onay = forms.BooleanField(label="Açık üretim siparişlerine ayrılmış stoktan kullanmayı onaylıyorum", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.models import Depo, Personel, StokVaryant
        from core.services.depo import aktif_depolar
        from core.services.uretim import aktif_operasyonlar
        self.fields["operasyon"].queryset = aktif_operasyonlar().exclude(istasyon__fason=True)         # fason istasyonlarında emirsiz kayıt yok
        self.fields["operasyon"].label_from_instance = lambda o: f"{o.istasyon.kod} — {o.cikti.kod} {o.cikti.ad}"
        self.fields["operasyon"].widget.attrs["class"] = "akilli-sec"
        self.fields["varyant"].queryset = StokVaryant.objects.filter(silindi=False)
        self.fields["depo"].queryset = aktif_depolar()
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["depo"].widget.attrs["class"] = "akilli-sec"
        self.fields["personel"].queryset = Personel.objects.filter(silindi=False).order_by("ad", "soyad")
        self.fields["personel"].label_from_instance = lambda p: f"{p.ad} {p.soyad}"


class OfisKarmaKesimForm(forms.Form):
    """ÜRETİM > Emirsiz Üretim > Karma kesim (ofis): istasyon, profil, kullanılan boy sayısı, tarih, depo, personel, not. Parça adetleri ``a_<parça stok pk>`` alanlarıyla
    ayrı gelir (şablon profilin aday parçalarından çizer); doğrulama ``core.services.karma_kesim``de."""

    istasyon = forms.ModelChoiceField(label="İş istasyonu", queryset=None, empty_label="— istasyon seç —")
    profil = forms.ModelChoiceField(label="Profil", queryset=None, empty_label="— profil seç —")
    boy_sayisi = forms.IntegerField(label="Kullanılan boy sayısı", min_value=1, widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off"}))
    depo = forms.ModelChoiceField(label="Depo", queryset=None, empty_label="— depo seç —")
    tarih = forms.DateField(label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), initial=tr_bugun)
    personel = forms.ModelChoiceField(label="Personel", queryset=None, required=False, empty_label="— personel —")
    aciklama = forms.CharField(label="Not", max_length=300, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ayrilmis_onay = forms.BooleanField(label="Açık üretim siparişlerine ayrılmış profil stoğundan kullanmayı onaylıyorum", required=False)
    asma_notu = forms.CharField(label="Süper kullanıcı: atölye engelini aşma notu", max_length=200, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.models import IsIstasyonu, Personel, Stok
        from core.services.depo import aktif_depolar
        self.fields["istasyon"].queryset = IsIstasyonu.objects.filter(silindi=False, fason=False).order_by("sira", "kod")
        self.fields["istasyon"].label_from_instance = lambda i: f"{i.kod} {i.ad}"
        self.fields["profil"].queryset = Stok.objects.filter(silindi=False, boy_uzunluk_mm__isnull=False).order_by("kod")
        self.fields["profil"].label_from_instance = lambda s: f"{s.kod} {s.ad}"
        self.fields["depo"].queryset = aktif_depolar()
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["personel"].queryset = Personel.objects.filter(silindi=False).order_by("ad", "soyad")
        self.fields["personel"].label_from_instance = lambda p: f"{p.ad} {p.soyad}"


class AdayMusteriKategoriForm(forms.Form):
    """Aday müşteri kategorisi ekle/düzenle (CRM). Ad+Kod TR büyük harf + benzersizlik
    serviste. Üst kategori formda değil — ekleme giriş noktasıyla belirlenir (kök / +Alt)."""

    ad = forms.CharField(
        label="Ad", max_length=100, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    kod = forms.CharField(
        label="Kod", max_length=10, widget=forms.TextInput(attrs={"autocomplete": "off"}))


class _AdayTanimFormTaban(forms.Form):
    """Tip/Potansiyel/Aşama tanım formlarının ortak alanları — sistem_kodu formda YOK
    (sistem kaydının kodu hiç değişmez, bkz. core.services.aday_tanim); ad/sıra/renk/aktif
    her zaman düzenlenebilir."""

    ad = forms.CharField(
        label="Ad", max_length=100, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    sira = forms.IntegerField(label="Sıra", initial=0, min_value=0)
    aktif = forms.BooleanField(label="Aktif", required=False, initial=True)
    renk = forms.ChoiceField(label="Renk", choices=TanimRenk.choices, initial=TanimRenk.GRI)


class AdayTipTanimForm(_AdayTanimFormTaban):
    cari_kategori_yurtici = forms.ModelChoiceField(
        label="Yurtiçi Cari Kategorisi", queryset=CariKategori.objects.none(),
        required=False, empty_label="— seçin —")
    cari_kategori_yurtdisi = forms.ModelChoiceField(
        label="Yurtdışı Cari Kategorisi", queryset=CariKategori.objects.none(),
        required=False, empty_label="— seçin —")
    cariye_donusturulebilir = forms.BooleanField(
        label="Cariye dönüştürülebilir", required=False, initial=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.cari_kategori import aktif_cari_kategoriler
        qs = aktif_cari_kategoriler()
        for f in ("cari_kategori_yurtici", "cari_kategori_yurtdisi"):
            self.fields[f].queryset = qs
            self.fields[f].label_from_instance = lambda o: f"{o.kod_yolu}  {o.ad}"
            self.fields[f].widget.attrs["class"] = "akilli-sec"


class AdayPotansiyelTanimForm(_AdayTanimFormTaban):
    sicak = forms.BooleanField(label="Sıcak sekmesine girer", required=False)


class AdayAsamaTanimForm(_AdayTanimFormTaban):
    rol = forms.ChoiceField(label="Rol", choices=AdayAsamaTanim.Rol.choices)


class AdayMusteriForm(UlkeSehirKurali, forms.Form):
    """Aday müşteri (CRM) ekle/düzenle. TR büyük harf serviste. Kasıtlı olarak Cari'nin
    Kimlik/İletişim + Kategori + Para Birimi + İskonto yapısını yansıtır."""

    _K = {"autocomplete": "off"}
    unvan = forms.CharField(label="Unvan / Ad Soyad", max_length=200,
                            widget=forms.TextInput(attrs=_K))
    ilgili_kisi = forms.CharField(label="İlgili Kişi", max_length=120, required=False,
                                  widget=forms.TextInput(attrs=_K))
    telefon = forms.CharField(label="Telefon", max_length=20, required=False,
                              widget=forms.TextInput(attrs={**_K, "inputmode": "tel"}))
    telefon_whatsapp = forms.BooleanField(label="Bu numara WhatsApp kullanıyor", required=False)
    telefon_2 = forms.CharField(label="Telefon 2", max_length=20, required=False,
                                widget=forms.TextInput(attrs={**_K, "inputmode": "tel"}))
    telefon_2_whatsapp = forms.BooleanField(label="Bu numara WhatsApp kullanıyor", required=False)
    eposta = forms.EmailField(label="E-posta", required=False,
                              widget=forms.EmailInput(attrs=_K))
    eposta_gecersiz = forms.BooleanField(label="Geçersiz (bounce)", required=False)
    eposta_2 = forms.EmailField(label="E-posta 2", required=False,
                                widget=forms.EmailInput(attrs=_K))
    eposta_2_gecersiz = forms.BooleanField(label="Geçersiz (bounce)", required=False)
    # Doğrulama/normalizasyon serviste (core.dogrulama.web_normalize) — bkz. CariForm.web.
    web = forms.CharField(label="Web", max_length=200, required=False,
                          widget=forms.TextInput(attrs=_K))
    ulke = forms.ModelChoiceField(label="Ülke", queryset=Ulke.objects.none(),
                                  required=False, empty_label="— ülke seç —")
    sehir = forms.ModelChoiceField(label="Şehir", queryset=Sehir.objects.none(),
                                   required=False, empty_label="— şehir seç —", widget=SehirSelect)
    adres = forms.CharField(label="Adres", required=False,
                            widget=forms.Textarea(attrs={"rows": 5, **_K}))
    # required=True (varsayılan) — seçenekler (optgroup'lu, yalnız yaprak kaynaklar
    # seçilebilir) __init__'te kurulur, bkz. _kaynak_secenekleri. queryset TÜM aktif
    # kaynakları (üst+alt) kapsar çünkü ModelChoiceField.clean() seçimi widget'ın
    # choices'ına değil queryset'e göre doğrular — yaprak kontrolü ayrıca clean()'de.
    kategori = forms.ModelChoiceField(label="Kaynak", queryset=AdayMusteriKategori.objects.none())
    farkli_firma_onay = forms.BooleanField(
        label="Farklı firma, yine de kaydet", required=False)
    tip = forms.ModelChoiceField(label="Tip", queryset=AdayTipTanim.objects.none())
    potansiyel = forms.ModelChoiceField(
        label="Potansiyel", queryset=AdayPotansiyelTanim.objects.none(),
        required=False, empty_label="— belirlenmedi —")
    asama = forms.ModelChoiceField(label="Aşama", queryset=AdayAsamaTanim.objects.none())
    kapanis_nedeni = forms.ChoiceField(
        label="Kapanış Nedeni",
        choices=[("", "— seçin —")] + list(KapanisNedeni.choices), required=False)
    sonraki_adim = forms.CharField(label="Sonraki Adım", max_length=200, required=False,
                                   widget=forms.TextInput(attrs=_K))
    sonraki_adim_tarihi = forms.DateField(
        label="Tarih", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=AdayMusteri.PARA_CHOICES,
                                    initial="TRY")
    iskonto_yuzdesi = TRDecimalField(label="Varsayılan İskonto %", basamak=2,
                                     initial=Decimal("0"), required=False)

    def __init__(self, *args, duzenlenen_aday=None, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.aday_kategori import aktif_aday_kategoriler
        from core.services.lokasyon import aktif_sehirler, aktif_ulkeler
        self.fields["ulke"].queryset = aktif_ulkeler()
        self.fields["sehir"].queryset = aktif_sehirler()
        self.fields["sehir"].label_from_instance = lambda o: f"{o.ad} ({o.ulke.kod})"
        kaynaklar = list(aktif_aday_kategoriler())
        self.fields["kategori"].queryset = AdayMusteriKategori.objects.filter(
            pk__in=[k.pk for k in kaynaklar])
        self.fields["kategori"].label_from_instance = lambda o: f"{o.kod_yolu}  {o.ad}"
        self.fields["kategori"].choices = self._kaynak_secenekleri(kaynaklar)
        # aktif=False tanımlar formda seçilemez — AMA düzenlenen adayın MEVCUT değeri
        # (artık pasif olsa bile) seçenek listesinden düşmesin (spec: "mevcut kayıtlarda
        # görünmeye devam eder").
        self.fields["tip"].queryset = self._tanim_secenekleri(
            AdayTipTanim, duzenlenen_aday and duzenlenen_aday.tip_id)
        self.fields["potansiyel"].queryset = self._tanim_secenekleri(
            AdayPotansiyelTanim, duzenlenen_aday and duzenlenen_aday.potansiyel_id)
        self.fields["asama"].queryset = self._tanim_secenekleri(
            AdayAsamaTanim, duzenlenen_aday and duzenlenen_aday.asama_id)
        # Kapanış Nedeni'nin JS'te gösterilip gizlenmesi asama <select> değerinin (pk)
        # KAPALI rolüne mi denk geldiğine bakar — template bu pk kümesini JS'e gömer.
        self.kapali_asama_pkleri = list(
            AdayAsamaTanim.objects.filter(silindi=False, rol=AdayAsamaTanim.Rol.KAPALI)
            .values_list("pk", flat=True))
        for f in ("ulke", "sehir", "kategori"):
            self.fields[f].widget.attrs["class"] = "akilli-sec"

    @staticmethod
    def _tanim_secenekleri(Model, mevcut_pk):
        qs = Model.objects.filter(silindi=False, aktif=True)
        if mevcut_pk:
            qs = Model.objects.filter(silindi=False, pk=mevcut_pk) | qs
        return qs.order_by("sira", "ad")

    @staticmethod
    def _kaynak_secenekleri(kaynaklar):
        """Hiyerarşik <select>: alt kaynağı olan üst başlıklar <optgroup> ETİKETİ olarak
        görünür (native HTML optgroup zaten seçilemez) — bkz. spec "Kaynak zorunlu, yalnız
        yaprak seçilebilir". Alt kaynağı OLMAYAN üstler (bugün 02 FUARLAR/03 TAVSİYE/
        04 ZİYARET gibi) kendileri birer yaprak olduğu için doğrudan seçilebilir <option>.
        En fazla 2 seviye olduğu için (bkz. aday_kategori_olustur) tek seviye gruplama yeter."""
        altlar = {}
        for k in kaynaklar:
            if k.ust_id:
                altlar.setdefault(k.ust_id, []).append(k)
        for grup in altlar.values():
            grup.sort(key=lambda k: k.kod)
        secenekler = [("", "— kaynak seç —")]
        for k in kaynaklar:
            if k.ust_id is not None:
                continue
            cocuklar = altlar.get(k.pk)
            if cocuklar:
                secenekler.append((f"{k.kod_yolu}  {k.ad}",
                                   [(c.pk, f"{c.kod_yolu}  {c.ad}") for c in cocuklar]))
            else:
                secenekler.append((k.pk, f"{k.kod_yolu}  {k.ad}"))
        return secenekler

    def clean(self):
        cleaned = super().clean()
        kategori = cleaned.get("kategori")
        if kategori is not None and kategori.alt_kategoriler.filter(silindi=False).exists():
            self.add_error("kategori", "Lütfen alt kaynak seçin.")
        asama = cleaned.get("asama")
        if asama and asama.rol == AdayAsamaTanim.Rol.KAPALI:
            if not cleaned.get("kapanis_nedeni"):
                self.add_error("kapanis_nedeni", "Aşama Kapalı iken kapanış nedeni zorunlu.")
        else:
            cleaned["kapanis_nedeni"] = ""
        if cleaned.get("sonraki_adim_tarihi") and not cleaned.get("sonraki_adim"):
            self.add_error("sonraki_adim",
                           "Sonraki adım tarihi girildiyse ne yapılacağı da yazılmalı.")
        return cleaned


class AdayAktiviteForm(forms.Form):
    """Aday aktivite (görüşme/temas) ekle/düzenle. Sonraki adım metni/tarihi de burada —
    kaydedilince adaya yazılır (bkz. core.services.aday.aday_aktivite_ekle/guncelle);
    Cari aktivite formunda bu alanlar YOK (spec kararı, dokunulmayacaklar listesi)."""

    tarih = forms.DateField(
        label="Tarih", initial=tr_bugun,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    tur = forms.ChoiceField(label="Tür", choices=AdayAktivite.Tur.choices)
    aciklama = forms.CharField(label="Açıklama", widget=forms.Textarea(attrs={"rows": 4}))
    sonraki_adim = forms.CharField(label="Sonraki Adım", max_length=200, required=False,
                                   widget=forms.TextInput(attrs={"autocomplete": "off"}))
    sonraki_adim_tarihi = forms.DateField(
        label="Sonraki Adım Tarihi", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("sonraki_adim_tarihi") and not cleaned.get("sonraki_adim"):
            self.add_error("sonraki_adim",
                           "Sonraki adım tarihi girildiyse ne yapılacağı da yazılmalı.")
        return cleaned


class AdayCariyeYeniCariForm(CariForm):
    """(A) Yeni cari aç — CariForm'un TÜMÜNÜ yeniden kullanır (spec: 'aynı form sınıfı/
    validasyon yeniden kullanılsın'); CariForm'un KENDİSİ değiştirilmez (dokunulmayacaklar
    listesi), yalnız bu ekrana özel EK kural miras alınarak eklenir: ülke Türkiye ise
    VKN/TCKN (10 veya 11 hane) + vergi dairesi zorunlu; yurtdışında (veya ülke boşsa) hiçbiri
    aranmaz — mevcut Cari'de format/checksum doğrulaması yok, yalnız hane sayısı kontrol
    edilir (spec: 'mevcut cari validasyonu varsa o' — yoktu)."""

    def clean(self):
        cleaned = super().clean()
        ulke = cleaned.get("ulke")
        turkiye_mi = bool(ulke) and ulke.kod == "TR"
        if turkiye_mi:
            vkn = (cleaned.get("vkn_tckn") or "").strip()
            if not vkn:
                self.add_error("vkn_tckn", "Türkiye'deki carilerde VKN/TCKN zorunlu.")
            elif not (vkn.isdigit() and len(vkn) in (10, 11)):
                self.add_error("vkn_tckn", "VKN/TCKN 10 (VKN) veya 11 (TCKN) haneli olmalı.")
            if not (cleaned.get("vergi_dairesi") or "").strip():
                self.add_error("vergi_dairesi", "Türkiye'deki carilerde vergi dairesi zorunlu.")
        return cleaned


class AdayCariyeMevcutCariForm(forms.Form):
    """(B) Mevcut cariye bağla — cari seçimi (unvan/kod ile akıllı-seç arama, mevcut deseni)."""

    cari = forms.ModelChoiceField(label="Cari", queryset=Cari.objects.none(),
                                  empty_label="— cari seç —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"


class CariSevkAdresiForm(UlkeSehirKurali, forms.Form):
    """Cari sevk (teslimat) adresi ekle/düzenle (çoklu). TR büyük harf serviste."""

    ad = forms.CharField(label="Adres Adı", max_length=100,
                         widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ulke = forms.ModelChoiceField(label="Ülke", queryset=Ulke.objects.none(),
                                  required=False, empty_label="— ülke seç —")
    sehir = forms.ModelChoiceField(label="Şehir", queryset=Sehir.objects.none(),
                                   required=False, empty_label="— şehir seç —", widget=SehirSelect)
    adres = forms.CharField(label="Adres", required=False,
                            widget=forms.Textarea(attrs={"rows": 5, "autocomplete": "off"}))
    varsayilan = forms.BooleanField(label="Varsayılan", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.lokasyon import aktif_sehirler, aktif_ulkeler
        self.fields["ulke"].queryset = aktif_ulkeler()
        self.fields["sehir"].queryset = aktif_sehirler()
        self.fields["sehir"].label_from_instance = lambda o: f"{o.ad} ({o.ulke.kod})"
        for f in ("ulke", "sehir"):
            self.fields[f].widget.attrs["class"] = "akilli-sec"


class CariBankaForm(forms.Form):
    """Cari banka hesabı ekle/düzenle. TR büyük harf serviste."""

    banka_adi = forms.CharField(label="Banka", max_length=100,
                                widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "TR IBAN girilince önerilir"}))
    hesap_sahibi = forms.CharField(label="Hesap Sahibi", max_length=200, required=False,
                                   widget=forms.TextInput(attrs={"autocomplete": "off"}))
    iban = forms.CharField(label="IBAN", max_length=40, required=False, validators=[iban_dogrula_genel],
                           widget=forms.TextInput(attrs={"autocomplete": "off", "class": "mono", "spellcheck": "false",
                                                         "placeholder": "TR12 3456 7890 1234 5678 9012 34"}))
    swift = forms.CharField(label="SWIFT/BIC", max_length=15, required=False,
                            widget=forms.TextInput(attrs={"autocomplete": "off"}))
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    aciklama = forms.CharField(label="Açıklama", max_length=200, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    varsayilan = forms.BooleanField(label="Varsayılan", required=False)

    def clean_iban(self):
        from core.dogrulama import iban_kanonik
        return iban_kanonik(self.cleaned_data.get("iban"))


class CariYetkiliForm(forms.Form):
    """Cari yetkili kişi ekle/düzenle. TR büyük harf serviste."""

    ad_soyad = forms.CharField(label="Ad Soyad", max_length=120,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    unvan = forms.CharField(label="Görev / Unvan", max_length=80, required=False,
                            widget=forms.TextInput(attrs={"autocomplete": "off"}))
    telefon = forms.CharField(label="Telefon", max_length=20, required=False,
                              widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "tel"}))
    whatsapp = forms.BooleanField(label="Bu numara WhatsApp kullanıyor", required=False)
    eposta = forms.EmailField(label="E-posta", required=False,
                              widget=forms.EmailInput(attrs={"autocomplete": "off"}))
    notlar = forms.CharField(label="Notlar", max_length=200, required=False,
                             widget=forms.TextInput(attrs={"autocomplete": "off"}))


class AdayYetkiliForm(forms.Form):
    """Aday yetkili kişi ekle/düzenle — CariYetkiliForm ile birebir aynı (bkz. dosya başı
    ilke: Cariye Dönüştür'ün alanları ileride birebir aktarabilmesi için)."""

    ad_soyad = forms.CharField(label="Ad Soyad", max_length=120,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    unvan = forms.CharField(label="Görev / Unvan", max_length=80, required=False,
                            widget=forms.TextInput(attrs={"autocomplete": "off"}))
    telefon = forms.CharField(label="Telefon", max_length=20, required=False,
                              widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "tel"}))
    whatsapp = forms.BooleanField(label="Bu numara WhatsApp kullanıyor", required=False)
    eposta = forms.EmailField(label="E-posta", required=False,
                              widget=forms.EmailInput(attrs={"autocomplete": "off"}))
    notlar = forms.CharField(label="Notlar", max_length=200, required=False,
                             widget=forms.TextInput(attrs={"autocomplete": "off"}))


class CariAktiviteForm(forms.Form):
    """Cari aktivite (görüşme/temas) ekle/düzenle. Dosya ekleri ayrı, çoklu işlenir (view'da)."""

    tarih = forms.DateField(
        label="Tarih", initial=tr_bugun,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    tur = forms.ChoiceField(label="Tür", choices=CariAktivite.Tur.choices)
    aciklama = forms.CharField(label="Açıklama", widget=forms.Textarea(attrs={"rows": 4}))


def _yaprak_hesap_alani(label):
    """Tanım listeleri için ortak: yaprak hesap akıllı-arama seçimi (opsiyonel)."""
    return forms.ModelChoiceField(
        label=label, queryset=HesapPlani.objects.none(), required=False,
        to_field_name="hesap_kodu", empty_label="— hesap seç (opsiyonel) —")


class KdvOraniForm(forms.Form):
    """KDV oranı ekle/düzenle (AYARLAR > Tanım Listeleri)."""

    sira = forms.IntegerField(label="Sıra", min_value=0, initial=0,
                              widget=forms.NumberInput(attrs={"min": 0, "inputmode": "numeric"}))
    aciklama = forms.CharField(label="Açıklama", max_length=100,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    oran = TRDecimalField(label="KDV Oranı (%)", basamak=2)
    hesap_borc = _yaprak_hesap_alani("Borç Hesabı (İndirilecek KDV)")
    hesap_alacak = _yaprak_hesap_alani("Alacak Hesabı (Hesaplanan KDV)")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.hesap_plani import yaprak_hesaplar
        yp = yaprak_hesaplar()
        for f in ("hesap_borc", "hesap_alacak"):
            self.fields[f].queryset = yp
            self.fields[f].widget.attrs["class"] = "akilli-sec"


class TevkifatOraniForm(forms.Form):
    """Tevkifat oranı ekle/düzenle (AYARLAR > Tanım Listeleri)."""

    kod = forms.CharField(label="Kod", max_length=20,
                          widget=forms.TextInput(attrs={"autocomplete": "off"}))
    pay = forms.IntegerField(label="Pay", min_value=0,
                             widget=forms.NumberInput(attrs={"min": 0, "inputmode": "numeric"}))
    payda = forms.IntegerField(label="Payda", min_value=1,
                               widget=forms.NumberInput(attrs={"min": 1, "inputmode": "numeric"}))
    aciklama = forms.CharField(label="Açıklama", max_length=200, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    hesap = _yaprak_hesap_alani("Muhasebe Hesap Kodu")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.hesap_plani import yaprak_hesaplar
        self.fields["hesap"].queryset = yaprak_hesaplar()
        self.fields["hesap"].widget.attrs["class"] = "akilli-sec"


class VaryantForm(forms.Form):
    """Varyant değeri ekle/düzenle (AYARLAR > Varyantlar). Kod/ad TR büyük harf + benzersizlik + tek varsayılan serviste."""

    sira = forms.IntegerField(label="Sıra", min_value=0, initial=0,
                              widget=forms.NumberInput(attrs={"min": 0, "inputmode": "numeric"}))
    kod = forms.CharField(label="Kod", max_length=30,
                          widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "örn. SEMTA, YOK, MR. MOP"}))
    ad = forms.CharField(label="Ad", max_length=100, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ad_en = forms.CharField(label="Ad (İngilizce — EN proforma/sipariş PDF'i)", max_length=100, required=False,
                            widget=forms.TextInput(attrs={"autocomplete": "off"}))
    aktif = forms.BooleanField(label="Aktif (seçilebilir)", required=False, initial=True)
    varsayilan = forms.BooleanField(label="Varsayılan (standart varyant)", required=False)


class TanimSecenegiForm(forms.Form):
    """Tanım seçeneği ekle/düzenle (AYARLAR > Tanım Listeleri: Yükleme Şekli / Ödeme Koşulu /
    Yükleme Tipi). ``kod`` yalnız Yükleme Tipi'nde gösterilir ve zorunludur (serviste)."""

    sira = forms.IntegerField(label="Sıra", min_value=0, initial=0,
                              widget=forms.NumberInput(attrs={"min": 0, "inputmode": "numeric"}))
    kod = forms.CharField(label="Kod", max_length=30, required=False,
                          widget=forms.TextInput(attrs={"autocomplete": "off",
                                                        "placeholder": "örn. 20DC, 40HQ, TIR"}))
    ad = forms.CharField(label="Ad", max_length=200,
                         widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ad_en = forms.CharField(label="Ad (İngilizce — EN teklif PDF'i)", max_length=200,
                            required=False,
                            widget=forms.TextInput(attrs={"autocomplete": "off",
                                                          "placeholder": "boşsa Türkçe ad kullanılır"}))
    varsayilan = forms.BooleanField(
        label="Varsayılan (yeni teklifte önceden seçili gelsin)", required=False)

    def __init__(self, *args, kategori=None, **kwargs):
        super().__init__(*args, **kwargs)
        if kategori != TanimSecenegi.Kategori.YUKLEME_TIPI:
            self.fields.pop("kod")


class KasaForm(forms.Form):
    ad = forms.CharField(label="Kasa Adı", max_length=100)
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    muhasebe = forms.ModelChoiceField(
        label="Muhasebe Hesabı", queryset=HesapPlani.objects.none(),
        to_field_name="hesap_kodu", empty_label="— hesap seç —")

    def __init__(self, *args, mevcut_hesap=None, **kwargs):
        super().__init__(*args, **kwargs)
        _muhasebe_kur(self, mevcut_hesap)


def _muhasebe_alani():
    return forms.ModelChoiceField(
        label="Muhasebe Hesabı", queryset=HesapPlani.objects.none(),
        to_field_name="hesap_kodu", empty_label="— hesap seç —")


def _muhasebe_kur(form, mevcut_kod=None):
    """Yaprak hesap dropdown'u. Düzenlemede mevcut bağlı hesap yaprak olmaktan
    çıkmışsa (sonradan alt hesap eklenmiş) ya da soft-delete edilmişse bile queryset'e
    dahil et — yoksa form boş render olur ve kayıt düzenlenemez hâle gelir. Yaprak
    olmayan hesap seçili bırakılırsa servis katmanı (_yaprak_hesap_coz) net hatayla reddeder."""
    from django.db.models import Q

    from core.services.hesap_plani import yaprak_hesaplar
    qs = yaprak_hesaplar()
    if mevcut_kod and not qs.filter(hesap_kodu=mevcut_kod).exists():
        leaf_pks = list(qs.values_list("pk", flat=True))
        qs = (HesapPlani.objects.filter(silindi=False)
              .filter(Q(pk__in=leaf_pks) | Q(hesap_kodu=mevcut_kod))
              .order_by("hesap_kodu"))
    form.fields["muhasebe"].queryset = qs
    form.fields["muhasebe"].widget.attrs["class"] = "akilli-sec"


class BankaForm(forms.Form):
    ad = forms.CharField(label="Banka Adı", max_length=150)
    kisa_ad = forms.CharField(label="Kısa Ad", max_length=50, required=False)
    sube = forms.CharField(label="Şube", max_length=100, required=False)
    swift_kod = forms.CharField(label="SWIFT/BIC", max_length=11, required=False)
    musteri_no = forms.CharField(label="Müşteri No", max_length=50, required=False)
    adres = forms.CharField(label="Adres", max_length=255, required=False)
    logo = forms.ImageField(label="Logo", required=False)


class BankaHesapForm(forms.Form):
    ad = forms.CharField(label="Hesap Adı", max_length=100)
    hesap_no = forms.CharField(label="Hesap No", max_length=40, required=False)
    iban = forms.CharField(label="IBAN", max_length=34, required=False)
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    muhasebe = _muhasebe_alani()

    def __init__(self, *args, mevcut_hesap=None, **kwargs):
        super().__init__(*args, **kwargs)
        _muhasebe_kur(self, mevcut_hesap)


class BankaKisaChoiceField(forms.ModelChoiceField):
    """Banka açılır listesi etiketi = kısa ad (yoksa tam ad)."""

    def label_from_instance(self, obj):
        return obj.kisa_ad or obj.ad


class KrediKartiForm(forms.Form):
    ad = forms.CharField(label="Kart Adı", max_length=100)
    banka = BankaKisaChoiceField(
        label="Banka", required=False, empty_label="— seçiniz —",
        queryset=Banka.objects.filter(silindi=False).order_by("ad"))
    kart_son4 = forms.CharField(label="Kart No (Son 4)", max_length=4, required=False)
    limit = TRDecimalField(label="Kart Limiti", basamak=2, required=False)
    kesim_gunu = forms.IntegerField(label="Hesap Kesim Günü", min_value=1, max_value=31, required=False)
    son_odeme_gunu = forms.IntegerField(label="Son Ödeme Günü", min_value=1, max_value=31, required=False)
    kurus_farki = forms.ChoiceField(
        label="Taksitte Kuruş Farkı", choices=(("SON", "Son taksite"), ("ILK", "İlk taksite")), initial="SON",
        help_text="Taksit tutarı tam bölünmezse artan/eksik kuruş hangi taksite eklensin (bankanın ekstreleriyle aynı olacak şekilde seçin).")
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    muhasebe = _muhasebe_alani()

    def __init__(self, *args, mevcut_hesap=None, **kwargs):
        super().__init__(*args, **kwargs)
        _muhasebe_kur(self, mevcut_hesap)


class KrediForm(forms.Form):
    ad = forms.CharField(label="Kredi Adı", max_length=100)
    banka = BankaKisaChoiceField(
        label="Banka", required=False, empty_label="— seçiniz —",
        queryset=Banka.objects.filter(silindi=False).order_by("ad"))
    anapara = TRDecimalField(label="Anapara", basamak=2, required=False)
    faiz_orani = TRDecimalField(label="Aylık Faiz Oranı (%)", basamak=4, required=False)
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    muhasebe = _muhasebe_alani()

    def __init__(self, *args, mevcut_hesap=None, **kwargs):
        super().__init__(*args, **kwargs)
        _muhasebe_kur(self, mevcut_hesap)


class CekHesapAyariForm(forms.Form):
    """Çek/Senet muhasebe hesap eşlemesi: her durum için çek + senet hesabı (opsiyonel)."""
    portfoy_cek = _muhasebe_alani()
    portfoy_senet = _muhasebe_alani()
    tahsilde_cek = _muhasebe_alani()
    tahsilde_senet = _muhasebe_alani()
    teminatta_cek = _muhasebe_alani()
    teminatta_senet = _muhasebe_alani()
    verilen_cek = _muhasebe_alani()
    verilen_senet = _muhasebe_alani()
    doviz_cari_ara = _muhasebe_alani()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.cek import AYAR_ALANLARI
        AYAR_ALANLARI = (*AYAR_ALANLARI, "doviz_cari_ara")
        from core.services.hesap_plani import yaprak_hesaplar
        from django.db.models import Q
        qs = yaprak_hesaplar()
        leaf_pks = None
        for ad in AYAR_ALANLARI:
            f = self.fields[ad]
            f.required = False
            # Düzenlemede mevcut hesap yaprak olmaktan çıkmış/silinmişse bile koru.
            mevcut = (self.initial.get(ad) or self.data.get(ad) or "")
            if mevcut and not qs.filter(hesap_kodu=mevcut).exists():
                if leaf_pks is None:
                    leaf_pks = list(yaprak_hesaplar().values_list("pk", flat=True))
                f.queryset = (HesapPlani.objects.filter(silindi=False)
                              .filter(Q(pk__in=leaf_pks) | Q(hesap_kodu=mevcut))
                              .order_by("hesap_kodu"))
            else:
                f.queryset = qs
            f.widget.attrs["class"] = "akilli-sec"


class FirmaBilgisiForm(forms.Form):
    """AYARLAR > Firma Bilgileri — TR büyük harf serviste (e-posta/web hariç, bkz. core/metin.py)."""
    unvan = forms.CharField(label="Unvan", max_length=200, required=False,
                            widget=forms.TextInput(attrs={"autocomplete": "off"}))
    vergi_dairesi = forms.CharField(label="Vergi Dairesi", max_length=100, required=False,
                                    widget=forms.TextInput(attrs={"autocomplete": "off"}))
    vergi_no = forms.CharField(label="Vergi No", max_length=20, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    telefon = forms.CharField(label="Telefon", max_length=30, required=False,
                              widget=forms.TextInput(attrs={"autocomplete": "off"}))
    eposta = forms.EmailField(label="E-posta", required=False)
    web = forms.CharField(label="Web Sitesi", max_length=200, required=False,
                          widget=forms.TextInput(attrs={"autocomplete": "off"}))
    adres = forms.CharField(label="Adres", required=False,
                            widget=forms.Textarea(attrs={"rows": 2}))
    logo = forms.ImageField(label="Logo", required=False)
    isveren_vekili_adi = forms.CharField(label="İşveren Vekili (Ad Soyad)", max_length=120, required=False,
                                         widget=forms.TextInput(attrs={"autocomplete": "off"}))
    isveren_vekili_unvani = forms.CharField(label="İşveren Vekili Unvanı", max_length=120, required=False,
                                            widget=forms.TextInput(attrs={"autocomplete": "off"}))
    mersis_no = forms.CharField(label="MERSİS No", max_length=20, required=False,
                                widget=forms.TextInput(attrs={"autocomplete": "off"}))
    sgk_isyeri_sicil_no = forms.CharField(label="SGK İşyeri Sicil No", max_length=40, required=False,
                                          widget=forms.TextInput(attrs={"autocomplete": "off"}))
    kep_adresi = forms.CharField(label="KEP Adresi", max_length=100, required=False,
                                 widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "firma@hs01.kep.tr"}))


class FirmaBankaForm(forms.Form):
    """Firma banka hesabı satırı — Firma Bilgileri ekranında satır ekle/çıkar (formset)."""
    banka_adi = forms.CharField(label="Banka", max_length=100, required=False,
                                widget=forms.TextInput(attrs={"autocomplete": "off"}))
    sube = forms.CharField(label="Şube", max_length=100, required=False,
                           widget=forms.TextInput(attrs={"autocomplete": "off"}))
    hesap_sahibi = forms.CharField(label="Hesap Sahibi", max_length=200, required=False,
                                   widget=forms.TextInput(attrs={"autocomplete": "off"}))
    iban = forms.CharField(label="IBAN", max_length=34, required=False,
                           widget=forms.TextInput(attrs={"autocomplete": "off"}))
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=Cari.PARA_CHOICES,
                                    required=False, initial="TRY")

    def clean(self):
        cd = super().clean()
        dolu_mu = any((cd.get(a) or "").strip() for a in
                      ("banka_adi", "sube", "hesap_sahibi", "iban"))
        if not dolu_mu:
            return cd                          # tamamen boş satır — atlanır
        if not (cd.get("banka_adi") or "").strip():
            raise forms.ValidationError("Banka adı girin.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


class FasonFiyatForm(forms.Form):
    """FASON > Fason Fiyatları ekle/düzenle: fasoncunun bir kesilmiş parça için PARÇA ADEDİ başına sabit fiyatı."""
    cari = forms.ModelChoiceField(label="Fasoncu (cari)", queryset=Cari.objects.none(), empty_label="— cari seç —")
    stok = forms.ModelChoiceField(label="Kesilmiş parça", queryset=Stok.objects.none(), empty_label="— parça seç —")
    fasoncu_kodu = forms.CharField(label="Fasoncunun parça kodu", max_length=40, required=False,
                                   widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "örn. GZ-P-00041"}))
    birim_fiyat = TRDecimalField(label="Birim fiyat (adet başına)", basamak=4)
    para_birimi = forms.ChoiceField(label="Para birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    gecerlilik_baslangic = forms.DateField(
        label="Geçerlilik başlangıcı", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), initial=tr_bugun)
    aktif = forms.BooleanField(label="Aktif", required=False, initial=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        self.fields["stok"].queryset = Stok.objects.filter(silindi=False, uretim_urunu=True).order_by("kod")
        self.fields["stok"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["stok"].widget.attrs["class"] = "akilli-sec"

    def clean_birim_fiyat(self):
        v = self.cleaned_data.get("birim_fiyat")
        if v is None or v < 0:
            raise forms.ValidationError("Birim fiyat sıfır ya da pozitif olmalı.")
        return v


class FasonSatirForm(forms.Form):
    """FASON > Kesim Listesi Hesapla: bir satır (ürün + miktar). Teklif/Sipariş
    kalemleriyle aynı 'boş satır atlanır' deseni (TeklifSiparisKalemForm)."""
    urun = forms.ModelChoiceField(
        label="Ürün", queryset=Stok.objects.none(), required=False, empty_label="— ürün seç —")
    miktar = forms.IntegerField(label="Miktar", min_value=1, required=False,
                                widget=forms.NumberInput(attrs={"min": 1, "inputmode": "numeric"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.uretim import operasyonlu_stok_idler
        self.fields["urun"].queryset = (
            Stok.objects.filter(silindi=False, satis_urunu=True, pk__in=operasyonlu_stok_idler()).order_by("kod"))
        self.fields["urun"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["urun"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        urun = cd.get("urun")
        miktar = cd.get("miktar")
        if not urun and miktar is None:
            return cd                              # boş satır — atlanır
        if not urun:
            raise forms.ValidationError("Ürün seçin.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Miktar sıfırdan büyük olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


# === ÜRETİM modülü — İş İstasyonları + Operasyon Tanımları + İhtiyaç Hesapla
#     + Üretim Emirleri + Operasyon Kayıtları ===
class IsIstasyonuForm(forms.Form):
    """ÜRETİM > İş İstasyonları — DepoForm ile birebir aynı desen. ``fason``: işi dışarıda fasoncu yapar (emirler fason dönüşle kapanır);
    ``fasoncu``: fason dönüş açarken varsayılan cari; ``sira``: üretim akış sırası (küçük önce)."""
    kod = forms.CharField(label="Kod", max_length=20,
                          widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ad = forms.CharField(label="Ad", max_length=100,
                         widget=forms.TextInput(attrs={"autocomplete": "off"}))
    sira = forms.IntegerField(label="Sıra (üretim akışı, küçük önce)", min_value=0, initial=0,
                              widget=forms.NumberInput(attrs={"autocomplete": "off", "inputmode": "numeric"}))
    fason = forms.BooleanField(label="Fason istasyonu (işi dışarıda fasoncu yapar)", required=False)
    fasoncu = forms.ModelChoiceField(label="Varsayılan fasoncu (cari)", queryset=Cari.objects.none(), required=False,
                                     empty_label="— yok —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fasoncu"].queryset = _secilebilir_cariler(self)
        self.fields["fasoncu"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["fasoncu"].widget.attrs["class"] = "akilli-sec"


class OperasyonBaslikForm(forms.Form):
    """ÜRETİM > Operasyon Tanımları başlığı: istasyon + çıktı (yalnız oluştururken seçilir —
    mevcut bir operasyonun çıktısı sonradan değiştirilemez, bkz. operasyon_guncelle) +
    çıktı miktarı (1 çalıştırmada üretilen adet) + (yalnız yan çıktı varken) ana çıktı boyu. Çıktı adayları uretim_urunu=True
    kartlarla sınırlı — ara parçalar da (satis_urunu=False olsalar bile) geçerli çıktıdır."""
    istasyon = forms.ModelChoiceField(
        label="İş İstasyonu", queryset=IsIstasyonu.objects.none(), empty_label="— istasyon seç —")
    cikti = forms.ModelChoiceField(
        label="Çıktı", queryset=Stok.objects.none(), empty_label="— çıktı seç —")
    cikti_miktar = TRDecimalField(label="Çıktı Miktarı (1 çalıştırma için)", basamak=3,
                                  initial=Decimal("1"))
    boy_mm = TRDecimalField(label="Ana çıktı boyu (mm)", basamak=2, required=False,
                            help_text="Yalnız yan çıktısı olan operasyonda zorunlu: maliyet, ana ve yan çıktı boylarının oranına (miktar × boy) göre paylaştırılır.")
    # E-5: çıktı varyant kuralı (Gelişmiş): TASI (varsayılan) / SABIT + değer (ör. fason kesim çıktısı hep YOK).
    cikti_varyant_kurali = forms.ChoiceField(label="Çıktı varyant kuralı", choices=Operasyon.VaryantKurali.choices, required=False,
                                             initial=Operasyon.VaryantKurali.TASI)
    cikti_sabit_varyant = forms.ModelChoiceField(label="Çıktı sabit varyantı", queryset=Varyant.objects.none(), required=False,
                                                 empty_label="— değer —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cikti_sabit_varyant"].queryset = Varyant.objects.filter(silindi=False, aktif=True).order_by("sira", "kod")
        self.fields["cikti_sabit_varyant"].label_from_instance = lambda o: o.kod
        from core.services.uretim import aktif_istasyonlar
        self.fields["istasyon"].queryset = aktif_istasyonlar()
        self.fields["istasyon"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["istasyon"].widget.attrs["class"] = "akilli-sec"
        self.fields["cikti"].queryset = (
            Stok.objects.filter(silindi=False, uretim_urunu=True).order_by("kod"))
        self.fields["cikti"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["cikti"].widget.attrs["class"] = "akilli-sec"


class OperasyonGirdiSatirForm(forms.Form):
    """ÜRETİM > Operasyon Tanımları satırı: girdi + miktar (formset satırı, FASON'daki Kesim
    Listesi Hesapla ile aynı 'boş satır atlanır' deseni)."""
    girdi = forms.ModelChoiceField(
        label="Girdi", queryset=Stok.objects.none(), required=False, empty_label="— girdi seç —")
    miktar = TRDecimalField(label="Miktar", basamak=3, required=False)    # 6 ondalığa kadar saklanır; prepare_value derin değeri tam gösterir
    # E-5 varyant kuralı (yalnız varyantlı girdide anlamlı; şablon JS'i varyantsızda gizler): TASI (varsayılan) / SABIT + sabit değer.
    varyant_kurali = forms.ChoiceField(label="Varyant", choices=Operasyon.VaryantKurali.choices, required=False,
                                       initial=Operasyon.VaryantKurali.TASI)
    sabit_varyant = forms.ModelChoiceField(label="Sabit değer", queryset=Varyant.objects.none(), required=False, empty_label="— değer —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["girdi"].queryset = Stok.objects.filter(silindi=False).order_by("kod")
        self.fields["girdi"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["girdi"].widget.attrs["class"] = "akilli-sec"
        self.fields["varyant_kurali"].widget.attrs["class"] = "op-kural-sec"
        self.fields["sabit_varyant"].queryset = Varyant.objects.filter(silindi=False, aktif=True).order_by("sira", "kod")
        self.fields["sabit_varyant"].label_from_instance = lambda o: o.kod
        self.fields["sabit_varyant"].widget.attrs["class"] = "op-sabit-sec"

    def clean(self):
        cd = super().clean()
        girdi = cd.get("girdi")
        miktar = cd.get("miktar")
        if not girdi and miktar is None:
            return cd                              # boş satır — atlanır
        if not girdi:
            raise forms.ValidationError("Girdi seçin.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Miktar sıfırdan büyük olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


class OperasyonYanCiktiSatirForm(forms.Form):
    """ÜRETİM > Operasyon Tanımları > Yan Çıktılar satırı: stok + adet/çalıştırma + boy (mm). Boş satır atlanır."""
    stok = forms.ModelChoiceField(label="Yan çıktı", queryset=Stok.objects.none(), required=False, empty_label="— yan çıktı seç —")
    miktar = TRDecimalField(label="Adet / çalıştırma", basamak=3, required=False)
    boy_mm = TRDecimalField(label="Boy (mm)", basamak=2, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["stok"].queryset = Stok.objects.filter(silindi=False, uretim_urunu=True).order_by("kod")
        self.fields["stok"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["stok"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        stok, miktar, boy = cd.get("stok"), cd.get("miktar"), cd.get("boy_mm")
        if not stok and miktar is None and boy is None:
            return cd                              # boş satır — atlanır
        if not stok:
            raise forms.ValidationError("Yan çıktı stoğunu seçin.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Adet sıfırdan büyük olmalı.")
        if boy is None or boy <= 0:
            raise forms.ValidationError("Boy (mm) sıfırdan büyük olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


class OperasyonParcaCiktiSatirForm(forms.Form):
    """ÜRETİM > Operasyon Tanımları > PARÇALA çıktıları satırı: stok + adet/çalıştırma + boy (mm, BOY anahtarında) + pay % (YÜZDE anahtarında).
    İlk satır referans çıktı. Boş satır atlanır; anahtara bağlı zorunluluklar serviste."""
    stok = forms.ModelChoiceField(label="Çıktı", queryset=Stok.objects.none(), required=False, empty_label="— çıktı seç —")
    miktar = TRDecimalField(label="Adet / çalıştırma", basamak=3, required=False)
    boy_mm = TRDecimalField(label="Boy (mm)", basamak=2, required=False)
    yuzde = TRDecimalField(label="Pay %", basamak=4, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["stok"].queryset = Stok.objects.filter(silindi=False, uretim_urunu=True).order_by("kod")
        self.fields["stok"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["stok"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        stok, miktar, boy, yuzde = cd.get("stok"), cd.get("miktar"), cd.get("boy_mm"), cd.get("yuzde")
        if not stok and miktar is None and boy is None and yuzde is None:
            return cd                              # boş satır — atlanır
        if not stok:
            raise forms.ValidationError("Çıktı stoğunu seçin.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Adet sıfırdan büyük olmalı.")
        if boy is not None and boy <= 0:
            raise forms.ValidationError("Boy (mm) sıfırdan büyük olmalı.")
        if yuzde is not None and not (0 < yuzde <= 100):
            raise forms.ValidationError("Pay % 0 ile 100 arasında olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


class IhtiyacHesaplaSatirForm(forms.Form):
    """ÜRETİM > İhtiyaç Hesapla satırı: hedef ürün + miktar (formset satırı, aynı 'boş satır
    atlanır' deseni). Hedef adayları en az bir aktif Operasyon'u olan kartlarla sınırlı —
    aksi hâlde hesaplanacak hiçbir zincir yoktur."""
    hedef = forms.ModelChoiceField(
        label="Hedef Ürün", queryset=Stok.objects.none(), required=False,
        empty_label="— ürün seç —")
    miktar = TRDecimalField(label="Miktar", basamak=3, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.uretim import operasyonlu_stok_idler
        self.fields["hedef"].queryset = (
            Stok.objects.filter(silindi=False, pk__in=operasyonlu_stok_idler()).order_by("kod"))
        self.fields["hedef"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["hedef"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        hedef = cd.get("hedef")
        miktar = cd.get("miktar")
        if not hedef and miktar is None:
            return cd                              # boş satır — atlanır
        if not hedef:
            raise forms.ValidationError("Hedef ürün seçin.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Miktar sıfırdan büyük olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


class FasonDonusBaslikForm(forms.Form):
    """FASON > Fason Dönüşler başlığı: fasoncudan gelen irsaliye (cari + çıktıların gireceği depo + irsaliye no + tarih [+ bağlı fason siparişi])."""
    cari = forms.ModelChoiceField(label="Fasoncu (cari)", queryset=Cari.objects.none(), empty_label="— fasoncu seç —")
    fason_siparis = forms.ModelChoiceField(label="Fason siparişi (isteğe bağlı)", queryset=None, required=False, empty_label="— siparişsiz dönüş —")
    depo = forms.ModelChoiceField(label="Çıktıların gireceği depo", queryset=Depo.objects.none(), empty_label="— depo seç —")
    irsaliye_no = forms.CharField(label="Fasoncunun irsaliye no", max_length=50, required=False,
                                  widget=forms.TextInput(attrs={"autocomplete": "off"}))
    tarih = forms.DateField(label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), initial=tr_bugun)
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # yalnız fason deposu bağlı cariler; çıktı deposu fason deposu OLAMAZ
        self.fields["cari"].queryset = (_secilebilir_cariler(self).filter(fason_depolari__silindi=False).distinct().order_by("unvan"))
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        from core.models import FasonSiparisi
        from core.services import fason_siparis as fs_servis
        self.fields["fason_siparis"].queryset = (FasonSiparisi.objects.filter(silindi=False, durum__in=fs_servis.ACIK_DURUMLAR)
                                                 .select_related("cari").order_by("-yil", "-sira"))
        self.fields["fason_siparis"].label_from_instance = lambda o: f"{o.no}  {o.cari.unvan}" + (f"  (termin {o.termin:%d.%m.%Y})" if o.termin else "")
        depolar = Depo.objects.filter(silindi=False, aktif=True, fason_cari__isnull=True).order_by("kod")
        self.fields["depo"].queryset = depolar
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["depo"].widget.attrs["class"] = "akilli-sec"
        if not self.is_bound and "depo" not in self.initial:
            from core.services.depo import varsayilan_depo
            vd = varsayilan_depo(depolar)
            if vd:
                self.fields["depo"].initial = vd.pk


class FasonDonusSatirForm(forms.Form):
    """Fason dönüş satırı: operasyon + GELEN adet (ekranda tek miktar alanı). Boş satır atlanır.
    ``adet`` (beklenen) ekranda GİZLİDİR: istasyon emri / fason siparişi ön doldurmasında beklenen kalan taşınır (gelen daha azsa fark fire olur, emrin
    kalanı açık kalır); elle girilen satırda beklenen = gelen. Gelen = beklenen ise ``gelen`` None döner (eski "boş = beklenen gelmiş" davranışı)."""
    operasyon = forms.ModelChoiceField(label="Operasyon (çıktı)", queryset=Operasyon.objects.none(), required=False,
                                       empty_label="— operasyon seç —")
    adet = TRDecimalField(label="Beklenen adet", basamak=3, required=False, widget=forms.HiddenInput())
    gelen = TRDecimalField(label="Gelen adet", basamak=3, required=False)
    istasyon_emri = forms.IntegerField(required=False, widget=forms.HiddenInput())      # üretim siparişi istasyon emrinden açılan satır

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # yalnız FASON işaretli istasyondaki operasyonlar (IsIstasyonu.fason): aynı çıktının fason olmayan operasyonları (ör. lazer markalama) listelenmez
        self.fields["operasyon"].queryset = (Operasyon.objects.filter(silindi=False, istasyon__fason=True).select_related("cikti", "istasyon")
                                             .order_by("cikti__kod"))
        self.fields["operasyon"].label_from_instance = lambda o: f"{o.cikti.kod}  {o.cikti.ad}  [{o.istasyon.kod}]"
        self.fields["operasyon"].widget.attrs["class"] = "akilli-sec"
        self.fields["operasyon"].widget.attrs["data-liste"] = "genis"                 # akıllı-seç: geniş, satır kıran, kod/ad/istasyon düzenli liste

    def clean(self):
        cd = super().clean()
        op, adet, gelen = cd.get("operasyon"), cd.get("adet"), cd.get("gelen")
        if not op and adet is None and gelen is None:
            return cd
        if not op:
            raise forms.ValidationError("Operasyon seçin.")
        if gelen is None and adet is None:
            raise forms.ValidationError("Gelen adedi girin.")
        if gelen is not None and gelen <= 0:
            raise forms.ValidationError("Gelen adet sıfırdan büyük olmalı.")
        if adet is None:                                                              # elle satır: beklenen = gelen
            adet = gelen
        if gelen is None:                                                             # yalnız ön doldurulmuş beklenen var: tamamı gelmiş sayılır
            gelen = adet
        if adet <= 0:
            raise forms.ValidationError("Adet sıfırdan büyük olmalı.")
        cd["adet"] = adet
        cd["gelen"] = None if gelen == adet else gelen                                 # tam gelen = "boş" (eski davranış, fire yok)
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


class UrunAgaciForm(forms.Form):
    """ÜRETİM > Ürün Ağacı (salt-okunur, GET): ağacı gösterilecek ürün + isteğe bağlı miktar
    (boş = 1, yani "bir adet için ağaç"). Ürün adayları en az bir aktif Operasyon'u olan
    kartlarla sınırlı — İhtiyaç Hesapla ile aynı kural; aksi hâlde gösterilecek zincir yoktur."""
    urun = forms.ModelChoiceField(
        label="Ürün", queryset=Stok.objects.none(), empty_label="— ürün seç —")
    miktar = TRDecimalField(label="Miktar", basamak=3, required=False, initial=Decimal("1"))

    def __init__(self, *args, secenekler=None, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.uretim import operasyonlu_stok_idler
        self.fields["urun"].queryset = (
            Stok.objects.filter(silindi=False, pk__in=operasyonlu_stok_idler()).order_by("kod"))
        self.fields["urun"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["urun"].widget.attrs["class"] = "akilli-sec"
        if secenekler is not None:      # gruplu seçici: Bitmiş ürünler (A tipi / Çift çıkış) / Ara parçalar
            self.fields["urun"].widget.choices = [("", "— ürün seç —")] + [(g, list(u)) for g, u in secenekler]

    def clean_miktar(self):
        miktar = self.cleaned_data.get("miktar")
        if miktar is None:
            return Decimal("1")
        if miktar <= 0:
            raise forms.ValidationError("Miktar sıfırdan büyük olmalı.")
        return miktar


class UretimEmriBaslikForm(forms.Form):
    """ÜRETİM > Üretim Emirleri başlık alanları — hem manuel (+ Yeni) hem sipariş-kaynaklı
    oluşturma ekranında ortak (depo/tarih emrin TÜMÜNE, tüm kalemlere uygulanır)."""
    depo = forms.ModelChoiceField(
        label="Depo", queryset=Depo.objects.none(), empty_label="— depo seç —")
    tarih = forms.DateField(
        label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    termin = forms.DateField(label="Termin", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    oncelik = forms.ChoiceField(label="Öncelik", choices=UretimEmri.Oncelik.choices, initial=UretimEmri.Oncelik.NORMAL, required=False)
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.depo import aktif_depolar
        depolar = aktif_depolar().filter(fason_cari__isnull=True)            # fason depolar ÜS deposu olamaz (servis de reddeder)
        self.fields["depo"].queryset = depolar
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["depo"].widget.attrs["class"] = "akilli-sec"
        # Yeni üretim siparişinde SEMTA DEPO ön-seçili.
        if not self.is_bound and "depo" not in self.initial:
            from core.services.depo import varsayilan_depo
            vd = varsayilan_depo(depolar)
            if vd:
                self.fields["depo"].initial = vd.pk


class UretimRevizeBaslikForm(forms.Form):
    """Üretim siparişi / sipariş revizesinde başlık: revizyonun tarihi ve açıklaması (depo değişmez)."""
    tarih = forms.DateField(
        label="Revize Tarihi", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    termin = forms.DateField(label="Termin", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    oncelik = forms.ChoiceField(label="Öncelik", choices=UretimEmri.Oncelik.choices, initial=UretimEmri.Oncelik.NORMAL, required=False)
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))


class UretimEmriKalemSatirForm(forms.Form):
    """Manuel (+ Yeni) Üretim Emri ekranı satırı — serbest ürün seçimi, diğer formset
    satırlarıyla birebir aynı 'boş satır atlanır' deseni."""
    hedef_urun = forms.ModelChoiceField(
        label="Hedef Ürün", queryset=Stok.objects.none(), required=False,
        empty_label="— ürün seç —")
    hedef_miktar = TRDecimalField(label="Hedef Miktar", basamak=3, required=False)
    # Varyantlı üründe satırın varyantı (Faz 2): JS (core/_varyant_js.html) 'v:BOYUT=pk|…' yazar; boş = kartın standart varyantı.
    varyant = forms.CharField(required=False, widget=forms.HiddenInput(attrs={"class": "varyant-deger"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.uretim import operasyonlu_stok_idler
        self.fields["hedef_urun"].queryset = (
            Stok.objects.filter(silindi=False, pk__in=operasyonlu_stok_idler()).order_by("kod"))
        self.fields["hedef_urun"].label_from_instance = lambda o: f"{o.kod}  {o.ad}" + (" 🔀" if o.varyantli else "")      # 🔀 = varyantlı kart
        self.fields["hedef_urun"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        urun = cd.get("hedef_urun")
        miktar = cd.get("hedef_miktar")
        if not urun and miktar is None:
            return cd                              # boş satır — atlanır
        if not urun:
            raise forms.ValidationError("Hedef ürün seçin.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Hedef miktar sıfırdan büyük olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


class SiparisUretimEmriSatirForm(forms.Form):
    """Sipariş → Üretim Emri Aç onay ekranı satırı: sipariş kalemi SABİT (hidden kalem_id),
    yalnız hedef miktar düzenlenebilir — '✕' ile kaldırılan satır aynı 'boş satır atlanır'
    deseniyle (clean()) sessizce dışlanır, ürün burada SEÇİLEMEZ (yalnız siparişin kendi
    kalemleri arasından, view tarafında belirlenir)."""
    kalem_id = forms.IntegerField(widget=forms.HiddenInput, required=False)
    hedef_miktar = TRDecimalField(label="Hedef Miktar", basamak=3, required=False)

    def clean(self):
        cd = super().clean()
        kalem_id = cd.get("kalem_id")
        miktar = cd.get("hedef_miktar")
        if not kalem_id and miktar is None:
            return cd                              # boş/kaldırılmış satır — atlanır
        if not kalem_id:
            raise forms.ValidationError("Sipariş kalemi eksik.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Hedef miktar sıfırdan büyük olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


# (Bağımsız/serbest operasyon kaydı formu kaldırıldı — 2026-10-11 üretim sadeleştirme adım 4: kayıtlar yalnız istasyon emrinden ("Üretildi")
#  ve fason dönüşten açılır; servis ``operasyon_kaydi_olustur`` fason/üretim akışı için duruyor.)


class OperasyonKaydiGirdiDuzeltForm(forms.Form):
    """ÜRETİM > Operasyon Kaydı detayı: TASLAK'ta satır bazında gerçekleşen miktarı düzeltme
    formseti (gizli satir_id + tek TR ondalık alan)."""
    satir_id = forms.IntegerField(widget=forms.HiddenInput)
    gerceklesen_miktar = TRDecimalField(label="Gerçekleşen", basamak=3)


class BordroBaslikForm(forms.Form):
    """Çek/senet bordrosu başlığı: cari + işlem tarihi + para birimi (giriş ve çıkış ortak)."""
    cari = forms.ModelChoiceField(label="Cari", queryset=Cari.objects.none(),
                                  empty_label="— cari seç —")
    tarih = forms.DateField(
        label="İşlem Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    para_birimi = forms.ChoiceField(label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    # TRY'de anlamsız (JS ile gizlenir). Doluysa carinin kur_tipi tercihine göre otomatik
    # hesaplanan kur YERİNE bu kullanılır.
    kur = TRDecimalField(label="Kur", basamak=6, required=False)

    def __init__(self, *args, cari_label="Cari", **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cari"].label = cari_label
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})


class CariCiroForm(forms.Form):
    """Cari Ciro başlığı: ciro edilen cari (yeni hamil) + işlem tarihi. (Evrak seçimi
    şablonda checkbox listesiyle; PB seçilen evraktan türer.)"""
    cari = forms.ModelChoiceField(label="Ciro Edilen Cari (yeni hamil)",
                                  queryset=Cari.objects.none(), empty_label="— cari seç —")
    tarih = forms.DateField(
        label="İşlem Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    # Seçilen evrakın PB'si TRY değilse gösterilir (JS); ciro edilen carinin kur_tipi
    # tercihine göre otomatik doldurulur. Doluysa otomatik hesaplama YERİNE kullanılır.
    kur = TRDecimalField(label="Kur", basamak=6, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})


class BankaIslemForm(forms.Form):
    """Banka Tahsil/Teminat başlığı: banka hesabı + işlem tarihi. (Evrak seçimi şablonda
    checkbox listesiyle; PB seçilen evraktan türer.)"""
    banka_hesap = forms.ModelChoiceField(label="Banka Hesabı", queryset=BankaHesap.objects.none(),
                                         empty_label="— banka hesabı seç —")
    tarih = forms.DateField(
        label="İşlem Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["banka_hesap"].queryset = (BankaHesap.objects.filter(silindi=False)
                                               .select_related("banka").order_by("banka__ad", "ad"))
        self.fields["banka_hesap"].label_from_instance = (
            lambda o: f"{o.banka.ad} - {o.ad} ({o.para_birimi})")
        self.fields["banka_hesap"].widget.attrs["class"] = "akilli-sec"


class IslemTarihForm(forms.Form):
    """Yalnız işlem tarihi — hedef zaten evraktan/duruma bellidir (Banka Tahsil/Teminat İade,
    Cari İade). Portföy-seçim ekranında hedef seçici gerektirmeyen işlemler için."""
    tarih = forms.DateField(
        label="İşlem Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)


class CekNakitForm(forms.Form):
    """Nakit gerçekleşme başlığı (Tahsil / Firma Çek Ödeme): nakit hesabı Banka hesabı VEYA
    Kasa (yalnız biri) + tarih. (Evrak seçimi şablonda checkbox listesiyle; PB evraktan türer.)"""
    banka_hesap = forms.ModelChoiceField(
        label="Banka Hesabı", required=False, queryset=BankaHesap.objects.none(),
        empty_label="— banka hesabı —")
    kasa = forms.ModelChoiceField(
        label="Kasa", required=False, queryset=Kasa.objects.none(), empty_label="— kasa —")
    tarih = forms.DateField(
        label="İşlem Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        bh = self.fields["banka_hesap"]
        bh.queryset = (BankaHesap.objects.filter(silindi=False)
                       .select_related("banka").order_by("banka__ad", "ad"))
        bh.label_from_instance = lambda o: f"{o.banka.ad} · {o.ad} ({o.para_birimi})"
        bh.widget.attrs["class"] = "akilli-sec"
        ks = self.fields["kasa"]
        ks.queryset = Kasa.objects.filter(silindi=False).order_by("ad")
        ks.label_from_instance = lambda o: f"{o.ad} ({o.para_birimi})"
        ks.widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        if bool(cd.get("banka_hesap")) == bool(cd.get("kasa")):
            raise forms.ValidationError(
                "Nakit hesabı olarak Banka hesabı VEYA Kasa (yalnız biri) seçin.")
        return cd


class CekKalemForm(forms.Form):
    """Bordro satırı: bir çek/senet (tip + tutar + vade + belge no + keşideci + ön/arka görsel)."""
    tip = forms.ChoiceField(label="Tip", choices=CekSenet.Tip.choices)
    tutar = TRDecimalField(label="Tutar", basamak=2, required=False)
    vade = forms.DateField(
        label="Vade", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    belge_no = forms.CharField(label="Belge No", max_length=50, required=False)
    kesideci = forms.CharField(label="Keşideci", max_length=200, required=False)
    on_yuz = forms.ImageField(
        label="Ön Yüz", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": "image/*"}))
    arka_yuz = forms.ImageField(
        label="Arka Yüz", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": "image/*"}))

    def dolu_mu(self):
        cd = getattr(self, "cleaned_data", {})
        return bool(cd.get("tutar"))

    def clean(self):
        cd = super().clean()
        if cd.get("tutar") and not cd.get("vade"):
            self.add_error("vade", "Tutar girilen satırda vade zorunludur.")
        return cd


# ---------------------------------------------------------------------------
# FATURALAR — Alış/Satış faturası giriş (otomatik yevmiye motoru besler)
# ---------------------------------------------------------------------------
class FaturaForm(forms.Form):
    tip = forms.ModelChoiceField(
        label="Fatura Tipi", queryset=FaturaTipi.objects.none(), empty_label="— tip seç —")
    cari = forms.ModelChoiceField(
        label="Cari", queryset=Cari.objects.none(), empty_label="— cari seç —")
    tarih = forms.DateField(
        label="Fatura tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    # Fatura no ZORUNLU (yeni kayıt) — numarası olmayan belge için "faturasız" işaretlenir. Zorunluluk clean()'de: düzenlemede yalnız no DEĞİŞTİRİLİRKEN (kayıtlı no silinirken)
    # çalışır; eskiden numarasız kaydedilmiş fatura (mevcut_no == "") numarasız kalarak düzenlenebilir.
    fatura_no = forms.CharField(
        label="Fatura No", max_length=50, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    faturasiz = forms.BooleanField(label="Faturasız / belge no yok", required=False)
    # Aynı cari + aynı fatura no başka faturada varsa kayıt öncesi UYARI (engel değil): "yine de kaydet" onayı bu alanla gelir (bkz. core.views._mukerrer_engeli).
    mukerrer_onay = forms.BooleanField(label="Yine de kaydet (aynı numaralı fatura var)", required=False)
    # Yalnız ALIŞ ekranında gösterilir (bkz. fatura_ekle.html); SATIŞ'ta hiç render edilmez.
    vade_tarihi = forms.DateField(
        label="Vade Tarihi", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    para_birimi = forms.ChoiceField(
        label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    # TRY'de anlamsız (JS ile gizlenir). Doluysa carinin kur_tipi tercihine göre otomatik
    # hesaplanan kur YERİNE bu kullanılır — bkz. core.services.fatura._hazirla/fatura_onayla.
    kur = TRDecimalField(label="Kur", basamak=6, required=False)
    depo = forms.ModelChoiceField(
        label="Depo", queryset=Depo.objects.none(), required=False,
        empty_label="— depo seç —")
    aciklama = forms.CharField(
        label="Açıklama", max_length=300, required=False,
        widget=forms.Textarea(attrs={"rows": 2}))
    # Yalnız ALIŞ-GİDER faturasında anlamlı (bkz. fatura_ekle.html JS) — şirkete kesilmiş
    # ama ortağın şahsi harcaması olan fatura: kalem(ler) ortak hesabına (131 ailesi) KDV
    # DAHİL borçlanır, KDV'nin aynı tutarı "FAZLA KDV" hesabına alacak yazılır.
    sahsi_alis = forms.BooleanField(label="Ortak adına (şahsi) alış", required=False)
    # Yalnız GV stopajlı tipte (serbest meslek makbuzu) gösterilir/zorunludur — stopaj =
    # brüt ücret × oran/100 (bkz. core.services.fatura, FaturaTipi.stopajli).
    gv_stopaj_orani = TRDecimalField(
        label="GV Stopaj Oranı (%)", basamak=2, required=False, initial=Decimal("20"))
    sahsi_ortak = forms.ModelChoiceField(
        label="Ortak Hesabı", queryset=HesapPlani.objects.none(), required=False,
        empty_label="— ortak seç —")

    def __init__(self, *args, yon=None, mevcut_no=None, **kwargs):
        """``mevcut_no``: düzenlenen faturanın KAYITLI no'su (None = yeni kayıt) — fatura no zorunluluğu buna göre (bkz. clean)."""
        super().__init__(*args, **kwargs)
        self.mevcut_no = mevcut_no
        tipler = FaturaTipi.objects.filter(silindi=False)
        if yon:
            tipler = tipler.filter(yon=yon)
        self.fields["tip"].queryset = tipler.order_by("sira", "ad")
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})
        depolar = Depo.objects.filter(silindi=False, aktif=True).order_by("kod")
        self.fields["depo"].queryset = depolar
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        # Yeni faturada ANA DEPO ön-seçili; düzenlemede faturanın deposu (initial) korunur.
        if not self.is_bound and "depo" not in self.initial:
            from core.services.depo import varsayilan_depo
            vd = varsayilan_depo(depolar)
            if vd:
                self.fields["depo"].initial = vd.pk
        from core.services.hesap_plani import ortak_hesaplari
        self.fields["sahsi_ortak"].queryset = ortak_hesaplari()
        self.fields["sahsi_ortak"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["sahsi_ortak"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        if cd.get("sahsi_alis") and not cd.get("sahsi_ortak"):
            self.add_error("sahsi_ortak", "Ortak adına şahsi alış için bir ortak hesabı seçin.")
        no = (cd.get("fatura_no") or "").strip()
        cd["fatura_no"] = no
        if no:
            cd["faturasiz"] = False                                   # numara girildiyse "faturasız" anlamsız
        elif not cd.get("faturasiz"):
            if self.mevcut_no is None or self.mevcut_no.strip():      # yeni kayıt ya da kayıtlı no silinmeye çalışılıyor
                self.add_error("fatura_no", "Fatura no zorunlu. Belgenin numarası yoksa “Faturasız / belge no yok” kutusunu işaretleyin.")
        return cd


def _gruplu_secenekler_uygula(field, gruplar):
    """Bir ModelChoiceField'ın WIDGET'ına <optgroup> destekli seçenek listesi uygular.
    ``gruplar``: sıralı [(grup_etiketi, queryset), ...]. field.queryset grupların birleşimi
    olmalı (doğrulama ondan çalışır — bkz. ModelChoiceField.to_python); bu fonksiyon yalnız
    GÖRÜNÜMÜ (widget.choices) değiştirir, field.label_from_instance set edildikten SONRA
    çağrılmalıdır. bkz. FaturaSatirForm.hesap — "Gider Hesapları" / "Duran Varlık Hesapları"."""
    secenekler = [("", field.empty_label)]
    for etiket, qs in gruplar:
        alt = [(o.pk, field.label_from_instance(o)) for o in qs]
        if alt:
            secenekler.append((etiket, alt))
    field.widget.choices = secenekler


# Fatura kalemi tevkifat seçicisinde "açıkça tevkifat yok" seçeneğinin değeri — boş
# seçimden (stoklu kalemde stok kartının GÜNCEL tevkifatını kullan) kasıtlı olarak AYRI
# (bkz. FaturaSatirForm.tevkifat, core.services.fatura._satir_coz, core.views
# ._fatura_satir_girdileri).
TEVKIFAT_YOK = "YOK"


class FaturaSatirForm(forms.Form):
    """Fatura kalemi — Teklif/Sipariş kalem formuyla aynı şekil, aynı sebeple birim fiyat
    4 ondalık basamak (bkz. TeklifSiparisKalemForm): fatura kalemleri artık Satınalma
    zincirinde bir Sipariş/İrsaliye'den 4 basamaklı fiyatla devralınabiliyor — form yalnız
    2 basamak destekleseydi (eski hâli), TASLAK faturayı Düzenle'den tip atayıp kaydederken
    (fatura_onayla'dan önce zorunlu adım) fiyat sessizce 2 basamağa yuvarlanıp kalıcı veri
    kaybına yol açardı (`prepare_value` initial'ı basamak sayısına göre biçimlendirir)."""
    stok = forms.ModelChoiceField(
        label="Stok", queryset=Stok.objects.none(), required=False, empty_label="— stok seç —")
    # Çoklu irsaliye → tek fatura: satırın geldiği irsaliye kalemi (gizli; doluysa stok/varyant kilitli, serviste de zorlanır — bkz. fatura._irsaliye_baglarini_dogrula).
    irsaliye_kalem = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput(attrs={"class": "irsaliye-kalem-deger"}))
    # GİDER faturasında (FaturaTipi.gider) stok yerine kullanılır: yaprak gider hesabı
    # (önce 730.x/770.x) + satırda seçilen KDV oranı. Şablon JS'i fatura tipine göre
    # stok ↔ hesap alanlarını değiştirir; kesin doğrulama serviste (tip × kalem türü).
    hesap = forms.ModelChoiceField(
        label="Gider Hesabı", queryset=HesapPlani.objects.none(), required=False,
        empty_label="— gider hesabı seç —")
    kdv = forms.ModelChoiceField(
        label="KDV", queryset=KdvOrani.objects.none(), required=False, empty_label=None)
    # Yalnız duran varlık hesabı (253/254/255/258/260) seçiliyken anlamlı — 258'de ZORUNLU,
    # diğerlerinde opsiyonel (clean() doğrular); gider hesaplarında (7xx/65x/66x/68x) şablon
    # JS'i alanı gizler, serviste de yok sayılır.
    yatirim_projesi = forms.ModelChoiceField(
        label="Yatırım Projesi", queryset=YatirimProjesi.objects.none(), required=False,
        empty_label="— proje seç —")
    # 253/254/255/260 GRUBU (ör. 253.01) seçilince açılacak YENİ kartın adı (boşsa grup adı); kart hesabı seçilirse yok sayılır.
    varlik_adi = forms.CharField(
        label="Yeni kart adı", max_length=200, required=False,
        widget=forms.TextInput(attrs={"placeholder": "Yeni kart adı (grup seçildiyse)", "autocomplete": "off"}))
    # DÖNEMSEL GİDER (yalnız alış gider faturası): gider hesabı = ``hesap`` (730.03 gibi); satır 180.xx grubunda faturaya özel açılan
    # 000N hesabına yazılır; ay sonlarında otomatik dağıtım fişi (bkz. core.services.donemsel_gider).
    donemsel = forms.BooleanField(label="Dönemsel gider", required=False)
    donem_grup = forms.ModelChoiceField(label="180 grubu", queryset=HesapPlani.objects.none(), required=False,
                                        to_field_name="hesap_kodu", empty_label="— 180 grubu —")
    donem_hesap = forms.CharField(required=False, widget=forms.HiddenInput)         # düzenlemede mevcut 180.xx.000N korunur
    donem_baslangic = forms.DateField(label="Dönem başlangıcı", required=False,
                                      widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    donem_bitis = forms.DateField(label="Dönem bitişi", required=False,
                                  widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    donem_aciklama = forms.CharField(label="Dönem açıklaması", required=False, max_length=200,
                                     widget=forms.TextInput(attrs={"placeholder": "açıklama (ör. KİRA 07.2026-06.2027)",
                                                                   "autocomplete": "off"}))
    # Stoklu kalemde stok kartından (JS) otomatik ön-dolar ama DEĞİŞTİRİLEBİLİR; hesap
    # (gider/duran varlık) kaleminde elle seçilir. ÜÇ AYRI durum (bkz. TEVKIFAT_YOK altında
    # modül seviyesi sabiti + core.services.fatura._satir_coz): "" (boş) = stoklu kalemde
    # stok kartındaki GÜNCEL tevkifatı kullan (gider kaleminde anlamsız, tevkifatsız
    # sayılır); TEVKIFAT_YOK = açıkça "tevkifat uygulanmasın" (stok kartında tanımlı olsa
    # bile); <pk> = o tevkifatı uygula.
    tevkifat = forms.ChoiceField(label="Tevkifat", required=False, choices=[])
    # Varyantlı kartta satırın varyantı — JS (core/_varyant_js.html) 'v:BOYUT=pk|…' yazar; boş = kartın varsayılanı (bkz. varyant.secim_coz).
    varyant = forms.CharField(required=False, widget=forms.HiddenInput(attrs={"class": "varyant-deger"}))
    # SATIŞ faturasında satır türü: STOK / HESAP (alış iade: gider·258 hesabı ALACAK) / DEMIRBAS (aktif duran
    # varlık kartı satışı). Gider faturasında ve alış yönünde kullanılmaz (JS gizler).
    tur = forms.ChoiceField(
        label="Satır türü", required=False, initial="STOK",
        choices=[("STOK", "Stok"), ("HESAP", "Hesap satırı"), ("DEMIRBAS", "Demirbaş satışı")])
    demirbas = forms.ModelChoiceField(
        label="Demirbaş", queryset=DuranVarlik.objects.none(), required=False,
        empty_label="— demirbaş seç —")
    miktar = TRDecimalField(label="Miktar", basamak=3, required=False)
    # BELGE BAZLI KG + ADET: kart fatura birimi ≠ stok birimi iken stoğa giren GERÇEK miktar (üretim biriminde, örn. AD). Boş = kart çeviricisi (eski davranış).
    # Yalnız ALIŞ stok satırında; JS yalnız birimleri farklı kartta gösterir, sunucu yine doğrular (bkz. fatura._stok_miktari_coz).
    stok_miktar = TRDecimalField(label="Stoğa giren miktar", basamak=3, required=False)
    birim_fiyat = TRDecimalField(label="Birim Fiyat", basamak=4, required=False)

    def __init__(self, *args, yon=None, fatura_pk=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.yon = yon
        self.fatura_pk = fatura_pk
        self.fields["tur"].widget.attrs["class"] = "tur-secim"
        self.fields["stok_miktar"].widget.attrs.update({"class": "stok-miktar-girdi", "inputmode": "decimal", "autocomplete": "off", "placeholder": "stoğa giren"})
        if yon != "SATIS":                                   # ALIŞ (karma tipler): satır türü yalnız Stok / Hesap satırı; demirbaş satışı yalnız satışta
            self.fields["tur"].choices = [("STOK", "Stok"), ("HESAP", "Hesap satırı")]
        # Yalnız AKTİF (satılmamış) kartlar; düzenlenen faturanın kendi sattığı kart da listede kalır.
        dq = Q(durum=DuranVarlik.Durum.AKTIF)
        if fatura_pk:
            dq |= Q(durum=DuranVarlik.Durum.SATILDI, satis_faturasi_id=fatura_pk)
        self.fields["demirbas"].queryset = DuranVarlik.objects.filter(dq, silindi=False).order_by("demirbas_kodu")
        self.fields["demirbas"].label_from_instance = (
            lambda o: f"{o.demirbas_kodu}  {o.ad} · maliyet {o.maliyet:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
        self.fields["demirbas"].widget.attrs["class"] = "akilli-sec"
        self.fields["stok"].queryset = (
            Stok.objects.filter(silindi=False).select_related("kategori", "kdv").order_by("kod"))
        if yon == "ALIS":
            # Satınalma tarafında yalnız stok adı gösterilir (kod yok) — tedarikçi ürün
            # adı seçim sonrası alan altında ayrıca gösterilir (bkz. ilgili şablonun
            # tedarikci-etiket JS'i, _stok_meta/_stok_kdv_tevkifat'taki yon parametresi).
            self.fields["stok"].label_from_instance = lambda o: o.ad
        else:
            self.fields["stok"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["stok"].widget.attrs["class"] = "akilli-sec"

        from core.services.hesap_plani import (duran_varlik_hesaplari, gelir_hesaplari, gider_hesaplari,
                                               ortak_hesaplari)
        gider_qs = gider_hesaplari()
        gelir_qs = gelir_hesaplari()
        duran_qs = duran_varlik_hesaplari()
        # ortak_qs: Ortak adına şahsi alışta JS, gizlenen bu alana ortak hesabını otomatik
        # yazar (bkz. fatura_ekle.html sahsiUygula) — kalemde elle seçilmez, ama form/DB
        # kısıtının "stok veya hesap dolu olmalı" şartını karşılaması için queryset'te olmalı.
        ortak_qs = ortak_hesaplari()
        from core.services import duran_hesap
        duran_grup_qs = duran_hesap.grup_hesaplari(duran_hesap.KART_AILELERI)
        self.fields["hesap"].queryset = (gider_qs | duran_qs | ortak_qs | duran_grup_qs).distinct()
        self.fields["hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["hesap"].widget.attrs["class"] = "akilli-sec"
        if yon == "SATIS":
            # Satış faturası hesap satırı: gelir hesapları (60x/64x) + gider hesapları (alış iadesi) + 258 ailesi.
            from core.services.fatura import _satis_hesap_kumesi
            satis_qs = _satis_hesap_kumesi()
            self.fields["hesap"].queryset = satis_qs
            self.fields["hesap"].label = "Hesap"
            self.fields["hesap"].empty_label = "— hesap seç —"
            _gruplu_secenekler_uygula(self.fields["hesap"], [
                ("Gelir Hesapları (60x / 64x)", gelir_qs),
                ("Gider Hesapları", gider_qs),
                ("Yatırım (258)", duran_qs.filter(Q(hesap_kodu="258") | Q(hesap_kodu__startswith="258.")))])
        else:
            _gruplu_secenekler_uygula(self.fields["hesap"], [
                ("Gider Hesapları", gider_qs),
                ("Duran Varlık — YENİ KART AÇ (grup seç)", duran_grup_qs),
                ("Duran Varlık — MEVCUT KARTA EKLE / Yatırım (258: proje seç)", duran_qs),
                ("Ortak Hesapları (şahsi alış)", ortak_qs)])
        from core.services import donemsel_gider
        self.fields["donem_grup"].queryset = donemsel_gider.grup_hesaplari()
        self.fields["donem_grup"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["donem_grup"].widget.attrs["class"] = "akilli-sec"
        from core.services.yatirim_projesi import aktif_projeler
        self.fields["yatirim_projesi"].queryset = aktif_projeler()
        self.fields["yatirim_projesi"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["yatirim_projesi"].widget.attrs["class"] = "akilli-sec"
        kdvler = KdvOrani.objects.filter(silindi=False).order_by("oran")
        self.fields["kdv"].queryset = kdvler
        self.fields["kdv"].label_from_instance = (
            lambda o: "KDV %" + str(int(o.oran) if o.oran == int(o.oran) else o.oran))
        varsayilan = kdvler.filter(oran=20).first() or kdvler.last()
        if varsayilan is not None:
            self.fields["kdv"].initial = varsayilan.pk       # gider kaleminde en sık: %20
        tevkifatlar = TevkifatOrani.objects.filter(silindi=False).order_by("pay")
        self.fields["tevkifat"].choices = (
            [("", "— stok kartından gelsin —"), (TEVKIFAT_YOK, "— Tevkifat yok —")]
            + [(str(t.pk), t.kod) for t in tevkifatlar])
        self.fields["tevkifat"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        from decimal import Decimal as _D
        from core.services.hesap_plani import hesap_kodu_258_mi, hesap_kodu_duran_varlik_mi
        cd = super().clean()
        stok = cd.get("stok")
        hesap = cd.get("hesap")
        dv = cd.get("demirbas")
        tur = (cd.get("tur") or "STOK") if self.yon == "SATIS" else "STOK"
        miktar = cd.get("miktar")
        fiyat = cd.get("birim_fiyat")
        if not stok and not hesap and not dv and miktar is None and fiyat is None:
            return cd                              # boş satır — atlanır
        if self.yon == "SATIS":
            if tur == "HESAP" and not hesap:
                raise forms.ValidationError("Hesap satırı için bir hesap seçin.")
            if tur == "DEMIRBAS" and not dv:
                raise forms.ValidationError("Demirbaş satırı için satılacak kartı seçin.")
            if tur == "STOK" and not stok:
                raise forms.ValidationError("Stok seçin (ya da satır türünü Hesap/Demirbaş yapın).")
            # Seçilen türün dışındaki alanlar yok sayılır (JS temizler; sunucu da temizler).
            if tur != "STOK":
                stok = cd["stok"] = None
            if tur != "HESAP":
                hesap = cd["hesap"] = None if tur != "DEMIRBAS" else None
            if tur != "DEMIRBAS":
                dv = cd["demirbas"] = None
        else:
            dv = cd["demirbas"] = None
        if stok and hesap:
            raise forms.ValidationError("Ya stok ya da gider hesabı seçin; ikisi birden olmaz.")
        if not stok and not hesap and not dv:
            raise forms.ValidationError("Stok seçin (gider faturasında gider hesabı seçin).")
        if dv is not None and miktar is None:
            miktar = cd["miktar"] = _D("1")         # demirbaş tek birimdir
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Miktar sıfırdan büyük olmalı.")
        stok_miktar = cd.get("stok_miktar")
        if stok_miktar is not None:
            if stok_miktar <= 0:
                raise forms.ValidationError("Stoğa giren miktar girildiyse sıfırdan büyük olmalı.")
            if self.yon == "SATIS" or not stok:
                cd["stok_miktar"] = None                  # yalnız ALIŞ stok satırında anlamlı (JS gizler)
        if fiyat is None or fiyat < 0:
            raise forms.ValidationError("Birim fiyat girin." if dv is None else "Satış bedelini girin.")
        if cd.get("donemsel"):
            if stok or dv is not None or self.yon == "SATIS":
                raise forms.ValidationError("Dönemsel gider yalnız alış gider faturasında, gider hesabıyla kullanılır.")
            if not hesap:
                raise forms.ValidationError("Dönemsel gider için gider hesabı seçin.")
            if not cd.get("donem_baslangic") or not cd.get("donem_bitis"):
                raise forms.ValidationError("Dönemsel gider için başlangıç ve bitiş tarihi girin.")
            if not cd.get("donem_grup") and not (cd.get("donem_hesap") or "").strip():
                raise forms.ValidationError("Dönemsel gider için 180 grubunu seçin (ör. 180.01 KİRA).")
            cd["yatirim_projesi"] = None
            cd["varlik_adi"] = ""
            cd["dolu"] = True
            return cd
        if stok:
            # Satırda seçilen KDV AYNEN korunur (stok kartının KDV'si yalnız satır ilk seçilirken formda varsayılan olarak gelir — JS);
            # boş gelirse servis varsayılanı uygular (faturasız -> %0, değilse stok kartı).
            cd["yatirim_projesi"] = None
        elif dv is not None:
            cd["yatirim_projesi"] = None
        elif hesap and hesap_kodu_duran_varlik_mi(hesap.hesap_kodu):
            cd["varlik_adi"] = (cd.get("varlik_adi") or "").strip()
            if hesap_kodu_258_mi(hesap.hesap_kodu) and not cd.get("yatirim_projesi"):
                raise forms.ValidationError(
                    f"{hesap.hesap_kodu} hesabı için yatırım projesi seçimi zorunludur.")
            if (cd.get("yatirim_projesi") and cd["yatirim_projesi"].durum != YatirimProjesi.Durum.DEVAM
                    and not self._proje_faturada_mevcut(cd["yatirim_projesi"])):
                durum_ad = "kapanmış" if cd["yatirim_projesi"].durum == YatirimProjesi.Durum.KAPANDI else "aktifleşmiş"
                raise forms.ValidationError(
                    f"{cd['yatirim_projesi'].kod} projesi {durum_ad}; yeni kalem eklenemez.")
        else:
            cd["yatirim_projesi"] = None           # gider hesabında proje anlamsız — temizle
            cd["varlik_adi"] = ""
        cd["dolu"] = True
        return cd

    def _proje_faturada_mevcut(self, proje) -> bool:
        """Düzenlenen faturanın KENDİ kayıtlı kaleminde zaten bu proje varsa (aktifleşmiş/kapanmış olsa da) form engellemez: başlık
        (açıklama, vade, ek…) değişikliği kaydedilebilsin. Kalem/tutar değişirse servis (``fatura.fis_girdileri_ayni_mi`` → tam yol)
        proje korumasını AYNEN uygular: yeni kalem eklenemez."""
        return bool(self.fatura_pk) and FaturaSatir.objects.filter(
            fatura_id=self.fatura_pk, yatirim_projesi=proje, silindi=False).exists()

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


def _yeni_kart_hedefleri():
    """Yeni duran varlık kartının bağlanacağı hedef: GRUP hesapları (253.01 …; sistem sıradaki 000N hesabını açar) + (grup
    açılmamış eski planda) kartsız düz yaprak hesaplar + KARTSIZ mevcut kart-biçimli yapraklar (253.02.0003 …; kart bu hesaba
    bağlanır, fiş yazılmaz). Kartı olan hesaplar (253.01.0001 …) ASLA seçilemez (hesap başına tek kart)."""
    from core.services import duran_hesap
    from core.services.hesap_plani import duran_varlik_karti_hesaplari
    kartli = DuranVarlik.objects.filter(silindi=False).values("hesap_id")
    duz = duran_varlik_karti_hesaplari().exclude(hesap_kodu__regex=r"^\d{3}\.\d{2}\.\d{4}$")
    kartsiz_yaprak = (duran_varlik_karti_hesaplari().filter(hesap_kodu__regex=r"^\d{3}\.\d{2}\.\d{4}$")
                      .exclude(hesap_kodu__in=kartli))
    return (duran_hesap.grup_hesaplari(duran_hesap.KART_AILELERI) | duz | kartsiz_yaprak).distinct().order_by("hesap_kodu")


class DuranVarlikForm(forms.Form):
    """Duran varlık kartı ekle (DURAN VARLIK FAZ 2). Demirbaş kodu OTOMATİK; kaynak/
    durum serviste belirlenir (forma hiç konmaz — bkz. core.services.duran_varlik)."""

    _K = {"autocomplete": "off"}
    ad = forms.CharField(label="Ad", max_length=200, widget=forms.TextInput(attrs=_K))
    hesap = forms.ModelChoiceField(label="Grup (yeni hesap otomatik açılır) ya da kartsız mevcut hesap",
                                   queryset=HesapPlani.objects.none(), empty_label="— grup / hesap seç —")
    aktiflestirme_tarihi = forms.DateField(
        label="Aktifleştirme Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    maliyet = TRDecimalField(label="Maliyet (KDV Hariç, TRY)", basamak=2)
    marka_model = forms.CharField(label="Marka / Model", max_length=200, required=False,
                                  widget=forms.TextInput(attrs=_K))
    seri_no = forms.CharField(label="Seri No", max_length=100, required=False,
                              widget=forms.TextInput(attrs=_K))
    notlar = forms.CharField(label="Notlar", required=False,
                             widget=forms.Textarea(attrs={"rows": 3, **_K}))
    fatura_satir_ids = forms.ModelMultipleChoiceField(
        label="Fatura Kalemleri", queryset=FaturaSatir.objects.none(), required=False,
        widget=forms.CheckboxSelectMultiple)
    karsi_hesap = forms.ModelChoiceField(
        label="Karşı hesap (opsiyonel)", queryset=HesapPlani.objects.none(), required=False, to_field_name="hesap_kodu",
        empty_label="— yok (fiş oluşmaz) —")

    def __init__(self, *args, satir_adaylari=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["hesap"].queryset = _yeni_kart_hedefleri()
        self.fields["hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["hesap"].widget.attrs["class"] = "akilli-sec"
        from core.services.duran_varlik import karsi_hesaplari
        self.fields["karsi_hesap"].queryset = karsi_hesaplari().order_by("hesap_kodu")
        self.fields["karsi_hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["karsi_hesap"].widget.attrs["class"] = "akilli-sec"
        self.fields["fatura_satir_ids"].queryset = (
            satir_adaylari if satir_adaylari is not None else FaturaSatir.objects.none())
        self.fields["fatura_satir_ids"].label_from_instance = (
            lambda s: f"{s.fatura.fatura_no or 'taslak'} — {s.tutar} TL")


class DuranVarlikDuzenleForm(forms.Form):
    """Duran varlık kartı düzenle — yalnız ad/marka-model/seri no/notlar/maliyet.
    Hesap ve kaynak SABİTTİR, bu formda hiç yer almaz (bkz. core.services.duran_varlik
    .duran_varlik_guncelle)."""

    _K = {"autocomplete": "off"}
    ad = forms.CharField(label="Ad", max_length=200, widget=forms.TextInput(attrs=_K))
    maliyet = TRDecimalField(label="Maliyet (KDV Hariç, TRY)", basamak=2)
    birikmis_amortisman = TRDecimalField(label="Birikmiş Amortisman (257, TRY)", basamak=2, required=False,
                                         initial=Decimal("0"))
    marka_model = forms.CharField(label="Marka / Model", max_length=200, required=False,
                                  widget=forms.TextInput(attrs=_K))
    seri_no = forms.CharField(label="Seri No", max_length=100, required=False,
                              widget=forms.TextInput(attrs=_K))
    notlar = forms.CharField(label="Notlar", required=False,
                             widget=forms.Textarea(attrs={"rows": 3, **_K}))
    karsi_hesap = forms.ModelChoiceField(
        label="Karşı hesap (opsiyonel)", queryset=HesapPlani.objects.none(), required=False, to_field_name="hesap_kodu",
        empty_label="— yok (fiş oluşmaz) —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.duran_varlik import karsi_hesaplari
        self.fields["karsi_hesap"].queryset = karsi_hesaplari().order_by("hesap_kodu")
        self.fields["karsi_hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["karsi_hesap"].widget.attrs["class"] = "akilli-sec"


class AktiflestirmeBaslikForm(forms.Form):
    """Yatırım projesini aktifleştir (DURAN VARLIK FAZ 3) — tarih başlığı."""
    tarih = forms.DateField(
        label="Aktifleştirme Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))


class AktiflestirmeSatirForm(forms.Form):
    """Aktifleştirme satırı: 258 toplamının bölüneceği hedef hesap + varlık adı + tutar."""

    _K = {"autocomplete": "off"}
    hesap = forms.ModelChoiceField(label="Hedef Grup", queryset=HesapPlani.objects.none(),
                                   empty_label="— grup seç —")
    varlik_adi = forms.CharField(label="Varlık Adı", max_length=200,
                                 widget=forms.TextInput(attrs=_K))
    tutar = TRDecimalField(label="Tutar", basamak=2)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["hesap"].queryset = _yeni_kart_hedefleri()
        self.fields["hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["hesap"].widget.attrs["class"] = "akilli-sec"

    def dolu_mu(self) -> bool:
        cd = getattr(self, "cleaned_data", {}) or {}
        return bool(cd.get("hesap") or cd.get("varlik_adi") or cd.get("tutar"))


def _sayilan_pb_alani():
    """TL ödemenin döviz cariye hangi dövize sayılacağı (yalnız döviz carilerde anlamlı; TL carisinde yok sayılır)."""
    from core.services.doviz_cari import SECENEKLER
    return forms.ChoiceField(
        label="Döviz carisinde hangi dövize sayılsın", required=False, choices=SECENEKLER,
        help_text="Yalnız cari para birimi döviz ise: TL ödeme, ödeme günü TCMB alış kuruyla seçilen dövize çevrilip döviz borcundan "
                  "düşer (TL tutar aynı). Boş = carinin ana para birimi.")


def _ilk_donem_alani():
    """Taksitli harcamada ilk taksidin hangi ekstre dönemine gireceği (kartın kesim günlerine göre)."""
    return forms.TypedChoiceField(
        label="İlk taksit dönemi", required=False, coerce=int, empty_value=0,
        choices=[(0, "Harcamanın düştüğü ekstre dönemi (varsayılan)"), (1, "Bir sonraki ekstre"), (2, "İki ekstre sonra"), (3, "Üç ekstre sonra")])


def _sayilan_doviz_alani():
    """Karşı tarafın (döviz cari) saydığı döviz tutarı → kur = TL tutar / döviz tutarı (boşsa TCMB alış kuru)."""
    return TRDecimalField(
        label="Sayılan döviz tutarı", basamak=2, required=False,
        help_text="Opsiyonel. Karşı tarafın saydığı döviz tutarı: girilirse kur = TL tutar / döviz tutarı olur; boşsa TCMB alış kuru "
                  "kullanılır. Para birimi yukarıdaki seçimden (boşsa carinin ana para birimi) alınır.")


class KasaHareketForm(forms.Form):
    """Kasa hareketi: karşı taraf (tipe göre Cari / BankaHesap / hedef Kasa) +
    tutar + tarih + açıklama. Kasa ve tip URL'den gelir; fiş otomatik üretilir."""
    karsi = forms.ModelChoiceField(
        label="Karşı taraf", queryset=Cari.objects.none(), empty_label="— seç —")
    tutar = TRDecimalField(label="Tutar", basamak=2)
    tarih = forms.DateField(
        label="Tarih",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    # Kasa döviz ise gösterilir (JS); karşı taraf Cari'yse onun kur_tipi tercihine göre
    # otomatik doldurulur (bkz. core.services.kasa_hareket.hareket_olustur). Doluysa
    # otomatik hesaplama YERİNE doğrudan kullanılır.
    kur = TRDecimalField(label="Kur", basamak=6, required=False)
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off",
                                      "placeholder": "Boş bırakılırsa otomatik"}))

    def __init__(self, *args, tip=None, kasa=None, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.kasa_hareket import HAREKET
        tur = HAREKET.get(tip, {}).get("karsi", "cari")
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})
        f = self.fields["karsi"]
        if tur == "banka":
            f.queryset = (BankaHesap.objects.filter(silindi=False)
                          .select_related("banka").order_by("banka__ad", "ad"))
            f.label_from_instance = lambda o: f"{o.banka.ad} · {o.ad} ({o.para_birimi})"
            f.label, f.empty_label = "Banka Hesabı", "— banka hesabı seç —"
        elif tur == "kasa":
            qs = Kasa.objects.filter(silindi=False)
            if kasa is not None:
                qs = qs.exclude(pk=kasa.pk)
            f.queryset = qs.order_by("ad")
            f.label_from_instance = lambda o: f"{o.ad} ({o.para_birimi})"
            f.label, f.empty_label = "Hedef Kasa", "— hedef kasa seç —"
        else:
            f.queryset = _secilebilir_cariler(self)
            f.label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
            f.label, f.empty_label = "Cari (karşı taraf)", "— cari seç —"
            if tip == "cari_odeme":
                self.fields["sayilan_pb"] = _sayilan_pb_alani()
        f.widget.attrs["class"] = "akilli-sec"


class BankaHareketForm(forms.Form):
    """Banka hesabı hareketi: karşı taraf (tipe göre Cari / hedef BankaHesap / Kasa)
    + tutar + tarih + açıklama. Banka hesabı ve tip URL'den; fiş otomatik üretilir."""
    karsi = forms.ModelChoiceField(
        label="Karşı taraf", queryset=Cari.objects.none(), empty_label="— seç —")
    tutar = TRDecimalField(label="Tutar", basamak=2)
    tarih = forms.DateField(
        label="Tarih",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    # Banka hesabı döviz ise gösterilir (JS); karşı taraf Cari'yse onun kur_tipi tercihine
    # göre otomatik doldurulur. Doluysa otomatik hesaplama YERİNE doğrudan kullanılır.
    kur = TRDecimalField(label="Kur", basamak=6, required=False)
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off",
                                      "placeholder": "Boş bırakılırsa otomatik"}))

    def __init__(self, *args, tip=None, banka_hesap=None, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.banka_hareket import HAREKET
        tur = HAREKET.get(tip, {}).get("karsi", "cari")
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})
        f = self.fields["karsi"]
        if tur == "banka":
            qs = BankaHesap.objects.filter(silindi=False).select_related("banka")
            if banka_hesap is not None:
                qs = qs.exclude(pk=banka_hesap.pk)
            f.queryset = qs.order_by("banka__ad", "ad")
            f.label_from_instance = lambda o: f"{o.banka.ad} · {o.ad} ({o.para_birimi})"
            f.label, f.empty_label = "Hedef Banka Hesabı", "— hedef hesap seç —"
        elif tur == "kasa":
            f.queryset = Kasa.objects.filter(silindi=False).order_by("ad")
            f.label_from_instance = lambda o: f"{o.ad} ({o.para_birimi})"
            f.label, f.empty_label = "Kasa", "— kasa seç —"
        else:
            f.queryset = _secilebilir_cariler(self)
            f.label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
            f.label, f.empty_label = "Cari (karşı taraf)", "— cari seç —"
            if tip == "cari_odeme":
                self.fields["sayilan_pb"] = _sayilan_pb_alani()
                self.fields["sayilan_doviz"] = _sayilan_doviz_alani()
        f.widget.attrs["class"] = "akilli-sec"


class BankaHesapHareketForm(forms.Form):
    """Hesaba Ödeme / Hesaptan Giriş başlığı: banka tutarı + tarih + (döviz hesapta) kur + açıklama.
    Karşı hesap satırları ``BankaHesapSatirFormSet``'te (bkz. core.services.banka_hareket)."""
    tutar = TRDecimalField(label="Tutar", basamak=2)
    tarih = forms.DateField(
        label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    kur = TRDecimalField(label="Kur", basamak=6, required=False)
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off",
                                      "placeholder": "Boş bırakılırsa otomatik"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})


class BankaHesapSatirForm(forms.Form):
    """Tek karşı hesap satırı: hesap + tutar (tek satırda boşsa tamamı) + açıklama + (258'de zorunlu)
    yatırım projesi."""
    hesap = forms.ModelChoiceField(
        label="Karşı hesap", queryset=HesapPlani.objects.none(), to_field_name="hesap_kodu",
        empty_label="— hesap seç —", required=False)
    tutar = TRDecimalField(label="Tutar", basamak=2, required=False)
    yatirim_projesi = forms.ModelChoiceField(
        label="Yatırım projesi", queryset=YatirimProjesi.objects.none(), required=False,
        empty_label="— proje —")
    aciklama = forms.CharField(label="Satır açıklaması", required=False, max_length=200)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.hesap_plani import yaprak_hesaplar
        from core.services.yatirim_projesi import aktif_projeler
        self.fields["hesap"].queryset = yaprak_hesaplar()
        self.fields["hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["hesap"].widget.attrs["class"] = "akilli-sec"
        self.fields["yatirim_projesi"].queryset = aktif_projeler().filter(
            durum=YatirimProjesi.Durum.DEVAM)
        self.fields["yatirim_projesi"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"

    def clean(self):
        cd = super().clean()
        hesap, proje = cd.get("hesap"), cd.get("yatirim_projesi")
        if hesap is not None:
            from core.services.hesap_plani import hesap_kodu_258_mi
            if hesap_kodu_258_mi(hesap.hesap_kodu) and not proje:
                self.add_error("yatirim_projesi", "258 hesabı için yatırım projesi seçilmelidir.")
            if not hesap_kodu_258_mi(hesap.hesap_kodu) and proje:
                self.add_error("yatirim_projesi", "Yatırım projesi yalnız 258 hesabında seçilebilir.")
        elif cd.get("tutar") or proje:
            self.add_error("hesap", "Karşı hesap seçilmelidir.")
        return cd


def _yatirim_projesi_alani():
    from core.services.yatirim_projesi import aktif_projeler
    f = forms.ModelChoiceField(
        label="Yatırım projesi", required=False, empty_label="— proje (yalnız 258 için) —",
        queryset=aktif_projeler().filter(durum=YatirimProjesi.Durum.DEVAM))
    f.label_from_instance = lambda o: f"{o.kod}  {o.ad}"
    f.widget.attrs["class"] = "akilli-sec"
    return f


class KrediKartiHareketDuzenleForm(forms.Form):
    """Kredi kartı hareketi düzenleme: açıklama (+ taksit/döviz alanları). Karşı taraf gider hesabıysa karşı hesap satırları
    (hesap + tutar + yatırım projesi + açıklama, bölünebilir) formset'tedir (views.KartGiderSatirFormSet). Kart tutarı/tarih/kur değişmez."""
    aciklama = forms.CharField(label="Açıklama", max_length=200, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, gider_duzenlenebilir=False, doviz_alanlari=False, taksit_alanlari=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.gider_duzenlenebilir = gider_duzenlenebilir
        if taksit_alanlari:                                         # TL kart harcaması: taksit planı düzenlenir (fiş/muhasebe değişmez)
            self.fields["taksit_adedi"] = forms.IntegerField(label="Taksit Sayısı", min_value=1, max_value=60, required=False, initial=1)
            self.fields["ilk_donem"] = _ilk_donem_alani()
        if doviz_alanlari:                                          # karşı taraf cari + TL kart: döviz karşılığı düzenlenir
            self.fields["sayilan_pb"] = _sayilan_pb_alani()
            self.fields["sayilan_doviz"] = _sayilan_doviz_alani()
        if not gider_duzenlenebilir:                                # gider hesapları düzenlenebilirse karşı satırlar formset'te (hesap/tutar/proje/açıklama)
            self.fields["yatirim_projesi"] = _yatirim_projesi_alani()

    def clean(self):
        cd = super().clean()
        if not self.gider_duzenlenebilir and cd.get("yatirim_projesi"):
            self.add_error("yatirim_projesi", "Bu hareketin karşı tarafı gider hesabı değil; proje seçilemez.")
        return cd


class BankaHareketDuzenleForm(forms.Form):
    """TL banka hesabından cariye ödeme hareketini düzenleme: açıklama + sayılan para birimi + sayılan döviz tutarı.
    Tutar (TL), tarih ve banka tarafı değişmez."""
    aciklama = forms.CharField(label="Açıklama", max_length=200, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sayilan_pb"] = _sayilan_pb_alani()
        self.fields["sayilan_doviz"] = _sayilan_doviz_alani()


class KrediKartiHareketForm(forms.Form):
    """Kredi kartı hareketi: karşı taraf (Harcama/İade → Cari VEYA Gider; Ödeme → Banka VEYA
    Kasa) + tutar + tarih + açıklama. Karşı alanlar tipe göre __init__'te eklenir; tam olarak
    biri seçilmeli (clean). Kart ve tip URL'den; fiş otomatik üretilir."""
    tutar = TRDecimalField(label="Tutar", basamak=2)
    tarih = forms.DateField(
        label="Tarih",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    # Kart döviz ise gösterilir (JS); karşı taraf Cari'yse onun kur_tipi tercihine göre
    # otomatik doldurulur. Doluysa otomatik hesaplama YERİNE doğrudan kullanılır.
    kur = TRDecimalField(label="Kur", basamak=6, required=False)
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off",
                                      "placeholder": "Boş bırakılırsa otomatik"}))

    def __init__(self, *args, tip=None, kart=None, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.kredi_karti_hareket import HAREKET
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})
        turler = HAREKET.get(tip, {}).get("karsi", ())
        if "cari" in turler:
            self.fields["cari"] = forms.ModelChoiceField(
                label="Cari", required=False, empty_label="— cari seç —",
                queryset=_secilebilir_cariler(self),
                widget=forms.Select(attrs={"class": "akilli-sec"}))
            self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
            self.gider_satirli = True                               # gider karşı hesapları formset'te (hesap/tutar/proje/açıklama; bölünebilir)
            if tip == "harcama":
                self.fields["sayilan_pb"] = _sayilan_pb_alani()
                self.fields["sayilan_doviz"] = _sayilan_doviz_alani()
        if "banka" in turler:
            self.fields["banka_hesap"] = forms.ModelChoiceField(
                label="Banka Hesabı", required=False, empty_label="— banka hesabı seç —",
                queryset=(BankaHesap.objects.filter(silindi=False)
                          .select_related("banka").order_by("banka__ad", "ad")),
                widget=forms.Select(attrs={"class": "akilli-sec"}))
            self.fields["banka_hesap"].label_from_instance = (
                lambda o: f"{o.banka.ad} · {o.ad} ({o.para_birimi})")
            self.fields["kasa"] = forms.ModelChoiceField(
                label="Kasa", required=False, empty_label="— kasa seç —",
                queryset=Kasa.objects.filter(silindi=False).order_by("ad"),
                widget=forms.Select(attrs={"class": "akilli-sec"}))
            self.fields["kasa"].label_from_instance = lambda o: f"{o.ad} ({o.para_birimi})"
        if tip == "harcama":
            self._kart = kart
            self.fields["taksit_adedi"] = forms.IntegerField(
                label="Taksit Sayısı", min_value=1, max_value=60, initial=1, required=False)
            self.fields["ilk_donem"] = _ilk_donem_alani()
            self.fields["ilk_vade"] = forms.DateField(
                label="İlk Taksit Tarihi (ops.)", required=False,
                help_text="Boş bırakılırsa kartın kesim/son ödeme günlerinden hesaplanır.",
                widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def clean(self):
        cd = super().clean()
        secili = [cd[k] for k in ("cari", "banka_hesap", "kasa") if cd.get(k)]
        if getattr(self, "gider_satirli", False):
            if len(secili) > 1:
                raise forms.ValidationError("Tam olarak bir karşı taraf seçin.")      # cari VEYA gider satırları (formset; view denetler)
        elif len(secili) != 1:
            raise forms.ValidationError("Tam olarak bir karşı taraf seçin.")
        cd["karsi"] = secili[0] if secili else None
        adet = cd.get("taksit_adedi") or 1
        kart = getattr(self, "_kart", None)
        if int(adet) > 1 and not cd.get("ilk_vade") and not (kart and kart.kesim_gunu and kart.son_odeme_gunu):
            self.add_error("ilk_vade", "Kartta kesim günü ve son ödeme günü tanımlı değilse ilk taksit tarihi zorunlu.")
        return cd


class KrediHareketForm(forms.Form):
    """Kredi hareketi (Dilim 1: Kullandırım): nakit hesabı Banka VEYA Kasa (tam biri) + tutar +
    tarih + açıklama. Kredi ve tip URL'den; fiş otomatik üretilir."""
    tutar = TRDecimalField(label="Tutar", basamak=2)
    tarih = forms.DateField(
        label="Tarih",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off",
                                      "placeholder": "Boş bırakılırsa otomatik"}))
    banka_hesap = forms.ModelChoiceField(
        label="Banka Hesabı", required=False, empty_label="— banka hesabı seç —",
        queryset=(BankaHesap.objects.filter(silindi=False)
                  .select_related("banka").order_by("banka__ad", "ad")),
        widget=forms.Select(attrs={"class": "akilli-sec"}))
    kasa = forms.ModelChoiceField(
        label="Kasa", required=False, empty_label="— kasa seç —",
        queryset=Kasa.objects.filter(silindi=False).order_by("ad"),
        widget=forms.Select(attrs={"class": "akilli-sec"}))

    def __init__(self, *args, tip=None, kredi=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["banka_hesap"].label_from_instance = (
            lambda o: f"{o.banka.ad} · {o.ad} ({o.para_birimi})")
        self.fields["kasa"].label_from_instance = lambda o: f"{o.ad} ({o.para_birimi})"

    def clean(self):
        cd = super().clean()
        secili = [cd[k] for k in ("banka_hesap", "kasa") if cd.get(k)]
        if len(secili) != 1:
            raise forms.ValidationError(
                "Nakit hesabı olarak Banka hesabı VEYA Kasa (yalnız biri) seçin.")
        cd["karsi"] = secili[0]
        return cd


class KrediTaksitForm(forms.Form):
    """Ödeme planı satırı: vade + anapara + faiz (üçü de ELLE)."""
    vade = forms.DateField(
        label="Vade", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    anapara = TRDecimalField(label="Anapara", basamak=2, required=False)
    faiz = TRDecimalField(label="Faiz", basamak=2, required=False)

    def dolu_mu(self):
        cd = getattr(self, "cleaned_data", {})
        return bool(cd.get("vade") or cd.get("anapara") or cd.get("faiz"))


class KrediTaksitOdemeForm(forms.Form):
    """Taksit ödeme başlığı: nakit hesabı (Banka VEYA Kasa) + faiz gider hesabı + tarih.
    Taksit seçimi şablonda checkbox'larla; faiz>0 ise faiz hesabı gerekir (serviste zorlanır)."""
    banka_hesap = forms.ModelChoiceField(
        label="Banka Hesabı", required=False, empty_label="— banka hesabı seç —",
        queryset=(BankaHesap.objects.filter(silindi=False)
                  .select_related("banka").order_by("banka__ad", "ad")),
        widget=forms.Select(attrs={"class": "akilli-sec"}))
    kasa = forms.ModelChoiceField(
        label="Kasa", required=False, empty_label="— kasa seç —",
        queryset=Kasa.objects.filter(silindi=False).order_by("ad"),
        widget=forms.Select(attrs={"class": "akilli-sec"}))
    faiz_hesap = forms.ModelChoiceField(
        label="Faiz Gider Hesabı", required=False, empty_label="— gider hesabı seç —",
        queryset=HesapPlani.objects.none(),
        widget=forms.Select(attrs={"class": "akilli-sec"}))
    tarih = forms.DateField(
        label="Ödeme Tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off",
                                      "placeholder": "Boş bırakılırsa otomatik"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.hesap_plani import yaprak_hesaplar
        self.fields["faiz_hesap"].queryset = yaprak_hesaplar()
        self.fields["banka_hesap"].label_from_instance = (
            lambda o: f"{o.banka.ad} · {o.ad} ({o.para_birimi})")
        self.fields["kasa"].label_from_instance = lambda o: f"{o.ad} ({o.para_birimi})"
        self.fields["faiz_hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"

    def clean(self):
        cd = super().clean()
        secili = [cd[k] for k in ("banka_hesap", "kasa") if cd.get(k)]
        if len(secili) != 1:
            raise forms.ValidationError(
                "Nakit hesabı olarak Banka hesabı VEYA Kasa (yalnız biri) seçin.")
        cd["karsi"] = secili[0]
        return cd


class TeklifSiparisForm(forms.Form):
    """Teklif/Sipariş başlığı: cari + tarih + geçerlilik-teslim tarihi + PB + açıklama.
    belge_tur/yon URL'den (view sabit); belge no OTOMATİK (müteselsil) — form alanı değil."""
    cari = forms.ModelChoiceField(
        label="Cari", queryset=Cari.objects.none(), empty_label="— cari seç —")
    tarih = forms.DateField(
        label="Belge tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    gecerlilik_teslim_tarihi = forms.DateField(
        label="Tarih", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    para_birimi = forms.ChoiceField(
        label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    # TRY'de anlamsız (JS ile gizlenir). Doluysa carinin kur_tipi tercihine göre otomatik
    # hesaplanan kur YERİNE bu kullanılır — bkz. core.services.teklif_siparis.
    # _irsaliye_stok_hareketi_yaz. Yalnız İRSALİYE'de gerçek bir etkisi var (FIFO maliyeti);
    # diğer belge türlerinde salt önizleme/dönüşüm zincirinde taşınan bir değer.
    kur = TRDecimalField(label="Kur", basamak=6, required=False)
    aciklama = forms.CharField(
        label="Açıklama", max_length=500, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, belge_tur=None, yon=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})
        if yon == "SATIS":                                                # satış sipariş/irsaliye: İhracat (KDV %0) anahtarı (karşı tarafa göre JS varsayılanı)
            self.fields["ihracat_kdv0"] = forms.BooleanField(label="İhracat (KDV %0 — istisna kodu 301)", required=False)
        from core.models import TeklifSiparis
        if belge_tur == TeklifSiparis.BelgeTur.SIPARIS:
            self.fields["gecerlilik_teslim_tarihi"].label = "Teslim Tarihi"
        else:
            self.fields["gecerlilik_teslim_tarihi"].label = "Geçerlilik Tarihi"
        # İrsaliye gerçek stok hareketi yazar — hangi depoya girdiği zorunlu. Geçerlilik/
        # teslim tarihi kavramı İrsaliye'de anlamsız (mal zaten teslim edilmiş sayılır) —
        # alan hiç yok. İrsaliye No, kendi (kağıt) numarası olduğu için Tarih'e yakın
        # gösterilsin diye alan sırası da düzeltiliyor (bkz. order_fields altta).
        if belge_tur == TeklifSiparis.BelgeTur.IRSALIYE:
            del self.fields["gecerlilik_teslim_tarihi"]
            self.fields["depo"] = forms.ModelChoiceField(
                label="Depo", queryset=Depo.objects.filter(silindi=False, aktif=True).order_by("kod"),
                empty_label="— depo seç —")
            self.fields["depo"].widget.attrs["class"] = "akilli-sec"
            # Tedarikçinin KENDİ (kağıt) irsaliye numarası — bizim otomatik belge_no'muzdan
            # ayrı, serbest metin, opsiyonel (Fatura.fatura_no ile aynı desen).
            self.fields["irsaliye_no"] = forms.CharField(
                label="İrsaliye No", max_length=50, required=False,
                widget=forms.TextInput(attrs={"autocomplete": "off"}))
            self.order_fields(["cari", "tarih", "irsaliye_no", "depo", "para_birimi", "kur",
                               "aciklama"])
            if yon == "SATIS":                                                # SATIŞ İRSALİYESİ: e-irsaliye no + sevk bloğu (adres/plaka/şoför)
                self.fields["tarih"].label = "İrsaliye / sevk tarihi (stok düşüş günü)"
                self.fields["irsaliye_no"].label = "e-İrsaliye No"
                self.fields["sevk_adresi"] = forms.ModelChoiceField(
                    label="Sevk adresi", required=False, empty_label="— sevk adresi (opsiyonel) —",
                    queryset=CariSevkAdresi.objects.filter(silindi=False, cari__silindi=False).select_related("cari").order_by("cari__unvan", "-varsayilan", "ad"))
                self.fields["sevk_adresi"].label_from_instance = lambda o: f"{o.ad}" + (" (varsayılan)" if o.varsayilan else "")
                self.fields["plaka"] = forms.CharField(label="Plaka", max_length=20, required=False, widget=forms.TextInput(attrs={"autocomplete": "off", "style": "text-transform:uppercase"}))
                self.fields["sofor_adi"] = forms.CharField(label="Şoför ad soyad", max_length=100, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))
                self.fields["sofor_tckn"] = forms.CharField(label="Şoför TCKN", max_length=11, required=False, widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "numeric"}))
                self.order_fields(["cari", "tarih", "irsaliye_no", "depo", "sevk_adresi", "plaka", "sofor_adi", "sofor_tckn", "para_birimi", "kur", "aciklama"])

    def clean_sofor_tckn(self):
        deger = "".join(c for c in (self.cleaned_data.get("sofor_tckn") or "") if c.isdigit())
        if deger:
            from core.dogrulama import tc_gecerli
            if not tc_gecerli(deger):
                raise forms.ValidationError("Geçersiz TCKN (11 hane, geçerli kontrol hanesi).")
        return deger

    def clean(self):
        cd = super().clean()
        adres, cari = cd.get("sevk_adresi"), cd.get("cari")
        if adres is not None and cari is not None and adres.cari_id != cari.pk:
            self.add_error("sevk_adresi", "Bu sevk adresi seçilen cariye ait değil.")
        return cd


class TeklifSiparisKalemForm(forms.Form):
    """Teklif/Sipariş kalemi: stok × miktar × birim fiyat (Fatura kalem formuyla aynı şekil,
    yalnız birim fiyat 4 ondalık basamak — Satınalma tarafının isteği)."""
    stok = forms.ModelChoiceField(
        label="Stok", queryset=Stok.objects.none(), required=False, empty_label="— stok seç —")
    miktar = TRDecimalField(label="Miktar", basamak=3, required=False)
    birim_fiyat = TRDecimalField(label="Birim Fiyat", basamak=4, required=False)
    # Fatura biriminden (miktar/cevirici) hesaplanan değer yalnız TEORİK bir yaklaşıklık —
    # gerçek dünyada tolerans farkı olabilir (bkz. TeklifSiparisKalem.uretim_miktar model
    # alanı). Girildiyse İrsaliye stok girişinde bunun YERİNE kullanılır.
    uretim_miktar = TRDecimalField(label="Üretim Miktarı", basamak=3, required=False)
    # Satır iskontosu (%): satış teklifi/proformasından gelen siparişte liste fiyatı + iskonto taşınır (net = liste × (1 − %)); düzenleme/revize
    # formu bu alanı taşımazsa iskonto sessizce 0'lanırdı. Satış siparişinde görünür sütun, diğer belgelerde gizli (değer korunur).
    iskonto_yuzdesi = TRDecimalField(label="İskonto %", basamak=2, required=False)
    # Varyantlı kartta kalemin varyantı (E-3; JS core/_varyant_js.html); boş = kartın varsayılanı.
    varyant = forms.CharField(required=False, widget=forms.HiddenInput(attrs={"class": "varyant-deger"}))

    def __init__(self, *args, yon=None, fiyat_opsiyonel=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fiyat_opsiyonel = fiyat_opsiyonel                     # SATIŞ İRSALİYESİ: fiyat boş bırakılabilir (faturada doldurulur)
        self.fields["iskonto_yuzdesi"].widget.attrs.update({"inputmode": "decimal", "autocomplete": "off", "class": "iskonto-girdi"})
        self.fields["stok"].queryset = (
            Stok.objects.filter(silindi=False).select_related("kategori", "kdv").order_by("kod"))
        if yon == "ALIS":
            # Satınalma tarafında yalnız stok adı gösterilir (kod yok) — tedarikçi ürün
            # adı seçim sonrası alan altında ayrıca gösterilir (bkz. ilgili şablonun
            # tedarikci-etiket JS'i, _stok_meta/_stok_kdv_tevkifat'taki yon parametresi).
            self.fields["stok"].label_from_instance = lambda o: o.ad
        else:
            self.fields["stok"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["stok"].widget.attrs["class"] = "akilli-sec"
        self.fields["uretim_miktar"].widget.attrs.update(
            {"class": "uretim-miktar-yardimci", "inputmode": "decimal",
             "placeholder": "0", "autocomplete": "off"})

    def clean(self):
        cd = super().clean()
        stok = cd.get("stok")
        miktar = cd.get("miktar")
        fiyat = cd.get("birim_fiyat")
        uretim_miktar = cd.get("uretim_miktar")
        if not stok and miktar is None and fiyat is None and uretim_miktar is None:
            return cd                              # boş satır — atlanır
        if not stok:
            raise forms.ValidationError("Stok seçin.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Miktar sıfırdan büyük olmalı.")
        if fiyat is None and self.fiyat_opsiyonel:
            fiyat = cd["birim_fiyat"] = Decimal("0")
        if fiyat is None or fiyat < 0:
            raise forms.ValidationError("Birim fiyat girin.")
        if uretim_miktar is not None and uretim_miktar <= 0:
            raise forms.ValidationError("Üretim miktarı girildiyse sıfırdan büyük olmalı.")
        iskonto = cd.get("iskonto_yuzdesi")
        if iskonto is None:
            cd["iskonto_yuzdesi"] = Decimal("0")
        elif iskonto < 0 or iskonto > 100:
            raise forms.ValidationError("İskonto 0 ile 100 arasında olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


def _gecerlilik_varsayilan():
    return tr_bugun() + timedelta(days=15)


def _secenek_varsayilan(kategori):
    """İlgili kategoride ``varsayilan=True`` işaretli seçeneğin pk'sını döner — yeni Satış
    Teklifi açılırken ilgili alan önceden seçili gelsin diye (bkz. AYARLAR > Tanım
    Listeleri'ndeki "Varsayılan" işaretleme). İşaretli satır yoksa None döner, seçim boş
    kalır (zararsız — kural 4)."""
    def _al():
        s = TanimSecenegi.objects.filter(
            kategori=kategori, varsayilan=True, silindi=False).first()
        return s.pk if s else None
    return _al


class SatisBelgeBaslikForm(forms.Form):
    """Satış Teklifi VEYA Satış Proforması başlığı (ikisi de bu formu kullanır — alanlar
    birebir aynı): karşı taraf (Cari VEYA Aday Müşteri — CRM lead, karşılıklı dışlayıcı) +
    tarih + geçerlilik (varsayılan +15 gün) + PB + Tanım Listeleri'nden seçilen yükleme
    şekli / ödeme koşulu / yükleme tipi + navlun. Karşı taraf seçilince PB/varsayılan
    iskonto JS ile otomatik doldurulur — bkz. satis_teklif_ekle.html / satis_proforma_ekle.html."""

    KARSI_TARAF_CHOICES = [("cari", "Cari"), ("aday", "Aday Müşteri")]

    karsi_taraf_tip = forms.ChoiceField(
        label="Kime", choices=KARSI_TARAF_CHOICES, initial="cari", required=False,
        widget=forms.RadioSelect)
    cari = forms.ModelChoiceField(
        label="Cari", queryset=Cari.objects.none(), required=False, empty_label="— cari seç —")
    aday_musteri = forms.ModelChoiceField(
        label="Aday Müşteri", queryset=AdayMusteri.objects.none(), required=False,
        empty_label="— aday müşteri seç —")
    tarih = forms.DateField(
        label="Belge tarihi",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    gecerlilik_teslim_tarihi = forms.DateField(
        label="Geçerlilik Tarihi", required=False, initial=_gecerlilik_varsayilan,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    para_birimi = forms.ChoiceField(
        label="Para Birimi", choices=Cari.PARA_CHOICES, initial="TRY")
    yukleme_sekli = forms.ModelChoiceField(
        label="Yükleme Şekli", queryset=TanimSecenegi.objects.none(), required=False,
        empty_label="— seçiniz —",
        initial=_secenek_varsayilan(TanimSecenegi.Kategori.YUKLEME_SEKLI))
    odeme_kosulu = forms.ModelChoiceField(
        label="Ödeme Koşulu", queryset=TanimSecenegi.objects.none(), required=False,
        empty_label="— seçiniz —",
        initial=_secenek_varsayilan(TanimSecenegi.Kategori.ODEME_KOSULU))
    yukleme_tipi = forms.ModelChoiceField(
        label="Yükleme Tipi", queryset=TanimSecenegi.objects.none(), required=False,
        empty_label="— seçiniz —",
        initial=_secenek_varsayilan(TanimSecenegi.Kategori.YUKLEME_TIPI))
    teslim_suresi = forms.ModelChoiceField(
        label="Teslim Süresi", queryset=TanimSecenegi.objects.none(), required=False,
        empty_label="— seçiniz —",
        initial=_secenek_varsayilan(TanimSecenegi.Kategori.TESLIM_SURESI))
    navlun_tutari = TRDecimalField(
        label="Navlun / FOB Masrafları", basamak=2, required=False,
        widget=forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off",
                                      "placeholder": "0,00"}))
    # Yalnız Satış Teklifi ekle ekranında render edilir — işaretlenmezse teklif doğrudan
    # "Gönderildi" durumunda kaydedilir (bkz. core.services.teklif_siparis.teklif_siparis_
    # olustur, taslak_olarak_kaydet kwarg'ı).
    taslak_olarak_kaydet = forms.BooleanField(
        label="Taslak olarak kaydet", required=False)
    # İhracat (KDV %0, istisna 301): işaretliyse tüm kalemlerin KDV'si %0. Varsayılanı karşı tarafa göre ekranda JS belirler
    # (cari_meta/aday_meta "ihracat"); servis katmanı da aynı kuralı uygular (bkz. teklif_siparis.ihracat_varsayilani).
    ihracat_kdv0 = forms.BooleanField(label="İhracat (KDV %0)", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        # Cariye zaten dönüşmüş adaylar artık normal Cari akışıyla teklif alır — listeden
        # düşer (bkz. AdayMusteri.cari, core.services.aday_donustur).
        self.fields["aday_musteri"].queryset = (
            AdayMusteri.objects.filter(silindi=False, cari__isnull=True)
            .select_related("ulke").order_by("unvan"))
        # Aynı unvanlı/benzer adaylar farklı ülkelerden olabilir — akıllı-seç'te ayırt
        # edilsin diye ülke adı öne eklenir (ör. "DUBAİ AL BAWADI METALS").
        self.fields["aday_musteri"].label_from_instance = (
            lambda o: f"{o.ulke.ad} {o.unvan}" if o.ulke_id else o.unvan)
        self.fields["aday_musteri"].widget.attrs["class"] = "akilli-sec"
        K = TanimSecenegi.Kategori
        for alan, kategori in (("yukleme_sekli", K.YUKLEME_SEKLI),
                               ("odeme_kosulu", K.ODEME_KOSULU),
                               ("yukleme_tipi", K.YUKLEME_TIPI),
                               ("teslim_suresi", K.TESLIM_SURESI)):
            self.fields[alan].queryset = (
                TanimSecenegi.objects.filter(silindi=False, kategori=kategori)
                .order_by("sira", "ad"))
            self.fields[alan].label_from_instance = lambda o: o.ad
            self.fields[alan].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        if cd.get("karsi_taraf_tip") == "aday":
            if not cd.get("aday_musteri"):
                self.add_error("aday_musteri", "Aday müşteri seçin.")
            cd["cari"] = None
        else:
            if not cd.get("cari"):
                self.add_error("cari", "Cari seçin.")
            cd["aday_musteri"] = None
        return cd


class SatisProformaBaslikForm(SatisBelgeBaslikForm):
    """Satış Proforması başlığı — SatisBelgeBaslikForm'un tüm alanlarına ek olarak banka
    hesabı seçimi (yalnız Proforma'da anlamlı; PDF ve detay sayfasında gösterilir). FİNANS >
    Banka altındaki AÇIK (silindi=False) gerçek hesaplardan seçilir (core.models.BankaHesap) —
    AYARLAR > Firma Bilgileri'ndeki statik FirmaBanka DEĞİL. Queryset TÜM açık hesapları taşır —
    para birimine göre filtreleme JS ile yapılır (bkz. satis_proforma_ekle.html); sunucu tarafı
    eşleşme kontrolü servis katmanında (_banka_coz)."""

    banka_hesabi = forms.ModelChoiceField(
        label="Banka Hesabı", queryset=BankaHesap.objects.none(), required=False,
        empty_label="— banka seçilmedi —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["banka_hesabi"].queryset = (
            BankaHesap.objects.filter(silindi=False, banka__silindi=False)
            .select_related("banka").order_by("banka__ad", "ad"))
        self.fields["banka_hesabi"].label_from_instance = (
            lambda o: f"{o.banka.kisa_ad or o.banka.ad} · {o.ad} ({o.para_birimi})")
        self.fields["banka_hesabi"].widget.attrs["class"] = "akilli-sec"


class TeklifRedForm(forms.Form):
    """Satış Teklifi reddedilirken isteğe bağlı kısa açıklama — bkz. core.views.teklif_red_
    gorunum / core.services.teklif_siparis.teklif_reddet."""

    red_nedeni = forms.CharField(
        label="Red Nedeni (isteğe bağlı)", max_length=300, required=False,
        widget=forms.Textarea(attrs={"rows": 3, "autocomplete": "off"}))


class SatisTeklifKalemForm(forms.Form):
    """Satış Teklifi kalemi: stok GİZLİ alan (sayfa açılırken tüm satış ürünleriyle
    önceden dolu gelir, bkz. views.py::satis_teklif_ekle) — kullanıcı yalnız "Dahil" /
    İskonto % / Birim Fiyat'ı düzenler. MİKTAR YOK — teklifte her zaman 1 birim
    fiyatı iletilir (view sabit ``miktar=1`` gönderir)."""

    stok = forms.ModelChoiceField(
        label="Stok", queryset=Stok.objects.filter(silindi=False, satis_urunu=True),
        required=False, widget=forms.HiddenInput())
    dahil = forms.BooleanField(label="Dahil", required=False, initial=True)
    varyant = forms.CharField(required=False, widget=forms.HiddenInput(attrs={"class": "varyant-deger"}))   # E-4: Varyant sekmesi (4 soru)
    iskonto_yuzdesi = TRDecimalField(label="İskonto %", basamak=2, required=False)
    birim_fiyat = TRDecimalField(label="Birim Fiyat", basamak=4, required=False)

    def clean(self):
        cd = super().clean()
        if not cd.get("dahil"):
            return cd
        if not cd.get("stok"):
            raise forms.ValidationError("Stok bulunamadı.")
        fiyat = cd.get("birim_fiyat")
        if fiyat is None or fiyat < 0:
            self.add_error("birim_fiyat", "Birim fiyat girin.")
        iskonto = cd.get("iskonto_yuzdesi")
        if iskonto is None:
            cd["iskonto_yuzdesi"] = Decimal("0")
        elif iskonto < 0 or iskonto > 100:
            self.add_error("iskonto_yuzdesi", "İskonto 0 ile 100 arasında olmalı.")
        return cd

    def dahil_mi(self) -> bool:
        cd = getattr(self, "cleaned_data", {})
        return bool(cd.get("dahil")) and bool(cd.get("stok"))


class SatisProformaKalemForm(forms.Form):
    """Satış Proforması kalemi: SatisTeklifKalemForm ile aynı desen (stok GİZLİ, sayfa
    açılırken tüm satış ürünleriyle önceden dolu gelir) — TEK FARK: burada MİKTAR gerçek
    ve elle girilir (Teklif'in aksine "hep 1" değil — müşterinin istediği gerçek adet)."""

    stok = forms.ModelChoiceField(
        label="Stok", queryset=Stok.objects.filter(silindi=False, satis_urunu=True),
        required=False, widget=forms.HiddenInput())
    dahil = forms.BooleanField(label="Dahil", required=False, initial=False)
    varyant = forms.CharField(required=False, widget=forms.HiddenInput(attrs={"class": "varyant-deger"}))   # E-4: Varyant sekmesi (4 soru)
    miktar = TRDecimalField(label="Miktar", basamak=3, required=False)
    iskonto_yuzdesi = TRDecimalField(label="İskonto %", basamak=2, required=False)
    birim_fiyat = TRDecimalField(label="Birim Fiyat", basamak=4, required=False)

    def clean(self):
        cd = super().clean()
        if not cd.get("dahil"):
            return cd
        if not cd.get("stok"):
            raise forms.ValidationError("Stok bulunamadı.")
        miktar = cd.get("miktar")
        if miktar is None or miktar <= 0:
            self.add_error("miktar", "Miktar sıfırdan büyük olmalı.")
        fiyat = cd.get("birim_fiyat")
        if fiyat is None or fiyat < 0:
            self.add_error("birim_fiyat", "Birim fiyat girin.")
        iskonto = cd.get("iskonto_yuzdesi")
        if iskonto is None:
            cd["iskonto_yuzdesi"] = Decimal("0")
        elif iskonto < 0 or iskonto > 100:
            self.add_error("iskonto_yuzdesi", "İskonto 0 ile 100 arasında olmalı.")
        return cd

    def dahil_mi(self) -> bool:
        cd = getattr(self, "cleaned_data", {})
        return bool(cd.get("dahil")) and bool(cd.get("stok"))


# ---------------------------------------------------------------------------
# STOKLAR Faz B — Depo + Stok hareketi
# ---------------------------------------------------------------------------
class DepoForm(forms.Form):
    kod = forms.CharField(label="Kod", max_length=20,
                          widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ad = forms.CharField(label="Ad", max_length=100,
                         widget=forms.TextInput(attrs={"autocomplete": "off"}))
    fason_cari = forms.ModelChoiceField(
        label="Fasoncu (fason deposu ise)", queryset=Cari.objects.none(), required=False, empty_label="— fason deposu değil —")
    aktif = forms.BooleanField(label="Aktif (pasif depo yeni kayıtlarda seçilmez)", required=False, initial=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fason_cari"].queryset = _secilebilir_cariler(self)
        self.fields["fason_cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["fason_cari"].widget.attrs["class"] = "akilli-sec"


class StokHareketForm(forms.Form):
    depo = forms.ModelChoiceField(
        label="Depo", queryset=Depo.objects.none(), empty_label="— depo seç —")
    tur = forms.ChoiceField(label="Tür", choices=StokHareket.Tur.choices,
                            initial=StokHareket.Tur.GIRIS)
    miktar = TRDecimalField(label="Miktar", basamak=3)
    tarih = forms.DateField(
        label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    varyant = forms.CharField(required=False, widget=forms.HiddenInput)          # E-3: varyantlı kartta (JS core/_varyant_js.html)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.depo import aktif_depolar
        self.fields["depo"].queryset = aktif_depolar()
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"


class DepoTransferForm(forms.Form):
    """Aynı stoğun bir depodan diğerine transferi — bkz. core.services.depo_transfer."""

    kaynak_depo = forms.ModelChoiceField(
        label="Kaynak Depo", queryset=Depo.objects.none(), empty_label="— depo seç —")
    hedef_depo = forms.ModelChoiceField(
        label="Hedef Depo", queryset=Depo.objects.none(), empty_label="— depo seç —")
    miktar = TRDecimalField(label="Miktar", basamak=3)
    tarih = forms.DateField(
        label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    aciklama = forms.CharField(label="Açıklama", max_length=250, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    varyant = forms.CharField(required=False, widget=forms.HiddenInput)          # E-3: varyantlı kartta

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.depo import aktif_depolar
        for ad in ("kaynak_depo", "hedef_depo"):
            self.fields[ad].queryset = aktif_depolar()
            self.fields[ad].label_from_instance = lambda o: f"{o.kod}  {o.ad}"

    def clean(self):
        cd = super().clean()
        if cd.get("kaynak_depo") and cd.get("kaynak_depo") == cd.get("hedef_depo"):
            raise forms.ValidationError("Kaynak ve hedef depo aynı olamaz.")
        return cd


class SarfCikisForm(forms.Form):
    """Stoktan hesaba/yatırım projesine SARF çıkışı — bkz. core.services.hareket.
    sarf_cikis_ekle. 258 karşı hesabında yatırım projesi zorunlu, başka hesapta gizli/
    boş kalmalı (clean() zorlar)."""

    depo = forms.ModelChoiceField(
        label="Depo", queryset=Depo.objects.none(), empty_label="— depo seç —")
    miktar = TRDecimalField(label="Miktar", basamak=3)
    tarih = forms.DateField(
        label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    karsi_hesap = forms.ModelChoiceField(
        label="Karşı hesap", queryset=HesapPlani.objects.none(), empty_label="— hesap seç —")
    yatirim_projesi = forms.ModelChoiceField(
        label="Yatırım projesi", queryset=YatirimProjesi.objects.none(), required=False,
        empty_label="— proje seç —")
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    varyant = forms.CharField(required=False, widget=forms.HiddenInput)          # E-3: varyantlı kartta (JS core/_varyant_js.html)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.depo import aktif_depolar
        from core.services.hesap_plani import sarf_karsi_hesaplari
        from core.services.yatirim_projesi import aktif_projeler
        self.fields["depo"].queryset = aktif_depolar()
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["karsi_hesap"].queryset = sarf_karsi_hesaplari()
        self.fields["karsi_hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["karsi_hesap"].widget.attrs["class"] = "akilli-sec"
        self.fields["yatirim_projesi"].queryset = aktif_projeler().filter(
            durum=YatirimProjesi.Durum.DEVAM)
        self.fields["yatirim_projesi"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["yatirim_projesi"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        karsi = cd.get("karsi_hesap")
        proje = cd.get("yatirim_projesi")
        if karsi is not None:
            from core.services.hesap_plani import hesap_kodu_258_mi
            is_258 = hesap_kodu_258_mi(karsi.hesap_kodu)
            if is_258 and not proje:
                self.add_error("yatirim_projesi",
                               "258 karşı hesabı için yatırım projesi seçilmelidir.")
            if not is_258 and proje:
                self.add_error("yatirim_projesi",
                               "Yatırım projesi yalnız 258 karşı hesabı seçilince kullanılabilir.")
        return cd


class YemekTakibiFiltreForm(forms.Form):
    """Yemek Takibi liste ekranı üst filtresi: cari (opsiyonel) + tarih aralığı."""

    cari = forms.ModelChoiceField(label="Cari", queryset=Cari.objects.none(),
                                  required=False, empty_label="— tüm cariler —")
    baslangic = forms.DateField(
        label="Başlangıç", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    bitis = forms.DateField(
        label="Bitiş", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.cari import aktif_cariler
        self.fields["cari"].queryset = aktif_cariler()
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        b, s = cd.get("baslangic"), cd.get("bitis")
        if b and s and b > s:
            raise forms.ValidationError("Başlangıç, bitişten sonra olamaz.")
        return cd


class YemekSayimForm(forms.Form):
    """Yemek Takibi günlük kayıt ekle/düzenle. TR büyük harf gerekmiyor (sayısal kayıt)."""

    cari = forms.ModelChoiceField(label="Cari (Yemek Firması)", queryset=Cari.objects.none(),
                                  empty_label="— cari seç —")
    tarih = forms.DateField(
        label="Tarih", initial=tr_bugun,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    kisi_sayisi = forms.IntegerField(
        label="Kişi Sayısı", min_value=0,
        widget=forms.NumberInput(attrs={"autocomplete": "off", "inputmode": "numeric"}))
    birim_fiyat = TRDecimalField(label="Kişi Başı Ücret", basamak=2)
    notlar = forms.CharField(label="Notlar", max_length=200, required=False,
                             widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"


class PersonelForm(forms.Form):
    """İNSAN KAYNAKLARI > Personel Kartı ekle/düzenle. Büyük harf, telefon kanonikleştirme ve
    TC benzersizliği serviste (core.services.personel) zorlanır; burada yalnız kibar hata için
    TC algoritması + alan uzunlukları var."""

    ad = forms.CharField(label="Ad", max_length=100,
                         widget=forms.TextInput(attrs={"autocomplete": "off"}))
    soyad = forms.CharField(label="Soyad", max_length=100,
                            widget=forms.TextInput(attrs={"autocomplete": "off"}))
    tc_kimlik_no = forms.CharField(
        label="TC Kimlik No", max_length=11, required=False, validators=[tc_dogrula],
        widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "numeric"}))
    dogum_tarihi = forms.DateField(
        label="Doğum Tarihi", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    kan_grubu = forms.ChoiceField(
        label="Kan Grubu", required=False,
        choices=[("", "— seçin —")] + list(Personel.KAN_GRUPLARI))
    telefon = forms.CharField(
        label="Telefon", max_length=20, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "tel"}))
    eposta = forms.EmailField(
        label="E-posta", required=False,
        widget=forms.EmailInput(attrs={"autocomplete": "off"}))
    adres = forms.CharField(label="Adres", required=False,
                            widget=forms.Textarea(attrs={"rows": 3}))
    acil_durum_kisi = forms.CharField(
        label="Acil Durumda Aranacak Kişi", max_length=120, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    acil_durum_telefon = forms.CharField(
        label="Acil Durum Telefonu", max_length=20, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "tel"}))
    dogum_yeri = forms.CharField(label="Doğum Yeri", max_length=80, required=False,
                                 widget=forms.TextInput(attrs={"autocomplete": "off"}))
    baba_adi = forms.CharField(label="Baba Adı", max_length=80, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ana_adi = forms.CharField(label="Ana Adı", max_length=80, required=False,
                              widget=forms.TextInput(attrs={"autocomplete": "off"}))
    cinsiyet = forms.ChoiceField(label="Cinsiyet", required=False, choices=[("", "—")] + list(Personel.CINSIYETLER))
    medeni_durum = forms.ChoiceField(label="Medeni Durum", required=False, choices=[("", "—")] + list(Personel.MEDENI_DURUMLAR))
    cocuk_sayisi = forms.IntegerField(label="Çocuk Sayısı", required=False, min_value=0, max_value=30)
    ogrenim_durumu = forms.ChoiceField(label="Öğrenim Durumu", required=False, choices=[("", "—")] + list(Personel.OGRENIM_DURUMLARI))
    uyruk = forms.CharField(label="Uyruk", max_length=60, required=False, initial="T.C.",
                            widget=forms.TextInput(attrs={"autocomplete": "off"}))
    meslek_kodu = forms.CharField(label="Meslek Kodu", max_length=12, required=False,
                                  widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "decimal", "placeholder": "örn. 7212.01"}),
                                  help_text="SGK işe giriş bildirgesinde yazılacak meslek (ISCO) kodu.")
    meslek_adi = forms.CharField(label="Meslek Adı", max_length=200, required=False,
                                 widget=forms.TextInput(attrs={"autocomplete": "off"}))
    emekli_sgdp = forms.BooleanField(label="Emekli (SGDP — sosyal güvenlik destek primi)", required=False)
    acil_durum_kisi_2 = forms.CharField(
        label="2. Acil Durumda Aranacak Kişi", max_length=120, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    acil_durum_telefon_2 = forms.CharField(
        label="2. Acil Durum Telefonu", max_length=20, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "tel"}))
    departman = forms.CharField(
        label="Departman", max_length=80, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "list": "dl-departman"}))
    gorev = forms.CharField(
        label="Görev", max_length=80, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "list": "dl-gorev"}))
    ise_giris_tarihi = forms.DateField(
        label="İşe Giriş Tarihi", initial=tr_bugun,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    isten_cikis_tarihi = forms.DateField(
        label="İşten Çıkış Tarihi", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    cikis_nedeni = forms.CharField(
        label="Çıkış Nedeni", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    notlar = forms.CharField(label="Notlar", required=False,
                             widget=forms.Textarea(attrs={"rows": 3}))
    # Yalnız İzinler ekranına yetkisi olan kullanıcıya gösterilir (izin_alani=True).
    izin_onceki_kullanilan = TRDecimalField(
        label="Sisteme geçmeden önce kullanılan yıllık izin (gün)", basamak=1, required=False)
    # Banka bilgileri (yalnız personel kartı yetkisi; listede ve mesai/atölye ekranlarında yok)
    iban = forms.CharField(label="IBAN", max_length=40, required=False, validators=[iban_dogrula],
                           widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "TR12 3456 7890 1234 5678 9012 34",
                                                         "class": "mono", "spellcheck": "false"}))
    banka_adi = forms.CharField(label="Banka adı", max_length=80, required=False,
                                widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "IBAN girilince önerilir"}))
    hesap_sahibi = forms.CharField(label="Hesap sahibi", max_length=120, required=False,
                                   widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "boşsa personelin adı soyadı"}))

    def __init__(self, *args, izin_alani=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not izin_alani:
            del self.fields["izin_onceki_kullanilan"]


class PersonelIzinForm(forms.Form):
    """İNSAN KAYNAKLARI > İzin ekle/düzenle. Gün boş bırakılırsa sunucu Pazar günleri VE
    resmî tatiller hariç takvim gününü hesaplar. Düzenlemede personel değiştirilemez."""

    personel = forms.ModelChoiceField(
        label="Personel", queryset=Personel.objects.none(), empty_label="— personel seç —")
    tur = forms.ChoiceField(label="İzin Türü", choices=PersonelIzin.Tur.choices,
                            initial=PersonelIzin.Tur.YILLIK)
    baslangic = forms.DateField(
        label="Başlangıç", initial=tr_bugun,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    bitis = forms.DateField(
        label="Bitiş", initial=tr_bugun,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    gun = TRDecimalField(label="Gün Sayısı", basamak=1, required=False)
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    # Saatlik izin: tek gün (tarih = başlangıç), saat aralığı; süre ekranda otomatik (JS) ve serviste hesaplanır.
    sure_turu = forms.ChoiceField(label="Süre", choices=(("GUN", "Tam gün"), ("SAAT", "Saatlik")), initial="GUN", required=False,
                                  widget=forms.RadioSelect)                                 # boş = tam gün (eski formlar/çağrılar)
    baslangic_saati = forms.TimeField(label="Başlangıç saati", required=False, input_formats=["%H:%M", "%H:%M:%S"],
                                      widget=forms.TimeInput(attrs={"type": "time", "step": "60"}, format="%H:%M"))
    bitis_saati = forms.TimeField(label="Bitiş saati", required=False, input_formats=["%H:%M", "%H:%M:%S"],
                                  widget=forms.TimeInput(attrs={"type": "time", "step": "60"}, format="%H:%M"))

    def clean(self):
        cd = super().clean()
        if cd.get("sure_turu") == "SAAT":
            if cd.get("baslangic"):
                cd["bitis"] = cd["baslangic"]
                self.errors.pop("bitis", None)
            if not cd.get("baslangic_saati") or not cd.get("bitis_saati"):
                self.add_error(None, "Saatlik izinde başlangıç ve bitiş saati zorunlu.")
            elif cd["bitis_saati"] <= cd["baslangic_saati"]:
                self.add_error("bitis_saati", "Bitiş saati başlangıç saatinden sonra olmalı.")
        return cd

    @property
    def saatlik(self) -> bool:
        return self.cleaned_data.get("sure_turu") == "SAAT"

    def __init__(self, *args, personel_sabit=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bitis"].required = False                       # saatlikte tarih = başlangıç; tam günde servis zorunlu kılar
        if personel_sabit:
            del self.fields["personel"]
        else:
            from core.services.personel import aktif_personeller
            bugun = tr_bugun()
            self.fields["personel"].queryset = aktif_personeller()
            self.fields["personel"].label_from_instance = lambda p: (
                p.ad_soyad + (" (ayrıldı)" if p.isten_cikis_tarihi
                              and p.isten_cikis_tarihi < bugun else ""))
            self.fields["personel"].widget.attrs["class"] = "akilli-sec"


class IkAyariForm(forms.Form):
    gunluk_calisma_saati = TRDecimalField(label="Günlük çalışma süresi (saat)", basamak=2)


class IseGirisKaydiForm(forms.Form):
    """Personel kartı > İşe Giriş: sözleşme parametreleri (evrak basımında yer tutucu olarak kullanılır). Kurallar serviste (core.services.ise_giris)."""
    calisma_sekli = forms.ChoiceField(label="Çalışma şekli", required=False, choices=IseGirisKaydi.CalismaSekli.choices,
                                      initial=IseGirisKaydi.CalismaSekli.TAM,
                                      help_text="Muhasebe formu (SGK 4/A) için. Kısmi süreliyse aşağıdaki «Haftalık çalışma saati»ni bu personel için yazın.")
    deneme_suresi_ay = forms.IntegerField(label="Deneme süresi (ay)", required=False, min_value=0, max_value=4,
                                          help_text="Yasal üst sınır 2 ay (toplu iş sözleşmesiyle 4 ay).")
    haftalik_calisma_saati = TRDecimalField(label="Haftalık çalışma saati", basamak=1, required=False,
                                            help_text="En çok 45; fazla çalışma muvafakatnamesiyle ayrıca yazılır.")
    calisma_gunleri = forms.CharField(label="Çalışma günleri", max_length=80, required=False,
                                      widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Pazartesi – Cuma"}))
    calisma_saatleri = forms.CharField(label="Günlük çalışma saatleri", required=False, widget=forms.Textarea(attrs={"rows": 4}))
    ucret_odeme = forms.CharField(label="Ücret ödeme şekli / günü", max_length=120, required=False,
                                  widget=forms.TextInput(attrs={"autocomplete": "off"}))
    notlar = forms.CharField(label="Not", required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, varsayilan=None, **kwargs):
        """``varsayilan`` = firma varsayılanları (IkAyari): boş bırakılan alanda hangi değerin kullanılacağı ipucu (placeholder) olarak gösterilir."""
        super().__init__(*args, **kwargs)
        if varsayilan is not None:
            self.fields["deneme_suresi_ay"].widget.attrs["placeholder"] = f"Varsayılan: {varsayilan.sozlesme_deneme_suresi_ay}"
            self.fields["haftalik_calisma_saati"].widget.attrs["placeholder"] = f"Varsayılan: {varsayilan.sozlesme_haftalik_saat:g}"
            self.fields["calisma_gunleri"].widget.attrs["placeholder"] = f"Varsayılan: {varsayilan.sozlesme_calisma_gunleri}"
            self.fields["calisma_saatleri"].widget.attrs["placeholder"] = "Boşsa firma varsayılan çalışma saatleri kullanılır (Ayarlar > Belge Şablonları)"
            self.fields["ucret_odeme"].widget.attrs["placeholder"] = f"Varsayılan: {varsayilan.sozlesme_ucret_odeme}"


class SozlesmeVarsayilanForm(forms.Form):
    """AYARLAR > Belge Şablonları: firma geneli VARSAYILAN sözleşme çalışma düzeni (kişiye özel değeri olmayan herkes için). Kurallar serviste."""
    sozlesme_deneme_suresi_ay = forms.IntegerField(label="Deneme süresi (ay)", required=False, min_value=0, max_value=4,
                                                   help_text="Yasal üst sınır 2 ay (toplu iş sözleşmesiyle 4 ay).")
    sozlesme_haftalik_saat = TRDecimalField(label="Haftalık çalışma saati", basamak=1, required=False, help_text="En çok 45.")
    sozlesme_calisma_gunleri = forms.CharField(label="Çalışma günleri", max_length=80, required=False,
                                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    sozlesme_calisma_saatleri = forms.CharField(label="Günlük çalışma saatleri", required=False,
                                                widget=forms.Textarea(attrs={"rows": 16}),
                                                help_text="Her satır sözleşmede ayrı satır olarak basılır (gün başlıkları, çalışma ve mola aralıkları).")
    sozlesme_ucret_odeme = forms.CharField(label="Ücret ödeme şekli / günü", max_length=120, required=False,
                                           widget=forms.TextInput(attrs={"autocomplete": "off"}))


class BelgeSablonuForm(forms.Form):
    """AYARLAR > Belge Şablonları (ekle/düzenle): başlık (belge adı), belge türü (Özlük Belgeleri türleri), sıra, aktif, imza düzeni + notu, metin.
    Yer tutucu denetimi serviste (core.services.belge_sablon)."""
    baslik = forms.CharField(label="Ad (belge başlığı)", max_length=200, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    tur = forms.ChoiceField(label="Belge türü (özlüğe kaydedilirken)", choices=PersonelBelge.Tur.choices, initial=PersonelBelge.Tur.DIGER)
    sira = forms.IntegerField(label="Sıra", min_value=0, max_value=32000, required=False,
                              help_text="Boşsa en sona eklenir. İş sözleşmesi sıra ne olursa olsun pakette her zaman ilk sıradadır.")
    aktif = forms.BooleanField(label="Aktif (evrak paketine ve «Şablondan üret» listesine dahil)", required=False, initial=True)
    imza = forms.ChoiceField(label="İmza düzeni", choices=BelgeSablonu.Imza.choices, initial=BelgeSablonu.Imza.ISCI)
    imza_notu = forms.CharField(label="İmza notu", max_length=200, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}),
                                help_text="İşçi imza kutusunda basılan beyan (örn. «Metni okudum, bir nüshasını teslim aldım.»). "
                                          "«İki taraf» düzeninde kısa bir «Sol / Sağ» yazarsanız (örn. «Teslim eden / Teslim alan») iki kutunun "
                                          "başlığı olur, beyan basılmaz.")
    metin = forms.CharField(label="Metin", widget=forms.Textarea(attrs={"rows": 24, "style": "font-family:inherit;line-height:1.45"}))


class PersonelBelgeForm(forms.Form):
    """İNSAN KAYNAKLARI > Özlük Belgesi ekle/düzenle. Dosya yalnız EKLEMEDE seçilir (belge
    düzenlemede dosya değişmez; yenileme = aynı türden yeni kayıt). Dosya içerik doğrulaması
    serviste (core.services.personel_belge)."""

    personel = forms.ModelChoiceField(
        label="Personel", queryset=Personel.objects.none(), empty_label="— personel seç —")
    tur = forms.ChoiceField(label="Belge Türü", choices=PersonelBelge.Tur.choices)
    aciklama = forms.CharField(label="Açıklama", max_length=200, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off"}))
    bitis_tarihi = forms.DateField(
        label="Geçerlilik Bitiş Tarihi", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    dosya = forms.FileField(
        label="Dosya (PDF veya resim, en fazla 15 MB)",
        widget=forms.ClearableFileInput(attrs={"accept": "image/*,application/pdf"}))

    def __init__(self, *args, personel_sabit=False, dosya_alani=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not dosya_alani:
            del self.fields["dosya"]
        if personel_sabit:
            del self.fields["personel"]
        else:
            from core.services.personel import aktif_personeller
            bugun = tr_bugun()
            self.fields["personel"].queryset = aktif_personeller()
            self.fields["personel"].label_from_instance = lambda p: (
                p.ad_soyad + (" (ayrıldı)" if p.isten_cikis_tarihi
                              and p.isten_cikis_tarihi < bugun else ""))
            self.fields["personel"].widget.attrs["class"] = "akilli-sec"


class PersonelFotoForm(forms.Form):
    dosya = forms.FileField(
        label="Fotoğraf", widget=forms.ClearableFileInput(attrs={"accept": "image/*"}))


class PersonelUcretForm(forms.Form):
    """İNSAN KAYNAKLARI > Personel Ücreti ekle/düzenle. tip=Asgari Ücret iken tutar alanı JS ile
    gizlenir; tip=Net Ücret iken zorunlu (serviste de zorlanır). Düzenlemede personel değişmez."""

    personel = forms.ModelChoiceField(
        label="Personel", queryset=Personel.objects.none(), empty_label="— personel seç —")
    gecerlilik_baslangic = forms.DateField(
        label="Geçerlilik Başlangıcı", initial=tr_bugun,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    tip = forms.ChoiceField(label="Tip", choices=PersonelUcret.Tip.choices,
                            initial=PersonelUcret.Tip.ASGARI, widget=forms.RadioSelect)
    net_tutar = TRDecimalField(label="Net Tutar (TL)", basamak=2, required=False)
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "ör. 2027 zammı"}))

    def __init__(self, *args, personel_sabit=False, **kwargs):
        super().__init__(*args, **kwargs)
        if personel_sabit:
            del self.fields["personel"]
        else:
            from core.services.personel import aktif_personeller
            bugun = tr_bugun()
            self.fields["personel"].queryset = aktif_personeller()
            self.fields["personel"].label_from_instance = lambda p: (
                p.ad_soyad + (" (ayrıldı)" if p.isten_cikis_tarihi
                              and p.isten_cikis_tarihi < bugun else ""))
            self.fields["personel"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        if cd.get("tip") == PersonelUcret.Tip.NET and cd.get("net_tutar") is None:
            self.add_error("net_tutar", "Net ücret tipinde tutar zorunlu.")
        return cd


class ResmiTatilForm(forms.Form):
    """İNSAN KAYNAKLARI > Resmî Tatil ekle/düzenle. Ad TR büyük harf + tarih benzersizliği
    serviste (core.services.resmi_tatil) zorlanır."""

    tarih = forms.DateField(
        label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    ad = forms.CharField(
        label="Ad", max_length=100,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "ör. Cumhuriyet Bayramı"}))


class GirisForm(AuthenticationForm):
    """Standart giriş formu + "Beni hatırla" (bkz. core.views.GirisView). İşaretlenmezse
    davranış hiç değişmez — yalnız işaretlenince oturum 30 gün sürer."""

    beni_hatirla = forms.BooleanField(label="Beni hatırla (30 gün)", required=False)

    def clean_username(self):
        ad = self.cleaned_data.get("username") or ""
        # E-posta ile giriş büyük/küçük harfe takılmasın (giriş adı küçük harfle saklanır); birebir eşleşen hesap varsa dokunulmaz.
        if "@" in ad and not User.objects.filter(username=ad).exists():
            ad = ad.lower()
        return ad


_TR = ZoneInfo("Europe/Istanbul")


class TRDateTimeField(forms.DateTimeField):
    """Girilen (naive görünümlü) saat HER ZAMAN TR yerel saati olarak yorumlanır. Django'nun
    kendi to_python'ı USE_TZ=True iken zaten (yanlış biçimde) UTC tzinfo iliştirdiği için
    is_naive() burada hep False döner — bu yüzden koşulsuz replace(tzinfo=_TR) yapılır."""

    widget = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")

    def to_python(self, value):
        dt = super().to_python(value)
        if dt is not None:
            dt = dt.replace(tzinfo=_TR)
        return dt


class MesaiHesapOlusturForm(forms.Form):
    """İNSAN KAYNAKLARI > Personel kartından mesai hesabı oluştur. Şifre gücü serviste
    (core.services.mesai_hesap) doğrulanır."""

    kullanici_adi = forms.CharField(
        label="Kullanıcı Adı", max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))
    sifre = forms.CharField(
        label="Şifre", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))


class MesaiSifreForm(forms.Form):
    """İNSAN KAYNAKLARI > Mesai hesabının şifresini sıfırla."""

    sifre = forms.CharField(
        label="Yeni Şifre", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))


class SifreDegistirForm(forms.Form):
    """Atölye / Mesaim › 🔑 Şifre: personelin kendi şifresi (kurallar serviste: core.services.mesai_hesap.sifre_degistir)."""

    mevcut = forms.CharField(label="Mevcut şifre", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    yeni = forms.CharField(label="Yeni şifre", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    yeni_tekrar = forms.CharField(label="Yeni şifre (tekrar)", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))


class MesaiOtomatikAyarForm(forms.Form):
    """AYARLAR > Mesai Ayarları — fabrika kısıtı + otomatik mesai kapatma eşikleri (bkz. core.services.mesai_otomatik)."""
    acik = forms.BooleanField(label="Fabrika kısıtı + otomatik kapatma açık", required=False)
    tolerans_dk = forms.IntegerField(label="Fabrika dışı tolerans (dk)", min_value=0, max_value=60)
    heartbeat_sn = forms.IntegerField(label="Heartbeat aralığı (sn)", min_value=30, max_value=600)
    gece_saati = forms.TimeField(label="Gece kapanış saati (TR)", input_formats=["%H:%M", "%H:%M:%S"])


class MesaiIzinliAgForm(forms.Form):
    """AYARLAR > Mesai Ayarları — izinli IP/CIDR ekle. Geçerlilik/benzersizlik serviste
    (core.services.mesai_ag) doğrulanır."""

    cidr = forms.CharField(
        label="IP / CIDR", max_length=43, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    aciklama = forms.CharField(
        label="Açıklama", max_length=100, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}))


class MesaiDuzeltForm(forms.Form):
    """İNSAN KAYNAKLARI > Mesai kaydı ekle/düzenle (yönetici). Zamanlar TR yerel saatiyle
    girilir (bkz. TRDateTimeField). Düzeltme notu zorunlu — kaynak "Yönetici" işaretlenir."""

    personel = forms.ModelChoiceField(
        label="Personel", queryset=Personel.objects.none(), empty_label="— personel seç —")
    giris_zamani = TRDateTimeField(label="Giriş Zamanı")
    cikis_zamani = TRDateTimeField(label="Çıkış Zamanı", required=False)
    duzeltme_notu = forms.CharField(
        label="Düzeltme Notu", max_length=300,
        widget=forms.Textarea(attrs={"rows": 2, "autocomplete": "off"}))

    def __init__(self, *args, personel_sabit=False, **kwargs):
        super().__init__(*args, **kwargs)
        if personel_sabit:
            del self.fields["personel"]
        else:
            from core.services.personel import aktif_personeller
            self.fields["personel"].queryset = aktif_personeller()
            self.fields["personel"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        giris, cikis = cd.get("giris_zamani"), cd.get("cikis_zamani")
        if giris and cikis and cikis < giris:
            self.add_error("cikis_zamani", "Çıkış zamanı girişten önce olamaz.")
        return cd


class DovizIslemForm(forms.Form):
    """Döviz Alış / Satış: TL banka/kasa ↔ döviz banka/kasa (bkz. core.services.doviz_islem).
    Kaynak/hedef "banka:<id>" / "kasa:<id>" değeriyle seçilir; yön (alış/satış) para birimlerinden çıkar."""
    kaynak = forms.ChoiceField(label="Kaynak hesap")
    hedef = forms.ChoiceField(label="Hedef hesap")
    doviz_tutari = TRDecimalField(label="Döviz tutarı", basamak=2)
    kur = TRDecimalField(label="Kur (TL)", basamak=6, required=False)
    tarih = forms.DateField(
        label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Boş bırakılırsa otomatik"}))
    masraf_hesap_1 = forms.ModelChoiceField(
        label="Kambiyo vergisi / masraf hesabı", queryset=HesapPlani.objects.none(),
        to_field_name="hesap_kodu", empty_label="— masraf yok —", required=False)
    masraf_tutar_1 = TRDecimalField(label="Tutar (TL)", basamak=2, required=False)
    masraf_hesap_2 = forms.ModelChoiceField(
        label="2. masraf hesabı", queryset=HesapPlani.objects.none(),
        to_field_name="hesap_kodu", empty_label="— masraf yok —", required=False)
    masraf_tutar_2 = TRDecimalField(label="Tutar (TL)", basamak=2, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.hesap_plani import yaprak_hesaplar
        secenekler = [("", "— hesap seç —")]
        self.pb = {}
        for h in BankaHesap.objects.filter(silindi=False).select_related("banka").order_by("banka__ad", "ad"):
            secenekler.append((f"banka:{h.pk}", f"Banka · {h.banka.ad} - {h.ad} ({h.para_birimi})"))
            self.pb[f"banka:{h.pk}"] = h.para_birimi
        for k in Kasa.objects.filter(silindi=False).order_by("ad"):
            secenekler.append((f"kasa:{k.pk}", f"Kasa · {k.ad} ({k.para_birimi})"))
            self.pb[f"kasa:{k.pk}"] = k.para_birimi
        for ad in ("kaynak", "hedef"):
            self.fields[ad].choices = secenekler
        for ad in ("masraf_hesap_1", "masraf_hesap_2"):
            self.fields[ad].queryset = yaprak_hesaplar()
            self.fields[ad].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
            self.fields[ad].widget.attrs["class"] = "akilli-sec"
        self.fields["kur"].widget.attrs.update({"class": "kur-girdi", "autocomplete": "off"})

    def clean(self):
        cd = super().clean()
        if cd.get("kaynak") and cd.get("kaynak") == cd.get("hedef"):
            self.add_error("hedef", "Kaynak ve hedef aynı hesap olamaz.")
        for i in ("1", "2"):
            if cd.get(f"masraf_tutar_{i}") and not cd.get(f"masraf_hesap_{i}"):
                self.add_error(f"masraf_hesap_{i}", "Masraf tutarı için hesap seçilmelidir.")
        return cd


class CariVirmanForm(forms.Form):
    """Cari virman: tarih, tutar (TL), yön, karşı cari (tüm cariler), (döviz carilerde) hangi dövize sayılacağı, açıklama."""
    tarih = forms.DateField(label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                            initial=tr_bugun)
    tutar = TRDecimalField(label="Tutar (TL; kur girilirse DÖVİZ)", basamak=2)
    kur = TRDecimalField(label="Kur (opsiyonel)", basamak=6, required=False,
                         help_text="Yalnız döviz carilerde. Boşsa tutar TL'dir ve tarihin TCMB alış kuru kullanılır. Doluysa tutar DÖVİZ "
                                   "cinsindendir: TL = tutar × kur; iki tarafta aynı döviz ve TL yazılır (kur farkı doğmaz).")
    yon = forms.ChoiceField(label="Yön", choices=[], widget=forms.RadioSelect)
    karsi_cari = forms.ModelChoiceField(label="Karşı cari", queryset=Cari.objects.none(), required=False, empty_label="— cari seç —")
    karsi_hesap = forms.ModelChoiceField(
        label="veya Karşı HESAP (gider · gelir 64x/67x · 602.01 · 258)", queryset=HesapPlani.objects.none(), required=False,
        to_field_name="hesap_kodu", empty_label="— hesap seç —")
    yatirim_projesi = forms.ModelChoiceField(label="Yatırım projesi (yalnız 258 için)", queryset=YatirimProjesi.objects.none(),
                                             required=False, empty_label="— proje —")
    sayilan_pb = forms.ChoiceField(
        label="Döviz carilerde hangi dövize sayılsın", required=False, choices=[],
        help_text="Taraflardan biri döviz carisiyse TL tutar, işlem günü TCMB alış kuruyla seçilen dövize çevrilir (TL aynı). "
                  "Boş = carinin ana para birimi; 'TL (çevirme)' = TL havuzu.")
    # KUR FARKI (yalnız karşı hesap 646/656): fark hangi DÖVİZ havuzunun TL karşılığına ait — seçilirse cari satırı o havuza döviz 0 / yalnız TL
    # yazılır (döviz bakiyesi değişmez, TRY havuzu etkilenmez). Boş = eski davranış (TL satırı). Seçenekler carinin döviz havuzlarıdır.
    kur_farki_pb = forms.ChoiceField(
        label="Kur farkı hangi döviz havuzuna ait", required=False, choices=[("", "— yok (TL satırı) —")],
        help_text="Yalnız karşı hesap 646 / 656 iken. Seçilen havuzun döviz bakiyesi değişmez; yalnız TL karşılığı kapanır, TL (TRY) havuzu etkilenmez.")
    aciklama = forms.CharField(label="Açıklama", max_length=200, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Boş bırakılırsa otomatik"}))

    def __init__(self, *args, cari=None, **kwargs):
        super().__init__(*args, **kwargs)
        from core.sayi import format_tr
        from core.services.cari_virman import YONLER, kur_farki_havuzlari
        self.kur_farki_havuzlari = kur_farki_havuzlari(cari) if cari is not None else []

        def _etiket(h):
            v = h["tl"]
            return (f"{h['pb']} havuzu — döviz {format_tr(abs(h['doviz']), 2)} · TL {format_tr(abs(v), 2)} "
                    f"{'B' if v > 0 else ('A' if v < 0 else '')}").strip()
        self.fields["kur_farki_pb"].choices = [("", "— yok (TL satırı) —")] + [(h["pb"], _etiket(h)) for h in self.kur_farki_havuzlari]
        from core.services.doviz_cari import SECENEKLER
        self.fields["yon"].choices = list(YONLER)
        self.fields["sayilan_pb"].choices = SECENEKLER
        qs = _secilebilir_cariler(self).exclude(muhasebe_kodu="").order_by("unvan")
        if cari is not None:
            qs = qs.exclude(pk=cari.pk)
        self.fields["karsi_cari"].queryset = qs
        self.fields["karsi_cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["karsi_cari"].widget.attrs["class"] = "akilli-sec"
        from core.services.cari_kesinti import kesinti_hesap_kumesi
        from core.services.yatirim_projesi import aktif_projeler
        self.fields["karsi_hesap"].queryset = kesinti_hesap_kumesi().order_by("hesap_kodu")
        self.fields["karsi_hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["karsi_hesap"].widget.attrs["class"] = "akilli-sec"
        self.fields["yatirim_projesi"].queryset = aktif_projeler().filter(durum=YatirimProjesi.Durum.DEVAM)
        self.fields["yatirim_projesi"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["yatirim_projesi"].widget.attrs["class"] = "akilli-sec"
        if not self.is_bound and "yon" not in (self.initial or {}):
            self.initial["yon"] = "alacak"

    def clean(self):
        from core.services.hesap_plani import hesap_kodu_258_mi
        cd = super().clean()
        cari, hesap, proje = cd.get("karsi_cari"), cd.get("karsi_hesap"), cd.get("yatirim_projesi")
        if bool(cari) == bool(hesap):
            raise forms.ValidationError("Karşı tarafı cari VEYA hesap olarak seçin (yalnız biri).")
        if hesap is not None:
            if hesap_kodu_258_mi(hesap.hesap_kodu) and not proje:
                self.add_error("yatirim_projesi", "258 hesabı için yatırım projesi seçilmelidir.")
            elif not hesap_kodu_258_mi(hesap.hesap_kodu) and proje:
                self.add_error("yatirim_projesi", "Yatırım projesi yalnız 258 hesabında seçilebilir.")
        elif proje:
            self.add_error("yatirim_projesi", "Yatırım projesi yalnız karşı HESAP 258 iken seçilebilir.")
        from core.services.cari_virman import kur_farki_hesabi_mi
        if cd.get("kur_farki_pb") and not (hesap is not None and kur_farki_hesabi_mi(hesap.hesap_kodu)):
            cd["kur_farki_pb"] = ""                      # alan yalnız 646/656'da görünür; gizliyken kalan varsayılan değer yok sayılır
        return cd


class CariKesintiForm(forms.Form):
    """Cari kartından Kesinti / Masraf hareketi: tarih, tutar, gider hesabı (varsayılan 770.03), açıklama."""
    tarih = forms.DateField(
        label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=tr_bugun)
    tutar = TRDecimalField(label="Tutar", basamak=2)
    yon = forms.ChoiceField(label="Yön", required=False, initial="kapat", choices=[])
    # Yalnız döviz carilerinde (ekranda): cari satırının para birimi + kur (döviz seçilince; boşsa TCMB).
    para_birimi = forms.ChoiceField(label="Para birimi", required=False, initial="TRY",
                                    choices=[("TRY", "TRY (TL)"), ("USD", "USD"), ("EUR", "EUR"), ("GBP", "GBP")])
    kur = TRDecimalField(label="Kur (TL)", basamak=6, required=False)
    sayilan_pb = forms.ChoiceField(
        label="TL tutar hangi dövize sayılsın (ortak ödedi + TRY)", required=False, choices=[],
        help_text="Para birimi TRY seçiliyken, 'ortak ödedi' (karşı cari) hareketinde döviz carisinin borcundan düşülecek döviz: ödeme günü "
                  "TCMB alış kuruyla çevrilir (TL tutar aynı). Boş = carinin ana para birimi; 'TL (çevirme)' = TL havuzu.")
    gider = forms.ModelChoiceField(
        label="Hesap (gider · 258 yatırım · gelir 64x/67x · 602.01)", queryset=HesapPlani.objects.none(),
        to_field_name="hesap_kodu", empty_label=None)
    yatirim_projesi = forms.ModelChoiceField(
        label="Yatırım projesi", queryset=YatirimProjesi.objects.none(), required=False,
        empty_label="— proje (yalnız 258 için) —")
    karsi_cari = forms.ModelChoiceField(
        label="Karşı cari — ortak ödediyse (opsiyonel)", queryset=Cari.objects.none(), required=False,
        empty_label="— yok (hesap seçilir) —")
    aciklama = forms.CharField(
        label="Açıklama", max_length=200, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Boş bırakılırsa otomatik"}))

    def __init__(self, *args, ortak_secenegi=True, doviz_secenegi=False, **kwargs):
        super().__init__(*args, **kwargs)
        if ortak_secenegi:                                    # 500.xx ortak carisinde yön seçimi yok (eski kural)
            from core.services.cari_kesinti import YON_SECENEKLERI
            self.fields["yon"].choices = YON_SECENEKLERI
        else:
            del self.fields["yon"]
        if not doviz_secenegi:
            del self.fields["para_birimi"], self.fields["kur"], self.fields["sayilan_pb"]
        else:
            from core.services.doviz_cari import SECENEKLER
            self.fields["sayilan_pb"].choices = SECENEKLER
        from core.services.cari_kesinti import VARSAYILAN_GIDER, kesinti_hesap_kumesi, ortak_cariler
        if ortak_secenegi:
            self.fields["karsi_cari"].queryset = ortak_cariler()
            self.fields["karsi_cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
            self.fields["karsi_cari"].widget.attrs["class"] = "akilli-sec"
        else:
            del self.fields["karsi_cari"]
        from core.services.yatirim_projesi import aktif_projeler
        self.fields["gider"].queryset = kesinti_hesap_kumesi().order_by("hesap_kodu")
        self.fields["gider"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["gider"].widget.attrs["class"] = "akilli-sec"
        self.fields["yatirim_projesi"].queryset = aktif_projeler().filter(durum=YatirimProjesi.Durum.DEVAM)
        self.fields["yatirim_projesi"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["yatirim_projesi"].widget.attrs["class"] = "akilli-sec"
        if not self.is_bound and "gider" not in (self.initial or {}):
            self.initial["gider"] = VARSAYILAN_GIDER

    def clean(self):
        from core.services.hesap_plani import hesap_kodu_258_mi
        cd = super().clean()
        gider, proje = cd.get("gider"), cd.get("yatirim_projesi")
        if cd.get("karsi_cari") is not None:          # ortak ödedi: gider/proje kullanılmaz
            cd["gider"], cd["yatirim_projesi"] = None, None
            self.errors.pop("gider", None)
            self.errors.pop("yatirim_projesi", None)
            return cd
        if gider is not None:
            if hesap_kodu_258_mi(gider.hesap_kodu) and not proje:
                self.add_error("yatirim_projesi", "258 hesabı için yatırım projesi seçilmelidir.")
            elif not hesap_kodu_258_mi(gider.hesap_kodu) and proje:
                self.add_error("yatirim_projesi", "Yatırım projesi yalnız 258 hesabında seçilebilir.")
        return cd


class PersonelBordroForm(forms.Form):
    """Aylık bordro başlığı: dönem + tahakkuk tarihi (ay sonu) + açıklama + PDF eki."""
    yil = forms.IntegerField(label="Dönem yılı", min_value=2000, max_value=2100)
    ay = forms.TypedChoiceField(label="Dönem ayı", coerce=int, choices=[
        (i, a.capitalize()) for i, a in enumerate(
            ["", "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]) if i])
    tahakkuk_tarihi = forms.DateField(
        label="Tahakkuk tarihi (ay sonu)", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    aciklama = forms.CharField(label="Açıklama", max_length=200, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Ops. (fiş açıklamasına eklenir)"}))
    dosya = forms.FileField(label="Bordro PDF", required=False, widget=forms.ClearableFileInput(attrs={"accept": "application/pdf,.pdf"}))
    dosyayi_kaldir = forms.BooleanField(label="Mevcut PDF'i kaldır", required=False)


class PersonelBordroSatirForm(forms.Form):
    """Bordro satırı: personel carisi (seç) VEYA yeni personel (ad soyad) + gider hesabı + tutarlar. Tamamen boş satır yok sayılır."""
    cari = forms.ModelChoiceField(label="Personel (335)", queryset=Cari.objects.none(), required=False, empty_label="— personel seç —")
    yeni_ad = forms.CharField(label="veya yeni personel (ad soyad)", max_length=150, required=False)
    ad_soyad = forms.CharField(label="ad soyad (cari yok — yalnız net 0)", max_length=150, required=False)
    gider_hesap = forms.ModelChoiceField(
        label="Gider hesabı", queryset=HesapPlani.objects.none(), required=False, to_field_name="hesap_kodu", empty_label=None)
    brut = TRDecimalField(label="Brüt", basamak=2, required=False)
    sgk_isci = TRDecimalField(label="SGK işçi", basamak=2, required=False)
    issizlik_isci = TRDecimalField(label="İşsizlik işçi", basamak=2, required=False)
    gelir_vergisi = TRDecimalField(label="Gelir vergisi", basamak=2, required=False)
    damga_vergisi = TRDecimalField(label="Damga vergisi", basamak=2, required=False)
    net = TRDecimalField(label="Net ödenen", basamak=2, required=False)
    sgk_isveren = TRDecimalField(label="SGK işveren (net)", basamak=2, required=False)
    issizlik_isveren = TRDecimalField(label="İşsizlik işveren", basamak=2, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.bordro import VARSAYILAN_GIDER, personel_carileri
        from core.services.hesap_plani import yaprak_hesaplar
        self.fields["cari"].queryset = personel_carileri()
        self.fields["cari"].label_from_instance = lambda o: f"{o.muhasebe_kodu}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        self.fields["yeni_ad"].widget.attrs.update({"placeholder": "veya yeni personel (ad soyad)", "autocomplete": "off"})
        self.fields["ad_soyad"].widget.attrs.update({"placeholder": "net 0 ise: ad soyad (cari yok)", "autocomplete": "off"})
        qs = yaprak_hesaplar().filter(hesap_kodu__regex=r"^(7|63)")
        self.fields["gider_hesap"].queryset = qs
        self.fields["gider_hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["gider_hesap"].initial = VARSAYILAN_GIDER
        self.fields["gider_hesap"].widget.attrs["class"] = "akilli-sec"
        for a in ("brut", "sgk_isci", "issizlik_isci", "gelir_vergisi", "damga_vergisi", "net", "sgk_isveren", "issizlik_isveren"):
            self.fields[a].widget.attrs.update({"class": "bordro-tutar", "style": "text-align:right;min-width:7.5rem"})

    def dolu_mu(self):
        cd = getattr(self, "cleaned_data", {}) or {}
        return bool(cd.get("cari") or (cd.get("yeni_ad") or "").strip() or (cd.get("ad_soyad") or "").strip() or any(
            cd.get(a) for a in ("brut", "sgk_isci", "issizlik_isci", "gelir_vergisi", "damga_vergisi", "net", "sgk_isveren", "issizlik_isveren")))

    def girdi(self):
        cd = self.cleaned_data
        return {"cari": cd.get("cari"), "yeni_ad": cd.get("yeni_ad"), "ad_soyad": cd.get("ad_soyad"),
                "gider_hesap_kodu": cd["gider_hesap"].hesap_kodu if cd.get("gider_hesap") else "",
                **{a: cd.get(a) for a in ("brut", "sgk_isci", "issizlik_isci", "gelir_vergisi", "damga_vergisi", "net", "sgk_isveren",
                                          "issizlik_isveren")}}



class YatirimProjesiKapatForm(forms.Form):
    """Yatırım projesini kapat (258 bakiyesi 0): kapanış tarihi + neden (Satıldı / Diğer) + açıklama. Fiş üretmez."""
    kapanis_tarihi = forms.DateField(label="Kapanış tarihi", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                                     initial=tr_bugun)
    kapanis_nedeni = forms.ChoiceField(label="Kapanış nedeni", choices=YatirimProjesi.KapanisNedeni.choices,
                                       initial=YatirimProjesi.KapanisNedeni.SATILDI)
    kapanis_aciklama = forms.CharField(label="Açıklama", required=False,
                                       widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Satıldıysa: parsel/alıcı bilgisi; 'Diğer' ise zorunlu"}))


class KdvMahsupForm(forms.Form):
    """KDV dönem mahsubu girdileri: dönem (yıl/ay; fiş tarihi ay sonu) + beyanname tutarları + fark hesabı + açıklama + beyanname PDF."""
    yil = forms.IntegerField(label="Dönem yılı", min_value=2000, max_value=2100)
    ay = forms.TypedChoiceField(label="Dönem ayı", coerce=int, choices=[
        (i, a) for i, a in enumerate(["", "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]) if i])
    beyan_devreden = TRDecimalField(label="Sonraki döneme devreden KDV (beyan)", basamak=2, required=False,
                                    help_text="KDV1 beyannamesindeki 'sonraki döneme devreden KDV'. Ödenecek varsa 0.")
    beyan_odenecek = TRDecimalField(label="Ödenecek KDV (beyan)", basamak=2, required=False, help_text="Devreden varsa 0.")
    fark_hesap = forms.ChoiceField(label="Fark hesabı", choices=[], initial="659",
                                   help_text="ERP ile beyan arasındaki fark bu hesaba yazılır (ERP fazlaysa BORÇ, eksikse ALACAK).")
    aciklama = forms.CharField(label="Açıklama", max_length=200, required=False,
                               widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Ops. (fiş açıklamasına eklenir)"}))
    dosya = forms.FileField(label="Beyanname PDF", required=False, widget=forms.ClearableFileInput(attrs={"accept": "application/pdf,.pdf"}))
    dosyayi_kaldir = forms.BooleanField(label="Mevcut PDF'i kaldır", required=False)

    def __init__(self, *args, donem_sabit=False, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.kdv_mahsup import fark_hesap_secenekleri
        self.fields["fark_hesap"].choices = [(h.hesap_kodu, f"{h.hesap_kodu}  {h.hesap_adi}") for h in fark_hesap_secenekleri()]
        if donem_sabit:                                              # düzenlemede dönem değişmez (fiş yılı/numarası korunur)
            self.fields["yil"].disabled = True
            self.fields["ay"].disabled = True


class NumuneBaslikForm(forms.Form):
    """SATIŞ > Numune Çıkışı başlığı: alıcı cari (opsiyonel) VEYA serbest metin alıcı adı — biri zorunlu."""
    tarih = forms.DateField(label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), initial=tr_bugun)
    depo = forms.ModelChoiceField(label="Depo", queryset=Depo.objects.none(), empty_label="— depo seç —")
    cari = forms.ModelChoiceField(label="Cari (opsiyonel)", queryset=Cari.objects.none(), required=False, empty_label="— cari seç —")
    alici_adi = forms.CharField(label="Alıcı adı (cari yoksa)", max_length=200, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    ulke = forms.ModelChoiceField(label="Ülke (opsiyonel)", queryset=Ulke.objects.none(), required=False, empty_label="— ülke seç —")
    belge_no_gumruk = forms.CharField(label="İrsaliye / gümrük belge no", max_length=60, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.depo import aktif_depolar, varsayilan_depo
        depolar = aktif_depolar()
        self.fields["depo"].queryset = depolar
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["depo"].widget.attrs["class"] = "akilli-sec"
        if not self.is_bound and "depo" not in self.initial:
            vd = varsayilan_depo(depolar)
            if vd:
                self.fields["depo"].initial = vd.pk
        self.fields["cari"].queryset = _secilebilir_cariler(self)
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        self.fields["ulke"].queryset = Ulke.objects.all().order_by("ad")
        self.fields["ulke"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        if not cd.get("cari") and not (cd.get("alici_adi") or "").strip():
            raise forms.ValidationError("Alıcı için bir cari seçin ya da alıcı adı yazın.")
        return cd


class NumuneSatirForm(forms.Form):
    """Numune satırı (stok + miktar) — 'boş satır atlanır' deseni."""
    stok = forms.ModelChoiceField(label="Stok", queryset=Stok.objects.none(), required=False, empty_label="— stok seç —")
    miktar = TRDecimalField(label="Miktar", basamak=3, required=False)
    varyant = forms.CharField(required=False, widget=forms.HiddenInput(attrs={"class": "varyant-deger"}))   # E-3: varyantlı kartta

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["stok"].queryset = Stok.objects.filter(silindi=False).order_by("kod")
        self.fields["stok"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["stok"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        stok, miktar = cd.get("stok"), cd.get("miktar")
        if not stok and miktar is None:
            return cd
        if not stok:
            raise forms.ValidationError("Stok seçin.")
        if miktar is None or miktar <= 0:
            raise forms.ValidationError("Miktar sıfırdan büyük olmalı.")
        cd["dolu"] = True
        return cd

    def dolu_mu(self) -> bool:
        return bool(getattr(self, "cleaned_data", {}).get("dolu"))


class UretimAyariForm(forms.Form):
    """AYARLAR › Üretim Ayarları — E-6 varyantlı planlama anahtarı."""
    varyantli_planlama = forms.BooleanField(label="Varyantlı planlama", required=False)


class NumuneAyariForm(forms.Form):
    gider_hesap = forms.ModelChoiceField(label="Numune gider hesabı (borç)", queryset=HesapPlani.objects.none(), empty_label="— hesap seç —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.hesap_plani import gider_hesaplari
        self.fields["gider_hesap"].queryset = gider_hesaplari()
        self.fields["gider_hesap"].label_from_instance = lambda o: f"{o.hesap_kodu}  {o.hesap_adi}"
        self.fields["gider_hesap"].widget.attrs["class"] = "akilli-sec"


class FasonSiparisBaslikForm(forms.Form):
    """FASON > Fason Siparişleri başlığı (fasoncu + tarih + termin + açıklama); fasoncu = fason deposu bağlı ya da fason fiyatı tanımlı cariler."""
    cari = forms.ModelChoiceField(label="Fasoncu (cari)", queryset=Cari.objects.none(), empty_label="— fasoncu seç —")
    tarih = forms.DateField(label="Tarih", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), initial=tr_bugun)
    termin = forms.DateField(label="Termin", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cari"].queryset = (_secilebilir_cariler(self).filter(Q(fason_depolari__silindi=False) | Q(fason_fiyatlari__silindi=False))
                                        .distinct().order_by("unvan"))
        self.fields["cari"].label_from_instance = lambda o: f"{o.kod}  {o.unvan}"
        self.fields["cari"].widget.attrs["class"] = "akilli-sec"
        if not self.is_bound and "cari" not in self.initial:
            from core.models import IsIstasyonu
            ist = IsIstasyonu.objects.filter(silindi=False, fason=True, fasoncu__isnull=False).order_by("sira", "kod").first()
            if ist is not None:
                self.fields["cari"].initial = ist.fasoncu_id                     # fason istasyonunun varsayılan fasoncusu

    def clean(self):
        cd = super().clean()
        if cd.get("termin") and cd.get("tarih") and cd["termin"] < cd["tarih"]:
            raise forms.ValidationError("Termin sipariş tarihinden önce olamaz.")
        return cd


class FasonSiparisSatirForm(forms.Form):
    """Fason siparişi satırı: kesilmiş parça (fason istasyonu operasyonlarının çıktıları) + sipariş adedi. Boş satır atlanır."""
    stok = forms.ModelChoiceField(label="Kesilmiş parça", queryset=Stok.objects.none(), required=False, empty_label="— parça seç —")
    adet = TRDecimalField(label="Sipariş adedi", basamak=3, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.services.fason_siparis import fason_parca_idleri
        self.fields["stok"].queryset = Stok.objects.filter(silindi=False, pk__in=fason_parca_idleri()).order_by("kod")
        self.fields["stok"].label_from_instance = lambda o: f"{o.kod}  {o.ad}"
        self.fields["stok"].widget.attrs["class"] = "akilli-sec"

    def clean(self):
        cd = super().clean()
        stok, adet = cd.get("stok"), cd.get("adet")
        if not stok and adet is None:
            return cd
        if not stok:
            raise forms.ValidationError("Parça seçin.")
        if adet is None or adet <= 0:
            raise forms.ValidationError("Sipariş adedi sıfırdan büyük olmalı.")
        return cd

    def dolu_mu(self):
        return bool(self.cleaned_data.get("stok"))


class StokSayimAcForm(forms.Form):
    """Yeni stok sayımı: tek depo + sayım tarihi + (isteğe bağlı) kategori; kör sayım / sıfır stoklar dahil seçenekleri."""
    depo = forms.ModelChoiceField(label="Depo", queryset=Depo.objects.none(), empty_label="— depo seç —")
    tarih = forms.DateField(label="Sayım tarihi", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), initial=tr_bugun)
    kategori = forms.ModelChoiceField(label="Kategori süzgeci (boş = hepsi)", queryset=Kategori.objects.none(), required=False, empty_label="— tüm kategoriler —")
    kor = forms.BooleanField(label="Kör sayım (sayanlara sistem miktarı gösterilmez)", required=False)
    sifirlar_dahil = forms.BooleanField(label="Sistemde 0 görünen (hareketi olan) ürünler de listelensin", required=False)
    aciklama = forms.CharField(label="Açıklama", max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["depo"].queryset = Depo.objects.filter(silindi=False).order_by("kod")
        self.fields["depo"].label_from_instance = lambda o: f"{o.kod} · {o.ad}" + (" (fasoncuda)" if o.fason_cari_id else "") + ("" if o.aktif else " (pasif)")
        self.fields["kategori"].queryset = Kategori.objects.filter(silindi=False).select_related("ust").order_by("ust__ad", "ad")
        self.fields["kategori"].label_from_instance = lambda o: (f"{o.ust.ad} › {o.ad}" if o.ust_id else o.ad)
