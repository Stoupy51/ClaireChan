// @ts-check

// Keeps the page's shell for a start without network, and lets the API and the WebSockets go straight to the hub.
// The hub writes SHELL (the cache's name) and FILES (what the page loads) on a line before this file, from what static/ holds.

// The worker's own scope, which the lib types as a bare worker's
const worker = /** @type {ServiceWorkerGlobalScope} */ (/** @type {unknown} */ (self));

// A permission request carries its tool, which the notification words in the device's language
const ASKS = (self.navigator.language || "en").toLowerCase().startsWith("fr") ? "Demande une permission : {0}" : "Asks for a permission: {0}";

worker.addEventListener("install", (event) => {
	event.waitUntil(caches.open(SHELL).then((cache) => cache.addAll(FILES)));
	worker.skipWaiting();
});

worker.addEventListener("activate", (event) => {
	event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((key) => key !== SHELL).map((key) => caches.delete(key)))));
	worker.clients.claim();
});

// A reply or a permission request while the page is not in front: a notification, which opens its conversation
worker.addEventListener("push", (event) => {
	const message = event.data ? event.data.json() : {};
	event.waitUntil(
		worker.clients.matchAll({ type: "window" }).then((windows) => {
			if (windows.some((client) => client.visibilityState === "visible")) return undefined;
			return worker.registration.showNotification(message.title || "Claire", {
				body: message.tool ? ASKS.replace("{0}", message.tool) : message.body || "",
				tag: message.conversation,
				icon: "/face.png",
				badge: "/static/icon-192.png",
				data: { conversation: message.conversation },
			});
		}),
	);
});

worker.addEventListener("notificationclick", (event) => {
	event.notification.close();
	const url = `/#conversation=${encodeURIComponent(event.notification.data?.conversation || "")}`;
	event.waitUntil(
		worker.clients.matchAll({ type: "window" }).then((windows) => {
			const open = windows[0];
			if (!open) return worker.clients.openWindow(url);
			open.postMessage({ kind: "open", conversation: event.notification.data?.conversation || "" });
			return open.focus();
		}),
	);
});

worker.addEventListener("fetch", (event) => {
	const url = new URL(event.request.url);
	if (event.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) {
		return;
	}
	// The network first, past the browser's cache so that a page never mixes two versions, the shell when the hub is out of reach.
	// Only a good answer replaces the kept copy, never the error of a hub that restarts.
	event.respondWith(
		fetch(event.request, { cache: "no-cache" })
			.then((response) => {
				if (response.ok) {
					const copy = response.clone();
					caches.open(SHELL).then((cache) => cache.put(event.request, copy));
				}
				return response;
			})
			.catch(() => caches.match(event.request).then((cached) => cached || caches.match("/"))),
	);
});
