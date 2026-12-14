from datetime import date


def is_overdue(day, today=None):
    return day < (today or date.today())
