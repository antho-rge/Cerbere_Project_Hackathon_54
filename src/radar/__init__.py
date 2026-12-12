"""Two-tone CW radar chain (HackRF TX + RTL-SDR RX), numpy processing, UDP JSON output."""

import os as _os

# The processing does only tiny BLAS products (channelizer CIC: (10 000, 24) @ (24, 3) per tone
# and block). A multi-threaded OpenBLAS spins all cores on them: measured 25 s of CPU for 20 s of
# signal instead of 0.9 s, which would starve rtl_sdr on the Pi. Set before numpy is imported;
# an explicit user setting is kept.
for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    _os.environ.setdefault(_var, "1")
del _var

__version__ = "0.1.0"
