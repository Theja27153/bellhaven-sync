// disable the button after submit
document.addEventListener("submit", (event) => {
  const button = event.target.querySelector("button");
  if (!button) return;
  button.disabled = true;
  if (button.dataset.busy) button.textContent = button.dataset.busy;
});

// reload on browser back, otherwise the button stays disabled
window.addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });

// scroll the queue to the selected row
const queue = document.querySelector(".queue");
const current = queue?.querySelector("[aria-current]");
if (current && current.offsetTop + current.offsetHeight > queue.clientHeight) {
  queue.scrollTop = current.offsetTop - queue.clientHeight / 3;
}

// remove the message from the url
if (location.search.includes("flash=")) history.replaceState(null, "", location.pathname);
