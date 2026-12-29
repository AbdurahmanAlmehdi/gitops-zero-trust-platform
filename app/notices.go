package main

import (
	"embed"
	"io"
	"log"
	"net/http"
)

type notice struct {
	Title string `json:"title"`
	Body  string `json:"body"`
	Image string `json:"image,omitempty"`
}

//go:embed images
var images embed.FS

var currentNotices = []notice{
	{
		Title: "افحص الأسطوانة قبل الاستلام",
		Body:  "تأكد من سلامة الصمام ووجود الغطاء قبل مغادرة مركز التوزيع.",
		Image: "http://localhost:8080/images/valve.svg",
	},
	{
		Title: "أحضر الأسطوانة الفارغة",
		Body:  "يُستبدل كل حجز بأسطوانة فارغة واحدة.",
	},
	{
		Title: "الاستلام خلال ثلاثة أيام",
		Body:  "أظهر رقم الحجز والرقم الوطني عند الاستلام.",
	},
}

func notices(mux *http.ServeMux) {
	mux.HandleFunc("GET /notices", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, currentNotices)
	})
	mux.Handle("GET /images/", http.FileServerFS(images))

	// Deliberately vulnerable to server-side request forgery: it fetches any address it is given.
	mux.HandleFunc("GET /image", func(w http.ResponseWriter, r *http.Request) {
		request, err := http.NewRequestWithContext(r.Context(), http.MethodGet, r.URL.Query().Get("url"), nil)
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
		w.WriteHeader(response.StatusCode)
		if _, err := io.Copy(w, io.LimitReader(response.Body, 1<<20)); err != nil {
			log.Print(err)
		}
	})
}
