from django.db import models


class TitleChoices(models.TextChoices):
    PIECE = "piece", "шт"
    KILOGRAM = "kilogram", "кг"
    TON = "ton", "т"
    PALLET = "pallet", "пал"
    PERCENT = "%", "%"
    MILLIMETER = "millimeter", "мм"
    SM = "sm", "см"
    MEGAPASCAL = "megapascal", "МПа"
    LITRE = "litre", "л"
    KG_PER_M3 = "kg/m3", "кг/м³"
    KG_PER_M2 = "kg/m2", "кг/м²"
    BK_KG = "Bk/kg", "Бк/кг"
    MINUTE = "minute", "мин"
    HOUR = "hour", "ч"
    MONTH = "month", "мес."
    MM_PER_M = "mm/m", "мм/м"
    CAPILLARY_ABSORPTION = "kg/m2/min0.5", "кг/(м²·мин⁰·⁵)"
    CYCLE = "cycle", "цикл"
