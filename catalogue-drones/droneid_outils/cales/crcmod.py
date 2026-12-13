def _reflect(value, width):
    return int(f"{value:0{width}b}"[::-1], 2)


def mkCrcFun(poly, initCrc=0xFFFF, rev=True, xorOut=0):
    width = poly.bit_length() - 1
    masque = (1 << width) - 1
    polynome = _reflect(poly & masque, width) if rev else poly & masque

    def calcul(donnees, crc=initCrc):
        registre = crc ^ xorOut
        for octet in donnees:
            if rev:
                registre ^= octet
                for _ in range(8):
                    registre = (registre >> 1) ^ polynome if registre & 1 else registre >> 1
            else:
                registre ^= octet << (width - 8)
                for _ in range(8):
                    registre = ((registre << 1) ^ polynome) & masque if registre & (1 << (width - 1)) else (registre << 1) & masque
        return registre ^ xorOut

    return calcul
