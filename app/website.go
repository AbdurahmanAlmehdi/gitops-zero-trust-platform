package main

import (
	"embed"
	"io"
	"io/fs"
	"log"
	"net/http"
	"net/url"
)

//go:embed web
var webFiles embed.FS

func website(mux *http.ServeMux) {
	bookingURL := requireEnv("BOOKING_URL")
	noticesURL := requireEnv("NOTICES_URL")

	pages, err := fs.Sub(webFiles, "web")
	if err != nil {
		log.Fatal(err)
	}
	mux.Handle("GET /", http.FileServerFS(pages))

	mux.HandleFunc("GET /api/status", func(w http.ResponseWriter, r *http.Request) {
		relay(w, r, bookingURL+"/status")
	})
	mux.HandleFunc("POST /api/bookings", func(w http.ResponseWriter, r *http.Request) {
		relay(w, r, bookingURL+"/bookings")
	})
	mux.HandleFunc("GET /api/notices", func(w http.ResponseWriter, r *http.Request) {
		relay(w, r, noticesURL+"/notices")
	})
	mux.HandleFunc("GET /notices/image", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Security-Policy", "sandbox")
		relay(w, r, noticesURL+"/image?url="+url.QueryEscape(r.URL.Query().Get("url")))
	})
}

func relay(w http.ResponseWriter, r *http.Request, target string) {
	request, err := http.NewRequestWithContext(r.Context(), r.Method, target, r.Body)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_request")
		return
	}
	response, err := client.Do(request)
	if err != nil {
		log.Print(err)
		writeError(w, http.StatusBadGateway, "unavailable")
		return
	}
	defer response.Body.Close()
	w.Header().Set("Content-Type", response.Header.Get("Content-Type"))
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(response.StatusCode)
	if _, err := io.Copy(w, response.Body); err != nil {
		log.Print(err)
	}
}
