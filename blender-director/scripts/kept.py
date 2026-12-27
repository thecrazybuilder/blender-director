"""Keep the results of slow calculations in a film, so that the second shot with the same character is built in a fraction of the time.

    points, faces = kept.result("join", (skins, .5), lambda: join(skins, .5), __file__)

Works only while a film is built, when stage_runner.py names the folder. Anywhere else it simply calculates. A result is found again by its
inputs, the code file it comes from and the version of Blender, so a change to any of them calculates anew. Files hold numbers only.
"""
import hashlib
import json
import os
import sys
import tempfile
from itertools import chain
from pathlib import Path

import numpy as np

MOST = 300                                       # Results in one film. The ones unused for longest go first.


def _pack(value, arrays):
    """Describe a value in JSON and collect its arrays. Knows numbers, text, arrays, lists of faces, and tuples of all these."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        arrays.append(value)
        return {"array": len(arrays)-1}
    if isinstance(value, list) and value and all(type(f) is tuple and all(type(i) is int for i in f) for f in value):
        arrays += [np.fromiter(chain.from_iterable(value), np.int64), np.fromiter(map(len, value), np.int64)]
        return {"faces": len(arrays)-2}
    if isinstance(value, dict):
        return {"dict": [_pack(pair, arrays) for pair in value.items()]}
    if isinstance(value, (tuple, list)):
        return {type(value).__name__: [_pack(v, arrays) for v in value]}
    raise TypeError(f"Cannot keep a {type(value).__name__}")


def _unpack(plan, arrays):
    if not isinstance(plan, dict):
        return plan
    (kind, inner), = plan.items()
    if kind == "array":
        return arrays[inner]
    if kind == "faces":
        flat, ends = arrays[inner].tolist(), np.cumsum(arrays[inner+1]).tolist()
        return [tuple(flat[a:b]) for a, b in zip([0, *ends], ends)]
    parts = [_unpack(p, arrays) for p in inner]
    return dict(parts) if kind == "dict" else tuple(parts) if kind == "tuple" else parts


def _key(name, inputs, code):
    arrays, version = [], getattr(sys.modules.get("bpy"), "app", None)
    plan = _pack(inputs, arrays)
    h = hashlib.sha256(json.dumps([name, plan, [(a.dtype.str, a.shape) for a in arrays], getattr(version, "version_string", ""), np.__version__]).encode())
    for data in (Path(code).read_bytes(), Path(__file__).read_bytes(), *(np.ascontiguousarray(a).tobytes() for a in arrays)):
        h.update(data)
    return h.hexdigest()[:32]


def result(name, inputs, work, code):
    """What work() returns, from the film's folder if the same thing was calculated before."""
    folder = os.environ.get("BLENDER_DIRECTOR_KEPT")
    if not folder:
        return work()
    folder = Path(folder)
    path = folder/f"{name}-{_key(name, inputs, code)}.npz"
    try:
        with np.load(path, allow_pickle=False) as saved:
            out = _unpack(json.loads(str(saved["plan"])), [saved[f"a{i}"] for i in range(len(saved.files)-1)])
        os.utime(path)
        return out
    except Exception:                                   # Not there yet, or damaged. Then it is made again.
        pass
    out, arrays = work(), []
    plan = json.dumps(_pack(out, arrays))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".", suffix=".partial", delete=False) as file:
            np.savez_compressed(file, plan=np.array(plan), **{f"a{i}": a for i, a in enumerate(arrays)})
        os.replace(file.name, path)                     # Several shots may be built at once.
        for old in sorted(folder.glob("[!.]*.npz"), key=lambda p: p.stat().st_mtime)[:-MOST]:
            old.unlink(missing_ok=True)
    except OSError:                                     # A full disk only costs time.
        pass
    return out
