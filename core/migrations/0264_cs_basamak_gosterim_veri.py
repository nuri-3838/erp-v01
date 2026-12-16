"""CS22–CS77 (çift çıkışlı metal ayak serisi) stok kartlarına elle basamak gösterimi yazar (VERİ migration'ı;
şema 0263'te ayrı — aynı transaction'da DML+DDL olmaz).

Yalnız (stok id, model kodu) İKİSİ de eşleşen ve gösterimi hâlâ boş olan kartlara dokunur; başka kayda dokunmaz.
Kayıt yoksa (test/boş veritabanı) hiçbir şey yapmaz."""
from django.db import migrations

CS_GOSTERIM = (
    (239, "CS22", "2+2"), (240, "CS33", "3+3"), (241, "CS44", "4+4"),
    (242, "CS55", "5+5"), (243, "CS66", "6+6"), (244, "CS77", "7+7"),
)


def yaz(apps, schema_editor):
    Stok = apps.get_model("core", "Stok")
    for pk, model_kodu, gosterim in CS_GOSTERIM:
        Stok.objects.filter(pk=pk, model_kodu=model_kodu, basamak_gosterim="").update(basamak_gosterim=gosterim)


def geri_al(apps, schema_editor):
    Stok = apps.get_model("core", "Stok")
    for pk, model_kodu, gosterim in CS_GOSTERIM:
        Stok.objects.filter(pk=pk, model_kodu=model_kodu, basamak_gosterim=gosterim).update(basamak_gosterim="")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0263_stok_basamak_gosterim"),
    ]

    operations = [
        migrations.RunPython(yaz, geri_al),
    ]
