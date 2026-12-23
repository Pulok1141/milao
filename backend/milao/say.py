"""Messages for people, in English and Bangla.

A `Say` is an ordinary English string that also carries its Bangla, so code and
tests can treat it as text and the web layer can pick the reader's language.
"""


class Say(str):
    bn: str

    def __new__(cls, en: str, bn: str) -> "Say":
        text = super().__new__(cls, en)
        text.bn = bn
        return text


def told(text: object, lang: str) -> str:
    return text.bn if lang == "bn" and isinstance(text, Say) else str(text)


_BANGLA_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def bangla(value: object) -> str:
    """The same number in Bangla digits."""
    return str(value).translate(_BANGLA_DIGITS)


def safe(value: object) -> str:
    """Stop spreadsheets from running text that starts like a formula."""
    text = str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
