#!/usr/bin/env python3
"""Try every network path in both copies and compare the result with what is declared.

Connections are made from inside the real pods, using a temporary debug container.
The tested pods are replaced afterwards.
"""
import argparse
import concurrent.futures
import csv
import json
import subprocess
import sys
import time

IMAGE = "registry.k8s.io/e2e-test-images/agnhost:2.53"
SERVICES = ["website", "booking", "citizens", "notices"]
ALLOWED = {("website", "booking"), ("website", "notices"), ("booking", "citizens")}
INTERNET = "1.1.1.1:443"
PLAIN, PROTECTED = "booking-plain", "booking-protected"
RESTRICTED = {
    "runAsNonRoot": True,
    "runAsUser": 65532,
    "allowPrivilegeEscalation": False,
    "capabilities": {"drop": ["ALL"]},
    "seccompProfile": {"type": "RuntimeDefault"},
}
PROBE = {"name": "probe", "image": IMAGE, "args": ["pause"], "securityContext": RESTRICTED}
ALLOW_ALL = {"podSelector": {}, "ingress": [{}], "egress": [{}], "policyTypes": ["Ingress", "Egress"]}


def kubectl(*args, stdin=None, check=True):
    return subprocess.run(["kubectl", *args], check=check, capture_output=True, text=True, input=stdin)


def running_pods(namespace):
    pods = json.loads(kubectl("-n", namespace, "get", "pods", "-o", "json").stdout)["items"]
    ready = [
        pod for pod in pods
        if "deletionTimestamp" not in pod["metadata"]
        and any(c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", []))
    ]
    return {service: next(p for p in ready if p["metadata"]["labels"].get("app") == service) for service in SERVICES}


def add_probe(namespace, pod):
    pod["spec"].setdefault("ephemeralContainers", []).append(PROBE)
    name = pod["metadata"]["name"]
    kubectl("replace", "--raw", f"/api/v1/namespaces/{namespace}/pods/{name}/ephemeralcontainers",
            "-f", "-", stdin=json.dumps(pod))


def start_unknown(namespace):
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": "unknown", "namespace": namespace},
        "spec": {"automountServiceAccountToken": False, "containers": [PROBE]},
    }
    kubectl("apply", "-f", "-", stdin=json.dumps(pod))


def connects(namespace, pod, address, attempts):
    for _ in range(attempts):
        result = kubectl("-n", namespace, "exec", pod, "-c", "probe", "--",
                         "/agnhost", "connect", address, "--timeout=2s", check=False)
        if result.returncode == 0:
            return "allowed"
        if "TIMEOUT" not in result.stderr and "REFUSED" not in result.stderr:
            sys.exit(f"Could not test {namespace}/{pod} to {address}: {result.stderr.strip()}")
    return "blocked"


def wait_for_probes(sources):
    deadline = time.monotonic() + 60
    for namespace, pod in sources:
        while kubectl("-n", namespace, "exec", pod, "-c", "probe", "--", "/agnhost", "--help", check=False).returncode:
            if time.monotonic() > deadline:
                sys.exit(f"The probe in {namespace}/{pod} did not start.")
            time.sleep(1)


def test_paths():
    pods = {namespace: running_pods(namespace) for namespace in (PLAIN, PROTECTED)}
    sources = {}
    try:
        for namespace, services in pods.items():
            start_unknown(namespace)
            sources[namespace, "unknown pod"] = "unknown"
            for service, pod in services.items():
                add_probe(namespace, pod)
                sources[namespace, service] = pod["metadata"]["name"]
        wait_for_probes([(namespace, pod) for (namespace, _), pod in sources.items()])

        paths = []
        for (namespace, source), pod in sources.items():
            for target in SERVICES:
                if target != source:
                    expected = "allowed" if namespace == PLAIN or (source, target) in ALLOWED else "blocked"
                    address = pods[namespace][target]["status"]["podIP"] + ":8080"
                    paths.append((namespace, source, target, expected, pod, address))
            expected = "allowed" if namespace == PLAIN else "blocked"
            paths.append((namespace, source, "internet", expected, pod, INTERNET))
        for target in SERVICES:
            address = pods[PROTECTED][target]["status"]["podIP"] + ":8080"
            paths.append((PLAIN, "unknown pod", f"protected {target}", "blocked", "unknown", address))

        def run(path):
            namespace, source, target, expected, pod, address = path
            return namespace, source, target, expected, connects(namespace, pod, address, 3 if expected == "allowed" else 2)

        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            return list(pool.map(run, paths))
    finally:
        for namespace in pods:
            names = [pod for (source, _), pod in sources.items() if source == namespace]
            if names:
                kubectl("-n", namespace, "delete", "pod", *names, "--ignore-not-found")
            for service in SERVICES:
                kubectl("-n", namespace, "rollout", "status", f"deployment/{service}", "--timeout=120s")


def test_new_rules():
    rules = [
        ("networking.k8s.io/v1", "NetworkPolicy", PLAIN, ALLOW_ALL, "allowed"),
        ("networking.k8s.io/v1", "NetworkPolicy", PROTECTED, ALLOW_ALL, "blocked"),
        ("crd.projectcalico.org/v1", "NetworkPolicy", PROTECTED,
         {"selector": "all()", "types": ["Ingress"], "ingress": [{"action": "Allow"}]}, "blocked"),
        ("crd.projectcalico.org/v1", "GlobalNetworkPolicy", None,
         {"selector": "all()", "order": 1, "types": ["Ingress"], "ingress": [{"action": "Allow"}]}, "blocked"),
        ("crd.projectcalico.org/v1", "Tier", None, {"order": 1}, "blocked"),
    ]
    results = []
    for version, kind, namespace, spec, expected in rules:
        metadata = {"name": "made-by-hand"} | ({"namespace": namespace} if namespace else {})
        body = json.dumps({"apiVersion": version, "kind": kind, "metadata": metadata, "spec": spec})
        result = kubectl("create", "--dry-run=server", "-f", "-", stdin=body, check=False)
        if result.returncode and "can only come from Git" not in result.stderr:
            sys.exit(f"Could not test creating a {kind}: {result.stderr.strip()}")
        observed = "blocked" if result.returncode else "allowed"
        results.append((namespace or "whole cluster", "person", f"new {version.split('/')[0]} {kind}", expected, observed))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="write every result to this CSV file")
    options = parser.parse_args()

    results = test_paths() + test_new_rules()
    for copy, source, target, expected, observed in results:
        mark = "ok  " if expected == observed else "FAIL"
        print(f"{mark} {copy:<18} {source:<12} -> {target:<42} {observed}")

    if options.output:
        with open(options.output, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["copy", "source", "target", "expected", "observed"])
            writer.writerows(results)

    correct = sum(expected == observed for *_, expected, observed in results)
    print(f"\n{correct} of {len(results)} behaved as declared")
    sys.exit(correct != len(results))


if __name__ == "__main__":
    main()
