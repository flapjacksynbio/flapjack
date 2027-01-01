"""Distribution readers. Callers choose the event population and channel explicitly."""
import math
import statistics


def summarize(bins, masses):
    """Treat reported RPU bin values as discrete support, not histogram edges."""
    if (not bins or len(bins) != len(masses)
            or any(not math.isfinite(v) or v < 0 for v in bins + masses)
            or any(x >= y for x, y in zip(bins, bins[1:]))):
        raise ValueError("Invalid histogram bins or weights")
    total = math.fsum(masses)
    if not math.isclose(total, 1, abs_tol=1e-7):
        raise ValueError("Expected normalized histogram mass")
    avg = math.fsum(x * w for x, w in zip(bins, masses)) / total
    if avg <= 0:
        raise ValueError("CV is undefined for zero mean")
    sd = math.sqrt(math.fsum(w * (x - avg)**2 for x, w in zip(bins, masses)) / total)
    cumulative = 0
    for median, weight in zip(bins, masses):
        cumulative += weight
        if cumulative >= total / 2:
            break
    return {"Mean fluorescence (RPU)": avg, "Median fluorescence (RPU)": median,
            "Fluorescence SD (RPU)": sd, "Fluorescence CV": sd / avg}


def read_fcs(path, channel):
    """Stored event values only. No gating, compensation or transformations."""
    from flowio import FlowData
    data = FlowData(str(path))
    if data.pnn_labels.count(channel) != 1:
        raise ValueError(f"Expected one {channel!r} channel in {data.pnn_labels}")
    return data.events[data.pnn_labels.index(channel)::data.channel_count]


def event_summary(events):
    """Population statistics for individual observations, including signed values."""
    values = list(map(float, events))
    if not values or not all(map(math.isfinite, values)):
        raise ValueError("Expected finite cytometry events")
    mean = statistics.fmean(values)
    sd = statistics.pstdev(values)
    result = {"mean": mean, "median": statistics.median(values), "sd": sd, "count": len(values)}
    if mean > 0:
        result["cv"] = sd / mean
    return result
