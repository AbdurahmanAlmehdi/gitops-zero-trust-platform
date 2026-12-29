FROM golang:1.26-alpine@sha256:4d2cf55d41880773be5cf6ad35fbdd53d3555d44e476a7892594482eac973bbe AS build
WORKDIR /src
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /gas-booking .

FROM scratch
COPY --from=build /gas-booking /gas-booking
USER 65532:65532
ENTRYPOINT ["/gas-booking"]
