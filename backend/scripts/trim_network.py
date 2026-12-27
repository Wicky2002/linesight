"""Cut ResNet-18 down to the part the anomaly model uses, and expose the two inner layers it reads.

    python scripts/trim_network.py <resnet18-v1-7.onnx>

Writes app/quality/weights/resnet18-stage3.onnx (11 MB instead of 47). Where the input comes from, and its
licence: app/quality/weights/README.md. An ONNX file is a protobuf message, so this reads and writes just the
few fields it needs and the onnx package is not required.
"""

import hashlib
import sys
from pathlib import Path

SOURCE_SHA256 = "4e8f8653e7a2222b3904cc3fe8e304cd8b339ce1d05fd24688162f86fb6df52c"
OUTPUTS = ("resnetv15_stage2_activation1", "resnetv15_stage3_activation1")
TARGET = Path(__file__).resolve().parents[1] / "app" / "quality" / "weights" / "resnet18-stage3.onnx"

GRAPH = 7  # field numbers in onnx.proto: ModelProto.graph, then GraphProto's own
NODE, INITIALIZER, INPUT, OUTPUT, VALUE_INFO = 1, 5, 11, 12, 13
FLOAT_TENSOR = b"\x0a\x02\x08\x01"  # TypeProto{tensor_type{elem_type: FLOAT}}


def _varint(b: bytes, i: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        value |= (b[i] & 127) << shift
        shift += 7
        i += 1
        if b[i - 1] < 128:
            return value, i


def _fields(b: bytes):
    """(field number, payload or None for plain numbers, the field's raw bytes) for each field of a message."""
    i = 0
    while i < len(b):
        start = i
        tag, i = _varint(b, i)
        kind, payload = tag & 7, None
        if kind == 0:
            _, i = _varint(b, i)
        elif kind == 2:
            n, i = _varint(b, i)
            payload, i = b[i : i + n], i + n
        else:
            i += {1: 8, 5: 4}[kind]
        yield tag >> 3, payload, b[start:i]


def _message(field: int, payload: bytes) -> bytes:
    out, n = bytes([field << 3 | 2]), len(payload)
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n]) + payload


def _texts(b: bytes, field: int) -> list[str]:
    return [p.decode() for f, p, _ in _fields(b) if f == field and p is not None]


def trim(model: bytes) -> bytes:
    graph = next(p for f, p, _ in _fields(model) if f == GRAPH)
    parts = list(_fields(graph))
    nodes = [p for f, p, _ in parts if f == NODE]
    made_by = {name: k for k, n in enumerate(nodes) for name in _texts(n, 2)}  # NodeProto.output
    needed, todo, keep = set(), list(OUTPUTS), set()
    while todo:  # walk back from the two layers to the photo
        name = todo.pop()
        if name in needed:
            continue
        needed.add(name)
        if name in made_by:
            keep.add(made_by[name])
            todo += _texts(nodes[made_by[name]], 1)  # NodeProto.input
    out, k = b"", -1
    for field, payload, raw in parts:
        if field == NODE:
            k += 1
            if k not in keep:
                continue
        elif (
            field == INITIALIZER
            and _texts(payload, 8)[0] not in needed
            or field == INPUT
            and _texts(payload, 1)[0] not in needed
            or field in (OUTPUT, VALUE_INFO)
        ):
            continue
        out += raw
    for name in OUTPUTS:
        out += _message(OUTPUT, _message(1, name.encode()) + _message(2, FLOAT_TENSOR))
    return b"".join(_message(GRAPH, out) if f == GRAPH else raw for f, _, raw in _fields(model))


def main() -> int:
    source = Path(sys.argv[1]).read_bytes()
    if hashlib.sha256(source).hexdigest() != SOURCE_SHA256:
        print("This is not the resnet18-v1-7.onnx the anomaly model was measured with.", file=sys.stderr)
        return 1
    small = trim(source)
    TARGET.write_bytes(small)
    print(f"{TARGET}: {len(small) / 1e6:.1f} MB, sha256 {hashlib.sha256(small).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
