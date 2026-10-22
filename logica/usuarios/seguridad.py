"""Funciones de hash y verificacion de claves con sal aleatoria usando hashlib.scrypt."""

import hashlib
import hmac
import secrets

from logica.usuarios.errores import ErrorDatosUsuarioInvalidos

_ALGORITMO = "scrypt"
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 64
_LONGITUD_SAL_BYTES = 16


def generar_hash_clave(clave: str) -> str:
    """Genera un hash seguro con sal aleatoria para la clave provista.

    Formato devuelto: ``scrypt$<n>$<r>$<p>$<sal_hex>$<hash_hex>``.
    """
    if not isinstance(clave, str) or not clave.strip():
        raise ErrorDatosUsuarioInvalidos("La clave del usuario no puede estar vacia.")

    sal = secrets.token_bytes(_LONGITUD_SAL_BYTES)
    derivado = hashlib.scrypt(
        clave.encode("utf-8"),
        salt=sal,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return (
        f"{_ALGORITMO}${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}"
        f"${sal.hex()}${derivado.hex()}"
    )


def verificar_clave(clave: str, clave_hash: str) -> bool:
    """Verifica en tiempo constante si ``clave`` coincide con ``clave_hash``."""
    if not isinstance(clave, str) or not clave or not isinstance(clave_hash, str):
        return False

    partes = clave_hash.split("$")
    if len(partes) != 6 or partes[0] != _ALGORITMO:
        return False

    try:
        n = int(partes[1])
        r = int(partes[2])
        p = int(partes[3])
        sal = bytes.fromhex(partes[4])
        hash_esperado = bytes.fromhex(partes[5])
    except ValueError:
        return False

    if not sal or not hash_esperado:
        return False

    try:
        derivado = hashlib.scrypt(
            clave.encode("utf-8"),
            salt=sal,
            n=n,
            r=r,
            p=p,
            dklen=len(hash_esperado),
        )
    except ValueError:
        return False

    return hmac.compare_digest(derivado, hash_esperado)
