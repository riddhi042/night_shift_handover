"""Profile rows (any iterable of dicts, one pass) to compare with the dictionary.
Feed it RAW rows, before de-duplication."""


def profile(rows):
    stats = {}
    for row in rows:
        for col, value in row.items():
            s = stats.setdefault(col, {"rows": 0, "empty": 0, "non_numeric": 0,
                                       "non_integer": 0, "min": None, "max": None,
                                       "examples": []})
            s["rows"] += 1
            text = "" if value is None else str(value).strip()
            if not text:
                s["empty"] += 1
                continue
            if len(s["examples"]) < 5 and text not in s["examples"]:
                s["examples"].append(text)
            try:
                number = float(text)
            except ValueError:
                s["non_numeric"] += 1
                continue
            s["non_integer"] += not number.is_integer()
            s["min"] = number if s["min"] is None else min(s["min"], number)
            s["max"] = number if s["max"] is None else max(s["max"], number)
    return stats
