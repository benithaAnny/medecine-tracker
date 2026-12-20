// Screen code: reads the search box and shows the matches.
const searchBox = document.getElementById("search");
const message = document.getElementById("message");
const results = document.getElementById("results");

// Today's date on this device as "YYYY-MM-DD".
// (toISOString() would give the UTC date, which can be a day off.)
function localToday() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

// Adds one line of text to a result and returns it.
function addLine(item, tag, text) {
  const line = document.createElement(tag);
  line.textContent = text;
  item.append(line);
  return line;
}

// Draws the matches the server sent for this query.
function showResults(query, matches) {
  const today = localToday();

  const wasEmpty = results.children.length === 0; // animate only when results first appear
  results.classList.toggle("enter", wasEmpty);
  results.textContent = ""; // clear the old results
  const unknown = query.trim() !== "" && matches.length === 0;
  const count = matches.length === 1 ? "1 result" : `${matches.length} results`;
  if (unknown) message.textContent = "No pharmacy has listed that medicine yet.";
  else message.textContent = matches.length > 0 ? count : "";
  // The count is for screen readers only; the list already shows it on screen.
  message.classList.toggle("visually-hidden", matches.length > 0);

  for (const match of matches) {
    const item = document.createElement("li");
    item.className = "card mb-3";
    const body = document.createElement("div");
    body.className = "card-body";
    addLine(body, "h2", match.name).className = "card-title h5";
    addLine(body, "p", `${match.area} · ${match.medicine}`).className = "mb-2";
    const status = addLine(body, "span", match.inStock ? "In stock" : "Out of stock");
    status.className = match.inStock ? "badge text-bg-success" : "badge text-bg-danger";
    addLine(body, "p", ageLabel(match.updated, today)).className = "text-body-secondary small mt-2 mb-0";
    item.append(body);
    results.append(item);
  }
}

// Asks the server for matches, 200 ms after the last keystroke.
let timer = null;
async function search() {
  const query = searchBox.value;
  if (query.trim() === "") {
    showResults(query, []);
    return;
  }
  try {
    const response = await fetch("/api/search?q=" + encodeURIComponent(query));
    if (!response.ok) throw new Error("bad status " + response.status);
    const matches = await response.json();
    if (searchBox.value !== query) return; // the box changed while we waited
    showResults(query, matches);
  } catch (error) {
    if (searchBox.value !== query) return;
    results.textContent = "";
    message.classList.remove("visually-hidden");
    message.textContent = "Could not reach the server. Try again.";
  }
}

searchBox.addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(search, 200);
});
