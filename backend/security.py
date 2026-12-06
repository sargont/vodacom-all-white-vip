import base64
import hashlib
import hmac
import io
import re
import secrets

from PIL import Image, ImageOps, UnidentifiedImageError


def token() -> str:
    return secrets.token_urlsafe(32)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    rounds = 600_000
    derived = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)
    return f"pbkdf2_sha256${rounds}${salt.hex()}${derived.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, rounds, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256" or len(password) > 256:
            return False
        value = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(value.hex(), expected)
    except (ValueError, TypeError):
        return False


def normalize_name(value: object, maximum: int = 100, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError("Enter a name using text.")
    value = " ".join(value.split())
    if (not value and not allow_empty) or len(value) > maximum:
        raise ValueError(f"Use between 1 and {maximum} characters." if not allow_empty else f"Use at most {maximum} characters.")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Control characters are not allowed.")
    return value


def normalize_phone(value: object) -> str:
    if isinstance(value, bool) or value is None:
        raise ValueError("A valid mobile number is required.")
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    text = re.sub(r"[\s()\-]", "", text)
    if text.startswith("00"):
        text = "+" + text[2:]
    if re.fullmatch(r"\d{8}", text):
        text = "+266" + text
    elif re.fullmatch(r"266\d{8}", text):
        text = "+" + text
    if not re.fullmatch(r"\+[1-9]\d{7,14}", text):
        raise ValueError("Use 8 Lesotho digits or an international number beginning with + and its country code.")
    if text.startswith("+266") and not re.fullmatch(r"\+266[56]\d{7}", text):
        raise ValueError("A Lesotho mobile number must have 8 digits beginning with 5 or 6.")
    return text


def clean_photo(value: str) -> str:
    """Re-encode the bitmap to strip metadata; never retain the uploaded original."""
    if not isinstance(value, str) or len(value) > 2_800_000:
        raise ValueError("Choose a JPEG or PNG photo smaller than 2 MB.")
    match = re.fullmatch(r"data:image/(jpeg|jpg|png);base64,([A-Za-z0-9+/=\r\n]+)", value)
    if not match:
        raise ValueError("Only JPEG and PNG photos are accepted.")
    try:
        raw = base64.b64decode(match.group(2), validate=True)
        if len(raw) > 2_000_000:
            raise ValueError("Choose a photo smaller than 2 MB.")
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in {"JPEG", "PNG"} or source.width * source.height > 25_000_000:
                raise ValueError("Choose a JPEG or PNG image smaller than 25 megapixels.")
            source.load()
            photo = ImageOps.exif_transpose(source).convert("RGB")
            photo.thumbnail((480, 480))
            # Copy pixels onto a fresh image to discard embedded metadata and profiles.
            fresh = Image.new("RGB", photo.size, "white")
            fresh.paste(photo)
            output = io.BytesIO()
            fresh.save(output, format="JPEG", quality=84, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, base64.binascii.Error) as error:
        raise ValueError("This photo could not be opened. Choose a JPEG or PNG image.") from error
