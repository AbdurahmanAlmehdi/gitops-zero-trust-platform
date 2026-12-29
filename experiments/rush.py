#!/usr/bin/env python3
"""Send the same rush of bookings to both copies and record failures and the number of running copies.

Booking must be open in both copies.
"""
import argparse
import collections
import concurrent.futures
import csv
import json
import queue
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

SITES = {"plain": "http://localhost:8081", "protected": "http://localhost:8082"}
BOOKING = json.dumps({"nationalId": "900000000001", "center": "طرابلس"}).encode()


def is_open(site):
    with urllib.request.urlopen(site + "/api/status", timeout=5) as response:
        return json.load(response)["open"]


def book(name):
    request = urllib.request.Request(SITES[name] + "/api/bookings", BOOKING, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return name, response.status == 201
    except (urllib.error.URLError, OSError):
        return name, False


def ready_copies(name):
    result = subprocess.run(
        ["kubectl", "-n", f"booking-{name}", "get", "deployment", "booking", "-o", "jsonpath={.status.readyReplicas}"],
        check=True, capture_output=True, text=True,
    )
    return int(result.stdout or 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rate", type=int, default=50, help="bookings per second, for each copy")
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--output", help="write one row for every 5 seconds to this CSV file")
    options = parser.parse_args()

    for name, site in SITES.items():
        if not is_open(site):
            sys.exit(f"Booking is closed in the {name} copy.")

    step = 5
    rows = []
    finished = queue.SimpleQueue()
    totals = {name: collections.Counter() for name in SITES}
    first = ready_copies("protected")
    scaled_at = None
    print(f"{'time':>5}  {'plain':<24}{'protected':<24}")
    with concurrent.futures.ThreadPoolExecutor(options.rate * 10) as pool:
        start = time.monotonic()

        def send():
            for number in range(options.rate * options.seconds):
                time.sleep(max(0, start + number / options.rate - time.monotonic()))
                for name in SITES:
                    pool.submit(book, name).add_done_callback(lambda future: finished.put(future.result()))

        sender = threading.Thread(target=send)
        sender.start()
        # The last bookings may take up to 5 seconds to finish.
        for tick in range(step, options.seconds + 2 * step, step):
            time.sleep(max(0, start + tick - time.monotonic()))
            counts = {name: collections.Counter() for name in SITES}
            while not finished.empty():
                name, succeeded = finished.get()
                counts[name][succeeded] += 1
                totals[name][succeeded] += 1
            copies = {name: ready_copies(name) for name in SITES}
            elapsed = round(time.monotonic() - start)
            if scaled_at is None and copies["protected"] > first:
                scaled_at = elapsed
            rows += [(elapsed, name, copies[name], counts[name][True], counts[name][False]) for name in SITES]
            print(f"{elapsed:>4}s  " + "".join(
                f"{f'{copies[n]} copies, {counts[n][False]} failed':<24}" for n in SITES), flush=True)
        sender.join()

    if options.output:
        with open(options.output, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["seconds", "copy", "ready_copies", "succeeded", "failed"])
            writer.writerows(rows)

    print()
    for name, count in totals.items():
        print(f"{name}: {count[False]} of {count.total()} bookings failed")
    print(f"First extra copy ready within {scaled_at} s" if scaled_at else "The protected copy did not scale.")
    sys.exit(scaled_at is None)


if __name__ == "__main__":
    main()
