"""Giriş kilidi kuralı (django-axes ``AXES_LOCKOUT_PARAMETERS``). İki eşik birlikte çalışır:

1. Aynı kullanıcı adı + aynı IP: ``AXES_FAILURE_LIMIT`` hatalı deneme → o ikili kilitlenir.
2. Aynı IP, kullanıcı adı ne olursa olsun: toplam ``GIRIS_IP_HATA_SINIRI`` hatalı deneme → o IP'den hiçbir girişe izin verilmez.

IP eşiği ayrı ve daha yüksek: ofis/atölyedeki herkes aynı dış IP'den çıkar; tek kişinin birkaç yanlışı diğerlerini engellemesin. Yalnız kullanıcı adına
bağlı kilit YOK — başka IP'den giren gerçek kullanıcı etkilenmez. İki durumda da bekleme süresi ``AXES_COOLOFF_TIME``.
"""
from axes.models import AccessAttempt
from django.conf import settings
from django.db.models import Sum
from django.utils import timezone


def kilit_parametreleri(request_or_attempt, credentials=None) -> list:
    """axes'in sayacağı parametre kümeleri. IP'nin toplam hatası eşiğe ulaşmışsa "yalnız IP" kümesi de eklenir
    (o toplam ``AXES_FAILURE_LIMIT``'i zaten aştığı için istek kilitli sayılır)."""
    kurallar = [["username", "ip_address"]]
    ip = getattr(request_or_attempt, "axes_ip_address", None) or getattr(request_or_attempt, "ip_address", None)
    if ip:
        toplam = (AccessAttempt.objects.filter(ip_address=ip, attempt_time__gte=timezone.now() - settings.AXES_COOLOFF_TIME)
                  .aggregate(t=Sum("failures_since_start"))["t"] or 0)
        if toplam >= settings.GIRIS_IP_HATA_SINIRI:
            kurallar.append("ip_address")
    return kurallar
