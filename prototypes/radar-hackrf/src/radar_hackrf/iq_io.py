from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FORMATS = ("cs8", "cu8", "cs16", "cf32", "siq")


@dataclass
class Capture:
    samples: np.ndarray
    sample_rate_hz: float | None = None
    center_hz: float | None = None
    metadata: dict = field(default_factory=dict)


def guess_format(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".")
    aliases = {"iq": "cs8", "bin": "cs8", "raw": "cs8", "fc32": "cf32", "complex": "cf32"}
    candidate = aliases.get(suffix, suffix)
    if candidate not in FORMATS:
        raise ValueError(f"format inconnu pour {path.name}, préciser --format parmi {FORMATS}")
    return candidate


def read_iq(path: str | Path, fmt: str | None = None, max_samples: int | None = None, offset_samples: int = 0) -> Capture:
    path = Path(path)
    fmt = fmt or guess_format(path)
    if fmt == "siq":
        return read_siq(path, max_samples, offset_samples)
    readers = {"cs8": (np.int8, 0.0, 128.0), "cu8": (np.uint8, 127.5, 127.5), "cs16": (np.int16, 0.0, 32768.0), "cf32": (np.float32, 0.0, 1.0)}
    dtype, center, scale = readers[fmt]
    item = np.dtype(dtype).itemsize
    count = -1 if max_samples is None else 2 * max_samples
    raw = np.fromfile(path, dtype=dtype, count=count, offset=2 * offset_samples * item)
    return Capture(interleaved_to_complex(raw, center, scale))


def interleaved_to_complex(raw: np.ndarray, center: float = 0.0, scale: float = 1.0) -> np.ndarray:
    pairs = raw[: raw.size - raw.size % 2].astype(np.float32)
    values = (pairs - center) / scale
    return (values[0::2] + 1j * values[1::2]).astype(np.complex64)


def write_iq(path: str | Path, samples: np.ndarray, fmt: str = "cs8", full_scale: float = 1.0) -> None:
    path = Path(path)
    normalized = np.asarray(samples) / full_scale
    interleaved = np.empty(2 * normalized.size, dtype=np.float64)
    interleaved[0::2] = normalized.real
    interleaved[1::2] = normalized.imag
    if fmt == "cs8":
        out = np.clip(np.round(interleaved * 127.0), -127, 127).astype(np.int8)
    elif fmt == "cu8":
        out = np.clip(np.round(interleaved * 127.5 + 127.5), 0, 255).astype(np.uint8)
    elif fmt == "cs16":
        out = np.clip(np.round(interleaved * 32767.0), -32767, 32767).astype(np.int16)
    elif fmt == "cf32":
        out = interleaved.astype(np.float32)
    else:
        raise ValueError(f"écriture non prise en charge : {fmt}")
    out.tofile(path)


SIQ_TYPES = {"SI16": (np.int16, 2), "SI32": (np.int32, 4), "SF32": (np.float32, 4)}


def parse_siq_header(blob: bytes) -> dict:
    first_line = blob.split(b"\n", 1)[0].decode("ascii", "replace").strip()
    if not first_line.startswith("RSASIQHT:"):
        raise ValueError("en-tête SIQ absent : le fichier ne commence pas par RSASIQHT")
    version_and_size = first_line.split(":", 1)[1].split(",")
    header_size = int(version_and_size[-1])
    text = blob[:header_size].decode("ascii", "replace")
    fields = {"HeaderSize": header_size}
    for line in text.splitlines()[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    return fields


def read_siq(path: Path, max_samples: int | None = None, offset_samples: int = 0) -> Capture:
    with open(path, "rb") as handle:
        head = handle.read(65536)
    fields = parse_siq_header(head)
    dtype, item = SIQ_TYPES[fields.get("DataType", "SI16").upper()]
    scale = float(fields.get("DataScale", "1"))
    count = -1 if max_samples is None else 2 * max_samples
    start = int(fields["HeaderSize"]) + 2 * offset_samples * item
    raw = np.fromfile(path, dtype=dtype, count=count, offset=start)
    samples = interleaved_to_complex(raw) * np.float32(scale)
    rate = _float_or_none(fields.get("SampleRate") or fields.get("SamplingFrequency"))
    center = _float_or_none(fields.get("CenterFrequency") or fields.get("FrequencyCenter"))
    return Capture(samples.astype(np.complex64), rate, center, fields)


def _float_or_none(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value.split(",")[0])
    except ValueError:
        return None


def write_siq(path: str | Path, samples: np.ndarray, sample_rate_hz: float, center_hz: float, scale: float = 1e-4) -> None:
    lines = [
        "VersionString:SIQ test",
        "DataType:SI16",
        f"DataScale:{scale}",
        f"SampleRate:{sample_rate_hz}",
        f"CenterFrequency:{center_hz}",
        f"DataSamples:{len(samples)}",
    ]
    body = "\n".join(lines) + "\n"
    header_size = 1024
    prefix = f"RSASIQHT:1,{header_size}\n"
    header = (prefix + body).encode("ascii").ljust(header_size, b" ")
    interleaved = np.empty(2 * len(samples), dtype=np.float64)
    interleaved[0::2] = np.real(samples) / scale
    interleaved[1::2] = np.imag(samples) / scale
    data = np.clip(np.round(interleaved), -32767, 32767).astype(np.int16)
    with open(path, "wb") as handle:
        handle.write(header)
        handle.write(data.tobytes())
