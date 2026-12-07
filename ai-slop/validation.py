def validate_alive(alive, planted):
    if alive < 0 or alive > planted:
        raise ValueError("Alive count is out of range.")
    return alive
