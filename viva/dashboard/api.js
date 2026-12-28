// Talks to the dashboard's server. The secret arrives in the link's #fragment, which browsers
// never send over the network. It is then remembered, so that other tabs and a plain
// http://127.0.0.1:8400 work too.

const STORAGE_KEY = "viva-token";

const fragment = location.hash.slice(1);
if (fragment.length > 20) {
  localStorage.setItem(STORAGE_KEY, fragment);
  history.replaceState(null, "", location.pathname);
}

// A new link opened in a tab that already shows Viva changes only the #fragment, so load it again.
addEventListener("hashchange", () => {
  if (location.hash.length > 21) location.reload();
});

// Another tab was opened with a newer link, so this one can use it as well.
addEventListener("storage", (event) => {
  if (event.key === STORAGE_KEY) location.reload();
});

async function call(path, options = {}) {
  let response;
  try {
    response = await fetch(`/api/${path}`, {
      ...options,
      headers: {
        "X-Viva-Token": localStorage.getItem(STORAGE_KEY) ?? "",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
      },
    });
  } catch {
    throw new Error("The network is not running. Start it again with: uv run viva up");
  }
  const content = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof content.detail === "string" ? content.detail : "That did not work. Check what you entered");
  }
  return content;
}

export const get = (path) => call(path);
export const post = (path, body = {}) => call(path, { method: "POST", body: JSON.stringify(body) });
