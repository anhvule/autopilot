def on_edit(text, delta):
    value = round(float(text), 2)
    return round(value + delta, 2)
