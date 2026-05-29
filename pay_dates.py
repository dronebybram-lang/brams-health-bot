from datetime import date, timedelta

HOLIDAYS = {
    date(2026, 1, 1), date(2026, 4, 3), date(2026, 4, 5), date(2026, 4, 6),
    date(2026, 4, 27), date(2026, 5, 5), date(2026, 5, 14), date(2026, 5, 24),
    date(2026, 12, 25), date(2026, 12, 26),
    date(2027, 1, 1), date(2027, 4, 2), date(2027, 4, 4), date(2027, 4, 5),
    date(2027, 4, 27), date(2027, 5, 5), date(2027, 5, 13), date(2027, 5, 23),
    date(2027, 12, 25), date(2027, 12, 26),
}

def is_workday(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS

def get_pay_dates(year: int, month: int):
    # Toeslagen: 20e, als weekend/feestdag -> volgende werkdag
    toeslag = date(year, month, 20)
    while not is_workday(toeslag):
        toeslag += timedelta(days=1)

    # Salaris: 25e, als weekend/feestdag -> vorige werkdag
    salaris = date(year, month, 25)
    while not is_workday(salaris):
        salaris -= timedelta(days=1)

    return toeslag, salaris
