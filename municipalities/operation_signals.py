"""Operational checks shared by live imports and historical observations.

Only counters leave a check. Missing keys are unknown, not negative findings.
Keep this module importable with the standard library in the archive workflow.
"""

from municipalities import private_home, private_owner

PRIVACY_LABELS = dict.fromkeys(private_home.ITEMS, private_home.LABEL) | {private_owner.ITEM: private_owner.LABEL}

CODES = frozenset(f"OP-{i:02}" for i in range(1, 24))
ACCESS_ERRORS = frozenset({
    "HTTP_401", "HTTP_403", "HTTP_408", "HTTP_429", "TimeoutError", "URLError",
    "ConnectionError", "ConnectionResetError", "ConnectionRefusedError", "ConnectionAbortedError",
    "RemoteDisconnected", "IncompleteRead", "SSLError", "SSLCertVerificationError",
    "gaierror", "robots_denied",
})
GEOMETRY = frozenset({
    "no_crs", "parcel_geometry_invalid", "parcel_ring_repaired", "parcel_nested_shell_repaired",
    "parcel_degenerate_hole_removed", "parcel_invalid_shape_excluded",
})


def merge(*checks):
    """One finding may also be reported by the row check or a previous-version comparison."""
    result = {}
    for check in checks:
        for key, count in check.items():
            result[key] = max(result.get(key, 0), count)
    return result


def check(item, state, issues, *, counts=None, corrections=None, error="", stage="",
          previous=None, id_renumbered=None):
    """Map observed labels and access outcomes to report indicators.

    previous is whether a *nonempty* table was seen in the preceding import.
    No URL, name, coordinates or source values are needed for these checks.
    """
    result = {}
    counts = counts or {}
    if state in ("ready", "empty", "skipped"):
        result["OP-01"] = int(bool(issues.get("document_only")))
    if issues.get("license_restricted") or issues.get("license_unknown"):
        result["OP-03"] = 1
    elif item == "chiban" and state in ("ready", "empty"):
        result["OP-03"] = 0
    if state in ("ready", "empty"):
        result["OP-07"] = result["OP-19"] = 0
        if item == "chiban":
            result["OP-15"] = int(any(issues.get(label) for label in GEOMETRY))
        elif item not in ("land_number_crosswalk", "roadside_land_value"):
            for key, label in (("OP-09", "rows_before_header"), ("OP-12", "example_row")):
                result[key] = counts.get(label) or issues.get(label, 0)
            result["OP-10"] = int(bool(issues.get("missing_column") or issues.get("other_format")))
        privacy = PRIVACY_LABELS.get(item, private_home.LABEL)
        if item in PRIVACY_LABELS and corrections is not None:
            result["OP-04"] = int(bool(corrections.get(privacy) or issues.get(privacy)))
        elif issues.get(privacy):
            result["OP-04"] = 1
    if state in ("failed", "request_failed") and stage in ("discovery", "download"):
        if error in ACCESS_ERRORS or error.startswith("HTTP_5"):
            result["OP-07"] = 1
        if stage == "download" and error in ("HTTP_404", "HTTP_410"):
            result["OP-19"] = 1
    if previous and state in ("not_found", "empty", "ready"):
        if state != "ready":
            result["OP-08"] = 1
        if state != "not_found":
            result["OP-22"] = int(state == "empty")
    if id_renumbered is not None:
        result["OP-18"] = id_renumbered
    return result
