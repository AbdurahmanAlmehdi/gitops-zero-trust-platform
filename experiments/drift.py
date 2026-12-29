#!/usr/bin/env python3
"""Change the protected copy by hand and time how long Argo CD takes to revert it.

Times come from Kubernetes change events: from the event that shows the manual
change to the event that shows the declared value again.
"""
import argparse
import contextlib
import csv
import datetime
import json
import math
import queue
import statistics
import subprocess
import sys
import threading
import time

NAMESPACE = "booking-protected"
TIMEOUT = 60
# Longer than Argo CD's 5 second limit between repairs, so trials do not affect each other.
SETTLE = 7

OFFLINE_POLICY = {
    "apiVersion": "networking.k8s.io/v1",
    "kind": "NetworkPolicy",
    "metadata": {"name": "offline", "namespace": "argocd"},
    "spec": {
        "podSelector": {},
        "policyTypes": ["Egress"],
        "egress": [{"to": [{"ipBlock": {"cidr": cidr}} for cidr in ("192.168.0.0/16", "10.96.0.0/16", "172.16.0.0/12")]}],
    },
}


def container(obj):
    return obj["spec"]["template"]["spec"]["containers"][0]


def patch(resource, path, value):
    body = json.dumps([{"op": "replace", "path": path, "value": value}])
    return ["patch", resource, "--type=json", "-p", body]


CHANGES = {
    "copies": ("deployment/website", lambda o: o["spec"]["replicas"], patch("deployment/website", "/spec/replicas", 0)),
    "image": (
        "deployment/notices",
        lambda o: container(o)["image"],
        patch("deployment/notices", "/spec/template/spec/containers/0/image", "gas-booking:tampered"),
    ),
    "memory": (
        "deployment/notices",
        lambda o: container(o)["resources"]["limits"]["memory"],
        patch("deployment/notices", "/spec/template/spec/containers/0/resources/limits/memory", "256Mi"),
    ),
    "service": ("service/notices", lambda o: o["spec"]["selector"], ["delete", "service/notices", "--wait=false"]),
    "network": (
        "networkpolicy/citizens",
        lambda o: o["spec"]["ingress"],
        patch("networkpolicy/citizens", "/spec/ingress", [{}]),
    ),
}


def kubectl(*args, namespace=NAMESPACE, stdin=None):
    return subprocess.run(
        ["kubectl", "-n", namespace, *args], check=True, capture_output=True, text=True, input=stdin
    ).stdout


@contextlib.contextmanager
def watch(resource):
    kind, name = resource.split("/")
    process = subprocess.Popen(
        ["kubectl", "-n", NAMESPACE, "get", kind, "--field-selector", f"metadata.name={name}",
         "--watch", "--output-watch-events", "-o", "json"],
        stdout=subprocess.PIPE, bufsize=0,
    )
    events = queue.Queue()

    def read():
        decoder, buffer = json.JSONDecoder(), b""
        while chunk := process.stdout.read(65536):
            now = time.monotonic()
            buffer += chunk
            while buffer.strip():
                try:
                    text = buffer.decode().lstrip()
                    event, end = decoder.raw_decode(text)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    break
                buffer = text[end:].encode()
                events.put((now, event["type"], event["object"]))

    threading.Thread(target=read, daemon=True).start()
    try:
        yield events
    finally:
        process.terminate()
        process.wait()


def trial(kind):
    resource, value, change = CHANGES[kind]
    with watch(resource) as events:
        _, _, current = events.get(timeout=10)
        declared = value(current)
        kubectl(*change)
        changed_at = None
        deadline = time.monotonic() + TIMEOUT
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                now, event, obj = events.get(timeout=remaining)
            except queue.Empty:
                break
            matches = event != "DELETED" and value(obj) == declared
            if changed_at is None and not matches:
                changed_at = now
            elif changed_at is not None and matches:
                return now - changed_at
    if changed_at is None:
        sys.exit(f"The {kind} change never reached the cluster, so there was nothing to revert.")
    return None


def github_reachable(namespace, workload):
    command = ["exec", workload, "--", "timeout", "5", "git", "ls-remote",
               "https://github.com/AbdurahmanAlmehdi/gitops-zero-trust-platform.git", "HEAD"]
    try:
        kubectl(*command, namespace=namespace)
        return True
    except subprocess.CalledProcessError:
        return False


@contextlib.contextmanager
def offline(wait):
    targets = [("argocd", "deployment/argocd-repo-server"), ("git-mirror", "deployment/git-mirror")]
    if not all(github_reachable(*target) for target in targets):
        sys.exit("GitHub is already unreachable, so cutting it off would prove nothing.")
    try:
        kubectl("apply", "-f", "-", namespace="argocd", stdin=json.dumps(OFFLINE_POLICY))
        kubectl(*patch("networkpolicy/git-mirror", "/spec/egress", []), namespace="git-mirror")
        time.sleep(3)
        if any(github_reachable(*target) for target in targets):
            sys.exit("GitHub is still reachable.")
        print(f"GitHub is cut off. Waiting {wait} seconds for Argo CD's cache to expire.", flush=True)
        time.sleep(wait)
        yield
    finally:
        kubectl("delete", "networkpolicy", "offline", "--ignore-not-found", namespace="argocd")
        kubectl("apply", "-f", "platform/git-mirror/mirror.yaml", namespace="git-mirror")


def percentile(values, fraction):
    return sorted(values)[math.ceil(fraction * len(values)) - 1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=1, help="trials of each kind")
    parser.add_argument("--kinds", nargs="+", choices=CHANGES, default=list(CHANGES))
    parser.add_argument("--offline", action="store_true", help="cut the cluster off from GitHub first")
    parser.add_argument("--wait", type=int, default=60, help="seconds to wait after cutting off GitHub")
    parser.add_argument("--output", help="write every trial to this CSV file")
    options = parser.parse_args()

    rows = []
    with offline(options.wait) if options.offline else contextlib.nullcontext():
        for number in range(1, options.trials + 1):
            for kind in options.kinds:
                seconds = trial(kind)
                rows.append((datetime.datetime.now().astimezone().isoformat(timespec="seconds"), number, kind, seconds))
                print(f"{number:>3}  {kind:<8} {'NOT reverted' if seconds is None else f'{seconds:.2f} s'}", flush=True)
                time.sleep(SETTLE)

    if options.output:
        with open(options.output, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["time", "trial", "kind", "seconds"])
            writer.writerows(rows)

    times = [seconds for *_, seconds in rows if seconds is not None]
    print(f"\nReverted {len(times)} of {len(rows)}")
    if times:
        print(f"Median {statistics.median(times):.2f} s, 95th percentile {percentile(times, .95):.2f} s, longest {max(times):.2f} s")
    sys.exit(len(times) != len(rows))


if __name__ == "__main__":
    main()
