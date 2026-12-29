package main

import (
	_ "embed"
	"encoding/json"
	"log"
	"net/http"
)

type citizen struct {
	NationalID string `json:"nationalId"`
	Name       string `json:"name"`
	Phone      string `json:"phone"`
	City       string `json:"city"`
}

//go:embed citizens.json
var citizensFile []byte

// Every caller is trusted, as is common on internal networks. The hack scene depends on it.
func citizens(mux *http.ServeMux) {
	var records []citizen
	if err := json.Unmarshal(citizensFile, &records); err != nil {
		log.Fatal(err)
	}
	byID := make(map[string]citizen, len(records))
	for _, record := range records {
		byID[record.NationalID] = record
	}

	mux.HandleFunc("GET /citizens", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, records)
	})
	mux.HandleFunc("GET /citizens/{id}", func(w http.ResponseWriter, r *http.Request) {
		record, found := byID[r.PathValue("id")]
		if !found {
			writeError(w, http.StatusNotFound, "unknown_citizen")
			return
		}
		writeJSON(w, http.StatusOK, record)
	})
}
