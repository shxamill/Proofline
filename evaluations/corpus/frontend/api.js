const SERVER = import.meta.env.VITE_SERVER_URL;

export async function post(path, body) {
  const response = await fetch(SERVER + path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${localStorage.getItem("token")}`,
    },
    body: JSON.stringify(body),
  });
  return response.json();
}
