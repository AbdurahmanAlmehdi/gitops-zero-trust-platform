# GitOps Zero-Trust Platform

A Kubernetes environment that deploys from Git, reverts manual changes, and blocks service-to-service traffic unless it is explicitly allowed.

Graduation project, Department of Software Engineering, College of Electronic Technology, Tripoli.

## Run it

You need Docker, [kind](https://kind.sigs.k8s.io), kubectl and Helm.

```bash
make up
```

This creates a three-node cluster, installs Calico and Argo CD, connects Argo CD to this repository, and checks that network policies are really enforced. The first run downloads the images, which can take a while. Later runs reuse them.

It also starts the same gas cylinder booking service twice. The service is fictional and all its data is fake.

| Copy | Address | Deployed by |
|---|---|---|
| Plain | http://localhost:8081 | One manual `kubectl apply` |
| Protected | http://localhost:8082 | Argo CD, from this repository |

Booking starts closed. To open it, set `BOOKING_OPEN=true` in `deploy/base/booking.env` and push to `main`. Argo CD updates the protected copy by itself.

Argo CD opens at http://localhost:8080. The username is `admin`, and this prints the password:

```bash
make argocd-password
```

To use `kubectl` with this cluster, run `export KUBECONFIG=$PWD/.kubeconfig` first. Remove everything with `make down`.

## Layout

| Folder | Contents |
|---|---|
| `app/` | The booking service: website, booking, citizens and notices |
| `platform/` | The cluster, Calico and Argo CD |
| `deploy/` | What Argo CD deploys from Git |
| `scripts/` | Checks |
