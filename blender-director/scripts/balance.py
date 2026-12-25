"""Check film-aligned stems and optionally publish a new, explicitly balanced WAV."""
from array import array
from contextlib import ExitStack
import argparse
import json
import math
import operator
import os
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media  # noqa: E402


RATE = 48000
PCM = ("-ar", str(RATE), "-ac", "2", "-f", "f32le" if sys.byteorder == "little" else "f32be")


def db(amplitude):
    return round(20 * math.log10(amplitude), 3) if amplitude else None


class Meter:
    """Streaming stereo RMS and earliest absolute peak on either channel."""
    def __init__(self):
        self.energy = self.peak = 0.0
        self.count = 0
        self.sample = None

    def add(self, data, start):
        power = sum(map(operator.mul, data, data))
        if not math.isfinite(power):
            raise ValueError("Non-finite samples in audio")
        self.energy += power
        self.count += len(data)
        lo, hi = min(data), max(data)
        peak = max(abs(lo), abs(hi))
        if peak > self.peak:
            self.peak = peak
            self.sample = start + next(i for i, x in enumerate(data) if abs(x) == peak) // 2

    def result(self, fps):
        # Whole frames begin at round((frame - 1) * RATE / fps).
        f = None if self.sample is None else (2*self.sample + 1)*fps // (2*RATE) + 1
        return dict(rms_dbfs=db(math.sqrt(self.energy / self.count)),
                    peak_dbfs=db(self.peak), peak_frame=f)


def fields(row, allowed):
    if not isinstance(row, dict) or set(row) - set(allowed.split()):
        raise ValueError(f"Expected a JSON object with fields from {allowed}")


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Expected a number from {low} to {high}, got {value!r}")
    return value


def prepare(plan):
    fields(plan, "fps frames stems windows ceiling_dbfs ramp_ms reference_tolerance_db")
    fps, frames = plan.get("fps"), plan.get("frames")
    if type(fps) is not int or not 1 <= fps <= 120 or type(frames) is not int or frames < 1:
        raise ValueError("Use an integer fps from 1 to 120 and a positive integer frame count")
    number(plan.get("ceiling_dbfs", -1), -100, 0)
    number(plan.get("reference_tolerance_db", 3), 0, 200)
    ramp = round(number(plan.get("ramp_ms", 5), 0, 10000) * RATE / 1000)
    stems = plan.get("stems")
    if not isinstance(stems, dict) or not stems:
        raise ValueError("Name at least one audio stem")
    gains = {}
    for name, stem in stems.items():
        fields(stem, "path reference locked gain_db")
        if (not name or not isinstance(stem.get("path"), str) or not stem["path"]
                or ("reference" in stem and not isinstance(stem["reference"], str))
                or type(stem.get("locked", True)) is not bool):
            raise ValueError("Each stem needs a name, a path and an optional boolean locked")
        gains[name] = []
        if stem.get("locked", True) and stem.get("gain_db", 0):
            raise ValueError(f"Cannot adjust locked stem {name}")
        number(stem.get("gain_db", 0), -120, 36)
    if not isinstance(plan.get("windows", []), list):
        raise ValueError("Provide windows as an array")
    windows = []
    for w in plan.get("windows", []):
        fields(w, "name start end stem against min_db max_db expect_peak tolerance_ms gain_db")
        name = w.get("stem")
        if name not in stems or ("against" in w and (w["against"] not in stems or w["against"] == name)):
            raise ValueError("Choose a known stem and an optional distinct comparison stem")
        first, last = w.get("start"), w.get("end")
        if type(first) is not int or type(last) is not int or not 1 <= first <= last <= frames:
            raise ValueError("Window outside the film or not in inclusive integer frames")
        if "expect_peak" in w and (type(w["expect_peak"]) is not int or not first <= w["expect_peak"] <= last):
            raise ValueError("Expected peak frame must be in the window")
        if "tolerance_ms" in w and "expect_peak" not in w:
            raise ValueError("Set expect_peak before using tolerance_ms")
        number(w.get("tolerance_ms", 1000/fps), 0, 1000 * frames / fps)
        if number(w.get("min_db", -300), -300, 300) > number(w.get("max_db", 300), -300, 300):
            raise ValueError("Minimum must not exceed maximum")
        start, end = round((first-1)*RATE/fps), round(last*RATE/fps)
        windows.append((start, end, w, {}))
        amount = number(w.get("gain_db", 0), -120, 36)
        if amount:
            if stems[name].get("locked", True):
                raise ValueError(f"Cannot adjust locked stem {name}")
            gains[name].append((start, end, 10**(amount/20), min(ramp, (end-start)//2)))
    for name, cues in gains.items():
        cues.sort()
        if any(a[1] > b[0] for a, b in zip(cues, cues[1:])):
            raise ValueError(f"Overlapping gain windows on {name}")
    return sorted(windows, key=lambda x: x[0]), gains


def apply_gain(data, start, gain, cues):
    """Use one smooth linear-amplitude ramp per cue edge across block boundaries."""
    end = start + len(data)//2
    for lo, hi, level, ramp in cues:
        if lo >= end:
            break
        for i in range(max(start, lo), min(end, hi)):
            weight = min(i-lo, hi-1-i, ramp) / ramp if ramp else 1
            factor = 1 + (level-1)*weight
            j = (i-start)*2
            data[j] *= factor
            data[j+1] *= factor
    if gain:
        factor = 10**(gain/20)
        return array("d", (x * factor for x in data))
    return data


def measure(meters, parts, offset, start, end):
    for label, data in parts.items():
        if label == "after" and data is parts["before"]:
            meters["after"] = meters["before"]
            continue
        piece = data if start == offset and (end-start)*2 == len(data) else data[2*(start-offset):2*(end-offset)]
        meters.setdefault(label, Meter()).add(piece, start)


def summarize(meters, fps, plan, w):
    info = {key: m.result(fps) for key, m in meters.items()}
    flags = []
    level = info["after"]["rms_dbfs"]
    if "reference" in info:
        ref = info["reference"]["rms_dbfs"]
        change = None if level is None or ref is None else round(level-ref, 3)
        info["reference_delta_db"] = change
        if ((level is None) != (ref is None) or
                (change is not None and abs(change) > plan.get("reference_tolerance_db", 3))):
            flags.append("reference_mismatch")
    if "against" in info:
        other = info["against"]["rms_dbfs"]
        if other is None:
            flags.append("silent_comparison")
        level = None if other is None or level is None else round(level-other, 3)
        info["relative_db"] = level
    if info["after"]["rms_dbfs"] is None and ("min_db" in w or "expect_peak" in w):
        flags.append("silent_target")
    if level is not None:
        if level < w.get("min_db", -math.inf):
            flags.append("below_minimum")
        if level > w.get("max_db", math.inf):
            flags.append("above_maximum")
    if "expect_peak" in w:
        target = round((w["expect_peak"]-1)*RATE/fps)
        peak = meters["after"].sample
        delay = None if peak is None else 1000*(peak-target)/RATE
        info["peak_offset_ms"] = None if delay is None else round(delay, 3)
        if delay is not None and abs(delay) > w.get("tolerance_ms", 1000/fps):
            flags.append("peak_off_time")
    info["flags"] = flags
    return info


def analyze(plan, root=".", *, mix=None):
    """Analyze a JSON-compatible plan. Relative stem paths are resolved against root."""
    windows, gains = prepare(plan)
    fps, frames, stems = plan["fps"], plan["frames"], plan["stems"]
    samples = round(frames * RATE / fps)
    ceiling = plan.get("ceiling_dbfs", -1)
    if mix is not None:
        mix = Path(mix)
        if mix.suffix.lower() != ".wav":
            raise ValueError("Choose a new WAV destination")
        if mix.exists() or mix.is_symlink():
            raise FileExistsError(mix)
        mix.parent.mkdir(parents=True, exist_ok=True)

    tracks = {name: {} for name in stems}
    master = Meter()
    with ExitStack() as stack:
        # One decoder per stem, including comparison tracks. No film-length PCM buffers.
        readers = {}
        for name, stem in stems.items():
            for field in ("path", "reference"):
                if field in stem:
                    path = (Path(root) / stem[field]).resolve(strict=True)
                    if not path.is_file():
                        raise ValueError(f"Expected a local file for {name}")
                    command = [*media.command(), "-protocol_whitelist", "file", "-i", str(path), "-map", "0:a:0", *PCM, "-"]
                    readers[name, field] = stack.enter_context(subprocess.Popen(command, stdout=subprocess.PIPE))
        if mix is not None:
            folder = stack.enter_context(tempfile.TemporaryDirectory(dir=mix.parent))
            output = Path(folder) / "mix.wav"
            command = [*media.command(), *PCM, "-i", "-", "-c:a", "pcm_s24le", "-rf64", "auto", str(output)]
            writer = stack.enter_context(subprocess.Popen(command, stdin=subprocess.PIPE))

        pending = iter(windows)
        following = next(pending, None)
        active = []
        for offset in range(0, samples, RATE):
            end = min(samples, offset + RATE)
            active = [w for w in active if w[1] > offset]
            while following and following[0] < end:
                active.append(following)
                following = next(pending, None)
            summed = [0.] * ((end-offset)*2)
            for name, stem in stems.items():
                parts = {}
                for field, label in (("path", "before"), ("reference", "reference")):
                    if field in stem:
                        raw = readers[name, field].stdout.read(8*(end-offset))
                        if len(raw) != 8*(end-offset):
                            raise ValueError(f"{name} {field} ends early. Supply a full-length aligned stem.")
                        parts[label] = array("f", raw)
                gain = stem.get("gain_db", 0)
                parts["after"] = (apply_gain(parts["before"][:], offset, gain, gains[name])
                                  if gain or gains[name] else parts["before"])
                measure(tracks[name], parts, offset, offset, end)
                summed = list(map(operator.add, summed, parts["after"]))
                for lo, hi, w, meters in active:
                    first, last = max(offset, lo), min(end, hi)
                    if w["stem"] == name:
                        relevant = parts
                    elif w.get("against") == name:
                        relevant = {"against": parts["after"]}
                    else:
                        continue
                    measure(meters, relevant, offset, first, last)
            master.add(summed, offset)
            if mix is not None:
                writer.stdin.write(array("f", summed).tobytes())
        for (name, field), reader in readers.items():
            if reader.stdout.read(1):
                raise ValueError(f"{name} {field} extends beyond the plan. Check alignment.")
            if reader.wait():
                raise ValueError(f"Could not decode {name} {field}")
        if mix is not None:
            writer.stdin.close()
            if writer.wait():
                raise ValueError("Could not encode WAV")
        safe = master.peak <= 10**(ceiling/20) and master.peak < 1
        report = dict(fps=fps, frames=frames, samples=samples, sample_rate=RATE, ceiling_dbfs=ceiling,
                      mix=master.result(fps), within_ceiling=safe,
                      stems={k: dict(locked=stems[k].get("locked", True),
                                     gain_db=stems[k].get("gain_db", 0),
                                     **summarize(m, fps, plan, {})) for k, m in tracks.items()},
                      windows=[dict(window=w, **summarize(m, fps, plan, w)) for _, _, w, m in windows])
        if mix is not None:
            if not safe:
                raise ValueError(f"Mix exceeds {ceiling} dBFS ceiling. Reduce unlocked gains and retry.")
            # Publish the completed temporary file only if the destination is still absent.
            os.link(output, mix)
            report["output"] = str(mix)
        return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("--report", type=Path, help="New JSON file. Defaults to stdout.")
    cli.add_argument("--mix", type=Path, help="Optional new 48 kHz stereo WAV.")
    args = cli.parse_args()
    if args.report and (args.report.suffix.lower() != ".json" or args.report.exists() or args.report.is_symlink()):
        cli.error("Choose a new report .json path")
    try:
        report = analyze(json.loads(args.plan.read_text()), args.plan.parent, mix=args.mix)
    except (OSError, ValueError) as error:
        cli.error(str(error))
    result = json.dumps(report, allow_nan=False, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x") as f:
            print(result, file=f)
    else:
        print(result)


if __name__ == "__main__":
    main()
