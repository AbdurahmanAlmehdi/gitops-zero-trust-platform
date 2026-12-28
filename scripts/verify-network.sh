#!/usr/bin/env bash
# Kubernetes accepts network policies even when nothing enforces them,
# so this sends real traffic before and after a policy is applied.
set -euo pipefail

NS=network-check
IMAGE=registry.k8s.io/e2e-test-images/agnhost:2.53
failed=0

cleanup() { kubectl delete namespace "$NS" --ignore-not-found --wait=false >/dev/null; }
trap cleanup EXIT

can_connect() {
  kubectl -n "$NS" exec "$1" -- /agnhost connect "$SERVER_IP:8080" --timeout=2s >/dev/null 2>&1
}

expect() {
  local pod=$1 want=$2 got
  for _ in 1 2 3 4 5; do
    if can_connect "$pod"; then got=allowed; else got=blocked; fi
    [ "$got" = "$want" ] && break
    sleep 1
  done
  if [ "$got" = "$want" ]; then
    echo "  ok    $pod -> server is $got"
  else
    echo "  FAIL  $pod -> server is $got, expected $want"
    failed=1
  fi
}

kubectl delete namespace "$NS" --ignore-not-found --wait=true >/dev/null
kubectl create namespace "$NS" >/dev/null
kubectl -n "$NS" run server --image="$IMAGE" -- netexec --http-port=8080 >/dev/null
kubectl -n "$NS" run friend --image="$IMAGE" -- pause >/dev/null
kubectl -n "$NS" run stranger --image="$IMAGE" -- pause >/dev/null
kubectl -n "$NS" wait --for=condition=Ready pod --all --timeout=120s >/dev/null
SERVER_IP=$(kubectl -n "$NS" get pod server -o jsonpath='{.status.podIP}')

echo "No policy:"
expect friend allowed
expect stranger allowed

kubectl -n "$NS" apply -f - >/dev/null <<'YAML'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: default-deny
spec:
  podSelector: {}
  policyTypes: [Ingress]
YAML
echo "Default deny:"
expect friend blocked
expect stranger blocked

kubectl -n "$NS" apply -f - >/dev/null <<'YAML'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-friend
spec:
  podSelector:
    matchLabels: { run: server }
  ingress:
    - from:
        - podSelector:
            matchLabels: { run: friend }
YAML
echo "Default deny, friend allowed:"
expect friend allowed
expect stranger blocked

[ "$failed" -eq 0 ] && echo "PASS: network policies are enforced"
exit "$failed"
