from datetime import datetime

def parse_exif_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None

    formats = [
        "%Y:%m:%d %H:%M:%S",  # 2022:01:29 08:24:28
        "%Y-%m-%d %H:%M:%S",  # 2020-11-05 11:56:18
    ]

    for date_format in formats:
        try:
            return datetime.strptime(value, date_format)
        except ValueError:
            continue

    return None

