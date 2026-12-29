const $ = (id) => document.getElementById(id);

const states = {
  open: ["الحجز مفتوح", "أدخل رقمك الوطني واختر أقرب مركز توزيع."],
  closed: ["الحجز مغلق الآن", "سيُفتح الحجز من هذه الصفحة. لا حاجة إلى تحديثها."],
  down: ["الخدمة متوقفة", "تعذر الاتصال بخدمة الحجز. نعيد المحاولة تلقائيًا."],
};

const errors = {
  invalid_request: "أدخل الرقم الوطني كاملًا، وهو 12 رقمًا.",
  unknown_citizen: "هذا الرقم الوطني غير مسجل. راجع الرقم وحاول مرة أخرى.",
  closed: "أُغلق الحجز قبل إرسال طلبك.",
  unavailable: "لم يكتمل الحجز بسبب توقف الخدمة. حاول مرة أخرى.",
};

function show(state) {
  if (document.body.dataset.state === state) return;
  document.body.dataset.state = state;
  [$("headline").textContent, $("detail").textContent] = states[state];
  $("submit").disabled = state !== "open";
}

async function refreshStatus() {
  try {
    const response = await fetch("/api/status", { cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!response.ok) throw new Error(response.status);
    show((await response.json()).open ? "open" : "closed");
  } catch {
    show("down");
  }
  setTimeout(refreshStatus, 1000);
}

async function loadNotices() {
  try {
    const response = await fetch("/api/notices");
    if (!response.ok) throw new Error(response.status);
    $("notices").replaceChildren(...(await response.json()).map(noticeItem));
  } catch {
    setTimeout(loadNotices, 5000);
  }
}

function noticeItem({ title, body, image }) {
  const item = document.createElement("li");
  if (image) {
    const picture = document.createElement("img");
    picture.src = "/notices/image?url=" + encodeURIComponent(image);
    picture.alt = "";
    item.append(picture);
  }
  const text = document.createElement("div");
  const heading = document.createElement("strong");
  const paragraph = document.createElement("p");
  heading.textContent = title;
  paragraph.textContent = body;
  text.append(heading, paragraph);
  item.append(text);
  return item;
}

function showError(code) {
  $("message").textContent = errors[code] ?? errors.unavailable;
  $("national-id").setAttribute("aria-invalid", code === "invalid_request" || code === "unknown_citizen");
}

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("message").textContent = "";
  $("national-id").removeAttribute("aria-invalid");

  const request = { nationalId: $("national-id").value.trim(), center: $("center").value };
  if (!/^\d{12}$/.test(request.nationalId)) return showError("invalid_request");

  try {
    const response = await fetch("/api/bookings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
    const result = await response.json();
    if (!response.ok) return showError(result.error);
    $("reference").textContent = result.reference;
    $("receipt-name").textContent = result.name;
    $("receipt-center").textContent = result.center;
    $("form").hidden = true;
    $("receipt").hidden = false;
    $("receipt").focus();
  } catch {
    showError("unavailable");
  }
});

$("again").addEventListener("click", () => {
  $("form").reset();
  $("receipt").hidden = true;
  $("form").hidden = false;
  $("national-id").focus();
});

refreshStatus();
loadNotices();
