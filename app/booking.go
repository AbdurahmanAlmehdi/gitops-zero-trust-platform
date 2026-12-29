package main

import (
	"context"
	"crypto/pbkdf2"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"regexp"
	"strconv"
	"time"
)

var nationalID = regexp.MustCompile(`^\d{12}$`)

type bookingRequest struct {
	NationalID string `json:"nationalId"`
	Center     string `json:"center"`
}

type receipt struct {
	Reference string `json:"reference"`
	Name      string `json:"name"`
	Center    string `json:"center"`
}

func booking(mux *http.ServeMux) {
	citizensURL := requireEnv("CITIZENS_URL")
	open, err := strconv.ParseBool(requireEnv("BOOKING_OPEN"))
	if err != nil {
		log.Fatalf("BOOKING_OPEN: %v", err)
	}

	mux.HandleFunc("GET /status", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]bool{"open": open})
	})

	mux.HandleFunc("POST /bookings", func(w http.ResponseWriter, r *http.Request) {
		var request bookingRequest
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1024)).Decode(&request); err != nil ||
			!nationalID.MatchString(request.NationalID) || request.Center == "" {
			writeError(w, http.StatusBadRequest, "invalid_request")
			return
		}
		if !open {
			writeError(w, http.StatusForbidden, "closed")
			return
		}

		record, status, err := findCitizen(r, citizensURL, request.NationalID)
		switch {
		case err != nil:
			log.Print(err)
			writeError(w, http.StatusBadGateway, "unavailable")
		case status == http.StatusNotFound:
			writeError(w, http.StatusNotFound, "unknown_citizen")
		case status != http.StatusOK:
			writeError(w, http.StatusBadGateway, "unavailable")
		default:
			number, err := reference(r.Context(), request.NationalID)
			if err != nil {
				writeError(w, http.StatusServiceUnavailable, "unavailable")
				return
			}
			writeJSON(w, http.StatusCreated, receipt{Reference: number, Name: record.Name, Center: request.Center})
		}
	})
}

func findCitizen(r *http.Request, citizensURL, id string) (citizen, int, error) {
	var record citizen
	request, err := http.NewRequestWithContext(r.Context(), http.MethodGet, citizensURL+"/citizens/"+id, nil)
	if err != nil {
		return record, 0, err
	}
	response, err := client.Do(request)
	if err != nil {
		return record, 0, err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return record, response.StatusCode, nil
	}
	return record, response.StatusCode, json.NewDecoder(response.Body).Decode(&record)
}

var hashing = make(chan struct{}, 2)

// Derived from the national ID, so repeating a booking returns the same receipt from any copy of the service.
// The hash is slow on purpose: national IDs are easy to guess, so a fast one could be reversed by trying them all.
func reference(ctx context.Context, id string) (string, error) {
	// Turn people away early when busy. Otherwise they time out halfway and the work is wasted.
	ctx, cancel := context.WithTimeout(ctx, time.Second)
	defer cancel()
	select {
	case hashing <- struct{}{}:
		defer func() { <-hashing }()
	case <-ctx.Done():
		return "", ctx.Err()
	}
	key, err := pbkdf2.Key(sha256.New, id, []byte("gas-booking"), 100_000, 4)
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("%08d", binary.BigEndian.Uint32(key)%100_000_000), nil
}
