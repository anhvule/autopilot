from datetime import date

TODAY = date.today()


def is_overdue(day):
    return day < TODAY
