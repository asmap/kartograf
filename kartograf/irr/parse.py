import codecs
from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Dict

from kartograf.bogon import (
    is_bogon_pfx,
    is_bogon_asn,
    is_out_of_encoding_range,
)
from kartograf.prune import prune_entries
from kartograf.timed import timed
from kartograf.util import parse_pfx, rir_from_str


@timed
def parse_irr(context):
    irr_res = Path(context.out_dir_irr) / "irr_final.txt"

    irr_files = [path for path in Path(context.out_dir_irr).rglob('*')
                 if os.path.isfile(path)
                 and (os.path.splitext(path)[1] != ".gz")]

    context.cleanup_out_files += irr_files
    output_cache: Dict[str, str] = {}

    for file in irr_files:
        # We need to know the RIR of the file to check if it is equal to the
        # source later. Only look at the file name, the rest of the path can
        # contain any directory names, for example "sharing" contains "arin".
        rir = rir_from_str(file.name)

        with codecs.open(file, 'r', encoding='ISO-8859-1') as f:
            lines = f.readlines()

        entry_list = []
        current_entry = {}
        prev_count = len(output_cache)

        # Parse the RPSL objects in the IRR DB into Python Dicts
        for line in lines:
            if not line.strip():
                if current_entry:
                    entry_list.append(current_entry)
                    current_entry = {}
            else:
                if ":" in line:
                    k, v = line.strip().split(':', 1)
                    current_entry[k.strip()] = v.strip()

        # Do not lose the final object when the file lacks a trailing blank line.
        if current_entry:
            entry_list.append(current_entry)

        for entry in entry_list:
            is_complete = all(k in entry for k in ("origin", "source"))
            has_route = any(k in entry for k in ("route", "route6"))
            if is_complete and has_route:
                # Some RIRs mirror some other RIRs in their DBs, ignore the
                # mirrored entries
                if entry["source"] == rir:
                    # Sometimes there are comments in the origin field, remove
                    # these
                    origin = entry["origin"].split(" #", 1)[0].upper()
                    if "route" in entry:
                        route = entry["route"]
                    elif "route6" in entry:
                        route = entry["route6"]
                    else:
                        continue

                    parsed_route = parse_pfx(route)
                    if not parsed_route:
                        context.debug(f"Could not parse prefix from line: {route}")
                        continue

                    # AFRINIC and LACNIC appear to not use last modified anymore
                    last_modified = entry.get("last-modified", "2009-01-03T19:15:05Z")
                    last_modified = datetime.strptime(last_modified, '%Y-%m-%dT%H:%M:%SZ')
                    last_modified = last_modified.replace(tzinfo=timezone.utc)
                    last_modified = last_modified.timestamp()

                    # Bogon prefixes and ASNs are excluded since they can not
                    # be used for routing.
                    if is_bogon_pfx(parsed_route):
                        context.debug(f"IRR: parser encountered a bogon route: {parsed_route}")
                        continue
                    if is_bogon_asn(origin):
                        context.debug(f"IRR: parser encountered a bogon ASN: {origin}")
                        continue

                    if context.max_encode and is_out_of_encoding_range(origin, context.max_encode):
                        continue

                    # There are duplicates and multiple entries for some
                    # prefixes in the IRR DBs, so we need to deal with them
                    # here.
                    if output_cache.get(parsed_route):
                        [old_origin, old_last_modified] = output_cache[parsed_route]

                        # If there are two entries for the same prefix, we
                        # prefer the one with the newer last-modified date.
                        if int(last_modified) > int(old_last_modified):
                            output_cache[parsed_route] = [origin, last_modified]

                        # If the last-modified date is the same, we use the
                        # lower ASN as a deterministic tie-breaker.
                        if int(last_modified) == int(old_last_modified):
                            if int(origin[2:]) < int(old_origin[2:]):
                                output_cache[parsed_route] = [origin, last_modified]

                    else:
                        output_cache[parsed_route] = [origin, last_modified]

        print(f"Parsed {file.name}, found: {len(output_cache) - prev_count}")

    print("Found valid, unique entries:", len(output_cache))

    entries = [(route, origin) for route, [origin, _] in output_cache.items()]
    entries, pruned = prune_entries(entries)
    print(f"Redundant entries pruned: {pruned}")

    with open(irr_res, "a+") as irr:
        for route, origin in entries:
            irr.write(f"{route} {origin}\n")
