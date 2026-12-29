CLUSTER := gitops-zero-trust
NODE_IMAGE := kindest/node:v1.36.1@sha256:3489c7674813ba5d8b1a9977baea8a6e553784dab7b84759d1014dbd78f7ebd5
CALICO_VERSION := v3.33.1
CALICO_URL := https://raw.githubusercontent.com/projectcalico/calico/$(CALICO_VERSION)/manifests
ARGOCD_CHART := 10.20.14
APP_IMAGE := gas-booking:v2
REVISION ?= main

export KUBECONFIG := $(CURDIR)/.kubeconfig

.PHONY: up cluster images calico metrics argocd mirror root plain verify drift network rush argocd-password down

up: cluster images calico metrics argocd mirror root plain verify ## Build everything from nothing

cluster: ## Create the cluster
	@kind get clusters 2>/dev/null | grep -qx $(CLUSTER) || \
		kind create cluster --name $(CLUSTER) --image $(NODE_IMAGE) --config platform/kind/cluster.yaml

images: ## Build the booking image, download the others once, and load them all
	./scripts/load-images.sh $(CLUSTER) $(APP_IMAGE)

calico: ## Install Calico and wait for the nodes
	kubectl apply --server-side --force-conflicts -f $(CALICO_URL)/operator-crds.yaml >/dev/null
	kubectl apply --server-side --force-conflicts -f $(CALICO_URL)/tigera-operator.yaml >/dev/null
	kubectl wait --for=condition=Established crd/installations.operator.tigera.io --timeout=60s
	kubectl apply -f platform/calico/installation.yaml
	kubectl wait --for=condition=Ready nodes --all --timeout=20m

metrics: ## Install metrics-server, which the autoscaler reads
	kubectl apply -k platform/metrics-server >/dev/null
	kubectl -n kube-system rollout status deployment/metrics-server --timeout=5m

argocd: ## Install Argo CD
	helm upgrade --install argocd oci://ghcr.io/argoproj/argo-helm/argo-cd --version $(ARGOCD_CHART) \
		--namespace argocd --create-namespace --values platform/argocd/values.yaml --wait --timeout 20m >/dev/null

mirror: ## Keep a copy of this repository inside the cluster
	kubectl apply -f platform/git-mirror/mirror.yaml
	kubectl -n git-mirror rollout status deployment/git-mirror --timeout=5m

root: ## Hand the cluster over to Git
	sed 's|targetRevision: main|targetRevision: $(REVISION)|; s|value: main|value: $(REVISION)|' platform/argocd/root.yaml | kubectl apply -f -
	kubectl -n argocd wait application/root --for=jsonpath='{.status.sync.status}'=Synced --timeout=120s
	kubectl -n argocd wait application/booking --for=jsonpath='{.status.health.status}'=Healthy --timeout=5m

plain: ## Deploy the plain copy by hand, once
	kubectl apply -k deploy/overlays/plain
	kubectl -n booking-plain wait deployment --all --for=condition=Available --timeout=5m

verify: ## Prove that network policies are enforced
	./scripts/verify-network.sh

drift: ## Make five kinds of manual change and time how long each takes to be reverted
	./experiments/drift.py $(ARGS)

network: ## Try every network path in both copies
	./experiments/network.py $(ARGS)

rush: ## Send a rush of bookings to both copies
	./experiments/rush.py $(ARGS)

argocd-password: ## Print the Argo CD admin password
	@kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d && echo

down: ## Delete the cluster
	kind delete cluster --name $(CLUSTER)
