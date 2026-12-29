#!/usr/bin/env bash
# Keeps images in Docker on this machine, so rebuilding the cluster does not download them again.
set -euo pipefail

CLUSTER=$1
APP_IMAGE=$2
IMAGES=$(cat platform/images.txt)
BUILD_IMAGE=$(awk '/^FROM golang/ { print $2 }' app/Dockerfile)

for image in $BUILD_IMAGE $IMAGES; do
  for attempt in $(seq 1 20); do
    docker image inspect "$image" >/dev/null 2>&1 && break
    echo "Downloading $image (attempt $attempt)"
    docker pull --quiet "$image" >/dev/null || sleep 10
  done
  docker image inspect "$image" >/dev/null
done

docker build --quiet --provenance=false --tag "$APP_IMAGE" app

# "kind load" fails here because Docker keeps only this machine's version of a multi-platform image.
pids=()
for node in $(kind get nodes --name "$CLUSTER"); do
  # shellcheck disable=SC2086
  docker save $IMAGES "$APP_IMAGE" |
    docker exec --privileged -i "$node" ctr --namespace=k8s.io images import --digests --snapshotter=overlayfs - >/dev/null &
  pids+=($!)
done
for pid in "${pids[@]}"; do wait "$pid"; done
echo "Images loaded"
