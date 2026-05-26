from datetime import datetime, timezone, timedelta

ET_OFFSET = timedelta(hours=-4)  # EDT (verano); cambiar a -5 en invierno (EST)
ET_TZ = timezone(ET_OFFSET, name="ET")


def et_now() -> datetime:
    return datetime.now(timezone.utc).astimezone(ET_TZ)


def et_today() -> str:
    """Fecha de hoy en Eastern Time — formato YYYY-MM-DD."""
    return et_now().strftime("%Y-%m-%d")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
