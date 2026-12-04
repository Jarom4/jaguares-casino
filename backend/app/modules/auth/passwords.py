"""Contraseñas: política NIST SP 800-63B-4 (longitud, sin reglas de composición, lista de bloqueo) y Argon2id.

LIMITACIONES (documentadas a propósito): el proyecto es local y NO consulta servicios externos ni descarga corpus de
contraseñas filtradas. La protección es local y heurística:
  - lista pequeña de contraseñas habituales y un diccionario pequeño de palabras (ES/EN), en `data/`;
  - normalización (acentos, mayúsculas, sustituciones tipo "leet": 4->a, 3->e, 0->o, $->s...) antes de comparar;
  - rechazo de 1 a 3 palabras previsibles (con dígitos/símbolos de relleno), repeticiones, secuencias, "caminatas" de teclado,
    números casi constantes y contraseñas basadas en el correo, el alias o el nombre de la aplicación.
No detecta contraseñas filtradas que no cumplan estas reglas. Una frase de 4 o más palabras se acepta aunque sean comunes.
Ninguna respuesta de error revela qué regla ni qué palabra coincidió, más allá de un código genérico.
"""

import asyncio
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.errors import AppError

MIN_LENGTH = 15  # NIST 800-63B-4: contraseña como único factor
MAX_LENGTH = 128  # el verificador debe aceptar al menos 64
MAX_WORDS = 3  # 1 a 3 palabras comunes (más relleno) se consideran previsibles

# Parámetros Argon2id (perfil de memoria baja recomendado por OWASP: 19 MiB, t=2, p=1).
_hasher = PasswordHasher(time_cost=2, memory_cost=19_456, parallelism=1, hash_len=32, salt_len=16, type=Type.ID)
# Limita las derivaciones simultáneas para acotar la memoria (3 x 19 MiB) y el efecto de una avalancha de intentos.
_slots = asyncio.Semaphore(3)

_DATA = Path(__file__).parent / "data"
_KEYBOARD = (
    "qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "1q2w3e4r5t6y7u8i9o0p", "1qaz2wsx3edc4rfv5tgb",
    "qazwsxedcrfvtgbyhnujmikolp", "poiuytrewq", "lkjhgfdsa", "mnbvcxz",
)  # fmt: skip
_SEQUENCES = ("abcdefghijklmnopqrstuvwxyz", "zyxwvutsrqponmlkjihgfedcba", "0123456789", "9876543210")

# Sustituciones habituales ("leet"). El "1" puede ser i o l: se prueban ambas lecturas.
_LEET_BASE = {"0": "o", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b", "@": "a", "$": "s", "€": "e"}


def _read_tokens(name: str) -> set[str]:
    out: set[str] = set()
    for line in (_DATA / name).read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        out.update(line.split())
    return out


@lru_cache
def _common_passwords() -> frozenset[str]:
    return frozenset(_read_tokens("common_passwords.txt"))


@lru_cache
def _words() -> frozenset[str]:
    return frozenset(w for w in _read_tokens("common_words.txt") if len(w) >= 3)


def normalize(password: str) -> str:
    return unicodedata.normalize("NFKC", password)


def _fold(value: str) -> str:
    """Minúsculas y sin acentos."""
    decomposed = unicodedata.normalize("NFKD", value.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _skeletons(value: str) -> set[str]:
    """Formas canónicas (letras y dígitos, tras deshacer sustituciones tipo leet). Hay dos lecturas del "1"."""
    folded = _fold(value)
    out: set[str] = {re.sub(r"[^a-z0-9]", "", folded)}  # lectura literal: conserva los dígitos (0123..., 1q2w...)
    for one in ("i", "l"):
        table = str.maketrans({**_LEET_BASE, "1": one})
        out.add(re.sub(r"[^a-z0-9]", "", folded.translate(table)))
    return out


def _segmentable(letters: str, words: frozenset[str], max_words: int) -> bool:
    """¿Se puede formar `letters` con a lo sumo `max_words` palabras del diccionario?"""
    n = len(letters)
    inf = n + 1000
    best = [inf] * (n + 1)  # menor número de palabras para cubrir letters[:i]
    best[0] = 0
    for i in range(1, n + 1):
        for j in range(max(0, i - 14), i - 2):  # palabras de 3 a 14 letras
            if best[j] < inf and letters[j:i] in words:
                best[i] = min(best[i], best[j] + 1)
    return best[n] <= max_words


def _walk_coverage(skel: str) -> float:
    """Fracción de la contraseña cubierta por tramos de teclado o secuencias (>= 5 caracteres seguidos)."""
    if not skel:
        return 0.0
    covered = [False] * len(skel)
    for row in (*_KEYBOARD, *_SEQUENCES):
        for chunk in (row, row[::-1]):
            for i in range(len(skel) - 4):
                for size in range(min(len(skel) - i, len(chunk)), 4, -1):
                    if skel[i : i + size] in chunk:
                        for k in range(i, i + size):
                            covered[k] = True
                        break
    return sum(covered) / len(skel)


def _is_repetitive(core: str) -> bool:
    if len(core) < 6:
        return False
    if len(set(core)) <= 2:
        return True
    return any(
        len(core) % unit == 0 and core[:unit] * (len(core) // unit) == core for unit in range(1, len(core) // 2 + 1)
    )


def _is_sequence(core: str) -> bool:
    if len(core) < 8:
        return False
    if any(core in seq for seq in _SEQUENCES):
        return True
    # Escalera continua (+1 o -1 entre caracteres, con vuelta 9->0 y z->a): 0123456789012345, abcdefghijklmnop...
    steps = [(ord(b) - ord(a)) for a, b in zip(core, core[1:], strict=False)]
    wraps = {ord("0") - ord("9"), ord("9") - ord("0"), ord("a") - ord("z"), ord("z") - ord("a")}
    return all(s in (1, -1) or s in wraps for s in steps)


def _identity_tokens(email: str | None, alias: str | None) -> set[str]:
    tokens: set[str] = {"vogel", "casino", "vogelcasino"}
    if email and "@" in email:
        local, domain = email.split("@", 1)
        tokens.update({local, *re.split(r"[^A-Za-z0-9]+", local), domain.split(".")[0]})
    if alias:
        tokens.add(alias)
    return {t for t in (re.sub(r"[^a-z0-9]", "", _fold(x)) for x in tokens) if len(t) >= 4}


def check_policy(password: str, *, email: str | None = None, alias: str | None = None) -> str | None:
    """Devuelve un código de motivo si la contraseña NO es aceptable, o None si lo es."""
    pw = normalize(password)
    if len(pw) < MIN_LENGTH:
        return "too_short"
    if len(pw) > MAX_LENGTH:
        return "too_long"

    common = _common_passwords()
    words = _words()
    identity = _identity_tokens(email, alias)
    for skel in _skeletons(pw):
        stripped = skel.rstrip("0123456789")
        # 1) contraseña habitual (con o sin dígitos al final) o una habitual rodeada de relleno corto
        if skel in common or stripped in common:
            return "common"
        for known in common:
            if len(known) >= 6 and known in skel and len(skel) - len(known) <= 4:
                return "common"
        # 2) identidad: correo, alias o nombre de la aplicación con poco más alrededor
        if identity:
            rest = skel
            for tok in sorted(identity, key=len, reverse=True):
                rest = rest.replace(tok, "")
            if rest != skel and len(re.sub(r"[0-9]", "", rest)) < 5:  # solo identidad más relleno
                return "contains_identity"
        # 3) repeticiones, secuencias y caminatas de teclado
        if _is_repetitive(skel) or _is_sequence(skel):
            return "repetitive"
        if len(skel) >= 8 and _walk_coverage(skel) >= 0.7:
            return "predictable"
        # 4) solo dígitos con muy poca variedad
        if skel.isdigit() and len(set(skel)) <= 4:
            return "predictable"
        # 5) de una a tres palabras comunes, con o sin dígitos de relleno
        letters = re.sub(r"[0-9]", "", skel)
        digits = len(skel) - len(letters)
        if len(letters) >= 5 and digits <= 6 and _segmentable(letters, words, MAX_WORDS):
            return "predictable"
    return None


_MESSAGES = {
    "too_short": f"La contraseña debe tener al menos {MIN_LENGTH} caracteres.",
    "too_long": f"La contraseña no puede superar {MAX_LENGTH} caracteres.",
    "common": "Esa contraseña es demasiado común. Usa una frase larga y propia.",
    "predictable": "La contraseña es demasiado previsible. Usa una frase larga con varias palabras poco relacionadas.",
    "repetitive": "La contraseña es demasiado predecible (repeticiones o secuencias).",
    "contains_identity": "La contraseña no debe basarse en tu correo, tu alias o el nombre de la aplicación.",
}


def enforce_policy(password: str, *, email: str | None = None, alias: str | None = None) -> None:
    reason = check_policy(password, email=email, alias=alias)
    if reason:
        # Solo un código y un mensaje genérico: nunca la regla exacta, la palabra coincidente ni la contraseña.
        raise AppError(422, "weak_password", _MESSAGES[reason], extra={"reason": reason})


async def hash_password(password: str) -> str:
    async with _slots:
        return await asyncio.to_thread(_hasher.hash, normalize(password))


async def verify_password(stored_hash: str, password: str) -> bool:
    async with _slots:
        return await asyncio.to_thread(_verify, stored_hash, normalize(password))


def _verify(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


_DUMMY: str | None = None


async def dummy_verify(password: str) -> None:
    """Gasta el mismo tiempo que una verificación real (usuario inexistente): evita enumerar cuentas por tiempo."""
    global _DUMMY  # noqa: PLW0603
    if _DUMMY is None:
        _DUMMY = await hash_password("contrasena-ficticia-para-igualar-tiempos-0001")
    await verify_password(_DUMMY, password)
