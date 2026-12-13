import numpy as np


class bitarray:
    def __init__(self, bits, endian="big"):
        self.bits = np.asarray([1 if int(b) > 0 else 0 for b in bits], dtype=np.uint8)

    def tobytes(self):
        return np.packbits(self.bits, bitorder="big").tobytes()
