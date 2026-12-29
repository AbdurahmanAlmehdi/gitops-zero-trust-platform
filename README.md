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

Argo CD reads a copy of this repository kept inside the cluster and refreshed from GitHub every 5 seconds, so it keeps reverting manual changes when GitHub is unreachable.

Argo CD opens at http://localhost:8080. The username is `admin`, and this prints the password:

```bash
make argocd-password
```

To use `kubectl` with this cluster, run `export KUBECONFIG=$PWD/.kubeconfig` first. Remove everything with `make down`.

## Test drift

This makes five kinds of manual change to the protected copy and times how long each takes to be reverted: the number of copies, the image, a memory limit, a deleted Service and an edited network rule.

```bash
make drift
```

`make drift ARGS=--offline` does the same with GitHub cut off. It needs Python 3.

## Test the network

In the protected copy, everything is blocked except these paths:

| From | To |
|---|---|
| Visitors outside the cluster | website |
| website | booking, notices |
| booking | citizens |
| website, booking | cluster DNS |

This tries every path from inside the real pods of both copies, and checks that nobody can add a network rule by hand:

```bash
make network
```

## Test a rush

The booking service adds copies when it is busy, from 2 up to 8. This sends the same rush to both copies and counts failed bookings. Booking must be open in both, and the plain copy only changes when you run `make plain` again.

```bash
make rush
```

## Layout

| Folder | Contents |
|---|---|
| `app/` | The booking service: website, booking, citizens and notices |
| `platform/` | The cluster, Calico, metrics-server, Argo CD and the Git copy |
| `deploy/` | What Argo CD deploys from Git |
| `scripts/` | Setup and checks |
| `experiments/` | Measurements |
